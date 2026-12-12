#!/usr/bin/env python3
"""DEV-NODE LoRa Meshtastic (Heltec WiFi LoRa 32 V4) & ESP32 Fleet Controller (devnode-lora-setup).

Features:
- Dynamic /dev/serial/by-id/* hardware auto-detection (immune to /dev/ttyACM* renumbering).
- Non-destructive SHA-256 full-flash backup before flashing any MCU.
- Official cached Meshtastic v2.8.3.65961e2 (standard ESP32-S3R2 Heltec V4 + LittleFS) flasher with
  GC1109 27/28 dBm PA antenna confirmation.
- Full Two-Way 915 MHz LoRa Mesh Engine (via rf-venv meshtastic Python SDK + exclusive serial lock):
  - Scan & listen on US 915 MHz LongFast for active nearby LoRa nodes, repeaters, telemetry, and beacons.
  - Send 2-way LoRa text messages to ^all (Primary Channel) or any active !nodeId with wantAck=True,
    verifying RF air-time transmission (airUtilTx), routing ACK / implicit mesh relay ACK, and live replies.
  - Persistent node & message cache in ~/.local/state/dev-node/{lora-nodes.json,lora-messages.jsonl}.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import devops_config

HOME = Path.home()
INVENTORY_PATH = HOME / ".config" / "dev-node" / "hardware-inventory.json"
STATE_DIR = HOME / ".local" / "state" / "dev-node"
MESHTASTIC_LIVE_PATH = STATE_DIR / "meshtastic-live.json"
LORA_NODES_CACHE = STATE_DIR / "lora-nodes.json"
LORA_MESSAGES_LOG = STATE_DIR / "lora-messages.jsonl"
LORA_LOCK_PATH = STATE_DIR / "lora-serial.lock"
LORA_MUX_SOCK = STATE_DIR / "meshtastic-mux.sock"

BACKUP_DIR = HOME / "DEV-NODE" / "Backups" / "MCU-Flash"
BACKUP_BIN = HOME / ".local" / "bin" / "devnode-mcu-backup"
ESPTOOL_BIN = HOME / ".local" / "bin" / "esptool"
MESHTASTIC_BIN = HOME / ".local" / "bin" / "meshtastic"
RF_VENV_PYTHON = HOME / "DEV-NODE" / "Toolchains" / "rf-venv" / "bin" / "python3"

MESHTASTIC_CACHE_DIR = HOME / "DEV-NODE" / "Projects" / "esp32-dev" / "firmware-cache" / "heltec-v4"
FLEET_FW_DIR = HOME / "DEV-NODE" / "Projects" / "esp32-dev" / "devnode-rf-fleet"

HELTEC_BY_ID = devops_config.device_by_id("heltec_lora_v4")


def utc_iso(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts is not None else datetime.now(timezone.utc)
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


@contextmanager
def lora_serial_lock(timeout_s: float = 25.0) -> Iterator[None]:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = LORA_LOCK_PATH.open("a+", encoding="utf-8")
    deadline = time.monotonic() + max(1.0, timeout_s)
    acquired = False
    try:
        while time.monotonic() < deadline:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except BlockingIOError:
                time.sleep(0.25)
        if not acquired:
            raise TimeoutError("Heltec V4 LoRa serial port is busy with another mesh operation.")
        yield
    finally:
        if acquired:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()


def find_heltec_tty() -> str | None:
    p = Path(HELTEC_BY_ID)
    if p.exists():
        try:
            return str(p.resolve())
        except OSError:
            return None
    by_id = Path("/dev/serial/by-id")
    if by_id.is_dir():
        for entry in sorted(by_id.iterdir()):
            low = entry.name.lower()
            if any(tok in low for tok in devops_config.device_tokens("heltec_lora_v4")):
                try:
                    return str(entry.resolve())
                except OSError:
                    continue
    return None


DEFAULT_FLEET_MCUS = [
    {
        "id": "heltec-wifi-lora-32-v4",
        "board_name": "Heltec WiFi LoRa 32 V4 (Meshtastic 915 MHz)",
        "by_id": devops_config.device_by_id("heltec_lora_v4"),
        "chip": "ESP32-S3R2",
        "mac": devops_config.device_mac("heltec_lora_v4"),
        "flash_size": "16MB",
        "psram_size": "2MB",
        "current_firmware": "Meshtastic v2.8.3.65961e2 (US 915MHz LongFast)",
        "role": "lora-meshtastic",
        "radios": ["915 MHz SX1262 LoRa + GC1109 PA", "Wi-Fi", "BLE 5"],
    },
    {
        "id": "esp32-c5-wifi6-kit",
        "board_name": "Waveshare ESP32-C5-WIFI6-KIT (Dedicated Dual-Band Wi-Fi 6 + BLE 5)",
        "by_id": devops_config.device_by_id("esp32_c5_wifi6_kit"),
        "chip": "ESP32-C5HR8",
        "mac": devops_config.device_mac("esp32_c5_wifi6_kit"),
        "flash_size": "32MB",
        "psram_size": "8MB",
        "current_firmware": "esp32c5-multiprotocol-scout v2.2 (Dedicated 2.4/5GHz Wi-Fi 6 + BLE 5)",
        "role": "dedicated-wifi6-ble5",
        "radios": ["Wi-Fi 6 2.4/5GHz (802.11ax)", "BLE 5"],
    },
    {
        "id": "esp32-c5-zero",
        "board_name": "Waveshare ESP32-C5-Zero (Dedicated 802.15.4 Zigbee/Thread)",
        "by_id": devops_config.device_by_id("esp32_c5_zero"),
        "chip": "ESP32-C5HF4",
        "mac": devops_config.device_mac("esp32_c5_zero"),
        "flash_size": "4MB",
        "psram_size": "None",
        "current_firmware": "esp32c5-multiprotocol-scout v2.2 (Dedicated IEEE 802.15.4 Ch 11-26)",
        "role": "dedicated-ieee802154-zigbee-thread",
        "radios": ["IEEE 802.15.4 Zigbee/Thread (Ch 11-26)"],
    },
    {
        "id": "lilygo-t-dongle-s3",
        "board_name": "LILYGO T-Dongle-S3 (Android OTG CDC + Color IPS HUD)",
        "by_id": devops_config.device_by_id("lilygo_tdongle_s3"),
        "chip": "ESP32-S3",
        "mac": devops_config.device_mac("lilygo_tdongle_s3"),
        "flash_size": "16MB",
        "psram_size": "None",
        "current_firmware": "tdongle-s3-otg-companion v2.1 (CDCOnBoot=1, SCAN/STATUS/SD_LOG + 4-Page HUD)",
        "role": "pocket-lcd-hud",
        "radios": ["Wi-Fi 2.4GHz", "BLE 5", "ST7735 Color LCD", "Android USB-OTG CDC"],
    },
    {
        "id": "esp32-cyd-marauder",
        "board_name": "ESP32 CYD 2.8\" Touch Screen Recon",
        "by_id": "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0",
        "chip": "ESP32-D0WD-V3",
        "mac": devops_config.device_mac("esp32_cyd"),
        "flash_size": "4MB",
        "psram_size": "None",
        "current_firmware": "ESP32 CYD Recon Display v1.21.1",
        "role": "cyd-touch-recon",
        "radios": ["Wi-Fi 2.4GHz", "BLE", "2.8\" Touch LCD"],
    },
]


def resolve_fleet_status() -> dict[str, Any]:
    inv: dict[str, Any] = {}
    if INVENTORY_PATH.is_file():
        try:
            inv = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
        except Exception:
            inv = {}

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    all_backups = [f.name for f in BACKUP_DIR.glob("*.bin")]

    mcu_defs = inv.get("mcus") or DEFAULT_FLEET_MCUS
    seen_by_id: set[str] = set()
    boards: list[dict[str, Any]] = []
    for m in mcu_defs:
        by_id = m.get("by_id", "")
        if by_id:
            seen_by_id.add(Path(by_id).name)
        p = Path(by_id) if by_id else None
        connected = bool(p and p.exists())
        real_tty = str(p.resolve()) if connected and p else None
        mac_raw = (m.get("mac") or "").replace(":", "").upper()
        mac_prefix = mac_raw[:6]
        matched_bks = sorted(
            b for b in all_backups
            if (mac_raw and mac_raw in b.upper()) or (mac_prefix and len(mac_prefix) == 6 and mac_prefix in b.upper())
        )
        boards.append(
            {
                "id": m.get("id"),
                "board_name": m.get("board_name"),
                "chip": m.get("chip"),
                "mac": m.get("mac"),
                "flash_size": m.get("flash_size"),
                "psram_size": m.get("psram_size"),
                "by_id": by_id,
                "tty": real_tty,
                "connected": connected,
                "current_firmware": m.get("current_firmware"),
                "role": m.get("role", ""),
                "radios": m.get("radios", []),
                "backups": matched_bks,
            }
        )

    # Also auto-discover any brand-new serial boards plugged into a fresh Kubuntu machine
    by_id_dir = Path("/dev/serial/by-id")
    if by_id_dir.is_dir():
        for extra in sorted(by_id_dir.iterdir()):
            if extra.name in seen_by_id:
                continue
            try:
                rtty = str(extra.resolve())
            except OSError:
                continue
            boards.append(
                {
                    "id": extra.name,
                    "board_name": f"USB Serial Device ({extra.name[:36]})",
                    "chip": "USB-UART / Espressif",
                    "mac": "Auto-Detected",
                    "flash_size": "Auto",
                    "psram_size": "Auto",
                    "by_id": str(extra),
                    "tty": rtty,
                    "connected": True,
                    "current_firmware": "Live USB Serial Device",
                    "role": "usb-serial",
                    "radios": ["USB Serial"],
                    "backups": [],
                }
            )

    # Standard ESP32-S3R2 (2MB PSRAM) Heltec V4 Meshtastic factory + LittleFS images
    std_factory = MESHTASTIC_CACHE_DIR / "firmware-heltec-v4-2.8.3.65961e2.factory.bin"
    std_littlefs = MESHTASTIC_CACHE_DIR / "littlefs-heltec-v4-2.8.3.65961e2.bin"
    if not std_factory.is_file():
        cands = [
            b for b in sorted(MESHTASTIC_CACHE_DIR.glob("firmware-heltec-v4-*.factory.bin"))
            if "-r8-" not in b.name and "-tft-" not in b.name
        ]
        if cands:
            std_factory = cands[0]

    custom_bins = {
        "esp32c5-multiprotocol-scout": str(
            FLEET_FW_DIR / "esp32c5-multiprotocol-scout" / "build" / "esp32c5_multiprotocol_scout.bin"
        ),
        "heltec-v4-lora-gnss-monitor": str(
            FLEET_FW_DIR / "heltec-v4-lora-gnss-monitor" / "build" / "heltec-v4-lora-gnss-monitor.ino.bin"
        ),
        "tdongle-s3-pocket-hud": str(
            FLEET_FW_DIR / "tdongle-s3-pocket-hud" / "build" / "esp32.esp32.esp32s3" / "tdongle-s3-pocket-hud.ino.bin"
        ),
    }

    heltec_tty = find_heltec_tty()
    return {
        "checked_at": utc_iso(),
        "boards": boards,
        "heltec_v4_connected": bool(heltec_tty),
        "heltec_v4_tty": heltec_tty,
        "meshtastic_cached_factory_bin": str(std_factory) if std_factory.is_file() else None,
        "meshtastic_cached_littlefs_bin": str(std_littlefs) if std_littlefs.is_file() else None,
        "custom_passive_binaries": {k: {"path": v, "exists": Path(v).is_file()} for k, v in custom_bins.items()},
    }


def append_lora_message_record(record: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LORA_MESSAGES_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def get_lora_message_log(limit: int = 60) -> list[dict[str, Any]]:
    if not LORA_MESSAGES_LOG.is_file():
        return []
    out: list[dict[str, Any]] = []
    for raw in LORA_MESSAGES_LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]:
        s = raw.strip()
        if not s:
            continue
        try:
            out.append(json.loads(s))
        except ValueError:
            continue
    return out


def get_cached_lora_state() -> dict[str, Any]:
    nodes_data: dict[str, Any] = {}
    for candidate in (MESHTASTIC_LIVE_PATH, LORA_NODES_CACHE):
        if candidate.is_file():
            try:
                nodes_data = json.loads(candidate.read_text(encoding="utf-8"))
                if nodes_data:
                    break
            except Exception:
                nodes_data = {}
    return {
        "heltec_connected": bool(find_heltec_tty()),
        "heltec_tty": find_heltec_tty(),
        "mux_socket_live": LORA_MUX_SOCK.exists(),
        "cached_mesh": nodes_data,
        "messages": get_lora_message_log(limit=60),
    }


def _query_mux_socket(req: dict[str, Any], timeout_s: float = 25.0) -> dict[str, Any] | None:
    if not LORA_MUX_SOCK.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cli:
            cli.settimeout(timeout_s)
            cli.connect(str(LORA_MUX_SOCK))
            cli.sendall((json.dumps(req) + "\n").encode("utf-8"))
            chunks: list[bytes] = []
            while True:
                b = cli.recv(65536)
                if not b:
                    break
                chunks.append(b)
                if b"\n" in b:
                    break
            raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
            return json.loads(raw) if raw else None
    except Exception:
        return None


_MUX_DAEMON_CODE = r"""
import fcntl, json, os, socket, subprocess, sys, tempfile, threading, time
from datetime import datetime, timezone
from pathlib import Path
for _cand in (
    os.environ.get("DEVOPS_BACKEND_DIR", ""),
    str(Path.home() / "DEV-MAN" / "tools" / "dev-ops" / "backend"),
    str(Path.home() / "DEV-NODE" / "Tools"),
):
    if _cand and _cand not in sys.path:
        sys.path.insert(0, _cand)
