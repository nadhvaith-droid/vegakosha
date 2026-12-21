# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end tests for publish_jobs queue, Linux KiCad worker outputs, Windows MCAD claim/upload, and immutable derived_artifacts."""
import io
import sys
import zipfile
from pathlib import Path

from test_kicad_parser import SAMPLE_PCB, SAMPLE_TOP_SCH


def _root_id(c):
    return next(f["id"] for f in c.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_kicad_release_enqueues_and_produces_fab_artifacts(kosha):
    admin = kosha.client()
    eng = kosha.add_user("pub-ecad-eng", "engineer")
    root = _root_id(admin)
    fld = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Avionics-Publish"})["folder"]["id"]

    sch = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Master.kicad_sch", SAMPLE_TOP_SCH)},
                   fields={"folder_id": fld})["documents"][0]
    pcb = eng.call("POST", "/api/documents/upload",
                   files={"file": ("BMS_Master.kicad_pcb", SAMPLE_PCB)},
                   fields={"folder_id": fld})["documents"][0]

    # Promoting in_review enqueues linux_kicad jobs automatically
    eng.call("POST", f"/api/documents/{sch['id']}/state", {"to": "in_review"})
    eng.call("POST", f"/api/documents/{pcb['id']}/state", {"to": "in_review"})

    jobs = eng.call("GET", f"/api/publish/jobs?document_id={sch['id']}")["jobs"]
    assert jobs and jobs[0]["target_agent"] == "linux_kicad" and jobs[0]["trigger_state"] == "in_review"
    eng.call("POST", f"/api/publish/jobs/{jobs[0]['id']}/run")

    sch_arts = eng.call("GET", f"/api/documents/{sch['id']}/artifacts")["artifacts"]
    kinds = {a["artifact_kind"]: a for a in sch_arts}
    assert "schematic_pdf" in kinds and "fab_bom_csv" in kinds

    pdf_bytes, ctype = eng.call("GET", f"/api/artifacts/{kinds['schematic_pdf']['id']}/download", raw=True)
    assert "application/pdf" in ctype and pdf_bytes.startswith(b"%PDF-")

    bom_bytes, _ = eng.call("GET", f"/api/artifacts/{kinds['fab_bom_csv']['id']}/download", raw=True)
    assert b"R1, R4, R12" in bom_bytes

    # Run PCB publish manually too -> Gerbers + Drill zip, CPL CSV, STEP AP214, Fab BOM CSV
    pub_res = eng.call("POST", f"/api/documents/{pcb['id']}/publish", {"run_now": True})
    assert pub_res["job"]["status"] == "succeeded"
    pcb_arts = {a["artifact_kind"]: a for a in eng.call("GET", f"/api/documents/{pcb['id']}/artifacts")["artifacts"]}
    assert {"gerbers_zip", "cpl_csv", "pcb_step", "fab_bom_csv"}.issubset(pcb_arts)

    gbytes, _ = eng.call("GET", f"/api/artifacts/{pcb_arts['gerbers_zip']['id']}/download", raw=True)
    with zipfile.ZipFile(io.BytesIO(gbytes)) as zf:
        names = zf.namelist()
        assert any(n.endswith(".gtl") or "F_Cu" in n for n in names)
        assert any(n.endswith(".drl") for n in names)
    cpl_bytes, _ = eng.call("GET", f"/api/artifacts/{pcb_arts['cpl_csv']['id']}/download", raw=True)
    assert b"R1" in cpl_bytes and b"120.0000mm" in cpl_bytes
    step_bytes, _ = eng.call("GET", f"/api/artifacts/{pcb_arts['pcb_step']['id']}/download", raw=True)
    assert b"ISO-10303-21" in step_bytes


def test_windows_mcad_build_agent_claim_upload_and_version_immutability(kosha):
    admin = kosha.client()
    eng = kosha.add_user("pub-mcad-eng", "engineer")
    root = _root_id(admin)
    fld = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Chassis-Publish"})["folder"]["id"]

    drw = eng.call("POST", "/api/documents/upload",
                   files={"file": ("CHS-101 Upright Drawing.SLDDRW", b"fake-slddrw-v1")},
                   fields={"folder_id": fld, "part_number": "CHS-101", "description": "Rear Upright Drawing", "material": "7075-T6"})["documents"][0]

    # Release on Fast-Track -> enqueues windows_mcad job
    eng.call("POST", f"/api/documents/{drw['id']}/state", {"to": "released", "comment": "Initial release"})
    claim = eng.call("POST", "/api/publish/jobs/claim", {"target_agent": "windows_mcad", "agent_name": "SW-LAB-01"})
    job = claim["job"]
    assert job is not None
    assert job["document_id"] == drw["id"]
    assert job["target_agent"] == "windows_mcad"
    assert job["status"] == "claimed" and job["claimed_by"] == "SW-LAB-01"
    assert "REV A" in job["watermark_text"] and "RELEASED" in job["watermark_text"]

    # Build agent downloads source, uploads watermarked PDF + flat DXF, marks complete
    src_bytes, _ = eng.call("GET", job["download_url"], raw=True)
    assert src_bytes == b"fake-slddrw-v1"

    eng.call("POST", f"/api/publish/jobs/{job['id']}/artifacts",
             files={"file": ("CHS-101_RevA.pdf", b"%PDF-1.4\nwatermark\n%%EOF")},
             fields={"artifact_kind": "drawing_pdf", "watermark_text": job["watermark_text"]})
    eng.call("POST", f"/api/publish/jobs/{job['id']}/artifacts",
             files={"file": ("CHS-101_RevA.dxf", b"0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n")},
             fields={"artifact_kind": "flat_dxf", "watermark_text": job["watermark_text"]})
    done = eng.call("POST", f"/api/publish/jobs/{job['id']}/complete", {"status": "succeeded"})["job"]
    assert done["status"] == "succeeded"

    # Revise to Rev B -> Rev A derived artifacts remain immutably tied to v1
    eng.call("POST", f"/api/documents/{drw['id']}/revise", {"comment": "Start Rev B"})
    arts_all = eng.call("GET", f"/api/documents/{drw['id']}/artifacts")["artifacts"]
    assert len(arts_all) == 2
    assert all(a["file_version_id"] == job["file_version_id"] and a["revision"] == "A" for a in arts_all)

    # Smoke import build agent client
    agent_dir = Path(__file__).resolve().parents[2] / "addins" / "build-agent"
    sys.path.insert(0, str(agent_dir))
    import kosha_build_agent
    cli = kosha_build_agent.BuildAgentClient("http://localhost:8080", "tok", "SW-TEST")
    assert cli.agent_name == "SW-TEST"
