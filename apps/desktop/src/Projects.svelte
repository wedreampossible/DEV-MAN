<script lang="ts">
  import { onMount } from 'svelte';
  type Project = { id: string; name: string; status: string; created_utc_us: number };
  type Command = 'create_project' | 'list_projects' | 'get_project';
  // Official Tauri global API, enabled by withGlobalTauri; no new JS dependency.
  function invoke<T>(command: Command, request: object): Promise<T> {
    const api = (window as Window & { __TAURI__?: { core: { invoke: <R>(command: string, args: object) => Promise<R> } } }).__TAURI__;
    if (!api) return Promise.reject({ code: 'unavailable', message: 'Open DEV-MAN in the desktop application to use projects.' });
    return api.core.invoke<T>(command, { request });
  }
  function message(error: unknown): string {
    if (typeof error === 'object' && error !== null && 'message' in error) {
      const e = error as { code?: string; message: unknown };
      return `${e.code ? `${e.code}: ` : ''}${String(e.message)}`;
    }
    return String(error);
  }
  const pageSize = 20;
  let name = $state('');
  let projects = $state<Project[]>([]);
  let cursors = $state<(string | null)[]>([null]);
  let loading = $state(true);
  let creating = $state(false);
  let error = $state('');
  let createError = $state('');
  let detailError = $state('');
  let detailLoading = $state(false);
  let selected = $state<Project | null>(null);
  let selectedId = $state<string | null>(null);
  let detailGeneration = 0;
  let canNext = $state(false);
  let nameBytes = $derived(new TextEncoder().encode(name.trim()).length);

  async function load(target: (string | null)[] = cursors) {
    loading = true;
    error = '';
    try {
      const after = target[target.length - 1];
      const rows = await invoke<Project[]>('list_projects', { after, limit: pageSize });
      // Probe using the accepted cursor API so Next is accurate on full last pages.
      const more = rows.length === pageSize
        ? await invoke<Project[]>('list_projects', { after: rows[rows.length - 1].id, limit: 1 }) : [];
      projects = rows;
      cursors = target;
      canNext = more.length > 0;
    } catch (e) { error = message(e); }
    finally { loading = false; }
  }
  async function select(id: string) {
    const generation = ++detailGeneration;
    selectedId = id;
    selected = null;
    detailError = '';
    detailLoading = true;
    try {
      const project = await invoke<Project | null>('get_project', { id });
      if (generation !== detailGeneration) return;
      selected = project;
      if (!project) detailError = 'Project no longer found. Refresh the listing.';
    } catch (e) { if (generation === detailGeneration) detailError = message(e); }
    finally { if (generation === detailGeneration) detailLoading = false; }
  }
  async function create(event: SubmitEvent) {
    event.preventDefault();
    creating = true;
    createError = '';
    try {
      const project = await invoke<Project>('create_project', { name });
      name = '';
      await load([null]);
      await select(project.id);
    } catch (e) { createError = message(e); }
    finally { creating = false; }
  }
  function time(micros: number) { return new Date(micros / 1000).toLocaleString(); }
  onMount(() => { void load(); });
</script>

<section class="hero">
  <div class="eyebrow">MODULE 01 / ALPHA 1A</div>
  <h1>Projects</h1>
  <p>Create a project and keep its place in your local engineering workspace.</p>
</section>
<article>
  <form onsubmit={create} class="project-form">
    <label for="project-name">Project name <small>(up to 128 UTF-8 bytes)</small></label>
    <div class="project-actions">
      <input id="project-name" bind:value={name} maxlength="128" required placeholder="My next project" disabled={creating || !!error} />
      <button type="submit" disabled={creating || loading || !!error || nameBytes === 0 || nameBytes > 128}>
        {creating ? 'Creating…' : 'Create Project'}
      </button>
    </div>
    {#if nameBytes > 128}<p role="alert">Name exceeds 128 UTF-8 bytes.</p>{/if}
    {#if createError}<p class="project-error" role="alert">{createError}</p>{/if}
  </form>
</article>
<div class="project-actions">
  <h2 class="heading">Project catalog</h2>
  <button type="button" disabled={loading || creating} onclick={() => load()}>Refresh</button>
</div>
{#if error}<p class="project-error" role="alert">{error}</p>{/if}
<div aria-live="polite" aria-busy={loading}>
  {#if loading}<p>Loading projects…</p>
  {:else if projects.length === 0 && !error}<article><p>No projects on this page. Create your first project above.</p></article>
  {:else}
    <section class="modules">
      {#each projects as project (project.id)}
        <button type="button" class="module-card" class:project-selected={selectedId === project.id} aria-pressed={selectedId === project.id} onclick={() => select(project.id)}>
          <div class="module-title"><strong>{project.name}</strong><span>Planned</span></div>
          <p class="project-id">{project.id}</p>
          <p>Created {time(project.created_utc_us)}</p>
        </button>
      {/each}
    </section>
  {/if}
</div>
<nav class="project-actions" aria-label="Project pages">
  <button type="button" disabled={loading || creating || cursors.length === 1} onclick={() => load(cursors.slice(0, -1))}>Previous</button>
  <span>Page {cursors.length}</span>
  <button type="button" disabled={loading || creating || !canNext || !!error} onclick={() => load([...cursors, projects[projects.length - 1].id])}>Next</button>
</nav>
<section aria-live="polite" aria-busy={detailLoading}>
  <h2 class="heading">Project details</h2>
  {#if detailLoading}<p>Loading project…</p>
  {:else if detailError}<p class="project-error" role="alert">{detailError}</p>
  {:else if selected}
    <article>
      <h2>{selected.name}</h2>
      <dl><dt>ID</dt><dd class="project-id">{selected.id}</dd><dt>Status</dt><dd>Planned</dd><dt>Creation time</dt><dd>{time(selected.created_utc_us)}</dd></dl>
    </article>
  {:else}<p>Select a project to view its details.</p>{/if}
</section>