import devops_config
from pubsub import pub
import meshtastic
import meshtastic.serial_interface

STATE_DIR = Path.home() / ".local" / "state" / "dev-node"
STATE_DIR.mkdir(parents=True, exist_ok=True)
LIVE_PATH = STATE_DIR / "meshtastic-live.json"
NODES_PATH = STATE_DIR / "lora-nodes.json"
MSG_LOG = STATE_DIR / "lora-messages.jsonl"
LOCK_PATH = STATE_DIR / "lora-serial.lock"
SOCK_PATH = STATE_DIR / "meshtastic-mux.sock"
HELTEC_BY_ID = Path(devops_config.device_by_id("heltec_lora_v4") or "/dev/null")

state_lock = threading.Lock()
iface_ref = {"iface": None, "port": None, "pause_until": 0.0}
recent_rx = []
recent_acks = {}
last_rx_snr_map = {}

def iso(ts=None):
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts else datetime.now(timezone.utc)
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")

def atomic_json(path: Path, obj: dict):
    txt = json.dumps(obj, indent=2, ensure_ascii=False) + "\n"
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(txt); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)

def append_msg(rec: dict):
    with MSG_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

def find_tty():
    if HELTEC_BY_ID.exists():
        try: return str(HELTEC_BY_ID.resolve())
        except OSError: pass
    by_id = Path("/dev/serial/by-id")
    if by_id.is_dir():
        for e in sorted(by_id.iterdir()):
            low = e.name.lower()
            if any(tok in low for tok in devops_config.device_tokens("heltec_lora_v4")):
                try: return str(e.resolve())
                except OSError: pass
    return None

