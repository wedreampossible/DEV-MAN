<script module lang="ts">
  // Keep drafts across workspace navigation for the lifetime of this window only.
  let selectedId = $state('lumo');
</script>

<script lang="ts">
  import { onMount } from 'svelte';
  import LumoInstall from './LumoInstall.svelte';
  import PairedSession from './PairedSession.svelte';
  import { creativeBrief } from './creativeBrief.svelte';
  import providers from './providerCatalog.json';
  type Action = 'chat' | 'client' | 'setup' | 'inspect' | 'install' | 'workspace' | 'choose_workspace';
  type Opened = { message: string; connector_argument?: string; coding_connector?: string; workspace?: string; installed?: boolean; supported?: boolean };
  let { open, inbox, useLocal }: {
    open: (provider: string, action: Action) => Promise<Opened>;
    inbox: (action: 'open' | 'poll' | 'close', lease: string) => Promise<string | null>;
    useLocal: (draft: string) => void;
  } = $props();
  let selected = $derived(providers.find(p => p.id === selectedId) ?? providers[0]);
  let busy = $state(false);
  let feedback = $state('');
  let connector = $state('');
  let codingConnector = $state('');
  let folder = $state('');
  let showConnectors = $state(false);
  let lumoInstall = $state<LumoInstall>();
  let receiving = $state(false);
  let proposal = $state('');
  let editor: HTMLTextAreaElement;
  function updatePaths(result: Opened) {
    if (result.connector_argument) connector = result.connector_argument;
    if (result.coding_connector) codingConnector = result.coding_connector;
    if (result.workspace) folder = result.workspace;
  }
  onMount(() => {
    let active = true;
    open('lumo', 'workspace').then(result => { if (active) updatePaths(result); }).catch(() => {});
    return () => { active = false; };
  });
  async function copyDraft() {
    if (!creativeBrief.text.trim()) return true;
    try {
      await navigator.clipboard.writeText(creativeBrief.text);
      return true;
    } catch {
      editor.focus();
      editor.select();
      try { if (document.execCommand('copy')) return true; } catch { /* manual copy remains available */ }
      feedback = 'Your brief is selected. Copy it, then open the provider.';
      return false;
    }
  }
  async function launch(action: Action, withBrief = false, id = selectedId) {
    if (busy) return;
    busy = true;
    feedback = '';
    try {
      if (id === 'lumo' && action === 'client' && !(await lumoInstall?.checkForLaunch())) return;
      if (withBrief && !(await copyDraft())) return;
      const result = await open(id, action);
      updatePaths(result);
      if (id === 'lumo' && action === 'client') showConnectors = true;
      feedback = result.message + (withBrief && creativeBrief.text.trim() ? ' Paste the copied brief when you are ready.' : '');
    } catch (e) {
      feedback = e instanceof Error ? e.message : String(e);
    } finally { busy = false; }
  }

  function switchProvider(id: string) {
    selectedId = id;
    feedback = '';
  }

  $effect(() => {
    if (!receiving) return;
    const lease = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('');
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    proposal = '';
    async function poll() {
      try {
        const offered = await inbox('poll', lease);
        if (!active) return;
        if (offered) { proposal = offered; return; }
        timer = setTimeout(poll, 350);
      } catch (e) {
        if (active) { receiving = false; feedback = String(e); }
      }
    }
    inbox('open', lease).then(() => {
      if (active) void poll();
      else void inbox('close', lease).catch(() => {});
    }).catch(e => { if (active) { receiving = false; feedback = String(e); } });
    return () => {
      active = false;
      clearTimeout(timer);
      void inbox('close', lease).catch(() => {});
    };
  });

  function moveToDraft() {
    creativeBrief.text = proposal;
    receiving = false;
    proposal = '';
    feedback = 'Proposal moved to your brief for review.';
    editor.focus();
  }
</script>

