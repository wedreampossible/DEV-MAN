//! The desktop can inspect three bounded status records and start one user service.
//! Cloud credentials and destination selection belong to the separate backup agent.
use crate::projects::caller_allowed;
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use std::{
    env,
    fs::{self, File, OpenOptions},
    io::{ErrorKind, Read, Write},
    os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    time::{SystemTime, UNIX_EPOCH},
};

const SERVICE: &str = "devman-drive-backup.service";
const TIMER: &str = "devman-drive-backup.timer";
const SYSTEMCTL: &str = "/usr/bin/systemctl";
const MAX_RECORD: u64 = 8192;

unsafe extern "C" {
    safe fn geteuid() -> u32;
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Action { Status, Start }

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request { action: Action }

#[derive(Deserialize)]
struct Readiness { version: u8, configured: bool }

#[derive(Deserialize)]
struct Attempt { version: u8, state: String }

#[derive(Deserialize)]
struct Success { version: u8, completed_at: String, files: u64, bytes: u64, verification: String }

#[derive(Serialize, Debug)]
struct Verified { completed_at: String, files: u64, bytes: u64 }

#[derive(Serialize)]
pub struct Report {
    service: &'static str,
    configured: bool,
    schedule: &'static str,
    phase: &'static str,
    last_verified: Option<Verified>,
}

#[derive(Default)]
struct Unit { load: String, active: String, enabled: String }

fn unit_properties(unit: &str) -> Unit {
    let mut status = Unit::default();
    let Ok(output) = Command::new(SYSTEMCTL)
        .args(["--user", "--no-pager", "show", "--property=LoadState,ActiveState,UnitFileState", "--", unit])
        .stdin(Stdio::null()).stderr(Stdio::null()).output() else { return status };
    for line in String::from_utf8_lossy(&output.stdout).lines() {
        if let Some(v) = line.strip_prefix("LoadState=") { status.load = v.to_owned(); }
        if let Some(v) = line.strip_prefix("ActiveState=") { status.active = v.to_owned(); }
        if let Some(v) = line.strip_prefix("UnitFileState=") { status.enabled = v.to_owned(); }
    }
    status
}

fn state_directory() -> Result<PathBuf, String> {
    let base = env::var_os("XDG_STATE_HOME").map(PathBuf::from).filter(|p| p.is_absolute())
        .or_else(|| env::var_os("HOME").map(PathBuf::from).filter(|p| p.is_absolute()).map(|h| h.join(".local/state")))
        .ok_or("Could not locate your backup status directory.")?;
    Ok(base.join("devman-drive-backup"))
}

const INVALID_STATE: &str = "Could not verify the local backup records. Check the backup service and refresh.";

fn record<T: DeserializeOwned>(dir: &Path, name: &str) -> Result<Option<T>, String> {
    let path = dir.join(name);
    let before = match fs::symlink_metadata(&path) {
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
        other => other.map_err(|_| INVALID_STATE)?,
    };
    if !before.is_file() || before.uid() != geteuid() || before.nlink() != 1 || before.mode() & 0o022 != 0 || before.len() > MAX_RECORD {
        return Err(INVALID_STATE.into());
    }
    let file = File::open(&path).map_err(|_| INVALID_STATE)?;
    let after = file.metadata().map_err(|_| INVALID_STATE)?;
    if before.dev() != after.dev() || before.ino() != after.ino() || !after.is_file() {
        return Err(INVALID_STATE.into());
    }
    let mut data = Vec::new();
    file.take(MAX_RECORD + 1).read_to_end(&mut data).map_err(|_| INVALID_STATE)?;
    if data.len() as u64 > MAX_RECORD { return Err(INVALID_STATE.into()); }
    serde_json::from_slice(&data).map(Some).map_err(|_| INVALID_STATE.into())
}

fn valid_utc(s: &str) -> bool {
    let Some(date) = s.strip_suffix('Z').or_else(|| s.strip_suffix("+00:00")) else { return false };
    let (stamp, fraction) = date.split_once('.').map_or((date, None), |(v, f)| (v, Some(f)));
    if stamp.len() != 19 || !stamp.is_ascii() || fraction.is_some_and(|f| f.is_empty() || f.len() > 9 || !f.bytes().all(|c| c.is_ascii_digit())) {
        return false;
    }
    let bytes = stamp.as_bytes();
    if [bytes[4], bytes[7], bytes[10], bytes[13], bytes[16]] != *b"--T::" { return false; }
    let number = |a: usize, b: usize| {
        let part = &stamp[a..b];
        part.bytes().all(|c| c.is_ascii_digit()).then(|| part.parse::<u32>().ok()).flatten().unwrap_or(u32::MAX)
    };
    let (year, month, day) = (number(0,4), number(5,7), number(8,10));
    let days = match month {
        2 if year.is_multiple_of(4) && (!year.is_multiple_of(100) || year.is_multiple_of(400)) => 29,
        2 => 28, 4 | 6 | 9 | 11 => 30, 1 | 3 | 5 | 7 | 8 | 10 | 12 => 31, _ => 0,
    };
    (1..=9999).contains(&year) && (1..=days).contains(&day) && number(11,13)<24 && number(14,16)<60 && number(17,19)<60
}

fn summarize(unit: Unit, timer: Unit, ready: Option<Readiness>, attempt: Option<Attempt>, success: Option<Success>) -> Result<Report, String> {
    if ready.as_ref().is_some_and(|r| r.version != 1) || attempt.as_ref().is_some_and(|a| a.version != 1 || !matches!(a.state.as_str(), "running"|"verified"|"failed")) {
        return Err(INVALID_STATE.into());
    }
    let last_verified = match success {
        Some(s) if s.version == 1 && s.verification == "one-way checksum" && valid_utc(&s.completed_at) =>
            Some(Verified { completed_at: s.completed_at, files: s.files, bytes: s.bytes }),
        Some(_) => return Err(INVALID_STATE.into()),
        None => None,
    };
    let service = match unit.load.as_str() { "loaded" => "installed", "not-found" => "missing", _ => "unavailable" };
    let phase = if matches!(unit.active.as_str(), "activating" | "active" | "reloading" | "deactivating") {
        "running"
    } else if unit.active == "failed" || attempt.as_ref().is_some_and(|a| a.state == "failed") {
        "failed"
    } else if attempt.as_ref().is_some_and(|a| a.state == "running") && unit.active == "inactive" {
        "interrupted"
    } else { "idle" };
    let schedule = match (timer.load.as_str(), timer.active.as_str(), timer.enabled.as_str()) {
        ("loaded", "active", "enabled") => "scheduled",
        ("loaded", "active", _) => "session",
        ("not-found", _, _) | ("loaded", _, _) => "off",
        _ => "unknown",
    };
    Ok(Report { service, configured: service == "installed" && ready.is_some_and(|r| r.configured), schedule, phase, last_verified })
}

fn execute(action: Action) -> Result<Report, String> {
    let dir = state_directory()?;
    match fs::symlink_metadata(&dir) {
        Ok(meta) if meta.is_dir() && meta.uid() == geteuid() && meta.mode() & 0o022 == 0
            && dir.canonicalize().ok().as_ref() == Some(&dir) => (),
        Err(e) if e.kind() == ErrorKind::NotFound => (),
        _ => return Err(INVALID_STATE.into()),
    }
    let mut report = summarize(unit_properties(SERVICE), unit_properties(TIMER), record(&dir,"readiness.json")?, record(&dir,"last-attempt.json")?, record(&dir,"last-success.json")?)?;
    if matches!(action, Action::Start) {
        if !report.configured { return Err("Set up and authorize the Google Drive backup service before starting a backup.".into()); }
        if report.phase != "running" {
            let status = Command::new(SYSTEMCTL).args(["--user", "--no-block", "start", "--", SERVICE])
                .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).status();
            if !status.is_ok_and(|s| s.success()) { return Err("The user service manager could not queue the backup. Check the service and retry.".into()); }
            report.phase = "queued";
        }
    }
    Ok(report)
}

