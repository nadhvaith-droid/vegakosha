# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end: Explorer quick views (checked_out, waiting_review, open_pins, recently_released),
owner name, and batched local_cache stale indicators on folder contents."""
from __future__ import annotations


def _root(admin):
    return next(f["id"] for f in admin.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def _upload(c, folder_id, name, data=b"v1"):
    r = c.call("POST", "/api/documents/upload", files={"file": (name, data)}, fields={"folder_id": folder_id})
    assert r["errors"] == [], r["errors"]
    return r["documents"][0]


def test_explorer_quick_views_and_batched_local_cache(kosha):
    admin = kosha.client()
    eng1 = kosha.add_user("ex-eng1", "engineer")
    eng2 = kosha.add_user("ex-eng2", "engineer")
    root = _root(admin)
    sub = admin.call("POST", "/api/folders", {
        "parent_id": root, "name": "Avionics", "workflow_mode": "controlled",
    })["folder"]["id"]

    # 1. File uploaded & checked out by eng1
    d1 = _upload(eng1, sub, "AV-100-001 BMS.dxf")
    eng1.call("POST", f"/api/documents/{d1['id']}/checkout", {"machine_name": "LAPTOP-A", "lock_reason": "Layout"})

    # 2. File submitted to review
    d2 = _upload(eng1, sub, "AV-100-002 Harness.dxf")
    eng1.call("POST", f"/api/documents/{d2['id']}/state", {
        "to": "in_review", "part_number": "AV-100-002", "description": "HARNESS", "material": "Copper",
    })

    # 3. File released + open review pin by eng2
    d3 = _upload(eng1, sub, "AV-100-003 Enclosure.dxf")
    eng1.call("POST", f"/api/documents/{d3['id']}/state", {
        "to": "in_review", "part_number": "AV-100-003", "description": "ENCLOSURE", "material": "Al 6061",
    })
    admin.call("POST", f"/api/documents/{d3['id']}/state", {"to": "released"})
    eng2.call("POST", "/api/discussions", {
        "entity_type": "document", "entity_id": d3["id"], "body": "Add mounting hole clearance",
    })

    # Download d3 v1 with tracking on eng2, then revise & advance server to v2 while eng2 stays at v1
    eng2.call("GET", f"/api/documents/{d3['id']}/file?track=1&machine_name=ENG2-PC", raw=True)
    eng1.call("POST", f"/api/documents/{d3['id']}/revise")
    eng1.call("POST", f"/api/documents/{d3['id']}/checkout")
    eng1.call("POST", f"/api/documents/{d3['id']}/checkin",
              files={"file": ("AV-100-003 Enclosure.dxf", b"v2-updated")}, fields={"comment": "v2"})

    # Folder contents includes owner name and batched local_cache stale flag for eng2
    fc = eng2.call("GET", f"/api/folders/{sub}/contents?machine_name=ENG2-PC")["documents"]
    by_id = {x["id"]: x for x in fc}
    assert by_id[d1["id"]]["created_by_name"] == "Ex-Eng1"
    assert by_id[d3["id"]]["local_cache"]["stale"] is True
    assert by_id[d3["id"]]["local_cache"]["stale_label"] == "Stale Local File (Local: v1 | Server: v2)"

    # Quick views
    q_co = {x["id"] for x in eng1.call("GET", "/api/documents?view=checked_out")["documents"]}
    assert q_co == {d1["id"]}

    q_rev = {x["id"] for x in eng2.call("GET", "/api/documents?view=waiting_review")["documents"]}
    assert q_rev == {d2["id"]}

    q_pins_e2 = {x["id"] for x in eng2.call("GET", "/api/documents?view=open_pins")["documents"]}
    q_pins_e1 = {x["id"] for x in eng1.call("GET", "/api/documents?view=open_pins")["documents"]}
    assert q_pins_e2 == {d3["id"]} and q_pins_e1 == {d3["id"]}
