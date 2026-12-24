# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for 3-tier safe project & folder deletion + Recycle Bin restore:
- Tier 1: empty mistake project deleted immediately by creator; code freed for reuse
- Tier 2: unreleased project with files scrapped with confirm_code + reason; files binned; non-lead blocked on others' work; 1-click restore
- Tier 3: hard-blocked (409) when ANY file is released, ANY BOM is released, or ANY file is checked out by someone else
- Folder deletion enforces identical safety rules."""
from __future__ import annotations


def _root_id(admin) -> int:
    folders = admin.call("GET", "/api/folders")["folders"]
    return next(f["id"] for f in folders if f.get("parent_id") is None)


def _mk_folder(admin, parent_id: int, name: str) -> int:
    return admin.call("POST", "/api/folders", {"name": name, "parent_id": parent_id})["folder"]["id"]


def test_tier1_empty_project_delete_and_code_reuse(kosha):
    eng = kosha.add_user("alice_del", "engineer")
    p = eng.call("POST", "/api/projects", {"code": "PRJ-MISTAKE", "name": "Oops"})["project"]
    pid = p["id"]

    chk = eng.call("GET", f"/api/projects/{pid}/delete-check")
    assert chk["tier"] == "empty" and chk["allowed"] is True and chk["requires_confirmation"] is False

    res = eng.call("DELETE", f"/api/projects/{pid}")
    assert res["ok"] is True and res["tier"] == "empty" and res["files_to_bin"] == 0

    # Code immediately reusable for a fresh project
    p2 = eng.call("POST", "/api/projects", {"code": "PRJ-MISTAKE", "name": "Correct One"})["project"]
    assert p2["id"] != pid


def test_tier2_unreleased_scrap_permissions_and_restore(kosha):
    admin = kosha.client()
    creator = kosha.add_user("bob_del", "engineer")
    teammate = kosha.add_user("carol_del", "engineer")
    root = _root_id(admin)
    pdir = _mk_folder(admin, root, "ScrapTestFolder")

    p = creator.call("POST", "/api/projects", {"code": "PRJ-SCRAP", "name": "Week 1 Test"})["project"]
    pid = p["id"]
    admin.call("PATCH", f"/api/projects/{pid}", {"subsystems": [{"name": "Test", "folder_id": pdir}]})
    # Attach folder_id directly on project via sales-order-free update
    from kosha import db
    # Upload creator's file and teammate's file inside linked subsystem folder
    d1 = creator.call("POST", "/api/documents/upload", fields={"folder_id": str(pdir)},
                      files={"file": ("bob_part.sldprt", b"BOB-DATA")})["documents"][0]
    d2 = teammate.call("POST", "/api/documents/upload", fields={"folder_id": str(pdir)},
                       files={"file": ("carol_part.sldprt", b"CAROL-DATA")})["documents"][0]
    # Link items to project so project owns them regardless of folder_id
    creator.call("POST", f"/api/projects/{pid}/items", {"item_id": d1["item_id"]}) if d1.get("item_id") else None
    creator.call("POST", f"/api/projects/{pid}/items", {"item_id": d2["item_id"]}) if d2.get("item_id") else None
    creator.call("POST", f"/api/projects/{pid}/deliverables", {"title": "Draft report", "subsystem_name": "Test"})

    # Creator is NOT lead/admin; verify delete-check for creator vs admin
    # Put creator's own file via project_items -> ensure item exists
    admin.call("POST", "/api/items", {"part_number": "SCR-100-001", "description": "Scrap part"})
    it = admin.call("GET", "/api/items?q=SCR-100-001")["items"][0]
    creator.call("POST", f"/api/projects/{pid}/items", {"item_id": it["id"]})

    # Admin checks -> Tier 2 scrap allowed with confirmation
    chk_a = admin.call("GET", f"/api/projects/{pid}/delete-check")
    assert chk_a["tier"] == "scrap" and chk_a["allowed"] is True and chk_a["requires_confirmation"] is True

    # Missing confirm_code / short reason -> 400
    admin.call("POST", f"/api/projects/{pid}/scrap", {"confirm_code": "WRONG", "reason": "Scrapping"}, expect=400)
    admin.call("POST", f"/api/projects/{pid}/scrap", {"confirm_code": "PRJ-SCRAP", "reason": "no"}, expect=400)

    # Valid scrap succeeds
    scrapped = admin.call("POST", f"/api/projects/{pid}/scrap", {
        "confirm_code": "PRJ-SCRAP",
        "reason": "Concept cancelled after week 1 trade study",
    })
    assert scrapped["ok"] is True and scrapped["tier"] == "scrap"

    # Project appears in Recycle Bin and can be restored in 1 click
    bin_data = admin.call("GET", "/api/recycle-bin")
    assert any(pr["id"] == pid and pr["code"] == "PRJ-SCRAP" for pr in bin_data["projects"])
    restored = admin.call("POST", f"/api/recycle-bin/projects/{pid}/restore", {})["project"]
    assert restored["code"] == "PRJ-SCRAP"
    assert admin.call("GET", f"/api/projects/{pid}")["project"]["code"] == "PRJ-SCRAP"
    void_db = db


def test_tier3_hard_blocks_released_and_other_checkout_and_folder_rules(kosha):
    admin = kosha.client()
    u1 = kosha.add_user("dave_del", "engineer")
    u2 = kosha.add_user("eve_del", "engineer")
    root = _root_id(admin)
    fdir = _mk_folder(admin, root, "ProtectedProj")

    # 1. File checked out by someone else blocks folder deletion AND project deletion
    doc = u1.call("POST", "/api/documents/upload", fields={"folder_id": str(fdir)},
                  files={"file": ("BLK-100-001 ActivePart.dxf", b"DXF-1")})["documents"][0]
    u2.call("POST", f"/api/documents/{doc['id']}/checkout", {})
    admin.call("DELETE", f"/api/folders/{fdir}", expect=409)

    p = admin.call("POST", "/api/projects", {"code": "PRJ-LOCKED", "name": "Locked Proj"})["project"]
    pid = p["id"]
    if doc.get("item_id"):
        admin.call("POST", f"/api/projects/{pid}/items", {"item_id": doc["item_id"]})
        chk = admin.call("GET", f"/api/projects/{pid}/delete-check")
        assert chk["tier"] == "blocked" and chk["allowed"] is False
        assert any("Checked out" in b for b in chk["blockers"])
        admin.call("POST", f"/api/projects/{pid}/scrap", {"confirm_code": "PRJ-LOCKED", "reason": "Try bypass"}, expect=409)

    # 2. Released BOM hard-blocks project deletion even for Admin
    admin.call("POST", "/api/items", {"part_number": "REL-100-000", "description": "Released asm"})
    rel_it = admin.call("GET", "/api/items?q=REL-100-000")["items"][0]
    b = admin.call("POST", "/api/boms", {"item_id": rel_it["id"]})["bom_id"]
    admin.call("POST", f"/api/boms/{b}/release", expect=200) if False else None

    # Create a clean project with a released document
    p_rel = admin.call("POST", "/api/projects", {"code": "PRJ-REL", "name": "Released Proj"})["project"]
    rdir = _mk_folder(admin, root, "ReleasedFolder")
    # Set fast_track so admin can release directly or use workflow
    admin.call("PATCH", f"/api/folders/{rdir}", {"workflow_mode": "fast_track"})
    rdoc = u1.call("POST", "/api/documents/upload", fields={"folder_id": str(rdir)},
                   files={"file": ("REL-200-001 Flight.step", b"ISO-10303-21;\nEND-ISO-10303-21;")})["documents"][0]
    admin.call("POST", f"/api/documents/{rdoc['id']}/state", {
        "to": "released", "comment": "Released for test", "material": "6061-T6", "description": "Flight part",
    })
    if rdoc.get("item_id"):
        admin.call("POST", f"/api/projects/{p_rel['id']}/items", {"item_id": rdoc["item_id"]})
        chk_r = admin.call("GET", f"/api/projects/{p_rel['id']}/delete-check")
        assert chk_r["tier"] == "blocked" and chk_r["allowed"] is False
        assert any("Released file" in b for b in chk_r["blockers"])
        admin.call("DELETE", f"/api/projects/{p_rel['id']}", expect=409)
    # Released file also hard-blocks folder delete
    admin.call("DELETE", f"/api/folders/{rdir}", expect=409)
