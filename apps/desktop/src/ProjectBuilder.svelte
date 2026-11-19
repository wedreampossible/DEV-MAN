<script lang="ts">
  import { onMount } from 'svelte';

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

  type Command =
    | 'builder_list_templates'
    | 'builder_list_plans'
    | 'builder_create_plan'
    | 'builder_get_plan'
    | 'builder_list_inventory'
    | 'builder_create_item'
    | 'builder_update_item'
    | 'builder_set_task'
    | 'builder_set_decision';

  function invoke<T>(command: Command, args: object = {}): Promise<T> {
    const api = (
      window as Window & {
        __TAURI__?: {
          core: { invoke: <R>(cmd: string, args: object) => Promise<R> };
        };
      }
    ).__TAURI__;
    if (!api) {
      return Promise.reject({
        code: 'unavailable',
        message: 'Open DEV-MAN in the desktop application to use Project Builder.',
      });
    }
    return api.core.invoke<T>(command, args);
  }

  function message(error: unknown): string {
    if (typeof error === 'object' && error !== null && 'message' in error) {
      const e = error as { code?: string; message: unknown };
      return `${e.code ? `${e.code}: ` : ''}${String(e.message)}`;
    }
    return String(error);
  }

  function time(micros: number): string {
    return new Date(micros / 1000).toLocaleString();
  }

  // --- State ---
  let activeTab = $state<'projects' | 'inventory' | 'templates'>('projects');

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
  const reviewedFieldKeys = ['kind', 'name', 'manufacturer', 'model', 'quantity', 'verification', 'identified', 'capabilities', 'notes'] as const;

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
      if (templates.length > 0 && !selectedTemplateId) {
        selectedTemplateId = templates[0].id;
      }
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
    creatingPlan = true;
    createPlanError = '';
    createSuccessMessage = '';
    try {
      const newPlan = await invoke<PlanResponse>('builder_create_plan', {
        request: { template_id: templateId }
      });
      createSuccessMessage = `Project created successfully! (ID: ${newPlan.summary.project_id.slice(0, 8)}…)`;
      await loadPlans();
      await openPlan(newPlan.summary.project_id);
      activeTab = 'projects';
    } catch (e) {
      createPlanError = message(e);
    } finally {
      creatingPlan = false;
    }
  }

  async function openPlan(projectId: string) {
    activePlanId = projectId;
    activePlan = null;
    planDetailError = '';
    loadingPlanDetail = true;
    try {
      const plan = await invoke<PlanResponse | null>('builder_get_plan', {
        request: { project_id: projectId }
      });
      if (plan) {
        activePlan = plan;
      } else {
        planDetailError = 'Project plan not found.';
      }
    } catch (e) {
      planDetailError = message(e);
    } finally {
      loadingPlanDetail = false;
    }
  }

  async function toggleTask(taskId: number, currentCompleted: boolean) {
    if (!activePlanId) return;
    updatingTaskId = taskId;
    try {
      await invoke<PlanTaskResponse>('builder_set_task', {
        request: {
          project_id: activePlanId,
          task_id: taskId,
          completed: !currentCompleted
        }
      });
      await loadPlans();
      await openPlan(activePlanId);
    } catch (e) {
      planDetailError = message(e);
    } finally {
      updatingTaskId = null;
    }
  }

  async function setDecision(requirementId: number, itemId: string, decision: 'confirmed' | 'incompatible' | null) {
    if (!activePlanId) return;
    decisionError = '';
    try {
      await invoke<void>('builder_set_decision', {
        request: {
          project_id: activePlanId,
          requirement_id: requirementId,
          item_id: itemId,
          decision
        }
      });
      await openPlan(activePlanId);
    } catch (e) {
      decisionError = message(e);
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
    showItemForm = true;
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
    showItemForm = true;
  }

  async function saveItem(e: SubmitEvent) {
    e.preventDefault();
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
        itemFormSuccess = `Updated ${formName} successfully!`;
      } else {
        await invoke<ItemResponse>('builder_create_item', {
          request: { item: fields }
        });
        itemFormSuccess = `Added ${formName} to inventory!`;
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
    void loadTemplates();
    void loadPlans();
    void loadInventory();
  });
