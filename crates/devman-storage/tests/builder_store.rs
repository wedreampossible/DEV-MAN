#![forbid(unsafe_code)]
//! Alpha 0.2 Project Builder store fixtures. Every store is opened in a child
//! process with its own synthetic `XDG_DATA_HOME`; no real user data is touched.
use devman_core::{Catalog, CatalogError, builder::{BuilderError, InventoryItem, Plan, PlanRequirement, evaluate, templates}};
use devman_domain::{ProjectId, builder::{ComponentKind, Decision, InventoryDraft, MatchStatus, RecordId}};
use devman_storage::{SqliteBuilderStore, SqliteProjectRepository};
use rusqlite::{Connection, OpenFlags};
use std::{env, fs, os::unix::fs::{MetadataExt, PermissionsExt}, path::{Path, PathBuf}, process::Command};

const PROJECT: &str = "000102030405060708090a0b0c0d0e0f";
const OTHER_PROJECT: &str = "000102030405060708090a0b0c0d0e10";
const SIMILAR: &str = "00000000000000000000000000000001";
const UNKNOWN: &str = "00000000000000000000000000000002";
const SOFTWARE: &str = "00000000000000000000000000000003";
const ABSENT: &str = "00000000000000000000000000000004";
const TEMPLATE: &str = "local-ai-workstation";
const TIME: i64 = 1_700_000_000_000_000;
const BUILDER_APPLICATION_ID: i64 = 1145913905;

mod support;

