<script lang="ts">
  import { onMount, onDestroy } from 'svelte';

  type Report = { message: string; installed?: boolean; supported?: boolean; cli_installed?: boolean; cli_path?: string };
  type Action = 'inspect' | 'install';
  let packageInfo = $state<Report>();
  let problem = $state('');
  let checking = $state(false);
  let installing = $state(false);
  let dialog = $state<HTMLDialogElement>();
  let active = true;
  let check: Promise<Report | undefined> | undefined;
  let gate: Promise<boolean> | undefined;
  let answer: ((value: boolean) => void) | undefined;

  async function request(action: Action) {
    const api = (window as Window & { __TAURI__?: { core: {
      invoke: (command: string, args: object) => Promise<Report>
    } } }).__TAURI__;
    if (!api) throw new Error('Open DEV-MAN Desktop to check installed applications.');
    const result = await api.core.invoke('open_provider_session', { request: { provider: 'lumo', action } });
    if (typeof result?.installed !== 'boolean' || typeof result.supported !== 'boolean')
      throw new Error('DEV-MAN could not confirm the installation status.');
    return result;
  }

  function message(error: unknown) {
    if (error && typeof error === 'object' && 'message' in error) return String(error.message);
    return String(error);
  }

  function inspect(): Promise<Report | undefined> {
    if (check) return check;
    checking = true;
    problem = '';
    check = request('inspect').then(result => {
      if (active) packageInfo = result;
      return result;
    }).catch(error => {
      if (active) { packageInfo = undefined; problem = message(error); }
      return undefined;
    }).finally(() => { check = undefined; if (active) checking = false; });
    return check;
  }

  function acceptInstall(): Promise<boolean> {
    if (!dialog || !active) return Promise.resolve(false);
    dialog.returnValue = '';
    dialog.showModal();
    return new Promise(resolve => { answer = resolve; });
  }

  async function ensureInstalled(): Promise<boolean> {
    const initial = await inspect();
    if (!active || !initial) return false;
    if (initial.installed) return true;
    if (!initial.supported || !(await acceptInstall()) || !active) return false;
    installing = true;
    try {
      const result = await request('install');
      if (!active) return false;
      packageInfo = result;
      return result.installed === true;
    } catch (error) {
      if (active) problem = message(error);
      return false;
    } finally { if (active) installing = false; }
  }

  export function checkForLaunch(): Promise<boolean> {
    // A click on Install and a simultaneous request to open Lumo share one
    // user decision and one package installation.
    gate ??= ensureInstalled().finally(() => { gate = undefined; });
    return gate;
  }

  onMount(() => { void inspect(); });
  onDestroy(() => { active = false; answer?.(false); answer = undefined; });
</script>

<section class="lumo-package" aria-label="Lumo Desktop installation">
  <div>
    <h3>Lumo Desktop &amp; Lumo Code CLI</h3>
    <p role="status">{installing ? 'Downloading and verifying Lumo. Your system installer may ask for administrator approval.' :
      checking ? 'Checking this computer…' : packageInfo?.message ?? 'Installation status unavailable.'}</p>
    {#if packageInfo?.cli_installed && packageInfo.cli_path}
      <p class="cli-note">Lumo Code CLI detected at <code>{packageInfo.cli_path}</code></p>
    {/if}
    {#if problem}<p class="error" role="alert">{problem}</p>{/if}
  </div>
  <div class="actions">
    {#if packageInfo?.supported && !packageInfo.installed}
      <button type="button" disabled={checking || installing} onclick={() => { void checkForLaunch(); }}>Install Lumo Desktop</button>
    {/if}
    <button class="secondary" type="button" disabled={checking || installing} onclick={() => { void inspect(); }}>Check again</button>
  </div>

  <dialog bind:this={dialog} aria-label="Install Lumo Desktop" onclose={() => {
    answer?.(dialog?.returnValue === 'install');
    answer = undefined;
  }}>
    <h3>Install Lumo Desktop?</h3>
    <p>DEV-MAN will download Proton’s Debian package, verify it, then open the system installer. Administrator approval may be required.</p>
    <form method="dialog">
      <button class="secondary" value="cancel">Cancel</button>
      <button value="install">Download and install</button>
    </form>
  </dialog>
</section>

<style>
  .lumo-package { margin: .8rem 0; padding: .9rem 1rem; background: #17272b; border: 1px solid #38594f; border-radius: .65rem;
    display: flex; gap: .75rem; align-items: center; flex-wrap: wrap; justify-content: space-between; }
  .lumo-package h3 { margin: 0; color: #e9f3f0; font-size: 1.05rem; }
  .lumo-package p { color: #c3d3d5; margin: .35rem 0 0; max-width: 60ch; }
  .lumo-package .error { color: #ffc7b8; }
  .actions, form { display: flex; gap: .5rem; align-items: center; flex-wrap: wrap; }
  button { padding: .55em .85em; background: #80e5c2; color: #123128; border: 1px solid #80e5c2; font: inherit; border-radius: .45rem; cursor: pointer; }
  button.secondary { background: transparent; color: #d4e1e1; border-color: #486158; }
  button:disabled { opacity: .6; cursor: default; }
  button:focus-visible { outline: 2px solid #bbb4f6; outline-offset: 2px; }
  dialog { color: #e9f3f0; background: #1b2832; width: min(27rem, calc(100% - 2rem)); padding: 1.25rem; border: 1px solid #526773; border-radius: .8rem; }
  dialog::backdrop { background: #080d13ac; }
  form { justify-content: end; margin-top: 1.2rem; }
</style>
