#![forbid(unsafe_code)]

use devman_core::devtools::*;
use std::collections::{BTreeMap, BTreeSet};

fn ubuntu() -> OsInfo {
    OsInfo::from_os_release("ID=ubuntu\nID_LIKE=debian\nVERSION_ID=\"26.04\"\nPRETTY_NAME=\"Ubuntu 26.04.1 LTS\"\n", "x86_64")
}

fn status(installed: &[ComponentId]) -> BTreeMap<ComponentId, ToolStatus> {
    installed.iter().map(|id| (*id, ToolStatus { installed: true, version: Some("1.0".into()) })).collect()
}

#[test]
fn catalogue_covers_every_component_and_profile_once_without_cycles() {
    let keys: BTreeSet<_> = COMPONENTS.iter().map(|spec| spec.key).collect();
    assert_eq!(keys.len(), COMPONENTS.len());
    assert_eq!(COMPONENTS.len(), 17);
    for spec in COMPONENTS {
        assert_eq!(ComponentId::from_key(spec.key), Some(spec.id));
        assert_eq!(spec.id.spec().key, spec.key);
        assert!(!spec.executables.is_empty() && !spec.version_args.is_empty());
        // Every executable is a bare name: it can never be a path or option.
        assert!(spec.executables.iter().all(|name| !name.contains('/') && !name.starts_with('-')));
        let mut seen = BTreeSet::new();
        let mut stack: Vec<_> = spec.requires.to_vec();
        while let Some(id) = stack.pop() {
            assert_ne!(id, spec.id, "{} requires itself", spec.key);
            if seen.insert(id) {
                stack.extend(id.spec().requires);
            }
        }
    }
    for profile in PROFILES {
        assert_eq!(Profile::from_key(profile.key), Some(profile.id));
    }
    assert_eq!(PROFILES.len(), 9);
    assert_eq!(ComponentId::from_key("bash"), None);
    assert_eq!(Profile::from_key("../etc"), None);
}

#[test]
fn versions_are_extracted_from_real_tool_formats() {
    let cases = [
        ("git version 2.43.0\n", "2.43.0"),
        ("gh version 2.103.3 (2026-01-02)\nhttps://github.com/cli/cli/releases/tag/v2.103.3", "2.103.3"),
        ("Python 3.14.0", "3.14.0"),
        ("pip 24.0 from /usr/lib/python3/dist-packages/pip (python 3.14)", "24.0"),
        ("v22.22.1\n", "22.22.1"),
        ("rustc 1.93.1 (01f6ddf75 2026-02-11)", "1.93.1"),
        ("gcc (Ubuntu 15.2.0-4ubuntu4) 15.2.0\nCopyright (C) 2025", "15.2.0"),
        ("cmake version 3.31.6\n\nCMake suite maintained", "3.31.6"),
        ("1.12.1\n", "1.12.1"),
        ("openjdk version \"21.0.5\" 2024-10-15\nOpenJDK Runtime", "21.0.5"),
        ("java version \"1.8.0_392\"", "1.8.0"),
        ("\n------------\nGradle 8.14\n------------\n", "8.14"),
        ("codex-cli 0.5.1", "0.5.1"),
    ];
    for (output, expected) in cases {
        assert_eq!(version_from_output(output).as_deref(), Some(expected), "{output:?}");
    }
}

#[test]
fn untrusted_or_malformed_output_never_yields_text_beyond_digits_and_dots() {
    for output in ["", "command not found", "2024-10-15", "1", "1..2", "version \u{1b}[31m1.2.3", ".1.2"] {
        let version = version_from_output(output);
        assert!(version.as_deref().is_none_or(|v| v.chars().all(|c| c.is_ascii_digit() || c == '.')), "{output:?}");
    }
    assert_eq!(version_from_output("2024-10-15"), None);
    assert_eq!(version_from_output(&"9".repeat(100_000)), None);
    assert_eq!(version_from_output(&format!("{} 1.2.3", "x".repeat(100_000))), None);
}

#[test]
fn os_release_is_parsed_and_bounded() {
    let os = ubuntu();
    assert_eq!((os.id.as_str(), os.version_id.as_str(), os.pretty_name.as_str()), ("ubuntu", "26.04", "Ubuntu 26.04.1 LTS"));
    assert!(os.is_debian_family() && os.is_supported_target());

    let derivative = OsInfo::from_os_release("ID=linuxmint\nID_LIKE=\"ubuntu debian\"", "x86_64");
    assert!(derivative.is_debian_family());
    assert!(!OsInfo::from_os_release("ID=ubuntu", "aarch64").is_supported_target());
    assert!(!OsInfo::from_os_release("ID=fedora\nID_LIKE=\"rhel\"", "x86_64").is_debian_family());

    let hostile = OsInfo::from_os_release(&format!("PRETTY_NAME=\"a\u{1b}[2Jb{}\"", "z".repeat(10_000)), "x86_64");
    assert!(hostile.pretty_name.len() <= 128 && !hostile.pretty_name.contains('\u{1b}'));
    assert_eq!(OsInfo::from_os_release("", "x86_64").id, "");
}

