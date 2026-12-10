<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { invoke, message } from './builderClient';
  import BuildParts from './BuildParts.svelte';
  import RepurchaseList from './RepurchaseList.svelte';

  type BuilderTab = 'projects' | 'inventory' | 'templates' | 'repurchase';
  let { initialTab = 'projects', initialPlanId = '' }: { initialTab?: BuilderTab; initialPlanId?: string } = $props();

  type RequirementResponse = {
    key: string;
    kind: 'hardware' | 'software';
    name: string;
    description: string;
    quantity: number;
    optional: boolean;
    keywords: string[];
  };

  type TaskTemplateResponse = {
    key: string;
    phase: string;
    title: string;
    detail: string;
  };

  type TemplateResponse = {
    id: string;
    version: number;
    name: string;
    category: string;
    summary: string;
    prerequisites: string[];
    requirements: RequirementResponse[];
    tasks: TaskTemplateResponse[];
  };

  type PlanSummaryResponse = {
    project_id: string;
    template_id: string;
    template_version: number;
    template_name: string;
    tasks_total: number;
    tasks_done: number;
    created_utc_us: number;
    updated_utc_us: number;
  };

  type LinkResponse = {
    item_id: string;
    decision: 'confirmed' | 'incompatible';
    decided_utc_us: number;
  };

  type PlanRequirementResponse = {
    id: number;
    key: string;
    kind: 'hardware' | 'software';
    name: string;
    description: string;
    quantity: number;
    optional: boolean;
    keywords: string[];
    status: 'confirmed' | 'possible' | 'missing' | 'incompatible';
    confirmed: string[];
    incompatible: string[];
    links: LinkResponse[];
  };

  type PlanTaskResponse = {
    id: number;
    key: string;
    phase: string;
    title: string;
    detail: string;
    completed_utc_us: number | null;
  };

  type PlanResponse = {
    summary: PlanSummaryResponse;
    prerequisites: string[];
    requirements: PlanRequirementResponse[];
    tasks: PlanTaskResponse[];
  };

  type ItemFields = {
    kind: 'hardware' | 'software';
    name: string;
    manufacturer: string;
    model: string;
    quantity: number;
    capabilities: string;
    notes: string;
    identified: boolean;
    verification: 'unverified' | 'verified';
  };

  type ItemResponse = {
    id: string;
    kind: 'hardware' | 'software';
    name: string;
    manufacturer: string;
    model: string;
    quantity: number;
    capabilities: string;
    notes: string;
    identified: boolean;
    verification: 'unverified' | 'verified';
    revision: number;
    retired: boolean;
    created_utc_us: number;
    updated_utc_us: number;
  };

  function time(micros: number): string {
    return new Date(micros / 1000).toLocaleString();
  }

  // --- State ---
  let activeTab = $state<BuilderTab>('projects');
  let planSection = $state<'steps' | 'equipment' | 'parts'>('steps');
  let sectionHeading = $state<HTMLElement>();
  let itemNameField = $state<HTMLInputElement>();
  let changingMatch = $state(false);

  async function focusSection() {
    await tick();
    sectionHeading?.focus();
  }

  function browseTemplates() {
    activeTab = 'templates';
    selectedTemplateId = null;
    createPlanError = '';
    void focusSection();
  }

  function chooseTemplate(id: string) {
    selectedTemplateId = id;
    createPlanError = '';
    void focusSection();
  }

  function closePlan() {
    activePlanId = null;
    activePlan = null;
    planDetailError = '';
    decisionError = '';
    loadingPlanDetail = false;
    createSuccessMessage = '';
    void focusSection();
  }


  // Templates
  let templates = $state<TemplateResponse[]>([]);
  let loadingTemplates = $state(true);
  let templatesError = $state('');
  let searchQuery = $state('');
  let selectedCategory = $state('All');
  let selectedTemplateId = $state<string | null>(null);
  let selectedTemplate = $derived(
    templates.find(t => t.id === selectedTemplateId) ?? null
  );

  // Plans
  let plans = $state<PlanSummaryResponse[]>([]);
  let loadingPlans = $state(true);
  let plansError = $state('');
  let activePlanId = $state<string | null>(null);
  let activePlan = $state<PlanResponse | null>(null);
  let nextTask = $derived(activePlan?.tasks.find(task => task.completed_utc_us === null));
  let loadingPlanDetail = $state(false);
  let planDetailError = $state('');
  let creatingPlan = $state(false);
  let createPlanError = $state('');
  let createSuccessMessage = $state('');

  // Tasks & Decisions in active plan
  let updatingTaskId = $state<number | null>(null);
  let decisionError = $state('');

  // Inventory
  let inventory = $state<ItemResponse[]>([]);
  let includeRetired = $state(false);
  let loadingInventory = $state(true);
  let inventoryError = $state('');
  let inventorySearch = $state('');

  // Inventory Item Editing Form
  let editingItem = $state<ItemResponse | null>(null);
  let showItemForm = $state(false);
  let savingItem = $state(false);
  let itemFormError = $state('');
  let itemFormSuccess = $state('');

  // Form fields
  let formKind = $state<'hardware' | 'software'>('hardware');
  let formName = $state('');
  let formManufacturer = $state('');
  let formModel = $state('');
  let formQuantity = $state(1);
  let formCapabilities = $state('');
  let formNotes = $state('');
  let formIdentified = $state(true);
  let formVerification = $state<'unverified' | 'verified'>('unverified');
  let formRetired = $state(false);
  // Temporary per-field review state for the Add/Edit form (not persisted).
  let reviewedFields = $state<Record<string, boolean>>({});
  const reviewFields = { name: 'Item name', kind: 'Type', quantity: 'Quantity',
    manufacturer: 'Manufacturer', model: 'Model', verification: 'Verification', identified: 'Identified',
    capabilities: 'Capabilities', notes: 'Notes' };
  const matchLabels = { confirmed: 'Confirmed', possible: 'Possible match', missing: 'Needs a match', incompatible: 'Incompatible' };

  function toggleReviewedField(key: string) {
    reviewedFields = { ...reviewedFields, [key]: !reviewedFields[key] };
  }

  function resetReviewedFields() {
    reviewedFields = {};
  }

  // Derived state
  let categories = $derived([
    'All',
    ...Array.from(new Set(templates.map(t => t.category)))
  ]);

  let filteredTemplates = $derived(
    templates.filter(t => {
      const matchesCategory =
        selectedCategory === 'All' || t.category === selectedCategory;
      const q = searchQuery.trim().toLowerCase();
      const matchesQuery =
        !q ||
        t.name.toLowerCase().includes(q) ||
        t.summary.toLowerCase().includes(q) ||
        t.category.toLowerCase().includes(q) ||
        t.requirements.some(
          r =>
            r.name.toLowerCase().includes(q) ||
            r.keywords.some(k => k.toLowerCase().includes(q))
        );
      return matchesCategory && matchesQuery;
    })
  );

  let filteredInventory = $derived(
    inventory.filter(item => {
      const q = inventorySearch.trim().toLowerCase();
      if (!q) return true;
      return (
        item.name.toLowerCase().includes(q) ||
        item.manufacturer.toLowerCase().includes(q) ||
        item.model.toLowerCase().includes(q) ||
        item.capabilities.toLowerCase().includes(q) ||
        item.notes.toLowerCase().includes(q)
      );
    })
  );

  // --- API Functions ---
  async function loadTemplates() {
    loadingTemplates = true;
    templatesError = '';
    try {
      templates = await invoke<TemplateResponse[]>('builder_list_templates');
    } catch (e) {
      templatesError = message(e);
    } finally {
      loadingTemplates = false;
    }
  }

  async function loadPlans() {
    loadingPlans = true;
    plansError = '';
    try {
      plans = await invoke<PlanSummaryResponse[]>('builder_list_plans');
    } catch (e) {
      plansError = message(e);
    } finally {
      loadingPlans = false;
    }
  }

  async function loadInventory() {
    loadingInventory = true;
    inventoryError = '';
    try {
      inventory = await invoke<ItemResponse[]>('builder_list_inventory', {
        request: { include_retired: includeRetired }
      });
    } catch (e) {
      inventoryError = message(e);
    } finally {
      loadingInventory = false;
    }
  }

  async function createProject(templateId: string) {
    if (creatingPlan) return;
    creatingPlan = true;
    createPlanError = '';
    createSuccessMessage = '';
    try {
      const newPlan = await invoke<PlanResponse>('builder_create_plan', {
        request: { template_id: templateId }
      });
      createSuccessMessage = 'Your build is ready.';
      activePlanId = newPlan.summary.project_id;
      activePlan = newPlan;
      planDetailError = '';
      decisionError = '';
      planSection = newPlan.tasks.length ? 'steps' : 'parts';
      activeTab = 'projects';
      await focusSection();
      await loadPlans();
    } catch (e) {
      createPlanError = message(e);
    } finally {
      creatingPlan = false;
    }
  }

  async function openPlan(projectId: string) {
    const switching = activePlanId !== projectId || !activePlan;
    activePlanId = projectId;
    planDetailError = '';
    if (switching) {
      activePlan = null;
      createSuccessMessage = '';
      decisionError = '';
      loadingPlanDetail = true;
    }
    try {
      const plan = await invoke<PlanResponse | null>('builder_get_plan', {
        request: { project_id: projectId }
      });
      if (activePlanId !== projectId) return;
      loadingPlanDetail = false;
      if (plan) {
        activePlan = plan;
        if (switching) {
          planSection = plan.tasks.length ? 'steps' : 'parts';
          await focusSection();
        }
      } else {
        planDetailError = 'Project plan not found.';
      }
    } catch (e) {
      if (activePlanId === projectId) planDetailError = message(e);
    } finally {
      if (activePlanId === projectId) loadingPlanDetail = false;
    }
  }

  async function toggleTask(taskId: number, currentCompleted: boolean) {
    if (!activePlanId || updatingTaskId !== null) return;
    const current = activePlanId;
    updatingTaskId = taskId;
    try {
      await invoke<PlanTaskResponse>('builder_set_task', {
        request: {
          project_id: current,
          task_id: taskId,
          completed: !currentCompleted
        }
      });
      await loadPlans();
      if (activePlanId === current) await openPlan(current);
    } catch (e) {
      if (activePlanId === current) planDetailError = message(e);
    } finally {
      updatingTaskId = null;
    }
  }

  async function setDecision(requirementId: number, itemId: string, decision: 'confirmed' | 'incompatible' | null) {
    if (!activePlanId || changingMatch) return;
    const current = activePlanId;
    changingMatch = true;
    decisionError = '';
    try {
      await invoke<void>('builder_set_decision', {
        request: {
          project_id: current,
          requirement_id: requirementId,
          item_id: itemId,
          decision
        }
      });
      if (activePlanId === current) await openPlan(current);
    } catch (e) {
      if (activePlanId === current) decisionError = message(e);
    } finally {
      changingMatch = false;
    }
  }

  function startCreateItem() {
    editingItem = null;
    formKind = 'hardware';
    formName = '';
    formManufacturer = '';
    formModel = '';
    formQuantity = 1;
    formCapabilities = '';
    formNotes = '';
    formIdentified = true;
    formVerification = 'unverified';
    formRetired = false;
    itemFormError = '';
    itemFormSuccess = '';
    resetReviewedFields();
    activeTab = 'inventory';
    showItemForm = true;
    void tick().then(() => itemNameField?.focus());
  }

  function startEditItem(item: ItemResponse) {
    editingItem = item;
    formKind = item.kind;
    formName = item.name;
    formManufacturer = item.manufacturer;
    formModel = item.model;
    formQuantity = item.quantity;
    formCapabilities = item.capabilities;
    formNotes = item.notes;
    formIdentified = item.identified;
    formVerification = item.verification;
    formRetired = item.retired;
    itemFormError = '';
    itemFormSuccess = '';
    resetReviewedFields();
    activeTab = 'inventory';
    showItemForm = true;
    void tick().then(() => itemNameField?.focus());
  }

  async function saveItem(e: SubmitEvent) {
    e.preventDefault();
    if (savingItem) return;
    savingItem = true;
    itemFormError = '';
    itemFormSuccess = '';

    const fields: ItemFields = {
      kind: formKind,
      name: formName,
      manufacturer: formManufacturer,
      model: formModel,
      quantity: Number(formQuantity),
      capabilities: formCapabilities,
      notes: formNotes,
      identified: formIdentified,
      verification: formVerification
    };

    try {
      if (editingItem) {
        await invoke<ItemResponse>('builder_update_item', {
          request: {
            id: editingItem.id,
            expected_revision: editingItem.revision,
            retired: formRetired,
            item: fields
          }
        });
        itemFormSuccess = `Updated ${formName}.`;
      } else {
        await invoke<ItemResponse>('builder_create_item', {
          request: { item: fields }
        });
        itemFormSuccess = `Added ${formName} to inventory.`;
      }
      await loadInventory();
      if (activePlanId) {
        await openPlan(activePlanId);
      }
      showItemForm = false;
    } catch (err) {
      itemFormError = message(err);
    } finally {
      savingItem = false;
    }
  }

  onMount(() => {
    activeTab = initialTab;
    if (initialPlanId) void openPlan(initialPlanId);
    void loadTemplates();
    void loadPlans();
    void loadInventory();
  });
