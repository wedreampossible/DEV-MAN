#![forbid(unsafe_code)]

//! Read-only system discovery domain types.
//! These types carry no execution authority: they describe observations of the
//! local machine and never assert capability compatibility by themselves.

use std::{collections::BTreeMap, error::Error, fmt};

/// How firmly a single observation was established.
///
/// `NotDetected` means "the source did not show this"; it is never proof of
/// incompatibility and never implies a capability is unusable.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ObservationStatus {
    /// Fully read from an allowed source.
    Detected,
    /// Read but incomplete (missing fields, unparsed values).
    Partial,
    /// Source available but the value could not be determined.
    Unknown,
    /// The allowed source had no entry for this item.
    NotDetected,
}

impl ObservationStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Detected => "DETECTED",
            Self::Partial => "PARTIAL",
            Self::Unknown => "UNKNOWN",
            Self::NotDetected => "NOT_DETECTED",
        }
    }

    pub fn parse(value: &str) -> Result<Self, DiscoveryError> {
        match value {
            "DETECTED" => Ok(Self::Detected),
            "PARTIAL" => Ok(Self::Partial),
            "UNKNOWN" => Ok(Self::Unknown),
            "NOT_DETECTED" => Ok(Self::NotDetected),
            _ => Err(DiscoveryError::InvalidStatus),
        }
    }
}

/// What kind of system component an observation describes.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum ObservationKind {
    OperatingSystem,
    Processor,
    Memory,
    Storage,
    Graphics,
    DevelopmentTool,
    ConnectedDevice,
}

impl ObservationKind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::OperatingSystem => "OS",
            Self::Processor => "CPU",
            Self::Memory => "MEMORY",
            Self::Storage => "STORAGE",
            Self::Graphics => "GPU",
            Self::DevelopmentTool => "DEV_TOOL",
            Self::ConnectedDevice => "DEVICE",
        }
    }

    pub fn parse(value: &str) -> Result<Self, DiscoveryError> {
        match value {
            "OS" => Ok(Self::OperatingSystem),
            "CPU" => Ok(Self::Processor),
            "MEMORY" => Ok(Self::Memory),
            "STORAGE" => Ok(Self::Storage),
            "GPU" => Ok(Self::Graphics),
            "DEV_TOOL" => Ok(Self::DevelopmentTool),
            "DEVICE" => Ok(Self::ConnectedDevice),
            _ => Err(DiscoveryError::InvalidKind),
        }
    }
}

/// Where an observation came from and when it was taken.
///
/// Sources are fixed, allowed system-information sources only; provenance never
/// records user paths or private identifiers.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Provenance {
    /// Fixed identifier of the allowed source, e.g. `"/etc/os-release"`.
    pub source: String,
    /// Unix timestamp in microseconds when the observation was collected.
    pub collected_at_utc_us: i64,
}

impl Provenance {
    pub const MAX_SOURCE_BYTES: usize = 128;

    pub fn parse(source: &str, collected_at_utc_us: i64) -> Result<Self, DiscoveryError> {
        if source.is_empty()
            || source.len() > Self::MAX_SOURCE_BYTES
            || source.bytes().any(|byte| byte.is_ascii_control())
        {
            return Err(DiscoveryError::InvalidProvenance);
        }
        if collected_at_utc_us < 0 {
            return Err(DiscoveryError::InvalidProvenance);
        }
        Ok(Self { source: source.to_owned(), collected_at_utc_us })
    }
}

/// One observed fact about the local system.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ComponentObservation {
    pub kind: ObservationKind,
    /// Human-readable identity, e.g. distribution name or CPU model.
    pub name: String,
    /// Version string when the source provides one.
    pub version: Option<String>,
    /// Additional bounded key/value attributes.
    pub attributes: BTreeMap<String, String>,
    pub status: ObservationStatus,
    pub provenance: Provenance,
}

impl ComponentObservation {
    pub const MAX_NAME_BYTES: usize = 256;
    pub const MAX_VERSION_BYTES: usize = 128;
    pub const MAX_ATTRIBUTE_KEY_BYTES: usize = 64;
    pub const MAX_ATTRIBUTE_VALUE_BYTES: usize = 256;
    pub const MAX_ATTRIBUTES: usize = 32;

