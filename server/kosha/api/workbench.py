# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each person's workbench: favourites, saved views and screen preferences (specification 9.1)."""
from __future__ import annotations

from datetime import datetime, timezone

from .. import access, approval, db, lifecycle, pins, projects, workbench
from ..web import ROLE_LEVEL, Req, api
from .core import DOC_SELECT, _with_preview


@api("GET", "/api/me/workbench")
def my_workbench(req: Req):
    return workbench.everything(req.uid)


@api("POST", "/api/me/favourites")
def add_favourite(req: Req):
    return {"favourite": workbench.add_favourite(req.uid, req.b("kind"), req.b("ref_id"))}


@api("DELETE", "/api/me/favourites/{kind}/{ref_id:int}")
def remove_favourite(req: Req):
    workbench.remove_favourite(req.uid, req.request.path_params["kind"], req.int_param("ref_id"))
    return {"ok": True}


@api("POST", "/api/me/views")
def save_view(req: Req):
    return {"view": workbench.save_view(req.uid, req.b("name"), req.b("hash"))}


@api("DELETE", "/api/me/views/{id:int}")
def delete_view(req: Req):
    workbench.delete_view(req.uid, req.int_param("id"))
    return {"ok": True}


@api("PUT", "/api/me/prefs")
def save_prefs(req: Req):
    return {"prefs": workbench.save_prefs(req.uid, req.body if isinstance(req.body, dict) else {})}


def _lock_duration(checked_out_at: str | None) -> tuple[float, str]:
    if not checked_out_at:
        return 0.0, ""
    try:
        dt = datetime.fromisoformat(checked_out_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        secs = max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
    except ValueError:
        return 0.0, ""
    hours = round(secs / 3600.0, 2)
    days, rem_h = divmod(secs // 3600, 24)
    mins = (secs % 3600) // 60
    if days > 0:
        label = f"{days}d {rem_h}h"
    elif rem_h > 0:
        label = f"{rem_h}h {mins}m"
    else:
        label = f"{mins}m"
    return hours, label


@api("GET", "/api/dashboard/student")
def student_dashboard(req: Req):
    """Student Workbench Dashboard: My Checked-Out Files, Pending My Review, My Assigned Pins, Recent Releases."""
    names = lifecycle.user_names()
    uid = req.uid
    sc = access.scope()

    mine_rows = db.rows(
        DOC_SELECT + "WHERE d.deleted = 0" + sc.documents() +
        " AND d.checked_out_by = ? ORDER BY d.checked_out_at DESC",
        (uid,),
    )
    checked_out = _with_preview(mine_rows, names)
    for row, src in zip(checked_out, mine_rows):
        hrs, lbl = _lock_duration(src.get("checked_out_at"))
        row["lock_duration_hours"] = hrs
        row["lock_duration_label"] = lbl

    # Pending reviews: explicit CO approvals + in_review files in subsystems I lead (or all if approver/admin)
    who = [uid, *approval.standing_in_for(uid)]
    approvals = db.rows(
        "SELECT DISTINCT c.id, c.number, c.title, c.priority, c.submitted_at, c.requested_by "
        "FROM change_orders c JOIN co_approvers a ON a.co_id = c.id WHERE a.user_id IN (" + ",".join("?" * len(who)) +
        ") AND a.decision = 'pending' AND c.state = 'submitted' ORDER BY c.submitted_at",
        who,
    )
    for a in approvals:
        a["requested_by_name"] = names.get(a["requested_by"], "?")

    in_rev_raw = db.rows(
        DOC_SELECT + "WHERE d.deleted = 0" + sc.documents() + " AND d.state = 'in_review' ORDER BY d.updated_at DESC LIMIT 40",
    )
    is_global_approver = ROLE_LEVEL[req.user["role"]] >= ROLE_LEVEL["approver"]
    pending_docs = _with_preview(
        [d for d in in_rev_raw if is_global_approver or lifecycle.is_subsystem_lead(req.user, d["folder_id"])],
        names,
    )[:20]

    assigned_pins = pins.list_pins(assignee_id=uid, status="open")

    recent_releases = db.rows(
        "SELECT e.at, e.revision, e.user_id, d.id, d.filename, d.part_number, d.description, f.name AS folder_name "
        "FROM lifecycle_events e JOIN documents d ON d.id = e.document_id "
        "LEFT JOIN folders f ON f.id = d.folder_id "
        "WHERE e.to_state = 'released' AND d.deleted = 0" + sc.documents() + " ORDER BY e.id DESC LIMIT 12"
    )
    for r in recent_releases:
        r["by"] = names.get(r["user_id"], "?")

    my_subsystems = db.rows(
        "SELECT DISTINCT f.id, f.name, f.workflow_mode, f.lead_user_id, "
        "(SELECT COUNT(*) FROM documents d WHERE d.folder_id = f.id AND d.deleted = 0" + sc.documents() + ") AS files "
        "FROM folders f LEFT JOIN subsystem_members sm ON sm.folder_id = f.id AND sm.user_id = ? "
        "WHERE (sm.user_id IS NOT NULL OR f.lead_user_id = ?)" + sc.folders() +
        " ORDER BY f.name COLLATE NOCASE",
        (uid, uid),
    )

    recent_raw = db.rows(
        DOC_SELECT + "WHERE d.deleted = 0" + sc.documents() + " ORDER BY d.updated_at DESC LIMIT 6"
    )
    recent_docs = _with_preview(recent_raw, names)[:4]

    my_deliverables = db.rows(
        "SELECT d.id, d.project_id, d.title, d.subsystem_name, d.due_date, d.status, p.code AS project_code "
        "FROM project_deliverables d JOIN projects p ON p.id = d.project_id "
        "WHERE d.assignee_id = ? AND d.status != 'done' AND COALESCE(p.deleted, 0) = 0 "
        "ORDER BY COALESCE(d.due_date, '9999-12-31'), d.id LIMIT 15",
        (uid,),
    )

    from .. import practice
    checked_out_any = bool(mine_rows) or bool(db.scalar("SELECT 1 FROM audit WHERE user_id = ? AND action = 'checkout' LIMIT 1", (uid,)))
    checked_in_any = bool(db.scalar("SELECT 1 FROM audit WHERE user_id = ? AND action = 'checkin' LIMIT 1", (uid,)))
    pinned_any = bool(db.scalar("SELECT 1 FROM review_pins WHERE author_id = ? LIMIT 1", (uid,)))
    return {
        "checked_out_by_me": checked_out,
        "pending_my_review": {"changes": approvals, "documents": pending_docs},
        "assigned_pins": assigned_pins,
        "my_deliverables": my_deliverables,
        "recent_docs": recent_docs,
        "recent_releases": recent_releases,
        "my_subsystems": my_subsystems,
        "active_projects": projects.active_projects_summary(),
        "mission": {
            "checked_out_any": checked_out_any,
            "checked_in_any": checked_in_any,
            "pinned_any": pinned_any,
            "training_folder_id": practice.folder_id(),
        },
        "counts": {
            "documents": db.scalar("SELECT COUNT(*) FROM documents WHERE deleted = 0"),
            "released": db.scalar("SELECT COUNT(*) FROM documents WHERE deleted = 0 AND state = 'released'"),
            "items": db.scalar("SELECT COUNT(*) FROM items"),
            "boms": db.scalar("SELECT COUNT(*) FROM boms"),
            "open_pins": len(assigned_pins),
        },
    }
