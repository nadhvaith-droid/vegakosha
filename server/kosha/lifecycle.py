# SPDX-License-Identifier: AGPL-3.0-or-later
"""Core PLM rules: check-in/out, versions, revisions and lifecycle states."""
from __future__ import annotations

import json
import re
import uuid
from typing import BinaryIO

from . import access, db, store, uploads
from .cad import process as cadproc
from .web import bad, conflict, forbidden, not_found

STATES = ("in_work", "prototyping", "in_review", "released", "spares_only", "obsolete")
STATE_LABEL = {
    "in_work": "In work",
    "prototyping": "Prototyping",
    "in_review": "In review",
    "released": "Released",
    "spares_only": "Released — spares only",
    "obsolete": "Obsolete",
}
WORKFLOW_MODES = ("fast_track", "controlled")
# released for use: the shop floor and the stores may work from these
LIVE_STATES = ("released", "spares_only")
MODEL_TYPES = ("part", "assembly", "model")


# ------------------------------------------------------------- revisions --

def _letters() -> list[str]:
    skip = {s.strip().upper() for s in str(db.get_setting("revision_skip_letters") or "").split(",") if s.strip()}
    return [c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if c not in skip]


def next_revision(rev: str) -> str:
    rev = (rev or "").strip().upper()
    m = re.match(r"^R(\d+)$", rev)
    if m:       # the numeric scheme R0, R1, R2 (Admin › Numbering & revisions)
        return f"R{int(m.group(1)) + 1}"
    if rev.isdigit():
        return str(int(rev) + 1).zfill(len(rev))
    letters = _letters()
    if not rev or rev in ("-", "0"):
        return letters[0]
    digits = []
    for ch in rev:
        if ch not in letters:
            # unknown scheme (e.g. legacy "R3"): append a suffix letter
            return rev + letters[0]
        digits.append(letters.index(ch))
    i = len(digits) - 1
    while i >= 0:
        if digits[i] < len(letters) - 1:
            digits[i] += 1
            return "".join(letters[d] for d in digits)
        digits[i] = 0
        i -= 1
    return letters[0] + "".join(letters[d] for d in digits)


# ----------------------------------------------------------------- names --

def parse_name(filename: str) -> tuple[str, str]:
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    pattern = db.get_setting("part_number_regex") or ""
    try:
        m = re.match(pattern, stem.strip(), re.I)
    except re.error:
        m = None
    if m:
        pn = (m.group(1) or "").upper()
        desc = (m.group(2) or "").strip() if m.lastindex and m.lastindex >= 2 else ""
        return pn, desc
    return "", stem.strip()


def clean_filename(name: str) -> str:
    """Drop any folder part and refuse names that are unsafe or impossible on Windows (see uploads.clean_filename)."""
    try:
        return uploads.clean_filename(name)
    except ValueError as e:
        raise bad(str(e))


# --------------------------------------------------------------- folders --

def clean_revision(rev) -> str:
    """Legacy revisions come as 'Rev. 3', 'R-2', '0', 'B'. Keep the short code."""
    r = str(rev or "").strip().upper()
    r = re.sub(r"^(REV(ISION)?|R)[\s.:\-]*(?=[A-Z0-9])", "", r)
    r = re.sub(r"[^A-Z0-9\-]", "", r)
    return r[:6]


def ensure_subfolder(parent_id: int, rel_path: str, user_id: int | None) -> int:
    """Create (if needed) a relative folder path under parent_id; returns the last folder id."""
    parent = parent_id
    for name in [p.strip() for p in re.split(r"[\\/]+", rel_path or "") if p.strip() and p.strip() != "."]:
        if name == ".." or any(c in name for c in ':*?"<>|'):
            raise bad(f"Invalid folder name: {name}")
        row = db.one("SELECT id FROM folders WHERE IFNULL(parent_id,0) = ? AND name = ? COLLATE NOCASE", (parent, name))
        if row:
            parent = row["id"]
        else:
            parent = db.insert("folders", {"parent_id": parent, "name": name, "created_by": user_id,
                                           "created_at": db.now()})
    return parent


def folder_or_404(folder_id: int) -> dict:
    f = db.one("SELECT * FROM folders WHERE id = ?", (folder_id,))
    if not f or not access.scope().can_see_folder(folder_id):
        raise not_found("Folder not found")
    return f


def folder_path(folder_id: int | None) -> list[dict]:
    chain = []
    seen = set()
    while folder_id and folder_id not in seen:
        seen.add(folder_id)
        f = db.one("SELECT id, parent_id, name FROM folders WHERE id = ?", (folder_id,))
        if not f:
            break
        chain.append(f)
        folder_id = f["parent_id"]
    return list(reversed(chain))


def folder_workflow_mode(folder_id: int | None) -> str:
    """Effective workflow mode for a folder ('fast_track' or 'controlled'), inherited from ancestors."""
    seen = set()
    fid = folder_id
    while fid and fid not in seen:
        seen.add(fid)
        f = db.one("SELECT parent_id, workflow_mode FROM folders WHERE id = ?", (fid,))
        if not f:
            break
        mode = (f.get("workflow_mode") or "").strip().lower()
        if mode in WORKFLOW_MODES:
            return mode
        fid = f["parent_id"]
    return "fast_track"


def folder_lead(folder_id: int | None) -> int | None:
    """Effective subsystem lead user id for a folder, inherited from ancestors."""
    seen = set()
    fid = folder_id
    while fid and fid not in seen:
        seen.add(fid)
        f = db.one("SELECT parent_id, lead_user_id FROM folders WHERE id = ?", (fid,))
        if not f:
            break
        if f.get("lead_user_id"):
            return int(f["lead_user_id"])
        fid = f["parent_id"]
    return None


