<script lang="ts">
  import { onMount } from 'svelte';
  import LumoInstall from './LumoInstall.svelte';
  import { itemAdminRequirement, planAdminRequirement } from './planRequirements';
  type Command = 'get_system_info' | 'scan_tools' | 'preview_install_plan';
  type System = { id: string; version_id: string; pretty_name: string; architecture: string; debian_family: boolean; supported_target: boolean };
  type Tool = {
    key: string; name: string; description: string; installed: boolean; version: string | null; path: string | null;
    note: string | null; pinned_version: string | null; matches_pin: boolean | null; install_source: string; requires: string[];
  };
  type Profile = { key: string; name: string; description: string; components: string[]; limitation: string | null };
  type Scan = { system: System; tools: Tool[]; profiles: Profile[]; execution_available: boolean };
  type PlanItem = {
    key: string; name: string; state: 'candidate' | 'already_installed'; reasons: string[]; packages: string[];
    install_method: string; requires_admin: boolean; requires_internet: boolean; offline_availability: string;
  };
  type Plan = {
    items: PlanItem[]; unavailable: { name: string; reason: string }[]; notes: string[];
    requires_admin: boolean; requires_internet: boolean; execution_available: boolean; execution_note: string;
  };
  // Official Tauri global API, enabled by withGlobalTauri; no new JS dependency.
  function invoke<T>(command: Command, args: object = {}): Promise<T> {
    const api = (window as Window & { __TAURI__?: { core: { invoke: <R>(command: string, args: object) => Promise<R> } } }).__TAURI__;
    if (!api) return Promise.reject({ code: 'unavailable', message: 'Open DEV-MAN in the desktop application to detect development tools.' });
    return api.core.invoke<T>(command, args);
  }
  function message(error: unknown): string {
    if (typeof error === 'object' && error !== null && 'message' in error) {
      const e = error as { code?: string; message: unknown };
      return `${e.code ? `${e.code}: ` : ''}${String(e.message)}`;
    }
    return String(error);
  }

  let scan = $state<Scan | null>(null);
  let loading = $state(true);
  let error = $state('');
  let components = $state<string[]>([]);
  let profiles = $state<string[]>([]);
  let plan = $state<Plan | null>(null);
  let planning = $state(false);
  let planError = $state('');
  let scanGeneration = 0;
  let planGeneration = 0;

  let installedCount = $derived(scan ? scan.tools.filter(t => t.installed).length : 0);
  let nothingSelected = $derived(components.length === 0 && profiles.length === 0);
  let names = $derived(Object.fromEntries((scan?.tools ?? []).map(t => [t.key, t.name])));

  async function load() {
    const current = ++scanGeneration;
    selectionChanged();
    loading = true;
    error = '';
    try {
      const result = await invoke<Scan>('scan_tools');
      if (current === scanGeneration) scan = result;
    } catch (e) { if (current === scanGeneration) error = message(e); }
    finally { if (current === scanGeneration) loading = false; }
  }
  async function preview() {
    if (planning || loading) return;
    const current = ++planGeneration;
    planning = true;
    planError = '';
    try {
      const result = await invoke<Plan>('preview_install_plan', { request: { components: [...components], profiles: [...profiles] } });
      if (current === planGeneration) plan = result;
    } catch (e) { if (current === planGeneration) { plan = null; planError = message(e); } }
    finally { planning = false; }
  }
  // Any selection change invalidates an existing or in-flight preview.
  function selectionChanged() { planGeneration++; plan = null; planError = ''; }
  onMount(() => { void load(); });
  let query = $state('');
  let filter = $state('all');
  let shown = $derived(scan?.tools.filter(tool =>
    (filter === 'all' || (filter === 'installed') === tool.installed) &&
    (tool.name + ' ' + tool.description).toLowerCase().includes(query.trim().toLowerCase())
  ) ?? []);
</script>

