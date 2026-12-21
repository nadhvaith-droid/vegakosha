# SPDX-License-Identifier: AGPL-3.0-or-later
"""Interactive 3D, 2D, and ECAD review pins with assignees, due dates, and optional blocker release gating."""
from __future__ import annotations

import json
from typing import Any

from . import db, lifecycle, notifications
from .web import ROLE_LEVEL, bad, forbidden, not_found

VIEW_TYPES = ("3d", "2d", "ecad")
SEVERITIES = ("comment", "blocker")
STATUSES = ("open", "resolved", "verified")


def _hydrate(row: dict) -> dict:
    out = dict(row)
    try:
        out["coordinates"] = json.loads(out.pop("coordinates_json") or "{}")
    except ValueError:
        out["coordinates"] = {}
    return out


def list_pins(document_id: int | None = None, file_version_id: int | None = None,
              assignee_id: int | None = None, status: str = "") -> list[dict]:
    sql = (
        "SELECT rp.*, u.full_name AS author_name, a.full_name AS assignee_name, r.full_name AS resolved_by_name, "
        "d.filename, d.part_number, d.ext, v.version, v.revision "
        "FROM review_pins rp "
        "JOIN users u ON u.id = rp.author_id "
        "LEFT JOIN users a ON a.id = rp.assignee_id "
        "LEFT JOIN users r ON r.id = rp.resolved_by "
        "JOIN documents d ON d.id = rp.document_id "
        "JOIN versions v ON v.id = rp.file_version_id "
        "WHERE d.deleted = 0"
    )
    args: list[Any] = []
    if document_id is not None:
        sql += " AND rp.document_id = ?"
        args.append(int(document_id))
    if file_version_id is not None:
        sql += " AND rp.file_version_id = ?"
        args.append(int(file_version_id))
    if assignee_id is not None:
        sql += " AND rp.assignee_id = ?"
        args.append(int(assignee_id))
    if status:
        sql += " AND rp.status = ?"
        args.append(status.strip().lower())
    sql += " ORDER BY rp.id ASC"
    return [_hydrate(row) for row in db.rows(sql, tuple(args))]


def pin_or_404(pin_id: int) -> dict:
    row = db.one(
        "SELECT rp.*, u.full_name AS author_name, a.full_name AS assignee_name, r.full_name AS resolved_by_name, "
        "d.filename, d.part_number, d.ext, v.version, v.revision "
        "FROM review_pins rp "
        "JOIN users u ON u.id = rp.author_id "
        "LEFT JOIN users a ON a.id = rp.assignee_id "
        "LEFT JOIN users r ON r.id = rp.resolved_by "
        "JOIN documents d ON d.id = rp.document_id "
        "JOIN versions v ON v.id = rp.file_version_id "
        "WHERE rp.id = ?",
        (pin_id,),
    )
    if not row:
        raise not_found("Review pin not found")
    return _hydrate(row)


def open_blocker_pins(document_id: int, file_version_id: int | None = None) -> list[dict]:
    if file_version_id is not None:
        rows = db.rows(
            "SELECT * FROM review_pins WHERE document_id = ? AND file_version_id = ? "
            "AND severity = 'blocker' AND status = 'open' ORDER BY id",
            (int(document_id), int(file_version_id)),
        )
    else:
        rows = db.rows(
            "SELECT * FROM review_pins WHERE document_id = ? AND severity = 'blocker' AND status = 'open' ORDER BY id",
            (int(document_id),),
        )
    return [_hydrate(r) for r in rows]


