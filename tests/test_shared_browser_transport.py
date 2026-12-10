"""Smoke test the browser process, private CDP pipe, unique-tab attachment and readiness signal."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import tempfile
import threading
import unittest

from test_share_bridge import install

TOOLS = Path(__file__).resolve().parents[1] / 'tools/ai-workspace'
CHROME = '/usr/bin/google-chrome-stable'


@unittest.skipUnless(Path(CHROME).is_file(), 'requires an installed Chrome')
class DedicatedBrowserTest(unittest.TestCase):
    def test_attaches_to_known_local_window_without_using_desktop(self):
        class Landing(BaseHTTPRequestHandler):
            def do_GET(self):
                page = b'<html><title>Isolated pairing fixture</title><p>local test</p></html>'
                self.send_response(200)
                self.send_header('Content-Type','text/html')
                self.send_header('Content-Length',str(len(page)))
                self.end_headers()
                self.wfile.write(page)
            def log_message(self,*args):
                pass

        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1',0),Landing) as server:
            root = Path(tmp)
            install(root)
            project = root/'test project'
            project.mkdir()
            status = root/'status.json'
            worker = threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            # Standard Chromium headless mode with a private profile. The production
            # program still selects the original executable, target and pipe transport.
            loader = root/'headless-fixture.mjs'
            loader.write_text("""
import cp from 'node:child_process';
import {syncBuiltinESMExports} from 'node:module';
const spawn=cp.spawn;
cp.spawn=(executable,args,options)=>spawn(executable,executable.endsWith('google-chrome-stable')
 ? [...args,'--headless=new','--disable-gpu','--disable-background-networking','--no-proxy-server',
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] : args,options);
syncBuiltinESMExports();
""")
            env = {'PATH':'/usr/bin:/bin','HOME':tmp,'XDG_DATA_HOME':tmp+'/data','XDG_STATE_HOME':tmp+'/state',
                   'XDG_RUNTIME_DIR':tmp,'LANG':'C.UTF-8'}
            proc = subprocess.Popen(['/usr/bin/node','--import',str(loader),str(TOOLS/'shared_browser.mjs'),
                                     'ChatGPT',str(project),'http://127.0.0.1:'+str(server.server_port)+'/uniqueWindow',
                                     CHROME,str(status)],env=env,start_new_session=True,
                                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 15)[0], 'browser attachment timed out')
                self.assertEqual(proc.stdout.readline(),b'ready\n')
                self.assertIn('connected',json.loads(status.read_text())['message'])
                self.assertFalse(list(root.rglob('DevToolsActivePort')))
                self.assertFalse(list(root.glob('received-*')))
            finally:
                try:
                    os.killpg(proc.pid,signal.SIGTERM)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=5)
                proc.stdout.close()
                server.shutdown()
