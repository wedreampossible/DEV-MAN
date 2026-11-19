//! Read-only System Intelligence IPC adapter.
//!
//! Exposes exactly one authorized command, `get_system_discovery`, which runs
//! the existing read-only discovery providers on explicit user request and
//! returns an ephemeral report. Nothing is persisted; no shell, external
//! programs, network access, SQLite access, or inventory changes occur here.

use serde::Serialize;
use std::collections::BTreeMap;

/// Sanitized IPC error. Messages are static and never include source contents.
#[derive(Debug, Serialize)]
pub struct SystemDiscoveryError {
    code: &'static str,
    message: &'static str,
}

type Result<T> = std::result::Result<T, SystemDiscoveryError>;

fn err(code: &'static str, message: &'static str) -> SystemDiscoveryError {
    SystemDiscoveryError { code, message }
}

/// Serialized discovery observation for the webview.
#[derive(Debug, Serialize)]
pub struct ObservationDto {
    kind: String,
    name: String,
    version: Option<String>,
    attributes: BTreeMap<String, String>,
    status: String,
    source: String,
    collected_at_utc_us: i64,
}

/// One provider's report.
#[derive(Debug, Serialize)]
pub struct ProviderReportDto {
    provider: String,
    observations: Vec<ObservationDto>,
    warnings: Vec<String>,
    partial: bool,
}

/// Full ephemeral discovery report.
#[derive(Debug, Serialize)]
pub struct DiscoveryReportDto {
    providers: Vec<ProviderReportDto>,
    /// Unix microseconds when the run completed.
    completed_at_utc_us: i64,
}

fn observation_dto(
    observation: &devman_domain::system::ComponentObservation,
) -> ObservationDto {
    ObservationDto {
        kind: observation.kind.as_str().to_owned(),
        name: observation.name.clone(),
        version: observation.version.clone(),
        attributes: observation.attributes.clone(),
        status: observation.status.as_str().to_owned(),
        source: observation.provenance.source.clone(),
        collected_at_utc_us: observation.provenance.collected_at_utc_us,
    }
}

fn provider_dto(
    name: &str,
    report: &devman_domain::system::ProviderReport,
) -> Result<ProviderReportDto> {
    let observations = report.observations.iter().map(observation_dto).collect();
    Ok(ProviderReportDto {
        provider: name.to_owned(),
        observations,
        warnings: report.warnings.clone(),
        partial: report.partial,
    })
}

fn report_dto(
    report: &devman_domain::system::DiscoveryReport,
    completed_at_utc_us: i64,
) -> Result<DiscoveryReportDto> {
    let providers = report
        .providers
        .iter()
        .map(|(name, provider)| provider_dto(name, provider))
        .collect::<Result<Vec<_>>>()?;
    Ok(DiscoveryReportDto { providers, completed_at_utc_us })
}

fn authorize(webview: &tauri::Webview) -> Result<()> {
    let url = webview
        .url()
        .map_err(|_| err("forbidden", "Cannot verify caller origin"))?;
    if !crate::projects::caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err(err(
            "forbidden",
            "System discovery requires the local main webview",
        ));
    }
    Ok(())
}

fn unix_utc_us() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|duration| duration.as_micros() as i64)
        .unwrap_or(0)
}

/// Run the read-only OS, CPU, memory, and storage providers once.
///
/// Called only on explicit user action; providers fail soft into warnings and
/// partial results wherever possible.
fn run_discovery() -> devman_domain::system::DiscoveryReport {
    use devman_core::system::{memory, os, processor, storage};

    let now = unix_utc_us();
    let mut report = devman_domain::system::DiscoveryReport::default();
    let insert = |report: &mut devman_domain::system::DiscoveryReport,
                  name: &str,
                  result: std::result::Result<
        devman_domain::system::ProviderReport,
        devman_domain::system::DiscoveryError,
    >| {
        match result {
            Ok(provider_report) => {
                // A failed insert is impossible with distinct valid names;
                // surface it as an empty failed-provider entry instead.
                if report.insert(name, provider_report).is_err() {
                    if let Ok(empty) =
                        devman_domain::system::ProviderReport::new(Vec::new(), Vec::new())
                    {
                        let _ = report.insert(name, empty);
                    }
                }
            }
            Err(_) => {}
        }
    };
    insert(&mut report, "os", os::discover(None, now));
    insert(&mut report, "cpu", processor::discover(None, now));
    insert(&mut report, "memory", memory::discover(None, now));
    insert(&mut report, "storage", storage::discover(None, now));
    report
}

/// Authorized, read-only discovery command for the local main webview.
#[tauri::command]
pub async fn get_system_discovery(webview: tauri::Webview) -> Result<DiscoveryReportDto> {
    authorize(&webview)?;
    let completed_at_utc_us = unix_utc_us();
    let report = tauri::async_runtime::spawn_blocking(run_discovery)
        .await
        .map_err(|_| err("unavailable", "Discovery task failed"))?;
    report_dto(&report, completed_at_utc_us)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_report() -> devman_domain::system::DiscoveryReport {
        let observation = devman_domain::system::ComponentObservation::parse(
            devman_domain::system::ObservationKind::Memory,
            "System memory",
            None,
            BTreeMap::from([("TOTAL_KB".to_owned(), "16384256".to_owned())]),
            devman_domain::system::ObservationStatus::Detected,
            devman_domain::system::Provenance::parse("/proc/meminfo", 5).unwrap(),
        )
        .unwrap();
        let provider = devman_domain::system::ProviderReport::new(vec![observation], Vec::new())
            .unwrap();
        let mut report = devman_domain::system::DiscoveryReport::default();
        report.insert("memory", provider).unwrap();
        report
    }

    #[test]
    fn serializes_full_report() {
        let dto = report_dto(&sample_report(), 99).unwrap();
        assert_eq!(dto.providers.len(), 1);
        assert_eq!(dto.providers[0].provider, "memory");
        assert_eq!(dto.providers[0].observations.len(), 1);
        assert_eq!(dto.completed_at_utc_us, 99);
        let observation = &dto.providers[0].observations[0];
        assert_eq!(observation.kind, "MEMORY");
        assert_eq!(observation.status, "DETECTED");
        assert_eq!(observation.source, "/proc/meminfo");
    }

    #[test]
    fn serializes_partial_and_warning_fields() {
        let provider = devman_domain::system::ProviderReport::new(
            Vec::new(),
            vec!["MemAvailable unavailable; capacity assessment is partial".to_owned()],
        )
        .unwrap();
        let mut report = devman_domain::system::DiscoveryReport::default();
        report.insert("memory", provider).unwrap();
        let dto = report_dto(&report, 1).unwrap();
        assert!(dto.providers[0].partial);
        assert_eq!(dto.providers[0].observations.len(), 0);
        assert_eq!(dto.providers[0].warnings.len(), 1);
    }

    #[test]
    fn run_discovery_includes_core_providers() {
        // Runs the real read-only providers on this host; asserts shape only,
        // never specific hardware, and touches no databases.
        let report = run_discovery();
        assert!(report.providers.contains_key("os"));
        assert!(report.providers.contains_key("cpu"));
        assert!(report.providers.contains_key("memory"));
        assert!(report.providers.contains_key("storage"));
        for (name, provider) in &report.providers {
            for observation in &provider.observations {
                assert!(!observation.name.is_empty());
                let _ = name;
            }
        }
    }

    #[test]
    fn error_codes_are_sanitized() {
        let error = err("forbidden", "System discovery requires the local main webview");
        assert_eq!(error.code, "forbidden");
    }
}
