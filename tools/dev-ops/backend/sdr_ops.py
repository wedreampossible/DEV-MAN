#!/usr/bin/env python3
"""DEV-NODE RTL-SDR Blog V4 Multi-Mission Controller v2.1 (devnode-sdr).

Features:
- Exclusive Process Arbiter (`sdr-arbiter.lock`): switching between FM Radio, NOAA Weather,
  Airband ATC, 1090 MHz Live Airplane Radar (readsb + rtl_adsb), 315/433/915 MHz Sensor
  Decoder (rtl_433), APRS, Spectrum Sweep, or Pro SDR Apps (SDR++, GQRX, SatDump, CubicSDR)
  ALWAYS stops any previous SDR holder cleanly and verifies `/dev/bus/usb/...` is free first
  (zero `usb_claim_interface error -6` / device busy errors).
- PipeWire / PulseAudio sink detection (`wpctl` / `pactl`) + live visual RMS signal meter
  (`sdr-audio-level.json`) updated every 0.3s so users see signal strength even if speakers
  are muted or HDMI monitor has no speakers.
- Built-in self-contained 1090 MHz Live Airplane Radar (`rtl_adsb -> Beast PTY -> readsb`)
  that works both on DEV-NODE and inside portable Kubuntu x86_64 AppImages.
- Continuous live `rtl_433` weather/TPMS/ISM sensor streaming + quick snapshot mode.

Strictly receive-only (RTL-SDR Blog V4 is a physical RX-only SDR).
"""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import pty
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time
import tty
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

HOME = Path.home()
STATE_DIR = HOME / ".local" / "state" / "dev-node"
ARBITER_LOCK = STATE_DIR / "sdr-arbiter.lock"
ACTIVE_LOCK = STATE_DIR / "sdr-active.json"
AUDIO_LEVEL_FILE = STATE_DIR / "sdr-audio-level.json"
ADSB_STATE_FILE = STATE_DIR / "sdr-adsb-live.json"
ADSB_DIR = STATE_DIR / "adsb-live"
SENSORS_LIVE_FILE = STATE_DIR / "sdr-sensors-live.jsonl"
BIAST_STATE = STATE_DIR / "rtlsdr-biast.json"
SPECTRUM_CACHE = STATE_DIR / "sdr-last-spectrum.json"

SDR_HOLDER_COMMS = {
    "rtl_fm",
    "rtl_power",
    "rtl_adsb",
    "rtl_433",
    "rtl_tcp",
    "rtl_sdr",
    "rtl_test",
    "readsb",
    "multimon-ng",
    "gqrx",
    "sdrpp",
    "satdump-ui",
    "satdump",
    "CubicSDR",
    "cubicsdr",
}

RADIO_PRESETS: dict[str, dict[str, Any]] = {
    "fm-92.5": {"label": "FM Radio 92.5 MHz", "freq_mhz": 92.500, "mode": "wbfm", "squelch": 0, "group": "fm"},
    "fm-93.3": {"label": "FM Radio 93.3 MHz", "freq_mhz": 93.300, "mode": "wbfm", "squelch": 0, "group": "fm"},
    "fm-96.5": {"label": "FM Radio 96.5 MHz", "freq_mhz": 96.500, "mode": "wbfm", "squelch": 0, "group": "fm"},
    "fm-99.9": {"label": "FM Radio 99.9 MHz", "freq_mhz": 99.900, "mode": "wbfm", "squelch": 0, "group": "fm"},
    "fm-101.5": {"label": "FM Radio 101.5 MHz", "freq_mhz": 101.500, "mode": "wbfm", "squelch": 0, "group": "fm"},
    "noaa-1": {"label": "NOAA Weather Ch 1 (162.400 MHz)", "freq_mhz": 162.400, "mode": "nfm", "squelch": 0, "group": "noaa"},
    "noaa-2": {"label": "NOAA Weather Ch 2 (162.425 MHz)", "freq_mhz": 162.425, "mode": "nfm", "squelch": 0, "group": "noaa"},
    "noaa-3": {"label": "NOAA Weather Ch 3 (162.450 MHz)", "freq_mhz": 162.450, "mode": "nfm", "squelch": 0, "group": "noaa"},
    "noaa-4": {"label": "NOAA Weather Ch 4 (162.475 MHz)", "freq_mhz": 162.475, "mode": "nfm", "squelch": 0, "group": "noaa"},
    "noaa-5": {"label": "NOAA Weather Ch 5 (162.500 MHz)", "freq_mhz": 162.500, "mode": "nfm", "squelch": 0, "group": "noaa"},
    "noaa-6": {"label": "NOAA Weather Ch 6 (162.525 MHz)", "freq_mhz": 162.525, "mode": "nfm", "squelch": 0, "group": "noaa"},
    "noaa-7": {"label": "NOAA Weather Ch 7 (162.550 MHz)", "freq_mhz": 162.550, "mode": "nfm", "squelch": 0, "group": "noaa"},
    "air-tower": {"label": "Airport Tower / Approach (119.100 MHz AM)", "freq_mhz": 119.100, "mode": "am", "squelch": 15, "group": "air"},
    "air-guard": {"label": "Aviation Guard (121.500 MHz AM)", "freq_mhz": 121.500, "mode": "am", "squelch": 15, "group": "air"},
    "air-unicom": {"label": "Local Airport UNICOM (122.800 MHz AM)", "freq_mhz": 122.800, "mode": "am", "squelch": 15, "group": "air"},
    "iss-voice": {"label": "ISS Space Station Voice (145.800 MHz NFM)", "freq_mhz": 145.800, "mode": "nfm", "squelch": 8, "group": "space"},
    "ham-2m-call": {"label": "2m Amateur Simplex (146.520 MHz NFM)", "freq_mhz": 146.520, "mode": "nfm", "squelch": 10, "group": "ham"},
    "hf-wwv-10": {"label": "WWV Atomic Clock (10.000 MHz AM)", "freq_mhz": 10.000, "mode": "am", "squelch": 0, "group": "hf"},
    "hf-wwv-15": {"label": "WWV Atomic Clock (15.000 MHz AM)", "freq_mhz": 15.000, "mode": "am", "squelch": 0, "group": "hf"},
}

