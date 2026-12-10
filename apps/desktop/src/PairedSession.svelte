<script module lang="ts">
  type Provider = 'gemini' | 'codex';
  type Action = 'sharing_status' | 'open_shared' | 'open_shared_context' | 'load_shared_context' | 'open' | 'run' | 'reset' | 'focus_browser' | 'paste_browser' | 'read_clipboard' | 'write_clipboard';
  type Result = { message: string; reply?: string; workspace?: string; pasted?: boolean; sharing?: boolean };
  type Session = {
    draft: string; prompt: string; reply: string; status: string; error: string;
    busy: Action | null; manualCopy: boolean; autoCopy: boolean;
  };

  const pairs = {
    gemini: { browser: 'Gemini', cli: 'Antigravity' },
    codex: { browser: 'ChatGPT', cli: 'Codex' }
  };
  const sessions = new Map<string, Session>();
  const encoder = new TextEncoder();
  const maxPromptBytes = 24_000;

  function getSession(provider: Provider, workspace: string) {
    const key = JSON.stringify([provider, workspace]);
    let session = sessions.get(key);
    if (!session) {
      const fresh = $state<Session>({
        draft: '', prompt: '', reply: '', status: '', error: '', busy: null, manualCopy: false, autoCopy: false
      });
      sessions.set(key, fresh);
      session = fresh;
    }
    return session;
  }

  function errorMessage(error: unknown) {
    return error && typeof error === 'object' && 'message' in error ? String(error.message) : String(error);
  }

  async function request(provider: Provider, expected_workspace: string, action: Action, prompt?: string) {
    const api = (window as Window & { __TAURI__?: { core: {
      invoke: (command: string, args: object) => Promise<Result>
    } } }).__TAURI__;
    if (!api) throw new Error('Open DEV-MAN Desktop to use the paired coding session.');
    return api.core.invoke('paired_session', { request: {
      provider, expected_workspace, action, ...(prompt === undefined ? {} : { prompt })
    } });
  }
</script>

