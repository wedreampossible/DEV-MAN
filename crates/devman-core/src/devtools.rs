//! Development-tool catalog, version extraction and read-only installation planning.
//!
//! Everything here is pure: no processes, filesystem, network or privileges. Callers
//! supply observed facts and receive a preview. Nothing in this module installs software.

use std::collections::{BTreeMap, BTreeSet};

const MAX_VERSION_CHARS: usize = 64;
const MAX_FIELD_CHARS: usize = 128;
const MAX_REPORT_BYTES: usize = 8192;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum ComponentId {
    Git,
    GitHubCli,
    Python,
    Pip,
    NodeJs,
    Npm,
    Pnpm,
    Rust,
    Cargo,
    Gcc,
    Gxx,
    Cmake,
    Ninja,
    Java,
    Gradle,
    CodexCli,
    GeminiCli,
}

/// Where a missing component would come from. Package names are conventions, not
/// verified against any package index.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InstallSource {
    Apt(&'static [&'static str]),
    NpmGlobal(&'static str),
}

#[derive(Debug)]
pub struct ComponentSpec {
    pub id: ComponentId,
    pub key: &'static str,
    pub name: &'static str,
    pub description: &'static str,
    /// Bare executable names searched on `PATH`, in order.
    pub executables: &'static [&'static str],
    /// Fixed, read-only arguments used to report the version.
    pub version_args: &'static [&'static str],
    pub source: InstallSource,
    pub requires: &'static [ComponentId],
    /// Version pinned by the DEV-MAN repository toolchain, where one exists.
    pub pinned_version: Option<&'static str>,
}

use ComponentId::*;

pub const COMPONENTS: &[ComponentSpec] = &[
    ComponentSpec { id: Git, key: "git", name: "Git", description: "Distributed version control.", executables: &["git"], version_args: &["--version"], source: InstallSource::Apt(&["git"]), requires: &[], pinned_version: None },
    ComponentSpec { id: GitHubCli, key: "gh", name: "GitHub CLI", description: "GitHub from the command line (pull requests, issues, workflows).", executables: &["gh"], version_args: &["--version"], source: InstallSource::Apt(&["gh"]), requires: &[], pinned_version: None },
    ComponentSpec { id: Python, key: "python", name: "Python", description: "Python 3 interpreter.", executables: &["python3"], version_args: &["--version"], source: InstallSource::Apt(&["python3"]), requires: &[], pinned_version: None },
    ComponentSpec { id: Pip, key: "pip", name: "pip", description: "Python package installer.", executables: &["pip3", "pip"], version_args: &["--version"], source: InstallSource::Apt(&["python3-pip"]), requires: &[Python], pinned_version: None },
    ComponentSpec { id: NodeJs, key: "node", name: "Node.js", description: "JavaScript runtime.", executables: &["node"], version_args: &["--version"], source: InstallSource::Apt(&["nodejs"]), requires: &[], pinned_version: Some("22.22.1") },
    ComponentSpec { id: Npm, key: "npm", name: "npm", description: "Node.js package manager.", executables: &["npm"], version_args: &["--version"], source: InstallSource::Apt(&["npm"]), requires: &[NodeJs], pinned_version: None },
    ComponentSpec { id: Pnpm, key: "pnpm", name: "pnpm", description: "Fast, disk-efficient Node.js package manager.", executables: &["pnpm"], version_args: &["--version"], source: InstallSource::NpmGlobal("pnpm"), requires: &[Npm], pinned_version: Some("10.33.4") },
    ComponentSpec { id: Rust, key: "rustc", name: "Rust compiler", description: "The rustc compiler.", executables: &["rustc"], version_args: &["--version"], source: InstallSource::Apt(&["rustc"]), requires: &[], pinned_version: Some("1.93.1") },
    ComponentSpec { id: Cargo, key: "cargo", name: "Cargo", description: "Rust package manager and build tool.", executables: &["cargo"], version_args: &["--version"], source: InstallSource::Apt(&["cargo"]), requires: &[Rust], pinned_version: Some("1.93.1") },
    ComponentSpec { id: Gcc, key: "gcc", name: "GCC", description: "GNU C compiler.", executables: &["gcc"], version_args: &["--version"], source: InstallSource::Apt(&["gcc"]), requires: &[], pinned_version: None },
    ComponentSpec { id: Gxx, key: "g++", name: "G++", description: "GNU C++ compiler.", executables: &["g++"], version_args: &["--version"], source: InstallSource::Apt(&["g++"]), requires: &[], pinned_version: None },
    ComponentSpec { id: Cmake, key: "cmake", name: "CMake", description: "Cross-platform build-system generator.", executables: &["cmake"], version_args: &["--version"], source: InstallSource::Apt(&["cmake"]), requires: &[], pinned_version: None },
    ComponentSpec { id: Ninja, key: "ninja", name: "Ninja", description: "Small, fast build system.", executables: &["ninja"], version_args: &["--version"], source: InstallSource::Apt(&["ninja-build"]), requires: &[], pinned_version: None },
    ComponentSpec { id: Java, key: "java", name: "Java", description: "Java runtime and development kit.", executables: &["java"], version_args: &["-version"], source: InstallSource::Apt(&["default-jdk"]), requires: &[], pinned_version: None },
    ComponentSpec { id: Gradle, key: "gradle", name: "Gradle", description: "JVM and Android build automation.", executables: &["gradle"], version_args: &["--version"], source: InstallSource::Apt(&["gradle"]), requires: &[Java], pinned_version: None },
    ComponentSpec { id: CodexCli, key: "codex", name: "Codex CLI", description: "OpenAI Codex command-line coding assistant.", executables: &["codex"], version_args: &["--version"], source: InstallSource::NpmGlobal("@openai/codex"), requires: &[Npm], pinned_version: None },
    ComponentSpec { id: GeminiCli, key: "gemini", name: "Gemini CLI", description: "Google Gemini command-line coding assistant.", executables: &["gemini"], version_args: &["--version"], source: InstallSource::NpmGlobal("@google/gemini-cli"), requires: &[Npm], pinned_version: None },
];