GUI_APPS: dict[str, dict[str, Any]] = {
    "sdrpp": {
        "title": "SDR++ (Wideband Waterfall & Multi-Radio)",
        "cmd": ["/usr/local/bin/sdrpp"],
        "uses_sdr": True,
    },
    "gqrx": {
        "title": "GQRX (Classic Live Waterfall Radio)",
        "cmd": ["/usr/bin/gqrx"],
        "uses_sdr": True,
    },
    "satdump": {
        "title": "SatDump (Live Weather Satellites)",
        "cmd": ["/usr/bin/satdump-ui"],
        "uses_sdr": True,
    },
    "cubicsdr": {
        "title": "CubicSDR (Multi-VFO Waterfall)",
        "cmd": ["/usr/bin/CubicSDR"],
        "uses_sdr": True,
    },
    "inspectrum": {
        "title": "Inspectrum (Recorded Signal Inspector)",
        "cmd": ["/usr/bin/inspectrum"],
        "uses_sdr": False,
    },
    "gpredict": {
        "title": "Gpredict (Satellite Pass Tracker)",
        "cmd": ["/usr/bin/gpredict"],
        "uses_sdr": False,
    },
    "sky-station": {
        "title": "Sky Station (1090 MHz ADS-B Map)",
        "cmd": ["/usr/bin/python3", "/opt/dev-node/sky-station/sky-station.py"],
        "uses_sdr": True,
    },
    "wireshark-wlan1": {
        "title": "Wireshark (2.4 GHz Wi-Fi Monitor)",
        "cmd": ["sg", "wireshark", "-c", "wireshark -i wlan1 -k"],
        "uses_sdr": False,
    },
}


# Inline lightweight RMS audio-level meter + player tee script
_AUDIO_TEE_SCRIPT = r"""
import array, json, math, os, signal, subprocess, sys, time
from pathlib import Path

rate = int(sys.argv[1])
level_path = Path(sys.argv[2])
player_cmd = sys.argv[3:]

proc = subprocess.Popen(player_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
buf_in = sys.stdin.buffer
last_write = 0.0
running = True

def _stop(*_args):
    global running
    running = False

signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)

try:
    chunk_bytes = max(1024, (rate // 10) * 2)
    while running:
        data = buf_in.read(chunk_bytes)
        if not data:
            break
        if proc.stdin:
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
            except BrokenPipeError:
                pass
        now = time.monotonic()
        if now - last_write >= 0.28 and len(data) >= 4:
            last_write = now
            usable = len(data) - (len(data) % 2)
            samples = array.array("h")
            samples.frombytes(data[:usable])
            if samples:
                sq = sum(s * s for s in samples[::4]) / max(1, len(samples[::4]))
                rms = math.sqrt(sq)
                db = 20.0 * math.log10(max(1.0, rms) / 32768.0)
                pct = max(0, min(100, int(round((db + 55.0) * (100.0 / 50.0)))))
                peak = max(abs(s) for s in samples[::4])
                tmp = level_path.with_suffix(".tmp")
                tmp.write_text(json.dumps({
                    "updated_at": time.time(),
                    "rms_db": round(db, 1),
                    "level_pct": pct,
                    "peak": peak,
                    "playing": proc.poll() is None,
                }))
                tmp.replace(level_path)
finally:
    try:
        if proc.stdin:
            proc.stdin.close()
        proc.terminate()
        proc.wait(timeout=1.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
"""


# Inline self-contained rtl_adsb -> Beast PTY -> readsb live radar daemon
_ADSB_DAEMON_SCRIPT = r"""
import json, os, pty, shutil, signal, subprocess, sys, time, tty
from pathlib import Path

out_dir = Path(sys.argv[1])
state_file = Path(sys.argv[2])
rtl_adsb = sys.argv[3]
readsb = sys.argv[4]
out_dir.mkdir(parents=True, exist_ok=True)
for old in out_dir.glob("*.json"):
    try:
        old.unlink()
    except OSError:
        pass

running = True
children = []
slave_fd = None
master_fd = None

def _stop(*_a):
    global running
    running = False

signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)

def write_status(frames_total, fps, status_text, error=""):
    tmp = state_file.with_suffix(".tmp")
    tmp.write_text(json.dumps({
        "running": running and not error,
        "updated_at": time.time(),
        "frames_total": frames_total,
        "frames_per_sec": round(fps, 1),
        "status": status_text,
        "error": error,
        "aircraft_json": str(out_dir / "aircraft.json"),
        "stats_json": str(out_dir / "stats.json"),
    }))
    tmp.replace(state_file)

try:
    master_fd, slave_fd = pty.openpty()
    tty.setraw(slave_fd)
    readsb_log = open(out_dir / "readsb.log", "wb")
    p_readsb = subprocess.Popen(
        [readsb, "--device-type", "modesbeast", "--beast-serial", os.ttyname(slave_fd),
         "--quiet", "--write-json", str(out_dir), "--write-json-every", "1"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=readsb_log,
    )
    children.append(p_readsb)

    p_rtl = subprocess.Popen(
        [rtl_adsb, "-d", "0", "-S", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=readsb_log,
    )
    children.append(p_rtl)

    write_status(0, 0.0, "Listening on 1090 MHz for overhead airplanes...")
    frames = 0
    win_frames = 0
    win_start = time.monotonic()
    last_flush = win_start

    assert p_rtl.stdout is not None
    while running:
        if p_rtl.poll() is not None:
            log_tail = (out_dir / "readsb.log").read_text(errors="replace")[-300:]
            write_status(frames, 0.0, "Stopped", f"rtl_adsb exited ({p_rtl.returncode}): {log_tail.strip()}")
            break
        line = p_rtl.stdout.readline()
        if not line:
            time.sleep(0.05)
            continue
        s = line.strip()
        if len(s) in (16, 30) and s.startswith(b"*") and s.endswith(b";"):
            try:
                frame = bytes.fromhex(s[1:-1].decode("ascii"))
            except ValueError:
                continue
            if len(frame) in (7, 14):
                kind = b"2" if len(frame) == 7 else b"3"
                ticks = time.monotonic_ns() * 12 // 1000 % (1 << 48)
                payload = ticks.to_bytes(6, "big") + b"\x01" + frame
                os.write(master_fd, b"\x1a" + kind + payload.replace(b"\x1a", b"\x1a\x1a"))
                frames += 1
                win_frames += 1

        now = time.monotonic()
        if now - last_flush >= 1.0:
            fps = win_frames / max(0.1, now - win_start)
            write_status(frames, fps, f"Live 1090 MHz Radar ({frames} packets decoded)")
            win_frames = 0
            win_start = now
            last_flush = now
finally:
    running = False
    for c in children:
        try:
            if c.poll() is None:
                c.terminate()
        except Exception:
            pass
    for c in children:
        try:
            c.wait(timeout=1.2)
        except Exception:
            try:
                c.kill()
            except Exception:
                pass
    for fd in (master_fd, slave_fd):
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    write_status(0, 0.0, "Stopped")
"""


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@contextmanager
def sdr_arbiter_lock(timeout_s: float = 8.0) -> Iterator[None]:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = ARBITER_LOCK.open("a+", encoding="utf-8")
    deadline = time.monotonic() + max(1.0, timeout_s)
    acquired = False
    try:
        while time.monotonic() < deadline:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except BlockingIOError:
                time.sleep(0.1)
        yield
    finally:
        if acquired:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()


