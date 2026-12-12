<script lang="ts">
  import { tick } from 'svelte';
  import { animate } from 'motion/mini';
  import AICollaboration from './AICollaboration.svelte';
  import DevelopmentTools from './DevelopmentTools.svelte';
  import DevNas from './DevNas.svelte';
  import DriveBackup from './DriveBackup.svelte';
  import FleetRegistry from './FleetRegistry.svelte';
  import ProjectBuilder from './ProjectBuilder.svelte';
  import ProjectReadiness from './ProjectReadiness.svelte';
  import Projects from './Projects.svelte';
  import RfLab from './RfLab.svelte';
  import SystemIntelligence from './SystemIntelligence.svelte';
  import WorkspaceSwitcher from './WorkspaceSwitcher.svelte';
  import StudioHome from './StudioHome.svelte';
  import StudioIcon from './StudioIcon.svelte';
  import { creativeBrief } from './creativeBrief.svelte';
  import { destinations, routeFor } from './workspaces';
  const logo = new URL('../src-tauri/icons/icon.png', import.meta.url).href;
  let active = $state('Overview');
  let selected = $derived(routeFor(active)!);
  let history = $state<string[]>([]);
  let mobileOpen = $state(false);
  let previewOpen = $state(false);
  let projectName = $state('');
  let projectId = $state('');
  let focusProjectName = $state(false);
  let planId = $state('');
  let initialBuilderTab = $state<'templates'|'projects'>('projects');
  let main: HTMLElement;

  function navigate(name: string, back = false) {
    const target = routeFor(name);
    if (!target) return;
    if (!back && active !== target.name) history = [...history.slice(-30), active];
    active = target.name;
    mobileOpen = false;
    if (target.group === 'Preview') previewOpen = true;
    if (target.name !== 'Projects') {
      projectName = '';
      projectId = '';
      focusProjectName = false;
    }
    if (target.name !== 'Project Builder') {
      initialBuilderTab = 'projects';
      planId = '';
    }
    void tick().then(() => { main?.focus({preventScroll:true}); window.scrollTo(0,0); });
  }
  function previous() {
    const name = history.at(-1) ?? 'Overview';
    history = history.slice(0,-1); navigate(name,true);
  }
  function templateChooser() { initialBuilderTab = 'templates'; navigate('Project Builder'); }
  function animatePage(node: HTMLElement, _name:string) {
    let animation: ReturnType<typeof animate> | undefined;
    return { update() {
      animation?.cancel();
      if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
        animation = animate(node, {opacity:[.65,1],transform:['translateY(3px)','translateY(0)']}, {duration:.14});
      }
    }, destroy(){animation?.cancel();} };
  }
  const coming = [
    {name:'Firmware & Source', detail:'Track versions and upstream releases for the devices you own.'},
    {name:'Jobs & Approvals', detail:'Review queued work and its requested permissions before it runs.'},
  ];
</script>

