# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end test for One-Click Season Archive offline ZIP."""
import io
import json
import zipfile

from test_kicad_parser import SAMPLE_PCB, SAMPLE_TOP_SCH


def _root_id(c):
    return next(f["id"] for f in c.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_season_archive_zip_contains_cad_pdfs_gerbers_bom_pins_and_manifest(kosha):
    admin = kosha.client()
    eng = kosha.add_user("arch-eng", "engineer")
    root = _root_id(admin)
    susp = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Suspension"})["folder"]["id"]
    avn = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Avionics"})["folder"]["id"]

    # CAD part + Drawing PDF + Review Pin
    prt = eng.call("POST", "/api/documents/upload",
                   files={"file": ("SUS-100-010 Upright.SLDPRT", b"sldprt-bytes")},
                   fields={"folder_id": susp, "part_number": "SUS-100-010", "material": "7075-T6"})["documents"][0]
    eng.call("POST", f"/api/documents/{prt['id']}/pins", {
        "view_type": "3d",
        "coordinates": {"xyz": [1, 2, 3]},
        "body": "Verify caliper bolt clearance",
        "severity": "blocker",
    })

    # KiCad Schematic + PCB with publish job outputs (Schematic PDF, Gerbers ZIP, CPL, Fab BOM)
    sch = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Master.kicad_sch", SAMPLE_TOP_SCH)},
                   fields={"folder_id": avn, "part_number": "AVN-100-001"})["documents"][0]
    pcb = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Master.kicad_pcb", SAMPLE_PCB)},
                   fields={"folder_id": avn})["documents"][0]
    eng.call("POST", f"/api/documents/{sch['id']}/publish", {"run_now": True})
    eng.call("POST", f"/api/documents/{pcb['id']}/publish", {"run_now": True})

    # Download One-Click Season Archive ZIP
    zbytes, ctype = eng.call("GET", "/api/archive/season?season=2026", raw=True)
    assert "application/zip" in ctype

    with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
        names = set(zf.namelist())
        assert "Suspension/CAD/SUS-100-010 Upright.SLDPRT" in names
        assert "Avionics/CAD/BMS_Master.kicad_pcb" in names
        assert "Avionics/Drawings_PDF/BMS_Master_RevA.pdf" in names
        assert "Avionics/Gerbers/BMS_Master_RevA_Gerbers.zip" in names
        assert "BOMs/Master_BOM.csv" in names
        assert "review_pins.html" in names
        assert "MANIFEST.json" in names

        bom_txt = zf.read("BOMs/Master_BOM.csv").decode("utf-8")
        assert "AVN-100-001" in bom_txt and "R1, R4, R12" in bom_txt

        pins_html = zf.read("review_pins.html").decode("utf-8")
        assert "Verify caliper bolt clearance" in pins_html
        assert "http://" not in pins_html and "https://" not in pins_html

        manifest = json.loads(zf.read("MANIFEST.json").decode("utf-8"))
        assert manifest["season"] == "2026" and manifest["file_count"] >= 6
