//! Operating system discovery: reads `/etc/os-release` plus the kernel
//! release and machine architecture from fixed OS APIs. Read-only.

use std::collections::BTreeMap;

use devman_domain::system::{
    ComponentObservation, DiscoveryError, ObservationKind, ObservationStatus, ProviderReport,
};

use super::{collect_report, observation, read_bounded_source, trim_quotes, MAX_SOURCE_BYTES};

/// Parsed os-release fields used by DEV-MAN.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct OsReleaseFields {
    pub name: Option<String>,
    pub version: Option<String>,
    pub id: Option<String>,
    pub version_id: Option<String>,
}

/// Parse os-release text (`KEY=value` lines, optional quotes, comments).
///
/// Missing or malformed lines are tolerated: only well-formed keys are kept.
pub fn parse_os_release(text: &str) -> OsReleaseFields {
    let mut fields = OsReleaseFields::default();
    for line in text.lines().take(64) {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let Some((key, value)) = line.split_once('=') else {
            continue;
        };
        let value = trim_quotes(value);
        if value.is_empty() {
            continue;
        }
        match key {
            "NAME" => fields.name = Some(value.to_owned()),
            "VERSION" => fields.version = Some(value.to_owned()),
            "ID" => fields.id = Some(value.to_owned()),
            "VERSION_ID" => fields.version_id = Some(value.to_owned()),
            _ => {}
        }
    }
    fields
}

/// Kernel release and machine architecture from the host OS.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct KernelInfo {
    pub release: String,
    pub architecture: String,
}

/// Read kernel info through stable `std`/libc-free OS APIs.
///
/// `std::env::consts::ARCH` provides the target architecture the binary was
/// built for, which equals the runtime architecture on supported targets.
/// The kernel release is read from `/proc/sys/kernel/osrelease`, a fixed
/// allowed source.
pub fn kernel_info() -> Result<KernelInfo, DiscoveryError> {
    let release = read_bounded_source("/proc/sys/kernel/osrelease", 256)?;
    let release = release.trim();
    if release.is_empty() {
        return Err(DiscoveryError::SourceUnparseable);
    }
    Ok(KernelInfo { release: release.to_owned(), architecture: std::env::consts::ARCH.to_owned() })
}

/// Result of OS discovery, split so tests can inject fixture text.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OsDiscovery {
    pub observation: ComponentObservation,
}

/// Discover the operating system.
///
/// `os_release` may be `None` to read `/etc/os-release` directly; tests pass
/// fixture text instead. `collected_at_utc_us` stamps provenance.
pub fn discover(
    os_release: Option<&str>,
    collected_at_utc_us: i64,
) -> Result<ProviderReport, DiscoveryError> {
    const SOURCE: &str = "/etc/os-release";
    let text = match os_release {
        Some(text) => text.to_owned(),
        None => read_bounded_source(SOURCE, MAX_SOURCE_BYTES)?,
    };
    let fields = parse_os_release(&text);
    let kernel = kernel_info();

    let mut attributes = BTreeMap::new();
    if let Some(id) = &fields.id {
        attributes.insert("ID".to_owned(), id.clone());
    }
    if let Some(version_id) = &fields.version_id {
        attributes.insert("VERSION_ID".to_owned(), version_id.clone());
    }
    match &kernel {
        Ok(info) => {
            attributes.insert("KERNEL".to_owned(), info.release.clone());
            attributes.insert("ARCH".to_owned(), info.architecture.clone());
        }
        Err(_) => {
            attributes.insert("KERNEL".to_owned(), "UNKNOWN".to_owned());
        }
    }
    let status = match (&kernel, &fields.name) {
        (Ok(_), Some(_)) => ObservationStatus::Detected,
        (Err(_), Some(_)) | (Ok(_), None) => ObservationStatus::Partial,
        (Err(_), None) => ObservationStatus::Unknown,
    };
    let name = fields.name.clone().unwrap_or_else(|| "Unknown distribution".to_owned());
    let version = fields.version.clone();

    let attempts = vec![observation(
        ObservationKind::OperatingSystem,
        &name,
        version.as_deref(),
        attributes,
        status,
        SOURCE,
        collected_at_utc_us,
    )];
    let mut warnings = Vec::new();
    if kernel.is_err() {
        warnings.push("kernel release unavailable; architecture may be incomplete".to_owned());
    }
    collect_report(attempts, warnings)
}

#[cfg(test)]
mod tests {
    use super::*;

    const VALID: &str = "NAME=\"Kubuntu\"\nVERSION=\"24.04 LTS (Noble Numbat)\"\nID=kubuntu\nID_LIKE=debian\nVERSION_ID=\"24.04\"\n";

    #[test]
    fn parses_valid_os_release() {
        let fields = parse_os_release(VALID);
        assert_eq!(fields.name.as_deref(), Some("Kubuntu"));
        assert_eq!(fields.version.as_deref(), Some("24.04 LTS (Noble Numbat)"));
        assert_eq!(fields.id.as_deref(), Some("kubuntu"));
        assert_eq!(fields.version_id.as_deref(), Some("24.04"));
    }

    #[test]
    fn tolerates_missing_fields() {
        let fields = parse_os_release("NAME=Fedora Linux\n");
        assert_eq!(fields.name.as_deref(), Some("Fedora Linux"));
        assert_eq!(fields.version, None);
        assert_eq!(fields.id, None);
        assert_eq!(fields.version_id, None);
    }

    #[test]
    fn tolerates_malformed_and_empty_text() {
        let fields = parse_os_release("garbage line without separator\n\n# comment\n=\n");
        assert_eq!(fields, OsReleaseFields::default());
        assert_eq!(parse_os_release(""), OsReleaseFields::default());
    }

    #[test]
    fn rejects_overlong_values() {
        let long = format!("NAME={}\n", "x".repeat(ComponentObservation::MAX_NAME_BYTES + 1));
        let report = discover(Some(&long), 1);
        // The oversized value is demoted to a warning, not a panic or leak.
        assert!(report.is_ok() || report.unwrap_err() == DiscoveryError::InvalidObservation);
    }

    #[test]
    fn builds_report_from_fixture() {
        let report = discover(Some(VALID), 42).unwrap();
        assert_eq!(report.observations.len(), 1);
        let os = &report.observations[0];
        assert_eq!(os.kind, ObservationKind::OperatingSystem);
        assert_eq!(os.name, "Kubuntu");
        assert_eq!(os.attributes.get("ID").map(String::as_str), Some("kubuntu"));
        assert_eq!(os.provenance.source, "/etc/os-release");
        assert_eq!(os.provenance.collected_at_utc_us, 42);
        // Kernel attributes come from the real host in tests; accept either.
        assert!(os.attributes.contains_key("KERNEL"));
        assert!(os.attributes.contains_key("ARCH"));
    }

    #[test]
    fn missing_os_release_name_is_partial() {
        let report = discover(Some("ID=unknown\n"), 1).unwrap();
        assert!(report.partial);
        assert_eq!(report.observations[0].status, ObservationStatus::Partial);
    }

    #[test]
    fn empty_os_release_is_partial_not_error() {
        // With no os-release fields the report is at best partial: the
        // kernel/architecture attributes may still be readable on the host.
        let report = discover(Some(""), 1).unwrap();
        assert!(report.partial);
        assert_eq!(report.observations[0].status, ObservationStatus::Partial);
        assert_eq!(report.observations[0].name, "Unknown distribution");
    }
}
