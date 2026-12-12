<script lang="ts">
  import { onMount } from 'svelte';
  import StudioIcon from './StudioIcon.svelte';

  type DeviceSummary = {
    id: string;
    name: string;
    role: string;
    present: boolean;
    detail: string;
  };
  type RouterSummary = {
    available: boolean;
    model: string;
    status: string;
    detail: string;
  };
  type LoraSummary = {
    present: boolean;
    node_name: string;
    node_id: string;
    frequency: string;
    peers_heard: number;
    status: string;
  };
  type PiHealthSummary = {
    available: boolean;
    temp_c: number | null;
    storage_free_gb: number | null;
    power_ok: boolean;
    summary: string;
  };
  type DigestSummary = {
    session_id: string;
    label: string;
    mode: string;
    wifi_aps: number;
    ble_devices: number;
    guardian_status: string;
  };
  type BriefingSummary = {
    session_id: string;
    title: string;
    generated_at: string;
    model: string;
    preview: string;
    body: string;
  };
  type RfLabSnapshot = {
    bridge_online: boolean;
    bridge_url: string;
    bridge_version: string;
    remote_host: string;
    web_ui_url: string;
    web_ui_available: boolean;
    connected_gear_count: number;
    home_wifi_status: string;
    home_wifi_detail: string;
    sdr_detected: boolean;
    sdr_active_label: string;
    router: RouterSummary;
    lora: LoraSummary;
    pi_health: PiHealthSummary;
    devices: DeviceSummary[];
    digests: DigestSummary[];
    briefings: BriefingSummary[];
    telemetry_source: string;
    field_ops_installed: boolean;
    waterfall_installed: boolean;
    notice: string;
  };

  type TauriApi = {
    core: { invoke: <T>(command: string, args: object) => Promise<T> };
  };

  let snap = $state<RfLabSnapshot>();
  let selectedBriefingId = $state('');
  let busy = $state(false);
  let activeTask = $state('');
  let problem = $state('');
  let notice = $state('');
  let mounted = true;

  let activeBriefing = $derived(
    snap?.briefings.find(b => b.session_id === selectedBriefingId) ?? snap?.briefings[0] ?? null
  );

  function tauriApi(): TauriApi {
    const api = (window as Window & { __TAURI__?: TauriApi }).__TAURI__;
    if (!api) throw new Error('Open DEV-MAN Desktop to view live DEV-NODE & RF Lab telemetry.');
    return api;
  }

  function errText(error: unknown): string {
    return error && typeof error === 'object' && 'message' in error ? String(error.message) : String(error);
  }

  async function callRfLab(action: string, label = '') {
    if (busy) return;
    busy = true;
    activeTask = label;
    problem = '';
    try {
      const next = await tauriApi().core.invoke<RfLabSnapshot>('rf_lab', { request: { action } });
      if (mounted) {
        snap = next;
        if (!selectedBriefingId && next.briefings.length > 0) {
          selectedBriefingId = next.briefings[0].session_id;
        }
        if (next.notice) notice = next.notice;
      }
    } catch (error) {
      if (mounted) problem = errText(error);
    } finally {
      if (mounted) {
        busy = false;
        activeTask = '';
      }
    }
  }

  onMount(() => {
    void callRfLab('status', 'Checking live DEV-NODE bridge & synced telemetry…');
    return () => {
      mounted = false;
    };
  });
</script>

