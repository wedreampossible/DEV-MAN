<script lang="ts">
  import { onMount } from 'svelte';
  import StudioIcon from './StudioIcon.svelte';
  import { encodeQrSvg } from './qrSvg';

  type Verified = { completed_at: string; files: number; bytes: number };
  type DriveReport = {
    service: 'installed' | 'missing' | 'unavailable';
    configured: boolean;
    schedule: 'scheduled' | 'session' | 'off' | 'unknown';
    phase: 'idle' | 'queued' | 'running' | 'interrupted' | 'failed';
    last_verified: Verified | null;
  };
  type DriveSyncStatus = {
    role: 'primary_publisher' | 'read_only_mirror' | 'rclone_connected' | 'not_connected';
    rclone_configured: boolean;
    rclone_readonly: boolean;
    service_installed: boolean;
    backup_configured: boolean;
    last_verified: Verified | null;
  };
  type NextcloudSyncStatus = {
    connected: boolean;
    url: string;
    guest_admin_url: string;
    local_path: string;
    synced_items: number;
  };
  type ShareableProject = { id: string; name: string; folder: string };
  type QrShareGrant = {
    id: string;
    project_id: string;
    project_name: string;
    bundle_name: string;
    bundle_path: string;
    nextcloud_synced: boolean;
    share_url: string;
    source_sha256: string;
    archive_sha256: string;
    verified: boolean;
    files_count: number;
    bytes: number;
    created_at: string;
    expires_at: string;
    revoked: boolean;
  };
  type UsbTarget = { id: string; label: string; path: string; kind: string; free_bytes: number };
  type OffgridReceipt = {
    destination: string;
    completed_at: string;
    files: number;
    bytes: number;
    manifest_sha256: string;
    verified: boolean;
  };
  type SyncState = {
    drive: DriveSyncStatus;
    nextcloud: NextcloudSyncStatus;
    projects: ShareableProject[];
    shares: QrShareGrant[];
    usb_targets: UsbTarget[];
    last_offgrid: OffgridReceipt | null;
    notice: string;
  };

  type TauriApi = {
    core: { invoke: <T>(command: string, args: object) => Promise<T> };
  };

  let syncState = $state<SyncState>();
  let legacyReport = $state<DriveReport>();
  let busy = $state(false);
  let activeTask = $state('');
  let problem = $state('');
  let notice = $state('');
  let selectedProjectId = $state('');
  let selectedUsbPath = $state('');
  let copiedId = $state('');
  let mounted = true;

  function tauriApi(): TauriApi {
    const api = (window as Window & { __TAURI__?: TauriApi }).__TAURI__;
    if (!api) throw new Error('Open DEV-MAN Desktop to use DEV-MAN SYNC.');
    return api;
  }

  function errText(error: unknown): string {
    return error && typeof error === 'object' && 'message' in error ? String(error.message) : String(error);
  }

  function applyState(next: SyncState) {
    syncState = next;
    if (!selectedProjectId && next.projects.length > 0) {
      selectedProjectId = next.projects[0].id;
    }
    if (!selectedUsbPath && next.usb_targets.length > 0) {
      selectedUsbPath = next.usb_targets[0].path;
    }
    if (next.notice) {
      notice = next.notice;
    }
  }

  async function callSync(request: Record<string, unknown>, taskLabel = '') {
    if (busy) return;
    busy = true;
    activeTask = taskLabel;
    problem = '';
    try {
      const api = tauriApi();
      const [next, report] = await Promise.all([
        api.core.invoke<SyncState>('sync_hub', { request }),
        api.core.invoke<DriveReport>('drive_backup', { request: { action: 'status' } }).catch(() => undefined),
      ]);
      if (mounted) {
        applyState(next);
        if (report) legacyReport = report;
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

  async function startPrimaryBackup() {
    if (busy) return;
    busy = true;
    activeTask = 'Starting verified Google Drive backup…';
    problem = '';
    try {
      const report = await tauriApi().core.invoke<DriveReport>('drive_backup', { request: { action: 'start' } });
      if (mounted) {
        legacyReport = report;
        notice = 'Primary publisher backup queued.';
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

  async function copyShareLink(grant: QrShareGrant) {
    try {
      await navigator.clipboard.writeText(grant.share_url);
      copiedId = grant.id;
      notice = `Copied revocable link for ${grant.project_name}.`;
      setTimeout(() => {
        if (copiedId === grant.id) copiedId = '';
      }, 2500);
    } catch {
      problem = 'Could not access clipboard. Select the link text below to copy.';
    }
  }

  onMount(() => {
    void callSync({ action: 'status' });
    return () => {
      mounted = false;
    };
  });

  function volume(bytes: number): string {
    if (bytes < 1024) return bytes.toLocaleString() + ' B';
    const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), 5);
    return (bytes / 1024 ** index).toLocaleString(undefined, { maximumFractionDigits: 1 }) + ' ' + ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'][index];
  }

  function driveBadge(role: DriveSyncStatus['role']): { label: string; tone: 'safe' | 'primary' | 'warn' } {
    if (role === 'primary_publisher') return { label: 'Primary Publisher', tone: 'primary' };
    if (role === 'read_only_mirror') return { label: 'Read-Only Mirror (Safe)', tone: 'safe' };
    if (role === 'rclone_connected') return { label: 'Connected (rclone)', tone: 'primary' };
    return { label: 'Not Connected', tone: 'warn' };
  }

  let activeShares = $derived((syncState?.shares ?? []).filter(s => !s.revoked));
  let revokedShares = $derived((syncState?.shares ?? []).filter(s => s.revoked));
</script>

<header class="hero sync-hero">
  <div>
    <h1>DEV-MAN SYNC</h1>
    <p>One-click cloud sync, revocable QR project sharing, and verified Off-Grid USB snapshots.</p>
  </div>
  <button type="button" class="quiet" disabled={busy} onclick={() => callSync({ action: 'status' }, 'Refreshing status…')}>
    Refresh
  </button>
</header>

{#if activeTask}<p class="banner info" role="status">{activeTask}</p>{/if}
{#if notice}<p class="banner ok" role="status">{notice}</p>{/if}
{#if problem}<p class="banner error" role="alert">{problem}</p>{/if}

{#if syncState}
  <div class="sync-grid">
    <!-- CARD 1: Cloud & Workstation Sync -->
    <section class="card" aria-labelledby="sync-cloud-title">
      <header class="card-head">
        <div class="title">
          <StudioIcon name="folder" size={20} />
          <h2 id="sync-cloud-title">Cloud &amp; Workstation Sync</h2>
        </div>
      </header>

      <div class="subcards">
        <div class="subcard">
          <div class="row-between">
            <h3>Google Drive</h3>
            <span class={'badge ' + driveBadge(syncState.drive.role).tone}>{driveBadge(syncState.drive.role).label}</span>
          </div>
          <p class="desc">
            {#if syncState.drive.role === 'read_only_mirror'}
              Pull-only replica mode active. Your primary Kubuntu PC remains the sole Drive publisher.
            {:else if syncState.drive.role === 'primary_publisher'}
              Primary publisher active on this workstation.
            {:else}
              Connect your Google account in safe read-only replica mode with one click.
            {/if}
          </p>
          <div class="actions">
            <button type="button" class="primary-btn" disabled={busy} onclick={() => callSync({ action: 'connect_drive' }, 'Opening sign-in…')}>
              Connect / Login
            </button>
            {#if syncState.drive.role === 'primary_publisher' && legacyReport?.configured}
              <button type="button" class="quiet" disabled={busy} onclick={startPrimaryBackup}>Back up now</button>
            {/if}
          </div>
        </div>

        <div class="subcard">
          <div class="row-between">
            <h3>DEV-CLOUD Nextcloud</h3>
            <span class={'badge ' + (syncState.nextcloud.connected ? 'safe' : 'warn')}>
              {syncState.nextcloud.connected ? `Synced (${syncState.nextcloud.synced_items} items)` : 'Needs Login'}
            </span>
          </div>
          <p class="desc">
            Syncs installers, QR shares, and media across all your PCs via <code>{syncState.nextcloud.url || 'DEV-CLOUD Nextcloud (sign in to configure)'}</code>.
          </p>
          <div class="actions">
            <button type="button" class="primary-btn" disabled={busy || !syncState.nextcloud.connected} onclick={() => callSync({ action: 'open_nextcloud_folder' })}>
              Open Synced Folder
            </button>
            <button type="button" class="quiet" disabled={busy || !syncState.nextcloud.guest_admin_url} onclick={() => callSync({ action: 'open_quota_admin' })}>
              Open Storage &amp; Quotas
            </button>
          </div>
        </div>
      </div>

      <details class="tech">
        <summary>Technical sync details</summary>
        <p>Local Nextcloud folder: <code>{syncState.nextcloud.local_path}</code></p>
        <p>Guest quota admin URL: <code>{syncState.nextcloud.guest_admin_url || 'Not configured yet'}</code></p>
        <p>
          Backup agent service: <code>{legacyReport?.service ?? (syncState.drive.service_installed ? 'installed' : 'missing')}</code>
          · rclone read-only scope: <code>{syncState.drive.rclone_readonly ? 'drive.readonly' : 'not set'}</code>
        </p>
        {#if syncState.drive.last_verified}
          <p>
            Last verified publisher backup: {new Date(syncState.drive.last_verified.completed_at).toLocaleString()}
            ({syncState.drive.last_verified.files.toLocaleString()} files · {volume(syncState.drive.last_verified.bytes)})
          </p>
        {/if}
      </details>
    </section>

    <!-- CARD 2: Share Project via QR -->
    <section class="card" aria-labelledby="sync-qr-title">
      <header class="card-head">
        <div class="title">
          <StudioIcon name="spark" size={20} />
          <h2 id="sync-qr-title">Share Project via QR</h2>
        </div>
      </header>
      <p class="desc">
        Package a clean project copy (secrets, tokens, and private databases automatically stripped) with a scannable QR code, revocable <code>#secret</code> link, and dual-SHA-256 verification.
      </p>

      <div class="picker-row">
        <label class="field">
          <span>Project to share</span>
          <select bind:value={selectedProjectId} disabled={busy || syncState.projects.length === 0}>
            {#each syncState.projects as proj (proj.id)}
              <option value={proj.id}>{proj.name}</option>
            {/each}
          </select>
        </label>
        <button
          type="button"
          class="primary-btn"
          disabled={busy || !selectedProjectId}
          onclick={() => callSync({ action: 'create_qr_share', project_id: selectedProjectId }, 'Packaging clean bundle & verifying dual SHA-256…')}
        >
          Create QR Share
        </button>
      </div>

      {#if activeShares.length > 0}
        <div class="share-list">
          {#each activeShares as grant (grant.id)}
            {@const qr = encodeQrSvg(grant.share_url)}
            <article class="share-item">
              <div class="qr-box" aria-label={`QR code for ${grant.project_name}`}>
                <svg viewBox={qr.viewBox} role="img" aria-label={`Scannable QR for ${grant.project_name}`}>
                  <rect width="100%" height="100%" fill="#ffffff" />
                  <path d={qr.path} fill="#0e181d" />
                </svg>
              </div>
              <div class="share-meta">
                <div class="row-between">
                  <strong>{grant.project_name}</strong>
                  <span class="badge safe">{grant.verified ? 'Dual SHA-256 Verified' : 'Pending'}</span>
                </div>
                <p class="small">
                  {grant.files_count} clean files · {volume(grant.bytes)} · {grant.nextcloud_synced ? 'Synced to Nextcloud' : 'Local bundle'} · Expires {new Date(grant.expires_at).toLocaleDateString()}
                </p>
                <div class="actions">
                  <button type="button" class="quiet" onclick={() => copyShareLink(grant)}>
                    {copiedId === grant.id ? 'Copied' : 'Copy Link'}
                  </button>
                  <button
                    type="button"
                    class="danger-btn"
                    disabled={busy}
                    onclick={() => callSync({ action: 'revoke_qr_share', share_id: grant.id }, `Revoking ${grant.project_name} share…`)}
                  >
                    Revoke
                  </button>
                </div>
                <details class="tech">
                  <summary>Link &amp; dual SHA-256 receipt</summary>
                  <p>Share URL: <code class="break">{grant.share_url}</code></p>
                  <p>Bundle: <code class="break">{grant.bundle_path}</code></p>
                  <p>Source SHA-256: <code class="break">{grant.source_sha256}</code></p>
                  <p>Archive SHA-256: <code class="break">{grant.archive_sha256}</code></p>
                </details>
              </div>
            </article>
          {/each}
        </div>
      {/if}

      {#if revokedShares.length > 0}
        <details class="tech">
          <summary>Revoked shares ({revokedShares.length})</summary>
          {#each revokedShares as r (r.id)}
            <p>{r.project_name} (<code>{r.id}</code>) — Revoked; bundle removed.</p>
          {/each}
        </details>
      {/if}
    </section>

    <!-- CARD 3: Prepare Off-Grid USB -->
    <section class="card" aria-labelledby="sync-usb-title">
      <header class="card-head">
        <div class="title">
          <StudioIcon name="box" size={20} />
          <h2 id="sync-usb-title">Prepare Off-Grid USB</h2>
        </div>
        <span class="badge primary">Preview</span>
      </header>
      <p class="desc">
        Copy your engineering manuals, build guides, and clean project docs onto a removable USB drive or local staging folder with dual-SHA-256 receipts for offline work.
      </p>

      <div class="picker-row">
        <label class="field">
          <span>Destination drive or staging folder</span>
          <select bind:value={selectedUsbPath} disabled={busy || syncState.usb_targets.length === 0}>
            {#each syncState.usb_targets as target (target.path)}
              <option value={target.path}>{target.label} ({volume(target.free_bytes)} free)</option>
            {/each}
          </select>
        </label>
        <button
          type="button"
          class="primary-btn"
          disabled={busy || !selectedUsbPath}
          onclick={() => callSync({ action: 'sync_offgrid_usb', target_path: selectedUsbPath }, 'Copying & dual-SHA-256 verifying Off-Grid USB snapshot…')}
        >
          Sync Build Manuals &amp; Projects to USB
        </button>
      </div>

      {#if syncState.last_offgrid}
        <div class="subcard">
          <div class="row-between">
            <strong>Last Off-Grid USB Sync</strong>
            <span class="badge safe">{syncState.last_offgrid.verified ? 'Verified' : 'Unverified'}</span>
          </div>
          <p class="small">
            {syncState.last_offgrid.files} files · {volume(syncState.last_offgrid.bytes)} · {new Date(syncState.last_offgrid.completed_at).toLocaleString()}
          </p>
          <details class="tech">
            <summary>Off-Grid SHA-256 receipt</summary>
            <p>Destination: <code class="break">{syncState.last_offgrid.destination}</code></p>
            <p>Manifest SHA-256: <code class="break">{syncState.last_offgrid.manifest_sha256}</code></p>
          </details>
        </div>
      {/if}
    </section>
  </div>
{:else if busy}
  <p role="status">Loading DEV-MAN SYNC…</p>
{/if}

<style>
  .sync-hero { display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; flex-wrap: wrap; }
  .sync-grid { display: grid; gap: 1.1rem; max-width: 60rem; }
  .card { display: grid; gap: .95rem; padding: 1.25rem; background: #1b2832; border: 1px solid #40535d; border-radius: .85rem; }
  .card-head, .title, .row-between, .actions, .picker-row { display: flex; align-items: center; gap: .65rem; flex-wrap: wrap; }
  .card-head, .row-between { justify-content: space-between; }
  .title { color: #80e5c2; }
  h2, h3, p { margin: 0; }
  h2 { color: #e7eeed; font-size: 1.15rem; }
  h3 { color: #dceae7; font-size: 1rem; }
  .desc { color: #c0ccd0; font-size: .92rem; line-height: 1.45; }
  .small { color: #b9c9cd; font-size: .86rem; line-height: 1.4; }
  .subcards { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 18rem), 1fr)); gap: .85rem; }
  .subcard { display: grid; gap: .65rem; padding: .95rem; background: #111820; border: 1px solid #2b3e48; border-radius: .6rem; }
  .picker-row { align-items: flex-end; }
  .field { display: grid; gap: .3rem; flex: 1 1 16rem; color: #b9c9cd; font-size: .85rem; }
  select { background: #111820; color: #e7eeed; border: 1px solid #49616c; border-radius: .45rem; padding: .52rem .7rem; font: inherit; }
  button { color: #d2f7ec; font: inherit; border: 1px solid #49726a; border-radius: .45rem; padding: .5rem .85rem; cursor: pointer; }
  button:disabled { opacity: .5; cursor: default; }
  .primary-btn { background: #205247; }
  .quiet { background: transparent; }
  .danger-btn { background: #4a2328; border-color: #8f4750; color: #ffd7d3; }
  .badge { font-size: .78rem; font-weight: 600; padding: .2rem .55rem; border-radius: 999px; border: 1px solid transparent; }
  .badge.safe { background: #163b32; color: #8ff0cb; border-color: #2f7d67; }
  .badge.primary { background: #1c3549; color: #9ed4ff; border-color: #36658a; }
  .badge.warn { background: #443418; color: #ffd68a; border-color: #826227; }
  .banner { padding: .7rem .95rem; border-radius: .55rem; margin: 0 0 .9rem; max-width: 60rem; font-size: .92rem; }
  .banner.info { background: #182b3a; color: #b8dcff; border: 1px solid #355873; }
  .banner.ok { background: #15332b; color: #a3f2d4; border: 1px solid #2d6f5c; }
  .banner.error { background: #3f1d22; color: #ffc2ba; border: 1px solid #843d46; }
  .share-list { display: grid; gap: .85rem; }
  .share-item { display: flex; gap: 1rem; align-items: flex-start; flex-wrap: wrap; padding: .9rem; background: #111820; border: 1px solid #2b3e48; border-radius: .6rem; }
  .qr-box { width: 132px; height: 132px; flex: 0 0 132px; border-radius: .45rem; overflow: hidden; background: #ffffff; padding: 4px; }
  .qr-box svg { width: 100%; height: 100%; display: block; }
  .share-meta { display: grid; gap: .5rem; flex: 1 1 16rem; min-width: 0; }
  .tech { font-size: .86rem; color: #b9c9cd; }
  .tech summary { cursor: pointer; color: #cfc8fd; }
  .tech p { margin-top: .35rem; line-height: 1.45; }
  code { color: #dceae7; }
  .break { overflow-wrap: anywhere; }
</style>