impl ComponentId {
    pub fn spec(self) -> &'static ComponentSpec {
        COMPONENTS.iter().find(|spec| spec.id == self).expect("every component has a spec")
    }

    pub fn from_key(key: &str) -> Option<Self> {
        COMPONENTS.iter().find(|spec| spec.key == key).map(|spec| spec.id)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Profile {
    Essential,
    Python,
    JavaScript,
    Rust,
    CCpp,
    Java,
    Android,
    AiAssistants,
    OfflineAi,
}

#[derive(Debug)]
pub struct ProfileSpec {
    pub id: Profile,
    pub key: &'static str,
    pub name: &'static str,
    pub description: &'static str,
    pub components: &'static [ComponentId],
    /// Parts of the profile that cannot be planned yet.
    pub limitation: Option<&'static str>,
}

pub const PROFILES: &[ProfileSpec] = &[
    ProfileSpec { id: Profile::Essential, key: "essential", name: "Essential development tools", description: "Version control and GitHub tooling.", components: &[Git, GitHubCli], limitation: None },
    ProfileSpec { id: Profile::Python, key: "python", name: "Python development", description: "Python interpreter and pip.", components: &[Python, Pip], limitation: None },
    ProfileSpec { id: Profile::JavaScript, key: "javascript", name: "JavaScript development", description: "Node.js with npm and pnpm.", components: &[NodeJs, Npm, Pnpm], limitation: None },
    ProfileSpec { id: Profile::Rust, key: "rust", name: "Rust development", description: "Rust compiler and Cargo.", components: &[Rust, Cargo], limitation: None },
    ProfileSpec { id: Profile::CCpp, key: "cpp", name: "C/C++ development", description: "GCC, G++, CMake and Ninja.", components: &[Gcc, Gxx, Cmake, Ninja], limitation: None },
    ProfileSpec { id: Profile::Java, key: "java", name: "Java development", description: "Java and Gradle.", components: &[Java, Gradle], limitation: None },
    ProfileSpec { id: Profile::Android, key: "android", name: "Android development", description: "Java and Gradle foundation for Android builds.", components: &[Java, Gradle], limitation: Some("The Android SDK, platform tools and emulator are not detected or planned yet; only the Java and Gradle foundation is covered.") },
    ProfileSpec { id: Profile::AiAssistants, key: "ai-assistants", name: "AI coding assistants", description: "Codex CLI and Gemini CLI.", components: &[CodexCli, GeminiCli], limitation: None },
    ProfileSpec { id: Profile::OfflineAi, key: "offline-ai", name: "Offline AI", description: "Local AI runtime and models.", components: &[], limitation: Some("No offline AI runtime or model catalogue is defined, so nothing can be planned.") },
];

impl Profile {
    pub fn spec(self) -> &'static ProfileSpec {
        PROFILES.iter().find(|spec| spec.id == self).expect("every profile has a spec")
    }

    pub fn from_key(key: &str) -> Option<Self> {
        PROFILES.iter().find(|spec| spec.key == key).map(|spec| spec.id)
    }
}