def which_prefer_local(name: str) -> str | None:
    local = Path("/usr/local/bin") / name
    if local.is_file() and os.access(local, os.X_OK):
        return str(local)
    return shutil.which(name)


def find_usb_holder(dev_node: Path) -> dict[str, Any] | None:
    if not dev_node.exists():
        return None
    for proc in Path("/proc").glob("[0-9]*"):
        fd_dir = proc / "fd"
        try:
            for fd in fd_dir.iterdir():
                try:
                    if Path(os.readlink(fd)) == dev_node:
                        pid = int(proc.name)
                        comm = (proc / "comm").read_text().strip()
                        cmdline = (
                            (proc / "cmdline")
                            .read_bytes()
                            .replace(b"\x00", b" ")
                            .decode("utf-8", errors="ignore")
                            .strip()
                        )
                        return {"pid": pid, "comm": comm, "cmdline": cmdline[:160]}
                except OSError:
                    continue
        except OSError:
            continue
    return None


def find_rtlsdr_usb() -> dict[str, Any]:
    usb_root = Path("/sys/bus/usb/devices")
    devices: list[dict[str, Any]] = []
    for entry in sorted(usb_root.glob("*")):
        vid_f = entry / "idVendor"
        pid_f = entry / "idProduct"
        if not (vid_f.is_file() and pid_f.is_file()):
            continue
        try:
            vid = vid_f.read_text().strip().lower()
            pid = pid_f.read_text().strip().lower()
            if (vid, pid) not in (("0bda", "2838"), ("0bda", "2832")):
                continue
            bus = int((entry / "busnum").read_text().strip())
            dev = int((entry / "devnum").read_text().strip())
            mfg = (entry / "manufacturer").read_text().strip() if (entry / "manufacturer").is_file() else "Realtek"
            prod = (entry / "product").read_text().strip() if (entry / "product").is_file() else "RTL2838"
            serial = (entry / "serial").read_text().strip() if (entry / "serial").is_file() else ""
            dev_node = Path(f"/dev/bus/usb/{bus:03d}/{dev:03d}")
            holder = find_usb_holder(dev_node)
            is_v4 = "v4" in prod.lower() or "rtlsdrblog" in mfg.lower()
            devices.append(
                {
                    "usb_path": entry.name,
                    "vid_pid": f"{vid}:{pid}",
                    "manufacturer": mfg,
                    "product": prod,
                    "serial": serial,
                    "dev_node": str(dev_node),
                    "readable_writable": os.access(dev_node, os.R_OK | os.W_OK),
                    "is_blog_v4": is_v4,
                    "tuner": "Rafael Micro R828D (HF/VHF/UHF + 28.8 MHz Upconverter)" if is_v4 else "RTL2832U",
                    "freq_range": "500 kHz – 1,766 MHz" if is_v4 else "24 MHz – 1,766 MHz",
                    "busy_by": holder,
                }
            )
        except Exception:
            continue
    return {
        "detected": len(devices) > 0,
        "count": len(devices),
        "primary": devices[0] if devices else None,
        "devices": devices,
    }


def get_audio_output_status() -> dict[str, Any]:
    """Inspect active PipeWire/PulseAudio sink without blocking."""
    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    wpctl = shutil.which("wpctl")
    if wpctl:
        try:
            proc = subprocess.run([wpctl, "status"], capture_output=True, text=True, timeout=2.0, env=env, check=False)
            in_sinks = False
            for ln in proc.stdout.splitlines():
                if "Sinks:" in ln:
                    in_sinks = True
                    continue
                if in_sinks:
                    if "Sources:" in ln or "Filters:" in ln or "Video" in ln:
                        break
                    if "*" in ln:
                        m = re.search(r"\*\s+\d+\.\s+(.+?)\s+\[vol:\s*([0-9.]+)(?:\s+(MUTED))?\]", ln)
                        if m:
                            name = m.group(1).strip()
                            vol = int(round(float(m.group(2)) * 100))
                            muted = bool(m.group(3))
                            hdmi_note = (
                                " (HDMI monitor — connect headphones or Bluetooth speaker if your monitor has no speakers)"
                                if "hdmi" in name.lower()
                                else ""
                            )
                            return {
                                "ok": True,
                                "backend": "PipeWire",
                                "sink_name": name,
                                "volume_pct": vol,
                                "muted": muted,
                                "summary": f"{name} · {vol}%{' (MUTED)' if muted else ''}{hdmi_note}",
                            }
        except Exception:
            pass

    pactl = shutil.which("pactl")
    if pactl:
        try:
            proc = subprocess.run([pactl, "info"], capture_output=True, text=True, timeout=2.0, env=env, check=False)
            for ln in proc.stdout.splitlines():
                if ln.startswith("Default Sink:"):
                    sink = ln.split(":", 1)[1].strip()
                    return {
                        "ok": True,
                        "backend": "PulseAudio/PipeWire",
                        "sink_name": sink,
                        "volume_pct": 100,
                        "muted": False,
                        "summary": f"Audio Output: {sink}",
                    }
        except Exception:
            pass

    return {
        "ok": False,
        "backend": "ALSA",
        "sink_name": "Default Audio",
        "volume_pct": 100,
        "muted": False,
        "summary": "Default audio output (visual signal meter active even if speakers are muted)",
    }


def read_biast_state() -> bool:
    if BIAST_STATE.is_file():
        try:
            return bool(json.loads(BIAST_STATE.read_text()).get("enabled", False))
        except Exception:
            return False
    return False


