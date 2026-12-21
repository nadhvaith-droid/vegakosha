# SPDX-License-Identifier: AGPL-3.0-or-later
"""Versioned CAD/ECAD file_references graph, recursive Contains / Where Used, copy-tree & safe-rename manifests."""
from __future__ import annotations

import json
import os
import uuid
from typing import Any

from . import access, boms, db, lifecycle
from .web import ROLE_LEVEL, bad, conflict, forbidden, not_found

REF_TYPES = ("cad_assembly", "cad_drawing", "derived_export", "ecad_sheet", "ecad_pcb_link")


def _clean_ref_type(rt: str) -> str:
    val = (rt or "").strip().lower()
    if val not in REF_TYPES:
        raise bad(f"Unknown ref_type '{rt}'. Allowed: {', '.join(REF_TYPES)}.")
    return val


def add_reference(parent_version_id: int, child_version_id: int, ref_type: str,
                  configuration_name: str = "") -> int | None:
    """Record a typed parent_version -> child_version reference (idempotent, ignores self-references)."""
    rt = _clean_ref_type(ref_type)
    if int(parent_version_id) == int(child_version_id):
        return None
    cfg = " ".join(str(configuration_name or "").split())[:120]
    db.execute(
        "INSERT INTO file_references (parent_file_version_id, child_file_version_id, ref_type, "
        "configuration_name, created_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (parent_file_version_id, child_file_version_id, ref_type, configuration_name) DO NOTHING",
        (int(parent_version_id), int(child_version_id), rt, cfg, db.now()),
    )
    return db.scalar(
        "SELECT id FROM file_references WHERE parent_file_version_id = ? AND child_file_version_id = ? "
        "AND ref_type = ? AND configuration_name = ?",
        (int(parent_version_id), int(child_version_id), rt, cfg),
    )


def _basename(path_or_name: str) -> str:
    raw = str(path_or_name or "").strip().replace("\\", "/")
    return os.path.basename(raw).strip()


def _resolve_child_doc(spec: Any, folder_id: int | None) -> dict | None:
    if isinstance(spec, dict):
        if spec.get("child_document_id"):
            d = db.one("SELECT * FROM documents WHERE id = ? AND deleted = 0", (int(spec["child_document_id"]),))
            if d:
                return d
        if spec.get("child_file_uuid"):
            d = db.one("SELECT * FROM documents WHERE file_uuid = ? AND deleted = 0",
                       (str(spec["child_file_uuid"]).strip(),))
            if d:
                return d
        name = _basename(spec.get("filename") or spec.get("file") or "")
        pn = str(spec.get("part_number") or "").strip().upper()
    else:
        name = _basename(str(spec or ""))
        pn = ""

    if name:
        if folder_id:
            d = db.one("SELECT * FROM documents WHERE folder_id = ? AND filename = ? COLLATE NOCASE AND deleted = 0",
                       (folder_id, name))
            if d:
                return d
        d = db.one("SELECT * FROM documents WHERE filename = ? COLLATE NOCASE AND deleted = 0 "
                   "ORDER BY updated_at DESC LIMIT 1", (name,))
        if d:
            return d
    if pn:
        d = db.one("SELECT * FROM documents WHERE part_number = ? COLLATE NOCASE AND deleted = 0 "
                   "ORDER BY updated_at DESC LIMIT 1", (pn,))
        if d:
            return d
    return None


