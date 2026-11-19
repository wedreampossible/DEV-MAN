//! Memory discovery: parses `/proc/meminfo` (or injected fixture text).
//! Read-only; reports total and available RAM, never swap contents or
//! process-level memory usage.

use std::collections::BTreeMap;

use devman_domain::system::{
    DiscoveryError, ObservationKind, ObservationStatus, ProviderReport,
};

use super::{collect_report, observation, read_bounded_source, MAX_SOURCE_BYTES};

/// Memory figures in kibibytes as reported by meminfo.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct MemoryFields {
    pub total_kb: Option<u64>,
    pub available_kb: Option<u64>,
}

/// Parse a meminfo value line like `MemTotal:       16384256 kB`.
fn parse_kb_field(value: &str) -> Option<u64> {
    let value = value.trim();
    let number = value.split_whitespace().next()?;
    if number.is_empty() || !number.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    number.parse().ok()
}

/// Parse `/proc/meminfo` content. Malformed and missing fields are tolerated.
pub fn parse_mem_info(text: &str) -> MemoryFields {
    let mut fields = MemoryFields::default();
    for line in text.lines().take(256) {
        let Some((key, value)) = line.split_once(':') else {
            continue;
        };
        match key.trim() {
            "MemTotal" => fields.total_kb = parse_kb_field(value),
            "MemAvailable" => fields.available_kb = parse_kb_field(value),
            _ => {}
        }
    }
    fields
}

/// Discover system memory. `meminfo` may be `None` to read `/proc/meminfo`.
pub fn discover(
    meminfo: Option<&str>,
    collected_at_utc_us: i64,
) -> Result<ProviderReport, DiscoveryError> {
    const SOURCE: &str = "/proc/meminfo";
    let text = match meminfo {
        Some(text) => text.to_owned(),
        None => read_bounded_source(SOURCE, MAX_SOURCE_BYTES)?,
    };
    let fields = parse_mem_info(&text);
    if fields.total_kb.is_none() && fields.available_kb.is_none() {
        return Err(DiscoveryError::SourceUnparseable);
    }

    let mut attributes = BTreeMap::new();
    if let Some(total) = fields.total_kb {
        attributes.insert("TOTAL_KB".to_owned(), total.to_string());
    }
    if let Some(available) = fields.available_kb {
        attributes.insert("AVAILABLE_KB".to_owned(), available.to_string());
    }
    let status = if fields.total_kb.is_some() && fields.available_kb.is_some() {
        ObservationStatus::Detected
    } else {
        ObservationStatus::Partial
    };
    let name = "System memory".to_owned();

    let attempts = vec![observation(
        ObservationKind::Memory,
        &name,
        None,
        attributes,
        status,
        SOURCE,
        collected_at_utc_us,
    )];
    let mut warnings = Vec::new();
    if fields.available_kb.is_none() {
        warnings.push("MemAvailable unavailable; capacity assessment is partial".to_owned());
    }
    collect_report(attempts, warnings)
}

#[cfg(test)]
mod tests {
    use super::*;

    const VALID: &str = "MemTotal:       16384256 kB\nMemFree:         8123456 kB\nMemAvailable:    11111232 kB\nBuffers:          524288 kB\n";

    #[test]
    fn parses_valid_mem_info() {
        let fields = parse_mem_info(VALID);
        assert_eq!(fields.total_kb, Some(16_384_256));
        assert_eq!(fields.available_kb, Some(11_111_232));
    }

    #[test]
    fn missing_mem_available_is_tolerated() {
        let fields = parse_mem_info("MemTotal: 4096 kB\n");
        assert_eq!(fields.total_kb, Some(4096));
        assert_eq!(fields.available_kb, None);
    }

    #[test]
    fn malformed_values_are_rejected_safely() {
        let fields = parse_mem_info("MemTotal: not-a-number kB\nMemAvailable: -5 kB\n");
        assert_eq!(fields, MemoryFields::default());
    }

    #[test]
    fn empty_and_garbled_input_yield_no_fields() {
        assert_eq!(parse_mem_info(""), MemoryFields::default());
        assert_eq!(parse_mem_info("random text\nmore text\n"), MemoryFields::default());
    }

    #[test]
    fn leading_zero_and_huge_values_do_not_panic() {
        assert_eq!(parse_kb_field("007 kB"), Some(7));
        assert_eq!(parse_kb_field("99999999999999999999 kB"), None);
    }

    #[test]
    fn discover_builds_detected_report() {
        let report = discover(Some(VALID), 9).unwrap();
        assert!(!report.partial);
        let memory = &report.observations[0];
        assert_eq!(memory.kind, ObservationKind::Memory);
        assert_eq!(memory.status, ObservationStatus::Detected);
        assert_eq!(memory.attributes.get("TOTAL_KB").map(String::as_str), Some("16384256"));
        assert_eq!(memory.provenance.source, "/proc/meminfo");
    }

    #[test]
    fn discover_partial_when_available_missing() {
        let report = discover(Some("MemTotal: 4096 kB\n"), 1).unwrap();
        assert!(report.partial);
        assert_eq!(report.warnings.len(), 1);
    }

    #[test]
    fn discover_errors_when_nothing_parses() {
        assert_eq!(discover(Some("junk\n"), 1), Err(DiscoveryError::SourceUnparseable));
    }
}
