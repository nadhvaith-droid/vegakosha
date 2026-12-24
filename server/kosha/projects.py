# SPDX-License-Identifier: AGPL-3.0-or-later
"""Projects: fully configurable general-purpose project grouping with custom properties,
project subsystems, user-defined stage pipelines & gate checklists, test/experiment logs,
deliverables, WBS overview & Stage x Subsystem matrix, and sanitized Showcase/Applicant Pack exports.
"""
from __future__ import annotations

import csv
import io
import json
import re
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone

from . import access, db, store
from .web import bad, conflict, not_found

STATUSES = ("open", "closed", "completed", "archived")
CLOSED_STATUSES = ("closed", "completed", "archived")
STATUS_LABEL = {
    "open": "Open",
    "closed": "Closed",
    "completed": "Completed",
    "archived": "Archived",
}
STAGE_STATUSES = ("upcoming", "active", "completed", "blocked")
CATEGORIES = ("Competition", "Research", "Internal R&D", "Subsystem Build")
DEFAULT_STAGE_GATES = ["Concept", "SRR", "PDR", "CDR", "FRR", "Test / Validation", "Closed / Handed Over"]

# Optional editable quick-fill presets for the UI (never locked, never applied unless user picks one).
STARTER_PRESETS = {
    "blank": {
        "label": "Blank Custom",
        "stages": [],
        "subsystems": [],
    },
    "competition_rocketry": {
        "label": "Competition Rocketry",
        "stages": [
            {"name": "Concept", "status": "active", "checklist": ["Requirements & mission profile defined", "Preliminary mass budget drafted"]},
            {"name": "SRR", "status": "upcoming", "checklist": ["System requirements signed off", "Long-lead parts identified"]},
            {"name": "PDR", "status": "upcoming", "checklist": ["Preliminary CAD & sim review passed", "Subsystem interfaces frozen"]},
            {"name": "CDR", "status": "upcoming", "checklist": ["All flight CAD Released", "BOM procurement ordered"]},
            {"name": "FRR", "status": "upcoming", "checklist": ["Ground/static tests passed", "Safety checklist signed off"]},
            {"name": "Flight", "status": "upcoming", "checklist": ["Flight telemetry & recovery logged"]},
            {"name": "Close-Out", "status": "upcoming", "checklist": ["Post-flight report attached", "Close-out documentation complete"]},
        ],
        "subsystems": [
            {"name": "Avionics"},
            {"name": "Propulsion"},
            {"name": "Airframe"},
            {"name": "Recovery"},
            {"name": "Ejection"},
        ],
    },
    "research_rd": {
        "label": "Research / R&D",
        "stages": [
            {"name": "Proposal", "status": "active", "checklist": ["Problem statement & scope agreed", "Literature / prior-art inputs linked"]},
            {"name": "Modeling / Sim", "status": "upcoming", "checklist": ["CAD/simulation baseline checked in", "Validation criteria defined"]},
            {"name": "Bench Test", "status": "upcoming", "checklist": ["Test setup verified", "Raw test logs attached"]},
            {"name": "Analysis", "status": "upcoming", "checklist": ["Sim vs test correlation complete"]},
            {"name": "Report", "status": "upcoming", "checklist": ["Final report linked", "Archive exported"]},
        ],
        "subsystems": [],
    },
}

TEST_OUTCOMES = ("Pass", "Anomaly", "Failure", "pass", "anomaly", "fail")
DELIVERABLE_STATUSES = ("todo", "in_progress", "review", "done")
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._/\-]{0,39}$")
FIELDS = (
    "code", "name", "customer", "status", "start_date", "due_date", "description",
    "stage_gate", "team_name", "next_gate_date", "category", "lead_user_id",
)
FOLDER_SET = ["GA and layout", "Design", "Customer documents", "Purchase", "Manuals"]


def stage_gates() -> list[str]:
    gates = db.get_setting("project_stage_gates")
    if isinstance(gates, list) and gates:
        return [str(g).strip() for g in gates if str(g).strip()]
    return list(DEFAULT_STAGE_GATES)


def clean_date(value, label: str) -> str | None:
    v = str(value or "").strip()
    if not v:
        return None
    try:
        return date.fromisoformat(v[:10]).isoformat()
    except ValueError:
        raise bad(f"{label} must be a date like 2026-10-13.")


def clean_code(code) -> str:
    c = re.sub(r"\s+", " ", str(code or "").strip())
    if not CODE_RE.match(c):
        raise bad("A project code needs 1 to 40 letters or digits; dots, dashes, slashes and spaces are allowed "
                  "inside it (e.g. PRJ-2027-001).")
    return c


def _clean_properties(raw) -> dict[str, str]:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        raise bad("properties must be a JSON object of key-value pairs.")
    out: dict[str, str] = {}
    for k, v in raw.items():
        ks = str(k or "").strip()[:80]
        if ks:
            out[ks] = str("" if v is None else v).strip()[:300]
    return out


def _clean_subsystems(raw) -> list[dict]:
    if not raw:
        return []
    if not isinstance(raw, list):
        raise bad("subsystems must be a list.")
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            name = item.strip()[:80]
            obj = {"name": name, "lead_user_id": None, "member_ids": [], "folder_id": None}
        elif isinstance(item, dict):
            name = str(item.get("name") or "").strip()[:80]
            mids = []
            for m in (item.get("member_ids") or []):
                try:
                    mids.append(int(m))
                except (TypeError, ValueError):
                    pass
            obj = {
                "name": name,
                "lead_user_id": int(item["lead_user_id"]) if item.get("lead_user_id") else None,
                "member_ids": sorted(set(mids)),
                "folder_id": int(item["folder_id"]) if item.get("folder_id") else None,
            }
        else:
            continue
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(obj)
    return out


def _clean_checklist(raw) -> list[dict]:
    out: list[dict] = []
    if not raw:
        return out
    for entry in raw:
        if isinstance(entry, str):
            text = entry.strip()[:240]
            if text:
                out.append({"id": uuid.uuid4().hex[:8], "text": text, "done": False, "checked_by": None, "checked_at": None})
        elif isinstance(entry, dict):
            text = str(entry.get("text") or "").strip()[:240]
            if text:
                out.append({
                    "id": str(entry.get("id") or uuid.uuid4().hex[:8])[:32],
                    "text": text,
                    "done": bool(entry.get("done")),
                    "checked_by": entry.get("checked_by"),
                    "checked_at": entry.get("checked_at"),
                })
    return out


def _parse_json(raw: str | None, fallback):
    if not raw:
        return fallback
    try:
        val = json.loads(raw)
        return val if isinstance(val, type(fallback)) else fallback
    except ValueError:
        return fallback


def _normalize_outcome(val: str) -> str:
    low = str(val or "pass").strip().lower()
    if low == "pass":
        return "Pass"
    if low == "anomaly":
        return "Anomaly"
    if low in ("fail", "failure"):
        return "Failure"
    raise bad("Outcome must be Pass, Anomaly, or Failure.")


def project_or_404(pid: int, include_deleted: bool = False) -> dict:
    p = db.one("SELECT * FROM projects WHERE id = ?", (pid,))
    if not p or (not include_deleted and p.get("deleted")) or not access.scope().can_see_project(pid):
        raise not_found("Project not found")
    return p


def _folder_rel_path(folder_id: int | None) -> str:
    if not folder_id:
        return ""
    parts: list[str] = []
    cur = db.one("SELECT id, name, parent_id FROM folders WHERE id = ?", (int(folder_id),))
    seen: set[int] = set()
    while cur and cur.get("parent_id") is not None and cur["id"] not in seen:
        seen.add(cur["id"])
        parts.append(cur["name"])
        cur = db.one("SELECT id, name, parent_id FROM folders WHERE id = ?", (cur["parent_id"],))
    parts.reverse()
    return "/".join(parts)


def _subtree_folder_ids(folder_id: int | None) -> list[int]:
    if not folder_id:
        return []
    out: list[int] = []
    queue = [int(folder_id)]
    seen: set[int] = set()
    while queue:
        fid = queue.pop(0)
        if fid in seen:
            continue
        seen.add(fid)
        out.append(fid)
        children = db.rows("SELECT id FROM folders WHERE parent_id = ?", (fid,))
        for c in children:
            queue.append(c["id"])
    return out


def _project_doc_ids(pid: int) -> list[int]:
    rows = db.rows(
        "SELECT DISTINCT d.id FROM documents d "
        "JOIN project_items pi ON pi.item_id = d.item_id "
        "WHERE pi.project_id = ? AND d.deleted = 0",
        (pid,),
    )
    return [r["id"] for r in rows]