#[test]
fn pin_comparison_reports_only_pinned_installed_tools() {
    let good = ToolStatus { installed: true, version: Some("22.22.1".into()) };
    let old = ToolStatus { installed: true, version: Some("20.0.0".into()) };
    let unknown = ToolStatus { installed: true, version: None };
    let missing = ToolStatus { installed: false, version: None };
    assert_eq!(matches_pin(ComponentId::NodeJs, &good), Some(true));
    assert_eq!(matches_pin(ComponentId::NodeJs, &old), Some(false));
    assert_eq!(matches_pin(ComponentId::NodeJs, &unknown), None);
    assert_eq!(matches_pin(ComponentId::NodeJs, &missing), None);
    assert_eq!(matches_pin(ComponentId::Git, &good), None);
}

#[test]
fn plan_separates_installed_from_candidates_and_adds_missing_prerequisites() {
    let installed = status(&[ComponentId::Git, ComponentId::Python]);
    let components = BTreeSet::from([ComponentId::Git, ComponentId::Pnpm]);
    let plan = build_plan(&ubuntu(), &installed, &components, &BTreeSet::new());

    let by_id: BTreeMap<_, _> = plan.items.iter().map(|item| (item.id, item)).collect();
    assert_eq!(by_id[&ComponentId::Git].state, ItemState::AlreadyInstalled);
    assert!(!by_id.contains_key(&ComponentId::Python), "unrequested installed tools stay out of the plan");
    assert_eq!(by_id[&ComponentId::Pnpm].state, ItemState::Candidate);
    assert_eq!(by_id[&ComponentId::Npm].state, ItemState::Candidate);
    assert_eq!(by_id[&ComponentId::NodeJs].state, ItemState::Candidate);
    assert_eq!(by_id[&ComponentId::Npm].reasons, ["Required by pnpm"]);
    assert_eq!(by_id[&ComponentId::NodeJs].reasons, ["Required by npm"]);
    assert_eq!(by_id[&ComponentId::NodeJs].packages, ["nodejs"]);
    assert!(by_id[&ComponentId::NodeJs].requires_admin && !by_id[&ComponentId::Pnpm].requires_admin);
    assert!(plan.requires_admin && plan.requires_internet);
    assert!(!plan.execution_available);
}

#[test]
fn installed_dependents_need_no_prerequisites_and_nothing_needs_internet() {
    let installed = status(&[ComponentId::Git, ComponentId::GitHubCli, ComponentId::CodexCli]);
    let plan = build_plan(&ubuntu(), &installed, &BTreeSet::from([ComponentId::CodexCli]), &BTreeSet::from([Profile::Essential]));
    assert!(plan.items.iter().all(|item| item.state == ItemState::AlreadyInstalled));
    assert_eq!(plan.items.len(), 3);
    assert!(!plan.requires_admin && !plan.requires_internet && plan.unavailable.is_empty());
}

#[test]
fn profiles_merge_reasons_and_report_unavailable_parts() {
    let profiles = BTreeSet::from([Profile::Java, Profile::Android, Profile::OfflineAi]);
    let plan = build_plan(&ubuntu(), &status(&[]), &BTreeSet::new(), &profiles);
    let java = plan.items.iter().find(|item| item.id == ComponentId::Java).unwrap();
    assert_eq!(java.reasons, ["Profile: Java development", "Profile: Android development", "Required by Gradle"]);
    assert_eq!(plan.items.len(), 2);
    let names: Vec<_> = plan.unavailable.iter().map(|item| item.name.as_str()).collect();
    assert_eq!(names, ["Android development", "Offline AI"]);
}

#[test]
fn unsupported_systems_get_no_install_candidates() {
    let fedora = OsInfo::from_os_release("ID=fedora\nPRETTY_NAME=\"Fedora\"", "x86_64");
    let plan = build_plan(&fedora, &status(&[ComponentId::Git]), &BTreeSet::from([ComponentId::Git, ComponentId::Cmake]), &BTreeSet::new());
    assert_eq!(plan.items.len(), 1);
    assert_eq!(plan.items[0].state, ItemState::AlreadyInstalled);
    assert_eq!(plan.unavailable.len(), 1);
    assert!(!plan.requires_admin && !plan.requires_internet);
}

#[test]
fn plan_never_promises_offline_availability_or_execution() {
    let plan = build_plan(&ubuntu(), &status(&[]), &BTreeSet::from([ComponentId::Cmake]), &BTreeSet::new());
    assert!(!plan.execution_available);
    assert!(plan.notes.iter().any(|note| note.contains("Preview only")));
    assert!(plan.notes.iter().any(|note| note.contains("Offline availability is not verified")));
}
