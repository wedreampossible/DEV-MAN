<script lang="ts">
  import { onMount } from 'svelte';
  import './stock.css';
  import { invoke, message } from './builderClient';

  type StockItem = { id: string; name: string; quantity: number; kind: string; retired: boolean };
  type Part = { item_id: string; name: string; planned: number; used: number; received: number };
  type Stage = 'planning' | 'built' | 'sold';
  type Bill = { stage: Stage; parts: Part[] };

  let { projectId, inventory, refreshInventory, addInventory, showRepurchase }: {
    projectId: string;
    inventory: StockItem[];
    refreshInventory: () => Promise<void>;
    addInventory: () => void;
    showRepurchase: () => void;
  } = $props();

  let bill = $state<Bill | null>(null);
  let selectedId = $state('');
  let planned = $state<number | undefined>(1);
  let useQuantities = $state<Record<string, number | undefined>>({});
  let busy = $state(true);
  let error = $state('');
  let feedback = $state('');
  let partById = $derived(new Map(bill?.parts.map(part => [part.item_id, part])));
  let stockById = $derived(new Map(inventory.map(item => [item.id, item])));
  let selectedPart = $derived(partById.get(selectedId));
  let choices = $derived(inventory.filter(item => item.kind === 'hardware' && !item.retired));
  let pending = $derived(bill?.parts.reduce((sum, part) => sum + part.planned - part.used, 0) ?? 0);

  const stageLabels: Record<Stage, string> = { planning: 'In progress', built: 'Built', sold: 'Sold' };

  function selectItem(id: string) {
    selectedId = id;
    planned = partById.get(id)?.planned ?? 1;
  }

  async function reload() {
    const latest = await invoke<Bill>('builder_get_parts', { request: { project_id: projectId } });
    bill = latest;
    selectedId = '';
    planned = 1;
    useQuantities = {};
  }

  async function refresh() {
    busy = true;
    error = '';
    try {
      await Promise.all([reload(), refreshInventory()]);
    } catch (e) {
      bill = null;
      error = message(e);
    } finally {
      busy = false;
    }
  }

  async function save(operation: () => Promise<void>, success: string) {
    if (busy) return;
    busy = true;
    error = '';
    feedback = '';
    try {
      await operation();
      feedback = success;
    } catch (e) {
      error = message(e);
    }
    try {
      await Promise.all([reload(), refreshInventory()]);
    } catch (e) {
      bill = null;
      error += (error ? ' ' : '') + 'Refresh the parts list to continue. ' + message(e);
    } finally {
      busy = false;
    }
  }

  function setPart(id: string, total: number, used: number, previous: Part | undefined, success: string) {
    return save(() => invoke<void>('builder_set_part', { request: {
      project_id: projectId, item_id: id, planned: total, used,
      expected_planned: previous?.planned ?? 0, expected_used: previous?.used ?? 0
    } }), success);
  }

  function canPlan() {
    return selectedId !== '' && planned !== undefined && Number.isInteger(planned) &&
      planned >= Math.max(1, selectedPart?.used ?? 0) && planned <= 1_000_000 &&
      planned !== selectedPart?.planned;
  }

  function recordUse(part: Part) {
    const amount = useQuantities[part.item_id];
    if (!amount || !Number.isInteger(amount) || amount < 1 || amount > available(part)) return;
    return setPart(part.item_id, part.planned, part.used + amount, part,
      `Used ${amount} × ${part.name}. Stock on hand has been updated.`);
  }

  function available(part: Part) {
    const item = stockById.get(part.item_id);
    return Math.min(part.planned - part.used, item && !item.retired ? item.quantity : 0);
  }

  function finish(stage: 'built' | 'sold') {
    return save(() => invoke<void>('builder_finish_build', { request: { project_id: projectId, stage } }),
      `Project marked ${stage}.`);
  }

  onMount(() => { void reload().catch(e => { error = message(e); }).finally(() => { busy = false; }); });
</script>