def sync_from_checkin(doc: dict, version_id: int, meta: dict | None = None,
                      explicit_refs: list[dict] | None = None) -> int:
    """Resolve and persist file_references edges for a newly checked-in file version."""
    meta = meta or {}
    folder_id = doc.get("folder_id")
    candidates: list[tuple[Any, str, str]] = []

    for r in explicit_refs or []:
        if isinstance(r, dict):
            candidates.append((r, r.get("ref_type") or "cad_assembly",
                               r.get("configuration_name") or r.get("configuration") or ""))

    for comp in meta.get("structure") or []:
        if isinstance(comp, dict) and not comp.get("virtual"):
            candidates.append((comp, "cad_assembly", comp.get("configuration") or comp.get("configuration_name") or ""))

    default_meta_type = "cad_drawing" if str(doc.get("ext") or "").lower() == "slddrw" else "cad_assembly"
    for ref in meta.get("references") or []:
        if isinstance(ref, dict):
            candidates.append((ref, ref.get("ref_type") or default_meta_type,
                               ref.get("configuration_name") or ref.get("configuration") or ""))
        else:
            candidates.append((str(ref), default_meta_type, ""))

    added = 0
    seen: set[tuple[int, str, str]] = set()
    ext = str(doc.get("ext") or "").lower()
    for spec, rt, cfg in candidates:
        if rt not in REF_TYPES:
            continue
        child = _resolve_child_doc(spec, folder_id)
        if (not child or child["id"] == doc["id"]) and rt == "ecad_pcb_link" and folder_id:
            sibs = db.rows(
                "SELECT * FROM documents WHERE folder_id = ? AND ext = 'kicad_sch' AND deleted = 0 ORDER BY updated_at DESC",
                (folder_id,),
            )
            if len(sibs) == 1:
                child = sibs[0]
        if not child or child["id"] == doc["id"]:
            continue
        child_ver_id = db.scalar("SELECT id FROM versions WHERE document_id = ? AND version = ?",
                                 (child["id"], child["latest_version"]))
        if not child_ver_id:
            child_ver_id = db.scalar("SELECT id FROM versions WHERE document_id = ? ORDER BY version DESC LIMIT 1",
                                     (child["id"],))
        if not child_ver_id:
            continue
        key = (int(child_ver_id), rt, (cfg or "").strip()[:120])
        if key in seen:
            continue
        seen.add(key)
        if add_reference(version_id, int(child_ver_id), rt, cfg):
            added += 1

    # Reverse-link initial v1 KiCad schematic to sibling PCB only if that PCB doesn't have a link yet
    if ext == "kicad_sch" and folder_id and int(doc.get("latest_version") or 1) == 1:
        stem = os.path.splitext(doc.get("filename") or "")[0].lower()
        pcbs = db.rows(
            "SELECT * FROM documents WHERE folder_id = ? AND ext = 'kicad_pcb' AND deleted = 0",
            (folder_id,),
        )
        matched_pcbs = [p for p in pcbs if os.path.splitext(p["filename"])[0].lower() == stem]
        if not matched_pcbs and len(pcbs) == 1:
            matched_pcbs = pcbs
        for pcb in matched_pcbs:
            pver_id = db.scalar("SELECT id FROM versions WHERE document_id = ? AND version = ?",
                                (pcb["id"], pcb["latest_version"]))
            has_link = db.scalar(
                "SELECT COUNT(*) FROM file_references WHERE parent_file_version_id = ? AND ref_type = 'ecad_pcb_link'",
                (pver_id,),
            ) if pver_id else 0
            if pver_id and not has_link and add_reference(int(pver_id), int(version_id), "ecad_pcb_link", ""):
                added += 1
    return added


def _node_summary(doc: dict, ver: dict) -> dict:
    return {
        "document_id": doc["id"],
        "version_id": ver["id"],
        "version": ver["version"],
        "file_uuid": doc.get("file_uuid") or "",
        "filename": doc["filename"],
        "ext": doc["ext"],
        "doc_type": doc["doc_type"],
        "part_number": doc["part_number"],
        "description": doc["description"],
        "revision": ver["revision"],
        "state": doc["state"],
        "folder_id": doc["folder_id"],
    }


