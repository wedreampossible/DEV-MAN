<script lang="ts">
  import { onMount } from 'svelte';
  let { onBuild }: { onBuild?: () => void } = $props();
  import {
    type DiscProvider,
    type ScannedTool,
    type InventoryItem,
    type Evidence,
    type Assessment,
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

  let loadingPlans = $state(true);
  let plansError = $state('');
  let planError = $state('');
  let planGeneration = 0;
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
    ...inventoryEvidence(activeInventory.filter(item => item.quantity > 0))
  ]);

  // Evaluated requirements
  const evaluatedRequirements = $derived(
    currentTemplate?.requirements.map(req => {
      const rule = RULES[req.key];
      const result = assess(rule, combinedEvidence);
      const manualPlanReq = activePlan?.requirements.find(r => r.key === req.key);

      // Find matching inventory items for this requirement
      const matchingInventory = inventory.filter(i => {
        if (i.retired || i.kind !== req.kind || i.quantity < 1) return false;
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

      return {
        req,
        essential: !req.optional,
        result,
        matchingInventory,
        actionItem,
        validationProcedure,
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
      inventory = await invoke<InventoryItem[]>('builder_list_inventory', { request: { include_retired: false } });
    } catch (e) {
      inventoryError = message(e);
    } finally {
      loadingInventory = false;
    }
  }

  async function loadPlans() {
    loadingPlans = true;
    plansError = '';
    try { plans = await invoke<PlanSummary[]>('builder_list_plans'); }
    catch (error) { plansError = message(error); }
    finally { loadingPlans = false; }
  }

  async function selectPlan(projectId: string) {
    const generation = ++planGeneration;
    selectedPlanId = projectId;
    activePlan = null;
    planError = '';
    loadingPlan = Boolean(projectId);
    if (!projectId) return;
    try {
      const reply = await invoke<PlanResponse | null>('builder_get_plan', { request: { project_id: projectId } });
      if (generation !== planGeneration) return;
      if (!reply) { planError = 'This plan is unavailable. Select another project.'; return; }
      activePlan = reply;
      selectedTemplateId = reply.summary.template_id;
    } catch (error) {
      if (generation === planGeneration) planError = message(error);
    } finally {
      if (generation === planGeneration) loadingPlan = false;
    }
  }

  function chooseProject(value: string) {
    if (value.startsWith('plan:')) { void selectPlan(value.slice(5)); }
    else { void selectPlan(''); selectedTemplateId = value.slice(9); }
    selectedCategoryFilter = 'ALL';
  }

  async function togglePlanTask(taskId: number, completed: boolean) {
    if (!selectedPlanId || updatingTaskId !== null) return;
    const projectId = selectedPlanId;
    updatingTaskId = taskId;
    planError = '';
    try {
      await invoke<PlanTask>('builder_set_task', { request: { project_id: projectId, task_id: taskId, completed: !completed } });
      if (selectedPlanId === projectId) await selectPlan(projectId);
      await loadPlans();
    } catch (error) {
      if (selectedPlanId === projectId) planError = message(error);
    } finally { updatingTaskId = null; }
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

  onMount(() => {
    loadTemplates();
    loadInventory();
    loadPlans();
  });
  const assessmentLabels: Record<Assessment,string> = {
    SUPPORTED_BY_EVIDENCE: 'Supported', POSSIBLY_SUPPORTED: 'Possible match',
    UNKNOWN: 'Unchecked', NEEDS_VALIDATION: 'Needs a test', INCOMPATIBLE: 'Incompatible',
    MISSING_OR_NOT_DETECTED: 'Missing or undetected'
  };
  const filterLabels = { ALL: 'All actions', CRITICAL: 'Critical', HIGH: 'High priority', VERIFY: 'Checks and tests', ACQUIRE: 'Parts to find' };
  const visibleActions = $derived(actionPlanItems.filter(action => {
    if (selectedCategoryFilter === 'VERIFY') return ['VERIFY','TEST'].includes(action.category);
    if (selectedCategoryFilter === 'ACQUIRE') return action.category === 'ACQUIRE';
    return selectedCategoryFilter === 'ALL' || action.priority === selectedCategoryFilter;
  }));
</script>

<section class="readiness">
  <header class="intro">
    <h1>Project checkup</h1>
    <p>Choose a project to check what you have, see what needs a test, and pick your next task.</p>
  </header>

  <section class="project-picker panel">
    <div>
      <label for="project-choice">Project to check</label>
      <select id="project-choice" value={selectedPlanId ? 'plan:' + selectedPlanId : 'template:' + selectedTemplateId}
        disabled={loadingTemplates && loadingPlans} onchange={(e) => chooseProject(e.currentTarget.value)}>
        {#if plans.length}
          <optgroup label="Saved project plans">
            {#each plans as plan (plan.project_id)}
              <option value={'plan:' + plan.project_id}>{plan.template_name} · {plan.tasks_done}/{plan.tasks_total} tasks · {plan.project_id.slice(0,8)}</option>
            {/each}
          </optgroup>
        {/if}
        <optgroup label="Preview a template">
          {#each templates as template (template.id)}
            <option value={'template:' + template.id}>{template.name} · template</option>
          {/each}
        </optgroup>
      </select>
      {#if !loadingPlans && !plansError && !plans.length}
        <p>You can explore a template now. Create a plan to save your task checklist.</p>
      {/if}
    </div>
    {#if onBuild}<button class="primary" onclick={onBuild}>Create a project plan</button>{/if}
  </section>
  {#if templateError}<p class="problem" role="alert">{templateError} <button onclick={loadTemplates}>Retry templates</button></p>{/if}
  {#if plansError}<p class="problem" role="alert">{plansError} <button onclick={loadPlans}>Retry project list</button></p>{/if}
  {#if planError}<p class="problem" role="alert">{planError} <button onclick={() => selectPlan(selectedPlanId)}>Reload plan</button></p>{/if}
  {#if loadingPlan}<p role="status">Opening your plan…</p>{/if}

  {#if currentTemplate && (!selectedPlanId || activePlan)}
    <section class="panel">
      <div class="section-head">
        <h2>{currentTemplate.name}</h2>
        <span class="status">{readinessSummary.verdict === 'GAPS_FOUND' ? 'Gaps found' : readinessSummary.verdict === 'ALL_ESSENTIALS_SUPPORTED_BY_EVIDENCE' ? 'Essentials supported' : 'Checks pending'}</span>
      </div>
      <p>{currentTemplate.summary}</p>
      {#if currentTemplate.prerequisites.length}
        <details><summary>Before you start</summary><ul>{#each currentTemplate.prerequisites as prerequisite}<li>{prerequisite}</li>{/each}</ul></details>
      {/if}
      <div class="checks">
        <div><strong>Hardware</strong><span>{discoveryReport ? 'Checked on this computer' : 'Ready to check'}</span>
          <button onclick={runDiscovery} disabled={discovering}>{discovering ? 'Checking…' : discoveryReport ? 'Check hardware again' : 'Check hardware'}</button></div>
        <div><strong>Development tools</strong><span>{toolScan ? toolScan.tools.filter(t => t.installed).length + ' found' : 'Ready to check'}</span>
          <button onclick={runToolScan} disabled={scanningTools}>{scanningTools ? 'Checking…' : toolScan ? 'Check tools again' : 'Check installed tools'}</button></div>
        <div><strong>Your inventory</strong><span>{loadingInventory ? 'Loading…' : inventoryError ? 'Unavailable' : activeInventory.length + ' active items · ' + verifiedInventory.length + ' verified'}</span>
          <button onclick={loadInventory} disabled={loadingInventory}>Refresh inventory</button></div>
      </div>
      <small>Hardware and tool checks run locally when you choose them.</small>
      {#if discoveryError}<p role="alert" class="problem">{discoveryError}</p>{/if}
      {#if toolScanError}<p role="alert" class="problem">{toolScanError}</p>{/if}
      {#if inventoryError}<p role="alert" class="problem">{inventoryError}</p>{/if}
    </section>

    {#if activePlan}
      <section class="panel">
        <div class="section-head"><h2>Your project checklist</h2><span>{activePlan.summary.tasks_done} of {activePlan.summary.tasks_total} complete</span></div>
        {#each activePlan.tasks as task (task.id)}
          <label class="task"><input type="checkbox" checked={task.completed_utc_us !== null} disabled={updatingTaskId !== null} onchange={() => togglePlanTask(task.id, task.completed_utc_us !== null)} />
            <span><strong>{task.title}</strong><small>{task.phase} · {task.detail}</small></span></label>
        {/each}
      </section>
    {/if}

    {#if nextRecommendedAction}
      <section class="next panel">
        <h2>Suggested next step</h2><h3>{nextRecommendedAction.title}</h3>
        <p>{nextRecommendedAction.explanation}</p>
        <details><summary>How to check it</summary>
          <ol>{#each nextRecommendedAction.validation_procedure as step}<li>{step}</li>{/each}</ol>
          <p><strong>What to look for</strong> · {nextRecommendedAction.expected_result}</p>
        </details>
      </section>
    {/if}

    <section class="panel">
      <h2>What this project needs</h2>
      <div class="summary-counts"><span><b>{whatIHave.length}</b> supported or possible</span><span><b>{whatINeed.length}</b> gaps</span><span><b>{whatIsUnknown.length}</b> to check</span></div>
      {#each evaluatedRequirements as item (item.req.key)}
        <details class="requirement">
          <summary><strong>{item.req.name}</strong> <span>{assessmentLabels[item.result.assessment]}</span></summary>
          <p>{item.req.description}</p>
          <p>{item.req.quantity} needed · {item.essential ? 'Essential' : 'Optional'} · {item.req.kind}</p>
          <h3>Why this result?</h3><ul>{#each item.result.reasons as reason}<li>{reason}</li>{/each}</ul>
          {#if item.result.sources.length}<ul>{#each item.result.sources as source}<li>{source}</li>{/each}</ul>{/if}
          {#if item.matchingInventory.length}
            <h3>Possible inventory matches</h3><ul>{#each item.matchingInventory as inv}<li>{inv.name} · {inv.quantity} in stock · {inv.verification}{inv.identified ? '' : ' · unidentified'}</li>{/each}</ul>
          {/if}
          {#if item.manualStatus}<p>Project Builder match · {item.manualStatus}{item.manualConfirmed ? ' (' + item.manualConfirmed + ' confirmed)' : ''}</p>{/if}
          <h3>How to verify</h3><ol>{#each item.validationProcedure.steps as step}<li>{step}</li>{/each}</ol>
          <p><strong>Expected result</strong> · {item.validationProcedure.expected_result}</p>
        </details>
      {/each}
    </section>

    <details class="panel">
      <summary><strong>All preparation actions</strong> <span>{actionPlanItems.length}</span></summary>
      <label for="priority">Show actions</label><select id="priority" bind:value={selectedCategoryFilter}>
        {#each Object.entries(filterLabels) as [value, label]}<option {value}>{label}</option>{/each}
      </select>
      {#each visibleActions as action}
        <details class="requirement">
          <summary><strong>{action.title}</strong> <span>{action.priority.toLowerCase()} priority</span></summary>
          <p>{action.explanation}</p>
          {#if action.builder_task_key}<p>Related task · {action.builder_task_key}</p>{/if}
          {#if action.missing_evidence.length}<p>Still to check · {action.missing_evidence.join(', ')}</p>{/if}
          <ol>{#each action.validation_procedure as step}<li>{step}</li>{/each}</ol>
          <p>Expected result · {action.expected_result}</p>
        </details>
      {:else}<p>There are no actions in this group.</p>{/each}
    </details>

    <details class="panel">
      <summary><strong>Discovery details</strong> <span>{combinedEvidence.length} observations</span></summary>
      {#each combinedEvidence as ev}
        <p class="evidence"><strong>{ev.capability}</strong> · {ev.state.replaceAll('_', ' ')}{ev.value !== undefined ? ' · ' + ev.value : ''}{ev.version ? ' · ' + ev.version : ''}<small>{ev.source}</small></p>
      {:else}<p>Run a hardware or tool check to see the observations here.</p>{/each}
      {#each discoveryReport?.providers ?? [] as provider}
        {#each provider.warnings as warning}<p>{provider.provider} · {warning}</p>{/each}
      {/each}
    </details>
  {:else if loadingTemplates}<p role="status">Loading project templates…</p>{/if}
</section>

<style>
  .readiness > header { display: block; color: #e6eef6; font-size: 1rem; letter-spacing: normal; }
  .readiness { display: grid; gap: 16px; max-width: 78rem; }
  .intro h1 { margin: 0; font-size: clamp(2rem, 4vw, 3.3rem); letter-spacing: -.045em; }
  .intro p, .panel p { color: #bfccda; line-height: 1.55; }
  .panel { padding: clamp(16px, 2vw, 25px); background: #151e2b; border: 1px solid #354454; border-radius: 15px; }
  .panel h2 { color: #eaf2fa; font-size: 1.25rem; margin: 0; }
  .panel h3 { margin: 1rem 0 .35rem; font-size: 1rem; }
  .section-head, .project-picker, .summary-counts { display: flex; justify-content: space-between; gap: 13px; align-items: center; flex-wrap: wrap; }
  .project-picker>div { flex: 1 1 270px; }
  .project-picker p { font-size: .9rem; margin-bottom: 0; }
  label { display: block; margin-bottom: .5rem; font-weight: 600; }
  select, button { font: inherit; padding: 8px 12px; border-radius: 7px; border: 1px solid #526476; }
  select { color: #e5edf4; background: #0d1721; max-width: 100%; }
  .project-picker select { width: 100%; }
  button { background: #1b3337; color: #a3f5df; cursor: pointer; }
  button.primary { background: #93e9d6; color: #0b2624; border-color: #93e9d6; font-weight: 650; }
  button:disabled { opacity: .65; }
  .checks { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%,180px),1fr)); gap: 12px; margin: 16px 0 10px; }
  .checks div { padding: 15px; background: #101923; border-radius: 9px; display: grid; gap: 6px; align-content: start; }
  .checks button { margin-top: 5px; justify-self: start; }
  .checks span, small, summary span, .section-head>span { color: #b5c2d4; font-size: .86rem; }
  .status { padding: 5px 11px; background: #252c42; border-radius: 20px; color: #d7cbff; }
  .next { border-left: 4px solid #a898e4; background: #1c2032; }
  .next h3 { font-size: 1.2rem; }
  details { overflow-wrap: anywhere; }
  summary { cursor: pointer; line-height: 1.6; }
  details[open]>summary { margin-bottom: .8rem; }
  summary span { margin-left: .5rem; }
  .requirement, .evidence, .task { border-top: 1px solid #334052; padding: .8rem 0; }
  .task { display: flex; gap: .8rem; align-items: start; margin: .7rem 0 0; }
  .task input { accent-color: #85dfc8; }
  .task small, .evidence small { display: block; margin-top: .22rem; font-weight: 400; }
  .summary-counts { justify-content: start; margin: .7rem 0; font-size: .9rem; }
  .summary-counts b { color: #a8e8dc; }
  .problem { color: #ffbfb5; }
</style>