<section class="hero rflab-head">
  <div>
    <span class="eyebrow">DEV-NODE & RF LAB</span>
    <h1>Live wireless workbench &amp; field briefings</h1>
    <p>
      Monitor your paired DEV-NODE 8-radio workbench over the local loopback stream, inspect synced RTX 5080 AI
      field briefings, and launch Field Ops or the GPU-accelerated SDR Waterfall in one click.
    </p>
  </div>
  <div class="rflab-head-actions">
    <span class="rf-pill" class:online={snap?.bridge_online} class:offline={!snap?.bridge_online}>
      {#if snap?.bridge_online}
        Live Bridge v{snap.bridge_version} · {snap.connected_gear_count} Radios
      {:else}
        Offline Archive Mode
      {/if}
    </span>
    <button class="secondary" type="button" disabled={busy} onclick={() => callRfLab('status', 'Refreshing DEV-NODE status…')}>
      Refresh status
    </button>
  </div>
</section>

{#if activeTask}
  <p class="rf-banner info" role="status">{activeTask}</p>
{/if}
{#if notice}
  <p class="rf-banner ok" role="status">{notice}</p>
{/if}
{#if problem}
  <p class="rf-banner warn" role="alert">{problem}</p>
{/if}

<section class="rf-launch-bar" aria-label="One-click RF lab actions">
  <button
    class="primary"
    type="button"
    disabled={busy || !snap?.field_ops_installed}
    onclick={() => callRfLab('launch_field_ops', 'Opening DEV-NODE Field Ops…')}
  >
    <StudioIcon name="radio" size={16} /> Launch DEV-NODE Field Ops
  </button>
  <button
    class="secondary"
    type="button"
    disabled={busy || !snap?.bridge_online}
    onclick={() => callRfLab('open_web_command', 'Opening Live Web Command (:18443/ui)…')}
  >
    <StudioIcon name="monitor" size={16} /> Open Live Web Command (:18443/ui)
  </button>
  <button
    class="secondary"
    type="button"
    disabled={busy || !snap?.waterfall_installed}
    onclick={() => callRfLab('launch_waterfall', 'Starting rtl_tcp (:1234) and GQRX Waterfall…')}
  >
    <StudioIcon name="spark" size={16} /> Launch Live SDR Waterfall (GQRX :1234)
  </button>
  <button
    class="secondary"
    type="button"
    disabled={busy || !snap?.bridge_online}
    onclick={() => callRfLab('quick_scan', 'Running passive Wi-Fi & Bluetooth quick scan on DEV-NODE…')}
  >
    <StudioIcon name="check" size={16} /> Trigger Remote Quick Scan
  </button>
</section>

{#if snap}
  <section class="summary rf-cards" aria-label="Live hardware and guardian summary">
    <article>
      <div class="module-title">
        <strong>Home Guardian Wi-Fi</strong>
        <span class:pill-good={snap.home_wifi_status.includes('Safe')}>{snap.home_wifi_status}</span>
      </div>
      <p>{snap.home_wifi_detail}</p>
    </article>

    <article>
      <div class="module-title">
        <strong>DEV-NODE 8-Radio Fleet</strong>
        <span class:pill-good={snap.connected_gear_count >= 6}>{snap.connected_gear_count} Ready</span>
      </div>
      <p>{snap.remote_host} · {snap.sdr_active_label}</p>
    </article>

    <article>
      <div class="module-title">
        <strong>{snap.router.model}</strong>
        <span class:pill-good={snap.router.available}>{snap.router.status}</span>
      </div>
      <p>{snap.router.detail}</p>
    </article>

    <article>
      <div class="module-title">
        <strong>915 MHz LoRa Meshtastic</strong>
        <span class:pill-good={snap.lora.present}>{snap.lora.present ? 'Online' : 'Offline'}</span>
      </div>
      <p>{snap.lora.node_name} ({snap.lora.node_id}) · {snap.lora.frequency} · {snap.lora.status}</p>
    </article>

    <article>
      <div class="module-title">
        <strong>Pi 5 Thermal &amp; Storage</strong>
        <span class:pill-good={snap.pi_health.available && snap.pi_health.power_ok}>
          {snap.pi_health.available ? (snap.pi_health.power_ok ? 'Healthy' : 'Notice') : 'Offline'}
        </span>
      </div>
      <p>{snap.pi_health.summary}</p>
    </article>
  </section>

  <h2 class="heading">Connected radios &amp; sensors</h2>
  <div class="rf-device-grid">
    {#each snap.devices as dev (dev.id)}
      <article class="rf-device" class:dim={!dev.present}>
        <div class="module-title">
          <strong>{dev.name}</strong>
          <span class:pill-good={dev.present}>{dev.present ? 'Live' : 'Unplugged'}</span>
        </div>
        <small>{dev.role}</small>
        <p>{dev.detail}</p>
      </article>
    {/each}
  </div>

  <div class="rf-split">
    <section class="rf-panel" aria-labelledby="rf-briefings-heading">
      <header class="rf-panel-head">
        <div>
          <h2 id="rf-briefings-heading">Synced RTX 5080 AI Field Briefings</h2>
          <small>Source: {snap.telemetry_source}</small>
        </div>
      </header>
      {#if snap.briefings.length === 0}
        <p class="rf-empty">No synced AI field briefings found yet. Run a remote quick scan or sync DEV-NODE telemetry.</p>
      {:else}
        <div class="rf-briefing-tabs">
          {#each snap.briefings.slice(0, 8) as b (b.session_id)}
            <button
              type="button"
              class="rf-briefing-item"
              class:selected={activeBriefing?.session_id === b.session_id}
              onclick={() => (selectedBriefingId = b.session_id)}
            >
              <strong>{b.session_id}</strong>
              <small>{b.model || 'AI Briefing'}{b.generated_at ? ' · ' + b.generated_at : ''}</small>
            </button>
          {/each}
        </div>
        {#if activeBriefing}
          <article class="rf-briefing-body">
            <h3>{activeBriefing.title}</h3>
            <p class="rf-briefing-meta">
              Session {activeBriefing.session_id}
              {#if activeBriefing.model} · Model: {activeBriefing.model}{/if}
              {#if activeBriefing.generated_at} · {activeBriefing.generated_at}{/if}
            </p>
            <div class="rf-briefing-text">{activeBriefing.body}</div>
          </article>
        {/if}
      {/if}
    </section>

    <section class="rf-panel" aria-labelledby="rf-digests-heading">
      <header class="rf-panel-head">
        <div>
          <h2 id="rf-digests-heading">Recent RF &amp; Wireless Digests</h2>
          <small>{snap.digests.length} recent capture(s)</small>
        </div>
      </header>
      {#if snap.digests.length === 0}
        <p class="rf-empty">No saved wireless digests found yet.</p>
      {:else}
        <div class="rf-digest-list">
          {#each snap.digests.slice(0, 10) as d (d.session_id)}
            <div class="rf-digest-row">
              <div>
                <strong>{d.label}</strong>
                <small>{d.session_id} · {d.mode}</small>
              </div>
              <div class="rf-digest-stats">
                <span>{d.wifi_aps} Wi-Fi</span>
                <span>{d.ble_devices} BLE</span>
                <span class:pill-good={d.guardian_status.includes('Safe')}>{d.guardian_status}</span>
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </section>
  </div>
{/if}

<style>
  .rflab-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
    flex-wrap: wrap;
    padding-bottom: 18px;
  }
  .rflab-head-actions {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }
  .rf-pill {
    padding: 7px 12px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    border: 1px solid #2d3e53;
    background: #1a2433;
    color: #9bb0ca;
  }
  .rf-pill.online {
    background: #133633;
    border-color: #297a70;
    color: #6df2d6;
  }
  .rf-pill.offline {
    background: #2f261b;
    border-color: #634d2f;
    color: #f6ce91;
  }
  .rf-banner {
    padding: 11px 14px;
    border-radius: 8px;
    margin: 0 0 14px;
    font-size: 13px;
    border: 1px solid #2c3c51;
    background: #162130;
    color: #dbe8f8;
  }
  .rf-banner.ok {
    border-color: #266c63;
    background: #112b29;
    color: #79f2da;
  }
  .rf-banner.warn {
    border-color: #6c3844;
    background: #2d1820;
    color: #ffb0be;
  }
  .rf-launch-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    margin-bottom: 20px;
  }
  .rf-launch-bar button {
    display: inline-flex;
    align-items: center;
    gap: 8px;
  }
  .rf-cards {
    margin-bottom: 8px;
  }
  .pill-good {
    background: #133633 !important;
    color: #6df2d6 !important;
  }
  .rf-device-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr));
    gap: 12px;
  }
  .rf-device.dim {
    opacity: 0.65;
  }
  .rf-device small {
    display: block;
    margin-top: 6px;
    color: #8296b0;
    font-size: 11px;
    letter-spacing: 0.3px;
  }
  .rf-split {
    display: grid;
    grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
    gap: 16px;
    margin-top: 24px;
  }
  @media (max-width: 1020px) {
    .rf-split {
      grid-template-columns: minmax(0, 1fr);
    }
  }
  .rf-panel {
    background: #161f2c;
    border: 1px solid #283649;
    border-radius: 10px;
    padding: 18px;
  }
  .rf-panel-head {
    margin-bottom: 12px;
  }
  .rf-panel-head h2 {
    margin: 0 0 4px;
    font-size: 17px;
    color: #e6eef9;
  }
  .rf-panel-head small {
    color: #7f92ab;
    font-size: 11px;
  }
  .rf-briefing-tabs {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 14px;
  }
  .rf-briefing-item {
    text-align: left;
    padding: 8px 11px;
    border-radius: 7px;
    border: 1px solid #2a3a4f;
    background: #1a2535;
    color: #cfe0f4;
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .rf-briefing-item small {
    color: #8397b0;
    font-size: 11px;
  }
  .rf-briefing-item.selected {
    border-color: #2f8b7f;
    background: #143230;
    color: #7af2d9;
  }
  .rf-briefing-body {
    background: #111924;
    border-color: #243347;
    padding: 16px;
  }
  .rf-briefing-body h3 {
    margin: 0 0 6px;
    font-size: 15px;
    color: #70ecd3;
  }
  .rf-briefing-meta {
    margin: 0 0 12px;
    font-size: 12px;
    color: #8498b3;
  }
  .rf-briefing-text {
    white-space: pre-wrap;
    font-size: 13px;
    line-height: 1.55;
    color: #d6e3f3;
    max-height: 360px;
    overflow-y: auto;
  }
  .rf-digest-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .rf-digest-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    padding: 10px 12px;
    border-radius: 8px;
    background: #121a26;
    border: 1px solid #243347;
  }
  .rf-digest-row strong {
    display: block;
    font-size: 13px;
    color: #e4eefb;
  }
  .rf-digest-row small {
    color: #7f92ab;
    font-size: 11px;
  }
  .rf-digest-stats {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
  .rf-digest-stats span {
    background: #202d3f;
    color: #a9bdd6;
    border-radius: 5px;
    padding: 4px 7px;
    font-size: 11px;
  }
  .rf-empty {
    color: #879bb3;
    font-size: 13px;
  }
</style>
