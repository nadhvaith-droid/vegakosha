# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spatial 3D/2D/ECAD review_pins API endpoints."""
from __future__ import annotations

from .. import access, lifecycle, pins
from ..web import Req, api


@api("GET", "/api/documents/{id:int}/pins")
@api("GET", "/api/files/{id:int}/pins")
def document_pins(req: Req):
    did = req.int_param("id")
    lifecycle.doc_or_404(did)
    vid = req.q("file_version_id")
    rows = pins.list_pins(
        document_id=did,
        file_version_id=int(vid) if vid else None,
        status=req.q("status") or "",
    )
    return {
        "pins": rows,
        "open_blockers": sum(1 for r in rows if r["severity"] == "blocker" and r["status"] == "open"),
    }


@api("POST", "/api/documents/{id:int}/pins", role="engineer")
@api("POST", "/api/files/{id:int}/pins", role="engineer")
def add_document_pin(req: Req):
    did = req.int_param("id")
    body = req.body if isinstance(req.body, dict) else {}
    return {"pin": pins.create_pin(req.user, did, body)}


@api("PATCH", "/api/pins/{id:int}", role="engineer")
def update_review_pin(req: Req):
    body = req.body if isinstance(req.body, dict) else {}
    return {"pin": pins.update_pin(req.user, req.int_param("id"), body)}


@api("DELETE", "/api/pins/{id:int}", role="engineer")
def delete_review_pin(req: Req):
    pins.delete_pin(req.user, req.int_param("id"))
    return {"ok": True}


@api("GET", "/api/pins/mine")
def my_open_pins(req: Req):
    st = req.q("status") or "open"
    rows = pins.list_pins(assignee_id=req.uid, status=st)
    sc = access.scope()
    visible = [r for r in rows if sc.can_see_document({"id": r["document_id"], "folder_id": None, "part_number": r["part_number"]})]
    return {"pins": visible}