<script lang="ts">
  import { onDestroy } from 'svelte';

  let { provider, workspace = '' }: { provider: Provider; workspace?: string } = $props();
  let session = $derived(getSession(provider, workspace));
  let pair = $derived(pairs[provider]);
  let tooLong = $derived(encoder.encode(session.draft.trim()).length > maxPromptBytes);
  let share = $state<{enabled: boolean; note: string}>();
  $effect(() => {
    const id = provider, folder = workspace;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    share = undefined;
    async function check() {
      try {
        const result = await request(id, folder, 'sharing_status');
        if (active) {
          share = {enabled: !!result.sharing, note: result.message || ''};
          if (result.sharing) timer = setTimeout(check, 10000);
        }
      } catch { if (active) share = { enabled: false, note: '' }; }
    }
    if (folder) void check();
    return () => { active = false; clearTimeout(timer); };
  });
  let editor: HTMLTextAreaElement;
  let output = $state<HTMLTextAreaElement>();
  let mounted = true;
  onDestroy(() => { mounted = false; });

  async function handOffText(current: Session, names: { browser: string }, call: (command: Action, text?: string) => Promise<Result>, source: 'reply' | 'draft') {
    const text = current[source];
    const label = source === 'reply' ? 'Reply' : 'Draft';
    try { await navigator.clipboard.writeText(text); }
    catch {
      try { await call('write_clipboard', text); }
      catch {
        current.manualCopy = true;
        const field = source === 'reply' ? output : editor;
        if (mounted && current === session && field?.isConnected) { field.focus(); field.select(); }
        current.error = 'Copy the ' + source + ' with Ctrl+C, then choose Focus browser and paste it with Ctrl+V.';
        return;
      }
    }
    current.manualCopy = false;
    if (!mounted || current !== session) { current.status = label + ' copied to the clipboard.'; return; }
    try {
      const result = await call('paste_browser', text);
      current.status = result.pasted ? label + ' pasted into ' + names.browser + '. Review it there before sending.'
        : (result.message ? result.message + ' ' : '') + 'The ' + source + ' is copied. Click the chat input and press Ctrl+V.';
    } catch {
      current.status = label + ' copied. Switch to ' + names.browser + ', click the chat input and press Ctrl+V.';
    }
  }

  async function act(action: 'open_shared' | 'open_shared_context' | 'load_shared_context' | 'open' | 'run' | 'reset' | 'read_clipboard' | 'paste_browser' | 'focus_browser', source: 'reply' | 'draft' = 'reply') {
    const current = session;
    const folder = workspace;
    const id = provider;
    const names = pairs[id];
    const draft = current.draft.trim();
    if (!folder || current.busy || (action === 'run' && (!draft || tooLong))) return;

    current.busy = action;
    current.status = '';
    current.error = '';
    const call = (command: Action, text?: string) => request(id, folder, command, text);
    try {
      if (action === 'read_clipboard') {
        let incoming: string;
        try { incoming = await navigator.clipboard.readText(); }
        catch { incoming = (await call('read_clipboard')).reply ?? ''; }
        if (!incoming.trim()) { current.status = 'The clipboard has no text to paste.'; return; }
        const next = current.draft.trim() ? current.draft + '\n\n' + incoming : incoming;
        if (encoder.encode(next.trim()).length > maxPromptBytes) {
          current.error = 'This would exceed the 24,000-byte prompt limit. Copy a shorter excerpt or edit your draft.';
          return;
        }
        current.draft = next;
        current.status = 'Browser text added. Review the draft before running it.';
      } else if (action === 'paste_browser') {
        if (!current[source].trim()) return;
        await handOffText(current, names, call, source);
      } else {
        const result = await call(action, action === 'run' ? draft : undefined);
        current.status = result.message;
        if (action === 'run') {
          if (!result.reply?.trim()) throw new Error(result.message || 'The coding assistant returned no reply.');
          current.prompt = draft;
          current.reply = result.reply;
          current.draft = '';
          current.manualCopy = false;
          if (current.autoCopy && mounted && current === session) await handOffText(current, names, call, 'reply');
        } else if (action === 'load_shared_context') {
          if (!result.reply?.trim()) throw new Error('There is no shared context available for this project yet.');
          const next = current.draft.trim() ? current.draft + '\n\n' + result.reply : result.reply;
          if (encoder.encode(next.trim()).length > maxPromptBytes)
            throw new Error('Your draft and shared context exceed 24,000 bytes. Open the shared folder to select an excerpt.');
          current.draft = next;
        } else if (action === 'reset') {
          current.prompt = '';
          current.reply = '';
          current.manualCopy = false;
        }
      }
    } catch (error) {
      if (action === 'read_clipboard') {
        current.error = 'Paste directly into the coding draft with Ctrl+V.';
      } else {
        current.error = errorMessage(error);
      }
    } finally {
      current.busy = null;
      if (action === 'read_clipboard' && mounted && current === session && editor?.isConnected) editor.focus();
    }
  }
</script>

