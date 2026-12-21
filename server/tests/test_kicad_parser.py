# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end tests for KiCad/Gerber parsing, grouped eBOMs, PCB/schematic sync, viewer JSON, and read-only /Libraries/KiCad."""
import io
import json
import time
import zipfile
import pytest


SAMPLE_SUB_SCH = b"""(kicad_sch (version 20231120) (generator "eeschema")
  (title_block (title "CAN Transceiver Sheet"))
  (symbol (lib_id "Interface_CAN:ISO1042") (at 50 50 0)
    (property "Reference" "U2")
    (property "Value" "ISO1042DWVR")
    (property "Footprint" "Package_SO:SOIC-8-1EP_3.9x4.9mm_P1.27mm")
    (property "MPN" "ISO1042DWVR")
    (property "Manufacturer" "Texas Instruments")
    (property "LCSC" "C2655029"))
)
"""

SAMPLE_TOP_SCH = b"""(kicad_sch (version 20231120) (generator "eeschema")
  (title_block (title "BMS Master"))
  (sheet (at 25.4 38.1) (size 30.48 20.32)
    (property "Sheetname" "CAN Interface")
    (property "Sheetfile" "CAN_Sheet.kicad_sch"))
  (symbol (lib_id "Device:R") (at 40 20 0)
    (property "Reference" "R12")
    (property "Value" "10k")
    (property "Footprint" "Resistor_SMD:R_0603_1608Metric")
    (property "MPN" "RC0603FR-0710KL")
    (property "Manufacturer" "Yageo"))
  (symbol (lib_id "Device:R") (at 50 20 0)
    (property "Reference" "R1")
    (property "Value" "10k")
    (property "Footprint" "Resistor_SMD:R_0603_1608Metric")
    (property "MPN" "RC0603FR-0710KL")
    (property "Manufacturer" "Yageo"))
  (symbol (lib_id "Device:R") (at 60 20 0)
    (property "Reference" "R4")
    (property "Value" "10k")
    (property "Footprint" "Resistor_SMD:R_0603_1608Metric")
    (property "MPN" "RC0603FR-0710KL")
    (property "Manufacturer" "Yageo"))
  (symbol (lib_id "Device:C") (at 70 20 0)
    (dnp yes)
    (property "Reference" "C99")
    (property "Value" "100nF")
    (property "Footprint" "Capacitor_SMD:C_0603_1608Metric")
    (property "MPN" "CL10B104KB8NNNC"))
)
"""

SAMPLE_PCB = b"""(kicad_pcb (version 20240108) (generator "pcbnew")
  (layers
    (0 "F.Cu" signal)
    (1 "In1.Cu" power)
    (2 "In2.Cu" signal)
    (31 "B.Cu" signal)
    (37 "B.SilkS" user)
    (39 "F.SilkS" user)
    (44 "Edge.Cuts" user)
  )
  (net 0 "")
  (net 1 "GND")
  (net 2 "+5V")
  (gr_rect (start 100 50) (end 185 110) (layer "Edge.Cuts"))
  (segment (start 110 60) (end 140 60) (width 0.25) (layer "F.Cu") (net 2))
  (via (at 140 60) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 2))
  (footprint "Resistor_SMD:R_0603_1608Metric" (layer "F.Cu") (at 120 75 0)
    (property "Reference" "R1")
    (property "Value" "10k")
    (pad "1" smd roundrect (at -0.8 0) (size 0.9 0.9) (layers "F.Cu"))
    (pad "2" smd roundrect (at 0.8 0) (size 0.9 0.9) (layers "F.Cu")))
)
"""


def _root_id(c):
    return next(f["id"] for f in c.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_kicad_schematic_bom_references_and_viewer(kosha):
    admin = kosha.client()
    eng = kosha.add_user("ecad-eng", "engineer")
    root = _root_id(admin)
    fld = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Avionics-PCB"})["folder"]["id"]

    sub = eng.call("POST", "/api/documents/upload",
                   files={"file": ("CAN_Sheet.kicad_sch", SAMPLE_SUB_SCH)},
                   fields={"folder_id": fld})["documents"][0]

    top = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Master.kicad_sch", SAMPLE_TOP_SCH)},
                   fields={"folder_id": fld, "part_number": "AVN-100-002"})["documents"][0]

    # Hierarchical sub-sheet recorded as ecad_sheet reference
    contains = eng.call("GET", f"/api/files/{top['id']}/contains")
    assert len(contains["children"]) == 1
    assert contains["children"][0]["document_id"] == sub["id"]
    assert contains["children"][0]["ref_type"] == "ecad_sheet"

    # Detail & viewer JSON payload
    det = eng.call("GET", f"/api/documents/{top['id']}")
    assert det["viewer_kind"] == "ecad"
    assert det["meta"]["ecad_kind"] == "kicad_schematic"
    assert "Device:R" in det["meta"]["libraries"]
    assert det["bom"] is not None

    bom = eng.call("GET", f"/api/boms/{det['bom']['id']}")
    assert len(bom["lines"]) == 1  # C99 (DNP) excluded; R1, R4, R12 grouped into 1 line
    line = bom["lines"][0]
    assert line["qty"] == 3.0
    assert line["refdes"] == "R1, R4, R12"
    assert line["mpn"] == "RC0603FR-0710KL"
    assert line["manufacturer"] == "Yageo"
    assert line["footprint"] == "Resistor_SMD:R_0603_1608Metric"

    body, ctype = eng.call("GET", f"/api/documents/{top['id']}/viewer", raw=True)
    assert "application/json" in ctype
    vjson = json.loads(body)
    assert vjson["type"] == "ecad" and vjson["kind"] == "schematic"
    assert len(vjson["sheets"]) == 1 and len(vjson["components"]) == 4


