# SPDX-License-Identifier: AGPL-3.0-or-later
"""JSON-schema Data Cards REST API endpoints."""
from __future__ import annotations

from .. import datacards, lifecycle
from ..web import Req, api, bad


@api("GET", "/api/data-cards/schemas")
def get_schemas(req: Req):
    return {"schemas": datacards.list_schemas()}


@api("PUT", "/api/data-cards/schemas/{category}", role="admin")
def update_schema(req: Req):
    body = req.body if isinstance(req.body, dict) else {}
    schema = body.get("schema")
    if not isinstance(schema, dict):
        raise bad("Request JSON must include a 'schema' object.")
    return {"schema": datacards.save_schema(req.uid, req.params["category"], body.get("title") or "", schema)}


@api("GET", "/api/documents/{id:int}/data-card")
@api("GET", "/api/files/{id:int}/data-card")
def get_doc_data_card(req: Req):
    doc = lifecycle.doc_or_404(req.int_param("id"))
    return datacards.get_for_document(doc)


@api("PUT", "/api/documents/{id:int}/data-card", role="engineer")
@api("PUT", "/api/files/{id:int}/data-card", role="engineer")
def put_doc_data_card(req: Req):
    body = req.body if isinstance(req.body, dict) else {}
    vals = body.get("values") if isinstance(body.get("values"), dict) else body
    return datacards.save_for_document(req.user, req.int_param("id"), vals)
