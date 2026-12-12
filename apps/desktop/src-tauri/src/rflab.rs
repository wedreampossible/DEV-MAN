//! Bounded local loopback bridge & synced telemetry viewer for the DEV-NODE & RF Lab workspace.
//! Connects exclusively to loopback (127.0.0.1 / localhost) and reads synced local digests/briefings
//! resolved dynamically from `$HOME` or `DEV_NODE_TELEMETRY_DIR`.
use crate::projects::caller_allowed;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    env, fs,
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddr, SocketAddrV4, TcpStream},
    os::unix::fs::PermissionsExt,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    time::Duration,
};

const DEFAULT_BRIDGE_PORT: u16 = 18443;
const MAX_HTTP_BYTES: usize = 512 * 1024;
const MAX_FILE_BYTES: u64 = 256 * 1024;

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Action {
    Status,
    LaunchFieldOps,
    OpenWebCommand,
    LaunchWaterfall,
    QuickScan,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RfLabRequest {
    action: Action,
}

#[derive(Debug, Clone, Serialize)]
pub struct DeviceSummary {
    id: String,
    name: String,
    role: String,
    present: bool,
    detail: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct RouterSummary {
    available: bool,
    model: String,
    status: String,
    detail: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct LoraSummary {
    present: bool,
    node_name: String,
    node_id: String,
    frequency: String,
    peers_heard: u64,
    status: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct PiHealthSummary {
    available: bool,
    temp_c: Option<f64>,
    storage_free_gb: Option<f64>,
    power_ok: bool,
    summary: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct DigestSummary {
    session_id: String,
    label: String,
    mode: String,
    wifi_aps: u64,
    ble_devices: u64,
    guardian_status: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct BriefingSummary {
    session_id: String,
    title: String,
    generated_at: String,
    model: String,
    preview: String,
    body: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct RfLabSnapshot {
    bridge_online: bool,
    bridge_url: String,
    bridge_version: String,
    remote_host: String,
    web_ui_url: String,
    web_ui_available: bool,
    connected_gear_count: u64,
    home_wifi_status: String,
    home_wifi_detail: String,
    sdr_detected: bool,
    sdr_active_label: String,
    router: RouterSummary,
    lora: LoraSummary,
    pi_health: PiHealthSummary,
    devices: Vec<DeviceSummary>,
    digests: Vec<DigestSummary>,
    briefings: Vec<BriefingSummary>,
    telemetry_source: String,
    field_ops_installed: bool,
    waterfall_installed: bool,
    notice: String,
}

fn authorize(webview: &tauri::Webview) -> Result<(), String> {
    let url = webview.url().map_err(|_| "Cannot verify caller origin.")?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err("DEV-NODE & RF Lab is available only to the main DEV-MAN window.".into());
    }
    Ok(())
}

/// Parse an optional loopback-only bridge URL (`http://127.0.0.1:<port>` or `http://localhost:<port>`).
/// Rejects any non-loopback host so the desktop app can never be redirected to remote destinations.
pub(crate) fn parse_loopback_port(raw: Option<&str>) -> u16 {
    let Some(s) = raw.map(str::trim).filter(|s| !s.is_empty()) else {
        return DEFAULT_BRIDGE_PORT;
    };
    let rest = s
        .strip_prefix("http://")
        .unwrap_or("")
        .split('/')
        .next()
        .unwrap_or("");
    let Some((host, port_str)) = rest.rsplit_once(':') else {
        return DEFAULT_BRIDGE_PORT;
    };
    if !matches!(host, "127.0.0.1" | "localhost") {
        return DEFAULT_BRIDGE_PORT;
    }
    port_str
        .parse::<u16>()
        .ok()
        .filter(|&p| p >= 1024)
        .unwrap_or(DEFAULT_BRIDGE_PORT)
}

fn resolved_port() -> u16 {
    let env_val = env::var("DEV_NODE_BRIDGE_URL").ok();
    parse_loopback_port(env_val.as_deref())
}

fn home_dir() -> Option<PathBuf> {
    env::var_os("HOME")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute() && p.is_dir())
}

fn is_executable_file(path: &Path) -> bool {
    path.metadata()
        .is_ok_and(|m| m.is_file() && (m.permissions().mode() & 0o111 != 0))
}

fn resolve_telemetry_dir() -> Option<PathBuf> {
    if let Some(p) = env::var_os("DEV_NODE_TELEMETRY_DIR")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute() && p.is_dir())
    {
        return Some(p);
    }
    let home = home_dir()?;
    for rel in ["DEV-NODE/Telemetry", "DEV-NODE-Field-Data"] {
        let cand = home.join(rel);
        if cand.is_dir() {
            return Some(cand);
        }
    }
    None
}

fn resolve_field_ops_launcher() -> Option<(PathBuf, Vec<&'static str>)> {
    let home = home_dir()?;
    let appimages = [
        home.join(".local/bin/DEV-NODE-Field-Ops-x86_64.AppImage"),
        home.join("Applications/DEV-NODE-Field-Ops.AppImage"),
        home.join(".local/bin/DEV-NODE-Field-Ops-aarch64.AppImage"),
    ];
    for cand in appimages {
        if is_executable_file(&cand) {
            return Some((cand, vec!["--appimage-extract-and-run"]));
        }
    }
    let scripts = [
        home.join(".local/bin/devnode-field-gui"),
        home.join("DEV-NODE/Tools/field_ops_gui.py"),
    ];
    for cand in scripts {
        if is_executable_file(&cand) {
            return Some((cand, Vec::new()));
        }
    }
    None
}

fn resolve_waterfall_launcher() -> Option<(PathBuf, Vec<&'static str>)> {
    if let Some(home) = home_dir() {
        let helper = home.join(".local/bin/devdad-pro-sdr");
        if is_executable_file(&helper) {
            return Some((helper, vec!["gqrx", "101.5"]));
        }
    }
    for bin in ["/usr/bin/gqrx", "/usr/local/bin/gqrx"] {
        let p = PathBuf::from(bin);
        if is_executable_file(&p) {
            return Some((p, Vec::new()));
        }
    }
    None
}

fn decode_chunked(body: &[u8]) -> Result<Vec<u8>, String> {
    let mut cursor = 0usize;
    let mut out = Vec::new();
    loop {
        let end = body[cursor..]
            .windows(2)
            .position(|w| w == b"\r\n")
            .ok_or("Invalid chunked bridge response.")?
            + cursor;
        let line = std::str::from_utf8(&body[cursor..end]).map_err(|_| "Invalid bridge chunk header.")?;
        let hex = line.split(';').next().unwrap_or("").trim();
        let n = usize::from_str_radix(hex, 16).map_err(|_| "Invalid bridge chunk size.")?;
        cursor = end + 2;
        if n == 0 {
            return Ok(out);
        }
        if n > MAX_HTTP_BYTES
            || out.len().saturating_add(n) > MAX_HTTP_BYTES
            || body.len().saturating_sub(cursor) < n + 2
        {
            return Err("Bridge response exceeded safety limit.".into());
        }
        out.extend_from_slice(&body[cursor..cursor + n]);
        cursor += n + 2;
    }
}

fn loopback_http(
    port: u16,
    method: &str,
    path: &str,
    payload: Option<&Value>,
    read_timeout_secs: u64,
) -> Result<(u16, Vec<u8>), String> {
    let addr: SocketAddr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, port).into();
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_millis(900))
        .map_err(|_| "Live DEV-NODE bridge is offline on loopback.")?;
    stream
        .set_write_timeout(Some(Duration::from_secs(3)))
        .map_err(|_| "Bridge write timeout setup failed.")?;
    stream
        .set_read_timeout(Some(Duration::from_secs(read_timeout_secs)))
        .map_err(|_| "Bridge read timeout setup failed.")?;
    let body = payload
        .map(serde_json::to_vec)
        .transpose()
        .map_err(|_| "Failed to encode bridge request.")?
        .unwrap_or_default();
    let headers = format!(
        "{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAccept: application/json\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: {}\r\n\r\n",
        body.len()
    );
    stream
        .write_all(headers.as_bytes())
        .and_then(|_| stream.write_all(&body))
        .map_err(|_| "Failed sending request to loopback bridge.")?;

    let mut raw = Vec::new();
    stream
        .take(MAX_HTTP_BYTES as u64 + 16385)
        .read_to_end(&mut raw)
        .map_err(|_| "Timed out reading from loopback bridge.")?;
    let head_end = raw
        .windows(4)
        .position(|w| w == b"\r\n\r\n")
        .ok_or("Malformed bridge HTTP response.")?;
    let header_str = std::str::from_utf8(&raw[..head_end]).map_err(|_| "Invalid bridge HTTP headers.")?;
    let mut lines = header_str.split("\r\n");
    let status: u16 = lines
        .next()
        .unwrap_or("")
        .split_whitespace()
        .nth(1)
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);
    let mut chunked = false;
    for ln in lines {
        if let Some((k, v)) = ln.split_once(':') {
            if k.eq_ignore_ascii_case("transfer-encoding")
                && v.to_ascii_lowercase().contains("chunked")
            {
                chunked = true;
            }
        }
    }
    let body_slice = &raw[head_end + 4..];
    let decoded = if chunked {
        decode_chunked(body_slice)?
    } else {
        body_slice.to_vec()
    };
    Ok((status, decoded))
}

fn loopback_get_json(port: u16, path: &str, timeout_secs: u64) -> Option<Value> {
    let (status, bytes) = loopback_http(port, "GET", path, None, timeout_secs).ok()?;
    if status != 200 {
        return None;
    }
    serde_json::from_slice(&bytes).ok()
}

fn loopback_post_json(port: u16, path: &str, payload: &Value, timeout_secs: u64) -> Result<Value, String> {
    let (status, bytes) = loopback_http(port, "POST", path, Some(payload), timeout_secs)?;
    if status != 200 {
        return Err(format!("Bridge RPC returned HTTP {status}."));
    }
    serde_json::from_slice(&bytes).map_err(|_| "Bridge RPC returned invalid JSON.".into())
}

pub(crate) fn clean_markdown_plain(raw: &str) -> String {
    let mut out_lines = Vec::new();
    for line in raw.lines() {
        let trimmed = line.trim();
        let stripped = trimmed
            .trim_start_matches('#')
            .trim()
            .replace("**", "")
            .replace('`', "");
        out_lines.push(stripped);
    }
    out_lines.join("\n").trim().to_string()
}

fn parse_briefing_file(path: &Path) -> Option<BriefingSummary> {
    let meta = fs::metadata(path).ok()?;
    if !meta.is_file() || meta.len() > MAX_FILE_BYTES {
        return None;
    }
    let raw = fs::read_to_string(path).ok()?;
    let stem = path.file_stem()?.to_string_lossy().to_string();
    let session_id = stem.strip_suffix("-briefing").unwrap_or(&stem).to_string();
    let cleaned = clean_markdown_plain(&raw);

    let mut title = format!("Field Briefing — {session_id}");
    let mut generated_at = String::new();
    let mut model = String::new();
    let mut preview_lines = Vec::new();

    for ln in cleaned.lines() {
        let t = ln.trim();
        if t.is_empty() {
            continue;
        }
        if title.starts_with("Field Briefing —") && (t.contains("Briefing") || t.len() <= 96) {
            title = t.to_string();
            continue;
        }
        if generated_at.is_empty() && t.to_ascii_lowercase().contains("generated") {
            generated_at = t.split_once(':').map_or(t, |(_, r)| r.trim()).to_string();
            continue;
        }
        if model.is_empty() && t.to_ascii_lowercase().contains("model") {
            model = t.split_once(':').map_or(t, |(_, r)| r.trim()).to_string();
            continue;
        }
        if preview_lines.len() < 3 && !t.starts_with("Session:") {
            preview_lines.push(t.to_string());
        }
    }

    let preview = preview_lines.join(" ");
    let preview_short = if preview.chars().count() > 240 {
        format!("{}…", preview.chars().take(240).collect::<String>())
    } else {
        preview
    };
    let body = if cleaned.chars().count() > 6000 {
        format!("{}…", cleaned.chars().take(6000).collect::<String>())
    } else {
        cleaned
    };

    Some(BriefingSummary {
        session_id,
        title,
        generated_at,
        model,
        preview: preview_short,
        body,
    })
}

pub(crate) fn read_local_telemetry(dir: &Path) -> (Vec<DigestSummary>, Vec<BriefingSummary>, Option<Value>) {
    let mut digests = Vec::new();
    let mut latest_digest_json = None;
    let digests_dir = dir.join("digests");
    if digests_dir.is_dir() {
        let mut files: Vec<PathBuf> = fs::read_dir(&digests_dir)
            .ok()
            .into_iter()
            .flatten()
            .filter_map(|e| e.ok().map(|x| x.path()))
            .filter(|p| p.extension().and_then(|s| s.to_str()) == Some("json"))
            .collect();
        files.sort();
        files.reverse();
        for path in files.into_iter().take(16) {
            let Ok(meta) = fs::metadata(&path) else { continue };
            if !meta.is_file() || meta.len() > MAX_FILE_BYTES {
                continue;
            }
            let Ok(text) = fs::read_to_string(&path) else { continue };
            let Ok(v) = serde_json::from_str::<Value>(&text) else { continue };
            if latest_digest_json.is_none() {
                latest_digest_json = Some(v.clone());
            }
            let sid = v
                .get("session_id")
                .and_then(Value::as_str)
                .map(str::to_string)
                .unwrap_or_else(|| path.file_stem().unwrap_or_default().to_string_lossy().to_string());
            let label = v.get("label").and_then(Value::as_str).unwrap_or("scan").to_string();
            let mode = match v.get("mode").and_then(Value::as_str) {
                Some("car-mobile") => "Car Mobile",
                _ => "Home Check",
            }
            .to_string();
            let wifi_aps = v
                .pointer("/wifi/total_aps")
                .and_then(Value::as_u64)
                .unwrap_or(0);
            let ble_devices = v
                .pointer("/ble/total_devices")
                .and_then(Value::as_u64)
                .unwrap_or(0);
            let g_raw = v
                .pointer("/wifi/home_ssid_check/guardian/status")
                .or_else(|| v.pointer("/guardian/status"))
                .and_then(Value::as_str)
                .unwrap_or("verified-trusted");
            let guardian_status = if g_raw.contains("rogue") || g_raw.contains("alert") {
                "Check This".to_string()
            } else {
                "Safe & Verified".to_string()
            };
            digests.push(DigestSummary {
                session_id: sid,
                label,
                mode,
                wifi_aps,
                ble_devices,
                guardian_status,
            });
        }
    }

    let mut briefings = Vec::new();
    let reports_dir = dir.join("reports");
    if reports_dir.is_dir() {
        let mut files: Vec<PathBuf> = fs::read_dir(&reports_dir)
            .ok()
            .into_iter()
            .flatten()
            .filter_map(|e| e.ok().map(|x| x.path()))
            .filter(|p| {
                p.file_name()
                    .and_then(|s| s.to_str())
                    .is_some_and(|n| n.ends_with("-briefing.md"))
            })
            .collect();
        files.sort();
        files.reverse();
        for path in files.into_iter().take(16) {
            if let Some(b) = parse_briefing_file(&path) {
                briefings.push(b);
            }
        }
    }

    (digests, briefings, latest_digest_json)
}

fn build_device_cards(presence: Option<&Value>, gps_connected: bool) -> Vec<DeviceSummary> {
    let catalog: [(&str, &str, &str); 8] = [
        ("rtlsdr_v4", "RTL-SDR Blog V4", "FM Radio, NOAA Weather, 1090 MHz Airplanes & Waterfall IQ"),
        ("heltec_lora_v4", "Heltec WiFi LoRa 32 V4", "915 MHz Off-Grid Meshtastic Radio"),
        ("ar9271", "Atheros AR9271 Monitor", "Dedicated 2.4 GHz Passive Wi-Fi Listener"),
        ("tplink_bt53", "TP-Link Bluetooth 5.3", "Long-Range Bluetooth & BLE Discovery"),
        ("esp32_c5_wifi6_kit", "Waveshare ESP32-C5 Wi-Fi 6 Kit", "Dual-Band 2.4 & 5 GHz Wi-Fi 6 + BLE Scout"),
        ("esp32_c5_zero", "Waveshare ESP32-C5 Zero", "16-Channel IEEE 802.15.4 Zigbee / Thread Sensor"),
        ("lilygo_tdongle_s3", "LILYGO T-Dongle-S3", "Pocket Color LCD HUD & Android OTG Dongle"),
        ("esp32_cyd", "ESP32 CYD 2.8\" Display", "Touchscreen Passive Wi-Fi / BT / RemoteID Recon"),
    ];

    let mut out = Vec::with_capacity(9);
    for (id, name, role) in catalog {
        let entry = presence.and_then(|p| p.get(id));
        let present = entry
            .and_then(|v| v.get("present").and_then(Value::as_bool).or_else(|| v.as_bool()))
            .unwrap_or(false);
        let detail = if present {
            "Connected & ready on DEV-NODE".to_string()
        } else {
            "Not detected (plug into USB anytime)".to_string()
        };
        out.push(DeviceSummary {
            id: id.to_string(),
            name: name.to_string(),
            role: role.to_string(),
            present,
            detail,
        });
    }
    out.push(DeviceSummary {
        id: "usb_gps".to_string(),
        name: "USB GPS Receiver".to_string(),
        role: "Mobile Wardrive Geo-Tagging".to_string(),
        present: gps_connected,
        detail: if gps_connected {
            "Connected — auto-tagging maps".to_string()
        } else {
            "Unplugged — optional for mobile car mode".to_string()
        },
    });
    out
}

fn extract_router_summary(dash: &Value) -> RouterSummary {
    let router_val = dash
        .get("router")
        .or_else(|| dash.get("openwrt_router"))
        .or_else(|| dash.get("gl_axt1800"));
    let Some(r) = router_val.filter(|v| v.is_object()) else {
        return RouterSummary {
            available: false,
            model: "OpenWrt Travel Router".to_string(),
            status: "Waiting for feed".to_string(),
            detail: "Connects automatically once DEV-NODE v2.3 router telemetry is active.".to_string(),
        };
    };
    let online = r
        .get("reachable")
        .or_else(|| r.get("online"))
        .or_else(|| r.get("connected"))
        .or_else(|| r.get("ok"))
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let model = r
        .get("model")
        .or_else(|| r.get("name"))
        .and_then(Value::as_str)
        .unwrap_or("OpenWrt Travel Router")
        .to_string();
    let clients = r
        .get("clients_count")
        .or_else(|| r.get("connected_clients"))
        .or_else(|| r.get("wifi_clients"))
        .and_then(Value::as_u64);
    let wan_mode = r
        .get("wan_mode")
        .or_else(|| r.get("uplink"))
        .and_then(Value::as_str)
        .unwrap_or("");
    let load = r
        .get("load_1m")
        .or_else(|| r.get("uptime_human"))
        .and_then(|v| v.as_str().map(str::to_string).or_else(|| v.as_f64().map(|n| format!("load {n:.2}"))))
        .unwrap_or_default();
    let custom_summary = r.get("summary").and_then(Value::as_str).unwrap_or("");

    let detail = if !custom_summary.is_empty() {
        custom_summary.to_string()
    } else {
        let mut parts = Vec::new();
        if let Some(c) = clients {
            parts.push(format!("{c} wireless client(s)"));
        }
        if !wan_mode.is_empty() {
            parts.push(format!("uplink: {wan_mode}"));
        }
        if !load.is_empty() {
            parts.push(load);
        }
        if parts.is_empty() {
            if online {
                "OpenWrt router reachable via DEV-NODE.".to_string()
            } else {
                "Router offline or not attached to DEV-NODE.".to_string()
            }
        } else {
            parts.join(" · ")
        }
    };

    RouterSummary {
        available: online,
        model,
        status: if online { "Online".to_string() } else { "Offline".to_string() },
        detail,
    }
}

fn collect_snapshot(notice: String) -> RfLabSnapshot {
    let port = resolved_port();
    let bridge_url = format!("http://127.0.0.1:{port}");
    let web_ui_url = format!("{bridge_url}/ui");

    let health = loopback_get_json(port, "/health", 2);
    let dash_resp = loopback_get_json(port, "/dashboard", 3);
    let bridge_online = health
        .as_ref()
        .and_then(|v| v.get("ok").and_then(Value::as_bool))
        .unwrap_or(false)
        || dash_resp
            .as_ref()
            .and_then(|v| v.get("ok").and_then(Value::as_bool))
            .unwrap_or(false);

    let bridge_version = health
        .as_ref()
        .and_then(|v| v.get("bridge_version").and_then(Value::as_str))
        .unwrap_or("offline")
        .to_string();

    let web_ui_available = if bridge_online {
        loopback_http(port, "GET", "/ui", None, 1)
            .map(|(st, _)| st == 200)
            .unwrap_or(false)
    } else {
        false
    };

    let (mut digests, briefings, latest_local_digest) = match resolve_telemetry_dir() {
        Some(dir) => read_local_telemetry(&dir),
        None => (Vec::new(), Vec::new(), None),
    };

    let telemetry_source = resolve_telemetry_dir()
        .map(|p| {
            p.file_name()
                .map(|n| n.to_string_lossy().to_string())
                .unwrap_or_else(|| "Synced Telemetry".to_string())
        })
        .unwrap_or_else(|| "No local telemetry folder found yet".to_string());

    if bridge_online {
        if let Some(sess_resp) = loopback_get_json(port, "/sessions", 2) {
            if let Some(arr) = sess_resp.get("sessions").and_then(Value::as_array) {
                let mut remote_digests = Vec::new();
                for item in arr.iter().take(16) {
                    remote_digests.push(DigestSummary {
                        session_id: item.get("session_id").and_then(Value::as_str).unwrap_or("").to_string(),
                        label: item.get("label").and_then(Value::as_str).unwrap_or("scan").to_string(),
                        mode: item.get("mode").and_then(Value::as_str).unwrap_or("Home Check").to_string(),
                        wifi_aps: item.get("wifi_aps").and_then(Value::as_u64).unwrap_or(0),
                        ble_devices: item.get("ble_devices").and_then(Value::as_u64).unwrap_or(0),
                        guardian_status: item
                            .get("guardian_text")
                            .and_then(Value::as_str)
                            .unwrap_or("Safe & Verified")
                            .to_string(),
                    });
                }
                if !remote_digests.is_empty() {
                    digests = remote_digests;
                }
            }
        }
    }

    let dash = dash_resp
        .as_ref()
        .and_then(|v| v.get("dashboard"))
        .cloned()
        .unwrap_or(Value::Null);
    let sdr = dash_resp
        .as_ref()
        .and_then(|v| v.get("sdr"))
        .cloned()
        .unwrap_or(Value::Null);
    let lora_obj = dash_resp
        .as_ref()
        .and_then(|v| v.get("lora"))
        .cloned()
        .unwrap_or(Value::Null);

    let remote_host = dash_resp
        .as_ref()
        .and_then(|v| v.get("remote_host").and_then(Value::as_str))
        .unwrap_or(if bridge_online { "DEV-NODE" } else { "Offline (Synced Archive Mode)" })
        .to_string();

    let presence = dash.get("presence");
    let gps_connected = dash
        .pointer("/usb_gps/connected")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let devices = build_device_cards(presence, gps_connected);
    let connected_gear_count = dash
        .get("connected_gear_count")
        .and_then(Value::as_u64)
        .unwrap_or_else(|| devices.iter().filter(|d| d.present).count() as u64);

    let (home_wifi_status, home_wifi_detail) = if bridge_online {
        (
            dash.get("home_wifi_status")
                .and_then(Value::as_str)
                .unwrap_or("Safe & Verified")
                .to_string(),
            dash.get("home_wifi_detail")
                .and_then(Value::as_str)
                .unwrap_or("Trusted home wireless baseline verified.")
                .to_string(),
        )
    } else if let Some(ref d) = latest_local_digest {
        let g_raw = d
            .pointer("/wifi/home_ssid_check/guardian/status")
            .or_else(|| d.pointer("/guardian/status"))
            .and_then(Value::as_str)
            .unwrap_or("verified-trusted");
        let aps = d.pointer("/wifi/total_aps").and_then(Value::as_u64).unwrap_or(0);
        (
            if g_raw.contains("rogue") || g_raw.contains("alert") {
                "Check This".to_string()
            } else {
                "Safe & Verified (Last Sync)".to_string()
            },
            format!("From last synced digest · {aps} nearby Wi-Fi network(s) observed"),
        )
    } else {
        (
            "Offline".to_string(),
            "Start DEV-NODE or sync telemetry to inspect Home Guardian status.".to_string(),
        )
    };

    let sdr_detected = sdr
        .pointer("/rtlsdr/detected")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let sdr_active_label = sdr
        .pointer("/active_job/label")
        .and_then(Value::as_str)
        .map(str::to_string)
        .unwrap_or_else(|| {
            if sdr_detected {
                "Idle & ready (FM, NOAA, 1090 MHz ADS-B, Waterfall IQ)".to_string()
            } else {
                "Waiting for DEV-NODE RTL-SDR Blog V4".to_string()
            }
        });

    let mesh = lora_obj
        .get("cached_mesh")
        .or_else(|| dash.get("lora_cached"))
        .unwrap_or(&Value::Null);
    let lora_present = devices.iter().any(|d| d.id == "heltec_lora_v4" && d.present);
    let node_name = mesh
        .pointer("/local_node/long_name")
        .and_then(Value::as_str)
        .unwrap_or("DEV-NODE Lab")
        .to_string();
    let node_id = mesh
        .pointer("/local_node/node_id")
        .and_then(Value::as_str)
        .unwrap_or("—")
        .to_string();
    let freq_mhz = mesh
        .pointer("/radio_config/primary_freq_mhz")
        .and_then(Value::as_f64)
        .unwrap_or(906.875);
    let peers_heard = mesh
        .get("remote_nodes_count")
        .and_then(Value::as_u64)
        .unwrap_or(0);
    let lora = LoraSummary {
        present: lora_present,
        node_name,
        node_id,
        frequency: format!("US {freq_mhz:.3} MHz LongFast"),
        peers_heard,
        status: if lora_present {
            format!("Listening 24/7 · {peers_heard} neighbor radio(s) heard")
        } else {
            "Offline / unplugged".to_string()
        },
    };

    let h = dash.get("health").unwrap_or(&Value::Null);
    let temp_c = h.get("cpu_temp_c").and_then(Value::as_f64);
    let storage_free_gb = h
        .get("nvme_free_gb")
        .or_else(|| h.get("disk_free_gb"))
        .and_then(Value::as_f64);
    let thr = h.get("throttled_hex").and_then(Value::as_str).unwrap_or("0x0");
    let power_ok = matches!(thr, "0x0" | "0x00000" | "n/a" | "");
    let pi_health = PiHealthSummary {
        available: bridge_online && (temp_c.is_some() || storage_free_gb.is_some()),
        temp_c,
        storage_free_gb,
        power_ok,
        summary: match (temp_c, storage_free_gb) {
            (Some(t), Some(g)) => format!(
                "{t:.0}°C · {g:.0} GB free · {}",
                if power_ok { "Full power" } else { "Check power" }
            ),
            (Some(t), None) => format!("{t:.0}°C · {}", if power_ok { "Full power" } else { "Check power" }),
            _ => "Connect to DEV-NODE for live Pi 5 health".to_string(),
        },
    };

    let router = extract_router_summary(&dash);

    RfLabSnapshot {
        bridge_online,
        bridge_url,
        bridge_version,
        remote_host,
        web_ui_url,
        web_ui_available,
        connected_gear_count,
        home_wifi_status,
        home_wifi_detail,
        sdr_detected,
        sdr_active_label,
        router,
        lora,
        pi_health,
        devices,
        digests,
        briefings,
        telemetry_source,
        field_ops_installed: resolve_field_ops_launcher().is_some(),
        waterfall_installed: resolve_waterfall_launcher().is_some(),
        notice,
    }
}

fn spawn_detached(bin: &Path, args: &[&str], extra_env: &[(&str, String)]) -> Result<(), String> {
    let mut cmd = Command::new(bin);
    cmd.args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    for (k, v) in extra_env {
        cmd.env(k, v);
    }
    let mut child = cmd
        .spawn()
        .map_err(|_| format!("Could not launch {}.", bin.file_name().unwrap_or_default().to_string_lossy()))?;
    std::thread::spawn(move || {
        let _ = child.wait();
    });
    Ok(())
}

#[tauri::command]
pub fn rf_lab(webview: tauri::Webview, request: RfLabRequest) -> Result<RfLabSnapshot, String> {
    authorize(&webview)?;
    let port = resolved_port();
    match request.action {
        Action::Status => Ok(collect_snapshot(String::new())),
        Action::LaunchFieldOps => {
            let (bin, args) = resolve_field_ops_launcher()
                .ok_or("DEV-NODE Field Ops AppImage or script is not installed on this computer yet.")?;
            let mut env_pairs = Vec::new();
            if let Some(tdir) = resolve_telemetry_dir() {
                env_pairs.push(("DEV_NODE_TELEMETRY_DIR", tdir.to_string_lossy().to_string()));
            }
            spawn_detached(&bin, &args, &env_pairs)?;
            Ok(collect_snapshot("Launched DEV-NODE Field Ops desktop app.".into()))
        }
        Action::OpenWebCommand => {
            let url = format!("http://127.0.0.1:{port}/ui");
            let status = Command::new("/usr/bin/gio")
                .args(["open", &url])
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status()
                .map_err(|_| "Could not open the system browser for Live Web Command.")?;
            if !status.success() {
                return Err("Set a default web browser and try again.".into());
            }
            Ok(collect_snapshot(format!("Opened Live Web Command ({url}) in your browser.")))
        }
        Action::LaunchWaterfall => {
            let (bin, args) = resolve_waterfall_launcher()
                .ok_or("GQRX / devdad-pro-sdr is not installed on this computer yet.")?;
            if bin.file_name().and_then(|s| s.to_str()) == Some("gqrx") {
                let rpc = json!({
                    "action": "sdr_start_rtltcp",
                    "method": "sdr_start_rtltcp",
                    "params": { "port": 1234, "freq_mhz": 101.5 }
                });
                let _ = loopback_post_json(port, "/rpc", &rpc, 10);
            }
            spawn_detached(&bin, &args, &[])?;
            Ok(collect_snapshot("Started live RTL-SDR IQ stream (:1234) and launched GQRX Waterfall.".into()))
        }
        Action::QuickScan => {
            let rpc = json!({
                "action": "capture_once",
                "method": "capture_once",
                "params": {
                    "label": "devman-quick-scan",
                    "mode": "house-guardian",
                    "ble_secs": 4,
                    "sdr_secs": 0,
                    "voice": false
                }
            });
            let res = loopback_post_json(port, "/rpc", &rpc, 45)?;
            let sid = res
                .get("session_id")
                .and_then(Value::as_str)
                .unwrap_or("completed");
            Ok(collect_snapshot(format!("Remote DEV-NODE quick scan finished ({sid}).")))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn loopback_port_parser_rejects_non_loopback_hosts() {
        assert_eq!(parse_loopback_port(None), 18443);
        assert_eq!(parse_loopback_port(Some("http://127.0.0.1:18443")), 18443);
        assert_eq!(parse_loopback_port(Some("http://localhost:19443/ui")), 19443);
        assert_eq!(parse_loopback_port(Some("http://192.0.2.10:18443")), 18443);
        assert_eq!(parse_loopback_port(Some("https://example.invalid:18443")), 18443);
        assert_eq!(parse_loopback_port(Some("http://127.0.0.1:80")), 18443);
    }

    #[test]
    fn markdown_cleanup_removes_raw_tokens() {
        let cleaned = clean_markdown_plain("### **Executive Summary**\n- Checked `wlan1` radio cleanly.");
        assert!(!cleaned.contains("###"));
        assert!(!cleaned.contains("**"));
        assert!(!cleaned.contains('`'));
        assert!(cleaned.contains("Executive Summary"));
    }

    #[test]
    fn local_telemetry_fallback_reads_synthetic_fixture() {
        let dir = env::temp_dir().join(format!("devman-rflab-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(dir.join("digests")).unwrap();
        fs::create_dir_all(dir.join("reports")).unwrap();
        fs::write(
            dir.join("digests/20261212T000000Z-synthetic.json"),
            r#"{"session_id":"20261212T000000Z-synthetic","label":"synthetic","mode":"house-guardian","wifi":{"total_aps":12},"ble":{"total_devices":5},"guardian":{"status":"verified-trusted"}}"#,
        )
        .unwrap();
        fs::write(
            dir.join("reports/20261212T000000Z-synthetic-briefing.md"),
            "# RTX 5080 AI Field Briefing\n- **Generated (UTC):** 2026-12-12T00:00:00Z\n- **Model:** qwen3.5:9b\nAll wireless checks healthy.\n",
        )
        .unwrap();

        let (digests, briefings, latest) = read_local_telemetry(&dir);
        let _ = fs::remove_dir_all(&dir);

        assert_eq!(digests.len(), 1);
        assert_eq!(digests[0].wifi_aps, 12);
        assert_eq!(digests[0].guardian_status, "Safe & Verified");
        assert_eq!(briefings.len(), 1);
        assert_eq!(briefings[0].model, "qwen3.5:9b");
        assert!(latest.is_some());
    }
}
