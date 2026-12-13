#!/usr/bin/python3 -I
"""Read-only stdio JSON-RPC MCP server for DEV-OPS Telemetry & Live Health.

Zero third-party dependencies so it runs identically on DEV-NODE (Pi 5 arm64) and
DEV-BRAIN (x86_64 Kubuntu) under `/usr/bin/python3 -I`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SUPPORTED_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_REQUEST_BYTES = 128 * 1024
MAX_FILE_BYTES = 512 * 1024
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def resolve_telemetry_root() -> tuple[Path, str]:
    override = os.environ.get("DEV_NODE_TELEMETRY_DIR", "").strip()
    if override:
        return Path(override).expanduser(), "custom"
    home = Path.home()
    node_dir = home / "DEV-NODE" / "Telemetry"
    dad_dir = home / "DEV-NODE-Field-Data"
    if node_dir.is_dir():
        return node_dir, "DEV-NODE"
    if dad_dir.is_dir():
        return dad_dir, "DEV-BRAIN"
    return node_dir, "DEV-NODE"


def run_cmd(cmd: list[str], timeout: float = 3.0) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout, check=False)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def load_bridge_env() -> dict[str, str]:
    cfg = {
        "DEV_BRAIN_LAN_IP": "",
        "DEV_BRAIN_TAILSCALE_IP": "",
        "DEV_BRAIN_OLLAMA_LOCAL_BIND": "127.0.0.1",
        "DEV_BRAIN_OLLAMA_LOCAL_PORT": "11434",
        "DEV_NODE_HOME_SSIDS": "",
    }
    env_file = Path.home() / ".config" / "dev-node" / "dad-bridge.env"
    if env_file.is_file():
        for raw in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def load_guardian_baseline() -> dict[str, Any]:
    path = Path.home() / ".config" / "dev-node" / "guardian-baseline.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def open_readonly_db(root: Path) -> sqlite3.Connection | None:
    db_path = root / "telemetry.sqlite3"
    if not db_path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error:
        return None


def list_digest_files(root: Path) -> list[Path]:
    d = root / "digests"
    if not d.is_dir():
        return []
    return sorted(d.glob("*.json"), key=lambda p: p.name, reverse=True)


def load_digest_by_id(root: Path, session_id: str) -> tuple[str, dict[str, Any]]:
    files = list_digest_files(root)
    if session_id == "latest":
        if not files:
            raise ValueError("No field capture digests found yet.")
        target = files[0]
        session_id = target.stem
    else:
        if not SAFE_ID_RE.fullmatch(session_id):
            raise ValueError("Invalid session_id format.")
        target = root / "digests" / f"{session_id}.json"
        if not target.is_file():
            raise ValueError(f"Digest not found for session_id '{session_id}'.")

    raw = target.read_bytes()
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("Digest file exceeds safety limit.")
    return session_id, json.loads(raw.decode("utf-8"))


def fetch_session_aps_from_db(conn: sqlite3.Connection | None, session_id: str) -> list[dict[str, Any]]:
    if conn is None:
        return []
    try:
        rows = conn.execute(
            """
            SELECT bssid, ssid, channel, freq_mhz, band, signal_pct, signal_dbm, security, security_class, is_home_ssid
            FROM wifi_observations
            WHERE session_id = ?
            ORDER BY COALESCE(signal_pct, 0) DESC
            """,
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []


# ---------------------------------------------------------------------------
# Tool Implementations
# ---------------------------------------------------------------------------


def tool_list_field_sessions(args: dict[str, Any]) -> dict[str, Any]:
    limit = int(args.get("limit", 20))
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100.")
    mode_filter = str(args.get("mode", "") or "").strip()
    sync_filter = str(args.get("sync_status", "") or "").strip()

    root, host_role = resolve_telemetry_root()
    outbox_dir = root / "outbox"
    outbox_queued = len(list(outbox_dir.glob("*.receipt.json"))) if outbox_dir.is_dir() else 0

    sessions: list[dict[str, Any]] = []
    conn = open_readonly_db(root)
    if conn is not None:
        try:
            clauses = []
            params: list[Any] = []
            if mode_filter:
                clauses.append("mode = ?")
                params.append(mode_filter)
            if sync_filter:
                clauses.append("sync_status = ?")
                params.append(sync_filter)
            where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            rows = conn.execute(
                f"""
                SELECT session_id, created_at, label, mode, gps_fix, lat, lon, alt_m, speed_mps,
                       ap_count, open_ap_count, ble_count, sdr_count, cpu_temp_c, throttled_hex,
                       sync_status, synced_at, sync_target, briefing_path, manifest_sha256
                FROM sessions
                {where}
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
            for r in rows:
                sessions.append(
                    {
                        "session_id": r["session_id"],
                        "created_at": r["created_at"],
                        "label": r["label"],
                        "mode": r["mode"],
                        "gps": {
                            "fix_mode": r["gps_fix"],
                            "lat": r["lat"],
                            "lon": r["lon"],
                            "alt_m": r["alt_m"],
                            "speed_mps": r["speed_mps"],
                        },
                        "counts": {
                            "wifi_aps": r["ap_count"],
                            "open_aps": r["open_ap_count"],
                            "ble_devices": r["ble_count"],
                            "sdr_decodes": r["sdr_count"],
                        },
                        "health": {
                            "cpu_temp_c": r["cpu_temp_c"],
                            "throttled_hex": r["throttled_hex"],
                        },
                        "sync_status": r["sync_status"],
                        "synced_at": r["synced_at"],
                        "sync_target": r["sync_target"],
                        "briefing_available": bool(r["briefing_path"]),
                        "manifest_sha256": r["manifest_sha256"],
                    }
                )
        finally:
            conn.close()
    else:
        for path in list_digest_files(root)[:limit]:
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if mode_filter and d.get("mode") != mode_filter:
                continue
            sessions.append(
                {
                    "session_id": d.get("session_id", path.stem),
                    "created_at": d.get("created_at"),
                    "label": d.get("label"),
                    "mode": d.get("mode"),
                    "gps": d.get("gps"),
                    "counts": {
                        "wifi_aps": (d.get("wifi") or {}).get("total_aps", 0),
                        "open_aps": ((d.get("wifi") or {}).get("encryption_breakdown") or {}).get("Open", 0),
                        "ble_devices": (d.get("ble") or {}).get("total_devices", 0),
                        "sdr_decodes": (d.get("sdr") or {}).get("total_decodes", 0),
                    },
                    "sync_status": "synced" if host_role == "DEV-BRAIN" else "unknown",
                }
            )

    return {
        "telemetry_root": str(root),
        "host_role": host_role,
        "outbox_queued": outbox_queued,
        "returned": len(sessions),
        "sessions": sessions,
    }