<article class="providers" aria-label="AI provider sessions">
  <div class="top">
    <h2>AI providers</h2>
    <label>Provider
      <select value={selectedId} disabled={busy} onchange={e => switchProvider(e.currentTarget.value)}>
        {#each providers as p}<option value={p.id}>{p.name}</option>{/each}
      </select>
    </label>
  </div>
  <div class="account">
    <h3>{selected.name}</h3>
    <p>{selected.account}</p>
    {#if selectedId === 'lumo'}
      <LumoInstall bind:this={lumoInstall} />
    {/if}
    <div class="actions">
      <button type="button" disabled={busy} onclick={() => launch('chat')}>Open chat</button>
      {#if selected.client}
        <button type="button" disabled={busy} onclick={() => launch('client')}>Open {selected.client}</button>
        <button class="quiet" type="button" disabled={busy} onclick={() => launch('setup')}>Client setup</button>
      {/if}
    </div>
    {#if selected.client}
      <div class="coding-folder"><span>Coding project folder</span> <code>{folder || 'Choose a folder'}</code>
        <button class="quiet" type="button" disabled={busy} onclick={() => launch('choose_workspace')}>Change folder</button></div>
    {/if}
    {#if selectedId === 'lumo' && connector && codingConnector}
      <details bind:open={showConnectors}>
        <summary>Connect Lumo Desktop to DEV-MAN</summary>
        <p>In Lumo Desktop, open Customize → Connectors → Manage connectors. Add each one as a local server (stdio) using <code>/usr/bin/node</code> as the command. Enter each argument on its own line.</p>
        <dl><dt>Project code · read and edit source, create files and folders</dt><dd><code>{codingConnector}</code><br/><code>--workspace</code><br/><code>{folder}</code></dd>
          <dt>Workspace · navigate DEV-MAN and offer a project brief</dt><dd><code>{connector}</code></dd></dl>
        <p>Enable the connectors in your chat. In each connector’s Functions tab, choose how Lumo approves tool calls. If you switch projects, update the project code connector’s folder in Lumo too.</p>
      </details>
    {/if}
  </div>
  {#if selectedId === 'gemini' || selectedId === 'codex'}
    <PairedSession provider={selectedId} workspace={folder}/>
  {/if}
  <div class="handoff">
    <label for="provider-brief">Project brief</label>
    <textarea id="provider-brief" bind:this={editor} bind:value={creativeBrief.text} maxlength="8000" rows="3" placeholder="Describe what you want to make, the tools you have, and how you will test it."></textarea>
    <p>Review your text here. The coding actions copy it so you can paste it into the conversation you choose.</p>
    <div class="actions">
      <button type="button" disabled={busy || !creativeBrief.text.trim()} onclick={() => launch('chat', true)}>Code in chat</button>
      {#if selected.client && selectedId !== 'lumo'}
        <button type="button" disabled={busy || !creativeBrief.text.trim()} onclick={() => launch('client', true)}>Take brief to {selected.client}</button>
      {:else if selectedId === 'lumo'}
        <button type="button" disabled={busy || !creativeBrief.text.trim()} onclick={() => launch('client', true, 'gemini')}>Take brief to Google Antigravity</button>
      {/if}
      <button class="quiet" type="button" disabled={!creativeBrief.text.trim()} onclick={() => useLocal(creativeBrief.text)}>Use in local chat</button>
    </div>
    <details>
      <summary>Receive a brief from a connected assistant</summary>
      <label class="inline"><input type="checkbox" bind:checked={receiving} /> Open draft inbox for this session</label>
      {#if receiving}
        <label for="proposal">Incoming coding brief</label>
        <textarea id="proposal" value={proposal} rows="3" readonly placeholder="Waiting for a proposal from a connected assistant…"></textarea>
        <button type="button" disabled={!proposal.trim()} onclick={moveToDraft}>Use this proposal{creativeBrief.text.trim() ? ' in place of my brief' : ''}</button>
      {/if}
    </details>
  </div>
  <details class="api">
    <summary>OpenAI API key</summary><p>Messages in this terminal use your own API billing.</p>
    <button type="button" disabled={busy} onclick={() => launch('client', false, 'openai_api')}>Open API-key chat</button>
  </details>
  <div aria-live="polite">{feedback}</div>
</article>

<style>
  .providers { display:grid; gap:1rem; align-content:start; }
  .top,.actions { display:flex; flex-wrap:wrap; gap:.6rem; align-items:center; }
  .top { justify-content:space-between; }
  h2,h3,p,dl,dd { margin:0; }
  .account,.handoff,details[open] { display:grid; gap:.65rem; }
  .account { border-left:3px solid #55d5c1; padding:.3rem 0 .45rem 1rem; }
  .top label,.inline { display:flex; align-items:center; gap:.5rem; }
  textarea,select { background:#111a25; border:1px solid #495e72; border-radius:7px; color:inherit; padding:.6rem; font:inherit; }
  textarea { width:100%; resize:vertical; }
  .handoff { padding-top:1rem; border-top:1px solid #344253; }
  .handoff > label { font-weight:650; }
  p,dt { color:#afbecd; line-height:1.5; }
  button { background:#174640; border:1px solid #398079; color:#a3f3dd; border-radius:7px; padding:.55rem .8rem; cursor:pointer; font:inherit; }
  button.quiet { background:transparent; }
  button:disabled { cursor:default; opacity:.5; }
  summary { cursor:pointer; }
  details p,details label,details textarea,details dl { margin-top:.6rem; }
  dd { overflow-wrap:anywhere; }
  .coding-folder { display:flex; gap:.5rem; align-items:center; flex-wrap:wrap; }
  .coding-folder code { overflow-wrap:anywhere; }
  [aria-live]:empty { display:none; }
</style>
