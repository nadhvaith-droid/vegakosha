# SPDX-License-Identifier: AGPL-3.0-or-later
"""Folders and documents: the Explorer side of Kosha."""
from __future__ import annotations

import json
import re
import urllib.parse

from starlette.responses import Response, StreamingResponse

from .. import access, boms, datacards, db, lifecycle, references, store
from ..addins import registry
from ..cad import process as cadproc
from ..web import ROLE_LEVEL, Req, api, as_bool, bad, conflict, not_found
from .core import DOC_SELECT, _with_preview

MIME = {"svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif",
        "bmp": "image/bmp", "webp": "image/webp", "pdf": "application/pdf", "stl": "model/stl",
        "summary": "application/json", "ecad": "application/json", "mp4": "video/mp4", "m4v": "video/mp4",
        "webm": "video/webm", "ogv": "video/ogg"}

# Stored files never run as part of Kosha; Kosha's own pages may show them in a frame (the PDF viewer).
SAFE_HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "SAMEORIGIN",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                                           "frame-ancestors 'self'"}


# ---------------------------------------------------------------- folders --

@api("GET", "/api/folders")
def folders(req: Req):
    sc = access.scope()
    rows = db.rows("SELECT f.id, f.parent_id, f.name, f.workflow_mode, f.lead_user_id, f.read_only_library, "
                   "(SELECT COUNT(*) FROM documents d WHERE d.folder_id = f.id "
                   "AND d.deleted = 0" + sc.documents() + ") AS files FROM folders f WHERE 1 = 1" + sc.folders() +
                   " ORDER BY f.name COLLATE NOCASE")
    by_id = {r["id"]: r for r in rows}
    names = lifecycle.user_names()
    for r in rows:
        cur, seen, mode, lead, ro_lib = r, set(), None, None, False
        while cur and cur["id"] not in seen:
            seen.add(cur["id"])
            if mode is None and (cur.get("workflow_mode") or "") in lifecycle.WORKFLOW_MODES:
                mode = cur["workflow_mode"]
            if lead is None and cur.get("lead_user_id"):
                lead = cur["lead_user_id"]
            if cur.get("read_only_library"):
                ro_lib = True
            cur = by_id.get(cur["parent_id"])
        r["effective_workflow_mode"] = mode or lifecycle.folder_workflow_mode(r["id"])
        r["effective_lead_user_id"] = lead if lead is not None else lifecycle.folder_lead(r["id"])
        r["lead_name"] = names.get(r["effective_lead_user_id"]) if r["effective_lead_user_id"] else None
        r["effective_read_only_library"] = ro_lib
    return {"folders": rows}


@api("POST", "/api/folders", role="engineer")
def create_folder(req: Req):
    name = (req.b("name") or "").strip()
    parent = req.b("parent_id")
    if not name or any(c in name for c in '\\/:*?"<>|'):
        raise bad("Folder names can't be empty or use \\ / : * ? \" < > |")
    if parent:
        lifecycle.folder_or_404(int(parent))
    if db.one("SELECT id FROM folders WHERE IFNULL(parent_id,0) = ? AND name = ? COLLATE NOCASE", (int(parent or 0), name)):
        raise conflict("A folder with that name already exists here.")
    wf = (req.b("workflow_mode") or "").strip().lower()
    if wf and wf not in lifecycle.WORKFLOW_MODES:
        raise bad("workflow_mode must be '', 'fast_track', or 'controlled'")
    if wf and not (req.has("admin") or req.has("approver") or lifecycle.is_subsystem_lead(req.user, int(parent) if parent else None)):
        from ..web import forbidden
        raise forbidden("Changing workflow mode requires an approver, subsystem lead, or admin.")
    lead = req.b("lead_user_id")
    if lead is not None and not (req.has("admin") or req.has("approver")):
        from ..web import forbidden
        raise forbidden("Assigning a subsystem lead requires an approver or admin.")
    parent_row = db.one("SELECT name FROM folders WHERE id = ?", (int(parent),)) if parent else None
    ro_raw = req.b("read_only_library", "unset")
    ro_val = 1 if ro_raw is True or str(ro_raw).lower() in ("1", "true", "yes") else 0
    if ro_raw == "unset" and parent_row and parent_row["name"].lower() == "libraries" and name.lower() == "kicad":
        ro_val = 1
    row = {"parent_id": int(parent) if parent else None, "name": name, "created_by": req.uid,
           "created_at": db.now(), "workflow_mode": wf, "read_only_library": ro_val}
    if lead is not None:
        row["lead_user_id"] = int(lead) if lead else None
    fid = db.insert("folders", row)
    db.audit(req.uid, "folder_create", "folder", fid, name)
    rel_path = _rel_folder_path(fid)
    # Auto-register a unique 3-4 letter prefix for custom subsystems created under /Projects/<ProjectCode>/
    parts = [p for p in rel_path.split("/") if p]
    if len(parts) == 3 and parts[0].lower() == "projects":
        from .. import numbering
        try:
            numbering.ensure_subsystem_prefix(fid, name, req.uid)
        except Exception:
            pass
    registry.emit("folder.created", {"folder_id": fid, "parent_id": row["parent_id"], "name": name, "path": rel_path, "user_id": req.uid})
    return {"folder": db.one("SELECT * FROM folders WHERE id = ?", (fid,))}


@api("PATCH", "/api/folders/{id:int}", role="engineer")
def update_folder(req: Req):
    fid = req.int_param("id")
    f = lifecycle.folder_or_404(fid)
    upd = {}
    if req.b("name"):
        name = req.b("name").strip()
        if any(c in name for c in '\\/:*?"<>|'):
            raise bad("Folder names can't use \\ / : * ? \" < > |")
        upd["name"] = name
    if req.b("parent_id", "unset") != "unset":
        parent = req.b("parent_id")
        parent = int(parent) if parent else None
        chain = [x["id"] for x in lifecycle.folder_path(parent)] if parent else []
        if fid in chain:
            raise bad("A folder can't be moved inside itself.")
        upd["parent_id"] = parent
    if req.b("workflow_mode", "unset") != "unset":
        wf = (req.b("workflow_mode") or "").strip().lower()
        if wf and wf not in lifecycle.WORKFLOW_MODES:
            raise bad("workflow_mode must be '', 'fast_track', or 'controlled'")
        if not (req.has("admin") or req.has("approver") or lifecycle.is_subsystem_lead(req.user, fid)):
            from ..web import forbidden
            raise forbidden("Changing workflow mode requires an approver, subsystem lead, or admin.")
        upd["workflow_mode"] = wf
    if req.b("lead_user_id", "unset") != "unset":
        if not (req.has("admin") or req.has("approver")):
            from ..web import forbidden
            raise forbidden("Assigning a subsystem lead requires an approver or admin.")
        lead = req.b("lead_user_id")
        if lead:
            if not db.one("SELECT id FROM users WHERE id = ?", (int(lead),)):
                raise bad("Unknown user for subsystem lead")
            upd["lead_user_id"] = int(lead)
        else:
            upd["lead_user_id"] = None
    if req.b("read_only_library", "unset") != "unset":
        if not (req.has("admin") or req.has("approver") or lifecycle.is_subsystem_lead(req.user, fid)):
            from ..web import forbidden
            raise forbidden("Changing library read-only protection requires an approver, subsystem lead, or admin.")
        ro_raw = req.b("read_only_library")
        upd["read_only_library"] = 1 if ro_raw is True or str(ro_raw).lower() in ("1", "true", "yes") else 0
    old_path = _rel_folder_path(fid)
    try:
        db.update("folders", fid, upd)
    except Exception:
        raise conflict("A folder with that name already exists there.")
    db.audit(req.uid, "folder_update", "folder", fid, f["name"])
    new_path = _rel_folder_path(fid)
    if "name" in upd and upd["name"] != f["name"]:
        registry.emit("folder.renamed", {"folder_id": fid, "old_path": old_path, "new_path": new_path, "name": upd["name"], "user_id": req.uid})
    if "parent_id" in upd and upd["parent_id"] != f["parent_id"]:
        registry.emit("folder.moved", {"folder_id": fid, "old_path": old_path, "new_path": new_path, "parent_id": upd["parent_id"], "user_id": req.uid})
    out = db.one("SELECT * FROM folders WHERE id = ?", (fid,))
    out["effective_workflow_mode"] = lifecycle.folder_workflow_mode(fid)
    out["effective_lead_user_id"] = lifecycle.folder_lead(fid)
    out["effective_read_only_library"] = lifecycle.is_read_only_library(fid)
    return {"folder": out}


