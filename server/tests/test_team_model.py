# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for general-purpose team model: custom subsystems, /Projects/<Code>/<Subsystem> resolution,
scoped sync API, stage gates & close-out gate, test campaigns, Review Pack ZIP (excluding Restricted),
deliverables, team health bottlenecks, and Admin optional feature toggles."""
from __future__ import annotations

import io
import zipfile
from datetime import date, timedelta


def _root_id(admin) -> int:
    folders = admin.call("GET", "/api/folders")["folders"]
    return next(f["id"] for f in folders if f.get("parent_id") is None)


def _mk_folder(admin, parent_id: int, name: str) -> int:
    folders = admin.call("GET", "/api/folders")["folders"]
    for f in folders:
        if f.get("parent_id") == parent_id and f.get("name", "").lower() == name.lower():
            return f["id"]
    return admin.call("POST", "/api/folders", {"name": name, "parent_id": parent_id})["folder"]["id"]


def test_custom_subsystems_zero_hardcoded_defaults_and_project_path_resolution(kosha):
    admin = kosha.client()
    root = _root_id(admin)
    projects_dir = _mk_folder(admin, root, "Projects")
    p1_dir = _mk_folder(admin, projects_dir, "PRJ-01")
    optics_dir = _mk_folder(admin, p1_dir, "Optics")
    sub_child = _mk_folder(admin, optics_dir, "Lenses")

    # Derived 3-letter prefix (no hardcoded automotive or rocket defaults)
    prev = admin.call("POST", "/api/numbering/preview", {"folder_id": sub_child, "part_class": "Part"})
    assert prev["subsystem"] == "Optics"
    assert prev["part_number"].startswith("OPT-100-")

    # Admin customizes prefix and canonical nouns
    admin.call("PUT", f"/api/numbering/subsystems/{optics_dir}", {
        "prefix": "LNS", "default_series": "300", "nouns": ["Collimator", "Mirror"],
    })
    prev2 = admin.call("POST", "/api/numbering/preview", {"folder_id": sub_child, "part_class": "Part"})
    assert prev2["part_number"] == "LNS-300-001"

    sug = admin.call("GET", f"/api/naming/suggest?folder_id={sub_child}&q=coll")
    assert "Collimator" in sug["nouns"]


def test_stage_gates_closeout_gate_test_campaigns_and_review_pack(kosha):
    admin = kosha.client()
    today = date.today()

    # Optional features default OFF
    me = admin.call("GET", "/api/auth/me")
    assert me["features"]["ecrs"] is False
    assert me["features"]["standin_delegation"] is False
    assert me["features"]["oem_refs"] is False
    assert me["features"]["transmittals"] is False
    assert me["features"]["office_addin"] is False

    # Admin toggles a feature on and customizes stage gates
    upd_f = admin.call("PUT", "/api/admin/features", {"ecrs": True})["features"]
    assert upd_f["ecrs"] is True and upd_f["transmittals"] is False
    admin.call("PUT", "/api/admin/stage-gates", {"stage_gates": ["Concept", "Design Review", "Build", "Done"]})

    # Create project
    p = admin.call("POST", "/api/projects", {
        "code": "PRJ-TEST-1",
        "name": "Validation Rig",
        "team_name": "Team Alpha",
        "stage_gate": "Concept",
        "next_gate_date": (today + timedelta(days=10)).isoformat(),
    })["project"]
    pid = p["id"]

    # Closing before close-out checklist complete MUST fail (400)
    admin.call("PATCH", f"/api/projects/{pid}", {"status": "closed"}, expect=400)

    # Link a public Input and a Restricted Input
    admin.call("POST", "/api/inputs", {
        "title": "Public Test Summary", "kind": "other", "note": "All telemetry nominal.",
        "confidentiality": "normal", "project_ids": [pid],
    })
    admin.call("POST", "/api/inputs", {
        "title": "Secret Vendor Quote", "kind": "other", "note": "CONFIDENTIAL-PRICE-99999",
        "confidentiality": "restricted", "project_ids": [pid],
    })

    # Log a Test Campaign
    tc = admin.call("POST", f"/api/projects/{pid}/tests", {
        "title": "Bench Test #1", "campaign_type": "Bench", "outcome": "Pass",
        "summary": "Verified seals.", "conducted_at": today.isoformat(),
    })["test_campaign"]
    assert tc["outcome"] == "Pass"

    # Mark archive exported -> now close-out checklist should pass!
    cl = admin.call("POST", f"/api/projects/{pid}/archive-export", {})
    assert cl["all_ok"] is True

    closed = admin.call("PATCH", f"/api/projects/{pid}", {"status": "closed"})["project"]
    assert closed["status"] == "closed"

    # Download Review Pack ZIP -> must include Public input & README, strictly EXCLUDE Restricted input & audit logs
    data, ctype = admin.call("GET", f"/api/projects/{pid}/review-pack", raw=True)
    assert "zip" in ctype
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = zf.namelist()
    assert "README.txt" in names
    assert "Master_BOM.csv" in names
    joined_names = " ".join(names)
    assert "Public Test Summary" in joined_names
    assert "Secret Vendor Quote" not in joined_names
    assert "audit" not in joined_names.lower()


def test_deliverables_team_health_and_scoped_sync(kosha):
    admin = kosha.client()
    root = _root_id(admin)
    projects_dir = _mk_folder(admin, root, "Projects")
    p1_dir = _mk_folder(admin, projects_dir, "PRJ-01")
    avn_dir = _mk_folder(admin, p1_dir, "Avionics")
    _mk_folder(admin, root, "Common-Library")

    p = admin.call("POST", "/api/projects", {
        "code": "PRJ-01-TH", "name": "Demo", "team_name": "Team Alpha",
        "stage_gate": "CDR", "next_gate_date": (date.today() + timedelta(days=5)).isoformat(),
    })["project"]
    pid = p["id"]

    # Assign admin to (PRJ-01, Avionics) and verify /api/workspace/sync-scope returns only that + Common-Library
    me = admin.call("GET", "/api/auth/me")["user"]
    admin.call("POST", f"/api/projects/{pid}/members", {"user_id": me["id"], "folder_id": avn_dir, "role": "lead"})
    scopes = admin.call("GET", "/api/workspace/sync-scope")["scopes"]
    paths = {s["relative_path"] for s in scopes}
    assert "Projects/PRJ-01/Avionics" in paths
    assert "Common-Library" in paths

    # Add an overdue deliverable
    admin.call("POST", f"/api/projects/{pid}/deliverables", {
        "title": "Overdue Report", "subsystem_name": "Avionics",
        "due_date": (date.today() - timedelta(days=2)).isoformat(), "status": "in_progress",
    })

    # Verify Team Health surfaces the overdue deliverable
    health = admin.call("GET", "/api/projects/health")
    assert any(d["title"] == "Overdue Report" for d in health["overdue_deliverables"])
