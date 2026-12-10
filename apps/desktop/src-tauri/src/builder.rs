use crate::projects::caller_allowed;
use devman_core::{
    CatalogError,
    builder::{BuilderError, InventoryItem, Plan, StoredTemplate, evaluate},
};
use devman_domain::{
    ProjectId,
    builder::{BuildStage, BuilderValidation, Decision, InventoryDraft, MatchStatus, RecordId, template_id},
};
use devman_storage::{PartCounts, SqliteBuilderStore};
use serde::{Deserialize, Serialize};
use std::{
    sync::Mutex,
    time::{SystemTime, UNIX_EPOCH},
};

// Raw IPC strings are bounded before domain parsing; domain limits still apply after.
const MAX_RAW_BYTES: usize = 4096;

type Result<T> = std::result::Result<T, BuilderCommandError>;

/// Opens builder.sqlite3 once. A failed open is kept and reported, never silently retried.
pub struct BuilderState(Mutex<Result<SqliteBuilderStore>>);

impl BuilderState {
    pub fn open() -> Self {
        let res = now_micros().and_then(|now| SqliteBuilderStore::open(now).map_err(|e| BuilderError::from(e).into()));
        if let Err(ref e) = res {
            eprintln!("DEV-MAN project builder unavailable: {}", e.message);
        }
        Self(Mutex::new(res))
    }

    fn with<T>(&self, f: impl FnOnce(&mut SqliteBuilderStore) -> Result<T>) -> Result<T> {
        let mut guard = self.0.lock().map_err(|_| BuilderCommandError::new("unavailable", "Builder lock failed; restart the application"))?;
        match &mut *guard {
            Ok(store) => f(store),
            Err(e) => Err(e.clone()),
        }
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct BuilderCommandError {
    code: &'static str,
    message: String,
}

impl BuilderCommandError {
    fn new(code: &'static str, message: impl Into<String>) -> Self {
        Self { code, message: message.into() }
    }
}

impl From<BuilderError> for BuilderCommandError {
    fn from(e: BuilderError) -> Self {
        let code = match e {
            BuilderError::Validation(_) => "validation",
            BuilderError::NotFound(_) => "not_found",
            BuilderError::Conflict(_) => "conflict",
            BuilderError::Store(c) => store_code(c),
        };
        Self::new(code, e.to_string())
    }
}

fn store_code(e: CatalogError) -> &'static str {
    match e {
        CatalogError::Validation(_) => "validation",
        CatalogError::Conflict => "conflict",
        CatalogError::Busy => "busy",
        CatalogError::Integrity => "integrity",
        CatalogError::Persistence => "persistence",
        CatalogError::Uncertain => "uncertain",
        CatalogError::UnsafePath => "unsafe_path",
        CatalogError::IncompatibleSchema => "incompatible_schema",
        CatalogError::Configuration => "configuration",
    }
}

fn authorize(webview: &tauri::Webview) -> Result<()> {
    let url = webview.url().map_err(|_| BuilderCommandError::new("forbidden", "Cannot verify caller origin"))?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err(BuilderCommandError::new("forbidden", "Builder commands require the local main webview"));
    }
    Ok(())
}

fn invalid<T>(r: std::result::Result<T, BuilderValidation>) -> Result<T> {
    r.map_err(|e| BuilderError::from(e).into())
}

fn raw(value: &str) -> Result<()> {
    if value.len() > MAX_RAW_BYTES {
        return Err(BuilderCommandError::new("validation", "Input exceeds 4096 UTF-8 bytes"));
    }
    Ok(())
}

fn project_id(value: &str) -> Result<ProjectId> {
    raw(value)?;
    ProjectId::parse(value).map_err(|_| BuilderCommandError::new("validation", "project ID must be exactly 32 lowercase hex digits"))
}

fn record_id(value: &str) -> Result<RecordId> {
    raw(value)?;
    invalid(RecordId::parse(value))
}

fn now_micros() -> Result<i64> {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .ok()
        .and_then(|t| i64::try_from(t.as_micros()).ok())
        .ok_or_else(|| BuilderCommandError::new("unavailable", "System clock cannot provide a timestamp"))
}