@api("DELETE", "/api/folders/{id:int}", role="engineer")
def delete_folder(req: Req):
    """Delete a folder: its files go to the recycle bin (refused as a whole when one of them may not be deleted)."""
    from .. import filesafety
    fid = req.int_param("id")
    old_path = _rel_folder_path(fid)
    count = filesafety.delete_folder(req.user, fid, req.has("approver"))
    registry.emit("folder.deleted", {"folder_id": fid, "path": old_path, "user_id": req.uid})
    return {"ok": True, "files_to_bin": count}


def _attach_local_cache(out: list[dict], user_id: int, machine: str = "") -> list[dict]:
    caches = lifecycle.local_caches_for(user_id, out, machine)
    for d in out:
        d["local_cache"] = caches.get(int(d["id"]))
    return out


@api("GET", "/api/folders/{id:int}/contents")
def folder_contents(req: Req):
    fid = req.int_param("id")
    f = lifecycle.folder_or_404(fid)
    names = lifecycle.user_names()
    f = dict(f)
    f["effective_workflow_mode"] = lifecycle.folder_workflow_mode(fid)
    f["effective_lead_user_id"] = lifecycle.folder_lead(fid)
    f["lead_name"] = names.get(f["effective_lead_user_id"]) if f["effective_lead_user_id"] else None
    sc = access.scope()
    subs = db.rows("SELECT f.id, f.name, f.workflow_mode, f.lead_user_id, f.created_at, (SELECT COUNT(*) FROM documents d WHERE d.folder_id = f.id AND "
                   "d.deleted = 0" + sc.documents() + ") AS files FROM folders f WHERE f.parent_id = ?" + sc.folders() +
                   " ORDER BY f.name COLLATE NOCASE", (fid,))
    docs = db.rows(DOC_SELECT + "WHERE d.folder_id = ? AND d.deleted = 0" + access.scope().documents() +
                   " ORDER BY d.filename COLLATE NOCASE", (fid,))
    out = _attach_local_cache(_with_preview(docs, names), req.uid, req.q("machine_name") or req.request.headers.get("x-kosha-machine") or "")
    std = {r["id"]: r["part_number"] for r in db.rows(
        "SELECT a.id, b.part_number FROM items a JOIN items b ON b.id = a.standard_item_id")}
    for d in out:
        if d["item_id"] in std:
            d["standard_part"] = std[d["item_id"]]
    return {"folder": f, "path": lifecycle.folder_path(fid), "folders": subs, "documents": out}


@api("GET", "/api/documents")
def list_documents(req: Req):
    where = ["d.deleted = 0" + access.scope().documents()]
    params: list = []
    view = (req.q("view") or "").strip().lower()
    if view == "checked_out" or req.q("checked_out") == "me":
        where.append("d.checked_out_by = ?")
        params.append(req.uid)
    elif view == "waiting_review":
        where.append("d.state = 'in_review'")
    elif view == "open_pins":
        where.append(
            "EXISTS (SELECT 1 FROM discussion_threads t WHERE t.entity_type = 'document' AND t.entity_id = d.id "
            "AND t.resolved_at IS NULL AND (t.created_by = ? OR d.created_by = ? OR d.checked_out_by = ? "
            "OR EXISTS (SELECT 1 FROM discussion_comments dc WHERE dc.thread_id = t.id AND dc.user_id = ? AND dc.deleted_at IS NULL)))"
        )
        params.extend([req.uid, req.uid, req.uid, req.uid])
    elif view == "recently_released":
        where.append("d.state = 'released'")
    if req.q("state"):
        where.append("d.state = ?")
        params.append(req.q("state"))
    if req.q("type"):
        where.append("d.doc_type = ?")
        params.append(req.q("type"))
    if req.q("item_id"):
        where.append("d.item_id = ?")
        params.append(int(req.q("item_id")))
    limit = min(int(req.q("limit", 200)), 1000)
    docs = db.rows(DOC_SELECT + "WHERE " + " AND ".join(where) + " ORDER BY d.updated_at DESC LIMIT ?", [*params, limit])
    out = _attach_local_cache(_with_preview(docs, lifecycle.user_names()), req.uid,
                              req.q("machine_name") or req.request.headers.get("x-kosha-machine") or "")
    return {"documents": out}


# -------------------------------------------------------------- documents --

