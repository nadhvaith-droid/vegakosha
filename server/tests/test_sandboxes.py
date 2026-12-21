# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end tests for lightweight Copy-on-Write Sandboxes (create, iterate, promote to trunk, archive)."""


def _root_id(c):
    return next(f["id"] for f in c.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_sandbox_copy_on_write_iterate_promote_and_archive(kosha):
    admin = kosha.client()
    eng1 = kosha.add_user("sb-eng1", "engineer")
    eng2 = kosha.add_user("sb-eng2", "engineer")
    root = _root_id(admin)
    fld = eng1.call("POST", "/api/folders", {"parent_id": root, "name": "Aero-Sandbox"})["folder"]["id"]

    wing = eng1.call("POST", "/api/documents/upload",
                     files={"file": ("AER-300 Front Wing.SLDPRT", b"trunk-v1-bytes")},
                     fields={"folder_id": fld, "part_number": "AER-300"})["documents"][0]

    # Create sandbox -> trunk stays unlocked (checked_out_by is None)
    sb = eng1.call("POST", "/api/sandboxes", {
        "name": "High-Downforce Flap Study",
        "source_folder_id": fld,
    })["sandbox"]
    assert sb["status"] == "active" and sb["total_files"] == 1 and sb["dirty_files"] == 0
    trunk_det = eng1.call("GET", f"/api/documents/{wing['id']}")
    assert trunk_det["checked_out_by"] is None

    sf = sb["files"][0]
    # Teammate checks out trunk and releases a lock? Wait: iterate in sandbox while trunk isn't locked
    sb = eng1.call("POST", f"/api/sandboxes/{sb['id']}/files/{sf['id']}/checkin",
                   files={"file": ("AER-300 Front Wing.SLDPRT", b"sandbox-v2-cfd-experiment")},
                   fields={"comment": "Added Gurney flap"})["sandbox"]
    assert sb["dirty_files"] == 1 and sb["files"][0]["dirty"] == 1

    # Verify trunk still has v1 while sandbox download serves experiment bytes
    dl_sb, _ = eng1.call("GET", f"/api/sandboxes/{sb['id']}/files/{sf['id']}/download", raw=True)
    assert dl_sb == b"sandbox-v2-cfd-experiment"
    assert eng1.call("GET", f"/api/documents/{wing['id']}")["version"] == 1

    # If teammate holds lock on trunk, Promote to Trunk is cleanly refused with 409
    eng2.call("POST", f"/api/documents/{wing['id']}/checkout", {"reason": "Holding trunk momentarily"})
    eng1.call("POST", f"/api/sandboxes/{sb['id']}/promote", {}, expect=409)
    eng2.call("POST", f"/api/documents/{wing['id']}/undo-checkout", {})

    # Promote to Trunk -> creates trunk v2 with sandbox bytes and marks sandbox promoted
    prom = eng1.call("POST", f"/api/sandboxes/{sb['id']}/promote", {"comment": "Promote validated flap"})
    assert prom["sandbox"]["status"] == "promoted"
    assert prom["promoted_documents"][0]["version"] == 2
    trunk_v2_bytes, _ = eng1.call("GET", f"/api/documents/{wing['id']}/file", raw=True)
    assert trunk_v2_bytes == b"sandbox-v2-cfd-experiment"

    # Second sandbox -> Archive discards without touching trunk
    sb2 = eng1.call("POST", "/api/sandboxes", {"name": "Discardable Idea", "source_folder_id": fld})["sandbox"]
    eng1.call("POST", f"/api/sandboxes/{sb2['id']}/files/{sb2['files'][0]['id']}/checkin",
              files={"file": ("AER-300 Front Wing.SLDPRT", b"discard-me")})
    arch = eng1.call("POST", f"/api/sandboxes/{sb2['id']}/archive", {})["sandbox"]
    assert arch["status"] == "archived"
    assert eng1.call("GET", f"/api/documents/{wing['id']}")["version"] == 2
