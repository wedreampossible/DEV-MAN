#!/usr/bin/env python3
"""Runtime host & device configuration loader for DEV-OPS.

Keeps all workstation-specific IPs, SSIDs, router hosts, and per-unit USB serial/MAC
matchers strictly in private user config (`~/.config/dev-node/dad-bridge.env` and
`~/.config/dev-node/devices.json`, mode 0600) or environment variables, with safe
generic USB/network defaults so tracked source files contain zero personal data.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

HOME = Path.home()
CFG_DIR = HOME / ".config" / "dev-node"
ENV_FILE = CFG_DIR / "dad-bridge.env"
DEVICES_FILE = CFG_DIR / "devices.json"


def load_env_config() -> dict[str, str]:
    cfg: dict[str, str] = {}
    if ENV_FILE.is_file():
        for raw in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            ln = raw.strip()
            if not ln or ln.startswith("#") or "=" not in ln:
                continue
            k, v = ln.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    for k, v in os.environ.items():
        if k.startswith(("DEV_NODE_", "DEV_BRAIN_", "DEV_OPS_", "DEVNODE_", "DEVOPS_")):
            cfg[k] = v
    return cfg


def load_devices_config() -> dict[str, Any]:
    if DEVICES_FILE.is_file():
        try:
            data = json.loads(DEVICES_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def primary_home_ssid() -> str:
    ssids = home_ssids()
    return ssids[0] if ssids else "Home Wi-Fi"


def home_ssids() -> list[str]:
    cfg = load_env_config()
    raw = cfg.get("DEV_NODE_HOME_SSIDS") or cfg.get("DEV_OPS_HOME_SSIDS") or ""
    if raw.strip():
        return [s.strip() for s in raw.split(",") if s.strip()]
    dev_cfg = load_devices_config()
    if isinstance(dev_cfg.get("home_ssids"), list):
        return [str(s).strip() for s in dev_cfg["home_ssids"] if str(s).strip()]
    return []


def router_host() -> str:
    cfg = load_env_config()
    dev_cfg = load_devices_config()
    return (
        cfg.get("DEV_NODE_ROUTER_HOST")
        or cfg.get("DEV_OPS_ROUTER_HOST")
        or str(dev_cfg.get("router_host") or "")
        or detect_default_gateway()
        or "router.local"
    )


def detect_default_gateway() -> str:
    try:
        route_file = Path("/proc/net/route")
        if route_file.is_file():
            for line in route_file.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 3 and parts[1] == "00000000":
                    gw_hex = int(parts[2], 16)
                    if gw_hex != 0:
                        return ".".join(str((gw_hex >> (8 * i)) & 0xFF) for i in range(4))
    except Exception:
        pass
    return ""


def dad_lan_ip() -> str:
    cfg = load_env_config()
    return cfg.get("DEV_BRAIN_LAN_IP") or cfg.get("DEV_BRAIN_TAILSCALE_IP") or "127.0.0.1"


def node_host_label() -> str:
    cfg = load_env_config()
    return cfg.get("DEV_NODE_LAN_IP") or cfg.get("DEV_NODE_TAILSCALE_IP") or "dev-node"


def device_by_id(slot: str) -> str:
    """Resolve explicit /dev/serial/by-id path from private devices.json, env, or generic sysfs match."""
    env_key = f"DEV_OPS_{slot.upper()}_BY_ID"
    if os.environ.get(env_key):
        return os.environ[env_key]
    dev_cfg = load_devices_config()
    slot_cfg = (dev_cfg.get("devices") or {}).get(slot) if isinstance(dev_cfg.get("devices"), dict) else None
    if isinstance(slot_cfg, dict) and slot_cfg.get("by_id"):
        return str(slot_cfg["by_id"])

    by_id_dir = Path("/dev/serial/by-id")
    if not by_id_dir.is_dir():
        return ""
    tokens = device_tokens(slot)
    for entry in sorted(by_id_dir.iterdir()):
        low = entry.name.lower()
        if tokens and any(t in low for t in tokens):
            return str(entry)
    return ""


def device_tokens(slot: str) -> tuple[str, ...]:
    dev_cfg = load_devices_config()
    slot_cfg = (dev_cfg.get("devices") or {}).get(slot) if isinstance(dev_cfg.get("devices"), dict) else None
    custom: list[str] = []
    if isinstance(slot_cfg, dict):
        for t in slot_cfg.get("tokens") or []:
            if str(t).strip():
                custom.append(str(t).strip().lower())
        if slot_cfg.get("mac"):
            m = str(slot_cfg["mac"]).strip().lower()
            custom.extend([m, m.replace(":", "")])
    defaults: dict[str, tuple[str, ...]] = {
        "heltec_lora_v4": ("heltec", "meshtastic"),
        "esp32_c5_wifi6_kit": ("1a86_usb_single_serial", "ch343"),
        "esp32_c5_zero": ("c5-zero", "esp32-c5-zero"),
        "lilygo_tdongle_s3": ("tdongle", "lilygo"),
        "esp32_cyd": ("1a86_usb_serial", "cp210"),
    }
    return tuple(dict.fromkeys([*custom, *defaults.get(slot, ())]))


def device_mac(slot: str) -> str:
    dev_cfg = load_devices_config()
    slot_cfg = (dev_cfg.get("devices") or {}).get(slot) if isinstance(dev_cfg.get("devices"), dict) else None
    if isinstance(slot_cfg, dict) and slot_cfg.get("mac"):
        return str(slot_cfg["mac"])
    return ""