<section class="pair" aria-label="Paired coding session">
  <header>
    <div><h3>{pair.browser} + {pair.cli}</h3>
      <p>Chat in your browser and work on code here with {pair.cli}.</p></div>
    <button class="open" type="button" disabled={!workspace || !share || !!session.busy}
      onclick={() => act(share?.enabled ? 'open_shared' : 'open')}>{share?.enabled ? 'Open project sharing browser' : 'Open side by side'}</button>
  </header>
  {#if share?.enabled}
    <div class="sharing">
      <strong>Project collaboration folder</strong>
      <p>Finished {pair.cli} replies go to this project’s Google Drive folder. Open the dedicated {pair.browser} browser and sign in there to share new answers you request in that window.</p>
      <div class="actions">
        <button type="button" disabled={!!session.busy} onclick={() => act('open_shared_context')}>Read shared replies</button>
        <button type="button" disabled={!!session.busy} onclick={() => act('load_shared_context')}>Add shared context to draft</button>
      </div>
      {#if share.note}<small>{share.note}</small>{/if}
    </div>
  {/if}
  <div class="draft">
    <label for={'paired-draft-' + provider}>Coding draft</label>
    <textarea id={'paired-draft-' + provider} bind:this={editor} bind:value={session.draft} rows="4"
      readonly={!!session.busy} disabled={!workspace} placeholder={'Write instructions or paste a reply from ' + pair.browser + '.'}></textarea>
    {#if workspace}
      <p class="access">Running sends this draft to {pair.cli} through your account. The coding assistant can read and edit files in <code>{workspace}</code>.</p>
    {:else}
      <p class="access">Choose a coding project folder to start this session.</p>
    {/if}
    <label class="auto-copy"><input type="checkbox" bind:checked={session.autoCopy} /> Prepare each finished reply in {pair.browser} for me to review</label>
    {#if tooLong}<p class="error">Shorten the draft to 24,000 UTF-8 bytes before running it.</p>{/if}
    <div class="actions">
      <button type="button" disabled={!workspace || !!session.busy} onclick={() => act('read_clipboard')}>Paste browser reply</button>
      {#if share?.enabled}
        <button type="button" disabled={!!session.busy || !session.draft.trim() || tooLong} onclick={() => act('paste_browser','draft')}>Copy draft for {pair.browser}</button>
      {/if}
      <button class="primary" type="button" disabled={!workspace || !!session.busy || !session.draft.trim() || tooLong}
        onclick={() => act('run')}>{session.busy === 'run' ? 'Running in ' + pair.cli + '…' : 'Run in ' + pair.cli}</button>
    </div>
  </div>
  {#if session.reply}
    <div class="response">
      <label for={'paired-reply-' + provider}>{pair.cli} reply</label>
      <textarea id={'paired-reply-' + provider} class="reply" bind:this={output} value={session.reply} readonly rows="6"></textarea>
      <details><summary>Prompt for this reply</summary><pre>{session.prompt}</pre></details>
      <div class="actions"><button type="button" disabled={!!session.busy} onclick={() => act('paste_browser')}>Copy reply for {pair.browser}</button>
      </div>
    </div>
  {/if}
  <div class="footer">
    {#if session.manualCopy}<button type="button" disabled={!!session.busy} onclick={() => act('focus_browser')}>Focus browser</button>{/if}
    <div role="status">{session.busy === 'run' ? 'Waiting for ' + pair.cli + '…' : session.status}</div>
    <div role="alert" class="error">{session.error}</div>
    {#if workspace}
      <button class="reset" type="button" title="Clear the coding conversation history and keep the unsent draft"
        disabled={!!session.busy} onclick={() => act('reset')}>New coding session</button>
    {/if}
  </div>
</section>

<style>
  .pair { color:#e2edea; background:#18232c; border:1px solid #405760; border-radius:10px; padding:1rem; display:grid; gap:1rem; }
  header,.actions,.footer { display:flex; align-items:center; gap:.55rem .8rem; flex-wrap:wrap; }
  header { justify-content:space-between; }
  h3,p,pre { margin:0; }
  h3 { color:#bcebdc; font-size:1.07rem; }
  p,.footer,summary { color:#b6c5cc; font-size:.88rem; line-height:1.45; }
  .sharing { display:grid; gap:.45rem; padding-left:.7rem; border-left:2px solid #80e5c2; }
  .draft,.response { display:grid; gap:.45rem; }
  label { font-weight:650; }
  label.auto-copy { display:flex; align-items:center; gap:.5rem; font-size:.88rem; font-weight:400; }
  textarea { box-sizing:border-box; width:100%; min-width:0; resize:vertical; border-radius:6px; background:#111820; border:1px solid #4a616e; color:inherit; padding:.65rem; font:inherit; line-height:1.45; }
  .reply { border-left:3px solid #bbb4f6; }
  .access code,pre { overflow-wrap:anywhere; }
  pre { white-space:pre-wrap; margin-top:.4rem; }
  summary,.reset { cursor:pointer; }
  button { background:transparent; border:1px solid #59717b; border-radius:6px; padding:.48rem .75rem; color:inherit; font:inherit; cursor:pointer; }
  button.primary { background:#23584e; color:#d4f7e9; border-color:#4c9281; }
  button.open { color:#b9f0dc; }
  button:disabled { cursor:default; opacity:.55; }
  .reset { margin-left:auto; font-size:.83rem; border:0; color:#c8c1f4; text-decoration:underline; text-underline-offset:.2em; }
  .footer:empty,[role="alert"]:empty,[role="status"]:empty { display:none; }
  .error { color:#ffc2b7; }
  details { min-width:0; }
</style>
