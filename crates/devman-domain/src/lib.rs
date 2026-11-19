#![forbid(unsafe_code)]

//! Validated project metadata for the bounded CP003A catalog.
//! These types carry no execution authority.

pub mod builder;
pub mod system;

use std::{error::Error, fmt};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ValidationError {
    InvalidProjectId,
    ZeroProjectId,
    EmptyProjectName,
    ProjectNameTooLong,
    ProjectNameControlCharacter,
    InvalidProjectStatus,
    NegativeCreatedUtcUs,
    InvalidPageLimit,
}

impl fmt::Display for ValidationError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::InvalidProjectId => "project ID must be exactly 32 lowercase hex digits",
            Self::ZeroProjectId => "all-zero project ID is forbidden",
            Self::EmptyProjectName => "project name is empty after trimming",
            Self::ProjectNameTooLong => "project name exceeds 128 UTF-8 bytes",
            Self::ProjectNameControlCharacter => "project name contains a control character",
            Self::InvalidProjectStatus => "only planned project status is supported",
            Self::NegativeCreatedUtcUs => "created timestamp must be nonnegative",
            Self::InvalidPageLimit => "page limit must be in 1..=100",
        })
    }
}

impl Error for ValidationError {}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct ProjectId([u8; 16]);

impl ProjectId {
    pub fn parse(value: &str) -> Result<Self, ValidationError> {
        fn hex(byte: u8) -> Result<u8, ValidationError> {
            match byte {
                b'0'..=b'9' => Ok(byte - b'0'),
                b'a'..=b'f' => Ok(byte - b'a' + 10),
                _ => Err(ValidationError::InvalidProjectId),
            }
        }
        let input = value.as_bytes();
        if input.len() != 32 {
            return Err(ValidationError::InvalidProjectId);
        }
        let mut id = [0u8; 16];
        for (out, pair) in id.iter_mut().zip(input.chunks_exact(2)) {
            *out = (hex(pair[0])? << 4) | hex(pair[1])?;
        }
        if id == [0; 16] {
            return Err(ValidationError::ZeroProjectId);
        }
        Ok(Self(id))
    }

    pub fn as_bytes(&self) -> &[u8; 16] {
        &self.0
    }
}

impl fmt::Display for ProjectId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        for byte in self.0 {
            write!(f, "{byte:02x}")?;
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProjectName(String);

impl ProjectName {
    pub fn parse(value: &str) -> Result<Self, ValidationError> {
        // Approved interpretation: trim Unicode whitespace before validation.
        let normalized = value.trim();
        if normalized.is_empty() {
            return Err(ValidationError::EmptyProjectName);
        }
        if normalized.len() > 128 {
            return Err(ValidationError::ProjectNameTooLong);
        }
        if normalized.chars().any(char::is_control) {
            return Err(ValidationError::ProjectNameControlCharacter);
        }
        Ok(Self(normalized.to_owned()))
    }

    pub fn as_str(&self) -> &str {
        &self.0
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProjectStatus {
    Planned,
}

impl ProjectStatus {
    pub fn parse(value: &str) -> Result<Self, ValidationError> {
        match value {
            "planned" => Ok(Self::Planned),
            _ => Err(ValidationError::InvalidProjectStatus),
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Planned => "planned",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct CreatedUtcUs(i64);

impl CreatedUtcUs {
    pub fn new(value: i64) -> Result<Self, ValidationError> {
        if value < 0 {
            return Err(ValidationError::NegativeCreatedUtcUs);
        }
        Ok(Self(value))
    }

    pub fn get(self) -> i64 {
        self.0
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PageLimit(usize);

impl PageLimit {
    pub fn new(value: usize) -> Result<Self, ValidationError> {
        if !(1..=100).contains(&value) {
            return Err(ValidationError::InvalidPageLimit);
        }
        Ok(Self(value))
    }

    pub fn get(self) -> usize {
        self.0
    }
}
