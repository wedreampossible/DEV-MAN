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
        fs::{MetadataExt, PermissionsExt},
        process::CommandExt,
    },
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::mpsc,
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

/// Search path for probing: the process `PATH` plus standard and per-user tool directories.
fn default_search_path() -> OsString {
    let mut dirs: Vec<PathBuf> = std::env::var_os("PATH").map(|p| std::env::split_paths(&p).collect()).unwrap_or_default();
    dirs.extend(STANDARD_DIRS.iter().map(PathBuf::from));
    if let Some(home) = std::env::var_os("HOME").map(PathBuf::from).filter(|h| h.is_absolute()) {
        dirs.push(home.join(".local/bin"));
        dirs.push(home.join(".cargo/bin"));
    }
    let mut seen = BTreeSet::new();
    dirs.retain(|dir| dir.is_absolute() && seen.insert(dir.clone()));
    std::env::join_paths(dirs).unwrap_or_else(|_| OsString::from(STANDARD_DIRS.join(":")))
}

enum TrustStatus {
    Trusted(PathBuf),
    Rejected,
    NotFound,
}

/// Accept only a regular, executable file owned by root or the current user that
/// neither it nor any of its ancestor directories lets arbitrary users replace.
/// Resolves symlinks before checking, mitigating symlink-redirection attacks.
/// Note that path-based execution retains a residual microsecond TOCTOU window between check and execve.
fn check_trust(candidate: &Path) -> TrustStatus {
    let Ok(real) = candidate.canonicalize() else {
        return TrustStatus::NotFound;
    };
    let Ok(meta) = real.metadata() else {
        return TrustStatus::NotFound;
    };
    if !meta.is_file() || meta.permissions().mode() & 0o111 == 0 {
        return TrustStatus::NotFound;
    }
    let Ok(me) = std::fs::metadata("/proc/self").map(|m| m.uid()) else {
        return TrustStatus::NotFound;
    };
    let trusted_owner = meta.uid() == 0 || meta.uid() == me;
    let not_world_writable = meta.mode() & 0o002 == 0;
    if !trusted_owner || !not_world_writable {
        return TrustStatus::Rejected;
    }

    let mut curr = real.as_path();
    while let Some(parent) = curr.parent() {
        let Ok(parent_meta) = parent.metadata() else {
            return TrustStatus::NotFound;
        };
        if parent_meta.mode() & 0o002 != 0 && parent_meta.mode() & 0o1000 == 0 {
            return TrustStatus::Rejected;
        }
        curr = parent;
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

/// Run one fixed, read-only version query with a minimal environment and a deadline.
fn run_probe(executable: &Path, args: &[&str], search_path: &OsStr, timeout: Duration) -> Option<String> {
    let mut command = Command::new(executable);
    command
        .args(args)
        .process_group(0)
        .env_clear()
        .env("PATH", search_path)
        .env("LANG", "C")
        .env("NO_COLOR", "1")
        .env("COREPACK_ENABLE_NETWORK", "0")
        .env("COREPACK_ENABLE_DOWNLOAD_PROMPT", "0")
        .env("RUSTUP_AUTO_INSTALL", "0")
        .current_dir("/")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    if let Some(home) = std::env::var_os("HOME") {
        command.env("HOME", home);
    }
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
                        note: Some("Found on PATH but rejected: not owned by you or root, or writable by other users."),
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
    blocking(|| Ok(scan_dto(&system_info(), &scan(&default_search_path(), PROBE_TIMEOUT)))).await
}

#[tauri::command]
pub async fn preview_install_plan(webview: tauri::Webview, request: PlanRequest) -> Result<PlanDto> {
    authorize(&webview)?;
    // Validate before any detection work; the plan always uses a fresh scan, never client data.
    parse_keys(&request.components, "component", ComponentId::from_key)?;
    parse_keys(&request.profiles, "profile", Profile::from_key)?;
    blocking(move || preview(request, &system_info(), &scan(&default_search_path(), PROBE_TIMEOUT))).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::DirBuilderExt;

    fn private_root(label: &str) -> PathBuf {
        let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let root = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../../target")
            .canonicalize()
            .unwrap()
            .join(format!("devman-devtools-{label}-{}-{nanos}", std::process::id()));
        std::fs::DirBuilder::new().mode(0o700).create(&root).unwrap();
        root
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
        // Prints a version only if no variable outside the fixed allowlist leaks in and cwd is "/".
        script(
            &root,
            "git",
            "[ -z \"$(env | grep -v -E '^(PATH|HOME|LANG|NO_COLOR|COREPACK_ENABLE_NETWORK|COREPACK_ENABLE_DOWNLOAD_PROMPT|RUSTUP_AUTO_INSTALL|PWD|OLDPWD|SHLVL|_)=')\" ] && [ \"$PWD\" = / ] && [ \"$COREPACK_ENABLE_NETWORK\" = 0 ] && echo 'git version 9.9.9'",
            0o755,
        );
        let reports = scan(root.as_os_str(), Duration::from_secs(5));
        assert_eq!(reports[&ComponentId::Git].version.as_deref(), Some("9.9.9"));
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
        for (id, report) in scan(&default_search_path(), PROBE_TIMEOUT) {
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
                "devtools::preview_install_plan"
            ]
        );

        let projects = include_str!("../capabilities/main-projects.json");
        assert!(projects.contains(r#""permissions": ["allow-create-project", "allow-list-projects", "allow-get-project"]"#));
        let devtools = include_str!("../capabilities/main-devtools.json");
        assert!(devtools.contains(r#""permissions": ["allow-get-system-info", "allow-scan-tools", "allow-preview-install-plan"]"#));
        for capability in [projects, devtools] {
            assert!(capability.contains(r#""local": true"#) && capability.contains(r#""webviews": ["main"]"#));
            assert!(!capability.contains("windows") && !capability.contains("remote") && !capability.contains('*'));
            assert!(!capability.contains("core:") && !capability.contains("shell") && !capability.contains("fs:"));
        }

        let build = include_str!("../build.rs");
        for command in ["get_system_info", "scan_tools", "preview_install_plan"] {
            assert!(build.contains(&format!("\"{command}\"")));
        }
        let config = include_str!("../tauri.conf.json");
        assert!(config.contains(r#""capabilities": ["main-projects", "main-devtools"]"#));
    }
}
