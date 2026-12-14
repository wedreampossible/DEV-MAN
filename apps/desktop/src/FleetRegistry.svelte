<script lang="ts">
  import { onMount } from 'svelte';
  import DevNas from './DevNas.svelte';
  import StudioIcon from './StudioIcon.svelte';
  import {
    CLI_PROMPT_TEMPLATES,
    FLEET_HOSTS,
    FLEET_TOOLS,
    type EvidenceStatus,
  } from './fleetTemplates';

  type SubTab = 'registry' | 'devnas' | 'prompts';
  type TauriApi = { core: { invoke: <T>(command: string, args: object) => Promise<T> } };

  function tauriInvoke<T>(command: string, args: object): Promise<T> {
    const api = (window as unknown as { __TAURI__?: TauriApi }).__TAURI__;
    if (!api?.core?.invoke) {
      return Promise.reject('Desktop native runtime not detected');
    }
    return api.core.invoke<T>(command, args);
  }

  interface LocalOverrides {
    updated_at?: string;
    hosts?: Record<string, { status?: EvidenceStatus; detail?: string; endpoint?: string }>;
    tools?: Record<string, { status?: EvidenceStatus; version?: string; evidence?: string; sha256?: string }>;
    prompt_vars?: Record<string, string>;
  }

  interface AurgaHubRelease {
    filename: string;
    version: string;
    sha256_short: string;
  }

  interface AurgaHubStatus {
    cloud_online?: boolean;
    cloud_endpoint?: string;
    cloud_users?: number;
    cloud_devices?: number;
    lte_cloud_configured?: boolean;
    update_hub_online?: boolean;
    update_hub_endpoint?: string;
    lte_hub_configured?: boolean;
    target?: {
      observation: 'detected' | 'unavailable' | 'stale' | 'disconnected';
      observed_at_ms: number | null;
      attached_host: string | null;
      hdmi_mode: string | null;
      usb_hid_present: boolean | null;
      audio_volume_pct: number | null;
      browser_desktop_supported: boolean;
      stream_active: boolean | null;
    };
    stream_endpoint?: string;
    stream_online?: boolean;
    release_count?: number;
    releases?: AurgaHubRelease[];
  }

  interface LocalSystemUpdate {
    present?: boolean;
    host?: string;
    mode?: string;
    last_checked_utc?: string;
    reboot_required?: boolean;
    reboot_reason_packages?: string[];
    running_kernel?: string;
    installed_kernel?: string;
    performance_governor?: string;
    performance_mode?: boolean;
  }

  interface NasQuickSnapshot {
    bridge_online?: boolean;
    configured_url?: string;
    services?: { online_count?: number; total_count?: number };
    system_tuning?: {
      performance_mode?: boolean;
      governor?: string;
      nic_speed?: string;
      nic_eee?: string;
      tcp_congestion?: string;
      ram_accel?: { cached_gb?: number; zram_algo?: string; zram_size_gb?: number; ram_transcode_free_gb?: number };
      auto_upgrade?: { reboot_required?: boolean; reboot_packages?: string[]; last_checked_utc?: string };
    };
    nvme_turbo_buffer?: {
      buffer_free_gb?: number;
      last_offload_mbps?: number;
      total_offloaded_files?: number;
      safety_valve_state?: string;
    };
    vault_folders?: {
      vault_free_gb?: number;
      folders?: Record<string, { files_count?: number; human_size?: string }>;
    };
    download_center?: {
      download_speed_human?: string;
      active?: number;
    };
  }

  let subTab = $state<SubTab>('registry');
  let loading = $state(false);
  let statusBanner = $state('');
  let errorBanner = $state('');
  let copiedId = $state('');
  let detected = $state<Record<string, boolean | string>>({});
  let overrides = $state<LocalOverrides>({});
  let aurgaHub = $state<AurgaHubStatus>({});
  let clockMs = $state(Date.now());
  const target = $derived(aurgaHub.target);
  const expired = $derived(target?.observed_at_ms != null && clockMs - target.observed_at_ms > 45_000);
  const current = $derived(!expired && target?.observation === 'detected' ? target : undefined);
  const targetLabel = $derived(expired || target?.observation === 'stale' ? 'Reading expired'
    : target?.observation === 'disconnected' ? 'Stick offline'
    : current?.attached_host === 'EXTERNAL-HDMI-TARGET' ? 'Host unidentified'
    : current?.attached_host ?? 'Target unknown');
  let localUpdate = $state<LocalSystemUpdate>({});
  let nasSnap = $state<NasQuickSnapshot>({});
  let quickDownloadUrl = $state('');
  let quickDownloadCategory = $state('Chrome-Large-Files');
  let expandedPromptId = $state<string>(CLI_PROMPT_TEMPLATES[0].id);

  async function refreshNasQuick() {
    try {
      const snap = await tauriInvoke<{ action_result?: NasQuickSnapshot }>('rf_lab', {
        request: { action: 'dev_nas_status' },
      });
      if (snap?.action_result) {
        nasSnap = snap.action_result;
      }
    } catch {
      // Optional telemetry when offline or in browser preview
    }
  }

  async function queueQuickNasDownload() {
    const clean = quickDownloadUrl.trim();
    if (!clean) {
      errorBanner = 'Paste an HTTP, HTTPS, FTP, or magnet URL to dispatch into the DEV-NAS NVMe Turbo Buffer.';
      return;
    }
    loading = true;
    errorBanner = '';
    try {
      const snap = await tauriInvoke<{ notice?: string; action_result?: { ok?: boolean; message?: string; error?: string } }>('rf_lab', {
        request: {
          action: 'dev_nas_queue_download',
          download_url: clean,
          download_category: quickDownloadCategory,
        },
      });
      if (snap?.action_result?.ok === false) {
        errorBanner = snap.action_result.error || 'DEV-NAS rejected the download URL.';
      } else {
        statusBanner = snap?.action_result?.message || snap?.notice || 'Queued URL into DEV-NAS NVMe Turbo Buffer.';
        quickDownloadUrl = '';
        await refreshNasQuick();
      }
    } catch (e) {
      errorBanner = typeof e === 'string' ? e : 'Could not reach DEV-NAS bridge.';
    } finally {
      loading = false;
    }
  }

  async function refreshRegistry() {
    loading = true;
    errorBanner = '';
    try {
      const snap = await tauriInvoke<{
        status_message?: string;
        notice?: string;
        action_result?: {
          detected?: Record<string, boolean | string>;
          overrides?: LocalOverrides;
          aurga_hub?: AurgaHubStatus;
          local_system_update?: LocalSystemUpdate;
        };
      }>('rf_lab', {
        request: { action: 'fleet_registry' },
      });
      const res = snap?.action_result;
      if (res?.detected) detected = res.detected;
      if (res?.overrides) overrides = res.overrides;
      aurgaHub = res?.aurga_hub ?? {};
      if (res?.local_system_update) localUpdate = res.local_system_update;
      void refreshNasQuick();
      if (!statusBanner && (snap?.status_message || snap?.notice)) {
        statusBanner = snap?.status_message || snap?.notice || '';
      }
    } catch {
      statusBanner = 'Browser preview mode — native 1-click app launching is available inside Open DEV-MAN.';
    } finally {
      loading = false;
    }
  }

  async function probeAurgaHub() {
    loading = true;
    errorBanner = '';
    try {
      const snap = await tauriInvoke<{
        status_message?: string;
        notice?: string;
        action_result?: {
          detected?: Record<string, boolean | string>;
          overrides?: LocalOverrides;
          aurga_hub?: AurgaHubStatus;
        };
      }>('rf_lab', {
        request: { action: 'aurga_hub_status' },
      });
      const res = snap?.action_result;
      if (res?.detected) detected = res.detected;
      if (res?.overrides) overrides = res.overrides;
      aurgaHub = res?.aurga_hub ?? {};
      statusBanner = snap?.status_message || snap?.notice || 'Probed AURGA Private Cloud & DEV-ROUTER Update Hub.';
    } catch (e) {
      aurgaHub = {};
      errorBanner = typeof e === 'string' ? e : 'Could not probe AURGA Private Cloud & DEV-ROUTER Update Hub.';
    } finally {
      loading = false;
    }
  }

  async function launchApp(key: string) {
    errorBanner = '';
    try {
      const snap = await tauriInvoke<{ status_message?: string; action_result?: { detected?: Record<string, boolean | string>; overrides?: LocalOverrides } }>('rf_lab', {
        request: { action: 'launch_fleet_app', app_key: key },
      });
      statusBanner = snap?.status_message || 'Launched application.';
      if (snap?.action_result?.detected) detected = snap.action_result.detected;
    } catch (e) {
      errorBanner = typeof e === 'string' ? e : 'Could not launch this tool on the current computer.';
    }
  }

  function effectiveToolStatus(id: string, fallback: EvidenceStatus, detectKey?: string): EvidenceStatus {
    const ov = overrides.tools?.[id]?.status;
    if (ov) return ov;
    if (detectKey && detected[detectKey] === true && fallback === 'PENDING') return 'DONE';
    return fallback;
  }

  function hostOverride(id: string) {
    return overrides.hosts?.[id];
  }

  function badgeClass(st: EvidenceStatus): string {
    switch (st) {
      case 'DONE':
        return 'badge-done';
      case 'IN PROGRESS':
        return 'badge-progress';
      case 'ON HOLD':
        return 'badge-hold';
      case 'UNCONFIRMED':
        return 'badge-unconfirmed';
      default:
        return 'badge-pending';
    }
  }

  const DEFAULT_PROMPT_VARS: Record<string, string> = {
    OWNER_NAME: 'Owner',
    DEV_NAS_DEVICE: 'DEV-NAS (Intel NUC11PAHi5)',
    DEV_NAS_HOME: '~',
    DEV_NAS_MEDIA: '/run/media/$USER',
  };

  function hydratePrompt(body: string): string {
    let out = body;
    const vars = { ...DEFAULT_PROMPT_VARS, ...(overrides.prompt_vars || {}) };
    for (const [k, v] of Object.entries(vars)) {
      if (v) out = out.replaceAll(`<${k}>`, v);
    }
    return out;
  }

  async function copyPrompt(id: string, body: string) {
    const text = hydratePrompt(body);
    try {
      await navigator.clipboard.writeText(text);
      copiedId = id;
      statusBanner = 'Copied paste-ready CLI prompt template to clipboard.';
      setTimeout(() => {
        if (copiedId === id) copiedId = '';
      }, 2500);
    } catch {
      errorBanner = 'Clipboard write was blocked — select and copy from the template box below.';
    }
  }

  onMount(() => {
    void refreshRegistry();
    const timer = window.setInterval(() => { clockMs = Date.now(); }, 1000);
    return () => window.clearInterval(timer);
  });
