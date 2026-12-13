<script lang="ts">
  import { onMount } from 'svelte';
  import StudioIcon from './StudioIcon.svelte';

  let { embedded = false }: { embedded?: boolean } = $props();

  type TauriApi = { core: { invoke: <T>(command: string, args: object) => Promise<T> } };

  function tauriInvoke<T>(command: string, args: object): Promise<T> {
    const api = (window as unknown as { __TAURI__?: TauriApi }).__TAURI__;
    if (!api?.core?.invoke) {
      return Promise.reject('Desktop native runtime not detected');
    }
    return api.core.invoke<T>(command, args);
  }

  interface DiskMeter {
    label?: string;
    path?: string;
    mounted?: boolean;
    total_gb?: number;
    used_gb?: number;
    free_gb?: number;
    percent?: number;
  }

  interface ServiceItem {
    id: string;
    name: string;
    port: number;
    online: boolean;
    status: string;
    url?: string;
  }

  interface DownloadItem {
    gid: string;
    name: string;
    status: string;
    percent: number;
    speed_bps?: number;
  }

  interface VaultFolderEntry {
    path?: string;
    exists?: boolean;
    files_count?: number;
    total_bytes?: number;
    human_size?: string;
    subfolders?: string[];
  }

  interface NasPayload {
    ok?: boolean;
    version?: string;
    configured_url?: string;
    bridge_online?: boolean;
    error?: string;
    storage?: {
      vault?: DiskMeter;
      internal?: DiskMeter;
      memory?: { ram_total_mb?: number; ram_available_mb?: number; swap_total_mb?: number };
    };
    services?: {
      online_count?: number;
      total_count?: number;
      vaapi_render_node?: boolean;
      services?: ServiceItem[];
    };
    downloads?: {
      aria2_online?: boolean;
      num_active?: number;
      num_waiting?: number;
      num_stopped?: number;
      download_speed_bps?: number;
      active?: DownloadItem[];
      waiting?: DownloadItem[];
      recent?: DownloadItem[];
    };
    system_tuning?: {
      performance_mode?: boolean;
      governor?: string;
      sata_lpm?: string;
      nic?: string;
      nic_speed?: string;
      nic_eee?: string;
      tcp_congestion?: string;
      ram_accel?: {
        total_gb?: number;
        available_gb?: number;
        cached_gb?: number;
        zram_active?: boolean;
        zram_algo?: string;
        zram_size_gb?: number;
        ram_transcode_free_gb?: number;
        ram_transcode_total_gb?: number;
      };
      auto_upgrade?: {
        daily_timer_active?: boolean;
        pre_reboot_hook_active?: boolean;
        last_checked_utc?: string;
        reboot_required?: boolean;
        reboot_packages?: string[];
        running_kernel?: string;
        installed_kernel?: string;
      };
    };
    nvme_turbo_buffer?: {
      buffer_dir?: string;
      buffer_free_gb?: number;
      low_watermark_gb?: number;
      active_buffered_files?: number;
      active_buffered_human?: string;
      last_offload_mbps?: number;
      last_offloaded_file?: string;
      total_offloaded_files?: number;
      safety_valve_state?: string;
    };
    vault_folders?: {
      vault_label?: string;
      vault_mounted?: boolean;
      vault_free_gb?: number;
      vault_total_gb?: number;
      folders?: Record<string, VaultFolderEntry>;
    };
    download_center?: {
      aria2_online?: boolean;
      disk_cache_mb?: number;
      split?: number;
      file_allocation?: string;
      download_speed_bps?: number;
      download_speed_human?: string;
      active?: number;
      waiting?: number;
      stopped?: number;
      qbittorrent?: { online?: boolean; port?: number };
      categories?: string[];
    };
    shares?: {
      smb?: { mdns?: string; lan?: string; tailscale?: string; shares?: string[] };
      nfs?: { lan_shares?: string; lan_media?: string; lan_vault?: string; tailscale_shares?: string };
      sftp?: { lan?: string; tailscale?: string };
      links?: Record<string, string>;
    };
    router?: {
      reachable?: boolean;
      hostname?: string;
      status?: string;
      model?: string;
      firmware?: string;
      detail?: string;
      wifi_2g?: { title?: string; ssid?: string; broadcasting?: boolean; band?: string };
      wifi_5g?: { title?: string; ssid?: string; broadcasting?: boolean; band?: string };
      wan?: { title?: string; status_label?: string; proto?: string; metric?: number; flow_offloading?: boolean; packet_steering?: boolean; spectrum_1gbps_armed?: boolean };
      wwan?: { title?: string; status_label?: string; upstream_connected?: boolean; upstream_ssid?: string; note?: string };
      connections?: { id: string; title: string; description: string; status: string; raw_device: string }[];
      active_dhcp_leases?: number;
    };
  }

  const DOWNLOAD_CATEGORIES = [
    { id: 'Chrome-Large-Files', label: 'Downloads / Chrome-Large-Files' },
    { id: 'ISOs-and-OS-Images', label: 'Downloads / ISOs-and-OS-Images' },
    { id: 'AI-Models-GGUF', label: 'Downloads / AI-Models-GGUF' },
    { id: 'Movies', label: 'Movies (1 TB Vault)' },
    { id: 'Shows', label: 'Shows (1 TB Vault)' },
    { id: 'Videos (Recorded)', label: 'Videos (Recorded)' },
    { id: 'Photos', label: 'Photos' },
  ];

  const VAULT_FOLDER_ORDER = ['Photos', 'Videos (Recorded)', 'Movies', 'Shows', 'Downloads'];

  let loading = $state(false);
  let endpointInput = $state('http://127.0.0.1:18445');
  let downloadUrl = $state('');
  let downloadCategory = $state('Chrome-Large-Files');
  let statusBanner = $state('');
  let errorBanner = $state('');
  let nas = $state<NasPayload>({});

  async function refreshNas(saveEndpoint = false) {
    loading = true;
    errorBanner = '';
    try {
      const req: Record<string, unknown> = { action: 'dev_nas_status' };
      if (saveEndpoint && endpointInput.trim()) {
        req.nas_url = endpointInput.trim();
      }
      const snap = await tauriInvoke<{ notice?: string; action_result?: NasPayload }>('rf_lab', { request: req });
      const res = snap?.action_result || {};
      nas = res;
      if (res.configured_url) {
        endpointInput = res.configured_url;
      }
      if (saveEndpoint) {
        statusBanner = 'Saved runtime DEV-NAS endpoint to ~/.config/devman/fleet-local-overrides.json (0600).';
      } else if (snap?.notice) {
        statusBanner = snap.notice;
      }
      if (res.bridge_online === false && res.error) {
        errorBanner = res.error;
      }
    } catch (e) {
      errorBanner = typeof e === 'string' ? e : 'DEV-NAS bridge query requires the Open DEV-MAN desktop runtime.';
    } finally {
      loading = false;
    }
  }

  async function launchTarget(key: string) {
    errorBanner = '';
    try {
      const snap = await tauriInvoke<{ notice?: string }>('rf_lab', {
        request: { action: 'launch_fleet_app', app_key: key },
      });
      statusBanner = snap?.notice || 'Opened DEV-NAS service.';
    } catch (e) {
      errorBanner = typeof e === 'string' ? e : 'Could not open the requested DEV-NAS launcher.';
    }
  }

  async function queueDownload() {
    const clean = downloadUrl.trim();
    if (!clean) {
      errorBanner = 'Paste an HTTP, HTTPS, FTP, or magnet link to send to DEV-NAS Aria2.';
      return;
    }
    errorBanner = '';
    loading = true;
    try {
      const snap = await tauriInvoke<{ notice?: string; action_result?: { ok?: boolean; message?: string; error?: string } }>('rf_lab', {
        request: {
          action: 'dev_nas_queue_download',
          download_url: clean,
          download_category: downloadCategory,
        },
      });
      const res = snap?.action_result;
      if (res?.ok === false) {
        errorBanner = res.error || 'Aria2 rejected the download URL.';
      } else {
        statusBanner = res?.message || snap?.notice || 'Queued download into DEV-NAS NVMe Turbo Buffer.';
        downloadUrl = '';
        await refreshNas(false);
      }
    } catch (e) {
      errorBanner = typeof e === 'string' ? e : 'Failed to queue download on DEV-NAS.';
    } finally {
      loading = false;
    }
  }

  function badgeClass(st?: string): string {
    if (st === 'DONE') return 'badge-done';
    if (st === 'IN PROGRESS') return 'badge-progress';
    return 'badge-pending';
  }

  onMount(() => {
    void refreshNas(false);
  });