def contains_tree(doc_id: int, version: int | None = None, max_depth: int = 12) -> dict:
    """Recursive Contains tree (parent_file_version_id -> child_file_version_id)."""
    root_doc = lifecycle.doc_or_404(doc_id)
    vnum = int(version) if version is not None else int(root_doc["latest_version"])
    root_ver = db.one("SELECT * FROM versions WHERE document_id = ? AND version = ?", (doc_id, vnum))
    if not root_ver:
        raise not_found("Version not found")
    sc = access.scope()

    def walk(ver_id: int, depth: int, stack: set[int]) -> list[dict]:
        if depth > max_depth:
            return []
        rows = db.rows(
            "SELECT fr.id AS ref_id, fr.ref_type, fr.configuration_name, "
            "v.id AS v_id, v.version AS v_num, v.revision AS v_rev, d.* "
            "FROM file_references fr "
            "JOIN versions v ON v.id = fr.child_file_version_id "
            "JOIN documents d ON d.id = v.document_id "
            "WHERE fr.parent_file_version_id = ? AND d.deleted = 0 "
            "ORDER BY fr.id",
            (ver_id,),
        )
        out: list[dict] = []
        for r in rows:
            if not sc.can_see_document(r):
                continue
            cid = r["id"]
            cycle = cid in stack
            node = {
                "document_id": cid,
                "version_id": r["v_id"],
                "version": r["v_num"],
                "file_uuid": r.get("file_uuid") or "",
                "filename": r["filename"],
                "ext": r["ext"],
                "doc_type": r["doc_type"],
                "part_number": r["part_number"],
                "description": r["description"],
                "revision": r["v_rev"],
                "state": r["state"],
                "folder_id": r["folder_id"],
                "ref_type": r["ref_type"],
                "configuration_name": r["configuration_name"],
                "cycle": cycle,
                "children": [] if cycle else walk(r["v_id"], depth + 1, stack | {cid}),
            }
            out.append(node)
        return out

    root = _node_summary(root_doc, root_ver)
    root["children"] = walk(root_ver["id"], 1, {doc_id})
    return root


def where_used_tree(doc_id: int, version: int | None = None, max_depth: int = 12) -> dict:
    """Recursive Where Used tree (child_file_version_id -> parent_file_version_id)."""
    root_doc = lifecycle.doc_or_404(doc_id)
    vnum = int(version) if version is not None else int(root_doc["latest_version"])
    root_ver = db.one("SELECT * FROM versions WHERE document_id = ? AND version = ?", (doc_id, vnum))
    if not root_ver:
        raise not_found("Version not found")
    sc = access.scope()

    def _ver_ids(did: int, specific_vid: int | None = None) -> list[int]:
        if specific_vid is not None:
            return [int(specific_vid)]
        return [r["id"] for r in db.rows("SELECT id FROM versions WHERE document_id = ?", (did,))]

    def walk(target_ver_ids: list[int], depth: int, stack: set[int]) -> list[dict]:
        if depth > max_depth or not target_ver_ids:
            return []
        marks = ",".join("?" * len(target_ver_ids))
        rows = db.rows(
            f"SELECT fr.id AS ref_id, fr.ref_type, fr.configuration_name, "
            f"pv.id AS pv_id, pv.version AS pv_num, pv.revision AS pv_rev, pd.* "
            f"FROM file_references fr "
            f"JOIN versions pv ON pv.id = fr.parent_file_version_id "
            f"JOIN documents pd ON pd.id = pv.document_id "
            f"WHERE fr.child_file_version_id IN ({marks}) AND pd.deleted = 0 "
            f"ORDER BY pd.part_number, pd.filename, pv.version DESC",
            target_ver_ids,
        )
        out: list[dict] = []
        seen_docs: set[tuple[int, str, str]] = set()
        for r in rows:
            if not sc.can_see_document(r):
                continue
            pid = r["id"]
            dedupe = (pid, r["ref_type"], r["configuration_name"])
            if dedupe in seen_docs:
                continue
            seen_docs.add(dedupe)
            cycle = pid in stack
            node = {
                "document_id": pid,
                "version_id": r["pv_id"],
                "version": r["pv_num"],
                "file_uuid": r.get("file_uuid") or "",
                "filename": r["filename"],
                "ext": r["ext"],
                "doc_type": r["doc_type"],
                "part_number": r["part_number"],
                "description": r["description"],
                "revision": r["pv_rev"],
                "state": r["state"],
                "folder_id": r["folder_id"],
                "ref_type": r["ref_type"],
                "configuration_name": r["configuration_name"],
                "cycle": cycle,
                "parents": [] if cycle else walk(_ver_ids(pid), depth + 1, stack | {pid}),
            }
            out.append(node)
        return out

    root = _node_summary(root_doc, root_ver)
    start_ids = _ver_ids(doc_id, root_ver["id"] if version is not None else None)
    root["parents"] = walk(start_ids, 1, {doc_id})
    return root