</script>

<section class="hero fleet-hero">
  <div class="hero-row">
    <div>
      <h1>Fleet & Tools Registry</h1>
      <p>
        Plain-English source of truth across all fleet hosts, verified local desktop apps, strict never-sync safety
        boundaries, and copyable paste-ready Antigravity / Muse CLI prompt templates.
      </p>
    </div>
    <div class="hero-actions">
      <button class="plain-button" type="button" onclick={refreshRegistry} disabled={loading}>
        <StudioIcon name="check" size={16} /> {loading ? 'Checking…' : 'Refresh Local Checks'}
      </button>
      <button class="plain-button" type="button" onclick={() => launchApp('dev_library_folder')}>
        <StudioIcon name="folder" size={16} /> Open Development Library
      </button>
    </div>
  </div>
  <div class="tab-strip" role="tablist" aria-label="Fleet Registry views">
    <button
      type="button"
      role="tab"
      aria-selected={subTab === 'registry'}
      class:active={subTab === 'registry'}
      onclick={() => (subTab = 'registry')}
    >
      Hosts & Verified Apps ({FLEET_TOOLS.length})
    </button>
    <button
      type="button"
      role="tab"
      aria-selected={subTab === 'devnas'}
      class:active={subTab === 'devnas'}
      onclick={() => (subTab = 'devnas')}
    >
      DEV-NAS Control Panel
    </button>
    <button
      type="button"
      role="tab"
      aria-selected={subTab === 'prompts'}
      class:active={subTab === 'prompts'}
      onclick={() => (subTab = 'prompts')}
    >
      CLI Prompt Studio ({CLI_PROMPT_TEMPLATES.length} Templates)
    </button>
  </div>
