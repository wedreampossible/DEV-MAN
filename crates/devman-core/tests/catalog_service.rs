#![forbid(unsafe_code)]
// Core API tests only. These doubles are not evidence of SQLite persistence.
use devman_core::{Catalog, CatalogError, CreateProject, Project, ProjectRepository};
use devman_domain::{PageLimit, ProjectId};

fn request(n: u8, name: &str) -> CreateProject {
    CreateProject::parse(&format!("{n:032x}"), name, "planned", 42).unwrap()
}
fn row(n: u8) -> Project { Project::from_parts(request(n, "test"), [n; 32]) }

#[derive(Default)]
struct Double {
    calls: usize,
    created: Option<Result<Project, CatalogError>>,
    got: Option<Project>,
    listed: Vec<Project>,
}
impl ProjectRepository for Double {
    fn create(&mut self, req: &CreateProject) -> Result<Project, CatalogError> {
        self.calls += 1;
        self.created.take().unwrap_or_else(|| Ok(Project::from_parts(req.clone(), [7; 32])))
    }
    fn get(&mut self, _: ProjectId) -> Result<Option<Project>, CatalogError> {
        Ok(self.got.clone())
    }
    fn list(&mut self, _: Option<ProjectId>, _: PageLimit) -> Result<Vec<Project>, CatalogError> {
        Ok(self.listed.clone())
    }
}
#[test]
fn core_create_validates_before_repository() {
    let mut c = Catalog::new(Double::default());
    assert!(matches!(c.create("bad", "test", "planned", 42), Err(CatalogError::Validation(_))));
    assert!(matches!(c.create("00000000000000000000000000000001", "\0", "planned", 42), Err(CatalogError::Validation(_))));
    let p = c.create("00000000000000000000000000000001", "  test  ", "planned", 42).unwrap();
    assert_eq!(p.payload(), &request(1, "test"));
    assert_eq!(p.record_sha256(), &[7; 32]);
    assert_eq!(c.into_repository().calls, 1);
}
#[test]
fn core_uncertainty_latches_writes_without_retry() {
    let mut c = Catalog::new(Double { created: Some(Err(CatalogError::Uncertain)), ..Double::default() });
    let id = "00000000000000000000000000000001";
    assert_eq!(c.create(id, "test", "planned", 42), Err(CatalogError::Uncertain));
    assert_eq!(c.create(id, "test", "planned", 42), Err(CatalogError::Uncertain));
    assert_eq!(c.into_repository().calls, 1);
}
#[test]
fn core_rejects_mismatched_repository_identity() {
    let mut c = Catalog::new(Double { created: Some(Ok(row(2))), ..Double::default() });
    let id = "00000000000000000000000000000001";
    assert_eq!(c.create(id, "test", "planned", 42), Err(CatalogError::Integrity));
    assert_eq!(c.create(id, "test", "planned", 42), Err(CatalogError::Integrity));
    assert_eq!(c.into_repository().calls, 1);
    let mut c = Catalog::new(Double { got: Some(row(2)), ..Double::default() });
    assert_eq!(c.get(request(1, "test").id()), Err(CatalogError::Integrity));
}
#[test]
fn core_pagination_rejects_bad_repository_results() {
    let cursor = request(1, "test").id();
    let limit = PageLimit::new(2).unwrap();
    for listed in [vec![row(1)], vec![row(3), row(2)], vec![row(2), row(2)], vec![row(2), row(3), row(4)]] {
        let mut c = Catalog::new(Double { listed, ..Double::default() });
        assert_eq!(c.list(Some(cursor), limit), Err(CatalogError::Integrity));
    }
    let mut c = Catalog::new(Double { listed: vec![row(2), row(3)], ..Double::default() });
    assert_eq!(c.list(Some(cursor), limit).unwrap(), vec![row(2), row(3)]);
}
#[test]
fn core_conflict_propagates_without_retry() {
    let mut c = Catalog::new(Double { created: Some(Err(CatalogError::Conflict)), ..Double::default() });
    assert_eq!(c.create("00000000000000000000000000000001", "test", "planned", 42), Err(CatalogError::Conflict));
    assert_eq!(c.into_repository().calls, 1);
}
