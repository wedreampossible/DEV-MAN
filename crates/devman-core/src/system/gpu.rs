//! GPU discovery: read-only metadata from `/sys/class/drm`.
//!
//! Enumerates DRM card devices and reads a small allowlist of sysfs
//! attributes (vendor/device IDs, PCI class, active driver, module version).
//! Manufacturer and model names are derived only from well-known PCI vendor
//! IDs; device IDs are reported numerically and never guessed into marketing
//! names. Driver versions are read from the bound driver's module only where
//! the kernel exports one. Serial numbers, subsystem identities, PCI slot
//! addresses, and other machine-specific identifiers are never collected.
//! No capabilities (CUDA, Vulkan, OpenGL, encoding) are asserted.

use std::collections::BTreeMap;

use devman_domain::system::{
    DiscoveryError, ObservationKind, ObservationStatus, ProviderReport,
};

use super::{collect_report, observation, read_bounded_source, MAX_SYSFS_BYTES};

/// Well-known PCI vendor IDs to manufacturer names. Device IDs are never
/// mapped to model names: that would be guessing without validation.
pub fn manufacturer(vendor_id: &str) -> Option<&'static str> {
    match vendor_id {
        "0x8086" | "8086" => Some("Intel"),
        "0x10de" | "10de" => Some("NVIDIA"),
        "0x1002" | "0x1022" | "1002" | "1022" => Some("AMD"),
        _ => None,
    }
}

/// Read one small sysfs attribute, returning a trimmed bounded value.
fn attribute(device_dir: &std::path::Path, file: &str) -> Option<String> {
    read_bounded_source(&device_dir.join(file).to_string_lossy(), MAX_SYSFS_BYTES)
        .ok()
        .map(|text| text.trim().to_owned())
        .filter(|value| !value.is_empty() && value.len() <= 64)
}

/// One discovered GPU adapter.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GpuDevice {
    /// DRM card name only, e.g. `card1` (no path, no slot address).
    pub name: String,
    pub vendor_id: Option<String>,
    pub device_id: Option<String>,
    pub pci_class: Option<String>,
    pub driver: Option<String>,
    pub driver_version: Option<String>,
}

/// Enumerate DRM card directories under a DRM class root.
///
/// `drm_root` defaults to `/sys/class/drm`; tests inject a fixture directory.
/// Symlinked entries (the normal sysfs layout) are resolved read-only by the
/// kernel through the joined paths; no metadata beyond the fixed allowlist is
/// read, and unreadable or malformed entries are skipped into warnings.
pub fn discover(
    drm_root: Option<&str>,
    collected_at_utc_us: i64,
) -> Result<ProviderReport, DiscoveryError> {
    const SOURCE: &str = "/sys/class/drm";
    let root = drm_root.unwrap_or(SOURCE);
    let entries = std::fs::read_dir(root).map_err(|_| DiscoveryError::SourceUnavailable)?;

    let mut attempts = Vec::new();
    let mut warnings = Vec::new();
    let mut count = 0usize;
    for entry in entries.take(64) {
        let entry = match entry {
            Ok(entry) => entry,
            Err(_) => {
                warnings.push("one drm entry was unreadable".to_owned());
                continue;
            }
        };
        let name = entry.file_name().to_string_lossy().to_string();
        // Only top-level card nodes; connectors and render nodes are skipped.
        if !name
            .strip_prefix("card")
            .is_some_and(|suffix| !suffix.is_empty() && suffix.bytes().all(|b| b.is_ascii_digit()))
        {
            continue;
        }
        count += 1;
        if count > 16 {
            warnings.push("additional drm cards were not enumerated".to_owned());
            break;
        }
        let device_dir = entry.path().join("device");
        let vendor_id = attribute(&device_dir, "vendor");
        let device_id = attribute(&device_dir, "device");
        let pci_class = attribute(&device_dir, "class");
        let driver = read_bounded_source(
            &device_dir.join("uevent").to_string_lossy(),
            MAX_SYSFS_BYTES,
        )
        .ok()
        .and_then(|text| driver_from_uevent(&text));
        let driver_version = driver.as_ref().and_then(|_| {
            attribute(&device_dir.join("driver").join("module"), "version")
        });

        let manufacturer = vendor_id.as_deref().and_then(manufacturer);
        let known_vendor = manufacturer.is_some();
        let identity_read = vendor_id.as_deref().is_some_and(|value| {
            !value.bytes().any(|byte| byte.is_ascii_control())
        }) && device_id.is_some();
        let version_read = driver_version.is_some();
        let status = match (identity_read, known_vendor, driver.as_ref(), version_read) {
            (true, true, Some(_), true) => ObservationStatus::Detected,
            (true, true, Some(_), false) | (true, false, Some(_), _) => {
                ObservationStatus::Partial
            }
            (true, _, None, _) => ObservationStatus::Partial,
            (false, _, _, _) => ObservationStatus::Unknown,
        };

        let mut attributes = BTreeMap::new();
        if let Some(vendor) = vendor_id.filter(|value| {
            !value.bytes().any(|byte| byte.is_ascii_control())
        }) {
            attributes.insert("VENDOR_ID".to_owned(), vendor.clone());
        }
        if let Some(device) = &device_id {
            attributes.insert("DEVICE_ID".to_owned(), device.clone());
        }
        if let Some(class) = &pci_class {
            attributes.insert("PCI_CLASS".to_owned(), class.clone());
        }
        if let Some(manufacturer) = manufacturer {
            attributes.insert("MANUFACTURER".to_owned(), manufacturer.to_owned());
        }
        if let Some(driver) = &driver {
            attributes.insert("DRIVER".to_owned(), driver.clone());
        }
        if let Some(version) = &driver_version {
            attributes.insert("DRIVER_VERSION".to_owned(), version.clone());
        }
        let display_name = manufacturer
            .map(str::to_owned)
            .unwrap_or_else(|| "Unidentified GPU".to_owned());

        attempts.push(observation(
            ObservationKind::Graphics,
            &display_name,
            None,
            attributes,
            status,
            SOURCE,
            collected_at_utc_us,
        ));
    }
    if attempts.is_empty() && warnings.is_empty() {
        return Err(DiscoveryError::SourceUnavailable);
    }
    collect_report(attempts, warnings)
}