def read_active_job() -> dict[str, Any] | None:
    if not ACTIVE_LOCK.is_file():
        return None
    try:
        data = json.loads(ACTIVE_LOCK.read_text())
        pid = int(data.get("pid") or 0)
        if pid > 0 and Path(f"/proc/{pid}").exists():
            # Make sure it isn't a zombie
            stat_txt = (Path(f"/proc/{pid}") / "stat").read_text(errors="ignore")
            if ") Z " not in stat_txt:
                return data
    except Exception:
        pass
    return None


def read_active_audio() -> dict[str, Any] | None:
    job = read_active_job()
    if job and job.get("kind") in (None, "audio"):
        return job
    return None


def read_audio_level() -> dict[str, Any]:
    if AUDIO_LEVEL_FILE.is_file():
        try:
            data = json.loads(AUDIO_LEVEL_FILE.read_text())
            if time.time() - float(data.get("updated_at", 0)) < 3.0:
                return data
        except Exception:
            pass
    return {"rms_db": -60.0, "level_pct": 0, "playing": False}


def _kill_pid_or_pgid(pid: int, pgid: int, sig: int) -> bool:
    killed = False
    if pgid > 1 and pgid != os.getpgrp():
        try:
            os.killpg(pgid, sig)
            killed = True
        except ProcessLookupError:
            pass
    if pid > 1 and pid != os.getpid():
        try:
            os.kill(pid, sig)
            killed = True
        except ProcessLookupError:
            pass
    return killed


