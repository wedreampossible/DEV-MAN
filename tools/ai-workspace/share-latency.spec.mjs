import { expect, test } from '@playwright/test';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { observeProjectPage } from './shared_browser.mjs';

const bridge = fileURLToPath(new URL('./share_bridge.py', import.meta.url));

for (const provider of ['ChatGPT','Gemini']) {
  test(provider+' final DOM marker to local durable publisher queue', async ({context,page}) => {
    const root = mkdtempSync(path.join(os.tmpdir(),'devman-latency-'));
    const project = path.join(root,'Project');
    const homeBin = path.join(root,'.local/bin');
    mkdirSync(homeBin,{recursive:true,mode:0o700});
    mkdirSync(project);
    writeFileSync(path.join(homeBin,'devman-share-response'),`#!/usr/bin/python3
import json,sys,os,time
from pathlib import Path
if '--check' in sys.argv: sys.exit(0)
with (Path.home()/'queue').open('a') as out:
 out.write(json.dumps([sys.argv[sys.argv.index('--provider')+1],sys.stdin.read()])+'\\n')
 out.flush()
 os.fsync(out.fileno())
(Path.home()/'ack').write_text(str(time.time_ns()/1000000))
`,{mode:0o700});
    const env = {HOME:root,PATH:'/usr/bin:/bin',XDG_STATE_HOME:root+'/state'};
    const google = provider==='Gemini';
    const origin = google ? 'https://gemini.google.com' : 'https://chatgpt.com';
    await page.route(origin+'/**',route=>route.fulfill({contentType:'text/html',body:
      `<main></main><button ${google?'class="send-button"':'data-testid="send-button"'}>Send</button>`}));
    await page.goto(origin+(google?'/notebook/session':'/c/session'));
    const cdp = await context.newCDPSession(page);
    let active = true, completionSignals = 0;
    const delivered = [];
    const watcher = observeProjectPage({
      provider, send:async(method,args)=>{
        const result = await cdp.send(method,args);
        if (args.expression?.includes('.waitAfter(') && result.result?.value==='changed') completionSignals++;
        return result;
      },
      subscribe:cb=>{
        for (const method of ['Page.navigatedWithinDocument','Page.frameNavigated']) {
          cdp.on(method,params=>{ cb(method,params); });
        }
      }, alive:async()=>active,ready:()=>{},status:()=>{},
      publish:item=>{
        const queued = spawnSync('/usr/bin/python3',['-I',bridge,'publish','--project',project,'--provider',provider], {
          input:JSON.stringify(item),env,encoding:'utf8'
        });
        const report = JSON.parse(queued.stdout);
        if (report.sharing) delivered.push(Number(readFileSync(root+'/ack','utf8')));
        return report;
      }
    });
    try {
      const {frameTree} = await cdp.send('Page.getFrameTree');
      const {executionContextId} = await cdp.send('Page.createIsolatedWorld',{frameId:frameTree.frame.id,worldName:'devman-project-sharing'});
      await expect.poll(async()=> (await cdp.send('Runtime.evaluate',{
        expression:'typeof globalThis.__devmanTurns',contextId:executionContextId})).result.value).toBe('object');
      const latencies = [];
      for (let i=0;i<7;i++) {
        await page.getByRole('button',{name:'Send',exact:true}).click();
        await page.evaluate(({google,i})=>{
          if (google && i===0) history.pushState(null,'','/app/session');
          const main=document.querySelector('main');
          main.insertAdjacentHTML('beforeend',google
            ? '<user-query>User prompt</user-query><model-response><div class="presented-response-container"><message-content><div class="markdown">Stream</div></message-content></div></model-response>'
            : '<article data-turn="user"><div data-message-author-role="user">User prompt</div></article><article data-turn="assistant"><div data-message-author-role="assistant"><div class="markdown">Stream</div></div></article>');
          main.insertAdjacentHTML('beforeend','<button data-testid="stop-button">Stop</button>');
        },{google,i});
        const rendered = await page.evaluate(({google,i})=>{
          document.querySelector('[data-testid="stop-button"]').remove();
          const answer=Array.from(document.querySelectorAll(google?'model-response':'article[data-turn="assistant"]')).at(-1);
          answer.querySelector('.markdown').textContent='Final reply '+i;
          answer.insertAdjacentHTML('beforeend',google
            ? '<message-actions><copy-button><gem-icon-button><button aria-label="Copy">Copy</button></gem-icon-button></copy-button></message-actions>'
            : '<button data-testid="copy-turn-action-button">Copy</button>');
          answer.getBoundingClientRect();
          return performance.timeOrigin+performance.now();
        },{google,i});
        await expect.poll(()=>delivered.length,{intervals:[10,15,25],timeout:4000}).toBe(i+1);
        latencies.push(Math.round(delivered[i]-rendered));
      }
      const sorted = [...latencies].sort((a,b)=>a-b);
      console.log(provider+' rendered final → committed private queue ms '+JSON.stringify(latencies)+'; median '+sorted[3]+', max '+sorted[6]+', DOM wakeups '+completionSignals);
      expect(completionSignals).toBeGreaterThanOrEqual(7);
      expect(sorted[3]).toBeLessThan(1000);
      const records=readFileSync(root+'/queue','utf8').trim().split('\n').map(s=>JSON.parse(s));
      expect(records).toEqual(Array.from({length:7},(_,i)=>[provider,'Final reply '+i]));
    } finally {
      active=false;
      await page.close();
      await watcher;
      rmSync(root,{recursive:true,force:true});
    }
  });
}
