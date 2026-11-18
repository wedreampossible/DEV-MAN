//! Narrow desktop adapter; accepted catalog remains the persistence authority.
use devman_core::{Catalog, CatalogError, Project};
use devman_domain::{PageLimit, ProjectId, ProjectName};
use devman_storage::SqliteProjectRepository;
use serde::{Deserialize, Serialize};
use std::{sync::Mutex, time::{SystemTime, UNIX_EPOCH}};

type Result<T> = std::result::Result<T, ProjectError>;
pub struct ProjectState(Mutex<std::result::Result<Catalog<SqliteProjectRepository>, CatalogError>>);
impl ProjectState {
    pub fn open() -> Self {
        // Initialize once. An unsafe/incompatible database is never replaced or retried.
        let res = SqliteProjectRepository::open().map(Catalog::new);
        if let Err(ref e) = res {
            eprintln!("DEV-MAN project catalog unavailable: {}", ProjectError::from(*e).message);
        }
        Self(Mutex::new(res))
    }
    fn with<T>(&self, f: impl FnOnce(&mut Catalog<SqliteProjectRepository>) -> Result<T>) -> Result<T> {
        let mut guard = self.0.lock().map_err(|_| ProjectError::new("unavailable", "Catalog lock failed; restart the application"))?;
        match &mut *guard { Ok(catalog) => f(catalog), Err(e) => Err((*e).into()) }
    }
}
#[derive(Debug, Serialize)]
pub struct ProjectError { code: &'static str, message: String }
impl ProjectError {
    fn new(code: &'static str, message: impl Into<String>) -> Self { Self { code, message: message.into() } }
}
impl From<CatalogError> for ProjectError {
    fn from(e: CatalogError) -> Self {
        let code = match e {
            CatalogError::Validation(_) => "validation", CatalogError::Conflict => "conflict",
            CatalogError::Busy => "busy", CatalogError::Integrity => "integrity",
            CatalogError::Persistence => "persistence", CatalogError::Uncertain => "uncertain",
            CatalogError::UnsafePath => "unsafe_path", CatalogError::IncompatibleSchema => "incompatible_schema",
            CatalogError::Configuration => "configuration",
        };
        let message = match e {
            CatalogError::UnsafePath => "The project data path or catalog files are not safe to use. Check $XDG_DATA_HOME/devman (or ~/.local/share/devman): the path must be absolute and contain no symlinks; parents must be owned by you or root and not group- or world-writable; the devman directory must be owned by you with mode 0700, and catalog files must be single-link regular files owned by you with mode 0600. A different XDG_DATA_HOME opens a separate catalog; existing projects are not moved. Do not delete the database. Restart DEV-MAN after correcting the problem.",
            CatalogError::Busy => "The project catalog is in use by another process. Close the other DEV-MAN instance and restart.",
            CatalogError::Integrity => "The project catalog failed an integrity check. Do not delete it; back it up and investigate before making changes.",
            CatalogError::IncompatibleSchema => "The project catalog has an incompatible format. Do not delete it; back it up and investigate before making changes.",
            _ => return Self::new(code, e.to_string()),
        };
        Self::new(code, message)
    }
}
fn validation(e: devman_domain::ValidationError) -> ProjectError { CatalogError::Validation(e).into() }

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct CreateRequest { name: String }
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ListRequest { after: Option<String>, limit: usize }
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct GetRequest { id: String }
#[derive(Debug, Serialize)]
pub struct ProjectResponse { id: String, name: String, status: &'static str, created_utc_us: i64 }
impl From<Project> for ProjectResponse {
    fn from(p: Project) -> Self {
        let p = p.payload();
        Self { id: p.id().to_string(), name: p.name().as_str().into(), status: p.status().as_str(), created_utc_us: p.created_utc_us().get() }
    }
}
pub(crate) const MAIN_LABEL: &str = "main";

pub(crate) fn is_main_document(url: &tauri::Url) -> bool {
    // Linux Tauri maps App("index.html") to tauri://localhost (empty path).
    // WebKit may also report the slash form. These are the same local document.
    url.scheme() == "tauri"
        && url.host_str() == Some("localhost")
        && url.port().is_none()
        && url.username().is_empty()
        && url.password().is_none()
        && matches!(url.path(), "" | "/" | "/index.html")
}
pub(crate) fn caller_allowed(window: &str, webview: &str, url: &tauri::Url) -> bool {
    window == MAIN_LABEL && webview == MAIN_LABEL && is_main_document(url)
}
fn authorize(webview: &tauri::Webview) -> Result<()> {
    let url = webview.url().map_err(|_| ProjectError::new("forbidden", "Cannot verify caller origin"))?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err(ProjectError::new("forbidden", "Project commands require the local main webview"));
    }
    Ok(())
}
fn create(state: &ProjectState, request: CreateRequest) -> Result<ProjectResponse> {
    // Bound raw whitespace too, before trimming into the accepted 128-byte name.
    if request.name.len() > 512 { return Err(ProjectError::new("validation", "Project name input exceeds 512 UTF-8 bytes")); }
    ProjectName::parse(&request.name).map_err(validation)?;
    let mut bytes = [0u8; 16];
    getrandom::fill(&mut bytes).map_err(|_| ProjectError::new("unavailable", "Cannot generate project ID"))?;
    let id: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
    let micros = SystemTime::now().duration_since(UNIX_EPOCH).ok().and_then(|t| i64::try_from(t.as_micros()).ok())
        .ok_or_else(|| ProjectError::new("unavailable", "System clock cannot provide a project timestamp"))?;
    state.with(|c| c.create(&id, &request.name, "planned", micros).map(Into::into).map_err(Into::into))
}
fn list(state: &ProjectState, request: ListRequest) -> Result<Vec<ProjectResponse>> {
    let after = request.after.as_deref().map(ProjectId::parse).transpose().map_err(validation)?;
    let limit = PageLimit::new(request.limit).map_err(validation)?;
    state.with(|c| c.list(after, limit).map(|p| p.into_iter().map(Into::into).collect()).map_err(Into::into))
}
fn get(state: &ProjectState, request: GetRequest) -> Result<Option<ProjectResponse>> {
    let id = ProjectId::parse(&request.id).map_err(validation)?;
    state.with(|c| c.get(id).map(|p| p.map(Into::into)).map_err(Into::into))
}
#[tauri::command]
pub fn create_project(webview: tauri::Webview, state: tauri::State<'_, ProjectState>, request: CreateRequest) -> Result<ProjectResponse> {
    authorize(&webview)?;
    create(&state, request)
}
#[tauri::command]
pub fn list_projects(webview: tauri::Webview, state: tauri::State<'_, ProjectState>, request: ListRequest) -> Result<Vec<ProjectResponse>> {
    authorize(&webview)?;
    list(&state, request)
}
#[tauri::command]
pub fn get_project(webview: tauri::Webview, state: tauri::State<'_, ProjectState>, request: GetRequest) -> Result<Option<ProjectResponse>> {
    authorize(&webview)?;
    get(&state, request)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn production_linux_index_uses_empty_root_path() {
        // From Tauri 2.12.5 prepare_webview: App("index.html") keeps the bare
        // protocol URL. Parse it with the same Url type used by Webview::url().
        let url = tauri::Url::parse("tauri://localhost").unwrap();
        assert_eq!(url.path(), "");
        assert!(is_main_document(&url)); // The actual on_navigation predicate.
        assert!(caller_allowed(MAIN_LABEL, MAIN_LABEL, &url));
    }
    #[test]
    fn only_local_main_webview() {
        for raw in ["tauri://localhost", "tauri://localhost/", "tauri://localhost/index.html"] {
            let url = tauri::Url::parse(raw).unwrap();
            assert!(caller_allowed(MAIN_LABEL, MAIN_LABEL, &url));
            assert!(!caller_allowed(MAIN_LABEL, "child", &url));
            assert!(!caller_allowed("other", MAIN_LABEL, &url));
            assert!(!caller_allowed("other", "child", &url));
        }
    }
    #[test]
    fn remote_origins_and_other_documents_are_rejected() {
        for raw in [
            "https://localhost/", "http://localhost/", "https://example.com/",
            "http://tauri.localhost/", "https://tauri.localhost/",
            "tauri://remote/", "tauri://localhost.evil/", "tauri://localhost:1234/",
            "tauri://user@localhost/", "tauri://user:password@localhost/",
            "tauri://localhost/other.html", "file:///index.html", "about:blank",
        ] {
            let url = tauri::Url::parse(raw).unwrap();
            assert!(!is_main_document(&url), "navigation unexpectedly allowed {raw}");
            assert!(!caller_allowed(MAIN_LABEL, MAIN_LABEL, &url), "IPC unexpectedly allowed {raw}");
        }
    }
    #[test]
    fn invalid_requests_rejected_before_storage() {
        let state = ProjectState(Mutex::new(Err(CatalogError::Configuration)));
        for name in ["", "\n", &"a".repeat(129), &" ".repeat(513), "bad\0name"] {
            assert_eq!(create(&state, CreateRequest { name: name.into() }).unwrap_err().code, "validation");
        }
        for limit in [0, 101, usize::MAX] {
            assert_eq!(list(&state, ListRequest { after: None, limit }).unwrap_err().code, "validation");
        }
        assert_eq!(get(&state, GetRequest { id: "invalid".into() }).unwrap_err().code, "validation");
    }
    #[test]
    fn unavailable_catalog_is_explained_and_cannot_create() {
        let state = ProjectState(Mutex::new(Err(CatalogError::UnsafePath)));
        let error = create(&state, CreateRequest { name: "Example".into() }).unwrap_err();
        assert_eq!(error.code, "unsafe_path");
        assert!(error.message.contains("group- or world-writable"));
        assert!(error.message.contains("Do not delete the database"));
        assert_eq!(list(&state, ListRequest { after: None, limit: 20 }).unwrap_err().code, "unsafe_path");
        assert!(ProjectError::from(CatalogError::Busy).message.contains("another process"));
        assert!(ProjectError::from(CatalogError::IncompatibleSchema).message.contains("Do not delete"));
    }

    fn effective_uid() -> u32 {
        std::fs::read_to_string("/proc/self/status").unwrap()
            .lines().find_map(|line| line.strip_prefix("Uid:"))
            .and_then(|line| line.split_whitespace().nth(1))
            .and_then(|uid| uid.parse().ok()).expect("effective uid required for test fixture")
    }

    fn is_path_ancestry_safe(path: &std::path::Path, uid: u32) -> bool {
        use std::os::unix::fs::MetadataExt;
        use std::path::Component;
        path.is_absolute()
            && path.components().all(|c| matches!(c, Component::RootDir | Component::Normal(_)))
            && path.ancestors().all(|ancestor| {
                std::fs::symlink_metadata(ancestor).is_ok_and(|meta| {
                    meta.is_dir() && (meta.uid() == uid || meta.uid() == 0) && meta.mode() & 0o022 == 0
                })
            })
    }

    struct DesktopFixture {
        cleanup: std::path::PathBuf,
        data: std::path::PathBuf,
    }
    impl Drop for DesktopFixture {
        fn drop(&mut self) {
            if let Err(e) = std::fs::remove_dir_all(&self.cleanup) {
                eprintln!("Could not remove desktop test fixture {}: {e}", self.cleanup.display());
            }
        }
    }
    fn desktop_fixture() -> DesktopFixture {
        use std::os::unix::fs::{DirBuilderExt, MetadataExt};
        use std::path::{Path, PathBuf};

        let uid = effective_uid();
        let supplied = std::env::var_os("DMN_TEST_TARGET").map(PathBuf::from);
        let repo_target = Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().nth(3)
            .expect("desktop manifest must be inside the repository").join("target");
        let target = match supplied {
            Some(path) => {
                assert_eq!(path.file_name().and_then(|name| name.to_str()), Some("target"), "DMN_TEST_TARGET must name a target directory");
                assert!(is_path_ancestry_safe(&path, uid), "DMN_TEST_TARGET must have trusted, non-writable ancestry");
                Some(path)
            }
            None => is_path_ancestry_safe(&repo_target, uid).then_some(repo_target),
        };
        let name = format!("devman-desktop-test-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos());
        let (parent, use_runtime) = if let Some(target) = target {
            (target, false)
        } else {
            let runtime = PathBuf::from(std::env::var_os("XDG_RUNTIME_DIR").expect("No safe target directory; set a private XDG_RUNTIME_DIR or use tests/run_catalog_tests.py"));
            let meta = std::fs::symlink_metadata(&runtime).expect("XDG_RUNTIME_DIR must exist");
            assert!(is_path_ancestry_safe(&runtime, uid) && meta.uid() == uid && meta.mode() & 0o077 == 0,
                "XDG_RUNTIME_DIR must be a private, trusted directory owned by the current user");
            (runtime, true)
        };
        let cleanup = parent.join(name);
        std::fs::DirBuilder::new().mode(0o700).create(&cleanup).expect("create private desktop test fixture");
        let mut fixture = DesktopFixture { data: cleanup.clone(), cleanup };
        if use_runtime {
            let target = fixture.cleanup.join("target");
            std::fs::DirBuilder::new().mode(0o700).create(&target).unwrap();
            fixture.data = target.join("data");
            std::fs::DirBuilder::new().mode(0o700).create(&fixture.data).unwrap();
        }
        fixture
    }

    #[test]
    fn desktop_catalog_round_trip() {
        // Spawn a fresh test process to isolate environment and catalog ownership.
        let fixture = desktop_fixture();
        let output = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "projects::tests::desktop_catalog_child", "--ignored", "--nocapture"])
            .env("XDG_DATA_HOME", &fixture.data).env("DMN_DESKTOP_FIXTURE", "1").output().unwrap();
        assert!(output.status.success(), "{} {}", String::from_utf8_lossy(&output.stdout), String::from_utf8_lossy(&output.stderr));
    }
    #[test]
    #[ignore = "launched only by isolated round-trip parent"]
    fn desktop_catalog_child() {
        assert_eq!(std::env::var("DMN_DESKTOP_FIXTURE").as_deref(), Ok("1"));
        let state = ProjectState::open();
        let a = create(&state, CreateRequest { name: "  Alpha  ".into() }).unwrap();
        let b = create(&state, CreateRequest { name: "Beta".into() }).unwrap();
        assert_ne!(a.id, b.id);
        assert_eq!(a.name, "Alpha");
        assert_eq!(a.status, "planned");
        assert!(a.created_utc_us > 0);
        let first = list(&state, ListRequest { after: None, limit: 1 }).unwrap();
        let second = list(&state, ListRequest { after: Some(first[0].id.clone()), limit: 1 }).unwrap();
        assert!(first[0].id < second[0].id);
        assert!(list(&state, ListRequest { after: Some(second[0].id.clone()), limit: 1 }).unwrap().is_empty());
        assert_eq!(get(&state, GetRequest { id: a.id.clone() }).unwrap().unwrap().name, "Alpha");
        assert!(get(&state, GetRequest { id: "ffffffffffffffffffffffffffffffff".into() }).unwrap().is_none());
        drop(state);
        let reopened = ProjectState::open();
        assert_eq!(list(&reopened, ListRequest { after: None, limit: 100 }).unwrap().len(), 2);
        assert_eq!(get(&reopened, GetRequest { id: a.id }).unwrap().unwrap().created_utc_us, a.created_utc_us);
    }

}
