#!/usr/bin/env python3
"""DEV-NODE Unified Live Sensor, Audio & rtl_tcp Bridge (Server + Client v2.2).

Runs in BOTH roles seamlessly from one module:
1. SERVER ROLE on DEV-NODE (`dev-node-sensor-bridge.service` -> `127.0.0.1:18443`):
   Streams ALL 8 USB radios/MCUs, RTL-SDR Blog V4 live raw `s16le` PCM audio
   (`GET /sdr/stream`), 1090 MHz ADS-B, `rtl_433` sensors, FM/Airband spectrum,
   `rtl_tcp://127.0.0.1:1234` raw IQ, 915 MHz Heltec LoRa Meshtastic chat,
   dual ESP32-C5 Wi-Fi 6 & Zigbee scouts, LILYGO T-Dongle-S3 LCD controls,
   AR9271 monitor, TP-Link Bluetooth 5.3, ESP32 CYD, saved sessions/briefings,
   and Pi 5 health strictly on `127.0.0.1:18443` (zero LAN exposure; tunneled
   over authenticated Ed25519 SSH by `devman-pi-sensor-stream.service` with
   automatic LAN -> Tailscale failover).

2. CLIENT ROLE (`OpsBackend`) inside `field_ops_gui.py` on BOTH DEV-NODE & DEV-BRAIN:
   - Tier 1 (Local Direct USB): On DEV-NODE natively, or for any radio plugged
     directly into DEV-BRAIN's USB ports.
   - Tier 2 (HTTP Live Sensor & Audio Stream `http://127.0.0.1:18443` — PRIMARY on DEV-BRAIN):
     Sub-10ms live polling, live HTTP PCM audio piped straight into DEV-BRAIN's
     PipeWire speakers (`pw-play`/`play`/`aplay`) with live RMS signal meter,
     1-click `rtl_tcp://127.0.0.1:1234` raw IQ streaming for SDR++/GQRX/SatDump,
     and live RPC across all 8 DEV-NODE radios.
   - Tier 3 (Multiplexed SSH Fallback): Automatic fallback via `~/.ssh/devman_pi.conf`
     if port 18443 is temporarily unavailable on another workstation.
"""

from __future__ import annotations

import array
import base64
import json
import math
import os
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import field_ops  # noqa: E402
import devops_config  # noqa: E402
import lora_setup  # noqa: E402
import sdr_ops  # noqa: E402
import web_ui  # noqa: E402

HOME = Path.home()
STATE_DIR = HOME / ".local" / "state" / "dev-node"
SSH_PI_CONF = HOME / ".ssh" / "devman_pi.conf"
REMOTE_AUDIO_LOCK = STATE_DIR / "remote-sdr-audio.json"
REMOTE_AUDIO_LEVEL = STATE_DIR / "remote-sdr-audio-level.json"

