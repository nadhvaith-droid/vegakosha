# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lightweight Copy-on-Write Sandboxes (create, iterate without locking trunk, promote to trunk, archive)."""
from __future__ import annotations

import io
from typing import Any

from . import access, db, lifecycle, references, store
from .web import bad, conflict, forbidden, not_found


def sandbox_or_404(sandbox_id: int) -> dict:
    sb = db.one(
        "SELECT s.*, u.full_name AS owner_name, f.name AS folder_name "
        "FROM sandboxes s JOIN users u ON u.id = s.owner_id "
        "LEFT JOIN folders f ON f.id = s.source_folder_id WHERE s.id = ?",
        (sandbox_id,),
    )
    if not sb:
        raise not_found("Sandbox not found")
    return sb


def _collect_subtree_docs(folder_id: int) -> list[dict]:
    sc = access.scope()
    queue = [int(folder_id)]
    seen_f: set[int] = set()
    docs: list[dict] = []
    while queue:
        fid = queue.pop(0)
        if fid in seen_f:
            continue
        seen_f.add(fid)
        for d in db.rows("SELECT * FROM documents WHERE folder_id = ? AND deleted = 0 ORDER BY id", (fid,)):
            if sc.can_see_document(d):
                docs.append(d)
        for sub in db.rows("SELECT id FROM folders WHERE parent_id = ? ORDER BY id", (fid,)):
            queue.append(int(sub["id"]))
    return docs


def _collect_assembly_docs(root_doc_id: int) -> list[dict]:
    tree = references.contains_tree(root_doc_id)
    doc_ids: list[int] = [int(root_doc_id)]

    def walk(nodes: list[dict]) -> None:
        for n in nodes:
            did = int(n["document_id"])
            if did not in doc_ids:
                doc_ids.append(did)
            if n.get("children"):
                walk(n["children"])

    walk(tree.get("children") or [])
    return [lifecycle.doc_or_404(did) for did in doc_ids]


def create_sandbox(user: dict, name: str, source_folder_id: int | None = None,
                   document_ids: list[int] | None = None, root_document_id: int | None = None) -> dict:
    clean_name = " ".join(str(name or "").split())[:120]
    if not clean_name:
        raise bad("Sandbox name is required.")
    docs: list[dict] = []
    if root_document_id:
        docs = _collect_assembly_docs(int(root_document_id))
        if source_folder_id is None and docs:
            source_folder_id = docs[0]["folder_id"]
    elif document_ids:
        seen: set[int] = set()
        for did in document_ids:
            if int(did) not in seen:
                seen.add(int(did))
                docs.append(lifecycle.doc_or_404(int(did)))
    elif source_folder_id:
        lifecycle.folder_or_404(int(source_folder_id))
        docs = _collect_subtree_docs(int(source_folder_id))
    else:
        raise bad("Specify source_folder_id, root_document_id, or document_ids.")

    if not docs:
        raise bad("No files found in the selected folder/assembly to seed the sandbox.")

    now = db.now()
    with db.tx():
        sid = db.insert("sandboxes", {
            "name": clean_name,
            "source_folder_id": int(source_folder_id) if source_folder_id else None,
            "owner_id": user["id"],
            "status": "active",
            "created_at": now,
            "updated_at": now,
        })
        for d in docs:
            ver = db.one("SELECT id, version, blob_sha, size FROM versions WHERE document_id = ? AND version = ?",
                         (d["id"], d["latest_version"]))
            if not ver:
                continue
            db.insert("sandbox_files", {
                "sandbox_id": sid,
                "source_document_id": d["id"],
                "base_version_id": ver["id"],
                "base_version": ver["version"],
                "filename": d["filename"],
                "ext": d["ext"],
                "blob_sha": ver["blob_sha"],
                "size": ver["size"],
                "comment": "",
                "dirty": 0,
                "updated_at": now,
            })
        db.audit(user["id"], "sandbox_create", "sandbox", sid, f"{clean_name} ({len(docs)} files)")
    return get_sandbox(sid)


def list_sandboxes(user: dict, source_folder_id: int | None = None, status: str = "active") -> list[dict]:
    sql = (
        "SELECT s.*, u.full_name AS owner_name, f.name AS folder_name, "
        "(SELECT COUNT(*) FROM sandbox_files sf WHERE sf.sandbox_id = s.id) AS total_files, "
        "(SELECT COUNT(*) FROM sandbox_files sf WHERE sf.sandbox_id = s.id AND sf.dirty = 1) AS dirty_files "
        "FROM sandboxes s JOIN users u ON u.id = s.owner_id "
        "LEFT JOIN folders f ON f.id = s.source_folder_id WHERE 1 = 1"
    )
    args: list[Any] = []
    if user.get("role") != "admin":
        sql += " AND s.owner_id = ?"
        args.append(user["id"])
    if source_folder_id is not None:
        sql += " AND s.source_folder_id = ?"
        args.append(int(source_folder_id))
    if status and status != "all":
        sql += " AND s.status = ?"
        args.append(status.strip().lower())
    sql += " ORDER BY s.id DESC"
    return db.rows(sql, tuple(args))


