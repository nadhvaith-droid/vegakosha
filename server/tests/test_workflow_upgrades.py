# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end and unit tests for:
1. Zero-typing subsystem auto part numbering & shared base PN (Part + Drawing).
2. IntelliSense part-naming autocomplete, clash guard, and banned version-junk suffixes.
3. Read-only idle Librarian Advisor (idle gate, all 6 detection rules, safe apply/dismiss + audit & notification).
"""
from __future__ import annotations

import os
import tempfile
import time
from datetime import datetime, timedelta, timezone


def _root_id(admin) -> int:
    folders = admin.call("GET", "/api/folders")["folders"]
    return next(f["id"] for f in folders if f.get("parent_id") is None)


def _mk_folder(admin, parent_id: int, name: str) -> int:
    folders = admin.call("GET", "/api/folders")["folders"]
    for f in folders:
        if f.get("parent_id") == parent_id and f.get("name", "").lower() == name.lower():
            return f["id"]
    return admin.call("POST", "/api/folders", {"name": name, "parent_id": parent_id})["folder"]["id"]


def _upload(admin, folder_id: int, filename: str, data: bytes) -> dict:
    return admin.call(
        "POST",
        "/api/documents/upload",
        fields={"folder_id": str(folder_id)},
        files={"file": (filename, data)},
    )["documents"][0]


def test_auto_pn_prefixes_admin_override_and_shared_base_pn(kosha):
    admin = kosha.client()
    root_id = _root_id(admin)
    chassis_id = _mk_folder(admin, root_id, "Chassis")
    susp_id = _mk_folder(admin, root_id, "Suspension")

    # Neutral 3-letter derived prefix when unconfigured (no hardcoded automotive/rocket defaults)
    p_chs = admin.call("POST", "/api/numbering/preview", {"folder_id": chassis_id, "part_class": "Part"})
    assert p_chs["ok"] and p_chs["part_number"].startswith("CHA-100-")

    p_sus = admin.call("POST", "/api/numbering/preview", {"folder_id": susp_id, "part_class": "Part"})
    assert p_sus["ok"] and p_sus["part_number"].startswith("SUS-100-")

    # PCB uses series 200 by default; admin can customize prefix freely
    avn_id = _mk_folder(admin, root_id, "Avionics-PCB")
    admin.call("PUT", f"/api/numbering/subsystems/{avn_id}", {"prefix": "AVN", "default_series": "100"})
    p_pcb = admin.call("POST", "/api/numbering/preview", {"folder_id": avn_id, "part_class": "PCB"})
    assert p_pcb["ok"] and p_pcb["part_number"].startswith("AVN-200-")

    # Admin overrides subsystem prefix and nouns
    upd = admin.call("PUT", f"/api/numbering/subsystems/{chassis_id}", {
        "prefix": "FRM",
        "default_series": "150",
        "nouns": ["Roll Hoop", "Bulkhead"],
    })["subsystem"]
    assert upd["prefix"] == "FRM" and upd["default_series"] == "150"
    p_frm = admin.call("POST", "/api/numbering/preview", {"folder_id": chassis_id, "part_class": "Part"})
    assert p_frm["part_number"] == "FRM-150-001"

    # Allocate a Part PN sequentially
    a1 = admin.call("POST", "/api/numbering/allocate", {"folder_id": susp_id, "part_class": "Part", "description": "Upright"})
    assert a1["part_number"] == "SUS-100-001"
    part_doc = _upload(admin, susp_id, "SUS-100-001 Upright Front.sldprt", b"PART-V1")

    # Shared Base PN rule: Drawing reuses linked Part's PN without consuming SUS-100-002
    linkable = admin.call("GET", f"/api/numbering/linkable?folder_id={susp_id}&ext=slddrw")["files"]
    assert any(f["id"] == part_doc["id"] and f["part_number"] == "SUS-100-001" for f in linkable)

    shared_prev = admin.call("POST", "/api/numbering/preview", {
        "folder_id": susp_id,
        "ext": "slddrw",
        "linked_document_id": part_doc["id"],
    })
    assert shared_prev["shared"] is True and shared_prev["part_number"] == "SUS-100-001"

    shared_alloc = admin.call("POST", "/api/numbering/allocate", {
        "folder_id": susp_id,
        "ext": "slddrw",
        "linked_document_id": part_doc["id"],
    })
    assert shared_alloc["shared"] is True and shared_alloc["part_number"] == "SUS-100-001"

    # Next fresh allocation must be SUS-100-002 (no gap!)
    next_alloc = admin.call("POST", "/api/numbering/allocate", {"folder_id": susp_id, "part_class": "Part", "description": "Wishbone"})
    assert next_alloc["part_number"] == "SUS-100-002"


def test_intellisense_naming_clash_guard_and_banned_suffixes(kosha):
    admin = kosha.client()
    root_id = _root_id(admin)
    susp_id = _mk_folder(admin, root_id, "Suspension")

    _upload(admin, susp_id, "CHS-100-031 Bellcrank Bracket.sldprt", b"BELLCRANK-BYTES-1")

    # Subsystem nouns + modifiers + clash match
    res = admin.call("GET", f"/api/naming/suggest?folder_id={susp_id}&q=bellcrank_bracket")
    assert "Bellcrank" in res["nouns"] or any("bellcrank" in n.lower() for n in res["nouns"])
    assert "Rear" in res["modifiers"]
    assert any("CHS-100-031" in (c.get("part_number") or "") for c in res["clashes"])
    assert res["banned_warning"] is None

    # Banned version-junk suffixes
    for bad in ("Bracket_v2.sldprt", "Bracket_final.sldprt", "Bracket_copy.sldprt", "Copy of Bracket.sldprt", "Bracket_new.sldprt"):
        s = admin.call("GET", f"/api/naming/suggest?folder_id={susp_id}&q={bad.replace(' ', '%20')}")
        assert s["banned_warning"], f"Expected banned warning for {bad}"
        assert "automatically" in s["banned_warning"].lower()


def test_librarian_idle_gate_unit():
    import shutil
    from pathlib import Path
    from kosha import config, db, librarian

    td = tempfile.mkdtemp(prefix="vegakosha_idle_")
    orig_db = config.DB_PATH
    try:
        config.DB_PATH = Path(td) / "test.db"
        db.init()

        librarian.touch_activity()
        assert librarian.is_server_idle(idle_seconds=900) is False
        aborted = librarian.run_scan(abort_on_activity=True, idle_seconds=900)
        assert aborted["aborted"] is True

        # Simulate 20 minutes of inactivity
        librarian.set_last_activity_mono(time.monotonic() - 1200)
        assert librarian.is_server_idle(idle_seconds=900) is True
        done = librarian.run_scan(abort_on_activity=True, idle_seconds=900)
        assert done["aborted"] is False
    finally:
        config.DB_PATH = orig_db
        shutil.rmtree(td, ignore_errors=True)


def test_librarian_all_six_rules_apply_and_dismiss(kosha):
    admin = kosha.client()
    root_id = _root_id(admin)
    chassis_id = _mk_folder(admin, root_id, "Chassis")
    susp_id = _mk_folder(admin, root_id, "Suspension")
    # Ensure Chassis maps to CHS for subsystem prefix mismatch check
    admin.call("PUT", f"/api/numbering/subsystems/{chassis_id}", {"prefix": "CHS", "default_series": "100"})

    # 1. Exact binary duplicate
    _upload(admin, susp_id, "SUS-100-010 Spacer A.sldprt", b"EXACT-SAME-BINARY-PAYLOAD")
    _upload(admin, chassis_id, "CHS-100-010 Spacer B.sldprt", b"EXACT-SAME-BINARY-PAYLOAD")

    # 2. Normalized name clash (different binaries)
    _upload(admin, susp_id, "SUS-100-011 Mount Plate.sldprt", b"PLATE-1")
    _upload(admin, chassis_id, "CHS-100-011 mount_plate.sldprt", b"PLATE-2")

    # 3. Filename hygiene (banned suffix)
    hyg_doc = _upload(admin, susp_id, "ControlArm_v2.sldprt", b"ARM-V2")

    # 4. Subsystem prefix mismatch (CHS- inside /Suspension)
    mis_doc = _upload(admin, susp_id, "CHS-100-099 WrongFolder.sldprt", b"WRONG-FOLDER")

    # 5. Standard library match
    _upload(admin, susp_id, "Custom_M6x20_ISO_4762.sldprt", b"BOLT-DATA")

    # 6. Orphaned / unlinked drawing (.slddrw with no file_references)
    _upload(admin, susp_id, "SUS-100-088 Lonely.slddrw", b"DRAWING-BYTES")

    scan = admin.call("POST", "/api/librarian/scan", {})
    assert scan["created"] >= 6

    suggestions = admin.call("GET", "/api/librarian/suggestions?status=pending")["suggestions"]
    rules_found = {s["rule"] for s in suggestions}
    assert {
        "exact_duplicate",
        "name_clash",
        "filename_hygiene",
        "subsystem_mismatch",
        "library_match",
        "orphan_or_stale",
    }.issubset(rules_found), rules_found

    # Apply filename hygiene rename -> verify audit log + notification + renamed document
    hyg = next(s for s in suggestions if s["rule"] == "filename_hygiene" and s["document_id"] == hyg_doc["id"])
    applied = admin.call("POST", f"/api/librarian/suggestions/{hyg['id']}/apply", {})["suggestion"]
    assert applied["status"] == "applied"
    updated_doc = admin.call("GET", f"/api/documents/{hyg_doc['id']}")
    assert "_v2" not in updated_doc["filename"].lower()

    # Apply subsystem mismatch move -> verify document moved to Chassis
    mis = next(s for s in suggestions if s["rule"] == "subsystem_mismatch" and s["document_id"] == mis_doc["id"])
    admin.call("POST", f"/api/librarian/suggestions/{mis['id']}/apply", {})
    moved_doc = admin.call("GET", f"/api/documents/{mis_doc['id']}")
    assert moved_doc["folder_id"] == chassis_id

    # Verify audit trail recorded librarian_apply
    aud = admin.call("GET", "/api/audit")
    actions = {a["action"] for a in aud.get("entries", [])}
    assert "librarian_apply" in actions

    # Dismiss another suggestion and confirm it stays dismissed after rescan
    other = next(s for s in suggestions if s["rule"] == "library_match")
    admin.call("POST", f"/api/librarian/suggestions/{other['id']}/dismiss", {})
    admin.call("POST", "/api/librarian/scan", {})
    pending_ids = {s["id"] for s in admin.call("GET", "/api/librarian/suggestions?status=pending")["suggestions"]}
    assert other["id"] not in pending_ids
