//! Processor discovery: parses `/proc/cpuinfo` (or injected fixture text).
//! Read-only; no commands, no network.

use std::collections::BTreeMap;

use devman_domain::system::{
    DiscoveryError, ObservationKind, ObservationStatus, ProviderReport,
};

use super::{collect_report, observation, read_bounded_source, MAX_SOURCE_BYTES};

/// Fields of interest from `/proc/cpuinfo`.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct CpuFields {
    pub vendor_id: Option<String>,
    pub model_name: Option<String>,
    pub logical_processors: Option<u32>,
}

/// Parse `/proc/cpuinfo` content.
///
/// Handles x86 (`vendor_id`, `model_name`) and ARM-style entries
/// (`CPU implementer`, `model name` per-processor blocks). Unfamiliar lines
/// are ignored; only well-formed values are kept.
pub fn parse_cpu_info(text: &str) -> CpuFields {
    let mut fields = CpuFields::default();
    let mut processors = 0u32;
    let mut seen_processor_block = false;
    for line in text.lines().take(4096) {
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let Some((key, value)) = line.split_once(':') else {
            continue;
        };
        let key = key.trim();
        let value = value.trim();
        if key == "processor" {
            seen_processor_block = true;
            processors += 1;
            continue;
        }
        if value.is_empty() {
            continue;
        }
        match key {
            "vendor_id" if fields.vendor_id.is_none() => {
                fields.vendor_id = Some(value.to_owned());
            }
            "model name" if fields.model_name.is_none() => {
                fields.model_name = Some(value.to_owned());
            }
            _ => {}
        }
    }
    if seen_processor_block && processors > 0 {
        fields.logical_processors = Some(processors);
    }
    fields
}

/// Discover the processor. `cpuinfo` may be `None` to read `/proc/cpuinfo`.
pub fn discover(
    cpuinfo: Option<&str>,
    collected_at_utc_us: i64,
) -> Result<ProviderReport, DiscoveryError> {
    const SOURCE: &str = "/proc/cpuinfo";
    let text = match cpuinfo {
        Some(text) => text.to_owned(),
        None => read_bounded_source(SOURCE, MAX_SOURCE_BYTES)?,
    };
    let fields = parse_cpu_info(&text);
    if fields == CpuFields::default() {
        return Err(DiscoveryError::SourceUnparseable);
    }

    let mut attributes = BTreeMap::new();
    if let Some(vendor) = &fields.vendor_id {
        attributes.insert("VENDOR".to_owned(), vendor.clone());
    }
    if let Some(count) = fields.logical_processors {
        attributes.insert("LOGICAL_CORES".to_owned(), count.to_string());
    }
    attributes.insert("ARCH".to_owned(), std::env::consts::ARCH.to_owned());

    let status = if fields.model_name.is_some() && fields.logical_processors.is_some() {
        ObservationStatus::Detected
    } else {
        ObservationStatus::Partial
    };
    let name = fields
        .model_name
        .clone()
        .or_else(|| fields.vendor_id.clone())
        .unwrap_or_else(|| "Unidentified processor".to_owned());

    let attempts = vec![observation(
        ObservationKind::Processor,
        &name,
        None,
        attributes,
        status,
        SOURCE,
        collected_at_utc_us,
    )];
    let warnings = Vec::new();
    collect_report(attempts, warnings)
}

#[cfg(test)]
mod tests {
    use super::*;

    const X86: &str = "processor\t: 0\nvendor_id\t: GenuineIntel\ncpu family\t: 6\nmodel name\t: Intel(R) Core(TM) i7-10750H CPU @ 2.60GHz\n\nprocessor\t: 1\nvendor_id\t: GenuineIntel\nmodel name\t: Intel(R) Core(TM) i7-10750H CPU @ 2.60GHz\n";

    const ARM: &str = "processor\t: 0\nBogoMIPS\t: 48.00\nCPU implementer\t: 0x41\n\nprocessor\t: 1\nBogoMIPS\t: 48.00\n";

    #[test]
    fn parses_valid_x86_cpuinfo() {
        let fields = parse_cpu_info(X86);
        assert_eq!(fields.vendor_id.as_deref(), Some("GenuineIntel"));
        assert_eq!(
            fields.model_name.as_deref(),
            Some("Intel(R) Core(TM) i7-10750H CPU @ 2.60GHz")
        );
        assert_eq!(fields.logical_processors, Some(2));
    }

    #[test]
    fn handles_unfamiliar_arm_format_without_model_name() {
        let fields = parse_cpu_info(ARM);
        assert_eq!(fields.logical_processors, Some(2));
        assert_eq!(fields.model_name, None);
        assert_eq!(fields.vendor_id, None);
    }

    #[test]
    fn unexpected_format_yields_empty_fields() {
        assert_eq!(parse_cpu_info("completely unexpected text\n"), CpuFields::default());
        assert_eq!(parse_cpu_info(""), CpuFields::default());
    }

    #[test]
    fn malformed_lines_are_skipped() {
        let fields = parse_cpu_info("no separator here\nmodel name:\n\nprocessor: 0\n");
        assert_eq!(fields.logical_processors, Some(1));
        assert_eq!(fields.model_name, None);
    }

    #[test]
    fn discover_builds_detected_report() {
        let report = discover(Some(X86), 7).unwrap();
        assert!(!report.partial);
        let cpu = &report.observations[0];
        assert_eq!(cpu.kind, ObservationKind::Processor);
        assert_eq!(cpu.status, ObservationStatus::Detected);
        assert_eq!(cpu.attributes.get("LOGICAL_CORES").map(String::as_str), Some("2"));
        assert_eq!(cpu.attributes.get("VENDOR").map(String::as_str), Some("GenuineIntel"));
        assert_eq!(cpu.provenance.source, "/proc/cpuinfo");
    }

    #[test]
    fn discover_partial_when_cores_missing() {
        let text = "vendor_id\t: GenuineIntel\nmodel name\t: Test CPU\n";
        let report = discover(Some(text), 1).unwrap();
        assert!(report.partial);
        assert_eq!(report.observations[0].status, ObservationStatus::Partial);
    }

    #[test]
    fn discover_errors_on_unparseable_input() {
        assert_eq!(discover(Some("junk\n"), 1), Err(DiscoveryError::SourceUnparseable));
    }
}