def tool_get_session_digest(args: dict[str, Any]) -> dict[str, Any]:
    session_id = str(args.get("session_id", "latest") or "latest").strip()
    include_md = bool(args.get("include_markdown", False))
    root, host_role = resolve_telemetry_root()
    resolved_id, digest = load_digest_by_id(root, session_id)
    out: dict[str, Any] = {
        "host_role": host_role,
        "session_id": resolved_id,
        "digest": digest,
    }
    if include_md:
        md_path = root / "digests" / f"{resolved_id}.md"
        if md_path.is_file() and md_path.stat().st_size <= MAX_FILE_BYTES:
            out["markdown"] = md_path.read_text(encoding="utf-8", errors="replace")
    return out


def tool_audit_rf_anomalies(args: dict[str, Any]) -> dict[str, Any]:
    session_id = str(args.get("session_id", "") or "").strip()
    limit = int(args.get("limit", 5))
    if limit < 1 or limit > 30:
        raise ValueError("limit must be between 1 and 30.")

    root, host_role = resolve_telemetry_root()
    cfg = load_bridge_env()
    baseline = load_guardian_baseline()
    networks_cfg = baseline.get("networks") if isinstance(baseline.get("networks"), dict) else {}
    net_lookup = {k.casefold(): (k, v) for k, v in networks_cfg.items() if isinstance(v, dict)}
    primary_ssid = str(baseline.get("primary_home_ssid") or "")
    trusted_bssid_count = sum(
        len((v or {}).get("trusted_bssids") or [])
        for v in networks_cfg.values()
        if isinstance(v, dict)
    )

    watched_home = {
        s.strip().casefold()
        for s in cfg.get("DEV_NODE_HOME_SSIDS", "").split(",")
        if s.strip()
    } | set(net_lookup.keys())

    target_digests: list[tuple[str, dict[str, Any]]] = []
    if session_id:
        target_digests.append(load_digest_by_id(root, session_id))
    else:
        for f in list_digest_files(root)[:limit]:
            try:
                target_digests.append((f.stem, json.loads(f.read_text(encoding="utf-8"))))
            except Exception:
                continue

    conn = open_readonly_db(root)
    findings: list[dict[str, Any]] = []
    seen_finding_keys: set[tuple[str, str, str]] = set()
    severity_counts: Counter[str] = Counter()
    open_ssids: set[str] = set()
    wep_bssids: set[str] = set()
    home_bssids_seen: dict[str, set[str]] = {}
    verified_home_bssids: list[dict[str, Any]] = []
    rogue_home_bssids: list[dict[str, Any]] = []
    co_channel_reports: list[dict[str, Any]] = []

    def add_finding(sid: str, severity: str, category: str, detail: str, **extra: Any) -> None:
        sev = severity.lower()
        dedup_key = (sid, category, str(extra.get("bssid") or extra.get("channel") or extra.get("ssid") or detail))
        if dedup_key in seen_finding_keys:
            return
        seen_finding_keys.add(dedup_key)
        severity_counts[sev] += 1
        findings.append({"session_id": sid, "severity": sev, "category": category, **extra, "detail": detail})

    try:
        for sid, d in target_digests:
            wifi = d.get("wifi") or {}
            sdr = d.get("sdr") or {}
            health = d.get("health") or {}
            mode = str(d.get("mode") or "house-guardian")

            aps = fetch_session_aps_from_db(conn, sid) or (wifi.get("top_aps") or [])

            by_channel: dict[tuple[str, int], list[dict[str, Any]]] = {}
            for ap in aps:
                ch = ap.get("channel")
                band = str(ap.get("band") or "unknown")
                if ch is not None:
                    by_channel.setdefault((band, int(ch)), []).append(ap)

            wep_in_session = [ap for ap in aps if str(ap.get("security_class")) == "WEP"]
            open_in_session = [ap for ap in aps if str(ap.get("security_class")) == "Open"]

            for ap in wep_in_session:
                wep_bssids.add(str(ap.get("bssid") or "").upper())
            for ap in open_in_session:
                open_ssids.add(str(ap.get("ssid") or "<hidden>"))

            if wep_in_session:
                desc = ", ".join(
                    f"{ap['bssid']} ({ap['ssid']}, {ap['band']}:ch{ap['channel']}, {ap['signal_pct']}%)"
                    for ap in wep_in_session[:6]
                )
                add_finding(
                    sid,
                    "high",
                    "legacy-wep",
                    f"{len(wep_in_session)} nearby deprecated WEP AP(s) observed: {desc}.",
                    count=len(wep_in_session),
                    bssids=[ap["bssid"] for ap in wep_in_session],
                )

            if open_in_session:
                desc = ", ".join(
                    f"{ap['ssid']} ({ap['bssid']}, {ap['band']}:ch{ap['channel']})"
                    for ap in open_in_session[:6]
                )
                add_finding(
                    sid,
                    "medium",
                    "open-wifi",
                    f"{len(open_in_session)} open (unencrypted) Wi-Fi AP(s) observed: {desc}.",
                    count=len(open_in_session),
                    bssids=[ap["bssid"] for ap in open_in_session],
                )

            # Evaluate against calibrated guardian baseline if available
            primary_seen_this_session = False
            for ap in aps:
                ssid = str(ap.get("ssid") or "")
                bssid = str(ap.get("bssid") or "").upper()
                sec_cls = str(ap.get("security_class") or "Open")
                if ssid.casefold() in watched_home:
                    home_bssids_seen.setdefault(ssid, set()).add(bssid)

                if net_lookup and ssid.casefold() in net_lookup:
                    canonical_ssid, rules = net_lookup[ssid.casefold()]
                    if canonical_ssid == primary_ssid:
                        primary_seen_this_session = True
                    allowed_sec = set(rules.get("allowed_security_classes") or ["WPA2", "WPA3"])
                    pinned_map = {
                        str(item.get("bssid") or "").upper(): item
                        for item in (rules.get("trusted_bssids") or [])
                        if isinstance(item, dict) and item.get("bssid")
                    }
                    trusted_ouis = {str(o).upper() for o in (rules.get("trusted_ouis") or []) if o}
                    trusted = (bssid in pinned_map) if pinned_map else (bssid[:8] in trusted_ouis if trusted_ouis else False)

                    if not trusted:
                        rogue_entry = {
                            "session_id": sid,
                            "ssid": canonical_ssid,
                            "bssid": bssid,
                            "band": ap.get("band"),
                            "channel": ap.get("channel"),
                            "signal_pct": ap.get("signal_pct"),
                            "security": ap.get("security"),
                        }
                        rogue_home_bssids.append(rogue_entry)
                        add_finding(
                            sid,
                            "high",
                            "evil-twin-rogue-ap",
                            (
                                f"Untrusted BSSID {bssid} advertising protected SSID '{canonical_ssid}' "
                                f"on {ap.get('band')} ch{ap.get('channel')} ({ap.get('security')}, signal {ap.get('signal_pct')}%)."
                            ),
                            ssid=canonical_ssid,
                            bssid=bssid,
                        )
                    else:
                        verified_home_bssids.append(
                            {
                                "session_id": sid,
                                "ssid": canonical_ssid,
                                "bssid": bssid,
                                "band": ap.get("band"),
                                "channel": ap.get("channel"),
                                "signal_pct": ap.get("signal_pct"),
                                "security": ap.get("security"),
                                "trust": "verified-pinned" if bssid in pinned_map else "verified-oui",
                            }
                        )

                    if sec_cls not in allowed_sec:
                        add_finding(
                            sid,
                            "high",
                            "home-encryption-downgrade",
                            f"Protected SSID '{canonical_ssid}' ({bssid}) downgraded to '{sec_cls}' (expected {sorted(allowed_sec)}).",
                            ssid=canonical_ssid,
                            bssid=bssid,
                        )

                    if trusted and ap.get("channel") is not None:
                        ch_key = (str(ap.get("band") or "unknown"), int(ap["channel"]))
                        peers = [
                            p for p in by_channel.get(ch_key, []) if str(p.get("bssid") or "").upper() != bssid
                        ]
                        warn_th = int(rules.get("co_channel_neighbor_warn", 3))
                        high_th = int(rules.get("co_channel_neighbor_high", 5))
                        co_channel_reports.append(
                            {
                                "session_id": sid,
                                "ssid": canonical_ssid,
                                "bssid": bssid,
                                "channel": f"{ch_key[0]}:ch{ch_key[1]}",
                                "neighbor_ap_count": len(peers),
                            }
                        )
                        if len(peers) >= warn_th:
                            sev = "medium" if len(peers) >= high_th else "low"
                            peer_names = ", ".join(f"{p['ssid']} ({p['signal_pct']}%)" for p in peers[:4])
                            add_finding(
                                sid,
                                sev,
                                "home-co-channel-interference",
                                f"{len(peers)} neighbor AP(s) sharing {canonical_ssid}'s active channel {ch_key[0]}:ch{ch_key[1]} ({peer_names}).",
                                ssid=canonical_ssid,
                                channel=f"{ch_key[0]}:ch{ch_key[1]}",
                                neighbor_ap_count=len(peers),
                            )

            if net_lookup and mode == "house-guardian" and primary_ssid and not primary_seen_this_session:
                p_rules = networks_cfg.get(primary_ssid) or {}
                if p_rules.get("required_in_house_mode"):
                    add_finding(
                        sid,
                        "medium",
                        "primary-home-ssid-missing",
                        f"Primary home SSID '{primary_ssid}' was not observed during house-guardian sweep.",
                        ssid=primary_ssid,
                    )

            # Channel congestion & any remaining recorded anomalies
            for ch_info in wifi.get("top_channels") or []:
                if int(ch_info.get("ap_count", 0)) >= 5:
                    add_finding(
                        sid,
                        "low",
                        "channel-congestion",
                        f"Congested channel {ch_info['channel']} with {ch_info['ap_count']} co-channel APs.",
                        channel=ch_info["channel"],
                        ap_count=ch_info["ap_count"],
                    )

            if sdr.get("total_decodes", 0) >= 40:
                add_finding(
                    sid,
                    "low",
                    "sdr-high-activity",
                    f"High Sub-GHz ISM burst activity: {sdr['total_decodes']} decodes in capture window.",
                )
            elif (sdr.get("categories") or {}).get("TPMS", 0) >= 15:
                cats = sdr.get("categories") or {}
                add_finding(
                    sid,
                    "low",
                    "sdr-tpms-cluster",
                    f"Observed {cats['TPMS']} TPMS tire-sensor frames in window.",
                )

            if health.get("throttle_flags"):
                add_finding(
                    sid,
                    "high" if any("under_voltage" in f for f in health["throttle_flags"]) else "medium",
                    "pi-power-thermal",
                    f"Pi throttling flags recorded ({health.get('throttled_hex')}): {health['throttle_flags']}",
                )
    finally:
        if conn is not None:
            conn.close()

    if not net_lookup:
        for ssid, bssids in home_bssids_seen.items():
            ouis = {b[:8] for b in bssids if len(b) >= 8}
            if len(ouis) > 1:
                add_finding(
                    "cross-session",
                    "high",
                    "duplicate-rogue-home-ssid",
                    f"Home SSID '{ssid}' observed across multiple vendor OUIs ({sorted(ouis)}): {sorted(bssids)}",
                    ssid=ssid,
                )

    if not net_lookup:
        g_status = "uncalibrated"
    elif rogue_home_bssids:
        g_status = "rogue-ap-detected"
    elif verified_home_bssids:
        g_status = "verified-trusted"
    else:
        g_status = "primary-absent"

    return {
        "host_role": host_role,
        "sessions_audited": [sid for sid, _ in target_digests],
        "guardian_baseline": {
            "loaded": bool(net_lookup),
            "calibrated_from_session": baseline.get("calibrated_from_session"),
            "primary_home_ssid": primary_ssid or None,
            "trusted_bssid_count": trusted_bssid_count,
            "status": g_status,
            "verified_bssids": verified_home_bssids,
            "rogue_bssids": rogue_home_bssids,
            "co_channel_load": co_channel_reports,
        },
        "severity_summary": {
            "high": severity_counts.get("high", 0),
            "medium": severity_counts.get("medium", 0),
            "low": severity_counts.get("low", 0),
        },
        "wep_bssids_observed": sorted(wep_bssids),
        "open_ssids_observed": sorted(open_ssids),
        "home_ssids_observed": {k: sorted(v) for k, v in home_bssids_seen.items()},
        "findings": findings,
    }