def release_background_sdr(reset_biast_if_unused: bool = False) -> dict[str, Any]:
    """Exclusive SDR Arbiter: cleanly stop EVERY active SDR audio/ADS-B/sensor/pro-app holder
    and wait until the RTL-SDR Blog V4 USB handle is completely released."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    stopped: list[int] = []
    my_uid = os.getuid()
    my_pid = os.getpid()

    with sdr_arbiter_lock(timeout_s=6.0):
        # 1. Stop currently registered managed SDR process group
        if ACTIVE_LOCK.is_file():
            try:
                data = json.loads(ACTIVE_LOCK.read_text())
                pgid = int(data.get("pgid") or 0)
                pid = int(data.get("pid") or 0)
                if _kill_pid_or_pgid(pid, pgid, signal.SIGTERM):
                    stopped.append(pid or pgid)
            except Exception:
                pass
            ACTIVE_LOCK.unlink(missing_ok=True)

        # 2. Terminate any stray user-owned RTL-SDR/audio/decoder processes
        for proc in Path("/proc").glob("[0-9]*"):
            try:
                if proc.stat().st_uid != my_uid:
                    continue
                pid = int(proc.name)
                if pid == my_pid:
                    continue
                comm = (proc / "comm").read_text().strip()
                cmdline = (proc / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
                if comm in SDR_HOLDER_COMMS or (
                    comm in ("play", "sox", "pw-play") and ("-r " in cmdline or "--rate" in cmdline)
                ) or (
                    comm.startswith("python") and ("_AUDIO_TEE" in cmdline or "sdr-audio-level.json" in cmdline or "sdr-adsb-live.json" in cmdline)
                ):
                    os.kill(pid, signal.SIGTERM)
                    stopped.append(pid)
            except Exception:
                continue

        # 3. Verify the physical USB device node is genuinely released (escalate to SIGKILL if needed)
        usb = find_rtlsdr_usb()
        dev_node = Path(usb["primary"]["dev_node"]) if usb.get("primary") else None
        if dev_node:
            deadline = time.monotonic() + 2.5
            escalated = False
            while time.monotonic() < deadline:
                holder = find_usb_holder(dev_node)
                if not holder:
                    break
                hpid = int(holder["pid"])
                if hpid != my_pid:
                    try:
                        os.kill(hpid, signal.SIGKILL if escalated else signal.SIGTERM)
                        stopped.append(hpid)
                    except ProcessLookupError:
                        pass
                if time.monotonic() > deadline - 1.2:
                    escalated = True
                time.sleep(0.15)
        elif stopped:
            time.sleep(0.3)

        # Clear transient live meter / adsb status flags
        AUDIO_LEVEL_FILE.unlink(missing_ok=True)
        if ADSB_STATE_FILE.is_file():
            try:
                st = json.loads(ADSB_STATE_FILE.read_text())
                st["running"] = False
                st["status"] = "Stopped"
                ADSB_STATE_FILE.write_text(json.dumps(st))
            except Exception:
                pass

        # Optionally ensure 4.5V Bias-Tee is safely OFF if not explicitly enabled
        if reset_biast_if_unused and not read_biast_state():
            biast_bin = which_prefer_local("rtl_biast")
            if biast_bin and dev_node and not find_usb_holder(dev_node):
                try:
                    subprocess.run([biast_bin, "-b", "0"], capture_output=True, timeout=3, check=False)
                except Exception:
                    pass

    return {"released": True, "stopped_pids": sorted(set(stopped))}


def get_status() -> dict[str, Any]:
    usb = find_rtlsdr_usb()
    active_job = read_active_job()
    active_audio = active_job if (active_job and active_job.get("kind") in (None, "audio")) else None
    tools = {
        "rtl_fm": which_prefer_local("rtl_fm"),
        "rtl_sdr": which_prefer_local("rtl_sdr"),
        "rtl_power": which_prefer_local("rtl_power"),
        "rtl_adsb": which_prefer_local("rtl_adsb"),
        "rtl_test": which_prefer_local("rtl_test"),
        "rtl_biast": which_prefer_local("rtl_biast"),
        "rtl_tcp": which_prefer_local("rtl_tcp"),
        "rtl_433": shutil.which("rtl_433"),
        "readsb": shutil.which("readsb"),
        "sdrpp": which_prefer_local("sdrpp"),
        "gqrx": shutil.which("gqrx"),
        "cubicsdr": shutil.which("CubicSDR") or shutil.which("cubicsdr"),
        "satdump_ui": shutil.which("satdump-ui"),
        "gpredict": shutil.which("gpredict"),
        "multimon_ng": shutil.which("multimon-ng"),
        "inspectrum": shutil.which("inspectrum"),
        "pw_play": shutil.which("pw-play"),
        "play": shutil.which("play"),
    }
    return {
        "checked_at": utc_iso(),
        "rtlsdr": usb,
        "bias_tee_enabled": read_biast_state(),
        "active_job": active_job,
        "active_audio": active_audio,
        "audio_level": read_audio_level(),
        "audio_output": get_audio_output_status(),
        "presets": RADIO_PRESETS,
        "tools": tools,
    }


def _build_player_cmd(rate_hz: int) -> list[str]:
    pw_play = shutil.which("pw-play")
    if pw_play:
        return [pw_play, "--raw", "--format", "s16", "--rate", str(rate_hz), "--channels", "1", "-"]
    play_bin = shutil.which("play")
    if play_bin:
        return [play_bin, "-q", "-r", str(rate_hz), "-t", "raw", "-e", "s", "-b", "16", "-c", "1", "-V1", "-"]
    aplay = shutil.which("aplay")
    if aplay:
        return [aplay, "-q", "-f", "S16_LE", "-r", str(rate_hz), "-c", "1", "-t", "raw", "-"]
    return []


def start_live_audio(
    freq_mhz: float,
    mode: str = "wbfm",
    squelch: int = 0,
    gain: str = "auto",
    label: str = "",
) -> dict[str, Any]:
    usb = find_rtlsdr_usb()
    if not usb["detected"]:
        return {"ok": False, "error": "RTL-SDR Blog V4 is not plugged into USB."}

    release_background_sdr()
    rtl_fm = which_prefer_local("rtl_fm")
    if not rtl_fm:
        return {"ok": False, "error": "rtl_fm binary is not installed."}

    mode_l = mode.lower()
    freq_hz = int(round(freq_mhz * 1_000_000))
    if not (500_000 <= freq_hz <= 1_766_000_000):
        return {"ok": False, "error": f"{freq_mhz:.3f} MHz is outside the RTL-SDR Blog V4 range (0.5 – 1766 MHz)."}

    if mode_l == "wbfm":
        rtl_args = [rtl_fm, "-M", "wbfm", "-f", str(freq_hz), "-E", "deemp"]
        rate_hz = 32000
    elif mode_l == "am":
        rtl_args = [rtl_fm, "-M", "am", "-f", str(freq_hz), "-s", "24000", "-r", "24000"]
        rate_hz = 24000
    elif mode_l in ("usb", "lsb"):
        rtl_args = [rtl_fm, "-M", mode_l, "-f", str(freq_hz), "-s", "16000", "-r", "16000"]
        rate_hz = 16000
    else:
        mode_l = "nfm"
        rtl_args = [rtl_fm, "-M", "fm", "-f", str(freq_hz), "-s", "24000", "-r", "24000"]
        rate_hz = 24000

    if squelch > 0:
        rtl_args.extend(["-l", str(squelch)])
    if gain and gain != "auto":
        rtl_args.extend(["-g", str(gain)])

    player_cmd = _build_player_cmd(rate_hz)
    if not player_cmd:
        return {"ok": False, "error": "No Linux audio player (pw-play / play / aplay) found."}

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    log_path = STATE_DIR / "sdr-audio.log"
    tee_py = STATE_DIR / "sdr_audio_tee.py"
    tee_py.write_text(_AUDIO_TEE_SCRIPT, encoding="utf-8")

    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")

    # Start rtl_fm | python3 sdr_audio_tee.py (inside its own process group so Stop kills everything cleanly)
    import shlex

    rtl_str = " ".join(shlex.quote(a) for a in rtl_args)
    tee_args = [sys.executable, str(tee_py), str(rate_hz), str(AUDIO_LEVEL_FILE), *player_cmd]
    tee_str = " ".join(shlex.quote(a) for a in tee_args)
    shell_cmd = f"{rtl_str} 2>{shlex.quote(str(log_path))} | {tee_str}"

    proc = subprocess.Popen(
        ["/bin/bash", "-c", shell_cmd],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
    )
    time.sleep(0.95)
    if proc.poll() is not None:
        err_tail = log_path.read_text(errors="replace")[-350:] if log_path.is_file() else "exited immediately"
        return {"ok": False, "error": f"Radio tuner stopped unexpectedly ({proc.returncode}): {err_tail.strip()}"}

    audio_out = get_audio_output_status()
    info = {
        "ok": True,
        "kind": "audio",
        "pid": proc.pid,
        "pgid": os.getpgid(proc.pid),
        "freq_mhz": round(freq_mhz, 4),
        "mode": mode_l,
        "squelch": squelch,
        "gain": gain,
        "label": label or f"{freq_mhz:.3f} MHz ({mode_l.upper()})",
        "audio_output": audio_out["summary"],
        "started_at": utc_iso(),
    }
    ACTIVE_LOCK.write_text(json.dumps(info, indent=2))
    return info


def scan_best_noaa_and_play() -> dict[str, Any]:
    """Quickly scan the 7 US NOAA Weather Radio frequencies (162.400-162.550 MHz) and tune the strongest."""
    sw = run_spectrum_sweep(start_mhz=162.38, stop_mhz=162.57, bin_hz="12k")
    noaa_freqs = [162.400, 162.425, 162.450, 162.475, 162.500, 162.525, 162.550]
    best_freq = 162.550
    best_db = -999.0
    channel_readings: list[dict[str, Any]] = []
    if sw.get("ok") and sw.get("bins"):
        bins = sw["bins"]
        for f in noaa_freqs:
            nearest = min(bins, key=lambda b: abs(float(b["freq_mhz"]) - f))
            db = float(nearest["power_db"])
            channel_readings.append({"freq_mhz": f, "power_db": round(db, 1)})
            if db > best_db:
                best_db = db
                best_freq = f
    play_res = start_live_audio(best_freq, mode="nfm", squelch=0, label=f"NOAA Weather ({best_freq:.3f} MHz)")
    play_res["noaa_scan"] = channel_readings
    play_res["best_freq_mhz"] = best_freq
    play_res["best_power_db"] = round(best_db, 1) if best_db > -900 else None
    return play_res


def start_live_adsb() -> dict[str, Any]:
    """Start continuous 1090 MHz Live Airplane Radar (rtl_adsb -> Beast PTY -> readsb)."""
    usb = find_rtlsdr_usb()
    if not usb["detected"]:
        return {"ok": False, "error": "RTL-SDR Blog V4 is not plugged into USB."}

    release_background_sdr()
    rtl_adsb = which_prefer_local("rtl_adsb")
    readsb = shutil.which("readsb")
    if not rtl_adsb or not readsb:
        return {"ok": False, "error": "rtl_adsb or readsb binary missing."}

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    ADSB_DIR.mkdir(parents=True, exist_ok=True)
    daemon_py = STATE_DIR / "sdr_adsb_daemon.py"
    daemon_py.write_text(_ADSB_DAEMON_SCRIPT, encoding="utf-8")

    proc = subprocess.Popen(
        [sys.executable, str(daemon_py), str(ADSB_DIR), str(ADSB_STATE_FILE), rtl_adsb, readsb],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    time.sleep(1.1)
    if proc.poll() is not None:
        st = read_live_adsb()
        return {"ok": False, "error": st.get("error") or "1090 MHz radar exited immediately."}

    info = {
        "ok": True,
        "kind": "adsb",
        "pid": proc.pid,
        "pgid": os.getpgid(proc.pid),
        "label": "Live Airplane Radar (1090 MHz ADS-B)",
        "started_at": utc_iso(),
    }
    ACTIVE_LOCK.write_text(json.dumps(info, indent=2))
    return info


def read_live_adsb() -> dict[str, Any]:
    """Read the latest live 1090 MHz ADS-B aircraft table and packet stats (non-blocking)."""
    job = read_active_job()
    running = bool(job and job.get("kind") == "adsb")
    meta: dict[str, Any] = {}
    if ADSB_STATE_FILE.is_file():
        try:
            meta = json.loads(ADSB_STATE_FILE.read_text())
        except Exception:
            meta = {}

    aircraft_rows: list[dict[str, Any]] = []
    ac_file = ADSB_DIR / "aircraft.json"
    if ac_file.is_file():
        try:
            raw = json.loads(ac_file.read_text())
            for a in raw.get("aircraft") or []:
                if not isinstance(a, dict) or not a.get("hex"):
                    continue
                alt = a.get("alt_baro")
                if alt == "ground":
                    alt_str = "Ground"
                elif isinstance(alt, (int, float)):
                    alt_str = f"{int(alt):,} ft"
                else:
                    alt_str = "—"
                gs = a.get("gs")
                spd_str = f"{int(round(gs))} kt" if isinstance(gs, (int, float)) else "—"
                rssi = a.get("rssi")
                rssi_str = f"{rssi:.1f} dB" if isinstance(rssi, (int, float)) else "Live"
                aircraft_rows.append(
                    {
                        "hex": str(a.get("hex", "")).upper(),
                        "flight": str(a.get("flight") or "").strip() or "(Pending Callsign)",
                        "alt_ft": alt_str,
                        "speed_kt": spd_str,
                        "messages": int(a.get("messages") or 0),
                        "rssi": rssi_str,
                        "seen_s": round(float(a.get("seen") or 0.0), 1),
                        "lat": a.get("lat"),
                        "lon": a.get("lon"),
                    }
                )
            aircraft_rows.sort(key=lambda r: (-r["messages"], r["seen_s"]))
        except Exception:
            pass

    return {
        "ok": not bool(meta.get("error")),
        "running": running,
        "status": meta.get("status") or ("Listening on 1090 MHz..." if running else "Stopped"),
        "error": meta.get("error", ""),
        "frames_total": int(meta.get("frames_total") or 0),
        "frames_per_sec": float(meta.get("frames_per_sec") or 0.0),
        "aircraft_count": len(aircraft_rows),
        "aircraft": aircraft_rows,
    }


def scan_adsb_snapshot(seconds: int = 8) -> dict[str, Any]:
    """Start 1090 MHz ADS-B for `seconds`, return snapshot, and release SDR cleanly."""
    st = start_live_adsb()
    if not st.get("ok"):
        return st
    try:
        time.sleep(max(3, seconds))
        snap = read_live_adsb()
        return snap
    finally:
        release_background_sdr()


def start_live_sensors(band_profile: str = "us") -> dict[str, Any]:
    """Start continuous background rtl_433 weather/TPMS/ISM sensor stream."""
    usb = find_rtlsdr_usb()
    if not usb["detected"]:
        return {"ok": False, "error": "RTL-SDR Blog V4 is not plugged into USB."}

    release_background_sdr()
    rtl_433 = shutil.which("rtl_433")
    if not rtl_433:
        return {"ok": False, "error": "rtl_433 is not installed."}

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    SENSORS_LIVE_FILE.write_text("", encoding="utf-8")

    cmd = [rtl_433, "-F", "json"]
    if band_profile == "us":
        cmd.extend(["-f", "433.92M", "-f", "315M", "-f", "915M", "-H", "4"])
    elif band_profile == "915":
        cmd.extend(["-f", "915M"])
    elif band_profile == "315":
        cmd.extend(["-f", "315M"])
    else:
        cmd.extend(["-f", "433.92M"])

    out_fh = SENSORS_LIVE_FILE.open("ab")
    err_fh = (STATE_DIR / "sdr-sensors.log").open("wb")
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=out_fh,
        stderr=err_fh,
        start_new_session=True,
    )
    out_fh.close()
    err_fh.close()
    time.sleep(0.9)
    if proc.poll() is not None:
        err_txt = (STATE_DIR / "sdr-sensors.log").read_text(errors="replace")[-300:]
        return {"ok": False, "error": f"rtl_433 exited ({proc.returncode}): {err_txt.strip()}"}

    info = {
        "ok": True,
        "kind": "sensors",
        "pid": proc.pid,
        "pgid": os.getpgid(proc.pid),
        "band_profile": band_profile,
        "label": f"Weather & TPMS Sensor Listener ({band_profile.upper()})",
        "started_at": utc_iso(),
    }
    ACTIVE_LOCK.write_text(json.dumps(info, indent=2))
    return info


def read_live_sensors(limit: int = 50) -> dict[str, Any]:
    job = read_active_job()
    running = bool(job and job.get("kind") == "sensors")
    events: list[dict[str, Any]] = []
    if SENSORS_LIVE_FILE.is_file():
        try:
            for ln in SENSORS_LIVE_FILE.read_text(errors="ignore").splitlines()[-limit:]:
                s = ln.strip()
                if s.startswith("{") and s.endswith("}"):
                    try:
                        events.append(json.loads(s))
                    except ValueError:
                        continue
        except Exception:
            pass
    return {"ok": True, "running": running, "decoded_count": len(events), "events": list(reversed(events))}


def set_biast(enable: bool) -> dict[str, Any]:
    release_background_sdr()
    usb = find_rtlsdr_usb()
    if not usb["detected"]:
        return {"ok": False, "error": "RTL-SDR Blog V4 not detected."}
    biast_bin = which_prefer_local("rtl_biast")
    if not biast_bin:
        return {"ok": False, "error": "rtl_biast binary not installed."}

    rc = subprocess.run([biast_bin, "-b", "1" if enable else "0"], capture_output=True, text=True, timeout=5, check=False)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    ok = rc.returncode == 0
    if ok:
        BIAST_STATE.write_text(json.dumps({"enabled": enable, "updated_at": utc_iso()}, indent=2))
    return {
        "ok": ok,
        "bias_tee_enabled": enable if ok else read_biast_state(),
        "stdout": rc.stdout.strip(),
        "stderr": rc.stderr.strip(),
    }


def scan_ism_sensors(seconds: int = 8, band_profile: str = "us") -> dict[str, Any]:
    st = start_live_sensors(band_profile=band_profile)
    if not st.get("ok"):
        return st
    try:
        time.sleep(max(3, seconds))
        res = read_live_sensors(limit=100)
        res["band_profile"] = band_profile
        res["duration_secs"] = seconds
        res["note"] = (
            f"Decoded {res['decoded_count']} wireless weather/TPMS/home sensor broadcast(s)."
            if res["decoded_count"]
            else "No wireless weather stations or tire-pressure sensors transmitted during this short window."
        )
        return res
    finally:
        release_background_sdr()


def scan_aprs_pagers(seconds: int = 8, freq_mhz: float = 144.390) -> dict[str, Any]:
    release_background_sdr()
    usb = find_rtlsdr_usb()
    if not usb["detected"]:
        return {"ok": False, "error": "RTL-SDR Blog V4 not detected."}
    rtl_fm = which_prefer_local("rtl_fm")
    mm = shutil.which("multimon-ng")
    if not rtl_fm or not mm:
        return {"ok": False, "error": "rtl_fm or multimon-ng missing."}

    freq_hz = int(round(freq_mhz * 1_000_000))
    cmd = (
        f"timeout {max(4, seconds)} {rtl_fm} -M fm -f {freq_hz} -s 22050 - 2>/dev/null | "
        f"{mm} -t raw -a AFSK1200 -a EAS -a POCSAG512 -a POCSAG1200 -a POCSAG2400 -f alpha /dev/stdin 2>/dev/null"
    )
    proc = subprocess.run(["/bin/bash", "-c", cmd], capture_output=True, text=True, timeout=seconds + 6, check=False)
    lines = [
        ln.strip()
        for ln in proc.stdout.splitlines()
        if ln.strip()
        and not ln.startswith("multimon-ng")
        and not ln.startswith("Available demodulators")
        and not ln.startswith("Enabled demodulators")
    ]
    return {"ok": True, "freq_mhz": freq_mhz, "duration_secs": seconds, "packet_count": len(lines), "packets": lines[:80]}


def run_spectrum_sweep(start_mhz: float = 88.0, stop_mhz: float = 108.0, bin_hz: str = "100k") -> dict[str, Any]:
    release_background_sdr()
    usb = find_rtlsdr_usb()
    if not usb["detected"]:
        return {"ok": False, "error": "RTL-SDR Blog V4 not detected."}
    rtl_power = which_prefer_local("rtl_power")
    if not rtl_power:
        return {"ok": False, "error": "rtl_power not installed."}

    with tempfile.NamedTemporaryFile(prefix="rtlv4-power-", suffix=".csv", delete=False) as tmp:
        csv_path = Path(tmp.name)

    try:
        rng = f"{start_mhz}M:{stop_mhz}M:{bin_hz}"
        proc = subprocess.run(
            [rtl_power, "-f", rng, "-1", "-i", "2", str(csv_path)],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        points: list[tuple[float, float]] = []
        if csv_path.is_file():
            for raw in csv_path.read_text(errors="ignore").splitlines():
                cols = [c.strip() for c in raw.split(",")]
                if len(cols) < 7:
                    continue
                try:
                    f_low = float(cols[2])
                    f_step = float(cols[4])
                    dbs = [float(x) for x in cols[6:] if x]
                except ValueError:
                    continue
                for idx, db in enumerate(dbs):
                    if math.isfinite(db):
                        f_mhz = round((f_low + idx * f_step) / 1_000_000.0, 4)
                        points.append((f_mhz, round(db, 2)))

        if not points:
            return {"ok": False, "error": proc.stderr.strip()[-300:] or "No spectrum bins returned."}

        points.sort(key=lambda x: x[0])
        dbs_all = [p[1] for p in points]
        noise_floor = round(sorted(dbs_all)[len(dbs_all) // 4], 2)
        peaks_sorted = sorted(points, key=lambda x: x[1], reverse=True)
        top_peaks: list[dict[str, float]] = []
        for f_mhz, db in peaks_sorted:
            if all(abs(f_mhz - existing["freq_mhz"]) >= 0.25 for existing in top_peaks):
                top_peaks.append({"freq_mhz": f_mhz, "power_db": db, "snr_db": round(db - noise_floor, 1)})
            if len(top_peaks) >= 12:
                break

        stride = max(1, len(points) // 240)
        sampled = [{"freq_mhz": f, "power_db": d} for f, d in points[::stride]]
        res = {
            "ok": True,
            "swept_at": utc_iso(),
            "start_mhz": start_mhz,
            "stop_mhz": stop_mhz,
            "bin_count": len(points),
            "noise_floor_db": noise_floor,
            "max_power_db": max(dbs_all),
            "top_peaks": top_peaks,
            "bins": sampled,
        }
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        SPECTRUM_CACHE.write_text(json.dumps(res, indent=2))
        return res
    finally:
        csv_path.unlink(missing_ok=True)


def start_rtl_tcp(port: int = 1234) -> dict[str, Any]:
    """Start rtl_tcp on 127.0.0.1:<port> via exclusive arbiter so remote Pro SDR apps (DEV-BRAIN) get raw IQ."""
    usb = find_rtlsdr_usb()
    if not usb["detected"]:
        return {"ok": False, "error": "RTL-SDR Blog V4 is not plugged into USB."}
    release_background_sdr()
    rtl_tcp = which_prefer_local("rtl_tcp")
    if not rtl_tcp:
        return {"ok": False, "error": "rtl_tcp binary is not installed."}

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    log_fh = (STATE_DIR / "sdr-rtltcp.log").open("wb")
    proc = subprocess.Popen(
        [rtl_tcp, "-a", "127.0.0.1", "-p", str(int(port))],
        stdin=subprocess.DEVNULL,
        stdout=log_fh,
        stderr=log_fh,
        start_new_session=True,
    )
    log_fh.close()
    time.sleep(0.9)
    if proc.poll() is not None:
        err = (STATE_DIR / "sdr-rtltcp.log").read_text(errors="replace")[-300:]
        return {"ok": False, "error": f"rtl_tcp exited ({proc.returncode}): {err.strip()}"}

    info = {
        "ok": True,
        "kind": "rtltcp",
        "pid": proc.pid,
        "pgid": os.getpgid(proc.pid),
        "host": "127.0.0.1",
        "port": int(port),
        "label": f"Raw IQ Stream (rtl_tcp://127.0.0.1:{int(port)})",
        "started_at": utc_iso(),
    }
    ACTIVE_LOCK.write_text(json.dumps(info, indent=2))
    return info


def launch_gui_app(app_key: str) -> dict[str, Any]:
    spec = GUI_APPS.get(app_key)
    if not spec:
        return {"ok": False, "error": f"Unknown app '{app_key}'."}

    if spec["uses_sdr"]:
        release_background_sdr()

    cmd = spec["cmd"]
    exe = cmd[0]
    if not (Path(exe).is_file() or shutil.which(exe)):
        return {"ok": False, "error": f"{spec['title']} is not installed ({exe})."}

    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("WAYLAND_DISPLAY", "wayland-0")
    env.setdefault("DISPLAY", ":0")

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
    )
    if spec["uses_sdr"]:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        ACTIVE_LOCK.write_text(
            json.dumps(
                {
                    "ok": True,
                    "kind": "external-app",
                    "app": app_key,
                    "pid": proc.pid,
                    "pgid": os.getpgid(proc.pid),
                    "label": spec["title"],
                    "started_at": utc_iso(),
                },
                indent=2,
            )
        )
    return {"ok": True, "app": app_key, "title": spec["title"], "pid": proc.pid}


def main() -> int:
    parser = argparse.ArgumentParser(description="DEV-NODE RTL-SDR Blog V4 Multi-Mission Controller v2.1")
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_st = sub.add_parser("status", help="Show RTL-SDR Blog V4 hardware, lock & audio status")
    p_st.add_argument("--json", action="store_true")

    sub.add_parser("release", help="Stop any active SDR audio, radar, sensor or external app cleanly")

    p_ls = sub.add_parser("listen", help="Tune live radio / ATC / NOAA / HF audio")
    p_ls.add_argument("--preset", choices=sorted(RADIO_PRESETS.keys()))
    p_ls.add_argument("--freq", type=float, help="Frequency in MHz (0.500 - 1766.000)")
    p_ls.add_argument("--mode", default="wbfm", choices=["wbfm", "nfm", "fm", "am", "usb", "lsb"])
    p_ls.add_argument("--squelch", type=int, default=0)
    p_ls.add_argument("--gain", default="auto")

    sub.add_parser("noaa-auto", help="Scan all 7 NOAA weather channels and tune the strongest")

    p_bt = sub.add_parser("biast", help="Toggle RTL-SDR Blog V4 4.5V antenna Bias-Tee")
    p_bt.add_argument("state", choices=["on", "off"])

    p_sn = sub.add_parser("sensors", help="Decode 433.92 / 315 / 915 MHz ISM, weather & TPMS sensors")
    p_sn.add_argument("--seconds", type=int, default=8)
    p_sn.add_argument("--bands", default="us", choices=["us", "433", "315", "915"])

    p_ad = sub.add_parser("adsb-scan", help="Capture live 1090 MHz ADS-B aircraft snapshot")
    p_ad.add_argument("--seconds", type=int, default=8)

    sub.add_parser("adsb-start", help="Start continuous 1090 MHz Live Airplane Radar")
    sub.add_parser("adsb-read", help="Read live 1090 MHz ADS-B aircraft JSON")

    p_ap = sub.add_parser("aprs", help="Decode 144.390 MHz APRS / EAS / POCSAG packets")
    p_ap.add_argument("--seconds", type=int, default=8)
    p_ap.add_argument("--freq", type=float, default=144.390)

    p_sp = sub.add_parser("spectrum", help="Sweep an RF band with rtl_power and list top peaks")
    p_sp.add_argument("--start", type=float, default=88.0)
    p_sp.add_argument("--stop", type=float, default=108.0)
    p_sp.add_argument("--bin", default="100k")

    p_ln = sub.add_parser("launch", help="Launch a Pro SDR desktop app safely")
    p_ln.add_argument("app", choices=sorted(GUI_APPS.keys()))

    args = parser.parse_args()

    if args.subcmd == "status":
        st = get_status()
        if args.json:
            print(json.dumps(st, indent=2))
        else:
            rtl = st["rtlsdr"]["primary"]
            if rtl:
                print(f"RTL-SDR Detected : {rtl['manufacturer']} {rtl['product']} ({rtl['vid_pid']}, SN {rtl['serial']})")
                print(f"Tuner & Coverage : {rtl['tuner']} [{rtl['freq_range']}]")
                print(f"Busy / Lock      : {rtl['busy_by'] or 'Free & Ready'}")
            else:
                print("RTL-SDR Detected : None")
            print(f"Audio Output     : {st['audio_output']['summary']}")
            print(f"4.5V Bias-Tee    : {'ON' if st['bias_tee_enabled'] else 'OFF'}")
            print(f"Active Job       : {(st['active_job'] or {}).get('label') or 'Stopped'}")
        return 0
    if args.subcmd == "release":
        print(json.dumps(release_background_sdr(reset_biast_if_unused=True), indent=2))
        return 0
    if args.subcmd == "listen":
        if args.preset:
            pr = RADIO_PRESETS[args.preset]
            res = start_live_audio(pr["freq_mhz"], pr["mode"], pr["squelch"], args.gain, pr["label"])
        elif args.freq is not None:
            res = start_live_audio(args.freq, args.mode, args.squelch, args.gain)
        else:
            res = {"ok": False, "error": "Specify --preset or --freq <MHz>"}
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "noaa-auto":
        res = scan_best_noaa_and_play()
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "biast":
        res = set_biast(args.state == "on")
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "sensors":
        res = scan_ism_sensors(seconds=args.seconds, band_profile=args.bands)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "adsb-scan":
        res = scan_adsb_snapshot(seconds=args.seconds)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "adsb-start":
        res = start_live_adsb()
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "adsb-read":
        print(json.dumps(read_live_adsb(), indent=2))
        return 0
    if args.subcmd == "aprs":
        res = scan_aprs_pagers(seconds=args.seconds, freq_mhz=args.freq)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "spectrum":
        res = run_spectrum_sweep(start_mhz=args.start, stop_mhz=args.stop, bin_hz=args.bin)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "launch":
        res = launch_gui_app(args.app)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