def build_snapshot():
    iface = iface_ref["iface"]
    port = iface_ref["port"]
    if iface is None:
        return {
            "ok": False,
            "daemon_active": True,
            "connected": False,
            "updated_at": iso(),
            "checked_at": iso(),
            "port": None,
            "total_nodes": 0,
            "remote_nodes_count": 0,
            "active_remote_nodes_count": 0,
            "nodes": [],
        }
    my_num = getattr(iface.myInfo, "my_node_num", None)
    lora_cfg = getattr(getattr(iface.localNode, "localConfig", None), "lora", None)
    region_val = str(getattr(lora_cfg, "region", "US"))
    preset_val = str(getattr(lora_cfg, "modem_preset", "LONG_FAST"))
    hop_limit_cfg = int(getattr(lora_cfg, "hop_limit", 3) or 3)
    tx_enabled = bool(getattr(lora_cfg, "tx_enabled", True))
    tx_power = int(getattr(lora_cfg, "tx_power", 0) or 0)

    now_ts = time.time()
    nodes_out = []
    local_summary = {}
    for nid, nd in list((iface.nodes or {}).items()):
        num = nd.get("num")
        user = nd.get("user") or {}
        metrics = nd.get("deviceMetrics") or {}
        pos = nd.get("position") or {}
        lh = nd.get("lastHeard")
        age_s = int(max(0, now_ts - lh)) if isinstance(lh, (int, float)) and lh > 0 else None
        is_local = (num == my_num)
        canon_id = str(user.get("id") or nid)
        rf_extra = last_rx_snr_map.get(canon_id, {})
        entry = {
            "node_id": canon_id,
            "num": num,
            "long_name": str(user.get("longName") or nid),
            "short_name": str(user.get("shortName") or ""),
            "hw_model": str(user.get("hwModel") or "UNKNOWN"),
            "mac": str(user.get("macaddr") or ""),
            "role": str(user.get("role") or "CLIENT"),
            "is_local": is_local,
            "snr": nd.get("snr") if nd.get("snr") is not None else rf_extra.get("snr"),
            "rssi": rf_extra.get("rssi"),
            "hops_away": nd.get("hopsAway", 0 if is_local else rf_extra.get("hops")),
            "channel": int(nd.get("channel", 0) or 0),
            "battery_level": metrics.get("batteryLevel"),
            "voltage": metrics.get("voltage"),
            "channel_utilization": metrics.get("channelUtilization"),
            "air_util_tx": metrics.get("airUtilTx"),
            "last_heard_epoch": lh,
            "last_heard_utc": iso(lh) if isinstance(lh, (int, float)) and lh > 0 else None,
            "age_secs": age_s,
            "is_active": bool((not is_local) and (age_s is not None and age_s <= 7200)),
            "lat": pos.get("latitude"),
            "lon": pos.get("longitude"),
            "alt": pos.get("altitude"),
        }
        if is_local:
            local_summary = entry
        nodes_out.append(entry)

    nodes_out.sort(key=lambda x: (0 if not x["is_local"] else 1, x["age_secs"] if x["age_secs"] is not None else 999999999))
    rem = [n for n in nodes_out if not n["is_local"]]
    act = [n for n in rem if n["is_active"]]
    return {
        "ok": True,
        "daemon_active": True,
        "connected": True,
        "updated_at": iso(),
        "checked_at": iso(),
        "port": port,
        "local_node": local_summary,
        "radio_config": {
            "region": "US (902-928 MHz)" if region_val in ("1", "US") else region_val,
            "primary_freq_mhz": 906.875,
            "modem_preset": "LONG_FAST" if preset_val in ("0", "LONG_FAST", "") else preset_val,
            "hop_limit": hop_limit_cfg,
            "tx_enabled": tx_enabled,
            "tx_power_dbm": tx_power if tx_power > 0 else 27,
            "firmware_version": getattr(iface.metadata, "firmware_version", "2.8.3.65961e2"),
            "hw_model": "HELTEC_V4 (SX1262 + GC1109 PA)",
        },
        "total_nodes": len(nodes_out),
        "remote_nodes_count": len(rem),
        "active_remote_nodes_count": len(act),
        "nodes": nodes_out,
        "rx_events": list(recent_rx[-25:]),
        "rx_text_messages": [e for e in recent_rx[-25:] if e.get("portnum") == "TEXT_MESSAGE_APP"],
    }

