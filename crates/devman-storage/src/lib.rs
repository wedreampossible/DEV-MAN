#![forbid(unsafe_code)]
//! CP003A single-owner synthetic project catalog. No execution or IPC authority.
use devman_core::{CatalogError as E, CreateProject, Project, ProjectRepository};
use devman_domain::{PageLimit, ProjectId};
use rusqlite::{Connection, OpenFlags, Row, config::DbConfig, params};
use sha2::{Digest, Sha256};
use std::{env, fs::{self, File, Metadata, OpenOptions, DirBuilder, TryLockError},
    io::ErrorKind, os::unix::fs::{MetadataExt, OpenOptionsExt, DirBuilderExt},
    path::{Path, PathBuf, Component}, time::Duration};

mod builder;
pub use builder::parts::{PartCounts, ProjectPart, RestockPart};
pub use builder::{MAX_INVENTORY_ITEMS, MAX_LISTED_PLANS, SqliteBuilderStore};

type Result<T> = std::result::Result<T,E>;
const DB: &str = "projects.sqlite3";
const LOCK: &str = "projects.lock";
const SIDECARS: [&str;3] = ["projects.sqlite3-wal", "projects.sqlite3-shm", "projects.sqlite3-journal"];
const SCHEMA: &str = "CREATE TABLE projects (\n    id BLOB NOT NULL PRIMARY KEY\n        CHECK(length(id) = 16 AND id <> zeroblob(16)),\n    name TEXT NOT NULL\n        CHECK(length(CAST(name AS BLOB)) BETWEEN 1 AND 128),\n    status TEXT NOT NULL CHECK(status = 'planned'),\n    created_utc_us INTEGER NOT NULL CHECK(created_utc_us >= 0),\n    record_sha256 BLOB NOT NULL CHECK(length(record_sha256) = 32)\n) STRICT, WITHOUT ROWID";
const SOURCE_ID: &str = "2026-10-16 14:45:20 555e07ef33f69a0957d24d8e555b702464a131d6f1607f4c3c1e4551e8e6ca76";
const SELECT_ONE: &str = "SELECT id,name,status,created_utc_us,record_sha256 FROM projects WHERE id=?1";

