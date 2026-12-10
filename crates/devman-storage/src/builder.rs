//! Project Builder store (Alpha 0.2): `builder.sqlite3`, a single-owner SQLite file
//! beside, and independent of, the project catalog. It never opens or changes
//! `projects.sqlite3`. No execution or IPC authority.
//!
//! Schema changes are additive, ordered `MIGRATIONS` selected by `user_version`.
//! A database written by a newer DEV-MAN is refused and left untouched.
pub mod parts;
use super::*;
use devman_core::builder::{BuilderError, InventoryItem, Link, Plan, PlanRequirement, PlanSummary, PlanTask,
    StoredRequirement, StoredTask, StoredTemplate, Template, templates};
use devman_domain::builder::{ComponentKind, Decision, InventoryDraft, RecordId, template_id};
use rusqlite::OptionalExtension;

type BResult<T> = std::result::Result<T, BuilderError>;
const DB: &str = "builder.sqlite3";
const LOCK: &str = "builder.lock";
const SIDECARS: [&str; 3] = ["builder.sqlite3-wal", "builder.sqlite3-shm", "builder.sqlite3-journal"];
/// ASCII "DMB1".
const APPLICATION_ID: i64 = 1145913905;
/// Active inventory records the store accepts.
pub const MAX_INVENTORY_ITEMS: i64 = 5000;
/// Build plans returned by one listing.
pub const MAX_LISTED_PLANS: i64 = 200;

