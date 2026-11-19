#![forbid(unsafe_code)]
//! Typed catalog and development-tool helpers. No SQLite, IPC or execution authority.
pub mod builder;
pub mod devtools;
pub mod readiness;
pub mod system;
pub mod tool_versions;

use devman_domain::{CreatedUtcUs, PageLimit, ProjectId, ProjectName, ProjectStatus, ValidationError};
use std::{error::Error, fmt};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CreateProject {
    id: ProjectId,
    name: ProjectName,
    status: ProjectStatus,
    created_utc_us: CreatedUtcUs,
}
impl CreateProject {
    pub fn parse(id: &str, name: &str, status: &str, created_utc_us: i64) -> Result<Self, ValidationError> {
        Ok(Self { id: ProjectId::parse(id)?, name: ProjectName::parse(name)?,
            status: ProjectStatus::parse(status)?, created_utc_us: CreatedUtcUs::new(created_utc_us)? })
    }
    pub fn id(&self) -> ProjectId { self.id }
    pub fn name(&self) -> &ProjectName { &self.name }
    pub fn status(&self) -> ProjectStatus { self.status }
    pub fn created_utc_us(&self) -> CreatedUtcUs { self.created_utc_us }
}

/// Repository result. Construct only from verified committed read-back in storage.
/// This constructor is not itself persistence or integrity evidence.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Project { payload: CreateProject, record_sha256: [u8; 32] }
impl Project {
    pub fn from_parts(payload: CreateProject, record_sha256: [u8; 32]) -> Self { Self { payload, record_sha256 } }
    pub fn payload(&self) -> &CreateProject { &self.payload }
    pub fn record_sha256(&self) -> &[u8; 32] { &self.record_sha256 }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CatalogError {
    Validation(ValidationError), Conflict, Busy, Integrity, Persistence,
    Uncertain, UnsafePath, IncompatibleSchema, Configuration,
}
impl From<ValidationError> for CatalogError {
    fn from(e: ValidationError) -> Self { Self::Validation(e) }
}
impl fmt::Display for CatalogError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Validation(e) => write!(f, "invalid project input: {e}"),
            other => f.write_str(match other {
                Self::Conflict => "project identity conflict", Self::Busy => "catalog owner busy",
                Self::Integrity => "catalog integrity verification failed", Self::Persistence => "catalog persistence failed",
                Self::Uncertain => "catalog persistence outcome uncertain; writes stopped",
                Self::UnsafePath => "unsafe catalog path", Self::IncompatibleSchema => "incompatible catalog schema",
                Self::Configuration => "catalog configuration verification failed", Self::Validation(_) => unreachable!(),
            }),
        }
    }
}
impl Error for CatalogError {}

/// Implementations must verify durable read-back and digest before returning success.
/// Only the storage crate implements the real SQLite repository.
pub trait ProjectRepository {
    fn create(&mut self, request: &CreateProject) -> Result<Project, CatalogError>;
    fn get(&mut self, id: ProjectId) -> Result<Option<Project>, CatalogError>;
    fn list(&mut self, after: Option<ProjectId>, limit: PageLimit) -> Result<Vec<Project>, CatalogError>;
}

pub struct Catalog<R: ProjectRepository> { repository: R, write_stop: Option<CatalogError> }
impl<R: ProjectRepository> Catalog<R> {
    pub fn new(repository: R) -> Self { Self { repository, write_stop: None } }
    // Consuming access does not clear any storage-owned uncertainty latch.
    pub fn into_repository(self) -> R { self.repository }
    fn observe<T>(&mut self, result: Result<T, CatalogError>) -> Result<T, CatalogError> {
        if let Err(e @ (CatalogError::Integrity | CatalogError::Uncertain)) = &result {
            if self.write_stop.is_none() { self.write_stop = Some(*e); }
        }
        result
    }
    pub fn create(&mut self, id: &str, name: &str, status: &str, created_utc_us: i64) -> Result<Project, CatalogError> {
        if let Some(e) = self.write_stop { return Err(e); }
        let request = CreateProject::parse(id, name, status, created_utc_us)?;
        let result = self.repository.create(&request).and_then(|p| {
            if p.payload() == &request { Ok(p) } else { Err(CatalogError::Integrity) }
        });
        self.observe(result)
    }
    pub fn get(&mut self, id: ProjectId) -> Result<Option<Project>, CatalogError> {
        let result = self.repository.get(id).and_then(|p| {
            if p.as_ref().is_some_and(|r| r.payload().id() != id) { Err(CatalogError::Integrity) } else { Ok(p) }
        });
        self.observe(result)
    }
    pub fn list(&mut self, after: Option<ProjectId>, limit: PageLimit) -> Result<Vec<Project>, CatalogError> {
        let result = self.repository.list(after, limit).and_then(|rows| {
            if rows.len() > limit.get() { return Err(CatalogError::Integrity); }
            let mut prev = after;
            for row in &rows {
                let id = row.payload().id();
                if prev.is_some_and(|p| id <= p) { return Err(CatalogError::Integrity); }
                prev = Some(id);
            }
            Ok(rows)
        });
        self.observe(result)
    }
}