def is_subsystem_lead(user: dict | None, folder_id: int | None = None) -> bool:
    """True for admins, global subsystem_lead role holders, or the designated lead of this folder subtree."""
    if not user or user.get("kind") == "service":
        return False
    if user.get("role") == "admin" or access.has_role(user, "subsystem_lead"):
        return True
    if folder_id is not None:
        return folder_lead(folder_id) == user.get("id")
    return False


def is_read_only_library(folder_id: int | None) -> bool:
    """True if this folder or an ancestor is marked as a protected read-only library."""
    seen = set()
    fid = folder_id
    while fid and fid not in seen:
        seen.add(fid)
        f = db.one("SELECT parent_id, read_only_library FROM folders WHERE id = ?", (fid,))
        if not f:
            break
        if f.get("read_only_library"):
            return True
        fid = f["parent_id"]
    return False


def _require_library_write(user: dict | None, folder_id: int | None) -> None:
    if not folder_id or not is_read_only_library(folder_id):
        return
    if user and (user.get("role") == "admin" or is_subsystem_lead(user, folder_id)):
        return
    raise forbidden("This folder is a protected read-only library. Only a subsystem lead or admin can modify files here.")


def root_folder_id() -> int:
    r = db.scalar("SELECT id FROM folders WHERE parent_id IS NULL ORDER BY id LIMIT 1")
    if r:
        return r
    return db.insert("folders", {"parent_id": None, "name": "Kosha", "created_at": db.now()})


def ensure_folder_path(path: str, user_id: int | None) -> int:
    parts = [p.strip() for p in re.split(r"[\\/]+", path or "") if p.strip()]
    if parts and parts[0].lower() == "kosha":
        parts = parts[1:]
    if not parts:
        raise bad("A Kosha folder is required")
    parent = root_folder_id()
    with db.tx():
        for name in parts:
            row = db.one("SELECT id FROM folders WHERE IFNULL(parent_id,0) = ? AND name = ? COLLATE NOCASE",
                         (parent or 0, name))
            if row:
                parent = row["id"]
            else:
                parent = db.insert("folders", {"parent_id": parent, "name": name, "created_by": user_id,
                                               "created_at": db.now()})
    return parent


# ------------------------------------------------------------- documents --

def doc_or_404(doc_id: int) -> dict:
    d = db.one("SELECT * FROM documents WHERE id = ? AND deleted = 0", (doc_id,))
    if not d:
        raise not_found("File not found")
    access.check_document(d)
    return d


def doc_by_uuid(file_uuid: str) -> dict:
    uid = (file_uuid or "").strip()
    d = db.one("SELECT * FROM documents WHERE file_uuid = ? AND deleted = 0", (uid,)) if uid else None
    if not d:
        raise not_found("File not found")
    access.check_document(d)
    return d


def item_by_uuid(item_uuid: str) -> dict:
    uid = (item_uuid or "").strip()
    it = db.one("SELECT * FROM items WHERE item_uuid = ?", (uid,)) if uid else None
    if not it:
        raise not_found("Item not found")
    access.check_item(it["id"])
    return it


def _event(doc: dict, to_state: str, user_id, comment="", co_id=None, from_state=None, revision=None):
    db.insert("lifecycle_events", {
        "document_id": doc["id"], "revision": revision or doc["revision"],
        "from_state": from_state if from_state is not None else doc["state"],
        "to_state": to_state, "user_id": user_id, "change_order_id": co_id,
        "comment": comment or "", "at": db.now(),
    })
    from .apisafety import bump
    bump("documents", doc["id"], user_id)        # a state change is a new version of the record (If-Match)


def _link_item(part_number: str, description: str, dtype: str, user_id, material: str = "",
               extra: dict | None = None) -> int | None:
    if not part_number:
        return None
    item = db.one("SELECT * FROM items WHERE part_number = ? COLLATE NOCASE", (part_number,))
    now = db.now()
    if item:
        upd = {}
        if not item.get("item_uuid"):
            upd["item_uuid"] = str(uuid.uuid4())
        if description and not item["description"]:
            upd["description"] = description
        if material and not item["material"]:
            upd["material"] = material
        if dtype == "assembly" and item["item_type"] == "part":
            upd["item_type"] = "assembly"
        if extra:
            props = json.loads(item["props_json"] or "{}")
            props.update({k: v for k, v in extra.items() if v not in (None, "")})
            upd["props_json"] = json.dumps(props)
            if extra.get("weight_kg") not in (None, ""):
                try:
                    upd["weight_kg"] = float(extra["weight_kg"])
                except (TypeError, ValueError):
                    pass
        if upd:
            upd["updated_at"] = now
            db.update("items", item["id"], upd)
        return item["id"]
    first = db.get_setting("first_revision") or "A"
    weight = None
    if extra and extra.get("weight_kg") not in (None, ""):
        try:
            weight = float(extra["weight_kg"])
        except (TypeError, ValueError):
            weight = None
    return db.insert("items", {
        "item_uuid": str(uuid.uuid4()),
        "part_number": part_number, "description": description or "",
        "item_type": "assembly" if dtype == "assembly" else "part",
        "material": material or "", "revision": first, "state": "in_work",
        "weight_kg": weight,
        "props_json": json.dumps({k: v for k, v in (extra or {}).items() if v not in (None, "")}),
        "created_by": user_id, "created_at": now, "updated_at": now,
    })


