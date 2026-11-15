<script lang="ts">
  const modules = [
    { name: 'Projects', detail: 'Project workspace and history' },
    { name: 'Project Builder', detail: 'Templates and component matching' },
    { name: 'Device Inventory', detail: 'Computers, boards and hardware' },
    { name: 'Development Tools', detail: 'SDKs, compilers and utilities' },
    { name: 'Firmware & Source', detail: 'Upstream releases and tracking' },
    { name: 'AI Engineering Council', detail: 'Providers and shared context' },
    { name: 'Jobs & Approvals', detail: 'Controlled execution workflows' },
    { name: 'Evidence & Backups', detail: 'Tests, records and recovery' }
  ];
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

    <div class="selected">Overview</div>

    {#each modules as item}
      <button disabled>{item.name}</button>
    {/each}

    <div class="sidebar-footer">
      <span class="indicator"></span>
      Foundation preview
    </div>
  </aside>

  <main>
    <header>
      <span>WORKSPACE / OVERVIEW</span>
      <span class="version">v0.1.0</span>
    </header>

    <section class="hero">
      <div class="eyebrow">UNIVERSAL DEVELOPMENT MANAGER</div>
      <h1>Your engineering headquarters.</h1>
      <p>
        One local workspace for software, hardware, projects,
        development tools and AI collaboration.
      </p>
      <div class="badge">FOUNDATION BUILD — NON-OPERATIONAL</div>
    </section>

    <section class="summary">
      <article>
        <small>APPLICATION MODE</small>
        <h2>Static preview</h2>
        <p>No operational controls enabled.</p>
      </article>

      <article>
        <small>AI PROVIDERS</small>
        <h2>Not connected</h2>
        <p>Shared-context integration planned.</p>
      </article>

      <article>
        <small>SECURITY ACCEPTANCE</small>
        <h2>Pending</h2>
        <p>Formal M0 acceptance not granted.</p>
      </article>
    </section>

    <h2 class="heading">Planned engineering modules</h2>

    <section class="modules">
      {#each modules as item}
        <article>
          <div class="module-title">
            <strong>{item.name}</strong>
            <span>PLANNED</span>
          </div>
          <p>{item.detail}</p>
        </article>
      {/each}
    </section>

    <footer>
      DEV-MAN v0.1.0 · Local foundation · No live operations
    </footer>
  </main>
</div>