// Version 1. `depends_on` and `substitutes_for` are reserved for dependency
// relationships and component substitutions; Alpha 0.2 always stores NULL.
// `revision` columns and the append-only `inventory_revisions` and `events`
// tables keep the provenance needed for later reversible editing.
const V1: &str = "
CREATE TABLE templates (
    template_id TEXT NOT NULL CHECK(length(template_id) BETWEEN 1 AND 64),
    version INTEGER NOT NULL CHECK(version >= 1),
    name TEXT NOT NULL, category TEXT NOT NULL, summary TEXT NOT NULL,
    recorded_utc_us INTEGER NOT NULL CHECK(recorded_utc_us >= 0),
    PRIMARY KEY(template_id, version)
) STRICT;
CREATE TABLE template_prerequisites (
    template_id TEXT NOT NULL, version INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK(position >= 0), text TEXT NOT NULL,
    PRIMARY KEY(template_id, version, position),
    FOREIGN KEY(template_id, version) REFERENCES templates(template_id, version)
) STRICT;
CREATE TABLE template_requirements (
    template_id TEXT NOT NULL, version INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK(position >= 0), source_key TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('hardware','software')),
    name TEXT NOT NULL, description TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 1000000),
    optional INTEGER NOT NULL CHECK(optional IN (0,1)), keywords TEXT NOT NULL,
    PRIMARY KEY(template_id, version, position), UNIQUE(template_id, version, source_key),
    FOREIGN KEY(template_id, version) REFERENCES templates(template_id, version)
) STRICT;
CREATE TABLE template_tasks (
    template_id TEXT NOT NULL, version INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK(position >= 0), source_key TEXT NOT NULL,
    phase TEXT NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL,
    PRIMARY KEY(template_id, version, position), UNIQUE(template_id, version, source_key),
    FOREIGN KEY(template_id, version) REFERENCES templates(template_id, version)
) STRICT;
CREATE TABLE plans (
    project_id BLOB NOT NULL PRIMARY KEY CHECK(length(project_id) = 16 AND project_id <> zeroblob(16)),
    template_id TEXT NOT NULL, template_version INTEGER NOT NULL,
    created_utc_us INTEGER NOT NULL CHECK(created_utc_us >= 0),
    updated_utc_us INTEGER NOT NULL CHECK(updated_utc_us >= 0),
    revision INTEGER NOT NULL CHECK(revision >= 1),
    FOREIGN KEY(template_id, template_version) REFERENCES templates(template_id, version)
) STRICT;
CREATE TABLE plan_prerequisites (
    project_id BLOB NOT NULL REFERENCES plans(project_id),
    position INTEGER NOT NULL CHECK(position >= 0), text TEXT NOT NULL,
    PRIMARY KEY(project_id, position)
) STRICT;
CREATE TABLE plan_requirements (
    id INTEGER PRIMARY KEY,
    project_id BLOB NOT NULL REFERENCES plans(project_id),
    position INTEGER NOT NULL CHECK(position >= 0), source_key TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('hardware','software')),
    name TEXT NOT NULL, description TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 1000000),
    optional INTEGER NOT NULL CHECK(optional IN (0,1)), keywords TEXT NOT NULL,
    depends_on INTEGER REFERENCES plan_requirements(id),
    substitutes_for INTEGER REFERENCES plan_requirements(id),
    revision INTEGER NOT NULL CHECK(revision >= 1),
    updated_utc_us INTEGER NOT NULL CHECK(updated_utc_us >= 0),
    UNIQUE(project_id, position)
) STRICT;
CREATE TABLE plan_tasks (
    id INTEGER PRIMARY KEY,
    project_id BLOB NOT NULL REFERENCES plans(project_id),
    position INTEGER NOT NULL CHECK(position >= 0), source_key TEXT NOT NULL,
    phase TEXT NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL,
    completed_utc_us INTEGER CHECK(completed_utc_us IS NULL OR completed_utc_us >= 0),
    revision INTEGER NOT NULL CHECK(revision >= 1),
    updated_utc_us INTEGER NOT NULL CHECK(updated_utc_us >= 0),
    UNIQUE(project_id, position)
) STRICT;
CREATE TABLE inventory_items (
    id BLOB NOT NULL PRIMARY KEY CHECK(length(id) = 16 AND id <> zeroblob(16)),
    created_utc_us INTEGER NOT NULL CHECK(created_utc_us >= 0)
) STRICT, WITHOUT ROWID;
CREATE TABLE inventory_revisions (
    item_id BLOB NOT NULL REFERENCES inventory_items(id),
    revision INTEGER NOT NULL CHECK(revision >= 1),
    kind TEXT NOT NULL CHECK(kind IN ('hardware','software')),
    name TEXT NOT NULL CHECK(length(CAST(name AS BLOB)) BETWEEN 1 AND 128),
    manufacturer TEXT NOT NULL, model TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity BETWEEN 0 AND 1000000),
    capabilities TEXT NOT NULL, notes TEXT NOT NULL,
    identified INTEGER NOT NULL CHECK(identified IN (0,1)),
    verification TEXT NOT NULL CHECK(verification IN ('unverified','verified')),
    retired INTEGER NOT NULL CHECK(retired IN (0,1)),
    recorded_utc_us INTEGER NOT NULL CHECK(recorded_utc_us >= 0),
    PRIMARY KEY(item_id, revision)
) STRICT, WITHOUT ROWID;
CREATE TABLE requirement_links (
    requirement_id INTEGER NOT NULL REFERENCES plan_requirements(id),
    item_id BLOB NOT NULL REFERENCES inventory_items(id),
    decision TEXT NOT NULL CHECK(decision IN ('confirmed','incompatible')),
    decided_utc_us INTEGER NOT NULL CHECK(decided_utc_us >= 0),
    PRIMARY KEY(requirement_id, item_id)
) STRICT, WITHOUT ROWID;
CREATE TABLE events (
    seq INTEGER PRIMARY KEY,
    utc_us INTEGER NOT NULL CHECK(utc_us >= 0),
    project_id BLOB, entity TEXT NOT NULL, entity_id INTEGER, item_id BLOB,
    action TEXT NOT NULL
) STRICT;
";
const V2: &str = "
ALTER TABLE plans ADD COLUMN build_stage TEXT NOT NULL DEFAULT 'planning'
    CHECK(build_stage IN ('planning','built','sold'));
