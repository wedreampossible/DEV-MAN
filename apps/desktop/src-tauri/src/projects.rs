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
            eprintln!("SqliteProjectRepository::open failed: {:?}, XDG_DATA_HOME={:?}", e, std::env::var("XDG_DATA_HOME"));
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
        Self::new(code, e.to_string())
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
    fn is_path_ancestry_safe(path: &std::path::Path) -> bool {
        use std::os::unix::fs::MetadataExt;
        let Ok(canonical) = path.canonicalize() else { return false; };
        let mut curr = canonical.as_path();
        loop {
            let Ok(meta) = curr.metadata() else { return false; };
            if meta.mode() & 0o022 != 0 {
                return false;
            }
            let Some(parent) = curr.parent() else { break; };
            curr = parent;
        }
        true
    }

    #[test]
    fn desktop_catalog_round_trip() {
        use std::os::unix::fs::PermissionsExt;
        // Spawn a fresh test process to isolate environment and catalog ownership.
        let base_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../target");
        let worktree_dir = base_dir.join(format!("devman-desktop-test-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()));
        use std::os::unix::fs::DirBuilderExt;
        let _ = std::fs::DirBuilder::new().mode(0o700).create(&worktree_dir);
        let worktree_dir = worktree_dir.canonicalize().expect("desktop fixture directory must exist");

        let root = if is_path_ancestry_safe(&worktree_dir) {
            println!("Using worktree_dir: {:?}", worktree_dir);
            worktree_dir
        } else {
            let home_target = std::env::var_os("HOME").map(std::path::PathBuf::from).unwrap_or_else(std::env::temp_dir).join("DEV-MAN/target");
            let _ = std::fs::DirBuilder::new().mode(0o700).create(&home_target);
            let _ = std::fs::set_permissions(&home_target, std::fs::Permissions::from_mode(0o700));
            let home_test_dir = home_target.join(format!("devman-desktop-test-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()));
            let _ = std::fs::DirBuilder::new().mode(0o700).create(&home_test_dir);
            let _ = std::fs::set_permissions(&home_test_dir, std::fs::Permissions::from_mode(0o700));
            println!("Using home_test_dir: {:?}", home_test_dir);
            home_test_dir
        };

        let output = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "projects::tests::desktop_catalog_child", "--ignored", "--nocapture"])
            .env("XDG_DATA_HOME", &root).env("DMN_DESKTOP_FIXTURE", "1").output().unwrap();
        eprintln!("STDOUT: {}", String::from_utf8_lossy(&output.stdout));
        eprintln!("STDERR: {}", String::from_utf8_lossy(&output.stderr));
        assert!(output.status.success(), "{} {}", String::from_utf8_lossy(&output.stdout), String::from_utf8_lossy(&output.stderr));
        // Leave isolated evidence in target; never remove user catalog files.
    }
    #[test]
    #[ignore = "launched only by isolated round-trip parent"]
    fn desktop_catalog_child() {
        assert_eq!(std::env::var("DMN_DESKTOP_FIXTURE").as_deref(), Ok("1"));
        eprintln!("XDG_DATA_HOME in child: {:?}", std::env::var("XDG_DATA_HOME"));
        let state = ProjectState::open();
        if let Err(ref e) = *state.0.lock().unwrap() {
            eprintln!("ProjectState::open error in child: {:?}", e);
        }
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