<section class="stock-panel" aria-labelledby="bill-title">
  <div class="stock-heading">
    <h3 id="bill-title">Parts for this build</h3>
    {#if bill}<span class="chip">{stageLabels[bill.stage]}</span>{/if}
    <button type="button" class="subtle" disabled={busy} onclick={refresh}>Refresh parts</button>
  </div>
  {#if error}<p class="project-error" role="alert">{error}</p>{/if}
  {#if feedback}<p class="tool-ok" role="status">{feedback}</p>{/if}
  {#if !bill && busy}<p role="status">Loading project parts…</p>{/if}
  {#if bill}
    {#if bill.stage === 'planning'}
      <p>Choose the parts that will stay in the finished build. Save the planned quantity first, then record units when you use them.</p>
      {#if choices.length || bill.parts.length}
        <form onsubmit={event => {
          event.preventDefault();
          if (canPlan()) void setPart(selectedId, planned!, selectedPart?.used ?? 0, selectedPart, 'Planned quantity saved.');
        }}>
          <label>Inventory part
            <select value={selectedId} onchange={e => selectItem(e.currentTarget.value)} disabled={busy}>
              <option value="">Choose a part</option>
              {#each choices as item (item.id)}
                <option value={item.id}>{item.name} · {item.quantity} on hand</option>
              {/each}
              {#each bill.parts.filter(part => !choices.some(item => item.id === part.item_id)) as part (part.item_id)}
                <option value={part.item_id}>{part.name} · inactive</option>
              {/each}
            </select>
          </label>
          <label>Planned units
            <input type="number" bind:value={planned} min={Math.max(1, selectedPart?.used ?? 0)} max="1000000"
              step="1" required disabled={busy || !selectedId} />
          </label>
          <button type="submit" disabled={busy || !canPlan()}>Save quantity</button>
          {#if selectedPart && selectedPart.used === 0}
            <button type="button" class="subtle" disabled={busy}
              onclick={() => setPart(selectedId, 0, 0, selectedPart, 'Part removed from this bill.')}>Remove from bill</button>
          {/if}
        </form>
      {/if}
      <button type="button" class="subtle" disabled={busy} onclick={addInventory}>Add a part to inventory</button>
    {/if}

    {#if bill.parts.length}
      <ul class="stock-rows" aria-label="Project parts">
        {#each bill.parts as part (part.item_id)}
          <li>
            <div>
              <strong>{part.name}</strong>
              <div class="quantities">{part.planned} planned · {part.used} used
                {#if stockById.has(part.item_id)} · {stockById.get(part.item_id)?.quantity} on hand{/if}
              </div>
            </div>
            {#if bill.stage === 'planning' && part.used < part.planned}
              {#if available(part) > 0}
                <form onsubmit={e => { e.preventDefault(); void recordUse(part); }}>
                  <label>Units to use
                    <input type="number" aria-label={'Units to use for ' + part.name} bind:value={useQuantities[part.item_id]}
                      min="1" max={available(part)} step="1" required disabled={busy} />
                  </label>
                  <button type="submit" disabled={busy || !(useQuantities[part.item_id] ?? 0)}>Record use</button>
                </form>
              {:else}
                <span class="quantities">Awaiting stock</span>
              {/if}
            {/if}
          </li>
        {/each}
      </ul>
    {:else}
      <p>{bill.stage === 'planning' ? 'This build has no assigned parts yet.' : 'This build used no tracked parts.'}</p>
    {/if}

    {#if bill.stage === 'planning'}
      <h4>Finish the build</h4>
      {#if bill.parts.length}
        <p>Marking it built or sold uses the remaining <strong>{pending}</strong> planned units. The repurchase list will show how many replacements to buy.</p>
      {:else}<p>You can finish a project that uses no stock.</p>{/if}
      <div class="stock-actions">
        <button type="button" disabled={busy} onclick={() => finish('built')}>Mark built</button>
        <button type="button" disabled={busy} onclick={() => finish('sold')}>Mark sold</button>
      </div>
    {:else}
      <div class="stock-actions">
        <button type="button" onclick={showRepurchase}>View repurchase list</button>
        {#if bill.stage === 'built'}
          <button type="button" class="subtle" disabled={busy} onclick={() => finish('sold')}>Mark sold</button>
        {/if}
      </div>
    {/if}
  {/if}
</section>