def flush_live_files():
    snap = build_snapshot()
    atomic_json(LIVE_PATH, snap)
    atomic_json(NODES_PATH, snap)
    return snap

def on_receive(packet, interface):
    try:
        dec = packet.get("decoded") or {}
        portnum = str(dec.get("portnum") or "")
        from_id = str(packet.get("fromId") or packet.get("from") or "")
        to_id = str(packet.get("toId") or packet.get("to") or "")
        rx_snr = packet.get("rxSnr")
        rx_rssi = packet.get("rxRssi")
        hop_start = packet.get("hopStart")
        hop_limit = packet.get("hopLimit")
        hops = (int(hop_start) - int(hop_limit)) if (hop_start is not None and hop_limit is not None) else None
        if from_id and (rx_snr is not None or rx_rssi is not None):
            last_rx_snr_map[from_id] = {"snr": rx_snr, "rssi": rx_rssi, "hops": hops}

        if portnum == "TEXT_MESSAGE_APP":
            txt = dec.get("text")
            if txt is None and isinstance(dec.get("payload"), (bytes, bytearray)):
                txt = dec["payload"].decode("utf-8", errors="replace")
            ev = {
                "timestamp": iso(),
                "direction": "RX",
                "portnum": portnum,
                "packet_id": packet.get("id"),
                "from_id": from_id,
                "to_id": to_id,
                "channel": int(packet.get("channel", 0) or 0),
                "text": str(txt or ""),
                "rx_snr": rx_snr,
                "rx_rssi": rx_rssi,
                "hops": hops,
            }
            with state_lock:
                recent_rx.append(ev)
                append_msg(ev)
        elif portnum == "ROUTING_APP":
            routing = dec.get("routing") or {}
            err_reason = str(routing.get("errorReason") or "NONE")
            req_id = dec.get("requestId")
            with state_lock:
                recent_acks[req_id] = {"timestamp": iso(), "from_id": from_id, "error_reason": err_reason, "rx_snr": rx_snr, "rx_rssi": rx_rssi}
        else:
            with state_lock:
                recent_rx.append({"timestamp": iso(), "direction": "RX_PACKET", "portnum": portnum, "packet_id": packet.get("id"), "from_id": from_id, "to_id": to_id, "rx_snr": rx_snr, "rx_rssi": rx_rssi, "hops": hops})
                if len(recent_rx) > 80:
                    del recent_rx[:-60]
        flush_live_files()
    except Exception:
        pass

pub.subscribe(on_receive, "meshtastic.receive")

def handle_client(conn: socket.socket):
    try:
        raw = b""
        while b"\n" not in raw:
            chunk = conn.recv(16384)
            if not chunk: break
            raw += chunk
        req = json.loads(raw.decode("utf-8").strip() or "{}")
        act = req.get("action", "status")
        if act == "pause":
            secs = float(req.get("seconds", 30.0))
            iface_ref["pause_until"] = time.time() + secs
            old = iface_ref["iface"]
            iface_ref["iface"] = None
            if old is not None:
                try: old.close()
                except Exception: pass
            conn.sendall((json.dumps({"ok": True, "paused_secs": secs}) + "\n").encode("utf-8"))
            return

        if act == "scan":
            wait_s = min(20.0, max(0.0, float(req.get("listen_secs", 0.0))))
            if wait_s > 0:
                time.sleep(wait_s)
            snap = flush_live_files()
            conn.sendall((json.dumps(snap) + "\n").encode("utf-8"))
            return

        if act == "send_text":
            iface = iface_ref["iface"]
            if iface is None:
                conn.sendall((json.dumps({"ok": False, "error": "Heltec V4 LoRa transceiver is not currently connected."}) + "\n").encode("utf-8"))
                return
            dest = str(req.get("destination") or "^all")
            ch_idx = int(req.get("channel_index", 0) or 0)
            txt = str(req.get("text") or "").strip()
            listen_s = min(25.0, max(3.0, float(req.get("listen_secs", 12.0))))
            rx_mark = len(recent_rx)
            snap_before = build_snapshot()
            air_before = float(((snap_before.get("local_node") or {}).get("air_util_tx") or 0.0))

            pkt = iface.sendText(txt, destinationId=dest, wantAck=True, channelIndex=ch_idx)
            pkt_id = getattr(pkt, "id", None)
            t0 = time.time()
            while time.time() - t0 < listen_s:
                if pkt_id in recent_acks and dest != "^all":
                    break
                time.sleep(0.35)

            ack = recent_acks.get(pkt_id)
            if ack:
                if ack["error_reason"] == "NONE":
                    ack_st = "ACK_VERIFIED" if dest != "^all" else "MESH_REBROADCAST_ACK_HEARD"
                else:
                    ack_st = f"TX_SENT_NO_NEIGHBOR_ACK ({ack['error_reason']})"
            else:
                ack_st = "TX_ON_AIR_SENT (continuous mux listening for replies)"

            snap_after = flush_live_files()
            air_after = float(((snap_after.get("local_node") or {}).get("air_util_tx") or air_before))
            tx_rec = {
                "timestamp": iso(),
                "direction": "TX",
                "packet_id": pkt_id,
                "destination": dest,
                "channel": ch_idx,
                "text": txt,
                "ack_status": ack_st,
                "air_util_tx_before": air_before,
                "air_util_tx_after": air_after,
            }
            append_msg(tx_rec)
            new_rx_txt = [e for e in recent_rx[rx_mark:] if e.get("portnum") == "TEXT_MESSAGE_APP"]
            snap_after["tx"] = tx_rec
            snap_after["acks"] = [ack] if ack else []
            snap_after["rx_text_messages"] = new_rx_txt
            conn.sendall((json.dumps(snap_after) + "\n").encode("utf-8"))
            return

        conn.sendall((json.dumps(flush_live_files()) + "\n").encode("utf-8"))
    except Exception as exc:
        try: conn.sendall((json.dumps({"ok": False, "error": str(exc)}) + "\n").encode("utf-8"))
        except Exception: pass
    finally:
        try: conn.close()
        except Exception: pass

def socket_server():
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(SOCK_PATH))
    os.chmod(str(SOCK_PATH), 0o600)
    srv.listen(8)
    while True:
        c, _ = srv.accept()
        threading.Thread(target=handle_client, args=(c,), daemon=True).start()

