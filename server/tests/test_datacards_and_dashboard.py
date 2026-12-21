# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end tests for JSON-schema Data Cards and the Student Workbench Dashboard."""


def _root_id(c):
    return next(f["id"] for f in c.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_datacards_schema_customization_validation_and_student_dashboard(kosha):
    admin = kosha.client()
    lead = kosha.add_user("dc-lead", "engineer")
    eng = kosha.add_user("dc-eng", "engineer")
    root = _root_id(admin)
    fld = admin.call("POST", "/api/folders", {
        "parent_id": root,
        "name": "Avionics-DC",
        "lead_user_id": lead.call("GET", "/api/auth/me")["user"]["id"],
    })["folder"]["id"]

    # Admin updates PCB schema to require 'fab_house'
    schemas = admin.call("GET", "/api/data-cards/schemas")["schemas"]
    pcb_sch = next(s for s in schemas if s["doc_category"] == "pcb")
    updated_schema = dict(pcb_sch["schema"])
    updated_schema["required"] = ["fab_house"]
    updated_schema["properties"] = {
        **updated_schema["properties"],
        "fab_house": {"type": "string", "title": "PCB Fab Vendor", "enum": ["JLCPCB", "PCBWay", "OSH Park"]},
    }
    admin.call("PUT", "/api/data-cards/schemas/pcb", {
        "title": "Avionics PCB Card",
        "schema": updated_schema,
    })

    pcb = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Master.kicad_pcb", b"(kicad_pcb (version 20240108))")},
                   fields={"folder_id": fld})["documents"][0]

    # Document detail returns category=pcb and custom schema
    det = eng.call("GET", f"/api/documents/{pcb['id']}")
    assert det["data_card"]["category"] == "pcb"
    assert det["data_card"]["title"] == "Avionics PCB Card"

    # Missing required field or bad enum rejected with 400
    eng.call("PUT", f"/api/documents/{pcb['id']}/data-card", {"values": {"layer_count": 4}}, expect=400)
    eng.call("PUT", f"/api/documents/{pcb['id']}/data-card", {"values": {"fab_house": "UnknownFab"}}, expect=400)

    # Valid save persists values
    saved = eng.call("PUT", f"/api/documents/{pcb['id']}/data-card", {
        "values": {"fab_house": "JLCPCB", "layer_count": 4, "impedance_controlled": True},
    })
    assert saved["values"]["fab_house"] == "JLCPCB" and saved["values"]["layer_count"] == 4

    # Check out file, submit another file for review, drop assigned pin, release another file -> Student Dashboard
    eng.call("POST", f"/api/documents/{pcb['id']}/checkout", {"reason": "Routing CAN bus", "machine_name": "EEE-LAB-04"})
    sch = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Sheet.kicad_sch", b"(kicad_sch (version 20231120))")},
                   fields={"folder_id": fld})["documents"][0]
    eng.call("POST", f"/api/documents/{sch['id']}/state", {"to": "in_review"})

    eng_uid = eng.call("GET", "/api/auth/me")["user"]["id"]
    lead.call("POST", f"/api/documents/{pcb['id']}/pins", {
        "view_type": "ecad",
        "coordinates": {"x": 20.0, "y": 15.0},
        "body": "Check HV isolation slot",
        "severity": "blocker",
        "assignee_id": eng_uid,
    })

    rel_doc = eng.call("POST", "/api/documents/upload",
                       files={"file": ("Mount.step", b"ISO-10303-21;\nEND-ISO-10303-21;\n")},
                       fields={"folder_id": fld, "part_number": "AVN-901", "material": "Al 6061"})["documents"][0]
    eng.call("POST", f"/api/documents/{rel_doc['id']}/state", {"to": "released"})

    dash_eng = eng.call("GET", "/api/dashboard/student")
    assert len(dash_eng["checked_out_by_me"]) == 1
    assert dash_eng["checked_out_by_me"][0]["lock_duration_label"] != ""
    assert dash_eng["checked_out_by_me"][0]["machine_name"] == "EEE-LAB-04"
    assert len(dash_eng["assigned_pins"]) == 1
    assert len(dash_eng["recent_releases"]) >= 1

    # Subsystem lead sees pending_my_review for /Avionics-DC!
    dash_lead = lead.call("GET", "/api/dashboard/student")
    assert any(doc["id"] == sch["id"] for doc in dash_lead["pending_my_review"]["documents"])