def actions_for(d: dict, user: dict) -> dict:
    lvl = ROLE_LEVEL[user["role"]]
    mine = d["checked_out_by"] == user["id"]
    other = bool(d["checked_out_by"]) and not mine
    st = d["state"]
    nxt = lifecycle.next_revision(d["revision"])

    def a(ok, why=""):
        return {"ok": bool(ok), "why": "" if ok else why}

    need_eng = "You have view-only access." if lvl < 1 else ""
    mode = lifecycle.folder_workflow_mode(d["folder_id"])
    eco_req = mode == "controlled" and db.get_setting("require_eco_for_release")
    is_svc = user.get("kind") == "service"
    can_rel_controlled = (lvl >= ROLE_LEVEL["approver"] or lifecycle.is_subsystem_lead(user, d["folder_id"])) and not is_svc
    can_rel_role = (lvl >= 1 and not is_svc) if mode == "fast_track" else can_rel_controlled
    from .. import release_rules
    not_ready = release_rules.review_problems(d) if st in ("in_work", "prototyping") and lvl >= 1 else []
    own = release_rules.release_problems(user, d) if mode == "controlled" and st == "in_review" and can_rel_controlled else []
    reason_helps = bool(own) and db.get_setting("allow_self_approval_with_reason") \
        and not any("someone else must approve" in p for p in own)
    can_rel_state = (st in ("in_work", "prototyping", "in_review")) if mode == "fast_track" else (st == "in_review")
    return {
        "checkout": a(lvl >= 1 and not d["checked_out_by"] and st == "in_work",
                      need_eng or ("Checked out by someone else." if other else
                                   "Already checked out to you." if mine else
                                   f"Released revisions are locked. Press Revise to start revision {nxt}." if st == "released" else
                                   "Waiting for review; send it back to In work first." if st == "in_review" else
                                   "Move back to In work before editing." if st == "prototyping" else
                                   "Obsolete files can't be changed.")),
        "checkin": a(mine, "Check the file out first." if not other else "Checked out by someone else."),
        "undo_checkout": a(mine or (bool(d["checked_out_by"]) and
                                    (lvl >= ROLE_LEVEL["admin"] or lifecycle.is_subsystem_lead(user, d["folder_id"]))),
                           "It isn't checked out to you."),
        "force_undo_checkout": a(bool(d["checked_out_by"]) and not mine and
                                 (lvl >= ROLE_LEVEL["admin"] or lifecycle.is_subsystem_lead(user, d["folder_id"])),
                                 "Force-unlocking another person's lock requires an admin or subsystem lead."),
        "prototype": a(lvl >= 1 and st == "in_work" and not d["checked_out_by"] and mode == "fast_track",
                       need_eng or ("Check it in first." if d["checked_out_by"] else
                                    "Prototyping state is for Fast-Track folders." if mode != "fast_track" else
                                    "Only files in work can move to Prototyping.")),
        "submit": a(lvl >= 1 and st in ("in_work", "prototyping") and not d["checked_out_by"] and not not_ready,
                    need_eng or ("Check it in first." if d["checked_out_by"] else
                                 " ".join(not_ready) if not_ready else "Only files in work can be submitted.")),
        "send_back": a(st == "in_review" and lvl >= 1, "Only files in review can be sent back."),
        "release": a(can_rel_role and can_rel_state and not d["checked_out_by"]
                     and not eco_req and (not own or reason_helps) and not (st in ("in_work", "prototyping") and not_ready),
                     "Releasing requires a person account." if is_svc else
                     ("Controlled mode requires submitting for review first." if mode == "controlled" and st in ("in_work", "prototyping") else
                      "Controlled mode requires an approver or subsystem lead." if not can_rel_role else
                      "Check it in first." if d["checked_out_by"] else
                      "Release through a change order." if eco_req else
                      " ".join(not_ready) if st in ("in_work", "prototyping") and not_ready else
                      " ".join(own) if own else "Already released or obsolete.")),
        "release_needs_reason": reason_helps, "release_why": " ".join(own),
        "revise": a(lvl >= 1 and st == "released", need_eng or "Only released files are revised; this one can be edited directly."),
        "obsolete": a(lvl >= ROLE_LEVEL["approver"] and st in lifecycle.LIVE_STATES
                      and not db.get_setting("obsolete_needs_change_order"),
                      "Needs the approver role and a released file." if lvl < ROLE_LEVEL["approver"] or
                      st not in lifecycle.LIVE_STATES else "Make it obsolete through a change order."),
        "delete": a(lvl >= 1 and not other and not db.scalar(
            "SELECT 1 FROM lifecycle_events WHERE document_id = ? AND to_state = 'released'", (d["id"],)),
            "Released files can't be deleted; make them obsolete." if lvl >= 1 else need_eng),
        "edit": a(mine, "Check the file out to edit its properties."),
        "generate_bom": a(lvl >= 1 and d["doc_type"] == "assembly", "Only assemblies have a BOM."),
        "next_revision": nxt,
        "workflow_mode": mode,
    }


@api("GET", "/api/documents/{id:int}")
def document(req: Req):
    return _document_detail(lifecycle.doc_or_404(req.int_param("id")), req)


@api("GET", "/api/documents/by-uuid/{uuid}")
def document_by_uuid(req: Req):
    return _document_detail(lifecycle.doc_by_uuid(req.params["uuid"]), req)


def _document_detail(d: dict, req: Req) -> dict:
    did = d["id"]
    names = lifecycle.user_names()
    out = lifecycle.doc_summary(d, names)
    versions = db.rows("SELECT id, version, revision, size, comment, created_by, created_at, preview_kind, viewer_kind, "
                       "meta_json, blob_sha FROM versions WHERE document_id = ? ORDER BY version DESC", (did,))
    # which released revisions are superseded: everything released before the last released revision
    released = [r["revision"] for r in db.rows("SELECT revision FROM lifecycle_events WHERE document_id = ? AND "
                                               "to_state = 'released' ORDER BY id", (did,))]
    current = d["revision"] if d["state"] in lifecycle.LIVE_STATES else (released[-1] if released else None)
    for v in versions:
        v["superseded_by"] = current if current and v["revision"] != current and v["revision"] in released else None
        v["meta"] = json.loads(v.pop("meta_json") or "{}")
        v["by"] = names.get(v["created_by"], "?")
        v["sha"] = v.pop("blob_sha")[:12]
    events = db.rows("SELECT e.*, c.number AS change_number FROM lifecycle_events e LEFT JOIN change_orders c "
                     "ON c.id = e.change_order_id WHERE e.document_id = ? ORDER BY e.id DESC", (did,))
    for e in events:
        e["by"] = names.get(e["user_id"], "?")
    item = None
    related = []
    where_used = []
    bom = None
    if d["item_id"]:
        item = db.one("SELECT * FROM items WHERE id = ?", (d["item_id"],))
        if item:
            item["props"] = json.loads(item.pop("props_json") or "{}")
            if item["standard_item_id"]:
                item["standard_part"] = db.one("SELECT id, part_number, description FROM items WHERE id = ?",
                                               (item["standard_item_id"],))
        related = _with_preview(db.rows(DOC_SELECT + "WHERE d.item_id = ? AND d.id != ? AND d.deleted = 0" +
                                        access.scope().documents(),
                                        (d["item_id"], did)), names)
        where_used = boms.where_used(d["item_id"])
        b = boms.bom_for_item(d["item_id"], d["revision"])
        if b:
            bom = db.one("SELECT id, revision, state, source, updated_at, (SELECT COUNT(*) FROM bom_lines WHERE bom_id = "
                         "boms.id) AS lines FROM boms WHERE id = ?", (b["id"],))
    # sent back from review by someone else: their comment is shown on top of the file
    returned = None
    last = events[0] if events else None
    if last and d["state"] == "in_work" and last["from_state"] == "in_review" and last["to_state"] == "in_work":
        submitter = next((e["user_id"] for e in events if e["to_state"] == "in_review"), None)
        if last["user_id"] != submitter:
            returned = {"by": last["by"], "at": last["at"], "comment": last["comment"]}
    replaced_by = None
    if d["item_id"]:
        replaced_by = db.one("SELECT r.id, r.part_number, r.description FROM items i JOIN items r ON "
                             "r.id = i.replaced_by_item_id WHERE i.id = ?", (d["item_id"],))
    cos = db.rows("SELECT c.id, c.number, c.title, c.state, ci.action FROM co_items ci JOIN change_orders c ON "
                  "c.id = ci.co_id WHERE ci.document_id = ? ORDER BY c.id DESC", (did,))
    latest = versions[0] if versions else None
    machine = req.q("machine_name") or req.request.headers.get("x-kosha-machine") or ""
    out.update({
        "path": lifecycle.folder_path(d["folder_id"]), "versions": versions, "events": events, "item": item,
        "related": related, "where_used": where_used, "bom": bom, "changes": cos,
        "actions": actions_for(d, req.user), "preview_kind": latest["preview_kind"] if latest else None,
        "viewer_kind": latest["viewer_kind"] if latest else None, "meta": latest["meta"] if latest else {},
        "returned": returned, "replaced_by": replaced_by,
        "latest_version_id": latest["id"] if latest else None,
        "local_cache": lifecycle.local_cache_for(req.uid, d, machine),
        "pcb_sync": references.pcb_sync_status(d),
        "data_card": datacards.get_for_document(d),
        "audit_receipt": db.latest_audit("document", did, ("release", "state_change", "obsolete")),
    })
    return out


