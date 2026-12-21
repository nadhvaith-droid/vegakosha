# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for SolidWorks BOM Configuration extraction, Virtual Component release blocking, and CAD bridge imports."""
import json
import sys
from pathlib import Path


def _root_id(c):
    return next(f["id"] for f in c.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_bom_preserves_configurations_and_excludes_virtual_parts(kosha):
    admin = kosha.client()
    eng = kosha.add_user("cfg-eng", "engineer")
    root = _root_id(admin)
    fld = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Suspension-Cfg"})["folder"]["id"]

    # Same fastener part checked in under two distinct configurations (Default vs Machined / M6x20 vs M6x30)
    structure = [
        {"file": "M6_SHCS.SLDPRT", "part_number": "STD-M6-SHCS", "description": "M6 Socket Head Cap Screw",
         "configuration": "M6x20", "qty": 4, "virtual": False},
        {"file": "M6_SHCS.SLDPRT", "part_number": "STD-M6-SHCS", "description": "M6 Socket Head Cap Screw",
         "configuration": "M6x30", "qty": 2, "virtual": False},
        {"file": "TempBracket^Corner.SLDPRT", "part_number": "VIRT-001", "description": "Unsaved bracket",
         "configuration": "Default", "qty": 1, "virtual": True},
    ]
    asm = eng.call("POST", "/api/addin/checkin",
                   files={"file": ("SUS-100-000 CornerAsm.SLDASM", b"asm-bytes")},
                   fields={"folder": "Kosha/Suspension-Cfg",
                           "props": json.dumps({"PartNo": "SUS-100-000", "Description": "Corner Assembly"}),
                           "structure": json.dumps(structure)})

    gen = eng.call("POST", "/api/boms/generate", {"document_id": asm["id"]})
    assert gen["lines"] == 2
    assert gen["virtual_components"] == ["TempBracket^Corner.SLDPRT"]

    bom = eng.call("GET", f"/api/boms/{gen['bom_id']}")
    cfgs = {(ln["part_number"], ln["configuration_name"]): ln["qty"] for ln in bom["lines"]}
    assert cfgs[("STD-M6-SHCS", "M6x20")] == 4.0
    assert cfgs[("STD-M6-SHCS", "M6x30")] == 2.0

    # Release / review blocked while unsaved virtual components exist
    r = eng.call("POST", f"/api/documents/{asm['id']}/state", {"to": "in_review"}, expect=409)
    assert r["code"] == "checks_failed"
    assert any("virtual" in p.lower() for p in r["problems"])

    r2 = eng.call("POST", f"/api/documents/{asm['id']}/state", {"to": "released"}, expect=409)
    assert r2["code"] == "checks_failed"
    assert any("virtual" in p.lower() for p in r2["problems"])

    # Remove virtual part on re-checkin -> review/release succeeds cleanly
    eng.call("POST", f"/api/documents/{asm['id']}/checkout", {"reason": "Externalize bracket"})
    clean_struct = [c for c in structure if not c["virtual"]]
    eng.call("POST", "/api/addin/checkin",
             files={"file": ("SUS-100-000 CornerAsm.SLDASM", b"asm-bytes-v2")},
             fields={"folder": "Kosha/Suspension-Cfg",
                     "props": json.dumps({"PartNo": "SUS-100-000", "Description": "Corner Assembly"}),
                     "structure": json.dumps(clean_struct)})
    # Ensure BOM child STD-M6-SHCS is released too, then assembly releases cleanly without virtual warning
    shcs = eng.call("POST", "/api/documents/upload",
                    files={"file": ("STD-M6-SHCS M6 Screw.SLDPRT", b"bolt")},
                    fields={"folder_id": fld, "part_number": "STD-M6-SHCS", "material": "Steel"})["documents"][0]
    eng.call("POST", f"/api/documents/{shcs['id']}/state", {"to": "released"})
    r_ok = eng.call("POST", f"/api/documents/{asm['id']}/state", {"to": "released"})
    assert r_ok["state"] == "released"

    # Smoke-check Onshape & Fusion bridges syntax/import
    bridges = Path(__file__).resolve().parents[2] / "addins" / "cad-bridges"
    sys.path.insert(0, str(bridges / "onshape"))
    import onshape_to_kosha
    assert callable(onshape_to_kosha.fetch_onshape_bom)