threading.Thread(target=socket_server, daemon=True).start()

while True:
    if time.time() < iface_ref["pause_until"]:
        time.sleep(1.0)
        continue
    tty = find_tty()
    if not tty:
        if iface_ref["iface"] is not None:
            try: iface_ref["iface"].close()
            except Exception: pass
            iface_ref["iface"] = None
            iface_ref["port"] = None
        flush_live_files()
        time.sleep(3.0)
        continue

    if iface_ref["iface"] is None or iface_ref["port"] != tty or not Path(tty).exists():
        if iface_ref["iface"] is not None:
            try: iface_ref["iface"].close()
            except Exception: pass
            iface_ref["iface"] = None
        try:
            # Clear HUPCL first so opening/closing serial NEVER resets Heltec V4 via DTR!
            subprocess.run(["stty", "-F", tty, "-hupcl"], check=False, timeout=2)
            lock_fh = LOCK_PATH.open("a+", encoding="utf-8")
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            iface_ref["lock_fh"] = lock_fh
            iface_ref["iface"] = meshtastic.serial_interface.SerialInterface(devPath=tty)
            iface_ref["port"] = tty
        except Exception:
            iface_ref["iface"] = None
            time.sleep(3.0)
            continue

    flush_live_files()
    time.sleep(4.0)
"""


def run_mux_daemon() -> int:
    if not RF_VENV_PYTHON.is_file():
        print(f"Missing {RF_VENV_PYTHON}", file=sys.stderr)
        return 1
    os.environ["DEVOPS_BACKEND_DIR"] = str(Path(__file__).resolve().parent)
    os.execv(str(RF_VENV_PYTHON), [str(RF_VENV_PYTHON), "-c", _MUX_DAEMON_CODE])
    return 0


_MESH_WORKER_CODE = r"""
import json, sys, time
from datetime import datetime, timezone
from pubsub import pub
import meshtastic
import meshtastic.serial_interface

def iso(ts=None):
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts else datetime.now(timezone.utc)
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")

cfg = json.loads(sys.argv[1])
port = cfg["port"]
action = cfg["action"]
listen_secs = float(cfg.get("listen_secs", 8.0))

rx_events = []
ack_events = []
target_pkt_id = None

def on_receive(packet, interface):
    global target_pkt_id
    try:
        dec = packet.get("decoded") or {}
        portnum = str(dec.get("portnum") or "")
        from_id = str(packet.get("fromId") or packet.get("from") or "")
        to_id = str(packet.get("toId") or packet.get("to") or "")
        rx_snr = packet.get("rxSnr")
        rx_rssi = packet.get("rxRssi")
        hop_start = packet.get("hopStart")
        hop_limit = packet.get("hopLimit")
        hops = (int(hop_start) - int(hop_limit)) if (hop_start is not None and hop_limit is not None) else None

        if portnum == "TEXT_MESSAGE_APP":
            txt = dec.get("text")
            if txt is None and isinstance(dec.get("payload"), (bytes, bytearray)):
                txt = dec["payload"].decode("utf-8", errors="replace")
            rx_events.append({
                "timestamp": iso(),
                "direction": "RX",
                "portnum": portnum,
                "packet_id": packet.get("id"),
                "from_id": from_id,
                "to_id": to_id,
                "channel": int(packet.get("channel", 0) or 0),
                "text": str(txt or ""),
                "rx_snr": rx_snr,
                "rx_rssi": rx_rssi,
                "hops": hops,
            })
        elif portnum == "ROUTING_APP":
            routing = dec.get("routing") or {}
            err_reason = str(routing.get("errorReason") or "NONE")
            req_id = dec.get("requestId")
            ack_events.append({
                "timestamp": iso(),
                "request_id": req_id,
                "from_id": from_id,
                "error_reason": err_reason,
                "rx_snr": rx_snr,
                "rx_rssi": rx_rssi,
            })
        else:
            rx_events.append({
                "timestamp": iso(),
                "direction": "RX_PACKET",
                "portnum": portnum,
                "packet_id": packet.get("id"),
                "from_id": from_id,
                "to_id": to_id,
                "rx_snr": rx_snr,
                "rx_rssi": rx_rssi,
                "hops": hops,
            })
    except Exception as exc:
        rx_events.append({"timestamp": iso(), "direction": "ERR", "error": str(exc)})

pub.subscribe(on_receive, "meshtastic.receive")

