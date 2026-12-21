# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end: lock metadata, subsystem-lead/admin force-undo-checkout with displaced user notice & backup flag,
and per-user local cache version tracking (stale detection + Get Latest / Get Specific Version)."""
from __future__ import annotations

import json


def _root(admin):
    return next(f["id"] for f in admin.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def _upload(client, folder_id, name, content=b"v1-cad-data"):
    r = client.call("POST", "/api/documents/upload", files={"file": (name, content)},
                    fields={"folder_id": folder_id})
    assert r["errors"] == [], r["errors"]
    return r["documents"][0]


def test_lock_metadata_and_force_undo_checkout_notifies_and_flags_backup(kosha):
    admin = kosha.client()
    lead = kosha.add_user("lc-lead", "engineer")
    eng1 = kosha.add_user("lc-eng1", "engineer")
    eng2 = kosha.add_user("lc-eng2", "engineer")

    root = _root(admin)
    lead_id = next(u["id"] for u in admin.call("GET", "/api/users")["users"] if u["username"] == "lc-lead")
    eng1_id = next(u["id"] for u in admin.call("GET", "/api/users")["users"] if u["username"] == "lc-eng1")
    folder = admin.call("POST", "/api/folders", {
        "parent_id": root, "name": "Powertrain", "lead_user_id": lead_id,
    })["folder"]["id"]

    doc = _upload(eng1, folder, "PT-100-001 Rotor.dxf")

    # Checkout captures lock_reason, machine_name, locked_by, locked_at
    co = eng1.call("POST", f"/api/documents/{doc['id']}/checkout", {
        "lock_reason": "Updating stator airgap", "machine_name": "CAD-WS-04",
    })
    assert co["locked_by"] == eng1_id
    assert co["locked_by_name"] == "Lc-Eng1"
    assert co["locked_at"]
    assert co["lock_reason"] == "Updating stator airgap"
    assert co["machine_name"] == "CAD-WS-04"

    det = eng2.call("GET", f"/api/documents/{doc['id']}")
    assert det["lock_reason"] == "Updating stator airgap"
    assert det["machine_name"] == "CAD-WS-04"
    assert det["actions"]["force_undo_checkout"]["ok"] is False

    # Regular peer cannot force-unlock
    eng2.call("POST", f"/api/documents/{doc['id']}/undo-checkout", {"force": True}, expect=403)

    # Subsystem lead CAN force-unlock with notification + keep_local_backup
    assert lead.call("GET", f"/api/documents/{doc['id']}")["actions"]["force_undo_checkout"]["ok"] is True
    unlocked = lead.call("POST", f"/api/documents/{doc['id']}/undo-checkout", {
        "force": True, "keep_local_backup": True, "reason": "Hotfix needed before track test",
    })
    assert unlocked["locked_by"] is None
    assert unlocked["lock_reason"] == ""
    assert unlocked["machine_name"] == ""

    # Displaced engineer received automatic notification and backup_pending flag
    notes = eng1.call("GET", "/api/notifications")["notifications"]
    assert any(n["kind"] == "lock" and "force-unlocked" in n["title"] and "backup file" in n["title"] for n in notes), notes
    cache = eng1.call("GET", f"/api/documents/{doc['id']}")["local_cache"]
    assert cache is not None and cache["backup_pending"] is True

    # Admin can also force-unlock across any folder (and opt out of local backup)
    eng2.call("POST", f"/api/documents/{doc['id']}/checkout", {
        "lock_reason": "CAD cleanup", "machine_name": "LAPTOP-9",
    })
    admin.call("POST", f"/api/documents/{doc['id']}/undo-checkout", {
        "force": True, "keep_local_backup": False, "reason": "Admin release",
    })
    assert eng2.call("GET", "/api/notifications")["unread"] >= 1
    assert eng2.call("GET", f"/api/documents/{doc['id']}")["checked_out_by"] is None


def test_local_cache_version_tracking_stale_detection_and_get_version(kosha):
    admin = kosha.client()
    eng1 = kosha.add_user("ws-eng1", "engineer")
    eng2 = kosha.add_user("ws-eng2", "engineer")
    root = _root(admin)

    # Check in v1 via add-in with machine tracking
    r1 = eng1.call("POST", "/api/addin/checkin", files={"file": ("Bracket.dxf", b"v1-bytes")}, fields={
        "folder": "Kosha/Products", "comment": "Initial v1", "props": json.dumps({}),
        "machine_name": "DESKTOP-1", "local_path": r"C:\WS\Bracket.dxf",
    })
    doc_id = r1["id"]

    # eng2 downloads v1 with track=1 and machine_name -> local_version = 1
    body1, _ = eng2.call("GET", f"/api/documents/{doc_id}/file?track=1&machine_name=LAPTOP-2", raw=True)
    assert body1 == b"v1-bytes"
    d2_v1 = eng2.call("GET", f"/api/documents/{doc_id}?machine_name=LAPTOP-2")
    v1_id = d2_v1["latest_version_id"]
    assert d2_v1["local_cache"]["file_version_id"] == v1_id
    assert d2_v1["local_cache"]["local_version"] == 1
    assert d2_v1["local_cache"]["stale"] is False

    # eng1 advances document to v2 and v3
    for i, data in [(2, b"v2-bytes"), (3, b"v3-bytes")]:
        eng1.call("POST", f"/api/documents/{doc_id}/checkout", {"machine_name": "DESKTOP-1", "lock_reason": f"v{i}"})
        eng1.call("POST", f"/api/documents/{doc_id}/checkin", files={"file": ("Bracket.dxf", data)}, fields={
            "comment": f"rev {i}", "machine_name": "DESKTOP-1",
        })

    # eng2 checks document & /api/addin/status & /api/workspace/status -> flagged Stale Local File (Local: v1 | Server: v3)
    d2_stale = eng2.call("GET", f"/api/documents/{doc_id}?machine_name=LAPTOP-2")
    assert d2_stale["latest_version_id"] != v1_id
    assert d2_stale["local_cache"]["stale"] is True
    assert d2_stale["local_cache"]["stale_label"] == "Stale Local File (Local: v1 | Server: v3)"

    addin_s = eng2.call("GET", "/api/addin/status?folder=Kosha/Products&filename=Bracket.dxf&machine_name=LAPTOP-2")
    assert addin_s["local_cache"]["stale_label"] == "Stale Local File (Local: v1 | Server: v3)"

    ws = eng2.call("GET", "/api/workspace/status?machine_name=LAPTOP-2")["files"]
    assert len(ws) == 1
    assert ws[0]["stale"] is True
    assert ws[0]["stale_label"] == "Stale Local File (Local: v1 | Server: v3)"

    # Get Specific Version (v2) -> downloads v2 bytes and updates local_version=2 (still stale vs v3)
    body2, _ = eng2.call("GET", f"/api/documents/{doc_id}/file?version=2&track=1&machine_name=LAPTOP-2", raw=True)
    assert body2 == b"v2-bytes"
    assert eng2.call("GET", f"/api/documents/{doc_id}?machine_name=LAPTOP-2")["local_cache"]["stale_label"] == \
        "Stale Local File (Local: v2 | Server: v3)"

    # Get Latest -> downloads v3 bytes and clears stale flag
    body3, _ = eng2.call("GET", f"/api/documents/{doc_id}/file?track=1&machine_name=LAPTOP-2", raw=True)
    assert body3 == b"v3-bytes"
    synced = eng2.call("GET", f"/api/documents/{doc_id}?machine_name=LAPTOP-2")["local_cache"]
    assert synced["stale"] is False
    assert synced["local_version"] == 3
    assert synced["file_version_id"] == synced["server_version_id"]

    # Explicit PUT /api/documents/{id}/local-version can also roll local cache record back
    upd = eng2.call("PUT", f"/api/documents/{doc_id}/local-version", {
        "file_version_id": v1_id, "machine_name": "LAPTOP-2",
    })["local_cache"]
    assert upd["local_version"] == 1
    assert upd["stale"] is True