def _folder_rel(folder_id: int) -> str:
    chain = lifecycle.folder_path(folder_id)
    names = [p["name"] for p in chain]
    if names and names[0] == "Kosha":
        names = names[1:]
    return "/".join(names)


def _next_pn_for_prefix(prefix: str, reserved: set[str]) -> str:
    p = prefix.strip().upper()
    row = db.one("SELECT next_value, width FROM numbering WHERE prefix = ?", (p,))
    n = int(row["next_value"]) if row else 1
    w = int(row["width"]) if row else 3
    while True:
        cand = f"{p}{n:0{w}d}"
        if cand not in reserved and not db.scalar("SELECT 1 FROM items WHERE part_number = ? COLLATE NOCASE", (cand,)):
            reserved.add(cand)
            db.execute("INSERT INTO numbering (prefix, next_value, width) VALUES (?, ?, ?) "
                       "ON CONFLICT (prefix) DO UPDATE SET next_value = excluded.next_value", (p, n + 1, w))
            return cand
        n += 1


def _new_filename(src: dict, old_pn: str, new_pn: str, prefix: str, suffix: str) -> str:
    fn = src["filename"]
    ext = src["ext"]
    stem = fn[:-(len(ext) + 1)] if ext and fn.lower().endswith("." + ext.lower()) else fn
    if old_pn and new_pn and new_pn != old_pn:
        if stem.upper().startswith(old_pn.upper()):
            new_stem = new_pn + stem[len(old_pn):]
        else:
            new_stem = f"{new_pn} {stem}"
    elif suffix:
        new_stem = f"{stem}{suffix}"
    elif prefix:
        new_stem = f"{prefix}{stem}" if not stem.upper().startswith(prefix.upper()) else stem
    else:
        new_stem = stem
    return lifecycle.clean_filename(f"{new_stem}.{ext}" if ext else new_stem)


