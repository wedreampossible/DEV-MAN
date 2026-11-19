<script lang="ts">
  import {
    type DiscProvider,
    type ScannedTool,
    type InventoryItem,
    type Evidence,
    type Result,
    type ActionItem,
    type ValidationProcedure,
    RULES,
    assess,
    summarize,
    discoveryEvidence,
    toolEvidence,
    inventoryEvidence,
    generateActionItem,
    getValidationProcedure
  } from './readiness';

  type Command =
    | 'builder_list_templates'
    | 'get_system_discovery'
    | 'scan_tools'
    | 'builder_list_inventory'
    | 'builder_list_plans'
    | 'builder_get_plan'
    | 'builder_set_task';

  type TemplateRequirement = {
    key: string;
    kind: string;
    name: string;
    description: string;
    quantity: number;
    optional: boolean;
    keywords: string[];
  };

  type TemplateTask = {
    phase: string;
    key: string;
    title: string;
    detail: string;
  };

  type Template = {
    id: string;
    version: number;
    name: string;
    category: string;
    summary: string;
    prerequisites: string[];
    requirements: TemplateRequirement[];
    tasks: TemplateTask[];
  };

  type DiscoveryReport = {
    providers: DiscProvider[];
    completed_at_utc_us: number;
  };

  type ScanDto = {
    system: { id: string; name: string };
    tools: ScannedTool[];
    execution_available: boolean;
  };

  type PlanSummary = {
    project_id: string;
    template_id: string;
    template_name: string;
    tasks_total: number;
    tasks_done: number;
  };

  type PlanRequirement = {
    id: number;
    key: string;
    status: 'confirmed' | 'possible' | 'missing' | 'incompatible';
    confirmed: string[];
    incompatible: string[];
  };

  type PlanTask = {
    id: number;
    key: string;
    phase: string;
    title: string;
    detail: string;
    completed_utc_us: number | null;
  };

  type PlanResponse = {
    summary: PlanSummary;
    prerequisites: string[];
    requirements: PlanRequirement[];
    tasks: PlanTask[];
  };

  function invoke<T>(command: Command, args: object = {}): Promise<T> {
    const api = (window as Window & { __TAURI__?: { core: { invoke: <R>(command: string, args: object) => Promise<R> } } }).__TAURI__;
    if (!api) return Promise.reject({ code: 'unavailable', message: 'Open DEV-MAN in the desktop application to evaluate project readiness.' });
    return api.core.invoke<T>(command, args);
  }

  function message(error: unknown): string {
    if (typeof error === 'object' && error !== null && 'message' in error) {
      const e = error as { code?: string; message: unknown };
      return `${e.code ? `${e.code}: ` : ''}${String(e.message)}`;
    }
    return String(error);
  }

  // State
  let templates = $state<Template[]>([]);
  let selectedTemplateId = $state<string>('podcast-streaming-studio');
  let loadingTemplates = $state(false);
  let templateError = $state('');

  let discoveryReport = $state<DiscoveryReport | null>(null);
  let discovering = $state(false);
  let discoveryError = $state('');

  let toolScan = $state<ScanDto | null>(null);
  let scanningTools = $state(false);
  let toolScanError = $state('');

  let inventory = $state<InventoryItem[]>([]);
  let loadingInventory = $state(false);
  let inventoryError = $state('');

  let plans = $state<PlanSummary[]>([]);
  let selectedPlanId = $state<string>('');
  let activePlan = $state<PlanResponse | null>(null);
  let loadingPlan = $state(false);
  let updatingTaskId = $state<number | null>(null);

  let showEvidenceDetails = $state(false);
  let showValidationProcedures = $state(false);
  let selectedCategoryFilter = $state<string>('ALL');

  // Selected template
  const currentTemplate = $derived(
    templates.find(t => t.id === selectedTemplateId) ?? null
  );

  // Filtered inventory views
  const activeInventory = $derived(
    inventory.filter(i => !i.retired)
  );
  const verifiedInventory = $derived(
    inventory.filter(i => !i.retired && i.identified && i.verification === 'verified')
  );

  // Combined evidence from 1) System Discovery, 2) Tool Scanner, 3) Component Inventory
  const combinedEvidence = $derived<Evidence[]>([
    ...(discoveryReport ? discoveryEvidence(discoveryReport.providers) : []),
    ...(toolScan ? toolEvidence(toolScan.tools) : []),
    ...inventoryEvidence(inventory)
  ]);

  // Evaluated requirements
  const evaluatedRequirements = $derived(
    currentTemplate?.requirements.map(req => {
      const rule = RULES[req.key];
      const result = assess(rule, combinedEvidence);
      const manualPlanReq = activePlan?.requirements.find(r => r.key === req.key);

      // Find matching inventory items for this requirement
      const matchingInventory = inventory.filter(i => {
        if (i.retired) return false;
        const hay = `${i.name} ${i.model} ${i.capabilities} ${i.notes}`.toLowerCase();
        return req.keywords.some(kw => hay.includes(kw.toLowerCase()));
      });

      const invAvailable = matchingInventory.length > 0;
      const invVerified = matchingInventory.some(i => i.identified && i.verification === 'verified');

      // Find matching builder task if available
      const matchingBuilderTask = currentTemplate?.tasks.find(t =>
        t.key.includes(req.key) || req.keywords.some(kw => t.title.toLowerCase().includes(kw) || t.detail.toLowerCase().includes(kw))
      );

      // Deterministic Action Item and Validation Procedure
      const actionItem = generateActionItem(
        req.key,
        req.name,
        !req.optional,
        result,
        invAvailable,
        invVerified,
        matchingBuilderTask?.key
      );

      const validationProcedure = getValidationProcedure(req.key);

      // System evidence matching
      const matchingSystemEvidence = result.sources.filter(s => !s.startsWith('Inventory:'));
      const matchingInventoryEvidence = result.sources.filter(s => s.startsWith('Inventory:'));

      // Recommended next action
      const nextAction = actionItem.title;

      return {
        req,
        essential: !req.optional,
        result,
        matchingInventory,
        matchingSystemEvidence,
        matchingInventoryEvidence,
        actionItem,
        validationProcedure,
        nextAction,
        manualStatus: manualPlanReq?.status,
        manualConfirmed: manualPlanReq?.confirmed.length ?? 0
      };
    }) ?? []
  );

  // Intelligent Action Plan Items prioritized: Critical > High > Medium > Low
  const priorityOrder = { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3 };
  const actionPlanItems = $derived(
    [...evaluatedRequirements.map(item => item.actionItem)].sort(
      (a, b) => priorityOrder[a.priority] - priorityOrder[b.priority]
    )
  );

  // Most relevant next action
  const nextRecommendedAction = $derived(
    actionPlanItems.find(a => a.priority === 'CRITICAL' || a.priority === 'HIGH') ?? actionPlanItems[0] ?? null
  );

  // Summary
  const readinessSummary = $derived(
    summarize(evaluatedRequirements.map(item => ({ essential: item.essential, result: item.result })))
  );

  // 1. WHAT I HAVE (Supported by evidence or possibly supported)
  const whatIHave = $derived(
    evaluatedRequirements.filter(
      item =>
        item.result.assessment === 'SUPPORTED_BY_EVIDENCE' ||
        item.result.assessment === 'POSSIBLY_SUPPORTED'
    )
  );

  // 2. WHAT I NEED (Missing or not detected, or incompatible)
  const whatINeed = $derived(
    evaluatedRequirements.filter(
      item =>
        item.result.assessment === 'MISSING_OR_NOT_DETECTED' ||
        item.result.assessment === 'INCOMPATIBLE'
    )
  );

  // 3. WHAT IS UNKNOWN (Unknown or needs validation)
  const whatIsUnknown = $derived(
    evaluatedRequirements.filter(
      item =>
        item.result.assessment === 'UNKNOWN' ||
        item.result.assessment === 'NEEDS_VALIDATION'
    )
  );

  async function loadTemplates() {
    loadingTemplates = true;
    templateError = '';
    try {
      templates = await invoke<Template[]>('builder_list_templates');
      if (templates.length > 0 && !templates.some(t => t.id === selectedTemplateId)) {
        selectedTemplateId = templates[0].id;
      }
    } catch (e) {
      templateError = message(e);
    } finally {
      loadingTemplates = false;
    }
  }

  async function loadInventory() {
    loadingInventory = true;
    inventoryError = '';
    try {
      inventory = await invoke<InventoryItem[]>('builder_list_inventory');
    } catch (e) {
      inventoryError = message(e);
    } finally {
      loadingInventory = false;
    }
  }

  async function loadPlans() {
    try {
      plans = await invoke<PlanSummary[]>('builder_list_plans');
    } catch {
      // Non-blocking
    }
  }

  async function selectPlan(projectId: string) {
    selectedPlanId = projectId;
    activePlan = null;
    if (!projectId) return;
    loadingPlan = true;
    try {
      activePlan = await invoke<PlanResponse | null>('builder_get_plan', {
        request: { project_id: projectId }
      });
      if (activePlan?.summary.template_id) {
        selectedTemplateId = activePlan.summary.template_id;
      }
    } catch {
      // Non-blocking
    } finally {
      loadingPlan = false;
    }
  }

  async function togglePlanTask(taskId: number, currentCompleted: boolean) {
    if (!selectedPlanId) return;
    updatingTaskId = taskId;
    try {
      await invoke<PlanTask>('builder_set_task', {
        request: {
          project_id: selectedPlanId,
          task_id: taskId,
          completed: !currentCompleted
        }
      });
      // Refresh plan
      await selectPlan(selectedPlanId);
    } catch (e) {
      alert(`Could not update task: ${message(e)}`);
    } finally {
      updatingTaskId = null;
    }
  }

  async function runDiscovery() {
    discovering = true;
    discoveryError = '';
    try {
      discoveryReport = await invoke<DiscoveryReport>('get_system_discovery');
    } catch (e) {
      discoveryError = message(e);
    } finally {
      discovering = false;
    }
  }

  async function runToolScan() {
    scanningTools = true;
    toolScanError = '';
    try {
      toolScan = await invoke<ScanDto>('scan_tools');
    } catch (e) {
      toolScanError = message(e);
    } finally {
      scanningTools = false;
    }
  }

  $effect(() => {
    loadTemplates();
    loadInventory();
    loadPlans();
  });