/// Extract the `DRIVER=` value from a uevent file body.
pub fn driver_from_uevent(text: &str) -> Option<String> {
    text.lines()
        .filter_map(|line| line.strip_prefix("DRIVER="))
        .next()
        .map(str::trim)
        .filter(|value| !value.is_empty() && value.len() <= 64)
        .map(str::to_owned)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn fixture_card(
        root: &std::path::Path,
        name: &str,
        vendor: Option<&str>,
        device: Option<&str>,
        class: Option<&str>,
        uevent: Option<&str>,
        driver_version: Option<&str>,
    ) {
        let card = root.join(name);
        fs::create_dir_all(&card).unwrap();
        let device_dir = card.join("device");
        fs::create_dir_all(&device_dir).unwrap();
        if let Some(vendor) = vendor {
            fs::write(device_dir.join("vendor"), vendor).unwrap();
        }
        if let Some(device) = device {
            fs::write(device_dir.join("device"), device).unwrap();
        }
        if let Some(class) = class {
            fs::write(device_dir.join("class"), class).unwrap();
        }
        if let Some(uevent) = uevent {
            fs::write(device_dir.join("uevent"), uevent).unwrap();
        }
        if let Some(version) = driver_version {
            let module = device_dir.join("driver").join("module");
            fs::create_dir_all(&module).unwrap();
            fs::write(module.join("version"), version).unwrap();
        }
    }

    const NVIDIA_UEVENT: &str = "DRIVER=nvidia\nPCI_CLASS=30000\nPCI_ID=10DE:24A0\nMODALIAS=pci:v000010DEd000024A0\n";
    const AMD_UEVENT: &str = "DRIVER=amdgpu\nPCI_ID=1002:73BF\n";

    #[test]
    fn parses_uevent_driver() {
        assert_eq!(driver_from_uevent(NVIDIA_UEVENT).as_deref(), Some("nvidia"));
        assert_eq!(driver_from_uevent(AMD_UEVENT).as_deref(), Some("amdgpu"));
        assert_eq!(driver_from_uevent("PCI_ID=10DE:24A0\n"), None);
        assert_eq!(driver_from_uevent("DRIVER=\n"), None);
        assert_eq!(driver_from_uevent(""), None);
    }

    #[test]
    fn maps_known_vendors_only() {
        assert_eq!(manufacturer("0x8086"), Some("Intel"));
        assert_eq!(manufacturer("0x10de"), Some("NVIDIA"));
        assert_eq!(manufacturer("0x1002"), Some("AMD"));
        assert_eq!(manufacturer("0x1022"), Some("AMD"));
        assert_eq!(manufacturer("0x1234"), None);
        assert_eq!(manufacturer(""), None);
    }

    #[test]
    fn discovers_nvidia_intel_hybrid_graphics() {
        let root = std::env::temp_dir().join(format!("devman-gpu-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fixture_card(&root, "card1", Some("0x8086"), Some("0x46a6"), Some("0x030000"),
            Some("DRIVER=i915\nPCI_ID=8086:46A6\n"), None);
        fixture_card(&root, "card2", Some("0x10de"), Some("0x24a0"), Some("0x030000"),
            Some(NVIDIA_UEVENT), Some("595.99.02\n"));
        // Connector and render nodes must be skipped.
        fs::create_dir_all(root.join("card1-DP-1")).unwrap();
        fs::create_dir_all(root.join("renderD128")).unwrap();

        let report = discover(Some(root.to_str().unwrap()), 9).unwrap();
        assert_eq!(report.observations.len(), 2);
        let intel = report.observations.iter().find(|o| o.name == "Intel").unwrap();
        assert_eq!(intel.attributes.get("DRIVER").map(String::as_str), Some("i915"));
        // Vendor alone never proves integrated/dedicated, so no hint is emitted.
        assert!(!intel.attributes.contains_key("INTEGRATION"));
        assert_eq!(intel.status, ObservationStatus::Partial); // i915 exports no module version
        let nvidia = report.observations.iter().find(|o| o.name == "NVIDIA").unwrap();
        assert_eq!(nvidia.attributes.get("DRIVER_VERSION").map(String::as_str), Some("595.99.02"));
        assert_eq!(nvidia.status, ObservationStatus::Detected);
        assert_eq!(nvidia.provenance.source, "/sys/class/drm");
        assert!(report.observations.iter().all(|o| !o.name.contains("DP")));
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn amd_device_ids_are_reported_without_model_guessing() {
        let root = std::env::temp_dir().join(format!("devman-gpu-test2-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fixture_card(&root, "card0", Some("0x1002"), Some("0x73bf"), Some("0x030000"),
            Some(AMD_UEVENT), None);

        let report = discover(Some(root.to_str().unwrap()), 1).unwrap();
        let amd = &report.observations[0];
        assert_eq!(amd.name, "AMD");
        assert_eq!(amd.attributes.get("DEVICE_ID").map(String::as_str), Some("0x73bf"));
        assert!(!amd.attributes.contains_key("MODEL"));
        assert_eq!(amd.status, ObservationStatus::Partial);
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn unknown_vendor_is_partial_with_numeric_identity() {
        let root = std::env::temp_dir().join(format!("devman-gpu-test3-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fixture_card(&root, "card0", Some("0x15ad"), Some("0x0405"), Some("0x030000"),
            Some("DRIVER=vmwgfx\n"), None);

        let report = discover(Some(root.to_str().unwrap()), 1).unwrap();
        let gpu = &report.observations[0];
        assert_eq!(gpu.name, "Unidentified GPU");
        assert_eq!(gpu.status, ObservationStatus::Partial);
        assert_eq!(gpu.attributes.get("VENDOR_ID").map(String::as_str), Some("0x15ad"));
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn missing_identity_is_unknown() {
        let root = std::env::temp_dir().join(format!("devman-gpu-test4-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fixture_card(&root, "card0", None, None, None, Some("DRIVER= simpledrm\n"), None);

        let report = discover(Some(root.to_str().unwrap()), 1).unwrap();
        let gpu = &report.observations[0];
        assert_eq!(gpu.status, ObservationStatus::Unknown);
        assert!(!gpu.attributes.contains_key("VENDOR_ID"));
        assert_eq!(gpu.attributes.get("DRIVER").map(String::as_str), Some("simpledrm"));
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn missing_driver_is_reported_without_error() {
        let root = std::env::temp_dir().join(format!("devman-gpu-test5-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fixture_card(&root, "card0", Some("0x10de"), Some("0x24a0"), Some("0x030000"),
            Some("PCI_ID=10DE:24A0\n"), None);

        let report = discover(Some(root.to_str().unwrap()), 1).unwrap();
        let gpu = &report.observations[0];
        assert_eq!(gpu.status, ObservationStatus::Partial);
        assert!(!gpu.attributes.contains_key("DRIVER"));
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn malformed_attributes_are_skipped_safely() {
        let root = std::env::temp_dir().join(format!("devman-gpu-test6-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fixture_card(&root, "card0", Some("\u{1}broken"), Some("0x0405"), Some("0x030000"),
            Some("GARBAGE LINE\nDRIVER=nvidia\n"), Some("\u{7}"));

        // The control-character vendor value makes the observation fail
        // domain validation, so the card is demoted to a warning instead of
        // being reported with untrusted bytes.
        let report = discover(Some(root.to_str().unwrap()), 1).unwrap();
        assert_eq!(report.observations.len(), 0);
        assert!(report.warnings.iter().any(|warning| warning.contains("unparseable")));
        assert!(report.partial);
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn privacy_no_slot_or_subsystem_attributes() {
        let root = std::env::temp_dir().join(format!("devman-gpu-test7-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fixture_card(&root, "card0", Some("0x10de"), Some("0x24a0"), Some("0x030000"),
            Some(NVIDIA_UEVENT), None);

        let report = discover(Some(root.to_str().unwrap()), 1).unwrap();
        for observation in &report.observations {
            assert!(!observation.attributes.contains_key("PCI_SLOT"));
            assert!(!observation.attributes.contains_key("SUBSYSTEM"));
            assert!(!observation.attributes.contains_key("SERIAL"));
            assert!(observation.attributes.keys().all(|key| !key.contains("SUBSYS")));
        }
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn empty_drm_root_is_source_unavailable() {
        let root = std::env::temp_dir().join(format!("devman-gpu-test8-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).unwrap();
        assert_eq!(
            discover(Some(root.to_str().unwrap()), 1),
            Err(DiscoveryError::SourceUnavailable)
        );
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn missing_drm_root_is_source_unavailable() {
        assert_eq!(
            discover(Some("/devman-nonexistent-drm-root"), 1),
            Err(DiscoveryError::SourceUnavailable)
        );
    }
}
