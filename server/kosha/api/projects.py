# SPDX-License-Identifier: AGPL-3.0-or-later
"""Projects API: stage gates, close-out checklist, test campaigns, deliverables, team health,
scoped memberships, and Review Pack ZIP export."""
from __future__ import annotations

from starlette.responses import Response

from .. import apisafety, db, projects
from ..inputs import library
from ..web import Req, api, bad, not_found


def _body(req: Req) -> dict:
    return dict(req.body) if isinstance(req.body, dict) else {}


def _out(user: dict, p: dict, counts: dict | None = None) -> dict:
    out = projects.summary(p)
    out["input_count"] = (counts if counts is not None else library.count_by(user, "project", [p["id"]])).get(p["id"], 0)
    return out


def _folder_rel_path(folder_id: int) -> str:
    parts: list[str] = []
    cur = db.one("SELECT id, name, parent_id FROM folders WHERE id = ?", (folder_id,))
    seen: set[int] = set()
    while cur and cur.get("parent_id") is not None and cur["id"] not in seen:
        seen.add(cur["id"])
        parts.append(cur["name"])
        cur = db.one("SELECT id, name, parent_id FROM folders WHERE id = ?", (cur["parent_id"],))
    parts.reverse()
    return "/".join(parts)


@api("GET", "/api/projects")
def list_projects(req: Req):
    try:
        limit = int(req.q("limit") or 200)
    except ValueError:
        raise bad("limit must be a number.")
    rows = projects.search(req.q("q") or "", req.q("status") or "", limit)
    counts = library.count_by(req.user, "project", [r["id"] for r in rows])
    return {"projects": [_out(req.user, r, counts) for r in rows], "stage_gates": projects.stage_gates()}


@api("GET", "/api/projects/health")
def get_team_health(req: Req):
    return projects.team_health()


@api("GET", "/api/projects/presets")
def get_project_presets(req: Req):
    return {"presets": projects.STARTER_PRESETS, "categories": list(projects.CATEGORIES)}


@api("GET", "/api/projects/{id:int}/overview")
def get_project_overview(req: Req):
    return projects.project_overview(req.int_param("id"))


@api("GET", "/api/projects/{id:int}/stages")
def list_project_stages(req: Req):
    return {"stages": projects.list_stages(req.int_param("id"))}


@api("PUT", "/api/projects/{id:int}/stages", role="engineer")
def replace_project_stages(req: Req):
    data = _body(req)
    return {"stages": projects.replace_stages(req.user, req.int_param("id"), data.get("stages") or [])}


@api("PATCH", "/api/projects/{id:int}/stages/{sid:int}", role="engineer")
def patch_project_stage(req: Req):
    return {"stage": projects.update_stage(req.user, req.int_param("id"), req.int_param("sid"), _body(req))}


@api("POST", "/api/projects/{id:int}/stages/{sid:int}/checklist/{cid}/toggle", role="approver")
def toggle_checklist_item(req: Req):
    cid = req.request.path_params["cid"]
    return {"stage": projects.toggle_stage_check(req.user, req.int_param("id"), req.int_param("sid"), cid)}


@api("POST", "/api/projects/{id:int}/stages/{sid:int}/advance", role="approver")
def advance_project_stage(req: Req):
    data = _body(req)
    return projects.advance_stage(
        req.user,
        req.int_param("id"),
        req.int_param("sid"),
        rationale=data.get("rationale") or "",
        override_open_checks=bool(data.get("override_open_checks")),
    )


@api("POST", "/api/projects", role="engineer")
def create_project(req: Req):
    return {"project": _out(req.user, projects.create(req.user, _body(req)))}


@api("GET", "/api/projects/{id:int}")
def get_project(req: Req):
    p = projects.project_or_404(req.int_param("id"))
    out = _out(req.user, p)
    out["items"] = projects.items_of(p["id"])
    out["stage_gates"] = projects.stage_gates()
    out["closeout"] = projects.closeout_checklist(p["id"])
    out["test_campaigns"] = projects.list_test_campaigns(p["id"])
    out["deliverables"] = projects.list_deliverables(p["id"])
    out["created_by_name"] = db.scalar("SELECT full_name FROM users WHERE id = ?", (p["created_by"],)) or ""
    return {"project": out}