def _upload_props(req: Req) -> dict:
    raw = req.b("props")
    props = {}
    if raw:
        try:
            props = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except ValueError:
            raise bad("props must be JSON")
    for k in ("part_number", "description", "material"):
        if req.b(k):
            props[k] = req.b(k)
    return props


@api("POST", "/api/documents/upload", role="engineer")
def upload(req: Req):
    """Add files to a folder (new files, or new versions of files you have checked out)."""
    folder_id = req.b("folder_id")
    if not folder_id:
        raise bad("Choose a folder")
    try:
        folder = int(folder_id)
    except (TypeError, ValueError):
        raise bad("Kosha could not tell which folder these files are for, so nothing was added. "
                  "Open the folder and add the files again.") from None
    files = req.files.get("file") or req.files.get("files") or []
    if not files:
        raise bad("No file was sent")
    results, errors = [], []
    keep = as_bool(req.b("keep_checked_out"))
    comment = req.b("comment") or ""
    props = _upload_props(req) if len(files) == 1 else {}
    names = lifecycle.user_names()
    try:
        paths = json.loads(req.b("paths") or "[]")
    except ValueError:
        raise bad("paths must be a JSON list")
    folder_cache: dict[str, int] = {}
    machine = req.b("machine_name") or req.request.headers.get("x-kosha-machine") or ""
    lock_reason = req.b("lock_reason") or req.b("reason") or ""
    local_path = req.b("local_path") or ""
    file_uuid = (req.b("file_uuid") or "") if len(files) == 1 else ""
    explicit_refs = None
    if len(files) == 1 and req.b("references"):
        try:
            explicit_refs = json.loads(req.b("references")) if isinstance(req.b("references"), str) else req.b("references")
        except ValueError:
            raise bad("references must be JSON")
    for idx, f in enumerate(files):
        try:
            fid = folder
            rel = (paths[idx] if idx < len(paths) else "") or ""
            if rel:
                if rel not in folder_cache:
                    folder_cache[rel] = lifecycle.ensure_subfolder(fid, rel, req.uid)
                fid = folder_cache[rel]
            d = lifecycle.checkin(req.user, fid, f.filename, f.file, comment, keep, props,
                                  lock_reason=lock_reason, machine_name=machine, local_path=local_path,
                                  file_uuid=file_uuid, references=explicit_refs)
            s = lifecycle.doc_summary(d, names)
            s["unchanged"] = d.get("unchanged", False)
            results.append(s)
        except Exception as e:  # report per file
            msg = getattr(e, "message", str(e))
            errors.append({"filename": f.filename, "error": msg, "code": getattr(e, "code", "error")})
    return {"documents": results, "errors": errors}


@api("POST", "/api/documents/{id:int}/checkin", role="engineer")
def checkin(req: Req):
    did = req.int_param("id")
    files = req.files.get("file") or []
    keep = as_bool(req.b("keep_checked_out"))
    machine = req.b("machine_name") or req.request.headers.get("x-kosha-machine") or ""
    lock_reason = req.b("lock_reason") or req.b("reason") or ""
    local_path = req.b("local_path") or ""
    if not files:
        d = lifecycle.doc_or_404(did)
        if d["checked_out_by"] != req.uid:
            raise conflict("Check the file out first.")
        # no new file: just release the lock
        return lifecycle.doc_summary(lifecycle.undo_checkout(req.user, did), lifecycle.user_names())
    f = files[0]
    explicit_refs = None
    if req.b("references"):
        try:
            explicit_refs = json.loads(req.b("references")) if isinstance(req.b("references"), str) else req.b("references")
        except ValueError:
            raise bad("references must be JSON")
    d = lifecycle.checkin(req.user, 0 or lifecycle.doc_or_404(did)["folder_id"], f.filename, f.file,
                          req.b("comment") or "", keep, _upload_props(req), document_id=did,
                          lock_reason=lock_reason, machine_name=machine, local_path=local_path,
                          references=explicit_refs)
    registry.emit("file.checked_in", {"document_id": did, "item_id": d.get("item_id"), "filename": d["filename"],
                                      "revision": d["revision"], "version": d.get("latest_version"), "user_id": req.uid})
    return lifecycle.doc_summary(d, lifecycle.user_names())


@api("POST", "/api/documents/{id:int}/checkout", role="engineer")
def checkout(req: Req):
    reason = req.b("lock_reason") or req.b("reason") or ""
    machine = req.b("machine_name") or req.request.headers.get("x-kosha-machine") or ""
    d = lifecycle.checkout(req.user, req.int_param("id"), reason=reason, machine_name=machine)
    registry.emit("file.checked_out", {"document_id": d["id"], "item_id": d.get("item_id"), "filename": d["filename"],
                                       "user_id": req.uid, "lock_reason": d.get("lock_reason") or "",
                                       "machine_name": d.get("lock_machine") or ""})
    return lifecycle.doc_summary(d, lifecycle.user_names())


@api("POST", "/api/documents/{id:int}/undo-checkout", role="engineer")
def undo(req: Req):
    keep_backup = True if req.b("keep_local_backup") is None else as_bool(req.b("keep_local_backup"))
    d = lifecycle.undo_checkout(
        req.user, req.int_param("id"), req.has("admin"),
        force=as_bool(req.b("force")), keep_local_backup=keep_backup,
        reason=req.b("reason") or req.b("lock_reason") or "",
    )
    registry.emit("file.undo_checkout", {
        "document_id": d["id"], "folder_id": d["folder_id"], "filename": d["filename"],
        "path": _rel_doc_path(d["folder_id"], d["filename"]), "user_id": req.uid,
    })
    return {**lifecycle.doc_summary(d, lifecycle.user_names()), "audit_receipt": db.latest_audit("document", d["id"])}


@api("POST", "/api/documents/{id:int}/state", role="engineer")
def state(req: Req):
    d = lifecycle.set_state(req.user, req.int_param("id"), req.b("to") or "", req.b("comment") or "",
                            reason=req.b("reason") or "", replacement=req.b("replacement") or "",
                            continue_working=as_bool(req.b("continue_working")),
                            part_number=req.b("part_number") or "",
                            description=req.b("description") if req.b("description") is not None else None,
                            material=req.b("material") or "")
    return {**lifecycle.doc_summary(d, lifecycle.user_names()), "audit_receipt": db.latest_audit("document", d["id"])}


@api("POST", "/api/documents/{id:int}/revise", role="engineer")
def revise(req: Req):
    d = lifecycle.revise(req.user, req.int_param("id"), req.b("comment") or "")
    return lifecycle.doc_summary(d, lifecycle.user_names())


