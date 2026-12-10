<script lang="ts">
  import { onMount } from 'svelte';
  import './stock.css';
  import { invoke, message } from './builderClient';

  type Replacement = { project_id: string; template_name: string; item_id: string; name: string; used: number; received: number };
  let { refreshInventory, viewInventory }: { refreshInventory: () => Promise<void>; viewInventory: () => void } = $props();
  let rows = $state<Replacement[]>([]);
  let quantities = $state<Record<string, number | undefined>>({});
  let busy = $state(true);
  let loaded = $state(false);
  let error = $state('');
  let feedback = $state('');

  function key(part: Replacement) { return part.project_id + '.' + part.item_id; }

  async function refresh() {
    busy = true;
    try {
      rows = await invoke<Replacement[]>('builder_list_restock');
      quantities = {};
      loaded = true;
    } catch (e) {
      loaded = false;
      error += (error ? ' ' : '') + message(e);
    } finally {
      busy = false;
    }
  }

  async function receive(part: Replacement) {
    const delta = quantities[key(part)];
    if (busy || !delta || !Number.isInteger(delta) || delta < 1 || delta > part.used - part.received) return;
    busy = true;
    error = '';
    feedback = '';
    try {
      await invoke<void>('builder_receive_part', { request: {
        project_id: part.project_id, item_id: part.item_id, received: part.received + delta,
        expected_received: part.received
      } });
      feedback = `Returned ${delta} × ${part.name} to stock.`;
    } catch (e) {
      error = message(e);
    }
    await Promise.all([refresh(), refreshInventory()]);
  }

  onMount(() => { void refresh(); });
</script>

<section class="stock-panel" aria-labelledby="repurchase-title">
  <div class="stock-heading">
    <h2 id="repurchase-title">Repurchase list</h2>
    <button type="button" class="subtle" disabled={busy} onclick={() => { error = ''; void refresh(); }}>Refresh list</button>
  </div>
  <p>Buy the quantities still needed below. When a delivery arrives, enter how many you received to put them back on the shelf.</p>
  {#if error}<p class="project-error" role="alert">{error}</p>{/if}
  {#if feedback}<p class="tool-ok" role="status">{feedback}</p>{/if}
  {#if busy && !loaded}
    <p role="status">Loading replacements…</p>
  {:else if loaded && rows.length === 0}
    <p>All caught up. No outstanding replacement parts.</p>
    <button type="button" class="subtle" onclick={viewInventory}>View stock on hand</button>
  {:else if loaded}
    <ul class="stock-rows" aria-label="Parts to repurchase">
      {#each rows as part (key(part))}
        <li>
          <div>
            <strong>{part.name}</strong>
            <div class="quantities">{part.used - part.received} to buy · {part.received} received</div>
            <small>{part.template_name} · {part.project_id.slice(0, 8)}</small>
          </div>
          <form onsubmit={e => { e.preventDefault(); void receive(part); }}>
            <label>Delivered units
              <input type="number" aria-label={'Delivered units for ' + part.name} bind:value={quantities[key(part)]}
                min="1" step="1" max={part.used - part.received} required disabled={busy} />
            </label>
            <button type="submit" disabled={busy || !(quantities[key(part)] ?? 0)}>Receive into stock</button>
          </form>
        </li>
      {/each}
    </ul>
  {/if}
</section>


