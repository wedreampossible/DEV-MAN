//! Parsing of reported Rust tool versions; this module does not run or detect tools.

use std::{error::Error, fmt};

const MAX_OUTPUT_BYTES: usize = 4096;
const MAX_VERSION_BYTES: usize = 256;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RustTool {
    Rustc,
    Cargo,
}

impl RustTool {
    fn label(self) -> &'static str {
        match self {
            Self::Rustc => "rustc",
            Self::Cargo => "cargo",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum VersionError {
    InputTooLong,
    UnexpectedOutput,
    UnexpectedTool,
    MissingVersion,
    InvalidVersion,
}

impl fmt::Display for VersionError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::InputTooLong => "version input exceeds the supported size",
            Self::UnexpectedOutput => "unexpected version output",
            Self::UnexpectedTool => "version output names a different tool",
            Self::MissingVersion => "version output does not contain a version",
            Self::InvalidVersion => "version is not a supported semantic version",
        })
    }
}

impl Error for VersionError {}

/// A reported semantic version, including its original prerelease and build metadata.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RustVersion {
    major: u64,
    minor: u64,
    patch: u64,
    prerelease: Option<String>,
    build_metadata: Option<String>,
}

impl RustVersion {
    /// Parse a semantic version token, not a distribution package version.
    pub fn parse(version: &str) -> Result<Self, VersionError> {
        if version.len() > MAX_VERSION_BYTES {
            return Err(VersionError::InputTooLong);
        }

        let (without_build, build_metadata) = match version.split_once('+') {
            Some((base, metadata)) if valid_identifiers(metadata, false) => {
                (base, Some(metadata.to_owned()))
            }
            Some(_) => return Err(VersionError::InvalidVersion),
            None => (version, None),
        };
        let (release, prerelease) = match without_build.split_once('-') {
            Some((base, prerelease)) if valid_identifiers(prerelease, true) => {
                (base, Some(prerelease.to_owned()))
            }
            Some(_) => return Err(VersionError::InvalidVersion),
            None => (without_build, None),
        };

        let mut components = release.split('.');
        let major = parse_component(components.next())?;
        let minor = parse_component(components.next())?;
        let patch = parse_component(components.next())?;
        if components.next().is_some() {
            return Err(VersionError::InvalidVersion);
        }

        Ok(Self {
            major,
            minor,
            patch,
            prerelease,
            build_metadata,
        })
    }

    /// Compare release identities, ignoring build metadata but not prereleases.
    ///
    /// A matching release does not establish package provenance, binary identity,
    /// compatibility, or whether the tool actually works.
    pub fn same_release_as(&self, other: &Self) -> bool {
        self.major == other.major
            && self.minor == other.minor
            && self.patch == other.patch
            && self.prerelease == other.prerelease
    }
}

impl fmt::Display for RustVersion {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}.{}.{}", self.major, self.minor, self.patch)?;
        if let Some(prerelease) = &self.prerelease {
            write!(f, "-{prerelease}")?;
        }
        if let Some(metadata) = &self.build_metadata {
            write!(f, "+{metadata}")?;
        }
        Ok(())
    }
}

/// Parse the first version token from single-line `rustc --version` or
/// `cargo --version` output supplied by a caller.
pub fn parse_rust_tool_output(tool: RustTool, output: &str) -> Result<RustVersion, VersionError> {
    if output.len() > MAX_OUTPUT_BYTES {
        return Err(VersionError::InputTooLong);
    }
    let mut lines = output.lines();
    let line = lines.next().ok_or(VersionError::UnexpectedOutput)?;
    if lines.any(|line| !line.trim().is_empty()) {
        return Err(VersionError::UnexpectedOutput);
    }
    let mut words = line.split_whitespace();
    if words.next().ok_or(VersionError::UnexpectedOutput)? != tool.label() {
        return Err(VersionError::UnexpectedTool);
    }
    RustVersion::parse(words.next().ok_or(VersionError::MissingVersion)?)
}

fn parse_component(component: Option<&str>) -> Result<u64, VersionError> {
    let component = component.ok_or(VersionError::InvalidVersion)?;
    if component.is_empty()
        || (component.len() > 1 && component.starts_with('0'))
        || !component.bytes().all(|byte| byte.is_ascii_digit())
    {
        return Err(VersionError::InvalidVersion);
    }
    component.parse().map_err(|_| VersionError::InvalidVersion)
}

fn valid_identifiers(value: &str, prerelease: bool) -> bool {
    !value.is_empty()
        && value.split('.').all(|identifier| {
            !identifier.is_empty()
                && identifier
                    .bytes()
                    .all(|byte| byte.is_ascii_alphanumeric() || byte == b'-')
                && (!prerelease
                    || !identifier.bytes().all(|byte| byte.is_ascii_digit())
                    || identifier.len() == 1
                    || !identifier.starts_with('0'))
        })
}
