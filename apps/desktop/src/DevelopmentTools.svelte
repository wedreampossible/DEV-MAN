<script lang="ts">
  import { onMount } from 'svelte';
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
</script>

<section class="hero">
  <div class="eyebrow">MODULE 04 / READ-ONLY</div>
  <h1>Development Tools</h1>
  <p>See which programming tools are installed on this computer and preview what a selection would need.</p>
  <div class="badge">DETECTION ONLY · NOTHING IS INSTALLED</div>
</section>

<div class="project-actions">
  <h2 class="heading">This computer</h2>
  <button type="button" disabled={loading || planning} onclick={() => load()}>{loading ? 'Scanning…' : 'Rescan'}</button>
</div>
{#if error}<p class="project-error" role="alert">{error}</p>{/if}
<div aria-live="polite" aria-busy={loading}>
  {#if loading && !scan}<p>Detecting installed tools…</p>
  {:else if scan}
    <article>
      <dl>
        <dt>Operating system</dt><dd>{scan.system.pretty_name || scan.system.id || 'Unknown'}</dd>
        <dt>Architecture</dt><dd>{scan.system.architecture}</dd>
        <dt>Installation planning</dt>
        <dd>{scan.system.supported_target ? 'Supported target (Ubuntu/Debian family, x86-64)' : 'Not supported on this system yet; detection still works'}</dd>
        <dt>Tools found</dt><dd>{installedCount} of {scan.tools.length}</dd>
      </dl>
    </article>

    <h2 class="heading">Installed tools</h2>
    <p>Tick the tools or profiles you want to plan for. Ticking an installed tool is allowed; the preview will show it as already installed.</p>
    <p>Only trusted locations are checked. A tool not detected may be absent or installed in a location excluded for safety.</p>
    <section class="modules" aria-label="Development tools">
      {#each scan.tools as tool (tool.key)}
        <article class="feature-card tool-card" class:tool-missing={!tool.installed}>
          <label class="tool-select">
            <input type="checkbox" bind:group={components} value={tool.key} onchange={selectionChanged} />
            <span class="module-title">
              <strong>{tool.name}</strong>
              <span class:tool-ok={tool.installed}>{tool.installed ? 'INSTALLED' : 'NOT DETECTED'}</span>
            </span>
          </label>
          <p>{tool.description}</p>
          <p>
            {#if tool.installed}
              Version: <strong>{tool.version ?? 'unknown'}</strong>
              {#if tool.matches_pin === false}<span class="tool-warn"> · DEV-MAN pins {tool.pinned_version}</span>{/if}
              {#if tool.matches_pin === true}<span> · matches DEV-MAN pin</span>{/if}
            {:else}
              Not found in trusted locations.
            {/if}
          </p>
          {#if tool.path}<p class="project-id">{tool.path}</p>{/if}
          {#if tool.note}<p class="tool-warn">{tool.note}</p>{/if}
          <p>
            <small>Planned source: {tool.install_source}{tool.requires.length ? ` · needs ${tool.requires.map(k => names[k] ?? k).join(', ')}` : ''}</small>
          </p>
        </article>
      {/each}
    </section>

    <h2 class="heading">Profiles</h2>
    <section class="modules" aria-label="Installation profiles">
      {#each scan.profiles as profile (profile.key)}
        <article class="feature-card tool-card">
          <label class="tool-select">
            <input type="checkbox" bind:group={profiles} value={profile.key} onchange={selectionChanged} />
            <span class="module-title"><strong>{profile.name}</strong></span>
          </label>
          <p>{profile.description}</p>
          {#if profile.components.length}<p><small>Includes {profile.components.map(k => names[k] ?? k).join(', ')}</small></p>{/if}
          {#if profile.limitation}<p class="tool-warn">{profile.limitation}</p>{/if}
        </article>
      {/each}
    </section>

    <div class="project-actions">
      <h2 class="heading">Installation preview</h2>
      <button type="button" disabled={nothingSelected || planning || loading} onclick={() => preview()}>
        {planning ? 'Building preview…' : 'Preview plan'}
      </button>
    </div>
    <article class="notice">
      <strong>Installation is not available</strong>
      <p>DEV-MAN has no installation engine yet. This preview changes nothing on your computer and runs no installer.</p>
    </article>
    {#if planError}<p class="project-error" role="alert">{planError}</p>{/if}
    <div aria-live="polite" aria-busy={planning}>
      {#if plan}
        <article>
          <dl>
            <dt>Administrator authorization</dt><dd>{planAdminRequirement(plan.requires_admin, plan.items)}</dd>
            <dt>Internet</dt><dd>{plan.requires_internet ? 'Would be required' : 'Not required by this selection'}</dd>
            <dt>Offline availability</dt><dd>Not verified</dd>
          </dl>
        </article>
        {#each [['candidate', 'Not detected (installation candidates)'], ['already_installed', 'Already installed']] as [state, title]}
          {@const rows = plan.items.filter(item => item.state === state)}
          {#if rows.length}
            <h2 class="heading">{title}</h2>
            <section class="modules">
              {#each rows as item (item.key)}
                <article class="feature-card">
                  <div class="module-title"><strong>{item.name}</strong><span>{item.state === 'candidate' ? 'CANDIDATE' : 'INSTALLED'}</span></div>
                  <p>{item.reasons.join(' · ')}</p>
                  {#if item.state === 'candidate'}
                    <p><small>
                      {item.install_method} → {item.packages.join(', ')}
                      · {itemAdminRequirement(item)}
                      · {item.requires_internet ? 'internet required' : 'no internet required'} · offline availability not verified
                    </small></p>
                  {/if}
                </article>
              {/each}
            </section>
          {/if}
        {/each}
        {#if plan.unavailable.length}
          <h2 class="heading">Unavailable</h2>
          <section class="modules">
            {#each plan.unavailable as item}
              <article class="feature-card"><div class="module-title"><strong>{item.name}</strong><span>UNAVAILABLE</span></div><p>{item.reason}</p></article>
            {/each}
          </section>
        {/if}
        <h2 class="heading">Notes</h2>
        <ul>
          <li>{plan.execution_note}</li>
          {#each plan.notes as note}<li>{note}</li>{/each}
        </ul>
      {:else if !planError}
        <p>Select tools or profiles, then choose Preview plan.</p>
      {/if}
    </div>
  {/if}
</div>
