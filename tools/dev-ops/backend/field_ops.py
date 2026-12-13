#!/usr/bin/env python3
"""DEV-NODE Passive Field Capture, Store-and-Forward Spooler & Car Voice Co-Pilot.

Strict safety policy:
- Passive receive-only RF inspection. Never deauth, jam, or inject frames.
- Never drop an active uplink interface (e.g. wlan0 or any default-route interface)
  into monitor mode.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import select
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import devops_config

HOME = Path.home()
_ENV_TELEM = os.environ.get("DEV_NODE_TELEMETRY_DIR", "").strip()
if _ENV_TELEM:
    TELEMETRY_ROOT = Path(_ENV_TELEM).expanduser()
elif not (HOME / "DEV-NODE" / "Telemetry").exists() and (HOME / "DEV-NODE-Field-Data").exists():
    TELEMETRY_ROOT = HOME / "DEV-NODE-Field-Data"
else:
    TELEMETRY_ROOT = HOME / "DEV-NODE" / "Telemetry"
RAW_DIR = TELEMETRY_ROOT / "raw"
DIGESTS_DIR = TELEMETRY_ROOT / "digests"
OUTBOX_DIR = TELEMETRY_ROOT / "outbox"
SYNCED_RECEIPTS_DIR = TELEMETRY_ROOT / "synced-receipts"
REPORTS_DIR = TELEMETRY_ROOT / "reports"
MAPS_DIR = TELEMETRY_ROOT / "maps"
DB_PATH = TELEMETRY_ROOT / "telemetry.sqlite3"
STATE_DIR = HOME / ".local" / "state" / "dev-node"
BRIDGE_ENV_PATH = HOME / ".config" / "dev-node" / "dad-bridge.env"
GUARDIAN_BASELINE_PATH = HOME / ".config" / "dev-node" / "guardian-baseline.json"
HARDWARE_INVENTORY_PATH = HOME / ".config" / "dev-node" / "hardware-inventory.json"
DEVNODE_SETTINGS_PATH = HOME / ".config" / "dev-node" / "settings.json"
ROUTER_SSH_KEY_PATH = HOME / ".ssh" / "devnode_telemetry"
GUARDIAN_EVENTS_PATH = TELEMETRY_ROOT / "guardian-events.jsonl"
ROUTER_CACHE_PATH = STATE_DIR / "router-health.json"
EEPROM_CACHE_PATH = STATE_DIR / "eeprom-status.json"
KNOWN_LORA_PEERS_PATH = STATE_DIR / "known-lora-peers.json"
AR9271_HELPER = "/usr/local/sbin/devnode-ar9271-monitor"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(dt: datetime | None = None) -> str:
    return (dt or utc_now()).isoformat(timespec="seconds").replace("+00:00", "Z")


def ensure_dirs() -> None:
    for d in (
        TELEMETRY_ROOT,
        RAW_DIR,
        DIGESTS_DIR,
        OUTBOX_DIR,
        SYNCED_RECEIPTS_DIR,
        REPORTS_DIR,
        MAPS_DIR,
        STATE_DIR,
    ):
        d.mkdir(parents=True, exist_ok=True)


def run_cmd(cmd: list[str], timeout: float = 10.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return 127, "", f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        err = exc.stderr if isinstance(exc.stderr, str) else "timeout"
        return 124, out, err
    except OSError as exc:
        return 1, "", str(exc)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write_text(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as tmp:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_path = Path(tmp.name)
    os.chmod(tmp_path, mode)
    os.replace(tmp_path, path)


def load_bridge_env() -> dict[str, str]:
    cfg: dict[str, str] = {
        "DEV_BRAIN_USER": "box",
        "DEV_BRAIN_LAN_IP": "",
        "DEV_BRAIN_TAILSCALE_IP": "",
        "DEV_BRAIN_TAILSCALE_DNS": "",
        "DEV_BRAIN_SSH_PORT": "22",
        "DEV_BRAIN_SSH_KEY": str(HOME / ".ssh" / "devnode_to_dad_ed25519"),
        "DEV_BRAIN_SSH_CONFIG": str(HOME / ".ssh" / "devnode_dad.conf"),
        "DEV_BRAIN_OLLAMA_LOCAL_BIND": "127.0.0.1",
        "DEV_BRAIN_OLLAMA_LOCAL_PORT": "11434",
        "DEV_BRAIN_DEFAULT_MODEL": "gpt-oss:20b",
        "DEV_BRAIN_BRIEFING_MODEL": "qwen3.5:9b",
        "DEV_BRAIN_FALLBACK_MODELS": "qwen3.5:9b,gemma4:12b",
        "DEV_BRAIN_FIELD_DATA_DIR": "DEV-NODE-Field-Data",
        "DEV_NODE_HOME_SSIDS": "",
    }
    if BRIDGE_ENV_PATH.is_file():
        for raw_line in BRIDGE_ENV_PATH.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def load_guardian_baseline() -> dict[str, Any]:
    if not GUARDIAN_BASELINE_PATH.is_file():
        return {}
    try:
        data = json.loads(GUARDIAN_BASELINE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def init_db() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            label TEXT NOT NULL,
            mode TEXT NOT NULL,
            gps_fix INTEGER NOT NULL DEFAULT 0,
            lat REAL,
            lon REAL,
            alt_m REAL,
            speed_mps REAL,
            ap_count INTEGER NOT NULL DEFAULT 0,
            open_ap_count INTEGER NOT NULL DEFAULT 0,
            ble_count INTEGER NOT NULL DEFAULT 0,
            sdr_count INTEGER NOT NULL DEFAULT 0,
            cpu_temp_c REAL,
            throttled_hex TEXT,
            digest_json_path TEXT NOT NULL,
            digest_md_path TEXT NOT NULL,
            geojson_path TEXT NOT NULL,
            digest_sha256 TEXT NOT NULL,
            geojson_sha256 TEXT NOT NULL,
            manifest_sha256 TEXT NOT NULL,
            sync_status TEXT NOT NULL DEFAULT 'queued',
            synced_at TEXT,
            sync_target TEXT,
            briefing_path TEXT
        );

        CREATE TABLE IF NOT EXISTS wifi_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            bssid TEXT NOT NULL,
            ssid TEXT NOT NULL,
            channel INTEGER,
            freq_mhz INTEGER,
            band TEXT,
            signal_pct INTEGER,
            signal_dbm REAL,
            security TEXT,
            security_class TEXT,
            is_home_ssid INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS ble_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            mac TEXT NOT NULL,
            name TEXT NOT NULL,
            rssi INTEGER,
            device_class TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS sdr_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            model TEXT NOT NULL,
            device_id TEXT,
            category TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS sync_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            attempted_at TEXT NOT NULL,
            target_path TEXT NOT NULL,
            target_host TEXT,
            status TEXT NOT NULL,
            files_synced INTEGER NOT NULL DEFAULT 0,
            message TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_wifi_session ON wifi_observations(session_id);
        CREATE INDEX IF NOT EXISTS idx_ble_session ON ble_observations(session_id);
        CREATE INDEX IF NOT EXISTS idx_sdr_session ON sdr_observations(session_id);
        """
    )
    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# Hardware & Radio Safety Detection
# ---------------------------------------------------------------------------


def detect_radios_and_safety() -> dict[str, Any]:
    """Enumerate interfaces, uplinks, USB SDRs/GPS, and enforce uplink-safe radio policy."""
    rc_link, out_link, _ = run_cmd(["ip", "-j", "link"], timeout=5)
    links = json.loads(out_link) if rc_link == 0 and out_link.strip() else []

    rc_route, out_route, _ = run_cmd(["ip", "-j", "-4", "route", "show", "default"], timeout=5)
    default_routes = json.loads(out_route) if rc_route == 0 and out_route.strip() else []
    default_ifaces = {r.get("dev", "") for r in default_routes if r.get("dev")}

    rc_iw, out_iw, _ = run_cmd(["iw", "dev"], timeout=5)
    wifi_ifaces: list[dict[str, Any]] = []
    if rc_iw == 0:
        cur: dict[str, Any] | None = None
        for line in out_iw.splitlines():
            m_if = re.match(r"^\s*Interface\s+(\S+)", line)
            if m_if:
                if cur:
                    wifi_ifaces.append(cur)
                cur = {"name": m_if.group(1), "type": "unknown", "ssid": "", "channel": None}
                continue
            if cur:
                m_type = re.match(r"^\s*type\s+(\S+)", line)
                if m_type:
                    cur["type"] = m_type.group(1)
                m_ssid = re.match(r"^\s*ssid\s+(.+)$", line)
                if m_ssid:
                    cur["ssid"] = m_ssid.group(1).strip()
                m_ch = re.match(r"^\s*channel\s+(\d+)", line)
                if m_ch:
                    cur["channel"] = int(m_ch.group(1))
        if cur:
            wifi_ifaces.append(cur)

    link_states = {lnk.get("ifname", ""): lnk.get("operstate", "UNKNOWN") for lnk in links}

    protected_uplinks = set(default_ifaces)
    secondary_monitor_candidates: list[str] = []
    passive_scan_ifaces: list[str] = []

    for w in wifi_ifaces:
        name = w["name"]
        w["operstate"] = link_states.get(name, "UNKNOWN")
        is_default = name in default_ifaces
        is_hotspot = w.get("type") in ("AP", "P2P-GO")
        is_onboard = name == "wlan0"
        is_associated = bool(w.get("ssid")) or w["operstate"] == "UP"

        if is_default or is_hotspot or is_onboard:
            protected_uplinks.add(name)
            w["monitor_allowed"] = False
            w["capture_policy"] = "passive-bss-sweep-only"
            passive_scan_ifaces.append(name)
        elif not is_associated:
            w["monitor_allowed"] = True
            w["capture_policy"] = "secondary-passive-monitor-eligible"
            secondary_monitor_candidates.append(name)
        else:
            protected_uplinks.add(name)
            w["monitor_allowed"] = False
            w["capture_policy"] = "passive-bss-sweep-only"
            passive_scan_ifaces.append(name)

    rc_usb, out_usb, _ = run_cmd(["lsusb"], timeout=5)
    usb_lines = [ln.strip() for ln in out_usb.splitlines() if ln.strip()] if rc_usb == 0 else []
    rtl_sdr_devices = [
        ln
        for ln in usb_lines
        if re.search(r"0bda:283[28]|rtl283|nooelec|dvb-t|hackrf|airspy", ln, re.I)
    ]
    gps_usb_devices = [
        ln
        for ln in usb_lines
        if re.search(r"u-blox|1546:|prolific|pl2303|cp210|ft232|ch340|gps|gnss", ln, re.I)
    ]

    rc_bt, out_bt, _ = run_cmd(["bluetoothctl", "show"], timeout=4)
    bt_powered = "Powered: yes" in out_bt if rc_bt == 0 else False
    if not bt_powered and shutil.which("hciconfig"):
        _, hci_out, _ = run_cmd(["hciconfig"], timeout=3)
        bt_powered = "UP RUNNING" in hci_out

    ar9271_iface = find_ar9271_iface()
    ar9271_mode = None
    if ar9271_iface:
        for w in wifi_ifaces:
            if w["name"] == ar9271_iface:
                ar9271_mode = w.get("type")
                w["monitor_allowed"] = True
                w["capture_policy"] = "dedicated-ar9271-passive-monitor"
                if ar9271_iface not in secondary_monitor_candidates:
                    secondary_monitor_candidates.append(ar9271_iface)
                if ar9271_iface in protected_uplinks:
                    protected_uplinks.discard(ar9271_iface)

    return {
        "default_route_ifaces": sorted(default_ifaces),
        "protected_uplinks": sorted(protected_uplinks),
        "wifi_interfaces": wifi_ifaces,
        "passive_scan_ifaces": passive_scan_ifaces,
        "secondary_monitor_candidates": secondary_monitor_candidates,
        "ar9271_detected": any("0cf3:9271" in ln.lower() for ln in usb_lines),
        "ar9271_interface": ar9271_iface,
        "ar9271_mode": ar9271_mode,
        "bluetooth_powered": bt_powered,
        "rtl_sdr_detected": bool(rtl_sdr_devices),
        "rtl_sdr_devices": rtl_sdr_devices,
        "gps_usb_devices": gps_usb_devices,
        "policy": "passive-receive-only-uplink-protected",
    }


def find_ar9271_iface() -> str | None:
    net_root = Path("/sys/class/net")
    if not net_root.is_dir():
        return None
    for netdir in sorted(net_root.iterdir()):
        name = netdir.name
        if name in ("wlan0", "eth0", "lo"):
            continue
        drv = (netdir / "device" / "driver")
        try:
            if drv.exists() and drv.resolve().name == "ath9k_htc":
                return name
        except OSError:
            continue
    return None