def create_pin(user: dict, document_id: int, data: dict[str, Any]) -> dict:
    d = lifecycle.doc_or_404(document_id)
    vnum = data.get("version")
    if data.get("file_version_id"):
        ver = db.one("SELECT * FROM versions WHERE id = ? AND document_id = ?",
                     (int(data["file_version_id"]), document_id))
    elif vnum is not None:
        ver = db.one("SELECT * FROM versions WHERE document_id = ? AND version = ?", (document_id, int(vnum)))
    else:
        ver = db.one("SELECT * FROM versions WHERE document_id = ? AND version = ?", (document_id, d["latest_version"]))
    if not ver:
        raise not_found("File version not found")

    vt = str(data.get("view_type") or "").strip().lower()
    if vt not in VIEW_TYPES:
        raise bad(f"view_type must be one of: {', '.join(VIEW_TYPES)}")
    sev = str(data.get("severity") or "comment").strip().lower() or "comment"
    if sev not in SEVERITIES:
        raise bad("severity must be 'comment' or 'blocker'")
    body = str(data.get("body") or "").strip()
    if not body:
        raise bad("Pin comment body is required.")
    coords = data.get("coordinates") if isinstance(data.get("coordinates"), dict) else {}
    if not coords and isinstance(data.get("coordinates_json"), str):
        try:
            coords = json.loads(data["coordinates_json"])
        except ValueError:
            raise bad("coordinates_json must be valid JSON") from None

    assignee_id = data.get("assignee_id")
    if assignee_id not in (None, ""):
        assignee_id = int(assignee_id)
        if not db.one("SELECT id FROM users WHERE id = ?", (assignee_id,)):
            raise bad("Unknown assignee user")
    else:
        assignee_id = None

    due_date = str(data.get("due_date") or "").strip()[:32]
    now = db.now()
    pid = db.insert("review_pins", {
        "document_id": document_id,
        "file_version_id": ver["id"],
        "author_id": user["id"],
        "view_type": vt,
        "coordinates_json": json.dumps(coords),
        "body": body[:2000],
        "assignee_id": assignee_id,
        "due_date": due_date,
        "severity": sev,
        "status": "open",
        "created_at": now,
        "updated_at": now,
    })
    db.audit(user["id"], "review_pin_add", "document", document_id, f"pin #{pid} ({sev})")
    if assignee_id and assignee_id != user["id"]:
        actor = user.get("full_name") or user.get("username") or "Teammate"
        fpath = "/" + "/".join(p["name"] for p in lifecycle.folder_path(d["folder_id"]) if p.get("parent_id"))
        notifications.notify(
            assignee_id, "review",
            f"{actor} assigned a {sev} pin in {fpath}: {d['filename']} — {body[:80]}",
            f"#/doc/{document_id}",
            actor_id=user["id"],
        )
    return pin_or_404(pid)


def update_pin(user: dict, pin_id: int, data: dict[str, Any]) -> dict:
    pin = pin_or_404(pin_id)
    lifecycle.doc_or_404(pin["document_id"])
    upd: dict[str, Any] = {}
    if "status" in data:
        st = str(data.get("status") or "").strip().lower()
        if st not in STATUSES:
            raise bad("status must be 'open', 'resolved', or 'verified'")
        upd["status"] = st
        if st in ("resolved", "verified"):
            upd["resolved_by"] = user["id"]
            upd["resolved_at"] = db.now()
        else:
            upd["resolved_by"] = None
            upd["resolved_at"] = None
    if "severity" in data:
        sev = str(data.get("severity") or "").strip().lower()
        if sev not in SEVERITIES:
            raise bad("severity must be 'comment' or 'blocker'")
        upd["severity"] = sev
    if "body" in data:
        b = str(data.get("body") or "").strip()
        if not b:
            raise bad("Pin comment body cannot be empty")
        upd["body"] = b[:2000]
    if "due_date" in data:
        upd["due_date"] = str(data.get("due_date") or "").strip()[:32]
    if "assignee_id" in data:
        aid = data.get("assignee_id")
        if aid in (None, ""):
            upd["assignee_id"] = None
        else:
            if not db.one("SELECT id FROM users WHERE id = ?", (int(aid),)):
                raise bad("Unknown assignee user")
            upd["assignee_id"] = int(aid)
    if upd:
        upd["updated_at"] = db.now()
        db.update("review_pins", pin_id, upd)
        db.audit(user["id"], "review_pin_update", "document", pin["document_id"], f"pin #{pin_id} -> {upd.get('status', 'edited')}")
        if upd.get("status") in ("resolved", "verified") and pin["author_id"] != user["id"]:
            actor = user.get("full_name") or user.get("username") or "Teammate"
            notifications.notify(
                pin["author_id"], "review",
                f"{actor} marked review pin #{pin_id} as {upd['status']}",
                f"#/doc/{pin['document_id']}",
                actor_id=user["id"],
            )
    return pin_or_404(pin_id)


def delete_pin(user: dict, pin_id: int) -> None:
    pin = pin_or_404(pin_id)
    d = lifecycle.doc_or_404(pin["document_id"])
    can_del = (pin["author_id"] == user["id"]
               or ROLE_LEVEL[user["role"]] >= ROLE_LEVEL["approver"]
               or lifecycle.is_subsystem_lead(user, d["folder_id"]))
    if not can_del:
        raise forbidden("Only the pin author, a subsystem lead, or an approver can delete this pin.")
    db.execute("DELETE FROM review_pins WHERE id = ?", (pin_id,))
    db.audit(user["id"], "review_pin_delete", "document", pin["document_id"], f"pin #{pin_id}")
