<script lang="ts">
  import { onMount, tick } from 'svelte';
  import StudioIcon from './StudioIcon.svelte';
  import { creativeBrief, starters } from './creativeBrief.svelte';
  import { invokeProject, type Project } from './projectCatalog';
  import { invoke, message } from './builderClient';

  type Build = { project_id: string; template_name: string; tasks_done: number; tasks_total: number; updated_utc_us: number };
  let { go, newProject, openProject, openBuild }: {
    go: (route: string) => void;
    newProject: (name: string) => void;
    openProject: (id: string) => void;
    openBuild: (id: string) => void;
  } = $props();

  let projects = $state<Project[]>([]);
  let builds = $state<Build[]>([]);
  let projectError = $state('');
  let buildError = $state('');
  let loadingProjects = $state(true);
  let loadingBuilds = $state(true);
  let hasWork = $derived(projects.length > 0 || builds.length > 0);
  const day = new Intl.DateTimeFormat(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
  async function loadProjects() {
    loadingProjects = true;
    projectError = '';
    try { projects = await invokeProject<Project[]>('list_projects', { after: null, limit: 4 }); }
    catch (error) { projectError = message(error); }
    finally { loadingProjects = false; }
  }
  async function loadBuilds() {
    loadingBuilds = true;
    buildError = '';
    try { builds = (await invoke<Build[]>('builder_list_plans')).slice(0, 3); }
    catch (error) { buildError = message(error); }
    finally { loadingBuilds = false; }
  }
  onMount(() => { void loadProjects(); void loadBuilds(); });

  let dialog: HTMLDialogElement;
  let first = $state<HTMLInputElement>();
  let goal = $state('');
  let constraints = $state('');
  let example = $state('');
  let prompt = $state('');
  let review = $state(false);
  async function startBrief() {
    goal = constraints = example = prompt = '';
    review = false;
    dialog.showModal();
    await tick();
    first?.focus();
  }
  function chooseExample(title: string, brief: string) {
    goal = title;
    example = brief;
    first?.focus();
  }
  async function prepare(event: SubmitEvent) {
    event.preventDefault();
    prompt = ['Project goal: ' + goal.trim(), example,
      constraints.trim() ? 'Project context: ' + constraints.trim() : '',
      'Ask about any missing requirements, suggest the first change, and explain how to test it.'
    ].filter(Boolean).join('\n\n');
    review = true;
    await tick();
    dialog.querySelector<HTMLTextAreaElement>('#studio-brief')?.focus();
  }
  function useBrief() {
    creativeBrief.text = prompt.trim();
    dialog.close();
    go('AI Collaboration');
  }
</script>

<header class="hero dev-home-heading">
  <div><h1>Development workspace</h1>{#if hasWork}<p>Open a project, continue a build, or plan your next change with AI.</p>{/if}</div>
  <button class="primary" onclick={() => newProject('')}><StudioIcon name="plus" size={17}/> New project</button>
</header>

{#if hasWork || projectError || buildError}
<div class="dev-home-grid">
  <div class="dev-home-work">
    {#if projects.length || projectError}
    <section class="dev-panel" aria-labelledby="home-projects">
      <header><h2 id="home-projects">Your projects</h2><button class="text-action" onclick={() => go('Projects')}>View all projects <StudioIcon name="right" size={14}/></button></header>
      <div aria-live="polite" aria-busy={loadingProjects}>
        {#if loadingProjects}<p class="home-state">Loading projects…</p>
        {:else if projectError}<div class="home-state"><p>{projectError}</p><button class="text-action" onclick={loadProjects}>Retry projects</button></div>
        {:else}
          {#each projects as project (project.id)}
            <button class="dev-work-row" onclick={() => openProject(project.id)}>
              <span class="home-glyph"><StudioIcon name="folder" size={19}/></span>
              <span class="work-title"><strong>{project.name}</strong><small>Created {day.format(project.created_utc_us / 1000)}</small></span>
              <StudioIcon name="right" size={16}/>
            </button>
          {/each}
        {/if}
      </div>
    </section>
    {/if}
    {#if builds.length || buildError}
    <section class="dev-panel" aria-labelledby="home-builds">
      <header><h2 id="home-builds">Build checklists</h2><button class="text-action" onclick={() => go('Project Builder')}>View all builds <StudioIcon name="right" size={14}/></button></header>
      <div aria-live="polite" aria-busy={loadingBuilds}>
        {#if loadingBuilds}<p class="home-state">Loading builds…</p>
        {:else if buildError}<div class="home-state"><p>{buildError}</p><button class="text-action" onclick={loadBuilds}>Retry builds</button></div>
        {:else}
          {#each builds as build (build.project_id)}
            <button class="dev-work-row" onclick={() => openBuild(build.project_id)}>
              <span class="home-glyph"><StudioIcon name="layers" size={19}/></span>
              <span class="work-title"><strong>{build.template_name}</strong><small>Build {build.project_id.slice(-8)} · {build.tasks_done} of {build.tasks_total} steps complete · Updated {day.format(build.updated_utc_us / 1000)}</small></span>
              <StudioIcon name="right" size={16}/>
            </button>
          {/each}
        {/if}
      </div>
    </section>
    {/if}
  </div>
  {#if hasWork}
  <section class="dev-home-actions" aria-labelledby="home-workflows">
    <h2 id="home-workflows">Development tools</h2>
    <div class="brief-panel">
      <span class="brief-glyph"><StudioIcon name="spark" size={23}/></span>
      <h3>Plan a change with AI</h3>
      <p>Describe what you want to build or fix. Review the brief, then choose your assistant.</p>
      <button class="secondary" onclick={startBrief}>Draft a project brief <StudioIcon name="arrow" size={15}/></button>
    </div>
    {#each [
      ['DEV-OPS','radio','DEV-OPS Wireless & RF Lab','All 5 DEV-OPS tabs live inside DEV-MAN: 8 radios, FM/NOAA/ADS-B SDR, 915 MHz LoRa, OpenWrt router & RTX 5080 AI.'],
      ['Evidence & Backups','folder','DEV-MAN SYNC & QR Share','Sync Google Drive & Nextcloud, share a project by QR, or prepare an Off-Grid USB.'],
      ['AI Collaboration','spark','AI Collaboration','Open chats, local models and coding clients.'],
      ['Development Tools','tools','Check installed tools','See which developer tools are available on this computer.'],
      ['Project Command Center','check','Check build readiness','Review requirements and decide what to test next.']
    ] as tool}
      <button class="home-tool" onclick={() => go(tool[0])}>
        <StudioIcon name={tool[1]} size={18}/><span><strong>{tool[2]}</strong><small>{tool[3]}</small></span><StudioIcon name="right" size={14}/>
      </button>
    {/each}
  </section>
  {/if}
</div>
{:else if loadingProjects || loadingBuilds}
  <p role="status">Loading workspace…</p>
{/if}

<dialog class="studio-dialog" bind:this={dialog} aria-labelledby="idea-title">
  <div class="dialog-head"><h2 id="idea-title">{review ? 'Review your project brief' : 'Draft a project brief'}</h2>
    <button class="plain-button" onclick={() => dialog.close()} aria-label="Close project guide">Close</button></div>
  {#if !review}
    <form onsubmit={prepare}>
      <label for="studio-goal">What do you want to build or fix?</label>
      <input id="studio-goal" bind:this={first} bind:value={goal} oninput={() => example = ''} required maxlength="120" placeholder="Display Raspberry Pi temperatures in a local dashboard" />
      <label for="studio-context">Project context <small>(optional)</small></label>
      <textarea id="studio-context" bind:value={constraints} maxlength="1500" rows="3" placeholder="Language, hardware, existing code, or what you’ve already tried"></textarea>
      <details class="brief-examples"><summary>Use an example</summary>
        {#each starters as starter}
          <button type="button" onclick={() => chooseExample(starter.title, starter.brief)}>{starter.title}</button>
        {/each}
      </details>
      <div class="dialog-actions"><button class="primary" disabled={!goal.trim()}>Prepare my brief <StudioIcon name="arrow" size={16}/></button></div>
    </form>
  {:else}
    <label for="studio-brief">Edit what your assistant will see</label>
    <textarea id="studio-brief" bind:value={prompt} maxlength="8000" rows="6"></textarea>
    <div class="dialog-actions"><button class="primary" disabled={!prompt.trim()} onclick={useBrief}>Choose an assistant <StudioIcon name="arrow" size={16}/></button>
      <button class="secondary" onclick={() => { dialog.close(); newProject(goal.trim()); }}>Continue in Projects</button>
      <button class="plain-button" onclick={() => review = false}>Back</button></div>
  {/if}
</dialog>
