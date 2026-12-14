#![forbid(unsafe_code)]
//! CP003A storage integration fixtures. Only this test executable handles fixture commands.
use devman_core::{Catalog, CatalogError, Project};
use devman_domain::{PageLimit, ProjectId};
use devman_storage::SqliteProjectRepository;
use rusqlite::{Connection, OpenFlags, params};
use std::{env, fs, path::{Path, PathBuf}, process::Command};
use std::os::unix::{fs::{PermissionsExt, MetadataExt, DirBuilderExt, symlink}};

const ID: &str = "000102030405060708090a0b0c0d0e0f";
const ID2: &str = "000102030405060708090a0b0c0d0e10";
const ID3: &str = "000102030405060708090a0b0c0d0e11";
const NAME: &str = "Café";
const TIME: i64 = 123456789;
const EXPECTED_DIGEST: &str = "3d779b67638e1e719f66a5fe2ad867b64d048007f20708b992fcc9615e8bbcb3";
const SQL: &str = "CREATE TABLE projects (\n    id BLOB NOT NULL PRIMARY KEY\n        CHECK(length(id) = 16 AND id <> zeroblob(16)),\n    name TEXT NOT NULL\n        CHECK(length(CAST(name AS BLOB)) BETWEEN 1 AND 128),\n    status TEXT NOT NULL CHECK(status = 'planned'),\n    created_utc_us INTEGER NOT NULL CHECK(created_utc_us >= 0),\n    record_sha256 BLOB NOT NULL CHECK(length(record_sha256) = 32)\n) STRICT, WITHOUT ROWID";

mod support;

