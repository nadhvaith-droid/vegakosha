# SPDX-License-Identifier: AGPL-3.0-or-later
"""Items, BOMs, change orders and the CAD add-in API."""
from __future__ import annotations

import json
import logging

from starlette.responses import Response

from .. import access, addins, apisafety, boms, changes, db, itemmaster, lifecycle, procurement
from ..cad import process as cadproc
from ..web import Req, api, as_bool, bad, conflict, not_found
from ..packs import PackConfig
from .core import DOC_SELECT, _with_preview

log = logging.getLogger("kosha.api.eng")

# ------------------------------------------------------------------ items --

ITEM_EDITABLE = ("description", "material", "uom", "make_buy", "weight_kg", "item_group", "item_type")


def _decorate_item_contract(it: dict) -> dict:
    out = dict(it)
    out["item_uuid"] = out.get("item_uuid") or ""
    out["make_or_buy"] = out.get("make_or_buy") or out.get("make_buy") or ""
    hw = db.scalar(
        "SELECT hardware_status FROM bom_lines WHERE child_item_id = ? AND hardware_status != 'unset' "
        "ORDER BY id DESC LIMIT 1",
        (out["id"],),
    ) or "unset"
    out["hardware_status"] = hw
    return out


@api("GET", "/api/items")
def items(req: Req):
    q = (req.q("q") or "").strip()
    paged, after, limit = apisafety.cursor_args(req, 100)
    if paged:       # programs reading every part: newest first, page by page (?cursor=)
        sql = "SELECT * FROM items i WHERE 1 = 1" + access.scope().items()
        params: list = []
        if q:
            sql += " AND (part_number LIKE ? OR description LIKE ?)"
            params += [f"%{q}%"] * 2
        for f in ("state", "item_type", "family"):
            if req.q(f):
                sql += f" AND {f} = ?"
                params.append(req.q(f))
        if req.q("category"):
            sql += " AND part_number LIKE ?"
            params.append(req.q("category").upper() + "-%")
        if after is not None:
            sql += " AND id < ?"
            params.append(after)
        rows, nxt = apisafety.next_cursor(db.rows(sql + " ORDER BY id DESC LIMIT ?", [*params, limit + 1]), limit)
        return {"items": [_decorate_item_contract(r) for r in rows], "next_cursor": nxt}
    if q:
        rows = db.rows("SELECT * FROM items i WHERE (part_number LIKE ? OR description LIKE ? OR customer_part_number "
                       "LIKE ? OR id IN (SELECT item_id FROM item_oem_refs WHERE deleted = 0 AND (oem_part_number LIKE ? "
                       "OR oem_model LIKE ?)))" + access.scope().items() + " ORDER BY part_number LIMIT ?",
                       (*[f"%{q}%"] * 5, limit))
    else:
        rows = db.rows("SELECT * FROM items i WHERE 1 = 1" + access.scope().items() + " ORDER BY updated_at DESC LIMIT ?",
                       (limit,))
    return {"items": [_decorate_item_contract(r) for r in rows]}


@api("POST", "/api/items", role="engineer")
def create_item(req: Req):
    pn = (req.b("part_number") or "").strip().upper()
    if not pn:
        raise bad("Part number is required")
    if db.one("SELECT id FROM items WHERE part_number = ? COLLATE NOCASE", (pn,)):
        raise conflict(f"{pn} already exists.")
    with db.tx():
        iid = boms.ensure_item(pn, req.b("description") or "", req.uid, req.b("uom") or "Nos", req.b("material") or "",
                               req.b("make_buy") or None)
        upd = {k: req.b(k) for k in ("item_group", "item_type") if req.b(k)}
        if upd:
            db.update("items", iid, upd)
        db.audit(req.uid, "item_create", "item", iid, pn)
    created = _decorate_item_contract(db.one("SELECT * FROM items WHERE id = ?", (iid,)))
    addins.registry.emit("item.created", {
        "item_id": iid,
        "item_uuid": created["item_uuid"],
        "part_number": pn,
        "revision": created.get("revision") or "A",
        "make_or_buy": created["make_or_buy"],
        "hardware_status": "unset",
        "user_id": req.uid,
    })
    return {"item": created}


@api("GET", "/api/items/{id:int}")
def item(req: Req):
    iid = req.int_param("id")
    it = db.one("SELECT * FROM items WHERE id = ?", (iid,))
    if not it:
        raise not_found("Item not found")
    access.check_item(iid)
    return _item_detail(it)


