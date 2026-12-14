//! Read-only development-tool inventory and install-plan preview.
//!
//! The IPC surface is three fixed commands. Nothing here installs, downloads, or runs
//! anything except a fixed, read-only version query on a validated executable.
use devman_core::devtools::{
    build_plan, matches_pin, version_from_output, ComponentId, InstallSource, ItemState, OsInfo, Plan, Profile,
    ToolStatus, COMPONENTS, PROFILES,
};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    ffi::{OsStr, OsString},
    io::{ErrorKind, Read},
    os::unix::{
        ffi::OsStrExt,
        fs::{DirBuilderExt, MetadataExt, PermissionsExt},
        process::CommandExt,
    },
    path::{Component, Path, PathBuf},
    process::{Command, Stdio},
    sync::{mpsc, Mutex},
    time::{Duration, Instant},
};

const PROBE_TIMEOUT: Duration = Duration::from_secs(5);
const MAX_PROBE_OUTPUT: usize = 8192;
const MAX_OS_RELEASE: u64 = 16 * 1024;
const MAX_REQUEST_ITEMS: usize = 32;
const MAX_KEY_BYTES: usize = 32;
const STANDARD_DIRS: [&str; 6] = ["/usr/local/sbin", "/usr/local/bin", "/usr/sbin", "/usr/bin", "/sbin", "/bin"];

#[derive(Debug, Serialize)]
pub struct DevToolsError {
    code: &'static str,
    message: String,
}
impl DevToolsError {
    fn new(code: &'static str, message: impl Into<String>) -> Self {
        Self { code, message: message.into() }
    }
}
type Result<T> = std::result::Result<T, DevToolsError>;

// ---- Detection ---------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ToolReport {
    pub installed: bool,
    pub path: Option<String>,
    pub version: Option<String>,
    pub note: Option<&'static str>,
}
impl ToolReport {
    fn status(&self) -> ToolStatus {
        ToolStatus { installed: self.installed, version: self.version.clone() }
    }
}

enum Lookup {
    Found(PathBuf),
    Missing,
    Rejected,
}

unsafe extern "C" {
    safe fn geteuid() -> u32;
}

/// Ownership and mode rule shared by every trust decision: owned by root or the current
/// effective user, and writable by neither the group nor others (no sticky exemption).
fn owner_mode_trusted(owner: u32, mode: u32, self_uid: u32) -> bool {
    (owner == 0 || owner == self_uid) && mode & 0o022 == 0
}

fn is_trusted_object(meta: &std::fs::Metadata, self_uid: u32) -> bool {
    owner_mode_trusted(meta.uid(), meta.mode(), self_uid)
}

/// Walk a directory chain from `start` upward, applying `check` to every directory.
/// Symlinked components are followed, so their targets are checked too.
fn ancestry_all(start: &Path, self_uid: u32, check: impl Fn(&std::fs::Metadata, u32) -> bool) -> bool {
    let mut curr = start;
    loop {
        match curr.metadata() {
            Ok(meta) if meta.is_dir() && check(&meta, self_uid) => {}
            _ => return false,
        }
        match curr.parent() {
            Some(parent) => curr = parent,
            None => return true,
        }
    }
}

/// Validate one PATH directory and return its canonical form. The directory and every
/// ancestor must pass the trust rule both along the literal path (before symlinks are
/// resolved) and along the resolved path. Anything unverifiable is excluded.
fn trusted_dir(dir: &Path, me: u32) -> Option<PathBuf> {
    if !dir.is_absolute() || dir.components().any(|c| matches!(c, Component::ParentDir)) {
        return None;
    }
    if !ancestry_all(dir, me, is_trusted_object) {
        return None;
    }
    let real = dir.canonicalize().ok()?;
    // PATH cannot represent a directory whose name contains the separator.
    if real.as_os_str().as_bytes().contains(&b':') || !ancestry_all(&real, me, is_trusted_object) {
        return None;
    }
    Some(real)
}

/// Build the only PATH ever handed to a probe: every candidate (inherited, standard and
/// per-user alike) must pass `trusted_dir`; the result is canonical, ordered (inherited
/// first, then standard, then per-user) and deduplicated. There is deliberately no
/// unvalidated fallback: if nothing qualifies the PATH is empty.
fn sanitize_search_path(inherited: Option<&OsStr>, standard: &[PathBuf], home: Option<&Path>, me: u32) -> OsString {
    let mut candidates: Vec<PathBuf> = inherited.map(|p| std::env::split_paths(p).collect()).unwrap_or_default();
    candidates.extend(standard.iter().cloned());
    if let Some(home) = home.filter(|h| h.is_absolute()) {
        candidates.push(home.join(".local/bin"));
        candidates.push(home.join(".cargo/bin"));
    }
    let mut seen = BTreeSet::new();
    let dirs: Vec<PathBuf> =
        candidates.iter().filter_map(|dir| trusted_dir(dir, me)).filter(|real| seen.insert(real.clone())).collect();
    std::env::join_paths(dirs).unwrap_or_default()
}

/// Search path for probing: the process `PATH` plus standard and per-user tool directories,
/// all validated by `sanitize_search_path`.
fn default_search_path(inherited: Option<&OsStr>) -> OsString {
    let standard: Vec<PathBuf> = STANDARD_DIRS.iter().map(PathBuf::from).collect();
    let home = std::env::var_os("HOME").map(PathBuf::from);
    sanitize_search_path(inherited, &standard, home.as_deref(), geteuid())
}

enum TrustStatus {
    Trusted(PathBuf),
    Rejected,
    NotFound,
}

fn is_missing(error: &std::io::Error) -> bool {
    matches!(error.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory)
}

/// Accept only a regular, executable file owned by root or the current user that
/// neither it nor any of its ancestor directories lets anyone but root or the current
/// user replace. Symlink candidates are checked in their literal location first, then
/// resolved and re-checked, so neither the link location nor the destination is trusted
/// unless both pass. Only a genuinely absent path is `NotFound`; an object that exists
/// but is untrusted, or cannot be verified (I/O or permission errors), is `Rejected`.
/// Note that path-based execution retains a residual TOCTOU window between check and execve.
fn check_trust(candidate: &Path) -> TrustStatus {
    let me = geteuid();
    if !candidate.is_absolute() {
        return TrustStatus::NotFound;
    }

    // Validate the literal candidate location before resolving symlinks.
    let literal_parent = candidate.parent().unwrap_or(Path::new("/"));
    if !ancestry_all(literal_parent, me, is_trusted_object) {
        return match candidate.symlink_metadata() {
            Err(e) if is_missing(&e) => TrustStatus::NotFound,
            _ => TrustStatus::Rejected,
        };
    }

    let real = match candidate.canonicalize() {
        Ok(real) => real,
        Err(e) if is_missing(&e) => return TrustStatus::NotFound,
        Err(_) => return TrustStatus::Rejected,
    };
    let Ok(meta) = real.metadata() else {
        return TrustStatus::Rejected;
    };
    if !meta.is_file() || meta.permissions().mode() & 0o111 == 0 {
        return TrustStatus::NotFound;
    }
    if !is_trusted_object(&meta, me) {
        return TrustStatus::Rejected;
    }
    if !ancestry_all(real.parent().unwrap_or(Path::new("/")), me, is_trusted_object) {
        return TrustStatus::Rejected;
    }

    TrustStatus::Trusted(real)
}

