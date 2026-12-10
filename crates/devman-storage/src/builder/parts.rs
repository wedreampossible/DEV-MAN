//! Physical parts belong on the bill only when the user adds them. Requirement
//! matches may represent reusable equipment or software and never consume stock.
use super::*;
use devman_domain::builder::{BuildStage, BuilderValidation, MAX_QUANTITY};

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct PartCounts {
    pub planned: u32,
    pub used: u32,
}

#[derive(Clone, Debug)]
pub struct ProjectPart {
    pub item: RecordId,
    pub name: String,
    pub counts: PartCounts,
    pub received: u32,
}

#[derive(Clone, Debug)]
pub struct RestockPart {
    pub project: ProjectId,
    pub template_name: String,
    pub part: ProjectPart,
}

fn stage(c: &Connection, project: ProjectId) -> BResult<BuildStage> {
    let value: String = read(c.query_row(
        "SELECT build_stage FROM plans WHERE project_id=?1", [project.as_bytes().as_slice()], |r| r.get(0),
    ).optional())?.ok_or(BuilderError::NotFound("build plan"))?;
    BuildStage::parse(&value).map_err(|_| INTEGRITY)
}

fn row_part(r: &Row<'_>) -> rusqlite::Result<ProjectPart> {
    Ok(ProjectPart {
        item: RecordId::parse(&r.get::<_, String>(0)?).map_err(|_| invalid())?,
        name: r.get(1)?,
        counts: PartCounts { planned: r.get(2)?, used: r.get(3)? },
        received: r.get(4)?,
    })
}

const PARTS_QUERY: &str = "
    SELECT lower(hex(b.item_id)), i.name, b.planned, b.used, b.received,
           lower(hex(b.project_id)), t.name
    FROM project_parts b
    JOIN inventory_revisions i ON i.item_id=b.item_id AND i.revision=(
        SELECT max(revision) FROM inventory_revisions WHERE item_id=b.item_id)
    JOIN plans p ON p.project_id=b.project_id
    JOIN templates t ON t.template_id=p.template_id AND t.version=p.template_version";

fn change_stock(c: &Connection, item: RecordId, delta: i64, now: i64) -> BResult<()> {
    let mut current = one_item(c, item)?;
    if current.retired {
        return Err(BuilderError::Conflict("restore the retired part before changing its stock"));
    }
    if current.draft.kind != ComponentKind::Hardware {
        return Err(BuilderError::Conflict("only hardware inventory can be consumed or restocked"));
    }
    let next = i64::from(current.draft.quantity) + delta;
    if next < 0 { return Err(BuilderError::Conflict("insufficient stock to use all requested parts")); }
    if next > MAX_QUANTITY { return Err(BuilderValidation::Quantity.into()); }
    current.draft.quantity = next as u32;
    let revision = current.revision.checked_add(1).ok_or(BuilderError::Conflict("inventory item has too many revisions"))?;
    insert_revision(c, item, revision, &current.draft, false, now)
}

impl SqliteBuilderStore {
    pub fn parts(&self, project: ProjectId) -> BResult<(BuildStage, Vec<ProjectPart>)> {
        self.reading(|c| {
            let status = stage(c, project)?;
            let sql = format!("{PARTS_QUERY} WHERE b.project_id=?1 ORDER BY i.name COLLATE NOCASE,b.item_id");
            let lines = rows(c, &sql, [project.as_bytes().as_slice()], row_part)?;
            Ok((status, lines))
        })
    }

    /// Set cumulative bill and usage totals. Retrying the current totals is a
    /// no-op. Any other stale change requires refreshing before retrying.
    pub fn set_part(&mut self, project: ProjectId, item: RecordId, expected: PartCounts, desired: PartCounts, now: i64) -> BResult<()> {
        let now = timestamp(now)?;
        if desired.used > desired.planned || i64::from(desired.planned) > MAX_QUANTITY {
            return Err(BuilderError::Conflict("used quantity must fit the planned total, up to 1000000"));
        }
        self.writing(|c| {
            let status = stage(c, project)?;
            let keys = params![project.as_bytes().as_slice(), item.as_bytes().as_slice()];
            let current = read(c.query_row(
                "SELECT planned,used FROM project_parts WHERE project_id=?1 AND item_id=?2", keys,
                |r| Ok(PartCounts { planned: r.get(0)?, used: r.get(1)? }),
            ).optional())?.unwrap_or_default();
            if desired == current { return Ok(()); }
            if status != BuildStage::Planning { return Err(BuilderError::Conflict("the bill is final after a project is built or sold")); }
            if expected != current { return Err(BuilderError::Conflict("Part quantities changed. Refresh the bill.")); }
            if desired.used < current.used { return Err(BuilderError::Conflict("recorded usage cannot be reduced")); }

            if desired.planned == 0 {
                wrote(c.execute("DELETE FROM project_parts WHERE project_id=?1 AND item_id=?2", keys))?;
            } else {
                let stock = one_item(c, item)?;
                if stock.draft.kind != ComponentKind::Hardware { return Err(BuilderError::Conflict("only physical hardware belongs on the parts bill")); }
                if stock.retired && desired.planned > current.planned { return Err(BuilderError::Conflict("restore the retired item before adding it to the bill")); }
                wrote(c.execute("INSERT INTO project_parts(project_id,item_id,planned,used) VALUES(?1,?2,?3,?4)
                    ON CONFLICT(project_id,item_id) DO UPDATE SET planned=excluded.planned,used=excluded.used",
                    params![project.as_bytes().as_slice(),item.as_bytes().as_slice(),desired.planned,desired.used]))?;
            }
            let consumed = desired.used - current.used;
            if consumed > 0 { change_stock(c, item, -i64::from(consumed), now)?; }
            touch_plan(c, project, now)?;
            event(c, now, Some(project), "bill", None, Some(item), if consumed > 0 { "used" } else { "updated" })
        })
    }