@api("GET", "/api/items/by-uuid/{uuid}")
def item_by_uuid(req: Req):
    it = lifecycle.item_by_uuid(req.params["uuid"])
    return _item_detail(it)


def _item_detail(it: dict) -> dict:
    iid = it["id"]
    it = _decorate_item_contract(it)
    it["props"] = json.loads(it.pop("props_json") or "{}")
    names = lifecycle.user_names()
    docs = _with_preview(db.rows(DOC_SELECT + "WHERE d.item_id = ? AND d.deleted = 0" + access.scope().documents(),
                                 (iid,)), names)
    item_boms = db.rows("SELECT id, revision, state, source, updated_at FROM boms WHERE item_id = ? ORDER BY id DESC", (iid,))
    std = db.one("SELECT id, part_number, description FROM items WHERE id = ?", (it["standard_item_id"],)) \
        if it["standard_item_id"] else None
    dups = db.rows("SELECT id, part_number, description FROM items WHERE standard_item_id = ?", (iid,))
    families = [{"code": f["code"], "name": f.get("name", f["code"])} for f in PackConfig.current().families()]
    fam = next((f for f in families if f["code"] == it.get("family")), None)
    reuse = db.rows("SELECT a.parent_item_id, i.part_number AS parent_part_number, a.reason, a.approved_by, "
                    "a.approved_at FROM item_reuse_approvals a JOIN items i ON i.id = a.parent_item_id "
                    "WHERE a.item_id = ? ORDER BY a.id", (iid,))
    for r in reuse:
        r["approved_by_name"] = names.get(r["approved_by"], "?")
    return {"item": it, "documents": docs, "boms": item_boms, "where_used": boms.where_used(iid),
            "standard_part": std, "duplicates": dups, "family": fam, "families": families, "oem_refs": itemmaster.oem_refs(iid),
            "reuse_allowed": reuse}


@api("PATCH", "/api/items/{id:int}", role="engineer")
def update_item(req: Req):
    iid = req.int_param("id")
    it = db.one("SELECT * FROM items WHERE id = ?", (iid,))
    if not it:
        raise not_found("Item not found")
    access.check_item(iid)
    apisafety.guard(req, "items", iid, it["part_number"])
    body = req.body if isinstance(req.body, dict) else {}
    upd = {}
    for k in ITEM_EDITABLE:
        if k in body:
            v = body[k]
            if k == "make_buy" and v not in ("make", "buy"):
                raise bad("make_buy must be make or buy")
            if k == "weight_kg":
                v = float(v) if v not in (None, "") else None
            upd[k] = v
    upd.update(itemmaster.clean_fields(body, it))
    upd.update(procurement.clean_procurement_fields(body))
    if not upd:
        return {"item": it}
    guarded = [k for k in itemmaster.GUARDED if k in upd and upd[k] != it.get(k)]
    if guarded and not req.has("approver"):
        raise conflict("Only an approver can change the customer, the restricted flag or the reuse lock of a part.")
    if it["state"] == "released" and not req.has("approver"):
        locked = {"description", "material", "uom"} & set(upd)
        if locked:
            raise conflict("Released items can only have description, material and unit changed by an approver "
                           "or through a new revision.")
    upd["updated_at"] = db.now()
    with db.tx():
        db.update("items", iid, upd)
        apisafety.bump("items", iid, req.uid)
        db.audit(req.uid, "item_update", "item", iid, ",".join(upd))
    addins.registry.emit("item.updated", {"item_id": iid, "part_number": it["part_number"],
                                          "fields": sorted(k for k in upd if k != "updated_at"), "user_id": req.uid})
    return {"item": db.one("SELECT * FROM items WHERE id = ?", (iid,))}


# ------------------------------------------------------------------- BOMs --

@api("GET", "/api/boms")
def list_boms(req: Req):
    return {"boms": db.rows(
        "SELECT b.id, b.revision, b.state, b.source, b.updated_at, i.id AS item_id, i.part_number, i.description, "
        "(SELECT COUNT(*) FROM bom_lines WHERE bom_id = b.id) AS lines FROM boms b JOIN items i ON i.id = b.item_id "
        "ORDER BY b.updated_at DESC LIMIT 500")}


@api("POST", "/api/boms", role="engineer")
def create_bom(req: Req):
    item_id = req.b("item_id")
    if not item_id and req.b("part_number"):
        item_id = boms.ensure_item(req.b("part_number"), req.b("description") or "", req.uid)
    if not item_id:
        raise bad("Choose the assembly item")
    bid = boms.create(req.uid, int(item_id), req.b("revision"), "manual")
    return {"bom_id": bid}