fn base() -> PathBuf {
    let p = PathBuf::from(env::var_os("DMN_STORAGE_TEST_BASE").expect("dedicated fixture base required"));
    assert!(p.is_absolute() && p.is_dir());
    assert_eq!(fs::symlink_metadata(&p).unwrap().mode() & 0o7777, 0o700);
    assert_eq!(p.file_name().unwrap(), "synthetic-xdg-fixtures");
    p
}
fn root(name: &str) -> PathBuf {
    assert!(name.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_'));
    let p = base().join(name);
    fs::DirBuilder::new().mode(0o700).create(&p).unwrap();
    assert_eq!(fs::metadata(&p).unwrap().mode() & 0o7777, 0o700);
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
    println!("FIXTURE_CHILD_OK:{action}");
}
fn db(root: &Path) -> PathBuf { root.join("devman/projects.sqlite3") }
fn app(root: &Path) -> PathBuf { root.join("devman") }
fn open() -> Catalog<SqliteProjectRepository> { Catalog::new(SqliteProjectRepository::open().expect("catalog open")) }
fn id(s: &str) -> ProjectId { ProjectId::parse(s).unwrap() }
fn limit(n: usize) -> PageLimit { PageLimit::new(n).unwrap() }
fn row(c: &mut Catalog<SqliteProjectRepository>) -> Project { c.create(ID, " \tCafé\u{2003}", "planned", TIME).unwrap() }
fn assert_row(p: &Project) {
    assert_eq!(p.payload().id(), id(ID));
    assert_eq!(p.payload().name().as_str(), NAME);
    assert_eq!(p.payload().status().as_str(), "planned");
    assert_eq!(p.payload().created_utc_us().get(), TIME);
    assert_eq!(p.record_sha256().iter().map(|b| format!("{b:02x}")).collect::<String>(), EXPECTED_DIGEST);
}
fn read_db(root: &Path) -> Connection {
    Connection::open_with_flags(db(root), OpenFlags::SQLITE_OPEN_READ_ONLY).unwrap()
}
fn count(root: &Path) -> i64 { read_db(root).query_row("SELECT count(*) FROM projects", [], |r| r.get(0)).unwrap() }
fn mode(p: &Path, expected: u32) {
    let m = fs::symlink_metadata(p).unwrap();
    assert!(!m.file_type().is_symlink());
    assert_eq!(m.mode() & 0o7777, expected, "{}", p.display());
    if m.is_file() { assert_eq!(m.nlink(), 1); }
}
fn raw_schema(root: &Path) {
    let conn = read_db(root);
    let sql: String = conn.query_row("SELECT sql FROM sqlite_schema WHERE name='projects' AND type='table'", [], |r| r.get(0)).unwrap();
    assert_eq!(sql.trim_end_matches(';'), SQL);
    let n: i64 = conn.query_row("SELECT count(*) FROM sqlite_schema", [], |r| r.get(0)).unwrap();
    assert_eq!(n, 1);
    let version: i64 = conn.query_row("PRAGMA user_version", [], |r| r.get(0)).unwrap();
    let marker: i64 = conn.query_row("PRAGMA application_id", [], |r| r.get(0)).unwrap();
    let journal: String = conn.query_row("PRAGMA journal_mode", [], |r| r.get(0)).unwrap();
    assert_eq!((version, marker, journal.as_str()), (1, 1145916977, "wal"));
}

#[test]
fn c1_t01_t16_fresh_schema_and_modes() {
    if support::ran_in_child() { return; }
    let r=root("fresh"); child(&r,"fresh"); raw_schema(&r); assert_eq!(count(&r),1);
}
#[test]
fn c1_t02_t03_create_then_separate_process_restart() {
    if support::ran_in_child() { return; }
    let r=root("restart"); child(&r,"create"); child(&r,"restart"); assert_eq!(count(&r),1);
}
#[test]
fn c1_t04_read_order_and_stability() {
    if support::ran_in_child() { return; }
    let r=root("order"); child(&r,"order"); assert_eq!(count(&r),3);
}
#[test]
fn c1_t05_invalid_input_no_rows() {
    if support::ran_in_child() { return; }
    let r=root("invalid"); child(&r,"invalid"); assert_eq!(count(&r),0);
}
#[test]
fn c1_t06_sql_shaped_name_inert() {
    if support::ran_in_child() { return; }
    let r=root("injection"); child(&r,"injection"); raw_schema(&r); assert_eq!(count(&r),1);
}
#[test]
fn c1_t07_idempotent_and_conflict_after_restart() {
    if support::ran_in_child() { return; }
    let r=root("idempotent"); child(&r,"create"); child(&r,"replay"); assert_eq!(count(&r),1);
}
#[test]
fn c1_t10_separate_process_lock_busy() {
    if support::ran_in_child() { return; }
    let r=root("ownership"); child(&r,"hold"); child(&r,"restart");
}
#[test]
fn c1_t11_corrupt_existing_bytes_preserved() {
    if support::ran_in_child() { return; }
    let r=root("corrupt"); fs::DirBuilder::new().mode(0o700).create(app(&r)).unwrap(); support::write_private(db(&r), b"not SQLite");
    child(&r,"reject_open"); assert_eq!(fs::read(db(&r)).unwrap(), b"not SQLite");
}
#[test]
fn c1_t11_empty_existing_database_not_initialized() {
    if support::ran_in_child() { return; }
    let r=root("empty"); fs::DirBuilder::new().mode(0o700).create(app(&r)).unwrap(); support::write_private(db(&r), b"");
    child(&r,"reject_open"); assert_eq!(fs::metadata(db(&r)).unwrap().len(),0);
}
#[test]
fn c1_t11_wrong_version_and_schema_preserved() {
    if support::ran_in_child() { return; }
    for (fixture, version, marker, schema) in [("wrong_version",2,1145916977,SQL),("wrong_marker",1,1,SQL),("wrong_schema",1,1145916977,"CREATE TABLE projects(id INTEGER PRIMARY KEY)")] {
        let r=root(fixture); fs::DirBuilder::new().mode(0o700).create(app(&r)).unwrap(); support::write_private(db(&r), b"");
        { let c=Connection::open(db(&r)).unwrap(); c.execute_batch(schema).unwrap(); c.pragma_update(None,"user_version",version).unwrap(); c.pragma_update(None,"application_id",marker).unwrap(); }
        let before=fs::read(db(&r)).unwrap(); child(&r,"reject_open"); assert_eq!(fs::read(db(&r)).unwrap(),before);
    }
}
#[test]
fn c1_t11_tampered_digest_get_list_fail_closed() {
    if support::ran_in_child() { return; }
    let r=root("tamper"); child(&r,"create");
    { let c=Connection::open(db(&r)).unwrap(); c.execute("UPDATE projects SET record_sha256=zeroblob(32)",[]).unwrap(); }
    child(&r,"tamper"); assert_eq!(count(&r),1);
}
#[test]
fn c1_t13_t16_symlink_app_and_permissive_app() {
    if support::ran_in_child() { return; }
    let r=root("symlink_app"); let outside=root("outside_app"); support::write_private(outside.join("sentinel"),b"unchanged");
    symlink(&outside,app(&r)).unwrap(); child(&r,"unsafe"); assert_eq!(fs::read(outside.join("sentinel")).unwrap(),b"unchanged"); assert_eq!(fs::read_dir(&outside).unwrap().count(),1);
    let r=root("permissive_app"); fs::DirBuilder::new().mode(0o700).create(app(&r)).unwrap(); fs::set_permissions(app(&r),fs::Permissions::from_mode(0o755)).unwrap(); child(&r,"unsafe"); mode(&app(&r),0o755); assert!(!db(&r).exists());
}
#[test]
fn c1_t13_symlink_hardlink_and_nonregular_db() {
    if support::ran_in_child() { return; }
    for (fixture, kind) in [("symlink_db",0),("hardlink_db",1),("directory_db",2),("symlink_sidecar",3),("symlink_lock",4)] {
        let r=root(fixture); let outside=root(&format!("{fixture}_outside")); let sentinel=outside.join("sentinel"); support::write_private(&sentinel,b"unchanged"); fs::DirBuilder::new().mode(0o700).create(app(&r)).unwrap();
        match kind {0=>symlink(&sentinel,db(&r)).unwrap(),1=>fs::hard_link(&sentinel,db(&r)).unwrap(),2=>fs::create_dir(db(&r)).unwrap(),3=>symlink(&sentinel,app(&r).join("projects.sqlite3-wal")).unwrap(),4=>symlink(&sentinel,app(&r).join("projects.lock")).unwrap(),_=>unreachable!()}
        child(&r,"unsafe"); assert_eq!(fs::read(&sentinel).unwrap(),b"unchanged");
    }
}
#[test]
fn c1_t15_strict_noncoercible_value_and_runtime_version() {
    if support::ran_in_child() { return; }
    let r=root("strict"); child(&r,"create");
    let c=Connection::open(db(&r)).unwrap();
    let version:String=c.query_row("SELECT sqlite_version()",[],|r|r.get(0)).unwrap(); assert_eq!(version,"3.54.1");
    let source:String=c.query_row("SELECT sqlite_source_id()",[],|r|r.get(0)).unwrap(); assert!(!source.is_empty()); println!("FIXTURE_SQLITE_SOURCE_ID:{source}");
    assert!(c.execute("INSERT INTO projects VALUES (?1,?2,'planned',0,zeroblob(32))",params![&[9u8;16][..],&[0xffu8][..]]).is_err());
    assert_eq!(count(&r),1);
}

#[test]
#[ignore = "child entry; only launched by parent fixture tests"]
fn storage_fixture_child() {
    let r=PathBuf::from(env::var_os("XDG_DATA_HOME").expect("test XDG root"));
    assert_eq!(r.parent(),Some(base().as_path()));
    assert!(r.is_dir() && !r.is_symlink());
    let action=env::var("DMN_STORAGE_FIXTURE_ACTION").expect("test fixture action");
    match action.as_str() {
        "fresh"=> { let mut c=open(); assert!(c.list(None,limit(100)).unwrap().is_empty()); assert_row(&row(&mut c)); mode(&app(&r),0o700); for f in ["projects.sqlite3","projects.lock","projects.sqlite3-wal","projects.sqlite3-shm"] {mode(&app(&r).join(f),0o600);} raw_schema(&r); }
        "create"=>{let mut c=open(); assert_row(&row(&mut c)); assert_row(&c.get(id(ID)).unwrap().unwrap());}
        "restart"=>{let mut c=open(); assert_row(&c.get(id(ID)).unwrap().unwrap()); assert_eq!(c.list(None,limit(100)).unwrap().len(),1);}
        "order"=>{let mut c=open(); c.create(ID3,"three","planned",3).unwrap(); c.create(ID2,"two","planned",2).unwrap(); row(&mut c); let all=c.list(None,limit(100)).unwrap(); assert_eq!(all.iter().map(|p: &Project|p.payload().id()).collect::<Vec<_>>(),vec![id(ID),id(ID2),id(ID3)]); assert_eq!(c.list(None,limit(1)).unwrap(),all[..1]); assert_eq!(c.list(Some(id(ID)),limit(2)).unwrap(),all[1..]); assert!(c.list(Some(id(ID3)),limit(1)).unwrap().is_empty()); assert_eq!(c.get(id(ID)).unwrap(),Some(all[0].clone())); assert_eq!(c.list(None,limit(100)).unwrap(),all);}
        "invalid"=>{let mut c=open(); let too_long="é".repeat(65); for (i,n,s,t) in [("bad","ok","planned",0),("00000000000000000000000000000000","ok","planned",0),(ID," ","planned",0),(ID,too_long.as_str(),"planned",0),(ID,"a\0b","planned",0),(ID,"ok","running",0),(ID,"ok","planned",-1)] {assert!(matches!(c.create(i,n,s,t),Err(CatalogError::Validation(_))));} assert!(PageLimit::new(0).is_err()); assert!(PageLimit::new(101).is_err()); assert!(c.list(None,limit(100)).unwrap().is_empty());}
        "injection"=>{let mut c=open(); let n="x'); DROP TABLE projects; --"; let p=c.create(ID,n,"planned",0).unwrap(); assert_eq!(p.payload().name().as_str(),n); assert_eq!(c.get(id(ID)).unwrap(),Some(p));}
        "replay"=>{let mut c=open(); let a=row(&mut c); let b=c.create(ID,NAME,"planned",TIME).unwrap(); assert_eq!(a,b); assert_eq!(c.create(ID,"different","planned",TIME),Err(CatalogError::Conflict)); assert_eq!(c.list(None,limit(100)).unwrap(),vec![a]);}
        "hold"=>{let mut c=open(); row(&mut c); child(&r,"busy"); assert_row(&c.get(id(ID)).unwrap().unwrap());}
        "busy"=>assert!(matches!(SqliteProjectRepository::open(),Err(CatalogError::Busy))),
        "reject_open"=>assert!(SqliteProjectRepository::open().is_err()),
        "unsafe"=>assert!(matches!(SqliteProjectRepository::open(),Err(CatalogError::UnsafePath))),
        "tamper"=>{let mut c=open(); assert_eq!(c.get(id(ID)),Err(CatalogError::Integrity)); assert_eq!(c.list(None,limit(100)),Err(CatalogError::Integrity)); assert_eq!(c.create(ID2,"new","planned",0),Err(CatalogError::Integrity));}
        _=>panic!("unknown test fixture"),
    }
    println!("FIXTURE_OK:{action}");
}
