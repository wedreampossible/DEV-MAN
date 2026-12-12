<script lang="ts">
  import { onMount } from 'svelte';
  import StudioIcon from './StudioIcon.svelte';

  type DeviceSummary = { id: string; name: string; role: string; present: boolean; detail: string };
  type RouterSummary = { available: boolean; model: string; status: string; detail: string };
  type LoraNodeRow = { node_id: string; long_name: string; status: string; snr: string; last_heard: string; is_local: boolean };
  type LoraMessageRow = { timestamp: string; direction: string; packet_id: string; text: string };
  type LoraSummary = {
    present: boolean;
    node_name: string;
    node_id: string;
    frequency: string;
    peers_heard: number;
    status: string;
    nodes: LoraNodeRow[];
    messages: LoraMessageRow[];
  };
  type PiHealthSummary = { available: boolean; temp_c: number | null; storage_free_gb: number | null; power_ok: boolean; summary: string };
  type EepromSummary = { available: boolean; update_staged: boolean; current_version: string; latest_version: string; summary: string };
  type WatchdogEvent = { timestamp: string; severity: string; kind: string; summary: string };
  type AdsbAircraft = { hex: string; flight: string; altitude: string; speed: string; messages: number; rssi: string };
  type SpectrumBin = { freq_mhz: number; power_db: number };
  type SdrLiveSummary = {
    active_label: string;
    active_kind: string;
    audio_playing: boolean;
    rms_db: number;
    level_pct: number;
    adsb_running: boolean;
    adsb_frames: number;
    aircraft: AdsbAircraft[];
    sensors_running: boolean;
    sensor_events: string[];
    spectrum_title: string;
    spectrum_bins: SpectrumBin[];
  };
  type DigestSummary = { session_id: string; label: string; mode: string; wifi_aps: number; ble_devices: number; guardian_status: string };
  type BriefingSummary = { session_id: string; title: string; generated_at: string; model: string; preview: string; body: string };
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
    sdr_live: SdrLiveSummary;
    router: RouterSummary;
    lora: LoraSummary;
    pi_health: PiHealthSummary;
    eeprom: EepromSummary;
    car_boot_enabled: boolean;
    usb_gps_connected: boolean;
    ai_online: boolean;
    ai_models: string[];
    watchdog_events: WatchdogEvent[];
    devices: DeviceSummary[];
    digests: DigestSummary[];
    briefings: BriefingSummary[];
    telemetry_source: string;
    field_ops_installed: boolean;
    waterfall_installed: boolean;
    notice: string;
    action_result: Record<string, unknown> | null;
  };
  type TauriApi = { core: { invoke: <T>(command: string, args: object) => Promise<T> } };

  let activeTab = $state<'home' | 'gear' | 'sdr' | 'lora' | 'car'>('home');
  let snap = $state<RfLabSnapshot>();
  let selectedBriefingId = $state('');
  let busy = $state(false);
  let activeTask = $state('');
  let problem = $state('');
  let notice = $state('');
  let mounted = true;

  // Interactive controls state
  let aiQuestion = $state('');
  let aiModel = $state('qwen3.5:9b');
  let aiAnswer = $state('');
  let aiAnswerModel = $state('');
  let fmFreq = $state(101.5);
  let loraText = $state('');
  let loraDest = $state('^all');
  let deviceReadings = $state<Record<string, string>>({});
  let mcuToolsInfo = $state<Array<{ tool: string; installed: boolean }>>([]);

  let activeBriefing = $derived(
    snap?.briefings.find(b => b.session_id === selectedBriefingId) ?? snap?.briefings[0] ?? null
  );

  let specMinMax = $derived.by(() => {
    const bins = snap?.sdr_live.spectrum_bins ?? [];
    if (!bins.length) return { lo: -40, hi: -10 };
    let lo = Infinity;
    let hi = -Infinity;
    for (const b of bins) {
      if (b.power_db < lo) lo = b.power_db;
      if (b.power_db > hi) hi = b.power_db;
    }
    return { lo, hi: Math.max(hi, lo + 6) };
  });

  function tauriApi(): TauriApi {
    const api = (window as Window & { __TAURI__?: TauriApi }).__TAURI__;
    if (!api) throw new Error('Open DEV-MAN Desktop to use the full DEV-OPS workbench.');
    return api;
  }

  function errText(error: unknown): string {
    return error && typeof error === 'object' && 'message' in error ? String(error.message) : String(error);
  }

  async function callDevOps(request: Record<string, unknown>, label = '', quiet = false) {
    if (busy && !quiet) return;
    if (!quiet) {
      busy = true;
      activeTask = label;
      problem = '';
    }
    try {
      const next = await tauriApi().core.invoke<RfLabSnapshot>('rf_lab', { request });
      if (!mounted) return;
      snap = next;
      if (!selectedBriefingId && next.briefings.length > 0) {
        selectedBriefingId = next.briefings[0].session_id;
      }
      if (next.ai_models.length > 0 && !next.ai_models.includes(aiModel)) {
        aiModel = next.ai_models.includes('qwen3.5:9b') ? 'qwen3.5:9b' : next.ai_models[0];
      }
      if (!quiet && next.notice) notice = next.notice;
      if (next.action_result) {
        if (request.action === 'ask_ai' && typeof next.action_result.answer === 'string') {
          aiAnswer = next.action_result.answer;
          aiAnswerModel = String(next.action_result.model ?? aiModel);
        } else if (request.action === 'test_device' && typeof request.device_id === 'string') {
          deviceReadings = {
            ...deviceReadings,
            [request.device_id]: String(next.action_result.summary ?? next.notice),
          };
        } else if (request.action === 'cycle_tdongle_hud') {
          deviceReadings = {
            ...deviceReadings,
            lilygo_tdongle_s3: String(next.action_result.summary ?? next.notice),
          };
        } else if (request.action === 'mcu_firmware_check' && Array.isArray(next.action_result.tools)) {
          mcuToolsInfo = next.action_result.tools as Array<{ tool: string; installed: boolean }>;
        }
      }
    } catch (error) {
      if (mounted && !quiet) problem = errText(error);
    } finally {
      if (mounted && !quiet) {
        busy = false;
        activeTask = '';
      }
    }
  }

  function askStarter(q: string) {
    aiQuestion = q;
    void submitAiQuestion();
  }

  async function submitAiQuestion(event?: SubmitEvent) {
    event?.preventDefault();
    const q = aiQuestion.trim();
    if (!q) return;
    const ctx = [
      `Home Wi-Fi: ${snap?.home_wifi_status ?? ''} (${snap?.home_wifi_detail ?? ''})`,
      `Router: ${snap?.router.model ?? ''} — ${snap?.router.detail ?? ''}`,
      `Connected Gear: ${snap?.connected_gear_count ?? 0} radios`,
      `LoRa: ${snap?.lora.node_name ?? ''} (${snap?.lora.status ?? ''})`,
      activeBriefing ? `Latest Briefing: ${activeBriefing.preview}` : '',
    ].filter(Boolean).join('\n');
    await callDevOps({ action: 'ask_ai', question: q, model: aiModel, context: ctx }, `Asking RTX 5080 AI (${aiModel})…`);
  }

  async function sendLora(event: SubmitEvent) {
    event.preventDefault();
    const txt = loraText.trim();
    if (!txt) return;
    await callDevOps({ action: 'lora_send', text: txt, destination: loraDest }, 'Transmitting over 915 MHz LoRa…');
    loraText = '';
  }

  onMount(() => {
    void callDevOps({ action: 'status' }, 'Connecting to DEV-OPS workbench…');
    const timer = setInterval(() => {
      if (!mounted || busy) return;
      if (activeTab === 'sdr') {
        void callDevOps({ action: 'sdr_live' }, '', true);
      }
    }, 1500);
    return () => {
      mounted = false;
      clearInterval(timer);
    };
  });
