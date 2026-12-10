// Runs in an isolated world of the one app window launched for this project.
export function watchReplies(provider) {
  if (globalThis.__devmanTurns || window !== window.top) return;
  const google = provider === 'Gemini';
  const allowed = () => location.origin === (google ? 'https://gemini.google.com' : 'https://chatgpt.com')
    && (google ? /^\/(?:u\/\d+\/)?(?:app(?:\/[\w-]+)?|notebook\/[\w-]+)\/?$/ : /^\/(?:(?:g\/g-[\w-]+\/)?c\/[\w-]+\/?|g\/g-p-[\w-]+\/project\/?)?$/).test(location.pathname);
  if (!allowed()) return;
  const initialPage = path => google ? /^\/(?:u\/\d+\/)?(?:app|notebook\/[\w-]+)\/?$/.test(path) : path === '/' || /^\/g\/g-p-[\w-]+\/project\/?$/.test(path);
  const userSelector = google ? 'user-query' : '[data-message-author-role="user"]';
  const answerSelector = google ? 'model-response' : '[data-message-author-role="assistant"]';
  const completedSelector = google
    ? 'button[data-test-id="copy-button"], button[data-test-id="copy-response-button"], copy-button button, message-actions button[aria-label^="Copy"], button[aria-label="Copy response"]'
    : 'button[data-testid="copy-turn-action-button"]';
  const blocked = 'button,form,script,style,svg,iframe,details,[hidden],[aria-hidden="true"],[contenteditable="true"],[data-message-content-controls],model-thoughts,thinking-panel,tool-call,[data-testid*="thinking"],[data-testid*="tool-call"],[data-message-author-role="tool"]';
  const rows = selector => Array.from(document.querySelectorAll(selector));
  const completed = new Map();
  let pending, sampleTimer, mutationTimer;
  const QUIET_MS = 90;
  let revision = 0;
  const listeners = new Set();
  function notify() { revision++; for (const wake of listeners) wake(); }
  function waitAfter(previous) {
    if (previous !== revision) return Promise.resolve('changed');
    return new Promise(resolve => {
      const changed = () => done('changed');
      const timer = setTimeout(() => done('heartbeat'),2000);
      function done(reason) { clearTimeout(timer); listeners.delete(changed); resolve(reason); }
      listeners.add(changed);
    });
  }
  const observer = new MutationObserver(() => {
    if (pending && mutationTimer === undefined) {
      mutationTimer = setTimeout(() => { mutationTimer = undefined; finish(); }, 16);
    }
  });
  function disarm() {
    pending = undefined;
    observer.disconnect();
    clearTimeout(sampleTimer);
    clearTimeout(mutationTimer);
    mutationTimer = undefined;
  }

  function bodyText(body) {
    let size = 0;
    const pieces = [];
    function collect(el) {
      if (el.nodeType === Node.TEXT_NODE) {
        size += el.length;
        if (size > 4 * 1024 * 1024) throw new RangeError('too large');
        pieces.push(el.data);
        return;
      }
      if (!(el instanceof HTMLElement) || el.matches(blocked)) return;
      const css = getComputedStyle(el);
      if (css.display === 'none' || css.visibility === 'hidden') return;
      if (el.tagName === 'BR') { pieces.push('\n'); return; }
      const block = ['block','list-item','table-row','flex','grid'].includes(css.display);
      if (block && pieces.length && !pieces.at(-1).endsWith('\n')) pieces.push('\n');
      for (const child of el.childNodes) collect(child);
      if (block) pieces.push('\n');
    }
    collect(body);
    return pieces.join('').trim();
  }

  function finish(nextSubmit = false) {
    if (!pending || !allowed()) return;
    const path = location.pathname;
    if (pending.path !== path && !(initialPage(pending.path) && !initialPage(path) && pending.users.size === 0)) {
      disarm();
      return;
    }
    const users = rows(userSelector);
    const lastUser = users.at(-1);
    const userKey = lastUser?.getAttribute('data-message-id') || lastUser?.closest('[data-turn-id]')?.getAttribute('data-turn-id');
    // A submitted turn must have appeared after our trusted interaction.
    if (!lastUser || (!pending.regenerate && (pending.users.has(lastUser) ||
        (users.length <= pending.users.size && (!userKey || pending.userKeys.has(userKey))))) ||
        (pending.path !== path && users.length !== 1)) return;
    const after = rows(answerSelector).filter(node => !pending.answers.has(node)
      && (lastUser.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING));
    const answer = after.at(-1);
    const stopping = rows('button[data-testid="stop-button"], button[aria-label="Stop response"], button[aria-label="Stop generating"], .stop-icon')
      .some(el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden');
    if (!answer || stopping) { pending.sample = undefined; return; }
    const turn = google ? answer : answer.closest('article[data-turn="assistant"], article[data-testid^="conversation-turn-"], section[data-turn="assistant"]');
    if (!turn || turn.matches('[aria-busy="true"]') || turn.querySelector('[aria-busy="true"], .result-streaming')) return;
    if (!Array.from(turn.querySelectorAll(completedSelector)).some(control =>
        !control.closest('message-content, .markdown, .standard-markdown, details, tool-call, model-thoughts'))) return;
    const boxes = Array.from(answer.querySelectorAll(google
      ? '.presented-response-container message-content .markdown, message-content.model-response-text .markdown'
      : '.markdown, .standard-markdown')).filter(el => !el.closest(blocked) && el.getClientRects().length > 0);
    if (boxes.length !== 1) return;
    let text;
    try { text = bodyText(boxes[0]); } catch { text = ''; }
    // Some provider layouts expose a copy action during the last streaming update.
    if (!nextSubmit && (pending.sample !== text || !pending.sampledAt)) {
      pending.sample = text;
      pending.sampledAt = performance.now();
      clearTimeout(sampleTimer);
      sampleTimer = setTimeout(() => finish(), QUIET_MS + 2);
      return;
    }
    if (!nextSubmit && performance.now() - pending.sampledAt < QUIET_MS) return;
    const id = pending.id;
    if (text && new TextEncoder().encode(text).length <= 4 * 1024 * 1024) {
      const messageId = answer.getAttribute('data-message-id') || answer.closest('[data-turn-id]')?.getAttribute('data-turn-id');
      completed.set(id, { key: path + ':' + (messageId || '') + ':' + id, text });
    } else {
      completed.set(id, { error: 'The browser reply could not be shared within the 4 MiB text limit.' });
    }
    disarm();
    notify();
  }

  function submit(event) {
    if (!event.isTrusted || !allowed() || !(event.target instanceof Element)) return;
    const editor = google ? 'rich-textarea [contenteditable="true"], .ql-editor[contenteditable="true"]' : '#prompt-textarea';
    const send = google ? 'button.send-button, button[aria-label="Send message"]' : 'button[data-testid="send-button"]';
    const retry = 'button[data-testid="regenerate-turn-action-button"],button[aria-label="Regenerate response"],button[data-test-id="regenerate-response"]';
    const regenerate = event.type === 'click' && !!event.target.closest(retry);
    if (event.type === 'keydown') {
      if (event.key !== 'Enter' || event.shiftKey || event.ctrlKey || event.altKey || event.metaKey || event.isComposing || !event.target.closest(editor)) return;
    } else if (!regenerate && !event.target.closest(send)) {
      if (event.target.closest('a[href], [role="link"], [data-test-id="conversation"]')) disarm();
      return;
    }
    finish(true);
    const users = rows(userSelector);
    const userKeys = users.map(el => el.getAttribute('data-message-id') || el.closest('[data-turn-id]')?.getAttribute('data-turn-id')).filter(Boolean);
    disarm();
    pending = { regenerate, id:crypto.randomUUID(), path:location.pathname, users:new Set(users), userKeys:new Set(userKeys), answers:new Set(rows(answerSelector)) };
    observer.observe(document, {subtree:true, childList:true, characterData:true, attributes:true,
      attributeFilter:['aria-busy','aria-label','class','hidden','data-testid','data-test-id']});
    notify();
  }
  document.addEventListener('keydown', submit, true);
  document.addEventListener('click', submit, true);
  window.addEventListener('popstate', disarm);
  globalThis.__devmanTurns = {
    peek() { finish(); return Array.from(completed, ([id, value]) => ({id, ...value})).slice(0, 1); },
    waiting() { return !!pending; },
    revision() { return revision; },
    waitAfter,
    ack(id) { completed.delete(id); }
  };
}