def checkin(user: dict, folder_id: int, filename: str, stream: BinaryIO, comment: str = "",
            keep_checked_out: bool = False, props: dict | None = None,
            extra_preview: tuple[str, bytes] | None = None, extra_viewer: tuple[str, bytes] | None = None,
            extra_meta: dict | None = None, document_id: int | None = None,
            lock_reason: str = "", machine_name: str = "", local_path: str = "",
            file_uuid: str = "", references: list[dict] | None = None) -> dict:
    """Add a new file or a new version of an existing one. Returns the document row."""
    props = {k: v for k, v in (props or {}).items() if v not in (None, "")}
    filename = clean_filename(filename)
    from .filesafety import refuse_blocked
    refuse_blocked(filename)
    folder_or_404(folder_id)
    ext = cadproc.ext_of(filename)
    dtype = cadproc.doc_type(filename)

    if document_id:
        existing = doc_or_404(document_id)
        if cadproc.ext_of(existing["filename"]) != ext:
            raise bad(f"Choose a .{cadproc.ext_of(existing['filename'])} file to check in over {existing['filename']}.")
        filename = existing["filename"]
        folder_id = existing["folder_id"]
    elif (file_uuid or "").strip():
        existing = db.one("SELECT * FROM documents WHERE file_uuid = ? AND deleted = 0", (file_uuid.strip(),))
        if existing:
            access.check_document(existing)
            if cadproc.ext_of(existing["filename"]) != ext:
                raise bad(f"Choose a .{cadproc.ext_of(existing['filename'])} file to check in over {existing['filename']}.")
            folder_id = existing["folder_id"]
        else:
            existing = db.one("SELECT * FROM documents WHERE folder_id = ? AND filename = ? COLLATE NOCASE AND deleted = 0",
                              (folder_id, filename))
    else:
        existing = db.one("SELECT * FROM documents WHERE folder_id = ? AND filename = ? COLLATE NOCASE AND deleted = 0",
                          (folder_id, filename))
    _require_library_write(user, folder_id)

    if existing:
        if existing["checked_out_by"] and existing["checked_out_by"] != user["id"]:
            who = db.scalar("SELECT full_name FROM users WHERE id = ?", (existing["checked_out_by"],))
            raise conflict(f"{filename} is checked out by {who}.", "checked_out_by_other")
        if existing["state"] != "in_work":
            raise conflict(f"{filename} is {STATE_LABEL[existing['state']].lower()} at revision {existing['revision']}. "
                           "Revise it before checking in changes.", "not_in_work")
        if existing["checked_out_by"] != user["id"]:
            raise conflict(f"Check out {filename} before checking in a new version.", "not_checked_out")

    sha, size = store.put_stream(stream)

    if existing and existing["latest_version"]:
        last = db.one("SELECT * FROM versions WHERE document_id = ? AND version = ?",
                      (existing["id"], existing["latest_version"]))
        if last and last["blob_sha"] == sha and not props and not extra_preview and not extra_viewer:
            with db.tx():
                if not keep_checked_out:
                    db.update("documents", existing["id"], {"checked_out_by": None, "checked_out_at": None,
                                                             "lock_reason": "", "lock_machine": "",
                                                             "updated_at": db.now()})
                elif lock_reason or machine_name:
                    db.update("documents", existing["id"], {
                        "lock_reason": (lock_reason or existing.get("lock_reason") or "").strip()[:300],
                        "lock_machine": (machine_name or existing.get("lock_machine") or "").strip()[:120],
                        "updated_at": db.now(),
                    })
                if machine_name or local_path:
                    _upsert_local_cache(user["id"], existing["id"], machine_name, last["id"],
                                        last["version"], local_path, backup_pending=0)
                db.audit(user["id"], "checkin_unchanged", "document", existing["id"], filename)
            d = doc_or_404(existing["id"])
            d["unchanged"] = True
            return d

    data = store.path_for(sha).read_bytes()
    result = cadproc.process(filename, data)
    meta = dict(result["meta"])
    if extra_meta:
        meta.update(extra_meta)
    preview = extra_preview or result["preview"]
    viewer = extra_viewer or result["viewer"]
    signature = result["signature"]
    if extra_viewer and extra_viewer[0] == "stl":
        from .cad import mesh
        st = mesh.stats(extra_viewer[1])
        if st:
            meta["mesh"] = st
            signature = cadproc.mesh_signature(st)
            if not extra_preview:
                svg = cadproc.mesh_to_svg(extra_viewer[1])
                if svg:
                    preview = ("svg", svg.encode())

    tb = meta.get("title_block") or {}
    pn_name, desc_name = parse_name(filename)
    part_number = (props.get("part_number") or tb.get("part_number") or
                   (existing["part_number"] if existing else "") or pn_name).strip().upper()
    description = (props.get("description") or tb.get("description") or
                   (existing["description"] if existing else "") or desc_name).strip()
    material = (props.get("material") or tb.get("material") or "").strip()

    prev_sha = prev_kind = view_sha = view_kind = None
    if preview:
        prev_kind = preview[0]
        prev_sha, _ = store.put_bytes(preview[1])
    if viewer:
        view_kind = viewer[0]
        view_sha, _ = store.put_bytes(viewer[1]) if viewer[1] != data else (sha, size)

    now = db.now()
    extra_item = {k: props.get(k) for k in ("weight_kg", "finish", "vendor", "standard") if props.get(k)}
    with db.tx():
        item_id = _link_item(part_number, description, dtype, user["id"], material, extra_item)
        if existing:
            doc_id = existing["id"]
            version = existing["latest_version"] + 1
            revision = existing["revision"]
            db.update("documents", doc_id, {
                "filename": filename,
                "file_uuid": existing.get("file_uuid") or str(uuid.uuid4()),
                "latest_version": version, "part_number": part_number, "description": description,
                "item_id": item_id or existing["item_id"],
                "checked_out_by": user["id"] if keep_checked_out else None,
                "checked_out_at": existing["checked_out_at"] if keep_checked_out else None,
                "lock_reason": ((lock_reason or existing.get("lock_reason") or "").strip()[:300]
                                if keep_checked_out else ""),
                "lock_machine": ((machine_name or existing.get("lock_machine") or "").strip()[:120]
                                 if keep_checked_out else ""),
                "updated_at": now,
            })
        else:
            revision = clean_revision(props.get("revision") or
                                      (tb.get("revision") if props.get("use_title_block_revision") else ""))
            revision = revision or db.get_setting("first_revision") or "A"
            version = 1
            doc_id = db.insert("documents", {
                "file_uuid": str(uuid.uuid4()),
                "folder_id": folder_id, "filename": filename, "ext": ext, "doc_type": dtype,
                "item_id": item_id, "part_number": part_number, "description": description,
                "revision": revision, "state": "in_work",
                "checked_out_by": user["id"] if keep_checked_out else None,
                "checked_out_at": now if keep_checked_out else None,
                "lock_reason": (lock_reason or "").strip()[:300] if keep_checked_out else "",
                "lock_machine": (machine_name or "").strip()[:120] if keep_checked_out else "",
                "latest_version": 1, "created_by": user["id"], "created_at": now, "updated_at": now,
            })
            db.insert("lifecycle_events", {
                "document_id": doc_id, "revision": revision, "from_state": None, "to_state": "in_work",
                "user_id": user["id"], "comment": "Created", "at": now,
            })
        vid = db.insert("versions", {
            "document_id": doc_id, "version": version, "revision": revision, "blob_sha": sha, "size": size,
            "comment": comment or "", "created_by": user["id"], "created_at": now,
            "preview_kind": prev_kind, "preview_sha": prev_sha, "viewer_kind": view_kind, "viewer_sha": view_sha,
            "meta_json": json.dumps(meta), "signature_json": json.dumps(signature) if signature else None,
        })
        from . import boms, references as ref_mod
        saved_doc = doc_or_404(doc_id)
        ref_mod.sync_from_checkin(saved_doc, vid, meta, explicit_refs=references)
        if meta.get("ebom") and saved_doc.get("item_id"):
            boms.upsert_from_ecad(user, saved_doc, meta["ebom"])
        if machine_name or local_path:
            _upsert_local_cache(user["id"], doc_id, machine_name, vid, version, local_path, backup_pending=0)
        db.audit(user["id"], "checkin", "document", doc_id, f"{filename} v{version} rev {revision}")
    return doc_or_404(doc_id)