fn uid() -> Result<u32> {
    // Linux procfs reports real, effective, saved and filesystem UID.
    let status = fs::read_to_string("/proc/self/status").map_err(|_| E::UnsafePath)?;
    let mut rows = status.lines().filter_map(|s| s.strip_prefix("Uid:"));
    let vals: Vec<u32> = rows.next().ok_or(E::UnsafePath)?.split_whitespace()
        .map(str::parse).collect::<std::result::Result<_,_>>().map_err(|_| E::UnsafePath)?;
    if rows.next().is_some() || vals.len()!=4 || vals[1]==0 || vals[0]!=vals[1] || vals[3]!=vals[1] { return Err(E::UnsafePath); }
    Ok(vals[1])
}
fn meta(p: &Path) -> Result<Option<Metadata>> {
    match fs::symlink_metadata(p) { Ok(m)=>Ok(Some(m)), Err(e) if e.kind()==ErrorKind::NotFound=>Ok(None), Err(_)=>Err(E::UnsafePath) }
}
fn directory(m: &Metadata, uid: u32, private: bool) -> Result<()> {
    let mode=m.mode() & 0o7777;
    if !m.is_dir() || (m.uid()!=uid && m.uid()!=0) || mode & 0o022 !=0 ||
        (private && (m.uid()!=uid || mode!=0o700)) { return Err(E::UnsafePath); }
    Ok(())
}
fn dirs(path: &Path, uid: u32, create: bool) -> Result<()> {
    if !path.is_absolute() || path==Path::new("/") { return Err(E::UnsafePath); }
    let mut current=PathBuf::from("/");
    directory(&fs::symlink_metadata(&current).map_err(|_|E::UnsafePath)?,uid,false)?;
    for comp in path.components() {
        match comp {
            Component::RootDir=>continue,
            Component::Normal(name)=>current.push(name),
            _=>return Err(E::UnsafePath),
        }
        let private=current==path;
        if meta(&current)?.is_none() {
            if !create { return Err(E::UnsafePath); }
            match DirBuilder::new().mode(0o700).create(&current) { Ok(())=>(), Err(e) if e.kind()==ErrorKind::AlreadyExists=>(), Err(_)=>return Err(E::UnsafePath) }
        }
        directory(&meta(&current)?.ok_or(E::UnsafePath)?,uid,private)?;
    }
    Ok(())
}
fn app_path() -> Result<PathBuf> {
    let base=match env::var_os("XDG_DATA_HOME") {
        Some(v) if !v.is_empty()=>PathBuf::from(v),
        _=>PathBuf::from(env::var_os("HOME").ok_or(E::UnsafePath)?).join(".local/share"),
    };
    if !base.is_absolute() || base.components().any(|c|matches!(c,Component::ParentDir|Component::CurDir)) { return Err(E::UnsafePath); }
    Ok(base.join("devman"))
}
fn file_meta(m: &Metadata, uid:u32) -> Result<()> {
    if !m.is_file() || m.uid()!=uid || m.nlink()!=1 || m.mode() & 0o7777 != 0o600 { return Err(E::UnsafePath); }
    Ok(())
}
fn checked_file(p:&Path, uid:u32)->Result<Option<Metadata>> {
    let m=meta(p)?; if let Some(ref v)=m { file_meta(v,uid)?; } Ok(m)
}
fn identity(m:&Metadata)->(u64,u64) { (m.dev(),m.ino()) }
fn handle_identity(p:&Path,f:&File,uid:u32)->Result<(u64,u64)> {
    let m=f.metadata().map_err(|_|E::UnsafePath)?; file_meta(&m,uid)?;
    let pmeta=checked_file(p,uid)?.ok_or(E::UnsafePath)?;
    if identity(&m)!=identity(&pmeta) { return Err(E::UnsafePath); }
    Ok(identity(&m))
}
fn sidecars(app:&Path,uid:u32)->Result<bool> {
    let mut any=false; for name in SIDECARS { any |= checked_file(&app.join(name),uid)?.is_some(); } Ok(any)
}
fn open_lock(p:&Path,uid:u32)->Result<File> {
    let prior=checked_file(p,uid)?;
    let mut opts=OpenOptions::new(); opts.read(true).write(true).mode(0o600);
    if prior.is_none() { opts.create_new(true); }
    let f=match opts.open(p) {
        Ok(f)=>f,
        Err(e) if prior.is_none() && e.kind()==ErrorKind::AlreadyExists=>{
            checked_file(p,uid)?.ok_or(E::UnsafePath)?;
            OpenOptions::new().read(true).write(true).open(p).map_err(|_|E::UnsafePath)?
        },
        Err(_)=>return Err(E::UnsafePath),
    };
    let id=handle_identity(p,&f,uid)?;
    if prior.as_ref().is_some_and(|m|identity(m)!=id) { return Err(E::UnsafePath); }
    match f.try_lock() { Ok(())=>(), Err(TryLockError::WouldBlock)=>return Err(E::Busy), Err(TryLockError::Error(_))=>return Err(E::Persistence) }
    handle_identity(p,&f,uid)?;
    Ok(f)
}
fn config_err<T>(r:rusqlite::Result<T>)->Result<T> { r.map_err(|_|E::Configuration) }
fn integer(c:&Connection,sql:&str)->Result<i64> { config_err(c.query_row(sql,[],|r|r.get(0))) }
fn text(c:&Connection,sql:&str)->Result<String> { config_err(c.query_row(sql,[],|r|r.get(0))) }
fn safe_connection(c:&Connection)->Result<()> {
    config_err(c.busy_timeout(Duration::from_millis(5000)))?;
    config_err(c.set_db_config(DbConfig::SQLITE_DBCONFIG_DEFENSIVE,true))?;
    config_err(c.execute_batch("PRAGMA trusted_schema=OFF; PRAGMA foreign_keys=ON;"))?;
    if text(c,"SELECT sqlite_version()")?!="3.54.1" || text(c,"SELECT sqlite_source_id()")?!=SOURCE_ID ||
        !config_err(c.db_config(DbConfig::SQLITE_DBCONFIG_DEFENSIVE))? ||
        integer(c,"PRAGMA trusted_schema")?!=0 || integer(c,"PRAGMA foreign_keys")?!=1 || integer(c,"PRAGMA busy_timeout")?!=5000 { return Err(E::Configuration); }
    // No load_extension feature or enabling call. Verify SQL function is denied.
    match c.query_row("SELECT load_extension('/dev/null')",[],|r|r.get::<_,String>(0)) {
        Err(e) if e.to_string().contains("not authorized") || e.to_string().contains("no such function")=>(),
        _=>return Err(E::Configuration),
    }
    Ok(())
}
fn schema(c:&Connection)->Result<()> {
    let valid=(||->rusqlite::Result<bool>{
        let version:i64=c.query_row("PRAGMA user_version",[],|r|r.get(0))?;
        let marker:i64=c.query_row("PRAGMA application_id",[],|r|r.get(0))?;
        let n:i64=c.query_row("SELECT count(*) FROM sqlite_schema",[],|r|r.get(0))?;
        let sql:String=c.query_row("SELECT sql FROM sqlite_schema WHERE name='projects' AND type='table' AND tbl_name='projects'",[],|r|r.get(0))?;
        let check:String=c.query_row("PRAGMA quick_check(1)",[],|r|r.get(0))?;
        Ok(version==1 && marker==1145916977 && n==1 && sql==SCHEMA && check=="ok")
    })().map_err(|_|E::IncompatibleSchema)?;
    if !valid { return Err(E::IncompatibleSchema); } Ok(())
}
fn configure_writer(c:&Connection)->Result<()> {
    if text(c,"PRAGMA journal_mode=WAL")?!="wal" { return Err(E::Configuration); }
    config_err(c.execute_batch("PRAGMA synchronous=FULL;"))?;
    if integer(c,"PRAGMA synchronous")?!=2 || text(c,"PRAGMA journal_mode")?!="wal" {return Err(E::Configuration);}
    Ok(())
}
fn initialize_schema(c:&Connection)->Result<()> {
    c.execute_batch("BEGIN IMMEDIATE").map_err(|_|E::Persistence)?;
    let initialized=c.execute_batch(SCHEMA).and_then(|_|c.execute_batch("PRAGMA application_id=1145916977; PRAGMA user_version=1;"));
    if initialized.is_err() {
        if !c.is_autocommit() && c.execute_batch("ROLLBACK").is_err(){return Err(E::Uncertain);}
        if !c.is_autocommit(){return Err(E::Uncertain);}
        return Err(E::Persistence);
    }
    if c.execute_batch("COMMIT").is_err(){if !c.is_autocommit(){let _=c.execute_batch("ROLLBACK");}return Err(E::Uncertain);}
    Ok(())
}
fn digest(p:&CreateProject)->[u8;32] {
    let mut h=Sha256::new(); h.update(b"DEV-MAN:PROJECT:V1\0"); h.update(p.id().as_bytes());
    let name=p.name().as_str().as_bytes(); h.update((name.len() as u32).to_le_bytes()); h.update(name);
    h.update([1u8]); h.update(p.created_utc_us().get().to_le_bytes()); h.finalize().into()
}
fn decode(r:&Row<'_>)->Result<Project> {
    let id:Vec<u8>=r.get(0).map_err(|_|E::Integrity)?;
    let name:String=r.get(1).map_err(|_|E::Integrity)?;
    let status:String=r.get(2).map_err(|_|E::Integrity)?;
    let ts:i64=r.get(3).map_err(|_|E::Integrity)?;
    let stored:Vec<u8>=r.get(4).map_err(|_|E::Integrity)?;
    if id.len()!=16 {return Err(E::Integrity);}
    let idtext=id.iter().map(|b|format!("{b:02x}")).collect::<String>();
    let payload=CreateProject::parse(&idtext,&name,&status,ts).map_err(|_|E::Integrity)?;
    let hash=digest(&payload);
    if payload.name().as_str()!=name || stored.as_slice()!=hash.as_slice() {return Err(E::Integrity);}
    Ok(Project::from_parts(payload,hash))
}
fn read_one(c:&Connection,id:ProjectId)->Result<Option<Project>> {
    let mut s=c.prepare(SELECT_ONE).map_err(|_|E::Integrity)?;
    let mut rows=s.query(params![id.as_bytes().as_slice()]).map_err(|_|E::Integrity)?;
    let first=rows.next().map_err(|_|E::Integrity)?.map(decode).transpose()?;
    if rows.next().map_err(|_|E::Integrity)?.is_some() || first.as_ref().is_some_and(|p|p.payload().id()!=id) {return Err(E::Integrity);}
    Ok(first)
}

