# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end tests for 3D/2D/ECAD review_pins, /api/pins/mine, resolve/verify, and optional blocker release gate."""


def _root_id(c):
    return next(f["id"] for f in c.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_review_pins_lifecycle_and_blocker_release_gate(kosha):
    admin = kosha.client()
    eng = kosha.add_user("pin-eng", "engineer")
    reviewer = kosha.add_user("pin-rev", "approver")
    root = _root_id(admin)
    fld = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Aero-Pins"})["folder"]["id"]

    part = eng.call("POST", "/api/documents/upload",
                    files={"file": ("AER-101 Wing Element.STL", b"solid x\nendsolid x\n")},
                    fields={"folder_id": fld, "part_number": "AER-101", "material": "Carbon Prepreg"})["documents"][0]

    # Drop a 3D blocker pin assigned to eng
    pin = reviewer.call("POST", f"/api/documents/{part['id']}/pins", {
        "view_type": "3d",
        "coordinates": {"xyz": [12.5, -4.0, 88.2], "camera": {"yaw": -0.8, "pitch": 0.5, "dist": 120}},
        "body": "Fillet wall thickness drops below 1.2mm near mounting insert",
        "severity": "blocker",
        "assignee_id": eng.call("GET", "/api/auth/me")["user"]["id"],
        "due_date": "2026-12-20",
    })["pin"]
    assert pin["severity"] == "blocker" and pin["status"] == "open"
    assert pin["coordinates"]["xyz"] == [12.5, -4.0, 88.2]

    # /api/pins/mine lists the assigned open pin for eng
    mine = eng.call("GET", "/api/pins/mine")["pins"]
    assert len(mine) == 1 and mine[0]["id"] == pin["id"]

    # Enable optional blocker release gate -> Released transition is blocked while open blocker exists
    admin.call("PUT", "/api/settings", {"block_release_on_blocker_pins": True})
    blocked = eng.call("POST", f"/api/documents/{part['id']}/state", {"to": "released"}, expect=409)
    assert blocked["code"] == "checks_failed"
    assert any("blocker" in p.lower() for p in blocked["problems"])

    # Resolve & verify the blocker pin -> Released transition succeeds cleanly!
    res = eng.call("PATCH", f"/api/pins/{pin['id']}", {"status": "resolved"})["pin"]
    assert res["status"] == "resolved"
    ver = reviewer.call("PATCH", f"/api/pins/{pin['id']}", {"status": "verified"})["pin"]
    assert ver["status"] == "verified"

    ok = eng.call("POST", f"/api/documents/{part['id']}/state", {"to": "released"})
    assert ok["state"] == "released"