def copy_tree(user: dict, body: dict) -> dict:
    """Clone a folder or root assembly + recursive child references & drawings into a target folder with remap manifest."""
    if ROLE_LEVEL.get(user.get("role"), 0) < ROLE_LEVEL["engineer"]:
        raise forbidden("You have view-only access.")
    src_folder_id = body.get("source_folder_id")
    root_doc_id = body.get("root_document_id") or body.get("document_id")
    target_folder_id = body.get("target_folder_id") or body.get("folder_id")
    if not target_folder_id:
        raise bad("Choose the destination folder (target_folder_id).")
    lifecycle.folder_or_404(int(target_folder_id))
    if not src_folder_id and not root_doc_id:
        raise bad("Specify source_folder_id or root_document_id.")

    new_folder_name = " ".join(str(body.get("new_folder_name") or body.get("new_folder") or "").split())[:120]
    prefix = str(body.get("prefix") or "").strip().upper()[:40]
    suffix = str(body.get("suffix") or "").strip()[:40]
    pn_map = {str(k).strip().upper(): str(v).strip().upper()
              for k, v in (body.get("part_number_map") or {}).items() if str(k).strip() and str(v).strip()}
    include_drawings = body.get("include_drawings", True) not in (False, "0", "false", 0)

    sc = access.scope()
    collected_docs: dict[int, dict] = {}
    root_ver_edges: list[tuple[int, int, str, str]] = []  # parent_doc_id, child_doc_id, ref_type, cfg

    def _add_doc(did: int) -> None:
        if did in collected_docs:
            return
        d = db.one("SELECT * FROM documents WHERE id = ? AND deleted = 0", (did,))
        if d and sc.can_see_document(d):
            collected_docs[did] = d

    if src_folder_id:
        sfid = int(src_folder_id)
        lifecycle.folder_or_404(sfid)
        fids = [sfid]
        idx = 0
        while idx < len(fids):
            cur = fids[idx]
            idx += 1
            for ch in db.rows("SELECT id FROM folders WHERE parent_id = ? ORDER BY name", (cur,)):
                fids.append(ch["id"])
        marks = ",".join("?" * len(fids))
        for d in db.rows(f"SELECT * FROM documents WHERE folder_id IN ({marks}) AND deleted = 0 ORDER BY id", fids):
            if sc.can_see_document(d):
                collected_docs[d["id"]] = d

    if root_doc_id:
        rdid = int(root_doc_id)
        _add_doc(rdid)
        tree = contains_tree(rdid)

        def walk_c(node: dict) -> None:
            _add_doc(node["document_id"])
            for ch in node.get("children") or []:
                root_ver_edges.append((node["document_id"], ch["document_id"], ch["ref_type"], ch.get("configuration_name") or ""))
                if not ch.get("cycle"):
                    walk_c(ch)

        walk_c(tree)
        if include_drawings:
            # Find any cad_drawing pointing to collected models
            for did in list(collected_docs):
                wu = where_used_tree(did, max_depth=1)
                for p in wu.get("parents") or []:
                    if p["ref_type"] == "cad_drawing":
                        _add_doc(p["document_id"])
                        root_ver_edges.append((p["document_id"], did, p["ref_type"], p.get("configuration_name") or ""))

    if not collected_docs:
        raise bad("No accessible files were found to copy.")

    # Gather all file_references edges among collected docs (latest versions)
    doc_ids = list(collected_docs)
    latest_vids: dict[int, dict] = {}
    for did, d in collected_docs.items():
        v = db.one("SELECT * FROM versions WHERE document_id = ? AND version = ?", (did, d["latest_version"]))
        if v:
            latest_vids[did] = v

    vid_to_did = {v["id"]: did for did, v in latest_vids.items()}
    if vid_to_did:
        marks = ",".join("?" * len(vid_to_did))
        for fr in db.rows(f"SELECT * FROM file_references WHERE parent_file_version_id IN ({marks})", list(vid_to_did)):
            pdid = vid_to_did.get(fr["parent_file_version_id"])
            cdid = vid_to_did.get(fr["child_file_version_id"])
            if pdid and cdid:
                edge = (pdid, cdid, fr["ref_type"], fr["configuration_name"])
                if edge not in root_ver_edges:
                    root_ver_edges.append(edge)

    now = db.now()
    first_rev = db.get_setting("first_revision") or "A"
    reserved_pns: set[str] = set()
    pn_assignments: dict[str, str] = {}
    item_map: dict[int, int] = {}
    created_entries: list[dict] = []
    manifest_files: list[dict] = []

    with db.tx():
        dest_fid = (lifecycle.ensure_subfolder(int(target_folder_id), new_folder_name, user["id"])
                    if new_folder_name else int(target_folder_id))
        dest_rel = _folder_rel(dest_fid)

        # Assign new part numbers consistently by source PN / item_id
        for did in doc_ids:
            d = collected_docs[did]
            old_pn = (d.get("part_number") or "").strip().upper()
            if old_pn and old_pn not in pn_assignments:
                if old_pn in pn_map:
                    new_pn = pn_map[old_pn]
                elif prefix:
                    new_pn = _next_pn_for_prefix(prefix, reserved_pns)
                elif suffix:
                    new_pn = f"{old_pn}{suffix}"
                else:
                    new_pn = old_pn
                pn_assignments[old_pn] = new_pn

        cloned_docs: dict[int, dict] = {}
        cloned_vers: dict[int, dict] = {}

        for did in doc_ids:
            d = collected_docs[did]
            v = latest_vids.get(did)
            if not v:
                continue
            old_pn = (d.get("part_number") or "").strip().upper()
            new_pn = pn_assignments.get(old_pn, "")
            new_fn = _new_filename(d, old_pn, new_pn, prefix, suffix)
            clash = db.one("SELECT id FROM documents WHERE folder_id = ? AND filename = ? COLLATE NOCASE AND deleted = 0",
                           (dest_fid, new_fn))
            if clash:
                raise conflict(f"{new_fn} already exists in the destination folder.")

            new_item_id = None
            if new_pn:
                if d.get("item_id") and d["item_id"] in item_map:
                    new_item_id = item_map[d["item_id"]]
                else:
                    existing_it = db.one("SELECT * FROM items WHERE part_number = ? COLLATE NOCASE", (new_pn,))
                    if existing_it:
                        new_item_id = existing_it["id"]
                    else:
                        src_it = db.one("SELECT * FROM items WHERE id = ?", (d["item_id"],)) if d.get("item_id") else None
                        props = json.loads(src_it.get("props_json") or "{}") if src_it else {}
                        props["copied_from"] = f"{old_pn or d['filename']} rev {v['revision']}"
                        new_item_id = db.insert("items", {
                            "item_uuid": str(uuid.uuid4()),
                            "part_number": new_pn,
                            "description": d["description"],
                            "item_type": src_it["item_type"] if src_it else (
                                "assembly" if d["doc_type"] == "assembly" else "part"),
                            "material": src_it["material"] if src_it else "",
                            "uom": src_it["uom"] if src_it else "Nos",
                            "make_buy": src_it["make_buy"] if src_it else "make",
                            "weight_kg": src_it["weight_kg"] if src_it else None,
                            "item_group": src_it["item_group"] if src_it else "",
                            "revision": first_rev,
                            "state": "in_work",
                            "props_json": json.dumps(props),
                            "created_by": user["id"],
                            "created_at": now,
                            "updated_at": now,
                        })
                    if d.get("item_id"):
                        item_map[d["item_id"]] = new_item_id

            new_uuid = str(uuid.uuid4())
            new_doc_id = db.insert("documents", {
                "file_uuid": new_uuid,
                "folder_id": dest_fid,
                "filename": new_fn,
                "ext": d["ext"],
                "doc_type": d["doc_type"],
                "item_id": new_item_id,
                "part_number": new_pn,
                "description": d["description"],
                "revision": first_rev,
                "state": "in_work",
                "checked_out_by": None,
                "checked_out_at": None,
                "lock_reason": "",
                "lock_machine": "",
                "latest_version": 1,
                "created_by": user["id"],
                "created_at": now,
                "updated_at": now,
            })
            meta = json.loads(v.get("meta_json") or "{}")
            meta["copied_from"] = {"document_id": did, "filename": d["filename"],
                                   "revision": v["revision"], "version": v["version"]}
            new_vid = db.insert("versions", {
                "document_id": new_doc_id,
                "version": 1,
                "revision": first_rev,
                "blob_sha": v["blob_sha"],
                "size": v["size"],
                "comment": f"Copied from {d['filename']} rev {v['revision']}",
                "created_by": user["id"],
                "created_at": now,
                "preview_kind": v["preview_kind"],
                "preview_sha": v["preview_sha"],
                "viewer_kind": v["viewer_kind"],
                "viewer_sha": v["viewer_sha"],
                "meta_json": json.dumps(meta),
                "signature_json": v["signature_json"],
            })
            db.insert("lifecycle_events", {
                "document_id": new_doc_id,
                "revision": first_rev,
                "from_state": None,
                "to_state": "in_work",
                "user_id": user["id"],
                "comment": f"Copy-tree from {old_pn or d['filename']} rev {v['revision']}",
                "at": now,
            })
            cloned_docs[did] = {"id": new_doc_id, "file_uuid": new_uuid, "filename": new_fn,
                                "part_number": new_pn, "item_id": new_item_id}
            cloned_vers[did] = {"id": new_vid, "version": 1}
            created_entries.append({
                "source_document_id": did,
                "document_id": new_doc_id,
                "file_uuid": new_uuid,
                "filename": new_fn,
                "part_number": new_pn,
                "item_id": new_item_id,
            })

        # Remap file_references edges to newly cloned versions & preserve external children
        per_parent_refs: dict[int, list[dict]] = {}
        for pdid, cdid, rt, cfg in root_ver_edges:
            if pdid in cloned_vers and cdid in cloned_vers:
                add_reference(cloned_vers[pdid]["id"], cloned_vers[cdid]["id"], rt, cfg)
                src_p = collected_docs[pdid]
                src_c = collected_docs[cdid]
                dst_c = cloned_docs[cdid]
                old_c_rel = _folder_rel(src_c["folder_id"])
                per_parent_refs.setdefault(pdid, []).append({
                    "old_filename": src_c["filename"],
                    "new_filename": dst_c["filename"],
                    "old_path": f"{old_c_rel}/{src_c['filename']}".lstrip("/"),
                    "new_path": f"{dest_rel}/{dst_c['filename']}".lstrip("/"),
                    "old_part_number": src_c["part_number"],
                    "new_part_number": dst_c["part_number"],
                    "source_file_uuid": src_c.get("file_uuid") or "",
                    "target_file_uuid": dst_c["file_uuid"],
                    "ref_type": rt,
                    "configuration_name": cfg,
                })

        # Clone BOMs for copied assemblies pointing to copied child items
        for old_item_id, new_item_id in item_map.items():
            src_bom = boms.bom_for_item(old_item_id)
            if not src_bom:
                continue
            src_lines = boms.lines(src_bom["id"])
            if not src_lines:
                continue
            new_bom_id = boms.create(user["id"], new_item_id, first_rev, source="copy_tree",
                                     note="Cloned by Copy Tree")
            new_lines = [{"item_id": item_map.get(ln["item_id"], ln["item_id"]), "qty": ln["qty"],
                          "uom": ln["uom"], "find_number": ln["find_number"], "note": ln["note"]}
                         for ln in src_lines if item_map.get(ln["item_id"], ln["item_id"]) != new_item_id]
            if new_lines:
                boms.set_lines(user["id"], new_bom_id, new_lines, source="copy_tree")

        for did in doc_ids:
            if did not in cloned_docs:
                continue
            d = collected_docs[did]
            dst = cloned_docs[did]
            old_rel = _folder_rel(d["folder_id"])
            manifest_files.append({
                "source_document_id": did,
                "target_document_id": dst["id"],
                "source_file_uuid": d.get("file_uuid") or "",
                "target_file_uuid": dst["file_uuid"],
                "old_folder_path": old_rel,
                "new_folder_path": dest_rel,
                "old_filename": d["filename"],
                "new_filename": dst["filename"],
                "old_path": f"{old_rel}/{d['filename']}".lstrip("/"),
                "new_path": f"{dest_rel}/{dst['filename']}".lstrip("/"),
                "old_part_number": d["part_number"],
                "new_part_number": dst["part_number"],
                "references": per_parent_refs.get(did, []),
            })

        db.audit(user["id"], "copy_tree", "folder", dest_fid,
                 f"{len(created_entries)} files into {dest_rel or 'Kosha'}")

    manifest = {
        "schema": "kosha.remap.v1",
        "operation": "copy_tree",
        "created_at": now,
        "target_folder_id": dest_fid,
        "target_folder_path": dest_rel,
        "files": manifest_files,
    }
    return {
        "folder": {"id": dest_fid, "path": "Kosha › " + dest_rel.replace("/", " › ") if dest_rel else "Kosha",
                   "rel_path": dest_rel},
        "created": created_entries,
        "remapping_manifest": manifest,
    }