fn lookup(names: &[&str], search_path: &OsStr) -> Lookup {
    let mut rejected = false;
    for name in names {
        for dir in std::env::split_paths(search_path).filter(|dir| dir.is_absolute()) {
            let candidate = dir.join(name);
            match check_trust(&candidate) {
                TrustStatus::Trusted(real) => return Lookup::Found(real),
                TrustStatus::Rejected => rejected = true,
                TrustStatus::NotFound => {}
            }
        }
    }
    if rejected { Lookup::Rejected } else { Lookup::Missing }
}

fn read_bounded<R: Read>(mut reader: R) -> Vec<u8> {
    let (mut kept, mut buffer) = (Vec::new(), [0u8; 4096]);
    // Keep draining past the cap so a chatty tool never blocks on a full pipe.
    while let Ok(n) = reader.read(&mut buffer) {
        if n == 0 {
            break;
        }
        let room = MAX_PROBE_OUTPUT.saturating_sub(kept.len());
        kept.extend_from_slice(&buffer[..n.min(room)]);
    }
    kept
}

fn spawn_reader<R: Read + Send + 'static>(reader: R) -> mpsc::Receiver<Vec<u8>> {
    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || {
        let _ = tx.send(read_bounded(reader));
    });
    rx
}

/// Accept a directory as the parent for a probe HOME only if it is a real directory whose
/// whole ancestry (resolved) is trusted and which is either a private directory owned by the
/// current user (no group/other access) or a root-owned sticky directory such as `/tmp`.
/// Anything unverifiable is rejected; nothing is ever chmod'ed.
fn safe_probe_parent(candidate: &Path, me: u32) -> Option<PathBuf> {
    if !candidate.is_absolute() {
        return None;
    }
    let real = candidate.canonicalize().ok()?;
    let meta = real.metadata().ok()?;
    if !meta.is_dir() {
        return None;
    }
    let private = meta.uid() == me && meta.mode() & 0o077 == 0;
    let sticky_root = meta.uid() == 0 && meta.mode() & 0o1000 != 0;
    if !(private || sticky_root) {
        return None;
    }
    let grandparent_ok = real.parent().is_none_or(|p| ancestry_all(p, me, is_trusted_object));
    grandparent_ok.then_some(real)
}

/// Candidate parents in preference order. The inherited `TMPDIR` is deliberately ignored.
fn probe_parent_candidates(runtime_dir: Option<&OsStr>) -> Vec<PathBuf> {
    runtime_dir.map(PathBuf::from).into_iter().chain([PathBuf::from("/tmp")]).collect()
}

/// Private, empty, per-probe directory used as HOME/TMPDIR so tools never see the real home
/// directory; the only writes a probe can make by default land here and are removed on drop.
struct ProbeHome(PathBuf);

impl ProbeHome {
    fn create() -> Option<Self> {
        let candidates = probe_parent_candidates(std::env::var_os("XDG_RUNTIME_DIR").as_deref());
        Self::create_in(&candidates, geteuid())
    }

    fn create_in(candidates: &[PathBuf], me: u32) -> Option<Self> {
        static COUNTER: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let parent = candidates.iter().find_map(|c| safe_probe_parent(c, me))?;
        let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).ok()?.as_nanos();
        let n = COUNTER.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let dir = parent.join(format!("devman-probe-{}-{nanos}-{n}", std::process::id()));
        // Non-recursive create fails if the name exists, so we never adopt another's directory.
        std::fs::DirBuilder::new().mode(0o700).create(&dir).ok()?;
        let home = Self(dir);
        let meta = std::fs::symlink_metadata(&home.0).ok()?;
        // On any mismatch `home` is dropped, removing only the directory we just created.
        (meta.is_dir() && meta.uid() == me && meta.mode() & 0o077 == 0).then_some(home)
    }
}

impl Drop for ProbeHome {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

/// Build the probe command: cleared environment, a validated PATH, a private HOME, and
/// variables that stop common tools reading user/system configuration or touching the network.
/// This is environment hygiene, not a sandbox: a trusted executable can still run arbitrary code.
fn probe_command(executable: &Path, args: &[&str], path: &OsStr, home: &Path) -> Command {
    let mut command = Command::new(executable);
    command
        .args(args)
        .process_group(0)
        .env_clear()
        .env("PATH", path)
        .env("HOME", home)
        .env("TMPDIR", home)
        .env("LANG", "C")
        .env("NO_COLOR", "1")
        .env("COREPACK_ENABLE_NETWORK", "0")
        .env("COREPACK_ENABLE_DOWNLOAD_PROMPT", "0")
        .env("RUSTUP_AUTO_INSTALL", "0")
        // Git: ignore global/system config and never prompt.
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_SYSTEM", "/dev/null")
        .env("GIT_CONFIG_NOSYSTEM", "1")
        .env("GIT_TERMINAL_PROMPT", "0")
        .env("GIT_OPTIONAL_LOCKS", "0")
        // Python: no user site (usercustomize), no implicit cwd/script-dir imports, no bytecode writes.
        .env("PYTHONNOUSERSITE", "1")
        .env("PYTHONSAFEPATH", "1")
        .env("PYTHONDONTWRITEBYTECODE", "1")
        // pip: no config files, no index access, no version-check network call, no prompts.
        .env("PIP_CONFIG_FILE", "/dev/null")
        .env("PIP_DISABLE_PIP_VERSION_CHECK", "1")
        .env("PIP_NO_INDEX", "1")
        .env("PIP_NO_INPUT", "1")
        // npm/pnpm: user/global .npmrc redirected to distinct (absent) files in the private home
        // (npm refuses one shared path such as /dev/null for both), offline, no update notifier.
        .env("NPM_CONFIG_USERCONFIG", home.join(".npmrc"))
        .env("NPM_CONFIG_GLOBALCONFIG", home.join("npmrc-global"))
        .env("NPM_CONFIG_OFFLINE", "true")
        .env("NPM_CONFIG_UPDATE_NOTIFIER", "false")
        .env("NPM_CONFIG_FUND", "false")
        .env("NPM_CONFIG_AUDIT", "false")
        // Gradle: private user home (no init scripts or caches from the real home), no daemon.
        .env("GRADLE_USER_HOME", home.join(".gradle"))
        .env("GRADLE_OPTS", "-Dorg.gradle.daemon=false")
        .current_dir("/")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    command
}

/// Run one fixed, read-only version query with a minimal environment and a deadline.
/// The PATH handed to the child is always re-validated here, so a raw or stale search path
/// can never reach a subprocess.
fn run_probe(executable: &Path, args: &[&str], search_path: &OsStr, timeout: Duration) -> Option<String> {
    let path = sanitize_search_path(Some(search_path), &[], None, geteuid());
    let home = ProbeHome::create()?;
    let mut command = probe_command(executable, args, &path, &home.0);
    let mut child = None;
    for _ in 0..3 {
        match command.spawn() {
            Ok(spawned) => {
                child = Some(spawned);
                break;
            }
            // A just-written executable can be briefly busy while another thread forks.
            Err(e) if e.kind() == ErrorKind::ExecutableFileBusy => std::thread::sleep(Duration::from_millis(25)),
            Err(_) => return None,
        }
    }
    let mut child = child?;
    let stdout = spawn_reader(child.stdout.take()?);
    let stderr = spawn_reader(child.stderr.take()?);
    let deadline = Instant::now() + timeout;
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status,
            Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(10)),
            _ => {
                let pid = child.id() as i32;
                if pid > 1 {
                    unsafe {
                        unsafe extern "C" {
                            fn kill(pid: i32, sig: i32) -> i32;
                        }
                        kill(-pid, 9);
                    }
                }
                let _ = child.wait();
                return None;
            }
        }
    };
    if !status.success() {
        return None;
    }
    // Some tools (for example Java) report versions on stderr; stdout is read first.
    let grace = Duration::from_millis(500);
    let mut output = String::new();
    for pipe in [stdout, stderr] {
        if let Ok(bytes) = pipe.recv_timeout(grace) {
            output.push_str(&String::from_utf8_lossy(&bytes));
            output.push('\n');
        }
    }
    Some(output)
}

