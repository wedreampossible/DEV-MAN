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

  interface NasPayload {
    ok?: boolean;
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
    shares?: {
      smb?: { mdns?: string; lan?: string; tailscale?: string; shares?: string[] };
      nfs?: { lan_shares?: string; lan_media?: string; tailscale_shares?: string };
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

  let loading = $state(false);
  let endpointInput = $state('http://127.0.0.1:18445');
  let downloadUrl = $state('');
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
        request: { action: 'dev_nas_queue_download', download_url: clean },
      });
      const res = snap?.action_result;
      if (res?.ok === false) {
        errorBanner = res.error || 'Aria2 rejected the download URL.';
      } else {
        statusBanner = res?.message || snap?.notice || 'Queued download on DEV-NAS Aria2.';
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
      Jellyfin Stream (:8096)
    </button>
    <button type="button" class="primary-btn" onclick={() => launchTarget('dev_nas_ariang')}>
      AriaNg Downloads (:6880)
    </button>
    <button type="button" class="secondary-btn" onclick={() => launchTarget('dev_nas_nextcloud')}>
      Nextcloud (:8444)
    </button>
    <button type="button" class="secondary-btn" onclick={() => launchTarget('dev_nas_filebrowser')}>
      FileBrowser (:8088)
    </button>
    <button type="button" class="secondary-btn" onclick={() => launchTarget('dev_nas_qbittorrent')}>
      qBittorrent (:8085)
    </button>
    <button type="button" class="secondary-btn" onclick={() => launchTarget('dev_nas_smb')}>
      Open SMB Share
    </button>
    <button type="button" class="secondary-btn" onclick={() => launchTarget('dev_nas_hub')}>
      DEV-NAS Hub (:18445)
    </button>
  </div>
</article>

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
      <h2>Send URL to DEV-NAS Download Manager</h2>
      <span class={`status-badge ${badgeClass(nas.downloads?.aria2_online ? 'DONE' : 'PENDING')}`}>
        {nas.downloads?.aria2_online ? 'ARIA2 LIVE' : 'OFFLINE'}
      </span>
    </div>
    <p class="muted-note">
      Queue any HTTP, HTTPS, FTP, or magnet URL straight into <code>/srv/dev-nas/Downloads/Complete</code> via authenticated Aria2 RPC.
    </p>
    <div class="dl-row">
      <input
        type="text"
        bind:value={downloadUrl}
        placeholder="https://example.org/release.iso or magnet:?xt=urn:btih:..."
        aria-label="Download URL or magnet link"
      />
      <button type="button" class="primary-btn" onclick={queueDownload} disabled={loading}>
        Send to DEV-NAS
      </button>
    </div>
    {#if nas.downloads}
      <p class="muted-note">
        Active: <strong>{nas.downloads.num_active ?? 0}</strong> ·
        Waiting: <strong>{nas.downloads.num_waiting ?? 0}</strong> ·
        Completed/Recent: <strong>{nas.downloads.num_stopped ?? 0}</strong>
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