/// Extract the first dotted numeric version (at least two components) from tool output.
///
/// Only the numeric prefix is returned, so distribution suffixes and any untrusted
/// text in the output never reach the caller.
pub fn version_from_output(output: &str) -> Option<String> {
    let bounded = &output.as_bytes()[..output.len().min(MAX_REPORT_BYTES)];
    let text = String::from_utf8_lossy(bounded);
    text.split_whitespace().find_map(|token| {
        let token = token.trim_matches(|c: char| matches!(c, '"' | '\'' | '(' | ')' | ',' | ';' | 'v'));
        let numeric: String = token.chars().take_while(|c| c.is_ascii_digit() || *c == '.').collect();
        let numeric = numeric.trim_end_matches('.');
        let parts: Vec<&str> = numeric.split('.').collect();
        let valid = parts.len() >= 2
            && parts.iter().all(|part| !part.is_empty() && part.len() <= 9)
            && numeric.len() <= MAX_VERSION_CHARS;
        valid.then(|| numeric.to_owned())
    })
}

/// Operating-system facts parsed from `os-release` text and the build architecture.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OsInfo {
    pub id: String,
    pub id_like: Vec<String>,
    pub version_id: String,
    pub pretty_name: String,
    pub architecture: String,
}

impl OsInfo {
    pub fn from_os_release(text: &str, architecture: &str) -> Self {
        let mut info = Self {
            id: String::new(),
            id_like: Vec::new(),
            version_id: String::new(),
            pretty_name: String::new(),
            architecture: sanitize(architecture),
        };
        for line in text.lines().take(256) {
            let Some((key, value)) = line.split_once('=') else { continue };
            let value = sanitize(value.trim().trim_matches(|c| c == '"' || c == '\''));
            match key.trim() {
                "ID" => info.id = value.to_ascii_lowercase(),
                "ID_LIKE" => info.id_like = value.split_whitespace().map(str::to_ascii_lowercase).collect(),
                "VERSION_ID" => info.version_id = value,
                "PRETTY_NAME" => info.pretty_name = value,
                _ => {}
            }
        }
        info
    }

    pub fn is_debian_family(&self) -> bool {
        let family = |name: &str| name == "ubuntu" || name == "debian";
        family(&self.id) || self.id_like.iter().any(|name| family(name))
    }

    /// The first supported target: an Ubuntu/Debian-family system on x86-64.
    pub fn is_supported_target(&self) -> bool {
        self.is_debian_family() && self.architecture == "x86_64"
    }
}

fn sanitize(value: &str) -> String {
    value.chars().filter(|c| !c.is_control()).take(MAX_FIELD_CHARS).collect()
}

/// An observed tool state supplied by the caller.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ToolStatus {
    pub installed: bool,
    pub version: Option<String>,
}