iface = meshtastic.serial_interface.SerialInterface(devPath=port)
try:
    my_num = getattr(iface.myInfo, "my_node_num", None)
    lora_cfg = getattr(getattr(iface.localNode, "localConfig", None), "lora", None)
    region_val = str(getattr(lora_cfg, "region", ""))
    preset_val = str(getattr(lora_cfg, "modem_preset", ""))
    hop_limit_cfg = int(getattr(lora_cfg, "hop_limit", 3) or 3)
    tx_enabled = bool(getattr(lora_cfg, "tx_enabled", True))
    tx_power = int(getattr(lora_cfg, "tx_power", 0) or 0)

    # Extract Initial airUtilTx on local node
    def get_local_air_tx():
        for n in (iface.nodes or {}).values():
            if n.get("num") == my_num:
                return float((n.get("deviceMetrics") or {}).get("airUtilTx", 0.0) or 0.0)
        return 0.0

    air_tx_before = get_local_air_tx()
    tx_info = None

    if action == "send_text":
        dest = cfg.get("destination") or "^all"
        ch_idx = int(cfg.get("channel_index", 0) or 0)
        msg_text = str(cfg.get("text") or "").strip()
        pkt = iface.sendText(
            msg_text,
            destinationId=dest,
            wantAck=True,
            channelIndex=ch_idx,
        )
        target_pkt_id = getattr(pkt, "id", None)
        tx_info = {
            "timestamp": iso(),
            "direction": "TX",
            "packet_id": target_pkt_id,
            "destination": dest,
            "channel": ch_idx,
            "text": msg_text,
        }

    if listen_secs > 0:
        time.sleep(listen_secs)

    now_ts = time.time()
    nodes_out = []
    local_node_summary = {}
    for nid, nd in (iface.nodes or {}).items():
        num = nd.get("num")
        user = nd.get("user") or {}
        metrics = nd.get("deviceMetrics") or {}
        pos = nd.get("position") or {}
        lh = nd.get("lastHeard")
        age_s = int(max(0, now_ts - lh)) if isinstance(lh, (int, float)) and lh > 0 else None
        is_local = (num == my_num)
        entry = {
            "node_id": str(user.get("id") or nid),
            "num": num,
            "long_name": str(user.get("longName") or nid),
            "short_name": str(user.get("shortName") or ""),
            "hw_model": str(user.get("hwModel") or "UNKNOWN"),
            "mac": str(user.get("macaddr") or ""),
            "role": str(user.get("role") or "CLIENT"),
            "is_local": is_local,
            "snr": nd.get("snr"),
            "hops_away": nd.get("hopsAway", 0 if is_local else None),
            "channel": int(nd.get("channel", 0) or 0),
            "battery_level": metrics.get("batteryLevel"),
            "voltage": metrics.get("voltage"),
            "channel_utilization": metrics.get("channelUtilization"),
            "air_util_tx": metrics.get("airUtilTx"),
            "last_heard_epoch": lh,
            "last_heard_utc": iso(lh) if isinstance(lh, (int, float)) and lh > 0 else None,
            "age_secs": age_s,
            "is_active": bool((not is_local) and (age_s is not None and age_s <= 7200)),
            "lat": pos.get("latitude"),
            "lon": pos.get("longitude"),
            "alt": pos.get("altitude"),
        }
        if is_local:
            local_node_summary = entry
        nodes_out.append(entry)

    nodes_out.sort(key=lambda x: (0 if not x["is_local"] else 1, x["age_secs"] if x["age_secs"] is not None else 999999999))
    remote_nodes = [n for n in nodes_out if not n["is_local"]]
    active_remote = [n for n in remote_nodes if n["is_active"]]

    ack_status = None
    if tx_info is not None:
        matched_acks = [a for a in ack_events if a.get("request_id") == target_pkt_id]
        if matched_acks:
            reasons = [a["error_reason"] for a in matched_acks]
            if "NONE" in reasons:
                ack_status = "ACK_VERIFIED" if tx_info["destination"] != "^all" else "MESH_REBROADCAST_ACK_HEARD"
            else:
                ack_status = f"TX_SENT_NO_NEIGHBOR_ACK ({reasons[0]})"
        else:
            ack_status = "TX_ON_AIR_SENT (waiting/no neighbor ACK in window)"
        tx_info["ack_status"] = ack_status
        tx_info["air_util_tx_before"] = air_tx_before
        tx_info["air_util_tx_after"] = get_local_air_tx()

    out = {
        "ok": True,
        "checked_at": iso(),
        "port": port,
        "local_node": local_node_summary,
        "radio_config": {
            "region": "US (902-928 MHz)" if region_val in ("1", "US") else region_val,
            "primary_freq_mhz": 906.875,
            "modem_preset": "LONG_FAST" if preset_val in ("0", "LONG_FAST", "") else preset_val,
            "hop_limit": hop_limit_cfg,
            "tx_enabled": tx_enabled,
            "tx_power_dbm": tx_power if tx_power > 0 else 27,
            "firmware_version": getattr(iface.metadata, "firmware_version", "2.8.3.65961e2"),
            "hw_model": "HELTEC_V4 (SX1262 + GC1109 PA)",
        },
        "total_nodes": len(nodes_out),
        "remote_nodes_count": len(remote_nodes),
        "active_remote_nodes_count": len(active_remote),
        "nodes": nodes_out,
        "tx": tx_info,
        "acks": ack_events,
        "rx_events": rx_events,
        "rx_text_messages": [e for e in rx_events if e.get("portnum") == "TEXT_MESSAGE_APP"],
    }
    print("<<<LORA_JSON_START>>>")
    print(json.dumps(out))
    print("<<<LORA_JSON_END>>>")
finally:
    try:
        iface.close()
    except Exception:
        pass
