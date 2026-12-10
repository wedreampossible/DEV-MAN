"""The project publisher in this suite is a disposable local executable."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_paired_cli as cli_fixtures

SCRIPT = Path(__file__).resolve().parents[1] / 'tools/ai-workspace/share_bridge.py'
SPEC = importlib.util.spec_from_file_location('share_bridge', SCRIPT)
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)

FAKE = '''#!/usr/bin/python3
import json, os, pathlib, sys, time
root=pathlib.Path(os.environ['HOME'])
args=sys.argv[1:]
if pathlib.Path(args[args.index('--project')+1]).name != 'test project': sys.exit(2)
if '--check' in args: sys.exit(0)
if (root/'offline').exists(): sys.exit(1)
key=args[args.index('--id')+1]
provider=args[args.index('--provider')+1]
body=sys.stdin.read()
entry=root/('received-'+key)
if not entry.exists():
    with entry.open('w') as output:
        output.write(json.dumps([provider,body]))
        output.flush()
        os.fsync(output.fileno())
(root/'queue-time').write_text(str(time.time_ns()))
'''

def install(root):
    exe = root / '.local/bin/devman-share-response'
    exe.parent.mkdir(parents=True,exist_ok=True)
    target = root / 'test-publisher.py'
    target.write_text(FAKE)
    target.chmod(0o700)
    exe.symlink_to(target)


class ShareBridgeTests(unittest.TestCase):
    def test_failure_is_durable_and_retry_deduplicates_without_collapsing_turns(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'HOME':tmp, 'XDG_STATE_HOME':tmp+'/state'}):
            root = Path(tmp)
            project = root/'test project'
            project.mkdir()
            self.assertFalse(bridge.enabled(project))
            install(root)
            self.assertFalse(bridge.enabled(root/'unregistered'))
            (root/'offline').touch()
            receipt = bridge.publish(project,'Gemini','turn-1','The final answer')
            self.assertIn('locally',receipt['message'])
            pending = list((root/'state').rglob('*.json'))
            self.assertEqual(len(pending),1)
            self.assertEqual(pending[0].stat().st_mode & 0o777,0o600)
            self.assertFalse(list(root.glob('received-*')))
            (root/'offline').unlink()
            bridge.drain(project)
            self.assertFalse(pending[0].exists())
            bridge.publish(project,'Gemini','turn-1','The final answer')
            bridge.publish(project,'Gemini','turn-2','The final answer')
            self.assertEqual(len(list(root.glob('received-*'))),2)
            self.assertFalse(bridge.publish(root/'unregistered','Codex','x','excluded')['sharing'])


class FinalTransportTests(unittest.TestCase):
    def test_both_official_transports_publish_only_their_validated_final(self):
        fixture = cli_fixtures.PairedCliTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.env['XDG_STATE_HOME'] = str(fixture.root/'state')
        install(fixture.root)
        for provider,label in [('gemini','Antigravity'), ('codex','Codex')]:
            for _ in range(2):
                res = fixture.turn(provider,'PROMPT_new')
                self.assertIn('queued',res['message'])
        before = sorted(fixture.root.glob('received-*'))
        self.assertEqual(len(before),4)
        receipt = [json.loads(p.read_text()) for p in before]
        for label in ('Antigravity','Codex'):
            self.assertEqual(receipt.count([label,'Answer\nPROMPT_new']),2)
        for provider,prompt in [('gemini','PROMPT_failed'),('codex','PROMPT_incomplete')]:
            self.assertIn('error',fixture.turn(provider,prompt))
        self.assertEqual(before,sorted(fixture.root.glob('received-*')))

    def test_completed_event_to_durable_queue_timing(self):
        fixture = cli_fixtures.PairedCliTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.env['XDG_STATE_HOME'] = str(fixture.root/'state')
        install(fixture.root)
        for command in ['codex','agy']:
            binary = fixture.root/'.local/bin'/command
            code = binary.read_text().replace('print(json.dumps(kwargs))', """print(json.dumps(kwargs), flush=True)
    if kwargs.get('type') == 'turn.completed' or kwargs.get('event') == 'result':
        (pathlib.Path.home()/'final-time').write_text(str(time.time_ns()))""")
            binary.write_text(code)
        for provider,label in [('codex','Codex'),('gemini','Antigravity')]:
            values=[]
            for _ in range(7):
                self.assertIn('queued',fixture.turn(provider,'PROMPT_new')['message'])
                duration = int((fixture.root/'queue-time').read_text()) - int((fixture.root/'final-time').read_text())
                values.append(round(duration/1_000_000))
            print(f'{label} final event to committed private queue ms {values}; median {sorted(values)[3]}, max {max(values)}')
            self.assertLess(sorted(values)[3],1000)