@api("PATCH", "/api/documents/{id:int}", role="engineer")
def update_document(req: Req):
    did = req.int_param("id")
    d = lifecycle.doc_or_404(did)
    from .. import apisafety
    apisafety.guard(req, "documents", did, d["filename"])
    body = req.body if isinstance(req.body, dict) else {}
    upd: dict = {}
    if "folder_id" in body:
        lifecycle.folder_or_404(int(body["folder_id"]))
        if d["checked_out_by"] and d["checked_out_by"] != req.uid:
            raise conflict("Someone else has this file checked out.")
        upd["folder_id"] = int(body["folder_id"])
    prop_keys = [k for k in ("part_number", "description", "filename") if k in body]
    if prop_keys:
        if d["checked_out_by"] != req.uid and not req.has("admin"):
            raise conflict("Check the file out to change its properties.", "not_checked_out")
        if "filename" in body:
            new = lifecycle.clean_filename(body["filename"])
            if cadproc.ext_of(new) != d["ext"]:
                raise bad("Keep the same file extension when renaming.")
            upd["filename"] = new
        if "description" in body:
            upd["description"] = (body["description"] or "").strip()
        if "part_number" in body:
            pn = (body["part_number"] or "").strip().upper()
            upd["part_number"] = pn
            with db.tx():
                upd["item_id"] = lifecycle._link_item(pn, upd.get("description", d["description"]), d["doc_type"],
                                                      req.uid) if pn else None
    if not upd:
        return lifecycle.doc_summary(d, lifecycle.user_names())
    upd["updated_at"] = db.now()
    try:
        db.update("documents", did, upd)
    except Exception:
        raise conflict("A file with that name already exists in the destination folder.")
    if "description" in upd and d["item_id"]:
        db.execute("UPDATE items SET description = ?, updated_at = ? WHERE id = ? AND state != 'released'",
                   (upd["description"], db.now(), upd.get("item_id", d["item_id"])))
    apisafety.bump("documents", did, req.uid)
    db.audit(req.uid, "document_update", "document", did, ",".join(k for k in upd if k != "updated_at"))
    updated = lifecycle.doc_or_404(did)
    out = lifecycle.doc_summary(updated, lifecycle.user_names())
    if "folder_id" in upd or "filename" in upd:
        out["rename_manifest"] = references.build_rename_manifest(
            did, d["folder_id"], d["filename"], updated["folder_id"], updated["filename"]
        )
        old_p = _rel_doc_path(d["folder_id"], d["filename"])
        new_p = _rel_doc_path(updated["folder_id"], updated["filename"])
        if "filename" in upd and upd["filename"] != d["filename"]:
            registry.emit("file.renamed", {"document_id": did, "folder_id": updated["folder_id"], "old_path": old_p, "new_path": new_p, "filename": updated["filename"], "user_id": req.uid})
        if "folder_id" in upd and upd["folder_id"] != d["folder_id"]:
            registry.emit("file.moved", {"document_id": did, "old_folder_id": d["folder_id"], "folder_id": updated["folder_id"], "old_path": old_p, "new_path": new_p, "filename": updated["filename"], "user_id": req.uid})
    return out


@api("DELETE", "/api/documents/{id:int}", role="engineer")
def delete_document(req: Req):
    did = req.int_param("id")
    d = lifecycle.doc_or_404(did)
    old_p = _rel_doc_path(d["folder_id"], d["filename"])
    lifecycle.delete(req.user, did, req.has("approver"))
    registry.emit("file.deleted", {"document_id": did, "folder_id": d["folder_id"], "filename": d["filename"], "path": old_p, "user_id": req.uid})
    return {"ok": True}


def _version(did: int, req: Req) -> dict:
    d = lifecycle.doc_or_404(did)
    vid = req.q("file_version_id")
    v = req.q("version")
    if vid:
        ver = db.one("SELECT * FROM versions WHERE document_id = ? AND id = ?", (did, int(vid)))
    else:
        ver = db.one("SELECT * FROM versions WHERE document_id = ? AND version = ?",
                     (did, int(v) if v else d["latest_version"]))
    if not ver:
        raise not_found("Version not found")
    return {**ver, "filename": d["filename"], "doc": d}


def _track_download(req: Req, v: dict) -> None:
    machine = req.q("machine_name") or req.request.headers.get("x-kosha-machine") or ""
    if as_bool(req.q("track")) or machine:
        lifecycle.record_local_version(req.uid, v["document_id"], file_version_id=v["id"],
                                       machine_name=machine, local_path=req.q("local_path") or "", backup_pending=0)


@api("PUT", "/api/documents/{id:int}/local-version")
@api("POST", "/api/documents/{id:int}/local-version")
def set_local_version(req: Req):
    did = req.int_param("id")
    machine = req.b("machine_name") or req.request.headers.get("x-kosha-machine") or ""
    fvid = req.b("file_version_id")
    ver = req.b("version")
    backup = req.b("backup_pending")
    cache = lifecycle.record_local_version(
        req.uid, did,
        file_version_id=int(fvid) if fvid else None,
        version=int(ver) if ver else None,
        machine_name=machine,
        local_path=req.b("local_path") or "",
        backup_pending=(1 if as_bool(backup) else 0) if backup is not None else 0,
    )
    return {"local_cache": cache}


@api("GET", "/api/workspace/status")
def workspace_status(req: Req):
    machine = (req.q("machine_name") or req.request.headers.get("x-kosha-machine") or "").strip()[:120]
    sql = ("SELECT c.*, d.filename, d.folder_id, d.revision, d.state, d.latest_version, d.checked_out_by, "
           "d.checked_out_at, d.lock_reason, d.lock_machine FROM workspace_cache c "
           "JOIN documents d ON d.id = c.document_id WHERE d.deleted = 0 AND c.user_id = ?")
    params: list = [req.uid]
    if machine:
        sql += " AND c.machine_name = ?"
        params.append(machine)
    sql += " ORDER BY c.updated_at DESC"
    rows = db.rows(sql, params)
    names = lifecycle.user_names()
    items = []
    for r in rows:
        svid = db.scalar("SELECT id FROM versions WHERE document_id = ? AND version = ?",
                         (r["document_id"], r["latest_version"]))
        lv = int(r["local_version"] or 0)
        sv = int(r["latest_version"] or 0)
        stale = bool(lv and sv and lv != sv)
        items.append({
            "document_id": r["document_id"], "folder_id": r["folder_id"], "filename": r["filename"],
            "revision": r["revision"], "state": r["state"],
            "file_version_id": r["file_version_id"], "local_version": lv,
            "server_version_id": svid, "server_version": sv,
            "stale": stale,
            "stale_label": f"Stale Local File (Local: v{lv} | Server: v{sv})" if stale else "",
            "machine_name": r["machine_name"] or "", "local_path": r["local_path"] or "",
            "backup_pending": bool(r["backup_pending"]), "updated_at": r["updated_at"],
            "locked_by": r["checked_out_by"], "locked_by_name": names.get(r["checked_out_by"]) if r["checked_out_by"] else None,
            "locked_at": r["checked_out_at"], "lock_reason": r["lock_reason"] or "",
            "lock_machine": r["lock_machine"] or "",
        })
    return {"files": items}


def _disposition(kind: str, filename: str) -> str:
    quoted = urllib.parse.quote(filename)
    ascii_name = filename.encode("ascii", "replace").decode().replace('"', "")
    return f'{kind}; filename="{ascii_name}"; filename*=UTF-8\'\'{quoted}'


