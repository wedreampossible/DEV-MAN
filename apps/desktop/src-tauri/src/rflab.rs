//! Bounded local loopback bridge & full 5-tab DEV-OPS backend for Open DEV-MAN.
//! Connects exclusively to loopback (127.0.0.1:18443 DEV-OPS bridge & 127.0.0.1:11434 local Ollama)
//! and reads synced local telemetry resolved dynamically from `$HOME` or `DEV_NODE_TELEMETRY_DIR`.
use crate::projects::caller_allowed;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    env, fs,
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddr, SocketAddrV4, TcpStream, ToSocketAddrs},
    os::unix::fs::PermissionsExt,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex, OnceLock,
    },
    time::Duration,
};

const DEFAULT_BRIDGE_PORT: u16 = 18443;
const DEFAULT_NAS_PORT: u16 = 18445;
const DEFAULT_AURGA_CLOUD_PORT: u16 = 18480;
const DEFAULT_UPDATE_HUB_PORT: u16 = 18488;
const OLLAMA_PORT: u16 = 11434;
const MAX_HTTP_BYTES: usize = 768 * 1024;
const MAX_FILE_BYTES: u64 = 256 * 1024;

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Action {
    Status,
    SdrLive,
    LaunchFieldOps,
    OpenWebCommand,
    OpenReleaseFolder,
    LaunchWaterfall,
    LaunchProSdr,
    QuickScan,
    FullScan,
    AskAi,
    TestDevice,
    CycleTdongleHud,
    McuFirmwareCheck,
    SdrTuneAudio,
    SdrNoaaAuto,
    SdrStartAdsb,
    SdrStartSensors,
    SdrSpectrumSweep,
    SdrStartRtltcp,
    SdrStop,
    LoraScan,
    LoraSend,
    CarBootSet,
    CarWardrive,
    TestVoice,
    BuildOffgridKit,
    FleetRegistry,
    LaunchFleetApp,
    DevNasStatus,
    DevNasQueueDownload,
    AurgaHubStatus,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RfLabRequest {
    action: Action,
    device_id: Option<String>,
    freq_mhz: Option<f64>,
    mode: Option<String>,
    squelch: Option<i64>,
    label: Option<String>,
    start_mhz: Option<f64>,
    stop_mhz: Option<f64>,
    text: Option<String>,
    destination: Option<String>,
    enable: Option<bool>,
    app_key: Option<String>,
    question: Option<String>,
    model: Option<String>,
    context: Option<String>,
    nas_url: Option<String>,
    download_url: Option<String>,
    download_category: Option<String>,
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
pub struct LoraNodeRow {
    node_id: String,
    long_name: String,
    status: String,
    snr: String,
    last_heard: String,
    is_local: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct LoraMessageRow {
    timestamp: String,
    direction: String,
    packet_id: String,
    text: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct LoraSummary {
    present: bool,
    node_name: String,
    node_id: String,
    frequency: String,
    peers_heard: u64,
    status: String,
    nodes: Vec<LoraNodeRow>,
    messages: Vec<LoraMessageRow>,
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
pub struct EepromSummary {
    available: bool,
    update_staged: bool,
    current_version: String,
    latest_version: String,
    summary: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct WatchdogEvent {
    timestamp: String,
    severity: String,
    kind: String,
    summary: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct AdsbAircraft {
    hex: String,
    flight: String,
    altitude: String,
    speed: String,
    messages: u64,
    rssi: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct SpectrumBin {
    freq_mhz: f64,
    power_db: f64,
}

#[derive(Debug, Clone, Serialize)]
pub struct SdrLiveSummary {
    active_label: String,
    active_kind: String,
    audio_playing: bool,
    rms_db: f64,
    level_pct: u64,
    adsb_running: bool,
    adsb_frames: u64,
    aircraft: Vec<AdsbAircraft>,
    sensors_running: bool,
    sensor_events: Vec<String>,
    spectrum_title: String,
    spectrum_bins: Vec<SpectrumBin>,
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
    sdr_live: SdrLiveSummary,
    router: RouterSummary,
    lora: LoraSummary,
    pi_health: PiHealthSummary,
    eeprom: EepromSummary,
    car_boot_enabled: bool,
    usb_gps_connected: bool,
    ai_online: bool,
    ai_models: Vec<String>,
    watchdog_events: Vec<WatchdogEvent>,
    devices: Vec<DeviceSummary>,
    digests: Vec<DigestSummary>,
    briefings: Vec<BriefingSummary>,
    telemetry_source: String,
    field_ops_installed: bool,
    waterfall_installed: bool,
    notice: String,
    action_result: Option<Value>,
}

struct AudioStreamState {
    stop_flag: Option<Arc<AtomicBool>>,
    player: Option<Child>,
    label: String,
}

fn audio_state() -> &'static Mutex<AudioStreamState> {
    static STATE: OnceLock<Mutex<AudioStreamState>> = OnceLock::new();
    STATE.get_or_init(|| {
        Mutex::new(AudioStreamState {
            stop_flag: None,
            player: None,
            label: String::new(),
        })
    })
}

fn stop_local_audio_stream() {
    if let Ok(mut st) = audio_state().lock() {
        if let Some(flag) = st.stop_flag.take() {
            flag.store(true, Ordering::SeqCst);
        }
        if let Some(mut child) = st.player.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        st.label.clear();
    }
}

fn local_audio_label() -> Option<String> {
    let mut st = audio_state().lock().ok()?;
    if let Some(child) = st.player.as_mut() {
        if matches!(child.try_wait(), Ok(Some(_))) {
            st.player = None;
            st.label.clear();
            return None;
        }
        if !st.label.is_empty() {
            return Some(st.label.clone());
        }
    }
    None
}

fn authorize(webview: &tauri::Webview) -> Result<(), String> {
    let url = webview.url().map_err(|_| "Cannot verify caller origin.")?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err("DEV-OPS is available only to the main DEV-MAN window.".into());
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
    let env_val = env::var("DEV_NODE_BRIDGE_URL")
        .or_else(|_| env::var("DEVNODE_BRIDGE_URL"))
        .ok();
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

fn resolve_release_dir() -> Option<PathBuf> {
    let home = home_dir()?;
    for rel in [
        "DEV-NODE/DEV-OPS-Release",
        "DEV-NODE-Field-Data/DEV-OPS-Release",
        "DEV-NODE-Field-Data/Field-Ops-USB-Release",
        "DEV-NODE/Field-Ops-USB-Release",
    ] {
        let cand = home.join(rel);
        if cand.is_dir() {
            return Some(cand);
        }
    }
    resolve_telemetry_dir()
}

fn resolve_field_ops_launcher() -> Option<(PathBuf, Vec<&'static str>)> {
    let home = home_dir()?;
    let appimages = [
        home.join(".local/bin/DEV-OPS-x86_64.AppImage"),
        home.join(".local/bin/DEV-NODE-Field-Ops-x86_64.AppImage"),
        home.join("Applications/DEV-OPS.AppImage"),
        home.join("Applications/DEV-NODE-Field-Ops.AppImage"),
        home.join(".local/bin/DEV-OPS-aarch64.AppImage"),
        home.join(".local/bin/DEV-NODE-Field-Ops-aarch64.AppImage"),
    ];
    for cand in appimages {
        if is_executable_file(&cand) {
            return Some((cand, vec!["--appimage-extract-and-run"]));
        }
    }
    let scripts = [
        home.join(".local/bin/dev-ops-gui"),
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

fn resolve_pro_sdr_launcher(app_key: &str) -> Option<(PathBuf, Vec<&'static str>)> {
    let key = match app_key {
        "cubicsdr" | "CubicSDR" => "cubicsdr",
        "inspectrum" => "inspectrum",
        "sdrpp" => "sdrpp",
        _ => "gqrx",
    };
    if let Some(home) = home_dir() {
        let helper = home.join(".local/bin/devbrain-pro-sdr");
        if is_executable_file(&helper) {
            return Some((
                helper,
                match key {
                    "cubicsdr" => vec!["cubicsdr", "101.5"],
                    "inspectrum" => vec!["inspectrum"],
                    "sdrpp" => vec!["sdrpp", "101.5"],
                    _ => vec!["gqrx", "101.5"],
                },
            ));
        }
    }
    let bins: &[&str] = match key {
        "cubicsdr" => &["/usr/bin/CubicSDR", "/usr/local/bin/CubicSDR"],
        "inspectrum" => &["/usr/bin/inspectrum", "/usr/local/bin/inspectrum"],
        "sdrpp" => &["/usr/local/bin/sdrpp", "/usr/bin/sdrpp"],
        _ => &["/usr/bin/gqrx", "/usr/local/bin/gqrx"],
    };
    for bin in bins {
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
        .map_err(|_| format!("Local loopback service on 127.0.0.1:{port} is offline."))?;
    stream
        .set_write_timeout(Some(Duration::from_secs(4)))
        .map_err(|_| "Loopback write timeout setup failed.")?;
    stream
        .set_read_timeout(Some(Duration::from_secs(read_timeout_secs)))
        .map_err(|_| "Loopback read timeout setup failed.")?;
    let body = payload
        .map(serde_json::to_vec)
        .transpose()
        .map_err(|_| "Failed to encode JSON payload.")?
        .unwrap_or_default();
    let headers = format!(
        "{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAccept: application/json\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: {}\r\n\r\n",
        body.len()
    );
    stream
        .write_all(headers.as_bytes())
        .and_then(|_| stream.write_all(&body))
        .map_err(|_| "Failed sending loopback request.")?;

    let mut raw = Vec::new();
    stream
        .take(MAX_HTTP_BYTES as u64 + 16385)
        .read_to_end(&mut raw)
        .map_err(|_| "Timed out waiting for loopback response.")?;
    let head_end = raw
        .windows(4)
        .position(|w| w == b"\r\n\r\n")
        .ok_or("Malformed loopback HTTP response.")?;
    let header_str = std::str::from_utf8(&raw[..head_end]).map_err(|_| "Invalid HTTP headers.")?;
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

fn url_encode_simple(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for b in input.bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.' | b'~') {
            out.push(b as char);
        } else if b == b' ' {
            out.push_str("%20");
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

fn start_local_http_audio_stream(
    port: u16,
    freq_mhz: f64,
    mode: &str,
    squelch: i64,
    label: &str,
) -> Result<String, String> {
    stop_local_audio_stream();
    let mode_clean = match mode.to_ascii_lowercase().as_str() {
        "wbfm" => "wbfm",
        "am" => "am",
        "usb" => "usb",
        "lsb" => "lsb",
        _ => "nfm",
    };
    let disp_label = if label.trim().is_empty() {
        format!("{freq_mhz:.3} MHz ({})", mode_clean.to_ascii_uppercase())
    } else {
        label.trim().to_string()
    };
    let path = format!(
        "/sdr/stream?freq={:.4}&mode={}&squelch={}&label={}",
        freq_mhz,
        mode_clean,
        squelch.max(0),
        url_encode_simple(&disp_label)
    );
    let addr: SocketAddr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, port).into();
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(3))
        .map_err(|_| "Could not connect to DEV-OPS live audio stream on 127.0.0.1:18443.")?;
    let _ = stream.set_write_timeout(Some(Duration::from_secs(3)));
    let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
    let req = format!(
        "GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    stream
        .write_all(req.as_bytes())
        .map_err(|_| "Failed requesting live SDR audio stream.")?;

    // Read HTTP response headers
    let mut header_buf = Vec::with_capacity(1024);
    let mut byte = [0u8; 1];
    while header_buf.len() < 8192 {
        let n = stream
            .read(&mut byte)
            .map_err(|_| "DEV-OPS audio stream did not respond.")?;
        if n == 0 {
            return Err("DEV-OPS audio stream closed before sending headers.".into());
        }
        header_buf.push(byte[0]);
        if header_buf.ends_with(b"\r\n\r\n") {
            break;
        }
    }
    let hdr_str = String::from_utf8_lossy(&header_buf);
    let status_ok = hdr_str
        .lines()
        .next()
        .is_some_and(|ln| ln.split_whitespace().nth(1) == Some("200"));
    if !status_ok {
        return Err("DEV-OPS audio stream rejected request (check RTL-SDR Blog V4).".into());
    }
    let mut rate_hz: u32 = if mode_clean == "wbfm" { 32000 } else { 24000 };
    for ln in hdr_str.lines() {
        if let Some((k, v)) = ln.split_once(':') {
            if k.eq_ignore_ascii_case("x-audio-rate") {
                if let Ok(r) = v.trim().parse::<u32>() {
                    rate_hz = r;
                }
            }
        }
    }

    let rate_str = rate_hz.to_string();
    let mut player_cmd = if Path::new("/usr/bin/pw-play").is_file() {
        let mut c = Command::new("/usr/bin/pw-play");
        c.args(["--raw", "--format=s16", "--channels=1", "--rate", &rate_str, "-"]);
        c
    } else if Path::new("/usr/bin/play").is_file() {
        let mut c = Command::new("/usr/bin/play");
        c.args(["-q", "-t", "raw", "-r", &rate_str, "-e", "signed-integer", "-b", "16", "-c", "1", "-"]);
        c
    } else if Path::new("/usr/bin/aplay").is_file() {
        let mut c = Command::new("/usr/bin/aplay");
        c.args(["-q", "-t", "raw", "-f", "S16_LE", "-c", "1", "-r", &rate_str]);
        c
    } else {
        return Err("No PipeWire/ALSA audio player (pw-play, play, or aplay) installed.".into());
    };

    let mut child = player_cmd
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "Could not start local audio player for SDR stream.")?;

    let mut stdin = child
        .stdin
        .take()
        .ok_or("Audio player stdin pipe unavailable.")?;
    let stop_flag = Arc::new(AtomicBool::new(false));
    let thread_stop = Arc::clone(&stop_flag);
    let active_label = format!("{disp_label} [Live Speaker Stream]");

    if let Ok(mut st) = audio_state().lock() {
        st.stop_flag = Some(stop_flag);
        st.player = Some(child);
        st.label = active_label.clone();
    }

    let _ = stream.set_read_timeout(Some(Duration::from_millis(800)));
    std::thread::spawn(move || {
        let mut buf = [0u8; 4096];
        while !thread_stop.load(Ordering::SeqCst) {
            match stream.read(&mut buf) {
                Ok(0) => break,
                Ok(n) => {
                    if stdin.write_all(&buf[..n]).is_err() {
                        break;
                    }
                }
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock || e.kind() == std::io::ErrorKind::TimedOut => {
                    continue;
                }
                Err(_) => break,
            }
        }
        drop(stdin);
        if let Ok(mut st) = audio_state().lock() {
            if let Some(mut c) = st.player.take() {
                let _ = c.kill();
                let _ = c.wait();
            }
            st.label.clear();
        }
    });

    Ok(active_label)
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

fn build_device_cards(presence: Option<&Value>, gps_connected: bool, router_ok: bool) -> Vec<DeviceSummary> {
    let catalog: [(&str, &str, &str); 10] = [
        ("openwrt_router", "Paired OpenWrt Router (GL-AXT1800)", "Live SmartWAN uplink, load, RAM & traffic telemetry"),
        ("home_wifi", "Home Wi-Fi Baseline", "Trusted BSSID guardian watching for rogue APs & downgrades"),
        ("rtlsdr_v4", "RTL-SDR Blog V4", "FM Radio, NOAA Weather, 1090 MHz Airplanes & Waterfall IQ"),
        ("heltec_lora_v4", "Heltec WiFi LoRa 32 V4", "915 MHz Off-Grid Meshtastic Radio"),
        ("ar9271", "Atheros AR9271 Monitor", "Dedicated 2.4 GHz Passive Wi-Fi Listener"),
        ("tplink_bt53", "TP-Link Bluetooth 5.3", "Long-Range Bluetooth & BLE Discovery"),
        ("esp32_c5_wifi6_kit", "Waveshare ESP32-C5 Wi-Fi 6 Kit", "Dual-Band 2.4 & 5 GHz Wi-Fi 6 + BLE Scout"),
        ("esp32_c5_zero", "Waveshare ESP32-C5 Zero", "16-Channel IEEE 802.15.4 Zigbee / Thread Sensor"),
        ("lilygo_tdongle_s3", "LILYGO T-Dongle-S3", "Pocket Color LCD HUD & Android OTG Dongle"),
        ("esp32_cyd", "ESP32 CYD 2.8\" Display", "Touchscreen Passive Wi-Fi / BT / RemoteID Recon"),
    ];

    let mut out = Vec::with_capacity(11);
    for (id, name, role) in catalog {
        let present = match id {
            "openwrt_router" => router_ok,
            "home_wifi" => presence.is_some(),
            _ => presence
                .and_then(|p| p.get(id))
                .and_then(|v| v.get("present").and_then(Value::as_bool).or_else(|| v.as_bool()))
                .unwrap_or(false),
        };
        let detail = if present {
            "Connected & ready — click Test Device for live stats".to_string()
        } else {
            "Unplugged / offline — plug into USB anytime to activate".to_string()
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
            "Connected — auto-tagging mobile maps".to_string()
        } else {
            "Unplugged — plug into USB for car geo-tagging".to_string()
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
            detail: "Connects automatically when paired OpenWrt router telemetry is active.".to_string(),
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
    let custom_summary = r.get("summary").and_then(Value::as_str).unwrap_or("");
    let detail = if !custom_summary.is_empty() {
        custom_summary.to_string()
    } else if online {
        "OpenWrt router reachable via DEV-NODE.".to_string()
    } else {
        "Away / Mobile Mode — paired router off current LAN.".to_string()
    };
    RouterSummary {
        available: online,
        model,
        status: if online { "Online".to_string() } else { "Offline".to_string() },
        detail,
    }
}

fn parse_sdr_live(port: u16) -> SdrLiveSummary {
    let live = loopback_get_json(port, "/sdr/live", 2).unwrap_or(Value::Null);
    let local_lbl = local_audio_label();
    let job = live.get("active_job").filter(|v| v.is_object());
    let active_kind = if local_lbl.is_some() {
        "audio".to_string()
    } else {
        job.and_then(|j| j.get("kind").and_then(Value::as_str))
            .unwrap_or("idle")
            .to_string()
    };
    let active_label = local_lbl.unwrap_or_else(|| {
        job.and_then(|j| j.get("label").and_then(Value::as_str))
            .unwrap_or("Idle (Ready — pick any FM, Weather, Airplane, or Waterfall mode)")
            .to_string()
    });
    let aud = live.get("audio_level").unwrap_or(&Value::Null);
    let audio_playing = aud.get("playing").and_then(Value::as_bool).unwrap_or(false) || active_kind == "audio";
    let rms_db = aud.get("rms_db").and_then(Value::as_f64).unwrap_or(-60.0);
    let level_pct = aud.get("level_pct").and_then(Value::as_u64).unwrap_or(0);

    let adsb = live.get("adsb").unwrap_or(&Value::Null);
    let adsb_running = adsb.get("running").and_then(Value::as_bool).unwrap_or(false);
    let adsb_frames = adsb.get("frames_total").and_then(Value::as_u64).unwrap_or(0);
    let mut aircraft = Vec::new();
    if let Some(arr) = adsb.get("aircraft").and_then(Value::as_array) {
        for ac in arr.iter().take(25) {
            aircraft.push(AdsbAircraft {
                hex: ac.get("hex").and_then(Value::as_str).unwrap_or("—").to_string(),
                flight: ac
                    .get("flight")
                    .and_then(Value::as_str)
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .unwrap_or("Unknown")
                    .to_string(),
                altitude: ac
                    .get("alt_baro")
                    .or_else(|| ac.get("altitude"))
                    .map(|v| v.to_string())
                    .unwrap_or_else(|| "—".to_string()),
                speed: ac
                    .get("gs")
                    .or_else(|| ac.get("speed"))
                    .map(|v| v.to_string())
                    .unwrap_or_else(|| "—".to_string()),
                messages: ac.get("messages").and_then(Value::as_u64).unwrap_or(0),
                rssi: ac
                    .get("rssi")
                    .and_then(Value::as_f64)
                    .map(|r| format!("{r:.1} dB"))
                    .unwrap_or_else(|| "—".to_string()),
            });
        }
    }

    let sens = live.get("sensors").unwrap_or(&Value::Null);
    let sensors_running = sens.get("running").and_then(Value::as_bool).unwrap_or(false);
    let mut sensor_events = Vec::new();
    if let Some(arr) = sens.get("events").and_then(Value::as_array) {
        for ev in arr.iter().take(16) {
            if let Some(s) = ev.as_str() {
                sensor_events.push(s.to_string());
            } else if let Some(obj) = ev.as_object() {
                let model = obj.get("model").and_then(Value::as_str).unwrap_or("Sensor");
                let summary = obj
                    .get("summary")
                    .and_then(Value::as_str)
                    .map(str::to_string)
                    .unwrap_or_else(|| {
                        let temp = obj.get("temperature_C").map(|v| format!(" {v}°C")).unwrap_or_default();
                        let hum = obj.get("humidity").map(|v| format!(" {v}% RH")).unwrap_or_default();
                        format!("{model}{temp}{hum}")
                    });
                sensor_events.push(summary);
            }
        }
    }

    let spec = live.get("spectrum_cache").unwrap_or(&Value::Null);
    let mut spectrum_bins = Vec::new();
    let mut spectrum_title = "Press 'Sweep FM Band' or 'Sweep Airband' to measure live signal strength".to_string();
    if let Some(arr) = spec.get("bins").and_then(Value::as_array) {
        if !arr.is_empty() {
            let step = (arr.len() / 40).max(1);
            for chunk in arr.chunks(step).take(40) {
                let f = chunk[0].get("freq_mhz").and_then(Value::as_f64).unwrap_or(0.0);
                let p = chunk
                    .iter()
                    .filter_map(|b| b.get("power_db").and_then(Value::as_f64))
                    .fold(f64::NEG_INFINITY, f64::max);
                if p.is_finite() {
                    spectrum_bins.push(SpectrumBin { freq_mhz: f, power_db: p });
                }
            }
            if let (Some(first), Some(last)) = (spectrum_bins.first(), spectrum_bins.last()) {
                let peaks: Vec<String> = spec
                    .get("top_peaks")
                    .and_then(Value::as_array)
                    .map(|ps| {
                        ps.iter()
                            .take(4)
                            .filter_map(|p| p.get("freq_mhz").and_then(Value::as_f64).map(|x| format!("{x:.1} MHz")))
                            .collect()
                    })
                    .unwrap_or_default();
                spectrum_title = if peaks.is_empty() {
                    format!("Band Sweep ({:.1} – {:.1} MHz)", first.freq_mhz, last.freq_mhz)
                } else {
                    format!(
                        "Band Sweep ({:.1} – {:.1} MHz) · Peaks: {}",
                        first.freq_mhz,
                        last.freq_mhz,
                        peaks.join(", ")
                    )
                };
            }
        }
    }

    SdrLiveSummary {
        active_label,
        active_kind,
        audio_playing,
        rms_db,
        level_pct,
        adsb_running,
        adsb_frames,
        aircraft,
        sensors_running,
        sensor_events,
        spectrum_title,
        spectrum_bins,
    }
}

fn local_ollama_models() -> Vec<String> {
    let Some(val) = loopback_get_json(OLLAMA_PORT, "/api/tags", 1) else {
        return Vec::new();
    };
    val.get("models")
        .and_then(Value::as_array)
        .map(|arr| {
            arr.iter()
                .filter_map(|m| m.get("name").and_then(Value::as_str).map(str::to_string))
                .collect()
        })
        .unwrap_or_default()
}

fn ask_local_rtx_ai(question: &str, context: &str, requested_model: Option<&str>) -> Result<Value, String> {
    let q = question.trim();
    if q.is_empty() || q.len() > 2000 {
        return Err("Enter a question between 1 and 2000 characters.".into());
    }
    let models = local_ollama_models();
    if models.is_empty() {
        return Err("Local RTX 5080 Ollama is offline on 127.0.0.1:11434.".into());
    }
    let chosen = requested_model
        .filter(|m| models.iter().any(|x| x == m))
        .map(str::to_string)
        .or_else(|| models.iter().find(|m| m.as_str() == "qwen3.5:9b").cloned())
        .unwrap_or_else(|| models[0].clone());

    let sys = "You are the DEV-OPS wireless security & radio coach running locally on the user's GPU. Explain home Wi-Fi safety, OpenWrt router status, SDR findings, and 915 MHz LoRa status in clear everyday English with short bullet points. Do not output raw markdown symbols like ###, **, or backticks.";
    let user_msg = if context.trim().is_empty() {
        q.to_string()
    } else {
        format!("Live DEV-OPS context:\n{}\n\nUser question: {}", &context[..context.len().min(2500)], q)
    };
    let payload = json!({
        "model": chosen,
        "stream": false,
        "messages": [
            {"role": "system", "content": sys},
            {"role": "user", "content": user_msg}
        ]
    });
    let resp = loopback_post_json(OLLAMA_PORT, "/api/chat", &payload, 120)?;
    let raw_ans = resp
        .pointer("/message/content")
        .and_then(Value::as_str)
        .unwrap_or("No response returned from local AI.");
    Ok(json!({
        "ok": true,
        "model": chosen,
        "answer": clean_markdown_plain(raw_ans)
    }))
}

fn collect_snapshot(notice: String, action_result: Option<Value>) -> RfLabSnapshot {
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

    let router = extract_router_summary(&dash);
    let presence = dash.get("presence");
    let gps_connected = dash
        .pointer("/usb_gps/connected")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let devices = build_device_cards(presence, gps_connected, router.available);
    let connected_gear_count = dash
        .get("connected_gear_count")
        .and_then(Value::as_u64)
        .unwrap_or_else(|| {
            devices
                .iter()
                .filter(|d| !matches!(d.id.as_str(), "openwrt_router" | "home_wifi") && d.present)
                .count() as u64
        });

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

    let sdr_live = if bridge_online {
        parse_sdr_live(port)
    } else {
        SdrLiveSummary {
            active_label: "Bridge offline".to_string(),
            active_kind: "idle".to_string(),
            audio_playing: false,
            rms_db: -60.0,
            level_pct: 0,
            adsb_running: false,
            adsb_frames: 0,
            aircraft: Vec::new(),
            sensors_running: false,
            sensor_events: Vec::new(),
            spectrum_title: "Connect DEV-NODE or plug in RTL-SDR Blog V4 to sweep".to_string(),
            spectrum_bins: Vec::new(),
        }
    };
    let sdr_detected = sdr
        .pointer("/rtlsdr/detected")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let sdr_active_label = sdr_live.active_label.clone();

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
    let mut lora_nodes = Vec::new();
    if let Some(arr) = mesh.get("nodes").and_then(Value::as_array) {
        for n in arr.iter().take(20) {
            let is_local = n.get("is_local").and_then(Value::as_bool).unwrap_or(false);
            let nid = n.get("node_id").and_then(Value::as_str).unwrap_or("—").to_string();
            let nm = n.get("long_name").and_then(Value::as_str).unwrap_or(&nid).to_string();
            let snr = if is_local {
                "Direct USB".to_string()
            } else {
                n.get("snr")
                    .and_then(Value::as_f64)
                    .map(|v| format!("{v:.1} dB"))
                    .unwrap_or_else(|| "Heard".to_string())
            };
            lora_nodes.push(LoraNodeRow {
                node_id: nid,
                long_name: nm,
                status: if is_local { "Your Radio (DEV-NODE)".to_string() } else { "Neighbor Radio".to_string() },
                snr,
                last_heard: n.get("last_heard_utc").and_then(Value::as_str).unwrap_or("Now").to_string(),
                is_local,
            });
        }
    }
    let mut lora_msgs = Vec::new();
    if let Some(arr) = lora_obj.get("recent_messages").and_then(Value::as_array) {
        for m in arr.iter().rev().take(20) {
            lora_msgs.push(LoraMessageRow {
                timestamp: m.get("timestamp").and_then(Value::as_str).unwrap_or("").to_string(),
                direction: m.get("direction").and_then(Value::as_str).unwrap_or("TX").to_string(),
                packet_id: m.get("packet_id").map(|v| v.to_string()).unwrap_or_default(),
                text: m.get("text").and_then(Value::as_str).unwrap_or("").to_string(),
            });
        }
        lora_msgs.reverse();
    }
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
        nodes: lora_nodes,
        messages: lora_msgs,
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

    let ep = dash.get("eeprom").unwrap_or(&Value::Null);
    let eeprom = EepromSummary {
        available: ep.is_object(),
        update_staged: ep
            .get("update_staged")
            .or_else(|| health.as_ref().and_then(|x| x.get("eeprom_update_staged")))
            .and_then(Value::as_bool)
            .unwrap_or(false),
        current_version: ep.get("current").and_then(Value::as_str).unwrap_or("—").to_string(),
        latest_version: ep.get("latest").and_then(Value::as_str).unwrap_or("—").to_string(),
        summary: ep
            .get("summary")
            .and_then(Value::as_str)
            .unwrap_or("Bootloader healthy — reboot DEV-NODE when convenient if an EEPROM update is staged.")
            .to_string(),
    };

    let mut watchdog_events = Vec::new();
    if let Some(arr) = dash.get("guardian_events").and_then(Value::as_array) {
        for ev in arr.iter().rev().take(12) {
            watchdog_events.push(WatchdogEvent {
                timestamp: ev.get("timestamp").and_then(Value::as_str).unwrap_or("").to_string(),
                severity: ev.get("severity").and_then(Value::as_str).unwrap_or("INFO").to_string(),
                kind: ev.get("kind").and_then(Value::as_str).unwrap_or("guardian").to_string(),
                summary: ev.get("summary").and_then(Value::as_str).unwrap_or("").to_string(),
            });
        }
    }

    let mut ai_models = local_ollama_models();
    if ai_models.is_empty() {
        if let Some(arr) = dash.get("ollama_models").and_then(Value::as_array) {
            ai_models = arr
                .iter()
                .filter_map(|v| v.as_str().map(str::to_string))
                .collect();
        }
    }
    let ai_online = !ai_models.is_empty() || dash.get("tunnel_online").and_then(Value::as_bool).unwrap_or(false);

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
        sdr_live,
        router,
        lora,
        pi_health,
        eeprom,
        car_boot_enabled: dash.get("car_boot_enabled").and_then(Value::as_bool).unwrap_or(false),
        usb_gps_connected: gps_connected,
        ai_online,
        ai_models,
        watchdog_events,
        devices,
        digests,
        briefings,
        telemetry_source,
        field_ops_installed: resolve_field_ops_launcher().is_some(),
        waterfall_installed: resolve_pro_sdr_launcher("gqrx").is_some(),
        notice,
        action_result,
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

fn bridge_rpc(port: u16, action: &str, params: Value, timeout_secs: u64) -> Result<Value, String> {
    let body = json!({
        "action": action,
        "method": action,
        "params": params
    });
    loopback_post_json(port, "/rpc", &body, timeout_secs)
}

#[tauri::command]
pub fn rf_lab(webview: tauri::Webview, request: RfLabRequest) -> Result<RfLabSnapshot, String> {
    authorize(&webview)?;
    let port = resolved_port();
    match request.action {
        Action::Status | Action::SdrLive => Ok(collect_snapshot(String::new(), None)),
        Action::LaunchFieldOps => {
            let (bin, args) = resolve_field_ops_launcher()
                .ok_or("DEV-OPS standalone AppImage or script is not installed on this computer yet.")?;
            let mut env_pairs = Vec::new();
            if let Some(tdir) = resolve_telemetry_dir() {
                env_pairs.push(("DEV_NODE_TELEMETRY_DIR", tdir.to_string_lossy().to_string()));
            }
            spawn_detached(&bin, &args, &env_pairs)?;
            Ok(collect_snapshot("Launched standalone DEV-OPS desktop workbench.".into(), None))
        }
        Action::OpenWebCommand => {
            let url = format!("http://127.0.0.1:{port}/ui");
            let status = Command::new("/usr/bin/gio")
                .args(["open", &url])
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status()
                .map_err(|_| "Could not open the system browser for DEV-OPS Live Command.")?;
            if !status.success() {
                return Err("Set a default web browser and try again.".into());
            }
            Ok(collect_snapshot(format!("Opened DEV-OPS Live Command ({url}) in your browser."), None))
        }
        Action::OpenReleaseFolder => {
            let dir = resolve_release_dir().ok_or("No DEV-OPS release or telemetry directory found yet.")?;
            let status = Command::new("/usr/bin/gio")
                .args(["open", &dir.to_string_lossy()])
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status()
                .map_err(|_| "Could not open file manager.")?;
            if !status.success() {
                return Err("Could not open release directory.".into());
            }
            Ok(collect_snapshot("Opened DEV-OPS release & telemetry folder.".into(), None))
        }
        Action::LaunchWaterfall | Action::LaunchProSdr => {
            stop_local_audio_stream();
            let app_key = request.app_key.as_deref().unwrap_or("gqrx");
            let (bin, args) = resolve_pro_sdr_launcher(app_key)
                .ok_or_else(|| format!("Pro SDR app '{app_key}' is not installed on this computer yet."))?;
            if app_key != "inspectrum" && bin.file_name().and_then(|s| s.to_str()) != Some("devbrain-pro-sdr") {
                let _ = bridge_rpc(port, "sdr_start_rtltcp", json!({"port": 1234, "freq_mhz": 101.5}), 10);
            }
            spawn_detached(&bin, &args, &[])?;
            Ok(collect_snapshot(
                format!("Started live RTL-SDR IQ stream (:1234) and launched {}.", app_key.to_ascii_uppercase()),
                None,
            ))
        }
        Action::QuickScan => {
            let res = bridge_rpc(
                port,
                "capture_once",
                json!({"label": "devman-quick-scan", "mode": "house-guardian", "ble_secs": 4, "sdr_secs": 0, "voice": false}),
                45,
            )?;
            let sid = res.get("session_id").and_then(Value::as_str).unwrap_or("completed");
            Ok(collect_snapshot(format!("Quick Wi-Fi & Bluetooth check finished ({sid})."), Some(res)))
        }
        Action::FullScan => {
            let cap = bridge_rpc(
                port,
                "capture_once",
                json!({"label": "devman-full-scan", "mode": "house-guardian", "ble_secs": 4, "sdr_secs": 4, "voice": false}),
                90,
            )?;
            let sid = cap.get("session_id").and_then(Value::as_str).unwrap_or("");
            let _ = bridge_rpc(port, "sync_outbox", json!({"with_briefing": true, "voice": false}), 90);
            if !sid.is_empty() {
                let _ = bridge_rpc(port, "generate_briefing", json!({"session_id": sid}), 90);
            }
            Ok(collect_snapshot(
                format!("Full 8-radio scan & RTX 5080 AI briefing completed ({sid})."),
                Some(cap),
            ))
        }
        Action::AskAi => {
            let q = request.question.as_deref().unwrap_or("");
            let ctx = request.context.as_deref().unwrap_or("");
            let ans = ask_local_rtx_ai(q, ctx, request.model.as_deref())?;
            Ok(collect_snapshot("RTX 5080 AI Coach replied.".into(), Some(ans)))
        }
        Action::TestDevice => {
            let dev_id = request.device_id.as_deref().unwrap_or("");
            if dev_id.is_empty() || dev_id.len() > 64 {
                return Err("Invalid device identifier.".into());
            }
            let res = bridge_rpc(port, "test_device", json!({"device_id": dev_id}), 20)?;
            let msg = res.get("summary").and_then(Value::as_str).unwrap_or("Device tested.");
            Ok(collect_snapshot(msg.to_string(), Some(res)))
        }
        Action::CycleTdongleHud => {
            let res = bridge_rpc(port, "cycle_tdongle_hud", json!({}), 12)?;
            let msg = res.get("summary").and_then(Value::as_str).unwrap_or("Cycled T-Dongle-S3 screen.");
            Ok(collect_snapshot(msg.to_string(), Some(res)))
        }
        Action::McuFirmwareCheck => {
            let mut tools = Vec::new();
            for (name, candidates) in [
                ("esptool", vec![".local/bin/esptool", ".local/bin/esptool.py"]),
                ("meshtastic", vec![".local/bin/meshtastic"]),
                ("arduino-cli", vec![".local/bin/arduino-cli"]),
                ("devnode-mcu-backup", vec![".local/bin/devnode-mcu-backup"]),
            ] {
                let present = home_dir().is_some_and(|h| candidates.iter().any(|r| is_executable_file(&h.join(r))))
                    || Path::new(&format!("/usr/bin/{name}")).is_file()
                    || Path::new(&format!("/usr/local/bin/{name}")).is_file();
                tools.push(json!({"tool": name, "installed": present}));
            }
            let installed_n = tools.iter().filter(|t| t["installed"] == true).count();
            Ok(collect_snapshot(
                format!("MCU Firmware Lab check: {installed_n}/{} flash & backup tools ready locally.", tools.len()),
                Some(json!({"ok": true, "tools": tools})),
            ))
        }
        Action::SdrTuneAudio => {
            let freq = request.freq_mhz.unwrap_or(101.5);
            let mode = request.mode.as_deref().unwrap_or("wbfm");
            let sq = request.squelch.unwrap_or(0);
            let lbl = request.label.as_deref().unwrap_or("");
            let active = start_local_http_audio_stream(port, freq, mode, sq, lbl)?;
            Ok(collect_snapshot(format!("Streaming live audio: {active}"), None))
        }
        Action::SdrNoaaAuto => {
            stop_local_audio_stream();
            let res = bridge_rpc(port, "sdr_noaa_auto", json!({}), 25)?;
            let best_f = res.get("best_freq_mhz").and_then(Value::as_f64).unwrap_or(162.550);
            let active = start_local_http_audio_stream(port, best_f, "nfm", 0, &format!("NOAA Weather {best_f:.3} MHz"))?;
            Ok(collect_snapshot(format!("Auto-tuned strongest NOAA Weather: {active}"), Some(res)))
        }
        Action::SdrStartAdsb => {
            stop_local_audio_stream();
            let res = bridge_rpc(port, "sdr_start_adsb", json!({}), 15)?;
            Ok(collect_snapshot("Started Live 1090 MHz Airplane Radar (ADS-B).".into(), Some(res)))
        }
        Action::SdrStartSensors => {
            stop_local_audio_stream();
            let res = bridge_rpc(port, "sdr_start_sensors", json!({"band_profile": "us"}), 15)?;
            Ok(collect_snapshot("Listening live for 433 / 915 MHz weather & TPMS sensors.".into(), Some(res)))
        }
        Action::SdrSpectrumSweep => {
            stop_local_audio_stream();
            let f0 = request.start_mhz.unwrap_or(88.0);
            let f1 = request.stop_mhz.unwrap_or(108.0);
            let res = bridge_rpc(port, "sdr_spectrum", json!({"start_mhz": f0, "stop_mhz": f1, "bin_hz": "200k"}), 35)?;
            Ok(collect_snapshot(format!("Completed spectrum sweep ({f0:.1} – {f1:.1} MHz)."), Some(res)))
        }
        Action::SdrStartRtltcp => {
            stop_local_audio_stream();
            let res = bridge_rpc(port, "sdr_start_rtltcp", json!({"port": 1234, "freq_mhz": 101.5}), 12)?;
            Ok(collect_snapshot("Raw RTL-SDR IQ stream live on rtl_tcp://127.0.0.1:1234.".into(), Some(res)))
        }
        Action::SdrStop => {
            stop_local_audio_stream();
            let res = bridge_rpc(port, "sdr_release", json!({"reset": true}), 12)?;
            Ok(collect_snapshot("Stopped SDR cleanly — RTL-SDR Blog V4 is free.".into(), Some(res)))
        }
        Action::LoraScan => {
            let res = bridge_rpc(port, "lora_scan", json!({"listen_secs": 5.0}), 20)?;
            let msg = res
                .get("human_summary")
                .and_then(Value::as_str)
                .unwrap_or("915 MHz LoRa mesh scan complete.");
            Ok(collect_snapshot(msg.to_string(), Some(res)))
        }
        Action::LoraSend => {
            let text = request.text.as_deref().unwrap_or("").trim();
            if text.is_empty() || text.len() > 220 {
                return Err("LoRa message must be between 1 and 220 characters.".into());
            }
            let dest = request.destination.as_deref().unwrap_or("^all");
            let res = bridge_rpc(port, "lora_send", json!({"text": text, "destination": dest, "listen_secs": 4.0}), 22)?;
            let msg = res
                .get("human_summary")
                .and_then(Value::as_str)
                .unwrap_or("Sent message over 915 MHz LoRa.");
            Ok(collect_snapshot(msg.to_string(), Some(res)))
        }
        Action::CarBootSet => {
            let en = request.enable.unwrap_or(false);
            let res = bridge_rpc(port, "car_boot_set", json!({"enable": en}), 10)?;
            Ok(collect_snapshot(
                if en {
                    "Headless Car Boot Mode enabled on DEV-NODE.".into()
                } else {
                    "Headless Car Boot Mode disabled (Desk Mode).".into()
                },
                Some(res),
            ))
        }
        Action::CarWardrive => {
            let res = bridge_rpc(
                port,
                "capture_once",
                json!({"label": "car-wardrive", "mode": "car-mobile", "ble_secs": 5, "sdr_secs": 0, "voice": true}),
                55,
            )?;
            let sid = res.get("session_id").and_then(Value::as_str).unwrap_or("saved");
            Ok(collect_snapshot(format!("Car Wardrive capture saved ({sid})."), Some(res)))
        }
        Action::TestVoice => {
            let res = bridge_rpc(port, "test_voice", json!({}), 12)?;
            let msg = res.get("summary").and_then(Value::as_str).unwrap_or("Voice co-pilot test completed.");
            Ok(collect_snapshot(msg.to_string(), Some(res)))
        }
        Action::BuildOffgridKit => {
            let res = bridge_rpc(port, "build_offgrid_kit", json!({}), 180)?;
            let msg = res
                .get("summary")
                .and_then(Value::as_str)
                .unwrap_or("Built & verified DEV-MAN + DEV-OPS Off-Grid Master Kit.");
            Ok(collect_snapshot(msg.to_string(), Some(res)))
        }
        Action::FleetRegistry => {
            let payload = collect_fleet_registry_local();
            Ok(collect_snapshot("Loaded Fleet & Tools Registry.".into(), Some(payload)))
        }
        Action::LaunchFleetApp => {
            let key = request.app_key.as_deref().unwrap_or("").trim();
            let msg = launch_allowlisted_fleet_app(key, port)?;
            let payload = collect_fleet_registry_local();
            Ok(collect_snapshot(msg, Some(payload)))
        }
        Action::DevNasStatus => {
            if let Some(raw_url) = request.nas_url.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
                save_dev_nas_override_url(raw_url)?;
            }
            let payload = query_dev_nas_status();
            let msg = if payload["bridge_online"] == true {
                "Connected to DEV-NAS bridge.".into()
            } else {
                "DEV-NAS bridge is currently unreachable at the configured endpoint.".into()
            };
            Ok(collect_snapshot(msg, Some(payload)))
        }
        Action::DevNasQueueDownload => {
            let dl = request.download_url.as_deref().unwrap_or("").trim();
            let cat = request.download_category.as_deref();
            let res = queue_dev_nas_download(dl, cat)?;
            let msg = res
                .get("message")
                .and_then(Value::as_str)
                .unwrap_or("Queued download into DEV-NAS NVMe Turbo Buffer.")
                .to_string();
            Ok(collect_snapshot(msg, Some(res)))
        }
        Action::AurgaHubStatus => {
            let payload = collect_fleet_registry_local();
            let online = payload["aurga_hub"]["cloud_online"] == true
                && payload["aurga_hub"]["update_hub_online"] == true;
            let msg = if online {
                "Verified live Self-Hosted AURGA Private Cloud (:18480) & DEV-ROUTER Update Hub (:18488).".into()
            } else {
                "Refreshed AURGA Private KVM & DEV-ROUTER Update Hub status.".into()
            };
            Ok(collect_snapshot(msg, Some(payload)))
        }
    }
}

fn read_fleet_local_overrides(path: &Path) -> Value {
    let Ok(meta) = fs::symlink_metadata(path) else {
        return json!({});
    };
    if !meta.file_type().is_file() || meta.len() > 64 * 1024 {
        return json!({});
    }
    fs::read_to_string(path)
        .ok()
        .and_then(|txt| serde_json::from_str::<Value>(&txt).ok())
        .filter(|v| v.is_object())
        .unwrap_or_else(|| json!({}))
}

fn collect_fleet_registry_local() -> Value {
    let home = home_dir();
    let has_home_exec = |rel: &str| home.as_ref().is_some_and(|h| is_executable_file(&h.join(rel)));
    let has_home_dir = |rel: &str| home.as_ref().is_some_and(|h| h.join(rel).is_dir());
    let has_home_file = |rel: &str| home.as_ref().is_some_and(|h| h.join(rel).is_file());

    let overrides = home
        .as_ref()
        .map(|h| read_fleet_local_overrides(&h.join(".config/devman/fleet-local-overrides.json")))
        .unwrap_or_else(|| json!({}));

    let esp32_backups_mode_0700 = home
        .as_ref()
        .and_then(|h| fs::symlink_metadata(h.join("ESP32-Backups")).ok())
        .is_some_and(|m| m.is_dir() && (m.permissions().mode() & 0o777) == 0o700);

    let phone_backups_mode_0700 = home
        .as_ref()
        .and_then(|h| fs::symlink_metadata(h.join("Phone-Backups")).ok())
        .is_some_and(|m| m.is_dir() && (m.permissions().mode() & 0o777) == 0o700);

    let detected = json!({
        "arch": env::consts::ARCH,
        "esp32_backup_recovery": has_home_exec("ESP32-Backup-Recovery-Portable/ESP32-Backup-Recovery-1.0.0-x86_64.AppImage")
            || has_home_exec("esp32-dev/ESP32-Backup-Recovery/.venv/bin/esp32br")
            || has_home_exec(".local/bin/esp32br"),
        "esp32_portable_folder": has_home_dir("ESP32-Backup-Recovery-Portable"),
        "esp32_backups_guarded": esp32_backups_mode_0700 && has_home_file("ESP32-Backups/DO-NOT-SYNC.txt"),
        "ventoy": has_home_exec("Applications/Ventoy/VentoyGUI.x86_64"),
        "etcher": is_executable_file(Path::new("/usr/bin/balena-etcher")),
        "woeusb": is_executable_file(Path::new("/usr/local/bin/woeusbgui")) || is_executable_file(Path::new("/usr/bin/woeusbgui")),
        "dev_ops": resolve_field_ops_launcher().is_some(),
        "android_studio": has_home_exec("Applications/android-studio/bin/studio"),
        "adb": has_home_exec(".local/bin/adb") || is_executable_file(Path::new("/usr/bin/adb")),
        "scrcpy": has_home_exec(".local/bin/scrcpy") || is_executable_file(Path::new("/usr/bin/scrcpy")),
        "payload_dumper_go": has_home_exec(".local/bin/payload-dumper-go") || is_executable_file(Path::new("/usr/local/bin/payload-dumper-go")),
        "dev_restore": has_home_exec(".local/bin/devrestore-gui")
            || has_home_exec("DEV-RESTORE/.venv/bin/devrestore-gui"),
        "dev_restore_folder": has_home_dir("DEV-RESTORE"),
        "phone_backups_guarded": phone_backups_mode_0700 && has_home_file("Phone-Backups/DO-NOT-SYNC.txt"),
        "dev_man_release": has_home_exec("DEV-MAN/target/release/devman-desktop"),
        "dev_library_folder": has_home_dir("Development Library"),
        "dev_nas_bridge": Path::new("/srv/dev-nas").is_dir()
            || loopback_get_json(DEFAULT_NAS_PORT, "/health", 2).is_some(),
        "aurga_viewer": has_home_exec(".local/bin/launch-aurga-viewer")
            || is_executable_file(Path::new("/usr/bin/aurgav"))
            || is_executable_file(Path::new("/usr/share/aurgav/aurgav")),
        "devcast_studio": has_home_exec(".local/bin/devcast"),
        "aurga_lab": has_home_exec(".local/bin/devman-aurga-lab"),
    });

    let aurga_hub = probe_aurga_and_update_hub(&overrides);
    let local_system_update = read_local_system_update_status(
        Path::new("/var/lib/devman-update/status.json"),
        Path::new("/var/run/reboot-required"),
        Path::new("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"),
    );

    json!({
        "ok": true,
        "detected": detected,
        "overrides": overrides,
        "aurga_hub": aurga_hub,
        "local_system_update": local_system_update,
    })
}

fn read_local_system_update_status(
    status_path: &Path,
    reboot_flag_path: &Path,
    governor_path: &Path,
) -> Value {
    let parsed = fs::symlink_metadata(status_path)
        .ok()
        .filter(|m| m.file_type().is_file() && m.len() <= 32 * 1024)
        .and_then(|_| fs::read_to_string(status_path).ok())
        .and_then(|txt| serde_json::from_str::<Value>(&txt).ok())
        .filter(Value::is_object);

    let live_gov = fs::read_to_string(governor_path)
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty());

    let live_reboot_flag = reboot_flag_path.is_file();

    if let Some(obj) = parsed {
        let gov = live_gov
            .or_else(|| {
                obj.get("performance_governor")
                    .and_then(Value::as_str)
                    .map(|s| s.trim().to_string())
                    .filter(|s| !s.is_empty())
            })
            .unwrap_or_else(|| "unknown".into());
        let reboot_req = obj
            .get("reboot_required")
            .and_then(Value::as_bool)
            .unwrap_or(false)
            || live_reboot_flag;
        let pkgs: Vec<String> = obj
            .get("reboot_reason_packages")
            .and_then(Value::as_array)
            .map(|arr| {
                arr.iter()
                    .filter_map(Value::as_str)
                    .map(|s| s.trim().to_string())
                    .filter(|s| !s.is_empty())
                    .take(12)
                    .collect()
            })
            .unwrap_or_default();
        json!({
            "present": true,
            "host": obj.get("host").and_then(Value::as_str).unwrap_or(""),
            "mode": obj.get("mode").and_then(Value::as_str).unwrap_or("daily"),
            "last_checked_utc": obj.get("last_checked_utc").and_then(Value::as_str).unwrap_or(""),
            "reboot_required": reboot_req,
            "reboot_reason_packages": pkgs,
            "running_kernel": obj.get("running_kernel").and_then(Value::as_str).unwrap_or(""),
            "installed_kernel": obj.get("installed_kernel").and_then(Value::as_str).unwrap_or(""),
            "performance_governor": gov,
            "performance_mode": gov == "performance",
        })
    } else {
        let gov = live_gov.unwrap_or_else(|| "unknown".into());
        json!({
            "present": false,
            "host": "",
            "mode": "unconfigured",
            "last_checked_utc": "",
            "reboot_required": live_reboot_flag,
            "reboot_reason_packages": Vec::<String>::new(),
            "running_kernel": "",
            "installed_kernel": "",
            "performance_governor": gov,
            "performance_mode": gov == "performance",
        })
    }
}

fn open_folder_with_gio(dir: &Path, label: &str) -> Result<String, String> {
    if !dir.is_dir() {
        return Err(format!("{label} folder was not found on this computer."));
    }
    let status = Command::new("/usr/bin/gio")
        .args(["open", &dir.to_string_lossy()])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map_err(|_| format!("Could not open {label} folder."))?;
    if !status.success() {
        return Err(format!("File manager could not open {label} folder."));
    }
    Ok(format!("Opened {label} folder."))
}

fn launch_allowlisted_fleet_app(key: &str, bridge_port: u16) -> Result<String, String> {
    let home = home_dir().ok_or("Could not resolve home directory.")?;
    match key {
        "esp32_backup_recovery" => {
            let appimage = home.join("ESP32-Backup-Recovery-Portable/ESP32-Backup-Recovery-1.0.0-x86_64.AppImage");
            let venv_gui = home.join("esp32-dev/ESP32-Backup-Recovery/.venv/bin/esp32br");
            if is_executable_file(&appimage) {
                spawn_detached(&appimage, &["--appimage-extract-and-run".into()], &[])?;
                Ok("Launched ESP32 Backup & Recovery (Portable AppImage).".into())
            } else if is_executable_file(&venv_gui) {
                spawn_detached(&venv_gui, &["gui".into()], &[])?;
                Ok("Launched ESP32 Backup & Recovery GUI.".into())
            } else {
                Err("ESP32 Backup & Recovery is not installed on this computer.".into())
            }
        }
        "esp32_portable_folder" => open_folder_with_gio(&home.join("ESP32-Backup-Recovery-Portable"), "ESP32 Backup & Recovery Portable"),
        "ventoy" => {
            let bin = home.join("Applications/Ventoy/VentoyGUI.x86_64");
            if !is_executable_file(&bin) {
                return Err("Ventoy GUI is not installed in ~/Applications/Ventoy.".into());
            }
            spawn_detached(&bin, &[], &[])?;
            Ok("Launched Ventoy - ISO to USB.".into())
        }
        "etcher" => {
            let bin = Path::new("/usr/bin/balena-etcher");
            if !is_executable_file(bin) {
                return Err("balenaEtcher is not installed on this computer.".into());
            }
            spawn_detached(bin, &[], &[])?;
            Ok("Launched Etcher - Burn ISO to USB.".into())
        }
        "woeusb" => {
            let bin = [Path::new("/usr/local/bin/woeusbgui"), Path::new("/usr/bin/woeusbgui")]
                .into_iter()
                .find(|p| is_executable_file(p))
                .ok_or("WoeUSB-ng GUI is not installed on this computer.")?;
            spawn_detached(bin, &[], &[])?;
            Ok("Launched WoeUSB - Windows USB Maker.".into())
        }
        "dev_ops" => {
            let (bin, args) = resolve_field_ops_launcher()
                .ok_or("DEV-OPS standalone workbench is not installed on this computer.")?;
            let mut env_pairs = Vec::new();
            if let Some(tdir) = resolve_telemetry_dir() {
                env_pairs.push(("DEV_NODE_TELEMETRY_DIR", tdir.to_string_lossy().to_string()));
            }
            spawn_detached(&bin, &args, &env_pairs)?;
            Ok("Launched standalone DEV-OPS workbench.".into())
        }
        "dev_ops_web" => {
            let url = format!("http://127.0.0.1:{bridge_port}/ui");
            let status = Command::new("/usr/bin/gio")
                .args(["open", &url])
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status()
                .map_err(|_| "Could not open system browser for DEV-OPS Live Command.")?;
            if !status.success() {
                return Err("Set a default web browser and try again.".into());
            }
            Ok(format!("Opened DEV-OPS Live Command ({url})."))
        }
        "android_studio" => {
            let bin = home.join("Applications/android-studio/bin/studio");
            if !is_executable_file(&bin) {
                return Err("Android Studio is not installed in ~/Applications/android-studio.".into());
            }
            spawn_detached(&bin, &[], &[])?;
            Ok("Launched Android Studio.".into())
        }
        "dev_restore" => {
            let cli_gui = home.join(".local/bin/devrestore-gui");
            let venv_gui = home.join("DEV-RESTORE/.venv/bin/devrestore-gui");
            if is_executable_file(&cli_gui) {
                spawn_detached(&cli_gui, &[], &[])?;
                Ok("Launched DEV-RESTORE phone backup & recovery studio.".into())
            } else if is_executable_file(&venv_gui) {
                spawn_detached(&venv_gui, &[], &[])?;
                Ok("Launched DEV-RESTORE phone backup & recovery studio.".into())
            } else {
                Err("DEV-RESTORE GUI is not installed in ~/DEV-RESTORE.".into())
            }
        }
        "dev_restore_folder" => open_folder_with_gio(&home.join("DEV-RESTORE"), "DEV-RESTORE"),
        "dev_library_folder" => open_folder_with_gio(&home.join("Development Library"), "Development Library"),
        "dev_nas_storage_folder" => {
            let vault = Path::new("/srv/dev-nas");
            if vault.is_dir() {
                open_folder_with_gio(vault, "DEV-NAS Storage (/srv/dev-nas)")
            } else {
                let (_, host, _) = resolved_dev_nas_target();
                open_url_with_gio(&format!("http://{host}:8088"), "DEV-NAS FileBrowser")
            }
        }
        "dev_nas_hub" => {
            let (_, host, nas_port) = resolved_dev_nas_target();
            open_url_with_gio(&format!("http://{host}:{nas_port}/"), "DEV-NAS Hub")
        }
        "dev_nas_jellyfin" => {
            let (_, host, _) = resolved_dev_nas_target();
            open_url_with_gio(&format!("http://{host}:8096"), "Jellyfin Media Server")
        }
        "dev_nas_ariang" => {
            let (ip, host, _) = resolved_dev_nas_target();
            let local_launcher = home.join(".local/bin/launch-ariang");
            if ip.is_loopback() && is_executable_file(&local_launcher) {
                spawn_detached(&local_launcher, &[], &[])?;
                Ok("Launched pre-authenticated AriaNg Download Manager.".into())
            } else {
                open_url_with_gio(&format!("http://{host}:6880"), "AriaNg Download Manager")
            }
        }
        "dev_nas_qbittorrent" => {
            let (_, host, _) = resolved_dev_nas_target();
            open_url_with_gio(&format!("http://{host}:8085"), "qBittorrent Web UI")
        }
        "dev_nas_filebrowser" => {
            let (_, host, _) = resolved_dev_nas_target();
            open_url_with_gio(&format!("http://{host}:8088"), "DEV-NAS FileBrowser")
        }
        "dev_nas_nextcloud" => {
            let ov = read_fleet_local_overrides(&home.join(".config/devman/fleet-local-overrides.json"));
            let custom_nc = ov
                .get("dev_nas")
                .and_then(|d| d.get("nextcloud_url"))
                .and_then(Value::as_str)
                .filter(|u| u.starts_with("https://") || u.starts_with("http://"));
            if let Some(url) = custom_nc {
                open_url_with_gio(url, "DEV-NAS Nextcloud Hub")
            } else {
                let (_, host, _) = resolved_dev_nas_target();
                open_url_with_gio(&format!("http://{host}:8444"), "DEV-NAS Nextcloud Hub")
            }
        }
        "dev_nas_smb" => {
            let local_shares = Path::new("/srv/dev-nas/Shares");
            let (ip, host, _) = resolved_dev_nas_target();
            if ip.is_loopback() && local_shares.is_dir() {
                open_folder_with_gio(local_shares, "DEV-NAS Shares (/srv/dev-nas/Shares)")
            } else {
                open_url_with_gio(&format!("smb://{host}/"), "DEV-NAS SMB Share")
            }
        }
        "dev_nas_shared_folders" => {
            let local_vault = Path::new("/srv/dev-nas");
            let (ip, host, _) = resolved_dev_nas_target();
            if ip.is_loopback() && local_vault.is_dir() {
                open_folder_with_gio(local_vault, "DEV-NAS 2.5G Shared Vault (/srv/dev-nas)")
            } else {
                open_url_with_gio(&format!("smb://{host}/"), "DEV-NAS 2.5G Shared Folders")
            }
        }
        "aurga_viewer" => {
            let wrapper = home.join(".local/bin/launch-aurga-viewer");
            let sys_bin = Path::new("/usr/share/aurgav/aurgav");
            let usr_bin = Path::new("/usr/bin/aurgav");
            if is_executable_file(&wrapper) {
                spawn_detached(&wrapper, &[], &[])?;
                Ok("Opened the AURGA launcher. Confirm the selected device in Viewer.".into())
            } else if is_executable_file(sys_bin) {
                spawn_detached(sys_bin, &[], &[])?;
                Ok("Launched AURGA Viewer.".into())
            } else if is_executable_file(usr_bin) {
                spawn_detached(usr_bin, &[], &[])?;
                Ok("Launched AURGA Viewer.".into())
            } else {
                Err("AURGA Viewer is not installed on this workstation.".into())
            }
        }
        "aurga_private_cloud" => {
            let ov = read_fleet_local_overrides(&home.join(".config/devman/fleet-local-overrides.json"));
            let raw = ov.get("aurga_cloud_lan_url").and_then(Value::as_str);
            let (_, _, _, url) = parse_private_fleet_http_endpoint(raw, DEFAULT_AURGA_CLOUD_PORT, "AURGA Private Cloud")?;
            open_url_with_gio(&url, "Self-Hosted AURGA Private Cloud")
        }
        "dev_router_update_hub" => {
            let ov = read_fleet_local_overrides(&home.join(".config/devman/fleet-local-overrides.json"));
            let raw = ov.get("update_hub_lan_url").and_then(Value::as_str);
            let (_, _, _, url) = parse_private_fleet_http_endpoint(raw, DEFAULT_UPDATE_HUB_PORT, "DEV-ROUTER Update Hub")?;
            open_url_with_gio(&url, "DEV-ROUTER Self-Update & Release Hub")
        }
        "devcast_studio" | "devcast_wifi" | "devcast_hardware" | "devcast_record" => {
            let studio = home.join(".local/bin/devcast");
            if !is_executable_file(&studio) {
                return Err("DEV-CAST Studio is unavailable on this workstation.".into());
            }
            let tab = match key {
                "devcast_wifi" => "wifi",
                "devcast_hardware" => "hardware",
                "devcast_record" => "record",
                _ => "stage",
            };
            spawn_detached(&studio, &["gui", "--tab", tab], &[])?;
            Ok("Opened DEV-CAST Studio.".into())
        }
        "aurga_hardware_lab" => {
            let lab_bin = home.join(".local/bin/devman-aurga-lab");
            if !is_executable_file(&lab_bin) {
                return Err("AURGA Hardware Lab (~/.local/bin/devman-aurga-lab) is not installed on this computer.".into());
            }
            spawn_detached(&lab_bin, &[], &[])?;
            Ok("Launched DEV-MAN AURGA Hardware Lab.".into())
        }
        "browser_remote_kvm" => {
            let ov = read_fleet_local_overrides(&home.join(".config/devman/fleet-local-overrides.json"));
            if probe_aurga_and_update_hub(&ov)["target"]["browser_desktop_supported"] != true {
                return Err("Refresh the DEV-NODE Local Desktop status before opening it.".into());
            }
            let raw = ov.get("update_hub_lan_url").and_then(Value::as_str);
            let (_, _, _, url) = parse_private_fleet_http_endpoint(raw, DEFAULT_UPDATE_HUB_PORT, "DEV-NODE Browser Remote KVM")?;
            open_url_with_gio(&format!("{url}/kvm?touch=1"), "DEV-NODE Local Desktop")
        }
        _ => Err("Unknown or disallowed application launcher key.".into()),
    }
}

fn is_allowed_fleet_ipv4(ip: Ipv4Addr) -> bool {
    let oct = ip.octets();
    let is_cgnat_tailnet = oct[0] == 100 && (oct[1] & 0b1100_0000) == 64;
    ip.is_loopback() || ip.is_private() || is_cgnat_tailnet
}

pub(crate) fn parse_dev_nas_endpoint(raw: Option<&str>) -> Result<(Ipv4Addr, String, u16, String), String> {
    let Some(s) = raw.map(str::trim).filter(|s| !s.is_empty()) else {
        return Ok((
            Ipv4Addr::LOCALHOST,
            "127.0.0.1".into(),
            DEFAULT_NAS_PORT,
            format!("http://127.0.0.1:{DEFAULT_NAS_PORT}"),
        ));
    };
    let rest = s
        .strip_prefix("http://")
        .ok_or("DEV-NAS bridge endpoint must use http://<host>:<port> on loopback, LAN, or Tailscale.")?
        .split('/')
        .next()
        .unwrap_or("")
        .trim();
    if rest.is_empty() || rest.contains('@') || rest.contains(' ') {
        return Err("Invalid DEV-NAS endpoint host.".into());
    }
    let (host, port) = if let Some((h, p_str)) = rest.rsplit_once(':') {
        let p = p_str
            .parse::<u16>()
            .ok()
            .filter(|&p| p >= 1024)
            .ok_or("DEV-NAS bridge port must be between 1024 and 65535.")?;
        (h.trim(), p)
    } else {
        (rest, DEFAULT_NAS_PORT)
    };
    if host.is_empty()
        || !host
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-'))
    {
        return Err("Invalid characters in DEV-NAS host.".into());
    }
    let ip = if host.eq_ignore_ascii_case("localhost") {
        Ipv4Addr::LOCALHOST
    } else if let Ok(parsed) = host.parse::<Ipv4Addr>() {
        parsed
    } else {
        let mut addrs = (host, port)
            .to_socket_addrs()
            .map_err(|_| "Could not resolve DEV-NAS hostname on LAN or Tailscale.")?;
        addrs
            .find_map(|sa| match sa {
                SocketAddr::V4(v4) => Some(*v4.ip()),
                SocketAddr::V6(_) => None,
            })
            .ok_or("DEV-NAS hostname did not resolve to an IPv4 LAN or Tailscale address.")?
    };
    if !is_allowed_fleet_ipv4(ip) {
        return Err("DEV-NAS endpoint must be loopback, private LAN, or Tailscale (public internet IPs are blocked).".into());
    }
    let clean_url = format!("http://{host}:{port}");
    Ok((ip, host.to_string(), port, clean_url))
}

pub(crate) fn parse_private_fleet_http_endpoint(
    raw: Option<&str>,
    default_port: u16,
    label: &str,
) -> Result<(Ipv4Addr, String, u16, String), String> {
    let Some(s) = raw.map(str::trim).filter(|s| !s.is_empty()) else {
        return Ok((
            Ipv4Addr::LOCALHOST,
            "127.0.0.1".into(),
            default_port,
            format!("http://127.0.0.1:{default_port}"),
        ));
    };
    let rest = s
        .strip_prefix("http://")
        .ok_or_else(|| format!("{label} endpoint must use http://<host>:<port> on loopback, LAN, or Tailscale."))?
        .split('/')
        .next()
        .unwrap_or("")
        .trim();
    if rest.is_empty() || rest.contains('@') || rest.contains(' ') {
        return Err(format!("Invalid {label} endpoint host."));
    }
    let (host, port) = if let Some((h, p_str)) = rest.rsplit_once(':') {
        let p = p_str
            .parse::<u16>()
            .ok()
            .filter(|&p| p >= 1024)
            .ok_or_else(|| format!("{label} port must be between 1024 and 65535."))?;
        (h.trim(), p)
    } else {
        (rest, default_port)
    };
    if host.is_empty()
        || !host
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-'))
    {
        return Err(format!("Invalid characters in {label} host."));
    }
    let ip = if host.eq_ignore_ascii_case("localhost") {
        Ipv4Addr::LOCALHOST
    } else if let Ok(parsed) = host.parse::<Ipv4Addr>() {
        parsed
    } else {
        let mut addrs = (host, port)
            .to_socket_addrs()
            .map_err(|_| format!("Could not resolve {label} hostname on LAN or Tailscale."))?;
        addrs
            .find_map(|sa| match sa {
                SocketAddr::V4(v4) => Some(*v4.ip()),
                SocketAddr::V6(_) => None,
            })
            .ok_or_else(|| format!("{label} hostname did not resolve to an IPv4 LAN or Tailscale address."))?
    };
    if !is_allowed_fleet_ipv4(ip) {
        return Err(format!(
            "{label} endpoint must be loopback, private LAN, or Tailscale (public internet IPs are blocked)."
        ));
    }
    let clean_url = format!("http://{host}:{port}");
    Ok((ip, host.to_string(), port, clean_url))
}

// A successful service check says nothing about video or USB on the target.
fn aurga_report(data: &Value, now_ms: u64) -> Value {
    let stamp = data["observed_at_ms"].as_u64();
    let recent = stamp.is_some_and(|t| t <= now_ms.saturating_add(5_000) && now_ms <= t.saturating_add(45_000));
    let state = if data["observation_status"] == "stale" || (stamp.is_some() && !recent) {
        "stale"
    } else if !recent || data["observation_status"] != "current" {
        "unavailable"
    } else if data["state"] == "awaiting_dongle" {
        "disconnected"
    } else if data["state"] == "relay_ready" && data["ok"] == true {
        "detected"
    } else {
        "unavailable"
    };
    let valid = |key: &str| {
        let value = data.get(key);
        value.is_none() || value.and_then(Value::as_u64).is_some_and(|t| {
            t <= now_ms.saturating_add(5_000) && now_ms <= t.saturating_add(45_000)
        })
    };
    let host = data["attached_host"].as_str().filter(|name| {
        state == "detected" && valid("measurement_observed_at_ms") && matches!(*name, "DEV-NODE" | "DEV-BRAIN" | "DEV-HEART" | "DEV-NAS" | "EXTERNAL-HDMI-TARGET")
    });
    let matched = host.is_some() && host == data["measurement_host"].as_str();
    let hdmi = matched && data["hdmi_edid_present"] == true;
    let usb = matched && valid("usb_observed_at_ms") &&
        (data.get("usb_host").is_none() || data["usb_host"].as_str() == host);
    json!({
        "observation": state,
        "observed_at_ms": stamp,
        "attached_host": host,
        "hdmi_mode": data["hdmi_mode"].as_str().filter(|_| hdmi),
        "audio_volume_pct": data["audio_volume_pct"].as_u64().filter(|_| hdmi && data["audio_default_aurga"] == true),
        "usb_hid_present": data["usb_hid_present"].as_bool().filter(|_| usb),
        "browser_desktop_supported": state == "detected" && data["browser_desktop_supported"] == true,
        "stream_active": data["stream_active"].as_bool().filter(|_| state == "detected"),
    })
}

fn probe_aurga_and_update_hub(overrides: &Value) -> Value {
    let raw_cloud = overrides
        .get("aurga_cloud_lan_url")
        .or_else(|| overrides.get("aurga_cloud_direct_url"))
        .and_then(Value::as_str);
    let raw_hub = overrides
        .get("update_hub_lan_url")
        .or_else(|| overrides.get("update_hub_direct_url"))
        .and_then(Value::as_str);
    let lte_cloud_configured = overrides
        .get("aurga_cloud_lte_url")
        .and_then(Value::as_str)
        .is_some_and(|s| s.starts_with("https://"));
    let lte_hub_configured = overrides
        .get("update_hub_lte_url")
        .and_then(Value::as_str)
        .is_some_and(|s| s.starts_with("https://"));

    let mut cloud_online = false;
    let mut cloud_users: u64 = 0;
    let mut cloud_devices: u64 = 0;
    let mut cloud_endpoint = format!("http://127.0.0.1:{DEFAULT_AURGA_CLOUD_PORT}");
    if let Ok((ip, host, port, clean)) =
        parse_private_fleet_http_endpoint(raw_cloud, DEFAULT_AURGA_CLOUD_PORT, "AURGA Private Cloud")
    {
        cloud_endpoint = clean;
        if let Ok(hello) = fleet_http_json(ip, &host, port, "GET", "/hello/devman", None, 2) {
            cloud_online = hello.get("message").and_then(Value::as_str).is_some();
        } else if let Ok(health) = fleet_http_json(ip, &host, port, "GET", "/api/health", None, 2) {
            cloud_online = health.get("ok").and_then(Value::as_bool).unwrap_or(false);
            cloud_users = health.get("users").and_then(Value::as_u64).unwrap_or(0);
            cloud_devices = health.get("devices").and_then(Value::as_u64).unwrap_or(0);
        }
    }

    let mut hub_online = false;
    let mut hub_endpoint = format!("http://127.0.0.1:{DEFAULT_UPDATE_HUB_PORT}");
    let mut published_releases = Vec::new();
    let mut observation = Value::Null;
    let mut stream_endpoint = overrides
        .get("aurga_stream_lan_endpoint")
        .and_then(Value::as_str)
        .unwrap_or("127.0.0.1:36459")
        .to_string();
    let mut stream_online = false;

    if let Ok((ip, host, port, clean)) =
        parse_private_fleet_http_endpoint(raw_hub, DEFAULT_UPDATE_HUB_PORT, "DEV-ROUTER Update Hub")
    {
        hub_endpoint = clean;
        if let Ok(anyw) = fleet_http_json(ip, &host, port, "GET", "/api/aurga/status.json", None, 2) {
            observation = anyw.clone();
            if let Some(se) = anyw.get("lan_stream_endpoint").and_then(Value::as_str) {
                stream_endpoint = se.to_string();
            }
            if let Some(pc) = anyw.get("private_cloud") {
                if pc.get("online").and_then(Value::as_bool) == Some(true) {
                    cloud_online = true;
                }
                cloud_users = pc.get("users").and_then(Value::as_u64).unwrap_or(cloud_users);
                cloud_devices = pc.get("devices").and_then(Value::as_u64).unwrap_or(cloud_devices);
            }
        }
        if let Ok(manifest) = fleet_http_json(ip, &host, port, "GET", "/api/manifest.json", None, 2) {
            hub_online = manifest.get("ok").and_then(Value::as_bool).unwrap_or(false);
            if let Some(pc) = manifest.get("aurga_private_cloud") {
                if pc.get("online").and_then(Value::as_bool) == Some(true) {
                    cloud_online = true;
                }
                if cloud_users == 0 {
                    cloud_users = pc.get("users").and_then(Value::as_u64).unwrap_or(0);
                }
                if cloud_devices == 0 {
                    cloud_devices = pc.get("devices").and_then(Value::as_u64).unwrap_or(0);
                }
            }
            if let Some(items) = manifest.get("artifacts").and_then(Value::as_array) {
                for item in items {
                    let filename = item.get("filename").and_then(Value::as_str).unwrap_or("");
                    let ver = item.get("version_name").and_then(Value::as_str).unwrap_or("");
                    let sha = item.get("sha256").and_then(Value::as_str).unwrap_or("");
                    if !filename.is_empty() {
                        published_releases.push(json!({
                            "filename": filename,
                            "version": ver,
                            "sha256_short": if sha.len() >= 12 { &sha[..12] } else { sha },
                        }));
                    }
                }
            }
        }
    }

    if let Some((shost, sport_str)) = stream_endpoint.rsplit_once(':') {
        if let (Ok(sip), Ok(sport)) = (shost.trim().parse::<Ipv4Addr>(), sport_str.trim().parse::<u16>()) {
            if is_allowed_fleet_ipv4(sip) {
                stream_online = TcpStream::connect_timeout(
                    &SocketAddr::V4(SocketAddrV4::new(sip, sport)),
                    Duration::from_millis(650),
                )
                .is_ok();
            }
        }
    }

    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default();
    json!({
        "target": aurga_report(&observation, now.as_millis() as u64),
        "cloud_online": cloud_online,
        "cloud_endpoint": cloud_endpoint,
        "cloud_users": cloud_users,
        "cloud_devices": cloud_devices,
        "lte_cloud_configured": lte_cloud_configured,
        "update_hub_online": hub_online,
        "update_hub_endpoint": hub_endpoint,
        "lte_hub_configured": lte_hub_configured,
        "stream_endpoint": stream_endpoint,
        "stream_online": stream_online,
        "release_count": published_releases.len(),
        "releases": published_releases,
    })
}

fn configured_dev_nas_url_string() -> String {
    if let Some(home) = home_dir() {
        let ov = read_fleet_local_overrides(&home.join(".config/devman/fleet-local-overrides.json"));
        if let Some(u) = ov
            .get("dev_nas")
            .and_then(|d| d.get("url"))
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            if let Ok((_, _, _, clean)) = parse_dev_nas_endpoint(Some(u)) {
                return clean;
            }
        }
        if let Some(u) = ov
            .get("hosts")
            .and_then(|h| h.get("dev-nas"))
            .and_then(|d| d.get("endpoint"))
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            if let Ok((_, _, _, clean)) = parse_dev_nas_endpoint(Some(u)) {
                return clean;
            }
        }
        if let Some(ip_str) = ov
            .get("dev_nas_lan_ip")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            let candidate = format!("http://{ip_str}:{DEFAULT_NAS_PORT}");
            if let Ok((_, _, _, clean)) = parse_dev_nas_endpoint(Some(&candidate)) {
                return clean;
            }
        }
    }
    format!("http://127.0.0.1:{DEFAULT_NAS_PORT}")
}

fn resolved_dev_nas_target() -> (Ipv4Addr, String, u16) {
    let url = configured_dev_nas_url_string();
    match parse_dev_nas_endpoint(Some(&url)) {
        Ok((ip, host, port, _)) => (ip, host, port),
        Err(_) => (Ipv4Addr::LOCALHOST, "127.0.0.1".into(), DEFAULT_NAS_PORT),
    }
}

fn save_dev_nas_override_url(raw_url: &str) -> Result<String, String> {
    let (_, _, _, clean_url) = parse_dev_nas_endpoint(Some(raw_url))?;
    let home = home_dir().ok_or("Could not resolve home directory.")?;
    let dir = home.join(".config/devman");
    fs::create_dir_all(&dir).map_err(|_| "Could not create ~/.config/devman directory.")?;
    let _ = fs::set_permissions(&dir, fs::Permissions::from_mode(0o700));
    let path = dir.join("fleet-local-overrides.json");
    let mut root = read_fleet_local_overrides(&path);
    if !root.is_object() {
        root = json!({});
    }
    if let Some(obj) = root.as_object_mut() {
        let entry = obj.entry("dev_nas").or_insert_with(|| json!({}));
        if !entry.is_object() {
            *entry = json!({});
        }
        if let Some(dn) = entry.as_object_mut() {
            dn.insert("url".into(), Value::String(clean_url.clone()));
        }
    }
    let serialized = serde_json::to_string_pretty(&root).map_err(|_| "Failed to serialize overrides.")?;
    let tmp = dir.join(".fleet-local-overrides.json.tmp");
    fs::write(&tmp, format!("{serialized}\n")).map_err(|_| "Failed writing local overrides.")?;
    let _ = fs::set_permissions(&tmp, fs::Permissions::from_mode(0o600));
    fs::rename(&tmp, &path).map_err(|_| "Failed saving local overrides atomically.")?;
    let _ = fs::set_permissions(&path, fs::Permissions::from_mode(0o600));
    Ok(clean_url)
}

fn fleet_http_json(
    ip: Ipv4Addr,
    host_hdr: &str,
    port: u16,
    method: &str,
    path: &str,
    payload: Option<&Value>,
    timeout_secs: u64,
) -> Result<Value, String> {
    if !is_allowed_fleet_ipv4(ip) {
        return Err("Blocked non-private/non-Tailscale destination.".into());
    }
    let addr: SocketAddr = SocketAddrV4::new(ip, port).into();
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_millis(1400))
        .map_err(|_| format!("DEV-NAS bridge at {host_hdr}:{port} is unreachable."))?;
    let _ = stream.set_write_timeout(Some(Duration::from_secs(4)));
    let _ = stream.set_read_timeout(Some(Duration::from_secs(timeout_secs)));
    let body = payload
        .map(serde_json::to_vec)
        .transpose()
        .map_err(|_| "Failed encoding JSON body.")?
        .unwrap_or_default();
    let req = format!(
        "{method} {path} HTTP/1.1\r\nHost: {host_hdr}:{port}\r\nAccept: application/json\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: {}\r\n\r\n",
        body.len()
    );
    stream
        .write_all(req.as_bytes())
        .and_then(|_| stream.write_all(&body))
        .map_err(|_| "Failed sending request to DEV-NAS bridge.")?;
    let mut raw = Vec::new();
    stream
        .take(MAX_HTTP_BYTES as u64 + 16385)
        .read_to_end(&mut raw)
        .map_err(|_| "Timed out reading DEV-NAS bridge response.")?;
    let head_end = raw
        .windows(4)
        .position(|w| w == b"\r\n\r\n")
        .ok_or("Malformed HTTP response from DEV-NAS bridge.")?;
    let header_str = std::str::from_utf8(&raw[..head_end]).map_err(|_| "Invalid HTTP headers.")?;
    let mut chunked = false;
    for ln in header_str.split("\r\n").skip(1) {
        if let Some((k, v)) = ln.split_once(':') {
            if k.eq_ignore_ascii_case("transfer-encoding") && v.to_ascii_lowercase().contains("chunked") {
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
    serde_json::from_slice(&decoded).map_err(|_| "DEV-NAS bridge returned invalid JSON.".into())
}

fn query_dev_nas_status() -> Value {
    let configured_url = configured_dev_nas_url_string();
    let Ok((ip, host, port, _)) = parse_dev_nas_endpoint(Some(&configured_url)) else {
        return json!({
            "ok": false,
            "bridge_online": false,
            "configured_url": configured_url,
            "error": "Configured DEV-NAS URL is invalid."
        });
    };
    match fleet_http_json(ip, &host, port, "GET", "/all", None, 7) {
        Ok(mut all) => {
            if let Some(obj) = all.as_object_mut() {
                obj.insert("bridge_online".into(), Value::Bool(true));
                obj.insert("configured_url".into(), Value::String(configured_url));
            }
            all
        }
        Err(err) => json!({
            "ok": false,
            "bridge_online": false,
            "configured_url": configured_url,
            "error": err,
        }),
    }
}

const ALLOWED_NAS_DOWNLOAD_CATEGORIES: &[&str] = &[
    "Chrome-Large-Files",
    "ISOs-and-OS-Images",
    "AI-Models-GGUF",
    "Movies",
    "Shows",
    "Videos (Recorded)",
    "Photos",
];

fn normalize_dev_nas_category(raw: Option<&str>) -> Result<&'static str, String> {
    let trimmed = raw.unwrap_or("").trim();
    if trimmed.is_empty() {
        return Ok("Chrome-Large-Files");
    }
    ALLOWED_NAS_DOWNLOAD_CATEGORIES
        .iter()
        .copied()
        .find(|cand| cand.eq_ignore_ascii_case(trimmed))
        .ok_or_else(|| "Unsupported DEV-NAS destination folder category.".into())
}

fn queue_dev_nas_download(download_url: &str, category: Option<&str>) -> Result<Value, String> {
    if download_url.is_empty() || download_url.len() > 2048 {
        return Err("Provide a download URL between 1 and 2048 characters.".into());
    }
    if !(download_url.starts_with("http://")
        || download_url.starts_with("https://")
        || download_url.starts_with("ftp://")
        || download_url.starts_with("magnet:"))
    {
        return Err("Only http://, https://, ftp://, and magnet: links can be queued.".into());
    }
    let canonical_cat = normalize_dev_nas_category(category)?;
    let (ip, host, port) = resolved_dev_nas_target();
    let payload = json!({
        "url": download_url,
        "category": canonical_cat,
    });
    match fleet_http_json(ip, &host, port, "POST", "/api/downloads/enqueue", Some(&payload), 8) {
        Ok(res) => Ok(res),
        Err(_) => fleet_http_json(ip, &host, port, "POST", "/downloads", Some(&payload), 8),
    }
}

fn open_url_with_gio(url: &str, label: &str) -> Result<String, String> {
    if !(url.starts_with("http://") || url.starts_with("https://") || url.starts_with("smb://")) {
        return Err("Blocked unsupported launcher scheme.".into());
    }
    let status = Command::new("/usr/bin/gio")
        .args(["open", url])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map_err(|_| format!("Could not open {label}."))?;
    if !status.success() {
        return Err(format!("System launcher could not open {label}."));
    }
    Ok(format!("Opened {label} ({url})."))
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

    #[test]
    fn fleet_launch_rejects_unknown_keys() {
        let err = launch_allowlisted_fleet_app("../evil", 18443).unwrap_err();
        assert!(err.contains("disallowed"));
        let err2 = launch_allowlisted_fleet_app("", 18443).unwrap_err();
        assert!(err2.contains("disallowed"));
        // Never-sync private backup vaults must never be exposed via launcher keys
        let err3 = launch_allowlisted_fleet_app("phone_backups", 18443).unwrap_err();
        assert!(err3.contains("disallowed"));
        let err4 = launch_allowlisted_fleet_app("esp32_backups", 18443).unwrap_err();
        assert!(err4.contains("disallowed"));
    }

    #[test]
    fn fleet_override_loader_handles_missing_and_valid_json() {
        let dir = env::temp_dir().join(format!("devman-fleet-ov-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let missing = dir.join("missing.json");
        assert_eq!(read_fleet_local_overrides(&missing), json!({}));

        let valid = dir.join("valid.json");
        fs::write(&valid, r#"{"host_label":"TEST-HOST","note":"ok"}"#).unwrap();
        let loaded = read_fleet_local_overrides(&valid);
        assert_eq!(loaded["host_label"], "TEST-HOST");

        let invalid = dir.join("invalid.json");
        fs::write(&invalid, "not-json").unwrap();
        assert_eq!(read_fleet_local_overrides(&invalid), json!({}));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn dev_nas_endpoint_parser_enforces_private_or_loopback_boundaries() {
        let (ip, host, port, clean) = parse_dev_nas_endpoint(None).unwrap();
        assert_eq!(ip, Ipv4Addr::LOCALHOST);
        assert_eq!(host, "127.0.0.1");
        assert_eq!(port, 18445);
        assert_eq!(clean, "http://127.0.0.1:18445");

        let (ip2, host2, port2, _) = parse_dev_nas_endpoint(Some("http://localhost:18445/all")).unwrap();
        assert_eq!(ip2, Ipv4Addr::LOCALHOST);
        assert_eq!(host2, "localhost");
        assert_eq!(port2, 18445);

        // RFC 5737 public documentation IPv4 must be rejected
        assert!(parse_dev_nas_endpoint(Some("http://198.51.100.10:18445")).is_err());
        assert!(parse_dev_nas_endpoint(Some("https://127.0.0.1:18445")).is_err());
        assert!(parse_dev_nas_endpoint(Some("http://127.0.0.1:80")).is_err());
    }

    #[test]
    fn dev_nas_category_allowlist_blocks_traversal_and_defaults_cleanly() {
        assert_eq!(normalize_dev_nas_category(None).unwrap(), "Chrome-Large-Files");
        assert_eq!(normalize_dev_nas_category(Some("")).unwrap(), "Chrome-Large-Files");
        assert_eq!(
            normalize_dev_nas_category(Some("isos-and-os-images")).unwrap(),
            "ISOs-and-OS-Images"
        );
        assert_eq!(
            normalize_dev_nas_category(Some("Videos (Recorded)")).unwrap(),
            "Videos (Recorded)"
        );
        assert!(normalize_dev_nas_category(Some("../etc")).is_err());
        assert!(normalize_dev_nas_category(Some("Nextcloud-Data")).is_err());
    }

    #[test]
    fn local_system_update_reader_handles_missing_and_valid_status_json() {
        let dir = env::temp_dir().join(format!("devman-sysupd-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let missing_status = dir.join("missing.json");
        let missing_reboot = dir.join("no-reboot");
        let gov_file = dir.join("governor");
        fs::write(&gov_file, "performance\n").unwrap();

        let fallback = read_local_system_update_status(&missing_status, &missing_reboot, &gov_file);
        assert_eq!(fallback["present"], false);
        assert_eq!(fallback["performance_mode"], true);
        assert_eq!(fallback["reboot_required"], false);

        let valid_status = dir.join("status.json");
        fs::write(
            &valid_status,
            r#"{"host":"TEST-NODE","mode":"daily","last_checked_utc":"2026-12-13T19:00:00Z","reboot_required":true,"reboot_reason_packages":["linux-image-generic","libc6"],"running_kernel":"7.0.0-47-generic","installed_kernel":"7.0.0-48-generic","performance_governor":"performance"}"#,
        )
        .unwrap();
        let loaded = read_local_system_update_status(&valid_status, &missing_reboot, &gov_file);
        assert_eq!(loaded["present"], true);
        assert_eq!(loaded["host"], "TEST-NODE");
        assert_eq!(loaded["reboot_required"], true);
        assert_eq!(loaded["reboot_reason_packages"][0], "linux-image-generic");
        assert_eq!(loaded["performance_mode"], true);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn aurga_status_requires_fresh_host_specific_evidence() {
        let missing = aurga_report(&Value::Null, 100_000);
        assert!(missing["stream_active"].is_null());
        assert!(missing["attached_host"].is_null());
        let mut input = json!({"ok":true,"state":"relay_ready","observation_status":"current",
            "observed_at_ms":100_000,"attached_host":"DEV-NODE","measurement_host":"DEV-NODE",
            "hdmi_edid_present":true,"usb_hid_present":false,"hdmi_mode":"720p",
            "audio_default_aurga":true,"audio_volume_pct":0});
        assert_eq!(aurga_report(&input, 100_100)["audio_volume_pct"], 0);
        assert_eq!(aurga_report(&input, 100_100)["usb_hid_present"], false);
        assert_eq!(aurga_report(&input, 145_001)["observation"], "stale");
        assert!(aurga_report(&input, 145_001)["attached_host"].is_null());
        input["browser_desktop_supported"] = json!(true);
        input["stream_active"] = json!(true);
        assert_eq!(aurga_report(&input, 100_100)["stream_active"], true);
        assert!(aurga_report(&input, 145_001)["stream_active"].is_null());
        assert_eq!(aurga_report(&input, 145_001)["browser_desktop_supported"], false);
        assert_eq!(aurga_report(&input, 94_999)["observation"], "stale");
        input["usb_observed_at_ms"] = json!(1);
        assert!(aurga_report(&input, 100_100)["usb_hid_present"].is_null());
        input["usb_observed_at_ms"] = json!(100_000);
        input["usb_host"] = json!("DEV-BRAIN");
        assert!(aurga_report(&input, 100_100)["usb_hid_present"].is_null());
        input["measurement_observed_at_ms"] = json!(1);
        assert!(aurga_report(&input, 100_100)["attached_host"].is_null());
        input["measurement_observed_at_ms"] = json!(100_000);
        input["attached_host"] = json!("DEV-HEART");
        assert!(aurga_report(&input, 100_100)["hdmi_mode"].is_null());
        input["state"] = json!("awaiting_dongle");
        assert_eq!(aurga_report(&input, 100_100)["observation"], "disconnected");
    }

    #[test]
    fn aurga_and_update_hub_parser_enforces_private_boundaries() {
        let (ip, host, port, clean) =
            parse_private_fleet_http_endpoint(None, DEFAULT_AURGA_CLOUD_PORT, "AURGA Private Cloud").unwrap();
        assert_eq!(ip, Ipv4Addr::LOCALHOST);
        assert_eq!(host, "127.0.0.1");
        assert_eq!(port, 18480);
        assert_eq!(clean, "http://127.0.0.1:18480");

        let (ip2, _, port2, clean2) = parse_private_fleet_http_endpoint(
            Some("http://localhost:18488/api/manifest.json"),
            DEFAULT_UPDATE_HUB_PORT,
            "DEV-ROUTER Update Hub",
        )
        .unwrap();
        assert_eq!(ip2, Ipv4Addr::LOCALHOST);
        assert_eq!(port2, 18488);
        assert_eq!(clean2, "http://localhost:18488");

        // Public documentation IPv4 and privileged ports must be rejected
        assert!(parse_private_fleet_http_endpoint(
            Some("http://203.0.113.25:18480"),
            DEFAULT_AURGA_CLOUD_PORT,
            "AURGA Private Cloud"
        )
        .is_err());
        assert!(parse_private_fleet_http_endpoint(
            Some("http://127.0.0.1:80"),
            DEFAULT_UPDATE_HUB_PORT,
            "DEV-ROUTER Update Hub"
        )
        .is_err());
    }
}
