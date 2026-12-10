import { expect, test } from '@playwright/test';
import { watchReplies } from './capture_dom.mjs';

for (const provider of ['Gemini','ChatGPT']) {
  test(provider + ' shares each new final answer from a trusted project turn only', async ({page,context}) => {
    const google = provider === 'Gemini';
    const origin = google ? 'https://gemini.google.com' : 'https://chatgpt.com';
    const path = google ? '/app/example' : '/c/example';
    const user = google ? '<user-query>private user input</user-query>' : '<article data-turn="user"><div data-message-author-role="user">private user input</div></article>';
    const answer = (id, text) => google
      ? '<model-response><model-thoughts><message-content><div class="markdown">private reasoning</div></message-content></model-thoughts><div class="presented-response-container"><message-content><div class="markdown">'+text+'<tool-call>tool diagnostics</tool-call><span hidden>hidden metadata</span></div></message-content></div><message-actions><button data-test-id="copy-button">Copy</button></message-actions></model-response>'
      : '<article data-turn="assistant"><details open>private reasoning</details><div data-message-author-role="assistant" data-message-id="'+id+'"><div class="markdown">'+text+'<tool-call>tool diagnostics</tool-call><span hidden>hidden metadata</span></div></div><button data-testid="copy-turn-action-button">Copy</button></article>';
    const send = google ? '<button class="send-button">Send</button>' : '<button data-testid="send-button">Send</button>';
    await page.route(origin+'/**', route => route.fulfill({contentType:'text/html',body:
      '<main>'+user+answer('old','historical answer')+'</main>'+send+'<a href="#other">Other conversation</a>'}));
    await page.goto(origin + path);
    const cdp = await context.newCDPSession(page);
    const {frameTree} = await cdp.send('Page.getFrameTree');
    const {executionContextId} = await cdp.send('Page.createIsolatedWorld',{frameId:frameTree.frame.id, worldName:'fixture'});
    const evaluate = async expression => (await cdp.send('Runtime.evaluate',{expression,contextId:executionContextId,returnByValue:true})).result.value;
    await evaluate('('+watchReplies.toString()+')('+JSON.stringify(provider)+')');
    const peek = () => evaluate('globalThis.__devmanTurns.peek()');
    const append = html => page.locator('main').evaluate((main,html) => main.insertAdjacentHTML('beforeend',html),html);
    expect(await peek()).toEqual([]);
    await page.getByRole('button',{name:'Send',exact:true}).evaluate(el=>el.click());
    await append(user+answer('scripted','synthetic click'));
    expect(await peek()).toEqual([]);
    const ids = [];
    for (const key of ['a','b']) {
      await page.getByRole('button',{name:'Send',exact:true}).click();
      await append(user+'<button data-testid="stop-button">Stop</button>'+answer(key,'Same final answer'));
      expect(await peek()).toEqual([]);
      await page.getByRole('button',{name:'Stop',exact:true}).evaluate(el=>el.remove());
      await expect.poll(async () => (await peek()).length).toBe(1);
      const found = await peek();
      expect(found).toHaveLength(1);
      expect(found[0].text).toBe('Same final answer');
      expect(await peek()).toEqual(found);
      ids.push(found[0].key);
      await evaluate('globalThis.__devmanTurns.ack('+JSON.stringify(found[0].id)+')');
      expect(await peek()).toEqual([]);
    }
    expect(new Set(ids).size).toBe(2);
    await append('<button aria-label="Regenerate response">Regenerate</button>');
    await page.getByRole('button',{name:'Regenerate response'}).click();
    await append(answer('new-version','Regenerated answer'));
    await expect.poll(async () => (await peek()).map(r => r.text)).toEqual(['Regenerated answer']);
    await evaluate('globalThis.__devmanTurns.ack('+JSON.stringify((await peek())[0].id)+')');
    await page.getByRole('button',{name:'Send',exact:true}).click();
    await page.getByRole('link',{name:'Other conversation'}).click();
    await append(user+answer('u','unrelated conversation'));
    expect(await peek()).toEqual([]);
  });
}

test('account and unrelated website pages never get a reader', async ({page}) => {
  await page.route('https://accounts.google.com/**', route => route.fulfill({contentType:'text/html',body:'<main>Sign in</main>'}));
  await page.goto('https://accounts.google.com/signin');
  await page.evaluate(watchReplies,'Gemini');
  expect(await page.evaluate(()=>typeof globalThis.__devmanTurns)).toBe('undefined');
});