def _project_bom_rows(pid: int) -> list[dict]:
    return db.rows(
        "SELECT DISTINCT b.id, b.state, b.revision, b.item_id, i.part_number, i.description "
        "FROM boms b JOIN project_items pi ON pi.item_id = b.item_id "
        "JOIN items i ON i.id = b.item_id "
        "WHERE pi.project_id = ? ORDER BY i.part_number, b.id",
        (pid,),
    )


# --------------------------------------------------------------- stages --

def list_stages(pid: int) -> list[dict]:
    project_or_404(pid)
    rows = db.rows("SELECT * FROM project_stages WHERE project_id = ? ORDER BY position, id", (pid,))
    out: list[dict] = []
    for r in rows:
        cl = _parse_json(r.get("checklist_json"), [])
        done = sum(1 for c in cl if isinstance(c, dict) and c.get("done"))
        out.append({
            "id": r["id"],
            "project_id": r["project_id"],
            "position": r["position"],
            "name": r["name"],
            "target_date": r.get("target_date"),
            "status": r.get("status") or "upcoming",
            "checklist": cl,
            "checks_done": done,
            "checks_total": len(cl),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        })
    return out


def _sync_project_stage_gate(pid: int) -> None:
    stages = db.rows("SELECT name, status FROM project_stages WHERE project_id = ? ORDER BY position, id", (pid,))
    if not stages:
        return
    active = next((s["name"] for s in stages if s["status"] == "active"), None)
    if not active:
        active = next((s["name"] for s in stages if s["status"] in ("blocked", "upcoming")), stages[-1]["name"])
    db.update("projects", pid, {"stage_gate": active, "updated_at": db.now()})


def replace_stages(user: dict, pid: int, stages_raw: list[dict]) -> list[dict]:
    project_or_404(pid)
    if not isinstance(stages_raw, list):
        raise bad("stages must be a list.")
    now = db.now()
    existing_ids = {r["id"] for r in db.rows("SELECT id FROM project_stages WHERE project_id = ?", (pid,))}
    kept_ids: set[int] = set()
    with db.tx():
        for idx, s in enumerate(stages_raw):
            if not isinstance(s, dict):
                continue
            name = str(s.get("name") or "").strip()[:100]
            if not name:
                continue
            st = str(s.get("status") or "upcoming").strip().lower()
            if st not in STAGE_STATUSES:
                st = "upcoming"
            tdate = clean_date(s.get("target_date"), f"Stage '{name}' target date")
            cl = _clean_checklist(s.get("checklist") or [])
            sid = int(s["id"]) if s.get("id") and str(s["id"]).isdigit() else None
            if sid and sid in existing_ids:
                db.update("project_stages", sid, {
                    "position": idx, "name": name, "target_date": tdate,
                    "status": st, "checklist_json": json.dumps(cl), "updated_at": now,
                })
                kept_ids.add(sid)
            else:
                new_id = db.insert("project_stages", {
                    "project_id": pid, "position": idx, "name": name, "target_date": tdate,
                    "status": st, "checklist_json": json.dumps(cl), "created_at": now, "updated_at": now,
                })
                kept_ids.add(new_id)
        for old_id in existing_ids - kept_ids:
            db.execute("DELETE FROM project_stages WHERE id = ? AND project_id = ?", (old_id, pid))
        _sync_project_stage_gate(pid)
        db.audit(user["id"], "project_stages_update", "project", pid, f"{len(kept_ids)} stage(s)")
    return list_stages(pid)


def update_stage(user: dict, pid: int, sid: int, data: dict) -> dict:
    project_or_404(pid)
    row = db.one("SELECT * FROM project_stages WHERE id = ? AND project_id = ?", (sid, pid))
    if not row:
        raise not_found("Stage not found")
    vals: dict = {}
    if "name" in data:
        nm = str(data["name"] or "").strip()[:100]
        if not nm:
            raise bad("Stage name cannot be empty.")
        vals["name"] = nm
    if "target_date" in data:
        vals["target_date"] = clean_date(data.get("target_date"), "Target date")
    if "status" in data:
        st = str(data["status"] or "").strip().lower()
        if st not in STAGE_STATUSES:
            raise bad("Status must be upcoming, active, completed, or blocked.")
        vals["status"] = st
    if "checklist" in data:
        vals["checklist_json"] = json.dumps(_clean_checklist(data.get("checklist") or []))
    if "position" in data:
        vals["position"] = int(data["position"])
    if vals:
        vals["updated_at"] = db.now()
        with db.tx():
            db.update("project_stages", sid, vals)
            _sync_project_stage_gate(pid)
            db.audit(user["id"], "project_stage_update", "project", pid, f"stage={sid}")
    return next(s for s in list_stages(pid) if s["id"] == sid)


def toggle_stage_check(user: dict, pid: int, sid: int, check_id: str) -> dict:
    project_or_404(pid)
    row = db.one("SELECT * FROM project_stages WHERE id = ? AND project_id = ?", (sid, pid))
    if not row:
        raise not_found("Stage not found")
    cl = _parse_json(row.get("checklist_json"), [])
    found = False
    now = db.now()
    for c in cl:
        if str(c.get("id")) == str(check_id):
            c["done"] = not bool(c.get("done"))
            c["checked_by"] = user.get("full_name") or user.get("username") if c["done"] else None
            c["checked_at"] = now if c["done"] else None
            found = True
            break
    if not found:
        raise not_found("Checklist item not found")
    with db.tx():
        db.update("project_stages", sid, {"checklist_json": json.dumps(cl), "updated_at": now})
        db.audit(user["id"], "project_stage_check_toggle", "project", pid, f"stage={sid},check={check_id}")
    return next(s for s in list_stages(pid) if s["id"] == sid)


def advance_stage(user: dict, pid: int, sid: int, rationale: str = "", override_open_checks: bool = False) -> dict:
    """Complete stage `sid`, activate the next stage, and record an audit receipt.
    Allows advancing past open checklist items only when `override_open_checks=True` with a rationale.
    """
    project_or_404(pid)
    clean_rationale = " ".join(str(rationale or "").split())[:500]
    if not clean_rationale:
        raise bad("Enter a rationale for advancing this stage.")
    stages = list_stages(pid)
    idx = next((i for i, s in enumerate(stages) if s["id"] == sid), None)
    if idx is None:
        raise not_found("Stage not found")
    cur = stages[idx]
    open_checks = [c for c in (cur.get("checklist") or []) if not c.get("done")]
    if open_checks and not override_open_checks:
        raise bad(f"Stage '{cur['name']}' has {len(open_checks)} open checklist item(s). Check 'Advance with Logged Exception' to override.")
    nxt = stages[idx + 1] if idx + 1 < len(stages) else None
    now = db.now()
    action = "stage_advance_override" if (open_checks and override_open_checks) else "stage_advance"
    prefix = f"[Override: {len(open_checks)} open check(s)] " if (open_checks and override_open_checks) else ""
    detail = f"{prefix}{cur['name']} -> {nxt['name'] if nxt else 'Completed'}: {clean_rationale}"
    with db.tx():
        db.update("project_stages", sid, {"status": "completed", "updated_at": now})
        if nxt:
            db.update("project_stages", nxt["id"], {"status": "active", "updated_at": now})
        _sync_project_stage_gate(pid)
        db.audit(user["id"], action, "project", pid, detail)
    updated = list_stages(pid)
    return {
        "stage": next(s for s in updated if s["id"] == sid),
        "next_stage": next((s for s in updated if nxt and s["id"] == nxt["id"]), None),
        "override": bool(open_checks and override_open_checks),
        "audit_receipt": db.latest_audit("project", pid),
    }


# ------------------------------------------------------- close-out gate --

