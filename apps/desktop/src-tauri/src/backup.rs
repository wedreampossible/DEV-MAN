//! The desktop can inspect three bounded status records and start one user service.
//! Cloud credentials and destination selection belong to the separate backup agent.
use crate::projects::caller_allowed;
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use std::{
    env,
    fs::{self, File},
    io::{ErrorKind, Read},
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
    process::{Command, Stdio},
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
}