@api("GET", "/api/boms/{id:int}")
def get_bom(req: Req):
    bid = req.int_param("id")
    b = boms.bom_or_404(bid)
    revs = db.rows("SELECT id, revision, state FROM boms WHERE item_id = ? ORDER BY id", (b["item_id"],))
    doc = db.one("SELECT id, filename FROM documents WHERE item_id = ? AND doc_type = 'assembly' AND deleted = 0 "
                 "ORDER BY updated_at DESC LIMIT 1", (b["item_id"],))
    return {"bom": b, "lines": boms.lines(bid), "tree": boms.explode(bid), "issues": boms.validate(bid),
            "revisions": revs, "assembly_document": doc, "cost_rollup": procurement.bom_cost_rollup(bid)}


@api("PUT", "/api/boms/{id:int}/lines", role="engineer")
def put_lines(req: Req):
    bid = req.int_param("id")
    lines = (req.body or {}).get("lines") if isinstance(req.body, dict) else None
    if lines is None:
        raise bad("lines are required")
    apisafety.guard(req, "boms", bid, "this BOM")
    boms.set_lines(req.uid, bid, lines)
    with db.tx():
        apisafety.bump("boms", bid, req.uid)
    return get_bom(req)


@api("POST", "/api/boms/generate", role="engineer")
def generate(req: Req):
    did = req.b("document_id")
    if not did:
        raise bad("document_id is required")
    return boms.generate_from_document(req.user, int(did))


@api("POST", "/api/boms/{id:int}/import", role="engineer")
def import_bom(req: Req):
    files = req.files.get("file") or []
    if not files:
        raise bad("Choose the BOM file (.xlsx or .csv) exported from SolidWorks")
    f = files[0]
    return boms.import_table(req.uid, req.int_param("id"), f.filename, f.file.read())


@api("POST", "/api/boms/{id:int}/release", role="approver")
def release_bom(req: Req):
    bid = req.int_param("id")
    b = boms.bom_or_404(bid)
    if b["state"] == "released":
        return {"ok": True}
    errors = [i for i in boms.validate(bid) if i["severity"] == "error"]
    if errors:
        raise conflict("Fix the errors first: " + "; ".join(e["message"] for e in errors[:5]), "bom_errors")
    if not boms.lines(bid):
        raise conflict("The BOM is empty.", "bom_empty")
    db.update("boms", bid, {"state": "released", "updated_at": db.now(), "released_at": db.now()})
    db.audit(req.uid, "bom_release", "bom", bid, f"{b['part_number']} rev {b['revision']}")
    bom_lines = boms.lines(bid)
    addins.registry.emit("bom.released", {
        "bom_id": bid,
        "item_uuid": b.get("item_uuid") or "",
        "part_number": b["part_number"],
        "revision": b["revision"],
        "lines": [
            {
                "item_uuid": ln.get("item_uuid") or "",
                "part_number": ln.get("part_number") or "",
                "revision": ln.get("revision") or "",
                "qty": ln.get("qty") or 0,
                "make_or_buy": ln.get("make_or_buy") or ln.get("make_buy") or "",
                "hardware_status": ln.get("hardware_status") or "unset",
            }
            for ln in bom_lines
        ],
        "user_id": req.uid,
    })
    return {"ok": True}


@api("GET", "/api/boms/{id:int}/compare")
def compare(req: Req):
    other = req.q("with")
    if not other:
        raise bad("with= is required")
    return boms.compare(int(other), req.int_param("id"))


@api("GET", "/api/boms/{id:int}/export")
def export(req: Req):
    data, name, mime = boms.export(req.int_param("id"), req.q("format", "xlsx"), req.q("indented", "1") != "0")
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@api("PATCH", "/api/bom-lines/{id:int}", role="engineer")
def update_bom_line_procurement(req: Req):
    body = req.body if isinstance(req.body, dict) else {}
    return {"line": procurement.update_bom_line(req.uid, req.int_param("id"), body)}


@api("GET", "/api/boms/{id:int}/cost-rollup")
def bom_cost_rollup(req: Req):
    return procurement.bom_cost_rollup(req.int_param("id"))