<section class="tools">
  <header>
    <h1>Development Tools</h1>
    <p>Find the software already on your computer and plan what your project needs next.</p>
  </header>

  <LumoInstall />

  <section class="panel">
    <div class="bar"><h2>This computer</h2><button onclick={load} disabled={loading || planning}>{loading ? 'Checking…' : 'Check tools again'}</button></div>
    {#if loading && !scan}<p role="status">Looking for supported tools…</p>{/if}
    {#if error}<p class="problem" role="alert">{error}</p>{/if}
    {#if scan}
      <p class="found"><strong>{installedCount}</strong> of {scan.tools.length} tools found</p>
      <p>{scan.system.pretty_name || scan.system.id || 'Unknown system'} · {scan.system.architecture || 'Unknown architecture'}</p>
      <details><summary>About this check</summary><p>DEV-MAN checks trusted program locations on this computer. Tools installed elsewhere may be missing from the results.</p>
        <p>{scan.system.supported_target ? 'Installation previews cover Ubuntu and Debian on x86-64.' : 'Tool detection is available. Installation previews may be limited on this computer.'}</p>
      </details>
    {/if}
  </section>

  {#if scan}
    <section class="panel">
      <div class="bar"><h2>Choose tools for your project</h2><span>{components.length + profiles.length} selected</span></div>
      <p>Choose a group to plan a complete setup, or select individual tools below.</p>
      <div class="profiles">
        {#each scan.profiles as profile (profile.key)}
          <div class="profile">
            <label><input type="checkbox" value={profile.key} bind:group={profiles} onchange={selectionChanged} /><strong>{profile.name}</strong></label>
            <p>{profile.description}</p>
            <details><summary>Included tools</summary>
              <p>{profile.components.map(k => names[k] ?? k).join(', ') || 'No individual tools listed.'}</p>
              {#if profile.limitation}<p>{profile.limitation}</p>{/if}
            </details>
          </div>
        {/each}
      </div>
      <details class="individual">
        <summary><strong>Individual tools</strong> <span>{scan.tools.length}</span></summary>
        <div class="filters">
          <label>Find a tool<input type="search" bind:value={query} placeholder="Tool name or purpose" /></label>
          <label>Show<select bind:value={filter}><option value="all">All tools</option><option value="installed">Installed</option><option value="missing">Undetected</option></select></label>
        </div>
        {#each shown as tool (tool.key)}
          <div class="tool">
            <div class="bar"><label><input type="checkbox" value={tool.key} bind:group={components} onchange={selectionChanged} /><strong>{tool.name}</strong></label>
              <span class:installed={tool.installed}>{tool.installed ? 'Installed' : 'Undetected'}</span></div>
            <p>{tool.description}</p>
            <details><summary>Version and location</summary>
              {#if tool.installed}<p>Version · {tool.version ?? 'Unknown'}{tool.pinned_version ? ' · Project version ' + tool.pinned_version : ''}</p>{/if}
              {#if tool.path}<code>{tool.path}</code>{/if}
              {#if tool.note}<p>{tool.note}</p>{/if}
              <p>Source · {tool.install_source}</p>
              {#if tool.requires.length}<p>Requires {tool.requires.map(k => names[k] ?? k).join(', ')}</p>{/if}
            </details>
          </div>
        {:else}<p>No tools match these filters.</p>{/each}
      </details>
    </section>

    <section class="panel preview">
      <div class="bar"><h2>Installation preview</h2>
        <button class="primary" onclick={preview} disabled={nothingSelected || planning || loading}>{planning ? 'Preparing preview…' : 'Preview plan'}</button>
      </div>
      {#if planError}<p class="problem" role="alert">{planError}</p>{/if}
      {#if plan}
        <p role="status">{plan.items.filter(x => x.state === 'candidate').length} to install · {plan.items.filter(x => x.state === 'already_installed').length} already installed · {plan.unavailable.length} unavailable</p>
        <dl>
          <dt>Administrator access</dt><dd>{planAdminRequirement(plan.requires_admin, plan.items)}</dd>
          <dt>Internet access</dt><dd>{plan.requires_internet ? 'Required' : 'Optional for this selection'}</dd>
          <dt>Offline availability</dt><dd>Unverified</dd>
        </dl>
        {#each plan.items as item (item.key)}
          <details class="plan-line"><summary><strong>{item.name}</strong> · {item.state === 'candidate' ? 'Installation candidate' : 'Already installed'}</summary>
            <p>{item.reasons.join(' · ')}</p>
            {#if item.state === 'candidate'}
              <p>{item.install_method} · {item.packages.join(', ')}</p><p>{itemAdminRequirement(item)} · {item.requires_internet ? 'Internet required' : 'Works without internet'}</p>
            {/if}
          </details>
        {/each}
        {#each plan.unavailable as item}<div class="plan-line"><strong>{item.name}</strong> · Unavailable<p>{item.reason}</p></div>{/each}
        <details><summary>Planning notes</summary><ul><li>{plan.execution_note}</li>{#each plan.notes as note}<li>{note}</li>{/each}</ul></details>
      {:else}
        <p>{nothingSelected ? 'Select at least one group or tool above to preview the required packages.' : 'Review packages, prerequisites, and access requirements before installing tools yourself.'}</p>
      {/if}
    </section>
  {/if}
</section>

<style>
  .tools > header { display: block; color: #e6eef6; font-size: 1rem; letter-spacing: normal; }
  .tools { display: grid; gap: 16px; max-width: 78rem; }
  header h1 { margin: 0; font-size: clamp(2rem, 4vw, 3.3rem); letter-spacing: -.045em; }
  p, li, dd { color: #c3cedc; line-height: 1.55; }
  .panel { padding: clamp(16px, 2vw, 25px); border: 1px solid #354454; background: #151e2b; border-radius: 15px; }
  h2 { margin: 0; font-size: 1.2rem; }
  .bar, .filters { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; }
  .bar>span, summary span { color: #b6c2d1; font-size: .88rem; }
  .bar>span.installed { color: #9ae7d1; }
  .found { color: #dbe8ee; margin: .8rem 0 0; }
  .found strong { color: #a4ecd8; font-size: 2rem; font-weight: 600; }
  button, select, input[type=search] { font: inherit; padding: 8px 12px; border-radius: 7px; border: 1px solid #506274; background: #0d1723; color: #e2eaf4; }
  button { cursor: pointer; }
  button.primary { background: #94e8d6; color: #0b2420; border-color: #94e8d6; font-weight: 650; }
  button:disabled { opacity: .6; }
  .profiles { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%,210px),1fr)); gap: 12px; }
  .profile { background: #101923; border: 1px solid #344452; padding: 14px; border-radius: 10px; }
  label { display: flex; gap: 8px; align-items: baseline; }
  input[type=checkbox] { accent-color: #91e7cf; }
  details { margin-top: .75rem; overflow-wrap: anywhere; }
  summary { cursor: pointer; color: #c6d5e2; }
  .individual { margin-top: 16px; }
  .filters { justify-content: start; margin: 1rem 0; }
  .filters label { display: grid; gap: 5px; font-size: .9rem; }
  .tool,.plan-line { padding: 12px 0; border-top: 1px solid #344151; }
  .tool p,.profile p { font-size: .92rem; margin: .4rem 0; }
  .preview { border-left: 4px solid #b7a6ec; }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: 4px 16px; }
  dd { margin: 0; }
  .problem { color: #ffc5ba; }
</style>
