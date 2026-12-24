# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for configurable projects, custom stage pipeline, checklist toggles,
one-page overview (WBS subsystems + Stage x Subsystem matrix), Home active_projects,
and sanitized Showcase/Applicant Pack export excluding Restricted inputs."""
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


def test_configurable_project_overview_matrix_and_home_strip(kosha):
    admin = kosha.client()
    me = admin.call("GET", "/api/auth/me")["user"]
    root = _root_id(admin)
    projs_dir = _mk_folder(admin, root, "Projects")
    p_dir = _mk_folder(admin, projs_dir, "PRJ-2027-001")
    avn_dir = _mk_folder(admin, p_dir, "Avionics")
    prp_dir = _mk_folder(admin, p_dir, "Propulsion")

    # Verify starter presets endpoint returns editable presets
    presets = admin.call("GET", "/api/projects/presets")["presets"]
    assert "blank" in presets
    assert "competition_rocketry" in presets
    assert "research_rd" in presets

    # Create project with arbitrary properties, custom subsystems, and custom stages
    today = date.today()
    res = admin.call("POST", "/api/projects", {
        "code": "PRJ-2027-001",
        "name": "Sounding Vehicle Demo",
        "category": "Competition",
        "team_name": "Team Alpha",
        "lead_user_id": me["id"],
        "properties": {"Motor Class": "K550", "Target Apogee": "3 km"},
        "subsystems": [
            {"name": "Avionics", "lead_user_id": me["id"], "folder_id": avn_dir},
            {"name": "Propulsion", "lead_user_id": me["id"], "folder_id": prp_dir},
        ],
        "stages": [
            {"name": "Concept", "status": "completed", "checklist": [{"text": "Scope locked"}]},
            {"name": "Custom Review", "status": "active", "target_date": (today + timedelta(days=7)).isoformat(),
             "checklist": [{"text": "CAD frozen"}, {"text": "Sim report linked"}]},
        ],
    })["project"]
    pid = res["id"]
    assert res["properties"]["Motor Class"] == "K550"
    assert res["category"] == "Competition"
    assert len(res["subsystems"]) == 2

    # Upload a file inside Avionics folder
    admin.call("POST", "/api/documents/upload", fields={"folder_id": str(avn_dir)},
               files={"file": ("AVN-200-001 FlightComp.kicad_pcb", b"PCB-DATA")})

    # Inspect stages and toggle first checklist item
    stages = admin.call("GET", f"/api/projects/{pid}/stages")["stages"]
    assert [s["name"] for s in stages] == ["Concept", "Custom Review"]
    s_rev = stages[1]
    cid = s_rev["checklist"][0]["id"]
    toggled = admin.call("POST", f"/api/projects/{pid}/stages/{s_rev['id']}/checklist/{cid}/toggle", {})["stage"]
    assert toggled["checks_done"] == 1

    # Add deliverables (one done, one overdue) and a test log tied to stage
    admin.call("POST", f"/api/projects/{pid}/deliverables", {
        "title": "Avionics Schematic", "subsystem_name": "Avionics", "stage_id": s_rev["id"],
        "status": "done", "due_date": today.isoformat(),
    })
    admin.call("POST", f"/api/projects/{pid}/deliverables", {
        "title": "Nozzle Thermal Report", "subsystem_name": "Propulsion", "stage_id": s_rev["id"],
        "status": "in_progress", "due_date": (today - timedelta(days=2)).isoformat(),
    })
    tc = admin.call("POST", f"/api/projects/{pid}/tests", {
        "title": "Bench Cold Flow", "stage_id": s_rev["id"], "outcome": "pass",
        "summary": "Nominal flow.", "conducted_at": today.isoformat(),
    })["test_campaign"]
    assert tc["outcome"] == "Pass" and tc["stage_name"] == "Custom Review"

    # Fetch Overview (accessible to viewer too)
    ov = admin.call("GET", f"/api/projects/{pid}/overview")
    assert ov["completion_pct"] > 0
    sub_map = {s["name"]: s for s in ov["subsystems"]}
    assert sub_map["Avionics"]["cad_states"]["total"] == 1
    assert sub_map["Propulsion"]["overdue_count"] == 1
    assert sub_map["Propulsion"]["health"] == "blocked"
    assert "Avionics" in ov["matrix"]["rows"]
    assert ov["matrix"]["cells"][f"Avionics::{s_rev['id']}"]["deliverables_done"] == 1

    # Home dashboard includes active_projects
    dash = admin.call("GET", "/api/dashboard/student")
    assert any(ap["id"] == pid and ap["current_stage"] == "Custom Review" for ap in dash["active_projects"])

    # Viewer role can read overview
    viewer = kosha.add_user("viewer_pt", "viewer")
    v_ov = viewer.call("GET", f"/api/projects/{pid}/overview")
    assert v_ov["project"]["code"] == "PRJ-2027-001"


def test_completed_project_showcase_pack_excludes_restricted_inputs(kosha):
    admin = kosha.client()
    p = admin.call("POST", "/api/projects", {
        "code": "PRJ-SHOW-1", "name": "Showcase Rig", "category": "Research",
        "properties": {"Advisor": "Prof. Rao"},
        "stages": [{"name": "Proposal", "status": "completed", "checklist": [{"text": "Done"}]}],
    })["project"]
    pid = p["id"]

    admin.call("POST", "/api/inputs", {
        "title": "Open Summary Report", "kind": "other", "note": "Public results.",
        "confidentiality": "normal", "project_ids": [pid],
    })
    admin.call("POST", "/api/inputs", {
        "title": "Restricted Funding Letter", "kind": "other", "note": "DO-NOT-EXPORT",
        "confidentiality": "restricted", "project_ids": [pid],
    })
    admin.call("POST", f"/api/projects/{pid}/archive-export", {})
    closed = admin.call("PATCH", f"/api/projects/{pid}", {"status": "completed"})["project"]
    assert closed["status"] == "completed"

    data, ctype = admin.call("GET", f"/api/projects/{pid}/review-pack", raw=True)
    assert "zip" in ctype
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = zf.namelist()
    assert "README.txt" in names
    assert "Advisor: Prof. Rao" in zf.read("README.txt").decode("utf-8")
    joined = " ".join(names)
    assert "Open Summary Report" in joined
    assert "Restricted Funding Letter" not in joined
    assert "audit" not in joined.lower()