@api("GET", "/api/boms/{id:int}/purchasing-export")
def purchasing_export(req: Req):
    data, name, mime = procurement.export_purchasing(req.int_param("id"), req.q("format") or "mcmaster")
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@api("POST", "/api/boms/{id:int}/quick-cots", role="engineer")
def bom_quick_cots(req: Req):
    body = req.body if isinstance(req.body, dict) else {}
    line = procurement.quick_add_cots(req.uid, req.int_param("id"), body)
    return {"line": line, "cost_rollup": procurement.bom_cost_rollup(req.int_param("id"))}


@api("GET", "/api/items/{id:int}/where-used")
def where_used(req: Req):
    return {"where_used": boms.where_used(req.int_param("id"))}


# ---------------------------------------------------------------- changes --

@api("GET", "/api/changes")
def list_changes(req: Req):
    st = req.q("state")
    names = lifecycle.user_names()
    paged, after, limit = apisafety.cursor_args(req, 500)
    where, params = [], []
    if st:
        where.append("c.state = ?")
        params.append(st)
    if after is not None:
        where.append("c.id < ?")
        params.append(after)
    rows = db.rows("SELECT c.*, (SELECT COUNT(*) FROM co_items WHERE co_id = c.id) AS items FROM change_orders c" +
                   (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY c.id DESC LIMIT ?",
                   [*params, limit + 1 if paged else limit])
    for r in rows:
        r["requested_by_name"] = names.get(r["requested_by"], "?")
    if paged:
        rows, nxt = apisafety.next_cursor(rows, limit)
        return {"changes": rows, "next_cursor": nxt}
    return {"changes": rows}


@api("POST", "/api/changes", role="engineer")
def create_change(req: Req):
    co_id = changes.create(req.user, req.b("title") or "", req.b("reason") or "", req.b("description") or "",
                           req.b("priority") or "normal", req.b("document_ids") or [], req.b("approver_ids") or [],
                           fields=req.body if isinstance(req.body, dict) else {})
    return changes.detail(co_id, req.user)


@api("GET", "/api/changes/{id:int}")
def get_change(req: Req):
    cid = req.int_param("id")
    return {**changes.detail(cid, req.user), "audit_receipt": db.latest_audit("change_order", cid)}


@api("PATCH", "/api/changes/{id:int}", role="engineer")
def patch_change(req: Req):
    cid = req.int_param("id")
    apisafety.guard(req, "change_orders", cid, changes.co_or_404(cid)["number"])
    changes.update(req.user, cid, req.body if isinstance(req.body, dict) else {})
    with db.tx():
        apisafety.bump("change_orders", cid, req.uid)
    return changes.detail(cid, req.user)


@api("POST", "/api/changes/{id:int}/items", role="engineer")
def add_change_item(req: Req):
    cid = req.int_param("id")
    for d in req.b("document_ids") or ([req.b("document_id")] if req.b("document_id") else []):
        changes.add_item(req.user, cid, int(d), req.b("action") or "release", req.b("replacement") or "")
    return changes.detail(cid, req.user)


@api("DELETE", "/api/changes/{id:int}/items/{doc:int}", role="engineer")
def remove_change_item(req: Req):
    changes.remove_item(req.user, req.int_param("id"), req.int_param("doc"))
    return changes.detail(req.int_param("id"), req.user)


@api("POST", "/api/changes/{id:int}/approvers", role="engineer")
def add_change_approver(req: Req):
    changes.add_approver(req.user, req.int_param("id"), int(req.b("user_id")))
    return changes.detail(req.int_param("id"), req.user)


@api("DELETE", "/api/changes/{id:int}/approvers/{uid:int}", role="engineer")
def remove_change_approver(req: Req):
    changes.remove_approver(req.user, req.int_param("id"), req.int_param("uid"))
    return changes.detail(req.int_param("id"), req.user)


@api("POST", "/api/changes/{id:int}/revise", role="engineer")
def revise_change_items(req: Req):
    n = changes.revise_items(req.user, req.int_param("id"))
    return {**changes.detail(req.int_param("id"), req.user), "revised": n}


@api("POST", "/api/changes/{id:int}/submit", role="engineer")
def submit_change(req: Req):
    changes.submit(req.user, req.int_param("id"))
    addins.registry.emit("change.submitted", {"change_id": req.int_param("id"), "user_id": req.uid})
    return changes.detail(req.int_param("id"), req.user)


@api("POST", "/api/changes/{id:int}/route", role="engineer")
def use_change_route(req: Req):
    used = changes.use_route(req.user, req.int_param("id"))
    return {**changes.detail(req.int_param("id"), req.user), "routes_used": used}


@api("POST", "/api/changes/{id:int}/decide", role="viewer")
def decide_change(req: Req):
    cid = req.int_param("id")
    changes.decide(req.user, cid, req.b("decision") or "", req.b("comment") or "")
    co = changes.co_or_404(cid)
    if co["state"] == "approved":
        addins.registry.emit("eco.approved", {"change_id": co["id"], "number": co["number"], "user_id": req.uid})
    return {**changes.detail(cid, req.user), "audit_receipt": db.latest_audit("change_order", cid)}


@api("POST", "/api/changes/{id:int}/implement", role="engineer")
def implement_change(req: Req):
    cid = req.int_param("id")
    res = changes.implement(req.user, cid)
    addins.registry.emit("change.implemented", {"change_id": cid, "user_id": req.uid})
    return {**changes.detail(cid, req.user), **res, "audit_receipt": db.latest_audit("change_order", cid)}


@api("POST", "/api/changes/{id:int}/cancel", role="engineer")
def cancel_change(req: Req):
    changes.cancel(req.user, req.int_param("id"))
    return changes.detail(req.int_param("id"), req.user)


@api("POST", "/api/changes/{id:int}/comments", role="viewer")
def comment_change(req: Req):
    cid = req.int_param("id")
    changes.co_or_404(cid)
    text = (req.b("text") or "").strip()
    if not text:
        raise bad("Write a comment first.")
    db.insert("co_comments", {"co_id": cid, "user_id": req.uid, "text": text[:4000], "at": db.now()})
    return changes.detail(cid, req.user)


# ------------------------------------------------------------ CAD add-in --

@api("GET", "/api/addin/status")
def addin_status(req: Req):
    fuid = (req.q("file_uuid") or "").strip()
    d = db.one("SELECT * FROM documents WHERE file_uuid = ? AND deleted = 0", (fuid,)) if fuid else None
    if not d:
        folder = req.q("folder") or ""
        filename = req.q("filename") or ""
        try:
            fid = _find_folder(folder)
        except Exception:
            return {"exists": False}
        d = db.one("SELECT * FROM documents WHERE folder_id = ? AND filename = ? COLLATE NOCASE AND deleted = 0",
                   (fid, filename)) if fid else None
    if not d:
        return {"exists": False}
    from .files import actions_for
    s = lifecycle.doc_summary(d, lifecycle.user_names())
    s["exists"] = True
    s["actions"] = actions_for(d, req.user)
    latest_ver = db.one("SELECT id, blob_sha FROM versions WHERE document_id = ? AND version = ?",
                        (d["id"], d["latest_version"]))
    s["latest_sha"] = latest_ver["blob_sha"] if latest_ver else None
    s["latest_version_id"] = latest_ver["id"] if latest_ver else None
    machine = req.q("machine_name") or req.request.headers.get("x-kosha-machine") or ""
    s["local_cache"] = lifecycle.local_cache_for(req.uid, d, machine)
    return s


def _find_folder(path: str) -> int | None:
    import re
    parts = [p for p in re.split(r"[\\/]+", path or "") if p]
    if parts and parts[0].lower() == "kosha":
        parts = parts[1:]
    parent = lifecycle.root_folder_id()
    for name in parts:
        row = db.one("SELECT id FROM folders WHERE IFNULL(parent_id,0) = ? AND name = ? COLLATE NOCASE", (parent, name))
        if not row:
            return None
        parent = row["id"]
    return parent or None


@api("POST", "/api/addin/checkout", role="engineer")
def addin_checkout(req: Req):
    fid = _find_folder(req.b("folder") or "")
    d = db.one("SELECT id FROM documents WHERE folder_id = ? AND filename = ? COLLATE NOCASE AND deleted = 0",
               (fid, req.b("filename") or "")) if fid else None
    if not d:
        raise not_found("This file is not in Kosha yet.")
    reason = req.b("lock_reason") or req.b("reason") or ""
    machine = req.b("machine_name") or req.request.headers.get("x-kosha-machine") or ""
    return lifecycle.doc_summary(lifecycle.checkout(req.user, d["id"], reason=reason, machine_name=machine),
                                 lifecycle.user_names())


@api("POST", "/api/addin/checkin", role="engineer")
def addin_checkin(req: Req):
    """Check-in from a CAD add-in: file + properties + preview + mesh + assembly structure."""
    files = req.files.get("file") or []
    if not files:
        raise bad("No file")
    f = files[0]
    fid = lifecycle.ensure_folder_path(req.b("folder") or "", req.uid)
    props = {}
    if req.b("props"):
        try:
            raw = json.loads(req.b("props"))
        except ValueError:
            raise bad("props must be JSON")
        keymap = {"partno": "part_number", "part number": "part_number", "part_number": "part_number",
                  "number": "part_number", "description": "description", "material": "material",
                  "weight": "weight_kg", "mass": "weight_kg", "finish": "finish", "vendor": "vendor"}
        for k, v in raw.items():
            key = keymap.get(str(k).strip().lower())
            if key and v not in (None, ""):
                props[key] = str(v).strip()
    preview = None
    if req.files.get("preview"):
        preview = ("png", req.files["preview"][0].file.read())
    mesh = None
    if req.files.get("mesh"):
        mesh = ("stl", req.files["mesh"][0].file.read())
    structure = None
    if req.b("structure"):
        try:
            structure = json.loads(req.b("structure"))
        except ValueError:
            raise bad("structure must be JSON")
    extra_meta = {"source": (req.b("source") or "cad-addin")[:60]}
    if req.b("props"):   # CAD custom properties of this version, for the measured change list
        extra_meta["properties"] = {str(k)[:80]: str(v)[:500] for k, v in list(raw.items())[:200]}
    if structure is not None:
        extra_meta["structure"] = structure
    if req.b("configuration"):
        extra_meta["configuration"] = req.b("configuration")
    explicit_refs = None
    if req.b("references"):
        try:
            explicit_refs = json.loads(req.b("references")) if isinstance(req.b("references"), str) else req.b("references")
        except ValueError:
            raise bad("references must be JSON")
    machine = req.b("machine_name") or req.request.headers.get("x-kosha-machine") or ""
    lock_reason = req.b("lock_reason") or req.b("reason") or ""
    local_path = req.b("local_path") or ""
    file_uuid = req.b("file_uuid") or ""
    d = lifecycle.checkin(req.user, fid, f.filename, f.file, req.b("comment") or "",
                         as_bool(req.b("keep_checked_out")), props, preview, mesh, extra_meta,
                         lock_reason=lock_reason, machine_name=machine, local_path=local_path,
                         file_uuid=file_uuid, references=explicit_refs)
    out = lifecycle.doc_summary(d, lifecycle.user_names())
    if structure and d["doc_type"] == "assembly" and d["item_id"]:
        b = db.one("SELECT state FROM boms WHERE item_id = ? AND revision = ?", (d["item_id"], d["revision"]))
        if not b or b["state"] != "released":
            out["bom"] = boms.generate_from_document(req.user, d["id"])
    return out


def _dim_ratio(a: float, b: float) -> float:
    if a <= 0 and b <= 0:
        return 1.0
    if a <= 0 or b <= 0:
        return 0.0
    return min(a, b) / max(a, b)


def _mesh_score(a: dict, b: dict) -> float:
    if a.get("kind") != "mesh" or b.get("kind") != "mesh":
        return 0.0
    dims = sum(_dim_ratio(x, y) for x, y in zip(a["bbox"], b["bbox"])) / 3
    return round(0.45 * dims + 0.3 * _dim_ratio(a["volume"], b["volume"]) + 0.25 * _dim_ratio(a["area"], b["area"]), 4)


@api("GET", "/api/addin/similar")
def addin_similar(req: Req):
    """Warn designers when a part with near-identical size already exists."""
    try:
        sig = {"kind": "mesh", "bbox": sorted([float(req.q("x")), float(req.q("y")), float(req.q("z"))], reverse=True),
               "volume": float(req.q("volume")), "area": float(req.q("area"))}
    except (TypeError, ValueError):
        raise bad("x, y, z, volume and area are required")
    out = []
    for r in db.rows("SELECT d.id, d.filename, d.part_number, d.description, d.state, v.signature_json FROM documents d "
                     "JOIN versions v ON v.document_id = d.id AND v.version = d.latest_version WHERE d.deleted = 0 AND "
                     "v.signature_json LIKE '%\"mesh\"%'"):
        s = _mesh_score(sig, json.loads(r["signature_json"]))
        if s >= float(req.q("threshold", 0.93)):
            out.append({"id": r["id"], "filename": r["filename"], "part_number": r["part_number"],
                        "description": r["description"], "state": r["state"], "score": s})
    out.sort(key=lambda x: -x["score"])
    return {"similar": out[:8]}


@api("GET", "/api/meta/types")
def types(req: Req):
    return {"types": cadproc.DOC_TYPES, "labels": cadproc.CAD_LABEL, "states": lifecycle.STATE_LABEL}