def test_kicad_pcb_sync_warning_and_gerber_zip(kosha):
    admin = kosha.client()
    eng = kosha.add_user("pcb-eng", "engineer")
    root = _root_id(admin)
    fld = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Powertrain-PCB"})["folder"]["id"]

    sch = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Master.kicad_sch", SAMPLE_TOP_SCH)},
                   fields={"folder_id": fld})["documents"][0]
    time.sleep(0.05)
    pcb = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Master.kicad_pcb", SAMPLE_PCB)},
                   fields={"folder_id": fld})["documents"][0]

    det = eng.call("GET", f"/api/documents/{pcb['id']}")
    assert det["viewer_kind"] == "ecad"
    assert det["meta"]["ecad_kind"] == "kicad_pcb"
    assert det["meta"]["width_mm"] == 85.0
    assert det["meta"]["height_mm"] == 60.0
    assert det["meta"]["layer_count"] == 4
    assert det["meta"]["net_count"] == 2
    assert det["pcb_sync"]["schematic_linked"] is True
    assert det["pcb_sync"]["schematic_newer"] is False

    # Now edit & check in a newer schematic version -> PCB warns that schematic edits are newer!
    time.sleep(0.05)
    eng.call("POST", f"/api/documents/{sch['id']}/checkout", {"reason": "Add pullup"})
    eng.call("POST", f"/api/documents/{sch['id']}/checkin",
             files={"file": ("BMS_Master.kicad_sch", SAMPLE_TOP_SCH + b"\n")},
             fields={"comment": "Updated schematic"})
    det_after = eng.call("GET", f"/api/documents/{pcb['id']}")
    assert det_after["pcb_sync"]["schematic_newer"] is True
    assert "newer edits" in det_after["pcb_sync"]["warning"]

    # Gerber fabrication ZIP
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("BMS-F_Cu.gtl", "%FSLAX46Y46*%\n%MOMM*%\nX100000Y100000D02*\nX250000Y100000D01*\nM02*\n")
        zf.writestr("BMS-Edge_Cuts.gm1", "%FSLAX46Y46*%\n%MOMM*%\nX0Y0D02*\nX500000Y300000D01*\nM02*\n")
        zf.writestr("BMS.drl", "M48\nMETRIC\nX15000Y15000\nM30\n")
    gerb = eng.call("POST", "/api/documents/upload",
                    files={"file": ("BMS_Gerbers.zip", zbuf.getvalue())},
                    fields={"folder_id": fld})["documents"][0]
    gdet = eng.call("GET", f"/api/documents/{gerb['id']}")
    assert gdet["viewer_kind"] == "ecad"
    raw, ctype = eng.call("GET", f"/api/documents/{gerb['id']}/viewer", raw=True)
    assert "application/json" in ctype
    gjson = json.loads(raw)
    assert gjson["kind"] == "gerber" and "F.Cu" in gjson["layers"] and "Drills" in gjson["layers"]


def test_shared_kicad_library_readonly_and_manifest(kosha):
    admin = kosha.client()
    eng = kosha.add_user("lib-eng", "engineer")
    root = _root_id(admin)

    libs = admin.call("POST", "/api/folders", {"parent_id": root, "name": "Libraries"})["folder"]["id"]
    kicad_lib = admin.call("POST", "/api/folders", {"parent_id": libs, "name": "KiCad"})["folder"]
    assert kicad_lib["read_only_library"] == 1

    # Regular engineer cannot overwrite or upload inside /Libraries/KiCad
    res = eng.call("POST", "/api/documents/upload",
                   files={"file": ("Custom.kicad_sym", b"(kicad_symbol_lib (symbol \"X\"))")},
                   fields={"folder_id": kicad_lib["id"]})
    assert res["documents"] == [] and res["errors"]
    assert res["errors"][0]["code"] == "forbidden"
    eng.call("POST", "/api/addin/checkin",
             files={"file": ("Custom.kicad_sym", b"(kicad_symbol_lib (symbol \"X\"))")},
             fields={"folder": "Kosha/Libraries/KiCad"}, expect=403)

    # Admin / subsystem lead can publish curated symbols & footprints into subfolders
    sym_sub = admin.call("POST", "/api/folders", {"parent_id": kicad_lib["id"], "name": "Symbols"})["folder"]["id"]
    sym_doc = admin.call("POST", "/api/documents/upload",
                         files={"file": ("FormulaEV.kicad_sym", b"(kicad_symbol_lib (symbol \"STM32F405RGTx\"))")},
                         fields={"folder_id": sym_sub})["documents"][0]

    manifest = eng.call("GET", "/api/libraries/sync-manifest?folder=Libraries/KiCad")
    assert manifest["read_only"] is True
    assert len(manifest["files"]) == 1
    assert manifest["files"][0]["document_id"] == sym_doc["id"]
    assert manifest["files"][0]["rel_path"] == "Symbols/FormulaEV.kicad_sym"
    assert manifest["files"][0]["folder_rel"] == "Libraries/KiCad/Symbols"