#[tauri::command]
pub async fn drive_backup(webview: tauri::Webview, request: Request) -> Result<Report, String> {
    let url = webview.url().map_err(|_| "Could not verify the DEV-MAN window.")?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err("Open backups from the main DEV-MAN window.".into());
    }
    tauri::async_runtime::spawn_blocking(move || execute(request.action)).await.map_err(|_| "The backup status check stopped unexpectedly.")?
}

// ---------------------------------------------------------------------------
// DEV-MAN SYNC Hub: Cloud & Workstation Sync, QR Project Share, Off-Grid USB
// ---------------------------------------------------------------------------

const GCP_CLIENTS_URL: &str = "https://console.cloud.google.com/auth/clients";
const MAX_SHARE_FILE_BYTES: u64 = 32 * 1024 * 1024;
const MAX_SHARE_TOTAL_BYTES: u64 = 128 * 1024 * 1024;
const MAX_SHARE_FILES: usize = 500;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum SyncRequest {
    Status,
    ConnectDrive,
    OpenNextcloudFolder,
    OpenQuotaAdmin,
    CreateQrShare { project_id: String },
    RevokeQrShare { share_id: String },
    SyncOffgridUsb { target_path: String },
}

#[derive(Serialize)]
pub struct DriveSyncStatus {
    role: String,
    rclone_configured: bool,
    rclone_readonly: bool,
    service_installed: bool,
    backup_configured: bool,
    last_verified: Option<Verified>,
}

#[derive(Serialize)]
pub struct NextcloudSyncStatus {
    connected: bool,
    url: String,
    guest_admin_url: String,
    local_path: String,
    synced_items: u64,
}

#[derive(Serialize, Clone)]
pub struct ShareableProject {
    id: String,
    name: String,
    folder: String,
}

#[derive(Serialize, Deserialize, Clone)]
pub struct QrShareGrant {
    id: String,
    project_id: String,
    project_name: String,
    bundle_name: String,
    bundle_path: String,
    nextcloud_synced: bool,
    share_url: String,
    source_sha256: String,
    archive_sha256: String,
    verified: bool,
    files_count: usize,
    bytes: u64,
    created_at: String,
    expires_at: String,
    revoked: bool,
}

#[derive(Serialize, Clone)]
pub struct UsbTarget {
    id: String,
    label: String,
    path: String,
    kind: String,
    free_bytes: u64,
}

#[derive(Serialize, Deserialize, Clone)]
pub struct OffgridReceipt {
    destination: String,
    completed_at: String,
    files: usize,
    bytes: u64,
    manifest_sha256: String,
    verified: bool,
}

#[derive(Serialize)]
pub struct SyncState {
    drive: DriveSyncStatus,
    nextcloud: NextcloudSyncStatus,
    projects: Vec<ShareableProject>,
    shares: Vec<QrShareGrant>,
    usb_targets: Vec<UsbTarget>,
    last_offgrid: Option<OffgridReceipt>,
    notice: String,
}

struct Sha256State {
    h: [u32; 8],
    buf: [u8; 64],
    buf_len: usize,
    total_len: u64,
}

impl Sha256State {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];

    fn new() -> Self {
        Self {
            h: [
                0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
            ],
            buf: [0u8; 64],
            buf_len: 0,
            total_len: 0,
        }
    }

    fn compress(&mut self, block: &[u8; 64]) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([block[4 * i], block[4 * i + 1], block[4 * i + 2], block[4 * i + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
        }
        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = self.h;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = h.wrapping_add(s1).wrapping_add(ch).wrapping_add(Self::K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);
            h = g; g = f; f = e; e = d.wrapping_add(temp1);
            d = c; c = b; b = a; a = temp1.wrapping_add(temp2);
        }
        for (dst, add) in self.h.iter_mut().zip([a, b, c, d, e, f, g, h]) {
            *dst = dst.wrapping_add(add);
        }
    }

    fn update(&mut self, mut data: &[u8]) {
        self.total_len = self.total_len.wrapping_add(data.len() as u64);
        if self.buf_len > 0 {
            let take = (64 - self.buf_len).min(data.len());
            self.buf[self.buf_len..self.buf_len + take].copy_from_slice(&data[..take]);
            self.buf_len += take;
            data = &data[take..];
            if self.buf_len == 64 {
                let block = self.buf;
                self.compress(&block);
                self.buf_len = 0;
            }
        }
        while data.len() >= 64 {
            let mut block = [0u8; 64];
            block.copy_from_slice(&data[..64]);
            self.compress(&block);
            data = &data[64..];
        }
        if !data.is_empty() {
            self.buf[..data.len()].copy_from_slice(data);
            self.buf_len = data.len();
        }
    }

    fn finalize_hex(mut self) -> String {
        let bit_len = self.total_len.wrapping_mul(8);
        self.update(&[0x80]);
        if self.buf_len > 56 {
            let zeros = [0u8; 64];
            let rem = 64 - self.buf_len;
            self.update(&zeros[..rem]);
        }
        let pad = 56 - self.buf_len;
        let zeros = [0u8; 56];
        if pad > 0 {
            self.update(&zeros[..pad]);
        }
        self.update(&bit_len.to_be_bytes());
        let mut out = String::with_capacity(64);
        for word in self.h {
            use std::fmt::Write as _;
            let _ = write!(out, "{word:08x}");
        }
        out
    }
}