fn random_hex() -> Result<String> {
    let mut bytes = [0u8; 16];
    getrandom::fill(&mut bytes).map_err(|_| BuilderCommandError::new("unavailable", "Cannot generate record ID"))?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ItemFields {
    kind: String,
    name: String,
    manufacturer: String,
    model: String,
    quantity: i64,
    capabilities: String,
    notes: String,
    identified: bool,
    verification: String,
}

impl ItemFields {
    fn draft(&self) -> Result<InventoryDraft> {
        for field in [&self.kind, &self.name, &self.manufacturer, &self.model, &self.capabilities, &self.notes, &self.verification] {
            raw(field)?;
        }
        invalid(InventoryDraft::parse(
            &self.kind, &self.name, &self.manufacturer, &self.model, self.quantity,
            &self.capabilities, &self.notes, self.identified, &self.verification,
        ))
    }
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct CreateItemRequest {
    item: ItemFields,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct UpdateItemRequest {
    id: String,
    expected_revision: u32,
    retired: bool,
    item: ItemFields,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct InventoryListRequest {
    include_retired: bool,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct CreatePlanRequest {
    template_id: String,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct PlanRequest {
    project_id: String,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct SetTaskRequest {
    project_id: String,
    task_id: i64,
    completed: bool,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct SetDecisionRequest {
    project_id: String,
    requirement_id: i64,
    item_id: String,
    /// "confirmed", "incompatible", or null to clear. Matches are never confirmed automatically.
    decision: Option<String>,
}

#[derive(Debug, Serialize)]
pub struct RequirementResponse {
    key: String,
    kind: &'static str,
    name: String,
    description: String,
    quantity: u32,
    optional: bool,
    keywords: Vec<String>,
}

#[derive(Debug, Serialize)]
pub struct TemplateResponse {
    id: String,
    version: u32,
    name: String,
    category: String,
    summary: String,
    prerequisites: Vec<String>,
    requirements: Vec<RequirementResponse>,
    tasks: Vec<TaskTemplateResponse>,
}

#[derive(Debug, Serialize)]
pub struct TaskTemplateResponse {
    key: String,
    phase: String,
    title: String,
    detail: String,
}

impl From<StoredTemplate> for TemplateResponse {
    fn from(t: StoredTemplate) -> Self {
        Self {
            id: t.id,
            version: t.version,
            name: t.name,
            category: t.category,
            summary: t.summary,
            prerequisites: t.prerequisites,
            requirements: t.requirements.into_iter().map(|r| RequirementResponse {
                key: r.key,
                kind: r.kind.as_str(),
                name: r.name,
                description: r.description,
                quantity: r.quantity,
                optional: r.optional,
                keywords: r.keywords,
            }).collect(),
            tasks: t.tasks.into_iter().map(|k| TaskTemplateResponse { key: k.key, phase: k.phase, title: k.title, detail: k.detail }).collect(),
        }
    }
}

#[derive(Debug, Serialize)]
pub struct ItemResponse {
    id: String,
    kind: &'static str,
    name: String,
    manufacturer: String,
    model: String,
    quantity: u32,
    capabilities: String,
    notes: String,
    identified: bool,
    verification: &'static str,
    revision: u32,
    retired: bool,
    created_utc_us: i64,
    updated_utc_us: i64,
}

impl From<InventoryItem> for ItemResponse {
    fn from(i: InventoryItem) -> Self {
        Self {
            id: i.id.to_string(),
            kind: i.draft.kind.as_str(),
            name: i.draft.name,
            manufacturer: i.draft.manufacturer,
            model: i.draft.model,
            quantity: i.draft.quantity,
            capabilities: i.draft.capabilities,
            notes: i.draft.notes,
            identified: i.draft.identified,
            verification: i.draft.verification.as_str(),
            revision: i.revision,
            retired: i.retired,
            created_utc_us: i.created_utc_us,
            updated_utc_us: i.updated_utc_us,
        }
    }
}

#[derive(Debug, Serialize)]
pub struct PlanSummaryResponse {
    project_id: String,
    template_id: String,
    template_version: u32,
    template_name: String,
    tasks_total: u32,
    tasks_done: u32,
    created_utc_us: i64,
    updated_utc_us: i64,
}

#[derive(Debug, Serialize)]
pub struct LinkResponse {
    item_id: String,
    decision: &'static str,
    decided_utc_us: i64,
}

#[derive(Debug, Serialize)]
pub struct PlanRequirementResponse {
    id: i64,
    key: String,
    kind: &'static str,
    name: String,
    description: String,
    quantity: u32,
    optional: bool,
    keywords: Vec<String>,
    status: &'static str,
    confirmed: Vec<String>,
    incompatible: Vec<String>,
    links: Vec<LinkResponse>,
}

#[derive(Debug, Serialize)]
pub struct PlanTaskResponse {
    id: i64,
    key: String,
    phase: String,
    title: String,
    detail: String,
    completed_utc_us: Option<i64>,
}

#[derive(Debug, Serialize)]
pub struct PlanResponse {
    summary: PlanSummaryResponse,
    prerequisites: Vec<String>,
    requirements: Vec<PlanRequirementResponse>,
    tasks: Vec<PlanTaskResponse>,
}

fn match_status(s: MatchStatus) -> &'static str {
    match s {
        MatchStatus::Confirmed => "confirmed",
        MatchStatus::Possible => "possible",
        MatchStatus::Missing => "missing",
        MatchStatus::Incompatible => "incompatible",
    }
}

fn plan_response(plan: Plan, inventory: &[InventoryItem]) -> PlanResponse {
    let s = plan.summary;
    PlanResponse {
        summary: PlanSummaryResponse {
            project_id: s.project.to_string(),
            template_id: s.template_id,
            template_version: s.template_version,
            template_name: s.template_name,
            tasks_total: s.tasks_total,
            tasks_done: s.tasks_done,
            created_utc_us: s.created_utc_us,
            updated_utc_us: s.updated_utc_us,
        },
        prerequisites: plan.prerequisites,
        requirements: plan.requirements.into_iter().map(|r| {
            let eval = evaluate(&r, inventory);
            let req = r.requirement;
            PlanRequirementResponse {
                id: r.id,
                key: req.key,
                kind: req.kind.as_str(),
                name: req.name,
                description: req.description,
                quantity: req.quantity,
                optional: req.optional,
                keywords: req.keywords,
                status: match_status(eval.status),
                confirmed: eval.confirmed.iter().map(ToString::to_string).collect(),
                incompatible: eval.incompatible.iter().map(ToString::to_string).collect(),
                links: r.links.into_iter().map(|l| LinkResponse {
                    item_id: l.item.to_string(),
                    decision: l.decision.as_str(),
                    decided_utc_us: l.decided_utc_us,
                }).collect(),
            }
        }).collect(),
        tasks: plan.tasks.into_iter().map(|t| PlanTaskResponse {
            id: t.id,
            key: t.task.key,
            phase: t.task.phase,
            title: t.task.title,
            detail: t.task.detail,
            completed_utc_us: t.completed_utc_us,
        }).collect(),
    }
}

fn templates(state: &BuilderState) -> Result<Vec<TemplateResponse>> {
    state.with(|s| s.templates().map(|v| v.into_iter().map(Into::into).collect()).map_err(Into::into))
}

fn inventory(state: &BuilderState, request: InventoryListRequest) -> Result<Vec<ItemResponse>> {
    state.with(|s| s.inventory(request.include_retired).map(|v| v.into_iter().map(Into::into).collect()).map_err(Into::into))
}

fn create_item(state: &BuilderState, request: CreateItemRequest) -> Result<ItemResponse> {
    let draft = request.item.draft()?;
    let id = record_id(&random_hex()?)?;
    let now = now_micros()?;
    state.with(|s| s.create_item(id, &draft, now).map(Into::into).map_err(Into::into))
}

fn update_item(state: &BuilderState, request: UpdateItemRequest) -> Result<ItemResponse> {
    let id = record_id(&request.id)?;
    let draft = request.item.draft()?;
    let now = now_micros()?;
    state.with(|s| s.update_item(id, request.expected_revision, &draft, request.retired, now).map(Into::into).map_err(Into::into))
}

fn plans(state: &BuilderState) -> Result<Vec<PlanSummaryResponse>> {
    state.with(|s| {
        let rows = s.plans().map_err(BuilderCommandError::from)?;
        Ok(rows.into_iter().map(|p| PlanSummaryResponse {
            project_id: p.project.to_string(),
            template_id: p.template_id,
            template_version: p.template_version,
            template_name: p.template_name,
            tasks_total: p.tasks_total,
            tasks_done: p.tasks_done,
            created_utc_us: p.created_utc_us,
            updated_utc_us: p.updated_utc_us,
        }).collect())
    })
}

fn create_plan(state: &BuilderState, request: CreatePlanRequest) -> Result<PlanResponse> {
    raw(&request.template_id)?;
    let template = invalid(template_id(&request.template_id))?.to_owned();
    let project = project_id(&random_hex()?)?;
    let now = now_micros()?;
    state.with(|s| {
        let plan = s.create_plan(project, &template, now).map_err(BuilderCommandError::from)?;
        let inventory = s.inventory(false).map_err(BuilderCommandError::from)?;
        Ok(plan_response(plan, &inventory))
    })
}

fn get_plan(state: &BuilderState, request: PlanRequest) -> Result<Option<PlanResponse>> {
    let project = project_id(&request.project_id)?;
    state.with(|s| {
        let Some(plan) = s.plan(project).map_err(BuilderCommandError::from)? else { return Ok(None) };
        let inventory = s.inventory(false).map_err(BuilderCommandError::from)?;
        Ok(Some(plan_response(plan, &inventory)))
    })
}

fn set_task(state: &BuilderState, request: SetTaskRequest) -> Result<PlanTaskResponse> {
    let project = project_id(&request.project_id)?;
    let now = now_micros()?;
    state.with(|s| {
        let t = s.set_task(project, request.task_id, request.completed, now).map_err(BuilderCommandError::from)?;
        Ok(PlanTaskResponse {
            id: t.id,
            key: t.task.key,
            phase: t.task.phase,
            title: t.task.title,
            detail: t.task.detail,
            completed_utc_us: t.completed_utc_us,
        })
    })
}

fn set_decision(state: &BuilderState, request: SetDecisionRequest) -> Result<()> {
    let project = project_id(&request.project_id)?;
    let item = record_id(&request.item_id)?;
    let decision = match request.decision.as_deref() {
        None => None,
        Some(value) => {
            raw(value)?;
            Some(invalid(Decision::parse(value))?)
        }
    };
    let now = now_micros()?;
    state.with(|s| s.set_decision(project, request.requirement_id, item, decision, now).map_err(Into::into))
}

#[tauri::command]
pub fn builder_list_templates(webview: tauri::Webview, state: tauri::State<'_, BuilderState>) -> Result<Vec<TemplateResponse>> {
    authorize(&webview)?;
    templates(&state)
}

#[tauri::command]
pub fn builder_list_inventory(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: InventoryListRequest) -> Result<Vec<ItemResponse>> {
    authorize(&webview)?;
    inventory(&state, request)
}

#[tauri::command]
pub fn builder_create_item(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: CreateItemRequest) -> Result<ItemResponse> {
    authorize(&webview)?;
    create_item(&state, request)
}

#[tauri::command]
pub fn builder_update_item(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: UpdateItemRequest) -> Result<ItemResponse> {
    authorize(&webview)?;
    update_item(&state, request)
}

#[tauri::command]
pub fn builder_list_plans(webview: tauri::Webview, state: tauri::State<'_, BuilderState>) -> Result<Vec<PlanSummaryResponse>> {
    authorize(&webview)?;
    plans(&state)
}

#[tauri::command]
pub fn builder_create_plan(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: CreatePlanRequest) -> Result<PlanResponse> {
    authorize(&webview)?;
    create_plan(&state, request)
}

#[tauri::command]
pub fn builder_get_plan(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: PlanRequest) -> Result<Option<PlanResponse>> {
    authorize(&webview)?;
    get_plan(&state, request)
}

#[tauri::command]
pub fn builder_set_task(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: SetTaskRequest) -> Result<PlanTaskResponse> {
    authorize(&webview)?;
    set_task(&state, request)
}

#[tauri::command]
pub fn builder_set_decision(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: SetDecisionRequest) -> Result<()> {
    authorize(&webview)?;
    set_decision(&state, request)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PartRequest {
    project_id: String,
    item_id: String,
    planned: u32,
    used: u32,
    expected_planned: u32,
    expected_used: u32,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FinishRequest { project_id: String, stage: String }

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReceiveRequest { project_id: String, item_id: String, received: u32, expected_received: u32 }

#[derive(Serialize)]
pub struct PartResponse { item_id: String, name: String, planned: u32, used: u32, received: u32 }

impl From<devman_storage::ProjectPart> for PartResponse {
    fn from(part: devman_storage::ProjectPart) -> Self {
        Self { item_id: part.item.to_string(), name: part.name, planned: part.counts.planned, used: part.counts.used, received: part.received }
    }
}

#[derive(Serialize)]
pub struct BillResponse { stage: &'static str, parts: Vec<PartResponse> }

#[derive(Serialize)]
pub struct RestockResponse {
    project_id: String,
    template_name: String,
    #[serde(flatten)] part: PartResponse,
}

#[tauri::command]
pub fn builder_get_parts(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: PlanRequest) -> Result<BillResponse> {
    authorize(&webview)?;
    let project = project_id(&request.project_id)?;
    state.with(|store| {
        let (stage, parts) = store.parts(project)?;
        Ok(BillResponse { stage: stage.as_str(), parts: parts.into_iter().map(Into::into).collect() })
    })
}

#[tauri::command]
pub fn builder_set_part(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: PartRequest) -> Result<()> {
    authorize(&webview)?;
    let project = project_id(&request.project_id)?;
    let item = record_id(&request.item_id)?;
    let expected = PartCounts { planned: request.expected_planned, used: request.expected_used };
    let desired = PartCounts { planned: request.planned, used: request.used };
    state.with(|store| Ok(store.set_part(project, item, expected, desired, now_micros()?)?))
}

#[tauri::command]
pub fn builder_finish_build(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: FinishRequest) -> Result<()> {
    authorize(&webview)?;
    let project = project_id(&request.project_id)?;
    raw(&request.stage)?;
    let stage = invalid(BuildStage::parse(&request.stage))?;
    state.with(|store| Ok(store.finish_build(project, stage, now_micros()?)?))
}

#[tauri::command]
pub fn builder_list_restock(webview: tauri::Webview, state: tauri::State<'_, BuilderState>) -> Result<Vec<RestockResponse>> {
    authorize(&webview)?;
    state.with(|store| Ok(store.restock()?.into_iter().map(|line| RestockResponse {
        project_id: line.project.to_string(), template_name: line.template_name, part: line.part.into(),
    }).collect()))
}

#[tauri::command]
pub fn builder_receive_part(webview: tauri::Webview, state: tauri::State<'_, BuilderState>, request: ReceiveRequest) -> Result<()> {
    authorize(&webview)?;
    let project = project_id(&request.project_id)?;
    let item = record_id(&request.item_id)?;
    state.with(|store| Ok(store.receive_part(project, item, request.expected_received, request.received, now_micros()?)?))
}

#[cfg(test)]
mod tests {
    use super::*;

    // These tests use a failed store state, so they never open any database.
    fn failed(e: BuilderError) -> BuilderState {
        BuilderState(Mutex::new(Err(e.into())))
    }

    fn code<T: std::fmt::Debug>(r: Result<T>) -> &'static str {
        r.unwrap_err().code
    }

    fn item(name: &str) -> CreateItemRequest {
        CreateItemRequest {
            item: ItemFields {
                kind: "hardware".into(),
                name: name.into(),
                manufacturer: String::new(),
                model: String::new(),
                quantity: 1,
                capabilities: String::new(),
                notes: String::new(),
                identified: true,
                verification: "unverified".into(),
            },
        }
    }

    #[test]
    fn invalid_ids_are_rejected_before_storage_access() {
        let state = failed(BuilderError::Store(CatalogError::Busy));
        assert_eq!(code(create_plan(&state, CreatePlanRequest { template_id: "Bad Template".into() })), "validation");
        assert_eq!(code(get_plan(&state, PlanRequest { project_id: "xyz".into() })), "validation");
        assert_eq!(code(set_decision(&state, SetDecisionRequest {
            project_id: "0".repeat(32), requirement_id: 1, item_id: "not-hex".into(), decision: None,
        })), "validation");
    }

    #[test]
    fn invalid_decision_and_oversized_input_are_rejected() {
        let state = failed(BuilderError::Store(CatalogError::Busy));
        assert_eq!(code(set_decision(&state, SetDecisionRequest {
            project_id: "1".repeat(32), requirement_id: 1, item_id: "2".repeat(32), decision: Some("automatic".into()),
        })), "validation");
        assert_eq!(code(create_item(&state, item(&"x".repeat(MAX_RAW_BYTES + 1)))), "validation");
        assert_eq!(code(create_item(&state, item("   "))), "validation");
    }

    #[test]
    fn database_and_domain_errors_map_to_stable_codes() {
        assert_eq!(code(templates(&failed(BuilderError::Store(CatalogError::Integrity)))), "integrity");
        assert_eq!(code(templates(&failed(BuilderError::Store(CatalogError::UnsafePath)))), "unsafe_path");
        assert_eq!(code(inventory(&failed(BuilderError::Store(CatalogError::Busy)), InventoryListRequest { include_retired: false })), "busy");
        assert_eq!(code(plans(&failed(BuilderError::NotFound("plan")))), "not_found");
        assert_eq!(code(plans(&failed(BuilderError::Conflict("revision")))), "conflict");
    }
}
