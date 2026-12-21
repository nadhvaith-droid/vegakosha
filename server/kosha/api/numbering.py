# SPDX-License-Identifier: AGPL-3.0-or-later
"""Number schemes and spec codes: list, preview and allocate. (/api/numbering/next stays in core.py.)"""
from __future__ import annotations

from .. import db
from ..numbering import (
    NumberingError,
    NumberingService,
    _linked_doc_pn,
    list_subsystem_configs,
    save_subsystem_config,
)
from ..packs import PackConfig
from ..web import Req, api, bad


def _values(req: Req) -> dict:
    v = req.b("values") or {}
    if not isinstance(v, dict):
        raise bad("values must be a mapping of field name to value.")
    return v


@api("GET", "/api/numbering/schemes")
def schemes(req: Req):
    cfg = PackConfig.current()
    svc = NumberingService(cfg)
    return {"schemes": svc.describe(),
            "item_types": [{"code": r.value["code"], "name": r.value["name"], "base": r.value.get("base", "part")}
                           for r in cfg.records("item_type")],
            "can_allocate": req.has("engineer")}


@api("POST", "/api/numbering/preview")
def preview(req: Req):
    try:
        folder_id = req.b("folder_id")
        scheme = (req.b("scheme") or "").strip()
        if folder_id and not scheme:
            lid = req.b("linked_document_id")
            return NumberingService().preview_for_folder(
                int(folder_id),
                part_class=(req.b("part_class") or "Part").strip(),
                linked_document_id=int(lid) if lid else None,
                ext=(req.b("ext") or "").strip(),
            )
        return NumberingService().preview(scheme, _values(req), (req.b("description") or "").strip())
    except NumberingError as e:
        raise bad(str(e), e.code, errors=e.errors)


@api("POST", "/api/numbering/allocate", role="engineer")
def allocate(req: Req):
    try:
        folder_id = req.b("folder_id")
        scheme = (req.b("scheme") or "").strip()
        if folder_id and not scheme:
            lid = req.b("linked_document_id")
            return NumberingService().allocate_for_folder(
                int(folder_id),
                req.uid,
                part_class=(req.b("part_class") or "Part").strip(),
                description=(req.b("description") or "").strip(),
                linked_document_id=int(lid) if lid else None,
                ext=(req.b("ext") or "").strip(),
            )
        return NumberingService().allocate(scheme, _values(req), req.uid,
                                           (req.b("description") or "").strip(), (req.b("item_type") or "").strip())
    except NumberingError as e:
        raise bad(str(e), e.code, errors=e.errors)


@api("GET", "/api/numbering/subsystems")
def subsystem_configs(req: Req):
    """List top-level subsystem numbering prefixes, class series, and canonical nouns."""
    return {"subsystems": list_subsystem_configs()}


@api("PUT", "/api/numbering/subsystems/{folder_id:int}", role="admin")
def update_subsystem_config(req: Req):
    fid = req.int_param("folder_id")
    body = req.body if isinstance(req.body, dict) else {}
    nouns = body.get("nouns")
    if isinstance(nouns, str):
        nouns = [x.strip() for x in nouns.replace("\n", ",").split(",") if x.strip()]
    try:
        cfg = save_subsystem_config(
            fid,
            body.get("prefix") or "",
            default_series=body.get("default_series") or "100",
            class_series=body.get("class_series") if isinstance(body.get("class_series"), dict) else None,
            nouns=nouns if isinstance(nouns, list) else [],
            user_id=req.uid,
        )
        return {"subsystem": cfg}
    except NumberingError as e:
        raise bad(str(e), e.code, errors=e.errors)


@api("GET", "/api/numbering/linkable")
def linkable_parts(req: Req):
    """Return existing files in the folder whose base PN can be shared by a Drawing or paired PCB/Schematic."""
    fid_raw = req.q("folder_id")
    ext = (req.q("ext") or "").lstrip(".").lower()
    if not fid_raw or not str(fid_raw).isdigit():
        return {"files": []}
    fid = int(fid_raw)
    if ext == "slddrw":
        allowed = ("sldprt", "sldasm", "step", "stp")
    elif ext == "kicad_pcb":
        allowed = ("kicad_sch", "kicad_pro")
    elif ext == "kicad_sch":
        allowed = ("kicad_pcb", "kicad_pro")
    else:
        allowed = ("sldprt", "sldasm", "kicad_sch", "kicad_pcb")
    placeholders = ",".join("?" for _ in allowed)
    rows = db.rows(
        f"SELECT d.id, d.filename, d.ext, d.state, d.item_id, i.part_number "
        f"FROM documents d LEFT JOIN items i ON i.id = d.item_id "
        f"WHERE d.folder_id = ? AND d.deleted = 0 AND LOWER(d.ext) IN ({placeholders}) "
        f"ORDER BY d.updated_at DESC, d.filename COLLATE NOCASE LIMIT 50",
        (fid, *allowed),
    )
    out = []
    for r in rows:
        pn = r.get("part_number") or _linked_doc_pn(r["id"])
        if not pn:
            continue
        out.append({
            "id": r["id"],
            "filename": r["filename"],
            "part_number": pn,
            "item_id": r.get("item_id"),
            "state": r.get("state"),
        })
    return {"files": out}


@api("POST", "/api/numbering/reserve", role="engineer")
def reserve(req: Req):
    """Reserve several numbers of one series at once, e.g. for a configurator or an import. No parts are made yet."""
    try:
        count = int(req.b("count") or 0)
    except (TypeError, ValueError):
        raise bad("count is how many numbers to reserve.") from None
    try:
        return NumberingService().reserve(req.b("scheme") or "", _values(req), count, req.uid,
                                          (req.b("description") or "").strip())
    except NumberingError as e:
        raise bad(str(e), e.code, errors=e.errors)


@api("GET", "/api/numbering/allocations", role="engineer")
def allocations(req: Req):
    limit = min(int(req.q("limit", 50)), 500)
    svc = NumberingService()
    svc.void_unused()
    return {"allocations": NumberingService.recent(limit), "capacity": svc.capacity()}


@api("GET", "/api/numbering/capacity", role="engineer")
def capacity(req: Req):
    """How full each number series is; a series at 80% or more is marked."""
    return {"series": NumberingService.capacity()}