HOST = "127.0.0.1"
PORT = int(os.environ.get("DEVNODE_BRIDGE_PORT", "18443"))
BRIDGE_BASE_URL = os.environ.get("DEVNODE_BRIDGE_URL", f"http://127.0.0.1:{PORT}").rstrip("/")
TELEMETRY_DIR = HOME / "DEV-NODE" / "Telemetry"
DIGESTS_DIR = TELEMETRY_DIR / "digests"
REPORTS_DIR = TELEMETRY_DIR / "reports"


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def resolve_telemetry_dir() -> Path:
    env_dir = os.environ.get("DEV_NODE_TELEMETRY_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    node_dir = HOME / "DEV-NODE" / "Telemetry"
    dad_dir = HOME / "DEV-NODE-Field-Data"
    if node_dir.is_dir():
        return node_dir
    if dad_dir.is_dir():
        return dad_dir
    return node_dir


def is_native_devnode_host() -> bool:
    try:
        hn = socket.gethostname().lower()
    except Exception:
        hn = ""
    return hn == "raspberrypi" or ((HOME / "DEV-NODE" / "Telemetry").is_dir() and not SSH_PI_CONF.is_file())


# ==============================================================================
# PART 1: DEV-NODE HTTP LIVE SENSOR, AUDIO & RTL_TCP BRIDGE SERVER (127.0.0.1:18443)
# ==============================================================================


def _list_sessions_payload(limit: int = 30) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for dp in sorted(DIGESTS_DIR.glob("*.json"), reverse=True)[:limit]:
        try:
            d = json.loads(dp.read_text(encoding="utf-8"))
            sid = d.get("session_id", dp.stem)
            guard = ((d.get("wifi") or {}).get("home_ssid_check") or {}).get("guardian") or d.get("guardian") or {}
            gst = str(guard.get("status", "verified-trusted"))
            rows.append(
                {
                    "session_id": sid,
                    "label": d.get("label", "scan"),
                    "mode": "Car Mobile" if d.get("mode") == "car-mobile" else "Home Check",
                    "wifi_aps": int((d.get("wifi") or {}).get("total_aps", 0)),
                    "ble_devices": int((d.get("ble") or {}).get("total_devices", 0)),
                    "guardian_text": "Safe & Verified" if "verified" in gst else "Check This",
                }
            )
        except Exception:
            continue
    return rows


def _get_session_detail(sid: str | None) -> dict[str, Any]:
    target: Path | None = None
    if sid:
        cand = DIGESTS_DIR / f"{Path(sid).name}.json"
        if cand.is_file():
            target = cand
    if target is None:
        all_d = sorted(DIGESTS_DIR.glob("*.json"), reverse=True)
        if all_d:
            target = all_d[0]
    if not target or not target.is_file():
        return {"ok": False, "error": "No saved captures yet."}
    try:
        d = json.loads(target.read_text(encoding="utf-8"))
        real_sid = d.get("session_id", target.stem)
        bf = REPORTS_DIR / f"{real_sid}-briefing.md"
        if not bf.is_file():
            all_b = sorted(REPORTS_DIR.glob("*-briefing.md"), reverse=True)
            bf = all_b[0] if all_b else bf
        brief_txt = bf.read_text(encoding="utf-8", errors="replace") if bf.is_file() else ""
        return {"ok": True, "session_id": real_sid, "digest": d, "briefing_text": brief_txt}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _handle_rpc(action: str, params: dict[str, Any]) -> dict[str, Any]:
    if action == "test_device":
        return field_ops.test_device(str(params.get("device_id", "")))
    if action == "cycle_tdongle_hud":
        return field_ops.cycle_tdongle_hud()
    if action == "capture_once":
        return field_ops.capture_once(
            label=str(params.get("label", "remote-from-dad")),
            mode=str(params.get("mode", "house-guardian")),
            ble_secs=int(params.get("ble_secs", 4)),
            sdr_secs=int(params.get("sdr_secs", 4)),
            voice=bool(params.get("voice", False)),
        )
    if action == "sync_outbox":
        return field_ops.sync_outbox(
            with_briefing=bool(params.get("with_briefing", True)),
            voice=bool(params.get("voice", False)),
        )
    if action == "generate_briefing":
        sid = str(params.get("session_id", ""))
        return field_ops.generate_ai_briefing(sid, voice=False)
    if action == "sdr_start_audio":
        return sdr_ops.start_live_audio(
            freq_mhz=float(params.get("freq_mhz", 101.5)),
            mode=str(params.get("mode", "wbfm")),
            squelch=int(params.get("squelch", 0)),
            label=str(params.get("label", "")),
        )
    if action == "sdr_noaa_auto":
        sw = sdr_ops.run_spectrum_sweep(start_mhz=162.38, stop_mhz=162.57, bin_hz="12k")
        noaa_freqs = [162.400, 162.425, 162.450, 162.475, 162.500, 162.525, 162.550]
        best_freq = 162.550
        best_db = -999.0
        if sw.get("ok") and sw.get("bins"):
            bins = sw["bins"]
            for f in noaa_freqs:
                nearest = min(bins, key=lambda b: abs(float(b["freq_mhz"]) - f))
                db = float(nearest["power_db"])
                if db > best_db:
                    best_db = db
                    best_freq = f
        return {"ok": True, "best_freq_mhz": best_freq, "best_power_db": round(best_db, 1) if best_db > -900 else None}
    if action == "sdr_start_adsb":
        return sdr_ops.start_live_adsb()
    if action == "sdr_start_sensors":
        return sdr_ops.start_live_sensors(band_profile=str(params.get("band_profile", "us")))
    if action == "sdr_spectrum":
        return sdr_ops.run_spectrum_sweep(
            start_mhz=float(params.get("start_mhz", 88.0)),
            stop_mhz=float(params.get("stop_mhz", 108.0)),
            bin_hz=str(params.get("bin_hz", "200k")),
        )
    if action == "sdr_biast":
        return sdr_ops.set_biast(bool(params.get("enable", False)))
    if action == "sdr_release":
        return sdr_ops.release_background_sdr(reset_biast_if_unused=bool(params.get("reset", True)))
    if action == "sdr_start_rtltcp":
        return sdr_ops.start_rtl_tcp(port=int(params.get("port", 1234)))
    if action == "sdr_launch_gui":
        return sdr_ops.launch_gui_app(str(params.get("app_key", "")))
    if action == "lora_scan":
        return lora_setup.scan_lora_mesh(listen_secs=float(params.get("listen_secs", 6.0)))
    if action == "lora_send":
        return lora_setup.send_lora_text(
            text=str(params.get("text", "")),
            destination=str(params.get("destination", "^all")),
            listen_secs=float(params.get("listen_secs", 4.0)),
        )
    if action == "lora_cached":
        return lora_setup.get_cached_lora_state()
    if action == "car_boot_set":
        enable = bool(params.get("enable", False))
        rc = subprocess.run(
            ["systemctl", "--user", "enable" if enable else "disable", "dev-node-car-autopilot.service"],
            capture_output=True,
            text=True,
            check=False,
        )
        return {"ok": rc.returncode == 0, "enabled": enable, "stderr": rc.stderr.strip()}
    if action == "test_voice":
        return field_ops.test_voice_copilot()
    if action == "watchdog_tick":
        return field_ops.run_watchdog_tick(sync_to_dad=bool(params.get("sync_to_dad", True)))
    if action == "router_health":
        return field_ops.get_openwrt_router_health(force=bool(params.get("force", True)))
    if action == "eeprom_status":
        return field_ops.get_eeprom_status(force=bool(params.get("force", True)))
    if action == "build_offgrid_kit":
        kit_bin = HOME / ".local" / "bin" / "dev-ops-offgrid-kit"
        if not kit_bin.is_file():
            kit_bin = TOOLS_DIR.parent / "scripts" / "build-offgrid-kit.sh"
        if not kit_bin.is_file():
            return {"ok": False, "error": "Off-Grid Master Kit builder script not installed."}
        proc = subprocess.run(
            ["/bin/bash", str(kit_bin)],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()
        summary = tail[-1] if tail else ("Off-Grid Master Kit refreshed." if proc.returncode == 0 else "Kit build failed.")
        return {"ok": proc.returncode == 0, "summary": summary, "output": "\n".join(tail[-20:])}
    if action == "ask_ai":
        q = str(params.get("question", "")).strip()
        if not q:
            return {"ok": False, "error": "Question cannot be empty."}
        model = params.get("model") or None
        ctx = str(params.get("context", "") or "").strip()
        if not ctx:
            dash = field_ops.get_fast_dashboard_status()
            rt = dash.get("router") or {}
            evs = (dash.get("guardian_events") or [])[:3]
            ctx = (
                f"Home Wi-Fi: {dash.get('home_wifi_status')} ({dash.get('home_wifi_detail')}). "
                f"Router: {rt.get('summary', 'n/a')}. "
                f"Connected USB Gear: {dash.get('connected_gear_count', 0)} radios/MCUs. "
                f"Recent Watchdog Events: " + "; ".join(e.get("summary", "") for e in evs)
            )
        return field_ops.ask_rtx_5080_chat(q, context_text=ctx, model=model)
    return {"ok": False, "error": f"Unknown RPC action: {action}"}


class BridgeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        return  # keep journal quiet under rapid live polling

    def _send_json(self, obj: Any, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, html_text: str, status: int = 200) -> None:
        raw = html_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/ui", "/ui/"):
            self._send_html(web_ui.render_web_ui_html())
            return

        if path == "/health":
            dash = field_ops.get_fast_dashboard_status()
            self._send_json(
                {
                    "ok": True,
                    "host": "DEV-NODE",
                    "bridge_version": "2.3",
                    "connected_gear_count": dash.get("connected_gear_count", 0),
                    "router_reachable": bool((dash.get("router") or {}).get("reachable")),
                    "eeprom_update_staged": bool((dash.get("eeprom") or {}).get("update_staged")),
                    "checked_at": dash.get("checked_at"),
                }
            )
            return

        if path == "/events":
            lim = 20
            try:
                lim = max(1, min(100, int((qs.get("limit") or ["20"])[0])))
            except ValueError:
                pass
            self._send_json({"ok": True, "events": field_ops.read_guardian_events(limit=lim)})
            return

        if path == "/dashboard":
            dash = field_ops.get_fast_dashboard_status()
            sdr_st = sdr_ops.get_status()
            lora_st = lora_setup.get_cached_lora_state()
            self._send_json(
                {
                    "ok": True,
                    "remote_host": "DEV-NODE (Raspberry Pi 5)",
                    "dashboard": dash,
                    "sdr": sdr_st,
                    "lora": lora_st,
                }
            )
            return

        if path == "/sdr/live":
            spec = {}
            if sdr_ops.SPECTRUM_CACHE.is_file():
                try:
                    spec = json.loads(sdr_ops.SPECTRUM_CACHE.read_text(encoding="utf-8"))
                except Exception:
                    spec = {}
            self._send_json(
                {
                    "ok": True,
                    "active_job": sdr_ops.read_active_job(),
                    "audio_level": sdr_ops.read_audio_level(),
                    "adsb": sdr_ops.read_live_adsb(),
                    "sensors": sdr_ops.read_live_sensors(limit=20),
                    "spectrum_cache": spec,
                }
            )
            return

        if path == "/sessions":
            self._send_json({"ok": True, "sessions": _list_sessions_payload(limit=30)})
            return

        if path == "/session":
            sid = (qs.get("id") or [None])[0]
            self._send_json(_get_session_detail(sid))
            return

        if path == "/sdr/stream":
            self._stream_sdr_audio(qs)
            return

        self._send_json({"ok": False, "error": f"Unknown path: {path}"}, status=404)

    def do_POST(self) -> None:
        if self.path != "/rpc":
            self._send_json({"ok": False, "error": "Use /rpc"}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            body = json.loads(raw.decode("utf-8", errors="replace"))
            action = str(body.get("action", ""))
            params = body.get("params") if isinstance(body.get("params"), dict) else {}
            res = _handle_rpc(action, params)
            self._send_json(res, status=200)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=500)

    def _stream_sdr_audio(self, qs: dict[str, list[str]]) -> None:
        """Tune DEV-NODE's RTL-SDR Blog V4 and stream raw s16le mono PCM directly to DEV-BRAIN's speakers."""
        try:
            freq_mhz = float((qs.get("freq") or ["101.5"])[0])
            mode = str((qs.get("mode") or ["wbfm"])[0]).lower()
            squelch = int(float((qs.get("squelch") or ["0"])[0]))
            label = str((qs.get("label") or [f"{freq_mhz:.3f} MHz ({mode.upper()})"])[0])
        except ValueError:
            self._send_json({"ok": False, "error": "Invalid frequency parameters"}, status=400)
            return

        usb = sdr_ops.find_rtlsdr_usb()
        if not usb.get("detected"):
            self._send_json({"ok": False, "error": "RTL-SDR Blog V4 not detected on DEV-NODE"}, status=503)
            return

        sdr_ops.release_background_sdr()
        rtl_fm = sdr_ops.which_prefer_local("rtl_fm")
        if not rtl_fm:
            self._send_json({"ok": False, "error": "rtl_fm missing"}, status=500)
            return

        freq_hz = int(round(freq_mhz * 1_000_000))
        if mode == "wbfm":
            rtl_args = [rtl_fm, "-M", "wbfm", "-f", str(freq_hz), "-E", "deemp"]
            rate_hz = 32000
        elif mode == "am":
            rtl_args = [rtl_fm, "-M", "am", "-f", str(freq_hz), "-s", "24000", "-r", "24000"]
            rate_hz = 24000
        elif mode in ("usb", "lsb"):
            rtl_args = [rtl_fm, "-M", mode, "-f", str(freq_hz), "-s", "16000", "-r", "16000"]
            rate_hz = 16000
        else:
            mode = "nfm"
            rtl_args = [rtl_fm, "-M", "fm", "-f", str(freq_hz), "-s", "24000", "-r", "24000"]
            rate_hz = 24000
        if squelch > 0:
            rtl_args.extend(["-l", str(squelch)])

        proc = subprocess.Popen(
            rtl_args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        sdr_ops.STATE_DIR.mkdir(parents=True, exist_ok=True)
        sdr_ops.ACTIVE_LOCK.write_text(
            json.dumps(
                {
                    "ok": True,
                    "kind": "audio",
                    "pid": proc.pid,
                    "pgid": os.getpgid(proc.pid),
                    "freq_mhz": round(freq_mhz, 4),
                    "mode": mode,
                    "rate_hz": rate_hz,
                    "label": f"{label} (Streaming to DEV-BRAIN)",
                    "started_at": sdr_ops.utc_iso(),
                },
                indent=2,
            )
        )

        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("X-Audio-Rate", str(rate_hz))
        self.send_header("Connection", "close")
        self.end_headers()

        last_lvl = 0.0
        chunk_bytes = max(2048, (rate_hz // 8) * 2)
        try:
            assert proc.stdout is not None
            while True:
                data = proc.stdout.read(chunk_bytes)
                if not data:
                    break
                try:
                    self.wfile.write(data)
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    break
                now = time.monotonic()
                if now - last_lvl >= 0.30 and len(data) >= 4:
                    last_lvl = now
                    usable = len(data) - (len(data) % 2)
                    samples = array.array("h")
                    samples.frombytes(data[:usable])
                    if samples:
                        sq = sum(s * s for s in samples[::4]) / max(1, len(samples[::4]))
                        rms = math.sqrt(sq)
                        db = 20.0 * math.log10(max(1.0, rms) / 32768.0)
                        pct = max(0, min(100, int(round((db + 55.0) * (100.0 / 50.0)))))
                        tmp = sdr_ops.AUDIO_LEVEL_FILE.with_suffix(".tmp")
                        tmp.write_text(
                            json.dumps(
                                {
                                    "updated_at": time.time(),
                                    "rms_db": round(db, 1),
                                    "level_pct": pct,
                                    "playing": True,
                                }
                            )
                        )
                        tmp.replace(sdr_ops.AUDIO_LEVEL_FILE)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            sdr_ops.AUDIO_LEVEL_FILE.unlink(missing_ok=True)


# ==============================================================================
# PART 2: UNIFIED CLIENT (OpsBackend) FOR FIELD OPS GUI ON DEV-NODE & DEV-BRAIN
# ==============================================================================


class OpsBackend:
    """Transparent local USB + HTTP 18443 Live Sensor/Audio Stream + SSH fallback coordinator."""

    def __init__(self) -> None:
        self.native_devnode = is_native_devnode_host()
        self.bridge_url = BRIDGE_BASE_URL
        self.ssh_conf = SSH_PI_CONF
        self.ssh_alias = os.environ.get("DEV_NODE_SSH_ALIAS", "devman-pi")
        uid = os.getuid()
        run_dir = Path(f"/run/user/{uid}") if Path(f"/run/user/{uid}").is_dir() else STATE_DIR
        self.ctrl_sock = run_dir / "devnode-ops-cm.sock"

        self._lock = threading.Lock()
        self._http_reachable = False
        self._bridge_reachable = False
        self._bridge_transport = "local"
        self._bridge_host = "DEV-NODE (127.0.0.1:18443)"
        self._last_remote_dash: dict[str, Any] = {}
        self._last_remote_sdr: dict[str, Any] = {}
        self._last_remote_adsb: dict[str, Any] = {"running": False, "aircraft_count": 0, "aircraft": [], "frames_total": 0, "frames_per_sec": 0.0}
        self._last_remote_sensors: dict[str, Any] = {"running": False, "decoded_count": 0, "events": []}
        self._last_remote_lora: dict[str, Any] = {}
        self._local_presence: dict[str, Any] = {}
        self._remote_presence: dict[str, Any] = {}

        # Active local HTTP PCM audio playback state (when streaming from DEV-NODE :18443/sdr/stream)
        self._audio_stop_evt = threading.Event()
        self._audio_thread: threading.Thread | None = None
        self._audio_player_proc: subprocess.Popen[bytes] | None = None
        self._audio_job: dict[str, Any] | None = None
        self._audio_level: dict[str, Any] = {"rms_db": -60.0, "level_pct": 0, "playing": False}

        self._poller_started = False
        if not self.native_devnode:
            self._start_remote_sdr_poller()

    # ------------------------------------------------------------------
    # Tier 2 Transport: HTTP Live Sensor & Audio Bridge (127.0.0.1:18443)
    # ------------------------------------------------------------------

    def _http_get_json(self, path: str, timeout: float = 3.5) -> dict[str, Any] | None:
        if self.native_devnode:
            return None
        try:
            req = urllib.request.Request(f"{self.bridge_url}{path}", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if isinstance(data, dict):
                        self._http_reachable = True
                        return data
        except Exception:
            pass
        return None

    def _http_rpc(self, action: str, params: dict[str, Any] | None = None, timeout: float = 25.0) -> dict[str, Any] | None:
        if self.native_devnode:
            return None
        try:
            body = json.dumps({"action": action, "params": params or {}}).encode("utf-8")
            req = urllib.request.Request(
                f"{self.bridge_url}/rpc",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if isinstance(data, dict):
                        self._http_reachable = True
                        return data
        except Exception:
            pass
        return None

    # ------------------------------------------------------------------
    # Tier 3 Fallback Transport: Multiplexed SSH ControlMaster
    # ------------------------------------------------------------------

    def _ssh_base_cmd(self, connect_timeout: int = 3) -> list[str]:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        return [
            "ssh",
            "-n",
            "-F",
            str(self.ssh_conf),
            "-o",
            "BatchMode=yes",
            "-o",
            f"ConnectTimeout={connect_timeout}",
            "-o",
            "ControlMaster=auto",
            "-o",
            f"ControlPath={self.ctrl_sock}",
            "-o",
            "ControlPersist=180s",
            self.ssh_alias,
        ]

    def remote_py(self, code: str, payload: dict[str, Any] | None = None, timeout: float = 25.0) -> dict[str, Any]:
        if self.native_devnode or not self.ssh_conf.is_file():
            return {"ok": False, "error": "Remote DEV-NODE SSH config not available."}
        b64_payload = base64.b64encode(json.dumps(payload or {}).encode("utf-8")).decode("ascii")
        wrapper = (
            "import base64, json, sys; "
            "import os; sys.path.insert(0, os.path.expanduser('~/DEV-NODE/Tools')); "
            f"ARGS = json.loads(base64.b64decode('{b64_payload}').decode('utf-8')); "
            + code
        )
        b64_script = base64.b64encode(wrapper.encode("utf-8")).decode("ascii")
        remote_cmd = f"/usr/bin/python3 -c \"import base64; exec(base64.b64decode('{b64_script}').decode('utf-8'))\""
        try:
            proc = subprocess.run(
                [*self._ssh_base_cmd(), remote_cmd],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            if proc.returncode != 0:
                return {"ok": False, "error": (proc.stderr.strip() or f"SSH exit {proc.returncode}")[:260]}
            lines = [ln.strip() for ln in proc.stdout.strip().splitlines() if ln.strip()]
            if not lines:
                return {"ok": False, "error": "Empty response from DEV-NODE."}
            return json.loads(lines[-1])
        except Exception as exc:
            return {"ok": False, "error": str(exc)[:260]}

    # ------------------------------------------------------------------
    # Background Non-Blocking Poller for Remote Live SDR / ADS-B / Sensors
    # ------------------------------------------------------------------

    def _start_remote_sdr_poller(self) -> None:
        if self._poller_started:
            return
        self._poller_started = True

        def loop() -> None:
            while True:
                try:
                    if not self._bridge_reachable:
                        time.sleep(2.5)
                        continue
                    with self._lock:
                        has_http_audio = self._audio_job is not None
                        rem_job = (self._last_remote_sdr.get("active_job") or {}) if isinstance(self._last_remote_sdr, dict) else {}
                    if has_http_audio:
                        time.sleep(0.9)
                        continue
                    if self._http_reachable:
                        # Sub-10ms live poll over 127.0.0.1:18443/sdr/live!
                        snap = self._http_get_json("/sdr/live", timeout=2.5)
                        if snap and snap.get("ok"):
                            with self._lock:
                                self._last_remote_sdr["active_job"] = snap.get("active_job")
                                if isinstance(snap.get("audio_level"), dict):
                                    self._last_remote_sdr["audio_level"] = snap["audio_level"]
                                if isinstance(snap.get("adsb"), dict):
                                    self._last_remote_adsb = snap["adsb"]
                                if isinstance(snap.get("sensors"), dict):
                                    self._last_remote_sensors = snap["sensors"]
                            active_kind = (snap.get("active_job") or {}).get("kind")
                            time.sleep(1.0 if active_kind in ("adsb", "sensors", "audio", "rtltcp") else 2.2)
                            continue
                    if rem_job.get("kind") in ("adsb", "sensors"):
                        snap = self.remote_py(
                            "import sdr_ops; print(json.dumps({"
                            "'ok': True, 'active_job': sdr_ops.read_active_job(), "
                            "'adsb': sdr_ops.read_live_adsb(), 'sensors': sdr_ops.read_live_sensors(limit=18)}))",
                            timeout=4.0,
                        )
                        if snap.get("ok"):
                            with self._lock:
                                self._last_remote_sdr["active_job"] = snap.get("active_job")
                                if isinstance(snap.get("adsb"), dict):
                                    self._last_remote_adsb = snap["adsb"]
                                if isinstance(snap.get("sensors"), dict):
                                    self._last_remote_sensors = snap["sensors"]
                        time.sleep(1.3)
                    else:
                        time.sleep(2.4)
                except Exception:
                    time.sleep(3.0)

        threading.Thread(target=loop, daemon=True).start()

    # ------------------------------------------------------------------
    # Dashboard & Presence Merge (Local USB + Live 18443 / SSH DEV-NODE)
    # ------------------------------------------------------------------

    def is_device_local(self, dev_id: str) -> bool:
        if self.native_devnode:
            return True
        if dev_id in ("home_wifi", "openwrt_router"):
            return not self._bridge_reachable
        v = self._local_presence.get(dev_id)
        return bool(v.get("present")) if isinstance(v, dict) else bool(v)

    def is_device_remote(self, dev_id: str) -> bool:
        if self.native_devnode or not self._bridge_reachable:
            return False
        if self.is_device_local(dev_id) and dev_id not in ("home_wifi", "openwrt_router"):
            return False
        if dev_id in ("home_wifi", "openwrt_router"):
            return True
        if dev_id == "usb_gps":
            return bool(((self._last_remote_dash.get("usb_gps") or {}).get("connected")))
        v = self._remote_presence.get(dev_id)
        return bool(v.get("present")) if isinstance(v, dict) else bool(v)

    def get_dashboard_and_sdr_status(self) -> tuple[dict[str, Any], dict[str, Any]]:
        local_dash = field_ops.get_fast_dashboard_status()
        local_sdr = sdr_ops.get_status()
        self._local_presence = dict(local_dash.get("presence") or {})

        if self.native_devnode:
            local_dash["bridge_active"] = False
            local_dash["bridge_mode"] = "local"
            return local_dash, local_sdr

        rdash: dict[str, Any] = {}
        rsdr: dict[str, Any] = {}
        rlora: dict[str, Any] = {}

        # Tier 2 PRIMARY: Sub-10ms live HTTP Sensor & Audio Bridge (127.0.0.1:18443)
        hresp = self._http_get_json("/dashboard", timeout=2.5)
        if hresp and hresp.get("ok"):
            self._http_reachable = True
            self._bridge_reachable = True
            self._bridge_transport = "http-18443"
            self._bridge_host = "DEV-NODE Live Stream (127.0.0.1:18443)"
            rdash = hresp.get("dashboard") or {}
            rsdr = hresp.get("sdr") or {}
            rlora = hresp.get("lora") or {}
            live = self._http_get_json("/sdr/live", timeout=2.0)
            if live and live.get("ok"):
                with self._lock:
                    if isinstance(live.get("adsb"), dict):
                        self._last_remote_adsb = live["adsb"]
                    if isinstance(live.get("sensors"), dict):
                        self._last_remote_sensors = live["sensors"]
        else:
            self._http_reachable = False
            # Tier 3 FALLBACK: Multiplexed SSH
            rem = self.remote_py(
                "import field_ops, sdr_ops, lora_setup; "
                "d = field_ops.get_fast_dashboard_status(); s = sdr_ops.get_status(); l = lora_setup.get_cached_lora_state(); "
                "ad = sdr_ops.read_live_adsb(); sn = sdr_ops.read_live_sensors(limit=18); "
                "print(json.dumps({'ok': True, 'dash': d, 'sdr': s, 'lora': l, 'adsb': ad, 'sensors': sn}))",
                timeout=6.0,
            )
            if not rem.get("ok"):
                self._bridge_reachable = False
                self._bridge_transport = "local-only"
                local_dash["bridge_active"] = False
                local_dash["bridge_mode"] = "local-only"
                return local_dash, local_sdr
            self._bridge_reachable = True
            self._bridge_transport = "ssh"
            self._bridge_host = f"DEV-NODE SSH ({devops_config.node_host_label()})"
            rdash = rem.get("dash") or {}
            rsdr = rem.get("sdr") or {}
            rlora = rem.get("lora") or {}
            with self._lock:
                if isinstance(rem.get("adsb"), dict):
                    self._last_remote_adsb = rem["adsb"]
                if isinstance(rem.get("sensors"), dict):
                    self._last_remote_sensors = rem["sensors"]

        with self._lock:
            self._last_remote_dash = rdash
            self._last_remote_sdr = rsdr
            self._last_remote_lora = rlora
            self._remote_presence = dict(rdash.get("presence") or {})

        merged_presence: dict[str, Any] = {}
        local_cnt = 0
        remote_cnt = 0
        all_keys = set(self._local_presence.keys()) | set(self._remote_presence.keys())
        for k in all_keys:
            lv = dict(self._local_presence.get(k) or {})
            rv = dict(self._remote_presence.get(k) or {})
            if lv.get("present"):
                lv["source"] = "local"
                merged_presence[k] = lv
                if k != "onboard_bt":
                    local_cnt += 1
            elif rv.get("present"):
                rv["source"] = "dev-node"
                merged_presence[k] = rv
                if k != "onboard_bt":
                    remote_cnt += 1
            else:
                base = lv or rv
                base["present"] = False
                base["source"] = "none"
                merged_presence[k] = base

        local_gps = bool((local_dash.get("usb_gps") or {}).get("connected"))
        remote_gps = bool((rdash.get("usb_gps") or {}).get("connected"))
        merged_gps = local_dash.get("usb_gps") if local_gps else (rdash.get("usb_gps") or {"connected": False})

        merged = dict(local_dash)
        merged["presence"] = merged_presence
        merged["usb_gps"] = merged_gps
        merged["local_gear_count"] = local_cnt
        merged["remote_gear_count"] = remote_cnt
        merged["connected_gear_count"] = local_cnt + remote_cnt + (1 if (local_gps or remote_gps) else 0)
        merged["bridge_active"] = True
        merged["bridge_mode"] = self._bridge_transport
        merged["bridge_host"] = self._bridge_host
        merged["home_wifi_status"] = rdash.get("home_wifi_status") or local_dash.get("home_wifi_status", "Safe & Verified")
        merged["home_wifi_detail"] = rdash.get("home_wifi_detail") or local_dash.get("home_wifi_detail", "Trusted home Wi-Fi verified")
        merged["car_boot_enabled"] = bool(rdash.get("car_boot_enabled"))
        merged["lora_cached"] = rdash.get("lora_cached") or (rlora.get("cached_mesh") if isinstance(rlora, dict) else {})
        merged["remote_pi_health"] = rdash.get("health") or {}
        if isinstance(rdash.get("router"), dict):
            merged["router"] = rdash["router"]
        if isinstance(rdash.get("eeprom"), dict):
            merged["eeprom"] = rdash["eeprom"]
        if isinstance(rdash.get("guardian_events"), list):
            merged["guardian_events"] = rdash["guardian_events"]

        if (local_sdr.get("rtlsdr") or {}).get("detected"):
            eff_sdr = local_sdr
            eff_sdr["source"] = "local"
        else:
            eff_sdr = dict(rsdr)
            eff_sdr["source"] = "dev-node"
            eff_sdr["audio_output"] = local_sdr.get("audio_output") or rsdr.get("audio_output")
            with self._lock:
                if self._audio_job is not None:
                    eff_sdr["active_job"] = dict(self._audio_job)
                    eff_sdr["active_audio"] = dict(self._audio_job)
                else:
                    loc_stream = self._read_local_stream_audio_job()
                    if loc_stream:
                        eff_sdr["active_job"] = loc_stream
                        eff_sdr["active_audio"] = loc_stream

        return merged, eff_sdr

    # ------------------------------------------------------------------
    # Fast Non-Blocking UI Tick Snapshot for SDR Meter / ADS-B / Sensors
    # ------------------------------------------------------------------

    def _read_local_stream_audio_job(self) -> dict[str, Any] | None:
        if not REMOTE_AUDIO_LOCK.is_file():
            return None
        try:
            data = json.loads(REMOTE_AUDIO_LOCK.read_text(encoding="utf-8"))
            pid = int(data.get("pid") or 0)
            if pid > 0 and Path(f"/proc/{pid}").exists():
                st = (Path(f"/proc/{pid}") / "stat").read_text(errors="ignore")
                if ") Z " not in st:
                    return data
        except Exception:
            pass
        return None

    def _read_local_stream_audio_level(self) -> dict[str, Any]:
        if REMOTE_AUDIO_LEVEL.is_file():
            try:
                data = json.loads(REMOTE_AUDIO_LEVEL.read_text(encoding="utf-8"))
                if time.time() - float(data.get("updated_at", 0)) < 3.0:
                    return data
            except Exception:
                pass
        return {"rms_db": -60.0, "level_pct": 0, "playing": False}

    def read_fast_sdr_tick(self) -> dict[str, Any]:
        """Pure <1ms non-blocking snapshot for the 650ms GTK timer."""
        local_job = sdr_ops.read_active_job()
        if local_job:
            return {
                "job": local_job,
                "audio_level": sdr_ops.read_audio_level(),
                "adsb": sdr_ops.read_live_adsb() if local_job.get("kind") == "adsb" else {},
                "sensors": sdr_ops.read_live_sensors(limit=15) if local_job.get("kind") == "sensors" else {},
            }
        with self._lock:
            if self._audio_job is not None:
                return {
                    "job": dict(self._audio_job),
                    "audio_level": dict(self._audio_level),
                    "adsb": {},
                    "sensors": {},
                }
        stream_job = self._read_local_stream_audio_job()
        if stream_job:
            return {
                "job": stream_job,
                "audio_level": self._read_local_stream_audio_level(),
                "adsb": {},
                "sensors": {},
            }
        if not self.native_devnode and self._bridge_reachable:
            with self._lock:
                rjob = self._last_remote_sdr.get("active_job") if isinstance(self._last_remote_sdr, dict) else None
                return {
                    "job": rjob,
                    "audio_level": (self._last_remote_sdr.get("audio_level") or {}) if isinstance(self._last_remote_sdr, dict) else {},
                    "adsb": dict(self._last_remote_adsb),
                    "sensors": dict(self._last_remote_sensors),
                }
        return {"job": None, "audio_level": {}, "adsb": {}, "sensors": {}}

    # ------------------------------------------------------------------
    # Captures, Sessions, Sync, Device Self-Tests & T-Dongle HUD
    # ------------------------------------------------------------------

    def get_remote_sessions(self) -> list[dict[str, Any]] | None:
        if self.native_devnode or not self._http_reachable:
            return None
        res = self._http_get_json("/sessions", timeout=3.0)
        if res and res.get("ok") and isinstance(res.get("sessions"), list):
            return res["sessions"]
        return None

    def get_remote_session_detail(self, sid: str | None = None) -> dict[str, Any] | None:
        if self.native_devnode or not self._http_reachable:
            return None
        q = f"?id={urllib.parse.quote(sid)}" if sid else ""
        res = self._http_get_json(f"/session{q}", timeout=3.5)
        if res and res.get("ok"):
            return res
        return None

    def pull_synced_telemetry_from_devnode(self) -> dict[str, Any]:
        tdir = resolve_telemetry_dir()
        for sub in ("digests", "reports", "maps"):
            (tdir / sub).mkdir(parents=True, exist_ok=True)
        if self.native_devnode or not self._bridge_reachable:
            return field_ops.sync_outbox(with_briefing=True, voice=False)

        res = self._http_rpc("sync_outbox", {"with_briefing": True, "voice": False}, timeout=95.0)
        if res is None:
            res = self.remote_py(
                "import field_ops; print(json.dumps(field_ops.sync_outbox(with_briefing=True, voice=False)))",
                timeout=95.0,
            )
        if self.ssh_conf.is_file():
            ssh_e = f"ssh -F {shlex.quote(str(self.ssh_conf))} -o BatchMode=yes -o ControlMaster=auto -o ControlPath={shlex.quote(str(self.ctrl_sock))}"
            for sub in ("digests", "reports", "maps"):
                subprocess.run(
                    ["rsync", "-az", "-e", ssh_e, f"{self.ssh_alias}:DEV-NODE/Telemetry/{sub}/", f"{tdir / sub}/"],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
        return res if (res and res.get("ok")) else {"ok": True, "path": self._bridge_transport}

    def capture_everything(self, with_briefing: bool = True) -> tuple[str | None, dict[str, Any]]:
        if not self.native_devnode and self._bridge_reachable:
            cap = self._http_rpc(
                "capture_once",
                {"label": "full-8-radio-scan", "mode": "house-guardian", "ble_secs": 4, "sdr_secs": 4, "voice": False},
                timeout=90.0,
            )
            if cap and cap.get("session_id"):
                sid = cap["session_id"]
                sync_res = self._http_rpc("sync_outbox", {"with_briefing": with_briefing, "voice": False}, timeout=90.0) or {}
                if with_briefing:
                    self._http_rpc("generate_briefing", {"session_id": sid}, timeout=90.0)
                self.pull_synced_telemetry_from_devnode()
                return sid, {"ok": True, "cap": cap, "sync": sync_res}

            cap_ssh = self.remote_py(
                "import field_ops; "
                "c = field_ops.capture_once(label='full-8-radio-scan', mode='house-guardian', ble_secs=4, sdr_secs=4); "
                "sid = c.get('session_id'); "
                "s = field_ops.sync_outbox(with_briefing=bool(ARGS.get('with_briefing', True)), voice=False); "
                "br = field_ops.generate_ai_briefing(sid, voice=False) if (ARGS.get('with_briefing', True) and sid) else {}; "
                "print(json.dumps({'ok': True, 'cap': c, 'sync': s, 'briefing': br}))",
                payload={"with_briefing": with_briefing},
                timeout=130.0,
            )
            if cap_ssh.get("ok"):
                self.pull_synced_telemetry_from_devnode()
                return (cap_ssh.get("cap") or {}).get("session_id"), cap_ssh

        c = field_ops.capture_once(label="quick-full-scan", mode="house-guardian", ble_secs=4, sdr_secs=4)
        sid = c.get("session_id")
        s = field_ops.sync_outbox(with_briefing=with_briefing, voice=False)
        tdir = resolve_telemetry_dir()
        if with_briefing and sid and not (tdir / "reports" / f"{sid}-briefing.md").is_file():
            field_ops.generate_ai_briefing(sid, voice=False)
        return sid, {"ok": True, "cap": c, "sync": s}

    def capture_quick_wifi_bt(self) -> dict[str, Any]:
        if not self.native_devnode and self._bridge_reachable:
            cap = self._http_rpc(
                "capture_once",
                {"label": "quick-wifi-bt", "mode": "house-guardian", "ble_secs": 4, "sdr_secs": 0, "voice": False},
                timeout=45.0,
            )
            if cap and cap.get("session_id"):
                self.pull_synced_telemetry_from_devnode()
                return cap
            res = self.remote_py(
                "import field_ops; c = field_ops.capture_once(label='quick-wifi-bt', mode='house-guardian', ble_secs=4, sdr_secs=0); "
                "print(json.dumps({'ok': True, 'cap': c}))",
                timeout=35.0,
            )
            if res.get("ok"):
                self.pull_synced_telemetry_from_devnode()
                return res.get("cap") or {}
        return field_ops.capture_once(label="quick-wifi-bt", mode="house-guardian", ble_secs=4, sdr_secs=0)

    def test_device(self, dev_id: str) -> dict[str, Any]:
        if self.is_device_local(dev_id):
            return field_ops.test_device(dev_id)
        if self._bridge_reachable:
            res = self._http_rpc("test_device", {"device_id": dev_id}, timeout=20.0)
            if res is None:
                res = self.remote_py(
                    "import field_ops; r = field_ops.test_device(ARGS['dev_id']); r['ok'] = True; print(json.dumps(r))",
                    payload={"dev_id": dev_id},
                    timeout=20.0,
                )
            if res and res.get("summary"):
                if res.get("badge") != "UNPLUGGED" and "[Live on DEV-NODE]" not in res["summary"]:
                    res["summary"] = f"{res['summary']} [Live on DEV-NODE]"
                return res
        return field_ops.test_device(dev_id)

    def cycle_tdongle_hud(self) -> dict[str, Any]:
        if self.is_device_local("lilygo_tdongle_s3"):
            return field_ops.cycle_tdongle_hud()
        if self._bridge_reachable:
            res = self._http_rpc("cycle_tdongle_hud", {}, timeout=12.0)
            if res is None:
                res = self.remote_py(
                    "import field_ops; r = field_ops.cycle_tdongle_hud(); r.setdefault('ok', True); print(json.dumps(r))",
                    timeout=12.0,
                )
            if res and res.get("summary"):
                if "[Live on DEV-NODE]" not in res["summary"]:
                    res["summary"] = f"{res['summary']} [Live on DEV-NODE]"
                return res
        return field_ops.cycle_tdongle_hud()

    # ------------------------------------------------------------------
    # Exclusive SDR Operations (Local USB OR HTTP 18443 Audio + rtl_tcp!)
    # ------------------------------------------------------------------

    def stop_local_remote_audio_stream(self) -> list[int]:
        stopped: list[int] = []
        self._audio_stop_evt.set()
        with self._lock:
            proc = self._audio_player_proc
            self._audio_player_proc = None
            self._audio_job = None
            self._audio_level = {"rms_db": -60.0, "level_pct": 0, "playing": False}
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=0.8)
                stopped.append(proc.pid)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if REMOTE_AUDIO_LOCK.is_file():
            try:
                data = json.loads(REMOTE_AUDIO_LOCK.read_text(encoding="utf-8"))
                pgid = int(data.get("pgid") or 0)
                pid = int(data.get("pid") or 0)
                if pgid > 1 and pgid != os.getpgrp():
                    try:
                        os.killpg(pgid, signal.SIGTERM)
                        stopped.append(pgid)
                    except ProcessLookupError:
                        pass
                if pid > 1 and pid != os.getpid():
                    try:
                        os.kill(pid, signal.SIGTERM)
                        stopped.append(pid)
                    except ProcessLookupError:
                        pass
            except Exception:
                pass
            REMOTE_AUDIO_LOCK.unlink(missing_ok=True)
        REMOTE_AUDIO_LEVEL.unlink(missing_ok=True)
        return stopped

    def release_sdr(self, reset_biast_if_unused: bool = True) -> dict[str, Any]:
        stopped_local = self.stop_local_remote_audio_stream()
        res_loc = sdr_ops.release_background_sdr(reset_biast_if_unused=reset_biast_if_unused)
        if not self.native_devnode and self._bridge_reachable:
            rem = self._http_rpc("sdr_release", {"reset": reset_biast_if_unused}, timeout=12.0)
            if rem is None:
                rem = self.remote_py(
                    "import sdr_ops; r = sdr_ops.release_background_sdr(reset_biast_if_unused=bool(ARGS.get('reset', True))); "
                    "r['ok'] = True; print(json.dumps(r))",
                    payload={"reset": reset_biast_if_unused},
                    timeout=12.0,
                )
            with self._lock:
                if isinstance(self._last_remote_sdr, dict):
                    self._last_remote_sdr["active_job"] = None
                self._last_remote_adsb["running"] = False
                self._last_remote_sensors["running"] = False
            return {
                "ok": True,
                "released": True,
                "stopped_local": stopped_local + list(res_loc.get("stopped_pids") or []),
                "stopped_remote": (rem or {}).get("stopped_pids") or [],
            }
        return res_loc

    def _start_http_audio_stream(self, freq_mhz: float, mode: str, squelch: int, label: str) -> dict[str, Any]:
        """Connect to DEV-NODE http://127.0.0.1:18443/sdr/stream and play raw PCM straight to DEV-BRAIN speakers."""
        qs = urllib.parse.urlencode(
            {
                "freq": f"{freq_mhz:.4f}",
                "mode": mode,
                "squelch": str(squelch),
                "label": label or f"{freq_mhz:.3f} MHz ({mode.upper()})",
            }
        )
        url = f"{self.bridge_url}/sdr/stream?{qs}"
        try:
            resp = urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=8.0)
            if resp.status != 200:
                resp.close()
                return {"ok": False, "error": f"Bridge stream returned HTTP {resp.status}"}
            rate_hz = int(resp.headers.get("X-Audio-Rate", "32000"))
        except Exception as exc:
            return {"ok": False, "error": f"Could not open DEV-NODE audio stream: {exc}"}

        player_cmd = sdr_ops._build_player_cmd(rate_hz)
        if not player_cmd:
            resp.close()
            return {"ok": False, "error": "No local audio player (pw-play / play / aplay) found."}

        env = os.environ.copy()
        env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        player = subprocess.Popen(
            player_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )

        self._audio_stop_evt = threading.Event()
        stop_evt = self._audio_stop_evt
        aud_out = sdr_ops.get_audio_output_status()
        info = {
            "ok": True,
            "kind": "audio",
            "source": "dev-node-http-18443-stream",
            "pid": player.pid,
            "freq_mhz": round(freq_mhz, 4),
            "mode": mode,
            "rate_hz": rate_hz,
            "squelch": squelch,
            "label": (label or f"{freq_mhz:.3f} MHz ({mode.upper()})") + " [Live Stream via DEV-NODE]",
            "audio_output": aud_out.get("summary", "Local audio"),
            "started_at": utc_iso(),
        }
        with self._lock:
            self._audio_player_proc = player
            self._audio_job = info
            self._audio_level = {"updated_at": time.time(), "rms_db": -35.0, "level_pct": 25, "playing": True}

        def pump() -> None:
            chunk_bytes = max(2048, (rate_hz // 10) * 2)
            last_lvl = 0.0
            try:
                while not stop_evt.is_set():
                    data = resp.read(chunk_bytes)
                    if not data:
                        break
                    if player.stdin is not None:
                        try:
                            player.stdin.write(data)
                            player.stdin.flush()
                        except (BrokenPipeError, OSError):
                            pass
                    now = time.monotonic()
                    if now - last_lvl >= 0.25 and len(data) >= 4:
                        last_lvl = now
                        usable = len(data) - (len(data) % 2)
                        samples = array.array("h")
                        samples.frombytes(data[:usable])
                        if samples:
                            sq = sum(s * s for s in samples[::4]) / max(1, len(samples[::4]))
                            rms = math.sqrt(sq)
                            db = 20.0 * math.log10(max(1.0, rms) / 32768.0)
                            pct = max(0, min(100, int(round((db + 55.0) * (100.0 / 50.0)))))
                            with self._lock:
                                self._audio_level = {
                                    "updated_at": time.time(),
                                    "rms_db": round(db, 1),
                                    "level_pct": pct,
                                    "playing": player.poll() is None,
                                }
            except Exception:
                pass
            finally:
                try:
                    resp.close()
                except Exception:
                    pass
                try:
                    if player.stdin:
                        player.stdin.close()
                except Exception:
                    pass
                try:
                    player.terminate()
                    player.wait(timeout=0.5)
                except Exception:
                    pass
                with self._lock:
                    if self._audio_player_proc is player:
                        self._audio_player_proc = None
                        self._audio_job = None
                        self._audio_level = {"rms_db": -60.0, "level_pct": 0, "playing": False}

        th = threading.Thread(target=pump, daemon=True)
        self._audio_thread = th
        th.start()
        return info

    def start_live_audio(self, freq_mhz: float, mode: str = "wbfm", squelch: int = 0, label: str = "") -> dict[str, Any]:
        if self.is_device_local("rtlsdr_v4"):
            self.stop_local_remote_audio_stream()
            return sdr_ops.start_live_audio(freq_mhz=freq_mhz, mode=mode, squelch=squelch, label=label)

        if not self._bridge_reachable:
            return {"ok": False, "error": "RTL-SDR Blog V4 is not plugged in locally and DEV-NODE is unreachable."}

        self.release_sdr(reset_biast_if_unused=False)

        # Tier 2 PRIMARY: Live HTTP Audio Stream over 127.0.0.1:18443/sdr/stream!
        if self._http_reachable:
            res_http = self._start_http_audio_stream(freq_mhz=freq_mhz, mode=mode.lower(), squelch=squelch, label=label)
            if res_http.get("ok"):
                return res_http

        # Tier 3 FALLBACK: SSH rtl_fm pipe
        mode_l = mode.lower()
        freq_hz = int(round(freq_mhz * 1_000_000))
        if mode_l == "wbfm":
            rtl_flags = f"-M wbfm -f {freq_hz} -E deemp"
            rate_hz = 32000
        elif mode_l == "am":
            rtl_flags = f"-M am -f {freq_hz} -s 24000 -r 24000"
            rate_hz = 24000
        elif mode_l in ("usb", "lsb"):
            rtl_flags = f"-M {mode_l} -f {freq_hz} -s 16000 -r 16000"
            rate_hz = 16000
        else:
            mode_l = "nfm"
            rtl_flags = f"-M fm -f {freq_hz} -s 24000 -r 24000"
            rate_hz = 24000
        if squelch > 0:
            rtl_flags += f" -l {int(squelch)}"

        player_cmd = sdr_ops._build_player_cmd(rate_hz)
        if not player_cmd:
            return {"ok": False, "error": "No local audio player (pw-play / play / aplay) found."}

        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tee_py = STATE_DIR / "sdr_audio_tee.py"
        tee_py.write_text(sdr_ops._AUDIO_TEE_SCRIPT, encoding="utf-8")
        log_path = STATE_DIR / "remote-sdr-audio.log"
        ssh_parts = [
            "ssh", "-F", str(self.ssh_conf), "-o", "BatchMode=yes", "-o", "ConnectTimeout=4",
            self.ssh_alias, f"export PATH=/usr/local/bin:/usr/bin:/bin; exec rtl_fm {rtl_flags} -",
        ]
        shell_cmd = f"{' '.join(shlex.quote(p) for p in ssh_parts)} 2>{shlex.quote(str(log_path))} | {' '.join(shlex.quote(a) for a in [sys.executable, str(tee_py), str(rate_hz), str(REMOTE_AUDIO_LEVEL), *player_cmd])}"
        env = os.environ.copy()
        env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        proc = subprocess.Popen(["/bin/bash", "-c", shell_cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=env)
        time.sleep(1.15)
        if proc.poll() is not None:
            err_tail = log_path.read_text(errors="replace")[-320:] if log_path.is_file() else "exited immediately"
            return {"ok": False, "error": f"Remote DEV-NODE radio stream stopped ({proc.returncode}): {err_tail.strip()}"}

        aud_out = sdr_ops.get_audio_output_status()
        info = {
            "ok": True,
            "kind": "audio",
            "source": "dev-node-ssh-stream",
            "pid": proc.pid,
            "pgid": os.getpgid(proc.pid),
            "freq_mhz": round(freq_mhz, 4),
            "mode": mode_l,
            "squelch": squelch,
            "label": (label or f"{freq_mhz:.3f} MHz ({mode_l.upper()})") + " [via DEV-NODE SDR]",
            "audio_output": aud_out.get("summary", "Local audio"),
            "started_at": utc_iso(),
        }
        REMOTE_AUDIO_LOCK.write_text(json.dumps(info, indent=2), encoding="utf-8")
        return info

    def scan_best_noaa_and_play(self) -> dict[str, Any]:
        if self.is_device_local("rtlsdr_v4"):
            self.stop_local_remote_audio_stream()
            return sdr_ops.scan_best_noaa_and_play()
        if not self._bridge_reachable:
            return {"ok": False, "error": "RTL-SDR Blog V4 unplugged and DEV-NODE unreachable."}

        best_freq = 162.550
        best_db = None
        if self._http_reachable:
            r = self._http_rpc("sdr_noaa_auto", {}, timeout=20.0)
            if r and r.get("ok"):
                best_freq = float(r.get("best_freq_mhz") or 162.550)
                best_db = r.get("best_power_db")
        else:
            sw = self.run_spectrum_sweep(start_mhz=162.38, stop_mhz=162.57, bin_hz="12k")
            noaa_freqs = [162.400, 162.425, 162.450, 162.475, 162.500, 162.525, 162.550]
            hi = -999.0
            if sw.get("ok") and sw.get("bins"):
                for f in noaa_freqs:
                    nearest = min(sw["bins"], key=lambda b: abs(float(b["freq_mhz"]) - f))
                    db = float(nearest["power_db"])
                    if db > hi:
                        hi = db
                        best_freq = f
                best_db = round(hi, 1) if hi > -900 else None
        play_res = self.start_live_audio(best_freq, mode="nfm", squelch=0, label=f"NOAA Weather ({best_freq:.3f} MHz)")
        play_res["best_freq_mhz"] = best_freq
        play_res["best_power_db"] = best_db
        return play_res

    def start_live_adsb(self) -> dict[str, Any]:
        self.stop_local_remote_audio_stream()
        if self.is_device_local("rtlsdr_v4"):
            return sdr_ops.start_live_adsb()
        if not self._bridge_reachable:
            return {"ok": False, "error": "RTL-SDR Blog V4 unplugged and DEV-NODE unreachable."}
        res = self._http_rpc("sdr_start_adsb", {}, timeout=15.0)
        if res is None:
            res = self.remote_py("import sdr_ops; print(json.dumps(sdr_ops.start_live_adsb()))", timeout=15.0)
        if res and res.get("ok"):
            res["label"] = "Live Airplane Radar (1090 MHz ADS-B via DEV-NODE)"
            with self._lock:
                self._last_remote_sdr["active_job"] = res
                self._last_remote_adsb = {"ok": True, "running": True, "aircraft_count": 0, "aircraft": [], "frames_total": 0, "frames_per_sec": 0.0}
        return res or {"ok": False, "error": "Failed to start remote ADS-B."}

    def start_live_sensors(self, band_profile: str = "us") -> dict[str, Any]:
        self.stop_local_remote_audio_stream()
        if self.is_device_local("rtlsdr_v4"):
            return sdr_ops.start_live_sensors(band_profile=band_profile)
        if not self._bridge_reachable:
            return {"ok": False, "error": "RTL-SDR Blog V4 unplugged and DEV-NODE unreachable."}
        res = self._http_rpc("sdr_start_sensors", {"band_profile": band_profile}, timeout=15.0)
        if res is None:
            res = self.remote_py(
                "import sdr_ops; print(json.dumps(sdr_ops.start_live_sensors(band_profile=ARGS['bp'])))",
                payload={"bp": band_profile},
                timeout=15.0,
            )
        if res and res.get("ok"):
            res["label"] = f"Weather & TPMS Sensor Listener ({band_profile.upper()} via DEV-NODE)"
            with self._lock:
                self._last_remote_sdr["active_job"] = res
                self._last_remote_sensors = {"ok": True, "running": True, "decoded_count": 0, "events": []}
        return res or {"ok": False, "error": "Failed to start remote sensor listener."}

    def start_rtltcp(self, port: int = 1234) -> dict[str, Any]:
        """Start raw RTL-SDR Blog V4 IQ stream on 127.0.0.1:1234 (for SDR++ / GQRX / SatDump / CubicSDR)."""
        self.stop_local_remote_audio_stream()
        if self.is_device_local("rtlsdr_v4"):
            return sdr_ops.start_rtl_tcp(port=port)
        if not self._bridge_reachable:
            return {"ok": False, "error": "RTL-SDR Blog V4 unplugged and DEV-NODE unreachable."}
        res = self._http_rpc("sdr_start_rtltcp", {"port": port}, timeout=12.0)
        if res is None:
            res = self.remote_py(
                "import sdr_ops; print(json.dumps(sdr_ops.start_rtl_tcp(port=int(ARGS['p']))))",
                payload={"p": port},
                timeout=12.0,
            )
        if res and res.get("ok"):
            res["label"] = f"Raw IQ Stream (rtl_tcp://127.0.0.1:{port} via DEV-NODE)"
            with self._lock:
                self._last_remote_sdr["active_job"] = res
        return res or {"ok": False, "error": "Could not start rtl_tcp stream."}

    def run_spectrum_sweep(self, start_mhz: float, stop_mhz: float, bin_hz: str = "200k") -> dict[str, Any]:
        self.stop_local_remote_audio_stream()
        if self.is_device_local("rtlsdr_v4"):
            return sdr_ops.run_spectrum_sweep(start_mhz=start_mhz, stop_mhz=stop_mhz, bin_hz=bin_hz)
        if not self._bridge_reachable:
            return {"ok": False, "error": "RTL-SDR Blog V4 unplugged and DEV-NODE unreachable."}
        res = self._http_rpc("sdr_spectrum", {"start_mhz": start_mhz, "stop_mhz": stop_mhz, "bin_hz": bin_hz}, timeout=35.0)
        if res is None:
            res = self.remote_py(
                "import sdr_ops; print(json.dumps(sdr_ops.run_spectrum_sweep(start_mhz=ARGS['f0'], stop_mhz=ARGS['f1'], bin_hz=ARGS['bw'])))",
                payload={"f0": start_mhz, "f1": stop_mhz, "bw": bin_hz},
                timeout=35.0,
            )
        if res and res.get("ok"):
            try:
                STATE_DIR.mkdir(parents=True, exist_ok=True)
                sdr_ops.SPECTRUM_CACHE.write_text(json.dumps(res, indent=2), encoding="utf-8")
            except Exception:
                pass
        with self._lock:
            if isinstance(self._last_remote_sdr, dict):
                self._last_remote_sdr["active_job"] = None
        return res or {"ok": False, "error": "Remote spectrum sweep failed."}

    def set_biast(self, enable: bool) -> dict[str, Any]:
        self.stop_local_remote_audio_stream()
        if self.is_device_local("rtlsdr_v4"):
            return sdr_ops.set_biast(enable)
        if not self._bridge_reachable:
            return {"ok": False, "error": "RTL-SDR Blog V4 unplugged."}
        res = self._http_rpc("sdr_biast", {"enable": enable}, timeout=12.0)
        if res is not None:
            return res
        return self.remote_py(
            "import sdr_ops; print(json.dumps(sdr_ops.set_biast(bool(ARGS['en']))))",
            payload={"en": enable},
            timeout=12.0,
        )

    def launch_pro_sdr(self, app_key: str) -> dict[str, Any]:
        if self.is_device_local("rtlsdr_v4"):
            self.release_sdr(reset_biast_if_unused=False)
            return sdr_ops.launch_gui_app(app_key)
        # When running on DEV-BRAIN with RTL-SDR on DEV-NODE: start rtl_tcp://127.0.0.1:1234 automatically
        # if the Pro SDR app exists locally, else open it on DEV-NODE's Wayland display!
        rtcp = self.start_rtltcp(port=1234)
        res_loc = sdr_ops.launch_gui_app(app_key)
        if res_loc.get("ok"):
            if rtcp.get("ok"):
                res_loc["note"] = "Connect source to rtl_tcp://127.0.0.1:1234 (live DEV-NODE IQ)"
            return res_loc
        if self.native_devnode or not self._bridge_reachable:
            return res_loc
        self.release_sdr(reset_biast_if_unused=False)
        rem = self._http_rpc("sdr_launch_gui", {"app_key": app_key}, timeout=10.0)
        if rem is None:
            rem = self.remote_py(
                "import sdr_ops; r = sdr_ops.launch_gui_app(ARGS['k']); print(json.dumps(r))",
                payload={"k": app_key},
                timeout=10.0,
            )
        if rem and rem.get("ok"):
            rem["note"] = "Opened on DEV-NODE Wayland display (or use rtl_tcp://127.0.0.1:1234)"
        return rem or res_loc

    # ------------------------------------------------------------------
    # LoRa 915 MHz Meshtastic & Car Boot Switch (Local or Remote DEV-NODE)
    # ------------------------------------------------------------------

    def get_cached_lora_state(self) -> dict[str, Any]:
        if self.is_device_local("heltec_lora_v4"):
            return lora_setup.get_cached_lora_state()
        if self._bridge_reachable:
            with self._lock:
                if self._last_remote_lora:
                    return dict(self._last_remote_lora)
            res = self._http_rpc("lora_cached", {}, timeout=6.0)
            if res is None:
                res = self.remote_py("import lora_setup; s = lora_setup.get_cached_lora_state(); s['ok'] = True; print(json.dumps(s))", timeout=6.0)
            if res:
                with self._lock:
                    self._last_remote_lora = res
                return res
        return lora_setup.get_cached_lora_state()

    def scan_lora_mesh(self, listen_secs: float = 6.0) -> dict[str, Any]:
        if self.is_device_local("heltec_lora_v4"):
            return lora_setup.scan_lora_mesh(listen_secs=listen_secs)
        if self._bridge_reachable:
            res = self._http_rpc("lora_scan", {"listen_secs": listen_secs}, timeout=listen_secs + 12.0)
            if res is not None:
                st = self._http_rpc("lora_cached", {}, timeout=5.0)
                if isinstance(st, dict):
                    with self._lock:
                        self._last_remote_lora = st
                return res
            ssh_res = self.remote_py(
                "import lora_setup; r = lora_setup.scan_lora_mesh(listen_secs=float(ARGS['s'])); "
                "st = lora_setup.get_cached_lora_state(); print(json.dumps({'ok': True, 'res': r, 'lora': st}))",
                payload={"s": listen_secs},
                timeout=listen_secs + 12.0,
            )
            if ssh_res.get("ok"):
                with self._lock:
                    if isinstance(ssh_res.get("lora"), dict):
                        self._last_remote_lora = ssh_res["lora"]
                return ssh_res.get("res") or ssh_res
        return lora_setup.scan_lora_mesh(listen_secs=listen_secs)

    def send_lora_text(self, text: str, destination: str = "^all", listen_secs: float = 4.0) -> dict[str, Any]:
        if self.is_device_local("heltec_lora_v4"):
            return lora_setup.send_lora_text(text=text, destination=destination, listen_secs=listen_secs)
        if self._bridge_reachable:
            res = self._http_rpc("lora_send", {"text": text, "destination": destination, "listen_secs": listen_secs}, timeout=listen_secs + 15.0)
            if res is not None:
                st = self._http_rpc("lora_cached", {}, timeout=5.0)
                if isinstance(st, dict):
                    with self._lock:
                        self._last_remote_lora = st
                return res
            ssh_res = self.remote_py(
                "import lora_setup; r = lora_setup.send_lora_text(text=ARGS['t'], destination=ARGS['d'], listen_secs=float(ARGS['s'])); "
                "st = lora_setup.get_cached_lora_state(); print(json.dumps({'ok': True, 'res': r, 'lora': st}))",
                payload={"t": text, "d": destination, "s": listen_secs},
                timeout=listen_secs + 15.0,
            )
            if ssh_res.get("ok"):
                with self._lock:
                    if isinstance(ssh_res.get("lora"), dict):
                        self._last_remote_lora = ssh_res["lora"]
                return ssh_res.get("res") or ssh_res
        return lora_setup.send_lora_text(text=text, destination=destination, listen_secs=listen_secs)

    def set_car_boot_enabled(self, enable: bool) -> dict[str, Any]:
        if not self.native_devnode and self._bridge_reachable:
            res = self._http_rpc("car_boot_set", {"enable": enable}, timeout=10.0)
            if res is not None:
                res["host"] = "DEV-NODE"
                return res
            return self.remote_py(
                "import subprocess; cmd = ['systemctl', '--user', 'enable' if ARGS['en'] else 'disable', 'dev-node-car-autopilot.service']; "
                "rc = subprocess.run(cmd, capture_output=True, text=True, check=False); "
                "print(json.dumps({'ok': rc.returncode == 0, 'error': rc.stderr.strip(), 'host': 'DEV-NODE'}))",
                payload={"en": enable},
                timeout=10.0,
            )
        cmd = ["systemctl", "--user", "enable" if enable else "disable", "dev-node-car-autopilot.service"]
        rc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        return {"ok": rc.returncode == 0, "error": rc.stderr.strip(), "host": "local"}

    def run_watchdog_tick(self) -> dict[str, Any]:
        if not self.native_devnode and self._bridge_reachable:
            res = self._http_rpc("watchdog_tick", {"sync_to_dad": True}, timeout=35.0)
            if res is not None:
                return res
            return self.remote_py("import field_ops; print(json.dumps(field_ops.run_watchdog_tick(sync_to_dad=True)))", timeout=35.0)
        return field_ops.run_watchdog_tick(sync_to_dad=True)

    def build_offgrid_kit(self) -> dict[str, Any]:
        if not self.native_devnode and self._bridge_reachable:
            res = self._http_rpc("build_offgrid_kit", {}, timeout=190.0)
            if res is not None:
                return res
        return _handle_rpc("build_offgrid_kit", {})


def main() -> int:
    class ReuseThreadingHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    srv = ReuseThreadingHTTPServer((HOST, PORT), BridgeHandler)
    print(f"[DEV-NODE Sensor Bridge] Streaming all 8 radios + audio on http://{HOST}:{PORT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