pub struct SqliteProjectRepository {
    // Struct fields drop in declaration order: connection closes before lock releases.
    connection: Connection,
    lock: File,
    app: PathBuf,
    uid: u32,
    db_identity: (u64,u64),
    stopped: Option<E>,
}
impl SqliteProjectRepository {
    pub fn open()->Result<Self> {
        let uid=uid()?; let app=app_path()?; dirs(&app,uid,true)?;
        let db=app.join(DB); let lock_path=app.join(LOCK);
        let before=checked_file(&db,uid)?; checked_file(&lock_path,uid)?;
        let any_sidecars=sidecars(&app,uid)?;
        if before.is_none() && any_sidecars {return Err(E::UnsafePath);}
        let lock=open_lock(&lock_path,uid)?;
        let existing=checked_file(&db,uid)?;
        sidecars(&app,uid)?;
        let fresh=existing.is_none();
        let db_identity=if let Some(m)=existing {
            if m.len()==0 {return Err(E::IncompatibleSchema);}
            let id=identity(&m);
            // Read-only preflight before changing persistent configuration. SQLite
            // may need WAL/SHM housekeeping even on a read-only connection.
            let c=Connection::open_with_flags(&db,OpenFlags::SQLITE_OPEN_READ_ONLY).map_err(|_|E::IncompatibleSchema)?;
            safe_connection(&c)?; schema(&c)?; drop(c);
            id
        } else {
            if sidecars(&app,uid)? {return Err(E::UnsafePath);}
            let f=OpenOptions::new().read(true).write(true).create_new(true).mode(0o600).open(&db).map_err(|_|E::UnsafePath)?;
            handle_identity(&db,&f,uid)?
        };
        if identity(&checked_file(&db,uid)?.ok_or(E::UnsafePath)?)!=db_identity {return Err(E::UnsafePath);}
        sidecars(&app,uid)?;
        let c=Connection::open_with_flags(&db,OpenFlags::SQLITE_OPEN_READ_WRITE).map_err(|_|E::Persistence)?;
        safe_connection(&c)?;
        if !fresh {schema(&c)?;}
        configure_writer(&c)?;
        if fresh { initialize_schema(&c)?; }
        schema(&c)?;
        let repo=Self{connection:c,lock,app,uid,db_identity,stopped:None};
        repo.verify_identity()?; Ok(repo)
    }
    fn verify_identity(&self)->Result<()> {
        dirs(&self.app,self.uid,false)?;
        handle_identity(&self.app.join(LOCK),&self.lock,self.uid)?;
        let m=checked_file(&self.app.join(DB),self.uid)?.ok_or(E::UnsafePath)?;
        if identity(&m)!=self.db_identity {return Err(E::UnsafePath);}
        sidecars(&self.app,self.uid)?; Ok(())
    }
    fn observe<T>(&mut self,r:Result<T>)->Result<T> {
        if let Err(e @ (E::Integrity|E::Uncertain|E::UnsafePath))=&r {if self.stopped.is_none(){self.stopped=Some(*e);}}
        r
    }
    fn trusted_read(&self,id:ProjectId)->Result<Option<Project>> {
        self.verify_identity()?; if !self.connection.is_autocommit(){return Err(E::Uncertain);}
        read_one(&self.connection,id)
    }
    fn uncertain<T>(&mut self)->Result<T> {self.stopped=Some(E::Uncertain); Err(E::Uncertain)}
    // Only a known active transaction, successful explicit rollback, matching
    // file identity and committed prior-state read-back support definite rollback.
    fn rollback<T>(&mut self,id:ProjectId,prior:Option<&Project>,cause:E)->Result<T> {
        if self.connection.is_autocommit() || self.connection.execute_batch("ROLLBACK").is_err() {return self.uncertain();}
        match self.trusted_read(id) {
            Ok(p) if p.as_ref()==prior=>self.observe(Err(cause)),
            _=>self.uncertain(),
        }
    }
    fn begin_create(&mut self,p:&CreateProject)->Result<(Option<Project>,[u8;32])> {
        if let Some(e)=self.stopped{return Err(e);}
        self.verify_identity()?;
        if !self.connection.is_autocommit(){return self.uncertain();}
        // Capture prior committed state before the transaction; recheck within it.
        let prior=self.trusted_read(p.id())?;
        if self.connection.execute_batch("BEGIN IMMEDIATE").is_err(){return if self.connection.is_autocommit(){Err(E::Persistence)}else{self.uncertain()};}
        let existing=match read_one(&self.connection,p.id()){Ok(v)=>v,Err(e)=>return self.rollback(p.id(),prior.as_ref(),e)};
        if existing!=prior {return self.rollback(p.id(),prior.as_ref(),E::Integrity);}
        let hash=digest(p);
        if let Some(ref row)=existing {
            if row.payload()!=p || row.record_sha256()!=&hash {return self.rollback(p.id(),prior.as_ref(),E::Conflict);}
        } else {
            let inserted=self.connection.execute("INSERT INTO projects(id,name,status,created_utc_us,record_sha256) VALUES (?1,?2,?3,?4,?5)",params![p.id().as_bytes().as_slice(),p.name().as_str(),p.status().as_str(),p.created_utc_us().get(),hash.as_slice()]);
            if !matches!(inserted,Ok(1)){return self.rollback(p.id(),prior.as_ref(),E::Persistence);}
        }
        Ok((prior,hash))
    }
    fn commit_create(&mut self,id:ProjectId,prior:Option<&Project>)->Result<()> {
        if self.connection.execute_batch("COMMIT").is_err(){return self.rollback(id,prior,E::Persistence);}
        Ok(())
    }
    fn create_inner(&mut self,p:&CreateProject)->Result<Project> {
        let (prior,hash)=self.begin_create(p)?;
        self.commit_create(p.id(),prior.as_ref())?;
        match self.trusted_read(p.id()) {
            Ok(Some(row)) if row.payload()==p && row.record_sha256()==&hash=>Ok(row),
            _=>self.uncertain(),
        }
    }
}
impl ProjectRepository for SqliteProjectRepository {
    fn create(&mut self,p:&CreateProject)->Result<Project>{let r=self.create_inner(p);self.observe(r)}
    fn get(&mut self,id:ProjectId)->Result<Option<Project>>{let r=self.trusted_read(id);self.observe(r)}
    fn list(&mut self,after:Option<ProjectId>,limit:PageLimit)->Result<Vec<Project>>{
        let result=(||{
            self.verify_identity()?; if !self.connection.is_autocommit(){return Err(E::Uncertain);}
            let cursor=after.map(|id|*id.as_bytes()).unwrap_or([0u8;16]);
            let mut stmt=self.connection.prepare("SELECT id,name,status,created_utc_us,record_sha256 FROM projects WHERE id>?1 ORDER BY id ASC LIMIT ?2").map_err(|_|E::Integrity)?;
            let mut rows=stmt.query(params![cursor.as_slice(),limit.get() as i64]).map_err(|_|E::Integrity)?;
            let mut out=Vec::with_capacity(limit.get()); let mut previous=after;
            while let Some(row)=rows.next().map_err(|_|E::Integrity)? {
                let p=decode(row)?; let id=p.payload().id();
                if out.len()>=limit.get() || previous.is_some_and(|v|id<=v){return Err(E::Integrity);}
                previous=Some(id); out.push(p);
            }
            Ok(out)
        })(); self.observe(result)
    }
}