def checkout(user: dict, doc_id: int, reason: str = "", machine_name: str = "") -> dict:
    clean_reason = (reason or "").strip()[:300]
    clean_machine = (machine_name or "").strip()[:120]
    with db.tx():
        d = doc_or_404(doc_id)
        if d["checked_out_by"] == user["id"]:
            if (clean_reason and clean_reason != d.get("lock_reason")) or (clean_machine and clean_machine != d.get("lock_machine")):
                db.update("documents", doc_id, {
                    "lock_reason": clean_reason or d.get("lock_reason") or "",
                    "lock_machine": clean_machine or d.get("lock_machine") or "",
                    "updated_at": db.now(),
                })
            return doc_or_404(doc_id)
        if d["checked_out_by"]:
            who = db.scalar("SELECT full_name FROM users WHERE id = ?", (d["checked_out_by"],))
            raise conflict(f"Already checked out by {who}.", "checked_out_by_other")
        if d["state"] in LIVE_STATES:
            raise conflict(f"Revision {d['revision']} is released and locked. Use Revise to start revision "
                           f"{next_revision(d['revision'])}.", "released_locked")
        if d["state"] == "in_review":
            raise conflict("This file is waiting for review. Ask the reviewer to send it back to In work first.",
                           "in_review")
        if d["state"] == "obsolete":
            raise conflict("Obsolete files cannot be changed.", "obsolete")
        db.update("documents", doc_id, {
            "checked_out_by": user["id"], "checked_out_at": db.now(),
            "lock_reason": clean_reason, "lock_machine": clean_machine, "updated_at": db.now(),
        })
        detail = d["filename"]
        if clean_machine or clean_reason:
            detail += f" ({clean_machine or 'web'}{': ' + clean_reason if clean_reason else ''})"
        db.audit(user["id"], "checkout", "document", doc_id, detail)
    return doc_or_404(doc_id)