def closeout_checklist(pid: int) -> dict:
    p = project_or_404(pid)
    boms = _project_bom_rows(pid)
    unreleased_boms = [f"{b['part_number']} ({b['state']})" for b in boms if b["state"] != "released"]
    boms_ok = len(unreleased_boms) == 0

    doc_ids = _project_doc_ids(pid)
    open_blockers = 0
    if doc_ids:
        ph = ",".join("?" * len(doc_ids))
        try:
            open_blockers = db.scalar(
                f"SELECT COUNT(*) FROM review_pins WHERE document_id IN ({ph}) AND status = 'open' AND severity = 'blocker'",
                tuple(doc_ids),
            ) or 0
        except Exception:
            open_blockers = 0
    pins_ok = open_blockers == 0

    test_count = db.scalar("SELECT COUNT(*) FROM test_campaigns WHERE project_id = ?", (pid,)) or 0
    report_inputs = db.scalar(
        "SELECT COUNT(*) FROM input_projects ip JOIN inputs i ON i.id = ip.input_id "
        "WHERE ip.project_id = ? AND i.deleted = 0",
        (pid,),
    ) or 0
    report_ok = (test_count > 0) or (report_inputs > 0)
    archive_ok = bool(p.get("closeout_archive_exported_at"))

    checks = [
        {"key": "boms_released", "label": "All project BOMs released", "ok": boms_ok,
         "detail": "OK" if boms_ok else f"Unreleased: {', '.join(unreleased_boms)}"},
        {"key": "no_blocker_pins", "label": "Zero open blocker review pins", "ok": pins_ok,
         "detail": "OK" if pins_ok else f"{open_blockers} open blocker pin(s)"},
        {"key": "test_or_report_linked", "label": "Test campaign or report input linked", "ok": report_ok,
         "detail": f"{test_count} test campaign(s), {report_inputs} input(s)" if report_ok else "Link a test campaign or report input"},
        {"key": "archive_exported", "label": "Project archive exported", "ok": archive_ok,
         "detail": f"Exported {p['closeout_archive_exported_at'][:10]}" if archive_ok else "Export archive before closing"},
    ]
    return {"project_id": pid, "all_ok": all(c["ok"] for c in checks), "checks": checks}


def mark_archive_exported(user: dict, pid: int) -> dict:
    with db.tx():
        project_or_404(pid)
        now = db.now()
        db.update("projects", pid, {"closeout_archive_exported_at": now, "updated_at": now})
        db.audit(user["id"], "project_archive_exported", "project", pid, now)
    return closeout_checklist(pid)


def _values(data: dict, current: dict | None = None) -> dict:
    out: dict = {}
    if "code" in data or current is None:
        out["code"] = clean_code(data.get("code"))
        out["code_key"] = out["code"].upper()
    for k in ("name", "customer", "description", "team_name", "category"):
        if k in data:
            out[k] = str(data.get(k) or "").strip()[:2000 if k == "description" else 200]
    if "lead_user_id" in data:
        out["lead_user_id"] = int(data["lead_user_id"]) if data.get("lead_user_id") else None
    if "properties" in data:
        out["properties_json"] = json.dumps(_clean_properties(data.get("properties")))
    if "subsystems" in data:
        out["subsystems_json"] = json.dumps(_clean_subsystems(data.get("subsystems")))
    if "stage_gate" in data:
        g = str(data.get("stage_gate") or "").strip()[:80]
        if g:
            out["stage_gate"] = g
    if "status" in data:
        s = str(data.get("status") or "").strip().lower()
        if s not in STATUSES:
            raise bad("Status must be open, closed, completed, or archived.")
        out["status"] = s
        if current is None or current["status"] != s:
            out["closed_at"] = db.now() if s in CLOSED_STATUSES else None
    if "start_date" in data:
        out["start_date"] = clean_date(data.get("start_date"), "Start date")
    if "due_date" in data:
        out["due_date"] = clean_date(data.get("due_date"), "Due date")
    if "next_gate_date" in data:
        out["next_gate_date"] = clean_date(data.get("next_gate_date"), "Next gate date")
    start = out.get("start_date", current["start_date"] if current else None)
    due = out.get("due_date", current["due_date"] if current else None)
    if start and due and due < start:
        raise bad("The due date is before the start date.")
    return out


def create(user: dict, data: dict) -> dict:
    vals = _values(data)
    if not vals.get("name"):
        vals["name"] = ""
    if "category" not in vals or not vals["category"]:
        vals["category"] = "Internal R&D"
    if "stage_gate" not in vals:
        stages_in = data.get("stages") or []
        vals["stage_gate"] = (str(stages_in[0].get("name") or "").strip() if stages_in and isinstance(stages_in[0], dict) else "") or stage_gates()[0]
    now = db.now()
    with db.tx():
        if db.scalar("SELECT id FROM projects WHERE code_key = ? AND COALESCE(deleted, 0) = 0", (vals["code_key"],)):
            raise conflict(f"There is already a project {vals['code']}.", "duplicate_code")
        pid = db.insert("projects", {**vals, "status": vals.get("status", "open"), "created_by": user["id"],
                                     "created_at": now, "updated_at": now})
        db.audit(user["id"], "project_create", "project", pid, vals["code"])
    if isinstance(data.get("stages"), list) and data["stages"]:
        replace_stages(user, pid, data["stages"])
    _auto_prefix_project_subsystems(pid, user.get("id"))
    return project_or_404(pid)


def update(user: dict, pid: int, data: dict) -> dict:
    force = bool(data.get("force")) and user.get("role") == "admin"
    with db.tx():
        p = project_or_404(pid)
        vals = _values({k: v for k, v in data.items() if k in (*FIELDS, "properties", "subsystems")}, p)
        if "code_key" in vals and vals["code_key"] != p["code_key"] and \
                db.scalar("SELECT id FROM projects WHERE code_key = ? AND id != ? AND COALESCE(deleted, 0) = 0", (vals["code_key"], pid)):
            raise conflict(f"There is already a project {vals['code']}.", "duplicate_code")

        closing = (vals.get("status") in CLOSED_STATUSES and p["status"] not in CLOSED_STATUSES) or (
            vals.get("stage_gate", "").lower().startswith("closed") and not (p.get("stage_gate") or "").lower().startswith("closed")
        )
        if closing and not force:
            cl = closeout_checklist(pid)
            if not cl["all_ok"]:
                missing = [f"{c['label']} ({c['detail']})" for c in cl["checks"] if not c["ok"]]
                raise bad("Cannot close project until close-out checklist is complete: " + "; ".join(missing),
                          "closeout_incomplete")
        if closing and "status" not in vals:
            vals["status"] = "completed"
            vals["closed_at"] = db.now()

        if vals:
            vals["updated_at"] = db.now()
            db.update("projects", pid, vals)
            db.audit(user["id"], "project_update", "project", pid, ",".join(k for k in vals if k != "updated_at"))
    if isinstance(data.get("stages"), list):
        replace_stages(user, pid, data["stages"])
    if "subsystems" in data:
        _auto_prefix_project_subsystems(pid, user.get("id"))
    if "code" in vals or "name" in vals or "customer" in vals:
        from . import inputs
        inputs.library.reindex_where("SELECT input_id FROM input_projects WHERE project_id = ?", (pid,))
    return project_or_404(pid)


def _auto_prefix_project_subsystems(pid: int, user_id: int | None) -> None:
    from . import numbering
    p = db.one("SELECT subsystems_json FROM projects WHERE id = ?", (pid,))
    subs = _parse_json(p.get("subsystems_json") if p else None, [])
    for sub in subs:
        fid = sub.get("folder_id")
        if fid:
            try:
                numbering.ensure_subsystem_prefix(int(fid), sub.get("name") or "", user_id)
            except Exception:
                pass


def link_item(user: dict, pid: int, item_id: int) -> bool:
    project_or_404(pid)
    if not db.scalar("SELECT id FROM items WHERE id = ?", (item_id,)):
        raise not_found("Part not found")
    with db.tx():
        if db.scalar("SELECT 1 FROM project_items WHERE project_id = ? AND item_id = ?", (pid, item_id)):
            return False
        db.execute("INSERT INTO project_items (project_id, item_id, created_by, created_at) VALUES (?, ?, ?, ?)",
                   (pid, item_id, user["id"], db.now()))
        db.audit(user["id"], "project_link_item", "project", pid, str(item_id))
    return True


def unlink_item(user: dict, pid: int, item_id: int) -> bool:
    project_or_404(pid)
    with db.tx():
        if not db.scalar("SELECT 1 FROM project_items WHERE project_id = ? AND item_id = ?", (pid, item_id)):
            return False
        db.execute("DELETE FROM project_items WHERE project_id = ? AND item_id = ?", (pid, item_id))
        db.audit(user["id"], "project_unlink_item", "project", pid, str(item_id))
    return True


def items_of(pid: int) -> list[dict]:
    return db.rows("SELECT i.id, i.part_number, i.description, i.item_type, i.state, i.revision FROM project_items pi "
                   "JOIN items i ON i.id = pi.item_id WHERE pi.project_id = ?" + access.scope().items() +
                   " ORDER BY i.part_number", (pid,))


