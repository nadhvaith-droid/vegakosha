# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for:
1. Cross-project reference closure in GET /api/workspace/manifest and POST /api/documents/push-order
2. Auto-prefix generation for custom project subsystems
3. Legacy rescue helpers: Candidate Master Assembly Finder & optional bom_lines.hardware_status
4. Phase-2 external inventory integration contract (API keys + stable item_uuid/make_or_buy/hardware_status + webhooks)."""
from __future__ import annotations


def _root_id(admin) -> int:
    folders = admin.call("GET", "/api/folders")["folders"]
    return next(f["id"] for f in folders if f.get("parent_id") is None)


def _mk_folder(admin, parent_id: int, name: str) -> int:
    folders = admin.call("GET", "/api/folders")["folders"]
    for f in folders:
        if f.get("parent_id") == parent_id and f.get("name", "").lower() == name.lower():
            return f["id"]
    return admin.call("POST", "/api/folders", {"name": name, "parent_id": parent_id})["folder"]["id"]


def test_cross_project_reference_closure_manifest_and_push_order(kosha):
    admin = kosha.client()
    root = _root_id(admin)
    projs = _mk_folder(admin, root, "Projects")
    pa = _mk_folder(admin, projs, "PRJ-A")
    pa_bay = _mk_folder(admin, pa, "PayloadBay")
    pb = _mk_folder(admin, projs, "PRJ-B")
    pb_can = _mk_folder(admin, pb, "CanSat")

    # Project A has referenced envelope AND unrelated file
    env_doc = admin.call("POST", "/api/documents/upload", fields={"folder_id": str(pa_bay)},
                         files={"file": ("PA-100-001 Envelope.sldprt", b"ENV-BYTES")})["documents"][0]
    unrel_doc = admin.call("POST", "/api/documents/upload", fields={"folder_id": str(pa_bay)},
                           files={"file": ("PA-100-999 Unrelated.sldprt", b"UNREL-BYTES")})["documents"][0]

    # Project B assembly references Project A envelope
    asm_doc = admin.call("POST", "/api/documents/upload", fields={"folder_id": str(pb_can)},
                         files={"file": ("PB-100-000 CanSat.sldasm", b"ASM-BYTES")})["documents"][0]
    admin.call("POST", f"/api/documents/{asm_doc['id']}/references", {
        "references": [{"filename": env_doc["filename"]}],
    })

    # Manifest scoped ONLY to Project B's CanSat folder MUST pull PA-100-001 Envelope ReadOnly, NOT Unrelated
    man = admin.call("GET", f"/api/workspace/manifest?folder_id={pb_can}")
    by_id = {f["document_id"]: f for f in man["files"]}
    assert asm_doc["id"] in by_id and by_id[asm_doc["id"]]["scope_role"] == "primary"
    assert env_doc["id"] in by_id
    assert by_id[env_doc["id"]]["scope_role"] == "reference_closure"
    assert by_id[env_doc["id"]]["read_only"] is True
    assert by_id[env_doc["id"]]["relative_path"] == "Projects/PRJ-A/PayloadBay/PA-100-001 Envelope.sldprt"
    assert unrel_doc["id"] not in by_id

    # push-order reports server-existing cross-project references cleanly
    po = admin.call("POST", "/api/documents/push-order", {
        "files": [{"filename": "PB-100-000 CanSat.sldasm", "local_refs": ["PA-100-001 Envelope.sldprt"]}],
    })
    assert any(r["document_id"] == env_doc["id"] and r["read_only"] is True for r in po["referenced_server_files"])


def test_auto_prefix_for_custom_project_subsystems(kosha):
    admin = kosha.client()
    root = _root_id(admin)
    projs = _mk_folder(admin, root, "Projects")
    pc = _mk_folder(admin, projs, "PRJ-C")
    f_motion = _mk_folder(admin, pc, "Motion")
    f_curing = _mk_folder(admin, pc, "Curing")

    p_mot = admin.call("POST", "/api/numbering/preview", {"folder_id": f_motion, "part_class": "Part"})
    p_cur = admin.call("POST", "/api/numbering/preview", {"folder_id": f_curing, "part_class": "Part"})
    assert p_mot["part_number"].startswith("MOT-100-")
    assert p_cur["part_number"].startswith("CUR-100-")

    # Collision check: second subsystem starting with "Mot..." gets unique prefix (e.g. MOTO)
    f_motor = _mk_folder(admin, pc, "Motors")
    p_mtr = admin.call("POST", "/api/numbering/preview", {"folder_id": f_motor, "part_class": "Part"})
    assert p_mtr["prefix"] != p_mot["prefix"]
    assert p_mtr["prefix"].startswith("MOT")


def test_master_assembly_finder_and_bom_hardware_status_contract(kosha):
    admin = kosha.client()
    root = _root_id(admin)
    triage = _mk_folder(admin, root, "PRJ-D-Triage")

    # Build hierarchy: master.sldasm -> sub.sldasm -> part.sldprt
    d_part = admin.call("POST", "/api/documents/upload", fields={"folder_id": str(triage)},
                        files={"file": ("part.sldprt", b"P1")})["documents"][0]
    d_sub = admin.call("POST", "/api/documents/upload", fields={"folder_id": str(triage)},
                       files={"file": ("sub.sldasm", b"S1")})["documents"][0]
    d_master = admin.call("POST", "/api/documents/upload", fields={"folder_id": str(triage)},
                          files={"file": ("master.sldasm", b"M1")})["documents"][0]
    admin.call("POST", f"/api/documents/{d_sub['id']}/references", {
        "references": [{"filename": "part.sldprt"}],
    })
    admin.call("POST", f"/api/documents/{d_master['id']}/references", {
        "references": [{"filename": "sub.sldasm"}],
    })

    ra = admin.call("GET", f"/api/files/root-assemblies?folder_id={triage}")
    cands = ra["candidates"]
    assert cands[0]["filename"] == "master.sldasm"
    assert cands[0]["is_root"] is True and cands[0]["total_descendants"] == 2
    assert cands[1]["filename"] == "sub.sldasm" and cands[1]["is_root"] is False

    # BOM hardware_status round-trip + external inventory contract fields
    parent = admin.call("POST", "/api/items", {"part_number": "D-100-000", "description": "Legacy Top"})["item"]
    child = admin.call("POST", "/api/items", {"part_number": "D-100-001", "description": "Legacy Bracket", "make_buy": "make"})["item"]
    assert parent["item_uuid"] and child["item_uuid"]

    bid = admin.call("POST", "/api/boms", {"item_id": parent["id"]})["bom_id"]
    admin.call("PUT", f"/api/boms/{bid}/lines", {
        "lines": [{"item_id": child["id"], "qty": 2, "hardware_status": "missing_unaccounted"}],
    })
    bom_data = admin.call("GET", f"/api/boms/{bid}")
    assert bom_data["bom"]["item_uuid"] == parent["item_uuid"]
    line = bom_data["lines"][0]
    assert line["item_uuid"] == child["item_uuid"]
    assert line["hardware_status"] == "missing_unaccounted"
    assert line["make_or_buy"] == "make"

    # GET /api/items and GET /api/items/by-uuid/{uuid} expose stable contract fields
    by_uuid = admin.call("GET", f"/api/items/by-uuid/{child['item_uuid']}")["item"]
    assert by_uuid["item_uuid"] == child["item_uuid"]
    assert by_uuid["part_number"] == "D-100-001"
    assert by_uuid["hardware_status"] == "missing_unaccounted"
    assert by_uuid["make_or_buy"] == "make"

    # Scoped Service Account API key can read items & BOMs
    svc = admin.call("POST", "/api/users", {
        "username": "inv_sync", "full_name": "Inventory Bot", "role": "engineer", "kind": "service",
        "password": "StrongServicePassword#2026",
    })["user"]
    key_obj = admin.call("POST", f"/api/users/{svc['id']}/api-keys", {
        "name": "Inventory Read", "scopes": ["items:read", "boms:read"],
    })
    token = key_obj["key"]["key"] if isinstance(key_obj.get("key"), dict) else key_obj["key"]
    hdrs = {"Authorization": f"Bearer {token}"}
    from harness import Client
    bot = Client(kosha.base, token=token)
    assert bot.call("GET", f"/api/items/by-uuid/{child['item_uuid']}", headers=hdrs)["item"]["hardware_status"] == "missing_unaccounted"
    assert bot.call("GET", f"/api/boms/{bid}", headers=hdrs)["lines"][0]["item_uuid"] == child["item_uuid"]