</script>

{#if !embedded}
  <section class="hero nas-hero">
    <div class="hero-top">
      <div>
        <h1>DEV-NAS — Stream, Downloads, Vault &amp; Router</h1>
        <p>
          Live storage meters, Intel Iris Xe QuickSync media streaming, Aria2/AriaNg download queue, multi-protocol
          LAN/Tailscale shares, Nextcloud Hub tunnel, and OpenWrt <code>DEV-ROUTER</code> telemetry.
        </p>
      </div>
      <div class="hero-btns">
        <button class="plain-button" type="button" onclick={() => refreshNas(false)} disabled={loading}>
          <StudioIcon name="check" size={16} /> {loading ? 'Refreshing…' : 'Refresh Telemetry'}
        </button>
        <button class="plain-button" type="button" onclick={() => launchTarget('dev_nas_storage_folder')}>
          <StudioIcon name="folder" size={16} /> Open Vault
        </button>
      </div>
    </div>
  </section>
{/if}

{#if statusBanner}
  <div class="banner banner-ok" role="status">{statusBanner}</div>
{/if}
{#if errorBanner}
  <div class="banner banner-err" role="alert">{errorBanner}</div>
{/if}

<article class="endpoint-bar">
  <div class="endpoint-row">
    <label for="devnas-url-input"><strong>Runtime DEV-NAS Bridge URL</strong> <small>(stored strictly in local <code>0600</code> overrides — never in Git)</small></label>
    <div class="endpoint-controls">
      <input
        id="devnas-url-input"
        type="text"
        bind:value={endpointInput}
        placeholder="http://127.0.0.1:18445"
      />
      <button type="button" class="primary-btn" onclick={() => refreshNas(true)} disabled={loading}>
        Save &amp; Connect
      </button>
      <button type="button" class="secondary-btn" onclick={() => refreshNas(false)} disabled={loading}>
        Refresh
      </button>
    </div>
  </div>
  <div class="launcher-strip">
    <button type="button" class="primary-btn" onclick={() => launchTarget('dev_nas_jellyfin')}>
      Jellyfin (:8096)
    </button>
    <button type="button" class="primary-btn" onclick={() => launchTarget('dev_nas_nextcloud')}>
      Nextcloud (:8444)
    </button>
    <button type="button" class="primary-btn" onclick={() => launchTarget('dev_nas_ariang')}>
      AriaNg (:6880)
    </button>
    <button type="button" class="secondary-btn" onclick={() => launchTarget('dev_nas_qbittorrent')}>
      qBittorrent (:8085)
    </button>
    <button type="button" class="secondary-btn" onclick={() => launchTarget('dev_nas_filebrowser')}>
      FileBrowser (:8088)
    </button>
    <button type="button" class="secondary-btn" onclick={() => launchTarget('dev_nas_shared_folders')}>
      Open 2.5G Shared Folders
    </button>
    <button type="button" class="secondary-btn" onclick={() => launchTarget('dev_nas_hub')}>
      DEV-NAS Hub (:18445)
    </button>
  </div>
</article>

{#if nas.system_tuning}
  {@const st = nas.system_tuning}
  {@const up = st.auto_upgrade}
  {@const ram = st.ram_accel}
  <article class="nas-card tuning-banner">
    <div class="card-head">
      <h2>DEV-NAS 24/7 Always-On Performance, 16 GB RAM Acceleration &amp; Auto-Upgrade</h2>
      <span class={`status-badge ${up?.reboot_required ? 'badge-pending' : 'badge-done'}`}>
        {up?.reboot_required
          ? `REBOOT NEEDED (${(up.reboot_packages || []).join(', ') || 'kernel/system update'})`
          : 'AUTO-UPGRADE: UP TO DATE'}
      </span>
    </div>
    <div class="pill-strip">
      <span class={`status-badge ${st.performance_mode ? 'badge-done' : 'badge-progress'}`}>
        CPU: {(st.governor || 'performance').toUpperCase()}
      </span>
      <span class="status-badge badge-done">
        SATA SSD: {st.sata_lpm || 'max_performance'}
      </span>
      <span class="status-badge badge-done">
        2.5GbE ({st.nic || 'enp89s0'}): {st.nic_speed || '2500Mb/s'} · EEE {st.nic_eee || 'off'}
      </span>
      <span class="status-badge badge-done">
        TCP: {(st.tcp_congestion || 'bbr').toUpperCase()}
      </span>
      <span class="status-badge badge-done">
        RAM Cache: {ram?.cached_gb ?? 0} GiB · zram {ram?.zram_algo || 'lz4'} ({ram?.zram_size_gb ?? 0} GiB) · Transcode tmpfs: {ram?.ram_transcode_free_gb ?? 4} GiB free
      </span>
      <span class={`status-badge ${up?.daily_timer_active && up?.pre_reboot_hook_active ? 'badge-done' : 'badge-progress'}`}>
        APT Timers: Daily {up?.daily_timer_active ? 'ON' : 'OFF'} · Pre-Reboot {up?.pre_reboot_hook_active ? 'ON' : 'OFF'}
      </span>
    </div>
    {#if up?.running_kernel || up?.last_checked_utc}
      <p class="muted-note">
        Kernel: <code>{up?.running_kernel || '—'}</code> · Last upgrade check: <code>{up?.last_checked_utc || '—'}</code>
      </p>
    {/if}
  </article>
{/if}

<div class="nas-grid">
  <article class="nas-card">
    <div class="card-head">
      <h2>Unified Storage Vaults</h2>
      <span class={`status-badge ${badgeClass(nas.storage?.vault?.mounted ? 'DONE' : 'PENDING')}`}>
        {nas.storage?.vault?.mounted ? 'DONE' : 'PENDING'}
      </span>
    </div>
    {#if nas.storage?.vault}
      {@const v = nas.storage.vault}
      <div class="meter-block">
        <div class="meter-label">
          <strong>{v.label || 'External 1 TB Vault (/srv/dev-nas)'}</strong>
          <span>{v.free_gb ?? 0} GiB free / {v.total_gb ?? 0} GiB ({v.percent ?? 0}%)</span>
        </div>
        <div class="meter-track"><div class="meter-fill" style={`width: ${Math.max(2, Math.min(100, v.percent || 0))}%`}></div></div>
      </div>
    {/if}
    {#if nas.storage?.internal}
      {@const nv = nas.storage.internal}
      <div class="meter-block">
        <div class="meter-label">
          <strong>{nv.label || 'Internal NVMe SSD (/)'}</strong>
          <span>{nv.free_gb ?? 0} GiB free / {nv.total_gb ?? 0} GiB ({nv.percent ?? 0}%)</span>
        </div>
        <div class="meter-track"><div class="meter-fill" style={`width: ${Math.max(2, Math.min(100, nv.percent || 0))}%`}></div></div>
      </div>
    {/if}
    {#if nas.storage?.memory}
      <p class="muted-note">
        RAM available: {nas.storage.memory.ram_available_mb ?? 0} / {nas.storage.memory.ram_total_mb ?? 0} MiB ·
        Swap armed: {nas.storage.memory.swap_total_mb ?? 0} MiB ·
        Iris Xe VA-API: {nas.services?.vaapi_render_node ? 'DONE (/dev/dri/renderD128)' : 'UNCONFIRMED'}
      </p>
    {/if}
  </article>

  <article class="nas-card">
    <div class="card-head">
      <h2>256 GB NVMe Turbo Buffer &rarr; 1 TB SSD Downloader</h2>
      <span class={`status-badge ${badgeClass(nas.downloads?.aria2_online ? 'DONE' : 'PENDING')}`}>
        {nas.nvme_turbo_buffer?.safety_valve_state || (nas.downloads?.aria2_online ? 'ARIA2 LIVE' : 'OFFLINE')}
      </span>
    </div>
    <p class="muted-note">
      Stages HTTP/HTTPS/FTP &amp; magnet transfers on the internal 256 GB PCIe NVMe SSD (512 MiB RAM cache, 16-split
      <code>falloc</code>), then streams sequentially into <code>/srv/dev-nas</code> with a 35 GiB NVMe free-space safety valve.
    </p>
    <div class="dl-row">
      <select
        class="cat-select"
        bind:value={downloadCategory}
        aria-label="Destination folder on 1 TB DEV-NAS Vault"
      >
        {#each DOWNLOAD_CATEGORIES as cat}
          <option value={cat.id}>{cat.label}</option>
        {/each}
      </select>
      <input
        type="text"
        bind:value={downloadUrl}
        placeholder="https://example.org/release.iso or magnet:?xt=urn:btih:..."
        aria-label="Download URL or magnet link"
      />
      <button type="button" class="primary-btn" onclick={queueDownload} disabled={loading}>
        Queue to NVMe Buffer
      </button>
    </div>
    {#if nas.nvme_turbo_buffer}
      {@const nb = nas.nvme_turbo_buffer}
      <p class="muted-note">
        NVMe Buffer Free: <strong>{nb.buffer_free_gb ?? 0} GiB</strong> ·
        Buffered Active: <strong>{nb.active_buffered_files ?? 0}</strong> ({nb.active_buffered_human || '0 B'}) ·
        Last NVMe&rarr;1TB Offload: <strong>{nb.last_offload_mbps ? `${nb.last_offload_mbps} MB/s` : 'Ready'}</strong> ·
        Total Offloaded: <strong>{nb.total_offloaded_files ?? 0}</strong>
      </p>
    {/if}
    {#if nas.downloads}
      <p class="muted-note">
        Live Speed: <strong>{nas.download_center?.download_speed_human || '0 B/s'}</strong> ·
        Active: <strong>{nas.downloads.num_active ?? 0}</strong> ·
        Waiting: <strong>{nas.downloads.num_waiting ?? 0}</strong> ·
        Completed/Recent: <strong>{nas.downloads.num_stopped ?? 0}</strong> ·
        qBittorrent: <strong>{nas.download_center?.qbittorrent?.online ? 'ONLINE (:8085)' : 'STANDBY'}</strong>
      </p>
      {#if (nas.downloads.active?.length || 0) > 0}
        <ul class="dl-list">
          {#each nas.downloads.active || [] as item}
            <li><code>{item.name}</code> — {item.percent}% ({item.status})</li>
          {/each}
        </ul>
      {/if}
    {/if}
  </article>

  <article class="nas-card">
    <div class="card-head">
      <h2>DEV-ROUTER Connections ({nas.router?.hostname || 'DEV-ROUTER'})</h2>
      <span class={`status-badge ${badgeClass(nas.router?.status)}`}>
        {nas.router?.status || 'UNCONFIRMED'}
      </span>
    </div>
    {#if nas.router?.reachable}
      <ul class="kv-list">
        <li><strong>Router Hardware:</strong> {nas.router.model} ({nas.router.firmware})</li>
        {#if (nas.router.connections?.length || 0) > 0}
          {#each nas.router.connections || [] as conn}
            <li>
              <strong>{conn.title}:</strong> {conn.status}
              <small style="opacity:0.7">({conn.raw_device})</small>
            </li>
          {/each}
        {:else}
          <li><strong>Ethernet (WAN Port):</strong> {nas.router.wan?.status_label || 'Cable Unplugged — Ready for Spectrum Router'}</li>
          <li><strong>Wi-Fi Repeater:</strong> {nas.router.wwan?.status_label || 'Checking'}</li>
          <li><strong>DEV-ROUTER-5ghz (Fast Wi-Fi 6):</strong> {nas.router.wifi_5g?.broadcasting ? 'Broadcasting Live' : 'Off'}</li>
          <li><strong>DEV-ROUTER-2.4ghz (Long-Range Wi-Fi):</strong> {nas.router.wifi_2g?.broadcasting ? 'Broadcasting Live' : 'Off'}</li>
        {/if}
      </ul>
      {#if nas.router.wwan?.note}
        <p class="muted-note">{nas.router.wwan.note}</p>
      {/if}
    {:else}
      <p class="muted-note">{nas.router?.detail || 'Connect to DEV-NAS bridge to read live DEV-ROUTER connections.'}</p>
    {/if}
  </article>
</div>

<div class="nas-grid">
  {#if nas.vault_folders?.folders}
    <article class="nas-card">
      <div class="card-head">
        <h2>5 Organized 1 TB Vault Folders ({nas.vault_folders.vault_label || 'DEV-NAS-1TB'})</h2>
        <span class="status-badge badge-done">
          {nas.vault_folders.vault_free_gb ?? 0} GiB FREE
        </span>
      </div>
      <div class="svc-list">
        {#each VAULT_FOLDER_ORDER as fname}
          {@const entry = nas.vault_folders.folders[fname]}
          {#if entry}
            <div class="svc-item">
              <span>
                <strong>{fname}</strong>
                <small> · {entry.files_count ?? 0} files ({entry.human_size || '0 B'})</small>
              </span>
              <span class={`status-badge ${entry.exists ? 'badge-done' : 'badge-pending'}`}>
                {entry.exists ? 'SMB3 + NEXTCLOUD + JELLYFIN' : 'MISSING'}
              </span>
            </div>
          {/if}
        {/each}
      </div>
    </article>
  {/if}

  <article class="nas-card">
    <div class="card-head">
      <h2>Service Health Badges ({nas.services?.online_count ?? 0}/{nas.services?.total_count ?? 12} DONE)</h2>
    </div>
    <div class="svc-list">
      {#each nas.services?.services || [] as svc}
        <div class="svc-item">
          <span><strong>{svc.name}</strong> <small>:{svc.port}</small></span>
          <span class={`status-badge ${badgeClass(svc.status)}`}>{svc.status}</span>
        </div>
      {/each}
    </div>
  </article>

  <article class="nas-card">
    <div class="card-head">
      <h2>LAN &amp; Tailscale Share Endpoints</h2>
    </div>
    {#if nas.shares}
      <ul class="kv-list">
        <li><strong>SMB / Samba (mDNS &amp; LAN):</strong> <code>{nas.shares.smb?.mdns || 'smb://dev-nas.local/'}</code> · <code>{nas.shares.smb?.lan || '—'}</code></li>
        {#if nas.shares.smb?.tailscale}
          <li><strong>SMB (Tailscale):</strong> <code>{nas.shares.smb.tailscale}</code></li>
        {/if}
        <li><strong>Exported SMB Shares:</strong> {(nas.shares.smb?.shares || ['DEV-NAS-Media', 'DEV-NAS-Downloads', 'DEV-NAS-Shared']).join(' · ')}</li>
        <li><strong>NFSv4 (LAN &amp; Tailscale):</strong> <code>{nas.shares.nfs?.lan_shares || '—'}</code> &amp; <code>{nas.shares.nfs?.lan_media || '—'}</code></li>
        <li><strong>SFTP / SSHFS:</strong> <code>{nas.shares.sftp?.lan || '—'}</code></li>
        <li><strong>WebDAV Mount:</strong> <code>{nas.shares.links?.webdav || '—'}</code></li>
      </ul>
    {:else}
      <p class="muted-note">Refresh DEV-NAS telemetry to display active LAN and Tailscale share URLs.</p>
    {/if}
  </article>
</div>

<style>
  .nas-hero {
    margin-bottom: 0.9rem;
  }
  .hero-top {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-start;
    gap: 1rem;
  }
  .hero-btns,
  .launcher-strip,
  .endpoint-controls,
  .dl-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }
  .banner {
    padding: 0.65rem 0.9rem;
    border-radius: 9px;
    margin-bottom: 0.85rem;
    font-size: 0.9rem;
  }
  .banner-ok {
    background: rgba(27, 107, 99, 0.18);
    border: 1px solid rgba(75, 214, 194, 0.45);
  }
  .banner-err {
    background: rgba(185, 55, 55, 0.18);
    border: 1px solid rgba(235, 95, 95, 0.5);
  }
  .endpoint-bar,
  .nas-card {
    border: 1px solid rgba(125, 148, 178, 0.25);
    border-radius: 12px;
    padding: 1rem;
    background: rgba(18, 25, 36, 0.58);
    margin-bottom: 1rem;
  }
  .endpoint-row {
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
    margin-bottom: 0.75rem;
  }
  .endpoint-controls input,
  .dl-row input {
    flex: 1 1 240px;
    padding: 0.45rem 0.7rem;
    border-radius: 8px;
    border: 1px solid rgba(125, 148, 178, 0.35);
    background: rgba(10, 15, 24, 0.8);
    color: inherit;
  }
  .cat-select {
    padding: 0.45rem 0.65rem;
    border-radius: 8px;
    border: 1px solid rgba(75, 214, 194, 0.45);
    background: rgba(10, 18, 28, 0.92);
    color: inherit;
    font-weight: 600;
  }
  .pill-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin: 0.35rem 0;
  }
  .tuning-banner {
    border-color: rgba(75, 214, 194, 0.42);
    background: linear-gradient(145deg, rgba(16, 34, 48, 0.78), rgba(18, 25, 36, 0.9));
  }
  .nas-grid {
    display: grid;
    gap: 0.95rem;
    grid-template-columns: repeat(auto-fit, minmax(305px, 1fr));
  }
  .card-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem;
    margin-bottom: 0.65rem;
  }
  .card-head h2 {
    margin: 0;
    font-size: 1.02rem;
  }
  .meter-block {
    margin-bottom: 0.75rem;
  }
  .meter-label {
    display: flex;
    justify-content: space-between;
    font-size: 0.84rem;
    margin-bottom: 0.3rem;
    gap: 0.5rem;
  }
  .meter-track {
    height: 10px;
    border-radius: 999px;
    background: rgba(8, 13, 21, 0.85);
    overflow: hidden;
  }
  .meter-fill {
    height: 100%;
    background: linear-gradient(90deg, #1b6b63, #4bd6c2);
  }
  .svc-list {
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }
  .svc-item {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 0.85rem;
    padding-bottom: 0.32rem;
    border-bottom: 1px solid rgba(125, 148, 178, 0.14);
  }
  .kv-list,
  .dl-list {
    margin: 0.3rem 0;
    padding-left: 1.15rem;
    font-size: 0.85rem;
    line-height: 1.55;
  }
  .muted-note {
    font-size: 0.82rem;
    opacity: 0.8;
    margin: 0.4rem 0;
  }
  .status-badge {
    font-size: 0.72rem;
    font-weight: 800;
    padding: 0.2rem 0.55rem;
    border-radius: 999px;
    white-space: nowrap;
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
  .secondary-btn {
    background: transparent;
    border: 1px solid rgba(145, 168, 196, 0.42);
    color: inherit;
  }
</style>