@api("GET", "/api/documents/{id:int}/file")
def download(req: Req):
    v = _version(req.int_param("id"), req)
    access.check_download()
    if v["doc"].get("purged_at"):
        raise not_found("This file was purged by two admins; its content is no longer kept.")
    if not store.exists(v["blob_sha"]):
        raise not_found("The stored file is missing on the server.")
    path = store.path_for(v["blob_sha"])
    from .. import outputs, watermark
    newer = outputs.superseded_by(v["doc"], v["revision"]) if v["doc"]["ext"] == "pdf" else None
    if v["doc"]["ext"] == "pdf" and (newer or (v["doc"]["state"] in watermark.STATES and watermark.enabled())):
        data = path.read_bytes()
        banded = watermark.superseded_band(data, f"Superseded — use Rev {newer}") if newer else None
        stamped = watermark.stamp_pdf(banded or data, watermark.line_for(req.user["full_name"])) \
            if watermark.enabled() else None
        _track_download(req, v)
        db.audit(req.uid, "download", "document", v["document_id"],
                 f"v{v['version']}" + (", superseded band" if banded else "")
                 + (", watermarked" if stamped else ", not watermarked" if watermark.enabled() else ""))
        return Response(stamped or banded or data, media_type="application/pdf", headers={
            "Content-Disposition": _disposition("attachment", v["filename"]), **SAFE_HEADERS})
    size = path.stat().st_size
    start, end = _byte_range(req.request.headers.get("range", ""), size)
    if start is None:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
    if start == 0:          # a resumed download is one download
        _track_download(req, v)
        db.audit(req.uid, "download", "document", v["document_id"], f"v{v['version']}")
    headers = {"Content-Disposition": _disposition("attachment", v["filename"]), "Accept-Ranges": "bytes",
               "Content-Length": str(end - start + 1), "ETag": f'"{v["blob_sha"][:32]}"',
               "Content-Encoding": "identity", **SAFE_HEADERS}
    partial = (start, end) != (0, size - 1)
    if partial:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(_read_range(path, start, end), status_code=206 if partial else 200,
                             media_type="application/octet-stream", headers=headers)


def _byte_range(header: str, size: int) -> tuple[int | None, int]:
    """(first, last) byte to send for a Range header (the whole file without one); (None, 0) when unsatisfiable."""
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", header or "")
    if not m or (not m.group(1) and not m.group(2)) or size == 0:
        return 0, size - 1
    if not m.group(1):                  # the last N bytes
        n = int(m.group(2))
        return (max(0, size - n), size - 1) if n else (None, 0)
    start = int(m.group(1))
    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
    if start >= size or end < start:
        return None, 0
    return start, end


def _read_range(path, start: int, end: int):
    with open(path, "rb") as f:
        f.seek(start)
        left = end - start + 1
        while left > 0:
            chunk = f.read(min(1024 * 1024, left))
            if not chunk:
                break
            left -= len(chunk)
            yield chunk


def _blob_response(sha: str | None, kind: str | None, filename: str, req: Req | None = None) -> Response:
    if not sha or not kind or not store.exists(sha):
        raise not_found("No preview for this file")
    if req is not None and MIME.get(kind, "").startswith("video/"):      # videos stream, so the player can seek
        path = store.path_for(sha)
        size = path.stat().st_size
        start, end = _byte_range(req.request.headers.get("range", ""), size)
        if start is None:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        partial = (start, end) != (0, size - 1)
        headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start + 1), "ETag": sha[:32],
                   "Cache-Control": "private, max-age=604800",
                   "Content-Disposition": _disposition("inline", filename), **SAFE_HEADERS}
        if partial:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return StreamingResponse(_read_range(path, start, end), status_code=206 if partial else 200,
                                 media_type=MIME[kind], headers=headers)
    return Response(store.read_bytes(sha), media_type=MIME.get(kind, "application/octet-stream"),
                    headers={"Cache-Control": "private, max-age=604800", "ETag": sha[:32],
                             "Content-Disposition": _disposition("inline", filename + "." + kind), **SAFE_HEADERS})


@api("GET", "/api/documents/{id:int}/preview")
def preview(req: Req):
    v = _version(req.int_param("id"), req)
    return _blob_response(v["preview_sha"], v["preview_kind"], v["filename"])


@api("GET", "/api/documents/{id:int}/viewer")
def viewer(req: Req):
    v = _version(req.int_param("id"), req)
    return _blob_response(v["viewer_sha"], v["viewer_kind"], v["filename"], req)


@api("POST", "/api/documents/{id:int}/reprocess", role="engineer")
def reprocess(req: Req):
    """Regenerate preview/signature."""
    v = _version(req.int_param("id"), req)
    data = store.read_bytes(v["blob_sha"])
    r = cadproc.process(v["filename"], data)
    upd = {"meta_json": json.dumps({**json.loads(v["meta_json"] or "{}"), **r["meta"]})}
    if r["preview"]:
        upd["preview_kind"] = r["preview"][0]
        upd["preview_sha"] = store.put_bytes(r["preview"][1])[0]
    if r["viewer"]:
        upd["viewer_kind"] = r["viewer"][0]
        upd["viewer_sha"] = store.put_bytes(r["viewer"][1])[0]
    if r["signature"]:
        upd["signature_json"] = json.dumps(r["signature"])
    db.update("versions", v["id"], upd)
    return {"ok": True, "preview": bool(r["preview"]), "note": r["meta"].get("preview_note", "")}


@api("POST", "/api/documents/reprocess-all", role="admin")
def reprocess_all(req: Req):
    import threading

    def work():
        for row in db.rows("SELECT v.id, v.blob_sha, v.meta_json, d.filename FROM versions v JOIN documents d ON "
                           "d.id = v.document_id AND v.version = d.latest_version WHERE d.deleted = 0 AND "
                           "(v.preview_sha IS NULL OR d.ext = 'dxf')"):
            try:
                r = cadproc.process(row["filename"], store.read_bytes(row["blob_sha"]))
                upd = {"meta_json": json.dumps({**json.loads(row["meta_json"] or "{}"), **r["meta"]})}
                if r["preview"]:
                    upd.update(preview_kind=r["preview"][0], preview_sha=store.put_bytes(r["preview"][1])[0])
                if r["viewer"]:
                    upd.update(viewer_kind=r["viewer"][0], viewer_sha=store.put_bytes(r["viewer"][1])[0])
                if r["signature"]:
                    upd["signature_json"] = json.dumps(r["signature"])
                db.update("versions", row["id"], upd)
            except Exception:
                continue
        db.close_thread_connection()

    threading.Thread(target=work, daemon=True).start()
    return {"started": True}


# ----------------------------------------------------------- file references --

@api("GET", "/api/files/{id:int}/contains")
@api("GET", "/api/documents/{id:int}/contains")
def file_contains(req: Req):
    v = req.q("version")
    return references.contains_tree(req.int_param("id"), int(v) if v else None)


@api("GET", "/api/files/{id:int}/where-used")
@api("GET", "/api/documents/{id:int}/where-used")
def file_where_used(req: Req):
    v = req.q("version")
    return references.where_used_tree(req.int_param("id"), int(v) if v else None)


@api("POST", "/api/files/{id:int}/references", role="engineer")
@api("POST", "/api/documents/{id:int}/references", role="engineer")
def add_file_references(req: Req):
    did = req.int_param("id")
    d = lifecycle.doc_or_404(did)
    refs = (req.body or {}).get("references") if isinstance(req.body, dict) else None
    if not isinstance(refs, list):
        raise bad("references must be a list")
    vnum = (req.body or {}).get("version") or d["latest_version"]
    ver = db.one("SELECT id FROM versions WHERE document_id = ? AND version = ?", (did, int(vnum)))
    if not ver:
        raise not_found("Version not found")
    count = references.sync_from_checkin(d, ver["id"], {}, explicit_refs=refs)
    return {"added": count, "contains": references.contains_tree(did, int(vnum))}


@api("POST", "/api/folders/copy-tree", role="engineer")
def copy_folder_tree(req: Req):
    body = req.body if isinstance(req.body, dict) else {}
    res = references.copy_tree(req.user, body)
    dest_fid = res.get("target_folder_id") or body.get("target_folder_id")
    registry.emit("copy_tree.completed", {
        "target_folder_id": dest_fid,
        "path": _rel_folder_path(dest_fid) if dest_fid else "",
        "copied_count": len(res.get("documents") or []),
        "user_id": req.uid,
    })
    return res