fn base() -> PathBuf {
    let p = PathBuf::from(env::var_os("DMN_STORAGE_TEST_BASE").expect("dedicated fixture base required"));
    assert!(p.is_absolute() && p.is_dir());
    assert_eq!(fs::symlink_metadata(&p).unwrap().mode() & 0o7777, 0o700);
    assert_eq!(p.file_name().unwrap(), "synthetic-xdg-fixtures");
    p
}
fn root(name: &str) -> PathBuf {
    assert!(name.starts_with("builder_") && name.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_'));
    let p = base().join(name);
    fs::create_dir(&p).unwrap();
    fs::set_permissions(&p, fs::Permissions::from_mode(0o700)).unwrap();
    p
}
fn child(root: &Path, action: &str) {
    assert_eq!(root.parent(), Some(base().as_path()));
    let result = Command::new(env::current_exe().unwrap())
        .args(["--ignored", "--exact", "storage_fixture_child", "--nocapture"])
        .env("XDG_DATA_HOME", root)
        .env("DMN_STORAGE_FIXTURE_ACTION", action)
        .output().unwrap();
    let stdout = String::from_utf8_lossy(&result.stdout);
    assert!(result.status.success() && stdout.contains(&format!("FIXTURE_OK:{action}")),
        "child {action} failed: {stdout}\n{}", String::from_utf8_lossy(&result.stderr));
}
fn app(root: &Path) -> PathBuf { root.join("devman") }
fn builder_db(root: &Path) -> PathBuf { app(root).join("builder.sqlite3") }
fn catalog_db(root: &Path) -> PathBuf { app(root).join("projects.sqlite3") }
fn project(s: &str) -> ProjectId { ProjectId::parse(s).unwrap() }
fn record(s: &str) -> RecordId { RecordId::parse(s).unwrap() }
fn draft(kind: &str, name: &str, quantity: i64, identified: bool) -> InventoryDraft {
    InventoryDraft::parse(kind, name, "", "", quantity, "", "", identified, "unverified").unwrap()
}
fn store(now: i64) -> SqliteBuilderStore { SqliteBuilderStore::open(now).expect("builder store open") }
fn number(db: &Path, sql: &str) -> i64 {
    Connection::open_with_flags(db, OpenFlags::SQLITE_OPEN_READ_ONLY).unwrap().query_row(sql, [], |r| r.get(0)).unwrap()
}
fn private_file(p: &Path) {
    let m = fs::symlink_metadata(p).unwrap();
    assert!(m.is_file() && m.nlink() == 1 && m.mode() & 0o7777 == 0o600, "{}", p.display());
}
/// The first hardware requirement that has matching keywords.
fn target(plan: &Plan) -> &PlanRequirement {
    plan.requirements.iter().find(|r| r.requirement.kind == ComponentKind::Hardware && !r.requirement.keywords.is_empty()).unwrap()
}
fn status(s: &SqliteBuilderStore, inventory: &[InventoryItem]) -> MatchStatus {
    evaluate(target(&s.plan(project(PROJECT)).unwrap().unwrap()), inventory).status
}

fn init() {
    let mut s = store(TIME);
    let found = s.templates().unwrap();
    assert_eq!(found.iter().map(|t| t.id.as_str()).collect::<Vec<_>>(), templates::library().iter().map(|t| t.id).collect::<Vec<_>>());
    assert_eq!(found.len(), 7);
    for (stored, source) in found.iter().zip(templates::library()) {
        assert_eq!((stored.version, stored.name.as_str(), stored.category.as_str()), (source.version, source.name, source.category));
        assert_eq!(stored.prerequisites, source.prerequisites);
        assert_eq!(stored.requirements.iter().map(|r| (r.key.as_str(), r.kind, r.quantity, r.optional, r.keywords.iter().map(String::as_str).collect::<Vec<_>>())).collect::<Vec<_>>(),
            source.requirements.iter().map(|r| (r.key, r.kind, r.quantity, r.optional, r.keywords.to_vec())).collect::<Vec<_>>());
        assert_eq!(stored.tasks.iter().map(|t| (t.key.as_str(), t.phase.as_str(), t.title.as_str(), t.detail.as_str())).collect::<Vec<_>>(),
            source.tasks.iter().map(|t| (t.key, t.phase, t.title, t.detail)).collect::<Vec<_>>());
    }
    assert!(s.plans().unwrap().is_empty() && s.inventory(true).unwrap().is_empty());
    assert_eq!(s.plan(project(PROJECT)).unwrap(), None);

    let source = found.iter().find(|t| t.id == TEMPLATE).unwrap();
    assert_eq!(s.create_plan(project(PROJECT), "no-such-template", TIME + 1), Err(BuilderError::NotFound("template")));
    assert!(matches!(s.create_plan(project(PROJECT), "Not Valid", TIME + 1), Err(BuilderError::Validation(_))));
    assert_eq!(s.create_plan(project(PROJECT), TEMPLATE, -1), Err(BuilderError::Store(CatalogError::Configuration)));
    let plan = s.create_plan(project(PROJECT), TEMPLATE, TIME + 1).unwrap();
    assert_eq!((plan.summary.template_id.as_str(), plan.summary.template_version, plan.summary.tasks_total, plan.summary.tasks_done),
        (TEMPLATE, source.version, source.tasks.len() as u32, 0));
    assert_eq!(plan.prerequisites, source.prerequisites);
    assert_eq!(plan.requirements.iter().map(|r| r.requirement.clone()).collect::<Vec<_>>(), source.requirements);
    assert_eq!(plan.tasks.iter().map(|t| t.task.clone()).collect::<Vec<_>>(), source.tasks);
    assert!(plan.tasks.iter().all(|t| t.completed_utc_us.is_none()) && plan.requirements.iter().all(|r| r.links.is_empty()));
    assert_eq!(s.create_plan(project(PROJECT), TEMPLATE, TIME + 2), Err(BuilderError::Conflict("project already has a build plan")));

    // Matching: nothing owned is missing; a similar name is only a candidate.
    let requirement = target(&plan).clone();
    assert_eq!(status(&s, &[]), MatchStatus::Missing);
    let similar = s.create_item(record(SIMILAR), &draft("hardware", &format!("Shelf {}", requirement.requirement.keywords[0]), 1, true), TIME + 3).unwrap();
    assert_eq!((similar.revision, similar.retired, similar.created_utc_us), (1, false, TIME + 3));
    assert_eq!(s.create_item(record(SIMILAR), &similar.draft, TIME + 3), Err(BuilderError::Conflict("inventory item already exists")));
    s.create_item(record(UNKNOWN), &draft("hardware", "Unlabelled part", 1, false), TIME + 3).unwrap();
    s.create_item(record(SOFTWARE), &draft("software", "Notes application", 1, true), TIME + 3).unwrap();
    let inventory = s.inventory(false).unwrap();
    assert_eq!(inventory.len(), 3);
    let evaluation = evaluate(&requirement, &inventory);
    assert_eq!((evaluation.status, evaluation.candidates.as_slice(), evaluation.confirmed.len()), (MatchStatus::Possible, [record(SIMILAR)].as_slice(), 0));

    // Manual decisions only, and only where the rules allow them.
    let p = project(PROJECT);
    assert_eq!(s.set_decision(p, requirement.id, record(UNKNOWN), Some(Decision::Confirmed), TIME + 4),
        Err(BuilderError::Conflict("an unidentified component cannot be confirmed compatible")));
    assert_eq!(s.set_decision(p, requirement.id, record(SOFTWARE), Some(Decision::Confirmed), TIME + 4),
        Err(BuilderError::Conflict("inventory item kind differs from the requirement")));
    assert_eq!(s.set_decision(p, requirement.id, record(ABSENT), Some(Decision::Confirmed), TIME + 4), Err(BuilderError::NotFound("inventory item")));
    assert_eq!(s.set_decision(project(OTHER_PROJECT), requirement.id, record(SIMILAR), Some(Decision::Confirmed), TIME + 4), Err(BuilderError::NotFound("requirement")));
    assert_eq!(status(&s, &inventory), MatchStatus::Possible);
    s.set_decision(p, requirement.id, record(UNKNOWN), Some(Decision::Incompatible), TIME + 4).unwrap();
    s.set_decision(p, requirement.id, record(SIMILAR), Some(Decision::Incompatible), TIME + 4).unwrap();
    assert_eq!(status(&s, &inventory), MatchStatus::Incompatible);
    s.set_decision(p, requirement.id, record(SIMILAR), Some(Decision::Confirmed), TIME + 5).unwrap();
    assert_eq!(status(&s, &inventory), MatchStatus::Confirmed);

    // Tasks: complete, repeat, reopen.
    let (first, second) = (plan.tasks[0].id, plan.tasks[1].id);
    assert_eq!(s.set_task(p, first, true, TIME + 6).unwrap().completed_utc_us, Some(TIME + 6));
    assert_eq!(s.set_task(p, first, true, TIME + 7).unwrap().completed_utc_us, Some(TIME + 6));
    assert_eq!(s.set_task(p, second, true, TIME + 7).unwrap().completed_utc_us, Some(TIME + 7));
    assert_eq!(s.set_task(p, second, false, TIME + 8).unwrap().completed_utc_us, None);
    assert_eq!(s.set_task(project(OTHER_PROJECT), first, true, TIME + 8), Err(BuilderError::NotFound("task")));
    let summaries = s.plans().unwrap();
    assert_eq!(summaries.len(), 1);
    assert_eq!((summaries[0].project, summaries[0].tasks_done, summaries[0].created_utc_us, summaries[0].updated_utc_us), (p, 1, TIME + 1, TIME + 8));
}

fn reopen() {
    let mut s = store(TIME + 100);
    let p = project(PROJECT);
    assert_eq!(s.templates().unwrap().len(), 7);
    let plan = s.plan(p).unwrap().expect("plan persisted");
    assert_eq!(plan.tasks[0].completed_utc_us, Some(TIME + 6));
    assert_eq!(plan.tasks[1].completed_utc_us, None);
    assert_eq!((plan.summary.tasks_done, plan.summary.updated_utc_us), (1, TIME + 8));
    let requirement = target(&plan).clone();
    assert_eq!(requirement.links.len(), 2);
    let inventory = s.inventory(false).unwrap();
    assert_eq!(inventory.iter().map(|i| i.id).collect::<Vec<_>>(), [record(SIMILAR), record(UNKNOWN), record(SOFTWARE)]);
    assert!(!inventory[1].draft.identified);
    assert_eq!(evaluate(&requirement, &inventory).status, MatchStatus::Confirmed);

    // Revisions: optimistic concurrency, unchanged saves, retire without delete.
    let similar = inventory[0].clone();
    let mut changed = similar.draft.clone();
    changed.quantity = 3;
    assert_eq!(s.update_item(similar.id, 1, &similar.draft, false, TIME + 101).unwrap().revision, 1);
    let updated = s.update_item(similar.id, 1, &changed, false, TIME + 101).unwrap();
    assert_eq!((updated.revision, updated.draft.quantity, updated.created_utc_us, updated.updated_utc_us), (2, 3, TIME + 3, TIME + 101));
    assert_eq!(s.update_item(similar.id, 1, &changed, false, TIME + 102), Err(BuilderError::Conflict("inventory item changed since it was loaded")));
    assert_eq!(s.update_item(record(ABSENT), 1, &changed, false, TIME + 102), Err(BuilderError::NotFound("inventory item")));
    assert!(s.update_item(similar.id, 2, &changed, true, TIME + 102).unwrap().retired);
    assert_eq!(s.set_decision(p, requirement.id, similar.id, Some(Decision::Incompatible), TIME + 103),
        Err(BuilderError::Conflict("a retired inventory item cannot be matched")));
    assert_eq!((s.inventory(false).unwrap().len(), s.inventory(true).unwrap().len()), (2, 3));
    // The confirmed item is retired, so only the incompatible decision remains.
    assert_eq!(status(&s, &s.inventory(false).unwrap()), MatchStatus::Incompatible);
    s.set_decision(p, requirement.id, record(UNKNOWN), None, TIME + 104).unwrap();
    s.set_decision(p, requirement.id, record(UNKNOWN), None, TIME + 105).unwrap();
    assert_eq!(status(&s, &s.inventory(false).unwrap()), MatchStatus::Missing);
}

fn catalog() -> Catalog<SqliteProjectRepository> { Catalog::new(SqliteProjectRepository::open().expect("catalog open")) }
fn catalog_create() { catalog().create(PROJECT, "Existing project", "planned", TIME).unwrap(); }
fn catalog_builder() {
    let mut s = store(TIME);
    let plan = s.create_plan(project(PROJECT), TEMPLATE, TIME + 1).unwrap();
    s.set_task(project(PROJECT), plan.tasks[0].id, true, TIME + 2).unwrap();
    s.create_item(record(SIMILAR), &draft("software", "Git", 1, true), TIME + 2).unwrap();
}
fn catalog_both() {
    // Both stores are held open together, as the desktop application does.
    let mut catalog = catalog();
    let s = store(TIME + 10);
    let found = catalog.get(project(PROJECT)).unwrap().expect("project kept");
    assert_eq!(found.payload().name().as_str(), "Existing project");
    assert_eq!(s.plan(project(PROJECT)).unwrap().unwrap().summary.tasks_done, 1);
}
fn rejected() {
    assert_eq!(SqliteBuilderStore::open(TIME).err(), Some(CatalogError::IncompatibleSchema));
}
fn empty() {
    let s = store(TIME);
    assert_eq!(s.templates().unwrap().len(), 7);
}

#[test]
#[ignore = "fixture child; started only by the tests in this file"]
fn storage_fixture_child() {
    let root = PathBuf::from(env::var_os("XDG_DATA_HOME").expect("test XDG root"));
    assert_eq!(root.parent(), Some(base().as_path()));
    assert!(root.is_dir() && !root.is_symlink());
    let action = env::var("DMN_STORAGE_FIXTURE_ACTION").expect("fixture action required");
    match action.as_str() {
        "init" => init(), "reopen" => reopen(),
        "catalog_create" => catalog_create(), "catalog_builder" => catalog_builder(), "catalog_both" => catalog_both(),
        "rejected" => rejected(), "empty" => empty(),
        "parts" => parts_lifecycle(),
        other => panic!("unknown fixture action {other}"),
    }
    println!("FIXTURE_OK:{action}");
}

#[test]
fn builder_state_persists_across_restart() {
    if support::ran_in_child() { return; }
    let root = root("builder_lifecycle");
    child(&root, "init");
    let db = builder_db(&root);
    private_file(&db);
    private_file(&app(&root).join("builder.lock"));
    assert!(!catalog_db(&root).exists(), "the builder store must not create the project catalog");
    assert_eq!(number(&db, "PRAGMA application_id"), BUILDER_APPLICATION_ID);
    assert_eq!(number(&db, "PRAGMA user_version"), 2);
    assert_eq!(number(&db, "SELECT count(*) FROM templates"), 7);
    child(&root, "reopen");
    assert_eq!(number(&db, "SELECT count(*) FROM templates"), 7);
    assert_eq!(number(&db, "SELECT count(*) FROM inventory_items"), 3);
    // History is kept: three revisions of the edited item, and every change is an event.
    assert_eq!(number(&db, "SELECT count(*) FROM inventory_revisions WHERE item_id=x'00000000000000000000000000000001'"), 3);
    assert_eq!(number(&db, "SELECT count(*) FROM events WHERE entity='task'"), 3);
    assert_eq!(number(&db, "SELECT count(*) FROM events WHERE entity='inventory'"), 5);
    assert_eq!(number(&db, "SELECT count(*) FROM events WHERE entity='requirement'"), 4);
    assert_eq!(number(&db, "SELECT count(*) FROM events WHERE entity='plan' AND action='created'"), 1);
    assert_eq!(number(&db, "SELECT count(*) FROM plan_requirements WHERE depends_on IS NOT NULL OR substitutes_for IS NOT NULL"), 0);
}

#[test]
fn builder_leaves_project_catalog_unchanged() {
    if support::ran_in_child() { return; }
    let root = root("builder_catalog");
    child(&root, "catalog_create");
    let before = fs::read(catalog_db(&root)).unwrap();
    child(&root, "catalog_builder");
    assert_eq!(fs::read(catalog_db(&root)).unwrap(), before, "projects.sqlite3 changed while using the builder store");
    assert_eq!(number(&catalog_db(&root), "SELECT count(*) FROM sqlite_schema"), 1);
    child(&root, "catalog_both");
    assert_eq!(number(&catalog_db(&root), "SELECT count(*) FROM projects"), 1);
}

#[test]
fn builder_refuses_unknown_databases_unchanged() {
    if support::ran_in_child() { return; }
    let cases = [
        ("builder_newer", format!("PRAGMA application_id={BUILDER_APPLICATION_ID}; PRAGMA user_version=99; CREATE TABLE future(value);")),
        ("builder_foreign", "PRAGMA application_id=1145916977; PRAGMA user_version=1; CREATE TABLE projects(value);".to_owned()),
        ("builder_unmarked", "CREATE TABLE notes(value); INSERT INTO notes VALUES ('keep');".to_owned()),
    ];
    for (name, sql) in cases {
        let root = root(name);
        fs::create_dir(app(&root)).unwrap();
        fs::set_permissions(app(&root), fs::Permissions::from_mode(0o700)).unwrap();
        let db = builder_db(&root);
        Connection::open(&db).unwrap().execute_batch(&sql).unwrap();
        fs::set_permissions(&db, fs::Permissions::from_mode(0o600)).unwrap();
        let before = fs::read(&db).unwrap();
        child(&root, "rejected");
        assert_eq!(fs::read(&db).unwrap(), before, "{name} was modified");
        for sidecar in ["builder.sqlite3-wal", "builder.sqlite3-shm", "builder.sqlite3-journal"] { assert!(!app(&root).join(sidecar).exists()); }
    }
    // A zero-length file, as left by an interrupted first start, is initialized.
    let root = root("builder_empty");
    fs::create_dir(app(&root)).unwrap();
    fs::set_permissions(app(&root), fs::Permissions::from_mode(0o700)).unwrap();
    fs::write(builder_db(&root), b"").unwrap();
    fs::set_permissions(builder_db(&root), fs::Permissions::from_mode(0o600)).unwrap();
    child(&root, "empty");
    assert_eq!(number(&builder_db(&root), "PRAGMA user_version"), 2);
}

/// This exercises the same transaction entry points the desktop uses. Start
/// with an existing, populated v1 bill-less plan and leave the catalog alone.
fn parts_lifecycle() {
    use devman_domain::builder::BuildStage;
    use devman_storage::PartCounts;
    let mut s = store(TIME + 50);
    let project_id = project(PROJECT);
    let a = record(UNKNOWN);
    let b = record(ABSENT);
    let counts = |planned, used| PartCounts { planned, used };
    let qty = |s: &SqliteBuilderStore, id| {
        s.inventory(true).unwrap().into_iter().find(|line| line.id == id).unwrap().draft.quantity
    };

    assert_eq!(s.plan(project_id).unwrap().unwrap().summary.tasks_done, 1);
    assert_eq!(s.parts(project_id).unwrap().0, BuildStage::Planning);
    assert!(s.parts(project_id).unwrap().1.is_empty());
    assert!(s.set_part(project_id, record(SIMILAR), counts(0,0), counts(1,0), TIME).is_err()); // old software record
    s.create_item(a, &draft("hardware","Standoff",4,true), TIME).unwrap();
    s.create_item(b, &draft("hardware","Washer",1,true), TIME).unwrap();

    s.set_part(project_id,a,counts(0,0),counts(3,1),TIME).unwrap();
    s.set_part(project_id,a,counts(0,0),counts(3,1),TIME).unwrap(); // lost acknowledgement
    assert_eq!(qty(&s,a),3);
    assert!(s.set_part(project_id,a,counts(0,0),counts(4,1),TIME).is_err());
    assert!(s.set_part(project_id,a,counts(3,1),counts(2,0),TIME).is_err());
    assert!(s.restock().unwrap().is_empty());

    s.set_part(project_id,b,counts(0,0),counts(2,0),TIME).unwrap();
    assert!(s.finish_build(project_id,BuildStage::Built,TIME).is_err());
    // The first line was in stock but the second was short. Both rollback.
    assert_eq!((qty(&s,a),qty(&s,b)),(3,1));
    assert_eq!(s.parts(project_id).unwrap().0,BuildStage::Planning);
    assert!(s.restock().unwrap().is_empty());

    s.set_part(project_id,b,counts(2,0),counts(1,0),TIME).unwrap();
    s.finish_build(project_id,BuildStage::Built,TIME).unwrap();
    s.finish_build(project_id,BuildStage::Built,TIME).unwrap();
    assert_eq!((qty(&s,a),qty(&s,b)),(1,0));
    assert_eq!(s.restock().unwrap().len(),2);
    assert!(s.set_part(project_id,a,counts(3,3),counts(4,3),TIME).is_err());

    s.receive_part(project_id,a,0,1,TIME).unwrap();
    s.receive_part(project_id,a,0,1,TIME).unwrap();
    assert!(s.receive_part(project_id,a,0,2,TIME).is_err());
    assert!(s.receive_part(project_id,a,1,4,TIME).is_err());
    assert_eq!(qty(&s,a),2);
    s.finish_build(project_id,BuildStage::Sold,TIME).unwrap();
    s.finish_build(project_id,BuildStage::Built,TIME).unwrap(); // late duplicate
    drop(s);

    let mut s=store(TIME+100);
    assert_eq!(s.parts(project_id).unwrap().0,BuildStage::Sold);
    let restock=s.restock().unwrap();
    assert_eq!(restock.len(),2);
    let line=restock.iter().find(|r| r.part.item==a).unwrap();
    assert_eq!((line.part.counts.used,line.part.received),(3,1));
    s.receive_part(project_id,a,1,3,TIME).unwrap();
    s.receive_part(project_id,b,0,1,TIME).unwrap();
    assert!(s.restock().unwrap().is_empty());
    assert_eq!((qty(&s,a),qty(&s,b)),(4,1));

    let other=project(OTHER_PROJECT);
    s.create_plan(other,TEMPLATE,TIME).unwrap();
    s.set_part(other,a,counts(0,0),counts(1,0),TIME).unwrap();
    s.finish_build(other,BuildStage::Sold,TIME).unwrap();
    assert_eq!(qty(&s,a),3);
    let lines=s.restock().unwrap();
    assert_eq!(lines.len(),1);
    assert_eq!(lines[0].project,other);
}

#[test]
fn migrate_populated_v1_and_track_project_stock_exactly_once() {
    if support::ran_in_child() { return; }
    let root=root("builder_parts_migration");
    child(&root,"catalog_create");
    child(&root,"catalog_builder");
    let old_catalog=fs::read(catalog_db(&root)).unwrap();
    let db=builder_db(&root);
    // The additive v2 migration only adds this table, its index, and the
    // stage column. Strip those from the fixture to reproduce a populated v1.
    let c=Connection::open(&db).unwrap();
    c.execute_batch("DROP TABLE project_parts; ALTER TABLE plans DROP COLUMN build_stage; PRAGMA user_version=1;").unwrap();
    drop(c);
    child(&root,"parts");
    assert_eq!(number(&db,"PRAGMA user_version"),2);
    assert_eq!(number(&db,"SELECT count(*) FROM events WHERE action='received'"),3);
    assert_eq!(number(&db,"SELECT count(*) FROM pragma_foreign_key_check"),0);
    assert_eq!(fs::read(catalog_db(&root)).unwrap(),old_catalog);
}
