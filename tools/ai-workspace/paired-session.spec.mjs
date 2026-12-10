import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.pairFixture = { folder: '/projects/one', clipboard: '', calls: [], reads: 0, writes: 0 };
    const fixture = window.pairFixture;
    Object.defineProperty(navigator, 'clipboard', { value: {
      readText: async () => {
        fixture.reads++;
        if (fixture.denyClipboard) throw new Error('Clipboard unavailable.');
        return fixture.clipboard;
      },
      writeText: async text => {
        fixture.writes++;
        if (fixture.denyClipboard) throw new Error('Clipboard unavailable.');
        fixture.clipboard = text;
      }
    } });
    window.__TAURI__ = { core: { invoke: async (command, args) => {
      if (command === 'list_projects') return [];
      if (command === 'ai_list_models') return { models: [] };
      if (command === 'provider_brief_inbox') return null;
      if (command === 'open_provider_session') {
        const { action } = args.request;
        if (action === 'choose_workspace') fixture.folder = fixture.nextFolder;
        return { message: '', workspace: fixture.folder, installed: true, supported: true };
      }
      if (command !== 'paired_session') throw new Error('Unknown command');
      const call = args.request;
      if (call.action === 'sharing_status') return {sharing:!!fixture.share, message:''};
      fixture.calls.push(call);
      if (call.action === 'load_shared_context') return {reply:'Shared project notes',message:'Context ready.'};
      if (fixture.folder !== call.expected_workspace) throw new Error('The project folder changed.');
      if (call.action === 'run') {
        if (fixture.rejectRun) throw new Error('Sign in to your CLI, then try again.');
        if (fixture.holdRun) await new Promise(resolve => { fixture.complete = resolve; });
        return { message: 'Coding session finished.', reply: 'Reply to ' + call.prompt };
      }
      if (call.action === 'read_clipboard' || call.action === 'write_clipboard') {
        if (fixture.denyNativeClipboard) throw new Error('System clipboard unavailable.');
        if (call.action === 'write_clipboard') fixture.clipboard = call.prompt;
        return { message: '', reply: fixture.clipboard };
      }
      if (call.action === 'paste_browser') {
        return { message: fixture.canPaste ? 'Ready for review.' : 'Browser opened.', pasted: !!fixture.canPaste };
      }
      return { message: call.action === 'reset' ? 'New coding session started.' : 'Opened the paired browser.' };
    } } };
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'AI Collaboration', exact: true }).click();
});

const providers = page => page.getByRole('article', { name: 'AI provider sessions' });
const pane = page => page.getByRole('region', { name: 'Paired coding session' });
const choose = (page, id) => providers(page).getByRole('combobox').selectOption(id);
const calls = page => page.evaluate(() => window.pairFixture.calls);
async function folder(page, path) {
  await page.evaluate(path => { window.pairFixture.nextFolder = path; }, path);
  await providers(page).getByRole('button', { name: 'Change folder', exact: true }).click();
  await expect(pane(page).locator('code')).toHaveText(path);
}

test('browser handoff needs an explicit paste, run and return', async ({ page }) => {
  await choose(page, 'gemini');
  const pair = pane(page);
  await expect(pair.getByRole('button', { name: 'Run in Antigravity' })).toBeDisabled();
  await pair.getByRole('button', { name: 'Open side by side' }).click();
  const base = { provider: 'gemini', expected_workspace: '/projects/one' };
  expect(await calls(page)).toEqual([{ ...base, action: 'open' }]);
  expect(await page.evaluate(() => [window.pairFixture.reads, window.pairFixture.writes])).toEqual([0, 0]);

  await page.evaluate(() => { window.pairFixture.clipboard = 'Browser proposal'; window.pairFixture.canPaste = true; });
  const draft = pair.getByLabel('Coding draft');
  await draft.fill('Keep these instructions.');
  await pair.getByRole('button', { name: 'Paste browser reply' }).click();
  await expect(draft).toHaveValue('Keep these instructions.\n\nBrowser proposal');
  expect(await calls(page)).toHaveLength(1);
  await draft.fill('Reviewed prompt');
  await pair.getByRole('button', { name: 'Run in Antigravity' }).click();
  await expect(pair.getByLabel('Antigravity reply')).toHaveValue('Reply to Reviewed prompt');
  expect(await page.evaluate(() => window.pairFixture.clipboard)).toBe('Browser proposal');
  await pair.getByRole('button', { name: 'Copy reply for Gemini' }).click();
  await expect(pair.getByRole('status')).toContainText('Review it there before sending');
  expect(await page.evaluate(() => window.pairFixture.clipboard)).toBe('Reply to Reviewed prompt');
  expect(await calls(page)).toEqual([
    { ...base, action: 'open' }, { ...base, action: 'run', prompt: 'Reviewed prompt' },
    { ...base, action: 'paste_browser', prompt: 'Reply to Reviewed prompt' }
  ]);
  await draft.fill('Next request');
  await pair.getByRole('button', { name: 'New coding session' }).click();
  await expect(pair.getByLabel('Antigravity reply')).toHaveCount(0);
  await expect(draft).toHaveValue('Next request');
});