</script>

<div class="readiness-root">
  <div class="header">
    <div class="eyebrow">PROJECT COMMAND CENTER — ALPHA 0.5</div>
    <h1>Project Command Center</h1>
    <p class="subtitle">
      Intelligent setup, validation, and guided engineering workflow.
      Select your project, evaluate detected computer capabilities and verified component inventory,
      and follow an actionable, prioritized preparation plan.
    </p>
  </div>

  <!-- STEP 1: Select Project & Active Plan -->
  <section class="card setup-card">
    <h2>1. Select Project</h2>
    <div class="setup-controls">
      <div class="control-group">
        <label for="template-select">Project Template:</label>
        <select
          id="template-select"
          bind:value={selectedTemplateId}
          disabled={loadingTemplates}
        >
          {#each templates as t}
            <option value={t.id}>{t.name} ({t.category})</option>
          {/each}
        </select>
      </div>

      <div class="control-group">
        <label for="plan-select">Active Builder Project Instance:</label>
        <select
          id="plan-select"
          value={selectedPlanId}
          onchange={(e) => selectPlan(e.currentTarget.value)}
        >
          <option value="">-- Template Evaluation Only (No active plan) --</option>
          {#each plans as p}
            <option value={p.project_id}>
              {p.template_name} ({p.tasks_done}/{p.tasks_total} tasks) [{p.project_id.slice(0, 8)}]
            </option>
          {/each}
        </select>
      </div>
    </div>

    {#if templateError}
      <div class="error-banner">{templateError}</div>
    {/if}

    {#if currentTemplate}
      <div class="template-summary">
        <p><strong>Goal:</strong> {currentTemplate.summary}</p>
        <div class="prereqs">
          <strong>Prerequisites:</strong>
          <ul>
            {#each currentTemplate.prerequisites as p}
              <li>{p}</li>
            {/each}
          </ul>
        </div>
      </div>
    {/if}
  </section>

  <!-- STEP 2: Gather Evidence (System Discovery + Tools + Inventory Status) -->
  <section class="card discovery-card">
    <h2>2. System Capabilities & Inventory Status</h2>
    <p class="info-text">
      Discovery is user-initiated, local, and read-only.
      Component Inventory is loaded safely from Builder storage. Retired or unverified items are never automatically confirmed.
    </p>

    <div class="action-buttons">
      <button
        class="action-btn primary"
        onclick={runDiscovery}
        disabled={discovering}
      >
        {discovering ? 'Analyzing System...' : discoveryReport ? 'Re-analyze Hardware' : 'Analyze System Hardware'}
      </button>

      <button
        class="action-btn secondary"
        onclick={runToolScan}
        disabled={scanningTools}
      >
        {scanningTools ? 'Scanning Tools...' : toolScan ? 'Re-scan Development Tools' : 'Scan Development Tools (PATH)'}
      </button>

      <button
        class="action-btn tertiary"
        onclick={loadInventory}
        disabled={loadingInventory}
      >
        {loadingInventory ? 'Refreshing...' : 'Refresh Inventory'}
      </button>
    </div>

    {#if discoveryError}
      <div class="error-banner">Hardware Discovery: {discoveryError}</div>
    {/if}
    {#if toolScanError}
      <div class="error-banner">Tool Scan: {toolScanError}</div>
    {/if}
    {#if inventoryError}
      <div class="error-banner">Inventory: {inventoryError}</div>
    {/if}

    <div class="evidence-status-bar">
      <span>
        Hardware:
        <strong>{discoveryReport ? `${discoveryReport.providers.length} providers observed` : 'Not run'}</strong>
      </span>
      <span>•</span>
      <span>
        Tools:
        <strong>{toolScan ? `${toolScan.tools.filter(t => t.installed).length} detected` : 'Not run'}</strong>
      </span>
      <span>•</span>
      <span>
        Owned Inventory:
        <strong>{activeInventory.length} active ({verifiedInventory.length} verified)</strong>
      </span>
      <span>•</span>
      <span>
        Total Evidence Items:
        <strong>{combinedEvidence.length}</strong>
      </span>
    </div>
  </section>

  <!-- STEP 3: Mission Overview & Verdict -->
  {#if currentTemplate}
    <section class="card mission-card">
      <div class="mission-header">
        <div>
          <h2>Mission Overview</h2>
          <span class="template-badge">{currentTemplate.name}</span>
          {#if activePlan}
            <span class="plan-badge">Active Plan Linked ({activePlan.summary.project_id.slice(0, 8)})</span>
          {/if}
        </div>
        <div class="verdict-container">
          <span class="verdict-label">Readiness Verdict:</span>
          <span class="verdict-tag {readinessSummary.verdict.toLowerCase()}">
            {#if readinessSummary.verdict === 'ALL_ESSENTIALS_SUPPORTED_BY_EVIDENCE'}
              ALL ESSENTIALS SUPPORTED BY EVIDENCE
            {:else if readinessSummary.verdict === 'GAPS_FOUND'}
              GAPS OR MISSING ESSENTIALS FOUND
            {:else}
              VERIFICATION PENDING (NOT READY)
            {/if}
          </span>
        </div>
      </div>

      <div class="counts-bar">
        <span class="count-pill supported">
          Supported: {readinessSummary.counts['SUPPORTED_BY_EVIDENCE'] ?? 0}
        </span>
        <span class="count-pill possible">
          Possible: {readinessSummary.counts['POSSIBLY_SUPPORTED'] ?? 0}
        </span>
        <span class="count-pill validation">
          Needs Validation: {readinessSummary.counts['NEEDS_VALIDATION'] ?? 0}
        </span>
        <span class="count-pill unknown">
          Unknown: {readinessSummary.counts['UNKNOWN'] ?? 0}
        </span>
        <span class="count-pill missing">
          Missing / Not Detected: {readinessSummary.counts['MISSING_OR_NOT_DETECTED'] ?? 0}
        </span>
        {#if (readinessSummary.counts['INCOMPATIBLE'] ?? 0) > 0}
          <span class="count-pill incompatible">
            Incompatible: {readinessSummary.counts['INCOMPATIBLE']}
          </span>
        {/if}
      </div>
      <p class="verdict-note">
        * "Supported by evidence" combines system hardware observations, tool scans, and verified inventory items.
        It does not guarantee project success. Manual verification is always recommended.
      </p>
    </section>

    <!-- STEP 4: Beginner-Friendly Overview (WHAT I HAVE / WHAT I NEED / WHAT IS UNKNOWN) -->
    <div class="three-col-grid">
      <!-- WHAT I HAVE -->
      <section class="card category-card have-card">
        <div class="category-header">
          <h2>WHAT I HAVE</h2>
          <span class="category-badge have">{whatIHave.length}</span>
        </div>
        <p class="category-desc">Requirements confirmed or suggested by local system evidence or verified inventory.</p>
        {#if whatIHave.length === 0}
          <p class="empty-text">No confirmed capabilities yet. Run hardware discovery or tool scan above.</p>
        {:else}
          <ul class="item-list">
            {#each whatIHave as item}
              <li class="item-entry">
                <div class="item-head">
                  <strong>{item.req.name}</strong>
                  <span class="status-badge {item.result.assessment.toLowerCase()}">
                    {item.result.assessment === 'SUPPORTED_BY_EVIDENCE' ? 'Confirmed' : 'Possible'}
                  </span>
                </div>
                <div class="item-reason">{item.result.reasons[0] ?? ''}</div>
              </li>
            {/each}
          </ul>
        {/if}
      </section>

      <!-- WHAT I NEED -->
      <section class="card category-card need-card">
        <div class="category-header">
          <h2>WHAT I NEED</h2>
          <span class="category-badge need">{whatINeed.length}</span>
        </div>
        <p class="category-desc">Requirements missing from detected paths, below thresholds, or incompatible.</p>
        {#if whatINeed.length === 0}
          <p class="empty-text">No missing items detected. All checked prerequisites are present.</p>
        {:else}
          <ul class="item-list">
            {#each whatINeed as item}
              <li class="item-entry {item.essential ? 'essential-gap' : ''}">
                <div class="item-head">
                  <strong>{item.req.name}</strong>
                  <span class="prio-tag {item.essential ? 'essential' : 'optional'}">
                    {item.essential ? 'Essential' : 'Optional'}
                  </span>
                </div>
                <div class="item-reason">{item.result.reasons[0] ?? 'Not detected.'}</div>
              </li>
            {/each}
          </ul>
        {/if}
      </section>

      <!-- WHAT IS UNKNOWN -->
      <section class="card category-card unknown-card">
        <div class="category-header">
          <h2>WHAT IS UNKNOWN</h2>
          <span class="category-badge unknown">{whatIsUnknown.length}</span>
        </div>
        <p class="category-desc">Physical hardware, audio/video gear, or unverified inventory requiring inspection.</p>
        {#if whatIsUnknown.length === 0}
          <p class="empty-text">All requirements have automated evidence.</p>
        {:else}
          <ul class="item-list">
            {#each whatIsUnknown as item}
              <li class="item-entry">
                <div class="item-head">
                  <strong>{item.req.name}</strong>
                  <span class="kind-tag {item.req.kind}">{item.req.kind}</span>
                </div>
                <div class="item-reason">{item.result.reasons[0] ?? 'Requires physical inspection or manual verification.'}</div>
              </li>
            {/each}
          </ul>
        {/if}
      </section>
    </div>

    <!-- STEP 5: Intelligent Action Plan Engine (Phase B & E) -->
    <section class="card action-plan-card">
      <div class="action-plan-header">
        <div>
          <h2>Intelligent Action Plan ({actionPlanItems.length} Actions)</h2>
          <p class="section-subtitle">
            Prioritized preparation steps based on real hardware evidence, scanned tools, and inventory.
          </p>
        </div>
        {#if nextRecommendedAction}
          <div class="next-action-spotlight">
            <span class="spotlight-label">NEXT RECOMMENDED ACTION:</span>
            <span class="spotlight-title">{nextRecommendedAction.title}</span>
            <span class="prio-pill {nextRecommendedAction.priority.toLowerCase()}">{nextRecommendedAction.priority}</span>
          </div>
        {/if}
      </div>

      <div class="filter-pills">
        <button
          class="filter-pill"
          class:active={selectedCategoryFilter === 'ALL'}
          onclick={() => selectedCategoryFilter = 'ALL'}
        >
          All ({actionPlanItems.length})
        </button>
        <button
          class="filter-pill"
          class:active={selectedCategoryFilter === 'CRITICAL'}
          onclick={() => selectedCategoryFilter = 'CRITICAL'}
        >
          Critical ({actionPlanItems.filter(a => a.priority === 'CRITICAL').length})
        </button>
        <button
          class="filter-pill"
          class:active={selectedCategoryFilter === 'HIGH'}
          onclick={() => selectedCategoryFilter = 'HIGH'}
        >
          High ({actionPlanItems.filter(a => a.priority === 'HIGH').length})
        </button>
        <button
          class="filter-pill"
          class:active={selectedCategoryFilter === 'VERIFY'}
          onclick={() => selectedCategoryFilter = 'VERIFY'}
        >
          Verify / Test ({actionPlanItems.filter(a => a.category === 'VERIFY' || a.category === 'TEST').length})
        </button>
        <button
          class="filter-pill"
          class:active={selectedCategoryFilter === 'ACQUIRE'}
          onclick={() => selectedCategoryFilter = 'ACQUIRE'}
        >
          Acquire ({actionPlanItems.filter(a => a.category === 'ACQUIRE').length})
        </button>
      </div>

      <div class="action-items-grid">
        {#each actionPlanItems.filter(a => {
          if (selectedCategoryFilter === 'ALL') return true;
          if (selectedCategoryFilter === 'CRITICAL') return a.priority === 'CRITICAL';
          if (selectedCategoryFilter === 'HIGH') return a.priority === 'HIGH';
          if (selectedCategoryFilter === 'VERIFY') return a.category === 'VERIFY' || a.category === 'TEST';
          if (selectedCategoryFilter === 'ACQUIRE') return a.category === 'ACQUIRE';
          return true;
        }) as action}
          <div class="action-card {action.priority.toLowerCase()}">
            <div class="action-card-top">
              <span class="category-tag {action.category.toLowerCase()}">{action.category.replace(/_/g, ' ')}</span>
              <span class="prio-tag {action.priority.toLowerCase()}">{action.priority}</span>
            </div>
            <h3 class="action-title">{action.title}</h3>
            <p class="action-explanation">{action.explanation}</p>

            <div class="action-meta">
              {#if action.builder_task_key}
                <div class="action-task-link">
                  <span>Linked Builder Task: <strong>{action.builder_task_key}</strong></span>
                </div>
              {/if}
              {#if action.missing_evidence.length > 0}
                <div class="action-missing">
                  <span>Missing Evidence: <em>{action.missing_evidence.join(', ')}</em></span>
                </div>
              {/if}
            </div>

            <div class="action-procedure-box">
              <span class="proc-heading">Suggested Verification Procedure:</span>
              <ol class="proc-steps">
                {#each action.validation_procedure as step}
                  <li>{step}</li>
                {/each}
              </ol>
              <div class="proc-expected">
                <strong>Expected Result:</strong> {action.expected_result}
              </div>
            </div>
          </div>
        {/each}
      </div>
    </section>

    <!-- STEP 6: Guided Validation Workflow (Phase C) -->
    <section class="card validation-workflow-card">
      <div class="validation-header">
        <div>
          <h2>Guided Validation Checklist</h2>
          <p class="section-subtitle">
            How to verify each project requirement and prove it is satisfied before treating it as complete.
          </p>
        </div>
        <button
          class="toggle-btn"
          onclick={() => showValidationProcedures = !showValidationProcedures}
        >
          {showValidationProcedures ? 'Collapse Procedures' : 'Expand All Procedures'}
        </button>
      </div>

      {#if showValidationProcedures}
        <div class="validation-procedures-list">
          {#each evaluatedRequirements as item}
            <div class="validation-item-card">
              <div class="val-head">
                <div class="val-title-row">
                  <strong>{item.req.name}</strong>
                  <span class="kind-tag {item.req.kind}">{item.req.kind}</span>
                  <span class="prio-tag {item.essential ? 'essential' : 'optional'}">
                    {item.essential ? 'Essential' : 'Optional'}
                  </span>
                </div>
                <span class="assessment-badge {item.result.assessment.toLowerCase()}">
                  {item.result.assessment.replace(/_/g, ' ')}
                </span>
              </div>

              <div class="val-body">
                <div class="val-col">
                  <span class="val-subhead">CURRENT EVIDENCE:</span>
                  {#if item.result.sources.length > 0}
                    <ul class="val-evidence-list">
                      {#each item.result.sources as src}
                        <li>{src}</li>
                      {/each}
                    </ul>
                  {:else}
                    <p class="val-none">No automated evidence collected.</p>
                  {/if}
                  <p class="val-reasons">{item.result.reasons[0] ?? ''}</p>
                </div>

                <div class="val-col procedure-col">
                  <span class="val-subhead">VALIDATION PROCEDURE:</span>
                  <ol class="val-steps-list">
                    {#each item.validationProcedure.steps as step}
                      <li>{step}</li>
                    {/each}
                  </ol>
                  <div class="val-result-box">
                    <strong>Expected Result:</strong> {item.validationProcedure.expected_result}
                  </div>
                </div>
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </section>

    <!-- STEP 7: Unified Requirement Matrix -->
    <section class="card matrix-card">
      <h2>Unified Requirement Matrix ({evaluatedRequirements.length} Requirements)</h2>
      <p class="matrix-desc">
        REQUIREMENT | DETECTED SYSTEM EVIDENCE | OWNED INVENTORY | ASSESSMENT | NEXT ACTION
      </p>
      <div class="table-container">
        <table class="matrix-table">
          <thead>
            <tr>
              <th>Requirement</th>
              <th>Detected System Evidence</th>
              <th>Owned Inventory</th>
              <th>Assessment</th>
              {#if activePlan}
                <th>Builder Plan</th>
              {/if}
              <th>Next Action</th>
            </tr>
          </thead>
          <tbody>
            {#each evaluatedRequirements as item}
              <tr class="matrix-row {item.result.assessment.toLowerCase()}">
                <td class="req-cell">
                  <div class="req-name-row">
                    <strong>{item.req.name}</strong>
                    <span class="prio-tag {item.essential ? 'essential' : 'optional'}">
                      {item.essential ? 'Essential' : 'Optional'}
                    </span>
                  </div>
                  <span class="req-desc">{item.req.description}</span>
                </td>

                <!-- DETECTED SYSTEM EVIDENCE -->
                <td class="evidence-cell">
                  {#if item.matchingSystemEvidence.length > 0}
                    <ul class="mini-list">
                      {#each item.matchingSystemEvidence as src}
                        <li>{src}</li>
                      {/each}
                    </ul>
                  {:else}
                    <span class="muted-text">No system evidence</span>
                  {/if}
                </td>

                <!-- OWNED INVENTORY -->
                <td class="inventory-cell">
                  {#if item.matchingInventory.length > 0}
                    <ul class="mini-list">
                      {#each item.matchingInventory as inv}
                        <li class="inv-item {inv.verification}">
                          <strong>{inv.name}</strong>
                          <span class="inv-meta">
                            Qty: {inv.quantity} • {inv.verification}
                            {#if !inv.identified}• unidentified{/if}
                          </span>
                        </li>
                      {/each}
                    </ul>
                  {:else}
                    <span class="muted-text">None recorded</span>
                  {/if}
                </td>

                <!-- ASSESSMENT -->
                <td>
                  <span class="assessment-badge {item.result.assessment.toLowerCase()}">
                    {item.result.assessment.replace(/_/g, ' ')}
                  </span>
                  <div class="reason-note">{item.result.reasons[0] ?? ''}</div>
                </td>

                <!-- BUILDER PLAN STATUS -->
                {#if activePlan}
                  <td>
                    {#if item.manualStatus}
                      <span class="manual-badge {item.manualStatus}">
                        {item.manualStatus.toUpperCase()}
                        {#if item.manualConfirmed > 0}
                          ({item.manualConfirmed})
                        {/if}
                      </span>
                    {:else}
                      <span class="manual-badge unlinked">—</span>
                    {/if}
                  </td>
                {/if}

                <!-- NEXT ACTION -->
                <td class="action-cell">
                  <span>{item.nextAction}</span>
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </section>

    <!-- STEP 7: Active Project Checklist (If Plan is Linked) -->
    {#if activePlan}
      <section class="card checklist-card">
        <div class="checklist-header">
          <h2>Active Project Checklist ({activePlan.summary.tasks_done}/{activePlan.summary.tasks_total} Completed)</h2>
          <div class="progress-bar-container">
            <div
              class="progress-bar-fill"
              style="width: {activePlan.summary.tasks_total > 0 ? (activePlan.summary.tasks_done / activePlan.summary.tasks_total) * 100 : 0}%;"
            ></div>
          </div>
        </div>

        <ul class="tasks-list">
          {#each activePlan.tasks as task}
            <li class="task-item {task.completed_utc_us ? 'completed' : ''}">
              <label class="task-label">
                <input
                  type="checkbox"
                  checked={task.completed_utc_us !== null}
                  disabled={updatingTaskId === task.id}
                  onchange={() => togglePlanTask(task.id, task.completed_utc_us !== null)}
                />
                <div class="task-info">
                  <div class="task-title-row">
                    <span class="task-phase">{task.phase}</span>
                    <strong>{task.title}</strong>
                    {#if task.completed_utc_us}
                      <span class="completed-tag">Done</span>
                    {/if}
                  </div>
                  <p class="task-detail">{task.detail}</p>
                </div>
              </label>
            </li>
          {/each}
        </ul>
      </section>
    {/if}

    <!-- STEP 8: Expandable Evidence Details -->
    <section class="card evidence-card">
      <div class="evidence-header">
        <h2>Evidence Details ({combinedEvidence.length} Observations)</h2>
        <button
          class="toggle-btn"
          onclick={() => (showEvidenceDetails = !showEvidenceDetails)}
        >
          {showEvidenceDetails ? 'Hide Details' : 'Show Details'}
        </button>
      </div>

      {#if showEvidenceDetails}
        <div class="evidence-content">
          {#if combinedEvidence.length === 0}
            <p class="empty-text">No evidence collected. Use the buttons in Step 2 to gather data.</p>
          {:else}
            <div class="evidence-grid">
              {#each combinedEvidence as ev}
                <div class="evidence-pill">
                  <span class="ev-cap">{ev.capability}</span>
                  <span class="ev-state {ev.state}">{ev.state}</span>
                  {#if ev.value !== undefined}
                    <span class="ev-val">val: {ev.value}</span>
                  {/if}
                  {#if ev.version}
                    <span class="ev-ver">v: {ev.version}</span>
                  {/if}
                  <span class="ev-src">{ev.source}</span>
                </div>
              {/each}
            </div>
          {/if}
        </div>
      {/if}
    </section>
  {/if}
</div>

<style>
  .readiness-root {
    padding: 24px;
    max-width: 1200px;
    margin: 0 auto;
    color: #e8eef7;
    font-family: inherit;
  }

  .header {
    margin-bottom: 24px;
  }
  .eyebrow {
    font-size: 0.75rem;
    font-weight: 700;
    letter-spacing: 0.1em;
    color: #65e7cf;
    margin-bottom: 6px;
  }
  h1 {
    font-size: 1.8rem;
    margin: 0 0 8px;
    color: #ffffff;
  }
  .subtitle {
    color: #9fb2c9;
    font-size: 0.95rem;
    line-height: 1.5;
    margin: 0;
  }

  .card {
    background: #10151e;
    border: 1px solid #2a3646;
    border-radius: 10px;
    padding: 20px;
    margin-bottom: 20px;
  }
  .card h2 {
    font-size: 1.15rem;
    margin: 0 0 14px;
    color: #e8eef7;
  }

  .setup-controls {
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
    margin-bottom: 14px;
  }
  .control-group {
    display: flex;
    flex-direction: column;
    gap: 6px;
    flex: 1;
    min-width: 280px;
  }
  .control-group label {
    font-size: 0.85rem;
    color: #9fb2c9;
    font-weight: 600;
  }
  select {
    background: #171f2b;
    border: 1px solid #3d4f66;
    border-radius: 6px;
    color: #e8eef7;
    padding: 10px 12px;
    font-size: 0.95rem;
    font-family: inherit;
  }
  select:focus {
    outline: none;
    border-color: #65e7cf;
  }

  .template-summary {
    background: #171f2b;
    border-radius: 8px;
    padding: 14px 18px;
    margin-top: 10px;
    font-size: 0.9rem;
    color: #c4cedc;
  }
  .prereqs {
    margin-top: 10px;
  }
  .prereqs ul {
    margin: 6px 0 0 20px;
    padding: 0;
  }
  .prereqs li {
    margin-bottom: 4px;
  }

  .info-text {
    color: #9fb2c9;
    font-size: 0.9rem;
    margin: 0 0 14px;
  }
  .action-buttons {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    margin-bottom: 14px;
  }
  .action-btn {
    border-radius: 8px;
    padding: 10px 20px;
    font-size: 0.9rem;
    font-weight: 600;
    font-family: inherit;
    cursor: pointer;
    transition: background 0.15s ease;
  }
  .action-btn.primary {
    background: #65e7cf;
    color: #0b1016;
    border: none;
  }
  .action-btn.primary:hover:not(:disabled) {
    background: #7ff0da;
  }
  .action-btn.secondary {
    background: transparent;
    color: #65e7cf;
    border: 1px solid #65e7cf;
  }
  .action-btn.secondary:hover:not(:disabled) {
    background: rgba(101, 231, 207, 0.1);
  }
  .action-btn.tertiary {
    background: transparent;
    color: #85c2ff;
    border: 1px solid #85c2ff;
  }
  .action-btn.tertiary:hover:not(:disabled) {
    background: rgba(133, 194, 255, 0.1);
  }
  .action-btn:disabled {
    opacity: 0.5;
    cursor: wait;
  }

  .error-banner {
    background: rgba(255, 139, 139, 0.15);
    border: 1px solid #ff8b8b;
    color: #ff8b8b;
    border-radius: 6px;
    padding: 10px 14px;
    font-size: 0.88rem;
    margin-bottom: 12px;
  }

  .evidence-status-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
    font-size: 0.85rem;
    color: #9fb2c9;
    padding-top: 8px;
    border-top: 1px solid #222d3d;
  }
  .evidence-status-bar strong {
    color: #e8eef7;
  }

  .mission-header {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
    margin-bottom: 16px;
  }
  .template-badge {
    display: inline-block;
    background: #171f2b;
    border: 1px solid #3d4f66;
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 0.8rem;
    color: #65e7cf;
    margin-right: 8px;
  }
  .plan-badge {
    display: inline-block;
    background: #1a2838;
    border: 1px solid #4a6c94;
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 0.8rem;
    color: #85c2ff;
  }
  .verdict-container {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 6px;
  }
  .verdict-label {
    font-size: 0.75rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #9fb2c9;
  }
  .verdict-tag {
    font-size: 0.85rem;
    font-weight: 700;
    padding: 6px 14px;
    border-radius: 6px;
    letter-spacing: 0.05em;
  }
  .verdict-tag.all_essentials_supported_by_evidence {
    background: rgba(101, 231, 207, 0.2);
    color: #65e7cf;
    border: 1px solid #65e7cf;
  }
  .verdict-tag.gaps_found {
    background: rgba(255, 139, 139, 0.2);
    color: #ff8b8b;
    border: 1px solid #ff8b8b;
  }
  .verdict-tag.not_verified {
    background: rgba(231, 200, 101, 0.2);
    color: #e7c865;
    border: 1px solid #e7c865;
  }

  .counts-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin: 14px 0 8px;
  }
  .count-pill {
    font-size: 0.78rem;
    padding: 3px 10px;
    border-radius: 999px;
    border: 1px solid #3d4f66;
    background: #171f2b;
  }
  .count-pill.supported { color: #65e7cf; border-color: rgba(101, 231, 207, 0.5); }
  .count-pill.possible { color: #85c2ff; border-color: rgba(133, 194, 255, 0.5); }
  .count-pill.validation { color: #e7c865; border-color: rgba(231, 200, 101, 0.5); }
  .count-pill.unknown { color: #9fb2c9; border-color: #52637a; }
  .count-pill.missing { color: #ff8b8b; border-color: rgba(255, 139, 139, 0.5); }
  .count-pill.incompatible { color: #ff5252; border-color: #ff5252; }

  .verdict-note {
    font-size: 0.8rem;
    color: #7b8eac;
    margin: 8px 0 0;
  }

  /* Three Column Grid: WHAT I HAVE / WHAT I NEED / WHAT IS UNKNOWN */
  .three-col-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
    gap: 16px;
    margin-bottom: 20px;
  }
  .category-card {
    display: flex;
    flex-direction: column;
  }
  .category-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 8px;
  }
  .category-header h2 {
    margin: 0;
    font-size: 1.05rem;
    letter-spacing: 0.05em;
  }
  .have-card .category-header h2 { color: #65e7cf; }
  .need-card .category-header h2 { color: #ff8b8b; }
  .unknown-card .category-header h2 { color: #e7c865; }

  .category-badge {
    font-size: 0.75rem;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 999px;
  }
  .category-badge.have { background: rgba(101, 231, 207, 0.2); color: #65e7cf; }
  .category-badge.need { background: rgba(255, 139, 139, 0.2); color: #ff8b8b; }
  .category-badge.unknown { background: rgba(231, 200, 101, 0.2); color: #e7c865; }

  .category-desc {
    font-size: 0.8rem;
    color: #9fb2c9;
    margin: 0 0 12px;
    line-height: 1.4;
  }

  .item-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
    flex: 1;
  }
  .item-entry {
    background: #171f2b;
    border-radius: 6px;
    padding: 10px 12px;
    font-size: 0.88rem;
    border: 1px solid #222d3d;
  }
  .item-entry.essential-gap {
    border-left: 3px solid #ff8b8b;
  }
  .item-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 4px;
  }
  .item-head strong {
    color: #ffffff;
    font-size: 0.9rem;
  }
  .item-reason {
    font-size: 0.8rem;
    color: #c4cedc;
    line-height: 1.35;
  }

  .status-badge {
    font-size: 0.7rem;
    font-weight: 600;
    padding: 2px 6px;
    border-radius: 4px;
    text-transform: uppercase;
  }
  .status-badge.supported_by_evidence { background: rgba(101, 231, 207, 0.2); color: #65e7cf; }
  .status-badge.possibly_supported { background: rgba(133, 194, 255, 0.2); color: #85c2ff; }

  /* Action Plan Engine Styles (Phase B) */
  .action-plan-header, .validation-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    flex-wrap: wrap;
    gap: 16px;
    margin-bottom: 16px;
  }
  .section-subtitle {
    font-size: 0.85rem;
    color: #9fb2c9;
    margin: 4px 0 0;
  }
  .next-action-spotlight {
    background: #172433;
    border: 1px solid #3d5a7d;
    border-radius: 8px;
    padding: 10px 16px;
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }
  .spotlight-label {
    font-size: 0.72rem;
    font-weight: 700;
    color: #65e7cf;
    letter-spacing: 0.08em;
  }
  .spotlight-title {
    font-size: 0.9rem;
    font-weight: 700;
    color: #ffffff;
  }
  .prio-pill {
    font-size: 0.7rem;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 999px;
    text-transform: uppercase;
  }
  .prio-pill.critical { background: #521c21; color: #ff8b8b; }
  .prio-pill.high { background: #4a3418; color: #e7c865; }
  .prio-pill.medium { background: #1f364d; color: #85c2ff; }
  .prio-pill.low { background: #1a3830; color: #65e7cf; }

  .filter-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 16px;
  }
  .filter-pill {
    background: #171f2b;
    border: 1px solid #3d4f66;
    border-radius: 6px;
    color: #9fb2c9;
    padding: 6px 14px;
    font-size: 0.8rem;
    cursor: pointer;
  }
  .filter-pill.active {
    background: #2a3a4e;
    color: #65e7cf;
    border-color: #65e7cf;
    font-weight: 600;
  }

  .action-items-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
    gap: 16px;
  }
  .action-card {
    background: #141b24;
    border: 1px solid #2a3646;
    border-radius: 8px;
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .action-card.critical { border-left: 4px solid #ff8b8b; }
  .action-card.high { border-left: 4px solid #e7c865; }
  .action-card.medium { border-left: 4px solid #85c2ff; }
  .action-card.low { border-left: 4px solid #65e7cf; }

  .action-card-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .category-tag {
    font-size: 0.72rem;
    padding: 2px 8px;
    border-radius: 4px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  .category-tag.ready_to_continue { background: rgba(101, 231, 207, 0.2); color: #65e7cf; }
  .category-tag.verify { background: rgba(133, 194, 255, 0.2); color: #85c2ff; }
  .category-tag.identify { background: rgba(231, 200, 101, 0.2); color: #e7c865; }
  .category-tag.acquire { background: rgba(255, 139, 139, 0.2); color: #ff8b8b; }
  .category-tag.test { background: rgba(186, 147, 255, 0.2); color: #ba93ff; }
  .category-tag.blocked { background: rgba(255, 82, 82, 0.25); color: #ff5252; }

  .action-title {
    font-size: 1rem;
    color: #ffffff;
    margin: 0;
  }
  .action-explanation {
    font-size: 0.85rem;
    color: #c4cedc;
    line-height: 1.4;
    margin: 0;
  }
  .action-meta {
    font-size: 0.78rem;
    color: #9fb2c9;
  }
  .action-meta strong { color: #e8eef7; }
  .action-meta em { color: #ff8b8b; font-style: normal; }

  .action-procedure-box {
    background: #171f2b;
    border-radius: 6px;
    padding: 10px 12px;
    font-size: 0.8rem;
    border: 1px solid #222d3d;
  }
  .proc-heading {
    display: block;
    font-weight: 700;
    color: #65e7cf;
    margin-bottom: 6px;
    font-size: 0.75rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  .proc-steps {
    margin: 0 0 8px;
    padding-left: 18px;
    color: #c4cedc;
  }
  .proc-steps li {
    margin-bottom: 4px;
    line-height: 1.35;
  }
  .proc-expected {
    font-size: 0.78rem;
    color: #9fb2c9;
    border-top: 1px dashed #2a3646;
    padding-top: 6px;
  }
  .proc-expected strong {
    color: #85c2ff;
  }

  /* Validation Workflow Styles (Phase C) */
  .validation-procedures-list {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .validation-item-card {
    background: #141b24;
    border: 1px solid #2a3646;
    border-radius: 8px;
    padding: 14px 16px;
  }
  .val-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 12px;
    border-bottom: 1px solid #202b3a;
    padding-bottom: 8px;
  }
  .val-title-row {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .val-title-row strong {
    font-size: 0.95rem;
    color: #ffffff;
  }
  .val-body {
    display: grid;
    grid-template-columns: 1fr 2fr;
    gap: 16px;
  }
  @media (max-width: 800px) {
    .val-body {
      grid-template-columns: 1fr;
    }
  }
  .val-subhead {
    display: block;
    font-size: 0.72rem;
    font-weight: 700;
    color: #85c2ff;
    letter-spacing: 0.06em;
    margin-bottom: 6px;
  }
  .val-evidence-list {
    list-style: none;
    margin: 0;
    padding: 0;
    font-size: 0.78rem;
    color: #c4cedc;
  }
  .val-evidence-list li {
    margin-bottom: 4px;
  }
  .val-none {
    font-size: 0.78rem;
    color: #64748b;
    font-style: italic;
    margin: 0;
  }
  .val-reasons {
    font-size: 0.78rem;
    color: #9fb2c9;
    margin: 6px 0 0;
    line-height: 1.35;
  }
  .val-steps-list {
    margin: 0 0 8px;
    padding-left: 18px;
    font-size: 0.8rem;
    color: #c4cedc;
  }
  .val-steps-list li {
    margin-bottom: 4px;
    line-height: 1.35;
  }
  .val-result-box {
    background: #171f2b;
    border-radius: 4px;
    padding: 6px 10px;
    font-size: 0.78rem;
    color: #9fb2c9;
  }
  .val-result-box strong {
    color: #65e7cf;
  }

  .steps-list {
    margin: 0;
    padding-left: 20px;
    color: #c4cedc;
    font-size: 0.9rem;
  }
  .steps-list li {
    margin-bottom: 10px;
    line-height: 1.4;
  }
  .steps-list strong {
    color: #ffffff;
  }

  /* Matrix table styles */
  .matrix-desc {
    font-size: 0.78rem;
    color: #85c2ff;
    letter-spacing: 0.06em;
    margin: 0 0 12px;
  }
  .table-container {
    overflow-x: auto;
  }
  .matrix-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.88rem;
    text-align: left;
  }
  .matrix-table th {
    padding: 10px 12px;
    background: #171f2b;
    color: #9fb2c9;
    font-size: 0.78rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    border-bottom: 1px solid #2a3646;
  }
  .matrix-table td {
    padding: 12px;
    border-bottom: 1px solid #1e2837;
    vertical-align: top;
  }
  .matrix-row:hover {
    background: rgba(255, 255, 255, 0.02);
  }

  .req-cell strong {
    display: block;
    color: #ffffff;
    margin-bottom: 2px;
  }
  .req-name-row {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 4px;
  }
  .req-desc {
    font-size: 0.8rem;
    color: #9fb2c9;
  }

  .mini-list {
    list-style: none;
    margin: 0;
    padding: 0;
    font-size: 0.78rem;
  }
  .mini-list li {
    margin-bottom: 4px;
    line-height: 1.3;
  }
  .inv-item {
    background: #171f2b;
    padding: 4px 6px;
    border-radius: 4px;
    border: 1px solid #2a3646;
  }
  .inv-item.verified {
    border-color: #3b5b54;
  }
  .inv-meta {
    display: block;
    font-size: 0.72rem;
    color: #9fb2c9;
  }
  .muted-text {
    color: #64748b;
    font-size: 0.78rem;
    font-style: italic;
  }

  .kind-tag, .prio-tag {
    font-size: 0.72rem;
    padding: 2px 8px;
    border-radius: 4px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  .kind-tag.hardware { background: #263345; color: #a5b7cf; }
  .kind-tag.software { background: #1e3338; color: #65e7cf; }
  .prio-tag.essential { background: #38252a; color: #ff9b9b; }
  .prio-tag.optional { background: #222d3d; color: #9fb2c9; }

  .assessment-badge {
    display: inline-block;
    padding: 4px 10px;
    border-radius: 4px;
    font-size: 0.75rem;
    font-weight: 700;
    letter-spacing: 0.05em;
    white-space: nowrap;
  }
  .assessment-badge.supported_by_evidence { background: rgba(101, 231, 207, 0.15); color: #65e7cf; border: 1px solid #65e7cf; }
  .assessment-badge.possibly_supported { background: rgba(133, 194, 255, 0.15); color: #85c2ff; border: 1px solid #85c2ff; }
  .assessment-badge.needs_validation { background: rgba(231, 200, 101, 0.15); color: #e7c865; border: 1px solid #e7c865; }
  .assessment-badge.unknown { background: #1c2431; color: #9fb2c9; border: 1px solid #52637a; }
  .assessment-badge.missing_or_not_detected { background: rgba(255, 139, 139, 0.15); color: #ff8b8b; border: 1px solid #ff8b8b; }
  .assessment-badge.incompatible { background: rgba(255, 82, 82, 0.2); color: #ff5252; border: 1px solid #ff5252; }

  .reason-note {
    font-size: 0.76rem;
    color: #9fb2c9;
    margin-top: 4px;
    line-height: 1.3;
  }
  .action-cell {
    font-size: 0.82rem;
    color: #e8eef7;
  }

  .manual-badge {
    font-size: 0.72rem;
    padding: 2px 6px;
    border-radius: 4px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }
  .manual-badge.confirmed { background: rgba(101, 231, 207, 0.2); color: #65e7cf; }
  .manual-badge.possible { background: rgba(231, 200, 101, 0.2); color: #e7c865; }
  .manual-badge.missing { background: rgba(255, 139, 139, 0.2); color: #ff8b8b; }
  .manual-badge.incompatible { background: rgba(255, 82, 82, 0.25); color: #ff5252; }
  .manual-badge.unlinked { color: #52637a; }

  /* Checklist Card */
  .checklist-header {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin-bottom: 16px;
  }
  .progress-bar-container {
    width: 200px;
    height: 8px;
    background: #171f2b;
    border-radius: 999px;
    overflow: hidden;
    border: 1px solid #2a3646;
  }
  .progress-bar-fill {
    height: 100%;
    background: #65e7cf;
    transition: width 0.2s ease;
  }
  .tasks-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .task-item {
    background: #171f2b;
    border: 1px solid #2a3646;
    border-radius: 6px;
    padding: 10px 14px;
    transition: background 0.15s ease;
  }
  .task-item.completed {
    border-color: #2e443f;
    background: rgba(101, 231, 207, 0.03);
  }
  .task-label {
    display: flex;
    align-items: flex-start;
    gap: 12px;
    cursor: pointer;
  }
  .task-label input[type="checkbox"] {
    margin-top: 4px;
    cursor: pointer;
    accent-color: #65e7cf;
    width: 16px;
    height: 16px;
  }
  .task-info {
    flex: 1;
  }
  .task-title-row {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 2px;
  }
  .task-phase {
    font-size: 0.72rem;
    padding: 1px 6px;
    border-radius: 3px;
    background: #243040;
    color: #9fb2c9;
    text-transform: uppercase;
  }
  .completed-tag {
    font-size: 0.72rem;
    color: #65e7cf;
    font-weight: 600;
  }
  .task-detail {
    font-size: 0.82rem;
    color: #9fb2c9;
    margin: 2px 0 0;
  }

  .empty-text {
    color: #7b8eac;
    font-size: 0.88rem;
    font-style: italic;
    margin: 0;
  }

  .evidence-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .toggle-btn {
    background: #171f2b;
    border: 1px solid #3d4f66;
    border-radius: 4px;
    color: #65e7cf;
    padding: 6px 12px;
    font-size: 0.8rem;
    cursor: pointer;
  }
  .toggle-btn:hover {
    background: #202b3c;
  }
  .evidence-content {
    margin-top: 14px;
  }
  .evidence-grid {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .evidence-pill {
    background: #171f2b;
    border: 1px solid #2a3646;
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 0.78rem;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }
  .ev-cap {
    font-weight: 700;
    color: #ffffff;
  }
  .ev-state {
    font-size: 0.68rem;
    padding: 1px 6px;
    border-radius: 3px;
    text-transform: uppercase;
  }
  .ev-state.detected { background: rgba(101, 231, 207, 0.2); color: #65e7cf; }
  .ev-state.not_detected { background: rgba(255, 139, 139, 0.2); color: #ff8b8b; }
  .ev-state.incompatible { background: rgba(255, 82, 82, 0.2); color: #ff5252; }
  .ev-val, .ev-ver {
    color: #e7c865;
  }
  .ev-src {
    color: #7b8eac;
    font-size: 0.72rem;
  }
</style>