CREATE TABLE project_parts (
    project_id BLOB NOT NULL REFERENCES plans(project_id),
    item_id BLOB NOT NULL REFERENCES inventory_items(id),
    planned INTEGER NOT NULL CHECK(planned BETWEEN 1 AND 1000000),
    used INTEGER NOT NULL CHECK(used BETWEEN 0 AND planned),
    received INTEGER NOT NULL DEFAULT 0 CHECK(received BETWEEN 0 AND used),
    PRIMARY KEY(project_id,item_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX project_parts_item ON project_parts(item_id);
";
const MIGRATIONS: [&str; 2] = [V1, V2];

const UNCERTAIN: BuilderError = BuilderError::Store(E::Uncertain);
const INTEGRITY: BuilderError = BuilderError::Store(E::Integrity);
fn read<T>(r: rusqlite::Result<T>) -> BResult<T> { r.map_err(|_| INTEGRITY) }
fn wrote<T>(r: rusqlite::Result<T>) -> BResult<T> { r.map_err(|_| BuilderError::Store(E::Persistence)) }
fn invalid() -> rusqlite::Error { rusqlite::Error::InvalidQuery }
fn hex(bytes: &[u8]) -> String { bytes.iter().map(|b| format!("{b:02x}")).collect() }
fn timestamp(now: i64) -> BResult<i64> { if now >= 0 { Ok(now) } else { Err(BuilderError::Store(E::Configuration)) } }

fn sidecars(app: &Path, uid: u32) -> Result<bool> {
    let mut any = false;
    for name in SIDECARS { any |= checked_file(&app.join(name), uid)?.is_some(); }
    Ok(any)
}

/// Applied migration count. Zero means an empty, never-initialized database.
fn version(c: &Connection) -> Result<usize> {
    let state = (|| -> rusqlite::Result<(i64, i64, i64, String, i64)> {
        Ok((c.query_row("PRAGMA user_version", [], |r| r.get(0))?,
            c.query_row("PRAGMA application_id", [], |r| r.get(0))?,
            c.query_row("SELECT count(*) FROM sqlite_schema", [], |r| r.get(0))?,
            c.query_row("PRAGMA quick_check(1)", [], |r| r.get(0))?,
            c.query_row("SELECT count(*) FROM pragma_foreign_key_check", [], |r| r.get(0))?))
    })().map_err(|_| E::IncompatibleSchema)?;
    match state {
        (0, 0, 0, ref check, 0) if check == "ok" => Ok(0),
        (v, APPLICATION_ID, _, ref check, 0) if check == "ok" && v >= 1 && v as u64 <= MIGRATIONS.len() as u64 => Ok(v as usize),
        _ => Err(E::IncompatibleSchema),
    }
}

/// One IMMEDIATE transaction. Any unconfirmed commit or rollback is `Uncertain`.
fn transaction<T>(c: &Connection, work: impl FnOnce(&Connection) -> BResult<T>) -> BResult<T> {
    if !c.is_autocommit() { return Err(UNCERTAIN); }
    if c.execute_batch("BEGIN IMMEDIATE").is_err() {
        return Err(if c.is_autocommit() { BuilderError::Store(E::Persistence) } else { UNCERTAIN });
    }
    match work(c) {
        Ok(value) => {
            if c.execute_batch("COMMIT").is_ok() && c.is_autocommit() { return Ok(value); }
            let _ = c.execute_batch("ROLLBACK");
            Err(UNCERTAIN)
        }
        Err(e) => if c.execute_batch("ROLLBACK").is_ok() && c.is_autocommit() { Err(e) } else { Err(UNCERTAIN) },
    }
}
fn store_error(e: BuilderError) -> E { match e { BuilderError::Store(e) => e, _ => E::Persistence } }

fn migrate(c: &Connection, from: usize) -> Result<()> {
    if from == MIGRATIONS.len() { return Ok(()); }
    transaction(c, |c| {
        for sql in &MIGRATIONS[from..] { wrote(c.execute_batch(sql))?; }
        wrote(c.execute_batch(&format!("PRAGMA application_id={APPLICATION_ID}; PRAGMA user_version={};", MIGRATIONS.len())))
    }).map_err(store_error)
}

/// Record library template versions the store does not have yet. Stored
/// versions are never rewritten, so existing plans keep their provenance.
fn seed(c: &Connection, library: &[Template], now: i64) -> Result<()> {
    let mut missing = Vec::new();
    for t in library {
        let known: i64 = c.query_row("SELECT count(*) FROM templates WHERE template_id=?1 AND version=?2",
            params![t.id, t.version], |r| r.get(0)).map_err(|_| E::Integrity)?;
        if known == 0 { missing.push(t); }
    }
    if missing.is_empty() { return Ok(()); }
    transaction(c, |c| {
        for t in missing {
            template_id(t.id)?;
            wrote(c.execute("INSERT INTO templates(template_id,version,name,category,summary,recorded_utc_us) VALUES (?1,?2,?3,?4,?5,?6)",
                params![t.id, t.version, t.name, t.category, t.summary, now]))?;
            for (position, text) in t.prerequisites.iter().enumerate() {
                wrote(c.execute("INSERT INTO template_prerequisites(template_id,version,position,text) VALUES (?1,?2,?3,?4)",
                    params![t.id, t.version, position as i64, text]))?;
            }
            for (position, r) in t.requirements.iter().enumerate() {
                wrote(c.execute("INSERT INTO template_requirements(template_id,version,position,source_key,kind,name,description,quantity,optional,keywords) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10)",
                    params![t.id, t.version, position as i64, r.key, r.kind.as_str(), r.name, r.description, r.quantity, r.optional, r.keywords.join(",")]))?;
            }
            for (position, k) in t.tasks.iter().enumerate() {
                wrote(c.execute("INSERT INTO template_tasks(template_id,version,position,source_key,phase,title,detail) VALUES (?1,?2,?3,?4,?5,?6,?7)",
                    params![t.id, t.version, position as i64, k.key, k.phase, k.title, k.detail]))?;
            }
        }
        Ok(())
    }).map_err(store_error)
}

fn rows<T>(c: &Connection, sql: &str, p: impl rusqlite::Params, f: impl FnMut(&Row<'_>) -> rusqlite::Result<T>) -> BResult<Vec<T>> {
    let mut statement = read(c.prepare(sql))?;
    let found = read(statement.query_map(p, f))?.collect::<rusqlite::Result<Vec<T>>>();
    read(found)
}
/// Columns: id, source_key, kind, name, description, quantity, optional, keywords.
fn requirement(r: &Row<'_>) -> rusqlite::Result<(i64, StoredRequirement)> {
    let keywords: String = r.get(7)?;
    Ok((r.get(0)?, StoredRequirement {
        key: r.get(1)?, kind: ComponentKind::parse(&r.get::<_, String>(2)?).map_err(|_| invalid())?,
        name: r.get(3)?, description: r.get(4)?, quantity: r.get(5)?, optional: r.get(6)?,
        keywords: keywords.split(',').filter(|k| !k.is_empty()).map(str::to_owned).collect(),
    }))
}
/// Columns: id, source_key, phase, title, detail, completed_utc_us.
fn task(r: &Row<'_>) -> rusqlite::Result<PlanTask> {
    Ok(PlanTask { id: r.get(0)?, task: StoredTask { key: r.get(1)?, phase: r.get(2)?, title: r.get(3)?, detail: r.get(4)? }, completed_utc_us: r.get(5)? })
}
const ITEMS: &str = "SELECT i.id,i.created_utc_us,r.revision,r.kind,r.name,r.manufacturer,r.model,r.quantity,r.capabilities,r.notes,r.identified,r.verification,r.retired,r.recorded_utc_us
    FROM inventory_items i JOIN inventory_revisions r ON r.item_id=i.id
        AND r.revision=(SELECT max(revision) FROM inventory_revisions WHERE item_id=i.id)
    WHERE (?1 IS NULL OR i.id=?1) ORDER BY i.created_utc_us,i.id";
fn item(r: &Row<'_>) -> rusqlite::Result<InventoryItem> {
    let id: Vec<u8> = r.get(0)?;
    let text = |index: usize| r.get::<_, String>(index);
    let draft = InventoryDraft::parse(&text(3)?, &text(4)?, &text(5)?, &text(6)?, r.get(7)?, &text(8)?, &text(9)?, r.get(10)?, &text(11)?)
        .map_err(|_| invalid())?;
    Ok(InventoryItem { id: RecordId::parse(&hex(&id)).map_err(|_| invalid())?, draft, revision: r.get(2)?,
        retired: r.get(12)?, created_utc_us: r.get(1)?, updated_utc_us: r.get(13)? })
}
fn read_items(c: &Connection, only: Option<RecordId>) -> BResult<Vec<InventoryItem>> {
    rows(c, ITEMS, params![only.as_ref().map(|id| id.as_bytes().as_slice())], item)
}
fn one_item(c: &Connection, id: RecordId) -> BResult<InventoryItem> {
    read_items(c, Some(id))?.pop().ok_or(BuilderError::NotFound("inventory item"))
}
fn insert_revision(c: &Connection, id: RecordId, revision: u32, d: &InventoryDraft, retired: bool, now: i64) -> BResult<()> {
    wrote(c.execute("INSERT INTO inventory_revisions(item_id,revision,kind,name,manufacturer,model,quantity,capabilities,notes,identified,verification,retired,recorded_utc_us) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12,?13)",
        params![id.as_bytes().as_slice(), revision, d.kind.as_str(), d.name, d.manufacturer, d.model, d.quantity, d.capabilities, d.notes, d.identified, d.verification.as_str(), retired, now])).map(drop)
}
fn event(c: &Connection, now: i64, project: Option<ProjectId>, entity: &str, entity_id: Option<i64>, item: Option<RecordId>, action: &str) -> BResult<()> {
    wrote(c.execute("INSERT INTO events(utc_us,project_id,entity,entity_id,item_id,action) VALUES (?1,?2,?3,?4,?5,?6)",
        params![now, project.as_ref().map(|p| p.as_bytes().as_slice()), entity, entity_id, item.as_ref().map(|i| i.as_bytes().as_slice()), action])).map(drop)
}
fn touch_plan(c: &Connection, project: ProjectId, now: i64) -> BResult<()> {
    match wrote(c.execute("UPDATE plans SET updated_utc_us=?2, revision=revision+1 WHERE project_id=?1", params![project.as_bytes().as_slice(), now]))? {
        1 => Ok(()), _ => Err(BuilderError::NotFound("build plan")),
    }
}

fn read_templates(c: &Connection, only: Option<&str>) -> BResult<Vec<StoredTemplate>> {
    let heads = rows(c, "SELECT template_id,version,name,category,summary FROM templates t
        WHERE version=(SELECT max(version) FROM templates WHERE template_id=t.template_id) AND (?1 IS NULL OR template_id=?1)
        ORDER BY (SELECT min(rowid) FROM templates WHERE template_id=t.template_id)", params![only],
        |r| Ok((r.get::<_, String>(0)?, r.get::<_, u32>(1)?, r.get::<_, String>(2)?, r.get::<_, String>(3)?, r.get::<_, String>(4)?)))?;
    let mut out = Vec::with_capacity(heads.len());
    for (id, version, name, category, summary) in heads {
        let prerequisites = rows(c, "SELECT text FROM template_prerequisites WHERE template_id=?1 AND version=?2 ORDER BY position", params![id, version], |r| r.get(0))?;
        let requirements = rows(c, "SELECT 0,source_key,kind,name,description,quantity,optional,keywords FROM template_requirements WHERE template_id=?1 AND version=?2 ORDER BY position", params![id, version], requirement)?
            .into_iter().map(|(_, r)| r).collect();
        let tasks = rows(c, "SELECT 0,source_key,phase,title,detail,NULL FROM template_tasks WHERE template_id=?1 AND version=?2 ORDER BY position", params![id, version], task)?
            .into_iter().map(|t| t.task).collect();
        out.push(StoredTemplate { id, version, name, category, summary, prerequisites, requirements, tasks });
    }
    Ok(out)
}

const SUMMARIES: &str = "SELECT p.project_id,p.template_id,p.template_version,t.name,p.created_utc_us,p.updated_utc_us,
        (SELECT count(*) FROM plan_tasks WHERE project_id=p.project_id),
        (SELECT count(*) FROM plan_tasks WHERE project_id=p.project_id AND completed_utc_us IS NOT NULL)
    FROM plans p JOIN templates t ON t.template_id=p.template_id AND t.version=p.template_version
    WHERE (?1 IS NULL OR p.project_id=?1) ORDER BY p.updated_utc_us DESC,p.project_id LIMIT ?2";
fn summary(r: &Row<'_>) -> rusqlite::Result<PlanSummary> {
    let id: Vec<u8> = r.get(0)?;
    Ok(PlanSummary { project: ProjectId::parse(&hex(&id)).map_err(|_| invalid())?, template_id: r.get(1)?, template_version: r.get(2)?,
        template_name: r.get(3)?, created_utc_us: r.get(4)?, updated_utc_us: r.get(5)?, tasks_total: r.get(6)?, tasks_done: r.get(7)? })
}
fn read_plan(c: &Connection, project: ProjectId) -> BResult<Option<Plan>> {
    let key = project.as_bytes().as_slice();
    let Some(summary) = rows(c, SUMMARIES, params![Some(key), 1], summary)?.pop() else { return Ok(None) };
    let prerequisites = rows(c, "SELECT text FROM plan_prerequisites WHERE project_id=?1 ORDER BY position", params![key], |r| r.get(0))?;
    let links = rows(c, "SELECT l.requirement_id,l.item_id,l.decision,l.decided_utc_us FROM requirement_links l
        JOIN plan_requirements q ON q.id=l.requirement_id WHERE q.project_id=?1 ORDER BY l.decided_utc_us,l.item_id", params![key], |r| {
        let item: Vec<u8> = r.get(1)?;
        Ok((r.get::<_, i64>(0)?, Link { item: RecordId::parse(&hex(&item)).map_err(|_| invalid())?,
            decision: Decision::parse(&r.get::<_, String>(2)?).map_err(|_| invalid())?, decided_utc_us: r.get(3)? }))
    })?;
    let requirements = rows(c, "SELECT id,source_key,kind,name,description,quantity,optional,keywords FROM plan_requirements WHERE project_id=?1 ORDER BY position", params![key], requirement)?
        .into_iter().map(|(id, requirement)| PlanRequirement { id, requirement,
            links: links.iter().filter(|(owner, _)| *owner == id).map(|(_, link)| *link).collect() }).collect();
    let tasks = rows(c, "SELECT id,source_key,phase,title,detail,completed_utc_us FROM plan_tasks WHERE project_id=?1 ORDER BY position", params![key], task)?;
    Ok(Some(Plan { summary, prerequisites, requirements, tasks }))
}

pub struct SqliteBuilderStore {
    // Struct fields drop in declaration order: connection closes before lock releases.
    connection: Connection,
    lock: File,
    app: PathBuf,
    uid: u32,
    db_identity: (u64, u64),
    stopped: Option<E>,
}
impl SqliteBuilderStore {
    /// Open or create the store, apply pending migrations and record new
    /// library template versions. `now_utc_us` stamps newly recorded templates.
    pub fn open(now_utc_us: i64) -> Result<Self> { Self::open_with(templates::library(), now_utc_us) }
    fn open_with(library: &[Template], now_utc_us: i64) -> Result<Self> {
        if now_utc_us < 0 { return Err(E::Configuration); }
        let uid = uid()?; let app = app_path()?; dirs(&app, uid, true)?;
        let db = app.join(DB); let lock_path = app.join(LOCK);
        let before = checked_file(&db, uid)?; checked_file(&lock_path, uid)?;
        if before.is_none() && sidecars(&app, uid)? { return Err(E::UnsafePath); }
        let lock = open_lock(&lock_path, uid)?;
        let db_identity = match checked_file(&db, uid)? {
            Some(m) => {
                // Read-only preflight: a foreign or newer database is refused unchanged.
                let c = Connection::open_with_flags(&db, OpenFlags::SQLITE_OPEN_READ_ONLY).map_err(|_| E::IncompatibleSchema)?;
                safe_connection(&c)?; version(&c)?; drop(c);
                identity(&m)
            }
            None => {
                if sidecars(&app, uid)? { return Err(E::UnsafePath); }
                let f = OpenOptions::new().read(true).write(true).create_new(true).mode(0o600).open(&db).map_err(|_| E::UnsafePath)?;
                handle_identity(&db, &f, uid)?
            }
        };
        if identity(&checked_file(&db, uid)?.ok_or(E::UnsafePath)?) != db_identity { return Err(E::UnsafePath); }
        sidecars(&app, uid)?;
        let c = Connection::open_with_flags(&db, OpenFlags::SQLITE_OPEN_READ_WRITE).map_err(|_| E::Persistence)?;
        safe_connection(&c)?;
        let current = version(&c)?;
        configure_writer(&c)?;
        migrate(&c, current)?;
        if version(&c)? != MIGRATIONS.len() { return Err(E::IncompatibleSchema); }
        seed(&c, library, now_utc_us)?;
        let store = Self { connection: c, lock, app, uid, db_identity, stopped: None };
        store.verify_identity()?;
        Ok(store)
    }
    fn verify_identity(&self) -> Result<()> {
        dirs(&self.app, self.uid, false)?;
        handle_identity(&self.app.join(LOCK), &self.lock, self.uid)?;
        let m = checked_file(&self.app.join(DB), self.uid)?.ok_or(E::UnsafePath)?;
        if identity(&m) != self.db_identity { return Err(E::UnsafePath); }
        sidecars(&self.app, self.uid)?;
        Ok(())
    }
    fn reading<T>(&self, work: impl FnOnce(&Connection) -> BResult<T>) -> BResult<T> {
        if let Some(e @ (E::Integrity | E::UnsafePath)) = self.stopped { return Err(e.into()); }
        self.verify_identity()?;
        if !self.connection.is_autocommit() { return Err(UNCERTAIN); }
        work(&self.connection)
    }
    /// Run one write transaction. Integrity, path and uncertain outcomes stop later writes.
    fn writing<T>(&mut self, work: impl FnOnce(&Connection) -> BResult<T>) -> BResult<T> {
        if let Some(e) = self.stopped { return Err(e.into()); }
        let result = self.verify_identity().map_err(BuilderError::from).and_then(|()| transaction(&self.connection, work));
        if let Err(BuilderError::Store(e @ (E::Integrity | E::Uncertain | E::UnsafePath))) = result { self.stopped = Some(e); }
        result
    }

    /// Latest stored version of every template, in library order.
    pub fn templates(&self) -> BResult<Vec<StoredTemplate>> { self.reading(|c| read_templates(c, None)) }
    pub fn inventory(&self, include_retired: bool) -> BResult<Vec<InventoryItem>> {
        let mut items = self.reading(|c| read_items(c, None))?;
        if !include_retired { items.retain(|item| !item.retired); }
        Ok(items)
    }
    pub fn create_item(&mut self, id: RecordId, draft: &InventoryDraft, now_utc_us: i64) -> BResult<InventoryItem> {
        let now = timestamp(now_utc_us)?;
        self.writing(|c| {
            let key = id.as_bytes().as_slice();
            if read(c.query_row("SELECT count(*) FROM inventory_items WHERE id=?1", params![key], |r| r.get::<_, i64>(0)))? != 0 {
                return Err(BuilderError::Conflict("inventory item already exists"));
            }
            if read_items(c, None)?.iter().filter(|item| !item.retired).count() as i64 >= MAX_INVENTORY_ITEMS {
                return Err(BuilderError::Conflict("inventory is full"));
            }
            wrote(c.execute("INSERT INTO inventory_items(id,created_utc_us) VALUES (?1,?2)", params![key, now]))?;
            insert_revision(c, id, 1, draft, false, now)?;
            event(c, now, None, "inventory", None, Some(id), "created")?;
            one_item(c, id)
        })
    }
    /// Save a new revision. `expected_revision` must be the revision the caller
    /// loaded; earlier revisions stay in the store. `retired` hides the item
    /// from matching without deleting it.
    pub fn update_item(&mut self, id: RecordId, expected_revision: u32, draft: &InventoryDraft, retired: bool, now_utc_us: i64) -> BResult<InventoryItem> {
        let now = timestamp(now_utc_us)?;
        self.writing(|c| {
            let current = one_item(c, id)?;
            if current.revision != expected_revision { return Err(BuilderError::Conflict("inventory item changed since it was loaded")); }
            if current.draft.kind != draft.kind && read(c.query_row(
                "SELECT EXISTS(SELECT 1 FROM project_parts WHERE item_id=?1)", params![id.as_bytes().as_slice()], |r| r.get::<_, bool>(0)
            ))? {
                return Err(BuilderError::Conflict("a part assigned to a build must keep its hardware type"));
            }
            if current.draft == *draft && current.retired == retired { return Ok(current); }
            let revision = current.revision.checked_add(1).ok_or(BuilderError::Conflict("inventory item has too many revisions"))?;
            insert_revision(c, id, revision, draft, retired, now)?;
            let action = match (current.retired, retired) { (false, true) => "retired", (true, false) => "restored", _ => "updated" };
            event(c, now, None, "inventory", None, Some(id), action)?;
            one_item(c, id)
        })
    }
    /// Snapshot the latest version of a template into a plan for `project`.
    /// The caller must have confirmed that `project` exists in the catalog.
    pub fn create_plan(&mut self, project: ProjectId, template: &str, now_utc_us: i64) -> BResult<Plan> {
        let now = timestamp(now_utc_us)?;
        let template = template_id(template)?;
        self.writing(|c| {
            let key = project.as_bytes().as_slice();
            let version: Option<u32> = read(c.query_row("SELECT max(version) FROM templates WHERE template_id=?1", params![template], |r| r.get(0)))?;
            let version = version.ok_or(BuilderError::NotFound("template"))?;
            if read(c.query_row("SELECT 1 FROM plans WHERE project_id=?1", params![key], |r| r.get::<_, i64>(0)).optional())?.is_some() {
                return Err(BuilderError::Conflict("project already has a build plan"));
            }
            wrote(c.execute("INSERT INTO plans(project_id,template_id,template_version,created_utc_us,updated_utc_us,revision) VALUES (?1,?2,?3,?4,?4,1)", params![key, template, version, now]))?;
            wrote(c.execute("INSERT INTO plan_prerequisites(project_id,position,text) SELECT ?1,position,text FROM template_prerequisites WHERE template_id=?2 AND version=?3", params![key, template, version]))?;
            wrote(c.execute("INSERT INTO plan_requirements(project_id,position,source_key,kind,name,description,quantity,optional,keywords,revision,updated_utc_us)
                SELECT ?1,position,source_key,kind,name,description,quantity,optional,keywords,1,?4 FROM template_requirements WHERE template_id=?2 AND version=?3 ORDER BY position", params![key, template, version, now]))?;
            wrote(c.execute("INSERT INTO plan_tasks(project_id,position,source_key,phase,title,detail,revision,updated_utc_us)
                SELECT ?1,position,source_key,phase,title,detail,1,?4 FROM template_tasks WHERE template_id=?2 AND version=?3 ORDER BY position", params![key, template, version, now]))?;
            event(c, now, Some(project), "plan", None, None, "created")?;
            read_plan(c, project)?.ok_or(INTEGRITY)
        })
    }
    /// Most recently changed plans first, at most `MAX_LISTED_PLANS`.
    pub fn plans(&self) -> BResult<Vec<PlanSummary>> {
        self.reading(|c| rows(c, SUMMARIES, params![None::<&[u8]>, MAX_LISTED_PLANS], summary))
    }
    pub fn plan(&self, project: ProjectId) -> BResult<Option<Plan>> { self.reading(|c| read_plan(c, project)) }
    /// Mark a task complete or reopen it. Repeating the current state changes nothing.
    pub fn set_task(&mut self, project: ProjectId, task_id: i64, completed: bool, now_utc_us: i64) -> BResult<PlanTask> {
        let now = timestamp(now_utc_us)?;
        self.writing(|c| {
            let key = project.as_bytes().as_slice();
            let load = |c: &Connection| rows(c, "SELECT id,source_key,phase,title,detail,completed_utc_us FROM plan_tasks WHERE id=?1 AND project_id=?2", params![task_id, key], task)
                .and_then(|mut found| found.pop().ok_or(BuilderError::NotFound("task")));
            let current = load(c)?;
            if current.completed_utc_us.is_some() == completed { return Ok(current); }
            wrote(c.execute("UPDATE plan_tasks SET completed_utc_us=?3, revision=revision+1, updated_utc_us=?4 WHERE id=?1 AND project_id=?2",
                params![task_id, key, completed.then_some(now), now]))?;
            touch_plan(c, project, now)?;
            event(c, now, Some(project), "task", Some(task_id), None, if completed { "completed" } else { "reopened" })?;
            load(c)
        })
    }
    /// Record, change or clear (`None`) the owner's manual decision about one
    /// inventory item for one requirement. Nothing here is inferred: an
    /// unidentified, retired or wrong-kind item cannot be decided.
    pub fn set_decision(&mut self, project: ProjectId, requirement_id: i64, item_id: RecordId, decision: Option<Decision>, now_utc_us: i64) -> BResult<()> {
        let now = timestamp(now_utc_us)?;
        self.writing(|c| {
            let item_key = item_id.as_bytes().as_slice();
            let kind: Option<String> = read(c.query_row("SELECT kind FROM plan_requirements WHERE id=?1 AND project_id=?2",
                params![requirement_id, project.as_bytes().as_slice()], |r| r.get(0)).optional())?;
            let kind = kind.ok_or(BuilderError::NotFound("requirement"))?;
            let existing: Option<String> = read(c.query_row("SELECT decision FROM requirement_links WHERE requirement_id=?1 AND item_id=?2",
                params![requirement_id, item_key], |r| r.get(0)).optional())?;
            let Some(decision) = decision else {
                if existing.is_none() { return Ok(()); }
                wrote(c.execute("DELETE FROM requirement_links WHERE requirement_id=?1 AND item_id=?2", params![requirement_id, item_key]))?;
                touch_plan(c, project, now)?;
                return event(c, now, Some(project), "requirement", Some(requirement_id), Some(item_id), "cleared");
            };
            let item = one_item(c, item_id)?;
            if item.retired { return Err(BuilderError::Conflict("a retired inventory item cannot be matched")); }
            if item.draft.kind.as_str() != kind { return Err(BuilderError::Conflict("inventory item kind differs from the requirement")); }
            if decision == Decision::Confirmed && !item.draft.identified {
                return Err(BuilderError::Conflict("an unidentified component cannot be confirmed compatible"));
            }
            if existing.as_deref() == Some(decision.as_str()) { return Ok(()); }
            wrote(c.execute("INSERT INTO requirement_links(requirement_id,item_id,decision,decided_utc_us) VALUES (?1,?2,?3,?4)
                ON CONFLICT(requirement_id,item_id) DO UPDATE SET decision=excluded.decision, decided_utc_us=excluded.decided_utc_us",
                params![requirement_id, item_key, decision.as_str(), now]))?;
            touch_plan(c, project, now)?;
            event(c, now, Some(project), "requirement", Some(requirement_id), Some(item_id), decision.as_str())
        })
    }
}