def scan_ar9271_passive_monitor(duration_secs: int = 6) -> dict[str, Any]:
    """Run a dedicated passive 2.4 GHz monitor capture on AR9271 (ath9k_htc), hopping Ch 6 -> 1 -> 11."""
    iface = find_ar9271_iface()
    if not iface:
        return {
            "available": False,
            "interface": None,
            "driver": "ath9k_htc",
            "mode": "unavailable",
            "total_mgmt_frames": 0,
            "beacon_frames": 0,
            "probe_request_frames": 0,
            "unique_probing_clients": 0,
            "probing_client_ouis": {},
            "probed_ssids": [],
        }

    # Put AR9271 into passive monitor mode via strictly-scoped root helper
    if Path(AR9271_HELPER).is_file():
        run_cmd(["sudo", "-n", AR9271_HELPER, "enable", iface, "6"], timeout=5)

    _, iw_info, _ = run_cmd(["iw", "dev", iface, "info"], timeout=3)
    in_monitor = "type monitor" in iw_info
    if not in_monitor or not shutil.which("tshark"):
        return {
            "available": True,
            "interface": iface,
            "driver": "ath9k_htc",
            "mode": "monitor" if in_monitor else "managed",
            "total_mgmt_frames": 0,
            "beacon_frames": 0,
            "probe_request_frames": 0,
            "unique_probing_clients": 0,
            "probing_client_ouis": {},
            "probed_ssids": [],
            "note": "Interface not in monitor mode or tshark missing.",
        }

    # Background passive channel hopper across 2.4 GHz non-overlapping channels 6 -> 1 -> 11
    hop_proc: subprocess.Popen[str] | None = None
    if Path(AR9271_HELPER).is_file() and duration_secs >= 4:
        step = max(1, duration_secs // 3)
        hop_script = (
            f"sleep {step}; sudo -n {AR9271_HELPER} channel {iface} 1 >/dev/null 2>&1 || true; "
            f"sleep {step}; sudo -n {AR9271_HELPER} channel {iface} 11 >/dev/null 2>&1 || true"
        )
        hop_proc = subprocess.Popen(["/bin/bash", "-c", hop_script], text=True)

    tshark_cmd = (
        f"tshark -i {iface} -a duration:{max(3, duration_secs)} "
        f"-Y 'wlan.fc.type == 0' -T fields -E 'separator=|' "
        f"-e wlan.fc.type_subtype -e wlan.sa -e wlan.ssid"
    )
    if shutil.which("sg"):
        rc, out, err = run_cmd(["sg", "wireshark", "-c", tshark_cmd], timeout=duration_secs + 6)
    else:
        rc, out, err = run_cmd(["/bin/bash", "-c", tshark_cmd], timeout=duration_secs + 6)
    if hop_proc is not None:
        try:
            hop_proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            hop_proc.kill()

    total_mgmt = 0
    beacons = 0
    probe_reqs = 0
    probing_macs: set[str] = set()
    oui_counts: Counter[str] = Counter()
    probed_ssids: Counter[str] = Counter()

    for line in out.splitlines():
        if not line.strip():
            continue
        cols = line.split("|")
        subtype_raw = cols[0].strip() if len(cols) > 0 else ""
        sa = cols[1].strip().upper() if len(cols) > 1 else ""
        ssid_raw = cols[2].strip() if len(cols) > 2 else ""
        total_mgmt += 1
        try:
            st_val = int(subtype_raw, 16) if subtype_raw.startswith("0x") else int(subtype_raw)
        except ValueError:
            st_val = -1

        ssid = ""
        if ssid_raw and ssid_raw != "<MISSING>":
            if len(ssid_raw) % 2 == 0 and all(c in "0123456789abcdefABCDEF" for c in ssid_raw):
                try:
                    decoded = bytes.fromhex(ssid_raw).decode("utf-8", errors="ignore").strip()
                    if decoded and all(32 <= ord(ch) < 127 for ch in decoded):
                        ssid = decoded
                except ValueError:
                    pass
            elif all(32 <= ord(ch) < 127 for ch in ssid_raw):
                ssid = ssid_raw

        if st_val == 8:  # Beacon
            beacons += 1
        elif st_val == 4:  # Probe Request
            probe_reqs += 1
            if len(sa) >= 8:
                probing_macs.add(sa)
                # Anonymized OUI prefix only (never persist full client MACs in digests)
                oui_counts[sa[:8]] += 1
            if ssid:
                probed_ssids[ssid] += 1

    return {
        "available": True,
        "interface": iface,
        "driver": "ath9k_htc",
        "mode": "monitor",
        "channels_swept": [6, 1, 11],
        "duration_secs": duration_secs,
        "tshark_rc": rc,
        "total_mgmt_frames": total_mgmt,
        "beacon_frames": beacons,
        "probe_request_frames": probe_reqs,
        "unique_probing_clients": len(probing_macs),
        "probing_client_ouis": dict(oui_counts.most_common(12)),
        "probed_ssids": [s for s, _ in probed_ssids.most_common(12)],
        "stderr": err.strip()[:200] if rc != 0 and err else "",
    }


MCU_TELEMETRY_CACHE_PATH = STATE_DIR / "mcu-live-telemetry.json"
MESHTASTIC_LIVE_PATH = STATE_DIR / "meshtastic-live.json"
LORA_NODES_CACHE_PATH = STATE_DIR / "lora-nodes.json"


def detect_live_device_presence() -> dict[str, dict[str, Any]]:
    """Fast (<20 ms pure sysfs/devfs) USB & radio presence detector for dynamic GUI grey-out."""
    usb_root = Path("/sys/bus/usb/devices")
    vid_pids: set[str] = set()
    if usb_root.is_dir():
        for entry in usb_root.iterdir():
            vf = entry / "idVendor"
            pf = entry / "idProduct"
            if vf.is_file() and pf.is_file():
                try:
                    vid_pids.add(f"{vf.read_text().strip().lower()}:{pf.read_text().strip().lower()}")
                except OSError:
                    continue

    # Map TP-Link BT 5.3 USB (2357:0604) to its exact hciX controller
    bt53_hci = None
    onboard_hci = None
    bt_root = Path("/sys/class/bluetooth")
    if bt_root.is_dir():
        for hdir in sorted(bt_root.glob("hci*")):
            if ":" in hdir.name:
                continue
            try:
                dev_real = str((hdir / "device").resolve())
            except OSError:
                dev_real = ""
            if "/usb" in dev_real:
                bt53_hci = hdir.name
            else:
                onboard_hci = hdir.name

    ar_iface = find_ar9271_iface()

    def _serial_info(by_id_path: str) -> dict[str, Any]:
        p = Path(by_id_path)
        exists = p.exists()
        tty = None
        if exists:
            try:
                tty = str(p.resolve())
            except OSError:
                exists = False
        return {"present": exists, "by_id": by_id_path, "port": tty}

    # Also dynamically discover any /dev/serial/by-id/* entries on a fresh Kubuntu PC
    by_id_names: list[str] = []
    if Path("/dev/serial/by-id").is_dir():
        by_id_names = [p.name for p in sorted(Path("/dev/serial/by-id").iterdir())]

    def _match_by_id(exact_path: str, fallback_substrs: tuple[str, ...]) -> dict[str, Any]:
        info = _serial_info(exact_path)
        if info["present"]:
            return info
        for nm in by_id_names:
            low = nm.lower()
            if any(sub in low for sub in fallback_substrs):
                return _serial_info(f"/dev/serial/by-id/{nm}")
        return info

    # Fallback USB bluetooth detection if plugged into any Linux host
    if not bt53_hci and ("2357:0604" in vid_pids):
        bt53_hci = onboard_hci or "hci0"

    return {
        "rtlsdr_v4": {
            "present": ("0bda:2838" in vid_pids) or ("0bda:2832" in vid_pids),
            "vid_pid": "0bda:2838",
            "label": "RTL-SDR Blog V4 (0.5–1766 MHz)",
        },
        "ar9271": {
            "present": bool(ar_iface) or ("0cf3:9271" in vid_pids),
            "interface": ar_iface,
            "vid_pid": "0cf3:9271",
            "label": "AR9271 802.11n Monitor",
        },
        "tplink_bt53": {
            "present": ("2357:0604" in vid_pids) and bool(bt53_hci),
            "interface": bt53_hci,
            "mac": devops_config.device_mac("tplink_bt53"),
            "vid_pid": "2357:0604",
            "label": "TP-Link Bluetooth 5.3 Long-Range",
        },
        "onboard_bt": {
            "present": bool(onboard_hci),
            "interface": onboard_hci,
            "label": "Host Bluetooth Adapter",
        },
        "heltec_lora_v4": {
            **_match_by_id(
                devops_config.device_by_id("heltec_lora_v4"),
                devops_config.device_tokens("heltec_lora_v4"),
            ),
            "label": "Heltec WiFi LoRa 32 V4 (Meshtastic 915 MHz)",
        },
        "esp32_c5_wifi6_kit": {
            **_match_by_id(
                devops_config.device_by_id("esp32_c5_wifi6_kit"),
                ("5c94141695", "usb_single_serial"),
            ),
            "label": "Waveshare ESP32-C5-WIFI6-KIT (Dual-Band + 802.15.4)",
        },
        "esp32_c5_zero": {
            **_match_by_id(
                devops_config.device_by_id("esp32_c5_zero"),
                devops_config.device_tokens("esp32_c5_zero"),
            ),
            "label": "Waveshare ESP32-C5-Zero (Dual-Band + 802.15.4)",
        },
        "lilygo_tdongle_s3": {
            **_match_by_id(
                devops_config.device_by_id("lilygo_tdongle_s3"),
                devops_config.device_tokens("lilygo_tdongle_s3"),
            ),
            "label": "LILYGO T-Dongle-S3 (Android OTG + Color LCD HUD)",
        },
        "esp32_cyd": {
            **_match_by_id(
                "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0",
                ("1a86_usb_serial", "cp210"),
            ),
            "label": "ESP32 CYD 2.8\" Touch Recon Display",
        },
    }


def _read_ndjson_serial_once(tty_path: str, timeout_s: float = 9.2) -> dict[str, Any] | None:
    if not Path(tty_path).exists():
        return None
    run_cmd(["stty", "-F", tty_path, "115200", "raw", "-echo", "-hupcl"], timeout=1.5)
    try:
        fd = os.open(tty_path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
    except OSError:
        return None
    buf = ""
    t0 = time.monotonic()
    try:
        while time.monotonic() - t0 < timeout_s:
            ready, _, _ = select.select([fd], [], [], 0.25)
            if not ready:
                continue
            try:
                chunk = os.read(fd, 4096).decode("utf-8", errors="ignore")
            except OSError:
                break
            if not chunk:
                continue
            buf += chunk
            for ln in reversed(buf.splitlines()):
                s = ln.strip()
                if s.startswith("{") and s.endswith("}") and '"device"' in s:
                    try:
                        return json.loads(s)
                    except ValueError:
                        continue
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    return None


def scan_attached_rf_hardware(live_wait_secs: float = 0.0) -> dict[str, Any]:
    """Detect plugged-in ESP32-C5 / S3 / Heltec LoRa V4 / T-Dongle-S3 / CYD boards and live telemetry."""
    inv: dict[str, Any] = {}
    if HARDWARE_INVENTORY_PATH.is_file():
        try:
            inv = json.loads(HARDWARE_INVENTORY_PATH.read_text(encoding="utf-8"))
        except Exception:
            inv = {}

    cached_telem: dict[str, Any] = {}
    if MCU_TELEMETRY_CACHE_PATH.is_file():
        try:
            cached_telem = json.loads(MCU_TELEMETRY_CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            cached_telem = {}

    lora_cached: dict[str, Any] = {}
    for lp in (MESHTASTIC_LIVE_PATH, LORA_NODES_CACHE_PATH):
        if lp.is_file():
            try:
                lora_cached = json.loads(lp.read_text(encoding="utf-8"))
                if lora_cached:
                    break
            except Exception:
                lora_cached = {}

    known_by_serial: dict[str, dict[str, Any]] = {}
    for m in inv.get("mcus") or []:
        by_id = str(m.get("by_id") or "")
        if by_id:
            known_by_serial[Path(by_id).name] = m

    detected_mcus: list[dict[str, Any]] = []
    ndjson_targets: list[tuple[dict[str, Any], str]] = []
    by_id_dir = Path("/dev/serial/by-id")
    if by_id_dir.is_dir():
        for link in sorted(by_id_dir.iterdir()):
            try:
                tty_path = str(link.resolve())
            except OSError:
                continue
            meta = known_by_serial.get(link.name, {})
            board_id = str(meta.get("id") or link.name)
            board_label = meta.get("board_name") or link.name
            proto = str(meta.get("telemetry_protocol") or "")

            rec: dict[str, Any] = {
                "id": board_id,
                "board_name": board_label,
                "chip": meta.get("chip", "unknown"),
                "port": tty_path,
                "by_id": link.name,
                "flash_size": meta.get("flash_size"),
                "psram_size": meta.get("psram_size"),
                "current_firmware": meta.get("current_firmware", ""),
                "role": meta.get("role", ""),
                "radios": meta.get("radios", []),
            }
            if board_id in cached_telem:
                rec["live_telemetry"] = cached_telem[board_id]
            if proto == "meshtastic-protobuf" and lora_cached:
                rec["live_telemetry"] = {
                    "device": "heltec-v4-meshtastic",
                    "local_node": lora_cached.get("local_node"),
                    "radio_config": lora_cached.get("radio_config"),
                    "total_nodes": lora_cached.get("total_nodes", 0),
                    "remote_nodes_count": lora_cached.get("remote_nodes_count", 0),
                    "active_remote_nodes_count": lora_cached.get("active_remote_nodes_count", 0),
                }
            if live_wait_secs >= 1.5 and proto == "ndjson-115200":
                ndjson_targets.append((rec, tty_path))
            detected_mcus.append(rec)

    if ndjson_targets:
        fresh_lock = threading.Lock()

        def _worker(target_rec: dict[str, Any], port_p: str) -> None:
            pkt = _read_ndjson_serial_once(port_p, timeout_s=live_wait_secs)
            if pkt:
                with fresh_lock:
                    target_rec["live_telemetry"] = pkt
                    cached_telem[target_rec["id"]] = pkt

        threads = [threading.Thread(target=_worker, args=(r, tp), daemon=True) for r, tp in ndjson_targets]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=live_wait_secs + 2.0)

        STATE_DIR.mkdir(parents=True, exist_ok=True)
        try:
            atomic_write_text(MCU_TELEMETRY_CACHE_PATH, json.dumps(cached_telem, indent=2) + "\n")
        except Exception:
            pass

    ar_iface = find_ar9271_iface()
    presence = detect_live_device_presence()
    return {
        "mcu_count": len(detected_mcus),
        "mcus": detected_mcus,
        "ar9271_present": bool(ar_iface),
        "ar9271_interface": ar_iface,
        "tplink_bt53_present": presence["tplink_bt53"]["present"],
        "tplink_bt53_interface": presence["tplink_bt53"]["interface"],
        "lora_mesh": lora_cached,
        "presence": presence,
    }


def read_pi_health() -> dict[str, Any]:
    temp_c: float | None = None
    temp_path = Path("/sys/class/thermal/thermal_zone0/temp")
    if temp_path.is_file():
        try:
            temp_c = round(int(temp_path.read_text().strip()) / 1000.0, 1)
        except ValueError:
            temp_c = None

    throttled_hex = "unknown"
    throttle_flags: list[str] = []
    rc, out, _ = run_cmd(["vcgencmd", "get_throttled"], timeout=3)
    if rc == 0 and "=" in out:
        throttled_hex = out.strip().split("=", 1)[1].strip()
        try:
            val = int(throttled_hex, 16)
            bit_map = {
                0x1: "under_voltage_now",
                0x2: "arm_freq_capped_now",
                0x4: "currently_throttled",
                0x8: "soft_temp_limit_now",
                0x10000: "under_voltage_occurred",
                0x20000: "arm_freq_capped_occurred",
                0x40000: "throttling_occurred",
                0x80000: "soft_temp_limit_occurred",
            }
            for mask, label in bit_map.items():
                if val & mask:
                    throttle_flags.append(label)
        except ValueError:
            pass

    st = os.statvfs(str(HOME))
    nvme_total_gb = round((st.f_blocks * st.f_frsize) / (1024**3), 2)
    nvme_free_gb = round((st.f_bavail * st.f_frsize) / (1024**3), 2)
    load1, load5, load15 = os.getloadavg()

    return {
        "cpu_temp_c": temp_c,
        "throttled_hex": throttled_hex,
        "throttle_flags": throttle_flags,
        "nvme_free_gb": nvme_free_gb,
        "nvme_total_gb": nvme_total_gb,
        "load_avg": [round(load1, 2), round(load5, 2), round(load15, 2)],
    }


def read_gps_fix(samples: int = 5, timeout: float = 2.5) -> dict[str, Any]:
    """Query gpsd non-blockingly via gpspipe -w -n N."""
    result: dict[str, Any] = {
        "gpsd_reachable": False,
        "fix_mode": 0,
        "fix_status": "no-gps",
        "lat": None,
        "lon": None,
        "alt_m": None,
        "speed_mps": None,
        "track_deg": None,
        "time": None,
        "satellites_used": 0,
        "satellites_total": 0,
        "device": None,
    }
    if not shutil.which("gpspipe"):
        return result

    rc, out, _ = run_cmd(["gpspipe", "-w", "-n", str(samples)], timeout=timeout)
    if not out.strip():
        return result

    result["gpsd_reachable"] = True
    for line in out.splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        cls = obj.get("class")
        if cls == "DEVICES":
            devs = obj.get("devices") or []
            if devs:
                result["device"] = devs[0].get("path")
        elif cls == "TPV":
            mode = int(obj.get("mode", 0) or 0)
            if mode >= result["fix_mode"]:
                result["fix_mode"] = mode
                result["lat"] = obj.get("lat")
                result["lon"] = obj.get("lon")
                result["alt_m"] = obj.get("altMSL", obj.get("alt"))
                result["speed_mps"] = obj.get("speed")
                result["track_deg"] = obj.get("track")
                result["time"] = obj.get("time")
        elif cls == "SKY":
            sats = obj.get("satellites") or []
            result["satellites_total"] = len(sats)
            result["satellites_used"] = sum(1 for s in sats if s.get("used"))

    if result["fix_mode"] >= 3 and result["lat"] is not None and result["lon"] is not None:
        result["fix_status"] = "3d-fix"
    elif result["fix_mode"] == 2 and result["lat"] is not None and result["lon"] is not None:
        result["fix_status"] = "2d-fix"
    elif result["device"]:
        result["fix_status"] = "acquiring"
    else:
        result["fix_status"] = "no-gps-device"
    return result


# ---------------------------------------------------------------------------
# Passive RF Collectors (Wi-Fi, BLE, Sub-GHz rtl_433)
# ---------------------------------------------------------------------------


def freq_to_band(freq_mhz: int | None, channel: int | None) -> str:
    if freq_mhz:
        if 2400 <= freq_mhz <= 2500:
            return "2.4GHz"
        if 5000 <= freq_mhz <= 5925:
            return "5GHz"
        if 5925 < freq_mhz <= 7125:
            return "6GHz"
    if channel is not None:
        if 1 <= channel <= 14:
            return "2.4GHz"
        if 32 <= channel <= 177:
            return "5GHz"
    return "unknown"


def classify_security(sec: str) -> str:
    s = (sec or "").upper()
    if not s or s in ("--", "NONE", "OPEN"):
        return "Open"
    if "802.1X" in s or "EAP" in s or "ENTERPRISE" in s:
        return "Enterprise"
    if "WPA3" in s or "SAE" in s:
        return "WPA3"
    if "WPA2" in s or "RSN" in s:
        return "WPA2"
    if "WPA" in s:
        return "WPA"
    if "WEP" in s:
        return "WEP"
    return "Other"


def pct_to_approx_dbm(pct: int | None) -> float | None:
    if pct is None:
        return None
    return round(-100.0 + (max(0, min(100, pct)) * 0.5), 1)


def _split_nmcli_escaped(line: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    escaped = False
    for ch in line:
        if escaped:
            buf.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == ":":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


def evaluate_guardian_baseline(
    aps: list[dict[str, Any]],
    baseline: dict[str, Any],
    mode: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Evaluate observed APs against ~/.config/dev-node/guardian-baseline.json."""
    networks_cfg = baseline.get("networks") if isinstance(baseline.get("networks"), dict) else {}
    if not networks_cfg:
        return (
            {
                "baseline_loaded": False,
                "status": "uncalibrated",
                "primary_home_ssid": None,
                "trusted_bssid_count": 0,
                "verified_bssids": [],
                "rogue_bssids": [],
                "co_channel_load": [],
            },
            [],
        )

    # Case-insensitive network lookup
    net_lookup = {k.casefold(): (k, v) for k, v in networks_cfg.items() if isinstance(v, dict)}
    primary_ssid = str(baseline.get("primary_home_ssid") or "")
    trusted_total = sum(
        len(v.get("trusted_bssids") or [])
        for v in networks_cfg.values()
        if isinstance(v, dict)
    )

    verified_bssids: list[dict[str, Any]] = []
    rogue_bssids: list[dict[str, Any]] = []
    downgraded_bssids: list[dict[str, Any]] = []
    co_channel_load: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []

    channel_neighbors: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for ap in aps:
        ch = ap.get("channel")
        band = ap.get("band") or "unknown"
        if ch is not None:
            channel_neighbors.setdefault((band, int(ch)), []).append(ap)

    seen_by_net: dict[str, list[dict[str, Any]]] = {}
    for ap in aps:
        ssid_cf = str(ap.get("ssid") or "").casefold()
        if ssid_cf not in net_lookup:
            continue
        canonical_ssid, rules = net_lookup[ssid_cf]
        seen_by_net.setdefault(canonical_ssid, []).append(ap)
        bssid = str(ap.get("bssid") or "").upper()
        sec_cls = str(ap.get("security_class") or "Open")
        allowed_sec = set(rules.get("allowed_security_classes") or ["WPA2", "WPA3"])
        pinned_map = {
            str(item.get("bssid") or "").upper(): item
            for item in (rules.get("trusted_bssids") or [])
            if isinstance(item, dict) and item.get("bssid")
        }
        trusted_ouis = {str(o).upper() for o in (rules.get("trusted_ouis") or []) if o}

        is_bssid_trusted = False
        if pinned_map:
            is_bssid_trusted = bssid in pinned_map
        elif trusted_ouis:
            is_bssid_trusted = bssid[:8] in trusted_ouis

        if not is_bssid_trusted:
            rogue_info = {
                "ssid": canonical_ssid,
                "bssid": bssid,
                "band": ap.get("band"),
                "channel": ap.get("channel"),
                "signal_pct": ap.get("signal_pct"),
                "security": ap.get("security"),
                "security_class": sec_cls,
                "role": rules.get("role", "home"),
            }
            rogue_bssids.append(rogue_info)
            anomalies.append(
                {
                    "severity": "high",
                    "category": "evil-twin-rogue-ap",
                    "ssid": canonical_ssid,
                    "bssid": bssid,
                    "detail": (
                        f"Untrusted BSSID {bssid} advertising protected SSID '{canonical_ssid}' "
                        f"on {ap.get('band')} ch{ap.get('channel')} ({ap.get('security')}, signal {ap.get('signal_pct')}%)."
                    ),
                }
            )
        else:
            verified_bssids.append(
                {
                    "ssid": canonical_ssid,
                    "bssid": bssid,
                    "band": ap.get("band"),
                    "channel": ap.get("channel"),
                    "signal_pct": ap.get("signal_pct"),
                    "security": ap.get("security"),
                    "security_class": sec_cls,
                    "trust": "verified-pinned" if bssid in pinned_map else "verified-oui",
                }
            )

        if sec_cls not in allowed_sec:
            downgraded_bssids.append({"ssid": canonical_ssid, "bssid": bssid, "security_class": sec_cls})
            anomalies.append(
                {
                    "severity": "high",
                    "category": "home-encryption-downgrade",
                    "ssid": canonical_ssid,
                    "bssid": bssid,
                    "detail": (
                        f"Protected SSID '{canonical_ssid}' ({bssid}) advertising downgraded encryption "
                        f"'{sec_cls}' (expected {sorted(allowed_sec)})."
                    ),
                }
            )

        # Co-channel interference against trusted home AP's active channel
        if is_bssid_trusted and ap.get("channel") is not None:
            key = (ap.get("band") or "unknown", int(ap["channel"]))
            peers = [
                p
                for p in channel_neighbors.get(key, [])
                if str(p.get("bssid") or "").upper() != bssid
            ]
            warn_th = int(rules.get("co_channel_neighbor_warn", 3))
            high_th = int(rules.get("co_channel_neighbor_high", 5))
            load_entry = {
                "ssid": canonical_ssid,
                "bssid": bssid,
                "band": key[0],
                "channel": key[1],
                "neighbor_ap_count": len(peers),
                "strongest_neighbor_pct": max((p.get("signal_pct") or 0 for p in peers), default=0),
            }
            co_channel_load.append(load_entry)
            if len(peers) >= warn_th:
                sev = "medium" if len(peers) >= high_th else "low"
                peer_names = ", ".join(
                    f"{p['ssid']} ({p['signal_pct']}%)" for p in peers[:4]
                )
                anomalies.append(
                    {
                        "severity": sev,
                        "category": "home-co-channel-interference",
                        "ssid": canonical_ssid,
                        "channel": f"{key[0]}:ch{key[1]}",
                        "neighbor_ap_count": len(peers),
                        "detail": (
                            f"{len(peers)} neighbor AP(s) sharing {canonical_ssid}'s active channel "
                            f"{key[0]}:ch{key[1]} ({peer_names})."
                        ),
                    }
                )

    # Check if primary home network is missing while in house-guardian mode
    primary_present = bool(seen_by_net.get(primary_ssid)) if primary_ssid else False
    if mode == "house-guardian" and primary_ssid and not primary_present:
        p_rules = networks_cfg.get(primary_ssid) or {}
        if p_rules.get("required_in_house_mode"):
            anomalies.append(
                {
                    "severity": "medium",
                    "category": "primary-home-ssid-missing",
                    "ssid": primary_ssid,
                    "detail": f"Primary home SSID '{primary_ssid}' was not observed during house-guardian sweep.",
                }
            )

    if rogue_bssids:
        status = "rogue-ap-detected"
    elif downgraded_bssids:
        status = "encryption-downgrade"
    elif primary_present and verified_bssids:
        status = "verified-trusted"
    elif verified_bssids:
        status = "verified-secondary"
    else:
        status = "primary-absent"

    summary = {
        "baseline_loaded": True,
        "calibrated_from_session": baseline.get("calibrated_from_session"),
        "primary_home_ssid": primary_ssid,
        "trusted_bssid_count": trusted_total,
        "status": status,
        "verified_bssids": verified_bssids,
        "rogue_bssids": rogue_bssids,
        "co_channel_load": co_channel_load,
    }
    return summary, anomalies


def scan_wifi_passive(
    radios: dict[str, Any],
    home_ssids: list[str],
    baseline: dict[str, Any] | None = None,
    mode: str = "house-guardian",
) -> dict[str, Any]:
    """Non-disruptive passive Wi-Fi BSS sweep using nmcli or iw."""
    aps: list[dict[str, Any]] = []
    method = "none"
    errors: list[str] = []
    baseline_nets = list((baseline or {}).get("networks", {}).keys())
    all_home = list(dict.fromkeys([*home_ssids, *baseline_nets]))
    home_set = {s.casefold() for s in all_home if s}

    if shutil.which("nmcli"):
        rc, out, err = run_cmd(
            [
                "nmcli",
                "-t",
                "-e",
                "yes",
                "-f",
                "SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY",
                "dev",
                "wifi",
                "list",
                "--rescan",
                "yes",
            ],
            timeout=15,
        )
        if rc != 0 or not out.strip():
            rc, out, err = run_cmd(
                [
                    "nmcli",
                    "-t",
                    "-e",
                    "yes",
                    "-f",
                    "SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY",
                    "dev",
                    "wifi",
                    "list",
                    "--rescan",
                    "no",
                ],
                timeout=8,
            )
        if rc == 0 and out.strip():
            method = "nmcli-passive-sweep"
            seen_bssid: dict[str, dict[str, Any]] = {}
            for line in out.splitlines():
                if not line.strip():
                    continue
                cols = _split_nmcli_escaped(line)
                if len(cols) < 6:
                    continue
                ssid, bssid, chan_s, freq_s, sig_s, sec = cols[:6]
                bssid = bssid.strip().upper()
                if not bssid:
                    continue
                try:
                    channel = int(chan_s)
                except ValueError:
                    channel = None
                m_freq = re.search(r"(\d+)", freq_s)
                freq_mhz = int(m_freq.group(1)) if m_freq else None
                try:
                    sig_pct = int(sig_s)
                except ValueError:
                    sig_pct = None
                sec_clean = sec.strip() or "Open"
                sec_cls = classify_security(sec_clean)
                band = freq_to_band(freq_mhz, channel)
                rec = {
                    "bssid": bssid,
                    "ssid": ssid.strip() or "<hidden>",
                    "channel": channel,
                    "freq_mhz": freq_mhz,
                    "band": band,
                    "signal_pct": sig_pct,
                    "signal_dbm": pct_to_approx_dbm(sig_pct),
                    "security": sec_clean,
                    "security_class": sec_cls,
                    "is_home_ssid": ssid.strip().casefold() in home_set,
                }
                prev = seen_bssid.get(bssid)
                if prev is None or (rec["signal_pct"] or 0) > (prev["signal_pct"] or 0):
                    seen_bssid[bssid] = rec
            aps = sorted(seen_bssid.values(), key=lambda x: x.get("signal_pct") or 0, reverse=True)
        elif err.strip():
            errors.append(f"nmcli: {err.strip()}")

    if not aps and shutil.which("iw") and radios.get("wifi_interfaces"):
        iface = radios["wifi_interfaces"][0]["name"]
        for iw_cmd in (["iw", "dev", iface, "scan", "dump"], ["iw", "dev", iface, "scan"]):
            rc, out, err = run_cmd(iw_cmd, timeout=12)
            if rc == 0 and out.strip():
                method = " ".join(iw_cmd)
                cur: dict[str, Any] | None = None
                for line in out.splitlines():
                    m_bss = re.match(r"^BSS\s+([0-9a-fA-F:]{17})", line)
                    if m_bss:
                        if cur:
                            aps.append(cur)
                        cur = {
                            "bssid": m_bss.group(1).upper(),
                            "ssid": "<hidden>",
                            "channel": None,
                            "freq_mhz": None,
                            "band": "unknown",
                            "signal_pct": None,
                            "signal_dbm": None,
                            "security": "Open",
                            "security_class": "Open",
                            "is_home_ssid": False,
                        }
                        continue
                    if not cur:
                        continue
                    s = line.strip()
                    if s.startswith("SSID:"):
                        val = s.split(":", 1)[1].strip()
                        if val:
                            cur["ssid"] = val
                            cur["is_home_ssid"] = val.casefold() in home_set
                    elif s.startswith("freq:"):
                        try:
                            cur["freq_mhz"] = int(float(s.split(":", 1)[1].strip()))
                        except ValueError:
                            pass
                    elif s.startswith("DS Parameter set: channel"):
                        try:
                            cur["channel"] = int(s.split()[-1])
                        except ValueError:
                            pass
                    elif s.startswith("signal:"):
                        m_sig = re.search(r"(-?\d+(?:\.\d+)?)", s)
                        if m_sig:
                            dbm = float(m_sig.group(1))
                            cur["signal_dbm"] = dbm
                            cur["signal_pct"] = max(0, min(100, int((dbm + 100.0) * 2)))
                    elif "RSN:" in s:
                        cur["security"] = "WPA2"
                        cur["security_class"] = "WPA2"
                    elif "SAE" in s:
                        cur["security"] = "WPA3"
                        cur["security_class"] = "WPA3"
                    elif "802.1X" in s:
                        cur["security"] = "Enterprise"
                        cur["security_class"] = "Enterprise"
                if cur:
                    aps.append(cur)
                for ap in aps:
                    ap["band"] = freq_to_band(ap["freq_mhz"], ap["channel"])
                break
            elif err.strip():
                errors.append(f"iw: {err.strip()}")

    enc_counts = Counter(ap["security_class"] for ap in aps)
    band_counts = Counter(ap["band"] for ap in aps)
    channel_counts = Counter(
        f"{ap['band']}:ch{ap['channel']}" for ap in aps if ap.get("channel") is not None
    )

    home_matches = [ap for ap in aps if ap["is_home_ssid"]]
    guardian_eval, guardian_anomalies = evaluate_guardian_baseline(aps, baseline or {}, mode)

    return {
        "method": method,
        "total_aps": len(aps),
        "unique_ssids": len({ap["ssid"] for ap in aps if ap["ssid"] != "<hidden>"}),
        "hidden_aps": sum(1 for ap in aps if ap["ssid"] == "<hidden>"),
        "encryption_breakdown": {
            "WPA3": enc_counts.get("WPA3", 0),
            "WPA2": enc_counts.get("WPA2", 0),
            "Open": enc_counts.get("Open", 0),
            "Enterprise": enc_counts.get("Enterprise", 0),
            "WPA": enc_counts.get("WPA", 0),
            "WEP": enc_counts.get("WEP", 0),
            "Other": enc_counts.get("Other", 0),
        },
        "band_breakdown": {
            "2.4GHz": band_counts.get("2.4GHz", 0),
            "5GHz": band_counts.get("5GHz", 0),
            "6GHz": band_counts.get("6GHz", 0),
            "unknown": band_counts.get("unknown", 0),
        },
        "top_channels": [
            {"channel": ch, "ap_count": cnt} for ch, cnt in channel_counts.most_common(8)
        ],
        "home_ssid_check": {
            "watched_ssids": all_home,
            "detected_count": len(home_matches),
            "detected_bssids": [
                {
                    "ssid": ap["ssid"],
                    "bssid": ap["bssid"],
                    "channel": ap["channel"],
                    "band": ap["band"],
                    "signal_pct": ap["signal_pct"],
                    "security": ap["security"],
                }
                for ap in home_matches
            ],
            "guardian": guardian_eval,
        },
        "guardian_anomalies": guardian_anomalies,
        "errors": errors,
        "aps": aps,
    }


def classify_ble_device(name: str, info_text: str = "") -> str:
    blob = f"{name} {info_text}".lower()
    if any(k in blob for k in ("quest", "watch", "band", "garmin", "fitbit", "pixel watch", "apple watch")):
        return "wearable-or-xr"
    if any(k in blob for k in ("airpod", "buds", "headset", "audio", "speaker", "bose", "sony", "jbl", "0000110b")):
        return "audio"
    if any(k in blob for k in ("ecoflow", "bluetti", "jackery", "bms", "battery", "victron")):
        return "power-station"
    if any(k in blob for k in ("gvh", "govee", "ihoment", "bledom", "switchbot", "hue", "bulb", "therm", "sensor", "lock", "tile", "airtag")):
        return "smart-home-or-iot"
    if any(k in blob for k in ("iphone", "galaxy", "pixel", "oneplus", "macbook", "ipad", "laptop", "pc")):
        return "phone-or-computer"
    if re.fullmatch(r"[0-9a-f]{2}(-[0-9a-f]{2}){5}", name.lower()) or not name:
        return "unnamed-randomized-ble"
    return "other-named-ble"


def estimate_ble_range_band(rssi: int | None) -> str:
    if rssi is None:
        return "Unknown"
    if rssi >= -55:
        return "Immediate (<2m)"
    if rssi >= -75:
        return "Near (2–10m)"
    if rssi >= -88:
        return "Mid-Range (10–25m)"
    return "Long-Range (25m+ · BT 5.3)"


def scan_ble_passive(duration_secs: int = 6, adapter_preference: str = "auto") -> dict[str, Any]:
    if not shutil.which("bluetoothctl"):
        return {"available": False, "total_devices": 0, "classes": {}, "devices": []}

    if shutil.which("rfkill"):
        run_cmd(["rfkill", "unblock", "bluetooth"], timeout=2.0)

    rc_ctrl, out_ctrl, _ = run_cmd(["bluetoothctl", "list"], timeout=3)
    controllers: list[str] = []
    if rc_ctrl == 0:
        for ln in out_ctrl.splitlines():
            m_c = re.search(r"Controller\s+([0-9A-F:]{17})", ln, re.I)
            if m_c:
                controllers.append(m_c.group(1).upper())

    # Prefer TP-Link Bluetooth 5.3 Long-Range USB adapter (non-onboard) first!
    controllers.sort(key=lambda m: (1 if m.startswith("98:FE:54") else 0, m))

    if adapter_preference == "bt53":
        target_ctrls = [c for c in controllers if not c.startswith("98:FE:54")] or controllers[:1]
    elif adapter_preference == "onboard":
        target_ctrls = [c for c in controllers if c.startswith("98:FE:54")] or controllers[:1]
    else:
        target_ctrls = controllers[:2] if controllers else [""]

    devices_map: dict[str, dict[str, Any]] = {}
    rc_scan = 0
    wait_s = max(3, duration_secs)
    per_ctrl_s = max(3, wait_s if len(target_ctrls) <= 1 else (wait_s // 2 + 1))

    for ctrl in target_ctrls:
        ctrl_label = "TP-Link BT 5.3 LR (hci1)" if (ctrl and not ctrl.startswith("98:FE:54")) else "Onboard BT 5.0 (hci0)"
        script = (f"select {ctrl}\n" if ctrl else "") + "power on\nscan le\n"
        try:
            proc = subprocess.Popen(
                ["bluetoothctl"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            assert proc.stdin is not None
            proc.stdin.write(script)
            proc.stdin.flush()
            time.sleep(per_ctrl_s)
            proc.stdin.write("scan off\ndevices\nquit\n")
            proc.stdin.flush()
            out_scan, _ = proc.communicate(timeout=4)
            rc_scan = proc.returncode or 0
        except Exception:
            out_scan = ""
            try:
                proc.kill()  # type: ignore[possibly-undefined]
            except Exception:
                pass

        for raw_ln in out_scan.splitlines():
            line = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", raw_ln).strip()
            m_dev = re.search(r"Device\s+([0-9A-F:]{17})\s+(.+)$", line)
            if m_dev:
                mac = m_dev.group(1).upper()
                val = m_dev.group(2).strip()
                entry = devices_map.setdefault(
                    mac,
                    {
                        "mac": mac,
                        "name": mac.replace(":", "-"),
                        "rssi": None,
                        "adapter": ctrl_label,
                    },
                )
                if "TP-Link BT 5.3" in ctrl_label:
                    entry["adapter"] = ctrl_label
                m_rssi = re.search(r"RSSI:\s*(?:0x[0-9a-fA-F]+\s*\()?(-?\d+)\)?", val)
                if m_rssi:
                    new_rssi = int(m_rssi.group(1))
                    if entry["rssi"] is None or new_rssi > entry["rssi"]:
                        entry["rssi"] = new_rssi
                elif not any(
                    val.startswith(p)
                    for p in (
                        "RSSI:",
                        "TxPower:",
                        "ManufacturerData",
                        "ServiceData",
                        "UUIDs:",
                        "ModAlias:",
                        "Connected:",
                        "Advertising",
                        "Flags:",
                    )
                ):
                    if entry["name"] == mac.replace(":", "-") or len(val) > 2:
                        entry["name"] = val

    devices: list[dict[str, Any]] = []
    class_counts: Counter[str] = Counter()
    range_counts: Counter[str] = Counter()
    for mac, entry in sorted(
        devices_map.items(),
        key=lambda kv: (kv[1]["rssi"] if kv[1]["rssi"] is not None else -120),
        reverse=True,
    ):
        cls = classify_ble_device(entry["name"])
        rband = estimate_ble_range_band(entry["rssi"])
        entry["device_class"] = cls
        entry["range_band"] = rband
        class_counts[cls] += 1
        range_counts[rband] += 1
        devices.append(entry)

    return {
        "available": True,
        "controllers": controllers,
        "primary_adapter": "TP-Link BT 5.3 Long-Range (hci1)" if any(not c.startswith("98:FE:54") for c in controllers) else "Onboard BT 5.0 (hci0)",
        "scan_rc": rc_scan,
        "total_devices": len(devices),
        "classes": dict(class_counts.most_common()),
        "range_breakdown": dict(range_counts.most_common()),
        "devices": devices,
    }


def classify_sdr_event(ev: dict[str, Any]) -> str:
    blob = json.dumps(ev).lower()
    if any(k in blob for k in ("tpms", "tire", "pressure_kpa", "pressure_psi", "schrader", "toyota", "ford", "citroen")):
        return "TPMS"
    if any(k in blob for k in ("temperature", "humidity", "wind", "rain", "acurite", "ambient", "oregon", "lacrosse", "fineoffset")):
        return "weather"
    if any(k in blob for k in ("meter", "scm", "ert", "power", "watt")):
        return "utility-meter"
    return "ISM-other"


def scan_sdr_passive(radios: dict[str, Any], duration_secs: int = 6) -> dict[str, Any]:
    rtl_bin = shutil.which("rtl_433")
    if not radios.get("rtl_sdr_detected"):
        return {
            "sdr_detected": False,
            "rtl_433_available": bool(rtl_bin),
            "total_decodes": 0,
            "categories": {},
            "events": [],
            "note": "No RTL-SDR USB dongle attached.",
        }
    if not rtl_bin:
        return {
            "sdr_detected": True,
            "rtl_433_available": False,
            "total_decodes": 0,
            "categories": {},
            "events": [],
            "note": "RTL-SDR detected, but rtl_433 binary not installed.",
        }

    # Check if RTL-SDR Blog V4 is currently claimed by an active SDR receiver (SDR++, Gqrx, Sky Station, rtl_fm)
    try:
        import sdr_ops  # local sibling module

        usb_info = sdr_ops.find_rtlsdr_usb()
        primary = usb_info.get("primary") or {}
        if primary.get("busy_by"):
            holder = primary["busy_by"]
            return {
                "sdr_detected": True,
                "sdr_model": f"{primary.get('manufacturer', '')} {primary.get('product', '')}".strip(),
                "rtl_433_available": True,
                "busy_by": holder,
                "total_decodes": 0,
                "categories": {},
                "events": [],
                "note": f"RTL-SDR Blog V4 currently active in {holder.get('comm')} (PID {holder.get('pid')}); skipping rtl_433 contention.",
            }
    except Exception:
        pass

    hop = max(2, duration_secs // 2)
    rc, out, err = run_cmd(
        [rtl_bin, "-f", "433.92M", "-f", "915M", "-H", str(hop), "-F", "json", "-T", str(max(4, duration_secs))],
        timeout=duration_secs + 6,
    )
    events: list[dict[str, Any]] = []
    cats: Counter[str] = Counter()
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        cat = classify_sdr_event(ev)
        cats[cat] += 1
        events.append(
            {
                "model": str(ev.get("model", "unknown")),
                "device_id": str(ev.get("id", "")),
                "category": cat,
                "time": ev.get("time"),
                "raw": ev,
            }
        )
    return {
        "sdr_detected": True,
        "rtl_433_available": True,
        "rc": rc,
        "total_decodes": len(events),
        "categories": dict(cats.most_common()),
        "events": events[:200],
        "stderr": err.strip()[:300] if err else "",
    }


# ---------------------------------------------------------------------------
# Anomaly Analysis, GeoJSON & Digest Generation
# ---------------------------------------------------------------------------


def detect_anomalies(
    wifi: dict[str, Any],
    ble: dict[str, Any],
    sdr: dict[str, Any],
    health: dict[str, Any],
) -> list[dict[str, Any]]:
    anomalies: list[dict[str, Any]] = []
    aps = wifi.get("aps", [])

    # 1. Calibrated Guardian baseline anomalies (evil-twin rogue AP, downgrade, home co-channel)
    guardian_anomalies = list(wifi.get("guardian_anomalies") or [])
    anomalies.extend(guardian_anomalies)
    guardian_loaded = bool(((wifi.get("home_ssid_check") or {}).get("guardian") or {}).get("baseline_loaded"))

    # Fallback uncalibrated home-SSID OUI mismatch check if guardian-baseline.json is absent
    if not guardian_loaded:
        home_by_ssid: dict[str, list[dict[str, Any]]] = {}
        for ap in aps:
            if ap.get("is_home_ssid"):
                home_by_ssid.setdefault(ap["ssid"], []).append(ap)
        for ssid, matches in home_by_ssid.items():
            ouis = {m["bssid"][:8] for m in matches}
            sec_set = {m["security_class"] for m in matches}
            if len(ouis) > 1 or "Open" in sec_set:
                anomalies.append(
                    {
                        "severity": "high",
                        "category": "home-ssid-mismatch",
                        "ssid": ssid,
                        "detail": f"Home SSID '{ssid}' seen across multiple OUIs ({sorted(ouis)}) or weak security ({sorted(sec_set)}).",
                    }
                )

    # 2. Legacy WEP networks (with BSSIDs & channels)
    wep_aps = [ap for ap in aps if ap.get("security_class") == "WEP"]
    if wep_aps:
        wep_desc = ", ".join(
            f"{ap['bssid']} ({ap['ssid']}, {ap['band']}:ch{ap['channel']}, {ap['signal_pct']}%)"
            for ap in wep_aps[:6]
        )
        anomalies.append(
            {
                "severity": "high",
                "category": "legacy-wep",
                "count": len(wep_aps),
                "bssids": [ap["bssid"] for ap in wep_aps],
                "detail": f"{len(wep_aps)} nearby deprecated WEP AP(s) observed: {wep_desc}.",
            }
        )

    # 3. Open (unencrypted) networks
    open_aps = [ap for ap in aps if ap.get("security_class") == "Open"]
    if open_aps:
        open_desc = ", ".join(
            f"{ap['ssid']} ({ap['bssid']}, {ap['band']}:ch{ap['channel']})"
            for ap in open_aps[:6]
        )
        anomalies.append(
            {
                "severity": "medium",
                "category": "open-wifi",
                "count": len(open_aps),
                "bssids": [ap["bssid"] for ap in open_aps],
                "detail": f"{len(open_aps)} open (unencrypted) Wi-Fi AP(s) observed: {open_desc}.",
            }
        )

    # 4. General channel congestion (>= 5 APs on one channel)
    for ch_info in wifi.get("top_channels", []):
        if ch_info["ap_count"] >= 5:
            anomalies.append(
                {
                    "severity": "low",
                    "category": "channel-congestion",
                    "channel": ch_info["channel"],
                    "ap_count": ch_info["ap_count"],
                    "detail": f"Congested channel {ch_info['channel']} with {ch_info['ap_count']} co-channel APs.",
                }
            )

    # 5. Pi thermal / power health
    if health.get("throttle_flags"):
        anomalies.append(
            {
                "severity": "high" if any("under_voltage" in f for f in health["throttle_flags"]) else "medium",
                "category": "pi-power-thermal",
                "detail": f"Pi throttling/power flags active ({health.get('throttled_hex')}): {', '.join(health['throttle_flags'])}",
            }
        )
    if isinstance(health.get("cpu_temp_c"), (int, float)) and health["cpu_temp_c"] >= 75.0:
        anomalies.append(
            {
                "severity": "medium",
                "category": "pi-high-temp",
                "detail": f"Pi 5 CPU temperature elevated at {health['cpu_temp_c']} C.",
            }
        )

    # 6. Sub-GHz burst check
    if sdr.get("total_decodes", 0) >= 40:
        anomalies.append(
            {
                "severity": "low",
                "category": "sdr-high-activity",
                "detail": f"High Sub-GHz ISM burst activity: {sdr['total_decodes']} decodes in capture window.",
            }
        )

    return anomalies


def build_geojson(
    session_id: str,
    created_at: str,
    mode: str,
    gps_points: list[dict[str, Any]],
    wifi_aps: list[dict[str, Any]],
) -> dict[str, Any]:
    features: list[dict[str, Any]] = []
    valid_pts = [
        p for p in gps_points if p.get("lat") is not None and p.get("lon") is not None
    ]

    if len(valid_pts) >= 2:
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[p["lon"], p["lat"]] for p in valid_pts],
                },
                "properties": {
                    "kind": "gps_track",
                    "session_id": session_id,
                    "mode": mode,
                    "points": len(valid_pts),
                },
            }
        )

    if valid_pts:
        anchor = valid_pts[-1]
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [anchor["lon"], anchor["lat"]]},
                "properties": {
                    "kind": "capture_anchor",
                    "session_id": session_id,
                    "created_at": created_at,
                    "mode": mode,
                    "alt_m": anchor.get("alt_m"),
                    "speed_mps": anchor.get("speed_mps"),
                    "ap_count": len(wifi_aps),
                },
            }
        )
        for ap in wifi_aps[:50]:
            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [anchor["lon"], anchor["lat"]]},
                    "properties": {
                        "kind": "wifi_ap",
                        "ssid": ap["ssid"],
                        "bssid": ap["bssid"],
                        "band": ap["band"],
                        "channel": ap["channel"],
                        "signal_pct": ap["signal_pct"],
                        "security_class": ap["security_class"],
                    },
                }
            )
    else:
        features.append(
            {
                "type": "Feature",
                "geometry": None,
                "properties": {
                    "kind": "unlocated_capture",
                    "session_id": session_id,
                    "created_at": created_at,
                    "mode": mode,
                    "note": "No GPS fix available during capture.",
                    "ap_count": len(wifi_aps),
                },
            }
        )

    return {
        "type": "FeatureCollection",
        "properties": {
            "session_id": session_id,
            "created_at": created_at,
            "mode": mode,
            "has_gps_fix": bool(valid_pts),
        },
        "features": features,
    }


def render_digest_markdown(digest: dict[str, Any]) -> str:
    gps = digest["gps"]
    wifi = digest["wifi"]
    ble = digest["ble"]
    sdr = digest["sdr"]
    health = digest["health"]
    anomalies = digest["anomalies"]
    guardian = (wifi.get("home_ssid_check") or {}).get("guardian") or {}

    lines = [
        f"# DEV-NODE Field Digest — `{digest['session_id']}`",
        "",
        f"- **Captured (UTC):** {digest['created_at']}",
        f"- **Label:** `{digest['label']}` | **Mode:** `{digest['mode']}`",
        f"- **Radio Safety Policy:** `{digest['radio_safety']['policy']}` (protected uplinks: `{', '.join(digest['radio_safety']['protected_uplinks']) or 'none'}`)",
        f"- **GPS:** `{gps['fix_status']}` | lat={gps['lat']} lon={gps['lon']} speed={gps['speed_mps']} m/s alt={gps['alt_m']} m",
        f"- **Pi 5 Health:** CPU `{health['cpu_temp_c']} C` | throttled=`{health['throttled_hex']}` | NVMe free `{health['nvme_free_gb']} GB`",
        "",
        "## Wi-Fi Passive BSS & Home Guardian Summary",
        f"- **Total APs:** {wifi['total_aps']} (Unique SSIDs: {wifi['unique_ssids']}, Hidden: {wifi['hidden_aps']})",
        f"- **Encryption:** WPA3={wifi['encryption_breakdown']['WPA3']}, WPA2={wifi['encryption_breakdown']['WPA2']}, Open={wifi['encryption_breakdown']['Open']}, Enterprise={wifi['encryption_breakdown']['Enterprise']}, WEP={wifi['encryption_breakdown'].get('WEP', 0)}",
        f"- **Bands:** 2.4GHz={wifi['band_breakdown']['2.4GHz']}, 5GHz={wifi['band_breakdown']['5GHz']}, 6GHz={wifi['band_breakdown']['6GHz']}",
    ]
    if guardian.get("baseline_loaded"):
        lines.append(
            f"- **Home Guardian (`{guardian.get('primary_home_ssid')}`):** `{guardian.get('status')}` "
            f"(verified BSSIDs={len(guardian.get('verified_bssids') or [])}/{guardian.get('trusted_bssid_count', 0)}, "
            f"rogue BSSIDs={len(guardian.get('rogue_bssids') or [])})"
        )
    else:
        lines.append(
            f"- **Home SSID Check ({', '.join(wifi['home_ssid_check']['watched_ssids'])}):** "
            f"{wifi['home_ssid_check']['detected_count']} matching BSSID(s)"
        )
    if wifi["top_channels"]:
        ch_str = ", ".join(f"{c['channel']} ({c['ap_count']})" for c in wifi["top_channels"][:5])
        lines.append(f"- **Top Channels:** {ch_str}")

    lora = digest.get("lora_meshtastic") or {}
    lora_local = lora.get("local_node") or {}
    lora_cfg = lora.get("radio_config") or {}
    mcus = (digest.get("attached_hardware") or {}).get("mcus") or []

    lines.extend(
        [
            "",
            "## AR9271 Dedicated Passive 2.4 GHz Monitor, LoRa 915 MHz Mesh & Multi-MCU Telemetry",
            f"- **AR9271 Monitor (`{(digest.get('ar9271_monitor') or {}).get('interface') or 'none'}`):** "
            f"mode=`{(digest.get('ar9271_monitor') or {}).get('mode', 'n/a')}` | "
            f"mgmt_frames=`{(digest.get('ar9271_monitor') or {}).get('total_mgmt_frames', 0)}` | "
            f"beacons=`{(digest.get('ar9271_monitor') or {}).get('beacon_frames', 0)}` | "
            f"client_probe_reqs=`{(digest.get('ar9271_monitor') or {}).get('probe_request_frames', 0)}` "
            f"(unique probing clients=`{(digest.get('ar9271_monitor') or {}).get('unique_probing_clients', 0)}`)",
            f"- **Probing Client OUIs (Anonymized):** {json.dumps((digest.get('ar9271_monitor') or {}).get('probing_client_ouis') or {})}",
            f"- **Heltec V4 915 MHz LoRa Meshtastic (`{lora_local.get('node_id', 'n/a')}` · `{lora_local.get('long_name', 'n/a')}`):** "
            f"region=`{lora_cfg.get('region', 'US')}` (`{lora_cfg.get('primary_freq_mhz', 906.875)} MHz` `{lora_cfg.get('modem_preset', 'LONG_FAST')}`) | "
            f"nodes_total=`{lora.get('total_nodes', 0)}` (remote=`{lora.get('remote_nodes_count', 0)}`, active_remote=`{lora.get('active_remote_nodes_count', 0)}`) | "
            f"chan_util=`{lora_local.get('channel_utilization', 0)}%`",
            f"- **ESP32 CYD Recon Display (`{(digest.get('cyd_marauder') or {}).get('port') or 'none'}`):** "
            f"firmware=`{(digest.get('cyd_marauder') or {}).get('firmware', 'n/a')}` | "
            f"passive_aps=`{(digest.get('cyd_marauder') or {}).get('ap_count', 0)}`",
            f"- **Attached MCU Fleet ({len(mcus)} boards):**",
        ]
    )
    for m in mcus:
        lt = m.get("live_telemetry")
        if isinstance(lt, dict) and lt.get("device") == "esp32c5-multiprotocol-scout":
            role_tag = str(lt.get("role") or "")
            if role_tag == "dedicated-ieee802154-zigbee-thread":
                lz = lt.get("ieee802154") or {}
                lines.append(
                    f"  - **{m['board_name']} (`{m['port']}` · Dedicated 802.15.4 Ch 11–26):** "
                    f"Zigbee/Thread frames=`{lz.get('total_frames', lz.get('rx_frames', 0))}` "
                    f"(window=`{lz.get('rx_frames', 0)}`, peak_ch=`{lz.get('peak_channel', 11)}` at `{lz.get('peak_ed_dbm', -127)} dBm`, "
                    f"last_pan=`{lz.get('last_pan_id', '0x0000')}`)"
                )
            else:
                lw = lt.get("wifi") or {}
                lb = lt.get("ble") or {}
                lz = lt.get("ieee802154") or {}
                z_suffix = f" | 802.15.4=`{lz.get('rx_frames', 0)}`" if lz else ""
                lines.append(
                    f"  - **{m['board_name']} (`{m['port']}` · Dedicated Dual-Band Wi-Fi 6 + BLE 5):** "
                    f"Wi-Fi 6=`{lw.get('total', 0)}` APs (2.4G=`{lw.get('band_24g', 0)}`, 5G=`{lw.get('band_5g', 0)}`, "
                    f"802.11ax HE=`{lw.get('wifi6_he', 0)}`, WPA3=`{lw.get('wpa3', 0)}`) | BLE=`{lb.get('unique', 0)}`{z_suffix}"
                )
        elif isinstance(lt, dict) and lt.get("device") == "tdongle-s3-pocket-hud":
            lines.append(
                f"  - **{m['board_name']} (`{m['port']}`):** Pocket LCD HUD Wi-Fi=`{lt.get('wifi_aps', 0)}` APs "
                f"(WPA3=`{lt.get('wpa3_aps', 0)}`, Open=`{lt.get('open_aps', 0)}`, Peak=`{lt.get('peak_rssi_dbm', 'n/a')} dBm`) | "
                f"BLE=`{lt.get('ble_devices', 0)}`"
            )
        else:
            lines.append(f"  - **{m['board_name']} (`{m['port']}`):** `{m.get('current_firmware') or 'Active'}`")

    lines.extend(
        [
            "",
            "## Bluetooth 5.3 Long-Range & BLE Passive Summary",
            f"- **Primary Adapter:** `{ble.get('primary_adapter', 'Bluetooth')}` | **Total BLE Devices:** {ble['total_devices']}",
            f"- **Range Breakdown:** {json.dumps(ble.get('range_breakdown', {}))}",
            f"- **Classes:** {json.dumps(ble['classes'])}",
            "",
            "## Sub-GHz SDR (`rtl_433` / RTL-SDR Blog V4)",
            f"- **RTL-SDR Blog V4 Attached:** {sdr['sdr_detected']} | **Decodes:** {sdr['total_decodes']}",
            f"- **Categories:** {json.dumps(sdr['categories'])}",
            "",
            "## Anomalies & Advisories",
        ]
    )
    if anomalies:
        for a in anomalies:
            lines.append(f"- **[{a['severity'].upper()}] {a['category']}:** {a['detail']}")
    else:
        lines.append("- None detected.")

    return "\n".join(lines) + "\n"


def speak_summary(text: str) -> None:
    clean = re.sub(r"\s+", " ", text).strip()[:240]
    if not clean:
        return
    if shutil.which("spd-say"):
        subprocess.Popen(
            ["spd-say", "-r", "-5", clean],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    elif shutil.which("espeak-ng"):
        subprocess.Popen(
            ["espeak-ng", clean],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def capture_once(
    label: str = "field-sweep",
    mode: str = "auto",
    ble_secs: int = 5,
    sdr_secs: int = 6,
    voice: bool = False,
) -> dict[str, Any]:
    ensure_dirs()
    cfg = load_bridge_env()
    baseline = load_guardian_baseline()
    home_ssids = [s.strip() for s in cfg.get("DEV_NODE_HOME_SSIDS", ",".join(devops_config.home_ssids())).split(",") if s.strip()]

    now = utc_now()
    created_at = utc_iso(now)
    safe_label = re.sub(r"[^a-zA-Z0-9_-]+", "-", label.strip()).strip("-")[:48] or "sweep"
    session_id = f"{now.strftime('%Y%m%dT%H%M%SZ')}-{safe_label}"

    radios = detect_radios_and_safety()
    health = read_pi_health()
    gps = read_gps_fix(samples=5, timeout=2.5)

    resolved_mode = mode
    if resolved_mode == "auto":
        if "car" in safe_label.lower() or "drive" in safe_label.lower() or (
            isinstance(gps.get("speed_mps"), (int, float)) and gps["speed_mps"] >= 2.0
        ):
            resolved_mode = "car-mobile"
        else:
            resolved_mode = "house-guardian"

    wifi = scan_wifi_passive(radios, home_ssids, baseline=baseline, mode=resolved_mode)
    ar9271_mon = scan_ar9271_passive_monitor(duration_secs=6)
    hw_fleet = scan_attached_rf_hardware(live_wait_secs=9.2)
    lora_snap: dict[str, Any] = {"ok": False}
    if MESHTASTIC_LIVE_PATH.is_file():
        try:
            cached_live = json.loads(MESHTASTIC_LIVE_PATH.read_text(encoding="utf-8"))
            if cached_live.get("connected") or cached_live.get("ok"):
                lora_snap = cached_live
        except Exception:
            pass
    if not lora_snap.get("ok"):
        try:
            import lora_setup
            lora_snap = lora_setup.scan_lora_mesh(listen_secs=2.0)
        except Exception as exc:
            lora_snap = {"ok": False, "error": str(exc)}
    cyd_res: dict[str, Any] = {"available": False}
    try:
        import cyd_marauder
        cyd_res = cyd_marauder.quick_cyd_sweep(duration_s=5)
    except Exception as exc:
        cyd_res = {"available": False, "error": str(exc)}
    ble = scan_ble_passive(duration_secs=ble_secs)
    sdr = scan_sdr_passive(radios, duration_secs=sdr_secs)

    anomalies = detect_anomalies(wifi, ble, sdr, health)

    gps_bbox = None
    if gps.get("lat") is not None and gps.get("lon") is not None:
        gps_bbox = {
            "min_lat": gps["lat"],
            "max_lat": gps["lat"],
            "min_lon": gps["lon"],
            "max_lon": gps["lon"],
        }

    digest = {
        "schema_version": 1,
        "session_id": session_id,
        "created_at": created_at,
        "host": os.uname().nodename,
        "label": safe_label,
        "mode": resolved_mode,
        "radio_safety": {
            "policy": radios["policy"],
            "protected_uplinks": radios["protected_uplinks"],
            "secondary_monitor_candidates": radios["secondary_monitor_candidates"],
            "ar9271_interface": radios.get("ar9271_interface"),
            "rtl_sdr_detected": radios["rtl_sdr_detected"],
            "bluetooth_powered": radios["bluetooth_powered"],
        },
        "gps": {**gps, "bbox": gps_bbox},
        "wifi": {
            "method": wifi["method"],
            "total_aps": wifi["total_aps"],
            "unique_ssids": wifi["unique_ssids"],
            "hidden_aps": wifi["hidden_aps"],
            "encryption_breakdown": wifi["encryption_breakdown"],
            "band_breakdown": wifi["band_breakdown"],
            "top_channels": wifi["top_channels"],
            "home_ssid_check": wifi["home_ssid_check"],
            "top_aps": wifi["aps"][:100],
        },
        "ar9271_monitor": ar9271_mon,
        "cyd_marauder": cyd_res,
        "lora_meshtastic": {
            "ok": lora_snap.get("ok", False),
            "local_node": lora_snap.get("local_node"),
            "radio_config": lora_snap.get("radio_config"),
            "total_nodes": lora_snap.get("total_nodes", 0),
            "remote_nodes_count": lora_snap.get("remote_nodes_count", 0),
            "active_remote_nodes_count": lora_snap.get("active_remote_nodes_count", 0),
            "nodes": (lora_snap.get("nodes") or [])[:25],
        },
        "attached_hardware": hw_fleet,
        "ble": {
            "available": ble["available"],
            "primary_adapter": ble.get("primary_adapter"),
            "total_devices": ble["total_devices"],
            "classes": ble["classes"],
            "range_breakdown": ble.get("range_breakdown", {}),
            "sample_devices": ble["devices"][:35],
        },
        "sdr": {
            "sdr_detected": sdr["sdr_detected"],
            "rtl_433_available": sdr["rtl_433_available"],
            "total_decodes": sdr["total_decodes"],
            "categories": sdr["categories"],
            "sample_events": sdr["events"][:25],
        },
        "health": health,
        "anomalies": anomalies,
    }

    raw_payload = {
        "session_id": session_id,
        "created_at": created_at,
        "radios": radios,
        "gps": gps,
        "wifi": wifi,
        "ar9271_monitor": ar9271_mon,
        "cyd_marauder": cyd_res,
        "attached_hardware": hw_fleet,
        "ble": ble,
        "sdr": sdr,
        "health": health,
    }
    geojson = build_geojson(session_id, created_at, resolved_mode, [gps], wifi["aps"])
    md_text = render_digest_markdown(digest)

    raw_path = RAW_DIR / f"{session_id}.raw.json"
    digest_json_path = DIGESTS_DIR / f"{session_id}.json"
    digest_md_path = DIGESTS_DIR / f"{session_id}.md"
    geojson_path = MAPS_DIR / f"{session_id}.geojson"

    atomic_write_text(raw_path, json.dumps(raw_payload, indent=2) + "\n")
    atomic_write_text(digest_json_path, json.dumps(digest, indent=2) + "\n")
    atomic_write_text(digest_md_path, md_text)
    atomic_write_text(geojson_path, json.dumps(geojson, indent=2) + "\n")

    file_hashes = {
        f"digests/{digest_json_path.name}": sha256_file(digest_json_path),
        f"digests/{digest_md_path.name}": sha256_file(digest_md_path),
        f"maps/{geojson_path.name}": sha256_file(geojson_path),
        f"raw/{raw_path.name}": sha256_file(raw_path),
    }
    manifest_canonical = "\n".join(f"{h}  {rel}" for rel, h in sorted(file_hashes.items())) + "\n"
    manifest_sha256 = hashlib.sha256(manifest_canonical.encode("utf-8")).hexdigest()

    receipt = {
        "schema_version": 1,
        "session_id": session_id,
        "created_at": created_at,
        "mode": resolved_mode,
        "label": safe_label,
        "status": "queued",
        "files": file_hashes,
        "manifest_sha256": manifest_sha256,
    }
    receipt_path = OUTBOX_DIR / f"{session_id}.receipt.json"
    atomic_write_text(receipt_path, json.dumps(receipt, indent=2) + "\n")

    conn = init_db()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO sessions (
                session_id, created_at, label, mode, gps_fix, lat, lon, alt_m, speed_mps,
                ap_count, open_ap_count, ble_count, sdr_count, cpu_temp_c, throttled_hex,
                digest_json_path, digest_md_path, geojson_path,
                digest_sha256, geojson_sha256, manifest_sha256, sync_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued')
            """,
            (
                session_id,
                created_at,
                safe_label,
                resolved_mode,
                int(gps.get("fix_mode", 0) or 0),
                gps.get("lat"),
                gps.get("lon"),
                gps.get("alt_m"),
                gps.get("speed_mps"),
                wifi["total_aps"],
                wifi["encryption_breakdown"]["Open"],
                ble["total_devices"],
                sdr["total_decodes"],
                health["cpu_temp_c"],
                health["throttled_hex"],
                str(digest_json_path),
                str(digest_md_path),
                str(geojson_path),
                file_hashes[f"digests/{digest_json_path.name}"],
                file_hashes[f"maps/{geojson_path.name}"],
                manifest_sha256,
            ),
        )
        conn.executemany(
            """
            INSERT INTO wifi_observations (
                session_id, bssid, ssid, channel, freq_mhz, band,
                signal_pct, signal_dbm, security, security_class, is_home_ssid
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    session_id,
                    ap["bssid"],
                    ap["ssid"],
                    ap["channel"],
                    ap["freq_mhz"],
                    ap["band"],
                    ap["signal_pct"],
                    ap["signal_dbm"],
                    ap["security"],
                    ap["security_class"],
                    1 if ap["is_home_ssid"] else 0,
                )
                for ap in wifi["aps"]
            ],
        )
        conn.executemany(
            """
            INSERT INTO ble_observations (session_id, mac, name, rssi, device_class)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (session_id, d["mac"], d["name"], d.get("rssi"), d["device_class"])
                for d in ble["devices"]
            ],
        )
        conn.executemany(
            """
            INSERT INTO sdr_observations (session_id, model, device_id, category, summary_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (session_id, e["model"], e["device_id"], e["category"], json.dumps(e["raw"]))
                for e in sdr["events"]
            ],
        )
        conn.commit()
    finally:
        conn.close()

    guardian_state = ((wifi.get("home_ssid_check") or {}).get("guardian") or {}).get("status", "n/a")
    if voice:
        speak_summary(
            f"Capture {safe_label} complete. {wifi['total_aps']} Wi-Fi access points, "
            f"{ble['total_devices']} Bluetooth devices, home guardian {guardian_state}, "
            f"{len(anomalies)} advisories."
        )

    return {
        "session_id": session_id,
        "mode": resolved_mode,
        "guardian_status": guardian_state,
        "wifi_aps": wifi["total_aps"],
        "open_aps": wifi["encryption_breakdown"]["Open"],
        "wep_aps": wifi["encryption_breakdown"]["WEP"],
        "ar9271_mgmt_frames": ar9271_mon.get("total_mgmt_frames", 0),
        "ar9271_probe_requests": ar9271_mon.get("probe_request_frames", 0),
        "cyd_marauder_aps": cyd_res.get("ap_count", 0),
        "attached_mcus": hw_fleet.get("mcu_count", 0),
        "ble_devices": ble["total_devices"],
        "sdr_decodes": sdr["total_decodes"],
        "gps_status": gps["fix_status"],
        "anomalies": len(anomalies),
        "digest_json": str(digest_json_path),
        "digest_md": str(digest_md_path),
        "geojson": str(geojson_path),
        "receipt": str(receipt_path),
        "manifest_sha256": manifest_sha256,
    }


# ---------------------------------------------------------------------------
# Dual-Path DEV-BRAIN Connectivity, Atomic Sync & RTX 5080 AI Field Briefings
# ---------------------------------------------------------------------------


def tcp_reachable(host: str, port: int, timeout: float = 2.0) -> bool:
    if not host:
        return False
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def discover_live_dad_tailscale_ip(fallback: str = "") -> str:
    if fallback:
        return fallback
    rc, out, _ = run_cmd(["tailscale", "status", "--json"], timeout=3)
    if rc == 0 and out.strip():
        try:
            data = json.loads(out)
            for online_only in (True, False):
                for peer in (data.get("Peer") or {}).values():
                    if online_only and not peer.get("Online"):
                        continue
                    hn = (peer.get("HostName") or "").lower()
                    dns = (peer.get("DNSName") or "").lower()
                    if hn in ("dev-cloud", "dev-brain", "box") or "dev-cloud" in dns:
                        ips = [ip for ip in peer.get("TailscaleIPs", []) if ":" not in ip]
                        if ips:
                            return ips[0]
        except ValueError:
            pass
    return fallback


def pick_dad_ssh_target(cfg: dict[str, str]) -> tuple[str, str, str] | None:
    """Return (ssh_alias_or_host, path_kind, ip) preferring LAN (<2s) then Tailscale."""
    port = int(cfg.get("DEV_BRAIN_SSH_PORT", "22") or "22")
    lan_ip = cfg.get("DEV_BRAIN_LAN_IP", "").strip()
    if lan_ip and tcp_reachable(lan_ip, port, timeout=2.0):
        return ("dev-brain-lan", "lan", lan_ip)

    ts_ip = discover_live_dad_tailscale_ip(cfg.get("DEV_BRAIN_TAILSCALE_IP", "").strip())
    if ts_ip and tcp_reachable(ts_ip, port, timeout=2.5):
        return ("dev-brain-ts", "tailscale", ts_ip)

    ts_dns = cfg.get("DEV_BRAIN_TAILSCALE_DNS", "").strip()
    if ts_dns and tcp_reachable(ts_dns, port, timeout=2.5):
        return ("dev-brain-ts", "tailscale-dns", ts_dns)

    return None


def ollama_available_models(cfg: dict[str, str]) -> list[str]:
    bind = cfg.get("DEV_BRAIN_OLLAMA_LOCAL_BIND", "127.0.0.1")
    port = cfg.get("DEV_BRAIN_OLLAMA_LOCAL_PORT", "11434")
    url = f"http://{bind}:{port}/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
    except Exception:
        return []


def generate_ai_briefing(
    session_id: str,
    model: str | None = None,
    voice: bool = False,
) -> dict[str, Any]:
    ensure_dirs()
    cfg = load_bridge_env()
    digest_path = DIGESTS_DIR / f"{session_id}.json"
    if not digest_path.is_file():
        return {"ok": False, "error": f"Digest not found: {digest_path}"}

    models = ollama_available_models(cfg)
    if not models:
        return {"ok": False, "error": "RTX 5080 Ollama tunnel (127.0.0.1:11434) not active."}

    preferred = [model] if model else []
    if cfg.get("DEV_BRAIN_BRIEFING_MODEL"):
        preferred.append(cfg["DEV_BRAIN_BRIEFING_MODEL"])
    preferred.append(cfg.get("DEV_BRAIN_DEFAULT_MODEL", "gpt-oss:20b"))
    preferred.extend(m.strip() for m in cfg.get("DEV_BRAIN_FALLBACK_MODELS", "").split(",") if m.strip())
    chosen = next((m for m in preferred if m and m in models), models[0])

    digest_data = json.loads(digest_path.read_text(encoding="utf-8"))
    prompt = (
        "You are DEV-OPS Analyst running on DEV-BRAIN's RTX 5080. "
        "STRICT RADIO ATTRIBUTION RULE: Explicitly distinguish "
        "`wlan1` = **Qualcomm Atheros AR9271 2.4 GHz Monitor Radio** (dedicated 802.11 2.4 GHz management/beacon/probe-request monitor via ath9k_htc) "
        "from `usb:0bda:2838` = **RTL-SDR Blog V4 R828D Software Defined Radio** (0.5 MHz–1.766 GHz Sub-GHz/VHF/UHF/ISM/ADS-B SDR receiver via rtl_433 / rtl_power). "
        "Never conflate or swap `wlan1` (AR9271 Wi-Fi Monitor) and `usb:0bda:2838` (RTL-SDR Blog V4 R828D SDR).\n\n"
        "Review this strictly passive RF/BLE/SDR/GPS + AR9271 Monitor + Plugged-In ESP32/LoRa Hardware capture digest "
        "and write a concise Markdown Field Briefing (disable internal thinking preamble; output clean Markdown directly) with: "
        "(1) One-sentence executive summary, (2) Home Guardian BSSID verification & RF security findings "
        "(trusted home BSSID integrity, rogue/evil-twin check, legacy WEP/Open APs, co-channel load), "
        "(3) Explicit radio-by-radio breakdown separating `wlan1` (**Qualcomm Atheros AR9271 2.4 GHz Monitor Radio**) probe/beacon activity, "
        "`usb:0bda:2838` (**RTL-SDR Blog V4 R828D Software Defined Radio**) Sub-GHz/SDR status, Bluetooth/BLE, and attached ESP32-C5/S3/Heltec LoRa V4 hardware, "
        "and (4) Pi 5 hardware health & next recommendation.\n\n"
        + json.dumps(digest_data, indent=2)[:24000]
    )

    bind = cfg.get("DEV_BRAIN_OLLAMA_LOCAL_BIND", "127.0.0.1")
    port = cfg.get("DEV_BRAIN_OLLAMA_LOCAL_PORT", "11434")
    payload = json.dumps(
        {
            "model": chosen,
            "stream": False,
            "think": False,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Be factual, concise, and security-focused. Always distinguish "
                        "wlan1 = Qualcomm Atheros AR9271 2.4 GHz Monitor Radio from "
                        "usb:0bda:2838 = RTL-SDR Blog V4 R828D Software Defined Radio."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        f"http://{bind}:{port}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return {"ok": False, "error": f"Ollama request failed: {exc}"}

    reply = (body.get("message") or {}).get("content", "").strip()
    if not reply:
        return {"ok": False, "error": "Empty reply from Ollama."}

    briefing_path = REPORTS_DIR / f"{session_id}-briefing.md"
    header = (
        f"# RTX 5080 AI Field Briefing — `{session_id}`\n\n"
        f"- **Generated (UTC):** {utc_iso()}\n"
        f"- **Model:** `{chosen}` (via DEV-BRAIN tunnel)\n\n"
    )
    atomic_write_text(briefing_path, header + reply + "\n")

    conn = init_db()
    try:
        conn.execute(
            "UPDATE sessions SET briefing_path = ? WHERE session_id = ?",
            (str(briefing_path), session_id),
        )
        conn.commit()
    finally:
        conn.close()

    if voice:
        first_sentence = re.split(r"(?<=[.!?])\s+", reply.replace("#", "").replace("*", ""))[0]
        speak_summary(first_sentence)

    return {"ok": True, "model": chosen, "briefing_path": str(briefing_path)}


def snapshot_sqlite_for_sync() -> Path:
    snap_path = STATE_DIR / "telemetry.sync.sqlite3"
    tmp_path = STATE_DIR / "telemetry.sync.sqlite3.tmp"
    if tmp_path.exists():
        tmp_path.unlink()
    src = init_db()
    dst = sqlite3.connect(tmp_path)
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()
    os.replace(tmp_path, snap_path)
    return snap_path


def sync_outbox(with_briefing: bool = False, voice: bool = False) -> dict[str, Any]:
    ensure_dirs()
    cfg = load_bridge_env()
    receipts = sorted(OUTBOX_DIR.glob("*.receipt.json"))
    target = pick_dad_ssh_target(cfg)
    conn = init_db()

    if not target:
        msg = "DEV-BRAIN unreachable on LAN and Tailscale; receipts remain safely queued in outbox."
        conn.execute(
            "INSERT INTO sync_log (attempted_at, target_path, target_host, status, files_synced, message) VALUES (?, 'none', '', 'deferred', 0, ?)",
            (utc_iso(), msg),
        )
        conn.commit()
        conn.close()
        return {"ok": True, "synced": False, "queued_receipts": len(receipts), "message": msg}

    alias, path_kind, ip = target
    ssh_conf = cfg.get("DEV_BRAIN_SSH_CONFIG", str(HOME / ".ssh" / "devnode_dad.conf"))
    remote_dir = cfg.get("DEV_BRAIN_FIELD_DATA_DIR", "DEV-NODE-Field-Data").strip("/")

    rc_chk, _, err_chk = run_cmd(
        [
            "ssh",
            "-F",
            ssh_conf,
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=3",
            alias,
            f"mkdir -p ~/{remote_dir}/digests ~/{remote_dir}/maps ~/{remote_dir}/reports ~/{remote_dir}/receipts",
        ],
        timeout=8,
    )
    if rc_chk != 0:
        msg = f"DEV-BRAIN reachable via {path_kind} ({ip}) but SSH not yet paired ({err_chk.strip()[:140]})."
        conn.execute(
            "INSERT INTO sync_log (attempted_at, target_path, target_host, status, files_synced, message) VALUES (?, ?, ?, 'awaiting-pairing', 0, ?)",
            (utc_iso(), path_kind, ip, msg),
        )
        conn.commit()
        conn.close()
        return {"ok": True, "synced": False, "queued_receipts": len(receipts), "message": msg}

    verified_sessions: list[Path] = []
    for rpath in receipts:
        try:
            r = json.loads(rpath.read_text(encoding="utf-8"))
            ok_all = True
            for rel, expected in (r.get("files") or {}).items():
                fp = TELEMETRY_ROOT / rel
                if not fp.is_file() or sha256_file(fp) != expected:
                    ok_all = False
                    break
            if ok_all:
                verified_sessions.append(rpath)
        except Exception:
            continue

    if not verified_sessions and not with_briefing:
        conn.close()
        return {"ok": True, "synced": True, "path": path_kind, "host": ip, "synced_count": 0, "message": "Outbox empty."}

    # If outbox is empty even with_briefing, check if any session lacks a briefing yet
    unbriefed_sids: list[str] = []
    if not verified_sessions and with_briefing:
        rows = conn.execute(
            "SELECT session_id FROM sessions WHERE briefing_path IS NULL OR briefing_path = '' ORDER BY created_at DESC LIMIT 1"
        ).fetchall()
        unbriefed_sids = [row[0] for row in rows]
        if not unbriefed_sids:
            conn.close()
            return {"ok": True, "synced": True, "path": path_kind, "host": ip, "synced_count": 0, "message": "Outbox empty; all sessions briefed."}

    ssh_cmd = f"ssh -F {ssh_conf} -o BatchMode=yes"
    synced_count = 0
    errors: list[str] = []

    for sub in ("digests", "maps", "reports"):
        local_sub = TELEMETRY_ROOT / sub
        rc_rs, _, err_rs = run_cmd(
            ["rsync", "-az", "--delay-updates", "-e", ssh_cmd, f"{local_sub}/", f"{alias}:{remote_dir}/{sub}/"],
            timeout=60,
        )
        if rc_rs != 0:
            errors.append(f"rsync {sub}: {err_rs.strip()}")

    if GUARDIAN_EVENTS_PATH.is_file():
        run_cmd(
            ["rsync", "-az", "--delay-updates", "-e", ssh_cmd, str(GUARDIAN_EVENTS_PATH), f"{alias}:{remote_dir}/guardian-events.jsonl"],
            timeout=20,
        )

    try:
        snap = snapshot_sqlite_for_sync()
        rc_db, _, err_db = run_cmd(
            ["rsync", "-az", "--delay-updates", "-e", ssh_cmd, str(snap), f"{alias}:{remote_dir}/telemetry.sqlite3"],
            timeout=45,
        )
        if rc_db != 0:
            errors.append(f"rsync sqlite: {err_db.strip()}")
    except Exception as exc:
        errors.append(f"sqlite snapshot: {exc}")

    if not errors and verified_sessions:
        rc_rec, _, err_rec = run_cmd(
            ["rsync", "-az", "--delay-updates", "-e", ssh_cmd, f"{OUTBOX_DIR}/", f"{alias}:{remote_dir}/receipts/"],
            timeout=30,
        )
        if rc_rec != 0:
            errors.append(f"rsync receipts: {err_rec.strip()}")

    now_s = utc_iso()
    briefings_created: list[str] = []
    if not errors:
        for rpath in verified_sessions:
            r = json.loads(rpath.read_text(encoding="utf-8"))
            sid = r["session_id"]
            r["status"] = "synced"
            r["synced_at"] = now_s
            r["sync_target"] = f"{path_kind}:{ip}"
            dst_receipt = SYNCED_RECEIPTS_DIR / rpath.name
            atomic_write_text(dst_receipt, json.dumps(r, indent=2) + "\n")
            rpath.unlink(missing_ok=True)
            conn.execute(
                "UPDATE sessions SET sync_status = 'synced', synced_at = ?, sync_target = ? WHERE session_id = ?",
                (now_s, f"{path_kind}:{ip}", sid),
            )
            conn.commit()
            synced_count += 1
            if with_briefing:
                br = generate_ai_briefing(sid, voice=voice)
                if br.get("ok"):
                    briefings_created.append(br["briefing_path"])

        for sid in unbriefed_sids:
            br = generate_ai_briefing(sid, voice=voice)
            if br.get("ok"):
                briefings_created.append(br["briefing_path"])

        if briefings_created:
            run_cmd(
                ["rsync", "-az", "--delay-updates", "-e", ssh_cmd, f"{REPORTS_DIR}/", f"{alias}:{remote_dir}/reports/"],
                timeout=30,
            )
        if synced_count > 0 or briefings_created:
            try:
                snap2 = snapshot_sqlite_for_sync()
                run_cmd(
                    ["rsync", "-az", "--delay-updates", "-e", ssh_cmd, str(snap2), f"{alias}:{remote_dir}/telemetry.sqlite3"],
                    timeout=45,
                )
            except Exception:
                pass

        conn.execute(
            "INSERT INTO sync_log (attempted_at, target_path, target_host, status, files_synced, message) VALUES (?, ?, ?, 'synced', ?, ?)",
            (now_s, path_kind, ip, synced_count, f"Synced {synced_count} session(s) via {path_kind} ({ip})."),
        )
        conn.commit()
        conn.close()
        return {
            "ok": True,
            "synced": True,
            "path": path_kind,
            "host": ip,
            "synced_count": synced_count,
            "briefings_created": briefings_created,
        }

    err_msg = "; ".join(errors)
    conn.execute(
        "INSERT INTO sync_log (attempted_at, target_path, target_host, status, files_synced, message) VALUES (?, ?, ?, 'error', 0, ?)",
        (now_s, path_kind, ip, err_msg[:400]),
    )
    conn.commit()
    conn.close()
    return {"ok": False, "synced": False, "path": path_kind, "host": ip, "error": err_msg}


def get_status_snapshot() -> dict[str, Any]:
    ensure_dirs()
    cfg = load_bridge_env()
    baseline = load_guardian_baseline()
    radios = detect_radios_and_safety()
    hw_fleet = scan_attached_rf_hardware()
    health = read_pi_health()
    gps = read_gps_fix(samples=3, timeout=1.5)
    models = ollama_available_models(cfg)
    dad_target = pick_dad_ssh_target(cfg)
    outbox_count = len(list(OUTBOX_DIR.glob("*.receipt.json")))
    digest_count = len(list(DIGESTS_DIR.glob("*.json")))
    report_count = len(list(REPORTS_DIR.glob("*-briefing.md")))
    tunnel_state = {}
    tfile = STATE_DIR / "tunnel-status.json"
    if tfile.is_file():
        try:
            tunnel_state = json.loads(tfile.read_text(encoding="utf-8"))
        except Exception:
            pass

    rc_auto, out_auto, _ = run_cmd(
        ["systemctl", "--user", "is-enabled", "dev-node-car-autopilot.service"], timeout=2
    )
    rc_act, out_act, _ = run_cmd(
        ["systemctl", "--user", "is-active", "dev-node-car-autopilot.service"], timeout=2
    )

    return {
        "checked_at": utc_iso(),
        "radios": radios,
        "attached_hardware": hw_fleet,
        "health": health,
        "gps": gps,
        "guardian_baseline": {
            "loaded": bool(baseline.get("networks")),
            "primary_home_ssid": baseline.get("primary_home_ssid"),
            "trusted_bssid_count": sum(
                len((v or {}).get("trusted_bssids") or [])
                for v in (baseline.get("networks") or {}).values()
                if isinstance(v, dict)
            ),
        },
        "car_autopilot": {
            "enabled_on_boot": rc_auto == 0 and out_auto.strip() == "enabled",
            "active_now": rc_act == 0 and out_act.strip() == "active",
        },
        "dad_bridge": {
            "reachable_target": dad_target[1] if dad_target else "offline",
            "reachable_host": dad_target[2] if dad_target else None,
            "lan_ip": cfg.get("DEV_BRAIN_LAN_IP"),
            "tailscale_ip": cfg.get("DEV_BRAIN_TAILSCALE_IP"),
            "ssh_port": cfg.get("DEV_BRAIN_SSH_PORT"),
            "ollama_tunnel_active": bool(models),
            "ollama_models": models,
            "tunnel_daemon": tunnel_state,
        },
        "telemetry": {
            "digests": digest_count,
            "outbox_queued": outbox_count,
            "ai_briefings": report_count,
            "sqlite_db": str(DB_PATH),
        },
        "router": get_openwrt_router_health(force=False),
        "eeprom": get_eeprom_status(force=False),
        "guardian_events": read_guardian_events(limit=12),
    }


# ---------------------------------------------------------------------------
# Paired GL.iNet GL-AXT1800 OpenWrt Router Feed, Pi 5 EEPROM & 24/7 Watchdog
# ---------------------------------------------------------------------------


def _format_uptime(seconds: int) -> str:
    s = max(0, int(seconds))
    days, rem = divmod(s, 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h {mins}m"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def read_ext5v_voltage() -> float | None:
    """Read Pi 5 EXT5V_V input rail voltage via vcgencmd pmic_read_adc (non-blocking)."""
    if not shutil.which("vcgencmd"):
        return None
    rc, out, _ = run_cmd(["vcgencmd", "pmic_read_adc"], timeout=1.5)
    if rc != 0:
        return None
    m = re.search(r"EXT5V_V\s+volt\(\d+\)=([0-9.]+)V", out)
    if m:
        try:
            return round(float(m.group(1)), 3)
        except ValueError:
            return None
    return None


def get_openwrt_router_health(force: bool = False) -> dict[str, Any]:
    """Fast (<1.5s, 15s cached) collector for paired GL.iNet GL-AXT1800 OpenWrt router."""
    ensure_dirs()
    now_ts = time.time()
    if not force and ROUTER_CACHE_PATH.is_file():
        try:
            cached = json.loads(ROUTER_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and (now_ts - float(cached.get("_cached_epoch", 0))) < 15.0:
                return cached
        except Exception:
            pass

    host = devops_config.router_host()
    login = "root"
    if DEVNODE_SETTINGS_PATH.is_file():
        try:
            st = json.loads(DEVNODE_SETTINGS_PATH.read_text(encoding="utf-8"))
            host = str(st.get("telemetry_host") or host).strip()
            login = str(st.get("telemetry_login") or login).strip()
        except Exception:
            pass

    key_path = ROUTER_SSH_KEY_PATH
    fallback = {
        "ok": False,
        "reachable": False,
        "mode": "away-mobile",
        "model": "GL.iNet GL-AXT1800",
        "host": host,
        "os_version": "OpenWrt",
        "uptime_s": 0,
        "uptime_human": "—",
        "load_avg": [0.0, 0.0, 0.0],
        "mem_avail_mb": 0,
        "mem_total_mb": 0,
        "mem_free_pct": 0,
        "wan_up": False,
        "active_uplink": "Away / Mobile Mode",
        "rx_gb": 0.0,
        "tx_gb": 0.0,
        "status_text": "Away / Mobile Mode (Off Home LAN)",
        "summary": f"Home router ({host}) is not on this network — operating in Away / Mobile Mode.",
        "checked_at": utc_iso(),
        "_cached_epoch": now_ts,
    }

    if not key_path.is_file():
        fallback["summary"] = f"Router SSH telemetry key not present on this host (normal on non-DEV-NODE PCs)."
        try:
            atomic_write_text(ROUTER_CACHE_PATH, json.dumps(fallback, indent=2) + "\n")
        except Exception:
            pass
        return fallback

    rc, out, _err = run_cmd(
        [
            "ssh",
            "-i",
            str(key_path),
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=1",
            "-o",
            "StrictHostKeyChecking=accept-new",
            f"{login}@{host}",
            "/etc/dev-node-telemetry",
        ],
        timeout=1.45,
    )
    if rc != 0 or not out.strip():
        try:
            atomic_write_text(ROUTER_CACHE_PATH, json.dumps(fallback, indent=2) + "\n")
        except Exception:
            pass
        return fallback

    try:
        raw = json.loads(out)
    except ValueError:
        try:
            atomic_write_text(ROUTER_CACHE_PATH, json.dumps(fallback, indent=2) + "\n")
        except Exception:
            pass
        return fallback

    board = raw.get("board") or {}
    rel = board.get("release") or {}
    sys_info = raw.get("system") or {}
    mem = sys_info.get("memory") or {}
    wan = raw.get("wan") or {}
    uplinks = raw.get("uplinks") or []

    model = str(board.get("model") or "GL.iNet GL-AXT1800")
    os_ver = str(rel.get("description") or f"OpenWrt {rel.get('version', '')}").strip()
    kernel = str(board.get("kernel") or "")
    uptime_s = int(sys_info.get("uptime") or 0)
    uptime_h = _format_uptime(uptime_s)

    load_raw = sys_info.get("load") or [0, 0, 0]
    load_avg = [round(float(x) / 65536.0, 2) for x in load_raw[:3]]

    mem_total = int(mem.get("total") or 0)
    mem_avail = int(mem.get("available") or mem.get("free") or 0)
    mem_total_mb = int(round(mem_total / (1024 * 1024))) if mem_total else 0
    mem_avail_mb = int(round(mem_avail / (1024 * 1024))) if mem_avail else 0
    mem_free_pct = int(round((mem_avail / mem_total) * 100.0)) if mem_total else 0

    wan_up = bool(wan.get("up"))
    primary_uplink = None
    rx_bytes = 0
    tx_bytes = 0
    if isinstance(uplinks, list) and uplinks:
        u0 = uplinks[0] if isinstance(uplinks[0], dict) else {}
        primary_uplink = str(u0.get("name") or "SmartWAN")
        rx_bytes = int(u0.get("rx") or 0)
        tx_bytes = int(u0.get("tx") or 0)
        active_uplink = f"{primary_uplink} (SmartWAN)"
    elif wan_up:
        active_uplink = f"{wan.get('device') or 'wan'} (Ethernet WAN)"
    else:
        active_uplink = "No Active WAN Uplink"

    rx_gb = round(rx_bytes / (1024 ** 3), 2)
    tx_gb = round(tx_bytes / (1024 ** 3), 2)
    uplink_ok = bool(primary_uplink) or wan_up

    result = {
        "ok": True,
        "reachable": True,
        "mode": "home-lan",
        "model": model,
        "host": host,
        "os_version": os_ver,
        "kernel": kernel,
        "uptime_s": uptime_s,
        "uptime_human": uptime_h,
        "load_avg": load_avg,
        "mem_avail_mb": mem_avail_mb,
        "mem_total_mb": mem_total_mb,
        "mem_free_pct": mem_free_pct,
        "wan_up": wan_up,
        "uplink_ok": uplink_ok,
        "active_uplink": active_uplink,
        "uplinks": uplinks,
        "rx_bytes": rx_bytes,
        "tx_bytes": tx_bytes,
        "rx_gb": rx_gb,
        "tx_gb": tx_gb,
        "status_text": f"Online · {active_uplink}" if uplink_ok else "Online · Uplink Down",
        "summary": (
            f"{model} ({host}) · Up {uptime_h} · Load {load_avg[0]:.2f} · "
            f"{mem_avail_mb}/{mem_total_mb} MiB RAM free · Uplink {active_uplink} "
            f"(↓{rx_gb:.1f} GB / ↑{tx_gb:.1f} GB)"
        ),
        "checked_at": utc_iso(),
        "_cached_epoch": now_ts,
    }
    try:
        atomic_write_text(ROUTER_CACHE_PATH, json.dumps(result, indent=2) + "\n")
    except Exception:
        pass
    return result


def get_eeprom_status(force: bool = False) -> dict[str, Any]:
    """Non-blocking Pi 5 2712 EEPROM bootloader & post-reboot verifier status check."""
    ensure_dirs()
    now_ts = time.time()
    if not force and EEPROM_CACHE_PATH.is_file():
        try:
            cached = json.loads(EEPROM_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and (now_ts - float(cached.get("_cached_epoch", 0))) < 45.0:
                return cached
        except Exception:
            pass

    postboot_link = HOME / ".config" / "systemd" / "user" / "default.target.wants" / "dev-node-postboot-verify.service"
    postboot_report = REPORTS_DIR / "latest-postboot-health.md"
    postboot_report_at = None
    if postboot_report.is_file():
        try:
            postboot_report_at = datetime.fromtimestamp(postboot_report.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        except Exception:
            pass

    if not shutil.which("vcgencmd"):
        res = {
            "supported": False,
            "update_staged": False,
            "current_date": "N/A (Non-Pi Host)",
            "current_timestamp": 0,
            "staged_date": None,
            "target_soc": None,
            "postboot_verifier_enabled": postboot_link.exists(),
            "last_postboot_report": str(postboot_report) if postboot_report.is_file() else None,
            "last_postboot_at": postboot_report_at,
            "summary": "Pi 5 EEPROM status is read from DEV-NODE.",
            "_cached_epoch": now_ts,
        }
        return res

    rc, out, _ = run_cmd(["vcgencmd", "bootloader_version"], timeout=2.0)
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    cur_date = lines[0] if lines else "unknown"
    cur_ver = ""
    cur_ts = 0
    for ln in lines:
        if ln.startswith("version "):
            cur_ver = ln.split()[1]
        elif ln.startswith("timestamp "):
            try:
                cur_ts = int(ln.split()[1])
            except ValueError:
                pass

    upd_file = Path("/boot/firmware/pieeprom.upd")
    sig_file = Path("/boot/firmware/pieeprom.sig")
    staged = upd_file.is_file() and sig_file.is_file()
    staged_ts = 0
    target_soc = "2712"
    if sig_file.is_file():
        try:
            for ln in sig_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                if ln.startswith("ts:"):
                    staged_ts = int(ln.split(":", 1)[1].strip())
                elif ln.startswith("target-soc:"):
                    target_soc = ln.split(":", 1)[1].strip()
        except Exception:
            pass

    # If the 2026-12-02 update is staged in /boot/firmware/pieeprom.upd, surface human date cleanly
    staged_label = None
    if staged:
        # Check rpi-eeprom-update version date safely from /usr/lib/firmware/raspberrypi/bootloader-2712/default
        fw_dir = Path("/usr/lib/firmware/raspberrypi/bootloader-2712/default")
        latest_bins = sorted(fw_dir.glob("pieeprom-*.bin")) if fw_dir.is_dir() else []
        if latest_bins:
            m_dt = re.search(r"pieeprom-(\d{4}-\d{2}-\d{2})\.bin", latest_bins[-1].name)
            staged_label = m_dt.group(1) if m_dt else "2026-12-02"
        else:
            staged_label = "2026-12-02"

    up_to_date = (not staged) and (cur_ts >= 1796195647)
    if staged:
        summary = f"Pi 5 ({target_soc}) EEPROM update staged ({staged_label}) — current is {cur_date.split()[0]}. Reboot when ready to apply."
    elif up_to_date:
        summary = f"Pi 5 ({target_soc}) EEPROM is up to date ({cur_date.split()[0]})."
    else:
        summary = f"Pi 5 ({target_soc}) EEPROM bootloader: {cur_date}."

    res = {
        "supported": True,
        "update_staged": staged,
        "up_to_date": up_to_date,
        "current_date": cur_date,
        "current_version": cur_ver,
        "current_timestamp": cur_ts,
        "staged_date": staged_label,
        "staged_sig_ts": staged_ts,
        "target_soc": target_soc,
        "postboot_verifier_enabled": postboot_link.exists(),
        "last_postboot_report": str(postboot_report) if postboot_report.is_file() else None,
        "last_postboot_at": postboot_report_at,
        "summary": summary,
        "checked_at": utc_iso(),
        "_cached_epoch": now_ts,
    }
    try:
        atomic_write_text(EEPROM_CACHE_PATH, json.dumps(res, indent=2) + "\n")
    except Exception:
        pass
    return res


def read_guardian_events(limit: int = 20) -> list[dict[str, Any]]:
    """Read newest structured events from guardian-events.jsonl (newest first)."""
    if not GUARDIAN_EVENTS_PATH.is_file():
        return []
    out: list[dict[str, Any]] = []
    try:
        lines = GUARDIAN_EVENTS_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
        for ln in reversed(lines[-max(1, min(200, limit * 2)) :]):
            ln = ln.strip()
            if not ln:
                continue
            try:
                ev = json.loads(ln)
                if isinstance(ev, dict):
                    out.append(ev)
                    if len(out) >= limit:
                        break
            except ValueError:
                continue
    except Exception:
        pass
    return out


def append_guardian_event(event: dict[str, Any]) -> None:
    """Append a structured watchdog event to guardian-events.jsonl (keeps file bounded to 1,000 events)."""
    ensure_dirs()
    GUARDIAN_EVENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(event, ensure_ascii=False)
    with GUARDIAN_EVENTS_PATH.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    try:
        lines = GUARDIAN_EVENTS_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
        if len(lines) > 1000:
            atomic_write_text(GUARDIAN_EVENTS_PATH, "\n".join(lines[-800:]) + "\n")
    except Exception:
        pass


def _send_desktop_notification(title: str, body: str, urgency: str = "normal") -> bool:
    """Best-effort Wayland desktop notification via notify-send or D-Bus org.freedesktop.Notifications."""
    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path=/run/user/{os.getuid()}/bus")
    ns = shutil.which("notify-send")
    if ns:
        rc = subprocess.run(
            [ns, "-u", urgency, "-a", "DEV-OPS", title, body],
            capture_output=True,
            timeout=3,
            env=env,
            check=False,
        )
        return rc.returncode == 0
    gdbus = shutil.which("gdbus")
    if gdbus:
        urg_byte = 2 if urgency == "critical" else (1 if urgency == "normal" else 0)
        rc = subprocess.run(
            [
                gdbus,
                "call",
                "--session",
                "--dest",
                "org.freedesktop.Notifications",
                "--object-path",
                "/org/freedesktop/Notifications",
                "--method",
                "org.freedesktop.Notifications.Notify",
                "DEV-OPS",
                "0",
                "network-wireless",
                title,
                body,
                "[]",
                f"{{'urgency': <byte {urg_byte}>}}",
                "8000",
            ],
            capture_output=True,
            timeout=3,
            env=env,
            check=False,
        )
        return rc.returncode == 0
    return False


def run_watchdog_tick(sync_to_dad: bool = True) -> dict[str, Any]:
    """24/7 Home Guardian & 915 MHz LoRa Peer Watchdog tick.

    STRICT ZERO-SDR-INTERRUPTION RULE: Never touches RTL-SDR Blog V4 or sdr-arbiter.lock
    so live FM radio, 1090 MHz ADS-B radar, or rtl_tcp :1234 streaming never hiccups.
    """
    ensure_dirs()
    ts = utc_iso()
    cfg = load_bridge_env()
    baseline = load_guardian_baseline()
    home_ssids = [s.strip() for s in cfg.get("DEV_NODE_HOME_SSIDS", ",".join(devops_config.home_ssids())).split(",") if s.strip()]

    # (a) Passive home Wi-Fi BSSID integrity (uplink-safe, zero SDR access)
    radios = detect_radios_and_safety()
    wifi = scan_wifi_passive(radios, home_ssids, baseline=baseline, mode="house-guardian")
    guardian = ((wifi.get("home_ssid_check") or {}).get("guardian")) or {}
    g_status = str(guardian.get("status") or "verified-trusted")
    rogue_list = guardian.get("rogue_bssids") or []
    downgraded = guardian.get("downgraded_bssids") or []
    enc = wifi.get("encryption_breakdown") or {}

    alerts: list[dict[str, Any]] = []
    if rogue_list:
        msg = f"ALERT: Unrecognized router BSSID(s) advertising home Wi-Fi: {', '.join(str(x) for x in rogue_list[:4])}"
        alerts.append({"severity": "alert", "category": "rogue_ap", "summary": msg})
        _send_desktop_notification("DEV-NODE Guardian ALERT: Rogue Home Wi-Fi!", msg, urgency="critical")
    if downgraded:
        msg = f"HEADS UP: Encryption downgrade detected on home Wi-Fi BSSID(s): {', '.join(str(x) for x in downgraded[:4])}"
        alerts.append({"severity": "warn", "category": "wifi_downgrade", "summary": msg})
        _send_desktop_notification("DEV-NODE Guardian Warning", msg, urgency="normal")

    # (b) 915 MHz LoRa Meshtastic peer check (STRICT file-read of meshtastic-live.json — zero serial lock!)
    known_peers: dict[str, Any] = {}
    if KNOWN_LORA_PEERS_PATH.is_file():
        try:
            known_peers = json.loads(KNOWN_LORA_PEERS_PATH.read_text(encoding="utf-8"))
        except Exception:
            known_peers = {}

    lora_remote_count = 0
    new_lora_peers: list[dict[str, Any]] = []
    if MESHTASTIC_LIVE_PATH.is_file():
        try:
            m = json.loads(MESHTASTIC_LIVE_PATH.read_text(encoding="utf-8"))
            for n in m.get("nodes") or []:
                if n.get("is_local"):
                    continue
                nid = str(n.get("node_id") or "").strip()
                if not nid:
                    continue
                lora_remote_count += 1
                peer_rec = {
                    "node_id": nid,
                    "long_name": n.get("long_name") or nid,
                    "short_name": n.get("short_name") or "",
                    "snr": n.get("snr"),
                    "rssi": n.get("rssi"),
                    "hops_away": n.get("hops_away"),
                    "last_heard_utc": n.get("last_heard_utc") or ts,
                }
                if nid not in known_peers:
                    new_lora_peers.append(peer_rec)
                known_peers[nid] = peer_rec
            atomic_write_text(KNOWN_LORA_PEERS_PATH, json.dumps(known_peers, indent=2) + "\n")
        except Exception:
            pass

    for peer in new_lora_peers:
        pmsg = (
            f"New 915 MHz LoRa neighbor heard on LoRa node: {peer['long_name']} ({peer['node_id']}) "
            f"SNR {peer.get('snr')} dB · RSSI {peer.get('rssi')} dBm · hops {peer.get('hops_away')}"
        )
        alerts.append({"severity": "info", "category": "lora_new_peer", "summary": pmsg, "peer": peer})
        append_guardian_event(
            {
                "timestamp": ts,
                "kind": "lora_new_peer",
                "severity": "safe",
                "title": f"New LoRa Neighbor: {peer['long_name']} ({peer['node_id']})",
                "summary": pmsg,
                "peer": peer,
            }
        )
        _send_desktop_notification("DEV-NODE LoRa Neighbor Discovered!", pmsg, urgency="normal")

    # (c) Fast non-blocking ESP32-C5 Wi-Fi 6 + Zigbee/Thread anomalies check (-hupcl, <=1.4s each)
    c5_wifi6 = _probe_serial_json_fast(
        devops_config.device_by_id("esp32_c5_wifi6_kit"), cmd=None, timeout_s=1.3
    ) or {}
    c5_zigbee = _probe_serial_json_fast(
        devops_config.device_by_id("esp32_c5_zero"), cmd=None, timeout_s=1.3
    ) or {}
    zigbee_frames = int(((c5_zigbee.get("ieee802154") or {}).get("total_frames")) or 0)
    c5_5g_aps = int(((c5_wifi6.get("wifi") or {}).get("band_5g")) or 0)

    # (d) Paired GL-AXT1800 router uplink health
    router = get_openwrt_router_health(force=True)
    if router.get("reachable") and not router.get("uplink_ok"):
        alerts.append({"severity": "warn", "category": "router_uplink", "summary": "GL-AXT1800 router reports no active WAN/SmartWAN uplink."})

    # (e) Pi 5 thermal & EXT5V_V voltage health
    health = read_pi_health()
    ext5v = read_ext5v_voltage()
    temp_c = health.get("cpu_temp_c")
    throttled_hex = str(health.get("throttled_hex") or "0x0")
    if throttled_hex not in ("0x0", "0x00000", "n/a", ""):
        alerts.append({"severity": "warn", "category": "pi_power", "summary": f"Pi 5 throttle flag active ({throttled_hex}, EXT5V={ext5v}V)."})
    elif ext5v is not None and ext5v < 4.85:
        alerts.append({"severity": "warn", "category": "pi_voltage", "summary": f"Pi 5 EXT5V rail low ({ext5v:.2f}V — use powered USB hub)."})
    if isinstance(temp_c, (int, float)) and temp_c >= 78.0:
        alerts.append({"severity": "warn", "category": "pi_thermal", "summary": f"Pi 5 CPU warm ({temp_c:.1f}°C)."})

    overall_sev = "alert" if any(a["severity"] == "alert" for a in alerts) else ("warn" if any(a["severity"] == "warn" for a in alerts) else "safe")
    router_short = router["active_uplink"] if router.get("reachable") else "Away/Mobile"
    summary_line = (
        f"Home Wi-Fi {g_status} ({wifi['total_aps']} APs, {enc.get('WEP', 0)} WEP) · "
        f"LoRa {lora_remote_count} peer(s) · Router {router_short} · "
        f"Pi 5 {temp_c if temp_c is not None else '?'}°C / {throttled_hex}"
        + (f" / {ext5v:.2f}V" if ext5v is not None else "")
    )
    event = {
        "timestamp": ts,
        "kind": "watchdog_tick",
        "severity": overall_sev,
        "title": "Home Guardian & LoRa Watchdog Check",
        "summary": summary_line,
        "home_wifi": {
            "status": g_status,
            "total_aps": wifi["total_aps"],
            "open_aps": enc.get("Open", 0),
            "wep_aps": enc.get("WEP", 0),
            "rogue_count": len(rogue_list),
            "downgrade_count": len(downgraded),
        },
        "lora": {
            "remote_peers_count": lora_remote_count,
            "new_peers_discovered": len(new_lora_peers),
        },
        "esp32_c5": {
            "wifi6_5g_aps": c5_5g_aps,
            "zigbee_frames": zigbee_frames,
        },
        "router": {
            "reachable": bool(router.get("reachable")),
            "active_uplink": router.get("active_uplink"),
            "uptime_human": router.get("uptime_human"),
            "mem_avail_mb": router.get("mem_avail_mb"),
        },
        "pi_health": {
            "cpu_temp_c": temp_c,
            "throttled_hex": throttled_hex,
            "ext5v_v": ext5v,
        },
        "alerts": alerts,
    }
    append_guardian_event(event)

    synced = False
    if sync_to_dad:
        target = pick_dad_ssh_target(cfg)
        if target:
            alias, _pk, _ip = target
            ssh_conf = cfg.get("DEV_BRAIN_SSH_CONFIG", str(HOME / ".ssh" / "devnode_dad.conf"))
            remote_dir = cfg.get("DEV_BRAIN_FIELD_DATA_DIR", "DEV-NODE-Field-Data").strip("/")
            ssh_cmd = f"ssh -F {ssh_conf} -o BatchMode=yes -o ConnectTimeout=2"
            rc_rs, _, _ = run_cmd(
                ["rsync", "-az", "--delay-updates", "-e", ssh_cmd, str(GUARDIAN_EVENTS_PATH), f"{alias}:{remote_dir}/guardian-events.jsonl"],
                timeout=12,
            )
            synced = rc_rs == 0

    return {"ok": True, "synced_to_dad": synced, "event": event}


def interactive_menu() -> None:
    while True:
        os.system("clear")
        print("=" * 62)
        print("  DEV-NODE FIELD OPS — Passive RF / GPS / RTX 5080 Co-Pilot")
        print("=" * 62)
        print("  1) Start Car Wardrive + Voice Co-Pilot (60s rolling)")
        print("  2) Run Quick House RF Audit (single baseline sweep)")
        print("  3) Sync Outbox & Ask DEV-BRAIN RTX 5080 for AI Briefing")
        print("  4) Check Tunnel, Radios, Pi Health & GPS Status")
        print("  5) Launch Lumo Code on RTX 5080 (http://127.0.0.1:11434)")
        print("  0) Exit")
        print("=" * 62)
        choice = input("Select option [0-5]: ").strip()

        if choice == "1":
            print("\nStarting continuous car wardrive (Ctrl+C to stop)...")
            try:
                while True:
                    res = capture_once(label="car-wardrive", mode="car-mobile", voice=True)
                    print(json.dumps(res, indent=2))
                    sync_outbox(with_briefing=True, voice=True)
                    time.sleep(60)
            except KeyboardInterrupt:
                print("\nStopped car wardrive.")
                input("Press Enter to return to menu...")
        elif choice == "2":
            print("\nRunning passive house RF audit...")
            res = capture_once(label="house-audit", mode="house-guardian", voice=False)
            print(json.dumps(res, indent=2))
            input("\nPress Enter to return to menu...")
        elif choice == "3":
            print("\nSyncing outbox to DEV-BRAIN and requesting RTX 5080 briefing...")
            res = sync_outbox(with_briefing=True, voice=True)
            print(json.dumps(res, indent=2))
            if res.get("synced_count", 0) == 0:
                digests = sorted(DIGESTS_DIR.glob("*.json"))
                if digests:
                    latest_id = digests[-1].stem
                    print(f"\nGenerating RTX 5080 briefing for latest session {latest_id}...")
                    br = generate_ai_briefing(latest_id, voice=True)
                    print(json.dumps(br, indent=2))
            input("\nPress Enter to return to menu...")
        elif choice == "4":
            print("\nInspecting live status...")
            print(json.dumps(get_status_snapshot(), indent=2))
            input("\nPress Enter to return to menu...")
        elif choice == "5":
            cfg = load_bridge_env()
            model = cfg.get("DEV_BRAIN_DEFAULT_MODEL", "gpt-oss:20b")
            print(f"\nLaunching Lumo Code with RTX 5080 Ollama ({model})...")
            subprocess.run(
                [str(HOME / ".local" / "bin" / "launch-lumo-code"), "--provider", "ollama", "--model", model],
                check=False,
            )
            input("\nPress Enter to return to menu...")
        elif choice == "0":
            break


def _probe_serial_json_fast(by_id_path: str, cmd: str | None = None, timeout_s: float = 1.4) -> dict[str, Any] | None:
    """Fast non-blocking serial JSON probe (<=1.5s) with -hupcl so boards never reset."""
    p = Path(by_id_path)
    if not p.exists():
        return None
    try:
        tty_path = str(p.resolve())
    except OSError:
        return None
    try:
        subprocess.run(
            ["stty", "-F", tty_path, "115200", "raw", "-echo", "-hupcl"],
            capture_output=True,
            timeout=1.0,
            check=False,
        )
    except Exception:
        pass

    fd = None
    try:
        fd = os.open(tty_path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        # Drain stale bytes quickly
        try:
            while os.read(fd, 4096):
                pass
        except BlockingIOError:
            pass
        if cmd:
            os.write(fd, (cmd.strip() + "\n").encode("utf-8"))
        import select as _sel

        buf = b""
        deadline = time.monotonic() + max(0.4, min(2.5, timeout_s))
        while time.monotonic() < deadline:
            r, _, _ = _sel.select([fd], [], [], 0.12)
            if not r:
                continue
            try:
                chunk = os.read(fd, 4096)
            except BlockingIOError:
                continue
            if not chunk:
                continue
            buf += chunk
            for ln in buf.splitlines():
                s = ln.decode("utf-8", errors="ignore").strip()
                if s.startswith("{") and s.endswith("}"):
                    try:
                        return json.loads(s)
                    except ValueError:
                        continue
    except Exception:
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    return None


def cycle_tdongle_hud() -> dict[str, Any]:
    """Cycle the LILYGO T-Dongle-S3 ST7735 color LCD screen page over USB-CDC without resetting."""
    by_id = devops_config.device_by_id("lilygo_tdongle_s3")
    if not Path(by_id).exists():
        return {"ok": False, "summary": "Pocket Screen Dongle (T-Dongle-S3) is unplugged."}
    resp = _probe_serial_json_fast(by_id, cmd="HUD NEXT", timeout_s=1.4)
    page_names = {
        0: "Page 1: Live Wi-Fi & Bluetooth Summary",
        1: "Page 2: 2.4 GHz Channel Signal Chart",
        2: "Page 3: Strongest Nearby Wi-Fi Networks",
        3: "Page 4: Bluetooth & microSD Log Status",
    }
    if resp and "hud_page" in resp:
        pg = int(resp["hud_page"])
        return {"ok": True, "hud_page": pg, "summary": f"Switched T-Dongle-S3 screen to {page_names.get(pg, f'Page {pg+1}')}."}
    return {"ok": True, "hud_page": None, "summary": "Sent page-switch command to T-Dongle-S3 color screen."}


def test_voice_copilot() -> dict[str, Any]:
    """Speak a friendly test cue via spd-say or espeak-ng."""
    msg = "DEV-OPS voice co-pilot is online and ready for mobile scanning."
    spd = shutil.which("spd-say")
    espeak = shutil.which("espeak-ng") or shutil.which("espeak")
    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    if spd:
        rc = subprocess.run([spd, "-w", msg], capture_output=True, text=True, timeout=8, env=env, check=False)
        return {"ok": rc.returncode == 0, "engine": "spd-say", "summary": "Spoke test cue through system audio (spd-say)."}
    if espeak:
        rc = subprocess.run([espeak, msg], capture_output=True, text=True, timeout=8, env=env, check=False)
        return {"ok": rc.returncode == 0, "engine": "espeak-ng", "summary": "Spoke test cue through system audio (espeak-ng)."}
    return {"ok": False, "engine": "none", "summary": "No text-to-speech engine installed."}


def detect_usb_gps_plugged() -> dict[str, Any]:
    """Instant sysfs check for an attached USB GPS receiver (u-blox / Prolific / SiRF / gpsd device)."""
    usb_root = Path("/sys/bus/usb/devices")
    for entry in usb_root.glob("*"):
        vid_f = entry / "idVendor"
        pid_f = entry / "idProduct"
        if not (vid_f.is_file() and pid_f.is_file()):
            continue
        try:
            vid = vid_f.read_text().strip().lower()
            pid = pid_f.read_text().strip().lower()
            prod = (entry / "product").read_text().strip() if (entry / "product").is_file() else ""
            if vid == "1546" or "gps" in prod.lower() or "gnss" in prod.lower() or (vid == "067b" and pid == "2303"):
                return {"connected": True, "vid_pid": f"{vid}:{pid}", "product": prod or "USB GPS Receiver"}
        except Exception:
            continue
    return {"connected": False, "vid_pid": None, "product": None}


def get_fast_dashboard_status() -> dict[str, Any]:
    """Sub-200ms non-blocking status snapshot for the GUI timer (NEVER opens serial ports or blocks)."""
    ensure_dirs()
    cfg = load_bridge_env()
    presence = detect_live_device_presence()
    gps_usb = detect_usb_gps_plugged()
    health = read_pi_health()

    # Fast local Ollama tunnel check (0.8s max)
    models: list[str] = []
    tunnel_online = False
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=0.8) as resp:
            if resp.status == 200:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                models = [m.get("name", "") for m in payload.get("models", []) if m.get("name")]
                tunnel_online = True
    except Exception:
        pass

    tunnel_state: dict[str, Any] = {}
    tfile = STATE_DIR / "tunnel-status.json"
    if tfile.is_file():
        try:
            tunnel_state = json.loads(tfile.read_text(encoding="utf-8"))
        except Exception:
            pass

    # Car autopilot unit state (fast check of symlink, zero subprocess if possible)
    car_link = HOME / ".config" / "systemd" / "user" / "default.target.wants" / "dev-node-car-autopilot.service"
    car_enabled = car_link.exists()

    # Latest digest summary (home Wi-Fi status)
    home_wifi_status = "Safe & Verified"
    home_wifi_detail = f"{devops_config.primary_home_ssid()} verified on trusted router"
    latest_digests = sorted(DIGESTS_DIR.glob("*.json"))
    if latest_digests:
        try:
            d = json.loads(latest_digests[-1].read_text(encoding="utf-8"))
            g = d.get("guardian") or {}
            st = str(g.get("status") or "verified-trusted")
            if "rogue" in st or "alert" in st:
                home_wifi_status = "Check This"
                home_wifi_detail = f"Unrecognized router advertising {devops_config.primary_home_ssid()}"
            else:
                aps = int((d.get("wifi") or {}).get("total_aps") or 0)
                home_wifi_status = "Safe & Verified"
                home_wifi_detail = f"{devops_config.primary_home_ssid()} verified · {aps} nearby networks seen"
        except Exception:
            pass

    # Cached Meshtastic state (file read only)
    lora_state: dict[str, Any] = {}
    live_mesh = STATE_DIR / "meshtastic-live.json"
    if live_mesh.is_file():
        try:
            lora_state = json.loads(live_mesh.read_text(encoding="utf-8"))
        except Exception:
            pass

    # Count connected USB gear out of 8 standard plugged-in devices (+ optional GPS)
    connected_gear = sum(
        1
        for k in (
            "rtlsdr_v4",
            "heltec_lora_v4",
            "ar9271",
            "tplink_bt53",
            "esp32_c5_wifi6_kit",
            "esp32_c5_zero",
            "lilygo_tdongle_s3",
            "esp32_cyd",
        )
        if bool((presence.get(k) or {}).get("present"))
    )
    if gps_usb["connected"]:
        connected_gear += 1

    return {
        "checked_at": utc_iso(),
        "presence": presence,
        "usb_gps": gps_usb,
        "connected_gear_count": connected_gear,
        "home_wifi_status": home_wifi_status,
        "home_wifi_detail": home_wifi_detail,
        "health": health,
        "tunnel_online": tunnel_online,
        "tunnel_path": tunnel_state.get("path", "lan"),
        "tunnel_host": tunnel_state.get("host") or devops_config.dad_lan_ip(),
        "ollama_models": models,
        "car_boot_enabled": car_enabled,
        "outbox_queued": len(list(OUTBOX_DIR.glob("*.receipt.json"))),
        "digests_count": len(latest_digests),
        "briefings_count": len(list(REPORTS_DIR.glob("*-briefing.md"))),
        "lora_cached": lora_state,
        "router": get_openwrt_router_health(force=False),
        "eeprom": get_eeprom_status(force=False),
        "guardian_events": read_guardian_events(limit=12),
    }


def test_device(device_id: str) -> dict[str, Any]:
    """Fast (<1.5s) non-blocking plain-English health check for any plugged-in or unplugged device."""
    presence = detect_live_device_presence()

    if device_id == "openwrt_router":
        rt = get_openwrt_router_health(force=True)
        if not rt.get("reachable"):
            return {
                "ok": True,
                "connected": False,
                "badge": "HEADS UP",
                "title": "Home Router (GL.iNet GL-AXT1800)",
                "summary": rt.get("summary", "Away / Mobile Mode — paired OpenWrt home router is off this network."),
                "router": rt,
            }
        return {
            "ok": True,
            "connected": True,
            "badge": "SAFE" if rt.get("uplink_ok") else "HEADS UP",
            "title": f"Home Router ({rt.get('model', 'GL.iNet GL-AXT1800')})",
            "summary": rt.get("summary", "Router healthy."),
            "router": rt,
        }

    if device_id == "home_wifi":
        rc, out, _ = run_cmd(["iw", "dev", "wlan0", "link"], timeout=2)
        baseline = load_guardian_baseline()
        ssid = baseline.get("primary_home_ssid") or devops_config.primary_home_ssid()
        trusted_cnt = sum(len((v or {}).get("trusted_bssids") or []) for v in (baseline.get("networks") or {}).values() if isinstance(v, dict))
        eth_up = Path("/sys/class/net/eth0/operstate").read_text().strip() if Path("/sys/class/net/eth0/operstate").is_file() else "unknown"
        return {
            "ok": True,
            "connected": True,
            "badge": "SAFE",
            "title": f"Home Wi-Fi ({ssid})",
            "summary": f"Protected baseline active ({trusted_cnt} trusted home router BSSIDs pinned). Wired Ethernet is {eth_up.upper()}.",
        }

    def _has(key: str) -> bool:
        val = presence.get(key)
        return bool(val.get("present")) if isinstance(val, dict) else bool(val)

    if device_id == "rtlsdr_v4":
        if not _has("rtlsdr_v4"):
            return {"ok": True, "connected": False, "badge": "UNPLUGGED", "title": "RTL-SDR Blog V4", "summary": "Unplugged — Plug into USB anytime to unlock FM Radio, Airplanes, Weather & Satellites."}
        import sdr_ops as _sdr

        st = _sdr.get_status()
        job = st.get("active_job")
        aud = st.get("audio_output") or {}
        act_txt = f"Currently running: {job['label']}" if job else "Idle & ready for FM Radio, Airplanes, Weather, or Satellites"
        return {
            "ok": True,
            "connected": True,
            "badge": "ACTIVE" if job else "SAFE",
            "title": "RTL-SDR Blog V4 Radio Receiver",
            "summary": f"Connected & healthy (500 kHz – 1.76 GHz tuner). {act_txt}. Audio: {aud.get('sink_name', 'Ready')}.",
        }

    if device_id == "heltec_lora_v4":
        if not _has("heltec_lora_v4"):
            return {"ok": True, "connected": False, "badge": "UNPLUGGED", "title": "Heltec LoRa V4", "summary": "Unplugged — Plug in with 915 MHz antenna attached for off-grid text chat."}
        live_f = STATE_DIR / "meshtastic-live.json"
        if live_f.is_file():
            try:
                m = json.loads(live_f.read_text(encoding="utf-8"))
                ln = m.get("local_node") or {}
                rem = int(m.get("remote_nodes_count") or 0)
                return {
                    "ok": True,
                    "connected": True,
                    "badge": "SAFE",
                    "title": "Off-Grid LoRa Radio (Heltec V4)",
                    "summary": f"Online as '{ln.get('long_name', 'DEV-NODE Lab')}' ({ln.get('node_id', 'local')}) on US 906.875 MHz LongFast. {rem} neighbor radio(s) heard so far.",
                }
            except Exception:
                pass
        return {"ok": True, "connected": True, "badge": "ACTIVE", "title": "Off-Grid LoRa Radio (Heltec V4)", "summary": "Connected on USB — Meshtastic background listener is starting up."}

    if device_id == "ar9271":
        if not _has("ar9271"):
            return {"ok": True, "connected": False, "badge": "UNPLUGGED", "title": "Long-Range Wi-Fi Listener (AR9271)", "summary": "Unplugged — Plug into USB for dedicated passive 2.4 GHz Wi-Fi monitoring."}
        rc, out, _ = run_cmd(["iw", "dev", "wlan1", "info"], timeout=2)
        mode = "monitor" if "type monitor" in out else "managed"
        return {
            "ok": True,
            "connected": True,
            "badge": "SAFE",
            "title": "Dedicated Wi-Fi Listener (AR9271)",
            "summary": f"Connected and ready in passive {mode} mode (your home internet connection stays 100% untouched).",
        }

    if device_id == "tplink_bt53":
        if not _has("tplink_bt53"):
            return {"ok": True, "connected": False, "badge": "UNPLUGGED", "title": "Long-Range Bluetooth 5.3", "summary": "Unplugged — Plug into USB for extended-range Bluetooth discovery."}
        up = Path("/sys/class/bluetooth/hci1").exists()
        return {
            "ok": True,
            "connected": True,
            "badge": "SAFE" if up else "HEADS UP",
            "title": "Long-Range Bluetooth 5.3 Adapter",
            "summary": "Connected and powered on — ready to scan nearby & long-range Bluetooth devices." if up else "Detected on USB; initializing Bluetooth radio.",
        }

    if device_id in ("c5_wifi6_kit", "esp32_c5_wifi6_kit"):
        by_id = devops_config.device_by_id("esp32_c5_wifi6_kit")
        if not Path(by_id).exists():
            return {"ok": True, "connected": False, "badge": "UNPLUGGED", "title": "Dual-Band Wi-Fi 6 Scout", "summary": "Unplugged — Plug in for continuous 2.4 & 5 GHz Wi-Fi 6 + Bluetooth 5 scanning."}
        sample = _probe_serial_json_fast(by_id, cmd=None, timeout_s=1.4)
        if sample and isinstance(sample.get("wifi"), dict):
            w = sample["wifi"]
            b = sample.get("ble") or {}
            return {
                "ok": True,
                "connected": True,
                "badge": "SAFE",
                "title": "Dual-Band Wi-Fi 6 Scout (ESP32-C5 Kit)",
                "summary": f"Streaming live: {w.get('total', 0)} Wi-Fi networks ({w.get('band_5g', 0)} on 5 GHz, {w.get('wifi6_he', 0)} Wi-Fi 6) + {b.get('unique', 0)} Bluetooth devices.",
            }
        return {
            "ok": True,
            "connected": True,
            "badge": "SAFE",
            "title": "Dual-Band Wi-Fi 6 Scout (ESP32-C5 Kit)",
            "summary": "Connected and continuously scanning 2.4 GHz & 5 GHz Wi-Fi 6 networks (emits fresh updates every few seconds).",
        }

    if device_id in ("c5_zero", "esp32_c5_zero"):
        by_id = devops_config.device_by_id("esp32_c5_zero")
        if not Path(by_id).exists():
            return {"ok": True, "connected": False, "badge": "UNPLUGGED", "title": "Smart-Home Zigbee/Thread Sensor", "summary": "Unplugged — Plug in for dedicated 24/7 Zigbee & Thread smart-home listening."}
        sample = _probe_serial_json_fast(by_id, cmd=None, timeout_s=1.5)
        if sample and isinstance(sample.get("ieee802154"), dict):
            z = sample["ieee802154"]
            return {
                "ok": True,
                "connected": True,
                "badge": "SAFE",
                "title": "Smart-Home Zigbee/Thread Sensor (ESP32-C5 Zero)",
                "summary": f"Listening full-time across all 16 smart-home channels (Ch 11–26). Heard {z.get('total_frames', 0)} Zigbee/Thread packet(s) so far.",
            }
        return {
            "ok": True,
            "connected": True,
            "badge": "SAFE",
            "title": "Smart-Home Zigbee/Thread Sensor (ESP32-C5 Zero)",
            "summary": "Connected and scanning all 16 Zigbee/Thread smart-home channels continuously.",
        }

    if device_id in ("tdongle_s3", "lilygo_tdongle_s3"):
        by_id = devops_config.device_by_id("lilygo_tdongle_s3")
        if not Path(by_id).exists():
            return {"ok": True, "connected": False, "badge": "UNPLUGGED", "title": "Pocket Color Screen Dongle (T-Dongle-S3)", "summary": "Unplugged — Plug into DEV-NODE or your OnePlus phone over USB-C OTG."}
        sample = _probe_serial_json_fast(by_id, cmd="STATUS", timeout_s=1.3)
        if sample:
            return {
                "ok": True,
                "connected": True,
                "badge": "SAFE",
                "title": "Pocket Color Screen Dongle (T-Dongle-S3)",
                "summary": f"Live & responding! Screen shows {sample.get('wifi_aps', 0)} Wi-Fi networks and {sample.get('ble_devices', 0)} Bluetooth devices (Page {int(sample.get('hud_page', 0)) + 1} of 4).",
            }
        return {"ok": True, "connected": True, "badge": "SAFE", "title": "Pocket Color Screen Dongle (T-Dongle-S3)", "summary": "Connected on USB — Pocket LCD HUD is running."}

    if device_id == "esp32_cyd":
        by_id = "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0"
        if not Path(by_id).exists():
            return {"ok": True, "connected": False, "badge": "UNPLUGGED", "title": "Touchscreen Recon Display (ESP32 CYD)", "summary": "Unplugged — Plug into USB to pair the 2.8-inch touchscreen scanner."}
        return {
            "ok": True,
            "connected": True,
            "badge": "SAFE",
            "title": "Touchscreen Recon Display (ESP32 CYD 2.8\")",
            "summary": "Connected on USB and ready for passive Wi-Fi, Bluetooth, tracker, and Drone RemoteID scans.",
        }

    if device_id == "usb_gps":
        g = detect_usb_gps_plugged()
        if not g["connected"]:
            return {
                "ok": True,
                "connected": False,
                "badge": "UNPLUGGED",
                "title": "USB GPS Receiver",
                "summary": "Unplugged — Plug your GT-U7 USB GPS into any USB port anytime to auto-tag maps while driving.",
            }
        fix = read_gps_fix(samples=2, timeout=1.2)
        if fix.get("has_fix"):
            return {
                "ok": True,
                "connected": True,
                "badge": "SAFE",
                "title": "USB GPS Receiver",
                "summary": f"Satellite lock active at {fix['lat']:.5f}, {fix['lon']:.5f}.",
            }
        return {
            "ok": True,
            "connected": True,
            "badge": "HEADS UP",
            "title": "USB GPS Receiver",
            "summary": "GPS plugged in — waiting for clear view of the sky to acquire satellite lock.",
        }

    return {"ok": False, "connected": False, "badge": "HEADS UP", "title": device_id, "summary": "Unknown device slot."}


def ask_rtx_5080_chat(question: str, context_text: str = "", model: str | None = None) -> dict[str, Any]:
    """Query DEV-BRAIN RTX 5080 via local tunnel with plain-English formatting instructions."""
    cfg = load_bridge_env()
    chosen_model = model or cfg.get("DEV_BRAIN_DEFAULT_MODEL") or "qwen3.5:9b"
    avail = ollama_available_models(cfg)
    if not avail:
        return {
            "ok": False,
            "error": "DEV-BRAIN RTX 5080 AI is currently offline. Check that DEV-BRAIN is awake on LAN or Tailscale.",
        }
    if chosen_model not in avail:
        chosen_model = "qwen3.5:9b" if "qwen3.5:9b" in avail else avail[0]

    sys_prompt = (
        "You are the friendly DEV-OPS Coach running on the user's DEV-BRAIN RTX 5080 GPU. "
        "Explain wireless signals, home Wi-Fi safety, radio gear, and practical fixes in clear, everyday English "
        "for a learner. Use short bullet points and plain headings. Do NOT output raw markdown symbols like '###', '**', or backticks, "
        "and avoid cryptic Linux jargon unless you explain what it means in plain words."
    )
    user_msg = question.strip()
    if context_text.strip():
        user_msg = f"Recent home/field scan summary:\n{context_text.strip()[:3000]}\n\nUser question: {user_msg}"

    payload = json.dumps(
        {
            "model": chosen_model,
            "stream": False,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_msg},
            ],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        content = ((body.get("message") or {}).get("content") or "").strip()
        return {"ok": True, "model": chosen_model, "answer": content}
    except Exception as exc:
        return {"ok": False, "error": f"Could not reach DEV-BRAIN RTX 5080 ({exc})."}


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="devnode-field",
        description="DEV-NODE Uplink-Safe Passive RF/BLE/SDR/GPS Field Operations",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cap = sub.add_parser("capture", help="Run passive RF/BLE/SDR/GPS capture")
    grp = p_cap.add_mutually_exclusive_group()
    grp.add_argument("--once", action="store_true", help="Run a single capture window (default)")
    grp.add_argument("--continuous", action="store_true", help="Run rolling continuous captures")
    p_cap.add_argument("--interval", type=int, default=60, help="Seconds between rolling captures")
    p_cap.add_argument("--label", default="field-sweep", help="Session label")
    p_cap.add_argument("--mode", choices=["auto", "car-mobile", "house-guardian"], default="auto")
    p_cap.add_argument("--ble-secs", type=int, default=5)
    p_cap.add_argument("--sdr-secs", type=int, default=6)
    p_cap.add_argument("--voice", action="store_true", help="Speak 1-sentence summary via spd-say")

    p_sync = sub.add_parser("sync", help="Sync outbox receipts and telemetry to DEV-BRAIN")
    p_sync.add_argument("--briefing", action="store_true", help="Also generate RTX 5080 AI briefing")
    p_sync.add_argument("--voice", action="store_true", help="Speak briefing summary via spd-say")

    p_br = sub.add_parser("brief", help="Generate RTX 5080 AI Field Briefing for a session")
    p_br.add_argument("session_id", nargs="?", help="Session ID (defaults to latest)")
    p_br.add_argument("--model", default=None)
    p_br.add_argument("--voice", action="store_true")

    p_st = sub.add_parser("status", help="Show live radios, GPS, Pi health, and DEV-BRAIN bridge status")
    p_st.add_argument("--json", action="store_true", dest="as_json")

    p_wd = sub.add_parser("watchdog-tick", help="Run 24/7 Home Guardian & 915 MHz LoRa Peer Watchdog check (zero SDR interruption)")
    p_wd.add_argument("--no-sync", action="store_true", help="Skip syncing guardian-events.jsonl to DEV-BRAIN")

    sub.add_parser("menu", help="Interactive Field Ops terminal menu")

    args = parser.parse_args()
    if args.cmd == "capture":
        if args.continuous:
            try:
                while True:
                    res = capture_once(
                        label=args.label,
                        mode=args.mode,
                        ble_secs=args.ble_secs,
                        sdr_secs=args.sdr_secs,
                        voice=args.voice,
                    )
                    print(json.dumps(res, indent=2), flush=True)
                    sync_outbox(with_briefing=True, voice=args.voice)
                    time.sleep(max(10, args.interval))
            except KeyboardInterrupt:
                return 0
        else:
            res = capture_once(
                label=args.label,
                mode=args.mode,
                ble_secs=args.ble_secs,
                sdr_secs=args.sdr_secs,
                voice=args.voice,
            )
            print(json.dumps(res, indent=2))
            return 0

    if args.cmd == "sync":
        res = sync_outbox(with_briefing=args.briefing, voice=args.voice)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "brief":
        sid = args.session_id
        if not sid:
            digests = sorted(DIGESTS_DIR.glob("*.json"))
            if not digests:
                print(json.dumps({"ok": False, "error": "No captures found."}))
                return 1
            sid = digests[-1].stem
        res = generate_ai_briefing(sid, model=args.model, voice=args.voice)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "status":
        snap = get_status_snapshot()
        print(json.dumps(snap, indent=2))
        return 0

    if args.cmd == "watchdog-tick":
        res = run_watchdog_tick(sync_to_dad=not args.no_sync)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "menu":
        interactive_menu()
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