def projects_of_item(item_id: int) -> list[dict]:
    return db.rows("SELECT p.id, p.code, p.name, p.status FROM project_items pi JOIN projects p ON p.id = pi.project_id "
                   "WHERE pi.item_id = ? AND COALESCE(p.deleted, 0) = 0" + access.scope().projects() + " ORDER BY p.code", (item_id,))


def search(q: str = "", status: str = "", limit: int = 200) -> list[dict]:
    where, params = [], []
    if status == "closed":
        where.append("p.status IN ('closed','completed','archived')")
    elif status in STATUSES:
        where.append("p.status = ?")
        params.append(status)
    for t in (q or "").split():
        where.append("(p.code LIKE ? OR p.name LIKE ? OR p.customer LIKE ? OR p.team_name LIKE ? OR p.category LIKE ?)")
        params += [f"%{t}%"] * 5
    sql = ("SELECT p.*, (SELECT COUNT(*) FROM project_items pi WHERE pi.project_id = p.id) AS item_count "
           "FROM projects p WHERE COALESCE(p.deleted, 0) = 0" + "".join(" AND " + w for w in where) + access.scope().projects() +
           " ORDER BY CASE p.status WHEN 'open' THEN 0 ELSE 1 END, p.code_key LIMIT ?")
    return db.rows(sql, [*params, max(1, min(int(limit), 1000))])


def folder_set() -> list[str]:
    return db.get_setting("project_folder_set") or FOLDER_SET


# ---------------------------------------------------------- test campaigns --

def _bom_snapshot(bom_id: int | None) -> dict:
    if not bom_id:
        return {}
    b = db.one("SELECT b.*, i.part_number FROM boms b JOIN items i ON i.id = b.item_id WHERE b.id = ?", (bom_id,))
    if not b:
        return {}
    lines = db.rows(
        "SELECT bl.qty, i.part_number, i.revision, i.state, i.description "
        "FROM bom_lines bl JOIN items i ON i.id = bl.child_item_id "
        "WHERE bl.bom_id = ? ORDER BY i.part_number",
        (bom_id,),
    )
    return {"bom_id": b["id"], "parent_pn": b["part_number"], "revision": b["revision"],
            "state": b["state"], "lines": lines}


def list_test_campaigns(pid: int) -> list[dict]:
    project_or_404(pid)
    rows = db.rows(
        "SELECT tc.*, u.full_name AS created_by_name, ps.name AS stage_name "
        "FROM test_campaigns tc "
        "LEFT JOIN users u ON u.id = tc.created_by "
        "LEFT JOIN project_stages ps ON ps.id = tc.stage_id "
        "WHERE tc.project_id = ? ORDER BY COALESCE(tc.conducted_at, tc.created_at) DESC, tc.id DESC",
        (pid,),
    )
    out = []
    for r in rows:
        item = dict(r)
        item["as_built_snapshot"] = _parse_json(item.pop("as_built_snapshot_json", "{}"), {})
        item["deviation_ids"] = _parse_json(item.pop("deviation_ids_json", "[]"), [])
        item["input_ids"] = _parse_json(item.pop("input_ids_json", "[]"), [])
        out.append(item)
    return out


def create_test_campaign(user: dict, pid: int, data: dict) -> dict:
    project_or_404(pid)
    title = str(data.get("title") or "").strip()[:200]
    if not title:
        raise bad("Give the test campaign a title.")
    outcome = _normalize_outcome(data.get("outcome") or "Pass")
    bom_id = int(data["bom_id"]) if data.get("bom_id") else None
    stage_id = int(data["stage_id"]) if data.get("stage_id") else None
    dev_ids = [int(x) for x in (data.get("deviation_ids") or []) if str(x).isdigit()]
    inp_ids = [int(x) for x in (data.get("input_ids") or []) if str(x).isdigit()]
    snap = _bom_snapshot(bom_id)
    now = db.now()
    with db.tx():
        tid = db.insert("test_campaigns", {
            "project_id": pid,
            "title": title,
            "campaign_type": str(data.get("campaign_type") or "Test").strip()[:60] or "Test",
            "bom_id": bom_id,
            "stage_id": stage_id,
            "as_built_snapshot_json": json.dumps(snap),
            "deviation_ids_json": json.dumps(dev_ids),
            "outcome": outcome,
            "summary": str(data.get("summary") or "").strip()[:2000],
            "input_ids_json": json.dumps(inp_ids),
            "conducted_at": clean_date(data.get("conducted_at"), "Test date"),
            "created_by": user["id"],
            "created_at": now,
            "updated_at": now,
        })
        db.audit(user["id"], "test_campaign_create", "project", pid, f"{title} ({outcome})")
    return next(r for r in list_test_campaigns(pid) if r["id"] == tid)


def update_test_campaign(user: dict, pid: int, tid: int, data: dict) -> dict:
    project_or_404(pid)
    row = db.one("SELECT * FROM test_campaigns WHERE id = ? AND project_id = ?", (tid, pid))
    if not row:
        raise not_found("Test campaign not found")
    vals: dict = {}
    if "title" in data:
        t = str(data["title"] or "").strip()[:200]
        if not t:
            raise bad("Give the test campaign a title.")
        vals["title"] = t
    if "campaign_type" in data:
        vals["campaign_type"] = str(data["campaign_type"] or "Test").strip()[:60] or "Test"
    if "outcome" in data:
        vals["outcome"] = _normalize_outcome(data["outcome"])
    if "stage_id" in data:
        vals["stage_id"] = int(data["stage_id"]) if data.get("stage_id") else None
    if "summary" in data:
        vals["summary"] = str(data["summary"] or "").strip()[:2000]
    if "conducted_at" in data:
        vals["conducted_at"] = clean_date(data.get("conducted_at"), "Test date")
    if "deviation_ids" in data:
        vals["deviation_ids_json"] = json.dumps([int(x) for x in (data["deviation_ids"] or []) if str(x).isdigit()])
    if "input_ids" in data:
        vals["input_ids_json"] = json.dumps([int(x) for x in (data["input_ids"] or []) if str(x).isdigit()])
    if vals:
        vals["updated_at"] = db.now()
        with db.tx():
            db.update("test_campaigns", tid, vals)
            db.audit(user["id"], "test_campaign_update", "project", pid, str(tid))
    return next(r for r in list_test_campaigns(pid) if r["id"] == tid)


def delete_test_campaign(user: dict, pid: int, tid: int) -> None:
    project_or_404(pid)
    with db.tx():
        db.execute("DELETE FROM test_campaigns WHERE id = ? AND project_id = ?", (tid, pid))
        db.audit(user["id"], "test_campaign_delete", "project", pid, str(tid))


# ------------------------------------------------------------ deliverables --

def list_deliverables(pid: int) -> list[dict]:
    project_or_404(pid)
    return db.rows(
        "SELECT d.*, u.full_name AS assignee_name, i.part_number AS item_pn, ps.name AS stage_name "
        "FROM project_deliverables d "
        "LEFT JOIN users u ON u.id = d.assignee_id "
        "LEFT JOIN items i ON i.id = d.linked_item_id "
        "LEFT JOIN project_stages ps ON ps.id = d.stage_id "
        "WHERE d.project_id = ? ORDER BY COALESCE(d.due_date, '9999-12-31'), d.id",
        (pid,),
    )


def create_deliverable(user: dict, pid: int, data: dict) -> dict:
    project_or_404(pid)
    title = str(data.get("title") or "").strip()[:200]
    if not title:
        raise bad("Give the deliverable a title.")
    status = str(data.get("status") or "todo").strip().lower()
    if status not in DELIVERABLE_STATUSES:
        raise bad("Status must be todo, in_progress, review, or done.")
    sub_fid = int(data["subsystem_folder_id"]) if data.get("subsystem_folder_id") else None
    sub_name = str(data.get("subsystem_name") or "").strip()[:100]
    if sub_fid and not sub_name:
        sub_name = db.scalar("SELECT name FROM folders WHERE id = ?", (sub_fid,)) or ""
    stage_id = int(data["stage_id"]) if data.get("stage_id") else None
    now = db.now()
    with db.tx():
        did = db.insert("project_deliverables", {
            "project_id": pid,
            "subsystem_folder_id": sub_fid,
            "subsystem_name": sub_name,
            "stage_id": stage_id,
            "title": title,
            "assignee_id": int(data["assignee_id"]) if data.get("assignee_id") else None,
            "linked_item_id": int(data["linked_item_id"]) if data.get("linked_item_id") else None,
            "linked_bom_id": int(data["linked_bom_id"]) if data.get("linked_bom_id") else None,
            "due_date": clean_date(data.get("due_date"), "Due date"),
            "status": status,
            "created_by": user["id"],
            "created_at": now,
            "updated_at": now,
        })
        db.audit(user["id"], "deliverable_create", "project", pid, title)
    return next(r for r in list_deliverables(pid) if r["id"] == did)


