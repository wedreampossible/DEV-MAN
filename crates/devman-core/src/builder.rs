//! Project Builder model (Alpha 0.2): templates, project plans, inventory and
//! requirement matching. Pure data and logic: no SQLite, IPC or execution authority.
//!
//! A template is a reusable description. A plan is a per-project snapshot of one
//! template version, so later template changes never alter an existing project.
pub mod templates;

use crate::CatalogError;
use devman_domain::{ProjectId, builder::{BuilderValidation, ComponentKind, Decision, InventoryDraft, MatchStatus, RecordId}};
use std::{error::Error, fmt};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BuilderError {
    Validation(BuilderValidation),
    /// The named record does not exist (or is retired).
    NotFound(&'static str),
    /// The request conflicts with current state; the text explains why.
    Conflict(&'static str),
    Store(CatalogError),
}
impl From<BuilderValidation> for BuilderError { fn from(e: BuilderValidation) -> Self { Self::Validation(e) } }
impl From<CatalogError> for BuilderError { fn from(e: CatalogError) -> Self { Self::Store(e) } }
impl fmt::Display for BuilderError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Validation(e) => write!(f, "invalid builder input: {e}"),
            Self::NotFound(what) => write!(f, "{what} not found"),
            Self::Conflict(why) => f.write_str(why),
            Self::Store(e) => write!(f, "builder store: {e}"),
        }
    }
}
impl Error for BuilderError {}

