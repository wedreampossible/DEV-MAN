// A new project browser connected through private inherited pipes. No HTTP debugging port.
import { createHash } from 'node:crypto';
import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as wait } from 'node:timers/promises';
import { watchReplies } from './capture_dom.mjs';

const [provider, project, landing, browser, statusPath] = process.argv.slice(2);
const bridge = fileURLToPath(new URL('share_bridge.py', import.meta.url));
const allowed = (provider, value) => {
  const expected = provider === 'Gemini' ? 'https://gemini.google.com' : 'https://chatgpt.com';
  try {
    const u = new URL(value);
    return u.origin === expected && !u.username && !u.password && (provider === 'Gemini'
      ? /^\/(?:u\/\d+\/)?(?:app(?:\/[\w-]+)?|notebook\/[\w-]+)\/?$/ : /^\/(?:(?:g\/g-[\w-]+\/)?c\/[\w-]+\/?|g\/g-p-[\w-]+\/project\/?)?$/).test(u.pathname);
  } catch { return false; }
};

function bridgeAction(action, payload) {
  const r = spawnSync('/usr/bin/python3', ['-I', bridge, action, '--project',project,'--provider',provider], {
    input: payload && JSON.stringify(payload), timeout: 20000, maxBuffer: 65536, stdio:['pipe','pipe','ignore']
  });
  try { return JSON.parse(r.stdout.toString()); } catch { return {}; }
}

function directory(dir) {
  fs.mkdirSync(dir, { recursive:true, mode:0o700 });
  const info = fs.lstatSync(dir);
  if (info.uid !== process.getuid() || info.mode & 0o077 || !info.isDirectory() || fs.realpathSync(dir) !== dir)
    throw Error('Private directory unavailable.');
  return dir;
}

class BrowserPipe {
  constructor(child) {
    this.input = child.stdio[3];
    this.pending = new Map();
    this.nextId = 0;
    this.listener = null;
    let pending = Buffer.alloc(0);
    child.stdio[4].on('data', data => {
      pending = Buffer.concat([pending, data]);
      if (pending.length > 30 * 1024 * 1024) { this.close(); return; }
      let boundary;
      while ((boundary = pending.indexOf(0)) !== -1) {
        let msg;
        try { msg = JSON.parse(pending.subarray(0,boundary).toString()); } catch { this.close(); return; }
        pending = pending.subarray(boundary + 1);
        const finish = this.pending.get(msg.id);
        if (finish) finish(msg);
        else if (msg.method && this.listener) this.listener(msg);
      }
    });
    this.input.on('error', () => this.close());
    child.once('close', () => this.close());
    child.once('error', () => this.close());
  }
  close() { this.closed = true; for (const finish of [...this.pending.values()]) finish({error:true}); }
  send(method, params = {}, sessionId) {
    if (this.closed) return Promise.reject(Error('Browser closed.'));
    return new Promise((resolve,reject) => {
      const id = ++this.nextId;
      const timer = setTimeout(() => finish({error:true}), 5000);
      const finish = message => {
        clearTimeout(timer);
        this.pending.delete(id);
        if (message.error) reject(Error('Browser action unavailable.'));
        else resolve(message.result);
      };
      this.pending.set(id,finish);
      this.input.write(JSON.stringify({id,method,params,sessionId}) + '\0');
    });
  }
}

const start = fs.readFileSync('/proc/self/stat','utf8').split(') ').at(-1).split(' ')[19];
let report = '';
function status(text) {
  if (text === report) return;
  report = text;
  const tmp = statusPath + '.' + process.pid;
  fs.writeFileSync(tmp, JSON.stringify({ pid:process.pid, start, message:text }), {mode:0o600});
  fs.renameSync(tmp,statusPath);
}

