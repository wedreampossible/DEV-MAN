//! Read-only access to the latest private NPU intent profile produced by the local experiment.
//! No Python execution, model inference, arbitrary paths, persistence or network calls.
use serde::Serialize;
use std::{
    env,
    fs::{self, File},
    io::Read,
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
};

const MAX_BYTES: u64 = 32 * 1024;
const MAX_DIRECTORY_ITEMS: usize = 2048;
const PREFIX: &str = "project-profile-";
const SUFFIX: &str = ".json";

unsafe extern "C" {
    safe fn geteuid() -> u32;
}

#[derive(Debug, Serialize)]
pub struct NpuProfileError {
    code: &'static str,
    message: &'static str,
}
impl NpuProfileError {
    fn new(code: &'static str, message: &'static str) -> Self { Self { code, message } }
}

type Result<T> = std::result::Result<T, NpuProfileError>;

#[derive(Serialize)]
pub struct NpuProfileFile {
    filename: String,
    content: String,
}

fn safe_dir(path: &Path, me: u32) -> Result<bool> {
    let meta = match fs::symlink_metadata(path) {
        Ok(meta) => meta,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(false),
        Err(_) => return Err(NpuProfileError::new("NPU_DIRECTORY", "Could not inspect NPU workspace.")),
    };
    if !meta.file_type().is_dir() || meta.uid() != me || (meta.mode() & 0o022) != 0 {
        return Err(NpuProfileError::new("NPU_DIRECTORY", "NPU workspace directory permissions are unsafe."));
    }
    Ok(true)
}

fn filename_is_profile(name: &str) -> bool {
    let Some(stem) = name.strip_prefix(PREFIX).and_then(|s| s.strip_suffix(SUFFIX)) else { return false; };
    let b = stem.as_bytes();
    b.len() == 15 && b[..8].iter().all(u8::is_ascii_digit) && b[8] == b'-'
        && b[9..].iter().all(u8::is_ascii_digit)
}

fn latest_profile() -> Result<Option<NpuProfileFile>> {
    let me = geteuid();
    let home = PathBuf::from(env::var_os("HOME").ok_or_else(||
        NpuProfileError::new("NPU_HOME", "Cannot locate the owner home directory."))?);
    if !home.is_absolute() { return Err(NpuProfileError::new("NPU_HOME", "Owner home directory is invalid.")); }
    let mut dir = home;
    for part in [".local", "share", "devman-npu"] {
        if !safe_dir(&dir, me)? { return Ok(None); }
        dir = dir.join(part);
    }
    if !safe_dir(&dir, me)? { return Ok(None); }

    let mut best: Option<String> = None;
    let entries = fs::read_dir(&dir).map_err(|_| NpuProfileError::new("NPU_READ", "Cannot list NPU profiles."))?;
    for (index, entry) in entries.enumerate() {
        if index >= MAX_DIRECTORY_ITEMS {
            return Err(NpuProfileError::new("NPU_READ", "Too many files in the NPU workspace."));
        }
        let entry = entry.map_err(|_| NpuProfileError::new("NPU_READ", "Cannot list NPU profiles."))?;
        let file_name = entry.file_name();
        let Some(name) = file_name.to_str() else { continue; };
        if filename_is_profile(name) && best.as_deref().is_none_or(|prev| name > prev) {
            best = Some(name.to_owned());
        }
    }
    let Some(name) = best else { return Ok(None); };
    let path = dir.join(&name);
    let before = fs::symlink_metadata(&path)
        .map_err(|_| NpuProfileError::new("NPU_PROFILE", "Cannot inspect latest NPU profile."))?;
    if !before.file_type().is_file() || before.uid() != me || (before.mode() & 0o077) != 0
        || before.len() > MAX_BYTES {
        return Err(NpuProfileError::new("NPU_PROFILE", "Latest NPU profile is not a private regular file under 32 KiB."));
    }
    let file = File::open(&path)
        .map_err(|_| NpuProfileError::new("NPU_PROFILE", "Cannot open latest NPU profile."))?;
    let opened = file.metadata()
        .map_err(|_| NpuProfileError::new("NPU_PROFILE", "Cannot inspect opened NPU profile."))?;
    if opened.dev() != before.dev() || opened.ino() != before.ino()
        || opened.uid() != me || !opened.file_type().is_file() || (opened.mode() & 0o077) != 0 {
        return Err(NpuProfileError::new("NPU_PROFILE", "NPU profile changed during inspection."));
    }
    let mut bytes = Vec::new();
    file.take(MAX_BYTES + 1).read_to_end(&mut bytes)
        .map_err(|_| NpuProfileError::new("NPU_PROFILE", "Cannot read latest NPU profile."))?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err(NpuProfileError::new("NPU_PROFILE", "NPU profile exceeds the 32 KiB limit."));
    }
    let content = String::from_utf8(bytes)
        .map_err(|_| NpuProfileError::new("NPU_PROFILE", "NPU profile is not UTF-8 JSON."))?;
    Ok(Some(NpuProfileFile { filename: name, content }))
}

#[tauri::command]
pub fn npu_latest_profile(window: tauri::WebviewWindow) -> Result<Option<NpuProfileFile>> {
    if window.label() != "main" {
        return Err(NpuProfileError::new("NPU_PERMISSION", "Only the DEV-MAN main window may read NPU profiles."));
    }
    latest_profile()
}

#[cfg(test)]
mod tests {
    use super::filename_is_profile;
    #[test]
    fn profile_names_are_fixed_and_non_traversable() {
        assert!(filename_is_profile("project-profile-20261127-051205.json"));
        for bad in ["../project-profile-20261127-051205.json", "project-profile-today.json",
                    "project-profile-20261127-051205.json.bak", "project-profile-20261127-051205.JSON",
                    "project-profile-20261127-051205.json/../../etc/passwd"] {
            assert!(!filename_is_profile(bad));
        }
    }
}