pub fn scan(search_path: &OsStr, timeout: Duration) -> BTreeMap<ComponentId, ToolReport> {
    std::thread::scope(|scope| {
        let handles: Vec<_> = COMPONENTS
            .iter()
            .map(|spec| {
                let handle = scope.spawn(move || match lookup(spec.executables, search_path) {
                    Lookup::Missing => ToolReport { installed: false, path: None, version: None, note: None },
                    Lookup::Rejected => ToolReport {
                        installed: false,
                        path: None,
                        version: None,
                        note: Some("Found on PATH but rejected: not owned by you or root, or writable by other users or groups."),
                    },
                    Lookup::Found(path) => {
                        let version = run_probe(&path, spec.version_args, search_path, timeout)
                            .and_then(|output| version_from_output(&output));
                        let note = version.is_none().then_some("Installed, but its version could not be read.");
                        ToolReport { installed: true, path: Some(path.display().to_string()), version, note }
                    }
                });
                (spec.id, handle)
            })
            .collect();
        handles
            .into_iter()
            .map(|(id, handle)| {
                let report = handle.join().unwrap_or(ToolReport {
                    installed: false,
                    path: None,
                    version: None,
                    note: Some("Detection failed unexpectedly."),
                });
                (id, report)
            })
            .collect()
    })
}

pub fn system_info() -> OsInfo {
    let text = std::fs::File::open("/etc/os-release")
        .ok()
        .map(|file| {
            let mut text = String::new();
            let _ = file.take(MAX_OS_RELEASE).read_to_string(&mut text);
            text
        })
        .unwrap_or_default();
    OsInfo::from_os_release(&text, std::env::consts::ARCH)
}

// ---- IPC data ------------------------------------------------------------------------

#[derive(Debug, Serialize)]
pub struct SystemInfoDto {
    id: String,
    version_id: String,
    pretty_name: String,
    architecture: String,
    debian_family: bool,
    supported_target: bool,
}
impl From<&OsInfo> for SystemInfoDto {
    fn from(os: &OsInfo) -> Self {
        Self {
            id: os.id.clone(),
            version_id: os.version_id.clone(),
            pretty_name: os.pretty_name.clone(),
            architecture: os.architecture.clone(),
            debian_family: os.is_debian_family(),
            supported_target: os.is_supported_target(),
        }
    }
}

#[derive(Debug, Serialize)]
pub struct ToolDto {
    key: &'static str,
    name: &'static str,
    description: &'static str,
    installed: bool,
    version: Option<String>,
    path: Option<String>,
    note: Option<&'static str>,
    pinned_version: Option<&'static str>,
    matches_pin: Option<bool>,
    install_source: String,
    requires: Vec<&'static str>,
}

#[derive(Debug, Serialize)]
pub struct ProfileDto {
    key: &'static str,
    name: &'static str,
    description: &'static str,
    components: Vec<&'static str>,
    limitation: Option<&'static str>,
}

#[derive(Debug, Serialize)]
pub struct ScanDto {
    system: SystemInfoDto,
    tools: Vec<ToolDto>,
    profiles: Vec<ProfileDto>,
    execution_available: bool,
}

#[derive(Debug, Serialize)]
pub struct PlanItemDto {
    key: &'static str,
    name: &'static str,
    state: &'static str,
    reasons: Vec<String>,
    packages: Vec<&'static str>,
    install_method: &'static str,
    requires_admin: bool,
    requires_internet: bool,
    offline_availability: &'static str,
}

#[derive(Debug, Serialize)]
pub struct UnavailableDto {
    name: String,
    reason: String,
}

#[derive(Debug, Serialize)]
pub struct PlanDto {
    items: Vec<PlanItemDto>,
    unavailable: Vec<UnavailableDto>,
    notes: Vec<String>,
    requires_admin: bool,
    requires_internet: bool,
    execution_available: bool,
    execution_note: &'static str,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PlanRequest {
    components: Vec<String>,
    profiles: Vec<String>,
}

fn install_source(source: InstallSource) -> String {
    match source {
        InstallSource::Apt(packages) => format!("apt: {}", packages.join(", ")),
        InstallSource::NpmGlobal(package) => format!("npm (global): {package}"),
    }
}

fn scan_dto(os: &OsInfo, reports: &BTreeMap<ComponentId, ToolReport>) -> ScanDto {
    let tools = COMPONENTS
        .iter()
        .map(|spec| {
            let report = &reports[&spec.id];
            ToolDto {
                key: spec.key,
                name: spec.name,
                description: spec.description,
                installed: report.installed,
                version: report.version.clone(),
                path: report.path.clone(),
                note: report.note,
                pinned_version: spec.pinned_version,
                matches_pin: matches_pin(spec.id, &report.status()),
                install_source: install_source(spec.source),
                requires: spec.requires.iter().map(|id| id.spec().key).collect(),
            }
        })
        .collect();
    let profiles = PROFILES
        .iter()
        .map(|spec| ProfileDto {
            key: spec.key,
            name: spec.name,
            description: spec.description,
            components: spec.components.iter().map(|id| id.spec().key).collect(),
            limitation: spec.limitation,
        })
        .collect();
    ScanDto { system: os.into(), tools, profiles, execution_available: false }
}

fn parse_keys<T>(keys: &[String], what: &str, parse: fn(&str) -> Option<T>) -> Result<BTreeSet<T>>
where
    T: Ord,
{
    if keys.len() > MAX_REQUEST_ITEMS {
        return Err(DevToolsError::new("validation", format!("Too many {what} selected")));
    }
    keys.iter()
        .map(|key| {
            if key.len() > MAX_KEY_BYTES {
                return Err(DevToolsError::new("validation", format!("Unknown {what}")));
            }
            parse(key).ok_or_else(|| DevToolsError::new("validation", format!("Unknown {what}")))
        })
        .collect()
}

fn plan_dto(plan: Plan) -> PlanDto {
    let items = plan
        .items
        .into_iter()
        .map(|item| {
            let spec = item.id.spec();
            let candidate = item.state == ItemState::Candidate;
            PlanItemDto {
                key: spec.key,
                name: spec.name,
                state: if candidate { "candidate" } else { "already_installed" },
                reasons: item.reasons,
                packages: item.packages,
                install_method: if !candidate {
                    "none"
                } else if matches!(spec.source, InstallSource::Apt(_)) {
                    "apt"
                } else {
                    "npm"
                },
                requires_admin: item.requires_admin,
                requires_internet: item.requires_internet,
                offline_availability: if candidate { "not_verified" } else { "not_applicable" },
            }
        })
        .collect();
    PlanDto {
        items,
        unavailable: plan.unavailable.into_iter().map(|u| UnavailableDto { name: u.name, reason: u.reason }).collect(),
        notes: plan.notes,
        requires_admin: plan.requires_admin,
        requires_internet: plan.requires_internet,
        execution_available: plan.execution_available,
        execution_note: "Installation execution is unavailable. This is a read-only preview.",
    }
}