/// Whether the detected version equals the repository-pinned version.
pub fn matches_pin(id: ComponentId, status: &ToolStatus) -> Option<bool> {
    let pin = id.spec().pinned_version?;
    if !status.installed {
        return None;
    }
    status.version.as_deref().map(|version| version == pin)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ItemState {
    AlreadyInstalled,
    Candidate,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlanItem {
    pub id: ComponentId,
    pub state: ItemState,
    pub reasons: Vec<String>,
    pub packages: Vec<&'static str>,
    pub requires_admin: bool,
    pub requires_internet: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UnavailableItem {
    pub name: String,
    pub reason: String,
}

/// A preview only. `execution_available` is always false: there is no installer.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Plan {
    pub items: Vec<PlanItem>,
    pub unavailable: Vec<UnavailableItem>,
    pub notes: Vec<String>,
    pub requires_admin: bool,
    pub requires_internet: bool,
    pub execution_available: bool,
}

pub fn build_plan(
    os: &OsInfo,
    status: &BTreeMap<ComponentId, ToolStatus>,
    components: &BTreeSet<ComponentId>,
    profiles: &BTreeSet<Profile>,
) -> Plan {
    let installed = |id: ComponentId| status.get(&id).is_some_and(|s| s.installed);
    let mut reasons: BTreeMap<ComponentId, Vec<String>> = BTreeMap::new();
    let mut unavailable = Vec::new();

    for id in components {
        reasons.entry(*id).or_default().push("Selected directly".to_owned());
    }
    for profile in profiles {
        let spec = profile.spec();
        for id in spec.components {
            reasons.entry(*id).or_default().push(format!("Profile: {}", spec.name));
        }
        if let Some(limitation) = spec.limitation {
            unavailable.push(UnavailableItem { name: spec.name.to_owned(), reason: limitation.to_owned() });
        }
    }

    // Missing prerequisites of missing components are planned too, transitively.
    let mut pending: Vec<ComponentId> = reasons.keys().copied().filter(|id| !installed(*id)).collect();
    while let Some(id) = pending.pop() {
        for required in id.spec().requires {
            if installed(*required) {
                continue;
            }
            let reason = format!("Required by {}", id.spec().name);
            let entry = reasons.entry(*required).or_default();
            if entry.is_empty() {
                pending.push(*required);
            }
            if !entry.contains(&reason) {
                entry.push(reason);
            }
        }
    }

    let supported = os.is_debian_family();
    let mut items = Vec::new();
    for (id, reasons) in reasons {
        let spec = id.spec();
        if installed(id) {
            items.push(PlanItem { id, state: ItemState::AlreadyInstalled, reasons, packages: Vec::new(), requires_admin: false, requires_internet: false });
            continue;
        }
        if !supported {
            unavailable.push(UnavailableItem {
                name: spec.name.to_owned(),
                reason: "Installation planning currently supports Ubuntu/Debian-family systems only.".to_owned(),
            });
            continue;
        }
        let (packages, requires_admin) = match spec.source {
            InstallSource::Apt(packages) => (packages.to_vec(), true),
            InstallSource::NpmGlobal(package) => (vec![package], false),
        };
        items.push(PlanItem { id, state: ItemState::Candidate, reasons, packages, requires_admin, requires_internet: true });
    }

    let candidates = || items.iter().filter(|item| item.state == ItemState::Candidate);
    let requires_admin = candidates().any(|item| item.requires_admin);
    let requires_internet = candidates().any(|item| item.requires_internet);
    let mut notes = vec![
        "Preview only: DEV-MAN has no installation engine yet, and nothing here was or will be installed.".to_owned(),
        "Offline availability is not verified: no local package repository or cache is checked.".to_owned(),
        "Package names follow Ubuntu conventions and are not checked against your package index.".to_owned(),
        "npm global installs require administrator access by default unless an unprivileged npm prefix is configured in ~/.npmrc.".to_owned(),
    ];
    if candidates().any(|item| !item.requires_admin) {
        notes.push("npm-based packages need administrator rights only if the npm global prefix is not user-writable; this is not checked.".to_owned());
    }
    if !supported {
        notes.push(format!("This system ({}) is not an Ubuntu/Debian-family system.", if os.pretty_name.is_empty() { "unknown" } else { &os.pretty_name }));
    }

    Plan { items, unavailable, notes, requires_admin, requires_internet, execution_available: false }
}