@api("PATCH", "/api/projects/{id:int}", role="engineer")
def update_project(req: Req):
    apisafety.guard(req, "projects", req.int_param("id"), "this project")
    p = projects.update(req.user, req.int_param("id"), _body(req))
    with db.tx():
        apisafety.bump("projects", req.int_param("id"), req.uid)
        p = projects.project_or_404(req.int_param("id"))
    return {"project": _out(req.user, p)}


@api("GET", "/api/projects/{id:int}/closeout")
def get_closeout(req: Req):
    return projects.closeout_checklist(req.int_param("id"))


@api("GET", "/api/projects/{id:int}/delete-check", role="engineer")
def project_delete_check(req: Req):
    return projects.delete_check(req.user, req.int_param("id"))


@api("DELETE", "/api/projects/{id:int}", role="engineer")
def remove_project(req: Req):
    data = _body(req)
    return projects.delete_project(req.user, req.int_param("id"),
                                   reason=data.get("reason") or "",
                                   confirm_code=data.get("confirm_code") or "")


@api("POST", "/api/projects/{id:int}/scrap", role="engineer")
def scrap_project(req: Req):
    data = _body(req)
    return projects.delete_project(req.user, req.int_param("id"),
                                   reason=data.get("reason") or "",
                                   confirm_code=data.get("confirm_code") or "")


@api("POST", "/api/recycle-bin/projects/{id:int}/restore", role="engineer")
def restore_deleted_project(req: Req):
    return {"project": projects.restore_project(req.user, req.int_param("id"))}


@api("POST", "/api/projects/{id:int}/archive-export", role="engineer")
def export_archive_marker(req: Req):
    return projects.mark_archive_exported(req.user, req.int_param("id"))


@api("GET", "/api/projects/{id:int}/review-pack")
def download_review_pack(req: Req):
    allow_open = req.q("force") in ("1", "true", "yes")
    data, filename = projects.build_review_pack(req.user, req.int_param("id"), allow_open=allow_open)
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api("GET", "/api/projects/{id:int}/tests")
def list_tests(req: Req):
    return {"test_campaigns": projects.list_test_campaigns(req.int_param("id"))}


@api("POST", "/api/projects/{id:int}/tests", role="engineer")
def add_test(req: Req):
    return {"test_campaign": projects.create_test_campaign(req.user, req.int_param("id"), _body(req))}


@api("PATCH", "/api/projects/{id:int}/tests/{tid:int}", role="engineer")
def edit_test(req: Req):
    return {"test_campaign": projects.update_test_campaign(req.user, req.int_param("id"), req.int_param("tid"), _body(req))}


@api("DELETE", "/api/projects/{id:int}/tests/{tid:int}", role="engineer")
def remove_test(req: Req):
    projects.delete_test_campaign(req.user, req.int_param("id"), req.int_param("tid"))
    return {"ok": True}


@api("GET", "/api/projects/{id:int}/deliverables")
def list_deliverables(req: Req):
    return {"deliverables": projects.list_deliverables(req.int_param("id"))}


@api("POST", "/api/projects/{id:int}/deliverables", role="engineer")
def add_deliverable(req: Req):
    return {"deliverable": projects.create_deliverable(req.user, req.int_param("id"), _body(req))}


@api("PATCH", "/api/projects/{id:int}/deliverables/{did:int}", role="engineer")
def edit_deliverable(req: Req):
    return {"deliverable": projects.update_deliverable(req.user, req.int_param("id"), req.int_param("did"), _body(req))}


@api("DELETE", "/api/projects/{id:int}/deliverables/{did:int}", role="engineer")
def remove_deliverable(req: Req):
    projects.delete_deliverable(req.user, req.int_param("id"), req.int_param("did"))
    return {"ok": True}