def undo_checkout(user: dict, doc_id: int, is_admin: bool = False, force: bool = False,
                  keep_local_backup: bool = True, reason: str = "") -> dict:
    displaced = None
    filename = ""
    with db.tx():
        d = doc_or_404(doc_id)
        if not d["checked_out_by"]:
            return d
        other = d["checked_out_by"] != user["id"]
        can_force = is_admin or is_subsystem_lead(user, d["folder_id"])
        if other and not can_force:
            raise forbidden("Only the person who checked it out, a subsystem lead, or an admin can undo the check-out.")
        displaced = d["checked_out_by"] if other else None
        filename = d["filename"]
        displaced_machine = (d.get("lock_machine") or "").strip()[:120]
        db.update("documents", doc_id, {
            "checked_out_by": None, "checked_out_at": None,
            "lock_reason": "", "lock_machine": "", "updated_at": db.now(),
        })
        clean_reason = (reason or "").strip()[:300]
        if displaced:
            if keep_local_backup:
                rows = db.rows("SELECT id FROM workspace_cache WHERE user_id = ? AND document_id = ?", (displaced, doc_id))
                if rows:
                    for row in rows:
                        db.update("workspace_cache", row["id"], {"backup_pending": 1, "updated_at": db.now()})
                else:
                    ver_id = db.scalar("SELECT id FROM versions WHERE document_id = ? AND version = ?",
                                       (doc_id, d["latest_version"]))
                    _upsert_local_cache(displaced, doc_id, displaced_machine, ver_id, d["latest_version"],
                                        backup_pending=1)
            who_prev = db.scalar("SELECT full_name FROM users WHERE id = ?", (displaced,)) or f"user #{displaced}"
            note = f"{filename} (from {who_prev}; backup={'keep' if keep_local_backup else 'discard'}"
            if clean_reason:
                note += f"; reason: {clean_reason}"
            note += ")"
            db.audit(user["id"], "force_undo_checkout", "document", doc_id, note)
        else:
            db.audit(user["id"], "undo_checkout", "document", doc_id, filename)
    if displaced:
        actor = user.get("full_name") or user.get("username") or "Lead/Admin"
        backup_msg = ("Your local copy will be kept as a backup file rather than deleted."
                      if keep_local_backup else "Your check-out lock was removed.")
        title = f"{actor} force-unlocked {filename}. {backup_msg}"
        if reason:
            title = f"{actor} force-unlocked {filename} ({reason.strip()[:120]}). {backup_msg}"
        from . import notifications, notify_outbox
        from .addins import registry
        notifications.notify(displaced, "lock", title, f"#/doc/{doc_id}", actor_id=user["id"])
        try:
            notify_outbox.enqueue([displaced], f"Force-unlocked: {filename}", title, f"#/doc/{doc_id}",
                                  "general", in_app=False)
        except Exception:
            pass
        registry.emit("file.force_unlocked", {
            "document_id": doc_id, "filename": filename, "displaced_user_id": displaced,
            "user_id": user["id"], "keep_local_backup": bool(keep_local_backup), "reason": reason or "",
        })
    return doc_or_404(doc_id)


ALLOWED = {
    ("in_work", "prototyping"): "engineer",
    ("prototyping", "in_work"): "engineer",
    ("prototyping", "in_review"): "engineer",
    ("prototyping", "released"): "engineer",
    ("in_work", "in_review"): "engineer",
    ("in_review", "in_work"): "engineer",   # submitter can pull back; approvers reject
    ("in_review", "released"): "engineer",
    ("in_work", "released"): "engineer",
    ("released", "spares_only"): "approver",
    ("released", "obsolete"): "approver",
    ("spares_only", "obsolete"): "approver",
}


