# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for procurement metadata, subsystem cost rollup, and 1-click purchasing exports."""
import io
import zipfile

from test_kicad_parser import SAMPLE_PCB, SAMPLE_TOP_SCH


def _root_id(c):
    return next(f["id"] for f in c.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_procurement_fields_cost_rollup_and_purchasing_exports(kosha):
    admin = kosha.client()
    eng = kosha.add_user("proc-eng", "engineer")
    root = _root_id(admin)
    fld = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Avionics-Proc"})["folder"]["id"]

    # Create KiCad schematic + PCB -> grouped BOM line
    sch = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Master.kicad_sch", SAMPLE_TOP_SCH)},
                   fields={"folder_id": fld, "part_number": "AVN-200-001"})["documents"][0]
    pcb = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Master.kicad_pcb", SAMPLE_PCB)},
                   fields={"folder_id": fld})["documents"][0]
    assert pcb["id"] > 0

    det = eng.call("GET", f"/api/documents/{sch['id']}")
    bom_id = det["bom"]["id"]
    bom = eng.call("GET", f"/api/boms/{bom_id}")
    res_line = bom["lines"][0]

    # Add COTS mechanical fastener item & update BOM lines with procurement metadata
    bolt = eng.call("POST", "/api/items", {
        "part_number": "HRD-M6-20",
        "description": "M6x20 Titanium SHCS",
        "make_buy": "buy",
    })["item"]
    eng.call("PATCH", f"/api/items/{bolt['id']}", {
        "make_or_buy": "COTS",
        "vendor_name": "McMaster-Carr",
        "vendor_sku": "91292A135",
        "product_url": "https://www.mcmaster.com/91292A135",
        "unit_price": 1.75,
        "lead_time_days": 3,
        "subsystem_budget_code": "SUSP-2026",
    })

    # Update resistor line for JLCPCB/DigiKey export
    eng.call("PATCH", f"/api/bom-lines/{res_line['id']}", {
        "make_or_buy": "PCBA",
        "vendor_name": "DigiKey",
        "vendor_sku": "C25804",
        "unit_price": 0.10,
        "lead_time_days": 7,
        "qty_ordered": 10,
        "qty_received": 10,
        "order_status": "Received",
        "subsystem_budget_code": "AVN-2026",
    })

    # Append bolt line to BOM (qty 4)
    lines = eng.call("GET", f"/api/boms/{bom_id}")["lines"]
    lines.append({"item_id": bolt["id"], "qty": 4, "make_or_buy": "COTS", "vendor_name": "McMaster-Carr",
                  "vendor_sku": "91292A135", "unit_price": 1.75, "order_status": "Ordered",
                  "qty_ordered": 4, "subsystem_budget_code": "SUSP-2026", "lead_time_days": 3})
    eng.call("PUT", f"/api/boms/{bom_id}/lines", {"lines": lines})

    rollup = eng.call("GET", f"/api/boms/{bom_id}/cost-rollup")
    assert rollup["total_cost"] == 7.30  # 3 * 0.10 + 4 * 1.75
    assert rollup["max_lead_time_days"] == 7
    subs = {s["code"]: s["total_cost"] for s in rollup["by_subsystem"]}
    assert subs["AVN-2026"] == 0.30 and subs["SUSP-2026"] == 7.00

    # 1-Click Purchasing Exports
    mcm_csv, _ = eng.call("GET", f"/api/boms/{bom_id}/purchasing-export?format=mcmaster", raw=True)
    assert b"McMaster-Carr" in mcm_csv and b"91292A135" in mcm_csv

    dk_csv, _ = eng.call("GET", f"/api/boms/{bom_id}/purchasing-export?format=digikey", raw=True)
    assert b"RC0603FR-0710KL" in dk_csv and b"C25804" in dk_csv

    jlc_zip, ctype = eng.call("GET", f"/api/boms/{bom_id}/purchasing-export?format=jlcpcb", raw=True)
    assert "application/zip" in ctype
    with zipfile.ZipFile(io.BytesIO(jlc_zip)) as zf:
        names = zf.namelist()
        assert any(n.endswith("JLCPCB_BOM.csv") for n in names)
        assert any(n.endswith("JLCPCB_CPL.csv") for n in names)
        bom_txt = zf.read(next(n for n in names if n.endswith("JLCPCB_BOM.csv"))).decode("utf-8")
        cpl_txt = zf.read(next(n for n in names if n.endswith("JLCPCB_CPL.csv"))).decode("utf-8")
        assert "R1, R4, R12" in bom_txt and "C25804" in bom_txt
        assert "R1" in cpl_txt and "120.0000mm" in cpl_txt