fn sha256_bytes(data: &[u8]) -> String {
    let mut s = Sha256State::new();
    s.update(data);
    s.finalize_hex()
}

fn sha256_file(path: &Path) -> Result<(String, u64), String> {
    let mut file = File::open(path).map_err(|_| format!("Could not read {} for verification.", path.display()))?;
    let mut hasher = Sha256State::new();
    let mut buf = [0u8; 64 * 1024];
    let mut total = 0u64;
    loop {
        let n = file.read(&mut buf).map_err(|_| "File read interrupted during SHA-256 verification.".to_string())?;
        if n == 0 { break; }
        hasher.update(&buf[..n]);
        total += n as u64;
    }
    Ok((hasher.finalize_hex(), total))
}

fn copy_dual_sha256(src: &Path, dst: &Path) -> Result<(String, String, u64), String> {
    if let Some(parent) = dst.parent() {
        fs::create_dir_all(parent).map_err(|_| "Could not prepare destination folder.".to_string())?;
    }
    let mut reader = File::open(src).map_err(|_| "Could not open source file for verified copy.".to_string())?;
    let tmp = dst.with_extension("part");
    let mut writer = OpenOptions::new()
        .write(true).create(true).truncate(true).mode(0o644)
        .open(&tmp).map_err(|_| "Could not write destination file.".to_string())?;
    let mut src_hash = Sha256State::new();
    let mut buf = [0u8; 64 * 1024];
    let mut copied = 0u64;
    loop {
        let n = reader.read(&mut buf).map_err(|_| "Read error during verified copy.".to_string())?;
        if n == 0 { break; }
        writer.write_all(&buf[..n]).map_err(|_| "Write error during verified copy.".to_string())?;
        src_hash.update(&buf[..n]);
        copied += n as u64;
    }
    writer.sync_all().map_err(|_| "Destination storage did not confirm write.".to_string())?;
    drop(writer);
    let source_sha = src_hash.finalize_hex();
    let (archive_sha, reread_bytes) = sha256_file(&tmp)?;
    if source_sha != archive_sha || reread_bytes != copied {
        let _ = fs::remove_file(&tmp);
        return Err("Dual SHA-256 verification failed after copy.".into());
    }
    fs::rename(&tmp, dst).map_err(|_| "Could not publish verified copy.".to_string())?;
    Ok((source_sha, archive_sha, copied))
}

fn home_dir() -> Result<PathBuf, String> {
    env::var_os("HOME").map(PathBuf::from).filter(|p| p.is_absolute()).ok_or_else(|| "HOME directory is unavailable.".into())
}

fn sync_state_dir() -> Result<PathBuf, String> {
    let base = env::var_os("XDG_STATE_HOME").map(PathBuf::from).filter(|p| p.is_absolute())
        .or_else(|| home_dir().ok().map(|h| h.join(".local/state")))
        .ok_or("Could not locate sync state directory.")?;
    let dir = base.join("devman-sync");
    if !dir.exists() {
        fs::DirBuilder::new().recursive(true).mode(0o700).create(&dir).map_err(|_| "Could not create devman-sync state folder.")?;
    }
    let _ = fs::set_permissions(&dir, fs::Permissions::from_mode(0o700));
    Ok(dir)
}

fn write_private_json<T: Serialize>(path: &Path, val: &T) -> Result<(), String> {
    let bytes = serde_json::to_vec_pretty(val).map_err(|_| "Could not serialize sync record.".to_string())?;
    let tmp = path.with_extension("json.tmp");
    let mut f = OpenOptions::new().write(true).create(true).truncate(true).mode(0o600)
        .open(&tmp).map_err(|_| "Could not write sync state file.".to_string())?;
    f.write_all(&bytes).and_then(|_| f.write_all(b"\n")).and_then(|_| f.sync_all())
        .map_err(|_| "Could not flush sync state file.".to_string())?;
    fs::rename(&tmp, path).map_err(|_| "Could not update sync state file.".to_string())?;
    let _ = fs::set_permissions(path, fs::Permissions::from_mode(0o600));
    Ok(())
}

fn random_hex(num_bytes: usize) -> Result<String, String> {
    let mut raw = vec![0u8; num_bytes];
    getrandom::fill(&mut raw).map_err(|_| "System randomness unavailable.".to_string())?;
    let mut out = String::with_capacity(num_bytes * 2);
    for b in raw {
        use std::fmt::Write as _;
        let _ = write!(out, "{b:02x}");
    }
    Ok(out)
}