def update_deliverable(user: dict, pid: int, did: int, data: dict) -> dict:
    project_or_404(pid)
    row = db.one("SELECT * FROM project_deliverables WHERE id = ? AND project_id = ?", (did, pid))
    if not row:
        raise not_found("Deliverable not found")
    vals: dict = {}
    if "title" in data:
        t = str(data["title"] or "").strip()[:200]
        if not t:
            raise bad("Give the deliverable a title.")
        vals["title"] = t
    if "status" in data:
        s = str(data["status"] or "").strip().lower()
        if s not in DELIVERABLE_STATUSES:
            raise bad("Status must be todo, in_progress, review, or done.")
        vals["status"] = s
    if "subsystem_name" in data:
        vals["subsystem_name"] = str(data["subsystem_name"] or "").strip()[:100]
    if "subsystem_folder_id" in data:
        vals["subsystem_folder_id"] = int(data["subsystem_folder_id"]) if data.get("subsystem_folder_id") else None
    if "stage_id" in data:
        vals["stage_id"] = int(data["stage_id"]) if data.get("stage_id") else None
    if "assignee_id" in data:
        vals["assignee_id"] = int(data["assignee_id"]) if data.get("assignee_id") else None
    if "due_date" in data:
        vals["due_date"] = clean_date(data.get("due_date"), "Due date")
    if vals:
        vals["updated_at"] = db.now()
        with db.tx():
            db.update("project_deliverables", did, vals)
            db.audit(user["id"], "deliverable_update", "project", pid, str(did))
    return next(r for r in list_deliverables(pid) if r["id"] == did)


def delete_deliverable(user: dict, pid: int, did: int) -> None:
    project_or_404(pid)
    with db.tx():
        db.execute("DELETE FROM project_deliverables WHERE id = ? AND project_id = ?", (did, pid))
        db.audit(user["id"], "deliverable_delete", "project", pid, str(did))


# ------------------------------------------- team health & bottlenecks --

def team_health(project_id: int | None = None) -> dict:
    today_iso = date.today().isoformat()
    proj_filter = " AND d.project_id = ?" if project_id else " AND p.status = 'open'"
    params = (today_iso, project_id) if project_id else (today_iso,)
    overdue = db.rows(
        "SELECT d.id, d.project_id, p.code AS project_code, d.subsystem_name, d.title, d.due_date, d.status, "
        "u.full_name AS assignee_name "
        "FROM project_deliverables d "
        "JOIN projects p ON p.id = d.project_id "
        "LEFT JOIN users u ON u.id = d.assignee_id "
        "WHERE d.status != 'done' AND d.due_date IS NOT NULL AND d.due_date < ?" + proj_filter +
        " ORDER BY d.due_date",
        params,
    )

    cutoff = (datetime.now(timezone.utc) - timedelta(hours=72)).isoformat(timespec="seconds")
    if project_id:
        pdoc_ids = _project_doc_ids(project_id)
        if pdoc_ids:
            ph = ",".join("?" * len(pdoc_ids))
            stale = db.rows(
                f"SELECT d.id, d.filename, d.part_number, d.checked_out_at, u.full_name AS locked_by_name "
                f"FROM documents d LEFT JOIN users u ON u.id = d.checked_out_by "
                f"WHERE d.id IN ({ph}) AND d.deleted = 0 AND d.checked_out_by IS NOT NULL "
                f"AND d.checked_out_at IS NOT NULL AND d.checked_out_at < ? ORDER BY d.checked_out_at",
                (*pdoc_ids, cutoff),
            )
        else:
            stale = []
    else:
        stale = db.rows(
            "SELECT d.id, d.filename, d.part_number, d.checked_out_at, u.full_name AS locked_by_name "
            "FROM documents d LEFT JOIN users u ON u.id = d.checked_out_by "
            "WHERE d.deleted = 0 AND d.checked_out_by IS NOT NULL AND d.checked_out_at IS NOT NULL "
            "AND d.checked_out_at < ? ORDER BY d.checked_out_at",
            (cutoff,),
        )

    long_lead: list[dict] = []
    if project_id:
        open_projects = db.rows("SELECT id, code, name, next_gate_date, due_date, stage_gate FROM projects WHERE id = ?", (project_id,))
    else:
        open_projects = db.rows("SELECT id, code, name, next_gate_date, due_date, stage_gate FROM projects WHERE status = 'open' AND COALESCE(deleted, 0) = 0")
    today = date.today()
    for prj in open_projects:
        target_str = prj.get("next_gate_date") or prj.get("due_date")
        if not target_str:
            continue
        try:
            days_left = (date.fromisoformat(target_str[:10]) - today).days
        except ValueError:
            continue
        lines = db.rows(
            "SELECT DISTINCT bl.id, i.part_number, i.description, bl.make_or_buy, bl.lead_time_days, bl.order_status "
            "FROM bom_lines bl "
            "JOIN boms b ON b.id = bl.bom_id "
            "JOIN project_items pi ON pi.item_id = b.item_id "
            "JOIN items i ON i.id = bl.child_item_id "
            "WHERE pi.project_id = ? AND bl.order_status = 'Not Ordered' "
            "AND bl.lead_time_days IS NOT NULL AND LOWER(bl.make_or_buy) IN ('buy', 'fab')",
            (prj["id"],),
        )
        for ln in lines:
            if int(ln["lead_time_days"]) > days_left:
                long_lead.append({
                    "project_id": prj["id"],
                    "project_code": prj["code"],
                    "stage_gate": prj.get("stage_gate") or "",
                    "target_date": target_str[:10],
                    "days_remaining": days_left,
                    "part_number": ln["part_number"],
                    "description": ln["description"] or "",
                    "make_or_buy": ln["make_or_buy"],
                    "lead_time_days": int(ln["lead_time_days"]),
                    "order_status": ln["order_status"],
                })

    return {
        "overdue_deliverables": overdue,
        "stale_checkouts": stale,
        "long_lead_alerts": long_lead,
    }


# -------------------------------------------- project overview & WBS data --

def _resolve_subsystems_for_project(p: dict, deliverables: list[dict]) -> list[dict]:
    subs = _parse_json(p.get("subsystems_json"), [])
    if subs:
        return subs
    out: list[dict] = []
    seen: set[str] = set()
    if p.get("folder_id"):
        kids = db.rows("SELECT id, name, lead_user_id FROM folders WHERE parent_id = ? ORDER BY name COLLATE NOCASE", (p["folder_id"],))
        for k in kids:
            seen.add(k["name"].lower())
            out.append({"name": k["name"], "lead_user_id": k.get("lead_user_id"), "member_ids": [], "folder_id": k["id"]})
    for d in deliverables:
        nm = (d.get("subsystem_name") or "").strip()
        if nm and nm.lower() not in seen:
            seen.add(nm.lower())
            out.append({"name": nm, "lead_user_id": None, "member_ids": [], "folder_id": d.get("subsystem_folder_id")})
    return out


