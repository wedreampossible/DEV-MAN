<script lang="ts">
  import DevelopmentTools from './DevelopmentTools.svelte';
  import ProjectBuilder from './ProjectBuilder.svelte';
  import ProjectReadiness from './ProjectReadiness.svelte';
  import Projects from './Projects.svelte';
  import SystemIntelligence from './SystemIntelligence.svelte';
  const modules: { name: string; detail: string; icon: string; heading?: string; features: string[] }[] = [
    {
      name: 'Projects',
      detail: 'Project workspace and history',
      icon: '01',
      features: [
        'Local project catalog',
        'Project status and milestones',
        'Source repositories',
        'Development history',
        'Project documentation',
        'Project backups'
      ]
    },
    {
      name: 'Project Builder',
      detail: 'Templates and component matching',
      icon: '02',
      features: [
        'Universal project template library',
        'Hardware and software requirements',
        'Component compatibility matching',
        'Owned inventory matching',
        'Missing parts and alternatives',
        'Build instructions and checklists'
      ]
    },
    {
      name: 'Device Inventory',
      detail: 'Computers, boards and hardware',
      icon: '03',
      features: [
        'Computer and mobile device inventory',
        'Microcontrollers and development boards',
        'Sensors and electronic components',
        'Unknown component identification',
        'Verified compatibility records',
        'Hardware specifications'
      ]
    },
    {
      name: 'Project Command Center',
      detail: 'Intelligent setup, validation & execution',
      icon: '04',
      features: [
        'Evidence-based requirement assessments',
        'Intelligent prioritized action plan engine',
        'Guided validation checklists and tests',
        'Hardware, software and inventory matching',
        'Podcast Studio flagship workflow',
        'Active Builder task integration'
      ]
    },
    {
      name: 'System Intelligence',
      detail: 'Local system discovery and overview',
      icon: '05',
      features: [
        'Operating system identification',
        'Processor and memory overview',
        'Storage device detection',
        'Installed development tool detection',
        'Capability evaluation for projects',
        'Read-only, user-initiated discovery'
      ]
    },
    {
      name: 'Development Tools',
      detail: 'SDKs, compilers and utilities',
      icon: '06',
      features: [
        'Installed development tools',
        'Programming language toolchains',
        'Android SDK and platform tools',
        'Game development environments',
        'Tool versions and requirements',
        'Installation and update planning'
      ]
    },
    {
      name: 'Firmware & Source',
      detail: 'Upstream releases and tracking',
      icon: '07',
      features: [
        'Firmware release catalog',
        'Android ROM and kernel sources',
        'Upstream repository tracking',
        'Version and compatibility history',
        'Per-item auto-update preferences',
        'Verified downloads and archives'
      ]
    },
    {
      name: 'AI Collaboration',
      detail: 'Organize AI assistants, assign roles, share project context, and coordinate work across models and providers.',
      heading: 'AI Collaboration Workspace',
      icon: '08',
      features: [
        'Task Planning & Coordination',
        'Research & Knowledge',
        'Creation & Implementation',
        'Review & Quality Assurance',
        'Security & Privacy',
        'AI Models & Providers',
        'Shared Context & Handoffs',
        'Workflow Automation'
      ]
    },
    {
      name: 'Jobs & Approvals',
      detail: 'Controlled execution workflows',
      icon: '09',
      features: [
        'Pending and completed jobs',
        'Execution plans and permissions',
        'Explicit owner authorization',
        'Worker lifecycle tracking',
        'Cancellation and recovery',
        'Audit history'
      ]
    },
    {
      name: 'Evidence & Backups',
      detail: 'Tests, records and recovery',
      icon: '09',
      features: [
        'Build and test reports',
        'Security review records',
        'Dependency inventories',
        'Git checkpoints',
        'Verified project backups',
        'Recovery verification'
      ]
    }
  ];

  let active = $state('Projects');

  let selected = $derived(
    modules.find(item => item.name === active)
  );
</script>

