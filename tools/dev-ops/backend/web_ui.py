#!/usr/bin/env python3
"""Zero-Install Self-Contained HTML5 + WebAudio Live Command UI for DEV-OPS v2.3.

Served at GET / and GET /ui on 127.0.0.1:18443 (and privately over Tailscale WireGuard at
http://<tailnet-host>:18443/ui — NEVER exposed to LAN 0.0.0.0 or public Tailscale Funnel).
Zero external CDN dependencies: works 100% offline/air-gapped on desktop & mobile browsers.
"""

from __future__ import annotations

WEB_UI_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>DEV-OPS Live Command</title>
<style>
  :root {
    --bg: #0c121b;
    --panel: #131d2b;
    --panel-alt: #172436;
    --border: #24364e;
    --accent: #52e5c7;
    --accent-dim: #1c5b52;
    --blue: #58a6ff;
    --amber: #f2c060;
    --red: #f26c6c;
    --text: #e6eef8;
    --muted: #98b0cc;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, Ubuntu, sans-serif;
    font-size: 14px;
    line-height: 1.45;
  }
  header {
    position: sticky;
    top: 0;
    z-index: 20;
    background: rgba(16, 25, 38, 0.96);
    border-bottom: 1px solid var(--border);
    padding: 10px 16px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    backdrop-filter: blur(8px);
  }
  .brand { display: flex; flex-direction: column; }
  .brand h1 { margin: 0; font-size: 18px; color: var(--accent); letter-spacing: 0.2px; }
  .brand small { color: var(--muted); font-size: 12px; }
  .hdr-right { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  main { max-width: 1440px; margin: 0 auto; padding: 14px; display: flex; flex-direction: column; gap: 14px; }
  .pill {
    display: inline-flex;
    align-items: center;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.4px;
    border: 1px solid transparent;
    white-space: nowrap;
  }
  .pill-safe { background: #123c31; color: #6df2c4; border-color: #257a62; }
  .pill-active { background: #143252; color: #79c4ff; border-color: #285d94; }
  .pill-warn { background: #443111; color: #f6c96b; border-color: #8a641d; }
  .pill-alert { background: #4a1920; color: #ff8c98; border-color: #963442; }
  .pill-dim { background: #1d2531; color: #8c9eb4; border-color: #324054; }
  .banner {
    background: #122132;
    border: 1px solid #243d59;
    border-left: 4px solid var(--accent);
    border-radius: 8px;
    padding: 9px 12px;
    color: #d8e7f8;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }
  .grid-5 { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 10px; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 12px; }
  .grid-gear { display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 10px; }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .card.dim { opacity: 0.6; border-style: dashed; background: #101722; }
  .card-hdr { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .card-kicker { font-size: 11px; font-weight: 700; color: var(--muted); text-transform: uppercase; letter-spacing: 0.6px; }
  .card-title { font-size: 15px; font-weight: 700; color: #f2f7fc; margin: 0; }
  .card-val { font-size: 16px; font-weight: 700; color: var(--accent); }
  .muted { color: var(--muted); font-size: 12.5px; }
  .row { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
  button {
    background: #1b2a3e;
    color: var(--text);
    border: 1px solid #2f4664;
    border-radius: 7px;
    padding: 7px 11px;
    font-size: 12.5px;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.12s, border-color 0.12s;
  }
  button:hover:not(:disabled) { background: #243852; border-color: #466a94; }
  button:disabled { opacity: 0.42; cursor: not-allowed; }
  button.primary { background: #16594c; border-color: #2c9680; color: #e9fff9; }
  button.primary:hover:not(:disabled) { background: #1c7060; }
  button.accent { background: #183a61; border-color: #2f69a8; color: #e6f2ff; }
  button.danger { background: #641e27; border-color: #a93645; color: #ffeef0; }
  button.danger:hover:not(:disabled) { background: #7f2430; }
  input, select {
    background: #0d1521;
    color: var(--text);
    border: 1px solid #2b405a;
    border-radius: 7px;
    padding: 7px 10px;
    font-size: 13px;
  }
  input[type="text"], input[type="number"] { flex: 1; min-width: 140px; }
  .meter-wrap {
    width: 100%;
    height: 11px;
    background: #0b111a;
    border: 1px solid #22344a;
    border-radius: 999px;
    overflow: hidden;
  }
  .meter-fill {
    height: 100%;
    width: 0%;
    background: linear-gradient(90deg, #27b396, #6df2d6, #f6c96b);
    transition: width 0.2s ease;
  }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { text-align: left; padding: 6px 7px; border-bottom: 1px solid #1f2f43; }
  th { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; }
  .scroll-box {
    max-height: 215px;
    overflow-y: auto;
    background: #0d1521;
    border: 1px solid #203146;
    border-radius: 8px;
    padding: 8px 10px;
  }
  .event-row { padding: 6px 0; border-bottom: 1px solid #1a2738; font-size: 12.5px; }
  .event-row:last-child { border-bottom: none; }
  .ai-out {
    white-space: pre-wrap;
    font-size: 13px;
    color: #dbe8f8;
    min-height: 90px;
    max-height: 240px;
    overflow-y: auto;
    background: #0c1420;
    border: 1px solid #203146;
    border-radius: 8px;
    padding: 9px 11px;
  }
  .toast {
    font-size: 12.5px;
    color: var(--accent);
    font-weight: 600;
  }
</style>
</head>
<body>
<header>
  <div class="brand">
    <h1>DEV-OPS v2.3 · Live Web Command</h1>
    <small>Zero-Install Tailnet & Local Dashboard · 8 Live USB Radios · Browser WebAudio SDR · GL-AXT1800 Router · RTX 5080 AI</small>
  </div>
  <div class="hdr-right">
    <span id="hdr-conn-pill" class="pill pill-active">CONNECTING...</span>
    <span id="hdr-clock" class="muted">--:--:--</span>
    <button onclick="refreshAll(true)">Refresh Now</button>
    <button class="danger" onclick="stopAllSdr()">Stop SDR &amp; Audio</button>
  </div>
</header>

<main>
  <div class="banner">
    <span id="status-banner" class="toast">Ready — Live telemetry refreshes automatically every 5 seconds.</span>
    <div class="row">
      <button class="primary" onclick="runWatchdogTick()">Run Guardian Check</button>
      <button class="accent" onclick="runQuickWifiBt()">10s Wi-Fi &amp; BT Scan</button>
    </div>
  </div>

  <!-- 5 Summary Cards -->
  <section class="grid-5">
    <div class="card">
      <div class="card-hdr"><span class="card-kicker">Home Wi-Fi</span><span id="sum-wifi-pill" class="pill pill-safe">SAFE</span></div>
      <div id="sum-wifi-val" class="card-val">Checking...</div>
      <div id="sum-wifi-sub" class="muted">Trusted home Wi-Fi baseline</div>
    </div>
    <div class="card">
      <div class="card-hdr"><span class="card-kicker">GL.iNet GL-AXT1800 Router</span><span id="sum-router-pill" class="pill pill-active">CHECKING</span></div>
      <div id="sum-router-val" class="card-val">GL-AXT1800</div>
      <div id="sum-router-sub" class="muted">SmartWAN &amp; traffic counters</div>
    </div>
    <div class="card">
      <div class="card-hdr"><span class="card-kicker">USB Radio Fleet</span><span id="sum-gear-pill" class="pill pill-safe">8 GEAR</span></div>
      <div id="sum-gear-val" class="card-val">Detecting...</div>
      <div id="sum-gear-sub" class="muted">RTL-SDR V4, LoRa V4, AR9271, C5s</div>
    </div>
    <div class="card">
      <div class="card-hdr"><span class="card-kicker">DEV-BRAIN RTX 5080 AI</span><span id="sum-ai-pill" class="pill pill-active">LINK</span></div>
      <div id="sum-ai-val" class="card-val">Checking...</div>
      <div id="sum-ai-sub" class="muted">Local LAN → Tailscale</div>
    </div>
    <div class="card">
      <div class="card-hdr"><span class="card-kicker">Pi 5 Health &amp; EEPROM</span><span id="sum-pi-pill" class="pill pill-safe">HEALTHY</span></div>
      <div id="sum-pi-val" class="card-val">Checking...</div>
      <div id="sum-pi-sub" class="muted">Temp, power &amp; bootloader</div>
    </div>
  </section>

  <!-- Live Browser Audio SDR + 1090 MHz Airplane Radar -->
  <section class="grid-2">
    <div class="card">
      <div class="card-hdr">
        <h2 class="card-title">Browser FM / NOAA / ATC Live Radio (WebAudio)</h2>
        <span id="sdr-job-pill" class="pill pill-dim">IDLE</span>
      </div>
      <div id="sdr-now-label" class="muted">Click any station below to stream live RTL-SDR Blog V4 audio straight to this browser.</div>
      <div class="row" style="justify-content:space-between;">
        <span id="sdr-meter-lbl" class="muted">Live Signal Meter: 0%</span>
        <span id="sdr-browser-audio-lbl" class="muted">Browser Audio: Stopped</span>
      </div>
      <div class="meter-wrap"><div id="sdr-meter-fill" class="meter-fill"></div></div>

      <div class="row">
        <button class="primary" onclick="playBrowserAudio(92.5,'wbfm',0,'FM 92.5 MHz')">92.5 FM</button>
        <button class="primary" onclick="playBrowserAudio(93.3,'wbfm',0,'FM 93.3 MHz')">93.3 FM</button>
        <button class="primary" onclick="playBrowserAudio(96.5,'wbfm',0,'FM 96.5 MHz')">96.5 FM</button>
        <button class="primary" onclick="playBrowserAudio(99.9,'wbfm',0,'FM 99.9 MHz')">99.9 FM</button>
        <button class="primary" onclick="playBrowserAudio(101.5,'wbfm',0,'FM 101.5 MHz')">101.5 FM</button>
      </div>
      <div class="row">
        <input id="custom-freq" type="number" step="0.1" value="101.5" placeholder="MHz">
        <select id="custom-mode">
          <option value="wbfm">FM Broadcast (WBFM)</option>
          <option value="nfm">NOAA / VHF (NFM)</option>
          <option value="am">Airport / ATC (AM)</option>
        </select>
        <button class="accent" onclick="playCustomFreq()">Tune &amp; Listen</button>
      </div>
      <div class="row">
        <button class="accent" onclick="autoFindNoaa()">Auto-Find NOAA Weather</button>
        <button onclick="playBrowserAudio(162.550,'nfm',0,'NOAA 162.550 MHz')">NOAA 162.550</button>
        <button onclick="playBrowserAudio(119.100,'am',15,'Airport Tower 119.1 AM')">ATC 119.1 AM</button>
        <button onclick="playBrowserAudio(122.800,'am',15,'UNICOM 122.8 AM')">UNICOM 122.8 AM</button>
        <button onclick="startRtlTcp()">Stream IQ (:1234)</button>
        <button class="danger" onclick="stopAllSdr()">Stop SDR</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hdr">
        <h2 class="card-title">Live 1090 MHz Airplane Radar (ADS-B)</h2>
        <span id="adsb-pill" class="pill pill-dim">IDLE</span>
      </div>
      <div class="row">
        <button class="primary" onclick="startAdsb()">Start Airplane Radar</button>
        <button onclick="startSensors()">Listen 433/915 MHz Sensors</button>
        <button class="danger" onclick="stopAllSdr()">Stop SDR</button>
      </div>
      <div id="adsb-note" class="muted">Click Start Airplane Radar to decode overhead aircraft via RTL-SDR Blog V4.</div>
      <div class="scroll-box">
        <table>
          <thead><tr><th>ICAO</th><th>Flight</th><th>Alt (ft)</th><th>Speed</th><th>Msgs</th><th>RSSI</th></tr></thead>
          <tbody id="adsb-tbody"><tr><td colspan="6" class="muted">Radar idle.</td></tr></tbody>
        </table>
      </div>
      <div id="sensors-note" class="muted"></div>
    </div>
  </section>

  <!-- 915 MHz LoRa Off-Grid Chat + Recent Watchdog Events -->
  <section class="grid-2">
    <div class="card">
      <div class="card-hdr">
        <h2 class="card-title">915 MHz LoRa Off-Grid Chat (Heltec V4)</h2>
        <span id="lora-pill" class="pill pill-active">LISTENING</span>
      </div>
      <div id="lora-meta" class="muted">DEV-NODE Lab · US 906.875 MHz LongFast · Keep 915 MHz antenna attached</div>
      <div class="row">
        <button class="primary" onclick="scanLora()">Scan Nearby LoRa Radios (6s)</button>
        <span id="lora-receipt" class="muted"></span>
      </div>
      <div class="scroll-box" style="max-height:140px;">
        <table>
          <thead><tr><th>Radio Name</th><th>Node ID</th><th>Role / Status</th><th>SNR</th><th>Last Heard</th></tr></thead>
          <tbody id="lora-nodes-tbody"><tr><td colspan="5" class="muted">Loading LoRa mesh...</td></tr></tbody>
        </table>
      </div>
      <div id="lora-feed" class="scroll-box" style="max-height:110px;"></div>
      <div class="row">
        <input id="lora-msg" type="text" placeholder="Type off-grid 915 MHz LoRa message..." onkeydown="if(event.key==='Enter')sendLora()">
        <button class="primary" onclick="sendLora()">Send LoRa Message</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hdr">
        <h2 class="card-title">24/7 Home Guardian &amp; LoRa Watchdog Events</h2>
        <span id="wd-pill" class="pill pill-safe">ACTIVE 10m</span>
      </div>
      <div class="muted">Runs silently every 10 minutes without interrupting RTL-SDR Blog V4 audio, radar, or IQ streams.</div>
      <div id="events-box" class="scroll-box" style="max-height:270px;">
        <div class="muted">Loading recent watchdog events...</div>
      </div>
    </div>
  </section>

  <!-- Ask DEV-BRAIN RTX 5080 AI -->
  <section class="card">
    <div class="card-hdr">
      <h2 class="card-title">Ask DEV-BRAIN RTX 5080 AI Coach</h2>
      <select id="ai-model">
        <option value="qwen3.5:9b">qwen3.5:9b (Fast)</option>
        <option value="gpt-oss:20b">gpt-oss:20b (Deep)</option>
        <option value="gemma4:12b">gemma4:12b</option>
      </select>
    </div>
    <div class="row">
      <button onclick="askAi('Is my home Wi-Fi and GL-AXT1800 router healthy right now?')">Is my home Wi-Fi &amp; router safe?</button>
      <button onclick="askAi('Explain what all 8 of my plugged-in radios on DEV-NODE can monitor.')">Explain my 8 radios</button>
      <button onclick="askAi('Summarize recent watchdog events and any LoRa or Wi-Fi alerts.')">Summarize watchdog events</button>
    </div>
    <div class="row">
      <input id="ai-input" type="text" placeholder="Ask anything about your home Wi-Fi, router, SDR, or LoRa..." onkeydown="if(event.key==='Enter')askAi()">
      <button class="primary" onclick="askAi()">Ask RTX 5080</button>
    </div>
    <div id="ai-answer" class="ai-out">Ready — ask a question above to query DEV-BRAIN's RTX 5080 over the encrypted tunnel.</div>
  </section>

  <!-- 8 USB Radios + Home Router Live Cards -->
  <section class="card">
    <div class="card-hdr">
      <h2 class="card-title">All 8 USB Radios, MCUs &amp; Paired Home Router</h2>
      <span id="gear-count-lbl" class="muted">Auto-detected on DEV-NODE</span>
    </div>
    <div id="gear-grid" class="grid-gear"></div>
  </section>
</main>

<script>
const GEAR_DEFS = [
  {id:"openwrt_router", title:"Home Router (GL.iNet GL-AXT1800)", desc:"Paired OpenWrt 25.12.6 home gateway (SmartWAN uplink, load, RAM, traffic)."},
  {id:"home_wifi", title:"Home Wi-Fi Baseline", desc:"Trusted home BSSID baseline watching for evil-twin or encryption downgrades."},
  {id:"rtlsdr_v4", title:"RTL-SDR Blog V4 (0.5 MHz – 1.76 GHz)", desc:"FM radio, NOAA weather, ATC airband, 1090 MHz ADS-B planes & 433/915 MHz sensors."},
  {id:"heltec_lora_v4", title:"Heltec WiFi LoRa 32 V4 (915 MHz)", desc:"Off-grid US 906.875 MHz Meshtastic chat radio via 24/7 mux."},
  {id:"ar9271", title:"Atheros AR9271 Passive Monitor", desc:"Dedicated passive 2.4 GHz monitor adapter protecting eth0 & wlan0."},
  {id:"tplink_bt53", title:"TP-Link Bluetooth 5.3 Long Range", desc:"Extended-range Bluetooth discovery for beacons, sensors & audio gear."},
  {id:"esp32_c5_wifi6_kit", title:"Waveshare ESP32-C5-WIFI6-KIT", desc:"Dedicated 2.4 & 5 GHz Wi-Fi 6 + BLE 5 continuous external-antenna scout."},
  {id:"esp32_c5_zero", title:"Waveshare ESP32-C5-Zero", desc:"Dedicated 24/7 IEEE 802.15.4 Zigbee & Thread smart-home listener (Ch 11–26)."},
  {id:"lilygo_tdongle_s3", title:"LILYGO T-Dongle-S3 Color HUD", desc:"Pocket ST7735 color screen + Android USB-C OTG wardrive dongle.", extra:"tdongle"},
  {id:"esp32_cyd", title:"ESP32 CYD 2.8\" Touchscreen", desc:"Touchscreen passive Wi-Fi, BLE & FAA Drone RemoteID recon display."},
  {id:"usb_gps", title:"USB GPS Receiver (GT-U7)", desc:"Hot-plug USB GPS receiver for mobile car wardrive mapping."}
];

const deviceReadings = {};
let audioCtx = null;
let audioAbort = null;
let audioPlaying = false;
let sdrActiveKind = null;

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}

function setBanner(msg) {
  document.getElementById("status-banner").textContent = msg;
}

function setPill(id, text, kind) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = text;
  el.className = "pill pill-" + kind;
}

async function rpc(action, params={}) {
  const r = await fetch("/rpc", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action, params})
  });
  return await r.json();
}

function stopBrowserAudioOnly() {
  audioPlaying = false;
  if (audioAbort) {
    try { audioAbort.abort(); } catch (e) {}
    audioAbort = null;
  }
  if (audioCtx) {
    try { audioCtx.close(); } catch (e) {}
    audioCtx = null;
  }
  document.getElementById("sdr-browser-audio-lbl").textContent = "Browser Audio: Stopped";
}

async function stopAllSdr() {
  stopBrowserAudioOnly();
  setBanner("Stopping SDR and releasing RTL-SDR Blog V4...");
  try {
    await rpc("sdr_release", {reset: true});
    setBanner("SDR stopped cleanly — RTL-SDR Blog V4 is free.");
  } catch (e) {
    setBanner("Stop SDR error: " + e);
  }
  await refreshLiveSdr();
}

async function playBrowserAudio(freqMhz, mode, squelch, label) {
  stopBrowserAudioOnly();
  setBanner("Tuning DEV-NODE RTL-SDR Blog V4 to " + label + " (streaming live PCM to browser)...");
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) {
    setBanner("This browser does not support WebAudio API.");
    return;
  }
  const ctrl = new AbortController();
  audioAbort = ctrl;
  audioPlaying = true;
  try {
    const qs = new URLSearchParams({
      freq: Number(freqMhz).toFixed(4),
      mode: mode,
      squelch: String(squelch || 0),
      label: label
    });
    const resp = await fetch("/sdr/stream?" + qs.toString(), {signal: ctrl.signal});
    if (!resp.ok || !resp.body) {
      throw new Error("HTTP " + resp.status);
    }
    const rate = parseInt(resp.headers.get("X-Audio-Rate") || "32000", 10);
    const ctx = new AC({sampleRate: rate});
    audioCtx = ctx;
    if (ctx.state === "suspended") await ctx.resume();
    document.getElementById("sdr-browser-audio-lbl").textContent = "Browser Audio: LIVE (" + rate + " Hz)";
    document.getElementById("sdr-now-label").textContent = "Streaming Live: " + label;
    setPill("sdr-job-pill", "LIVE AUDIO", "safe");
    setBanner("Playing live audio from DEV-NODE RTL-SDR: " + label);

    const reader = resp.body.getReader();
    let leftover = new Uint8Array(0);
    let nextTime = ctx.currentTime + 0.12;

    while (audioPlaying) {
      const {done, value} = await reader.read();
      if (done || !value) break;
      const merged = new Uint8Array(leftover.length + value.length);
      merged.set(leftover, 0);
      merged.set(value, leftover.length);
      const usableLen = merged.length - (merged.length % 2);
      leftover = merged.slice(usableLen);
      if (usableLen < 2) continue;

      const sampleCount = usableLen / 2;
      const dv = new DataView(merged.buffer, merged.byteOffset, usableLen);
      const floats = new Float32Array(sampleCount);
      let sumSq = 0;
      for (let i = 0; i < sampleCount; i++) {
        const v = dv.getInt16(i * 2, true) / 32768.0;
        floats[i] = v;
        if ((i & 3) === 0) sumSq += v * v;
      }
      const rms = Math.sqrt(sumSq / Math.max(1, sampleCount / 4));
      const db = 20 * Math.log10(Math.max(1e-5, rms));
      const pct = Math.max(0, Math.min(100, Math.round((db + 55) * (100 / 50))));
      document.getElementById("sdr-meter-fill").style.width = pct + "%";
      document.getElementById("sdr-meter-lbl").textContent = "Live Signal Meter: " + pct + "% (" + db.toFixed(1) + " dB)";

      const ab = ctx.createBuffer(1, sampleCount, rate);
      ab.copyToChannel(floats, 0);
      const src = ctx.createBufferSource();
      src.buffer = ab;
      src.connect(ctx.destination);
      const now = ctx.currentTime;
      if (nextTime < now + 0.02 || nextTime > now + 0.65) {
        nextTime = now + 0.08;
      }
      src.start(nextTime);
      nextTime += ab.duration;
    }
  } catch (e) {
    if (e.name !== "AbortError") {
      setBanner("Audio stream ended: " + e.message);
    }
  } finally {
    if (audioAbort === ctrl) {
      stopBrowserAudioOnly();
    }
  }
}

function playCustomFreq() {
  const f = parseFloat(document.getElementById("custom-freq").value || "101.5");
  const m = document.getElementById("custom-mode").value;
  playBrowserAudio(f, m, m === "am" ? 15 : 0, f.toFixed(2) + " MHz (" + m.toUpperCase() + ")");
}

async function autoFindNoaa() {
  stopBrowserAudioOnly();
  setBanner("Scanning NOAA Weather Radio channels (162.400 – 162.550 MHz)...");
  const r = await rpc("sdr_noaa_auto", {});
  if (r.ok && r.best_freq_mhz) {
    playBrowserAudio(r.best_freq_mhz, "nfm", 0, "NOAA Weather " + Number(r.best_freq_mhz).toFixed(3) + " MHz");
  } else {
    setBanner("NOAA auto-scan error: " + (r.error || "unavailable"));
  }
}

async function startAdsb() {
  stopBrowserAudioOnly();
  setBanner("Starting 1090 MHz Live Airplane Radar (ADS-B)...");
  const r = await rpc("sdr_start_adsb", {});
  setBanner(r.ok ? "1090 MHz Airplane Radar active on DEV-NODE!" : ("ADS-B error: " + r.error));
  await refreshLiveSdr();
}

async function startSensors() {
  stopBrowserAudioOnly();
  setBanner("Starting 315 / 433.92 / 915 MHz wireless sensor listener...");
  const r = await rpc("sdr_start_sensors", {band_profile: "us"});
  setBanner(r.ok ? "Listening for nearby outdoor weather & TPMS sensors..." : ("Sensor error: " + r.error));
  await refreshLiveSdr();
}

async function startRtlTcp() {
  stopBrowserAudioOnly();
  setBanner("Starting raw IQ stream on rtl_tcp://127.0.0.1:1234...");
  const r = await rpc("sdr_start_rtltcp", {port: 1234});
  setBanner(r.ok ? "Raw IQ streaming on rtl_tcp://127.0.0.1:1234!" : ("rtl_tcp error: " + r.error));
  await refreshLiveSdr();
}

async function testDevice(devId) {
  setBanner("Testing " + devId + "...");
  const r = await rpc("test_device", {device_id: devId});
  deviceReadings[devId] = r.summary || r.error || "Test complete.";
  setBanner((r.title || devId) + ": " + deviceReadings[devId]);
  await refreshDashboard();
}

async function cycleTdHud() {
  setBanner("Cycling LILYGO T-Dongle-S3 color LCD screen page...");
  const r = await rpc("cycle_tdongle_hud", {});
  deviceReadings["lilygo_tdongle_s3"] = r.summary || "Switched screen page.";
  setBanner(deviceReadings["lilygo_tdongle_s3"]);
  await refreshDashboard();
}

async function scanLora() {
  setBanner("Listening on 906.875 MHz LoRa for nearby Meshtastic radios (6s)...");
  const r = await rpc("lora_scan", {listen_secs: 6});
  document.getElementById("lora-receipt").textContent = r.human_summary || r.error || "Scan done.";
  setBanner(r.human_summary || "LoRa scan complete.");
  await refreshDashboard();
}

async function sendLora() {
  const inp = document.getElementById("lora-msg");
  const txt = inp.value.trim();
  if (!txt) return;
  setBanner("Transmitting over 906.875 MHz LoRa...");
  const r = await rpc("lora_send", {text: txt, destination: "^all", listen_secs: 4});
  if (r.ok) inp.value = "";
  document.getElementById("lora-receipt").textContent = r.human_summary || r.error || "Sent.";
  setBanner(r.human_summary || "LoRa message sent.");
  await refreshDashboard();
}

async function runWatchdogTick() {
  setBanner("Running silent Home Guardian & LoRa Watchdog check (zero SDR interruption)...");
  const r = await rpc("watchdog_tick", {});
  if (r.ok && r.event) {
    setBanner("Watchdog complete: " + r.event.summary);
  } else {
    setBanner("Watchdog note: " + (r.error || "done"));
  }
  await refreshDashboard();
}

async function runQuickWifiBt() {
  setBanner("Running 10-second passive Wi-Fi & Bluetooth check on DEV-NODE...");
  const r = await rpc("capture_once", {label: "web-quick-wifi-bt", mode: "house-guardian", ble_secs: 4, sdr_secs: 0});
  setBanner("Quick check complete: " + (r.wifi_aps || 0) + " Wi-Fi APs, " + (r.ble_devices || 0) + " BLE devices.");
  await refreshDashboard();
}

async function askAi(preset) {
  const inp = document.getElementById("ai-input");
  const q = preset || inp.value.trim();
  if (!q) return;
  if (!preset) inp.value = "";
  const model = document.getElementById("ai-model").value;
  const out = document.getElementById("ai-answer");
  out.textContent = "Asking DEV-BRAIN RTX 5080 (" + model + ")...";
  setBanner("Querying DEV-BRAIN RTX 5080 AI...");
  const r = await rpc("ask_ai", {question: q, model: model});
  if (r.ok) {
    out.textContent = "[" + r.model + "]\n\n" + r.answer;
    setBanner("RTX 5080 AI answered (" + r.model + ").");
  } else {
    out.textContent = "AI Coach offline or busy: " + (r.error || "unknown error");
    setBanner("AI query failed.");
  }
}

function renderGearGrid(dash) {
  const pres = dash.presence || {};
  const router = dash.router || {};
  const gpsOn = Boolean((dash.usb_gps || {}).connected);
  const grid = document.getElementById("gear-grid");
  let html = "";
  for (const g of GEAR_DEFS) {
    let on = false;
    let defaultReading = "Connected on DEV-NODE — click Test Device for live stats.";
    if (g.id === "openwrt_router") {
      on = Boolean(router.reachable);
      defaultReading = router.summary || "Away / Mobile Mode";
    } else if (g.id === "home_wifi") {
      on = true;
      defaultReading = dash.home_wifi_detail || "Trusted home Wi-Fi baseline active";
    } else if (g.id === "usb_gps") {
      on = gpsOn;
      defaultReading = gpsOn ? "USB GPS plugged in and ready." : "Unplugged — plug GT-U7 into USB anytime.";
    } else {
      const p = pres[g.id];
      on = Boolean(p && p.present);
      if (!on) defaultReading = "Unplugged — plug into DEV-NODE USB anytime.";
    }
    const reading = deviceReadings[g.id] || defaultReading;
    const pillCls = on ? "pill-safe" : "pill-dim";
    const pillTxt = (g.id === "openwrt_router" && !on) ? "AWAY MODE" : (on ? "LIVE" : "UNPLUGGED");
    html += `<div class="card ${on ? "" : "dim"}">
      <div class="card-hdr">
        <span class="card-title" style="font-size:13.5px;">${esc(g.title)}</span>
        <span class="pill ${pillCls}">${pillTxt}</span>
      </div>
      <div class="muted">${esc(g.desc)}</div>
      <div style="font-size:12.5px;color:#dce9f7;">${esc(reading)}</div>
      <div class="row">
        <button ${on || g.id === "openwrt_router" ? "" : "disabled"} onclick="testDevice('${g.id}')">Test Device</button>
        ${g.extra === "tdongle" ? `<button ${on ? "" : "disabled"} onclick="cycleTdHud()">Cycle LCD Page</button>` : ""}
      </div>
    </div>`;
  }
  grid.innerHTML = html;
}

function renderLora(lora) {
  const mesh = (lora && lora.cached_mesh) ? lora.cached_mesh : (lora || {});
  const ln = mesh.local_node || {};
  const rem = Number(mesh.remote_nodes_count || 0);
  setPill("lora-pill", rem > 0 ? (rem + " PEER(S)") : "LISTENING", rem > 0 ? "safe" : "active");
  document.getElementById("lora-meta").textContent =
    (ln.long_name || "DEV-NODE Lab") + " (" + (ln.node_id || "local") + ") · US 906.875 MHz LongFast · " + rem + " neighbor radio(s) heard";

  const tbody = document.getElementById("lora-nodes-tbody");
  const nodes = mesh.nodes || [];
  let rows = "";
  for (const n of nodes) {
    rows += `<tr>
      <td>${esc(n.long_name || n.node_id)}</td>
      <td>${esc(n.node_id)}</td>
      <td>${n.is_local ? "Your Radio (DEV-NODE)" : "Neighbor Radio"}</td>
      <td>${n.is_local ? "USB" : (n.snr != null ? n.snr + " dB" : "Heard")}</td>
      <td>${esc(n.last_heard_utc || "Now")}</td>
    </tr>`;
  }
  if (rem === 0) {
    rows += `<tr><td colspan="5" class="muted">Listening 24/7 — 0 external Meshtastic radios currently in RF range.</td></tr>`;
  }
  tbody.innerHTML = rows;

  const msgs = (lora && lora.messages) ? lora.messages : [];
  const feed = document.getElementById("lora-feed");
  if (!msgs.length) {
    feed.innerHTML = `<div class="muted">No LoRa messages logged yet. Send a test message below!</div>`;
  } else {
    feed.innerHTML = msgs.slice(-12).map(m => {
      const ts = String(m.timestamp || "").slice(11, 19);
      const who = m.direction === "TX" ? `<b style="color:#6df2d6">[${esc(ts)}] You (Pkt #${esc(m.packet_id || "")})</b>`
                                       : `<b style="color:#79c4ff">[${esc(ts)}] ${esc(m.from_id || "Peer")}</b>`;
      return `<div class="event-row">${who}: ${esc(m.text)}</div>`;
    }).join("");
  }
}

function renderEvents(events) {
  const box = document.getElementById("events-box");
  if (!events || !events.length) {
    box.innerHTML = `<div class="muted">No watchdog ticks recorded yet. Click 'Run Guardian Check' above.</div>`;
    return;
  }
  box.innerHTML = events.slice(0, 12).map(ev => {
    const sev = ev.severity === "alert" ? "alert" : (ev.severity === "warn" ? "warn" : "safe");
    const ts = String(ev.timestamp || "").replace("T", " ").replace("Z", " UTC");
    return `<div class="event-row">
      <div class="row" style="justify-content:space-between;">
        <b>${esc(ev.title || ev.kind || "Event")}</b>
        <span class="pill pill-${sev}">${esc(sev.toUpperCase())}</span>
      </div>
      <div class="muted">${esc(ts)}</div>
      <div>${esc(ev.summary || "")}</div>
    </div>`;
  }).join("");
}

async function refreshDashboard() {
  try {
    const r = await fetch("/dashboard", {cache: "no-store"});
    const data = await r.json();
    if (!data.ok) return;
    const d = data.dashboard || {};
    const rt = d.router || {};
    const h = d.health || {};
    const ee = d.eeprom || {};

    setPill("hdr-conn-pill", "ONLINE · DEV-NODE v2.3", "safe");
    document.getElementById("hdr-clock").textContent = (d.checked_at || "").slice(11, 19) + " UTC";

    const hwSt = d.home_wifi_status || "Safe & Verified";
    setPill("sum-wifi-pill", hwSt.includes("Safe") ? "SAFE" : "ALERT", hwSt.includes("Safe") ? "safe" : "alert");
    document.getElementById("sum-wifi-val").textContent = hwSt;
    document.getElementById("sum-wifi-sub").textContent = d.home_wifi_detail || "Home Wi-Fi verified";

    if (rt.reachable) {
      setPill("sum-router-pill", rt.uplink_ok ? "ONLINE" : "NO WAN", rt.uplink_ok ? "safe" : "warn");
      document.getElementById("sum-router-val").textContent = rt.active_uplink || "Online";
      document.getElementById("sum-router-sub").textContent =
        "Up " + (rt.uptime_human || "?") + " · " + (rt.mem_avail_mb || 0) + "/" + (rt.mem_total_mb || 0) +
        " MiB RAM · ↓" + Number(rt.rx_gb || 0).toFixed(1) + "G / ↑" + Number(rt.tx_gb || 0).toFixed(1) + "G";
    } else {
      setPill("sum-router-pill", "AWAY MODE", "dim");
      document.getElementById("sum-router-val").textContent = "Away / Mobile";
      document.getElementById("sum-router-sub").textContent = "Paired OpenWrt router off current LAN";
    }

    const gcnt = Number(d.connected_gear_count || 0);
    setPill("sum-gear-pill", gcnt + " CONNECTED", gcnt >= 6 ? "safe" : "active");
    document.getElementById("sum-gear-val").textContent = gcnt + " Active Radios/MCUs";
    document.getElementById("sum-gear-sub").textContent = "Live USB auto-detect on DEV-NODE";

    const aiOn = Boolean(d.tunnel_online);
    const models = d.ollama_models || [];
    setPill("sum-ai-pill", aiOn ? "CONNECTED" : "OFFLINE", aiOn ? "safe" : "warn");
    document.getElementById("sum-ai-val").textContent = aiOn ? ("Online (" + String(d.tunnel_path || "lan").toUpperCase() + ")") : "Offline";
    document.getElementById("sum-ai-sub").textContent = aiOn ? (models.length + " models ready on RTX 5080") : "Waiting for DEV-BRAIN tunnel";

    const temp = h.cpu_temp_c != null ? Number(h.cpu_temp_c).toFixed(1) + "°C" : "?";
    const thrOk = ["0x0", "0x00000", "n/a", ""].includes(String(h.throttled_hex || "0x0"));
    setPill("sum-pi-pill", thrOk ? (ee.update_staged ? "EEPROM STAGED" : "HEALTHY") : "POWER CHECK", thrOk ? (ee.update_staged ? "active" : "safe") : "warn");
    document.getElementById("sum-pi-val").textContent = temp + " · " + Number(h.nvme_free_gb || 0).toFixed(0) + " GB Free";
    document.getElementById("sum-pi-sub").textContent = ee.update_staged ? ("2712 EEPROM " + ee.staged_date + " staged for reboot") : ("Bootloader " + (ee.current_date || "OK"));

    renderGearGrid(d);
    renderLora(data.lora || d.lora_cached);
    renderEvents(d.guardian_events || []);
  } catch (e) {
    setPill("hdr-conn-pill", "RECONNECTING...", "warn");
  }
}

async function refreshLiveSdr() {
  try {
    const r = await fetch("/sdr/live", {cache: "no-store"});
    const s = await r.json();
    if (!s.ok) return;
    const job = s.active_job;
    sdrActiveKind = job ? job.kind : null;
    if (!audioPlaying) {
      if (job) {
        setPill("sdr-job-pill", String(job.kind || "ACTIVE").toUpperCase(), "safe");
        document.getElementById("sdr-now-label").textContent = "Now Active on DEV-NODE SDR: " + (job.label || job.kind);
        const lvl = s.audio_level || {};
        if (job.kind === "audio" && lvl.level_pct != null) {
          document.getElementById("sdr-meter-fill").style.width = lvl.level_pct + "%";
          document.getElementById("sdr-meter-lbl").textContent = "Live Signal Meter: " + lvl.level_pct + "% (" + Number(lvl.rms_db || -60).toFixed(1) + " dB)";
        }
      } else {
        setPill("sdr-job-pill", "IDLE", "dim");
        document.getElementById("sdr-now-label").textContent = "Idle & ready — click any FM, NOAA, ATC, or Airplane Radar button.";
        document.getElementById("sdr-meter-fill").style.width = "0%";
        document.getElementById("sdr-meter-lbl").textContent = "Live Signal Meter: Idle";
      }
    }

    const ad = s.adsb || {};
    const ac = ad.aircraft || [];
    if (job && job.kind === "adsb") {
      setPill("adsb-pill", "LIVE · " + ac.length + " PLANES", ac.length ? "safe" : "active");
      document.getElementById("adsb-note").textContent =
        "1090 MHz active: " + Number(ad.frames_total || 0).toLocaleString() + " packets (" + Number(ad.frames_per_sec || 0).toFixed(1) + "/sec)";
      document.getElementById("adsb-tbody").innerHTML = ac.length
        ? ac.map(a => `<tr><td>${esc(a.hex)}</td><td><b>${esc(a.flight)}</b></td><td>${esc(a.alt_ft)}</td><td>${esc(a.speed_kt)}</td><td>${esc(a.messages)}</td><td>${esc(a.rssi)}</td></tr>`).join("")
        : `<tr><td colspan="6" class="muted">Listening on 1090 MHz for overhead flights...</td></tr>`;
    } else {
      setPill("adsb-pill", "IDLE", "dim");
    }

    const sn = s.sensors || {};
    const sev = sn.events || [];
    if (job && job.kind === "sensors") {
      document.getElementById("sensors-note").textContent = sev.length
        ? ("Decoded " + sev.length + " wireless sensor(s): " + sev.slice(0, 3).map(e => e.model || "Sensor").join(", "))
        : "Listening on 315 / 433.92 / 915 MHz for outdoor weather & TPMS sensors...";
    } else {
      document.getElementById("sensors-note").textContent = "";
    }
  } catch (e) {}
}

async function refreshAll(announce=false) {
  if (announce) setBanner("Refreshing live DEV-NODE telemetry...");
  await Promise.all([refreshDashboard(), refreshLiveSdr()]);
  if (announce) setBanner("Dashboard refreshed.");
}

refreshAll(false);
setInterval(refreshDashboard, 5000);
setInterval(() => {
  if (sdrActiveKind || audioPlaying) refreshLiveSdr();
}, 1400);
</script>
</body>
</html>
"""


def render_web_ui_html() -> str:
    return WEB_UI_HTML
