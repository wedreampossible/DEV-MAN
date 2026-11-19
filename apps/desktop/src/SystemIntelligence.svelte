<script lang="ts">
  type Observation = {
    kind: string;
    name: string;
    version: string | null;
    attributes: Record<string, string>;
    status: string;
    source: string;
    collected_at_utc_us: number;
  };
  type ProviderReport = {
    provider: string;
    observations: Observation[];
    warnings: string[];
    partial: boolean;
  };
  type DiscoveryReport = {
    providers: ProviderReport[];
    completed_at_utc_us: number;
  };
  type Command = 'get_system_discovery';

  // Official Tauri global API, enabled by withGlobalTauri; no new JS dependency.
  function invoke<T>(command: Command, args: object = {}): Promise<T> {
    const api = (window as Window & { __TAURI__?: { core: { invoke: <R>(command: string, args: object) => Promise<R> } } }).__TAURI__;
    if (!api) return Promise.reject({ code: 'unavailable', message: 'Open DEV-MAN in the desktop application to discover your system.' });
    return api.core.invoke<T>(command, args);
  }
  function message(error: unknown): string {
    if (typeof error === 'object' && error !== null && 'message' in error) {
      const e = error as { code?: string; message: unknown };
      return `${e.code ? `${e.code}: ` : ''}${String(e.message)}`;
    }
    return String(error);
  }

  let report = $state<DiscoveryReport | null>(null);
  let loading = $state(false);
  let error = $state('');
  let generation = 0;

  let hasReport = $derived(report !== null);
  let hasWarnings = $derived((report?.providers ?? []).some(p => p.warnings.length > 0 || p.partial));

  function provider(name: string): ProviderReport | undefined {
    return report?.providers.find(p => p.provider === name);
  }
  function firstObservation(name: string): Observation | undefined {
    return provider(name)?.observations[0];
  }
  function attribute(name: string, key: string): string | undefined {
    return firstObservation(name)?.attributes[key];
  }

  function bytesFromKb(kb: string | undefined): string | null {
    if (!kb) return null;
    const value = Number(kb);
    if (!Number.isFinite(value) || value < 0) return null;
    const gib = value / (1024 * 1024);
    return gib >= 1 ? `${gib.toFixed(1)} GiB` : `${Math.round(value / 1024)} MiB`;
  }

  function storageBytes(sectors: string | undefined): string | null {
    if (!sectors) return null;
    const value = Number(sectors);
    if (!Number.isFinite(value) || value < 0) return null;
    const gib = (value * 512) / (1024 * 1024 * 1024);
    return gib >= 1 ? `${gib.toFixed(0)} GiB` : null;
  }

  function storageMedia(attributes: Record<string, string>): string | null {
    if (attributes['ROTATIONAL'] === '0') return 'SSD';
    if (attributes['ROTATIONAL'] === '1') return 'HDD';
    return null;
  }

  async function discover() {
    const current = ++generation;
    loading = true;
    error = '';
    try {
      const result = await invoke<DiscoveryReport>('get_system_discovery');
      if (current === generation) report = result;
    } catch (e) {
      if (current === generation) error = message(e);
    } finally {
      if (current === generation) loading = false;
    }
  }

  function gpuType(gpu: Observation): string {
    const hint = gpu.attributes['INTEGRATION'];
    return hint === 'INTEGRATED' ? 'Integrated' : hint === 'DEDICATED' ? 'Dedicated' : 'Unknown';
  }

  const statusLabels: Record<string, string> = {
    DETECTED: 'DETECTED',
    PARTIAL: 'PARTIAL',
    UNKNOWN: 'UNKNOWN',
    NOT_DETECTED: 'NOT DETECTED'
  };
  // A failed provider is reported as an empty report with a sanitized warning.
  function failedProvider(name: string): boolean {
    const p = provider(name);
    return !!p && p.observations.length === 0 && p.warnings.length > 0;
  }
  function failedMessage(name: string): string {
    const p = provider(name)!;
    return p.warnings[0] ?? `${name} information could not be read on this computer`;
  }
</script>

<section class="hero">
  <div class="eyebrow">SYSTEM INTELLIGENCE / ALPHA 0.3</div>
  <h1>Know your machine.</h1>
  <p>Read-only discovery of this computer's operating system, processor, memory, storage and graphics.</p>
  <div class="badge">READ-ONLY · RESULTS ARE TEMPORARY</div>
</section>

<article class="notice si-notice">
  <strong>Privacy notice</strong>
  <p>
    Discovery is read-only. Results are temporary and are not automatically saved.
    Nothing is transmitted anywhere, and no inventory or project records are changed.
  </p>
</article>