test('pending run and draft survive navigation and stay with their original provider and folder', async ({ page }) => {
  await choose(page, 'gemini');
  const pair = pane(page);
  await pair.getByLabel('Coding draft').fill('Project one');
  await page.evaluate(() => { window.pairFixture.holdRun = true; });
  await pair.getByRole('button', { name: 'Run in Antigravity' }).click();
  await expect(pair.getByRole('button', { name: 'Running in Antigravity…' })).toBeDisabled();

  await choose(page, 'codex');
  await expect(pair.getByLabel('Coding draft')).toHaveValue('');
  await pair.getByLabel('Coding draft').fill('Codex draft');
  await page.getByRole('button', { name: 'Home', exact: true }).click();
  await page.getByRole('button', { name: 'AI Collaboration', exact: true }).click();
  await expect(pair.getByLabel('Coding draft')).toHaveValue('Codex draft');
  await choose(page, 'gemini');
  await expect(pair.getByRole('button', { name: 'Running in Antigravity…' })).toBeDisabled();
  await folder(page, '/projects/two');
  await expect(pair.getByLabel('Coding draft')).toHaveValue('');
  await page.evaluate(() => { window.pairFixture.complete(); window.pairFixture.holdRun = false; });
  await pair.getByLabel('Coding draft').fill('Gemini on project two');
  await expect(pair.getByLabel('Antigravity reply')).toHaveCount(0);
  await folder(page, '/projects/one');
  await expect(pair.getByLabel('Antigravity reply')).toHaveValue('Reply to Project one');
  await choose(page, 'codex');
  await expect(pair.getByLabel('Coding draft')).toHaveValue('Codex draft');
  await pair.getByRole('button', { name: 'Run in Codex' }).click();
  await expect(pair.getByLabel('Codex reply')).toHaveValue('Reply to Codex draft');
  expect(await calls(page)).toEqual([
    { provider: 'gemini', expected_workspace: '/projects/one', action: 'run', prompt: 'Project one' },
    { provider: 'codex', expected_workspace: '/projects/one', action: 'run', prompt: 'Codex draft' }
  ]);
});

test('retry, native clipboard fallback and manual paste keep drafts and replies accessible', async ({ page }) => {
  await choose(page, 'codex');
  const pair = pane(page);
  const draft = pair.getByLabel('Coding draft');
  await page.evaluate(() => { Object.assign(window.pairFixture, { denyClipboard: true, clipboard: 'Test native paste', rejectRun: true }); });
  await pair.getByRole('button', { name: 'Paste browser reply' }).click();
  await expect(draft).toHaveValue('Test native paste');
  await pair.getByRole('button', { name: 'Run in Codex' }).click();
  await expect(pair.getByRole('alert')).toHaveText('Sign in to your CLI, then try again.');
  await expect(draft).toHaveValue('Test native paste');
  await page.evaluate(() => { window.pairFixture.rejectRun = false; });
  await pair.getByRole('button', { name: 'Run in Codex' }).click();
  await pair.getByRole('button', { name: 'Copy reply for ChatGPT' }).click();
  await expect(pair.getByRole('status')).toContainText('press Ctrl+V');
  expect((await calls(page)).map(c => c.action)).toEqual(['read_clipboard', 'run', 'run', 'write_clipboard', 'paste_browser']);

  await page.evaluate(() => { window.pairFixture.denyNativeClipboard = true; });
  await pair.getByRole('button', { name: 'Copy reply for ChatGPT' }).click();
  await expect(pair.getByRole('alert')).toContainText('Ctrl+C');
  await expect(pair.getByLabel('Codex reply')).toBeFocused();
  expect(await pair.getByLabel('Codex reply').evaluate(el => el.value.slice(el.selectionStart, el.selectionEnd))).toBe('Reply to Test native paste');
  await pair.getByRole('button', { name: 'Focus browser' }).click();
  expect((await calls(page)).at(-1).action).toBe('focus_browser');
  await pair.getByRole('button', { name: 'Paste browser reply' }).click();
  await expect(pair.getByRole('alert')).toContainText('Paste directly');
  await expect(draft).toBeFocused();
  await draft.fill('😀'.repeat(6001));
  await expect(pair.getByRole('button', { name: 'Run in Codex' })).toBeDisabled();
});

test('an opted-in completed turn prepares one browser draft', async ({ page }) => {
  await choose(page, 'gemini');
  const pair = pane(page);
  await pair.getByRole('checkbox', {name:/Prepare each finished reply/}).check();
  await pair.getByLabel('Coding draft').fill('Review this design');
  await page.evaluate(() => { window.pairFixture.canPaste = true; });
  await pair.getByRole('button', {name:'Run in Antigravity'}).click();
  await expect(pair.getByRole('status')).toContainText('Review it there before sending');
  expect((await calls(page)).map(c => c.action)).toEqual(['run', 'paste_browser']);
  expect(await page.evaluate(() => window.pairFixture.clipboard)).toBe('Reply to Review this design');
});

test('a registered project opens its sharing browser and previews shared replies', async ({ page }) => {
  await page.evaluate(()=>{ window.pairFixture.share=true; });
  await choose(page,'gemini');
  const pair = pane(page);
  await pair.getByRole('button',{name:'Open project sharing browser'}).click();
  await pair.getByRole('button',{name:'Read shared replies'}).click();
  await pair.getByRole('button',{name:'Add shared context to draft'}).click();
  await expect(pair.getByLabel('Coding draft')).toHaveValue('Shared project notes');
  await pair.getByRole('button',{name:'Copy draft for Gemini'}).click();
  expect((await calls(page)).map(r=>r.action)).toEqual(['open_shared','open_shared_context','load_shared_context','paste_browser']);
  expect(await page.evaluate(()=>window.pairFixture.clipboard)).toBe('Shared project notes');
});