    /// A direct sale finalizes the bill just like a build. A subsequent sale
    /// only advances the stage. Short stock rolls back the entire transition.
    pub fn finish_build(&mut self, project: ProjectId, target: BuildStage, now: i64) -> BResult<()> {
        let now = timestamp(now)?;
        if target == BuildStage::Planning { return Err(BuilderError::Conflict("choose built or sold to finalize a project")); }
        self.writing(|c| {
            let current = stage(c, project)?;
            if current == target || current == BuildStage::Sold { return Ok(()); }
            let key = project.as_bytes().as_slice();
            if current == BuildStage::Planning {
                let outstanding = rows(c, "SELECT lower(hex(item_id)),planned-used FROM project_parts
                    WHERE project_id=?1 AND planned>used ORDER BY item_id", [key], |r| Ok((
                        RecordId::parse(&r.get::<_, String>(0)?).map_err(|_| invalid())?, r.get::<_, i64>(1)?
                    )))?;
                for (item, amount) in outstanding {
                    change_stock(c, item, -amount, now)?;
                    event(c, now, Some(project), "bill", None, Some(item), "used")?;
                }
                wrote(c.execute("UPDATE project_parts SET used=planned WHERE project_id=?1 AND used<planned", [key]))?;
            }
            wrote(c.execute("UPDATE plans SET build_stage=?2 WHERE project_id=?1", params![key,target.as_str()]))?;
            touch_plan(c, project, now)?;
            event(c, now, Some(project), "plan", None, None, target.as_str())
        })
    }

    pub fn restock(&self) -> BResult<Vec<RestockPart>> {
        self.reading(|c| {
            let sql = format!("{PARTS_QUERY} WHERE p.build_stage IN ('built','sold') AND b.received<b.used
                ORDER BY i.name COLLATE NOCASE,b.item_id,b.project_id");
            rows(c, &sql, [], |r| Ok(RestockPart {
                project: ProjectId::parse(&r.get::<_, String>(5)?).map_err(|_| invalid())?,
                template_name: r.get(6)?, part: row_part(r)?,
            }))
        })
    }

    pub fn receive_part(&mut self, project: ProjectId, item: RecordId, expected: u32, received: u32, now: i64) -> BResult<()> {
        let now = timestamp(now)?;
        self.writing(|c| {
            if stage(c, project)? == BuildStage::Planning { return Err(BuilderError::Conflict("finish this build before receiving replacement parts")); }
            let (used, current): (u32,u32) = read(c.query_row(
                "SELECT used,received FROM project_parts WHERE project_id=?1 AND item_id=?2",
                params![project.as_bytes().as_slice(),item.as_bytes().as_slice()], |r| Ok((r.get(0)?,r.get(1)?)),
            ).optional())?.ok_or(BuilderError::NotFound("project part"))?;
            if received == current { return Ok(()); }
            if current != expected { return Err(BuilderError::Conflict("Another receipt changed this line. Refresh the list.")); }
            if received < current || received > used { return Err(BuilderError::Conflict("receipt exceeds outstanding quantity or decreases received stock")); }
            change_stock(c, item, i64::from(received - current), now)?;
            wrote(c.execute("UPDATE project_parts SET received=?3 WHERE project_id=?1 AND item_id=?2",
                params![project.as_bytes().as_slice(),item.as_bytes().as_slice(),received]))?;
            touch_plan(c, project, now)?;
            event(c, now, Some(project), "bill", None, Some(item), "received")
        })
    }
}