<div class="layout">
  <aside>
    <div class="brand">
      <div class="logo">D</div>
      <div>
        <strong>DEV-MAN</strong>
        <small>ENGINEERING TOOLKIT</small>
      </div>
    </div>

    <div class="section-label">WORKSPACE</div>

    <button
      type="button"
      class:selected={active === 'Overview'}
      aria-current={active === 'Overview' ? 'page' : undefined}
      onclick={() => active = 'Overview'}
    >
      Overview
    </button>

    {#each modules as item}
      <button
        type="button"
        class:selected={active === item.name}
        aria-current={active === item.name ? 'page' : undefined}
        onclick={() => active = item.name}
      >
        {item.name}
      </button>
    {/each}

    <div class="sidebar-footer">
      <span class="indicator"></span>
      Alpha 1A · Local catalog
    </div>
  </aside>

  <main>
    <header>
      <span>WORKSPACE / {active.toUpperCase()}</span>
      <span class="version">v0.1.0</span>
    </header>

    {#if active === 'Projects'}
      <Projects />
    {:else if active === 'Project Builder'}
      <ProjectBuilder />
    {:else if active === 'Development Tools'}
      <DevelopmentTools />
    {:else if active === 'System Intelligence'}
      <SystemIntelligence />
    {:else if active === 'Project Command Center' || active === 'Project Readiness'}
      <ProjectReadiness />
    {:else if active === 'Overview'}
      <section class="hero">
        <div class="eyebrow">UNIVERSAL DEVELOPMENT MANAGER</div>
        <h1>Your engineering headquarters.</h1>
        <p>
          One local workspace for software, hardware, projects,
          development tools and AI collaboration.
        </p>
        <div class="badge">ALPHA 1A - PROJECT CATALOG</div>
      </section>

      <section class="summary">
        <article>
          <small>APPLICATION MODE</small>
          <h2>Local project catalog</h2>
          <p>Create and browse persistent projects.</p>
        </article>

        <article>
          <small>AI PROVIDERS</small>
          <h2>Not connected</h2>
          <p>Shared-context integration planned.</p>
        </article>

        <article>
          <small>SECURITY ACCEPTANCE</small>
          <h2>Pending</h2>
          <p>Dependency findings remain under review.</p>
        </article>
      </section>

      <h2 class="heading">Engineering modules</h2>

      <section class="modules">
        {#each modules as item}
          <button
            type="button"
            class="module-card"
            onclick={() => active = item.name}
          >
            <div class="module-title">
              <strong>{item.name}</strong>
              <span>{item.name === 'Project Builder' ? 'ALPHA 0.2' : item.name === 'Project Readiness' ? 'READINESS' : item.name === 'System Intelligence' ? 'ALPHA 0.3' : item.name === 'Development Tools' ? 'READ-ONLY' : 'PREVIEW'}</span>
            </div>
            <p>{item.detail}</p>
          </button>
        {/each}
      </section>

    {:else if selected}
      <section class="hero">
        <div class="eyebrow">
          MODULE {selected.icon} / PREVIEW
        </div>
        <h1>{selected.heading ?? selected.name}</h1>
        <p>{selected.detail}</p>
        <div class="badge">PLANNED FUNCTIONALITY</div>
      </section>

      <article class="notice">
        <strong>Development preview</strong>
        <p>
          This page is available for navigation.
          Backend functionality has not been enabled.
          No actions are executed from this interface.
        </p>
      </article>

      <h2 class="heading">Planned capabilities</h2>

      <section class="modules">
        {#each selected.features as feature}
          <article class="feature-card">
            <div class="module-title">
              <strong>{feature}</strong>
              <span>PLANNED</span>
            </div>
          </article>
        {/each}
      </section>

      <button
        type="button"
        class="back-button"
        onclick={() => active = 'Overview'}
      >
        Back to overview
      </button>
    {/if}

    <footer>
      DEV-MAN v0.1.0 · Local project catalog
    </footer>
  </main>
</div>\n