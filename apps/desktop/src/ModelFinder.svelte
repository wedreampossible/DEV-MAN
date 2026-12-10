<script lang="ts">
  import { recommendModels, huggingFaceSearchUrl } from './modelFinderCatalog';

  type Props = {
    installedModels: string[];
    selectedModel: string;
    busy: boolean;
    onSelectModel: (model: string) => void;
  };

  let { installedModels, selectedModel, busy, onSelectModel }: Props = $props();
  let task = $state('Build and debug DEV-MAN in Rust, Tauri, Svelte and TypeScript');
  let includeExperimental = $state(false);
  let filterInstalled = $state('');
  let copied = $state('');
  let copyError = $state('');
  let finderOpen = $state(false);

  let installedFiltered = $derived(installedModels.filter(m =>
    m.toLowerCase().includes(filterInstalled.trim().toLowerCase())
  ));
  let recommendations = $derived(recommendModels(task, includeExperimental));
  let externalSearchUrl = $derived(huggingFaceSearchUrl(task));

  async function copyPullCommand(tag: string) {
    copied = '';
    copyError = '';
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard is unavailable');
      await navigator.clipboard.writeText(`ollama pull ${tag}`);
      copied = tag;
    } catch {
      copyError = 'Copy unavailable. Select the displayed command and copy it manually.';
    }
  }
</script>