</section>

{#if statusBanner}
  <div class="banner banner-ok" role="status">{statusBanner}</div>
{/if}
{#if errorBanner}
  <div class="banner banner-err" role="alert">{errorBanner}</div>
{/if}

<article class="safety-strip">
  <strong>Active Safety Guardrails:</strong>
  <span>One mutating agent per repo</span> ·
  <span>Device backups (<code>~/Phone-Backups 0700</code>, <code>~/ESP32-Backups 0700</code>, <code>MCU-Flash</code>) &amp; secrets NEVER sync</span> ·
  <span>Play Integrity spoofing permanently excluded</span> ·
  <span><code>DEV-CLOUD</code> &amp; collaborator sharing ON HOLD</span>
</article>

{#if localUpdate.performance_governor || localUpdate.present}
  <article class="workstation-maint-strip">
    <div class="kvm-pill-row">
      <span class={`status-badge ${localUpdate.performance_mode ? 'badge-done' : 'badge-progress'}`}>
        This Workstation{localUpdate.host ? ` (${localUpdate.host})` : ''}: CPU {(localUpdate.performance_governor || 'unknown').toUpperCase()}
      </span>
      <span class={`status-badge ${localUpdate.reboot_required ? 'badge-pending' : 'badge-done'}`}>
        {localUpdate.reboot_required
          ? `REBOOT NEEDED (${(localUpdate.reboot_reason_packages || []).join(', ') || 'system update'})`
          : 'DAILY & PRE-REBOOT APT: UP TO DATE'}
      </span>
      {#if localUpdate.running_kernel}
        <span class="status-badge badge-unconfirmed">Kernel: {localUpdate.running_kernel}</span>
      {/if}
      {#if localUpdate.last_checked_utc}
        <span class="status-badge badge-unconfirmed">Checked: {localUpdate.last_checked_utc}</span>
      {/if}
    </div>
  </article>
{/if}

{#if subTab === 'registry'}
  <section class="fleet-section">
    <article class="fleet-card aurga-featured-card">
      <div class="card-top">
        <div>
          <span class="cat-tag">DEV-CAST and device updates</span>
          <h2>DEV-CAST Universal HDMI KVM &amp; Multi-Viewer Broadcast Hub</h2>
        </div>
        <span class="status-badge badge-progress">Plugged into {targetLabel}</span>
      </div>
      <p class="desc">
        Open the viewer to check the physical HDMI feed. The browser desktop controls DEV-NODE only.
        {#if target?.observed_at_ms}
          Last observed {new Date(target.observed_at_ms).toLocaleString()}.
        {/if}
      </p>
      <div class="kvm-pill-row">
        <span class="status-badge badge-progress">HDMI {current?.hdmi_mode ?? 'unconfirmed'}</span>
        <span class="status-badge badge-progress">USB input {current?.usb_hid_present == null ? 'unconfirmed' : current.usb_hid_present ? 'detected' : 'absent'}</span>
        <span class="status-badge badge-progress">Output volume {current?.audio_volume_pct == null ? 'unconfirmed' : current.audio_volume_pct + '%'}</span>
        <span class={`status-badge ${aurgaHub.cloud_online ? 'badge-done' : 'badge-pending'}`}>
          Private Cloud (:18480/:8448): {aurgaHub.cloud_online ? `ONLINE (${aurgaHub.cloud_users ?? 0} users · ${aurgaHub.cloud_devices ?? 0} bound)` : 'STANDBY'}
        </span>
        <span class={`status-badge ${current ? 'badge-done' : 'badge-progress'}`}>
          {current ? 'RELAY READY' : 'Relay unconfirmed'}
        </span>
        <span class={`status-badge ${current?.stream_active === true ? 'badge-done' : 'badge-pending'}`}>
          {current?.stream_active === true ? 'STREAMING LIVE' : current?.stream_active === false ? 'Stream inactive' : 'Stream unconfirmed'}
        </span>
        <span class={`status-badge ${aurgaHub.update_hub_online ? 'badge-done' : 'badge-pending'}`}>
          DEV-ROUTER Update Hub (:18488/:8488): {aurgaHub.update_hub_online ? `ONLINE (${aurgaHub.release_count ?? 0} SHA-256 artifacts)` : 'STANDBY'}
        </span>
      </div>
      {#if aurgaHub.releases?.length}
        <p class="evidence-line">
          <strong>Published SHA-256 Fleet Artifacts:</strong>
          {#each aurgaHub.releases as rel, idx}
            <code>{rel.filename}{rel.version ? ` (${rel.version})` : ''} [{rel.sha256_short}…]</code>{idx + 1 < aurgaHub.releases.length ? ' · ' : ''}
          {/each}
        </p>
      {/if}
      <div class="card-actions">
        <button
          type="button"
          class="primary-btn"
          disabled={detected.aurga_viewer !== true}
          onclick={() => launchApp('aurga_viewer')}
        >
          Open AURGA Viewer
        </button>
        <button
          type="button"
          class="secondary-btn"
          disabled={detected.aurga_lab !== true}
          onclick={() => launchApp('aurga_hardware_lab')}
        >
          Open AURGA Hardware Lab
        </button>
        <button type="button" class="secondary-btn" disabled={detected.devcast_studio !== true} onclick={() => launchApp('devcast_studio')}>
          Open DEV-CAST Studio &amp; Viewer
        </button>
        {#each [['devcast_wifi', 'Scan / Switch Wi-Fi'], ['devcast_hardware', 'Video & audio settings'], ['devcast_record', 'Record to DEV-NAS…']] as entry}
          <button type="button" class="secondary-btn" disabled={detected.devcast_studio !== true} onclick={() => launchApp(entry[0])}>
            {entry[1]}
          </button>
        {/each}
        <button type="button" class="secondary-btn" disabled={current?.browser_desktop_supported !== true} onclick={() => launchApp('browser_remote_kvm')}>
          DEV-NODE Local Desktop{current?.browser_desktop_supported ? '' : ' unavailable'}
        </button>
        <button type="button" class="secondary-btn" onclick={() => launchApp('dev_router_update_hub')}>
          Open DEV-ROUTER Update Hub
        </button>
        <button type="button" class="secondary-btn" onclick={() => launchApp('aurga_private_cloud')}>
          Open Private Cloud (:18480)
        </button>
        <button type="button" class="secondary-btn" onclick={probeAurgaHub} disabled={loading}>
          {loading ? 'Probing…' : 'Probe Live Hub Status'}
        </button>
      </div>
    </article>

    <article class="fleet-card aurga-featured-card" style="margin-top: 0.9rem;">
      <div class="card-top">
        <div>
          <span class="cat-tag">2.5GbE SMB3 / NFSv4.2 · 256 GB NVMe Turbo Buffer &rarr; 1 TB SATA-III SSD · 16 GB RAM Accel</span>
          <h2>DEV-NAS 24/7 NVMe-Buffered Media &amp; Download Center</h2>
        </div>
        <span class={`status-badge ${nasSnap.system_tuning?.auto_upgrade?.reboot_required ? 'badge-pending' : nasSnap.bridge_online ? 'badge-done' : 'badge-progress'}`}>
          {#if nasSnap.system_tuning?.auto_upgrade?.reboot_required}
            DEV-NAS: REBOOT NEEDED
          {:else if nasSnap.bridge_online}
            ONLINE · {nasSnap.services?.online_count ?? 12}/{nasSnap.services?.total_count ?? 12} SERVICES · UP TO DATE
          {:else}
            READY (:18445)
          {/if}
        </span>
      </div>
      <p class="desc">
        Always-on <strong>2.5GbE</strong> media &amp; large-file download vault with <strong>CPU Performance Mode</strong>,
        <strong>16 GB RAM</strong> acceleration (<code>zram lz4</code> + 4 GiB <code>/mnt/ram-transcodes</code> tmpfs),
        <strong>256 GB PCIe NVMe Turbo Buffer &rarr; 1 TB SSD sequential offloader</strong> (35 GiB safety valve), and
        daily + pre-reboot <code>apt upgrade</code> notifications.
      </p>
      {#if nasSnap.bridge_online}
        <div class="kvm-pill-row">
          <span class="status-badge badge-done">
            Perf: {(nasSnap.system_tuning?.governor || 'performance').toUpperCase()} · {nasSnap.system_tuning?.nic_speed || '2500Mb/s'} EEE={nasSnap.system_tuning?.nic_eee || 'off'} · {(nasSnap.system_tuning?.tcp_congestion || 'bbr').toUpperCase()}
          </span>
          <span class="status-badge badge-done">
            NVMe Buffer: {nasSnap.nvme_turbo_buffer?.buffer_free_gb ?? 0} GiB free · Offload: {nasSnap.nvme_turbo_buffer?.last_offload_mbps ? `${nasSnap.nvme_turbo_buffer.last_offload_mbps} MB/s` : 'Armed'}
          </span>
          <span class="status-badge badge-done">
            RAM Cache: {nasSnap.system_tuning?.ram_accel?.cached_gb ?? 0} GiB · zram {nasSnap.system_tuning?.ram_accel?.zram_algo || 'lz4'} · 1 TB Vault: {nasSnap.vault_folders?.vault_free_gb ?? 0} GiB free
          </span>
          {#each ['Photos', 'Videos (Recorded)', 'Movies', 'Shows', 'Downloads'] as vf}
            {#if nasSnap.vault_folders?.folders?.[vf]}
              <span class="status-badge badge-progress">
                {vf}: {nasSnap.vault_folders.folders[vf].files_count ?? 0} ({nasSnap.vault_folders.folders[vf].human_size || '0 B'})
              </span>
            {/if}
          {/each}
        </div>
      {/if}
      <div class="quick-dl-bar">
        <select bind:value={quickDownloadCategory} aria-label="DEV-NAS destination folder">
          <option value="Chrome-Large-Files">Downloads / Chrome-Large-Files</option>
          <option value="ISOs-and-OS-Images">Downloads / ISOs-and-OS-Images</option>
          <option value="AI-Models-GGUF">Downloads / AI-Models-GGUF</option>
          <option value="Movies">Movies</option>
          <option value="Shows">Shows</option>
          <option value="Videos (Recorded)">Videos (Recorded)</option>
          <option value="Photos">Photos</option>
        </select>
        <input
          type="text"
          bind:value={quickDownloadUrl}
          placeholder="Paste large HTTP/HTTPS/FTP URL or magnet:?xt=... straight to DEV-NAS NVMe Turbo Buffer"
          aria-label="URL or magnet link for DEV-NAS NVMe Turbo Buffer"
        />
        <button type="button" class="primary-btn" onclick={queueQuickNasDownload} disabled={loading}>
          Send to NVMe Buffer
        </button>
      </div>
      <div class="card-actions">
        <button type="button" class="primary-btn" onclick={() => launchApp('dev_nas_jellyfin')}>
          Jellyfin
        </button>
        <button type="button" class="primary-btn" onclick={() => launchApp('dev_nas_nextcloud')}>
          Nextcloud
        </button>
        <button type="button" class="secondary-btn" onclick={() => launchApp('dev_nas_ariang')}>
          AriaNg
        </button>
        <button type="button" class="secondary-btn" onclick={() => launchApp('dev_nas_qbittorrent')}>
          qBittorrent
        </button>
        <button type="button" class="secondary-btn" onclick={() => launchApp('dev_nas_filebrowser')}>
          FileBrowser
        </button>
        <button type="button" class="secondary-btn" onclick={() => launchApp('dev_nas_shared_folders')}>
          Open 2.5G Shared Folders
        </button>
        <button type="button" class="secondary-btn" onclick={() => (subTab = 'devnas')}>
          Full DEV-NAS Panel
        </button>
      </div>
    </article>
  </section>

  <section class="fleet-section">
    <div class="section-head">
      <h2>Fleet Hosts</h2>
      {#if overrides.updated_at}
        <span class="meta-note">Local evidence verified: {overrides.updated_at}</span>
      {/if}
    </div>
    <div class="card-grid host-grid">
      {#each FLEET_HOSTS as host}
        {@const ov = hostOverride(host.id)}
        {@const st = ov?.status ?? host.defaultStatus}
        <article class="fleet-card">
          <div class="card-top">
            <h3>{host.name}</h3>
            <span class={`status-badge ${badgeClass(st)}`}>{st}</span>
          </div>
          <p class="subline">{host.hardware}</p>
          <p class="subline muted">{host.os}</p>
          <p class="desc">{host.role}</p>
          {#if ov?.endpoint}
            <p class="evidence-line"><strong>Verified Endpoint:</strong> <code>{ov.endpoint}</code></p>
          {/if}
          {#if ov?.detail}
            <p class="evidence-line"><strong>Live Check:</strong> {ov.detail}</p>
          {/if}
          <p class="guard-line">{host.syncRule}</p>
        </article>
      {/each}
    </div>
  </section>

  <section class="fleet-section">
    <div class="section-head">
      <h2>Verified Tools, Apps &amp; Specs</h2>
      <span class="meta-note">
        Statuses strictly follow live disk/device evidence: DONE · IN PROGRESS · PENDING · UNCONFIRMED · ON HOLD
      </span>
    </div>
    <div class="card-grid tool-grid">
      {#each FLEET_TOOLS as tool}
        {@const st = effectiveToolStatus(tool.id, tool.defaultStatus, tool.detectKey)}
        {@const ov = overrides.tools?.[tool.id]}
        {@const presentLocal = tool.detectKey ? detected[tool.detectKey] === true : false}
        <article class="fleet-card">
          <div class="card-top">
            <div>
              <span class="cat-tag">{tool.category}</span>
              <h3>{tool.name}</h3>
            </div>
            <span class={`status-badge ${badgeClass(st)}`}>{st}</span>
          </div>
          <p class="desc">{tool.summary}</p>
          {#if ov?.version}
            <p class="evidence-line"><strong>Verified Version:</strong> {ov.version}</p>
          {/if}
          {#if ov?.evidence}
            <p class="evidence-line"><strong>Evidence:</strong> {ov.evidence}</p>
          {/if}
          {#if ov?.sha256}
            <p class="evidence-line"><strong>SHA-256:</strong> <code>{ov.sha256}</code></p>
          {/if}
          {#if tool.details?.length}
            <ul class="spec-list">
              {#each tool.details as item}
                <li>{item}</li>
              {/each}
            </ul>
          {/if}
          <p class="guard-line">{tool.safetyNote}</p>
          {#if tool.launchKey || tool.folderKey}
            <div class="card-actions">
              {#if tool.launchKey}
                <button
                  type="button"
                  class="primary-btn"
                  disabled={tool.detectKey ? !presentLocal : false}
                  onclick={() => launchApp(tool.launchKey!)}
                >
                  {tool.launchLabel || 'Launch App'}
                </button>
              {/if}
              {#if tool.folderKey}
                <button
                  type="button"
                  class="secondary-btn"
                  onclick={() => launchApp(tool.folderKey!)}
                >
                  {tool.folderLabel || 'Open Folder'}
                </button>
              {/if}
            </div>
          {/if}
        </article>
      {/each}
    </div>
  </section>
{:else if subTab === 'devnas'}
  <DevNas embedded={true} />
{:else}
  <section class="fleet-section">
    <div class="section-head">
      <h2>Paste-Ready Antigravity / Muse CLI Prompt Templates</h2>
      <span class="meta-note">
        Every template enforces scan-before-install, official SHA-256 verify, watcher retry loop, zero secret sync, one
        mutating agent per repo, desktop icon + labelled folder link where an app is built, and an explicit write/delete
        confirmation ("Nothing flashed, wiped, formatted, or deleted", naming any owner-confirmed exception).
      </span>
    </div>
    <div class="prompt-stack">
      {#each CLI_PROMPT_TEMPLATES as tpl}
        <article class="prompt-card">
          <div class="prompt-head">
            <div>
              <span class="cat-tag">Template {tpl.number} · {tpl.pasteTarget}</span>
              <h3>{tpl.title}</h3>
              <p class="subline muted">
                <strong>Device:</strong> {hydratePrompt(tpl.device)} · <strong>Folder:</strong> <code>{hydratePrompt(tpl.folder)}</code>
              </p>
            </div>
            <div class="prompt-btns">
              <button
                type="button"
                class="primary-btn"
                onclick={() => copyPrompt(tpl.id, tpl.body)}
              >
                {copiedId === tpl.id ? 'Copied!' : 'Copy Prompt'}
              </button>
              <button
                type="button"
                class="secondary-btn"
                onclick={() => (expandedPromptId = expandedPromptId === tpl.id ? '' : tpl.id)}
              >
                {expandedPromptId === tpl.id ? 'Hide Text' : 'Preview'}
              </button>
            </div>
          </div>
          {#if expandedPromptId === tpl.id}
            <pre class="prompt-pre">{hydratePrompt(tpl.body)}</pre>
          {/if}
        </article>
      {/each}
    </div>
  </section>
{/if}

<style>
  .fleet-hero {
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
  }
  .hero-row {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-start;
    gap: 1rem;
  }
  .hero-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }
  .tab-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }
  .tab-strip button {
    border: 1px solid rgba(120, 145, 175, 0.35);
    background: rgba(20, 30, 44, 0.45);
    color: inherit;
    padding: 0.5rem 0.95rem;
    border-radius: 9px;
    font-weight: 600;
    cursor: pointer;
  }
  .tab-strip button.active {
    background: #1b6b63;
    border-color: #4bd6c2;
    color: #fff;
  }
  .banner {
    padding: 0.65rem 0.9rem;
    border-radius: 9px;
    margin-bottom: 0.85rem;
    font-size: 0.92rem;
  }
  .banner-ok {
    background: rgba(27, 107, 99, 0.18);
    border: 1px solid rgba(75, 214, 194, 0.45);
  }
  .banner-err {
    background: rgba(185, 55, 55, 0.18);
    border: 1px solid rgba(235, 95, 95, 0.5);
  }
  .safety-strip {
    padding: 0.7rem 0.95rem;
    border-radius: 10px;
    border: 1px solid rgba(242, 184, 75, 0.38);
    background: rgba(242, 184, 75, 0.08);
    font-size: 0.86rem;
    line-height: 1.5;
    margin-bottom: 0.75rem;
  }
  .workstation-maint-strip {
    padding: 0.55rem 0.85rem;
    border-radius: 10px;
    border: 1px solid rgba(75, 214, 194, 0.38);
    background: rgba(18, 36, 48, 0.6);
    margin-bottom: 1.1rem;
  }
  .quick-dl-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    margin: 0.25rem 0;
  }
  .quick-dl-bar select {
    padding: 0.42rem 0.6rem;
    border-radius: 8px;
    border: 1px solid rgba(75, 214, 194, 0.45);
    background: rgba(10, 18, 28, 0.92);
    color: inherit;
    font-weight: 600;
  }
  .quick-dl-bar input {
    flex: 1 1 240px;
    padding: 0.42rem 0.7rem;
    border-radius: 8px;
    border: 1px solid rgba(125, 148, 178, 0.35);
    background: rgba(10, 15, 24, 0.82);
    color: inherit;
  }
  .fleet-section {
    margin-bottom: 1.5rem;
  }
  .section-head {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: baseline;
    gap: 0.5rem;
    margin-bottom: 0.75rem;
  }
  .meta-note {
    font-size: 0.83rem;
    opacity: 0.78;
  }
  .card-grid {
    display: grid;
    gap: 0.9rem;
    grid-template-columns: repeat(auto-fit, minmax(290px, 1fr));
  }
  .fleet-card,
  .prompt-card {
    border: 1px solid rgba(125, 148, 178, 0.25);
    border-radius: 12px;
    padding: 1rem;
    background: rgba(18, 25, 36, 0.55);
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
  }
  .aurga-featured-card {
    border-color: rgba(75, 214, 194, 0.45);
    background: linear-gradient(145deg, rgba(16, 34, 48, 0.85), rgba(18, 25, 36, 0.92));
  }
  .aurga-featured-card h2 {
    margin: 0.15rem 0 0;
    font-size: 1.12rem;
  }
  .kvm-pill-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin: 0.2rem 0;
  }
  .card-top,
  .prompt-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 0.75rem;
  }
  .fleet-card h3,
  .prompt-card h3 {
    margin: 0.1rem 0 0;
    font-size: 1.02rem;
  }
  .cat-tag {
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    opacity: 0.75;
    font-weight: 700;
  }
  .status-badge {
    font-size: 0.72rem;
    font-weight: 800;
    padding: 0.22rem 0.55rem;
    border-radius: 999px;
    white-space: nowrap;
    letter-spacing: 0.04em;
  }
  .badge-done {
    background: rgba(34, 158, 114, 0.24);
    color: #6df0c2;
    border: 1px solid rgba(72, 222, 168, 0.5);
  }
  .badge-progress {
    background: rgba(58, 134, 232, 0.24);
    color: #93c5ff;
    border: 1px solid rgba(108, 174, 255, 0.5);
  }
  .badge-pending {
    background: rgba(235, 175, 58, 0.2);
    color: #f8d27a;
    border: 1px solid rgba(242, 195, 92, 0.5);
  }
  .badge-hold {
    background: rgba(214, 88, 88, 0.2);
    color: #ff9f9f;
    border: 1px solid rgba(235, 112, 112, 0.5);
  }
  .badge-unconfirmed {
    background: rgba(155, 165, 180, 0.2);
    color: #d0d7e2;
    border: 1px solid rgba(170, 180, 195, 0.45);
  }
  .subline {
    margin: 0;
    font-size: 0.85rem;
  }
  .muted {
    opacity: 0.78;
  }
  .desc {
    margin: 0;
    font-size: 0.89rem;
    line-height: 1.45;
  }
  .evidence-line {
    margin: 0;
    font-size: 0.82rem;
    line-height: 1.4;
    word-break: break-word;
  }
  .guard-line {
    margin: 0;
    font-size: 0.79rem;
    opacity: 0.82;
    border-left: 2px solid rgba(242, 184, 75, 0.55);
    padding-left: 0.55rem;
  }
  .spec-list {
    margin: 0.1rem 0 0.2rem 1.1rem;
    padding: 0;
    font-size: 0.82rem;
    line-height: 1.4;
  }
  .card-actions,
  .prompt-btns {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    margin-top: auto;
    padding-top: 0.35rem;
  }
  .primary-btn,
  .secondary-btn {
    border-radius: 8px;
    padding: 0.42rem 0.82rem;
    font-size: 0.84rem;
    font-weight: 600;
    cursor: pointer;
  }
  .primary-btn {
    background: #1b6b63;
    border: 1px solid #4bd6c2;
    color: #fff;
  }
  .primary-btn:disabled {
    opacity: 0.45;
    cursor: not-allowed;
  }
  .secondary-btn {
    background: transparent;
    border: 1px solid rgba(145, 168, 196, 0.42);
    color: inherit;
  }
  .prompt-stack {
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
  }
  .prompt-pre {
    margin: 0.5rem 0 0;
    padding: 0.85rem;
    border-radius: 9px;
    background: rgba(8, 12, 19, 0.82);
    border: 1px solid rgba(120, 145, 175, 0.28);
    font-size: 0.8rem;
    line-height: 1.45;
    white-space: pre-wrap;
    word-break: break-word;
    max-height: 360px;
    overflow: auto;
  }
</style>
