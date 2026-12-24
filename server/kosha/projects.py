# SPDX-License-Identifier: AGPL-3.0-or-later
"""Projects: general-purpose project grouping with customizable stage gates, close-out checklist,
test campaigns, deliverables, team-health bottlenecks, and Applicant/External Review Pack exports.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta, timezone

from . import access, db, store
from .web import bad, conflict, not_found

STATUSES = ("open", "closed")
STATUS_LABEL = {"open": "Open", "closed": "Closed"}
DEFAULT_STAGE_GATES = ["Concept", "SRR", "PDR", "CDR", "FRR", "Test / Validation", "Closed / Handed Over"]
TEST_OUTCOMES = ("Pass", "Anomaly", "Failure")
DELIVERABLE_STATUSES = ("todo", "in_progress", "review", "done")
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._/\-]{0,39}$")
FIELDS = ("code", "name", "customer", "status", "start_date", "due_date", "description",
          "stage_gate", "team_name", "next_gate_date")
FOLDER_SET = ["GA and layout", "Design", "Customer documents", "Purchase", "Manuals"]


def stage_gates() -> list[str]:
    gates = db.get_setting("project_stage_gates")
    if isinstance(gates, list) and gates:
        return [str(g).strip() for g in gates if str(g).strip()]
    return list(DEFAULT_STAGE_GATES)


def clean_date(value, label: str) -> str | None:
    """Accept YYYY-MM-DD (or empty). Returns the ISO date or None."""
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
                  "inside it (e.g. PRJ-2026-014).")
    return c


def project_or_404(pid: int) -> dict:
    p = db.one("SELECT * FROM projects WHERE id = ?", (pid,))
    if not p or not access.scope().can_see_project(pid):
        raise not_found("Project not found")
    return p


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
        "SELECT DISTINCT b.id, b.state, b.revision, b.item_id, i.part_number "
        "FROM boms b JOIN project_items pi ON pi.item_id = b.item_id "
        "JOIN items i ON i.id = b.item_id "
        "WHERE pi.project_id = ? ORDER BY i.part_number, b.id",
        (pid,),
    )


def closeout_checklist(pid: int) -> dict:
    p = project_or_404(pid)
    boms = _project_bom_rows(pid)
    unreleased_boms = [f"{b['part_number']} ({b['state']})" for b in boms if b["state"] != "released"]
    boms_ok = len(unreleased_boms) == 0

    doc_ids = _project_doc_ids(pid)
    open_blockers = 0
    if doc_ids:
        ph = ",".join("?" * len(doc_ids))
        # Check open blocker pins if table exists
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
    for k in ("name", "customer", "description", "team_name"):
        if k in data:
            out[k] = str(data.get(k) or "").strip()[:2000 if k == "description" else 200]
    if "stage_gate" in data:
        g = str(data.get("stage_gate") or "").strip()[:80]
        if g:
            out["stage_gate"] = g
    if "status" in data:
        s = str(data.get("status") or "").strip().lower()
        if s not in STATUSES:
            raise bad("Status must be open or closed.")
        out["status"] = s
        if current is None or current["status"] != s:
            out["closed_at"] = db.now() if s == "closed" else None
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
    if "stage_gate" not in vals:
        vals["stage_gate"] = stage_gates()[0]
    now = db.now()
    with db.tx():
        if db.scalar("SELECT id FROM projects WHERE code_key = ?", (vals["code_key"],)):
            raise conflict(f"There is already a project {vals['code']}.", "duplicate_code")
        pid = db.insert("projects", {**vals, "status": vals.get("status", "open"), "created_by": user["id"],
                                     "created_at": now, "updated_at": now})
        db.audit(user["id"], "project_create", "project", pid, vals["code"])
    return project_or_404(pid)


def update(user: dict, pid: int, data: dict) -> dict:
    force = bool(data.get("force")) and user.get("role") == "admin"
    with db.tx():
        p = project_or_404(pid)
        vals = _values({k: v for k, v in data.items() if k in FIELDS}, p)
        if "code_key" in vals and vals["code_key"] != p["code_key"] and \
                db.scalar("SELECT id FROM projects WHERE code_key = ? AND id != ?", (vals["code_key"], pid)):
            raise conflict(f"There is already a project {vals['code']}.", "duplicate_code")

        closing = (vals.get("status") == "closed" and p["status"] != "closed") or (
            vals.get("stage_gate", "").lower().startswith("closed") and not (p.get("stage_gate") or "").lower().startswith("closed")
        )
        if closing and not force:
            cl = closeout_checklist(pid)
            if not cl["all_ok"]:
                missing = [f"{c['label']} ({c['detail']})" for c in cl["checks"] if not c["ok"]]
                raise bad("Cannot close project until close-out checklist is complete: " + "; ".join(missing),
                          "closeout_incomplete")
        if closing and "status" not in vals:
            vals["status"] = "closed"
            vals["closed_at"] = db.now()

        if not vals:
            return p
        vals["updated_at"] = db.now()
        db.update("projects", pid, vals)
        db.audit(user["id"], "project_update", "project", pid, ",".join(k for k in vals if k != "updated_at"))
    if "code" in vals or "name" in vals or "customer" in vals:
        from . import inputs
        inputs.library.reindex_where("SELECT input_id FROM input_projects WHERE project_id = ?", (pid,))
    return project_or_404(pid)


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
                   "WHERE pi.item_id = ?" + access.scope().projects() + " ORDER BY p.code", (item_id,))


def search(q: str = "", status: str = "", limit: int = 200) -> list[dict]:
    where, params = [], []
    if status in STATUSES:
        where.append("p.status = ?")
        params.append(status)
    for t in (q or "").split():
        where.append("(p.code LIKE ? OR p.name LIKE ? OR p.customer LIKE ? OR p.team_name LIKE ?)")
        params += [f"%{t}%"] * 4
    sql = ("SELECT p.*, (SELECT COUNT(*) FROM project_items pi WHERE pi.project_id = p.id) AS item_count "
           "FROM projects p WHERE 1 = 1" + "".join(" AND " + w for w in where) + access.scope().projects() +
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
        "SELECT tc.*, u.full_name AS created_by_name FROM test_campaigns tc "
        "LEFT JOIN users u ON u.id = tc.created_by "
        "WHERE tc.project_id = ? ORDER BY COALESCE(tc.conducted_at, tc.created_at) DESC, tc.id DESC",
        (pid,),
    )
    out = []
    for r in rows:
        item = dict(r)
        item["as_built_snapshot"] = json.loads(item.pop("as_built_snapshot_json") or "{}")
        item["deviation_ids"] = json.loads(item.pop("deviation_ids_json") or "[]")
        item["input_ids"] = json.loads(item.pop("input_ids_json") or "[]")
        out.append(item)
    return out


def create_test_campaign(user: dict, pid: int, data: dict) -> dict:
    project_or_404(pid)
    title = str(data.get("title") or "").strip()[:200]
    if not title:
        raise bad("Give the test campaign a title.")
    outcome = str(data.get("outcome") or "Pass").strip()
    if outcome not in TEST_OUTCOMES:
        raise bad("Outcome must be Pass, Anomaly, or Failure.")
    bom_id = int(data["bom_id"]) if data.get("bom_id") else None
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
        o = str(data["outcome"] or "").strip()
        if o not in TEST_OUTCOMES:
            raise bad("Outcome must be Pass, Anomaly, or Failure.")
        vals["outcome"] = o
    if "summary" in data:
        vals["summary"] = str(data["summary"] or "").strip()[:2000]
    if "conducted_at" in data:
        vals["conducted_at"] = clean_date(data["conducted_at"], "Test date")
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
        "SELECT d.*, u.full_name AS assignee_name, i.part_number AS item_pn "
        "FROM project_deliverables d "
        "LEFT JOIN users u ON u.id = d.assignee_id "
        "LEFT JOIN items i ON i.id = d.linked_item_id "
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
    now = db.now()
    with db.tx():
        did = db.insert("project_deliverables", {
            "project_id": pid,
            "subsystem_folder_id": sub_fid,
            "subsystem_name": sub_name,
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
    if "assignee_id" in data:
        vals["assignee_id"] = int(data["assignee_id"]) if data.get("assignee_id") else None
    if "due_date" in data:
        vals["due_date"] = clean_date(data["due_date"], "Due date")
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

def team_health() -> dict:
    today_iso = date.today().isoformat()
    overdue = db.rows(
        "SELECT d.id, d.project_id, p.code AS project_code, d.subsystem_name, d.title, d.due_date, d.status, "
        "u.full_name AS assignee_name "
        "FROM project_deliverables d "
        "JOIN projects p ON p.id = d.project_id "
        "LEFT JOIN users u ON u.id = d.assignee_id "
        "WHERE p.status = 'open' AND d.status != 'done' AND d.due_date IS NOT NULL AND d.due_date < ? "
        "ORDER BY d.due_date",
        (today_iso,),
    )

    cutoff = (datetime.now(timezone.utc) - timedelta(hours=72)).isoformat(timespec="seconds")
    stale = db.rows(
        "SELECT d.id, d.filename, d.part_number, d.checked_out_at, u.full_name AS locked_by_name "
        "FROM documents d LEFT JOIN users u ON u.id = d.checked_out_by "
        "WHERE d.deleted = 0 AND d.checked_out_by IS NOT NULL AND d.checked_out_at IS NOT NULL "
        "AND d.checked_out_at < ? ORDER BY d.checked_out_at",
        (cutoff,),
    )

    long_lead: list[dict] = []
    open_projects = db.rows("SELECT id, code, name, next_gate_date, due_date, stage_gate FROM projects WHERE status = 'open'")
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


# ---------------------------------------------- review pack export (ZIP) --

def build_review_pack(user: dict, pid: int, allow_open: bool = False) -> tuple[bytes, str]:
    """Build a public/applicant-safe ZIP containing Released PDFs/STEPs, Master BOM CSV,
    and non-Restricted Inputs ONLY. Strictly excludes Restricted inputs and internal audit logs.
    """
    p = project_or_404(pid)
    if p["status"] != "closed" and not (allow_open and user.get("role") == "admin"):
        raise bad("Close the project (complete its close-out checklist) before exporting the Review Pack.",
                  "project_not_closed")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # 1. README summary (no audit logs, no private emails/notes)
        tests = list_test_campaigns(pid)
        readme = [
            f"Project: {p['code']} — {p.get('name') or ''}",
            f"Stage Gate: {p.get('stage_gate') or ''}",
            f"Status: {p['status']}",
            f"Team: {p.get('team_name') or ''}",
            "",
            "Description:",
            p.get("description") or "(none)",
            "",
            "Test Campaigns:",
        ]
        for t in tests:
            readme.append(f"- [{t['outcome']}] {t['title']} ({t.get('conducted_at') or 'undated'}): {t.get('summary') or ''}")
        if not tests:
            readme.append("- None recorded")
        readme.append("")
        readme.append("Note: Restricted inputs and internal audit logs are strictly excluded from this pack.")
        zf.writestr("README.txt", "\n".join(readme))

        # 2. Master BOM CSV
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

        # 3. Released PDFs / STEPs linked to project items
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
                    data = store.read_bytes(sha)
                    zf.writestr(f"Released/{d['filename']}", data)
                except Exception:
                    continue

        # 4. Non-restricted linked Inputs ONLY (confidentiality != 'restricted')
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
    return buf.getvalue(), f"{safe_code}_Review_Pack.zip"


def from_sales_order(user_id: int | None, number: str, customer: str = "", due_date: str | None = None,
                     name: str = "") -> tuple[dict, bool]:
    """The project of an ERP sales order, made with its folders when it does not exist yet. (project, created)"""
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
    out["stage_gate"] = p.get("stage_gate") or "Concept"
    out["team_name"] = p.get("team_name") or ""
    out["next_gate_date"] = p.get("next_gate_date")
    out["closeout_archive_exported_at"] = p.get("closeout_archive_exported_at")
    out["status_label"] = STATUS_LABEL.get(p["status"], p["status"])
    if "item_count" in p:
        out["item_count"] = p["item_count"]
    return out