def set_state(user: dict, doc_id: int, to: str, comment: str = "", co_id: int | None = None,
              via_change: bool = False, reason: str = "", replacement: str = "",
              continue_working: bool = False, part_number: str = "", description: str | None = None,
              material: str = "") -> dict:
    """Move a file to another lifecycle state after the checks of release_rules. ``via_change`` is set when a change
    order (or another recorded decision) does it; ``reason`` accepts a self-approval where settings allow it;
    ``replacement`` names the part that replaces one made spares only; ``continue_working`` immediately branches the
    next revision In work after releasing; optional ``part_number`` / ``description`` assign and link the Item Master
    when promoting from draft."""
    from . import release_rules as rules
    from .web import ROLE_LEVEL
    if to not in STATES:
        raise bad("Unknown state")
    released_doc = None
    with db.tx():
        d = doc_or_404(doc_id)
        frm = d["state"]
        if frm == to:
            return d
        need = ALLOWED.get((frm, to))
        if not need:
            raise conflict(f"Cannot move from {STATE_LABEL[frm]} to {STATE_LABEL[to]}.", "bad_transition")
        if ROLE_LEVEL[user["role"]] < ROLE_LEVEL[need]:
            raise forbidden(f"Moving to {STATE_LABEL[to]} needs the {need} role.")
        mode = folder_workflow_mode(d["folder_id"])
        if to == "released":
            if user.get("kind") == "service":
                raise forbidden("Releasing requires a person account, not a service account.")
            if mode == "controlled" and not via_change:
                if frm in ("in_work", "prototyping"):
                    raise conflict("Controlled mode requires submitting for review before releasing.",
                                   "review_required")
                if ROLE_LEVEL[user["role"]] < ROLE_LEVEL["approver"] and not is_subsystem_lead(user, d["folder_id"]):
                    raise forbidden("Controlled mode requires an approver or subsystem lead to release.")
        if d["checked_out_by"]:
            raise conflict("Check the file in before changing its state.", "checked_out")
        if to == "released" and not via_change and mode == "controlled" and db.get_setting("require_eco_for_release"):
            raise conflict("Your settings require a change order to release files.", "eco_required")
        if to in ("spares_only", "obsolete") and not via_change and db.get_setting("obsolete_needs_change_order"):
            what = "Spares only" if to == "spares_only" else "Obsolete"
            raise conflict(f"{what} is decided through a change order: add this file to a change order with the "
                           f"action 'make {what.lower()}'.", "eco_required")
        if frm == "in_review" and to == "in_work" and ROLE_LEVEL[user["role"]] < ROLE_LEVEL["approver"] \
                and not is_subsystem_lead(user, d["folder_id"]):
            submitter = db.scalar("SELECT user_id FROM lifecycle_events WHERE document_id = ? AND to_state = 'in_review' "
                                  "ORDER BY id DESC LIMIT 1", (doc_id,))
            if submitter != user["id"]:
                raise forbidden("Only the submitter, subsystem lead, or an approver can send this back to In work.")
        if frm in ("in_work", "prototyping", "in_review") and to in ("in_review", "released") and (
                (part_number or "").strip() or description is not None or (material or "").strip()):
            upd_pn: dict = {}
            new_desc = description.strip() if description is not None else d["description"]
            if description is not None:
                upd_pn["description"] = new_desc
            clean_pn = (part_number or "").strip().upper()
            clean_mat = (material or "").strip()
            if clean_pn:
                upd_pn["part_number"] = clean_pn
                upd_pn["item_id"] = _link_item(clean_pn, new_desc, d["doc_type"], user["id"], clean_mat)
            elif d["item_id"]:
                it_upd = {}
                if description is not None:
                    it_upd["description"] = new_desc
                if clean_mat:
                    it_upd["material"] = clean_mat
                if it_upd:
                    it_upd["updated_at"] = db.now()
                    db.update("items", d["item_id"], it_upd)
            if upd_pn:
                upd_pn["updated_at"] = db.now()
                db.update("documents", doc_id, upd_pn)
                d = doc_or_404(doc_id)
        if to in ("in_review", "released") and not via_change:
            rules.refuse(rules.review_problems(d, co_id), "Not ready for review yet")
        if to == "released" and not via_change and db.get_setting("block_release_on_blocker_pins"):
            from . import pins
            open_blockers = pins.open_blocker_pins(doc_id)
            if open_blockers:
                rules.refuse(
                    [f"Resolve {len(open_blockers)} open blocker review pin(s) first (latest: #{open_blockers[0]['id']} {open_blockers[0]['body'][:80]})."],
                    "Open blocker review pins",
                )
        if to == "released" and not via_change and mode == "controlled":
            rules.refuse(rules.release_problems(user, d, reason), "Not released")
        replaced_by = None
        if to == "spares_only":
            problems, replaced_by = rules.spares_only_problems(d, replacement)
            rules.refuse(problems, "Not made spares only")
        if to == "obsolete":
            rules.refuse(rules.obsolete_problems(d), "Not made obsolete")
        if reason.strip():
            db.audit(user["id"], "state_reason", "document", doc_id,
                     f"{d['filename']} rev {d['revision']} to {to}: {reason.strip()[:500]}")
        db.update("documents", doc_id, {"state": to, "updated_at": db.now()})
        _event(d, to, user["id"], comment, co_id, from_state=frm)
        db.audit(user["id"], f"state_{to}", "document", doc_id, f"{d['filename']} rev {d['revision']}")
        if to == "released":
            released_doc = d
            _sync_item_on_release(d)
            from .diff import snapshots
            snapshots.on_release(d)   # item properties as released, for the measured change list
        if to == "spares_only" and d["item_id"]:
            db.update("items", d["item_id"], {"state": "spares_only", "replaced_by_item_id": replaced_by,
                                              "updated_at": db.now()})
        if to == "obsolete" and d["item_id"]:
            others = db.scalar("SELECT COUNT(*) FROM documents WHERE item_id = ? AND deleted = 0 AND state != 'obsolete' "
                               "AND id != ?", (d["item_id"], doc_id))
            if not others:
                db.update("items", d["item_id"], {"state": "obsolete", "updated_at": db.now()})
    if to in ("in_review", "released"):
        from . import publish
        publish.enqueue_for_transition(user, doc_or_404(doc_id), to)
    if released_doc and released_doc["item_id"]:
        from .addins import registry
        it = db.one("SELECT item_uuid, make_or_buy, make_buy FROM items WHERE id = ?", (released_doc["item_id"],)) or {}
        hw = db.scalar(
            "SELECT hardware_status FROM bom_lines WHERE child_item_id = ? AND hardware_status != 'unset' "
            "ORDER BY id DESC LIMIT 1",
            (released_doc["item_id"],),
        ) or "unset"
        registry.emit("revision.released", {
            "document_id": doc_id,
            "item_id": released_doc["item_id"],
            "item_uuid": it.get("item_uuid") or "",
            "filename": released_doc["filename"],
            "revision": released_doc["revision"],
            "part_number": released_doc.get("part_number"),
            "make_or_buy": it.get("make_or_buy") or it.get("make_buy") or "",
            "hardware_status": hw,
            "user_id": user["id"],
        })
    if released_doc:
        from . import outputs
        outputs.on_release(doc_id, user)      # stamped PDF and release sheet; never undoes the release
        from . import transmittals
        transmittals.on_release(doc_id)        # tell senders of open transmittals that carry an older revision
        if continue_working:
            revise(user, doc_id, comment or f"Continued work after releasing Rev {released_doc['revision']}", co_id)
    if to in ("obsolete", "spares_only"):
        from .addins import registry
        registry.emit("revision.obsoleted", {"document_id": doc_id, "item_id": d["item_id"], "state": to,
                                             "filename": d["filename"], "revision": d["revision"],
                                             "part_number": d.get("part_number"), "user_id": user["id"]})
    return doc_or_404(doc_id)


def _sync_item_on_release(d: dict) -> None:
    if not d["item_id"]:
        return
    item = db.one("SELECT * FROM items WHERE id = ?", (d["item_id"],))
    if not item:
        return
    has_model = db.scalar("SELECT COUNT(*) FROM documents WHERE item_id = ? AND deleted = 0 AND doc_type IN "
                          "('part','assembly','model')", (d["item_id"],))
    if d["doc_type"] in MODEL_TYPES or not has_model:
        db.update("items", item["id"], {"revision": d["revision"], "state": "released", "updated_at": db.now()})
        bom = db.one("SELECT * FROM boms WHERE item_id = ? AND revision = ?", (item["id"], d["revision"]))
        if bom and bom["state"] != "released":
            db.update("boms", bom["id"], {"state": "released", "updated_at": db.now(), "released_at": db.now()})