def build_rename_manifest(doc_id: int, old_folder_id: int, old_filename: str,
                          new_folder_id: int, new_filename: str) -> dict:
    """Build a kosha.remap.v1 manifest for CAD/Desktop add-ins when a document is renamed or moved."""
    doc = lifecycle.doc_or_404(doc_id)
    old_rel = _folder_rel(old_folder_id)
    new_rel = _folder_rel(new_folder_id)
    old_path = f"{old_rel}/{old_filename}".lstrip("/")
    new_path = f"{new_rel}/{new_filename}".lstrip("/")

    ver_ids = [r["id"] for r in db.rows("SELECT id FROM versions WHERE document_id = ?", (doc_id,))]
    parents: list[dict] = []
    seen_p: set[int] = set()
    if ver_ids:
        marks = ",".join("?" * len(ver_ids))
        rows = db.rows(
            f"SELECT fr.ref_type, fr.configuration_name, pd.* FROM file_references fr "
            f"JOIN versions pv ON pv.id = fr.parent_file_version_id "
            f"JOIN documents pd ON pd.id = pv.document_id "
            f"WHERE fr.child_file_version_id IN ({marks}) AND pd.deleted = 0 ORDER BY pd.id",
            ver_ids,
        )
        for r in rows:
            if r["id"] in seen_p:
                continue
            seen_p.add(r["id"])
            p_rel = _folder_rel(r["folder_id"])
            parents.append({
                "document_id": r["id"],
                "file_uuid": r.get("file_uuid") or "",
                "filename": r["filename"],
                "folder_id": r["folder_id"],
                "path": f"{p_rel}/{r['filename']}".lstrip("/"),
                "ref_type": r["ref_type"],
                "configuration_name": r["configuration_name"],
            })

    return {
        "schema": "kosha.remap.v1",
        "operation": "rename_move",
        "document_id": doc_id,
        "file_uuid": doc.get("file_uuid") or "",
        "old_folder_id": old_folder_id,
        "new_folder_id": new_folder_id,
        "old_filename": old_filename,
        "new_filename": new_filename,
        "old_path": old_path,
        "new_path": new_path,
        "affected_parents": parents,
    }