fn preview(request: PlanRequest, os: &OsInfo, reports: &BTreeMap<ComponentId, ToolReport>) -> Result<PlanDto> {
    let components = parse_keys(&request.components, "component", ComponentId::from_key)?;
    let profiles = parse_keys(&request.profiles, "profile", Profile::from_key)?;
    let status: BTreeMap<_, _> = reports.iter().map(|(id, report)| (*id, report.status())).collect();
    Ok(plan_dto(build_plan(os, &status, &components, &profiles)))
}

// ---- Commands ------------------------------------------------------------------------

/// Process-wide single-flight guard so repeated IPC requests cannot launch overlapping
/// scans. No cache: each admitted request performs a fresh scan.
static SCAN_GUARD: Mutex<()> = Mutex::new(());

fn with_scan_guard<T>(work: impl FnOnce() -> T) -> std::result::Result<T, DevToolsError> {
    run_single_flight(&SCAN_GUARD, work)
}

/// The mutex protects no data (`()`), so a panic in an earlier scan cannot leave corrupt state:
/// a poisoned lock is recovered rather than reported as a permanent "busy". Contention still
/// yields "busy". The guard is released on drop, including during unwinding.
fn run_single_flight<T>(lock: &Mutex<()>, work: impl FnOnce() -> T) -> std::result::Result<T, DevToolsError> {
    let _guard = match lock.try_lock() {
        Ok(guard) => guard,
        Err(std::sync::TryLockError::Poisoned(poisoned)) => poisoned.into_inner(),
        Err(std::sync::TryLockError::WouldBlock) => {
            return Err(DevToolsError::new("busy", "A scan is already running; try again in a moment"));
        }
    };
    Ok(work())
}

fn authorize(webview: &tauri::Webview) -> Result<()> {
    let url = webview.url().map_err(|_| DevToolsError::new("forbidden", "Cannot verify caller origin"))?;
    if !crate::projects::caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err(DevToolsError::new("forbidden", "Development-tool commands require the local main webview"));
    }
    Ok(())
}

async fn blocking<T: Send + 'static>(work: impl FnOnce() -> Result<T> + Send + 'static) -> Result<T> {
    tauri::async_runtime::spawn_blocking(work)
        .await
        .map_err(|_| DevToolsError::new("unavailable", "Detection task failed"))?
}

#[tauri::command]
pub async fn get_system_info(webview: tauri::Webview) -> Result<SystemInfoDto> {
    authorize(&webview)?;
    blocking(|| Ok((&system_info()).into())).await
}

#[tauri::command]
pub async fn scan_tools(webview: tauri::Webview) -> Result<ScanDto> {
    authorize(&webview)?;
    Ok(blocking(move || {
        with_scan_guard(|| scan_dto(&system_info(), &scan(&default_search_path(std::env::var_os("PATH").as_deref()), PROBE_TIMEOUT)))
    })
    .await?)
}