#[cfg(test)]
#[path = "../tests/support/mod.rs"]
mod support;

// Test-only fault fixtures. No production fault switches or public test hooks.
#[cfg(test)]
mod transaction_fixtures {
    use super::*;
    const ID: &str = "000102030405060708090a0b0c0d0e0f";
    const HASH: &str = "3d779b67638e1e719f66a5fe2ad867b64d048007f20708b992fcc9615e8bbcb3";
    fn request() -> CreateProject { CreateProject::parse(ID,"Café","planned",123456789).unwrap() }
    fn open() -> SqliteProjectRepository {
        let path=PathBuf::from(env::var_os("XDG_DATA_HOME").expect("fixture root"));
        assert!(path.is_absolute() && path.parent().unwrap().file_name().unwrap()=="transaction-fixtures");
        assert!(!path.join("devman").exists(),"fresh fixture required");
        SqliteProjectRepository::open().unwrap()
    }
    fn count(c:&Connection)->i64 { c.query_row("SELECT count(*) FROM main.projects",[],|r|r.get(0)).unwrap() }
    fn insert_control(c:&Connection,p:&CreateProject)->rusqlite::Result<usize> {
        let h=digest(p);
        c.execute("INSERT INTO main.projects(id,name,status,created_utc_us,record_sha256) VALUES (?1,?2,?3,?4,?5)",params![p.id().as_bytes().as_slice(),p.name().as_str(),p.status().as_str(),p.created_utc_us().get(),h.as_slice()])
    }
    fn check_reopen(mut repo:SqliteProjectRepository,p:&CreateProject) {
        assert!(repo.connection.is_autocommit()); assert_eq!(repo.get(p.id()).unwrap(),None);
        assert_eq!(count(&repo.connection),0); assert_eq!(repo.stopped,None);
        drop(repo);
        let mut reopened=SqliteProjectRepository::open().unwrap();
        assert_eq!(reopened.get(p.id()).unwrap(),None);
        assert_eq!(count(&reopened.connection),0);
        let result=reopened.create(p).unwrap();
        assert_eq!(result.payload(),p);
        assert_eq!(result.record_sha256().iter().map(|b|format!("{b:02x}")).collect::<String>(),HASH);
        assert_eq!(count(&reopened.connection),1);
        assert_eq!(reopened.get(p.id()).unwrap(),Some(result));
    }
    #[test]
    fn c1_t08_real_mid_transaction_constraint() {
        if support::ran_in_child() { return; }
        let mut repo=open(); let p=request();
        // TEMP schema only, not a production schema change. The trigger adds a
        // real CHECK-violating row after the main INSERT has been attempted.
        repo.connection.execute_batch("CREATE TEMP TABLE fault_check(v INTEGER CHECK(v=1)) STRICT;
          CREATE TEMP TRIGGER fault_insert AFTER INSERT ON main.projects BEGIN INSERT INTO fault_check VALUES(2); END;").unwrap();
        repo.connection.execute_batch("BEGIN IMMEDIATE").unwrap();
        let err=insert_control(&repo.connection,&p).unwrap_err();
        assert_eq!(match err { rusqlite::Error::SqliteFailure(e,_)=>e.extended_code, other=>panic!("unexpected SQLite error: {other}") },275); // SQLITE_CONSTRAINT_CHECK
        assert!(!repo.connection.is_autocommit());
        repo.connection.execute_batch("ROLLBACK").unwrap();
        assert_eq!(count(&repo.connection),0);
        assert_eq!(repo.create(&p),Err(E::Persistence));
        println!("T08_SQLITE_CONSTRAINT_CHECK=275; production rollback verified");
        check_reopen(repo,&p);
    }
    #[test]
    fn c1_t09a_real_deferred_fk_commit_failure() {
        if support::ran_in_child() { return; }
        let mut repo=open(); let p=request();
        repo.connection.execute_batch("CREATE TEMP TABLE fk_parent(id INTEGER PRIMARY KEY) STRICT;
          CREATE TEMP TABLE fk_child(parent_id INTEGER REFERENCES fk_parent(id) DEFERRABLE INITIALLY DEFERRED) STRICT;
          CREATE TEMP TRIGGER fault_commit AFTER INSERT ON main.projects BEGIN INSERT INTO fk_child VALUES(999); END;").unwrap();
        // Positive control: same connection and trigger, insert succeeds, actual
        // engine COMMIT fails with deferred foreign-key violation, remains active.
        repo.connection.execute_batch("BEGIN IMMEDIATE").unwrap();
        assert_eq!(insert_control(&repo.connection,&p).unwrap(),1);
        assert_eq!(count(&repo.connection),1);
        let err=repo.connection.execute_batch("COMMIT").unwrap_err();
        assert_eq!(match err { rusqlite::Error::SqliteFailure(e,_)=>e.extended_code, other=>panic!("unexpected SQLite error: {other}") },787); // SQLITE_CONSTRAINT_FOREIGNKEY
        assert!(!repo.connection.is_autocommit());
        assert_eq!(count(&repo.connection),1);
        repo.connection.execute_batch("ROLLBACK").unwrap();
        assert_eq!(count(&repo.connection),0);
        // Same fault on the real production create path. It can only succeed
        // after COMMIT and read-back; the deferred constraint denies COMMIT.
        assert_eq!(repo.create(&p),Err(E::Persistence));
        assert_eq!(repo.connection.query_row("SELECT count(*) FROM temp.fk_child",[],|r|r.get::<_,i64>(0)).unwrap(),0);
        println!("T09A_SQLITE_CONSTRAINT_FOREIGNKEY=787; active transaction observed; production rollback verified");
        check_reopen(repo,&p);
    }
    #[test]
    fn c1_t15_effective_production_configuration() {
        if support::ran_in_child() { return; }
        let repo=open(); let c=&repo.connection;
        assert_eq!(integer(c,"PRAGMA foreign_keys").unwrap(),1);
        assert_eq!(text(c,"PRAGMA journal_mode").unwrap(),"wal");
        assert_eq!(integer(c,"PRAGMA synchronous").unwrap(),2);
        assert_eq!(integer(c,"PRAGMA busy_timeout").unwrap(),5000);
        assert_eq!(integer(c,"PRAGMA trusted_schema").unwrap(),0);
        assert!(c.db_config(DbConfig::SQLITE_DBCONFIG_DEFENSIVE).unwrap());
        assert_eq!(text(c,"SELECT sqlite_version()").unwrap(),"3.54.1");
        assert_eq!(text(c,"SELECT sqlite_source_id()").unwrap(),SOURCE_ID);
        assert!(c.query_row("SELECT load_extension('/dev/null')",[],|r|r.get::<_,String>(0)).is_err());
        assert_eq!(count(c),0);
        println!("T15_EFFECTIVE_CONFIG: foreign_keys=1 WAL synchronous=2 timeout=5000 trusted_schema=0 defensive=true SQLite=3.54.1 source_id={SOURCE_ID}");
    }
}


// Test-only process orchestration. Production has no fault switches or barriers.
#[cfg(test)]
mod crash_fixtures {
    use super::*;
    use devman_core::Catalog;
    use std::{io::{BufRead,BufReader,Read,Write}, process::{Command,Stdio}, sync::mpsc, thread, os::unix::process::ExitStatusExt};
    const ID: &str="000102030405060708090a0b0c0d0e0f";
    const ID2: &str="100102030405060708090a0b0c0d0e0f";
    const HASH: &str="3d779b67638e1e719f66a5fe2ad867b64d048007f20708b992fcc9615e8bbcb3";
    fn request()->CreateProject {CreateProject::parse(ID,"Café","planned",123456789).unwrap()}
    fn root()->PathBuf {
        let p=PathBuf::from(env::var_os("XDG_DATA_HOME").expect("fixture root"));
        assert!(p.is_absolute() && p.parent().unwrap().file_name().unwrap()=="crash-fixtures"); p
    }
    fn count(repo:&SqliteProjectRepository)->i64 {repo.connection.query_row("SELECT count(*) FROM projects",[],|r|r.get(0)).unwrap()}
    fn verify_row(repo:&mut SqliteProjectRepository,p:&CreateProject){
        let row=repo.get(p.id()).unwrap().unwrap(); assert_eq!(row.payload(),p);
        assert_eq!(row.record_sha256().iter().map(|b|format!("{b:02x}")).collect::<String>(),HASH);
        assert_eq!(count(repo),1); assert_eq!(repo.list(None,PageLimit::new(100).unwrap()).unwrap(),vec![row]);
    }
    #[test]
    #[ignore="only launched as exact child by crash parent"]
    fn crash_child(){
        let root=root(); let mode=env::var("DMN_CRASH_MODE").unwrap(); let p=request();
        let mut repo=SqliteProjectRepository::open().unwrap();
        if mode=="before" || mode=="after" {
            assert_eq!(count(&repo),0);
            let (prior,hash):(Option<Project>,[u8;32])=repo.begin_create(&p).unwrap();
            assert!(prior.is_none()); assert!(!repo.connection.is_autocommit()); assert_eq!(count(&repo),1);
            if mode=="after" {repo.commit_create(p.id(),prior.as_ref()).unwrap(); assert!(repo.connection.is_autocommit());}
            // These are the actual production transaction phases. No success
            // read-back/publication has happened at either named barrier.
            assert_eq!(hash,digest(&p));
            eprintln!("DMN_BARRIER:{mode}:{}:{}",repo.db_identity.0,repo.db_identity.1);
            std::io::stderr().flush().unwrap();
            let mut b=[0u8;1]; std::io::stdin().read_exact(&mut b).expect("parent must kill blocked child");
            panic!("unexpected barrier release");
        }
        assert!(mode=="read-before" || mode=="read-after");
        let expected=env::var("DMN_CRASH_IDENTITY").unwrap();
        assert_eq!(expected,format!("{}:{}",repo.db_identity.0,repo.db_identity.1));
        assert!(repo.connection.is_autocommit());
        assert_eq!(text(&repo.connection,"PRAGMA integrity_check").unwrap(),"ok");
        if mode=="read-before" {
            assert_eq!(repo.get(p.id()).unwrap(),None); assert_eq!(count(&repo),0);
            assert!(repo.list(None,PageLimit::new(100).unwrap()).unwrap().is_empty());
        } else {verify_row(&mut repo,&p);}
        assert_eq!(root.join("devman").join(DB),repo.app.join(DB));
        println!("DMN_RESTART_VERIFIED:{mode}:{expected}");
    }
    fn child(mode:&str)->Command {
        let mut cmd=Command::new(env::current_exe().unwrap());
        cmd.args(["--exact","crash_fixtures::crash_child","--ignored","--nocapture","--test-threads=1"]).env("DMN_CRASH_MODE",mode); cmd
    }
    fn kill_at(mode:&str){
        let path=root(); assert!(!path.join("devman").exists());
        let mut c=child(mode).stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::piped()).spawn().unwrap();
        let err=c.stderr.take().unwrap(); let (tx,rx)=mpsc::channel();
        let reader=thread::spawn(move||{for l in BufReader::new(err).lines(){match l{Ok(l)=>{if tx.send(l).is_err(){break;}},Err(_)=>break}}});
        let expected=format!("DMN_BARRIER:{mode}:");
        let until=std::time::Instant::now()+Duration::from_secs(20);
        let mut identity_text=None;
        while let Some(remain)=until.checked_duration_since(std::time::Instant::now()) {
            match rx.recv_timeout(remain) {
                Ok(line)=>{println!("CHILD_STDERR:{line}"); if let Some(value)=line.strip_prefix(&expected){identity_text=Some(value.to_owned());break;}},
                Err(_)=>break,
            }
        }
        // Always reap exact child, even on barrier failure. Never signal an unrelated PID.
        let killed=c.kill(); let status=c.wait().unwrap(); drop(rx); reader.join().unwrap();
        assert!(killed.is_ok()); assert_eq!(status.signal(),Some(9));
        let identity_text=identity_text.expect("named barrier not observed");
        let m=fs::metadata(path.join("devman").join(DB)).unwrap();
        assert_eq!(identity_text,format!("{}:{}",m.dev(),m.ino()));
        println!("DMN_KILLED:{mode}:SIGKILL:{identity_text}");
        let readmode=format!("read-{mode}");
        let output=child(&readmode).env("DMN_CRASH_IDENTITY",&identity_text).stdin(Stdio::null()).output().unwrap();
        let stdout=String::from_utf8(output.stdout).unwrap(); let stderr=String::from_utf8_lossy(&output.stderr);
        println!("{stdout}\n{stderr}"); assert!(output.status.success());
        assert!(stdout.contains(&format!("DMN_RESTART_VERIFIED:{readmode}:{identity_text}")));
    }
    #[test]
    fn c1_t09b_kill_before_commit() {
        if support::ran_in_child() { return; }
        kill_at("before");
    }
    #[test]
    fn c1_t09c_kill_after_commit() {
        if support::ran_in_child() { return; }
        kill_at("after");
    }
    // Explicitly test-only adapter discards observation of a real successful
    // COMMIT. This is not a claim of an indeterminate SQLite engine failure.
    struct LostObservation {repo:SqliteProjectRepository,calls:usize}
    impl ProjectRepository for LostObservation {
        fn create(&mut self,p:&CreateProject)->Result<Project>{
            self.calls+=1;
            let (prior,_):(Option<Project>,[u8;32])=self.repo.begin_create(p)?;
            self.repo.commit_create(p.id(),prior.as_ref())?;
            assert!(self.repo.connection.is_autocommit());
            self.repo.uncertain()
        }
        fn get(&mut self,id:ProjectId)->Result<Option<Project>>{self.repo.get(id)}
        fn list(&mut self,after:Option<ProjectId>,limit:PageLimit)->Result<Vec<Project>>{self.repo.list(after,limit)}
    }
    #[test] fn c1_t09d_lost_commit_observation(){
        if support::ran_in_child() { return; }
        assert!(!root().join("devman").exists()); let p=request();
        let repo=SqliteProjectRepository::open().unwrap(); let identity=repo.db_identity;
        let mut catalog=Catalog::new(LostObservation{repo,calls:0});
        assert_eq!(catalog.create(ID,"Café","planned",123456789),Err(E::Uncertain));
        assert_eq!(catalog.create(ID,"Café","planned",123456789),Err(E::Uncertain));
        assert_eq!(catalog.create(ID2,"other","planned",1),Err(E::Uncertain));
        let adapter=catalog.into_repository(); assert_eq!(adapter.calls,1); let mut repo=adapter.repo;
        assert_eq!(repo.stopped,Some(E::Uncertain));
        assert_eq!(repo.create(&p),Err(E::Uncertain));
        assert_eq!(repo.create(&CreateProject::parse(ID2,"other","planned",1).unwrap()),Err(E::Uncertain));
        assert_eq!(count(&repo),1); drop(repo);
        let mut reopened=SqliteProjectRepository::open().unwrap(); assert_eq!(reopened.db_identity,identity);
        verify_row(&mut reopened,&p);
        assert_eq!(reopened.get(ProjectId::parse(ID2).unwrap()).unwrap(),None);
        assert_eq!(text(&reopened.connection,"PRAGMA integrity_check").unwrap(),"ok");
        println!("DMN_LOST_OBSERVATION:one attempt; both write latches; same DB; verified exact committed row; no automatic retry");
    }
}