"""


def _run_mesh_worker(payload: dict[str, Any], timeout_s: float) -> dict[str, Any]:
    tty = find_heltec_tty()
    if not tty:
        return {"ok": False, "error": "Heltec WiFi LoRa 32 V4 is not plugged in on USB."}
    if not RF_VENV_PYTHON.is_file():
        return {"ok": False, "error": f"rf-venv Python not found at {RF_VENV_PYTHON}"}

    req = {**payload, "port": tty}
    try:
        with lora_serial_lock(timeout_s=min(30.0, timeout_s)):
            proc = subprocess.run(
                [str(RF_VENV_PYTHON), "-c", _MESH_WORKER_CODE, json.dumps(req)],
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
    except TimeoutError as exc:
        return {"ok": False, "error": str(exc)}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"LoRa radio operation timed out after {timeout_s:.0f}s."}

    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if "<<<LORA_JSON_START>>>" in combined and "<<<LORA_JSON_END>>>" in combined:
        blob = combined.split("<<<LORA_JSON_START>>>", 1)[1].split("<<<LORA_JSON_END>>>", 1)[0].strip()
        try:
            data = json.loads(blob)
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            cache_snapshot = {
                "updated_at": data.get("checked_at", utc_iso()),
                "port": data.get("port"),
                "local_node": data.get("local_node"),
                "radio_config": data.get("radio_config"),
                "total_nodes": data.get("total_nodes", 0),
                "remote_nodes_count": data.get("remote_nodes_count", 0),
                "active_remote_nodes_count": data.get("active_remote_nodes_count", 0),
                "nodes": data.get("nodes", []),
            }
            LORA_NODES_CACHE.write_text(json.dumps(cache_snapshot, indent=2) + "\n", encoding="utf-8")
            MESHTASTIC_LIVE_PATH.write_text(json.dumps(cache_snapshot, indent=2) + "\n", encoding="utf-8")

            if data.get("tx"):
                append_lora_message_record(data["tx"])
            for rx_msg in data.get("rx_text_messages") or []:
                append_lora_message_record(rx_msg)
            return data
        except ValueError as exc:
            return {"ok": False, "error": f"JSON parse error: {exc}", "raw": combined[-800:]}

    return {
        "ok": False,
        "error": f"Meshtastic SDK exited ({proc.returncode})",
        "raw": combined.strip()[-1000:],
    }


def _format_human_mesh_summary(data: dict[str, Any], is_tx: bool = False) -> str:
    if not data or not data.get("ok"):
        return f"LoRa radio check could not complete: {(data or {}).get('error') or 'Check USB connection.'}"
    rcfg = data.get("radio_config") or {}
    freq = rcfg.get("primary_freq_mhz") or 906.875
    rem = int(data.get("remote_nodes_count") or 0)
    tx = data.get("tx") or {}
    rx_msgs = data.get("rx_text_messages") or []
    if is_tx and tx:
        pkt_id = tx.get("packet_id") or "sent"
        if rem == 0:
            return (
                f"Sent over {freq} MHz LoRa (Packet #{pkt_id}, TX OK). "
                "Listening 24/7 — 0 other Meshtastic radios are currently within RF range to reply."
            )
        reply_note = f" Received {len(rx_msgs)} reply message(s)!" if rx_msgs else " Waiting for neighbors to reply."
        return f"Sent over {freq} MHz LoRa (Packet #{pkt_id}, TX OK). {rem} nearby radio(s) heard on air.{reply_note}"
    if rem == 0:
        return (
            f"Your Heltec LoRa 32 V4 radio is healthy and listening 24/7 on US {freq} MHz LongFast. "
            "0 other Meshtastic radios are currently within radio range."
        )
    return f"Found {rem} nearby Meshtastic radio(s) on US {freq} MHz LongFast (plus your local radio)."


def scan_lora_mesh(listen_secs: float = 12.0) -> dict[str, Any]:
    mux_res = _query_mux_socket({"action": "scan", "listen_secs": max(0.0, float(listen_secs))}, timeout_s=listen_secs + 12.0)
    res = mux_res if mux_res is not None else _run_mesh_worker({"action": "scan", "listen_secs": max(1.0, float(listen_secs))}, timeout_s=listen_secs + 20.0)
    if isinstance(res, dict):
        res["human_summary"] = _format_human_mesh_summary(res, is_tx=False)
    return res


def send_lora_text(
    text: str,
    destination: str = "^all",
    channel_index: int = 0,
    listen_secs: float = 8.0,
) -> dict[str, Any]:
    clean = text.strip()
    if not clean:
        return {"ok": False, "error": "Message text cannot be empty."}
    if len(clean.encode("utf-8")) > 200:
        return {"ok": False, "error": "LoRa Meshtastic payload exceeds 200-byte limit."}
    mux_res = _query_mux_socket(
        {
            "action": "send_text",
            "text": clean,
            "destination": destination.strip() or "^all",
            "channel_index": int(channel_index),
            "listen_secs": max(2.0, float(listen_secs)),
        },
        timeout_s=listen_secs + 15.0,
    )
    res = mux_res if mux_res is not None else _run_mesh_worker(
        {
            "action": "send_text",
            "text": clean,
            "destination": destination.strip() or "^all",
            "channel_index": int(channel_index),
            "listen_secs": max(3.0, float(listen_secs)),
        },
        timeout_s=listen_secs + 22.0,
    )
    if isinstance(res, dict):
        res["human_summary"] = _format_human_mesh_summary(res, is_tx=True)
    return res


def query_lora_node(port: str | None = None) -> dict[str, Any]:
    mux_res = _query_mux_socket({"action": "status"}, timeout_s=4.0)
    if mux_res is not None and mux_res.get("ok"):
        return mux_res
    return scan_lora_mesh(listen_secs=2.0)


def backup_board(port_or_by_id: str, label: str = "pre-flash") -> dict[str, Any]:
    p = Path(port_or_by_id)
    if not p.exists():
        return {"ok": False, "error": f"Port not found: {port_or_by_id}"}
    real_tty = str(p.resolve())
    proc = subprocess.run(
        [str(BACKUP_BIN), real_tty, "--baud", "921600", "--label", label],
        capture_output=True,
        text=True,
        timeout=420,
        check=False,
    )
    return {
        "ok": proc.returncode == 0,
        "port": real_tty,
        "output": (proc.stdout + "\n" + proc.stderr).strip()[-1500:],
    }


def setup_heltec_meshtastic(confirm_antenna: bool, region: str = "US", skip_backup_if_exists: bool = True) -> dict[str, Any]:
    if not confirm_antenna:
        return {
            "ok": False,
            "error": "SAFETY BLOCK: Heltec V4 has a 27/28 dBm GC1109 LoRa PA. Attach the 915 MHz LoRa antenna first and confirm --confirm-antenna-attached.",
        }
    real_tty = find_heltec_tty()
    if not real_tty:
        return {"ok": False, "error": "Heltec WiFi LoRa 32 V4 not detected on USB."}

    st = resolve_fleet_status()
    factory_bin = st.get("meshtastic_cached_factory_bin")
    littlefs_bin = st.get("meshtastic_cached_littlefs_bin")
    if not factory_bin or not Path(factory_bin).is_file():
        return {"ok": False, "error": "Cached Meshtastic Heltec V4 factory binary not found."}

    heltec_entry = next((b for b in st["boards"] if b["id"] == "heltec-wifi-lora-32-v4"), {})
    existing_backups = heltec_entry.get("backups") or []

    steps_log: list[str] = []
    if not (skip_backup_if_exists and existing_backups):
        steps_log.append("Running full 16MB SHA-256 flash backup before flashing Meshtastic...")
        bk = backup_board(real_tty, "heltec-v4-factory")
        if not bk["ok"]:
            return {"ok": False, "error": f"Pre-flash backup failed; aborting flash: {bk['output']}"}
        steps_log.append("Flash backup verified.")
    else:
        steps_log.append(f"Existing verified flash backup found: {existing_backups[-1]}")

    flash_cmd = [str(ESPTOOL_BIN), "--chip", "esp32s3", "--port", real_tty, "write-flash", "0x0", factory_bin]
    if littlefs_bin and Path(littlefs_bin).is_file():
        flash_cmd.extend(["0xc90000", littlefs_bin])

    steps_log.append(f"Flashing {Path(factory_bin).name} (+ LittleFS) to {real_tty}...")
    _query_mux_socket({"action": "pause", "seconds": 45.0}, timeout_s=3.0)
    time.sleep(0.6)
    with lora_serial_lock(timeout_s=30.0):
        fl = subprocess.run(flash_cmd, capture_output=True, text=True, timeout=180, check=False)
    if fl.returncode != 0:
        return {"ok": False, "error": (fl.stdout + "\n" + fl.stderr).strip()[-1200:], "steps": steps_log}

    steps_log.append("Meshtastic flashed cleanly. Waiting 7s for USB CDC re-enumeration...")
    time.sleep(7.0)
    new_tty = find_heltec_tty()
    if new_tty and region:
        with lora_serial_lock(timeout_s=20.0):
            cfg = subprocess.run(
                [
                    str(MESHTASTIC_BIN), "--port", new_tty,
                    "--set", "lora.region", region,
                    "--set-owner", "DEV-NODE Lab",
                    "--set-owner-short", "DVND",
                ],
                capture_output=True,
                text=True,
                timeout=25,
                check=False,
            )
        steps_log.append(f"Configured LoRa region={region}: {(cfg.stdout or cfg.stderr).strip()[:300]}")
        time.sleep(5.0)

    mesh_snap = scan_lora_mesh(listen_secs=3.0)
    return {"ok": True, "steps": steps_log, "region": region, "firmware": Path(factory_bin).name, "mesh": mesh_snap}


def flash_passive_monitor(board_id: str, skip_backup_if_exists: bool = True) -> dict[str, Any]:
    """Flash one of our compiled strictly receive-only passive scanner firmwares after backup."""
    st = resolve_fleet_status()
    board = next((b for b in st["boards"] if b["id"] == board_id), None)
    if not board or not board["connected"]:
        return {"ok": False, "error": f"Board '{board_id}' is not connected."}

    real_tty = board["tty"]
    steps_log: list[str] = []
    if not (skip_backup_if_exists and board["backups"]) and "Factory-Blank" not in (board.get("current_firmware") or ""):
        bk = backup_board(real_tty, f"{board_id}-backup")
        if not bk["ok"]:
            return {"ok": False, "error": f"Pre-flash backup failed: {bk['output']}"}
        steps_log.append("Pre-flash SHA-256 backup completed.")

    if board_id == "heltec-wifi-lora-32-v4":
        proj_build = FLEET_FW_DIR / "heltec-v4-lora-gnss-monitor" / "build"
        merged = proj_build / "heltec-v4-lora-gnss-monitor.ino.merged.bin"
        cmd = [str(ESPTOOL_BIN), "--chip", "esp32s3", "--port", real_tty, "write-flash", "0x0", str(merged)]
    elif board_id in ("esp32-c5-zero", "esp32-c5-wifi6-kit"):
        proj_build = FLEET_FW_DIR / "esp32c5-multiprotocol-scout" / "build"
        cmd = [
            str(ESPTOOL_BIN), "--chip", "esp32c5", "--port", real_tty, "--baud", "921600", "write-flash",
            "--flash-mode", "dio", "--flash-freq", "80m", "--flash-size", "4MB",
            "0x2000", str(proj_build / "bootloader" / "bootloader.bin"),
            "0x8000", str(proj_build / "partition_table" / "partition-table.bin"),
            "0x10000", str(proj_build / "esp32c5_multiprotocol_scout.bin"),
        ]
    elif board_id == "lilygo-t-dongle-s3":
        proj_build = FLEET_FW_DIR / "tdongle-s3-pocket-hud" / "build" / "esp32.esp32.esp32s3"
        cmd = [
            str(ESPTOOL_BIN), "--chip", "esp32s3", "--port", real_tty, "write-flash",
            "--flash-mode", "dio", "--flash-freq", "80m", "--flash-size", "16MB",
            "0x0", str(proj_build / "tdongle-s3-pocket-hud.ino.bootloader.bin"),
            "0x8000", str(proj_build / "tdongle-s3-pocket-hud.ino.partitions.bin"),
            "0xe000", str(proj_build / "boot_app0.bin"),
            "0x10000", str(proj_build / "tdongle-s3-pocket-hud.ino.bin"),
        ]
    else:
        return {"ok": False, "error": f"Preserving existing firmware on {board_id}."}

    fl = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
    steps_log.append((fl.stdout + "\n" + fl.stderr).strip()[-900:])
    return {"ok": fl.returncode == 0, "board_id": board_id, "steps": steps_log}


def main() -> int:
    parser = argparse.ArgumentParser(description="DEV-NODE LoRa Meshtastic & ESP32 Fleet Controller")
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_st = sub.add_parser("status", help="Show live USB status, backups & cached LoRa/passive firmwares")
    p_st.add_argument("--json", action="store_true")

    p_in = sub.add_parser("info", help="Inspect Heltec V4 LoRa / Meshtastic node state")
    p_in.add_argument("--port", default=None)

    p_sc = sub.add_parser("scan-mesh", help="Scan 915 MHz LoRa airwaves for active Meshtastic nodes & messages")
    p_sc.add_argument("--seconds", type=float, default=12.0, help="Seconds to listen on 915 MHz LongFast")

    p_tx = sub.add_parser("send", help="Send a 2-way 915 MHz LoRa Meshtastic text message and listen for ACK/replies")
    p_tx.add_argument("text", help="Text message to transmit over LoRa")
    p_tx.add_argument("--to", default="^all", help="Destination node ID (e.g. !1234abcd) or ^all for Primary Channel")
    p_tx.add_argument("--channel", type=int, default=0, help="Channel index (default 0 = LongFast)")
    p_tx.add_argument("--listen", type=float, default=18.0, help="Seconds to listen for ACK and replies")

    sub.add_parser("messages", help="Show logged LoRa TX/RX messages & cached mesh nodes")
    sub.add_parser("mux-daemon", help="Run persistent 24/7 Meshtastic serial multiplexer writing meshtastic-live.json")

    p_bk = sub.add_parser("backup", help="Run full SHA-256 flash backup of a board")
    p_bk.add_argument("port", help="/dev/serial/by-id/... or /dev/ttyACM*")
    p_bk.add_argument("--label", default="manual-backup")

    p_ms = sub.add_parser("flash-meshtastic", help="Backup & flash official cached Meshtastic v2.8.3 onto Heltec V4")
    p_ms.add_argument("--confirm-antenna-attached", action="store_true")
    p_ms.add_argument("--region", default="US", choices=["US", "EU_868", "ANZ", "JP", "UK_868", "UNSET"])

    p_pm = sub.add_parser("flash-passive", help="Backup & flash compiled passive scanner firmware onto a board")
    p_pm.add_argument(
        "board_id",
        choices=["heltec-wifi-lora-32-v4", "esp32-c5-zero", "esp32-c5-wifi6-kit", "lilygo-t-dongle-s3"],
    )

    args = parser.parse_args()

    if args.subcmd == "status":
        print(json.dumps(resolve_fleet_status(), indent=2))
        return 0
    if args.subcmd == "info":
        res = query_lora_node(args.port)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "scan-mesh":
        res = scan_lora_mesh(listen_secs=args.seconds)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "send":
        res = send_lora_text(args.text, destination=args.to, channel_index=args.channel, listen_secs=args.listen)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "messages":
        print(json.dumps(get_cached_lora_state(), indent=2))
        return 0
    if args.subcmd == "mux-daemon":
        return run_mux_daemon()
    if args.subcmd == "backup":
        res = backup_board(args.port, args.label)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "flash-meshtastic":
        res = setup_heltec_meshtastic(args.confirm_antenna_attached, args.region)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "flash-passive":
        res = flash_passive_monitor(args.board_id)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