fn utc_iso_offset(add_secs: u64) -> String {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs() + add_secs;
    // Civil date conversion (Howard Hinnant algorithm)
    let z = (secs / 86400) as i64 + 719468;
    let era = z.div_euclid(146097);
    let doe = (z - era * 146097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = y + i64::from(m <= 2);
    let rem = secs % 86400;
    let h = rem / 3600;
    let min = (rem % 3600) / 60;
    let s = rem % 60;
    format!("{year:04}-{m:02}-{d:02}T{h:02}:{min:02}:{s:02}Z")
}

fn parse_rclone_gdrive_mode(conf_text: &str) -> (bool, bool) {
    let mut in_gdrive = false;
    let mut found_gdrive = false;
    let mut readonly = false;
    for line in conf_text.lines() {
        let t = line.trim();
        if t.starts_with('[') && t.ends_with(']') {
            in_gdrive = t == "[gdrive]";
            if in_gdrive { found_gdrive = true; }
            continue;
        }
        if in_gdrive {
            if let Some((k, v)) = t.split_once('=') {
                if k.trim().eq_ignore_ascii_case("scope") && v.trim() == "drive.readonly" {
                    readonly = true;
                }
            }
        }
    }
    (found_gdrive, readonly)
}

fn inspect_drive_status(home: &Path) -> DriveSyncStatus {
    let backup_report = execute(Action::Status).ok();
    let service_installed = backup_report.as_ref().is_some_and(|r| r.service == "installed");
    let backup_configured = backup_report.as_ref().is_some_and(|r| r.configured);
    let last_verified = backup_report.and_then(|r| r.last_verified);
    let rclone_conf = home.join(".config/rclone/rclone.conf");
    let (rclone_configured, rclone_readonly) = fs::read_to_string(&rclone_conf)
        .map(|text| parse_rclone_gdrive_mode(&text))
        .unwrap_or((false, false));
    let role = if service_installed && backup_configured {
        "primary_publisher"
    } else if rclone_configured && rclone_readonly {
        "read_only_mirror"
    } else if rclone_configured {
        "rclone_connected"
    } else {
        "not_connected"
    };
    DriveSyncStatus {
        role: role.to_string(),
        rclone_configured,
        rclone_readonly,
        service_installed,
        backup_configured,
        last_verified,
    }
}

fn inspect_nextcloud(home: &Path) -> NextcloudSyncStatus {
    let cfg_path = home.join(".config/Nextcloud/nextcloud.cfg");
    let mut url = String::new();
    let mut local_path = home.join("Nextcloud");
    let mut connected = false;
    if let Ok(text) = fs::read_to_string(&cfg_path) {
        for line in text.lines() {
            let t = line.trim();
            if let Some((k, v)) = t.split_once('=') {
                let k = k.trim();
                let v = v.trim();
                if k.ends_with("\\url") && (v.starts_with("https://") || v.starts_with("http://127.0.0.1") || v.starts_with("http://localhost")) {
                    url = v.trim_end_matches('/').to_string();
                    connected = true;
                } else if k.ends_with("\\localPath") && !v.is_empty() {
                    local_path = PathBuf::from(v.trim_end_matches('/'));
                }
            }
        }
    }
    let mut synced_items = 0u64;
    if let Ok(entries) = fs::read_dir(&local_path) {
        for e in entries.flatten() {
            if let Some(name) = e.file_name().to_str() {
                if !name.starts_with('.') {
                    synced_items += 1;
                }
            }
        }
    }
    let guest_admin_url = if url.is_empty() {
        String::new()
    } else {
        format!("{}/index.php/apps/devcloud_archive/guest-admin", url.trim_end_matches('/'))
    };
    NextcloudSyncStatus {
        connected: connected && local_path.is_dir(),
        url,
        guest_admin_url,
        local_path: local_path.display().to_string(),
        synced_items,
    }
}

fn discover_projects(home: &Path) -> Vec<ShareableProject> {
    let mut out = Vec::new();
    let mut seen = std::collections::HashSet::new();
    let catalog_path = home.join("Development Library/projects.json");
    if let Ok(raw) = fs::read_to_string(&catalog_path) {
        if let Ok(val) = serde_json::from_str::<serde_json::Value>(&raw) {
            if let Some(arr) = val.get("projects").and_then(|v| v.as_array()) {
                for item in arr {
                    let id = item.get("id").and_then(|v| v.as_str()).unwrap_or("").trim();
                    let name = item.get("name").and_then(|v| v.as_str()).unwrap_or("").trim();
                    let folder = item.get("folder").and_then(|v| v.as_str()).unwrap_or("").trim();
                    if !id.is_empty() && !name.is_empty() && !folder.is_empty() && Path::new(folder).is_dir() && seen.insert(id.to_string()) {
                        out.push(ShareableProject { id: id.to_string(), name: name.to_string(), folder: folder.to_string() });
                    }
                }
            }
        }
    }
    if out.is_empty() {
        let root = home.join("DEV-NODE/Projects");
        if let Ok(entries) = fs::read_dir(&root) {
            for e in entries.flatten() {
                if e.path().is_dir() {
                    if let Some(name) = e.file_name().to_str() {
                        let id = name.to_ascii_lowercase();
                        if seen.insert(id.clone()) {
                            out.push(ShareableProject { id, name: name.to_string(), folder: e.path().display().to_string() });
                        }
                    }
                }
            }
        }
    }
    out
}

fn free_bytes_for(path: &Path) -> u64 {
    let Ok(out) = Command::new("/usr/bin/df")
        .args(["-B1", "--output=avail", "--"])
        .arg(path)
        .stdin(Stdio::null()).stderr(Stdio::null()).output() else { return 0 };
    String::from_utf8_lossy(&out.stdout)
        .lines().nth(1)
        .and_then(|l| l.trim().parse::<u64>().ok())
        .unwrap_or(0)
}

fn discover_usb_targets(home: &Path) -> Vec<UsbTarget> {
    let mut targets = Vec::new();
    let user = env::var("USER").unwrap_or_default();
    let mut roots = vec![PathBuf::from("/mnt")];
    if !user.is_empty() {
        roots.push(PathBuf::from("/media").join(&user));
        roots.push(PathBuf::from("/run/media").join(&user));
    }
    for base in roots {
        if let Ok(entries) = fs::read_dir(&base) {
            for e in entries.flatten() {
                let p = e.path();
                if p.is_dir() {
                    let label = e.file_name().to_string_lossy().to_string();
                    let free = free_bytes_for(&p);
                    targets.push(UsbTarget {
                        id: format!("usb-{label}"),
                        label: format!("USB Drive: {label}"),
                        path: p.display().to_string(),
                        kind: "usb".into(),
                        free_bytes: free,
                    });
                }
            }
        }
    }
    let stage = if home.join("DEV-NODE").is_dir() {
        home.join("DEV-NODE/Backups/USB")
    } else {
        home.join("Backups/OffGrid-USB")
    };
    let _ = fs::create_dir_all(&stage);
    targets.push(UsbTarget {
        id: "local-usb-stage".into(),
        label: format!("Local Off-Grid Staging ({})", stage.display()),
        path: stage.display().to_string(),
        kind: "local_stage".into(),
        free_bytes: free_bytes_for(&stage),
    });
    targets
}

fn is_excluded_secret_or_build(name: &str) -> bool {
    let low = name.to_ascii_lowercase();
    matches!(
        low.as_str(),
        ".git" | "target" | "node_modules" | ".svelte-kit" | ".local" | "dist"
        | "rclone.conf" | "nextcloud.cfg" | "cookies" | "login data" | "id_rsa" | "id_ed25519"
    ) || low.starts_with(".env")
      || low.starts_with(".sync_")
      || low.contains("client_secret")
      || low.contains("secret")
      || low.contains("token")
      || low.contains("credential")
      || low.contains("password")
      || low.ends_with(".key")
      || low.ends_with(".pem")
      || low.ends_with(".p12")
      || low.ends_with(".sqlite3")
      || low.ends_with(".sqlite3-wal")
      || low.ends_with(".sqlite3-shm")
      || low.ends_with(".db")
}

fn collect_clean_files(root: &Path, dir: &Path, out: &mut Vec<(PathBuf, PathBuf)>, total_bytes: &mut u64) {
    let Ok(entries) = fs::read_dir(dir) else { return };
    for entry in entries.flatten() {
        if out.len() >= MAX_SHARE_FILES || *total_bytes >= MAX_SHARE_TOTAL_BYTES {
            return;
        }
        let name = entry.file_name().to_string_lossy().to_string();
        if is_excluded_secret_or_build(&name) {
            continue;
        }
        let path = entry.path();
        let Ok(meta) = fs::symlink_metadata(&path) else { continue };
        if meta.file_type().is_symlink() {
            continue;
        }
        if meta.is_dir() {
            collect_clean_files(root, &path, out, total_bytes);
        } else if meta.is_file() && meta.len() <= MAX_SHARE_FILE_BYTES && *total_bytes + meta.len() <= MAX_SHARE_TOTAL_BYTES {
            if let Ok(rel) = path.strip_prefix(root) {
                let rel_owned = rel.to_path_buf();
                *total_bytes += meta.len();
                out.push((path, rel_owned));
            }
        }
    }
}

fn load_shares(state_dir: &Path) -> Vec<QrShareGrant> {
    fs::read_to_string(state_dir.join("shares.json"))
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default()
}

fn load_offgrid_receipt(state_dir: &Path) -> Option<OffgridReceipt> {
    fs::read_to_string(state_dir.join("offgrid-receipt.json"))
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
}

fn slugify(name: &str) -> String {
    let mut s = String::new();
    for ch in name.chars() {
        if ch.is_ascii_alphanumeric() {
            s.push(ch.to_ascii_lowercase());
        } else if !s.ends_with('-') && !s.is_empty() {
            s.push('-');
        }
    }
    s.trim_matches('-').chars().take(32).collect()
}

fn spawn_xdg_open(target: &str) -> Result<(), String> {
    Command::new("/usr/bin/xdg-open")
        .arg(target)
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
        .spawn()
        .map_err(|_| "Could not open the requested destination on your desktop.".to_string())?;
    Ok(())
}

fn build_sync_state(home: &Path, state_dir: &Path, notice: String) -> SyncState {
    SyncState {
        drive: inspect_drive_status(home),
        nextcloud: inspect_nextcloud(home),
        projects: discover_projects(home),
        shares: load_shares(state_dir),
        usb_targets: discover_usb_targets(home),
        last_offgrid: load_offgrid_receipt(state_dir),
        notice,
    }
}

fn execute_sync_hub(request: SyncRequest) -> Result<SyncState, String> {
    let home = home_dir()?;
    let state_dir = sync_state_dir()?;
    execute_sync_hub_in(request, &home, &state_dir)
}

fn execute_sync_hub_in(request: SyncRequest, home: &Path, state_dir: &Path) -> Result<SyncState, String> {
    match request {
        SyncRequest::Status => Ok(build_sync_state(home, state_dir, String::new())),
        SyncRequest::ConnectDrive => {
            let wizard = Path::new("/usr/bin/devman-workstation-setup");
            if wizard.is_file() {
                Command::new(wizard)
                    .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
                    .spawn()
                    .map_err(|_| "Could not start Workstation Setup wizard.".to_string())?;
                Ok(build_sync_state(home, state_dir, "Opened DEV-MAN Workstation Setup for one-click read-only Drive sign-in.".into()))
            } else {
                spawn_xdg_open(GCP_CLIENTS_URL)?;
                Ok(build_sync_state(home, state_dir, "Opened Google Cloud OAuth Clients in your browser (replica stays read-only).".into()))
            }
        }
        SyncRequest::OpenNextcloudFolder => {
            let nc = inspect_nextcloud(home);
            let dir = PathBuf::from(&nc.local_path);
            if !dir.is_dir() {
                return Err("Nextcloud local folder was not found on this computer.".into());
            }
            spawn_xdg_open(&nc.local_path)?;
            Ok(build_sync_state(home, state_dir, format!("Opened {}", nc.local_path)))
        }
        SyncRequest::OpenQuotaAdmin => {
            let nc = inspect_nextcloud(home);
            if !nc.guest_admin_url.starts_with("https://") && !nc.guest_admin_url.starts_with("http://127.0.0.1") && !nc.guest_admin_url.starts_with("http://localhost") {
                return Err("Connect DEV-CLOUD Nextcloud first so DEV-MAN can discover your portal URL from ~/.config/Nextcloud/nextcloud.cfg.".into());
            }
            spawn_xdg_open(&nc.guest_admin_url)?;
            Ok(build_sync_state(home, state_dir, "Opened DEV-CLOUD Guest Administration in your browser — set account quota to Unlimited.".into()))
        }
        SyncRequest::CreateQrShare { project_id } => {
            let projects = discover_projects(home);
            let proj = projects.into_iter().find(|p| p.id == project_id)
                .ok_or_else(|| "Select a valid local project to share.".to_string())?;
            let src_root = PathBuf::from(&proj.folder);
            let grant_id = random_hex(6)?;
            let secret = random_hex(24)?;
            let slug = slugify(&proj.name);
            let bundle_name = format!("{slug}-{grant_id}.tar.gz");

            let stage_root = state_dir.join(format!("stage-{grant_id}"));
            let payload_dir = stage_root.join(&slug);
            fs::create_dir_all(&payload_dir).map_err(|_| "Could not create bundle staging directory.".to_string())?;

            let mut files = Vec::new();
            let mut total_bytes = 0u64;
            collect_clean_files(&src_root, &src_root, &mut files, &mut total_bytes);

            let mut manifest_entries = Vec::new();
            for (src_file, rel) in &files {
                let dst = payload_dir.join(rel);
                if let Some(parent) = dst.parent() {
                    let _ = fs::create_dir_all(parent);
                }
                if fs::copy(src_file, &dst).is_ok() {
                    if let Ok((hash, sz)) = sha256_file(&dst) {
                        manifest_entries.push(serde_json::json!({
                            "path": rel.display().to_string(),
                            "bytes": sz,
                            "sha256": hash,
                        }));
                    }
                }
            }
            let manifest = serde_json::json!({
                "grant_id": grant_id,
                "project": proj.name,
                "created_at": utc_iso_offset(0),
                "sanitized": true,
                "files": manifest_entries,
            });
            let _ = write_private_json(&payload_dir.join("SHARE-MANIFEST.json"), &manifest);

            let staged_tar = stage_root.join(&bundle_name);
            let tar_ok = Command::new("/usr/bin/tar")
                .args(["-czf"])
                .arg(&staged_tar)
                .args(["-C"])
                .arg(&stage_root)
                .arg(&slug)
                .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
                .status()
                .is_ok_and(|s| s.success());
            if !tar_ok {
                let _ = fs::remove_dir_all(&stage_root);
                return Err("Could not package the clean project share archive.".into());
            }

            let nc = inspect_nextcloud(home);
            let (dest_path, nextcloud_synced) = if nc.connected && Path::new(&nc.local_path).is_dir() {
                (PathBuf::from(&nc.local_path).join("DEV-MAN Shared").join(&bundle_name), true)
            } else {
                (state_dir.join("bundles").join(&bundle_name), false)
            };
            let (source_sha256, archive_sha256, bundle_bytes) = copy_dual_sha256(&staged_tar, &dest_path)?;
            let _ = fs::remove_dir_all(&stage_root);

            let share_url = if !nc.url.is_empty() {
                format!(
                    "{}/index.php/apps/devcloud_archive/visit?share={}#{}",
                    nc.url.trim_end_matches('/'),
                    grant_id,
                    secret
                )
            } else {
                format!("devman-share://local/{grant_id}#{secret}")
            };
            let grant = QrShareGrant {
                id: grant_id.clone(),
                project_id: proj.id,
                project_name: proj.name.clone(),
                bundle_name,
                bundle_path: dest_path.display().to_string(),
                nextcloud_synced,
                share_url,
                source_sha256,
                archive_sha256,
                verified: true,
                files_count: files.len(),
                bytes: bundle_bytes,
                created_at: utc_iso_offset(0),
                expires_at: utc_iso_offset(7 * 86400),
                revoked: false,
            };
            let mut shares = load_shares(state_dir);
            shares.insert(0, grant);
            shares.truncate(25);
            write_private_json(&state_dir.join("shares.json"), &shares)?;
            Ok(build_sync_state(
                home,
                state_dir,
                format!("Created verified QR share for {} (dual SHA-256 matched; {} files packaged).", proj.name, files.len()),
            ))
        }
        SyncRequest::RevokeQrShare { share_id } => {
            if share_id.len() != 12 || !share_id.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')) {
                return Err("Invalid share identifier.".into());
            }
            let mut shares = load_shares(state_dir);
            let mut found_name = None;
            for item in &mut shares {
                if item.id == share_id {
                    item.revoked = true;
                    if let Some((base, _)) = item.share_url.split_once('#') {
                        item.share_url = format!("{base}#revoked");
                    }
                    let bp = PathBuf::from(&item.bundle_path);
                    if bp.is_file() {
                        let _ = fs::remove_file(&bp);
                    }
                    found_name = Some(item.project_name.clone());
                }
            }
            let name = found_name.ok_or_else(|| "Share grant not found.".to_string())?;
            write_private_json(&state_dir.join("shares.json"), &shares)?;
            Ok(build_sync_state(home, state_dir, format!("Revoked QR share for {name} and removed the shared bundle.")))
        }
        SyncRequest::SyncOffgridUsb { target_path } => {
            let valid_targets = discover_usb_targets(home);
            let target = valid_targets.into_iter().find(|t| t.path == target_path)
                .ok_or_else(|| "Choose a detected USB drive or the local Off-Grid staging folder.".to_string())?;
            let stamp = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs();
            let dest_root = PathBuf::from(&target.path).join("DEV-MAN-OFF-GRID").join(format!("snapshot-{stamp}"));
            fs::create_dir_all(&dest_root).map_err(|_| "Could not create Off-Grid snapshot directory on target.".to_string())?;

            let mut to_copy: Vec<(PathBuf, PathBuf)> = Vec::new();
            let mut seen_rel = std::collections::HashSet::new();
            // 1. Exported Google Docs & build guides
            for gdocs in [home.join("Development Library/Google-Docs-Local"), home.join("DEV-NODE/Google-Docs-Local")] {
                if let Ok(entries) = fs::read_dir(&gdocs) {
                    for e in entries.flatten() {
                        let p = e.path();
                        if p.is_file() {
                            let rel = PathBuf::from("Manuals").join(e.file_name());
                            if seen_rel.insert(rel.clone()) {
                                to_copy.push((p, rel));
                            }
                        }
                    }
                }
            }
            let dev_lib = home.join("Development Library");
            if let Ok(entries) = fs::read_dir(&dev_lib) {
                for e in entries.flatten() {
                    let p = e.path();
                    if p.is_file() && p.extension().is_some_and(|x| x == "txt" || x == "md") {
                        let rel = PathBuf::from("Guides").join(e.file_name());
                        if seen_rel.insert(rel.clone()) {
                            to_copy.push((p, rel));
                        }
                    }
                }
            }
            let pi_guide = home.join("OpenWRT-ON-Pi/Pi-5-X1001-build-guide.pdf");
            if pi_guide.is_file() {
                let rel = PathBuf::from("Manuals/Pi-5-X1001-build-guide.pdf");
                if seen_rel.insert(rel.clone()) {
                    to_copy.push((pi_guide, rel));
                }
            }
            // 2. Clean documentation from each local project
            for proj in discover_projects(home) {
                let pf = PathBuf::from(&proj.folder);
                let slug = slugify(&proj.name);
                for doc in ["README.md", "PROJECT-STATE.md", "HANDOFF.md", "AGENTS.md", "Project handoff.md", "README-3-CLICKS.txt"] {
                    let cand = pf.join(doc);
                    if cand.is_file() {
                        let rel = PathBuf::from("Projects").join(&slug).join(doc);
                        if seen_rel.insert(rel.clone()) {
                            to_copy.push((cand, rel));
                        }
                    }
                }
            }

            let mut sums = String::new();
            let mut total_bytes = 0u64;
            let mut copied_count = 0usize;
            for (src, rel) in to_copy {
                let dst = dest_root.join(&rel);
                let (src_sha, dst_sha, sz) = copy_dual_sha256(&src, &dst)?;
                if src_sha != dst_sha {
                    return Err("Off-Grid USB dual SHA-256 verification failed.".into());
                }
                sums.push_str(&format!("{dst_sha}  {}\n", rel.display()));
                total_bytes += sz;
                copied_count += 1;
            }
            let sums_path = dest_root.join("SHA256SUMS");
            fs::write(&sums_path, sums.as_bytes()).map_err(|_| "Could not write SHA256SUMS on target.".to_string())?;
            let manifest_sha256 = sha256_bytes(sums.as_bytes());
            let receipt = OffgridReceipt {
                destination: dest_root.display().to_string(),
                completed_at: utc_iso_offset(0),
                files: copied_count,
                bytes: total_bytes,
                manifest_sha256,
                verified: true,
            };
            let _ = write_private_json(&dest_root.join("OFFGRID-RECEIPT.json"), &receipt);
            write_private_json(&state_dir.join("offgrid-receipt.json"), &receipt)?;
            Ok(build_sync_state(
                home,
                state_dir,
                format!("Synced and dual-SHA-256 verified {copied_count} manuals & project docs to {}", dest_root.display()),
            ))
        }
    }
}