def project_overview(pid: int) -> dict:
    p = project_or_404(pid)
    stages = list_stages(pid)
    deliverables = list_deliverables(pid)
    tests = list_test_campaigns(pid)
    boms = _project_bom_rows(pid)
    items = items_of(pid)
    closeout = closeout_checklist(pid)
    bottlenecks = team_health(pid)
    user_map = {r["id"]: r["full_name"] for r in db.rows("SELECT id, full_name FROM users")}

    master_bom = next((b for b in boms if b["state"] == "released"), boms[0] if boms else None)
    raw_subs = _resolve_subsystems_for_project(p, deliverables)
    today_iso = date.today().isoformat()

    enriched_subs: list[dict] = []
    matrix_cells: dict[str, dict] = {}
    for sub in raw_subs:
        sname = sub["name"]
        fid = sub.get("folder_id")
        subtree = _subtree_folder_ids(fid)
        member_ids = set(sub.get("member_ids") or [])
        if fid:
            for r in db.rows("SELECT user_id FROM subsystem_members WHERE folder_id = ?", (fid,)):
                member_ids.add(r["user_id"])

        cad = {"released": 0, "prototyping": 0, "in_work": 0, "in_review": 0, "total": 0}
        blocker_pins = 0
        active_devs = 0
        files_brief: list[dict] = []
        top_items: list[dict] = []

        if subtree:
            ph = ",".join("?" * len(subtree))
            docs = db.rows(
                f"SELECT id, filename, part_number, revision, state, folder_id, updated_at "
                f"FROM documents WHERE folder_id IN ({ph}) AND deleted = 0 ORDER BY updated_at DESC",
                tuple(subtree),
            )
            cad["total"] = len(docs)
            for d in docs:
                st = d.get("state") or "in_work"
                if st in cad:
                    cad[st] += 1
                else:
                    cad["in_work"] += 1
            files_brief = [
                {"id": d["id"], "filename": d["filename"], "part_number": d.get("part_number") or "",
                 "revision": d.get("revision") or "", "state": d.get("state") or "in_work",
                 "href": f"#/doc/{d['id']}"}
                for d in docs[:15]
            ]
            dids = [d["id"] for d in docs]
            if dids:
                dph = ",".join("?" * len(dids))
                try:
                    blocker_pins = db.scalar(
                        f"SELECT COUNT(*) FROM review_pins WHERE document_id IN ({dph}) AND status = 'open' AND severity = 'blocker'",
                        tuple(dids),
                    ) or 0
                except Exception:
                    blocker_pins = 0
                try:
                    active_devs = db.scalar(
                        f"SELECT COUNT(DISTINCT da.deviation_id) FROM deviation_items da "
                        f"JOIN deviations dv ON dv.id = da.deviation_id "
                        f"WHERE da.document_id IN ({dph}) AND dv.state IN ('submitted','approved')",
                        tuple(dids),
                    ) or 0
                except Exception:
                    active_devs = 0

            # Level-2 WBS items: top assemblies/docs first
            for d in docs[:4]:
                top_items.append({
                    "kind": "file",
                    "id": d["id"],
                    "label": d.get("part_number") or d["filename"],
                    "meta": d["filename"],
                    "state": d.get("state") or "in_work",
                    "href": f"#/doc/{d['id']}",
                })

        s_delivs = [dv for dv in deliverables if (dv.get("subsystem_name") or "").lower() == sname.lower() or (fid and dv.get("subsystem_folder_id") == fid)]
        d_done = sum(1 for dv in s_delivs if dv["status"] == "done")
        d_overdue = sum(1 for dv in s_delivs if dv["status"] != "done" and dv.get("due_date") and dv["due_date"] < today_iso)
        for dv in s_delivs[:4]:
            top_items.append({
                "kind": "deliverable",
                "id": dv["id"],
                "label": dv["title"],
                "meta": dv.get("due_date") or dv["status"],
                "state": "released" if dv["status"] == "done" else ("failed" if dv.get("due_date") and dv["due_date"] < today_iso else "in_work"),
                "href": f"#/project/{pid}",
            })

        health = "ok"
        if blocker_pins > 0 or d_overdue > 0:
            health = "blocked"
        elif active_devs > 0 or (len(s_delivs) > 0 and d_done < len(s_delivs)):
            health = "warn"
        elif cad["total"] == 0 and len(s_delivs) == 0:
            health = "idle"

        for st in stages:
            st_delivs = [dv for dv in s_delivs if dv.get("stage_id") == st["id"]]
            cell_done = sum(1 for dv in st_delivs if dv["status"] == "done")
            cell_over = sum(1 for dv in st_delivs if dv["status"] != "done" and dv.get("due_date") and dv["due_date"] < today_iso)
            matrix_cells[f"{sname}::{st['id']}"] = {
                "deliverables_total": len(st_delivs),
                "deliverables_done": cell_done,
                "overdue_count": cell_over,
                "released_count": cad["released"] if st["status"] == "completed" else 0,
            }

        lead_id = sub.get("lead_user_id")
        enriched_subs.append({
            "name": sname,
            "folder_id": fid,
            "folder_path": _folder_rel_path(fid),
            "lead_user_id": lead_id,
            "lead_name": user_map.get(lead_id, "") if lead_id else "",
            "member_ids": sorted(member_ids),
            "member_count": len(member_ids),
            "deliverables_total": len(s_delivs),
            "deliverables_done": d_done,
            "overdue_count": d_overdue,
            "cad_states": cad,
            "blocker_pins": blocker_pins,
            "active_deviations": active_devs,
            "health": health,
            "top_items": top_items,
            "files": files_brief,
        })

    # Overall completion % across deliverables + stage checklist items
    total_units = len(deliverables) + sum(s["checks_total"] for s in stages)
    done_units = sum(1 for d in deliverables if d["status"] == "done") + sum(s["checks_done"] for s in stages)
    completion_pct = round(100 * done_units / total_units) if total_units > 0 else 0

    proj_out = summary(p)
    proj_out["lead_name"] = user_map.get(p.get("lead_user_id"), "") if p.get("lead_user_id") else ""
    proj_out["input_count"] = db.scalar(
        "SELECT COUNT(*) FROM input_projects ip JOIN inputs i ON i.id = ip.input_id WHERE ip.project_id = ? AND i.deleted = 0",
        (pid,),
    ) or 0

    return {
        "project": proj_out,
        "completion_pct": completion_pct,
        "master_bom_id": master_bom["id"] if master_bom else None,
        "stages": stages,
        "subsystems": enriched_subs,
        "deliverables": deliverables,
        "test_campaigns": tests,
        "items": items,
        "boms": boms,
        "closeout": closeout,
        "bottlenecks": bottlenecks,
        "audit_receipt": db.latest_audit("project", pid),
        "matrix": {
            "rows": [s["name"] for s in enriched_subs],
            "columns": [{"id": s["id"], "name": s["name"], "status": s["status"]} for s in stages],
            "cells": matrix_cells,
        },
        "presets": STARTER_PRESETS,
    }


def active_projects_summary(limit: int = 8) -> list[dict]:
    rows = db.rows(
        "SELECT * FROM projects WHERE status = 'open' AND COALESCE(deleted, 0) = 0" + access.scope().projects() +
        " ORDER BY COALESCE(next_gate_date, due_date, '9999-12-31'), code_key LIMIT ?",
        (limit,),
    )
    out: list[dict] = []
    today_iso = date.today().isoformat()
    for p in rows:
        pid = p["id"]
        delivs = db.rows("SELECT status, subsystem_name, subsystem_folder_id, due_date FROM project_deliverables WHERE project_id = ?", (pid,))
        stages = list_stages(pid)
        cur_stage = p.get("stage_gate") or ""
        cur_gate_date = p.get("next_gate_date") or p.get("due_date") or ""
        if stages:
            act = next((s for s in stages if s["status"] == "active"), None) or next((s for s in stages if s["status"] in ("blocked", "upcoming")), stages[-1])
            cur_stage = act["name"]
            if act.get("target_date"):
                cur_gate_date = act["target_date"]
        total_u = len(delivs) + sum(s["checks_total"] for s in stages)
        done_u = sum(1 for d in delivs if d["status"] == "done") + sum(s["checks_done"] for s in stages)
        pct = round(100 * done_u / total_u) if total_u > 0 else 0

        raw_subs = _resolve_subsystems_for_project(p, delivs)
        sub_dots = []
        for s in raw_subs[:8]:
            sname = s["name"]
            s_d = [d for d in delivs if (d.get("subsystem_name") or "").lower() == sname.lower() or (s.get("folder_id") and d.get("subsystem_folder_id") == s["folder_id"])]
            s_done = sum(1 for d in s_d if d["status"] == "done")
            s_over = sum(1 for d in s_d if d["status"] != "done" and d.get("due_date") and d["due_date"] < today_iso)
            st = "blocked" if s_over > 0 else ("ok" if s_d and s_done == len(s_d) else ("warn" if s_d else "idle"))
            sub_dots.append({"name": sname, "status": st, "done": s_done, "total": len(s_d), "folder_id": s.get("folder_id")})

        out.append({
            "id": pid,
            "code": p["code"],
            "name": p.get("name") or "",
            "category": p.get("category") or "Internal R&D",
            "team_name": p.get("team_name") or "",
            "folder_id": p.get("folder_id"),
            "current_stage": cur_stage,
            "next_gate_date": cur_gate_date,
            "deliverables_done": sum(1 for d in delivs if d["status"] == "done"),
            "deliverables_total": len(delivs),
            "completion_pct": pct,
            "subsystems": sub_dots,
        })
    return out


# ---------------------------------------------- review pack export (ZIP) --

