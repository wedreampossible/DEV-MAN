<script lang="ts">
  import { onMount } from 'svelte';
  import StudioIcon from './StudioIcon.svelte';

  type Report = {
    service: 'installed' | 'missing' | 'unavailable';
    configured: boolean;
    schedule: 'scheduled' | 'session' | 'off' | 'unknown';
    phase: 'idle' | 'queued' | 'running' | 'interrupted' | 'failed';
    last_verified: { completed_at: string; files: number; bytes: number } | null;
  };
  const scheduleText = {
    scheduled: 'Automatic backups are scheduled.',
    session: 'Automatic backups are active for this login.',
    off: 'Automatic backups are off.',
    unknown: 'Schedule unavailable.'
  };
  const phaseText = {
    idle: '', queued: 'Backup queued. Waiting for the service to start.',
    running: 'Backup in progress. Verification follows the upload.',
    interrupted: 'The previous backup stopped before recording a result.',
    failed: 'The latest backup attempt failed. Check your connection and Drive authorization, then try again.'
  };
  let report = $state<Report>();
  let busy = $state(false);
  let problem = $state('');
  let mounted = true;
  let working = $derived(report?.phase === 'queued' || report?.phase === 'running');

  async function update(action: 'status' | 'start') {
    if (busy) return;
    busy = true;
    try {
      const api = (window as Window & { __TAURI__?: { core: {
        invoke: (command: string, args: object) => Promise<Report>
      } } }).__TAURI__;
      if (!api) throw new Error('Open DEV-MAN Desktop to check the local backup service.');
      const result = await api.core.invoke('drive_backup', { request: { action } });
      if (mounted) { report = result; problem = ''; }
    } catch (error) {
      if (mounted) {
        problem = error && typeof error === 'object' && 'message' in error ? String(error.message) : String(error);
        if (action === 'status') report = undefined;
      }
    } finally { if (mounted) busy = false; }
  }
  onMount(() => {
    void update('status');
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible' && (working || report?.configured)) void update('status');
    }, 5000);
    return () => { mounted = false; clearInterval(timer); };
  });

  function volume(bytes: number) {
    if (bytes < 1024) return bytes.toLocaleString() + ' B';
    const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), 5);
    return (bytes / 1024 ** index).toLocaleString(undefined, { maximumFractionDigits: 1 }) + ' ' + ['B','KiB','MiB','GiB','TiB','PiB'][index];
  }
</script>

<header class="hero"><h1>Evidence &amp; Backups</h1><p>Back up your staged project files to Google Drive and check when the remote copy was verified.</p></header>

<section class="backup" aria-label="Google Drive backup">
  <header class="top">
    <div class="title"><StudioIcon name="folder" size={21}/><h2>Google Drive backup</h2></div>
    <button type="button" class="quiet" disabled={busy} onclick={() => update('status')}>Refresh status</button>
  </header>
  {#if report}
    <div class="details">
      <div><h3>Connection</h3>
        <strong>{report.configured ? 'Configured' : report.service === 'missing' ? 'Service not installed' : report.service === 'unavailable' ? 'Service unavailable' : 'Setup required'}</strong>
        {#if report.service === 'installed'}<p>{scheduleText[report.schedule]}</p>{/if}
      </div>
      <div><h3>Last verified backup</h3>
        {#if report.last_verified}
          <strong><time datetime={report.last_verified.completed_at}>{new Date(report.last_verified.completed_at).toLocaleString()}</time></strong>
          <p>{report.last_verified.files.toLocaleString()} {report.last_verified.files === 1 ? 'file' : 'files'} · {volume(report.last_verified.bytes)} · Checked against Drive</p>
        {:else}<strong>No verified backup recorded</strong>{/if}
      </div>
    </div>
    <div role="status">{phaseText[report.phase]}</div>
    <button type="button" class="start" disabled={!report.configured || busy || working} onclick={() => update('start')}>Back up now</button>
    {#if !report.configured || report.phase === 'failed' || report.phase === 'interrupted'}
      <details open={!report.configured}><summary>Set up or reconnect Google Drive</summary>
        {#if report.service === 'missing'}
          <p>This computer needs a backup agent. Set up the DEV-MAN Drive agent for your Linux user, select the project files and destination folder, and authorize your own Google account. The panel connects to its <code>devman-drive-backup.service</code> user unit.</p>
        {:else if report.service === 'unavailable'}
          <p>Open DEV-MAN in your Linux desktop session. Check that the systemd user service manager is available and the backup unit is installed.</p>
        {:else}
          <p>Use your backup agent’s account setup to authorize Google Drive and choose the destination. If your installation includes the reconnect helper, run <code>~/.local/bin/devman-drive-connect</code> in a terminal and complete the browser sign-in.</p>
        {/if}
        <p>Check the local service with <code>systemctl --user status devman-drive-backup.service</code>. After setup, choose <strong>Refresh status</strong>.</p>
      </details>
    {/if}
  {:else if busy}<p role="status">Checking the local backup service…</p>{/if}
  {#if problem}<p class="error" role="alert">{problem}</p>{/if}
</section>

<style>
  .backup { display:grid; gap:1rem; max-width:56rem; padding:1.25rem; background:#1b2832; border:1px solid #40535d; border-radius:.85rem; }
  .top,.title { display:flex; align-items:center; gap:.65rem; flex-wrap:wrap; }
  .top { justify-content:space-between; }
  .title { color:#80e5c2; }
  h2,h3,p { margin:0; }
  h2 { color:#e7eeed; font-size:1.2rem; }
  h3 { color:#b9c9cd; font-size:.88rem; font-weight:500; margin-bottom:.35rem; }
  .details { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr)); gap:1rem; }
  .details > div { padding:.85rem; background:#111820; border-radius:.5rem; }
  .details p,details p { margin-top:.35rem; color:#c0ccd0; font-size:.9rem; line-height:1.5; }
  .backup button { color:#d2f7ec; font:inherit; border:1px solid #49726a; border-radius:.45rem; padding:.5rem .8rem; cursor:pointer; }
  .quiet { background:transparent; }
  .start { justify-self:start; background:#205247; }
  .backup button:disabled { opacity:.5; cursor:default; }
  summary { cursor:pointer; color:#cfc8fd; }
  code { overflow-wrap:anywhere; color:#dceae7; }
  [role="status"]:empty { display:none; }
  .error { color:#ffc2ba; }
</style>