def _rel_folder_path(fid: int | None) -> str:
    if not fid:
        return ""
    parts = [x["name"] for x in lifecycle.folder_path(int(fid))]
    if parts and parts[0].lower() in ("kosha", "vegakosha"):
        parts = parts[1:]
    return "/".join(parts)


def _rel_doc_path(fid: int | None, filename: str) -> str:
    fp = _rel_folder_path(fid)
    return f"{fp}/{filename}" if fp else filename


@api("GET", "/api/folders/{id:int}/members")
def folder_members(req: Req):
    fid = req.int_param("id")
    lifecycle.folder_or_404(fid)
    rows = db.rows(
        "SELECT sm.folder_id, sm.user_id, sm.role, sm.created_at, u.username, u.full_name "
        "FROM subsystem_members sm JOIN users u ON u.id = sm.user_id "
        "WHERE sm.folder_id = ? ORDER BY u.full_name COLLATE NOCASE",
        (fid,),
    )
    return {"folder_id": fid, "members": rows}


@api("PUT", "/api/folders/{id:int}/members", role="engineer")
def set_folder_members(req: Req):
    fid = req.int_param("id")
    lifecycle.folder_or_404(fid)
    if not (req.has("admin") or req.has("approver") or lifecycle.is_subsystem_lead(req.user, fid)):
        from ..web import forbidden
        raise forbidden("Managing subsystem members requires an approver, subsystem lead, or admin.")
    body = req.body if isinstance(req.body, dict) else {}
    user_ids = [int(x) for x in (body.get("user_ids") or []) if str(x).isdigit()]
    with db.tx():
        db.execute("DELETE FROM subsystem_members WHERE folder_id = ?", (fid,))
        now = db.now()
        for uid in sorted(set(user_ids)):
            if db.one("SELECT id FROM users WHERE id = ?", (uid,)):
                db.execute(
                    "INSERT OR IGNORE INTO subsystem_members (folder_id, user_id, role, created_at) VALUES (?, ?, 'member', ?)",
                    (fid, uid, now),
                )
    return folder_members(req)


BUILTIN_TEMPLATES = [
    {"key": "sldprt", "label": "SolidWorks Part", "ext": "sldprt", "default_name": "new_part.sldprt", "app": "SolidWorks"},
    {"key": "sldasm", "label": "SolidWorks Assembly", "ext": "sldasm", "default_name": "new_assembly.sldasm", "app": "SolidWorks"},
    {"key": "slddrw", "label": "SolidWorks Drawing", "ext": "slddrw", "default_name": "new_drawing.slddrw", "app": "SolidWorks"},
    {"key": "kicad_pro", "label": "KiCad Project", "ext": "kicad_pro", "default_name": "new_board.kicad_pro", "app": "KiCad"},
    {"key": "docx", "label": "Word Document", "ext": "docx", "default_name": "design_spec.docx", "app": "Word"},
    {"key": "xlsx", "label": "Excel Spreadsheet", "ext": "xlsx", "default_name": "calculations.xlsx", "app": "Excel"},
]


@api("GET", "/api/templates")
def list_templates(req: Req):
    """Return team templates from /Templates plus built-in defaults for CAD, KiCad, and Office."""
    tpl_folder = _resolve_folder_by_path("Templates")
    vault_docs = []
    if tpl_folder:
        vault_docs = db.rows(
            "SELECT id, filename, ext, description, latest_version FROM documents "
            "WHERE folder_id = ? AND deleted = 0 ORDER BY filename COLLATE NOCASE",
            (tpl_folder["id"],),
        )
    by_ext = {}
    for d in vault_docs:
        by_ext.setdefault((d.get("ext") or "").lower(), []).append(d)
    templates = []
    for bt in BUILTIN_TEMPLATES:
        custom = (by_ext.get(bt["ext"]) or [None])[0]
        templates.append({
            **bt,
            "document_id": custom["id"] if custom else None,
            "template_filename": custom["filename"] if custom else bt["default_name"],
            "source": "vault" if custom else "builtin",
        })
    return {"folder_id": tpl_folder["id"] if tpl_folder else None, "templates": templates}


@api("POST", "/api/documents/push-order", role="engineer")
def push_order(req: Req):
    """Order local files for dependency-safe upload (parts/schematics before assemblies/PCBs) and warn on missing local children."""
    body = req.body if isinstance(req.body, dict) else {}
    files = body.get("files") or []
    # Tier 0: parts, schematics, STEP, docs; Tier 1: assemblies, PCBs; Tier 2: drawings
    def _tier(name: str) -> int:
        ext = cadproc.ext_of(name).lower()
        if ext in ("slddrw", "dxf", "pdf"):
            return 2
        if ext in ("sldasm", "kicad_pcb"):
            return 1
        return 0
    ordered = sorted(files, key=lambda f: (_tier(f.get("filename") or f.get("name") or ""), (f.get("filename") or f.get("name") or "").lower()))
    local_names = {(f.get("filename") or f.get("name") or "").lower() for f in files}
    warnings = []
    referenced_server_files = []
    seen_server_ids: set[int] = set()
    for f in ordered:
        fname = f.get("filename") or f.get("name") or ""
        for ref in (f.get("local_refs") or f.get("references") or []):
            rname = str(ref).strip()
            if rname and rname.lower() not in local_names:
                exists = db.one(
                    "SELECT id, folder_id, filename, latest_version, revision FROM documents WHERE LOWER(filename) = ? AND deleted = 0",
                    (rname.lower(),),
                )
                if not exists:
                    warnings.append(f"{fname} references un-uploaded local child '{rname}'. Upload '{rname}' too so references stay valid.")
                elif exists["id"] not in seen_server_ids:
                    seen_server_ids.add(exists["id"])
                    frel = _rel_folder_path(exists["folder_id"])
                    referenced_server_files.append({
                        "document_id": exists["id"],
                        "filename": exists["filename"],
                        "relative_path": f"{frel}/{exists['filename']}".lstrip("/"),
                        "version": exists["latest_version"],
                        "revision": exists["revision"],
                        "read_only": True,
                    })
    return {"ordered": ordered, "warnings": warnings, "referenced_server_files": referenced_server_files}