def pcb_sync_status(doc: dict) -> dict | None:
    """For a .kicad_pcb document, detect if its linked .kicad_sch has newer edits than the layout."""
    if not doc or str(doc.get("ext") or "").lower() != "kicad_pcb":
        return None
    pcb_ver = db.one("SELECT id, version, created_at FROM versions WHERE document_id = ? AND version = ?",
                     (doc["id"], doc["latest_version"]))
    if not pcb_ver:
        return None
    # Check explicit ecad_pcb_link from any PCB version, preferring latest
    row = db.one(
        "SELECT d.*, fr.child_file_version_id AS linked_ver_id "
        "FROM file_references fr "
        "JOIN versions pv ON pv.id = fr.parent_file_version_id "
        "JOIN versions cv ON cv.id = fr.child_file_version_id "
        "JOIN documents d ON d.id = cv.document_id "
        "WHERE pv.document_id = ? AND fr.ref_type = 'ecad_pcb_link' AND d.deleted = 0 "
        "ORDER BY (pv.id = ?) DESC, fr.id DESC LIMIT 1",
        (doc["id"], pcb_ver["id"]),
    )
    if not row and doc.get("folder_id"):
        stem = os.path.splitext(doc["filename"])[0].lower()
        sibs = db.rows("SELECT * FROM documents WHERE folder_id = ? AND ext = 'kicad_sch' AND deleted = 0",
                       (doc["folder_id"],))
        match = [s for s in sibs if os.path.splitext(s["filename"])[0].lower() == stem]
        row = match[0] if match else (sibs[0] if len(sibs) == 1 else None)
    if not row:
        return {"schematic_linked": False, "schematic_newer": False}

    sch_latest = db.one("SELECT id, version, created_at FROM versions WHERE document_id = ? AND version = ?",
                        (row["id"], row["latest_version"]))
    if not sch_latest:
        return {"schematic_linked": False, "schematic_newer": False}

    linked_ver_id = row.get("linked_ver_id")
    newer = bool(
        (linked_ver_id and int(sch_latest["id"]) != int(linked_ver_id))
        or str(sch_latest["created_at"]) > str(pcb_ver["created_at"])
        or (not linked_ver_id and int(sch_latest["version"]) > 1)
    )
    msg = ""
    if newer:
        msg = (f"Linked schematic {row['filename']} (v{sch_latest['version']}) has newer edits than "
               f"{doc['filename']} (v{pcb_ver['version']}). Update PCB from Schematic before release.")
    return {
        "schematic_linked": True,
        "schematic_id": row["id"],
        "schematic_filename": row["filename"],
        "schematic_version": sch_latest["version"],
        "schematic_state": row["state"],
        "schematic_updated_at": sch_latest["created_at"],
        "pcb_version": pcb_ver["version"],
        "pcb_updated_at": pcb_ver["created_at"],
        "schematic_newer": newer,
        "warning": msg,
    }
