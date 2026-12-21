# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end: draft CAD check-ins during In work without PN regex, formal PN/Item assignment at In review/Released,
and immutable internal file_uuid / item_uuid identity across renames."""
from __future__ import annotations

import json
import uuid


def _root(admin):
    return next(f["id"] for f in admin.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_draft_cad_checkin_in_work_and_formal_pn_at_review_release(kosha):
    admin = kosha.client()
    eng = kosha.add_user("dc-eng", "engineer")
    root = _root(admin)
    sub = admin.call("POST", "/api/folders", {
        "parent_id": root, "name": "Suspension", "workflow_mode": "controlled",
    })["folder"]["id"]

    # Draft CAD filename without formal part number checks in cleanly in work
    r = eng.call("POST", "/api/documents/upload",
                 files={"file": ("upright_concept_v2.sldprt", b"draft-solidworks-bytes")},
                 fields={"folder_id": sub})
    assert r["errors"] == [], r["errors"]
    doc = r["documents"][0]
    assert doc["filename"] == "upright_concept_v2.sldprt"
    assert doc["part_number"] == ""
    assert doc["item_id"] is None
    assert uuid.UUID(doc["file_uuid"])
    file_uuid = doc["file_uuid"]

    # Promotion to In review or Released without a formal PN is refused (409)
    eng.call("POST", f"/api/documents/{doc['id']}/state", {"to": "in_review"}, expect=409)

    # Assigning a non-matching formal PN while checked out is also refused at In review
    eng.call("POST", f"/api/documents/{doc['id']}/checkout", {"machine_name": "WS-1"})
    eng.call("PATCH", f"/api/documents/{doc['id']}", {"part_number": "CONCEPT TWO", "description": "Upright"})
    eng.call("POST", f"/api/documents/{doc['id']}/checkin",
             files={"file": ("upright_concept_v2.sldprt", b"draft-solidworks-bytes-v2")}, fields={"comment": "v2"})
    eng.call("POST", f"/api/documents/{doc['id']}/state", {"to": "in_review"}, expect=409)

    # Assign formal Part Number + Item Master link right at promotion to In review
    submitted = eng.call("POST", f"/api/documents/{doc['id']}/state", {
        "to": "in_review", "part_number": "SUS-100-001", "description": "FRONT UPRIGHT", "material": "7075-T6",
    })
    assert submitted["state"] == "in_review"
    assert submitted["part_number"] == "SUS-100-001"
    assert submitted["file_uuid"] == file_uuid
    assert submitted["item_id"] is not None
    assert uuid.UUID(submitted["item_uuid"])
    item_uuid = submitted["item_uuid"]

    # Item lookup by immutable item_uuid works
    item_res = eng.call("GET", f"/api/items/by-uuid/{item_uuid}")
    assert item_res["item"]["part_number"] == "SUS-100-001"
    assert item_res["item"]["item_uuid"] == item_uuid

    # Even after renaming file on checkout/checkin by file_uuid or PATCH rename, file_uuid and item_uuid never break
    eng.call("POST", f"/api/documents/{doc['id']}/state", {"to": "in_work"})
    eng.call("POST", f"/api/documents/{doc['id']}/checkout", {"machine_name": "WS-1"})
    eng.call("PATCH", f"/api/documents/{doc['id']}", {"filename": "SUS-100-001 Front Upright.sldprt"})
    renamed = eng.call("GET", f"/api/documents/by-uuid/{file_uuid}")
    assert renamed["filename"] == "SUS-100-001 Front Upright.sldprt"
    assert renamed["file_uuid"] == file_uuid
    assert renamed["item_uuid"] == item_uuid

    # Add-in checkin using immutable file_uuid still updates the renamed document seamlessly
    ci = eng.call("POST", "/api/addin/checkin",
                  files={"file": ("upright_final_cad.sldprt", b"final-solidworks-bytes")},
                  fields={"folder": "Kosha/Suspension", "file_uuid": file_uuid,
                          "props": json.dumps({"material": "7075-T6"})})
    assert ci["id"] == doc["id"]
    assert ci["file_uuid"] == file_uuid
    assert ci["item_uuid"] == item_uuid
    assert ci["filename"] == "upright_final_cad.sldprt"

    # Lookup via /api/addin/status by file_uuid finds it even under an old/new local name
    st = eng.call("GET", f"/api/addin/status?file_uuid={file_uuid}")
    assert st["exists"] is True
    assert st["id"] == doc["id"]
    assert st["part_number"] == "SUS-100-001"

    # Set material & release in Fast-Track folder on another draft file directly via state endpoint
    ft_folder = admin.call("POST", "/api/folders", {
        "parent_id": root, "name": "Aero Proto", "workflow_mode": "fast_track",
    })["folder"]["id"]
    d2 = eng.call("POST", "/api/documents/upload",
                  files={"file": ("endplate_r3.sldprt", b"endplate")},
                  fields={"folder_id": ft_folder})["documents"][0]
    eng.call("POST", f"/api/documents/{d2['id']}/state", {"to": "released"}, expect=409)
    rel = eng.call("POST", f"/api/documents/{d2['id']}/state", {
        "to": "released", "part_number": "AER-100-005", "description": "WING ENDPLATE",
    }, expect=409)
    assert "material" in rel["error"]
    # Provide material + valid PN and release directly in Fast-Track mode
    eng.call("POST", f"/api/documents/{d2['id']}/checkout")
    eng.call("POST", f"/api/documents/{d2['id']}/checkin",
             files={"file": ("endplate_r3.sldprt", b"endplate-v2")},
             fields={"props": json.dumps({"part_number": "AER-100-005", "description": "WING ENDPLATE", "material": "Carbon"})})
    released = eng.call("POST", f"/api/documents/{d2['id']}/state", {"to": "released"})
    assert released["state"] == "released"
    assert released["item_uuid"]