#[tauri::command]
pub async fn sync_hub(webview: tauri::Webview, request: SyncRequest) -> Result<SyncState, String> {
    let url = webview.url().map_err(|_| "Could not verify the DEV-MAN window.")?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err("Open DEV-MAN SYNC from the main DEV-MAN window.".into());
    }
    tauri::async_runtime::spawn_blocking(move || execute_sync_hub(request))
        .await
        .map_err(|_| "The DEV-MAN SYNC action stopped unexpectedly.".to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    fn loaded(active: &str) -> Unit { Unit { load: "loaded".into(), active: active.into(), enabled: "enabled".into() } }
    fn ready() -> Option<Readiness> { Some(Readiness { version: 1, configured: true }) }
    fn success() -> Success { Success { version: 1, completed_at: "2026-12-09T12:10:43.134+00:00".into(), files: 27, bytes: 65536, verification: "one-way checksum".into() } }

    #[test]
    fn pending_and_completed_require_separate_evidence() {
        let missing = summarize(Unit { load: "not-found".into(), ..Default::default() }, Unit::default(), ready(), None, None).unwrap();
        assert_eq!(missing.service, "missing");
        assert!(!missing.configured);
        let started = summarize(loaded("activating"), loaded("active"), ready(), Some(Attempt { version: 1, state: "verified".into() }), None).unwrap();
        assert!(started.configured && started.last_verified.is_none());
        assert_eq!(started.phase, "running");
        assert_eq!(started.schedule, "scheduled");
        let failed = summarize(loaded("failed"), Unit::default(), ready(), None, Some(success())).unwrap();
        assert_eq!(failed.phase, "failed");
        assert_eq!(failed.last_verified.unwrap().files, 27);
    }

    #[test]
    fn malformed_verification_cannot_be_reported() {
        let mut bad = success(); bad.verification = "queued".into();
        assert!(summarize(loaded("inactive"), Unit::default(), ready(), None, Some(bad)).is_err());
        assert!(!valid_utc("2025-02-29T11:00:00Z"));
        assert!(valid_utc("2024-02-29T11:00:00Z"));
    }

    #[test]
    fn sha256_matches_nist_vectors_and_filters_secrets() {
        assert_eq!(sha256_bytes(b""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
        assert_eq!(sha256_bytes(b"abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
        assert!(is_excluded_secret_or_build("rclone.conf"));
        assert!(is_excluded_secret_or_build("client_secret_123.json"));
        assert!(is_excluded_secret_or_build("builder.sqlite3"));
        assert!(is_excluded_secret_or_build(".git"));
        assert!(!is_excluded_secret_or_build("README.md"));
        assert_eq!(parse_rclone_gdrive_mode("[gdrive]\ntype = drive\nscope = drive.readonly\n"), (true, true));
        assert_eq!(parse_rclone_gdrive_mode("[gdrive]\ntype = drive\nscope = drive\n"), (true, false));
        assert_eq!(parse_rclone_gdrive_mode("[other]\nscope = drive.readonly\n"), (false, false));
    }

    fn temp_home(tag: &str) -> PathBuf {
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_nanos();
        let base = env::var_os("XDG_RUNTIME_DIR")
            .map(PathBuf::from)
            .filter(|p| p.is_absolute() && p.is_dir())
            .unwrap_or_else(|| PathBuf::from("/tmp"));
        let root = base.join(format!("devman-sync-smoke-{tag}-{}-{nanos}", std::process::id()));
        fs::DirBuilder::new().recursive(true).mode(0o700).create(&root).unwrap();
        root
    }

    #[test]
    fn inspect_nextcloud_discovers_url_dynamically_with_zero_hardcoded_host() {
        let home = temp_home("nc");
        let empty = inspect_nextcloud(&home);
        assert!(!empty.connected);
        assert!(empty.url.is_empty());
        assert!(empty.guest_admin_url.is_empty());

        let nc_dir = home.join("Nextcloud");
        fs::create_dir_all(&nc_dir).unwrap();
        fs::write(nc_dir.join("README.txt"), "hello").unwrap();
        let cfg = home.join(".config/Nextcloud/nextcloud.cfg");
        fs::create_dir_all(cfg.parent().unwrap()).unwrap();
        fs::write(
            &cfg,
            format!("[Accounts]\n0\\url=https://cloud.example.invalid/\n0\\Folders\\1\\localPath={}\n", nc_dir.display()),
        )
        .unwrap();

        let live = inspect_nextcloud(&home);
        assert!(live.connected);
        assert_eq!(live.url, "https://cloud.example.invalid");
        assert_eq!(live.guest_admin_url, "https://cloud.example.invalid/index.php/apps/devcloud_archive/guest-admin");
        assert_eq!(live.synced_items, 1);
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn qr_share_and_offgrid_usb_smoke_test_with_dual_sha256_and_revoke() {
        let home = temp_home("qrusb");
        let state_dir = home.join(".local/state/devman-sync");
        fs::DirBuilder::new().recursive(true).mode(0o700).create(&state_dir).unwrap();

        // Isolated project with clean files plus secret decoys that must never be bundled.
        let proj_dir = home.join("Projects/DemoProject");
        fs::create_dir_all(&proj_dir).unwrap();
        fs::write(proj_dir.join("README.md"), "# Demo Project\nClean engineering docs.\n").unwrap();
        fs::write(proj_dir.join("main.rs"), "fn main() {}\n").unwrap();
        fs::write(proj_dir.join(".env"), "API_TOKEN=never_leak\n").unwrap();
        fs::write(proj_dir.join("rclone.conf"), "token = never_leak\n").unwrap();

        // Isolated Nextcloud config + Development Library catalog + Google-Docs-Local.
        let nc_dir = home.join("Nextcloud");
        fs::create_dir_all(&nc_dir).unwrap();
        let nc_cfg = home.join(".config/Nextcloud/nextcloud.cfg");
        fs::create_dir_all(nc_cfg.parent().unwrap()).unwrap();
        fs::write(
            &nc_cfg,
            format!("[Accounts]\n0\\url=https://cloud.example.invalid/\n0\\Folders\\1\\localPath={}\n", nc_dir.display()),
        )
        .unwrap();

        let gdocs = home.join("Development Library/Google-Docs-Local");
        fs::create_dir_all(&gdocs).unwrap();
        fs::write(gdocs.join("DEV-MAN-OFF-GRID-and-SYNC-Roadmap.md"), "# Roadmap\n").unwrap();
        fs::write(home.join("Development Library/Lumo Code Guide.md"), "# Lumo Guide\n").unwrap();
        fs::write(
            home.join("Development Library/projects.json"),
            serde_json::json!({
                "projects": [{
                    "id": "demo-project",
                    "name": "Demo Project",
                    "folder": proj_dir.display().to_string(),
                }]
            })
            .to_string(),
        )
        .unwrap();

        // 1. Revocable #secret QR Project Share with dual-SHA-256 verification.
        let created = execute_sync_hub_in(
            SyncRequest::CreateQrShare { project_id: "demo-project".into() },
            &home,
            &state_dir,
        )
        .unwrap();
        let grant = created.shares.first().expect("share grant created");
        assert!(grant.verified);
        assert!(!grant.revoked);
        assert!(grant.nextcloud_synced);
        assert_eq!(grant.files_count, 2);
        assert_eq!(grant.source_sha256.len(), 64);
        assert_eq!(grant.source_sha256, grant.archive_sha256);
        let (base_url, secret_frag) = grant.share_url.split_once('#').expect("#secret fragment present");
        assert!(base_url.starts_with("https://cloud.example.invalid/index.php/apps/devcloud_archive/visit?share="));
        assert_eq!(secret_frag.len(), 48);
        assert!(Path::new(&grant.bundle_path).is_file());

        // Confirm tar archive contains only clean files + SHARE-MANIFEST.json, never .env or rclone.conf.
        let tar_list = Command::new("/usr/bin/tar").args(["-tzf", &grant.bundle_path]).output().unwrap();
        assert!(tar_list.status.success());
        let listed = String::from_utf8_lossy(&tar_list.stdout);
        assert!(listed.contains("README.md"));
        assert!(listed.contains("SHARE-MANIFEST.json"));
        assert!(!listed.contains(".env"));
        assert!(!listed.contains("rclone.conf"));

        // Revoke QR share and verify fragment cleared + bundle deleted.
        let revoked = execute_sync_hub_in(
            SyncRequest::RevokeQrShare { share_id: grant.id.clone() },
            &home,
            &state_dir,
        )
        .unwrap();
        let revoked_grant = revoked.shares.first().expect("revoked grant retained");
        assert!(revoked_grant.revoked);
        assert!(revoked_grant.share_url.ends_with("#revoked"));
        assert!(!Path::new(&grant.bundle_path).is_file());

        // 2. Off-Grid USB bundle staging with dual-SHA-256 receipt.
        let stage_target = created
            .usb_targets
            .iter()
            .find(|t| t.id == "local-usb-stage")
            .expect("local-usb-stage discovered")
            .path
            .clone();
        let offgrid = execute_sync_hub_in(
            SyncRequest::SyncOffgridUsb { target_path: stage_target },
            &home,
            &state_dir,
        )
        .unwrap();
        let receipt = offgrid.last_offgrid.expect("offgrid receipt recorded");
        assert!(receipt.verified);
        assert!(receipt.files >= 3);
        let dest = Path::new(&receipt.destination);
        let sums_bytes = fs::read(dest.join("SHA256SUMS")).unwrap();
        assert_eq!(sha256_bytes(&sums_bytes), receipt.manifest_sha256);
        assert!(dest.join("OFFGRID-RECEIPT.json").is_file());
        eprintln!(
            "SMOKE_RECEIPT qr_sha256={} usb_files={} usb_manifest_sha256={}",
            grant.archive_sha256, receipt.files, receipt.manifest_sha256
        );

        let _ = fs::remove_dir_all(&home);
    }
}