def build_review_pack(user: dict, pid: int, allow_open: bool = False) -> tuple[bytes, str]:
    """Build a sanitized Applicant / Showcase Pack ZIP containing Released PDFs/STEPs, Master BOM CSV,
    and non-Restricted Inputs ONLY. Strictly excludes Restricted inputs and internal audit logs.
    """
    p = project_or_404(pid)
    if p["status"] not in CLOSED_STATUSES and not (allow_open and user.get("role") == "admin"):
        raise bad("Close/complete the project (complete its close-out checklist) before exporting the Showcase Pack.",
                  "project_not_closed")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        tests = list_test_campaigns(pid)
        props = _parse_json(p.get("properties_json"), {})
        readme = [
            f"Project: {p['code']} — {p.get('name') or ''}",
            f"Category: {p.get('category') or ''}",
            f"Stage Gate: {p.get('stage_gate') or ''}",
            f"Status: {p['status']}",
            f"Team: {p.get('team_name') or ''}",
        ]
        if props:
            readme.append("")
            readme.append("Properties:")
            for k, v in props.items():
                readme.append(f"- {k}: {v}")
        readme += ["", "Description:", p.get("description") or "(none)", "", "Test Campaigns:"]
        for t in tests:
            readme.append(f"- [{t['outcome']}] {t['title']} ({t.get('conducted_at') or 'undated'}): {t.get('summary') or ''}")
        if not tests:
            readme.append("- None recorded")
        readme += ["", "Note: Restricted inputs and internal audit logs are strictly excluded from this pack."]
        zf.writestr("README.txt", "\n".join(readme))

        boms = _project_bom_rows(pid)
        cbuf = io.StringIO()
        w = csv.writer(cbuf)
        w.writerow(["Assembly PN", "BOM Rev", "Child PN", "Description", "Qty", "Rev", "State", "Material"])
        for b in boms:
            lines = db.rows(
                "SELECT bl.qty, i.part_number, i.description, i.revision, i.state, i.material "
                "FROM bom_lines bl JOIN items i ON i.id = bl.child_item_id "
                "WHERE bl.bom_id = ? ORDER BY i.part_number",
                (b["id"],),
            )
            for ln in lines:
                w.writerow([b["part_number"], b["revision"], ln["part_number"], ln["description"] or "",
                            ln["qty"], ln["revision"] or "", ln["state"] or "", ln["material"] or ""])
        zf.writestr("Master_BOM.csv", cbuf.getvalue())

        doc_ids = _project_doc_ids(pid)
        for did in doc_ids:
            d = db.one("SELECT d.*, v.blob_sha FROM documents d JOIN versions v ON v.document_id = d.id "
                       "AND v.version = d.latest_version WHERE d.id = ? AND d.deleted = 0", (did,))
            if not d or d.get("state") != "released":
                continue
            ext = d["filename"].lower().rsplit(".", 1)[-1] if "." in d["filename"] else ""
            if ext not in ("pdf", "step", "stp"):
                continue
            sha = d.get("blob_sha")
            if sha:
                try:
                    zf.writestr(f"Released/{d['filename']}", store.read_bytes(sha))
                except Exception:
                    continue

        inputs_rows = db.rows(
            "SELECT i.* FROM inputs i JOIN input_projects ip ON ip.input_id = i.id "
            "WHERE ip.project_id = ? AND i.deleted = 0 AND COALESCE(i.confidentiality, 'normal') != 'restricted'",
            (pid,),
        )
        for inp in inputs_rows:
            title = re.sub(r'[\\/:*?"<>|]+', "_", (inp.get("title") or f"input_{inp['id']}")).strip()[:80]
            files = db.rows(
                "SELECT filename, blob_sha FROM input_files WHERE input_id = ? AND removed = 0 ORDER BY position",
                (inp["id"],),
            )
            if files:
                for f in files:
                    try:
                        zf.writestr(f"Inputs/{f['filename']}", store.read_bytes(f["blob_sha"]))
                    except Exception:
                        pass
            else:
                body = (f"Title: {inp.get('title') or ''}\nKind: {inp.get('kind') or ''}\n"
                        f"URL: {inp.get('url') or ''}\n\n{inp.get('note') or ''}\n")
                zf.writestr(f"Inputs/{title}.txt", body)

    safe_code = re.sub(r"[^A-Za-z0-9._-]+", "_", p["code"])
    return buf.getvalue(), f"{safe_code}_Showcase_Pack.zip"


def from_sales_order(user_id: int | None, number: str, customer: str = "", due_date: str | None = None,
                     name: str = "") -> tuple[dict, bool]:
    from .numbering import NumberingService
    number = " ".join(str(number or "").split())[:60]
    if not number:
        raise bad("Give the sales order number.")
    with db.tx():
        existing = db.one("SELECT * FROM projects WHERE sales_order = ? COLLATE NOCASE", (number,))
        if existing:
            return existing, False
        due = clean_date(due_date, "Delivery date") if due_date else None
        customer = " ".join(str(customer or "").split())[:200]
        code = NumberingService().next_in_series(f"PRJ-{date.today():%y}-", 3, user_id)
        from .lifecycle import ensure_folder_path
        safe = re.sub(r'[\\/:*?"<>|]', " ", customer)[:60].strip()
        folder_name = f"{code} {safe}" if safe else code
        top = ensure_folder_path(f"Projects/{folder_name}", user_id)
        for sub in folder_set():
            ensure_folder_path(f"Projects/{folder_name}/{sub}", user_id)
        now = db.now()
        pid = db.insert("projects", {"code": code, "code_key": code.upper(), "name": name or f"Sales order {number}",
                                     "customer": customer, "status": "open", "start_date": date.today().isoformat(),
                                     "due_date": due, "sales_order": number, "folder_id": top,
                                     "stage_gate": stage_gates()[0], "created_by": user_id,
                                     "created_at": now, "updated_at": now})
        db.audit(user_id, "project_from_sales_order", "project", pid, f"{code} for sales order {number}")
    return db.one("SELECT * FROM projects WHERE id = ?", (pid,)), True


def summary(p: dict) -> dict:
    out = {k: p[k] for k in ("id", "code", "name", "customer", "status", "start_date", "due_date", "closed_at",
                             "description", "created_by", "created_at", "updated_at")}
    out["sales_order"] = p.get("sales_order") or ""
    out["folder_id"] = p.get("folder_id")
    out["category"] = p.get("category") or "Internal R&D"
    out["lead_user_id"] = p.get("lead_user_id")
    out["stage_gate"] = p.get("stage_gate") or ""
    out["team_name"] = p.get("team_name") or ""
    out["next_gate_date"] = p.get("next_gate_date")
    out["closeout_archive_exported_at"] = p.get("closeout_archive_exported_at")
    out["properties"] = _parse_json(p.get("properties_json"), {})
    out["subsystems"] = _parse_json(p.get("subsystems_json"), [])
    out["status_label"] = STATUS_LABEL.get(p["status"], p["status"])
    if "item_count" in p:
        out["item_count"] = p["item_count"]
    return out


# --------------------------------- 3-tier safe project deletion & restore --

def _project_all_docs(p: dict) -> tuple[list[dict], list[int]]:
    """Collect active documents inside the project's folder subtree plus linked project_items docs."""
    folder_ids = _subtree_folder_ids(p.get("folder_id"))
    doc_map: dict[int, dict] = {}
    if folder_ids:
        ph = ",".join("?" * len(folder_ids))
        for d in db.rows(f"SELECT * FROM documents WHERE folder_id IN ({ph}) AND deleted = 0", tuple(folder_ids)):
            doc_map[d["id"]] = d
    for d in db.rows(
        "SELECT d.* FROM documents d JOIN project_items pi ON pi.item_id = d.item_id "
        "WHERE pi.project_id = ? AND d.deleted = 0",
        (p["id"],),
    ):
        doc_map[d["id"]] = d
    return list(doc_map.values()), folder_ids