</script>

<section class="hero ops-head">
  <div>
    <span class="eyebrow">DEV-OPS · UNIFIED WIRELESS, SDR, LORA &amp; MCU WORKBENCH</span>
    <h1>DEV-OPS</h1>
    <p>
      Full 5-tab RF, SDR, 915 MHz LoRa Meshtastic, OpenWrt router, and RTX 5080 AI security command running natively
      inside Open DEV-MAN — bridging seamlessly to local USB or DEV-NODE's live stream.
    </p>
  </div>
  <div class="ops-head-actions">
    <span class="rf-pill" class:online={snap?.bridge_online} class:offline={!snap?.bridge_online}>
      {#if snap?.bridge_online}
        LIVE STREAM · v{snap.bridge_version} · {snap.connected_gear_count} Radios
      {:else}
        Offline Archive Mode
      {/if}
    </span>
    <button class="secondary" type="button" disabled={busy} onclick={() => callDevOps({ action: 'status' }, 'Refreshing DEV-OPS status…')}>
      Refresh Status
    </button>
    <button class="secondary" type="button" disabled={busy || !snap?.bridge_online} onclick={() => callDevOps({ action: 'open_web_command' }, 'Opening DEV-OPS Live Command (:18443/ui)…')}>
      Web UI (:18443/ui)
    </button>
  </div>
</section>

<nav class="ops-tabs" aria-label="DEV-OPS tabs">
  <button type="button" class:active={activeTab === 'home'} onclick={() => (activeTab = 'home')}>1 · Home &amp; Quick Scan</button>
  <button type="button" class:active={activeTab === 'gear'} onclick={() => (activeTab = 'gear')}>2 · Plugged-In Gear &amp; Firmware</button>
  <button type="button" class:active={activeTab === 'sdr'} onclick={() => (activeTab = 'sdr')}>3 · Radio, Airplanes &amp; SDR</button>
  <button type="button" class:active={activeTab === 'lora'} onclick={() => (activeTab = 'lora')}>4 · LoRa Off-Grid Chat (915 MHz)</button>
  <button type="button" class:active={activeTab === 'car'} onclick={() => (activeTab = 'car')}>5 · Car Mode, Maps &amp; Releases</button>
</nav>

{#if activeTask}<p class="rf-banner info" role="status">{activeTask}</p>{/if}
{#if notice}<p class="rf-banner ok" role="status">{notice}</p>{/if}
{#if problem}<p class="rf-banner warn" role="alert">{problem}</p>{/if}

{#if snap}
  {#if activeTab === 'home'}
    <section class="summary rf-cards" aria-label="Status overview">
      <article>
        <div class="module-title">
          <strong>Home Wi-Fi Guardian</strong>
          <span class:pill-good={snap.home_wifi_status.includes('Safe')}>{snap.home_wifi_status}</span>
        </div>
        <p>{snap.home_wifi_detail}</p>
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
          <strong>Plugged-In Gear</strong>
          <span class:pill-good={snap.connected_gear_count >= 6}>{snap.connected_gear_count} Ready</span>
        </div>
        <p>{snap.remote_host} · {snap.sdr_active_label}</p>
      </article>
      <article>
        <div class="module-title">
          <strong>Pi 5 Thermal &amp; Storage</strong>
          <span class:pill-good={snap.pi_health.available && snap.pi_health.power_ok}>
            {snap.pi_health.available ? (snap.pi_health.power_ok ? 'Cool & Full Power' : 'Check Power') : 'Offline'}
          </span>
        </div>
        <p>{snap.pi_health.summary}</p>
      </article>
    </section>

    <div class="rf-launch-bar">
      <button class="primary" type="button" disabled={busy || !snap.bridge_online} onclick={() => callDevOps({ action: 'full_scan' }, 'Step 1 of 3: Running full 8-radio capture & RTX 5080 AI briefing…')}>
        <StudioIcon name="radio" size={16} /> Scan Everything + RTX 5080 AI Briefing
      </button>
      <button class="secondary" type="button" disabled={busy || !snap.bridge_online} onclick={() => callDevOps({ action: 'quick_scan' }, 'Running 10-second passive Wi-Fi & Bluetooth check…')}>
        <StudioIcon name="check" size={16} /> 10-Second Wi-Fi &amp; Bluetooth Check
      </button>
    </div>

    <div class="rf-split">
      <div class="ops-col">
        <section class="rf-panel">
          <header class="rf-panel-head">
            <div>
              <h2>24/7 Watchdog Security &amp; LoRa Events</h2>
              <small>Continuous passive Home Guardian &amp; Meshtastic monitoring</small>
            </div>
          </header>
          {#if snap.watchdog_events.length === 0}
            <p class="rf-empty">All quiet — zero rogue APs, encryption downgrades, or unexpected RF anomalies logged.</p>
          {:else}
            <div class="rf-digest-list">
              {#each snap.watchdog_events as ev}
                <div class="rf-digest-row">
                  <div>
                    <strong>{ev.kind}</strong>
                    <small>{ev.timestamp}</small>
                  </div>
                  <span class:pill-good={ev.severity === 'SAFE' || ev.severity === 'INFO'}>{ev.severity}</span>
                  <p class="ev-sum">{ev.summary}</p>
                </div>
              {/each}
            </div>
          {/if}
        </section>

        <section class="rf-panel">
          <header class="rf-panel-head">
            <div>
              <h2>Latest AI Security Coach Briefing</h2>
              <small>Synced from {snap.telemetry_source}</small>
            </div>
          </header>
          {#if activeBriefing}
            <article class="rf-briefing-body">
              <h3>{activeBriefing.title}</h3>
              <p class="rf-briefing-meta">{activeBriefing.session_id} · {activeBriefing.model || 'RTX 5080 AI'}</p>
              <div class="rf-briefing-text">{activeBriefing.body}</div>
            </article>
          {:else}
            <p class="rf-empty">Click Scan Everything + RTX 5080 AI Briefing above to generate a fresh plain-English report.</p>
          {/if}
        </section>
      </div>

      <section class="rf-panel">
        <header class="rf-panel-head ops-ai-head">
          <div>
            <h2>Ask RTX 5080 AI Coach</h2>
            <small>{snap.ai_online ? `Local GPU ready (${snap.ai_models.length} model(s))` : 'Local Ollama offline'}</small>
          </div>
          {#if snap.ai_models.length > 0}
            <select bind:value={aiModel} aria-label="AI model">
              {#each snap.ai_models as m}<option value={m}>{m}</option>{/each}
            </select>
          {/if}
        </header>
        <div class="ops-starters">
          <button type="button" disabled={busy} onclick={() => askStarter('Is my home Wi-Fi and OpenWrt router safe right now?')}>Ask: "Is my home Wi-Fi safe right now?"</button>
          <button type="button" disabled={busy} onclick={() => askStarter('Explain what all 8 plugged-in DEV-OPS radios are monitoring.')}>Ask: "Explain what all 8 plugged-in radios see"</button>
          <button type="button" disabled={busy} onclick={() => askStarter('Which Wi-Fi channels have the least interference right now?')}>Ask: "Which Wi-Fi channels are least crowded?"</button>
        </div>
        <div class="ops-ai-answer">
          {#if aiAnswer}
            <strong>RTX 5080 Coach ({aiAnswerModel}):</strong>
            <p>{aiAnswer}</p>
          {:else}
            <p class="rf-empty">Click any starter button above or ask your own question below in plain English.</p>
          {/if}
        </div>
        <form class="ops-inline-form" onsubmit={submitAiQuestion}>
          <input bind:value={aiQuestion} placeholder="Ask about your Wi-Fi, router, SDR, or LoRa…" maxlength="500" />
          <button class="primary" type="submit" disabled={busy || !aiQuestion.trim()}>Ask AI</button>
        </form>
      </section>
    </div>

  {:else if activeTab === 'gear'}
    <div class="rf-launch-bar">
      <button class="primary" type="button" disabled={busy} onclick={() => callDevOps({ action: 'status' }, 'Refreshing plugged-in USB devices…')}>
        Refresh Devices
      </button>
      <button class="secondary" type="button" disabled={busy || !snap.bridge_online} onclick={() => callDevOps({ action: 'cycle_tdongle_hud' }, 'Cycling LILYGO T-Dongle-S3 color LCD screen…')}>
        Flip T-Dongle-S3 Screen Page
      </button>
      <button class="secondary" type="button" disabled={busy} onclick={() => callDevOps({ action: 'mcu_firmware_check' }, 'Checking local MCU flash & backup toolchain…')}>
        MCU Flash Backup / Firmware Check
      </button>
    </div>

    {#if mcuToolsInfo.length > 0}
      <div class="ops-mcu-strip">
        {#each mcuToolsInfo as item}
          <span class="rf-pill" class:online={item.installed} class:offline={!item.installed}>
            {item.tool}: {item.installed ? 'Ready' : 'Not Installed'}
          </span>
        {/each}
      </div>
    {/if}

    <div class="rf-device-grid">
      {#each snap.devices as dev (dev.id)}
        <article class="rf-device" class:dim={!dev.present}>
          <div class="module-title">
            <strong>{dev.name}</strong>
            <span class:pill-good={dev.present}>{dev.present ? 'LIVE' : 'UNPLUGGED'}</span>
          </div>
          <small>{dev.role}</small>
          <p>{deviceReadings[dev.id] ?? dev.detail}</p>
          <div class="dev-card-actions">
            <button
              class="secondary"
              type="button"
              disabled={busy || !dev.present || !snap.bridge_online}
              onclick={() => callDevOps({ action: 'test_device', device_id: dev.id }, `Testing ${dev.name}…`)}
            >
              {dev.present ? 'Test Device' : 'Plug into USB to use'}
            </button>
          </div>
        </article>
      {/each}
    </div>

  {:else if activeTab === 'sdr'}
    <section class="rf-panel sdr-banner">
      <div class="sdr-banner-row">
        <div>
          <strong>Now Active on SDR: {snap.sdr_live.active_label}</strong>
          <small>
            Live Signal Meter: {snap.sdr_live.audio_playing ? `${snap.sdr_live.level_pct}% (${snap.sdr_live.rms_db.toFixed(1)} dBFS)` : 'Idle'}
          </small>
        </div>
        <div class="sdr-meter-wrap">
          <div class="sdr-meter-track"><div class="sdr-meter-fill" style={`width: ${snap.sdr_live.level_pct}%`}></div></div>
          <button class="danger-btn" type="button" disabled={busy || !snap.bridge_online} onclick={() => callDevOps({ action: 'sdr_stop' }, 'Stopping SDR and releasing RTL-SDR Blog V4…')}>
            Stop SDR
          </button>
        </div>
      </div>
    </section>

    <div class="sdr-grid">
      <section class="rf-panel">
        <h3>1 · FM Radio Player (88 – 108 MHz)</h3>
        <div class="preset-row">
          {#each [92.5, 93.3, 96.5, 99.9, 101.5] as f}
            <button type="button" class="chip-btn" disabled={busy || !snap.sdr_detected} onclick={() => { fmFreq = f; void callDevOps({ action: 'sdr_tune_audio', freq_mhz: f, mode: 'wbfm', squelch: 0, label: `FM ${f.toFixed(1)} MHz` }, `Tuning FM ${f.toFixed(1)} MHz…`); }}>
              {f.toFixed(1)}
            </button>
          {/each}
        </div>
        <div class="slider-row">
          <input type="range" min="88.1" max="107.9" step="0.2" bind:value={fmFreq} disabled={!snap.sdr_detected} />
          <strong>{fmFreq.toFixed(1)} MHz</strong>
          <button class="primary" type="button" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_tune_audio', freq_mhz: fmFreq, mode: 'wbfm', squelch: 0, label: `FM ${fmFreq.toFixed(1)} MHz` }, `Streaming FM ${fmFreq.toFixed(1)} MHz…`)}>
            Play Tuned FM
          </button>
        </div>
      </section>

      <section class="rf-panel">
        <h3>2 · NOAA Weather &amp; Airband ATC</h3>
        <div class="preset-row">
          <button class="primary" type="button" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_noaa_auto' }, 'Finding strongest local NOAA Weather station…')}>
            Auto-Find Strongest NOAA Weather
          </button>
          <button type="button" class="chip-btn" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_tune_audio', freq_mhz: 162.55, mode: 'nfm', squelch: 0, label: 'NOAA 162.550 MHz' }, 'Tuning NOAA 162.550 MHz…')}>
            NOAA 162.550
          </button>
        </div>
        <div class="preset-row">
          <button type="button" class="chip-btn" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_tune_audio', freq_mhz: 119.1, mode: 'am', squelch: 15, label: 'Airport Tower 119.1 AM' }, 'Tuning Airport Tower 119.1 AM…')}>Tower 119.1 AM</button>
          <button type="button" class="chip-btn" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_tune_audio', freq_mhz: 122.8, mode: 'am', squelch: 15, label: 'UNICOM 122.8 AM' }, 'Tuning UNICOM 122.8 AM…')}>UNICOM 122.8 AM</button>
          <button type="button" class="chip-btn" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_tune_audio', freq_mhz: 121.5, mode: 'am', squelch: 15, label: 'Aviation Guard 121.5 AM' }, 'Tuning Guard 121.5 AM…')}>Guard 121.5 AM</button>
        </div>
      </section>

      <section class="rf-panel">
        <div class="module-title">
          <h3>3 · Live Airplane Radar (1090 MHz ADS-B)</h3>
          <span class:pill-good={snap.sdr_live.adsb_running}>
            {snap.sdr_live.adsb_running ? `${snap.sdr_live.aircraft.length} Planes · ${snap.sdr_live.adsb_frames} Frames` : 'IDLE'}
          </span>
        </div>
        <div class="preset-row">
          <button class="primary" type="button" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_start_adsb' }, 'Starting 1090 MHz Live Airplane Radar…')}>
            Start Live Airplane Radar
          </button>
        </div>
        {#if snap.sdr_live.aircraft.length === 0}
          <p class="rf-empty">
            {snap.sdr_live.adsb_running ? `Listening on 1090 MHz (${snap.sdr_live.adsb_frames} Mode-S frames heard)…` : 'Click Start to track commercial and private planes overhead.'}
          </p>
        {:else}
          <div class="ops-table-wrap">
            <table class="ops-table">
              <thead><tr><th>ICAO</th><th>Callsign</th><th>Alt</th><th>Speed</th><th>Msgs</th><th>Signal</th></tr></thead>
              <tbody>
                {#each snap.sdr_live.aircraft as ac}
                  <tr><td>{ac.hex}</td><td>{ac.flight}</td><td>{ac.altitude}</td><td>{ac.speed}</td><td>{ac.messages}</td><td>{ac.rssi}</td></tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
      </section>

      <section class="rf-panel">
        <h3>4 · Sensors (`rtl_433`), Spectrum &amp; Pro Waterfalls</h3>
        <div class="preset-row">
          <button class="primary" type="button" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_start_sensors' }, 'Listening for 433 / 915 MHz sensors…')}>433/915 MHz Sensors</button>
          <button type="button" class="chip-btn" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_spectrum_sweep', start_mhz: 88.0, stop_mhz: 108.0 }, 'Sweeping FM Band (88–108 MHz)…')}>Sweep FM</button>
          <button type="button" class="chip-btn" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_spectrum_sweep', start_mhz: 118.0, stop_mhz: 136.0 }, 'Sweeping Airband (118–136 MHz)…')}>Sweep Airband</button>
        </div>
        <div class="spec-box">
          <small>{snap.sdr_live.spectrum_title}</small>
          {#if snap.sdr_live.spectrum_bins.length > 0}
            <div class="spec-bars">
              {#each snap.sdr_live.spectrum_bins as b}
                {@const pct = Math.max(8, Math.min(100, Math.round(((b.power_db - specMinMax.lo) / (specMinMax.hi - specMinMax.lo)) * 100)))}
                <span class="spec-bar" class:hot={pct > 72} style={`height: ${pct}%`} title={`${b.freq_mhz.toFixed(2)} MHz: ${b.power_db.toFixed(1)} dB`}></span>
              {/each}
            </div>
          {/if}
        </div>
        {#if snap.sdr_live.sensor_events.length > 0}
          <ul class="sensor-list">
            {#each snap.sdr_live.sensor_events.slice(0, 5) as ev}<li>{ev}</li>{/each}
          </ul>
        {/if}
        <div class="preset-row">
          <button type="button" class="chip-btn" disabled={busy || !snap.sdr_detected} onclick={() => callDevOps({ action: 'sdr_start_rtltcp' }, 'Starting rtl_tcp://127.0.0.1:1234 raw IQ stream…')}>Stream IQ (:1234)</button>
          <button type="button" class="chip-btn" disabled={busy || !snap.waterfall_installed} onclick={() => callDevOps({ action: 'launch_pro_sdr', app_key: 'gqrx' }, 'Launching GQRX Waterfall…')}>GQRX</button>
          <button type="button" class="chip-btn" disabled={busy} onclick={() => callDevOps({ action: 'launch_pro_sdr', app_key: 'cubicsdr' }, 'Launching CubicSDR…')}>CubicSDR</button>
          <button type="button" class="chip-btn" disabled={busy} onclick={() => callDevOps({ action: 'launch_pro_sdr', app_key: 'inspectrum' }, 'Launching Inspectrum…')}>Inspectrum</button>
        </div>
      </section>
    </div>

  {:else if activeTab === 'lora'}
    <section class="summary rf-cards">
      <article>
        <div class="module-title"><strong>Your Radio</strong><span class:pill-good={snap.lora.present}>{snap.lora.present ? 'ONLINE' : 'OFFLINE'}</span></div>
        <p>{snap.lora.node_name} ({snap.lora.node_id})</p>
      </article>
      <article>
        <div class="module-title"><strong>Frequency &amp; Channel</strong><span class="pill-good">US 915 MHz</span></div>
        <p>{snap.lora.frequency} · Keep 915 MHz antenna attached</p>
      </article>
      <article>
        <div class="module-title"><strong>Nearby Meshtastic Radios</strong><span>{snap.lora.peers_heard} HEARD</span></div>
        <p>{snap.lora.status}</p>
      </article>
    </section>

    <div class="rf-split">
      <section class="rf-panel">
        <header class="rf-panel-head ops-ai-head">
          <div><h2>Nearby LoRa Radios</h2><small>24/7 passive Meshtastic mux listener</small></div>
          <button class="primary" type="button" disabled={busy || !snap.lora.present} onclick={() => callDevOps({ action: 'lora_scan' }, 'Scanning 915 MHz LoRa mesh for nearby radios…')}>
            Scan for Nearby LoRa Radios
          </button>
        </header>
        <div class="ops-table-wrap">
          <table class="ops-table">
            <thead><tr><th>Name</th><th>Node ID</th><th>Role</th><th>SNR</th><th>Last Heard</th></tr></thead>
            <tbody>
              {#each snap.lora.nodes as n}
                <tr><td>{n.long_name}</td><td>{n.node_id}</td><td>{n.status}</td><td>{n.snr}</td><td>{n.last_heard}</td></tr>
              {/each}
              {#if snap.lora.peers_heard === 0}
                <tr><td colspan="5">No external neighbor Meshtastic radios are currently in RF range — listening 24/7.</td></tr>
              {/if}
            </tbody>
          </table>
        </div>
      </section>

      <section class="rf-panel">
        <header class="rf-panel-head">
          <div><h2>Off-Grid Message Feed</h2><small>Broadcast on Channel 0 LongFast or message a discovered node directly</small></div>
        </header>
        <div class="lora-feed">
          {#if snap.lora.messages.length === 0}
            <p class="rf-empty">No recent LoRa text packets logged yet. Send a test check below.</p>
          {:else}
            {#each snap.lora.messages as m}
              <div class="lora-msg">
                <small>[{m.timestamp}] {m.direction} {m.packet_id ? `(Pkt #${m.packet_id})` : ''}</small>
                <span>{m.text}</span>
              </div>
            {/each}
          {/if}
        </div>
        <form class="ops-inline-form" onsubmit={sendLora}>
          <select bind:value={loraDest} aria-label="LoRa destination">
            <option value="^all">Everyone Nearby (Channel 0)</option>
            {#each snap.lora.nodes.filter(n => !n.is_local) as peer}
              <option value={peer.node_id}>{peer.long_name} ({peer.node_id})</option>
            {/each}
          </select>
          <input bind:value={loraText} placeholder="Write a 915 MHz LoRa message…" maxlength="220" />
          <button class="primary" type="submit" disabled={busy || !snap.lora.present || !loraText.trim()}>Send 915 MHz LoRa</button>
        </form>
      </section>
    </div>

  {:else if activeTab === 'car'}
    <section class="summary rf-cards">
      <article>
        <div class="module-title"><strong>USB GPS Map Tagger</strong><span class:pill-good={snap.usb_gps_connected}>{snap.usb_gps_connected ? 'CONNECTED' : 'UNPLUGGED'}</span></div>
        <p>{snap.usb_gps_connected ? 'Auto-tagging mobile scans with GPS coordinates.' : 'Plug in a GT-U7 USB GPS receiver anytime for mobile geo-tagging.'}</p>
      </article>
      <article>
        <div class="module-title"><strong>Headless Car Boot Mode</strong><span class:pill-good={snap.car_boot_enabled}>{snap.car_boot_enabled ? 'ON (CAR MODE)' : 'OFF (DESK MODE)'}</span></div>
        <p>Enable before unplugging your monitor so DEV-NODE auto-scans on USB-C battery.</p>
        <div class="dev-card-actions">
          <button class="secondary" type="button" disabled={busy || !snap.bridge_online} onclick={() => callDevOps({ action: 'car_boot_set', enable: !snap?.car_boot_enabled }, 'Updating Headless Car Boot Mode on DEV-NODE…')}>
            {snap.car_boot_enabled ? 'Switch to Desk Mode (OFF)' : 'Enable Headless Car Boot (ON)'}
          </button>
        </div>
      </article>
      <article>
        <div class="module-title"><strong>Pi 5 Bootloader / EEPROM</strong><span class:pill-good={!snap.eeprom.update_staged}>{snap.eeprom.update_staged ? 'REBOOT STAGED' : 'CURRENT'}</span></div>
        <p>{snap.eeprom.summary}</p>
      </article>
    </section>

    <div class="rf-launch-bar">
      <button class="primary" type="button" disabled={busy || !snap.bridge_online} onclick={() => callDevOps({ action: 'car_wardrive' }, 'Running mobile car wardrive capture on DEV-NODE…')}>
        Start Live Car Wardrive
      </button>
      <button class="secondary" type="button" disabled={busy || !snap.bridge_online} onclick={() => callDevOps({ action: 'test_voice' }, 'Testing Voice Co-Pilot speech announcement…')}>
        Test Voice Co-Pilot
      </button>
      <button class="secondary" type="button" disabled={busy || !snap.bridge_online} onclick={() => callDevOps({ action: 'build_offgrid_kit' }, 'Building & SHA-256 verifying DEV-MAN + DEV-OPS Off-Grid Master Kit…')}>
        Build / Refresh Off-Grid Master Kit
      </button>
      <button class="secondary" type="button" disabled={busy} onclick={() => callDevOps({ action: 'open_release_folder' }, 'Opening DEV-OPS release & maps folder…')}>
        Open DEV-OPS Release Folder
      </button>
      <button class="secondary" type="button" disabled={busy || !snap.field_ops_installed} onclick={() => callDevOps({ action: 'launch_field_ops' }, 'Launching standalone DEV-OPS AppImage…')}>
        Launch Standalone DEV-OPS
      </button>
    </div>

    <div class="rf-split">
      <section class="rf-panel">
        <header class="rf-panel-head"><div><h2>Saved RTX 5080 AI Briefings</h2><small>{snap.briefings.length} briefing(s)</small></div></header>
        <div class="rf-briefing-tabs">
          {#each snap.briefings.slice(0, 8) as b (b.session_id)}
            <button type="button" class="rf-briefing-item" class:selected={activeBriefing?.session_id === b.session_id} onclick={() => (selectedBriefingId = b.session_id)}>
              <strong>{b.session_id}</strong>
              <small>{b.model || 'AI Briefing'}</small>
            </button>
          {/each}
        </div>
        {#if activeBriefing}
          <article class="rf-briefing-body">
            <h3>{activeBriefing.title}</h3>
            <div class="rf-briefing-text">{activeBriefing.body}</div>
          </article>
        {/if}
      </section>

      <section class="rf-panel">
        <header class="rf-panel-head"><div><h2>Saved Scans &amp; GeoJSON Digests</h2><small>{snap.digests.length} recent capture(s)</small></div></header>
        <div class="rf-digest-list">
          {#each snap.digests.slice(0, 12) as d (d.session_id)}
            <div class="rf-digest-row">
              <div><strong>{d.label}</strong><small>{d.session_id} · {d.mode}</small></div>
              <div class="rf-digest-stats">
                <span>{d.wifi_aps} Wi-Fi</span><span>{d.ble_devices} BLE</span>
                <span class:pill-good={d.guardian_status.includes('Safe')}>{d.guardian_status}</span>
              </div>
            </div>
          {/each}
        </div>
      </section>
    </div>
  {/if}
{/if}

<style>
  .ops-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; padding-bottom: 14px; }
  .ops-head-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .ops-tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; border-bottom: 1px solid #263447; padding-bottom: 10px; }
  .ops-tabs button { background: #141e2b; border: 1px solid #26364b; color: #9db2cb; border-radius: 8px; padding: 9px 14px; font-size: 13px; font-weight: 600; cursor: pointer; }
  .ops-tabs button.active { background: #133633; border-color: #2c8a7e; color: #72f2d8; }
  .rf-pill { padding: 7px 12px; border-radius: 999px; font-size: 12px; font-weight: 600; border: 1px solid #2d3e53; background: #1a2433; color: #9bb0ca; }
  .rf-pill.online { background: #133633; border-color: #297a70; color: #6df2d6; }
  .rf-pill.offline { background: #2f261b; border-color: #634d2f; color: #f6ce91; }
  .rf-banner { padding: 11px 14px; border-radius: 8px; margin: 0 0 14px; font-size: 13px; border: 1px solid #2c3c51; background: #162130; color: #dbe8f8; }
  .rf-banner.ok { border-color: #266c63; background: #112b29; color: #79f2da; }
  .rf-banner.warn { border-color: #6c3844; background: #2d1820; color: #ffb0be; }
  .rf-launch-bar { display: flex; flex-wrap: wrap; gap: 10px; margin: 14px 0 18px; }
  .rf-launch-bar button { display: inline-flex; align-items: center; gap: 8px; }
  .rf-cards { margin-bottom: 8px; }
  .pill-good { background: #133633 !important; color: #6df2d6 !important; }
  .rf-device-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 270px), 1fr)); gap: 12px; }
  .rf-device.dim { opacity: 0.62; }
  .rf-device small { display: block; margin-top: 6px; color: #8296b0; font-size: 11px; }
  .dev-card-actions { margin-top: 12px; }
  .ops-mcu-strip { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
  .rf-split { display: grid; grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr); gap: 16px; margin-top: 14px; }
  .ops-col { display: flex; flex-direction: column; gap: 16px; }
  @media (max-width: 1020px) { .rf-split, .sdr-grid { grid-template-columns: minmax(0, 1fr); } }
  .rf-panel { background: #161f2c; border: 1px solid #283649; border-radius: 10px; padding: 16px; }
  .rf-panel h3 { margin: 0 0 10px; font-size: 15px; color: #e2edf9; }
  .rf-panel-head { margin-bottom: 12px; }
  .rf-panel-head h2 { margin: 0 0 4px; font-size: 17px; color: #e6eef9; }
  .rf-panel-head small { color: #7f92ab; font-size: 11px; }
  .ops-ai-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
  .ops-starters { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }
  .ops-starters button { text-align: left; padding: 9px 12px; border-radius: 7px; border: 1px solid #2a3a4f; background: #1a2535; color: #d5e4f7; cursor: pointer; font-size: 13px; }
  .ops-ai-answer { background: #111924; border: 1px solid #243347; border-radius: 8px; padding: 12px; min-height: 120px; max-height: 280px; overflow-y: auto; margin-bottom: 12px; white-space: pre-wrap; font-size: 13px; color: #dce8f7; }
  .ops-inline-form { display: flex; gap: 8px; flex-wrap: wrap; }
  .ops-inline-form input { flex: 1 1 200px; }
  .sdr-banner { margin-bottom: 14px; }
  .sdr-banner-row { display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap; }
  .sdr-banner-row small { display: block; color: #8da2bc; margin-top: 4px; }
  .sdr-meter-wrap { display: flex; align-items: center; gap: 12px; }
  .sdr-meter-track { width: 170px; height: 12px; background: #0e1520; border: 1px solid #283a50; border-radius: 999px; overflow: hidden; }
  .sdr-meter-fill { height: 100%; background: linear-gradient(90deg, #35a8f0, #52e5c7); transition: width 180ms ease; }
  .danger-btn { background: #5a1f2d; border: 1px solid #96394e; color: #ffd4dc; border-radius: 7px; padding: 8px 14px; font-weight: 600; cursor: pointer; }
  .sdr-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
  .preset-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
  .chip-btn { background: #1c2838; border: 1px solid #2c3e55; color: #d5e4f7; border-radius: 7px; padding: 7px 11px; font-size: 12px; cursor: pointer; }
  .slider-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .slider-row input[type="range"] { flex: 1 1 160px; }
  .spec-box { background: #0f1621; border: 1px solid #243347; border-radius: 8px; padding: 10px; margin-bottom: 10px; }
  .spec-box small { display: block; color: #90a7c3; font-size: 11px; margin-bottom: 8px; }
  .spec-bars { display: flex; align-items: flex-end; gap: 2px; height: 68px; }
  .spec-bar { flex: 1; background: #3b89d9; border-radius: 2px 2px 0 0; min-height: 4px; }
  .spec-bar.hot { background: #52e5c7; }
  .sensor-list { margin: 0 0 10px; padding-left: 18px; font-size: 12px; color: #cfe0f5; }
  .ops-table-wrap { overflow-x: auto; }
  .ops-table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .ops-table th, .ops-table td { text-align: left; padding: 7px 8px; border-bottom: 1px solid #233144; color: #d2e0f2; }
  .ops-table th { color: #879cb6; font-weight: 600; }
  .lora-feed { background: #101824; border: 1px solid #243347; border-radius: 8px; padding: 10px; min-height: 150px; max-height: 250px; overflow-y: auto; margin-bottom: 12px; display: flex; flex-direction: column; gap: 8px; }
  .lora-msg { font-size: 13px; color: #dce8f7; }
  .lora-msg small { display: block; color: #6de8cd; font-size: 11px; }
  .rf-briefing-tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
  .rf-briefing-item { text-align: left; padding: 8px 11px; border-radius: 7px; border: 1px solid #2a3a4f; background: #1a2535; color: #cfe0f4; cursor: pointer; display: flex; flex-direction: column; gap: 2px; }
  .rf-briefing-item small { color: #8397b0; font-size: 11px; }
  .rf-briefing-item.selected { border-color: #2f8b7f; background: #143230; color: #7af2d9; }
  .rf-briefing-body { background: #111924; border-color: #243347; padding: 14px; }
  .rf-briefing-body h3 { margin: 0 0 6px; font-size: 15px; color: #70ecd3; }
  .rf-briefing-meta { margin: 0 0 10px; font-size: 12px; color: #8498b3; }
  .rf-briefing-text { white-space: pre-wrap; font-size: 13px; line-height: 1.55; color: #d6e3f3; max-height: 300px; overflow-y: auto; }
  .rf-digest-list { display: flex; flex-direction: column; gap: 8px; }
  .rf-digest-row { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 12px; border-radius: 8px; background: #121a26; border: 1px solid #243347; }
  .rf-digest-row strong { display: block; font-size: 13px; color: #e4eefb; }
  .rf-digest-row small { color: #7f92ab; font-size: 11px; }
  .ev-sum { width: 100%; margin: 4px 0 0; font-size: 12px; color: #b8cae0; }
  .rf-digest-stats { display: flex; gap: 6px; flex-wrap: wrap; }
  .rf-digest-stats span { background: #202d3f; color: #a9bdd6; border-radius: 5px; padding: 4px 7px; font-size: 11px; }
  .rf-empty { color: #879bb3; font-size: 13px; }
</style>
