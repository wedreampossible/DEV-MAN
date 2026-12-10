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
    return gib >= 1 ? `${gib.toFixed(1)} GiB` : value > 0 ? `${Math.round(gib * 1024)} MiB` : null;
  }

  function storageMedia(attributes: Record<string, string>): string | null {
    if (attributes['ROTATIONAL'] === '0') return 'Solid-state / flash';
    if (attributes['ROTATIONAL'] === '1') return 'Rotating disk';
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

  const sectionNames: Record<string, string> = {
    os: 'Operating system', cpu: 'Processor', memory: 'Memory', storage: 'Storage', gpu: 'Graphics'
  };
  const completed = $derived(report ? new Date(report.completed_at_utc_us / 1000).toLocaleTimeString() : '');
</script>

<section class="system">
  <header>
    <h1>This computer</h1>
    <p>See the computer you can build with. Check its operating system, processor, memory, storage, and graphics.</p>
  </header>

  <section class="discovery panel">
    <div><h2>{report ? 'Hardware snapshot' : 'Discover this computer'}</h2>
      <p>{report ? 'Last checked at ' + completed + '.' : 'Run a local, read-only check. This snapshot stays on this screen.'}</p>
    </div>
    <button class="primary" type="button" onclick={discover} disabled={loading}>
      {loading ? 'Checking hardware…' : report ? 'Refresh snapshot' : error ? 'Retry discovery' : 'Discover my system'}
    </button>
  </section>

  {#if loading}<p role="status">Reading local hardware information…</p>{/if}
  {#if error}<p class="problem" role="alert">{error}</p>{/if}
  {#if report}
    {#if hasWarnings}<p class="warning" role="status">Some results are incomplete. Open Discovery details to see which checks need attention.</p>{/if}
    <section class="cards" aria-label="Detected hardware">
      <article class="panel"><h2>Operating system</h2>
        <strong class="value">{firstObservation('os')?.name ?? 'Unavailable'}</strong>
        {#if firstObservation('os')?.version}<p>Version {firstObservation('os')?.version}</p>{/if}
        {#if attribute('os','ARCH')}<p>{attribute('os','ARCH')} architecture</p>{/if}
      </article>
      <article class="panel"><h2>Processor</h2><strong class="value">{firstObservation('cpu')?.name ?? 'Unavailable'}</strong>
        {#if attribute('cpu','LOGICAL_CORES')}<p>{attribute('cpu','LOGICAL_CORES')} logical cores</p>{/if}
      </article>
      <article class="panel"><h2>Memory</h2>
        <strong class="value">{bytesFromKb(attribute('memory','TOTAL_KB')) ?? 'Unavailable'}</strong>
        {#if bytesFromKb(attribute('memory','AVAILABLE_KB'))}<p>{bytesFromKb(attribute('memory','AVAILABLE_KB'))} available at the time of the check</p>{/if}
      </article>
      <article class="panel"><h2>Storage</h2>
        {#each provider('storage')?.observations ?? [] as drive}
          <div class="device"><strong>{drive.name}</strong><span>{storageBytes(drive.attributes['SIZE_SECTORS']) ?? 'Unknown capacity'}{storageMedia(drive.attributes) ? ' · ' + storageMedia(drive.attributes) : ''}</span></div>
        {:else}<p>Drive information is unavailable.</p>{/each}
      </article>
      <article class="panel graphics"><h2>Graphics</h2>
        {#each provider('gpu')?.observations ?? [] as gpu}
          <div class="device"><strong>{gpu.attributes['MANUFACTURER'] ? gpu.attributes['MANUFACTURER'] + ' graphics' : gpu.name || 'Unidentified graphics device'}</strong>
            <span>{gpuType(gpu) === 'Unknown' ? 'Graphics type unknown' : gpuType(gpu) + ' graphics'}{gpu.attributes['DRIVER'] ? ' · ' + gpu.attributes['DRIVER'] + ' driver' : ''}</span>
          </div>
        {:else}<p>Graphics information is unavailable.</p>{/each}
        <p class="note">Use a workload test to check rendering, encoding, or local AI performance.</p>
      </article>
    </section>

    <details class="panel diagnostics">
      <summary>Discovery details</summary>
      {#each report.providers as result (result.provider)}
        <section>
          <h2>{sectionNames[result.provider] ?? result.provider}</h2>
          {#each result.warnings as warning}<p class="warning">{warning}</p>{/each}
          {#if result.partial && !result.warnings.length}<p class="warning">This check returned partial results.</p>{/if}
          {#each result.observations as item}
            <details class="record"><summary>{item.name} · {item.status.replaceAll('_', ' ').toLowerCase()}</summary>
              <dl>
                {#if item.version}<dt>Version</dt><dd>{item.version}</dd>{/if}
                <dt>Source</dt><dd>{item.source}</dd>
                {#each Object.entries(item.attributes) as [key, value]}
                  <dt>{key.replaceAll('_', ' ').toLowerCase()}</dt><dd>{value}</dd>
                {/each}
              </dl>
            </details>
          {:else}<p>This check returned no observations.</p>{/each}
        </section>
      {/each}
    </details>
  {/if}
</section>

<style>
  .system > header { display: block; color: #e6eef6; font-size: 1rem; letter-spacing: normal; }
  .system { display: grid; gap: 16px; max-width: 78rem; }
  header h1 { margin: 0; font-size: clamp(2rem, 4vw, 3.3rem); letter-spacing: -.045em; }
  p, .device span, dd { color: #bdccdc; line-height: 1.55; }
  h2 { margin: 0; font-size: 1.15rem; }
  .panel { padding: clamp(16px, 2vw, 24px); background: #151e2b; border: 1px solid #354454; border-radius: 15px; overflow-wrap: anywhere; }
  .cards { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%,240px),1fr)); gap: 13px; }
  .cards h2 { color: #bcc8d6; font-size: .94rem; font-weight: 520; }
  .discovery { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 20px; justify-content: space-between; border-left: 4px solid #82d9c6; }
  .discovery p { margin: .25rem 0 0; }
  button.primary { background: #94e8d6; color: #0b2420; border: 1px solid #94e8d6; font: inherit; font-weight: 650; padding: 9px 15px; border-radius: 8px; cursor: pointer; }
  button:disabled { opacity: .62; }
  .value { margin-top: .65rem; display: block; color: #e9f2f6; font-size: clamp(1rem, 1.6vw, 1.45rem); }
  .cards p { margin: .38rem 0 0; }
  .device { margin: .75rem 0; }
  .device span { display: block; }
  .note { color: #b8aecf; font-size: .88rem; }
  summary { cursor: pointer; }
  .diagnostics section { margin-top: 1.3rem; }
  .record { border-top: 1px solid #344253; padding: .6rem 0; margin-top: .55rem; }
  dl { display: grid; max-width: 48rem; grid-template-columns: minmax(0,1fr) minmax(0,2fr); gap: .25rem 1rem; }
  dt { color: #c4d4e2; }
  dd { margin: 0; }
  .problem { color: #ffc5ba; }
  .warning { color: #e9cca3; }
</style>