def revise(user: dict, doc_id: int, comment: str = "", co_id: int | None = None, _with_siblings: bool = True) -> dict:
    """Start the next revision of a released file. Its part's other released files at the same revision (the model
    and its drawing) are revised with it, so they always carry the same revision."""
    with db.tx():
        d = doc_or_404(doc_id)
        if d["state"] != "released":
            raise conflict("Only released files can be revised. This one is still "
                           f"{STATE_LABEL[d['state']].lower()} and can be edited directly.", "not_released")
        new_rev = next_revision(d["revision"])
        db.update("documents", doc_id, {"revision": new_rev, "state": "in_work", "updated_at": db.now()})
        _event(d, "in_work", user["id"], comment or f"Revised from {d['revision']}", co_id, from_state="released",
               revision=new_rev)
        db.audit(user["id"], "revise", "document", doc_id, f"{d['filename']} {d['revision']} -> {new_rev}")
        # carry the BOM forward so engineers edit rather than rebuild it
        if d["item_id"] and d["doc_type"] == "assembly":
            old = db.one("SELECT * FROM boms WHERE item_id = ? AND revision = ?", (d["item_id"], d["revision"]))
            exists = db.scalar("SELECT id FROM boms WHERE item_id = ? AND revision = ?", (d["item_id"], new_rev))
            if old and not exists:
                now = db.now()
                nb = db.insert("boms", {"item_id": d["item_id"], "revision": new_rev, "source": old["source"],
                                        "state": "draft", "note": f"Copied from revision {d['revision']}",
                                        "created_by": user["id"], "created_at": now, "updated_at": now})
                db.execute("INSERT INTO bom_lines (bom_id, line_no, child_item_id, qty, uom, find_number, note) "
                           "SELECT ?, line_no, child_item_id, qty, uom, find_number, note FROM bom_lines WHERE bom_id = ?",
                           (nb, old["id"]))
        if _with_siblings and d["item_id"]:
            for sib in db.rows("SELECT id FROM documents WHERE item_id = ? AND id != ? AND deleted = 0 AND state = "
                               "'released' AND revision = ?", (d["item_id"], doc_id, d["revision"])):
                revise(user, sib["id"], f"Revised with {d['filename']}", co_id, _with_siblings=False)
    return doc_or_404(doc_id)


def delete(user: dict, doc_id: int, is_approver: bool) -> None:
    with db.tx():
        d = doc_or_404(doc_id)
        _require_library_write(user, d["folder_id"])
        ever_released = db.scalar("SELECT COUNT(*) FROM lifecycle_events WHERE document_id = ? AND to_state = 'released'",
                                  (doc_id,))
        if ever_released:
            raise conflict("This file has been released before, so it can't be deleted. Make it obsolete instead.",
                           "was_released")
        if d["checked_out_by"] and d["checked_out_by"] != user["id"]:
            raise conflict("Someone else has this file checked out.", "checked_out_by_other")
        if d["created_by"] != user["id"] and not is_approver:
            raise forbidden("Only the creator or an approver can delete this file.")
        from .filesafety import to_bin
        to_bin(user["id"], d)
        db.audit(user["id"], "delete", "document", doc_id, d["filename"])


# ------------------------------------------------------------ local cache --

def _upsert_local_cache(user_id: int, doc_id: int, machine_name: str, file_version_id: int | None,
                        local_version: int, local_path: str = "", backup_pending: int | None = None) -> int:
    machine = (machine_name or "").strip()[:120]
    path_clean = (local_path or "").strip()[:500]
    now = db.now()
    existing = db.one("SELECT * FROM workspace_cache WHERE user_id = ? AND document_id = ? AND machine_name = ?",
                      (user_id, doc_id, machine))
    if existing:
        upd = {
            "file_version_id": file_version_id if file_version_id is not None else existing["file_version_id"],
            "local_version": int(local_version or existing["local_version"]),
            "updated_at": now,
        }
        if path_clean:
            upd["local_path"] = path_clean
        if backup_pending is not None:
            upd["backup_pending"] = 1 if backup_pending else 0
        db.update("workspace_cache", existing["id"], upd)
        return existing["id"]
    return db.insert("workspace_cache", {
        "user_id": user_id, "document_id": doc_id, "machine_name": machine,
        "file_version_id": file_version_id, "local_version": int(local_version or 0),
        "local_path": path_clean, "backup_pending": 1 if backup_pending else 0, "updated_at": now,
    })


def record_local_version(user_id: int, doc_id: int, *, file_version_id: int | None = None,
                         version: int | None = None, machine_name: str = "",
                         local_path: str = "", backup_pending: int | None = 0) -> dict | None:
    d = doc_or_404(doc_id)
    ver = None
    if file_version_id:
        ver = db.one("SELECT id, version FROM versions WHERE document_id = ? AND id = ?",
                     (doc_id, int(file_version_id)))
    elif version:
        ver = db.one("SELECT id, version FROM versions WHERE document_id = ? AND version = ?",
                     (doc_id, int(version)))
    else:
        ver = db.one("SELECT id, version FROM versions WHERE document_id = ? AND version = ?",
                     (doc_id, d["latest_version"]))
    if not ver:
        raise not_found("Version not found")
    with db.tx():
        _upsert_local_cache(user_id, doc_id, machine_name, ver["id"], ver["version"], local_path, backup_pending)
    return local_cache_for(user_id, d, machine_name)


