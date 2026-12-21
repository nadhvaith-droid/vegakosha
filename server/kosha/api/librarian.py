# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only Idle Librarian suggestions API (Admins & Subsystem Leads only)."""
from __future__ import annotations

import json

from .. import db, librarian
from ..web import Req, api, bad, forbidden, not_found


def _allowed_subsystems(user: dict) -> set[int] | None:
    """Admins see all subsystems (None). Subsystem leads see only their assigned subsystem(s)."""
    if user.get("role") == "admin":
        return None
    rows = db.rows("SELECT id FROM folders WHERE lead_user_id = ?", (user["id"],))
    if rows:
        return {r["id"] for r in rows}
    raise forbidden("Vault Hygiene is restricted to Admins and Subsystem Leads.")


@api("GET", "/api/librarian/suggestions")
def list_suggestions(req: Req):
    allowed = _allowed_subsystems(req.user)
    status = (req.q("status") or "pending").strip().lower()
    if status not in ("pending", "applied", "dismissed", "all"):
        status = "pending"
    sql = (
        "SELECT s.*, d.filename AS document_filename, f.name AS subsystem_name, u.full_name AS resolved_by_name "
        "FROM librarian_suggestions s "
        "LEFT JOIN documents d ON d.id = s.document_id "
        "LEFT JOIN folders f ON f.id = s.subsystem_folder_id "
        "LEFT JOIN users u ON u.id = s.resolved_by "
        "WHERE 1 = 1"
    )
    args: list = []
    if status != "all":
        sql += " AND s.status = ?"
        args.append(status)
    if allowed is not None:
        ph = ",".join("?" for _ in allowed)
        sql += f" AND s.subsystem_folder_id IN ({ph})"
        args.extend(sorted(allowed))
    sql += " ORDER BY CASE s.severity WHEN 'warn' THEN 0 ELSE 1 END, s.id DESC LIMIT 200"
    rows = db.rows(sql, tuple(args))
    for r in rows:
        try:
            r["action"] = json.loads(r.pop("action_json") or "{}")
        except ValueError:
            r["action"] = {}
    return {"suggestions": rows, "idle_seconds": round(librarian.idle_seconds_elapsed(), 1)}


@api("POST", "/api/librarian/scan")
def trigger_scan(req: Req):
    _allowed_subsystems(req.user)
    return librarian.run_scan(abort_on_activity=False)


@api("POST", "/api/librarian/suggestions/{id:int}/apply")
def apply_suggestion(req: Req):
    allowed = _allowed_subsystems(req.user)
    sid = req.int_param("id")
    s = db.one("SELECT * FROM librarian_suggestions WHERE id = ?", (sid,))
    if not s:
        raise not_found("Suggestion not found.")
    if allowed is not None and s.get("subsystem_folder_id") not in allowed:
        raise forbidden("You can only approve suggestions inside your assigned subsystem.")
    try:
        out = librarian.apply_suggestion(sid, req.user)
    except ValueError as e:
        raise bad(str(e))
    return {"suggestion": out}


@api("POST", "/api/librarian/suggestions/{id:int}/dismiss")
def dismiss_suggestion(req: Req):
    allowed = _allowed_subsystems(req.user)
    sid = req.int_param("id")
    s = db.one("SELECT * FROM librarian_suggestions WHERE id = ?", (sid,))
    if not s:
        raise not_found("Suggestion not found.")
    if allowed is not None and s.get("subsystem_folder_id") not in allowed:
        raise forbidden("You can only dismiss suggestions inside your assigned subsystem.")
    try:
        out = librarian.dismiss_suggestion(sid, req.user)
    except ValueError as e:
        raise bad(str(e))
    return {"suggestion": out}