// Test-only remaining acceptance fixtures. No production fault configuration.
#[cfg(test)]
mod remaining_fixtures {
    use super::*;
    use devman_core::Catalog;
    use std::{sync::{Arc,Barrier,Mutex},thread,os::unix::fs::{PermissionsExt,symlink}};
    fn root()->PathBuf {
        let p=PathBuf::from(env::var_os("XDG_DATA_HOME").unwrap());
        assert!(p.is_absolute()); assert_eq!(p.parent().unwrap().file_name().unwrap(),"remaining-fixtures");
        assert_eq!(fs::symlink_metadata(&p).unwrap().mode()&0o7777,0o700);
        p
    }
    #[test]
    fn c1_t10_concurrent_callers() {
        if support::ran_in_child() { return; }
        let r=root(); assert!(!r.join("devman").exists());
        let catalog=Arc::new(Mutex::new(Catalog::new(SqliteProjectRepository::open().unwrap())));
        let barrier=Arc::new(Barrier::new(9));
        let mut handles=Vec::new();
        for n in 1..=8i64 {
            let c=Arc::clone(&catalog); let b=Arc::clone(&barrier);
            handles.push(thread::spawn(move||{
                let id=format!("{n:032x}"); let name=format!("Caller {n}");
                b.wait();
                let mut c=c.lock().unwrap();
                let row=c.create(&id,&name,"planned",n).unwrap();
                assert_eq!(row.payload().id(),ProjectId::parse(&id).unwrap());
                assert_eq!(row.payload().name().as_str(),name);
                assert_eq!(row.payload().created_utc_us().get(),n);
                assert_eq!(row.record_sha256(),&digest(row.payload()));
                row
            }));
        }
        barrier.wait();
        let mut rows:Vec<_>=handles.into_iter().map(|h|h.join().unwrap()).collect();
        rows.sort_by_key(|p|p.payload().id());
        let mut c=Arc::try_unwrap(catalog).ok().unwrap().into_inner().unwrap();
        assert_eq!(c.list(None,PageLimit::new(100).unwrap()).unwrap(),rows);
        let repo=c.into_repository();
        assert_eq!(integer(&repo.connection,"SELECT count(*) FROM projects").unwrap(),8);
        assert_eq!(text(&repo.connection,"PRAGMA integrity_check").unwrap(),"ok");
        drop(repo);
        let mut reopened=SqliteProjectRepository::open().unwrap();
        assert_eq!(reopened.list(None,PageLimit::new(100).unwrap()).unwrap(),rows);
        println!("T10_CONCURRENT: eight barrier-coordinated callers; one mutex-owned connection; eight exact rows; integrity ok; reopen verified");
    }
    #[test]
    fn c1_t11_failed_fresh_schema_transaction() {
        if support::ran_in_child() { return; }
        let r=root(); let app=r.join("devman"); DirBuilder::new().mode(0o700).create(&app).unwrap();
        let db=app.join(DB); drop(OpenOptions::new().write(true).create_new(true).mode(0o600).open(&db).unwrap());
        { let c=Connection::open(&db).unwrap(); safe_connection(&c).unwrap(); configure_writer(&c).unwrap(); }
        let initial=fs::read(&db).unwrap();
        assert!(!initial.is_empty());
        {
            let c=Connection::open_with_flags(&db,OpenFlags::SQLITE_OPEN_READ_WRITE).unwrap();
            safe_connection(&c).unwrap(); configure_writer(&c).unwrap();
            assert_eq!(integer(&c,"PRAGMA max_page_count=1").unwrap(),1);
            // Positive control: actual SQLITE_FULL during the same DDL on disk.
            c.execute_batch("BEGIN IMMEDIATE").unwrap();
            let err=c.execute_batch(SCHEMA).unwrap_err();
            assert_eq!(match err {rusqlite::Error::SqliteFailure(e,_)=>e.extended_code,other=>panic!("unexpected {other}")},13);
            if !c.is_autocommit(){c.execute_batch("ROLLBACK").unwrap();}
            assert_eq!(initialize_schema(&c),Err(E::Persistence));
            assert!(c.is_autocommit());
            assert_eq!(integer(&c,"SELECT count(*) FROM sqlite_schema").unwrap(),0);
            assert_eq!(integer(&c,"PRAGMA user_version").unwrap(),0);
            assert_eq!(integer(&c,"PRAGMA application_id").unwrap(),0);
        }
        assert_eq!(fs::read(&db).unwrap(),initial);
        assert!(matches!(SqliteProjectRepository::open(),Err(E::IncompatibleSchema)));
        assert_eq!(fs::read(&db).unwrap(),initial);
        println!("T11_SCHEMA_FAILURE: actual SQLITE_FULL=13; production initializer fails; no schema or marker; bytes preserved; reopen rejects");
    }
    #[test]
    fn c1_t13_remaining_unsafe_paths() {
        if support::ran_in_child() { return; }
        let case=env::var("DMN_REMAINING_CASE").unwrap();
        if case=="root_symlink" {
            let alias=PathBuf::from(env::var_os("XDG_DATA_HOME").unwrap());
            assert_eq!(alias.parent().unwrap().file_name().unwrap(),"remaining-fixtures");
            assert!(fs::symlink_metadata(&alias).unwrap().file_type().is_symlink());
            let target=fs::read_link(&alias).unwrap();
            assert_eq!(target,alias.parent().unwrap().join("root_symlink_target"));
            let sentinel=target.join("outside"); let before=fs::read(&sentinel).unwrap();
            assert!(matches!(SqliteProjectRepository::open(),Err(E::UnsafePath)));
            assert!(!target.join("devman").exists());
            assert_eq!(fs::read(&sentinel).unwrap(),before);
            assert!(fs::symlink_metadata(&alias).unwrap().file_type().is_symlink());
            println!("T13_UNSAFE_REJECTED:{case}; outside sentinel preserved"); return;
        }
        let r=root();
        let app=r.join("devman"); let outside=r.join("outside");
        support::write_private(&outside,b"outside sentinel");
        let before=fs::read(&outside).unwrap();
        match case.as_str() {
            "ancestor"=>{
                fs::set_permissions(&r,fs::Permissions::from_mode(0o770)).unwrap();
                let result=SqliteProjectRepository::open();
                fs::set_permissions(&r,fs::Permissions::from_mode(0o700)).unwrap();
                assert!(matches!(result,Err(E::UnsafePath))); assert!(!app.exists());
            },
            "lock_collision"|"lock_symlink"|"lock_hardlink"=>{
                DirBuilder::new().mode(0o700).create(&app).unwrap(); let path=app.join(LOCK);
                match case.as_str(){"lock_collision"=>fs::create_dir(&path).unwrap(),"lock_symlink"=>symlink(&outside,&path).unwrap(),_=>fs::hard_link(&outside,&path).unwrap()};
                let m=fs::symlink_metadata(&path).unwrap();
                assert!(matches!(SqliteProjectRepository::open(),Err(E::UnsafePath)));
                assert_eq!(identity(&fs::symlink_metadata(&path).unwrap()),identity(&m)); assert!(!app.join(DB).exists());
            },
            "sidecar_symlink"|"sidecar_hardlink"|"sidecar_mode"|"sidecar_directory"=>{
                let repo=SqliteProjectRepository::open().unwrap(); drop(repo);
                let db=app.join(DB); let original=fs::read(&db).unwrap();
                let path=app.join(match case.as_str(){"sidecar_symlink"=>SIDECARS[0],"sidecar_hardlink"=>SIDECARS[1],"sidecar_mode"=>SIDECARS[2],_=>SIDECARS[0]});
                assert!(!path.exists());
                match case.as_str(){"sidecar_symlink"=>symlink(&outside,&path).unwrap(),"sidecar_hardlink"=>fs::hard_link(&outside,&path).unwrap(),"sidecar_mode"=>{fs::write(&path,b"unsafe sidecar").unwrap();fs::set_permissions(&path,fs::Permissions::from_mode(0o644)).unwrap();},_=>fs::create_dir(&path).unwrap()};
                let m=fs::symlink_metadata(&path).unwrap();
                assert!(matches!(SqliteProjectRepository::open(),Err(E::UnsafePath)));
                let after=fs::symlink_metadata(&path).unwrap(); assert_eq!(identity(&after),identity(&m)); assert_eq!(after.mode(),m.mode());
                assert_eq!(fs::read(&db).unwrap(),original);
            },
            _=>panic!("unknown case"),
        }
        assert_eq!(fs::read(&outside).unwrap(),before);
        println!("T13_UNSAFE_REJECTED:{case}; outside sentinel preserved");
    }
}