def local_cache_for(user_id: int, d: dict, machine_name: str = "") -> dict | None:
    machine = (machine_name or "").strip()[:120]
    row = None
    if machine:
        row = db.one("SELECT * FROM workspace_cache WHERE user_id = ? AND document_id = ? AND machine_name = ?",
                     (user_id, d["id"], machine))
    if not row:
        row = db.one("SELECT * FROM workspace_cache WHERE user_id = ? AND document_id = ? "
                     "ORDER BY updated_at DESC, id DESC LIMIT 1", (user_id, d["id"]))
    if not row:
        return None
    server_vid = db.scalar("SELECT id FROM versions WHERE document_id = ? AND version = ?",
                           (d["id"], d["latest_version"]))
    lv = int(row["local_version"] or 0)
    sv = int(d["latest_version"] or 0)
    stale = bool(lv and sv and lv != sv)
    return {
        "file_version_id": row["file_version_id"],
        "local_version": lv,
        "server_version_id": server_vid,
        "server_version": sv,
        "machine_name": row["machine_name"] or "",
        "local_path": row["local_path"] or "",
        "stale": stale,
        "stale_label": f"Stale Local File (Local: v{lv} | Server: v{sv})" if stale else "",
        "backup_pending": bool(row["backup_pending"]),
        "updated_at": row["updated_at"],
    }


def local_caches_for(user_id: int, docs: list[dict], machine_name: str = "") -> dict[int, dict]:
    if not docs:
        return {}
    by_id = {int(d["id"]): d for d in docs}
    placeholders = ", ".join("?" for _ in by_id)
    machine = (machine_name or "").strip()[:120]
    rows = db.rows(
        f"SELECT * FROM workspace_cache WHERE user_id = ? AND document_id IN ({placeholders}) "
        "ORDER BY updated_at DESC, id DESC",
        [user_id, *by_id.keys()],
    )
    picked: dict[int, dict] = {}
    for row in rows:
        did = int(row["document_id"])
        if did not in picked:
            picked[did] = row
        elif machine and (row["machine_name"] or "") == machine and (picked[did]["machine_name"] or "") != machine:
            picked[did] = row
    out: dict[int, dict] = {}
    for did, row in picked.items():
        d = by_id[did]
        lv = int(row["local_version"] or 0)
        sv = int(d.get("latest_version") or d.get("version") or 0)
        stale = bool(lv and sv and lv != sv)
        out[did] = {
            "file_version_id": row["file_version_id"],
            "local_version": lv,
            "server_version": sv,
            "machine_name": row["machine_name"] or "",
            "local_path": row["local_path"] or "",
            "stale": stale,
            "stale_label": f"Stale Local File (Local: v{lv} | Server: v{sv})" if stale else "",
            "backup_pending": bool(row["backup_pending"]),
            "updated_at": row["updated_at"],
        }
    return out


# ------------------------------------------------------------ serialise --

def doc_summary(d: dict, users: dict | None = None) -> dict:
    users = users if users is not None else {}
    rel_rev = db.scalar("SELECT revision FROM lifecycle_events WHERE document_id = ? AND to_state = 'released' "
                        "ORDER BY id DESC LIMIT 1", (d["id"],))
    co_name = users.get(d["checked_out_by"]) if d["checked_out_by"] else None
    item_uuid = (db.scalar("SELECT item_uuid FROM items WHERE id = ?", (d["item_id"],)) or "") if d.get("item_id") else ""
    out = {
        "id": d["id"], "file_uuid": d.get("file_uuid") or "", "folder_id": d["folder_id"],
        "filename": d["filename"], "ext": d["ext"],
        "doc_type": d["doc_type"], "item_id": d["item_id"], "item_uuid": item_uuid,
        "part_number": d["part_number"],
        "description": d["description"], "revision": d["revision"], "state": d["state"],
        "state_label": STATE_LABEL.get(d["state"], d["state"]),
        "workflow_mode": folder_workflow_mode(d["folder_id"]),
        "released_revision": rel_rev,
        "checked_out_by": d["checked_out_by"], "checked_out_at": d["checked_out_at"],
        "checked_out_name": co_name,
        "locked_by": d["checked_out_by"], "locked_by_name": co_name,
        "locked_at": d["checked_out_at"],
        "lock_reason": d.get("lock_reason") or "",
        "machine_name": d.get("lock_machine") or "",
        "version": d["latest_version"], "updated_at": d["updated_at"], "created_at": d["created_at"],
        "created_by": d["created_by"],
        "created_by_name": users.get(d["created_by"]) if d.get("created_by") else None,
        "type_label": cadproc.CAD_LABEL.get(d["ext"], d["ext"].upper() + " file" if d["ext"] else "File"),
    }
    try:
        ref_rows = db.rows(
            "SELECT DISTINCT d2.filename FROM file_references fr "
            "JOIN versions v1 ON (v1.id = fr.parent_file_version_id OR v1.id = fr.child_file_version_id) "
            "JOIN versions v2 ON v2.id = CASE WHEN fr.parent_file_version_id = v1.id THEN fr.child_file_version_id ELSE fr.parent_file_version_id END "
            "JOIN documents d2 ON d2.id = v2.document_id "
            "WHERE v1.document_id = ? AND d2.deleted = 0 AND d2.id != ? LIMIT 12",
            (d["id"], d["id"]),
        )
        ref_names = [r["filename"] for r in ref_rows]
    except Exception:
        ref_names = []
    out["ref_count"] = len(ref_names)
    out["ref_preview"] = ref_names[:4]
    return out


def user_names() -> dict:
    return {r["id"]: r["full_name"] for r in db.rows("SELECT id, full_name FROM users")}
