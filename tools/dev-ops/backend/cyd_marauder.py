#!/usr/bin/env python3
"""cyd_marauder.py (devnode-marauder): Passive Receive-Only Driver & CLI for ESP32 CYD running Marauder.

Strict RF Safety Policy:
- Passive receive-only scanning & sniffing (scanap, scansta, sniffbeacon, sniffprobe, sniffbt, sniffskim, sniffpwn, list).
- Hard-blocks all frame-injection, deauth, BLE spam, spoofing, or Evil Portal transmit commands.
- Clears termios HUPCL and keeps DTR/RTS low so serial connections do not reset the CYD display.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import termios
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Prefer rf-venv pyserial so this runs cleanly under /usr/bin/python3 or rf-venv
VENV_SITE = Path.home() / "DEV-NODE" / "Toolchains" / "rf-venv" / "lib"
if VENV_SITE.is_dir():
    for sp in sorted(VENV_SITE.glob("python*/site-packages")):
        if str(sp) not in sys.path:
            sys.path.insert(0, str(sp))

try:
    import serial  # type: ignore  # noqa: E402
except ImportError:
    serial = None  # type: ignore

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
FORBIDDEN_PREFIXES = (
    "attack",
    "deauth",
    "probe",
    "rickroll",
    "sourapple",
    "swiftpair",
    "blespam",
    "spoof",
    "evilportal",
    "karma",
    "flood",
)


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text).replace("\r", "")


def detect_cyd_port() -> str | None:
    by_id = Path("/dev/serial/by-id")
    if by_id.is_dir():
        for link in sorted(by_id.iterdir()):
            lname = link.name.lower()
            # CH340 (1a86_USB_Serial) or CP2102 CYD variants (excluding CH343 ESP32-C5 Kit)
            if "1a86_usb_serial" in lname and "single_serial" not in lname:
                try:
                    return str(link.resolve())
                except OSError:
                    continue
    for cand in sorted(Path("/dev").glob("ttyUSB*")):
        return str(cand)
    return None


def clear_hupcl(port: str) -> None:
    try:
        fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            attrs = termios.tcgetattr(fd)
            attrs[2] &= ~termios.HUPCL
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
        finally:
            os.close(fd)
    except OSError:
        pass


class MarauderCYD:
    def __init__(self, port: str | None = None, baud: int = 115200) -> None:
        self.port = port or detect_cyd_port() or ""
        self.baud = baud
        self.ser: serial.Serial | None = None
        self.firmware_version: str = "unknown"

    def __enter__(self) -> "MarauderCYD":
        self.connect()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def connect(self) -> None:
        if not self.port or not Path(self.port).exists():
            raise RuntimeError("ESP32 CYD Marauder serial port (/dev/ttyUSB0) not detected.")
        clear_hupcl(self.port)
        s = serial.Serial()
        s.port = self.port
        s.baudrate = self.baud
        s.timeout = 0.2
        s.dtr = False
        s.rts = False
        s.open()
        try:
            attrs = termios.tcgetattr(s.fileno())
            attrs[2] &= ~termios.HUPCL
            termios.tcsetattr(s.fileno(), termios.TCSANOW, attrs)
        except Exception:
            pass
        self.ser = s
        self._ensure_ready_prompt()

    def close(self) -> None:
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None

    def _read_for(self, seconds: float, stop_on_prompt: bool = False) -> str:
        assert self.ser is not None
        t0 = time.monotonic()
        chunks: list[bytes] = []
        while time.monotonic() - t0 < seconds:
            data = self.ser.read(1024)
            if data:
                chunks.append(data)
                joined = b"".join(chunks)
                m_ver = re.search(rb"ESP32 Marauder\s+v([0-9A-Za-z._-]+)", joined)
                if m_ver:
                    self.firmware_version = "v" + m_ver.group(1).decode("ascii", errors="ignore")
                if stop_on_prompt and (joined.rstrip().endswith(b">") or b"\n> " in joined):
                    break
        return strip_ansi(b"".join(chunks).decode("utf-8", errors="replace"))

    def _ensure_ready_prompt(self) -> None:
        assert self.ser is not None
        # First check if already at '>' prompt without rebooting
        initial = self._read_for(0.6, stop_on_prompt=True)
        if "ets Jul" in initial or "ESP-IDF version" in initial or "Evil Portal" in initial:
            # Board just booted on port open; wait up to 10s for Marauder splash + '> ' prompt
            boot_rest = self._read_for(10.0, stop_on_prompt=True)
            initial += boot_rest
        if ">" not in initial:
            self.ser.write(b"stopscan\n")
            self.ser.flush()
            self._read_for(2.0, stop_on_prompt=True)

        if self.firmware_version == "unknown":
            self.ser.write(b"version\n")
            self.ser.flush()
            vout = self._read_for(1.2, stop_on_prompt=True)
            m = re.search(r"(v\d+\.\d+(?:\.\d+)?[A-Za-z0-9._-]*)", vout)
            if m:
                self.firmware_version = m.group(1)

    def send_passive(self, cmd: str, wait_s: float = 1.5, stop_on_prompt: bool = False) -> str:
        assert self.ser is not None
        clean = cmd.strip()
        low = clean.lower()
        if any(low.startswith(bad) for bad in FORBIDDEN_PREFIXES):
            raise ValueError(f"Blocked non-passive Marauder command '{clean}' under DEV-NODE RF safety policy.")
        self.ser.reset_input_buffer()
        self.ser.write((clean + "\n").encode("ascii"))
        self.ser.flush()
        return self._read_for(wait_s, stop_on_prompt=stop_on_prompt)

    def scan_aps(self, duration_s: int = 7) -> dict[str, Any]:
        self.send_passive("stopscan", wait_s=0.8, stop_on_prompt=True)
        self.send_passive("clearlist -a", wait_s=0.6, stop_on_prompt=True)
        self.send_passive("clearlist -c", wait_s=0.6, stop_on_prompt=True)
        # Marauder v1.21+ uses `scanall` for combined passive AP + Station discovery
        stream_out = self.send_passive("scanall", wait_s=float(max(4, duration_s)), stop_on_prompt=False)
        self.send_passive("stopscan", wait_s=1.0, stop_on_prompt=True)
        list_out = self.send_passive("list -a", wait_s=2.2, stop_on_prompt=True)
        sta_out = self.send_passive("list -c", wait_s=1.8, stop_on_prompt=True)

        aps: list[dict[str, Any]] = []
        seen: set[str] = set()

        for raw_ln in list_out.splitlines():
            ln = raw_ln.strip()
            m_list = re.match(r"^\[(\d+)\]\s*\[CH:\s*(\d+)\]\s+(.+?)(?:\s+(-?\d+))?$", ln)
            if m_list:
                idx = int(m_list.group(1))
                ch = int(m_list.group(2))
                ssid = m_list.group(3).strip()
                rssi = int(m_list.group(4)) if m_list.group(4) else None
                key = f"{idx}:{ch}:{ssid}"
                if key not in seen:
                    seen.add(key)
                    aps.append({"index": idx, "channel": ch, "ssid": ssid, "rssi_dbm": rssi})

        # Also extract BSSIDs from live scanall stream lines: `-49 Ch: 6 <bssid> ESSID: <ssid> ...`
        bssid_by_ssid: dict[str, str] = {}
        for raw_ln in stream_out.splitlines():
            m_live = re.search(
                r"(-?\d+)\s+Ch:\s*(\d+)\s+([0-9a-fA-F:]{17})\s+ESSID:\s*(.+?)(?:\s+[0-9A-Fa-f]{2}\s+[0-9A-Fa-f]{2})?$",
                raw_ln.strip(),
            )
            if m_live:
                bssid = m_live.group(3).upper()
                essid = m_live.group(4).strip()
                bssid_by_ssid[essid] = bssid
                if not aps and bssid not in seen:
                    seen.add(bssid)
                    aps.append(
                        {
                            "bssid": bssid,
                            "channel": int(m_live.group(2)),
                            "ssid": essid,
                            "rssi_dbm": int(m_live.group(1)),
                        }
                    )

        for ap in aps:
            if "bssid" not in ap and ap["ssid"] in bssid_by_ssid:
                ap["bssid"] = bssid_by_ssid[ap["ssid"]]

        # Parse associated station count (anonymized OUI prefixes only)
        station_ouis: dict[str, int] = {}
        station_count = 0
        for raw_ln in sta_out.splitlines():
            m_sta = re.match(r"^\s*\[(\d+)\]\s+([0-9a-fA-F:]{17})$", raw_ln)
            if m_sta:
                mac = m_sta.group(2).upper()
                # Skip multicast/broadcast addresses (01:00:5E, 33:33:00, FF:FF:FF)
                if not mac.startswith(("01:00:5E", "33:33:", "FF:FF:FF")):
                    station_count += 1
                    oui = mac[:8]
                    station_ouis[oui] = station_ouis.get(oui, 0) + 1

        aps.sort(key=lambda x: x.get("rssi_dbm") if x.get("rssi_dbm") is not None else -127, reverse=True)
        return {
            "ok": True,
            "device": "ESP32-CYD-Marauder",
            "port": self.port,
            "firmware": self.firmware_version,
            "mode": "passive-scanall",
            "duration_secs": duration_s,
            "ap_count": len(aps),
            "station_count": station_count,
            "station_ouis": station_ouis,
            "aps": aps,
        }

    def sniff_mode(self, marauder_cmd: str, label: str, duration_s: int = 7) -> dict[str, Any]:
        self.send_passive("stopscan", wait_s=0.8, stop_on_prompt=True)
        stream_out = self.send_passive(marauder_cmd, wait_s=float(max(3, duration_s)), stop_on_prompt=False)
        self.send_passive("stopscan", wait_s=1.0, stop_on_prompt=True)

        events = [
            ln.strip()
            for ln in stream_out.splitlines()
            if ln.strip() and not ln.strip().startswith(("#", ">", "Starting", "Stopping"))
        ]
        return {
            "ok": True,
            "device": "ESP32-CYD-Marauder",
            "port": self.port,
            "firmware": self.firmware_version,
            "mode": f"passive-{label}",
            "duration_secs": duration_s,
            "event_count": len(events),
            "events": events[:80],
        }


def quick_cyd_sweep(duration_s: int = 5) -> dict[str, Any]:
    port = detect_cyd_port()
    if not port:
        return {"available": False, "note": "ESP32 CYD Marauder (/dev/ttyUSB0) not attached."}
    try:
        with MarauderCYD(port=port) as cyd:
            res = cyd.scan_aps(duration_s=duration_s)
            res["available"] = True
            return res
    except Exception as exc:
        return {"available": True, "port": port, "ok": False, "error": str(exc)}


def main() -> int:
    p = argparse.ArgumentParser(
        prog="devnode-marauder",
        description="Passive Receive-Only Scanner & Console for ESP32 CYD running Marauder.",
    )
    p.add_argument("--port", default=None, help="Serial port (auto-detects /dev/ttyUSB0)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show CYD Marauder connection & firmware version")

    p_ap = sub.add_parser("scan-ap", help="Run Wi-Fi AP scan on CYD Marauder & list discovered APs")
    p_ap.add_argument("--duration", type=int, default=7)

    p_pr = sub.add_parser("sniff-probes", help="Passively sniff 802.11 client probe requests on CYD")
    p_pr.add_argument("--duration", type=int, default=7)

    p_bc = sub.add_parser("sniff-beacons", help="Passively sniff 802.11 AP beacons on CYD")
    p_bc.add_argument("--duration", type=int, default=7)

    p_bt = sub.add_parser("sniff-bt", help="Passively sniff Bluetooth / BLE / trackers on CYD")
    p_bt.add_argument("--duration", type=int, default=7)
    p_bt.add_argument(
        "--target",
        choices=["all", "airtag", "ibeacon", "flipper", "flock", "meta"],
        default="all",
        help="Optional BLE tracker filter supported by Marauder v1.21+",
    )

    p_da = sub.add_parser("sniff-deauth", help="Passively watch for 802.11 deauth attacks on CYD")
    p_da.add_argument("--duration", type=int, default=7)

    p_sk = sub.add_parser("sniff-skimmers", help="Passively scan for Bluetooth card skimmers on CYD")
    p_sk.add_argument("--duration", type=int, default=7)

    p_dr = sub.add_parser("remoteid", help="Passively scan for FAA Drone RemoteID beacons on CYD")
    p_dr.add_argument("--duration", type=int, default=8)

    sub.add_parser("console", help="Open interactive 115200 serial console (no-reset) to CYD Marauder")

    args = p.parse_args()
    port = args.port or detect_cyd_port()

    if args.cmd == "console":
        if not port:
            print("ESP32 CYD Marauder not found on /dev/ttyUSB*.", file=sys.stderr)
            return 1
        clear_hupcl(port)
        picocom = shutil.which("picocom")
        if picocom:
            return subprocess.call([picocom, "-b", "115200", "--noreset", "--nolock", port])
        minicom = shutil.which("minicom")
        if minicom:
            return subprocess.call([minicom, "-b", "115200", "-D", port])
        print("Install picocom or minicom for interactive console.", file=sys.stderr)
        return 1

    with MarauderCYD(port=port) as cyd:
        if args.cmd == "status":
            print(
                json.dumps(
                    {
                        "ok": True,
                        "device": "ESP32-CYD-Marauder (ESP32-2432S028R / ESP32-D0WD-V3)",
                        "port": cyd.port,
                        "firmware": cyd.firmware_version,
                        "policy": "passive-receive-only",
                        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                    },
                    indent=2,
                )
            )
        elif args.cmd == "scan-ap":
            print(json.dumps(cyd.scan_aps(duration_s=args.duration), indent=2))
        elif args.cmd == "sniff-probes":
            print(json.dumps(cyd.sniff_mode("sniffprobe", "sniffprobe", duration_s=args.duration), indent=2))
        elif args.cmd == "sniff-beacons":
            print(json.dumps(cyd.sniff_mode("sniffbeacon", "sniffbeacon", duration_s=args.duration), indent=2))
        elif args.cmd == "sniff-bt":
            bt_cmd = "sniffbt" if args.target == "all" else f"sniffbt -t {args.target}"
            print(json.dumps(cyd.sniff_mode(bt_cmd, f"sniffbt-{args.target}", duration_s=args.duration), indent=2))
        elif args.cmd == "sniff-deauth":
            print(json.dumps(cyd.sniff_mode("sniffdeauth", "sniffdeauth", duration_s=args.duration), indent=2))
        elif args.cmd == "sniff-skimmers":
            print(json.dumps(cyd.sniff_mode("sniffskim", "sniffskim", duration_s=args.duration), indent=2))
        elif args.cmd == "remoteid":
            res = cyd.sniff_mode("remoteid scan", "remoteid", duration_s=args.duration)
            res["remoteid_list"] = cyd.send_passive("remoteid list", wait_s=1.5, stop_on_prompt=True).strip()
            print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