<a href="#workspace-content" class="skip-link">Skip to workspace</a>
<div class="studio-layout">
  <aside class="studio-rail" class:menu-expanded={mobileOpen}>
    <div class="rail-head"><button class="brand-home" onclick={() => navigate('Overview')} aria-label="Go to DEV-MAN home">
      <img src={logo} width="41" height="41" alt="" /><span><strong>DEV-MAN</strong><small>Developer Studio</small></span>
    </button><button class="menu-toggle" aria-label="Workspace menu" aria-expanded={mobileOpen} onclick={() => mobileOpen = !mobileOpen}><StudioIcon name="menu"/></button></div>
    <div class="rail-menu">
      <WorkspaceSwitcher names={destinations.map(d => d.label)} select={navigate}/>
      <nav class="studio-nav" aria-label="Workspace navigation">
        {#each ['Workspace','Tools','Learn'] as group}
          <span class="nav-group">{group}</span>
          {#each destinations.filter(d => d.group === group) as d}
            <button class:current={active===d.name} aria-current={active===d.name ? 'page' : undefined} type="button" onclick={() => navigate(d.name)}>
              <StudioIcon name={d.icon} size={18}/><span>{d.label}</span>
            </button>
          {/each}
        {/each}
        <details bind:open={previewOpen}><summary>Upcoming tools</summary>
          {#each coming as item}
            <button type="button" aria-current={active===item.name?'page':undefined} onclick={() => navigate(item.name)}>{item.name}</button>
          {/each}
        </details>
      </nav>
    </div>
  </aside>
  <div class="studio-canvas">
    <div class="studio-topbar"><div><span>DEV-MAN</span><StudioIcon name="right" size={13}/><strong>{selected.label}</strong></div>
      <button class="plain-button" onclick={() => navigate('Workspace guide')}><StudioIcon name="book" size={16}/> Quick guide</button></div>
    <main id="workspace-content" aria-label={'Active workspace: ' + active} tabindex="-1" bind:this={main} use:animatePage={active}>
      {#if active === 'Overview'}
        <StudioHome go={navigate}
          openProject={id => { projectId = id; navigate('Projects'); }}
          openBuild={id => { planId = id; navigate('Project Builder'); }}
          newProject={name => { projectName = name; focusProjectName = true; navigate('Projects'); }}/>
      {:else if active === 'Projects'}
        <Projects initialName={projectName} initialId={projectId} focusName={focusProjectName} onAssist={name => {
          creativeBrief.text = 'I am working on ' + name + '. Ask about my goal and what I already have, then help me choose a first step I can test.';
          navigate('AI Collaboration');
        }}/>
      {:else if active === 'Project Builder'}
        <ProjectBuilder initialTab={initialBuilderTab} initialPlanId={planId}/>
      {:else if active === 'Device Inventory'}
        <ProjectBuilder initialTab="inventory"/>
      {:else if active === 'Project Command Center'}
        <ProjectReadiness onBuild={templateChooser}/>
      {:else if active === 'System Intelligence'}
        <SystemIntelligence/>
      {:else if active === 'Evidence & Backups'}
        <DriveBackup/>
      {:else if active === 'Development Tools'}
        <DevelopmentTools/>
      {:else if active === 'DEV-OPS'}
        <RfLab/>
      {:else if active === 'DEV-NAS'}
        <DevNas/>
      {:else if active === 'Fleet & Tools'}
        <FleetRegistry/>
      {:else if active === 'AI Collaboration'}
        <AICollaboration/>
      {:else if active === 'Workspace guide'}
        <section class="hero"><h1>Workspace guide</h1><p>Choose the step that fits where you are in your project.</p></section>
        <div class="guide-list">
          {#each [
            ['Overview','home','Start in your development workspace','Open a saved project or build, create a project, or draft a brief for an assistant.','Open Home'],
            ['Device Inventory','box','Record your materials','Add equipment and stock. Later, record how many parts a build uses. Built or sold projects add replacement quantities to your repurchase list.','Open inventory'],
            ['AI Collaboration','book','Bring in an assistant','Open your provider and sign in there. Review your brief before sending it. Browser chat can explain code. A project coding client can work with files in your chosen folder.','Choose a provider'],
            ['Project Builder','layers','Build from a checklist','Choose a template, match the equipment you own, and check off tasks as you try them.','Browse templates'],
            ['Project Command Center','check','Check your work','Review one build at a time. Look for missing parts, unresolved questions and a small test you can run.','Check a project']
          ] as row}
            <article><span class="guide-icon"><StudioIcon name={row[1]}/></span><div><h2>{row[2]}</h2><p>{row[3]}</p>
            <button class="text-action" onclick={() => row[0]==='Project Builder' ? templateChooser() : navigate(row[0])}>{row[4]} <StudioIcon name="arrow" size={15}/></button></div></article>
          {/each}
        </div>
      {:else}
        <section class="hero"><h1>{selected.label}</h1><p>{coming.find(item=>item.name===active)?.detail}</p></section>
        <article class="notice"><h2>Planned feature</h2><p>This workspace is in development. You can track a build and its checklist in Project Builder today.</p>
        <button class="text-action" onclick={() => navigate('Project Builder')}>Go to Project Builder <StudioIcon name="arrow" size={16}/></button></article>
      {/if}
      {#if active !== 'Overview' && history.length}<button class="back-link" onclick={previous}>← Back to {routeFor(history.at(-1)!)?.label}</button>{/if}
    </main>
  </div>
</div>