def delete_check(user: dict, pid: int) -> dict:
    """Classify a project into Tier 1 ('empty'), Tier 2 ('scrap'), or Tier 3 ('blocked').
    Enforces strict safety: ANY released file, released BOM, or another user's checkout hard-blocks deletion.
    """
    from .access import has_role

    p = project_or_404(pid)
    docs, _folder_ids = _project_all_docs(p)
    boms = _project_bom_rows(pid)
    items_cnt = db.scalar("SELECT COUNT(*) FROM project_items WHERE project_id = ?", (pid,)) or 0
    deliv_rows = db.rows("SELECT id, created_by, assignee_id FROM project_deliverables WHERE project_id = ?", (pid,))
    test_cnt = db.scalar("SELECT COUNT(*) FROM test_campaigns WHERE project_id = ?", (pid,)) or 0
    input_cnt = db.scalar(
        "SELECT COUNT(*) FROM input_projects ip JOIN inputs i ON i.id = ip.input_id "
        "WHERE ip.project_id = ? AND i.deleted = 0",
        (pid,),
    ) or 0

    blockers: list[str] = []
    contributors: set[int] = set()

    for d in docs:
        if d.get("created_by"):
            contributors.add(int(d["created_by"]))
        released_ever = (d.get("state") == "released") or bool(db.scalar(
            "SELECT 1 FROM lifecycle_events WHERE document_id = ? AND to_state = 'released' LIMIT 1",
            (d["id"],),
        ))
        if released_ever:
            blockers.append(f"Released file: {d['filename']} (cannot be deleted — obsolete it instead)")
        elif d.get("checked_out_by") and d["checked_out_by"] != user["id"]:
            who = db.scalar("SELECT full_name FROM users WHERE id = ?", (d["checked_out_by"],)) or "another user"
            blockers.append(f"Checked out by {who}: {d['filename']}")

    for b in boms:
        if b.get("state") == "released":
            blockers.append(f"Released BOM: {b['part_number']} Rev {b['revision']}")

    for dv in deliv_rows:
        if dv.get("created_by"):
            contributors.add(int(dv["created_by"]))

    is_privileged = has_role(user, "admin") or has_role(user, "approver") or (p.get("lead_user_id") == user["id"])
    is_creator = p.get("created_by") == user["id"]
    other_contributors = {uid for uid in contributors if uid != user["id"]}

    if not is_privileged and not is_creator:
        blockers.append("Only the project creator, Project Lead, Approver, or Admin can delete or scrap this project.")
    elif not is_privileged and is_creator and other_contributors:
        blockers.append("Contains work added by other team members; a Project Lead, Approver, or Admin must scrap it.")

    counts = {
        "files": len(docs),
        "boms": len(boms),
        "items": items_cnt,
        "deliverables": len(deliv_rows),
        "test_campaigns": test_cnt,
        "inputs": input_cnt,
    }
    is_empty = all(v == 0 for v in counts.values())

    if blockers:
        tier = "blocked"
        allowed = False
        req_confirm = False
    elif is_empty:
        tier = "empty"
        allowed = True
        req_confirm = False
    else:
        tier = "scrap"
        allowed = True
        req_confirm = True

    return {
        "project_id": pid,
        "project_code": p["code"],
        "project_name": p.get("name") or "",
        "tier": tier,
        "allowed": allowed,
        "requires_confirmation": req_confirm,
        "blockers": blockers,
        "counts": counts,
    }


def delete_project(user: dict, pid: int, reason: str = "", confirm_code: str = "") -> dict:
    """Safely delete an empty project (Tier 1) or scrap an unreleased project into the Recycle Bin (Tier 2).
    Never deletes released files/BOMs or another user's active checkouts (Tier 3 blocked with 409).
    """
    from . import filesafety, notify_outbox

    p = project_or_404(pid)
    check = delete_check(user, pid)
    if not check["allowed"]:
        raise conflict("Cannot delete project: " + "; ".join(check["blockers"][:5]), "project_delete_blocked",
                       blockers=check["blockers"])

    clean_reason = " ".join(str(reason or "").split())[:500]
    if check["requires_confirmation"]:
        if str(confirm_code or "").strip().upper() != p["code"].upper():
            raise bad(f"Type the exact project code '{p['code']}' to confirm scrapping this project.")
        if len(clean_reason) < 5:
            raise bad("Give a short reason (at least 5 characters) explaining why this project is being scrapped.")
    elif not clean_reason:
        clean_reason = "Deleted empty project"

    docs, folder_ids = _project_all_docs(p)
    binned_ids: list[int] = []
    contributors: set[int] = set()
    now = db.now()

    with db.tx():
        for d in docs:
            if d.get("created_by") and d["created_by"] != user["id"]:
                contributors.add(int(d["created_by"]))
            filesafety.to_bin(user["id"], d)
            db.audit(user["id"], "delete", "document", d["id"], f"{d['filename']} (project scrap: {p['code']})")
            binned_ids.append(int(d["id"]))

        if folder_ids:
            root = db.scalar("SELECT id FROM folders WHERE parent_id IS NULL ORDER BY id LIMIT 1")
            ph = ",".join("?" * len(folder_ids))
            for d in db.rows(f"SELECT id, folder_id, deleted_path FROM documents WHERE folder_id IN ({ph})", tuple(folder_ids)):
                db.update("documents", d["id"], {
                    "folder_id": root,
                    "deleted_path": d["deleted_path"] or filesafety.folder_text(d["folder_id"]),
                })
            for fid in reversed(folder_ids):
                # Only remove folder if no remaining documents reference it
                still = db.scalar("SELECT 1 FROM documents WHERE folder_id = ? LIMIT 1", (fid,))
                if not still:
                    db.execute("DELETE FROM folders WHERE id = ?", (fid,))

        freed_key = f"{p['code_key']}__DEL_{pid}"
        db.update("projects", pid, {
            "deleted": 1,
            "deleted_at": now,
            "deleted_by": user["id"],
            "delete_reason": clean_reason,
            "deleted_doc_ids_json": json.dumps(binned_ids),
            "code_key": freed_key,
            "folder_id": None,
            "updated_at": now,
        })
        action = "project_scrap" if check["tier"] == "scrap" else "project_delete"
        db.audit(user["id"], action, "project", pid, f"{p['code']}: {len(binned_ids)} file(s) binned — {clean_reason}")

    if check["tier"] == "scrap" and contributors:
        who = user.get("full_name") or user.get("username") or "A lead"
        notify_outbox.enqueue(
            sorted(contributors),
            f"Project {p['code']} was scrapped",
            f"{who} moved project {p['code']} and {len(binned_ids)} unreleased file(s) to the Recycle Bin. Reason: {clean_reason}",
            "#/bin",
            severity="warning",
            key=f"project_scrap:{pid}:{now}",
            source=f"project_scrap:{pid}",
        )

    return {
        "ok": True,
        "tier": check["tier"],
        "project_id": pid,
        "project_code": p["code"],
        "files_to_bin": len(binned_ids),
    }


def deleted_projects(user: dict) -> list[dict]:
    from .access import has_role

    names = {r["id"]: r["full_name"] for r in db.rows("SELECT id, full_name FROM users")}
    mine = "" if has_role(user, "approver") else " AND (deleted_by = ? OR created_by = ?)"
    rows = db.rows(
        "SELECT * FROM projects WHERE COALESCE(deleted, 0) = 1" + mine + " ORDER BY deleted_at DESC, id DESC",
        () if not mine else (user["id"], user["id"]),
    )
    out = []
    for r in rows:
        doc_ids = _parse_json(r.get("deleted_doc_ids_json"), [])
        out.append({
            "id": r["id"],
            "code": r["code"],
            "name": r.get("name") or "",
            "reason": r.get("delete_reason") or "",
            "deleted_at": r.get("deleted_at"),
            "deleted_by": r.get("deleted_by"),
            "deleted_by_name": names.get(r.get("deleted_by"), ""),
            "file_count": len(doc_ids),
        })
    return out


def restore_project(user: dict, pid: int) -> dict:
    from . import filesafety
    from .access import has_role

    p = db.one("SELECT * FROM projects WHERE id = ? AND COALESCE(deleted, 0) = 1", (pid,))
    if not p:
        raise not_found("This project is not in the recycle bin.")
    if not (has_role(user, "admin") or has_role(user, "approver") or user["id"] in (p.get("deleted_by"), p.get("created_by"))):
        raise bad("Only the person who deleted it, its creator, an approver, or an admin can restore this project.")

    want_key = p["code"].upper()
    if db.scalar("SELECT id FROM projects WHERE code_key = ? AND id != ? AND COALESCE(deleted, 0) = 0", (want_key, pid)):
        raise conflict(f"Another active project already uses code '{p['code']}'. Rename or delete it before restoring.",
                       "duplicate_code")

    doc_ids = _parse_json(p.get("deleted_doc_ids_json"), [])
    now = db.now()
    with db.tx():
        db.update("projects", pid, {
            "deleted": 0,
            "deleted_at": None,
            "deleted_by": None,
            "delete_reason": "",
            "deleted_doc_ids_json": "[]",
            "code_key": want_key,
            "updated_at": now,
        })
        db.audit(user["id"], "project_restore", "project", pid, f"{p['code']} restored ({len(doc_ids)} file(s))")

    restored_files = 0
    for did in doc_ids:
        try:
            filesafety.restore(user, int(did))
            restored_files += 1
        except Exception:
            pass

    return {**project_or_404(pid), "restored_files": restored_files}