def tool_get_dev_node_live_health(_args: dict[str, Any]) -> dict[str, Any]:
    root, host_role = resolve_telemetry_root()
    cfg = load_bridge_env()
    baseline = load_guardian_baseline()
    home = Path.home()

    temp_c = None
    tpath = Path("/sys/class/thermal/thermal_zone0/temp")
    if tpath.is_file():
        try:
            temp_c = round(int(tpath.read_text().strip()) / 1000.0, 1)
        except ValueError:
            pass

    throttled_hex = "n/a"
    if shutil.which("vcgencmd"):
        rc, out = run_cmd(["vcgencmd", "get_throttled"], timeout=2.0)
        if rc == 0 and "=" in out:
            throttled_hex = out.strip().split("=", 1)[1].strip()

    st = os.statvfs(str(home))
    nvme_free_gb = round((st.f_bavail * st.f_frsize) / (1024**3), 2)
    nvme_total_gb = round((st.f_blocks * st.f_frsize) / (1024**3), 2)

    _, iw_out = run_cmd(["iw", "dev"], timeout=2.5) if shutil.which("iw") else (1, "")
    wifi_ifaces = re.findall(r"^\s*Interface\s+(\S+)", iw_out, re.M)
    ar9271_iface = None
    ar9271_mode = None
    net_root = Path("/sys/class/net")
    if net_root.is_dir():
        for netdir in sorted(net_root.iterdir()):
            if netdir.name in ("wlan0", "eth0", "lo"):
                continue
            drv = netdir / "device" / "driver"
            try:
                if drv.exists() and drv.resolve().name == "ath9k_htc":
                    ar9271_iface = netdir.name
                    _, ar_iw = run_cmd(["iw", "dev", ar9271_iface, "info"], timeout=2.0)
                    m_t = re.search(r"^\s*type\s+(\S+)", ar_iw, re.M)
                    ar9271_mode = m_t.group(1) if m_t else "unknown"
                    break
            except OSError:
                continue

    hw_inv_path = home / ".config" / "dev-node" / "hardware-inventory.json"
    known_mcus: dict[str, dict[str, Any]] = {}
    if hw_inv_path.is_file():
        try:
            inv_data = json.loads(hw_inv_path.read_text(encoding="utf-8"))
            for m in inv_data.get("mcus") or []:
                if m.get("by_id"):
                    known_mcus[Path(str(m["by_id"])).name] = m
        except Exception:
            pass
    mcu_cache_path = home / ".local" / "state" / "dev-node" / "mcu-live-telemetry.json"
    mcu_cache: dict[str, Any] = {}
    if mcu_cache_path.is_file():
        try:
            mcu_cache = json.loads(mcu_cache_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    lora_cache: dict[str, Any] = {}
    for lfile in ("meshtastic-live.json", "lora-nodes.json"):
        cand_lp = home / ".local" / "state" / "dev-node" / lfile
        if cand_lp.is_file():
            try:
                lora_cache = json.loads(cand_lp.read_text(encoding="utf-8"))
                if lora_cache:
                    break
            except Exception:
                pass

    attached_mcus: list[dict[str, Any]] = []
    by_id_dir = Path("/dev/serial/by-id")
    if by_id_dir.is_dir():
        for link in sorted(by_id_dir.iterdir()):
            meta = known_mcus.get(link.name, {})
            try:
                tty_p = str(link.resolve())
            except OSError:
                tty_p = ""
            bid = str(meta.get("id") or link.name)
            attached_mcus.append(
                {
                    "id": bid,
                    "board_name": meta.get("board_name", link.name),
                    "chip": meta.get("chip", "unknown"),
                    "port": tty_p,
                    "flash_size": meta.get("flash_size"),
                    "psram_size": meta.get("psram_size"),
                    "current_firmware": meta.get("current_firmware"),
                    "live_telemetry": mcu_cache.get(bid),
                }
            )

    _, usb_out = run_cmd(["lsusb"], timeout=2.5) if shutil.which("lsusb") else (1, "")
    rtl_sdrs = [
        ln.strip()
        for ln in usb_out.splitlines()
        if re.search(r"0bda:283[28]|rtl283|nooelec|dvb-t", ln, re.I)
    ]
    bt53_present = "2357:0604" in usb_out.lower()
    _, bt_out = run_cmd(["bluetoothctl", "show"], timeout=2.5) if shutil.which("bluetoothctl") else (1, "")
    bt_powered = "Powered: yes" in bt_out
    if not bt_powered and shutil.which("hciconfig"):
        _, hci_out = run_cmd(["hciconfig"], timeout=2.0)
        bt_powered = "UP RUNNING" in hci_out

    gps_info: dict[str, Any] = {"gpsd_reachable": False, "fix_mode": 0, "fix_status": "no-gps"}
    if shutil.which("gpspipe"):
        _, gp_out = run_cmd(["gpspipe", "-w", "-n", "3"], timeout=1.8)
        if gp_out.strip():
            gps_info["gpsd_reachable"] = True
            gps_info["fix_status"] = "no-gps-device"
            for ln in gp_out.splitlines():
                try:
                    ev = json.loads(ln)
                except ValueError:
                    continue
                if ev.get("class") == "DEVICES" and ev.get("devices"):
                    gps_info["device"] = ev["devices"][0].get("path")
                    gps_info["fix_status"] = "acquiring"
                elif ev.get("class") == "TPV":
                    mode = int(ev.get("mode", 0) or 0)
                    if mode >= gps_info["fix_mode"]:
                        gps_info["fix_mode"] = mode
                        gps_info["lat"] = ev.get("lat")
                        gps_info["lon"] = ev.get("lon")
                        gps_info["speed_mps"] = ev.get("speed")
                        if mode >= 3:
                            gps_info["fix_status"] = "3d-fix"
                        elif mode == 2:
                            gps_info["fix_status"] = "2d-fix"

    tunnel_file = home / ".local" / "state" / "dev-node" / "tunnel-status.json"
    tunnel_state = {}
    if tunnel_file.is_file():
        try:
            tunnel_state = json.loads(tunnel_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    bind = cfg.get("DEV_BRAIN_OLLAMA_LOCAL_BIND", "127.0.0.1")
    port = cfg.get("DEV_BRAIN_OLLAMA_LOCAL_PORT", "11434")
    ollama_models: list[str] = []
    ollama_online = False
    try:
        with urllib.request.urlopen(f"http://{bind}:{port}/api/tags", timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            ollama_models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
            ollama_online = True
    except Exception:
        pass

    rc_auto, out_auto = run_cmd(["systemctl", "--user", "is-enabled", "dev-node-car-autopilot.service"], timeout=1.5)
    rc_act, out_act = run_cmd(["systemctl", "--user", "is-active", "dev-node-car-autopilot.service"], timeout=1.5)

    outbox_dir = root / "outbox"
    digests_dir = root / "digests"
    reports_dir = root / "reports"

    # Paired GL.iNet GL-AXT1800 OpenWrt router telemetry (live SSH on DEV-NODE or live :18443 bridge on DEV-BRAIN)
    openwrt_router: dict[str, Any] = {"reachable": False, "mode": "away-mobile", "model": "GL.iNet GL-AXT1800"}
    router_key = home / ".ssh" / "devnode_telemetry"
    router_cache = home / ".local" / "state" / "dev-node" / "router-health.json"
    if router_key.is_file():
        host = os.environ.get("DEV_NODE_ROUTER_HOST") or cfg.get("DEV_NODE_ROUTER_HOST") or "router.local"
        login = "root"
        sfile = home / ".config" / "dev-node" / "settings.json"
        if sfile.is_file():
            try:
                st_j = json.loads(sfile.read_text(encoding="utf-8"))
                host = str(st_j.get("telemetry_host") or host).strip()
                login = str(st_j.get("telemetry_login") or login).strip()
            except Exception:
                pass
        rc_r, out_r = run_cmd(
            [
                "ssh",
                "-i",
                str(router_key),
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=1",
                "-o",
                "StrictHostKeyChecking=accept-new",
                f"{login}@{host}",
                "/etc/dev-node-telemetry",
            ],
            timeout=1.5,
        )
        if rc_r == 0 and out_r.strip():
            try:
                rr = json.loads(out_r)
                board = rr.get("board") or {}
                sys_i = rr.get("system") or {}
                mem = sys_i.get("memory") or {}
                wan = rr.get("wan") or {}
                ups = rr.get("uplinks") or []
                u0 = ups[0] if isinstance(ups, list) and ups and isinstance(ups[0], dict) else {}
                rx_b = int(u0.get("rx") or 0)
                tx_b = int(u0.get("tx") or 0)
                load_raw = sys_i.get("load") or [0, 0, 0]
                openwrt_router = {
                    "reachable": True,
                    "mode": "home-lan",
                    "host": host,
                    "model": board.get("model", "GL.iNet GL-AXT1800"),
                    "os_version": (board.get("release") or {}).get("description", "OpenWrt"),
                    "uptime_s": int(sys_i.get("uptime") or 0),
                    "load_avg": [round(float(x) / 65536.0, 2) for x in load_raw[:3]],
                    "mem_avail_mb": int(round(int(mem.get("available") or mem.get("free") or 0) / (1024 * 1024))),
                    "mem_total_mb": int(round(int(mem.get("total") or 0) / (1024 * 1024))),
                    "wan_up": bool(wan.get("up")),
                    "active_uplink": f"{u0.get('name')} (SmartWAN)" if u0.get("name") else ("wan" if wan.get("up") else "none"),
                    "rx_gb": round(rx_b / (1024**3), 2),
                    "tx_gb": round(tx_b / (1024**3), 2),
                }
            except Exception:
                pass
    if not openwrt_router.get("reachable") and router_cache.is_file():
        try:
            rc_j = json.loads(router_cache.read_text(encoding="utf-8"))
            if isinstance(rc_j, dict):
                openwrt_router = {k: v for k, v in rc_j.items() if not k.startswith("_")}
        except Exception:
            pass
    if not openwrt_router.get("reachable"):
        try:
            with urllib.request.urlopen("http://127.0.0.1:18443/dashboard", timeout=1.2) as bresp:
                bdata = json.loads(bresp.read().decode("utf-8", errors="replace"))
                br = ((bdata.get("dashboard") or {}).get("router")) or {}
                if isinstance(br, dict) and br.get("model"):
                    openwrt_router = {k: v for k, v in br.items() if not k.startswith("_")}
        except Exception:
            pass

    recent_guardian_events: list[dict[str, Any]] = []
    for ev_path in (root / "guardian-events.jsonl", home / "DEV-NODE-Field-Data" / "guardian-events.jsonl"):
        if ev_path.is_file():
            try:
                for ln in reversed(ev_path.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]):
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        ev = json.loads(ln)
                        if isinstance(ev, dict):
                            recent_guardian_events.append(ev)
                            if len(recent_guardian_events) >= 10:
                                break
                    except ValueError:
                        continue
                if recent_guardian_events:
                    break
            except Exception:
                pass
    if not recent_guardian_events:
        try:
            with urllib.request.urlopen("http://127.0.0.1:18443/events?limit=10", timeout=1.2) as eresp:
                edata = json.loads(eresp.read().decode("utf-8", errors="replace"))
                if isinstance(edata.get("events"), list):
                    recent_guardian_events = edata["events"][:10]
        except Exception:
            pass

    return {
        "checked_at": utc_iso(),
        "host": os.uname().nodename,
        "arch": os.uname().machine,
        "host_role": host_role,
        "pi_health": {
            "cpu_temp_c": temp_c,
            "throttled_hex": throttled_hex,
            "nvme_free_gb": nvme_free_gb,
            "nvme_total_gb": nvme_total_gb,
            "load_avg": [round(x, 2) for x in os.getloadavg()],
        },
        "openwrt_router": openwrt_router,
        "recent_guardian_events": recent_guardian_events,
        "radios": {
            "wifi_interfaces": wifi_ifaces,
            "ar9271_monitor": {
                "detected": bool(ar9271_iface) or ("0cf3:9271" in usb_out.lower()),
                "interface": ar9271_iface,
                "mode": ar9271_mode,
                "driver": "ath9k_htc",
            },
            "bluetooth_powered": bt_powered,
            "tplink_bt53_long_range_detected": bt53_present,
            "rtl_sdr_detected": bool(rtl_sdrs),
            "rtl_sdr_devices": rtl_sdrs,
            "policy": "passive-receive-only-uplink-protected",
        },
        "lora_meshtastic": lora_cache,
        "attached_mcus": {
            "count": len(attached_mcus),
            "boards": attached_mcus,
        },
        "gps": gps_info,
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
        "rtx_5080_tunnel": {
            "endpoint": f"http://{bind}:{port}",
            "ollama_online": ollama_online,
            "models": ollama_models,
            "daemon_state": tunnel_state,
        },
        "spool": {
            "telemetry_root": str(root),
            "digests_count": len(list(digests_dir.glob("*.json"))) if digests_dir.is_dir() else 0,
            "outbox_queued": len(list(outbox_dir.glob("*.receipt.json"))) if outbox_dir.is_dir() else 0,
            "briefings_count": len(list(reports_dir.glob("*-briefing.md"))) if reports_dir.is_dir() else 0,
        },
    }


def tool_read_ai_field_briefings(args: dict[str, Any]) -> dict[str, Any]:
    session_id = str(args.get("session_id", "") or "").strip()
    limit = int(args.get("limit", 10))
    if limit < 1 or limit > 50:
        raise ValueError("limit must be between 1 and 50.")

    root, host_role = resolve_telemetry_root()
    reports_dir = root / "reports"
    if not reports_dir.is_dir():
        return {"host_role": host_role, "briefings": [], "selected": None}

    files = sorted(reports_dir.glob("*-briefing.md"), key=lambda p: p.name, reverse=True)
    listing = [
        {
            "session_id": p.name[: -len("-briefing.md")],
            "file": p.name,
            "bytes": p.stat().st_size,
        }
        for p in files[:limit]
    ]

    selected_path: Path | None = None
    if session_id:
        if not SAFE_ID_RE.fullmatch(session_id):
            raise ValueError("Invalid session_id format.")
        cand = reports_dir / f"{session_id}-briefing.md"
        if not cand.is_file():
            raise ValueError(f"No AI briefing found for session_id '{session_id}'.")
        selected_path = cand
    elif files:
        selected_path = files[0]

    selected = None
    if selected_path and selected_path.stat().st_size <= MAX_FILE_BYTES:
        selected = {
            "session_id": selected_path.name[: -len("-briefing.md")],
            "path": str(selected_path),
            "content": selected_path.read_text(encoding="utf-8", errors="replace"),
        }

    return {
        "host_role": host_role,
        "total_briefings": len(files),
        "briefings": listing,
        "selected": selected,
    }


# ---------------------------------------------------------------------------
# MCP Schema & JSON-RPC Dispatch
# ---------------------------------------------------------------------------


def make_tool(name: str, description: str, properties: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties or {},
            "required": required or [],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    }


TOOLS = [
    make_tool(
        "list_field_sessions",
        "List recent DEV-NODE car-mobile or house-guardian passive capture sessions, GPS stats, RF counts, and outbox sync status.",
        {
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Maximum sessions to return (default 20)."},
            "mode": {"type": "string", "enum": ["", "car-mobile", "house-guardian"], "description": "Optional capture mode filter."},
            "sync_status": {"type": "string", "enum": ["", "queued", "synced"], "description": "Optional sync status filter."},
        },
    ),
    make_tool(
        "get_session_digest",
        "Return the full passive Wi-Fi/BLE/SDR/GPS/health breakdown for a specific session_id (or 'latest').",
        {
            "session_id": {"type": "string", "description": "Session ID from list_field_sessions, or 'latest'."},
            "include_markdown": {"type": "boolean", "description": "Also return the rendered Markdown digest."},
        },
        ["session_id"],
    ),
    make_tool(
        "audit_rf_anomalies",
        "Audit passive RF captures against the calibrated Home Guardian baseline for rogue/evil-twin BSSIDs, encryption downgrades, legacy WEP/Open APs, home co-channel interference, channel crowding, Sub-GHz anomalies, and Pi thermal/power flags.",
        {
            "session_id": {"type": "string", "description": "Optional single session_id or 'latest'; omit to audit recent sessions."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 30, "description": "Number of recent sessions to audit when session_id is omitted (default 5)."},
        },
    ),
    make_tool(
        "get_dev_node_live_health",
        "Return live radio inventory, paired GL.iNet GL-AXT1800 OpenWrt router health, recent 24/7 Home Guardian & LoRa watchdog events, uplink-safety policy, GPS lock, Home Guardian calibration status, Car Autopilot boot status, Pi 5 CPU temperature/throttling, NVMe free space, and DEV-BRAIN RTX 5080 tunnel status.",
    ),
    make_tool(
        "read_ai_field_briefings",
        "Read RTX 5080 generated AI Field Briefing reports from reports/*-briefing.md.",
        {
            "session_id": {"type": "string", "description": "Optional session_id to read; defaults to the newest briefing."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Maximum briefing entries to list (default 10)."},
        },
    ),
]

DISPATCH = {
    "list_field_sessions": tool_list_field_sessions,
    "get_session_digest": tool_get_session_digest,
    "audit_rf_anomalies": tool_audit_rf_anomalies,
    "get_dev_node_live_health": tool_get_dev_node_live_health,
    "read_ai_field_briefings": tool_read_ai_field_briefings,
}


def respond(request: Any) -> dict[str, Any] | None:
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid JSON-RPC request."}}
    if "id" not in request:
        return None
    method = request.get("method")
    params = request.get("params", {})
    packet = {"jsonrpc": "2.0", "id": request["id"]}
    if not isinstance(params, dict):
        return dict(packet, error={"code": -32602, "message": "Expected an object for params."})

    if method == "initialize":
        version = params.get("protocolVersion")
        result = {
            "protocolVersion": version if version in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0],
            "serverInfo": {"name": "dev-node-telemetry", "version": "1.2.0"},
            "capabilities": {"tools": {}},
            "instructions": (
                "Read-only passive RF/BLE/SDR/GPS telemetry, Home Guardian rogue-AP/WEP watchdog, "
                "and DEV-NODE health server. Use list_field_sessions, get_session_digest, "
                "audit_rf_anomalies, get_dev_node_live_health, and read_ai_field_briefings."
            ),
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return dict(packet, error={"code": -32602, "message": "Tool arguments must be an object."})
        fn = DISPATCH.get(name)
        if fn is None:
            result = {"isError": True, "content": [{"type": "text", "text": f"Unknown tool: {name}"}]}
        else:
            try:
                output = fn(arguments)
                result = {
                    "content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False, indent=2)}]
                }
            except ValueError as exc:
                result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
            except (OSError, sqlite3.Error, KeyError, TypeError) as exc:
                result = {"isError": True, "content": [{"type": "text", "text": f"Telemetry read error: {exc}"}]}
    else:
        return dict(packet, error={"code": -32601, "message": "Method not found."})

    return dict(packet, result=result)


def main() -> int:
    while line := sys.stdin.buffer.readline(MAX_REQUEST_BYTES + 1):
        if len(line) > MAX_REQUEST_BYTES:
            break
        try:
            reply = respond(json.loads(line))
        except (UnicodeError, ValueError, RecursionError):
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON."}}
        if reply is not None:
            print(json.dumps(reply, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
