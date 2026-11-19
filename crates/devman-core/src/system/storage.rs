//! Storage discovery: minimal, privacy-preserving metadata from `/sys/block`.
//!
//! Returns per-device capacity and rotary (spinning disk) classification
//! only. Serial numbers, WWIDs, and sensitive identifiers are never read.
//! Mount paths are not collected. Devices whose size cannot be determined
//! are reported as UNKNOWN rather than guessed.

use std::collections::BTreeMap;

use devman_domain::system::{
    DiscoveryError, ObservationKind, ObservationStatus, ProviderReport,
};

use super::{collect_report, observation, read_bounded_source, MAX_SYSFS_BYTES};

/// One physical storage device's minimal metadata.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StorageDevice {
    /// Kernel device name only, e.g. `sda` (no path, no serial).
    pub name: String,
    /// Capacity in 512-byte sectors as exported by sysfs.
    pub size_sectors: Option<u64>,
    /// `true` for rotational media, `false` for SSD/NVMe, `None` if unknown.
    pub rotational: Option<bool>,
}

/// Parse a sysfs sector count; the kernel writes a plain decimal number.
fn parse_size(text: &str) -> Option<u64> {
    let text = text.trim();
    if text.is_empty() || !text.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    text.parse().ok()
}

/// Parse a rotational flag; anything else is unknown.
fn parse_rotational(text: &str) -> Option<bool> {
    match text.trim() {
        "0" => Some(false),
        "1" => Some(true),
        _ => None,
    }
}

/// Discover physical storage devices.
///
/// `block_root` defaults to `/sys/block`; tests inject a fixture directory.
/// Devices whose size cannot be read are reported UNKNOWN, not guessed.
pub fn discover(
    block_root: Option<&str>,
    collected_at_utc_us: i64,
) -> Result<ProviderReport, DiscoveryError> {
    const SOURCE: &str = "/sys/block";
    let root = block_root.unwrap_or(SOURCE);
    let entries = std::fs::read_dir(root).map_err(|_| DiscoveryError::SourceUnavailable)?;

    let mut attempts = Vec::new();
    let mut warnings = Vec::new();
    let mut count = 0usize;
    for entry in entries.take(64) {
        let entry = match entry {
            Ok(entry) => entry,
            Err(_) => {
                warnings.push("one block device entry was unreadable".to_owned());
                continue;
            }
        };
        count += 1;
        if count > 32 {
            warnings.push("additional block devices were not enumerated".to_owned());
            break;
        }
        let name = entry.file_name().to_string_lossy().to_string();
        // Skip virtual devices that are not physical storage.
        if name.starts_with("loop") || name.starts_with("ram") || name.starts_with("zram") {
            continue;
        }
        let device_dir = entry.path();
        let size = read_bounded_source(
            &device_dir.join("size").to_string_lossy(),
            MAX_SYSFS_BYTES,
        )
        .ok()
        .and_then(|text| parse_size(&text));
        let rotational = read_bounded_source(
            &device_dir.join("queue/rotational").to_string_lossy(),
            MAX_SYSFS_BYTES,
        )
        .ok()
        .and_then(|text| parse_rotational(&text));

        let status = if size.is_some() && rotational.is_some() {
            ObservationStatus::Detected
        } else if size.is_some() || rotational.is_some() {
            ObservationStatus::Partial
        } else {
            ObservationStatus::Unknown
        };
        let mut attributes = BTreeMap::new();
        if let Some(size) = size {
            attributes.insert("SIZE_SECTORS".to_owned(), size.to_string());
        }
        if let Some(rotational) = rotational {
            attributes.insert("ROTATIONAL".to_owned(), if rotational { "1" } else { "0" }.to_owned());
        } else {
            attributes.insert("MEDIA_TYPE".to_owned(), "UNKNOWN".to_owned());
        }
        attempts.push(observation(
            ObservationKind::Storage,
            &name,
            None,
            attributes,
            status,
            SOURCE,
            collected_at_utc_us,
        ));
    }
    if attempts.is_empty() && warnings.is_empty() {
        return Err(DiscoveryError::SourceUnparseable);
    }
    collect_report(attempts, warnings)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn fixture_device(root: &std::path::Path, name: &str, size: &str, rotational: Option<&str>) {
        let dir = root.join(name);
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("size"), size).unwrap();
        if let Some(rot) = rotational {
            fs::create_dir_all(dir.join("queue")).unwrap();
            fs::write(dir.join("queue/rotational"), rot).unwrap();
        }
    }

    #[test]
    fn parses_valid_size_and_rotational() {
        assert_eq!(parse_size("  488397168 \n"), Some(488_397_168));
        assert_eq!(parse_rotational("0"), Some(false));
        assert_eq!(parse_rotational("1"), Some(true));
    }

    #[test]
    fn rejects_malformed_size_and_rotational() {
        assert_eq!(parse_size("garbage"), None);
        assert_eq!(parse_size(""), None);
        assert_eq!(parse_rotational("2"), None);
        assert_eq!(parse_rotational(""), None);
    }

    #[test]
    fn discover_reports_devices_from_fixture() {
        let root = std::env::temp_dir().join(format!("devman-storage-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fixture_device(&root, "sda", "488397168\n", Some("1"));
        fixture_device(&root, "nvme0n1", "1000215216\n", Some("0"));
        // A virtual loop device must be skipped entirely.
        fixture_device(&root, "loop0", "1024\n", Some("0"));

        let report = discover(Some(root.to_str().unwrap()), 5).unwrap();
        assert!(!report.partial);
        assert_eq!(report.observations.len(), 2);
        let sda = report.observations.iter().find(|o| o.name == "sda").unwrap();
        assert_eq!(sda.attributes.get("ROTATIONAL").map(String::as_str), Some("1"));
        assert_eq!(sda.provenance.source, "/sys/block");
        assert!(report.observations.iter().all(|o| o.name != "loop0"));
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn unknown_device_metadata_is_reported_unknown() {
        let root = std::env::temp_dir().join(format!("devman-storage-test2-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fixture_device(&root, "sdb", "not-a-number\n", None);

        let report = discover(Some(root.to_str().unwrap()), 1).unwrap();
        let sdb = &report.observations[0];
        assert_eq!(sdb.status, ObservationStatus::Unknown);
        assert_eq!(sdb.attributes.get("MEDIA_TYPE").map(String::as_str), Some("UNKNOWN"));
        assert!(!sdb.attributes.contains_key("SIZE_SECTORS"));
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn empty_block_root_is_an_error() {
        let root = std::env::temp_dir().join(format!("devman-storage-test3-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).unwrap();
        assert_eq!(
            discover(Some(root.to_str().unwrap()), 1),
            Err(DiscoveryError::SourceUnparseable)
        );
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn missing_block_root_is_source_unavailable() {
        assert_eq!(
            discover(Some("/nonexistent/devman-block-root"), 1),
            Err(DiscoveryError::SourceUnavailable)
        );
    }
}