<section class="model-finder" aria-label="Local AI model library and finder">
  <header>
    <div>
      <strong>Model Library & Finder</strong>
      <p>Switch downloaded models locally, or find a model suited to your engineering work.</p>
    </div>
    <span class="pill">Local-first</span>
  </header>

  <div class="installed">
    <div class="section-header">
      <h3>Installed on this computer ({installedModels.length})</h3>
      <small>From the local Ollama API; obvious cloud-tag entries are excluded. DEV-MAN does not yet attest every model's runtime locality.</small>
    </div>
    {#if installedModels.length > 1}
      <label for="finder-installed-filter">Find an installed model</label>
      <input id="finder-installed-filter" type="search" placeholder="Search downloaded models" bind:value={filterInstalled} />
    {/if}
    <div class="model-list">
      {#each installedFiltered as name (name)}
        <div class="installed-item">
          <div class="model-name">
            <strong>{name}</strong>
            {#if name === selectedModel}<span class="pill current">Active in chat</span>{/if}
          </div>
          <button type="button" disabled={busy || name === selectedModel} onclick={() => onSelectModel(name)}>
            {name === selectedModel ? 'Selected' : 'Use in chat'}
          </button>
        </div>
      {:else}
        <p class="empty">No installed models match that filter.</p>
      {/each}
    </div>
  </div>

  <div class="finder-actions">
    <button type="button" class="secondary" onclick={() => finderOpen = !finderOpen} aria-expanded={finderOpen}>
      {finderOpen ? 'Hide model recommendations' : 'Find a model for my project'}
    </button>
  </div>

  {#if finderOpen}
    <div class="recommendations">
      <label for="finder-task">What are you working on?</label>
      <textarea id="finder-task" rows="2" maxlength="240" bind:value={task} placeholder="For example: debugging a OnePlus kernel driver in C, or building a Rust/Tauri GUI"></textarea>
      <label class="toggle"><input type="checkbox" bind:checked={includeExperimental} /> Include new experimental models (not verified on this computer)</label>
      <p class="caution">This is an offline, curated shortlist, not a live Hugging Face scan. Rankings are keyword matches, <strong>not benchmark results or verified compatibility</strong>. Sizes below are weight download sizes; actual VRAM needs depend on context.</p>
      <div class="candidate-list">
        {#each recommendations as candidate, i (candidate.id)}
          <article class="candidate">
            <div class="candidate-title">
              <strong>{i + 1}. {candidate.name}</strong>
              <span class:experimental={candidate.experimental} class="pill">{candidate.experimental ? 'Experimental' : 'Curated candidate'}</span>
            </div>
            <p>{candidate.description}</p>
            <small>Approx. {candidate.approximateDownloadGb} GB download · 16 GB VRAM: {candidate.fit16GB === 'comfortable' ? 'reasonable starting point' : candidate.fit16GB === 'tight' ? 'tight on memory' : 'CPU offload likely'}</small>
            <small class="limitation">{candidate.limitation}</small>
            <div class="candidate-actions">
              {#if installedModels.includes(candidate.ollamaTag)}
                <button type="button" disabled={busy || selectedModel === candidate.ollamaTag} onclick={() => onSelectModel(candidate.ollamaTag)}>
                  {selectedModel === candidate.ollamaTag ? 'Selected in chat' : 'Use installed model'}
                </button>
              {:else}
                <code>ollama pull {candidate.ollamaTag}</code>
                <button type="button" class="secondary" onclick={() => copyPullCommand(candidate.ollamaTag)}>Copy pull command</button>
                {#if copied === candidate.ollamaTag}<small>Copied; not executed.</small>{/if}
              {/if}
              <a href={candidate.sourceUrl} target="_blank" rel="noopener noreferrer">Official model information</a>
            </div>
          </article>
        {/each}
      </div>
      {#if copyError}<p role="alert">{copyError}</p>{/if}
      <p class="caution">Searching Hugging Face opens an external website. It does not download, install or run models; check the license, file format and trustworthiness of any model before pulling it.</p>
      <a class="external" href={externalSearchUrl} target="_blank" rel="noopener noreferrer">Search Hugging Face for this task</a>
      <p class="caution">A live, in-app model catalog with validated GPU sizing and explicit download approval is planned for a later stage. No external search is made from DEV-MAN by this version.</p>
    </div>
  {/if}
</section>

<style>
  .model-finder { display: grid; gap: 14px; padding: 16px; border: 1px solid #2b4d61; border-radius: 9px; background: #13202a; min-width: 0; overflow-wrap: anywhere; }
  header, .section-header, .candidate-title, .installed-item, .candidate-actions { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; min-width: 0; }
  header p, .section-header small, .caution, .limitation { color: #abb8c7; }
  header p { margin: 6px 0 0; }
  h3 { font-size: 15px; margin: 0; }
  .pill { font-size: 11px; background: #253c4d; border-radius: 6px; padding: 5px 8px; color: #b8d5e9; white-space: nowrap; }
  .pill.current { color: #74ebce; background: #18403d; }
  .pill.experimental { color: #ffd09b; background: #4a3426; }
  .installed, .recommendations { display: grid; gap: 10px; min-width: 0; }
  .installed label, .recommendations label { font-size: 13px; }
  .model-list, .candidate-list { display: grid; gap: 9px; min-width: 0; }
  .installed-item, .candidate { padding: 11px; border-radius: 7px; border: 1px solid #324659; background: #101924; min-width: 0; }
  .model-name { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; }
  .model-name strong, .candidate-title strong { overflow-wrap: anywhere; }
  .candidate { display: grid; gap: 9px; }
  .candidate p { margin: 0; }
  .candidate small { display: block; }
  input[type="search"], textarea { box-sizing: border-box; width: 100%; border: 1px solid #53657b; padding: 10px; color: #e2e8f0; background: #10151e; border-radius: 7px; font: inherit; min-width: 0; }
  textarea { resize: vertical; }
  .toggle { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
  button { border: 1px solid #2c7063; background: #19443f; color: #79edd6; border-radius: 7px; padding: 8px 12px; font: inherit; cursor: pointer; }
  button.secondary { border-color: #4e6178; background: #243346; color: #d1e3f4; }
  button:disabled { opacity: .5; cursor: default; }
  .candidate-actions { justify-content: flex-start; }
  .candidate-actions code { display: inline-block; overflow-wrap: anywhere; font-size: 12px; background: #0d131c; padding: 7px; border-radius: 5px; }
  a { color: #75d7f3; overflow-wrap: anywhere; }
  .caution, .empty { font-size: 13px; line-height: 1.55; margin: 0; }
  .finder-actions { display: flex; }
  @media(max-width: 650px) { .model-finder { padding: 10px; } .installed-item button { flex: 1 0 100%; } }
</style>