@api("GET", "/api/workspace/sync-scope")
def workspace_sync_scope(req: Req):
    """Return the current user's active assigned (project_id, folder_id, relative_path) scope + Common-Library."""
    rows = db.rows(
        "SELECT sm.folder_id, sm.project_id, sm.role, p.code AS project_code, p.status AS project_status, f.name AS folder_name "
        "FROM subsystem_members sm "
        "JOIN folders f ON f.id = sm.folder_id "
        "LEFT JOIN projects p ON p.id = sm.project_id "
        "WHERE sm.user_id = ? AND (sm.project_id IS NULL OR p.status = 'open') "
        "ORDER BY sm.project_id, f.name",
        (req.uid,),
    )
    scopes = []
    for r in rows:
        scopes.append({
            "folder_id": r["folder_id"],
            "project_id": r["project_id"],
            "project_code": r["project_code"] or "",
            "role": r["role"],
            "relative_path": _folder_rel_path(r["folder_id"]),
        })
    common = db.one("SELECT id FROM folders WHERE LOWER(name) = 'common-library' ORDER BY id LIMIT 1")
    if common:
        scopes.append({
            "folder_id": common["id"],
            "project_id": None,
            "project_code": "",
            "role": "shared",
            "relative_path": _folder_rel_path(common["id"]),
        })
    return {"scopes": scopes}


@api("POST", "/api/projects/{id:int}/members", role="approver")
def assign_project_member(req: Req):
    pid = req.int_param("id")
    projects.project_or_404(pid)
    data = _body(req)
    user_id = int(data.get("user_id") or 0)
    folder_id = int(data.get("folder_id") or 0)
    role = str(data.get("role") or "member").strip() or "member"
    if not user_id or not folder_id:
        raise bad("Choose both a user and a subsystem folder.")
    # Non-blocking warning if user is already committed to another open project
    other = db.rows(
        "SELECT DISTINCT p.code FROM subsystem_members sm JOIN projects p ON p.id = sm.project_id "
        "WHERE sm.user_id = ? AND sm.project_id != ? AND p.status = 'open'",
        (user_id, pid),
    )
    with db.tx():
        db.execute(
            "INSERT OR REPLACE INTO subsystem_members (folder_id, user_id, project_id, role, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (folder_id, user_id, pid, role, db.now()),
        )
        db.audit(req.uid, "project_member_assign", "project", pid, f"user={user_id},folder={folder_id},role={role}")
    warning = (f"Note: this member is also assigned to active project(s): {', '.join(r['code'] for r in other)}."
               if other else "")
    return {"ok": True, "warning": warning}


@api("DELETE", "/api/projects/{id:int}/members/{user_id:int}/{folder_id:int}", role="approver")
def remove_project_member(req: Req):
    pid = req.int_param("id")
    projects.project_or_404(pid)
    with db.tx():
        db.execute(
            "DELETE FROM subsystem_members WHERE project_id = ? AND user_id = ? AND folder_id = ?",
            (pid, req.int_param("user_id"), req.int_param("folder_id")),
        )
        db.audit(req.uid, "project_member_remove", "project", pid, f"user={req.int_param('user_id')},folder={req.int_param('folder_id')}")
    return {"ok": True}


@api("POST", "/api/projects/{id:int}/items", role="engineer")
def link_item(req: Req):
    pid = req.int_param("id")
    item_id = req.b("item_id")
    if not item_id and req.b("part_number"):
        item_id = db.scalar("SELECT id FROM items WHERE part_number = ? COLLATE NOCASE",
                            (str(req.b("part_number")).strip(),))
        if not item_id:
            raise not_found(f"There is no part {req.b('part_number')}.")
    try:
        item_id = int(item_id)
    except (TypeError, ValueError):
        raise bad("Choose a part to link.")
    projects.link_item(req.user, pid, item_id)
    return {"items": projects.items_of(pid)}


@api("DELETE", "/api/projects/{id:int}/items/{item_id:int}", role="engineer")
def unlink_item(req: Req):
    pid = req.int_param("id")
    projects.unlink_item(req.user, pid, req.int_param("item_id"))
    return {"items": projects.items_of(pid)}
