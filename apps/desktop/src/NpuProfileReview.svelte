<script lang="ts">
  import { onMount } from 'svelte';
  import { makeNpuProfileDraft, parseNpuProfile } from './npuProfileValidation';
  import type { NpuProfile } from './npuProfileValidation';

  let { busy, onDraft }: { busy: boolean; onDraft: (text: string) => void } = $props();
  let profile = $state<NpuProfile | null>(null);
  let error = $state('');
  let fileName = $state('');
  let reading = $state(false);
  let reviewed = $state(false);
  let status = $state('');
  let autoStatus = $state('');
  type LatestProfile = { filename: string; content: string };

  function acceptProfile(raw: string, displayName: string) {
    profile = parseNpuProfile(raw);
    fileName = displayName;
    reviewed = false;
    status = '';
  }

  async function loadLatestProfile() {
    if (reading) return;
    const api = (window as Window & {
      __TAURI__?: { core: { invoke: <R>(name: string, args: object) => Promise<R> } }
    }).__TAURI__;
    if (!api) {
      autoStatus = 'Automatic loading is available inside the DEV-MAN desktop app.';
      return;
    }
    reading = true;
    reviewed = false;
    profile = null;
    fileName = '';
    error = '';
    autoStatus = '';
    try {
      const newest = await api.core.invoke<LatestProfile | null>('npu_latest_profile', {});
      if (!newest) {
        autoStatus = 'No NPU project profile found. Generate one first, or choose a JSON file manually.';
        return;
      }
      acceptProfile(newest.content, newest.filename);
      autoStatus = 'Latest local NPU profile loaded for review. No AI request was sent.';
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      reading = false;
    }
  }

  onMount(() => { void loadLatestProfile(); });

  async function selectFile(event: Event) {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    profile = null;
    reviewed = false;
    status = '';
    error = '';
    fileName = '';
    if (!file) return;
    // Reject before reading untrusted bytes from a user-selected file.
    if (file.size > 32768) {
      error = 'This file is larger than 32 KiB. Choose a single NPU profile.';
      input.value = '';
      return;
    }
    reading = true;
    try {
      acceptProfile(await file.text(), file.name);
      autoStatus = 'Manually selected profile loaded for review.';
    } catch (cause) {
      error = cause instanceof Error ? cause.message : 'Could not read the profile.';
    } finally {
      input.value = '';
      reading = false;
    }
  }

  function makeDraft() {
    if (!profile || !reviewed || busy) return;
    try {
      onDraft(makeNpuProfileDraft(profile));
      status = 'A draft is ready in the chat box below. Nothing has been sent or approved.';
    } catch (cause) {
      error = cause instanceof Error ? cause.message : 'Could not prepare a safe chat draft.';
    }
  }
</script>

<section class="npu-profile" aria-label="Intel NPU project profile review">
  <header>
    <strong>Intel NPU · Project Profile Review</strong>
    <span>Import-only preview</span>
  </header>
  <p>DEV-MAN automatically previews your latest local NPU project profile from its fixed NPU workspace. You still review and approve preparation of a draft; nothing is sent to an AI automatically.</p>
  <button type="button" disabled={busy || reading} onclick={loadLatestProfile}>Reload latest NPU profile</button>
  {#if autoStatus}<p role="status">{autoStatus}</p>{/if}
  <label for="npu-profile-file">Or choose an NPU project profile manually (.json)</label>
  <input id="npu-profile-file" type="file" accept=".json,application/json" disabled={busy || reading} onchange={selectFile} />
  {#if reading}<p role="status">Reading the selected file locally…</p>{/if}
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if profile}
    <div class="preview">
      <small>Selected file: {fileName} · Claimed processor: {profile.processor} · Model: {profile.model}</small>
      <strong>Original project request</strong>
      <p class="quoted">{profile.original_request}</p>
      <strong>Proposed specialties — not yet confirmed</strong>
      <ul>{#each profile.proposed_specialties as item (item)}<li>{item}</li>{/each}</ul>
      <details>
        <summary>Show detected keywords and NPU similarity scores</summary>
        <p>Keyword matches are not proof that an item is required. Similarity scores are not confidence percentages.</p>
        <ul>{#each profile.explicit_mentions as match}<li>{match.specialty}: “{match.matched_text}”</li>{/each}</ul>
        <ul>{#each profile.semantic_ranking as item}<li>{item.specialty}: {item.similarity.toFixed(3)}</li>{/each}</ul>
      </details>
      <p class="warning">File approval flag: <strong>FALSE</strong>. Importing does not verify the file's origin and cannot approve a build.</p>
      <label class="confirm"><input type="checkbox" bind:checked={reviewed} disabled={busy} /> I have reviewed this profile and want to prepare a chat draft. I will decide whether to send it.</label>
      <button type="button" disabled={!reviewed || busy} onclick={makeDraft}>Copy project profile into chat draft</button>
      {#if status}<p role="status">{status}</p>{/if}
    </div>
  {:else}
    <small>No profile loaded. The NPU profile reader accesses only the latest private JSON profile in the local NPU workspace.</small>
  {/if}
</section>

<style>
  .npu-profile { display: grid; gap: 10px; padding: 16px; border: 1px solid #2b4d61; border-radius: 9px; background: #13202a; min-width: 0; overflow-wrap: anywhere; }
  header { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  header span, p, small, details { color: #b4c5d2; }
  p { margin: 0; line-height: 1.5; }
  label { display: block; }
  input[type='file'] { max-width: 100%; color: #e2e8f0; }
  .preview { display: grid; gap: 9px; padding: 12px; border: 1px solid #40566a; border-radius: 8px; background: #101924; }
  .quoted { color: #ecf5ff; white-space: pre-wrap; }
  ul { margin: 0; padding-left: 22px; }
  .warning { color: #f7d6a3; }
  .error { color: #ffb5b5; }
  .confirm { display: flex; gap: 10px; align-items: flex-start; }
  button { justify-self: start; padding: 9px 12px; background: #19443f; color: #79edd6; border: 1px solid #2c7063; border-radius: 7px; cursor: pointer; }
  button:disabled { opacity: .5; cursor: default; }
  details summary { cursor: pointer; }
</style>
