# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end tests for stale-reference release blocking (.SLDDRW/.kicad_pcb) and Quick-Add COTS Part on eBOM."""
import json

from test_kicad_parser import SAMPLE_PCB, SAMPLE_TOP_SCH


def _root_id(c):
    return next(f["id"] for f in c.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_stale_reference_blocks_drawing_and_pcb_until_synced_and_released(kosha):
    admin = kosha.client()
    eng = kosha.add_user("stale-eng", "engineer")
    root = _root_id(admin)
    fld = eng.call("POST", "/api/folders", {"parent_id": root, "name": "StaleGate"})["folder"]["id"]

    # 1) CAD drawing referencing a part that is still In work -> blocked
    prt = eng.call("POST", "/api/documents/upload",
                   files={"file": ("SUS-501 Upright.SLDPRT", b"prt-v1")},
                   fields={"folder_id": fld, "part_number": "SUS-501", "material": "7075-T6"})["documents"][0]
    drw = eng.call("POST", "/api/documents/upload",
                   files={"file": ("SUS-501 Upright.SLDDRW", b"drw-v1")},
                   fields={"folder_id": fld, "part_number": "SUS-501",
                           "references": json.dumps([{"filename": "SUS-501 Upright.SLDPRT", "ref_type": "cad_drawing"}])})["documents"][0]

    r_in_work = eng.call("POST", f"/api/documents/{drw['id']}/state", {"to": "in_review"}, expect=409)
    assert r_in_work["code"] == "checks_failed"
    assert any("in work" in p.lower() for p in r_in_work["problems"])

    # Release part -> now update part to v2 -> drawing links v1 while latest is v2 -> stale ref blocks!
    eng.call("POST", f"/api/documents/{prt['id']}/state", {"to": "released"})
    eng.call("POST", f"/api/documents/{prt['id']}/revise", {})
    eng.call("POST", f"/api/documents/{prt['id']}/checkout", {})
    eng.call("POST", f"/api/documents/{prt['id']}/checkin",
             files={"file": ("SUS-501 Upright.SLDPRT", b"prt-v2")},
             fields={"comment": "Thickened boss"})
    eng.call("POST", f"/api/documents/{prt['id']}/state", {"to": "released"})

    r_stale = eng.call("POST", f"/api/documents/{drw['id']}/state", {"to": "released"}, expect=409)
    assert any("newer server version" in p.lower() for p in r_stale["problems"])

    # Re-check-in drawing against part v2 -> release succeeds cleanly
    eng.call("POST", f"/api/documents/{drw['id']}/checkout", {})
    eng.call("POST", f"/api/documents/{drw['id']}/checkin",
             files={"file": ("SUS-501 Upright.SLDDRW", b"drw-v2")},
             fields={"references": json.dumps([{"filename": "SUS-501 Upright.SLDPRT", "ref_type": "cad_drawing"}])})
    assert eng.call("POST", f"/api/documents/{drw['id']}/state", {"to": "released"})["state"] == "released"

    # 2) KiCad PCB linked to newer schematic -> blocked until PCB re-synced & schematic promoted
    sch = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS.kicad_sch", SAMPLE_TOP_SCH)},
                   fields={"folder_id": fld})["documents"][0]
    pcb = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS.kicad_pcb", SAMPLE_PCB)},
                   fields={"folder_id": fld})["documents"][0]
    eng.call("POST", f"/api/documents/{sch['id']}/state", {"to": "released"})
    eng.call("POST", f"/api/documents/{sch['id']}/revise", {})
    eng.call("POST", f"/api/documents/{sch['id']}/checkout", {})
    eng.call("POST", f"/api/documents/{sch['id']}/checkin",
             files={"file": ("BMS.kicad_sch", SAMPLE_TOP_SCH + b"\n")},
             fields={"comment": "Sch rev B"})
    eng.call("POST", f"/api/documents/{pcb['id']}/state", {"to": "in_review"}, expect=409)


def test_quick_add_cots_part_modal_endpoint(kosha):
    admin = kosha.client()
    eng = kosha.add_user("cots-eng", "engineer")
    root = _root_id(admin)
    fld = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Chassis-COTS"})["folder"]["id"]

    bom_id = eng.call("POST", "/api/boms", {"part_number": "CHS-500-000", "description": "Pedal Box Assembly"})["bom_id"]

    res = eng.call("POST", f"/api/boms/{bom_id}/quick-cots", {
        "url": "https://www.mcmaster.com/91292A135/",
        "description": "M6x20 Alloy Steel SHCS",
        "qty": 8,
        "unit_price": 0.45,
        "subsystem_budget_code": "CHS-2026",
    })
    ln = res["line"]
    assert ln["make_or_buy"] == "COTS"
    assert ln["vendor_name"] == "McMaster-Carr"
    assert ln["vendor_sku"] == "91292A135"
    assert ln["part_number"] == "MC-91292A135"
    assert ln["qty"] == 8.0
    assert res["cost_rollup"]["total_cost"] == 3.60

    # Add LCSC electronics component by URL too
    res2 = eng.call("POST", f"/api/boms/{bom_id}/quick-cots", {
        "url": "https://www.lcsc.com/product-detail/C25804.html",
        "mpn": "RC0603FR-0710KL",
        "qty": 10,
        "unit_price": 0.02,
        "subsystem_budget_code": "AVN-2026",
    })
    assert res2["line"]["vendor_name"] == "LCSC"
    assert res2["line"]["vendor_sku"] == "C25804"
    assert res2["cost_rollup"]["total_cost"] == 3.80