pub struct TemplateRequirement {
    pub key: &'static str,
    pub kind: ComponentKind,
    pub name: &'static str,
    pub description: &'static str,
    pub quantity: u32,
    pub optional: bool,
    /// Lowercase search hints. Each entry is a set of words that must all appear in
    /// an inventory record for it to be *suggested*. Hints never confirm anything.
    pub keywords: &'static [&'static str],
}
pub struct TemplateTask { pub key: &'static str, pub phase: &'static str, pub title: &'static str, pub detail: &'static str }
pub struct Template {
    pub id: &'static str,
    /// Bump when content changes; stored versions are never rewritten.
    pub version: u32,
    pub name: &'static str,
    pub category: &'static str,
    pub summary: &'static str,
    pub prerequisites: &'static [&'static str],
    pub requirements: &'static [TemplateRequirement],
    pub tasks: &'static [TemplateTask],
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StoredRequirement {
    pub key: String, pub kind: ComponentKind, pub name: String, pub description: String,
    pub quantity: u32, pub optional: bool, pub keywords: Vec<String>,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StoredTask { pub key: String, pub phase: String, pub title: String, pub detail: String }
/// A template version as read back from the builder store.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StoredTemplate {
    pub id: String, pub version: u32, pub name: String, pub category: String, pub summary: String,
    pub prerequisites: Vec<String>, pub requirements: Vec<StoredRequirement>, pub tasks: Vec<StoredTask>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct InventoryItem {
    pub id: RecordId,
    pub draft: InventoryDraft,
    /// Starts at 1 and increases by one for every saved change.
    pub revision: u32,
    /// Retired items stay in the store (and its history) but are never matched.
    pub retired: bool,
    pub created_utc_us: i64,
    pub updated_utc_us: i64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Link { pub item: RecordId, pub decision: Decision, pub decided_utc_us: i64 }
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlanRequirement { pub id: i64, pub requirement: StoredRequirement, pub links: Vec<Link> }
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlanTask { pub id: i64, pub task: StoredTask, pub completed_utc_us: Option<i64> }
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlanSummary {
    pub project: ProjectId,
    pub template_id: String, pub template_version: u32, pub template_name: String,
    pub tasks_total: u32, pub tasks_done: u32,
    pub created_utc_us: i64, pub updated_utc_us: i64,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Plan {
    pub summary: PlanSummary,
    pub prerequisites: Vec<String>,
    pub requirements: Vec<PlanRequirement>,
    pub tasks: Vec<PlanTask>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Evaluation {
    pub status: MatchStatus,
    /// Items the owner manually confirmed for this requirement.
    pub confirmed: Vec<RecordId>,
    /// Items the owner manually marked incompatible with this requirement.
    pub incompatible: Vec<RecordId>,
    /// Undecided items suggested by keyword only. Verification is required.
    pub candidates: Vec<RecordId>,
    /// Total quantity of confirmed items.
    pub confirmed_quantity: u64,
    /// Confirmed, but fewer units are owned than the requirement asks for.
    pub quantity_short: bool,
}

fn words(text: &str) -> String {
    let mut out = String::from(" ");
    for word in text.split(|c: char| !c.is_alphanumeric()).filter(|w| !w.is_empty()) {
        out.extend(word.chars().flat_map(char::to_lowercase));
        out.push(' ');
    }
    out
}
fn suggested(requirement: &StoredRequirement, item: &InventoryItem) -> bool {
    let d = &item.draft;
    let haystack = words(&format!("{} {} {} {}", d.name, d.manufacturer, d.model, d.capabilities));
    requirement.keywords.iter().any(|keyword| {
        let needles = words(keyword);
        let mut parts = needles.split_whitespace().peekable();
        parts.peek().is_some() && parts.all(|word| haystack.contains(&format!(" {word} ")))
    })
}

/// Compare one requirement with the inventory.
///
/// `Confirmed` arises only from a manual decision on an active, identified item.
/// Similar names or capabilities yield at most `Possible`. An unidentified item is
/// never confirmed, even if an older decision exists for it.
pub fn evaluate(requirement: &PlanRequirement, inventory: &[InventoryItem]) -> Evaluation {
    let active = |id: RecordId| inventory.iter().find(|item| item.id == id && !item.retired);
    let mut e = Evaluation { status: MatchStatus::Missing, confirmed: vec![], incompatible: vec![], candidates: vec![], confirmed_quantity: 0, quantity_short: false };
    for link in &requirement.links {
        let Some(item) = active(link.item) else { continue };
        match link.decision {
            Decision::Confirmed if item.draft.identified => {
                e.confirmed.push(item.id);
                e.confirmed_quantity += u64::from(item.draft.quantity);
            }
            Decision::Confirmed => e.candidates.push(item.id),
            Decision::Incompatible => e.incompatible.push(item.id),
        }
    }
    for item in inventory.iter().filter(|item| !item.retired && item.draft.kind == requirement.requirement.kind) {
        let decided = requirement.links.iter().any(|link| link.item == item.id);
        if !decided && suggested(&requirement.requirement, item) { e.candidates.push(item.id); }
    }
    e.status = if !e.confirmed.is_empty() { MatchStatus::Confirmed }
        else if !e.candidates.is_empty() { MatchStatus::Possible }
        else if !e.incompatible.is_empty() { MatchStatus::Incompatible }
        else { MatchStatus::Missing };
    e.quantity_short = e.status == MatchStatus::Confirmed && e.confirmed_quantity < u64::from(requirement.requirement.quantity);
    e
}

#[cfg(test)]
mod tests {
    use super::*;
    fn id(n: u8) -> RecordId { RecordId::parse(&format!("{:032x}", n)).unwrap() }
    fn item(n: u8, kind: &str, name: &str, capabilities: &str, quantity: i64, identified: bool) -> InventoryItem {
        InventoryItem { id: id(n), draft: InventoryDraft::parse(kind, name, "", "", quantity, capabilities, "", identified, "unverified").unwrap(),
            revision: 1, retired: false, created_utc_us: 1, updated_utc_us: 1 }
    }
    fn requirement(quantity: u32, links: Vec<Link>) -> PlanRequirement {
        PlanRequirement { id: 1, links, requirement: StoredRequirement { key: "gpu".into(), kind: ComponentKind::Hardware, name: "Graphics card".into(),
            description: String::new(), quantity, optional: false, keywords: vec!["gpu".into(), "graphics card".into()] } }
    }
    fn link(n: u8, decision: Decision) -> Link { Link { item: id(n), decision, decided_utc_us: 2 } }

    #[test]
    fn similar_names_are_never_confirmed_automatically() {
        let inventory = [item(1, "hardware", "Graphics Card", "GPU, 24 GB", 1, true), item(2, "hardware", "Card reader", "", 1, true),
            item(3, "software", "GPU driver", "gpu", 1, true)];
        let e = evaluate(&requirement(1, vec![]), &inventory);
        assert_eq!(e.status, MatchStatus::Possible);
        assert_eq!(e.candidates, vec![id(1)]); // word sets, same kind only
        assert!(e.confirmed.is_empty() && !e.quantity_short);
        assert_eq!(evaluate(&requirement(1, vec![]), &inventory[1..]).status, MatchStatus::Missing);
        assert_eq!(evaluate(&requirement(1, vec![]), &[]).status, MatchStatus::Missing);
    }
    #[test]
    fn manual_decisions_drive_confirmed_and_incompatible() {
        let inventory = [item(1, "hardware", "Graphics card", "", 1, true), item(2, "hardware", "Old GPU", "", 1, true)];
        let confirmed = evaluate(&requirement(2, vec![link(1, Decision::Confirmed)]), &inventory);
        assert_eq!((confirmed.status, confirmed.confirmed_quantity, confirmed.quantity_short), (MatchStatus::Confirmed, 1, true));
        assert_eq!(confirmed.candidates, vec![id(2)]);
        assert!(!evaluate(&requirement(1, vec![link(1, Decision::Confirmed)]), &inventory).quantity_short);
        let rejected = evaluate(&requirement(1, vec![link(1, Decision::Incompatible), link(2, Decision::Incompatible)]), &inventory);
        assert_eq!(rejected.status, MatchStatus::Incompatible);
        assert_eq!(rejected.incompatible, vec![id(1), id(2)]);
        // An undecided suggestion outranks a rejection: there is still something to verify.
        assert_eq!(evaluate(&requirement(1, vec![link(1, Decision::Incompatible)]), &inventory).status, MatchStatus::Possible);
    }
    #[test]
    fn unidentified_and_retired_items_are_not_confirmed() {
        let mut inventory = [item(1, "hardware", "Unknown board", "", 1, false), item(2, "hardware", "GPU", "", 1, true)];
        let links = vec![link(1, Decision::Confirmed), link(2, Decision::Confirmed)];
        let e = evaluate(&requirement(1, links.clone()), &inventory);
        assert_eq!((e.status, e.confirmed.clone(), e.candidates.clone()), (MatchStatus::Confirmed, vec![id(2)], vec![id(1)]));
        inventory[1].retired = true;
        let e = evaluate(&requirement(1, links), &inventory);
        assert_eq!(e.status, MatchStatus::Possible);
        assert!(e.confirmed.is_empty());
        // A decision for an item absent from the inventory is ignored.
        assert_eq!(evaluate(&requirement(1, vec![link(9, Decision::Confirmed)]), &[]).status, MatchStatus::Missing);
    }
    #[test]
    fn library_is_well_formed() {
        use devman_domain::builder::{Field, bounded_text, template_id};
        let library = templates::library();
        assert_eq!(library.len(), 6);
        let mut ids: Vec<_> = library.iter().map(|t| t.id).collect();
        ids.sort_unstable(); ids.dedup();
        assert_eq!(ids.len(), 6);
        let line = |text: &str| !text.is_empty() && text.len() <= 1024 && bounded_text(Field::Capabilities, text).as_deref() == Ok(text);
        let key = |text: &str| template_id(text).is_ok();
        for t in library {
            assert!(key(t.id) && t.version >= 1 && line(t.name) && line(t.category) && line(t.summary), "{}", t.id);
            assert!(t.name.len() <= 128 && !t.prerequisites.is_empty() && t.prerequisites.iter().all(|p| line(p)), "{}", t.id);
            assert!(t.requirements.iter().any(|r| r.kind == ComponentKind::Hardware) && t.requirements.iter().any(|r| r.kind == ComponentKind::Software), "{}", t.id);
            assert!(t.tasks.len() >= 6, "{}", t.id);
            let mut keys: Vec<_> = t.requirements.iter().map(|r| r.key).chain(t.tasks.iter().map(|k| k.key)).collect();
            let total = keys.len(); keys.sort_unstable(); keys.dedup();
            assert_eq!(keys.len(), total, "{} has duplicate keys", t.id);
            for r in t.requirements {
                assert!(key(r.key) && line(r.name) && r.name.len() <= 128 && line(r.description) && (1..=1000).contains(&r.quantity), "{}/{}", t.id, r.key);
                assert!(!r.keywords.is_empty() && r.keywords.iter().all(|k| line(k) && !k.contains(',') && *k == k.to_lowercase()), "{}/{}", t.id, r.key);
            }
            for k in t.tasks { assert!(key(k.key) && line(k.phase) && k.phase.len() <= 64 && line(k.title) && k.title.len() <= 128 && line(k.detail), "{}/{}", t.id, k.key); }
        }
    }
}
