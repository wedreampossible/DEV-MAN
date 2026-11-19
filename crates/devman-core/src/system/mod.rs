#![forbid(unsafe_code)]

//! Read-only Linux system discovery providers for DEV-MAN System Intelligence.
//!
//! Every provider reads only fixed, allowed system-information sources,
//! bounds the amount of data it reads, and reports partial results with
//! warnings instead of guessing. No external commands, network access, or
//! writes are performed. Observed hardware is reported as detected, never as
//! verified or capability-compatible.

pub mod memory;
pub mod os;
pub mod processor;
pub mod storage;

/// GPU discovery via `/sys/class/drm`; not yet wired to the desktop IPC
/// surface (desktop integration requires separate review).
pub mod gpu;

use std::collections::BTreeMap;

use devman_domain::system::{
    ComponentObservation, DiscoveryError, ObservationKind, ObservationStatus, Provenance,
    ProviderReport,
};

/// Maximum bytes read from any single source file.
pub const MAX_SOURCE_BYTES: u64 = 256 * 1024;

/// Maximum readable size for bounded kernel attributes (single sysfs files).
pub const MAX_SYSFS_BYTES: u64 = 4 * 1024;

/// Read a small, fixed system-information source into a bounded string.
///
/// Callers pass fixed provider-owned paths (or injected fixture text in
/// tests); paths are never user-controlled.
pub fn read_bounded_source(path: &str, max_bytes: u64) -> Result<String, DiscoveryError> {
    let contents = std::fs::read(path).map_err(|_| DiscoveryError::SourceUnavailable)?;
    if contents.len() as u64 > max_bytes {
        return Err(DiscoveryError::SourceUnparseable);
    }
    String::from_utf8(contents).map_err(|_| DiscoveryError::SourceUnparseable)
}

/// Collect attempted observations into a provider report, demoting malformed
/// entries into warnings rather than failing the whole provider.
pub(crate) fn collect_report(
    attempts: Vec<Result<ComponentObservation, DiscoveryError>>,
    warnings: Vec<String>,
) -> Result<ProviderReport, DiscoveryError> {
    let mut observations = Vec::new();
    let mut warnings = warnings;
    for attempt in attempts {
        match attempt {
            Ok(observation) => observations.push(observation),
            Err(_) => warnings.push("one observation was skipped: unparseable".to_owned()),
        }
    }
    ProviderReport::new(observations, warnings)
}

/// Trim surrounding quotes from an os-release style value.
pub(crate) fn trim_quotes(value: &str) -> &str {
    let value = value.trim();
    value
        .strip_prefix('"')
        .and_then(|v| v.strip_suffix('"'))
        .unwrap_or(value)
}

/// Build a keyed attribute map from parsed pairs, keeping only listed keys.
#[allow(dead_code)]
pub(crate) fn pick_attributes<'a>(
    pairs: &[(&'a str, &'a str)],
    keys: &[&str],
) -> BTreeMap<String, String> {
    let mut map = BTreeMap::new();
    for (key, value) in pairs {
        if keys.contains(key) && !value.is_empty() {
            map.insert((*key).to_owned(), (*value).to_owned());
        }
    }
    map
}

/// Construct an observation with standard provenance and status handling.
pub(crate) fn observation(
    kind: ObservationKind,
    name: &str,
    version: Option<&str>,
    attributes: BTreeMap<String, String>,
    status: ObservationStatus,
    source: &str,
    collected_at_utc_us: i64,
) -> Result<ComponentObservation, DiscoveryError> {
    let provenance = Provenance::parse(source, collected_at_utc_us)?;
    ComponentObservation::parse(kind, name, version, attributes, status, provenance)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn trim_quotes_strips_matching_quotes() {
        assert_eq!(trim_quotes("\"Ubuntu\""), "Ubuntu");
        assert_eq!(trim_quotes("Ubuntu"), "Ubuntu");
        assert_eq!(trim_quotes("\"Ubuntu"), "\"Ubuntu");
    }

    #[test]
    fn pick_attributes_keeps_only_requested_keys() {
        let pairs = vec![("NAME", "Fedora"), ("ID", "fedora"), ("UNRELATED", "x")];
        let map = pick_attributes(&pairs, &["NAME", "ID"]);
        assert_eq!(map.get("NAME").map(String::as_str), Some("Fedora"));
        assert_eq!(map.get("ID").map(String::as_str), Some("fedora"));
        assert!(!map.contains_key("UNRELATED"));
    }

    #[test]
    fn collect_report_demotes_bad_observations() {
        let good = observation(
            ObservationKind::Memory,
            "RAM",
            None,
            BTreeMap::new(),
            ObservationStatus::Detected,
            "/proc/meminfo",
            1,
        );
        let bad: Result<ComponentObservation, DiscoveryError> =
            Err(DiscoveryError::SourceUnparseable);
        let report = collect_report(vec![good, bad], Vec::new()).unwrap();
        assert_eq!(report.observations.len(), 1);
        assert_eq!(report.warnings.len(), 1);
        assert!(report.partial);
    }
}