def get_sandbox(sandbox_id: int) -> dict:
    sb = dict(sandbox_or_404(sandbox_id))
    rows = db.rows(
        "SELECT sf.*, d.latest_version AS trunk_version, d.state AS trunk_state, d.revision AS trunk_revision, "
        "d.checked_out_by AS trunk_checked_out_by, u.full_name AS trunk_checked_out_name "
        "FROM sandbox_files sf "
        "JOIN documents d ON d.id = sf.source_document_id "
        "LEFT JOIN users u ON u.id = d.checked_out_by "
        "WHERE sf.sandbox_id = ? AND d.deleted = 0 ORDER BY sf.filename COLLATE NOCASE",
        (sandbox_id,),
    )
    for r in rows:
        r["trunk_moved"] = int(r["trunk_version"]) != int(r["base_version"])
    sb["files"] = rows
    sb["dirty_files"] = sum(1 for r in rows if r["dirty"])
    sb["total_files"] = len(rows)
    return sb


def _require_active_owner(user: dict, sb: dict) -> None:
    if sb["owner_id"] != user["id"] and user.get("role") != "admin":
        raise forbidden("Only the sandbox owner or an admin can modify this sandbox.")
    if sb["status"] != "active":
        raise conflict(f"Sandbox is already {sb['status']}.", "sandbox_closed")


def checkin_sandbox_file(user: dict, sandbox_id: int, sf_id: int, data: bytes, comment: str = "") -> dict:
    sb = sandbox_or_404(sandbox_id)
    _require_active_owner(user, sb)
    sf = db.one("SELECT * FROM sandbox_files WHERE id = ? AND sandbox_id = ?", (sf_id, sandbox_id))
    if not sf:
        raise not_found("Sandbox file not found")
    if not data:
        raise bad("Empty file payload.")
    sha, size = store.put_bytes(data)
    now = db.now()
    db.update("sandbox_files", sf_id, {
        "blob_sha": sha,
        "size": size,
        "comment": (comment or "").strip()[:500],
        "dirty": 1,
        "updated_at": now,
    })
    db.update("sandboxes", sandbox_id, {"updated_at": now})
    return get_sandbox(sandbox_id)


def promote_to_trunk(user: dict, sandbox_id: int, comment: str = "") -> dict:
    sb = sandbox_or_404(sandbox_id)
    _require_active_owner(user, sb)
    dirty_rows = db.rows(
        "SELECT * FROM sandbox_files WHERE sandbox_id = ? AND dirty = 1 ORDER BY id",
        (sandbox_id,),
    )
    if not dirty_rows:
        raise bad("No modified files in this sandbox to promote to trunk.")

    # Pre-validate trunk locks & states before applying check-ins so partial promotion is avoided
    for sf in dirty_rows:
        d = lifecycle.doc_or_404(sf["source_document_id"])
        if d["checked_out_by"] and d["checked_out_by"] != user["id"]:
            who = db.scalar("SELECT full_name FROM users WHERE id = ?", (d["checked_out_by"],)) or "someone else"
            raise conflict(f"Cannot promote {d['filename']}: trunk file is checked out by {who}.", "checked_out_by_other")
        if d["state"] != "in_work":
            raise conflict(
                f"Cannot promote {d['filename']}: trunk is {lifecycle.STATE_LABEL.get(d['state'], d['state'])}. "
                "Revise trunk to In work first.",
                "not_in_work",
            )

    promoted: list[dict] = []
    for sf in dirty_rows:
        d = lifecycle.doc_or_404(sf["source_document_id"])
        if not d["checked_out_by"]:
            lifecycle.checkout(user, d["id"], reason=f"Promoting sandbox: {sb['name']}")
        raw = store.read_bytes(sf["blob_sha"])
        msg = sf["comment"] or comment or f"Promoted from sandbox '{sb['name']}'"
        updated = lifecycle.checkin(
            user, d["folder_id"], d["filename"], io.BytesIO(raw), msg,
            keep_checked_out=False, props={}, document_id=d["id"],
        )
        promoted.append({"document_id": updated["id"], "filename": updated["filename"], "version": updated["latest_version"]})

    now = db.now()
    db.update("sandboxes", sandbox_id, {"status": "promoted", "promoted_at": now, "updated_at": now})
    db.audit(user["id"], "sandbox_promote", "sandbox", sandbox_id, f"{sb['name']} ({len(promoted)} file(s))")
    out = get_sandbox(sandbox_id)
    out["promoted_documents"] = promoted
    return out


def archive_sandbox(user: dict, sandbox_id: int) -> dict:
    sb = sandbox_or_404(sandbox_id)
    _require_active_owner(user, sb)
    now = db.now()
    db.update("sandboxes", sandbox_id, {"status": "archived", "archived_at": now, "updated_at": now})
    db.audit(user["id"], "sandbox_archive", "sandbox", sandbox_id, sb["name"])
    return get_sandbox(sandbox_id)