<div class="si-actions">
  <button
    type="button"
    class="discover-button"
    onclick={discover}
    disabled={loading}
  >
    {loading ? 'Discovering…' : hasReport ? 'Discover again' : 'Discover My System'}
  </button>
  {#if error}
    <button type="button" class="discover-button secondary" onclick={discover} disabled={loading}>
      Retry
    </button>
  {/if}
</div>

{#if loading}
  <p class="si-status" role="status">Reading system information…</p>
{:else if error}
  <p class="si-error" role="alert">{error}</p>
{:else if hasReport}
  <section class="si-gpu">
    <h2 class="si-gpu-title">GRAPHICS &amp; GPU</h2>
    {#if provider('gpu')?.observations.length}
      <div class="si-grid">
        {#each provider('gpu')!.observations as gpu, index}
          <article class="si-card" aria-label={`GPU ${index + 1}`}>
            <h3>GPU {index + 1}</h3>
            <div class="si-row"><span>Manufacturer</span><strong>{gpu.attributes['MANUFACTURER'] ?? 'Unknown manufacturer'}</strong></div>
            <div class="si-row"><span>Identity</span><strong>{gpu.attributes['MANUFACTURER'] ? `${gpu.attributes['MANUFACTURER']} graphics device` : 'Unidentified GPU'}{#if gpu.attributes['DEVICE_ID']} ({gpu.attributes['VENDOR_ID'] ?? '?'}:{gpu.attributes['DEVICE_ID']}){/if}</strong></div>
            <div class="si-row"><span>Type</span><strong>{gpuType(gpu)}</strong></div>
            <div class="si-row"><span>Kernel driver</span><strong>{gpu.attributes['DRIVER'] ?? 'Not available'}</strong></div>
            <div class="si-row"><span>Driver version</span><strong>{gpu.attributes['DRIVER_VERSION'] ?? 'Not available'}</strong></div>
            <div class="si-row"><span>Capabilities</span><strong>Not tested</strong></div>
            <span class="si-status-chip {gpu.status.toLowerCase()}" aria-label={`Discovery status: ${statusLabels[gpu.status] ?? gpu.status}`}>{statusLabels[gpu.status] ?? gpu.status}</span>
          </article>
        {/each}
      </div>
    {:else if failedProvider('gpu')}
      <article class="si-card si-failed-card" role="alert">
        <p class="si-failed">Graphics information could not be read on this computer. Other sections below may still show results.</p>
      </article>
    {:else}
      <article class="si-card"><p class="si-empty">No GPUs were detected or graphics information was unavailable.</p></article>
    {/if}
    <p class="si-empty">GPU detection does not verify CUDA, Vulkan, OpenGL, video encoding, compute or hardware rendering; these are not tested.</p>
  </section>

  {#if hasWarnings}
    <p class="si-status">Some information could not be read; partial results are shown below.</p>
  {/if}

  <section class="si-grid">
    <article class="si-card">
      <h2>Operating system</h2>
      {#if firstObservation('os')}
        {@const os = firstObservation('os')!}
        <div class="si-row"><span>Distribution</span><strong>{os.name}</strong></div>
        {#if os.version}
          <div class="si-row"><span>Version</span><strong>{os.version}</strong></div>
        {/if}
        {#if attribute('os', 'KERNEL') && attribute('os', 'KERNEL') !== 'UNKNOWN'}
          <div class="si-row"><span>Kernel</span><strong>{attribute('os', 'KERNEL')}</strong></div>
        {/if}
        <div class="si-row"><span>Architecture</span><strong>{attribute('os', 'ARCH') ?? 'Unknown'}</strong></div>
        <span class="si-status-chip {os.status.toLowerCase()}">{statusLabels[os.status] ?? os.status}</span>
      {:else}
        {#if failedProvider('os')}
          <p class="si-failed" role="alert">{failedMessage('os')}</p>
        {:else}
          <p class="si-empty">No operating system information was returned.</p>
        {/if}
      {/if}
    </article>

    <article class="si-card">
      <h2>Processor</h2>
      {#if firstObservation('cpu')}
        {@const cpu = firstObservation('cpu')!}
        <div class="si-row"><span>Model</span><strong>{cpu.name}</strong></div>
        {#if attribute('cpu', 'VENDOR')}
          <div class="si-row"><span>Manufacturer</span><strong>{attribute('cpu', 'VENDOR')}</strong></div>
        {/if}
        {#if attribute('cpu', 'LOGICAL_CORES')}
          <div class="si-row"><span>Logical cores</span><strong>{attribute('cpu', 'LOGICAL_CORES')}</strong></div>
        {/if}
        <div class="si-row"><span>Architecture</span><strong>{attribute('cpu', 'ARCH') ?? 'Unknown'}</strong></div>
        <span class="si-status-chip {cpu.status.toLowerCase()}">{statusLabels[cpu.status] ?? cpu.status}</span>
      {:else}
        {#if failedProvider('cpu')}
          <p class="si-failed" role="alert">{failedMessage('cpu')}</p>
        {:else}
          <p class="si-empty">No processor information was returned.</p>
        {/if}
      {/if}
    </article>

    <article class="si-card">
      <h2>Memory</h2>
      {#if firstObservation('memory')}
        {@const memory = firstObservation('memory')!}
        {#if bytesFromKb(attribute('memory', 'TOTAL_KB'))}
          <div class="si-row"><span>Total RAM</span><strong>{bytesFromKb(attribute('memory', 'TOTAL_KB'))}</strong></div>
        {/if}
        {#if bytesFromKb(attribute('memory', 'AVAILABLE_KB'))}
          <div class="si-row"><span>Available RAM</span><strong>{bytesFromKb(attribute('memory', 'AVAILABLE_KB'))}</strong></div>
        {:else}
          <div class="si-row"><span>Available RAM</span><strong>Unknown</strong></div>
        {/if}
        <span class="si-status-chip {memory.status.toLowerCase()}">{statusLabels[memory.status] ?? memory.status}</span>
      {:else}
        {#if failedProvider('memory')}
          <p class="si-failed" role="alert">{failedMessage('memory')}</p>
        {:else}
          <p class="si-empty">No memory information was returned.</p>
        {/if}
      {/if}
    </article>

    <article class="si-card">
      <h2>Storage</h2>
      {#if provider('storage')?.observations.length}
        {#each provider('storage')!.observations as drive}
          <div class="si-row">
            <span>{drive.name}</span>
            <strong>
              {storageBytes(drive.attributes['SIZE_SECTORS']) ?? 'Unknown capacity'}
              {#if storageMedia(drive.attributes)} · {storageMedia(drive.attributes)}{/if}
            </strong>
          </div>
        {/each}
        {#if provider('storage')!.observations.some(d => d.status === 'UNKNOWN')}
          <p class="si-empty">Some drives could not be identified and are shown as unknown.</p>
        {/if}
      {:else}
        {#if failedProvider('storage')}
          <p class="si-failed" role="alert">{failedMessage('storage')}</p>
        {:else}
          <p class="si-empty">No storage information was returned.</p>
        {/if}
      {/if}
    </article>
  </section>

  {#if hasWarnings}
    <article class="notice">
      <strong>Discovery warnings</strong>
      <ul>
        {#each report!.providers.filter(p => p.warnings.length > 0 || p.partial) as p}
          {#each p.warnings as warning}
            <li>{p.provider}: {warning}</li>
          {/each}
          {#if p.partial && p.warnings.length === 0}
            <li>{p.provider}: some fields were incomplete.</li>
          {/if}
        {/each}
      </ul>
    </article>
  {/if}
{/if}
<style>
  .si-actions { display: flex; gap: 12px; margin: 18px 0; }
  .discover-button {
    background: #65e7cf; color: #0b1016; border: none; border-radius: 8px;
    padding: 12px 22px; font: inherit; font-weight: 600; cursor: pointer;
  }
  .discover-button:hover:not(:disabled) { background: #7ff0da; }
  .discover-button:disabled { opacity: 0.6; cursor: wait; }
  .discover-button.secondary { background: transparent; color: #65e7cf; border: 1px solid #65e7cf; }
  .si-status { color: #9fb2c9; margin: 10px 0; }
  .si-error { color: #ff8b8b; margin: 10px 0; }
  .si-failed { color: #ff8b8b; margin: 6px 0 0; font-size: 0.92rem; }
  .si-failed-card { border-color: #7a4048; }
  .si-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; margin: 18px 0; }
  .si-card { background: #10151e; border: 1px solid #2a3646; border-radius: 10px; padding: 16px; min-width: 0; }
  .si-card h2 { margin: 0 0 10px; font-size: 1rem; color: #e8eef7; }
  .si-row { display: flex; justify-content: space-between; gap: 12px; padding: 4px 0; min-width: 0; }
  .si-row span { color: #9fb2c9; }
  .si-row strong { color: #e8eef7; word-break: break-word; text-align: right; }
  .si-empty { color: #9fb2c9; }
  .si-status-chip {
    display: inline-block; margin-top: 10px; padding: 2px 10px; border-radius: 999px;
    font-size: 0.72rem; letter-spacing: 0.06em; border: 1px solid #52637a; color: #c4cedc;
  }
  .si-status-chip.detected { border-color: #65e7cf; color: #65e7cf; }
  .si-status-chip.partial { border-color: #e7c865; color: #e7c865; }
  .si-status-chip.unknown, .si-status-chip.not_detected { border-color: #52637a; color: #9fb2c9; }
  .si-gpu-title { font-size: 1.05rem; letter-spacing: 0.08em; color: #65e7cf; margin: 18px 0 0; }
  .si-card h3 { margin: 0 0 10px; font-size: 1rem; color: #e8eef7; }
  .si-notice p { color: #c4cedc; }
</style>