</script>

<section class="hero">
  <div class="eyebrow">MODULE 02 / ALPHA 0.2</div>
  <h1>Project Builder</h1>
  <p>
    Browse templates, create projects, manage owned inventory, match hardware/software
    requirements, and track build checklists.
  </p>
  <div class="badge">ALPHA 0.2 — PROJECT BUILDER</div>
</section>

<!-- Sub-Navigation Bar -->
<nav class="builder-nav" aria-label="Project Builder tabs">
  <button
    type="button"
    class:nav-active={activeTab === 'projects'}
    onclick={() => (activeTab = 'projects')}
  >
    Projects & Active Plan ({plans.length})
  </button>
  <button
    type="button"
    class:nav-active={activeTab === 'inventory'}
    onclick={() => (activeTab = 'inventory')}
  >
    Component Inventory ({inventory.length})
  </button>
  <button
    type="button"
    class:nav-active={activeTab === 'templates'}
    onclick={() => (activeTab = 'templates')}
  >
    Template Library ({templates.length})
  </button>
</nav>

<!-- TAB 1: PROJECTS & ACTIVE PLAN -->
{#if activeTab === 'projects'}
  <!-- Active Plan Details (if open) -->
  {#if activePlanId || loadingPlanDetail || planDetailError}
    <article class="notice project-detail-container">
      <div class="project-actions" style="margin-top:0">
        <h2 class="heading" style="margin:0">Active Project Plan</h2>
        <button
          type="button"
          onclick={() => {
            activePlanId = null;
            activePlan = null;
            planDetailError = '';
          }}
        >
          Close Active View
        </button>
      </div>

      {#if loadingPlanDetail}
        <p>Loading project plan details…</p>
      {:else if planDetailError}
        <p class="project-error" role="alert">{planDetailError}</p>
      {:else if activePlan}
        <div class="active-plan-header">
          <div>
            <h3>{activePlan.summary.template_name}</h3>
            <small class="project-id">Project ID: {activePlan.summary.project_id}</small>
          </div>
          <div class="plan-meta">
            <span>Created: {time(activePlan.summary.created_utc_us)}</span>
            <span class="badge" style="margin-top:0">
              Progress: {activePlan.summary.tasks_done} / {activePlan.summary.tasks_total} Tasks Completed
            </span>
          </div>
        </div>

        <!-- Prerequisites -->
        {#if activePlan.prerequisites.length > 0}
          <h4 class="subheading">Prerequisites</h4>
          <ul>
            {#each activePlan.prerequisites as prereq}
              <li>{prereq}</li>
            {/each}
          </ul>
        {/if}

        <!-- Interactive Checklist & Tasks -->
        <h4 class="subheading">Checklist & Tasks ({activePlan.tasks.length})</h4>
        <div class="task-list">
          {#each activePlan.tasks as task}
            <div class="task-card" class:task-completed={task.completed_utc_us !== null}>
              <div class="module-title">
                <label class="task-toggle">
                  <input
                    type="checkbox"
                    checked={task.completed_utc_us !== null}
                    disabled={updatingTaskId === task.id}
                    onchange={() => toggleTask(task.id, task.completed_utc_us !== null)}
                  />
                  <strong>[{task.phase}] {task.title}</strong>
                </label>
                <span>{task.completed_utc_us !== null ? 'COMPLETED' : 'PENDING'}</span>
              </div>
              <p style="margin-left: 28px;">{task.detail}</p>
              {#if task.completed_utc_us !== null}
                <small style="margin-left: 28px;">Completed: {time(task.completed_utc_us)}</small>
              {/if}
            </div>
          {/each}
        </div>

        <!-- Requirements & Component Matching -->
        <h4 class="subheading" style="margin-top: 24px;">Requirements & Inventory Matching</h4>
        {#if decisionError}
          <p class="project-error" role="alert">{decisionError}</p>
        {/if}

        <div class="req-grid">
          {#each activePlan.requirements as req}
            <div class="req-card">
              <div class="module-title">
                <strong>{req.name} ({req.quantity}x)</strong>
                <span class="status-{req.status}">{req.status.toUpperCase()}</span>
              </div>
              <p><strong>Kind:</strong> {req.kind} | {req.description || 'No description'}</p>
              {#if req.keywords.length > 0}
                <small>Keywords: {req.keywords.join(', ')}</small>
              {/if}

              <!-- Inventory Match Options for this requirement -->
              <div class="matching-box">
                <strong style="font-size: 12px; color: #5de2c9;">Matching Inventory Items:</strong>

                {#each inventory.filter(inv => inv.kind === req.kind && !inv.retired) as invItem}
                  {@const link = req.links.find(l => l.item_id === invItem.id)}
                  {@const decision = link?.decision}

                  <div class="match-item-row" class:match-unidentified={!invItem.identified}>
                    <div class="match-info">
                      <strong>{invItem.name}</strong> ({invItem.manufacturer} {invItem.model})
                      <span class="badge-mini">{invItem.quantity}x</span>
                      {#if !invItem.identified}
                        <span class="tag-unidentified">UNIDENTIFIED</span>
                      {/if}
                      {#if invItem.verification === 'verified'}
                        <span class="tag-verified">VERIFIED</span>
                      {/if}
                    </div>

                    <div class="decision-buttons">
                      {#if decision === 'confirmed'}
                        <span class="status-confirmed">CONFIRMED</span>
                        <button
                          type="button"
                          class="btn-sm btn-clear"
                          onclick={() => setDecision(req.id, invItem.id, null)}
                        >
                          Clear
                        </button>
                      {:else if decision === 'incompatible'}
                        <span class="status-incompatible">INCOMPATIBLE</span>
                        <button
                          type="button"
                          class="btn-sm btn-clear"
                          onclick={() => setDecision(req.id, invItem.id, null)}
                        >
                          Clear
                        </button>
                      {:else}
                        <button
                          type="button"
                          class="btn-sm btn-confirm"
                          disabled={!invItem.identified}
                          title={!invItem.identified ? 'Unidentified items cannot be confirmed compatible' : 'Mark item confirmed compatible'}
                          onclick={() => setDecision(req.id, invItem.id, 'confirmed')}
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          class="btn-sm btn-incompatible"
                          onclick={() => setDecision(req.id, invItem.id, 'incompatible')}
                        >
                          Incompatible
                        </button>
                      {/if}
                    </div>
                  </div>
                {:else}
                  <p><small>No {req.kind} items currently in inventory.</small></p>
                {/each}
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </article>
  {/if}

  <!-- Saved Builder Projects List -->
  <section class="section-container">
    <div class="project-actions">
      <h2 class="heading">Saved Builder Projects</h2>
      <button
        type="button"
        disabled={loadingPlans}
        onclick={() => loadPlans()}
      >
        Refresh Projects
      </button>
    </div>

    {#if loadingPlans}
      <p>Loading saved projects…</p>
    {:else if plansError}
      <p class="project-error" role="alert">{plansError}</p>
    {:else if plans.length === 0}
      <article>
        <p>No saved builder projects yet. Switch to the Template Library tab to create your first project!</p>
      </article>
    {:else}
      <div class="plans-grid">
        {#each plans as plan}
          <button
            type="button"
            class="module-card plan-card"
            class:project-selected={activePlanId === plan.project_id}
            onclick={() => openPlan(plan.project_id)}
          >
            <div class="module-title">
              <strong>{plan.template_name}</strong>
              <span>{plan.tasks_done}/{plan.tasks_total} tasks</span>
            </div>
            <p class="project-id">ID: {plan.project_id.slice(0, 16)}…</p>
            <small>Created: {time(plan.created_utc_us)}</small>
          </button>
        {/each}
      </div>
    {/if}
  </section>
{/if}

<!-- TAB 2: COMPONENT INVENTORY -->
{#if activeTab === 'inventory'}
  <section class="section-container">
    <div class="project-actions">
      <h2 class="heading">Component & Software Inventory</h2>
      <button type="button" onclick={startCreateItem}>+ Add Inventory Item</button>
      <button type="button" disabled={loadingInventory} onclick={loadInventory}>Refresh Inventory</button>
      <label class="toggle-retired">
        <input
          type="checkbox"
          bind:checked={includeRetired}
          onchange={loadInventory}
        />
        Show Retired Items
      </label>
    </div>

    <!-- Inventory Form Modal / Inline Editor -->
    {#if showItemForm}
      <article class="notice form-card">
        <h3>{editingItem ? 'Edit Inventory Item' : 'Add New Inventory Item'}</h3>
        {#if itemFormError}
          <p class="project-error" role="alert">{itemFormError}</p>
        {/if}
        {#if itemFormSuccess}
          <p class="tool-ok" role="status">{itemFormSuccess}</p>
        {/if}

        <form onsubmit={saveItem} class="project-form">
          <div class="form-row">
            <label>
              <span class="field-title">
                Kind:
                <input
                  type="checkbox"
                  class="review-circle"
                  checked={reviewedFields.kind === true}
                  onchange={() => toggleReviewedField('kind')}
                  aria-label="Mark Kind field as reviewed"
                  title="Mark Kind field as reviewed"
                />
              </span>
              <select bind:value={formKind}>
                <option value="hardware">Hardware</option>
                <option value="software">Software</option>
              </select>
            </label>
            <label>
              <span class="field-title">
                Verification:
                <input
                  type="checkbox"
                  class="review-circle"
                  checked={reviewedFields.verification === true}
                  onchange={() => toggleReviewedField('verification')}
                  aria-label="Mark Verification field as reviewed"
                  title="Mark Verification field as reviewed"
                />
              </span>
              <select bind:value={formVerification}>
                <option value="unverified">Unverified</option>
                <option value="verified">Verified</option>
              </select>
            </label>
          </div>

          <div class="form-row">
            <label>
              <span class="field-title">
                Item Name *:
                <input
                  type="checkbox"
                  class="review-circle"
                  checked={reviewedFields.name === true}
                  onchange={() => toggleReviewedField('name')}
                  aria-label="Mark Item Name field as reviewed"
                  title="Mark Item Name field as reviewed"
                />
              </span>
              <input type="text" bind:value={formName} required placeholder="e.g. Raspberry Pi 4 Model B" />
            </label>
            <label>
              <span class="field-title">
                Manufacturer:
                <input
                  type="checkbox"
                  class="review-circle"
                  checked={reviewedFields.manufacturer === true}
                  onchange={() => toggleReviewedField('manufacturer')}
                  aria-label="Mark Manufacturer field as reviewed"
                  title="Mark Manufacturer field as reviewed"
                />
              </span>
              <input type="text" bind:value={formManufacturer} placeholder="e.g. Raspberry Pi Foundation" />
            </label>
          </div>

          <div class="form-row">
            <label>
              <span class="field-title">
                Model:
                <input
                  type="checkbox"
                  class="review-circle"
                  checked={reviewedFields.model === true}
                  onchange={() => toggleReviewedField('model')}
                  aria-label="Mark Model field as reviewed"
                  title="Mark Model field as reviewed"
                />
              </span>
              <input type="text" bind:value={formModel} placeholder="e.g. 4GB RAM" />
            </label>
            <label>
              <span class="field-title">
                Quantity:
                <input
                  type="checkbox"
                  class="review-circle"
                  checked={reviewedFields.quantity === true}
                  onchange={() => toggleReviewedField('quantity')}
                  aria-label="Mark Quantity field as reviewed"
                  title="Mark Quantity field as reviewed"
                />
              </span>
              <input type="number" min="0" max="1000000" bind:value={formQuantity} />
            </label>
          </div>

          <div class="form-row checkboxes-row">
            <label>
              <input type="checkbox" bind:checked={formIdentified} />
              Identified component (uncheck for unknown hardware)
              <input
                type="checkbox"
                class="review-circle"
                checked={reviewedFields.identified === true}
                onchange={() => toggleReviewedField('identified')}
                aria-label="Mark Identified field as reviewed"
                title="Mark Identified field as reviewed"
              />
            </label>
            {#if editingItem}
              <label>
                <input type="checkbox" bind:checked={formRetired} />
                Retired / Unavailable
              </label>
            {/if}
          </div>

          <label>
            <span class="field-title">
              Capabilities:
              <input
                type="checkbox"
                class="review-circle"
                checked={reviewedFields.capabilities === true}
                onchange={() => toggleReviewedField('capabilities')}
                aria-label="Mark Capabilities field as reviewed"
                title="Mark Capabilities field as reviewed"
              />
            </span>
            <input type="text" bind:value={formCapabilities} placeholder="e.g. Quad-core ARM Cortex-A72, Dual micro-HDMI" />
          </label>

          <label>
            <span class="field-title">
              Notes:
              <input
                type="checkbox"
                class="review-circle"
                checked={reviewedFields.notes === true}
                onchange={() => toggleReviewedField('notes')}
                aria-label="Mark Notes field as reviewed"
                title="Mark Notes field as reviewed"
              />
            </span>
            <textarea bind:value={formNotes} rows="3" placeholder="e.g. Located in Lab Drawer 2"></textarea>
          </label>

          <div class="form-buttons">
            <button type="submit" disabled={savingItem}>
              {savingItem ? 'Saving…' : editingItem ? 'Update Item' : 'Create Item'}
            </button>
            <button type="button" class="btn-cancel" onclick={() => (showItemForm = false)}>
              Cancel
            </button>
          </div>
        </form>
      </article>
    {/if}

    <!-- Inventory Filter -->
    <div class="filters-row" style="margin-top: 14px;">
      <input
        type="search"
        bind:value={inventorySearch}
        placeholder="Search inventory by name, manufacturer, capabilities..."
        aria-label="Search inventory"
      />
    </div>

    {#if loadingInventory}
      <p>Loading inventory records…</p>
    {:else if inventoryError}
      <p class="project-error" role="alert">{inventoryError}</p>
    {:else if filteredInventory.length === 0}
      <article>
        <p>No inventory items recorded yet. Click "+ Add Inventory Item" above to add your hardware or software!</p>
      </article>
    {:else}
      <div class="inventory-grid">
        {#each filteredInventory as item}
          <div class="module-card inv-card" class:inv-retired={item.retired}>
            <div class="module-title">
              <strong>{item.name}</strong>
              <div>
                <span class="kind-tag">{item.kind}</span>
                <span class="badge-mini">Rev {item.revision}</span>
              </div>
            </div>
            <p><strong>Make/Model:</strong> {item.manufacturer || '—'} {item.model ? `(${item.model})` : ''}</p>
            <p><strong>Quantity:</strong> {item.quantity} | <strong>Status:</strong> {item.verification.toUpperCase()}</p>

            <div class="inv-flags">
              {#if !item.identified}
                <span class="tag-unidentified">UNIDENTIFIED COMPONENT</span>
              {:else}
                <span class="tag-identified">IDENTIFIED</span>
              {/if}
              {#if item.retired}
                <span class="tag-retired">RETIRED</span>
              {/if}
            </div>

            {#if item.capabilities}
              <p><small><strong>Capabilities:</strong> {item.capabilities}</small></p>
            {/if}
            {#if item.notes}
              <p><small><strong>Notes:</strong> {item.notes}</small></p>
            {/if}

            <div class="inv-actions">
              <button type="button" class="btn-sm" onclick={() => startEditItem(item)}>Edit Item</button>
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </section>
{/if}

<!-- TAB 3: TEMPLATE LIBRARY -->
{#if activeTab === 'templates'}
  <section class="section-container">
    <div class="project-actions">
      <h2 class="heading">Project Template Library</h2>
      <button
        type="button"
        disabled={loadingTemplates}
        onclick={() => loadTemplates()}
      >
        Refresh Templates
      </button>
    </div>

    <!-- Search and Filters -->
    <div class="filters-row">
      <input
        type="search"
        bind:value={searchQuery}
        placeholder="Search templates, components, keywords..."
        aria-label="Search templates"
      />
      <div class="category-pills">
        {#each categories as cat}
          <button
            type="button"
            class:pill-active={selectedCategory === cat}
            onclick={() => (selectedCategory = cat)}
          >
            {cat}
          </button>
        {/each}
      </div>
    </div>

    {#if createSuccessMessage}
      <p class="tool-ok" role="status" style="margin-top: 10px">{createSuccessMessage}</p>
    {/if}
    {#if createPlanError}
      <p class="project-error" role="alert" style="margin-top: 10px">{createPlanError}</p>
    {/if}

    {#if loadingTemplates}
      <p>Loading templates from library…</p>
    {:else if templatesError}
      <p class="project-error" role="alert">{templatesError}</p>
    {:else if filteredTemplates.length === 0}
      <article>
        <p>No templates match your search filter.</p>
      </article>
    {:else}
      <div class="templates-layout">
        <!-- Left: Template Cards List -->
        <div class="templates-grid">
          {#each filteredTemplates as t}
            <button
              type="button"
              class="module-card template-card"
              class:project-selected={selectedTemplateId === t.id}
              onclick={() => (selectedTemplateId = t.id)}
            >
              <div class="module-title">
                <strong>{t.name}</strong>
                <span>{t.category}</span>
              </div>
              <p>{t.summary}</p>
              <div class="template-badges">
                <small>{t.requirements.length} Requirements</small>
                <small>·</small>
                <small>{t.tasks.length} Tasks</small>
              </div>
            </button>
          {/each}
        </div>

        <!-- Right: Selected Template Details & Create Action -->
        {#if selectedTemplate}
          <article class="template-detail-card">
            <div class="module-title">
              <h3>{selectedTemplate.name}</h3>
              <span class="badge" style="margin-top:0">{selectedTemplate.category}</span>
            </div>
            <p>{selectedTemplate.summary}</p>

            <div class="create-action-box">
              <button
                type="button"
                class="back-button"
                style="margin-top:0"
                disabled={creatingPlan}
                onclick={() => createProject(selectedTemplate!.id)}
              >
                {creatingPlan ? 'Creating Project…' : 'Create Project From Template'}
              </button>
            </div>

            <!-- Prerequisites -->
            {#if selectedTemplate.prerequisites.length > 0}
              <h4 class="subheading">Prerequisites</h4>
              <ul>
                {#each selectedTemplate.prerequisites as prereq}
                  <li>{prereq}</li>
                {/each}
              </ul>
            {/if}

            <!-- Requirements -->
            <h4 class="subheading">Hardware & Software Requirements ({selectedTemplate.requirements.length})</h4>
            <div class="req-list">
              {#each selectedTemplate.requirements as req}
                <div class="req-item">
                  <div class="module-title">
                    <strong>{req.name} ({req.quantity}x)</strong>
                    <span class="kind-tag">{req.kind}</span>
                  </div>
                  <p>{req.description}</p>
                  {#if req.keywords.length > 0}
                    <small>Search hints: {req.keywords.join(', ')}</small>
                  {/if}
                </div>
              {/each}
            </div>

            <!-- Tasks -->
            <h4 class="subheading">Build Tasks ({selectedTemplate.tasks.length})</h4>
            <div class="task-preview-list">
              {#each selectedTemplate.tasks as task}
                <div class="task-preview-item">
                  <strong>[{task.phase}] {task.title}</strong>
                  <p>{task.detail}</p>
                </div>
              {/each}
            </div>
          </article>
        {/if}
      </div>
    {/if}
  </section>
{/if}

<style>
  .builder-nav {
    display: flex;
    gap: 8px;
    border-bottom: 1px solid #283242;
    padding-bottom: 12px;
    margin-top: 20px;
  }
  .builder-nav button {
    background: #18212e;
    color: #9ba9bc;
    border: 1px solid #2a3648;
    border-radius: 6px;
    padding: 10px 16px;
    font-size: 13px;
    cursor: pointer;
  }
  .builder-nav button.nav-active {
    background: #183d3b;
    color: #65e7cf;
    border-color: #28635e;
    font-weight: 600;
  }
  .section-container {
    margin-top: 20px;
  }
  .filters-row {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    align-items: center;
    margin-bottom: 16px;
  }
  .filters-row input {
    background: #10151e;
    color: inherit;
    border: 1px solid #52637a;
    border-radius: 7px;
    padding: 10px 14px;
    font: inherit;
    min-width: 240px;
    flex: 1;
  }
  .category-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .category-pills button {
    background: #18212e;
    color: #8292a7;
    border: 1px solid #2a3648;
    border-radius: 5px;
    padding: 6px 12px;
    font-size: 12px;
    cursor: pointer;
  }
  .category-pills button.pill-active {
    background: #183d3b;
    color: #65e7cf;
    border-color: #28635e;
    font-weight: 600;
  }
  .plans-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
    gap: 12px;
  }
  .plan-card {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .templates-layout {
    display: grid;
    grid-template-columns: 340px minmax(0, 1fr);
    gap: 16px;
  }
  @media (max-width: 900px) {
    .templates-layout {
      grid-template-columns: 1fr;
    }
  }
  .templates-grid {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .template-card {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .template-badges {
    display: flex;
    gap: 6px;
    color: #8292a7;
    margin-top: 4px;
  }
  .template-detail-card {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .subheading {
    font-size: 14px;
    margin: 14px 0 6px;
    color: #5de2c9;
    border-bottom: 1px solid #283242;
    padding-bottom: 4px;
  }
  .create-action-box {
    margin: 8px 0;
  }
  .req-list, .task-preview-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .req-item, .task-preview-item {
    background: #10151e;
    border: 1px solid #253144;
    padding: 10px 12px;
    border-radius: 6px;
  }
  .req-item p, .task-preview-item p {
    margin: 4px 0 0;
    font-size: 12px;
  }
  .kind-tag {
    font-size: 10px;
    text-transform: uppercase;
    background: #253144;
    padding: 3px 6px;
    border-radius: 4px;
    color: #9ba9bc;
  }
  .badge-mini {
    font-size: 10px;
    background: #253144;
    padding: 2px 5px;
    border-radius: 4px;
    color: #ffd479;
    margin-left: 4px;
  }
  .project-detail-container {
    margin: 20px 0;
    border: 1px solid #28635e;
  }
  .active-plan-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    flex-wrap: wrap;
    gap: 12px;
    margin-bottom: 16px;
  }
  .plan-meta {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 4px;
  }
  .req-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
    gap: 12px;
  }
  .req-card {
    background: #10151e;
    border: 1px solid #253144;
    padding: 12px;
    border-radius: 6px;
  }
  .task-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .task-card {
    background: #10151e;
    border: 1px solid #253144;
    padding: 12px;
    border-radius: 6px;
  }
  .task-toggle {
    display: flex;
    align-items: center;
    gap: 8px;
    cursor: pointer;
  }
  .task-completed {
    border-left: 3px solid #21c7a8;
  }
  .status-confirmed { color: #65e7cf; background: #183d3b; padding: 2px 6px; border-radius: 3px; font-size: 10px; }
  .status-possible { color: #ffd479; background: #3c3218; padding: 2px 6px; border-radius: 3px; font-size: 10px; }
  .status-missing { color: #9ba9bc; background: #253144; padding: 2px 6px; border-radius: 3px; font-size: 10px; }
  .status-incompatible { color: #ffb3a7; background: #3d1c18; padding: 2px 6px; border-radius: 3px; font-size: 10px; }

  /* Inventory & Matching Styles */
  .matching-box {
    margin-top: 10px;
    background: #161e29;
    border: 1px solid #222d3e;
    padding: 10px;
    border-radius: 6px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .match-item-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    background: #0f151f;
    padding: 6px 8px;
    border-radius: 4px;
    border: 1px solid #1c2738;
  }
  .match-unidentified {
    border-color: #604c32;
  }
  .match-info {
    font-size: 12px;
  }
  .decision-buttons {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .btn-sm {
    background: #202e3e;
    color: #c4cedc;
    border: 1px solid #33445b;
    padding: 4px 8px;
    font-size: 11px;
    border-radius: 4px;
    cursor: pointer;
  }
  .btn-confirm {
    background: #183d3b;
    color: #65e7cf;
    border-color: #28635e;
  }
  .btn-incompatible {
    background: #3d1c18;
    color: #ffb3a7;
    border-color: #60322d;
  }
  .btn-clear {
    background: #253144;
    color: #9ba9bc;
  }
  .toggle-retired {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    color: #9ba9bc;
    margin-left: auto;
  }
  .inventory-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
    gap: 12px;
  }
  .inv-card {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .inv-retired {
    opacity: 0.6;
    border-style: dashed;
  }
  .inv-flags {
    display: flex;
    gap: 6px;
    margin: 4px 0;
  }
  .tag-unidentified {
    font-size: 10px;
    background: #4d3319;
    color: #ffc478;
    padding: 2px 6px;
    border-radius: 3px;
  }
  .tag-identified {
    font-size: 10px;
    background: #193834;
    color: #5de2c9;
    padding: 2px 6px;
    border-radius: 3px;
  }
  .tag-verified {
    font-size: 10px;
    background: #183d3b;
    color: #65e7cf;
    padding: 2px 6px;
    border-radius: 3px;
  }
  .tag-retired {
    font-size: 10px;
    background: #362222;
    color: #ff9999;
    padding: 2px 6px;
    border-radius: 3px;
  }
  .inv-actions {
    margin-top: 8px;
    display: flex;
    justify-content: flex-end;
  }

  /* Form Styles */
  .form-card {
    margin: 14px 0;
    border: 1px solid #28635e;
    background: #151d28;
  }
  .form-row {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    margin-bottom: 10px;
  }
  .field-title {
    display: inline-flex;
    align-items: center;
    gap: 8px;
  }
  /* Review circle: selectors out-rank the generic `.project-form input` rule in app.css */
  .project-form input.review-circle {
    appearance: none;
    -webkit-appearance: none;
    box-sizing: border-box;
    flex: 0 0 auto;
    order: -1;
    width: 16px;
    height: 16px;
    min-width: 16px;
    max-width: 16px;
    min-height: 16px;
    max-height: 16px;
    padding: 0;
    margin: 0;
    border: 1px solid #52637a;
    border-radius: 50%;
    background: #10151e;
    cursor: pointer;
    display: inline-grid;
    place-content: center;
    color-scheme: dark;
  }
  .project-form input.review-circle::before {
    content: '';
    width: 8px;
    height: 8px;
    transform: scale(0);
    transition: transform 90ms ease;
    clip-path: polygon(14% 44%, 0 65%, 50% 100%, 100% 16%, 80% 0%, 43% 62%);
    background: #65e7cf;
  }
  .project-form input.review-circle:checked::before {
    transform: scale(1);
  }
  .project-form input.review-circle:focus-visible {
    outline: 2px solid #65e7cf;
    outline-offset: 2px;
  }
  .project-form input.review-circle:hover {
    border-color: #65e7cf;
  }
  .form-row label {
    flex: 1;
  }
  .checkboxes-row {
    align-items: center;
  }
  .project-form select,
  .project-form textarea {
    background: #10151e;
    color: #e2e8f0;
    border: 1px solid #52637a;
    border-radius: 7px;
    padding: 10px;
    font: inherit;
    width: 100%;
    margin-top: 4px;
    color-scheme: dark;
  }
  .project-form select option {
    background: #10151e;
    color: #e2e8f0;
  }
  .project-form select:disabled,
  .project-form input:disabled,
  .project-form textarea:disabled {
    opacity: 0.55;
    cursor: not-allowed;
  }
  .project-form select:focus-visible,
  .project-form input:focus-visible,
  .project-form textarea:focus-visible {
    outline: 2px solid #65e7cf;
    outline-offset: 1px;
  }
  .form-buttons {
    display: flex;
    gap: 10px;
    margin-top: 14px;
  }
  .btn-cancel {
    background: #253144;
    color: #9ba9bc;
    border: 1px solid #384961;
    border-radius: 7px;
    padding: 11px 18px;
    cursor: pointer;
  }
</style>