@api("GET", "/api/workspace/manifest")
def workspace_manifest(req: Req):
    """Scoped workspace manifest with transitive cross-project file_references closure.
    Referenced children from other projects or /Common-Library are included as ReadOnly at their canonical path."""
    sc = access.scope()
    primary_folder_ids: set[int] = set()

    fid_q = req.q("folder_id")
    pid_q = req.q("project_id")
    if fid_q and str(fid_q).isdigit():
        primary_folder_ids.add(int(fid_q))
    elif pid_q and str(pid_q).isdigit():
        p = db.one("SELECT folder_id, subsystems_json FROM projects WHERE id = ? AND COALESCE(deleted, 0) = 0", (int(pid_q),))
        if p:
            if p.get("folder_id"):
                primary_folder_ids.add(int(p["folder_id"]))
            import json as _json
            for sub in (_json.loads(p.get("subsystems_json") or "[]") if p.get("subsystems_json") else []):
                if sub.get("folder_id"):
                    primary_folder_ids.add(int(sub["folder_id"]))
    else:
        for r in db.rows(
            "SELECT sm.folder_id FROM subsystem_members sm "
            "LEFT JOIN projects p ON p.id = sm.project_id "
            "WHERE sm.user_id = ? AND (sm.project_id IS NULL OR (p.status = 'open' AND COALESCE(p.deleted, 0) = 0))",
            (req.uid,),
        ):
            primary_folder_ids.add(int(r["folder_id"]))
        common = db.one("SELECT id FROM folders WHERE LOWER(name) = 'common-library' ORDER BY id LIMIT 1")
        if common:
            primary_folder_ids.add(int(common["id"]))

    # Expand primary folders to subtrees
    all_primary_folders: set[int] = set()
    queue = list(primary_folder_ids)
    while queue:
        cur_f = queue.pop(0)
        if cur_f in all_primary_folders:
            continue
        all_primary_folders.add(cur_f)
        for ch in db.rows("SELECT id FROM folders WHERE parent_id = ?", (cur_f,)):
            queue.append(int(ch["id"]))

    files_by_id: dict[int, dict] = {}
    folder_path_cache: dict[int, str] = {}

    def _entry(d: dict, scope_role: str) -> dict:
        fid = int(d["folder_id"])
        if fid not in folder_path_cache:
            folder_path_cache[fid] = _rel_folder_path(fid)
        frel = folder_path_cache[fid]
        ro = True if scope_role == "reference_closure" else (d.get("checked_out_by") != req.uid)
        return {
            "document_id": d["id"],
            "file_uuid": d.get("file_uuid") or "",
            "filename": d["filename"],
            "relative_path": f"{frel}/{d['filename']}".lstrip("/"),
            "folder_id": fid,
            "folder_rel": frel,
            "version": d["latest_version"],
            "revision": d["revision"],
            "state": d["state"],
            "blob_sha": d.get("blob_sha") or "",
            "size": d.get("size") or 0,
            "scope_role": scope_role,
            "read_only": ro,
            "download_url": f"/api/documents/{d['id']}/file?version={d['latest_version']}",
        }

    if all_primary_folders:
        ph = ",".join("?" * len(all_primary_folders))
        for d in db.rows(
            f"SELECT d.*, v.blob_sha, v.size FROM documents d "
            f"JOIN versions v ON v.document_id = d.id AND v.version = d.latest_version "
            f"WHERE d.folder_id IN ({ph}) AND d.deleted = 0" + sc.documents(),
            tuple(all_primary_folders),
        ):
            files_by_id[int(d["id"])] = _entry(d, "primary")

    # Transitive closure across versioned file_references (cross-project / Common-Library children)
    frontier = list(files_by_id.keys())
    visited_refs: set[int] = set(frontier)
    closure_count = 0
    while frontier:
        cur_doc_id = frontier.pop(0)
        children = db.rows(
            "SELECT d.*, cv.blob_sha, cv.size, cv.version AS ref_version "
            "FROM versions pv "
            "JOIN file_references fr ON fr.parent_file_version_id = pv.id "
            "JOIN versions cv ON cv.id = fr.child_file_version_id "
            "JOIN documents d ON d.id = cv.document_id "
            "WHERE pv.document_id = ? AND d.deleted = 0",
            (cur_doc_id,),
        )
        for child in children:
            cid = int(child["id"])
            if cid not in visited_refs:
                visited_refs.add(cid)
                entry = _entry(child, "reference_closure")
                if child.get("ref_version"):
                    entry["version"] = child["ref_version"]
                    entry["download_url"] = f"/api/documents/{cid}/file?version={child['ref_version']}"
                files_by_id[cid] = entry
                closure_count += 1
                frontier.append(cid)

    return {
        "files": list(files_by_id.values()),
        "primary_count": len(files_by_id) - closure_count,
        "reference_closure_count": closure_count,
    }


@api("GET", "/api/files/root-assemblies")
def root_assemblies(req: Req):
    """Rank candidate master assemblies (.sldasm / .kicad_pro / .kicad_pcb) inside a triage folder."""
    from .. import librarian
    fid_raw = req.q("folder_id")
    if not fid_raw or not str(fid_raw).isdigit():
        raise bad("folder_id is required.")
    return {"folder_id": int(fid_raw), "candidates": librarian.find_root_assemblies(int(fid_raw))}


def _resolve_folder_by_path(folder_path: str) -> dict | None:
    parts = [p.strip() for p in (folder_path or "").replace("\\", "/").split("/") if p.strip()]
    if parts and parts[0].lower() == "kosha":
        parts = parts[1:]
    root = db.one("SELECT * FROM folders WHERE parent_id IS NULL ORDER BY id LIMIT 1")
    if not root:
        return None
    if not parts:
        return root
    cur = root
    for part in parts:
        cur = db.one(
            "SELECT * FROM folders WHERE parent_id = ? AND name = ? COLLATE NOCASE",
            (cur["id"], part),
        )
        if not cur:
            return None
    return cur


@api("GET", "/api/libraries/sync-manifest")
def library_sync_manifest(req: Req):
    """Return read-only library files and hashes for a vault library folder (default Libraries/KiCad)."""
    sc = access.scope()
    fid_raw = req.q("folder_id")
    folder_path = (req.q("folder") or "Libraries/KiCad").strip()
    root = lifecycle.folder_or_404(int(fid_raw)) if fid_raw else _resolve_folder_by_path(folder_path)
    if not root:
        return {"folder": None, "folder_path": folder_path, "read_only": True, "files": []}

    rel_parts = [p["name"] for p in lifecycle.folder_path(root["id"]) if p.get("parent_id")]
    root_rel = "/".join(rel_parts)

    queue: list[tuple[int, str]] = [(root["id"], "")]
    files: list[dict] = []
    seen: set[int] = set()
    while queue:
        fid, prefix = queue.pop(0)
        if fid in seen:
            continue
        seen.add(fid)
        for d in db.rows(
            "SELECT d.*, v.id AS version_id, v.blob_sha, v.size FROM documents d "
            "JOIN versions v ON v.document_id = d.id AND v.version = d.latest_version "
            "WHERE d.folder_id = ? AND d.deleted = 0" + sc.documents() + " ORDER BY d.filename COLLATE NOCASE",
            (fid,),
        ):
            rel = f"{prefix}/{d['filename']}".lstrip("/")
            files.append({
                "document_id": d["id"],
                "version_id": d["version_id"],
                "version": d["latest_version"],
                "revision": d["revision"],
                "filename": d["filename"],
                "rel_path": rel,
                "folder_rel": f"{root_rel}/{prefix}".strip("/"),
                "blob_sha": d["blob_sha"],
                "size": d["size"],
                "updated_at": d["updated_at"],
                "download_url": f"/api/documents/{d['id']}/file?version={d['latest_version']}",
            })
        for sub in db.rows("SELECT * FROM folders WHERE parent_id = ? ORDER BY name COLLATE NOCASE", (fid,)):
            sub_prefix = f"{prefix}/{sub['name']}".lstrip("/")
            queue.append((sub["id"], sub_prefix))

    return {
        "folder": {"id": root["id"], "name": root["name"], "rel_path": root_rel,
                   "read_only_library": lifecycle.is_read_only_library(root["id"])},
        "folder_path": root_rel or folder_path,
        "read_only": True,
        "files": files,
    }


@api("GET", "/api/naming/suggest")
def naming_suggest(req: Req):
    """Deterministic IntelliSense part-naming suggestions, clash guard, and banned-suffix warning."""
    from .. import naming
    fid_raw = req.q("folder_id")
    excl_raw = req.q("exclude_document_id")
    return naming.suggest(
        int(fid_raw) if fid_raw and str(fid_raw).isdigit() else None,
        req.q("q") or "",
        exclude_document_id=int(excl_raw) if excl_raw and str(excl_raw).isdigit() else None,
    )