</script>

<div class="builder">
  <header class="builder-header">
    <h1>{initialTab === 'inventory' ? 'Device Inventory' : 'Project Builder'}</h1>
    <p>{initialTab === 'inventory' ? 'Keep track of what you own and what to replace.' : 'Turn a template into a build with equipment, tasks, and a parts list.'}</p>
  </header>

  <nav class="builder-tabs" aria-label="Project Builder tabs">
    <button type="button" aria-current={activeTab === 'projects' ? 'page' : undefined} onclick={() => activeTab = 'projects'}>My builds</button>
    <button type="button" aria-current={activeTab === 'templates' ? 'page' : undefined} onclick={browseTemplates}>Templates</button>
    <button type="button" aria-current={activeTab === 'inventory' ? 'page' : undefined} onclick={() => activeTab = 'inventory'}>Inventory</button>
    <button type="button" aria-current={activeTab === 'repurchase' ? 'page' : undefined} onclick={() => activeTab = 'repurchase'}>Repurchase list</button>
  </nav>

  {#if activeTab === 'projects'}
    {#if activePlanId}
      <div class="builder-bar"><button class="quiet" type="button" onclick={closePlan}>Back to my builds</button></div>
      {#if planDetailError}<p role="alert">{planDetailError} <button class="quiet" type="button" onclick={() => activePlanId && openPlan(activePlanId)}>Reload build</button></p>{/if}
      {#if loadingPlanDetail}
        <p role="status">Opening your build…</p>
      {:else if activePlan}
        <section class="builder-pane">
          {#if createSuccessMessage}<p class="success" role="status">{createSuccessMessage}</p>{/if}
          <h2 tabindex="-1" bind:this={sectionHeading}>{activePlan.summary.template_name}</h2>
          <div class="progress-row">
            {#if activePlan.summary.tasks_total > 0}
              <progress value={activePlan.summary.tasks_done} max={activePlan.summary.tasks_total} aria-label="Build checklist progress"></progress>
              <span>{activePlan.summary.tasks_done} of {activePlan.summary.tasks_total} tasks complete</span>
            {/if}
            <details><summary>Build details</summary><p>Created {time(activePlan.summary.created_utc_us)}<br />Build ID <code>{activePlan.summary.project_id}</code></p></details>
          </div>
          <nav class="plan-sections" aria-label="Build sections">
            <button type="button" aria-pressed={planSection === 'steps'} onclick={() => planSection = 'steps'}>Checklist</button>
            <button type="button" aria-pressed={planSection === 'equipment'} onclick={() => planSection = 'equipment'}>Match equipment</button>
            <button type="button" aria-pressed={planSection === 'parts'} onclick={() => planSection = 'parts'}>Parts &amp; completion</button>
          </nav>

          {#if planSection === 'steps'}
            {#if activePlan.prerequisites.length}
              <details><summary>Before you start</summary><ul>{#each activePlan.prerequisites as item}<li>{item}</li>{/each}</ul></details>
            {/if}
            {#if nextTask}
              <div class="next-task">
                <small>Next task · {nextTask.phase}</small>
                <h3>{nextTask.title}</h3><p>{nextTask.detail}</p>
                <button type="button" class="primary" disabled={updatingTaskId !== null} onclick={() => nextTask && toggleTask(nextTask.id, false)}>Mark task complete</button>
              </div>
            {:else}
              <div class="next-task"><h3>{activePlan.tasks.length ? 'Checklist complete' : 'Ready to plan parts'}</h3>
                <p>Review the parts used and mark the project built when it’s ready.</p>
                <button type="button" class="primary" onclick={() => planSection = 'parts'}>Review parts &amp; completion</button></div>
            {/if}
            {#if activePlan.tasks.length}
              <details><summary>All checklist tasks ({activePlan.tasks.length})</summary>
                <ul class="item-list">{#each activePlan.tasks as task (task.id)}
                  <li><label class="check"><input type="checkbox" checked={task.completed_utc_us !== null}
                    disabled={updatingTaskId !== null} onchange={() => toggleTask(task.id, task.completed_utc_us !== null)} />
                    <span><strong>{task.title}</strong><small>{task.phase} · {task.detail}</small>
                    {#if task.completed_utc_us !== null}<small>Completed {time(task.completed_utc_us)}</small>{/if}</span></label></li>
                {/each}</ul>
              </details>
            {/if}
          {:else if planSection === 'equipment'}
            <h3>Equipment this build needs</h3>
            <p>Confirm which devices or tools you can use. Stock changes when you record a part under Parts &amp; completion.</p>
            {#if decisionError}<p role="alert">{decisionError}</p>{/if}
            {#each activePlan.requirements as req (req.id)}
              <details class="requirement">
                <summary><strong>{req.name}</strong> · {req.quantity} {req.optional ? 'optional' : 'needed'} · {matchLabels[req.status]}</summary>
                <p>{req.description}</p>
                {#if req.keywords.length}<small>Search terms · {req.keywords.join(', ')}</small>{/if}
                <ul class="item-list">{#each inventory.filter(item => item.kind === req.kind && !item.retired) as item (item.id)}
                  {@const decision = req.links.find(link => link.item_id === item.id)?.decision}
                  <li class="builder-row">
                    <span><strong>{item.name}</strong><small>{[item.manufacturer, item.model].filter(Boolean).join(' ')} · {item.quantity} on hand
                      {item.identified ? '' : ' · Unidentified'}{item.verification === 'verified' ? ' · Verified' : ''}</small></span>
                    <div class="actions">{#if decision}
                      <span>{decision === 'confirmed' ? 'Confirmed' : 'Incompatible'}</span>
                      <button type="button" disabled={changingMatch} onclick={() => setDecision(req.id,item.id,null)}>Clear match</button>
                    {:else}
                      <button type="button" disabled={!item.identified || changingMatch} onclick={() => setDecision(req.id,item.id,'confirmed')}>Confirm match</button>
                      <button type="button" disabled={changingMatch} onclick={() => setDecision(req.id,item.id,'incompatible')}>Incompatible</button>
                    {/if}</div>
                  </li>
                {:else}<li>No {req.kind} items in your inventory yet.</li>{/each}</ul>
              </details>
            {:else}<p>This template has no equipment requirements.</p>{/each}
            <div class="actions"><button type="button" onclick={startCreateItem}>Add an inventory item</button>
              <button type="button" onclick={() => planSection = 'parts'}>Plan parts for this build</button></div>
          {:else}
            {#key activePlan.summary.project_id}
              <BuildParts projectId={activePlan.summary.project_id} {inventory} refreshInventory={loadInventory}
                addInventory={startCreateItem} showRepurchase={() => activeTab = 'repurchase'} />
            {/key}
          {/if}
        </section>
      {/if}
    {:else}
      <div class="builder-bar">
        <h2 bind:this={sectionHeading} tabindex="-1">My builds</h2>
        {#if plans.length}<button type="button" class="primary" onclick={browseTemplates}>Start a build</button>{/if}
        <button class="quiet" type="button" disabled={loadingPlans} onclick={loadPlans}>Refresh builds</button>
      </div>
      {#if loadingPlans}<p role="status">Loading builds…</p>
      {:else if plansError}<p role="alert">{plansError}</p>
      {:else if plans.length === 0}
        <section class="builder-pane welcome"><h3>Start your first build</h3>
          <p>Choose a template for the thing you want to make. You’ll get a checklist and a list of equipment to gather.</p>
          <button type="button" class="primary" onclick={browseTemplates}>Browse templates</button></section>
      {:else}
        <div class="builder-grid">{#each plans as plan (plan.project_id)}
          <button class="build-card" type="button" onclick={() => openPlan(plan.project_id)}>
            <strong>{plan.template_name}</strong><span>{plan.tasks_done} of {plan.tasks_total} tasks complete</span>
            <small>{time(plan.created_utc_us)} · {plan.project_id.slice(0,8)}</small>
          </button>
        {/each}</div>
      {/if}
    {/if}
  {:else if activeTab === 'templates'}
    {#if selectedTemplate}
      <div class="builder-bar"><button type="button" class="quiet" onclick={browseTemplates}>Back to templates</button></div>
      <section class="builder-pane">
        <small>{selectedTemplate.category}</small>
        <h2 tabindex="-1" bind:this={sectionHeading}>{selectedTemplate.name}</h2>
        <p>{selectedTemplate.summary}</p>
        <div class="actions"><button type="button" class="primary" disabled={creatingPlan} onclick={() => selectedTemplate && createProject(selectedTemplate.id)}>
          {creatingPlan ? 'Creating build…' : 'Start this build'}</button>
          <span>{selectedTemplate.tasks.length} tasks · {selectedTemplate.requirements.length} equipment requirements</span></div>
        {#if createPlanError}<p role="alert">{createPlanError}</p>{/if}
        {#if selectedTemplate.prerequisites.length}
          <details><summary>Before you start</summary><ul>{#each selectedTemplate.prerequisites as prerequisite}<li>{prerequisite}</li>{/each}</ul></details>
        {/if}
        {#if selectedTemplate.requirements.length}
          <details><summary>What you’ll need</summary><ul class="item-list">{#each selectedTemplate.requirements as r}
            <li><strong>{r.name} × {r.quantity}</strong> · {r.kind}{r.optional ? ' · optional' : ''}<p>{r.description}</p>
              {#if r.keywords.length}<small>Search terms · {r.keywords.join(', ')}</small>{/if}</li>
          {/each}</ul></details>
        {/if}
        {#if selectedTemplate.tasks.length}
          <details><summary>Preview checklist</summary><ol>{#each selectedTemplate.tasks as task}
            <li><strong>{task.title}</strong><small>{task.phase} · {task.detail}</small></li>
          {/each}</ol></details>
        {/if}
      </section>
    {:else}
      <div class="builder-bar"><h2 tabindex="-1" bind:this={sectionHeading}>Choose a template</h2>
        <button class="quiet" type="button" disabled={loadingTemplates} onclick={loadTemplates}>Refresh templates</button></div>
      <div class="builder-filters"><label>Find a template<input type="search" bind:value={searchQuery} placeholder="Search by project or equipment" /></label>
        <label>Project category<select bind:value={selectedCategory}>{#each categories as cat}<option value={cat}>{cat === 'All' ? 'All categories' : cat}</option>{/each}</select></label></div>
      {#if loadingTemplates}<p role="status">Loading templates…</p>
      {:else if templatesError}<p role="alert">{templatesError}</p>
      {:else if filteredTemplates.length}
        <div class="builder-grid">{#each filteredTemplates as t (t.id)}
          <button type="button" class="build-card" onclick={() => chooseTemplate(t.id)}>
            <small>{t.category}</small><strong>{t.name}</strong><span>{t.summary}</span>
          </button>
        {/each}</div>
      {:else}<p>No templates match your search.</p>
        {#if searchQuery || selectedCategory !== 'All'}<button type="button" onclick={() => { searchQuery = ''; selectedCategory = 'All'; }}>Clear filters</button>{/if}
      {/if}
    {/if}
  {:else if activeTab === 'inventory'}
    <div class="builder-bar"><h2>Component &amp; Software Inventory</h2>
      {#if !showItemForm}<button class="primary" type="button" onclick={startCreateItem}>Add inventory item</button>{/if}
      <button type="button" class="quiet" disabled={loadingInventory} onclick={loadInventory}>Refresh stock</button>
    </div>
    {#if itemFormSuccess}<p class="success" role="status">{itemFormSuccess}</p>{/if}
    {#if activePlan && !showItemForm}
      <button type="button" class="quiet" onclick={() => { activeTab = 'projects'; void focusSection(); }}>Return to {activePlan.summary.template_name}</button>
    {/if}
    {#if showItemForm}
      <form class="builder-pane item-form" onsubmit={saveItem}>
        <h3>{editingItem ? 'Edit inventory item' : 'Add inventory item'}</h3>
        {#if itemFormError}<p role="alert">{itemFormError}</p>{/if}
        <label>Item name<input required type="text" bind:this={itemNameField} bind:value={formName} placeholder="e.g. USB microphone" maxlength="128" /></label>
        <div class="form-pair"><label>Type<select bind:value={formKind}><option value="hardware">Hardware</option><option value="software">Software</option></select></label>
          <label>Quantity on hand<input required type="number" min="0" max="1000000" step="1" bind:value={formQuantity} /></label></div>
        <details><summary>Item details and notes</summary>
          <div class="form-pair"><label>Manufacturer<input type="text" bind:value={formManufacturer} maxlength="128" /></label>
            <label>Model<input type="text" bind:value={formModel} maxlength="128" /></label></div>
          <label>Capabilities<input type="text" bind:value={formCapabilities} maxlength="1024" /></label>
          <label>Notes<textarea rows="3" bind:value={formNotes} maxlength="2048"></textarea></label>
          <label>Verification<select bind:value={formVerification}><option value="unverified">Unverified</option><option value="verified">Verified</option></select></label>
          <label class="check"><input type="checkbox" bind:checked={formIdentified} /> I know what this item is</label>
          {#if editingItem}<label class="check"><input type="checkbox" bind:checked={formRetired} /> Retire from active inventory</label>{/if}
        </details>
        <details><summary>Review fields before saving</summary><p>Mark fields you’ve checked during this edit.</p>
          <div class="review-grid">{#each Object.entries(reviewFields) as [key, label]}
            <label class="check"><input type="checkbox" aria-label={'Mark ' + label + ' as reviewed'} checked={reviewedFields[key] === true} onchange={() => toggleReviewedField(key)} />{label}</label>
          {/each}</div>
        </details>
        <div class="actions"><button class="primary" type="submit" disabled={savingItem}>{savingItem ? 'Saving…' : 'Save item'}</button>
          <button type="button" disabled={savingItem} onclick={() => showItemForm = false}>Cancel</button></div>
      </form>
    {:else}
      <div class="builder-filters"><label>Find an item<input type="search" bind:value={inventorySearch} placeholder="Name, model, or capability" /></label>
        <label class="check"><input type="checkbox" bind:checked={includeRetired} onchange={loadInventory} /> Show retired items</label></div>
      {#if loadingInventory}<p role="status">Loading inventory…</p>
      {:else if inventoryError}<p role="alert">{inventoryError}</p>
      {:else if filteredInventory.length}
        <div class="builder-grid">{#each filteredInventory as item (item.id)}
          <article class="build-card"><small>{item.kind}{item.retired ? ' · retired' : ''}</small>
            <h3>{item.name}</h3><span>{item.quantity} on hand</span>
            {#if item.manufacturer || item.model}<span>{[item.manufacturer,item.model].filter(Boolean).join(' ')}</span>{/if}
            <details><summary>Item details</summary><small>{item.identified ? 'Identified' : 'Unidentified'} · {item.verification} · revision {item.revision}</small>
              {#if item.capabilities}<p>{item.capabilities}</p>{/if}{#if item.notes}<p>{item.notes}</p>{/if}</details>
            <button type="button" class="quiet" onclick={() => startEditItem(item)}>Edit item</button>
          </article>
        {/each}</div>
      {:else if inventorySearch}<p>No inventory items match “{inventorySearch}”.</p><button type="button" onclick={() => inventorySearch = ''}>Clear search</button>
      {:else}<p>Add the first item you own. Its quantity will be available when you plan parts for a build.</p>{/if}
    {/if}
  {:else}
    <RepurchaseList refreshInventory={loadInventory} viewInventory={() => activeTab = 'inventory'} />
  {/if}
</div>

<style>
  .builder { max-width: 88rem; color: #e4ebef; }
  .builder-header { display: block; color: #ecf1f4; letter-spacing: normal; font-size: 1rem; background: transparent; border: 0; margin: 0 0 20px; padding: 0; }
  .builder-header h1 { margin: 0 0 8px; font-size: clamp(1.9rem, 4vw, 3rem); letter-spacing: -.045em; line-height: 1.08; }
  .builder p { color: #bdcbd3; margin: .7em 0; line-height: 1.5; }
  .builder h2, .builder h3 { margin: 0; color: #ecf1f4; line-height: 1.2; letter-spacing: -.02em; }
  .builder :is(button,input,textarea,select) { font: inherit; }
  .builder button { cursor: pointer; padding: .55em .85em; color: #dae4e9; background: #1b2832; border: 1px solid #3e515d; border-radius: .5rem; }
  .builder button:hover:enabled, .builder summary:hover { color: #e3fff6; border-color: #77bca8; }
  .builder button:disabled { opacity: .55; cursor: default; }
  .builder :is(button,input,summary,select,textarea):focus-visible { outline: 2px solid #80e5c2; outline-offset: 3px; }
  .builder button.primary { background: #80e5c2; color: #102b24; border-color: #80e5c2; font-weight: 650; }
  .builder button.primary:hover:enabled { background: #a6f2d7; color: #102b24; }
  .builder button.quiet { background: transparent; color: #b8c9d1; }
  .builder-tabs, .actions, .plan-sections, .progress-row, .builder-bar, .builder-filters, .builder-row { display: flex; align-items: center; gap: .6rem; flex-wrap: wrap; }
  .builder-tabs { border-bottom: 1px solid #354450; padding: 0 0 12px; gap: .3rem; }
  .builder-tabs button, .plan-sections button { background: transparent; border-color: transparent; }
  .builder-tabs button[aria-current='page'] { background: #1c3b35; border-color: #335c50; color: #a0f0d4; }
  .builder-bar { margin: 1.25rem 0 .85rem; }
  .builder-bar h2 { margin-right: auto; }
  .builder-grid { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%, 17.5rem), 1fr)); gap: .8rem; }
  .builder .build-card, .builder-pane { padding: clamp(1rem, 2vw, 1.5rem); border: 1px solid #344650; border-radius: .8rem; background: #17232d; }
  .builder .build-card { display: grid; align-content: start; gap: .5rem; margin: 0; text-align: left; }
  .build-card :is(strong,h3) { font-size: 1.08rem; }
  .build-card > button { justify-self: start; }
  .build-card > span, .progress-row { color: #bdcbd3; }
  .builder small { display: block; color: #aebec9; font-size: .84rem; font-weight: 450; }
  .builder .welcome, .next-task { border-left: 3px solid #80e5c2; }
  .welcome p, .next-task p, .builder-header p { max-width: 72ch; }
  .next-task { background: #192e2f; border-radius: .5rem; padding: 1rem; margin: .8rem 0; }
  .next-task small, .builder .success { color: #9ce9ce; }
  .builder :is([role='alert']) { color: #ffc5b7; }
  .builder-pane { margin-top: .8rem; }
  .progress-row { gap: .7rem; padding: .6rem 0; font-size: .87rem; }
  progress { height: .5rem; width: 6rem; accent-color: #80e5c2; }
  .plan-sections { margin: .7rem 0 1.15rem; border-bottom: 1px solid #344650; padding-bottom: .5rem; }
  .plan-sections button[aria-pressed='true'] { color: #d1cbf9; background: #302f45; border-color: #544e71; }
  .builder details { padding: .65rem 0; border-bottom: 1px solid #31424c; }
  .builder details[open] > summary { margin-bottom: .5rem; }
  .builder summary { cursor: pointer; color: #d6d0f8; }
  .builder details li { margin: .35rem 0; }
  .builder .item-list { list-style: none; padding: 0; }
  .item-list li { padding: .65rem 0; border-bottom: 1px solid #31424c; }
  .builder-row { justify-content: space-between; }
  .builder-filters { margin: 1rem 0; align-items: end; }
  .builder label:not(.check) { display: grid; min-width: 0; gap: .35rem; color: #d7e2e7; }
  .builder :is(input,textarea,select):not([type='checkbox']) { min-width: 0; width: 100%; color: #e6edf2; background: #111820; border: 1px solid #435661; padding: .58rem .7rem; border-radius: .45rem; }
  .builder .check { display: inline-flex; gap: .5rem; align-items: baseline; cursor: pointer; }
  .builder input[type='checkbox'] { accent-color: #80e5c2; width: 1rem; height: 1rem; }
  .builder .actions { margin: .8rem 0; }
  .item-form { display: grid; gap: .65rem; max-width: 52rem; }
  .item-form .form-pair, .review-grid { display: grid; gap: .75rem; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr)); }
  .item-form details > :is(label,div) { margin: .6rem 0; }
  .builder code { overflow-wrap: anywhere; }
  @media (prefers-reduced-motion: no-preference) {
    .builder .build-card { transition: background .14s ease, border-color .14s ease; }
    button.build-card:hover { background: #1c2d37; }
  }
</style>