// The pipe waits on a completion signal inside the dedicated isolated world.
// Both the outer frame and the reader independently check the provider route.
export async function observeProjectPage({provider, send, subscribe, alive, ready, publish, status}) {
  let context, previousLoader, wake, sequence = 0;
  function signal() { sequence++; wake?.(); }
  subscribe((method, params) => {
    if (method === 'Page.navigatedWithinDocument' || (method === 'Page.frameNavigated' && !params.frame.parentId)) signal();
  });
  const expression = '(' + watchReplies.toString() + ')(' + JSON.stringify(provider) + ')';
  await send('Page.enable',{});
  await send('Page.addScriptToEvaluateOnNewDocument',{source:expression,worldName:'devman-project-sharing'});
  await ready();
  while (await alive()) {
    const initial = sequence;
    try {
      const {frameTree} = await send('Page.getFrameTree',{});
      const {id,loaderId,url} = frameTree.frame;
      if (allowed(provider,url)) {
        if (previousLoader !== loaderId || !context) {
          const world = await send('Page.createIsolatedWorld',{frameId:id,worldName:'devman-project-sharing'});
          context = world.executionContextId;
          previousLoader = loaderId;
          await send('Runtime.evaluate',{expression,contextId:context});
        }
        const evaluated = await send('Runtime.evaluate',{
          expression:'({items:globalThis.__devmanTurns?.peek() || [], waiting:globalThis.__devmanTurns?.waiting(), revision:globalThis.__devmanTurns?.revision()})',
          contextId:context,returnByValue:true
        });
        const observation = evaluated.result?.value;
        const item = observation?.items?.[0];
        if (!item && observation?.waiting) status('Waiting for a recognizable finished answer in the project browser.');
        if (item) {
          let acknowledged = false;
          if (item.error) { status('This answer exceeded the supported size or could not be read.'); acknowledged = true; }
          else if (item.text && Buffer.byteLength(item.text) <= 4 * 1024 * 1024) {
            const receipt = await publish(item);
            if (receipt.sharing) { status(receipt.message); acknowledged = true; }
            else status('Sharing is waiting for the project publisher. Keep the window open to retry.');
          }
          if (acknowledged) {
            await send('Runtime.evaluate',{expression:'globalThis.__devmanTurns?.ack('+JSON.stringify(item.id)+')',contextId:context});
            continue;
          }
        }
        if (!item && Number.isSafeInteger(observation?.revision)) {
          await send('Runtime.evaluate', {
            expression:'globalThis.__devmanTurns?.waitAfter('+observation.revision+')',
            contextId:context,awaitPromise:true,returnByValue:true
          });
          continue;
        }
      } else { context = null; }
    } catch { context = null; }
    // Idle tabs and temporary D-Bus/renderer transitions need only a low-frequency heartbeat.
    if (sequence === initial) await new Promise(resolve => {
      const timer = setTimeout(done, 2000);
      function done() { clearTimeout(timer); wake = null; resolve(); }
      wake = done;
    });
  }
}

async function main() {
  if (!['Gemini','ChatGPT'].includes(provider) || !path.isAbsolute(project) || fs.realpathSync(project) !== project ||
      !/^http:\/\/127\.0\.0\.1:\d+\/[A-Za-z0-9_-]+$/.test(landing) ||
      !['/usr/bin/google-chrome-stable','/usr/bin/chromium','/usr/bin/vivaldi-stable','/usr/bin/brave-browser'].includes(browser) ||
      !bridgeAction('check').sharing) throw Error('Project sharing is unavailable.');
  const data = process.env.XDG_DATA_HOME || path.join(os.homedir(),'.local/share');
  const base = directory(path.join(data, 'devman-project-browsers'));
  const projectKey = createHash('sha256').update(project + '\0' + provider).digest('hex');
  const profile = directory(path.join(base,projectKey));
  const child = spawn(browser, ['--user-data-dir='+profile, '--remote-debugging-pipe', '--no-first-run',
    '--no-default-browser-check','--disable-background-mode','--app='+landing], {stdio:['ignore','ignore','ignore','pipe','pipe']});
  const cdp = new BrowserPipe(child);
  let attached;
  try {
    const deadline = Date.now()+10000;
    while (Date.now() < deadline && !cdp.closed) {
      const targets = await cdp.send('Target.getTargets');
      const matches = targets.targetInfos.filter(t => t.type === 'page' && t.url === landing);
      if (matches.length === 1) { attached = matches[0].targetId; break; }
      await wait(80);
    }
    if (!attached) throw Error('Project window unavailable.');
    const {sessionId} = await cdp.send('Target.attachToTarget',{targetId:attached,flatten:true});
    const inPage = (method,params) => cdp.send(method,params,sessionId);
    await observeProjectPage({
      provider, send:inPage,
      subscribe: receive => { cdp.listener = msg => { if (msg.sessionId === sessionId) receive(msg.method,msg.params); }; },
      alive: async () => {
        if (cdp.closed) return false;
        try { await cdp.send('Target.getTargetInfo',{targetId:attached}); return true; } catch { return false; }
      },
      ready: () => {
        status('Project browser connected. Sign in and send a new message there.');
        process.stdout.write('ready\n');
      },
      publish: item => bridgeAction('publish', {key:item.key, text:item.text}),
      status
    });
    status('Sharing browser closed. Open it to capture new project replies.');
  } finally {
    child.stdio[3].destroy();
    child.stdio[4].destroy();
    child.unref();
  }
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(() => { process.exitCode = 1; });
}