    pub fn parse(
        kind: ObservationKind,
        name: &str,
        version: Option<&str>,
        attributes: BTreeMap<String, String>,
        status: ObservationStatus,
        provenance: Provenance,
    ) -> Result<Self, DiscoveryError> {
        if invalid_bounded(name, Self::MAX_NAME_BYTES)
            || version.is_some_and(|value| invalid_bounded(value, Self::MAX_VERSION_BYTES))
            || attributes.len() > Self::MAX_ATTRIBUTES
        {
            return Err(DiscoveryError::InvalidObservation);
        }
        for (key, value) in &attributes {
            if invalid_bounded(key, Self::MAX_ATTRIBUTE_KEY_BYTES)
                || invalid_bounded(value, Self::MAX_ATTRIBUTE_VALUE_BYTES)
            {
                return Err(DiscoveryError::InvalidObservation);
            }
        }
        Ok(Self {
            kind,
            name: name.to_owned(),
            version: version.map(str::to_owned),
            attributes,
            status,
            provenance,
        })
    }
}

fn invalid_bounded(value: &str, max_bytes: usize) -> bool {
    value.is_empty() || value.len() > max_bytes || value.bytes().any(|byte| byte.is_ascii_control())
}

/// Errors produced by read-only discovery providers.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DiscoveryError {
    /// An allowed source could not be read (missing, unreadable, or oversized).
    SourceUnavailable,
    /// A source was read but its content was not parseable.
    SourceUnparseable,
    /// Validation rejected a constructed domain value.
    InvalidObservation,
    InvalidStatus,
    InvalidKind,
    InvalidProvenance,
    /// No provider is registered under this name.
    UnknownProvider,
}

impl DiscoveryError {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::SourceUnavailable => "allowed discovery source unavailable",
            Self::SourceUnparseable => "allowed discovery source content unparseable",
            Self::InvalidObservation => "observation rejected by validation",
            Self::InvalidStatus => "unknown observation status",
            Self::InvalidKind => "unknown observation kind",
            Self::InvalidProvenance => "invalid provenance",
            Self::UnknownProvider => "unknown discovery provider",
        }
    }
}

impl fmt::Display for DiscoveryError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl Error for DiscoveryError {}

/// Result of one provider's discovery run.
///
/// A provider reports partial results with warnings instead of failing outright
/// when some fields were readable and others were not.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProviderReport {
    pub observations: Vec<ComponentObservation>,
    /// Human-readable, non-sensitive warnings about skipped fields.
    pub warnings: Vec<String>,
    /// True when at least one expected field could not be read.
    pub partial: bool,
}

impl ProviderReport {
    pub const MAX_OBSERVATIONS: usize = 256;
    pub const MAX_WARNINGS: usize = 32;
    pub const MAX_WARNING_BYTES: usize = 256;

    pub fn new(
        observations: Vec<ComponentObservation>,
        warnings: Vec<String>,
    ) -> Result<Self, DiscoveryError> {
        if observations.len() > Self::MAX_OBSERVATIONS || warnings.len() > Self::MAX_WARNINGS {
            return Err(DiscoveryError::InvalidObservation);
        }
        for warning in &warnings {
            if invalid_bounded(warning, Self::MAX_WARNING_BYTES) {
                return Err(DiscoveryError::InvalidObservation);
            }
        }
        let partial = !warnings.is_empty()
            || observations.iter().any(|o| o.status != ObservationStatus::Detected);
        Ok(Self { observations, warnings, partial })
    }
}

/// Full result of a discovery run across providers.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct DiscoveryReport {
    /// Provider name (e.g. `"os"`, `"cpu"`) to its report.
    pub providers: BTreeMap<String, ProviderReport>,
}

impl DiscoveryReport {
    pub const MAX_PROVIDERS: usize = 32;
    pub const MAX_PROVIDER_NAME_BYTES: usize = 32;

    pub fn insert(&mut self, name: &str, report: ProviderReport) -> Result<(), DiscoveryError> {
        if self.providers.len() >= Self::MAX_PROVIDERS
            || invalid_bounded(name, Self::MAX_PROVIDER_NAME_BYTES)
            || self.providers.contains_key(name)
        {
            return Err(DiscoveryError::InvalidObservation);
        }
        self.providers.insert(name.to_owned(), report);
        Ok(())
    }
}