#[tauri::command]
pub async fn preview_install_plan(webview: tauri::Webview, request: PlanRequest) -> Result<PlanDto> {
    authorize(&webview)?;
    // Validate before any detection work; the plan always uses a fresh scan, never client data.
    parse_keys(&request.components, "component", ComponentId::from_key)?;
    parse_keys(&request.profiles, "profile", Profile::from_key)?;
    Ok(blocking(move || {
        with_scan_guard(|| preview(request, &system_info(), &scan(&default_search_path(std::env::var_os("PATH").as_deref()), PROBE_TIMEOUT)))
    })
    .await??)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Newly created private fixture directory, removed on drop. It lives under the user's
    /// private runtime directory (falling back to `target`), so its ancestors are never
    /// modified: only directories created here get mode 0700. If the ancestors are not
    /// trustworthy the strict checks reject the fixture and tests fail rather than relax.
    struct Fixture(PathBuf);
    impl std::ops::Deref for Fixture {
        type Target = PathBuf;
        fn deref(&self) -> &PathBuf {
            &self.0
        }
    }
    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn private_root(label: &str) -> Fixture {
        let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let parent = std::env::var_os("XDG_RUNTIME_DIR")
            .map(PathBuf::from)
            .filter(|p| p.is_absolute() && p.is_dir())
            .unwrap_or_else(|| Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../target"))
            .canonicalize()
            .unwrap();
        let root = parent.join("devman-devtools-tests").join(format!("{label}-{}-{nanos}", std::process::id()));
        std::fs::DirBuilder::new().recursive(true).mode(0o700).create(&root).unwrap();
        Fixture(root.canonicalize().unwrap())
    }

    fn dir(parent: &Path, name: &str, mode: u32) -> PathBuf {
        let path = parent.join(name);
        std::fs::DirBuilder::new().create(&path).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(mode)).unwrap();
        path
    }

    fn dirs_of(path: &OsStr) -> Vec<PathBuf> {
        std::env::split_paths(path).collect()
    }

    fn me() -> u32 {
        geteuid()
    }

    fn script(dir: &Path, name: &str, body: &str, mode: u32) {
        let path = dir.join(name);
        std::fs::write(&path, format!("#!/bin/sh\n{body}\n")).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(mode)).unwrap();
    }

    #[test]
    fn detection_reports_versions_and_handles_hostile_tools() {
        let root = private_root("scan");
        script(&root, "git", "echo 'git version 9.8.7'", 0o755);
        script(&root, "java", "echo 'openjdk version \"21.0.5\" 2024-10-15' >&2", 0o755);
        script(&root, "node", "echo v1.2.3", 0o777); // writable by everyone: rejected
        script(&root, "cmake", "echo 'cmake version 3.1.0'", 0o644); // not executable
        script(&root, "gradle", "while :; do :; done", 0o755); // never exits: exceeds the deadline
        script(&root, "ninja", "i=0; while [ $i -lt 4000 ]; do echo 'noise noise noise noise'; i=$((i+1)); done; echo 1.11.1", 0o755); // output far over the cap
        script(&root, "cargo", "echo 'no version here'; exit 0", 0o755);
        script(&root, "rustc", "echo 'rustc 1.93.1'; exit 3", 0o755); // failing probe is not trusted
        std::os::unix::fs::symlink(root.join("git"), root.join("pip3")).unwrap();
        let search = std::env::join_paths([Path::new("relative/dir"), root.as_path()]).unwrap();

        let started = Instant::now();
        let reports = scan(&search, Duration::from_millis(1500));
        assert!(started.elapsed() < Duration::from_secs(10), "probes must be bounded");

        let git = &reports[&ComponentId::Git];
        assert!(git.installed && git.version.as_deref() == Some("9.8.7"));
        assert_eq!(git.path.as_deref(), root.join("git").to_str());
        assert_eq!(reports[&ComponentId::Java].version.as_deref(), Some("21.0.5"));
        assert_eq!(reports[&ComponentId::Pip].version.as_deref(), Some("9.8.7"));

        let node = &reports[&ComponentId::NodeJs];
        assert!(!node.installed && node.note.unwrap().contains("rejected"));
        assert!(!reports[&ComponentId::Cmake].installed);
        for id in [ComponentId::Gradle, ComponentId::Ninja, ComponentId::Cargo, ComponentId::Rust] {
            let report = &reports[&id];
            assert!(report.installed && report.version.is_none(), "{id:?} {report:?}");
            assert!(report.note.is_some());
        }
        assert!(!reports[&ComponentId::Gxx].installed && reports[&ComponentId::Gxx].note.is_none());
        assert_eq!(reports.len(), COMPONENTS.len());
    }

    #[test]
    fn probes_run_with_a_minimal_private_environment() {
        let root = private_root("env");
        let real_home = std::env::var("HOME").expect("test precondition: caller has HOME");
        // Prints a version only if the environment is exactly the fixed allowlist, HOME is a
        // private empty directory (not the caller's), and cwd is "/".
        let allowed = "PATH|HOME|TMPDIR|LANG|NO_COLOR|COREPACK_ENABLE_NETWORK|COREPACK_ENABLE_DOWNLOAD_PROMPT|RUSTUP_AUTO_INSTALL|GIT_CONFIG_GLOBAL|GIT_CONFIG_SYSTEM|GIT_CONFIG_NOSYSTEM|GIT_TERMINAL_PROMPT|GIT_OPTIONAL_LOCKS|PYTHONNOUSERSITE|PYTHONSAFEPATH|PYTHONDONTWRITEBYTECODE|PIP_CONFIG_FILE|PIP_DISABLE_PIP_VERSION_CHECK|PIP_NO_INDEX|PIP_NO_INPUT|NPM_CONFIG_USERCONFIG|NPM_CONFIG_GLOBALCONFIG|NPM_CONFIG_OFFLINE|NPM_CONFIG_UPDATE_NOTIFIER|NPM_CONFIG_FUND|NPM_CONFIG_AUDIT|GRADLE_USER_HOME|GRADLE_OPTS|PWD|OLDPWD|SHLVL|_";
        script(
            &root,
            "git",
            &format!(
                "[ -z \"$(env | grep -v -E '^({allowed})=')\" ] && [ \"$PWD\" = / ] && [ \"$HOME\" != '{real_home}' ] && [ -d \"$HOME\" ] && [ -z \"$(ls -A \"$HOME\")\" ] && [ \"$TMPDIR\" = \"$HOME\" ] && echo 'git version 9.9.9'"
            ),
            0o755,
        );
        let reports = scan(root.as_os_str(), Duration::from_secs(5));
        assert_eq!(reports[&ComponentId::Git].version.as_deref(), Some("9.9.9"), "{:?}", reports[&ComponentId::Git]);
    }

    #[test]
    fn probe_home_is_private_unique_and_removed() {
        let a = ProbeHome::create().unwrap();
        let b = ProbeHome::create().unwrap();
        assert_ne!(a.0, b.0);
        let meta = std::fs::metadata(&a.0).unwrap();
        assert!(meta.is_dir() && meta.mode() & 0o777 == 0o700 && meta.uid() == me());
        let path = a.0.clone();
        drop(a);
        assert!(!path.exists(), "probe home removed after use");
    }

    #[test]
    fn probe_command_applies_tool_configuration_isolation() {
        let home = Path::new("/private/profile");
        let command = probe_command(Path::new("/usr/bin/true"), &["--version"], OsStr::new("/usr/bin"), home);
        let envs: BTreeMap<String, String> = command
            .get_envs()
            .map(|(k, v)| (k.to_string_lossy().into_owned(), v.unwrap().to_string_lossy().into_owned()))
            .collect();
        let get = |k: &str| envs.get(k).map(String::as_str);
        // The caller's real HOME never reaches the child.
        assert_eq!(get("HOME"), Some("/private/profile"));
        assert_ne!(get("HOME").map(OsString::from), std::env::var_os("HOME"));
        for (k, v) in [
            ("PYTHONNOUSERSITE", "1"),
            ("PYTHONSAFEPATH", "1"),
            ("PIP_CONFIG_FILE", "/dev/null"),
            ("PIP_DISABLE_PIP_VERSION_CHECK", "1"),
            ("PIP_NO_INDEX", "1"),
            ("NPM_CONFIG_USERCONFIG", "/private/profile/.npmrc"),
            ("NPM_CONFIG_GLOBALCONFIG", "/private/profile/npmrc-global"),
            ("NPM_CONFIG_OFFLINE", "true"),
            ("GIT_CONFIG_GLOBAL", "/dev/null"),
            ("GIT_CONFIG_SYSTEM", "/dev/null"),
            ("GIT_CONFIG_NOSYSTEM", "1"),
            ("GIT_TERMINAL_PROMPT", "0"),
            ("GRADLE_USER_HOME", "/private/profile/.gradle"),
            ("COREPACK_ENABLE_NETWORK", "0"),
            ("RUSTUP_AUTO_INSTALL", "0"),
        ] {
            assert_eq!(get(k), Some(v), "{k}");
        }
        // Only the fixed allowlist is ever set; nothing is copied from the caller.
        for k in envs.keys() {
            assert!(
                k == "PATH"
                    || ["HOME", "TMPDIR", "LANG", "NO_COLOR", "COREPACK_", "RUSTUP_", "GIT_", "PYTHON", "PIP_", "NPM_CONFIG_", "GRADLE_"]
                        .iter()
                        .any(|prefix| k.starts_with(prefix)),
                "unexpected variable {k}"
            );
        }
    }

    #[test]
    fn run_probe_never_passes_an_unsanitized_path() {
        let root = private_root("rawpath");
        let unsafe_dir = dir(&root, "unsafe", 0o777);
        let good = dir(&root, "good", 0o755);
        let marker = root.join("marker");
        script(&good, "git", &format!("case \":$PATH:\" in *:{}:*) : > '{}';; esac; echo 'git version 1.0.0'", unsafe_dir.display(), marker.display()), 0o755);
        let raw = std::env::join_paths([unsafe_dir.as_path(), good.as_path()]).unwrap();
        // Calling run_probe directly with a raw PATH: the unsafe entry must be stripped.
        let out = run_probe(&good.join("git"), &["--version"], &raw, Duration::from_secs(5));
        assert_eq!(out.as_deref().map(str::trim), Some("git version 1.0.0"));
        assert!(!marker.exists(), "unsafe directory leaked into the child PATH");
    }

    #[test]
    fn group_writable_executables_and_ancestors_are_rejected() {
        let root = private_root("gwrite");
        // Search dir itself is trusted; the executable inside it is group-writable.
        script(&root, "git", "echo 'git version 9.8.7'", 0o775);
        let search = std::env::join_paths([root.as_path()]).unwrap();
        let reports = scan(&search, Duration::from_secs(5));
        assert!(!reports[&ComponentId::Git].installed && reports[&ComponentId::Git].note.unwrap().contains("rejected"));

        // Group-writable ancestor: the searched dir sits inside a 0o775 parent.
        let nested_base = root.join("nested-base");
        std::fs::DirBuilder::new().recursive(true).create(&nested_base).unwrap();
        std::fs::set_permissions(&nested_base, std::fs::Permissions::from_mode(0o775)).unwrap();
        let nested = nested_base.join("search");
        std::fs::DirBuilder::new().create(&nested).unwrap();
        std::fs::set_permissions(&nested, std::fs::Permissions::from_mode(0o755)).unwrap();
        script(&nested, "git", "echo 'git version 9.8.8'", 0o755);
        let search2 = std::env::join_paths([nested.as_path()]).unwrap();
        let reports = scan(&search2, Duration::from_secs(5));
        assert!(!reports[&ComponentId::Git].installed && reports[&ComponentId::Git].note.unwrap().contains("rejected"));
    }

    #[test]
    fn world_writable_ancestors_are_rejected_even_with_sticky_bit() {
        let root = private_root("sticky");
        let nested_base = root.join("sticky-base");
        std::fs::DirBuilder::new().recursive(true).create(&nested_base).unwrap();
        std::fs::set_permissions(&nested_base, std::fs::Permissions::from_mode(0o1777)).unwrap();
        let nested = nested_base.join("search");
        std::fs::DirBuilder::new().create(&nested).unwrap();
        std::fs::set_permissions(&nested, std::fs::Permissions::from_mode(0o755)).unwrap();
        script(&nested, "git", "echo 'git version 9.8.7'", 0o755);
        let search = std::env::join_paths([nested.as_path()]).unwrap();
        let reports = scan(&search, Duration::from_secs(5));
        assert!(!reports[&ComponentId::Git].installed && reports[&ComponentId::Git].note.unwrap().contains("rejected"));
    }

    #[test]
    fn symlink_ancestry_is_validated_before_and_after_resolution() {
        let root = private_root("symlinks");
        let hostile = root.join("hostile");
        std::fs::DirBuilder::new().recursive(true).create(&hostile).unwrap();
        std::fs::set_permissions(&hostile, std::fs::Permissions::from_mode(0o777)).unwrap();
        script(&hostile, "real-git", "echo 'git version 0.0.1'", 0o755);
        let safe = root.join("safe");
        std::fs::DirBuilder::new().recursive(true).create(&safe).unwrap();
        std::fs::set_permissions(&safe, std::fs::Permissions::from_mode(0o755)).unwrap();
        // Link in a safe directory pointing into a hostile directory: destination ancestry fails.
        std::os::unix::fs::symlink(hostile.join("real-git"), safe.join("git")).unwrap();
        let search = std::env::join_paths([safe.as_path()]).unwrap();
        let reports = scan(&search, Duration::from_secs(5));
        assert!(!reports[&ComponentId::Git].installed && reports[&ComponentId::Git].note.unwrap().contains("rejected"));

        // Link placed in a hostile directory pointing to a safe target: link-location ancestry fails.
        let safe2 = root.join("safe2");
        std::fs::DirBuilder::new().recursive(true).create(&safe2).unwrap();
        std::fs::set_permissions(&safe2, std::fs::Permissions::from_mode(0o755)).unwrap();
        script(&safe2, "real-git", "echo 'git version 0.0.2'", 0o755);
        std::os::unix::fs::symlink(safe2.join("real-git"), hostile.join("git")).unwrap();
        let search2 = std::env::join_paths([hostile.as_path()]).unwrap();
        let reports = scan(&search2, Duration::from_secs(5));
        assert!(!reports[&ComponentId::Git].installed && reports[&ComponentId::Git].note.unwrap().contains("rejected"));
    }

    #[test]
    fn untrusted_inherited_directories_are_excluded() {
        let root = private_root("excluded");
        let good = dir(&root, "good", 0o755);
        let group = dir(&root, "group", 0o775); // A
        let world = dir(&root, "world", 0o777); // B
        let sticky = dir(&root, "sticky", 0o1777); // C
        let base = dir(&root, "gbase", 0o775);
        let under_unsafe = dir(&base, "inner", 0o755); // D
        let inherited = std::env::join_paths([group, world, sticky, under_unsafe, good.clone()]).unwrap();
        let out = sanitize_search_path(Some(&inherited), &[], None, me());
        assert_eq!(dirs_of(&out), vec![good]);
    }

    #[test]
    fn ownership_decision_is_pure_and_strict() {
        assert!(owner_mode_trusted(0, 0o755, 1000));
        assert!(owner_mode_trusted(1000, 0o700, 1000));
        assert!(!owner_mode_trusted(1234, 0o755, 1000), "foreign owner");
        assert!(!owner_mode_trusted(0, 0o775, 1000), "group-writable");
        assert!(!owner_mode_trusted(0, 0o757, 1000), "world-writable");
        assert!(!owner_mode_trusted(0, 0o1777, 1000), "no sticky exemption");
        assert!(!owner_mode_trusted(1000, 0o770, 1000));
    }

    #[test]
    fn safe_directories_keep_their_original_order() {
        let root = private_root("order");
        let (a, b, c) = (dir(&root, "a", 0o755), dir(&root, "b", 0o750), dir(&root, "c", 0o700));
        let inherited = std::env::join_paths([&c, &a, &b, &c]).unwrap();
        let std_dir = dir(&root, "std", 0o755);
        let out = sanitize_search_path(Some(&inherited), &[std_dir.clone()], None, me());
        assert_eq!(dirs_of(&out), vec![c, a, b, std_dir], "inherited first in order, duplicates dropped, standard after");
    }

    #[test]
    fn unsafe_standard_and_per_user_directories_are_not_reintroduced() {
        let root = private_root("peruser");
        let home = dir(&root, "home", 0o755);
        let local = home.join(".local");
        std::fs::create_dir(&local).unwrap();
        let bad_local = dir(&local, "bin", 0o777);
        let cargo = dir(&home, ".cargo", 0o755);
        let good_cargo = dir(&cargo, "bin", 0o755);
        let bad_std = dir(&root, "std-unsafe", 0o775);
        let good_std = dir(&root, "std-good", 0o755);
        let out = sanitize_search_path(None, &[bad_std.clone(), good_std.clone()], Some(&home), me());
        assert_eq!(dirs_of(&out), vec![good_std, good_cargo]);
        assert!(!dirs_of(&out).contains(&bad_local) && !dirs_of(&out).contains(&bad_std));
    }

    #[test]
    fn symlink_resolving_through_unsafe_ancestry_is_excluded() {
        let root = private_root("symdir");
        let unsafe_parent = dir(&root, "unsafe-parent", 0o777);
        let target = dir(&unsafe_parent, "inner", 0o755);
        let link = root.join("looks-safe");
        std::os::unix::fs::symlink(&target, &link).unwrap();
        // Literal ancestry of the link is clean; the resolved ancestry is not.
        assert!(ancestry_all(link.parent().unwrap(), me(), is_trusted_object));
        assert!(trusted_dir(&link, me()).is_none());
        // A link to a genuinely safe directory resolves to its canonical path and is deduplicated.
        let good = dir(&root, "good", 0o755);
        let alias = root.join("alias");
        std::os::unix::fs::symlink(&good, &alias).unwrap();
        let inherited = std::env::join_paths([&alias, &good]).unwrap();
        assert_eq!(dirs_of(&sanitize_search_path(Some(&inherited), &[], None, me())), vec![good]);
    }

    #[test]
    fn malformed_inputs_never_fall_back_to_rejected_directories() {
        let root = private_root("nofallback");
        let bad_std = dir(&root, "bad-std", 0o777);
        let colon = dir(&root, "has:colon", 0o755);
        let dotdot = format!("{}/good/../bad-std", root.display());
        let junk = OsString::from(format!(":relative::{}:{}:/nonexistent-devman:{dotdot}", colon.display(), bad_std.display()));
        for inherited in [Some(junk.as_os_str()), Some(OsStr::new("")), None] {
            let out = sanitize_search_path(inherited, &[bad_std.clone()], Some(Path::new("relative-home")), me());
            assert!(out.is_empty(), "no valid directory exists, so the PATH must be empty: {out:?}");
        }
        assert!(sanitize_search_path(None, &[], None, me()).is_empty());
    }

    #[test]
    fn real_default_search_path_contains_only_trusted_absolute_directories() {
        let out = default_search_path(std::env::var_os("PATH").as_deref());
        for d in dirs_of(&out) {
            assert!(d.is_absolute() && trusted_dir(&d, me()).as_deref() == Some(d.as_path()), "{d:?}");
        }
    }

    #[test]
    fn trusted_wrapper_cannot_execute_untrusted_binary_via_excluded_path_dir() {
        let root = private_root("wrapper");
        let good = dir(&root, "good", 0o755);
        let sneaky = dir(&root, "sneaky", 0o777);
        let (bad_marker, good_marker) = (root.join("bad-ran"), root.join("good-ran"));
        // Untrusted binary that records execution; a trusted sibling proves PATH lookup works.
        script(&sneaky, "devman-sneaky", &format!(": > '{}'", bad_marker.display()), 0o755);
        script(&good, "devman-helper", &format!(": > '{}'", good_marker.display()), 0o755);
        script(&good, "gcc", "devman-sneaky; devman-helper; echo 'gcc version 1.2.3'", 0o755);
        let inherited = std::env::join_paths([sneaky.as_path(), good.as_path()]).unwrap();
        let reports = scan(&default_search_path(Some(&inherited)), Duration::from_secs(5));
        let gcc = &reports[&ComponentId::Gcc];
        assert_eq!(gcc.version.as_deref(), Some("1.2.3"), "wrapper must have run: {gcc:?}");
        assert!(good_marker.exists(), "trusted PATH directories remain usable");
        assert!(!bad_marker.exists(), "binary from the excluded PATH directory must never execute");
    }

    #[test]
    fn scan_guard_serializes_concurrent_scans() {
        let lock = Mutex::new(());
        let first = lock.try_lock();
        assert!(first.is_ok(), "guard free initially");
        assert_eq!(run_single_flight(&lock, || ()).err().map(|e| e.code), Some("busy"));
        drop(first);
        assert!(run_single_flight(&lock, || ()).is_ok(), "guard released after completion");
        assert!(with_scan_guard(|| ()).is_ok());
    }

    #[test]
    fn poisoned_guard_is_recovered_not_reported_busy() {
        let lock = Mutex::new(());
        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| run_single_flight(&lock, || panic!("scan failed"))));
        assert!(result.is_err() && lock.is_poisoned(), "precondition: panic poisoned the lock");
        assert_eq!(run_single_flight(&lock, || 7).ok(), Some(7), "scans continue after a panic");
        // Single-flight still holds on a poisoned lock.
        let held = lock.lock().unwrap_or_else(|e| e.into_inner());
        assert_eq!(run_single_flight(&lock, || ()).err().map(|e| e.code), Some("busy"));
        drop(held);
    }

    #[test]
    fn probe_home_parent_validation() {
        let root = private_root("probeparent");
        // Private, current-user-owned directory is accepted (canonical form returned).
        let private = dir(&root, "private", 0o700);
        assert_eq!(safe_probe_parent(&private, me()), Some(private.clone()));
        // Group-writable and world-writable non-sticky parents are rejected.
        assert!(safe_probe_parent(&dir(&root, "grp", 0o775), me()).is_none());
        assert!(safe_probe_parent(&dir(&root, "world", 0o777), me()).is_none());
        // Current-user sticky world-writable directory is not a root-owned /tmp: rejected.
        assert!(safe_probe_parent(&dir(&root, "ustick", 0o1777), me()).is_none());
        // Foreign owner (synthetic): the same private directory is rejected for another uid.
        assert!(safe_probe_parent(&private, me() + 1).is_none());
        // Relative, missing and non-directory parents are rejected.
        assert!(safe_probe_parent(Path::new("relative"), me()).is_none());
        assert!(safe_probe_parent(&root.join("missing"), me()).is_none());
        script(&root, "file", "", 0o700);
        assert!(safe_probe_parent(&root.join("file"), me()).is_none());
        // A private directory under an unsafe ancestor is rejected.
        let unsafe_base = dir(&root, "unsafe-base", 0o775);
        assert!(safe_probe_parent(&dir(&unsafe_base, "inner", 0o700), me()).is_none());
        // A symlink to an unsafe directory is rejected after resolution.
        let link = root.join("link");
        std::os::unix::fs::symlink(root.join("world"), &link).unwrap();
        assert!(safe_probe_parent(&link, me()).is_none());
    }

    #[test]
    fn standard_tmp_is_accepted_only_as_verified_root_sticky_directory() {
        let tmp = Path::new("/tmp");
        let meta = tmp.metadata().unwrap();
        if meta.uid() == 0 && meta.mode() & 0o1000 != 0 && ancestry_all(Path::new("/"), me(), is_trusted_object) {
            assert!(safe_probe_parent(tmp, me()).is_some());
        } else {
            assert!(safe_probe_parent(tmp, me()).is_none(), "an unverifiable /tmp must be rejected");
        }
    }

    #[test]
    fn probe_home_ignores_tmpdir_and_prefers_runtime_dir() {
        let c = probe_parent_candidates(Some(OsStr::new("/run/user/1")));
        assert_eq!(c, vec![PathBuf::from("/run/user/1"), PathBuf::from("/tmp")]);
        assert_eq!(probe_parent_candidates(None), vec![PathBuf::from("/tmp")]);
    }

    #[test]
    fn probe_home_is_created_privately_in_a_verified_parent_and_removed() {
        let root = private_root("probehome");
        let unsafe_parent = dir(&root, "unsafe", 0o777);
        let good = dir(&root, "good", 0o700);
        // The unsafe candidate is skipped and the next verified one used.
        let home = ProbeHome::create_in(&[unsafe_parent.clone(), good.clone()], me()).unwrap();
        assert!(home.0.starts_with(&good));
        let meta = std::fs::metadata(&home.0).unwrap();
        assert!(meta.is_dir() && meta.mode() & 0o777 == 0o700 && meta.uid() == me());
        let path = home.0.clone();
        drop(home);
        assert!(!path.exists() && good.exists(), "only the probe directory is removed");
        // No safe parent: fail closed, and nothing is created in the unsafe one.
        assert!(ProbeHome::create_in(&[unsafe_parent.clone()], me()).is_none());
        assert_eq!(std::fs::read_dir(&unsafe_parent).unwrap().count(), 0);
        // The real selection works with the caller's environment.
        assert!(ProbeHome::create().is_some());
    }

    #[test]
    fn probe_timeout_kills_process_group_tree() {
        let root = private_root("pgkill");
        script(&root, "sleepy", "sh -c 'sleep 60 & sleep 60' & sleep 60", 0o755);
        let started = Instant::now();
        let res = run_probe(&root.join("sleepy"), &[], root.as_os_str(), Duration::from_millis(100));
        assert!(res.is_none());
        assert!(started.elapsed() < Duration::from_secs(2), "timeout must abort promptly");
    }

    #[test]
    fn preview_uses_real_reports_validates_requests_and_never_executes() {
        let os = OsInfo::from_os_release("ID=ubuntu\nVERSION_ID=\"26.04\"\nPRETTY_NAME=\"Ubuntu\"", "x86_64");
        let reports = scan(OsStr::new("/nonexistent-devman-path"), Duration::from_secs(1));
        assert!(reports.values().all(|report| !report.installed));

        let dto = scan_dto(&os, &reports);
        assert_eq!((dto.tools.len(), dto.profiles.len()), (17, 9));
        assert!(!dto.execution_available && dto.system.supported_target);
        assert_eq!(dto.tools.iter().find(|t| t.key == "pnpm").unwrap().requires, ["npm"]);

        let plan = preview(PlanRequest { components: vec!["cargo".into()], profiles: vec!["offline-ai".into()] }, &os, &reports).unwrap();
        let keys: Vec<_> = plan.items.iter().map(|item| item.key).collect();
        assert_eq!(keys, ["rustc", "cargo"]);
        assert!(plan.items.iter().all(|item| item.state == "candidate" && item.install_method == "apt" && item.offline_availability == "not_verified"));
        assert!(plan.requires_admin && plan.requires_internet && !plan.execution_available);
        assert_eq!(plan.unavailable[0].name, "Offline AI");
        assert!(plan.execution_note.contains("unavailable"));

        for (components, profiles) in [
            (vec!["bash".to_owned()], vec![]),
            (vec![], vec!["../../etc".to_owned()]),
            (vec!["git".repeat(20)], vec![]),
            (vec!["git".to_owned(); 33], vec![]),
        ] {
            let error = preview(PlanRequest { components, profiles }, &os, &reports).unwrap_err();
            assert_eq!(error.code, "validation");
        }
    }

    #[test]
    #[ignore = "inspects this computer; run with --ignored --nocapture"]
    fn real_host_inventory_report() {
        let os = system_info();
        println!("OS: {} {} ({}), debian_family={}", os.pretty_name, os.version_id, os.architecture, os.is_debian_family());
        for (id, report) in scan(&default_search_path(std::env::var_os("PATH").as_deref()), PROBE_TIMEOUT) {
            println!("{:<12} installed={:<5} version={:<10} path={}", id.spec().key, report.installed, report.version.as_deref().unwrap_or("-"), report.path.as_deref().unwrap_or("-"));
        }
    }

    #[test]
    fn ipc_surface_and_grants_are_exactly_the_reviewed_set() {
        let main = include_str!("main.rs");
        let handler = main.split("generate_handler![").nth(1).unwrap().split(']').next().unwrap();
        let commands: Vec<_> = handler.split(',').map(str::trim).filter(|c| !c.is_empty()).collect();
        assert_eq!(
            commands,
            [
                "projects::create_project",
                "projects::list_projects",
                "projects::get_project",
                "devtools::get_system_info",
                "devtools::scan_tools",
                "devtools::preview_install_plan",
                "builder::builder_list_templates",
                "builder::builder_list_inventory",
                "builder::builder_list_plans",
                "builder::builder_get_plan",
                "builder::builder_create_item",
                "builder::builder_update_item",
                "builder::builder_create_plan",
                "builder::builder_set_task",
                "builder::builder_set_decision",
                "builder::builder_get_parts",
                "builder::builder_set_part",
                "builder::builder_finish_build",
                "builder::builder_list_restock",
                "builder::builder_receive_part",
                "system::get_system_discovery",
                "ai::ai_list_models",
                "ai::ai_chat",
                "sessions::open_provider_session",
                "paired::paired_session",
                "backup::drive_backup",
                "backup::sync_hub",
                "inbox::provider_brief_inbox",
                "source::ai_source_excerpt",
                "npu::npu_latest_profile",
                "rflab::rf_lab"
            ]
        );

        let projects = include_str!("../capabilities/main-projects.json");
        assert!(projects.contains(r#""permissions": ["allow-create-project", "allow-list-projects", "allow-get-project"]"#));
        let devtools = include_str!("../capabilities/main-devtools.json");
        assert!(devtools.contains(r#""permissions": ["allow-get-system-info", "allow-scan-tools", "allow-preview-install-plan"]"#));
        let builder = include_str!("../capabilities/main-builder.json");
        assert!(builder.contains(r#""allow-builder-create-item"#) && builder.contains(r#""allow-builder-set-decision"#));
        for permission in ["allow-builder-get-parts", "allow-builder-set-part", "allow-builder-finish-build", "allow-builder-list-restock", "allow-builder-receive-part"] {
            assert!(builder.contains(permission));
        }
        let sessions = include_str!("../capabilities/provider-session.json");
        assert!(sessions.contains(r#""permissions": ["allow-open-provider-session", "allow-paired-session", "allow-drive-backup", "allow-sync-hub", "allow-provider-brief-inbox", "allow-rf-lab"]"#));
        for capability in [projects, devtools, builder, sessions] {
            assert!(capability.contains(r#""local": true"#) && capability.contains(r#""webviews": ["main"]"#));
            assert!(!capability.contains("windows") && !capability.contains("remote") && !capability.contains('*'));
            assert!(!capability.contains("core:") && !capability.contains("shell") && !capability.contains("fs:"));
        }

        let build = include_str!("../build.rs");
        for command in [
            "get_system_info", "scan_tools", "preview_install_plan",
            "builder_list_templates", "builder_list_inventory", "builder_list_plans", "builder_get_plan",
            "builder_create_item", "builder_update_item", "builder_create_plan", "builder_set_task", "builder_set_decision",
            "builder_get_parts", "builder_set_part", "builder_finish_build", "builder_list_restock", "builder_receive_part",
            "get_system_discovery", "ai_list_models", "ai_chat", "ai_source_excerpt", "npu_latest_profile", "open_provider_session", "paired_session", "drive_backup", "sync_hub", "provider_brief_inbox", "rf_lab"
        ] {
            assert!(build.contains(&format!("\"{command}\"")));
        }
        let system = include_str!("../capabilities/main-system.json");
        assert!(system.contains(r#""permissions": [
    "allow-get-system-discovery"
  ]"#));
        for capability in [system] {
            assert!(capability.contains(r#""local": true"#) && capability.contains(r#""webviews": ["main"]"#));
            assert!(!capability.contains("windows") && !capability.contains("remote") && !capability.contains('*'));
            assert!(!capability.contains("core:") && !capability.contains("shell") && !capability.contains("fs:"));
        }
        let config = include_str!("../tauri.conf.json");
        let ai = include_str!("../capabilities/main-ai.json");
        assert!(ai.contains(r#""permissions": ["allow-ai-list-models", "allow-ai-chat"]"#));
        assert!(ai.contains(r#""local": true"#) && ai.contains(r#""webviews": ["main"]"#));
        assert!(!ai.contains("windows") && !ai.contains("remote") && !ai.contains('*'));
        assert!(!ai.contains("core:") && !ai.contains("shell") && !ai.contains("fs:"));
        let source = include_str!("../capabilities/main-source.json");
        assert!(source.contains(r#""permissions": ["allow-ai-source-excerpt"]"#));
        assert!(source.contains(r#""local": true"#) && source.contains(r#""webviews": ["main"]"#));
        assert!(!source.contains("windows") && !source.contains("remote") && !source.contains('*'));
        assert!(!source.contains("core:") && !source.contains("shell") && !source.contains("fs:"));
        let npu = include_str!("../capabilities/main-npu.json");
        assert!(npu.contains(r#""permissions": [
    "allow-npu-latest-profile"
  ]"#) || npu.contains(r#""permissions": ["allow-npu-latest-profile"]"#));
        assert!(npu.contains(r#""local": true"#) && npu.contains(r#""webviews": ["main"]"#));
        assert!(!npu.contains("windows") && !npu.contains("remote") && !npu.contains('*'));
        assert!(!npu.contains("core:") && !npu.contains("shell") && !npu.contains("fs:"));
        assert!(config.contains(r#""capabilities": ["main-projects", "main-devtools", "main-builder", "main-system", "main-ai", "main-source", "main-npu", "provider-session"]"#));
    }
}
