<script lang="ts">
  import { routeFor } from './workspaces';
  import { tick } from 'svelte';

  let { names, select }: { names: string[]; select: (name: string) => void } = $props();
  let dialog: HTMLDialogElement;
  let search: HTMLInputElement;
  let query = $state('');
  let matches = $derived(names.filter(name => [name, routeFor(name)?.name, routeFor(name)?.search].join(' ').toLowerCase().includes(query.trim().toLowerCase())));

  async function open() {
    if (dialog.open) return;
    query = '';
    dialog.showModal();
    await tick();
    search.focus();
  }

  function choose(name: string) {
    dialog.close();
    select(name);
  }

  function shortcut(event: KeyboardEvent) {
    if (event.key === 'Escape' && dialog.open) {
      event.preventDefault();
      dialog.close();
      return;
    }
    if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      if (dialog.open) dialog.close();
      else void open();
    }
  }
</script>

<svelte:window onkeydowncapture={shortcut} />
<button type="button" class="switch-workspace" onclick={open} aria-haspopup="dialog">
  Switch workspace <kbd>Ctrl K</kbd>
</button>
<dialog bind:this={dialog} aria-label="Switch workspace">
  <div class="switch-heading"><label for="workspace-query">Find a workspace</label>
    <button type="button" onclick={() => dialog.close()} aria-label="Close workspace switcher">Close</button></div>
  <input id="workspace-query" bind:this={search} bind:value={query} type="search"
    onkeydown={(e) => { if (e.key === 'Enter' && !e.isComposing && matches[0]) { e.preventDefault(); choose(matches[0]); } }} />
  <div class="matches">
    {#each matches as name}
      <button type="button" onclick={() => choose(name)}>{name}</button>
    {:else}
      <p>No matching workspace.</p>
    {/each}
  </div>
</dialog>

<style>
  .switch-workspace, .switch-heading { display: flex; align-items: center; justify-content: space-between; gap: .75rem; }
  .switch-workspace { width: 100%; border: 1px solid #415466; border-radius: .5rem; color: #d8e9e8; }
  kbd { color: #92adad; font-size: .75rem; white-space: nowrap; }
  dialog { color: #e2e8f0; background: #17222f; border: 1px solid #45616c; border-radius: .75rem; width: min(27rem, 90vw); max-height: 80vh; padding: 1rem; }
  dialog::backdrop { background: rgb(6 12 18 / 70%); }
  .switch-heading { margin-bottom: .5rem; }
  .switch-heading label { font-weight: 600; }
  input { width: 100%; }
  .matches { display: grid; gap: .15rem; margin-top: .5rem; }
  .matches button { text-align: left; color: #e2e8f0; padding: .6rem .7rem; }
  .matches button:is(:hover, :focus-visible) { background: #244347; }
</style>
