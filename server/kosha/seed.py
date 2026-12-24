# SPDX-License-Identifier: AGPL-3.0-or-later
"""Demo Engineering data — Team VEGA rocketry/aerospace example workspace.

VEGAKosha itself is a general-purpose PLM/PDM platform with fully customizable subsystems, numbering prefixes,
and stage gates. This demo script (--demo) populates an illustrative multi-project aerospace workspace
(/Projects/PRJ-01 under Team Alpha, /Projects/PRJ-02 under Team Beta, plus /Common-Library) to showcase
check-out/check-in, scoped sync, BOMs, stage gates, test campaigns, deliverables, and long-lead alerts.

Run with:  python -m kosha --demo   (only seeds an empty installation)
"""
from __future__ import annotations

import io
import logging
from datetime import date, timedelta

from . import access, boms, changes, db, deviations, discussions, itemmaster, lifecycle, numbering, packs, projects, security
from .cad import dxfwriter as W
from .cad import mesh as M

log = logging.getLogger("kosha.seed")

DEMO_PASSWORD = "demo"


def _step_bytes(name: str, author: str, product: str, desc: str) -> bytes:
    """Minimal valid ISO-10303-21 STEP file so previews and checksums work reliably."""
    text = (
        "ISO-10303-21;\n"
        "HEADER;\n"
        "FILE_DESCRIPTION(('Team VEGA Aerospace CAD Model'), '2;1');\n"
        f"FILE_NAME('{name}', '2026-03-01T12:00:00', ('{author}'), ('Team VEGA Demo'), "
        "'VEGAKosha STEP Exporter', 'SolidWorks / FreeCAD', '');\n"
        "FILE_SCHEMA(('AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF'));\n"
        "ENDSEC;\n"
        "DATA;\n"
        f"#10 = PRODUCT('{product}', '{desc}', '', (#20));\n"
        "#20 = PRODUCT_CONTEXT('', #30, 'mechanical');\n"
        "#30 = APPLICATION_CONTEXT('aerospace design');\n"
        "#40 = ADVANCED_BREP_SHAPE_REPRESENTATION('', (#50), #60);\n"
        "#50 = MANIFOLD_SOLID_BREP('Body', #70);\n"
        "#60 = GEOMETRIC_REPRESENTATION_CONTEXT(3);\n"
        "#70 = CLOSED_SHELL('', ());\n"
        "ENDSEC;\n"
        "END-ISO-10303-21;\n"
    )
    return text.encode("utf-8")


def _kicad_pcb_bytes(title: str) -> bytes:
    return (
        f'(kicad_pcb (version 20231120) (generator "pcbnew")\n'
        f'  (general (thickness 1.6))\n'
        f'  (title_block (title "{title}") (rev "A") (company "Team VEGA Demo"))\n'
        f'  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))\n'
        f')\n'
    ).encode("utf-8")


def _kicad_sch_bytes(title: str) -> bytes:
    return (
        f'(kicad_sch (version 20231120) (generator "eeschema")\n'
        f'  (title_block (title "{title}") (rev "A") (company "Team VEGA Demo"))\n'
        f')\n'
    ).encode("utf-8")


def _user(username: str) -> dict:
    u = db.one("SELECT * FROM users WHERE username = ?", (username,))
    if not u:
        raise RuntimeError(f"Missing seeded user: {username}")
    return u


def _add_user(username: str, full_name: str, role: str, *, extra_roles: list[str] | None = None) -> dict:
    uid = db.insert("users", {
        "username": username, "full_name": full_name, "email": f"{username}@vega.example",
        "role": role, "password_hash": security.hash_password(DEMO_PASSWORD),
        "ui_mode": "guided", "active": 1, "created_at": db.now(),
    })
    if extra_roles:
        access.set_roles(uid, extra_roles)
    return _user(username)


def _folder(parent_id: int, name: str, user_id: int, *, workflow_mode: str = "", lead_user_id: int | None = None) -> int:
    fid = lifecycle.ensure_subfolder(parent_id, name, user_id)
    upd = {}
    if workflow_mode:
        upd["workflow_mode"] = workflow_mode
    if lead_user_id is not None:
        upd["lead_user_id"] = lead_user_id
    if upd:
        db.update("folders", fid, upd)
    return fid


def _put(user: dict, folder_id: int, filename: str, data: bytes, comment: str = "", keep: bool = False,
         props: dict | None = None, doc_id: int | None = None) -> dict:
    return lifecycle.checkin(user, folder_id, filename, io.BytesIO(data), comment=comment, keep_checked_out=keep,
                             props=props, document_id=doc_id)


def _release(approver: dict, doc_id: int, comment: str = "Released for build", submitter: dict | None = None,
             material: str = "", description: str = "") -> dict:
    d = lifecycle.doc_or_404(doc_id)
    if d.get("item_id") and (material or description):
        upd = {"updated_at": db.now()}
        if material:
            upd["material"] = material
        if description:
            upd["description"] = description
        db.update("items", d["item_id"], upd)
    if d["state"] == "in_work" and lifecycle.folder_workflow_mode(d["folder_id"]) == "controlled":
        lifecycle.set_state(submitter or approver, doc_id, "in_review", comment="Submitted for review")
    lifecycle.set_state(approver, doc_id, "released", comment=comment)
    return lifecycle.doc_or_404(doc_id)


def seed() -> None:
    if db.scalar("SELECT COUNT(*) FROM users WHERE username != 'admin'") > 0:
        log.info("Demo seed skipped: users already exist")
        return

    admin = _user("admin")
    db.update("users", admin["id"], {"password_hash": security.hash_password(DEMO_PASSWORD)})
    _add_user("demo", "Demo User", "admin")
    maya = _add_user("maya", "Maya Patel", "engineer")         # Airframe / Recovery
    rohan = _add_user("rohan", "Rohan Verma", "engineer")      # Avionics Lead
    elena = _add_user("elena", "Elena Chen", "approver")       # Propulsion Lead (Team Alpha)
    alex = _add_user("alex", "Alex Rivera", "approver")        # Chief Engineer / Project Lead
    sam = _add_user("sam", "Sam Becker", "viewer")             # Observer
    _add_user("machinist", "Jordan Lee", "viewer", extra_roles=["machinist"])

    packs.install_for_demo(["standard-parts"], admin["id"])

    root = lifecycle.root_folder_id()
    f_projects = _folder(root, "Projects", admin["id"])
    f_common = _folder(root, "Common-Library", admin["id"])
    _folder(f_common, "Fasteners", admin["id"])
    _folder(f_common, "Bearings and Hardware", admin["id"])

    # Rotating staggered projects: PRJ-01 (Team Alpha) & PRJ-02 (Team Beta)
    f_p1 = _folder(f_projects, "PRJ-01", admin["id"])
    f_p1_avn = _folder(f_p1, "Avionics", admin["id"], workflow_mode="fast_track", lead_user_id=rohan["id"])
    f_p1_prp = _folder(f_p1, "Propulsion", admin["id"], workflow_mode="controlled", lead_user_id=elena["id"])
    f_p1_arf = _folder(f_p1, "Airframe", admin["id"], workflow_mode="controlled", lead_user_id=elena["id"])
    f_p1_rcv = _folder(f_p1, "Recovery", admin["id"], workflow_mode="fast_track")
    f_p1_ejc = _folder(f_p1, "Ejection", admin["id"], workflow_mode="fast_track")

    f_p2 = _folder(f_projects, "PRJ-02", admin["id"])
    _folder(f_p2, "Avionics", admin["id"], workflow_mode="fast_track", lead_user_id=rohan["id"])
    f_p2_prp = _folder(f_p2, "Propulsion", admin["id"], workflow_mode="controlled", lead_user_id=elena["id"])
    _folder(f_p2, "Airframe", admin["id"], workflow_mode="controlled")
    _folder(f_p2, "Recovery", admin["id"], workflow_mode="fast_track")
    _folder(f_p2, "Ejection", admin["id"], workflow_mode="fast_track")

    # Configure custom subsystem numbering & nouns (demonstrating admin configurability)
    for fid, pfx, nouns in (
        (f_p1_avn, "AVN", ["Flight Computer", "PCB", "Telemetry Board", "GPS Module", "Harness", "Bulkhead"]),
        (f_p1_prp, "PRP", ["Nozzle", "Combustion Chamber", "Injector", "Bulkhead", "Closure", "Retainer"]),
        (f_p1_arf, "ARF", ["Airframe Tube", "Fin", "Nosecone", "Coupler", "Centering Ring", "Rail Button"]),
        (f_p1_rcv, "RCV", ["Parachute", "Shock Cord", "Swivel", "Drogue", "Harness"]),
        (f_p1_ejc, "EJC", ["Charge Well", "Piston", "Shear Pin", "Bulkhead", "Coupler"]),
    ):
        numbering.save_subsystem_config(fid, pfx, "100", {"Part": "100", "Assembly": "100", "PCB": "200", "Schematic": "200"}, nouns, admin["id"])

    # Create Projects with stage gates & team names
    today = date.today()
    p1 = projects.create(alex, {
        "code": "PRJ-01",
        "name": "Sounding Vehicle Mk I (Demo)",
        "customer": "Team VEGA Launch Program",
        "stage_gate": "CDR",
        "team_name": "Team Alpha",
        "start_date": (today - timedelta(days=45)).isoformat(),
        "due_date": (today + timedelta(days=45)).isoformat(),
        "next_gate_date": (today + timedelta(days=12)).isoformat(),
        "description": "Demo rocketry project illustrating staggered Team Alpha workflow.",
    })
    db.update("projects", p1["id"], {"folder_id": f_p1})

    p2 = projects.create(alex, {
        "code": "PRJ-02",
        "name": "Hybrid Propulsion Testbed (Demo)",
        "customer": "Team VEGA Static Fire",
        "stage_gate": "PDR",
        "team_name": "Team Beta",
        "start_date": (today - timedelta(days=15)).isoformat(),
        "due_date": (today + timedelta(days=90)).isoformat(),
        "next_gate_date": (today + timedelta(days=25)).isoformat(),
        "description": "Staggered follow-on project assigned to Team Beta.",
    })
    db.update("projects", p2["id"], {"folder_id": f_p2})

    # Scoped single-project memberships: each member assigned to 1 active project/subsystem
    now = db.now()
    for fid, uid, pid, role in (
        (f_p1_avn, rohan["id"], p1["id"], "lead"),
        (f_p1_prp, elena["id"], p1["id"], "lead"),
        (f_p1_arf, maya["id"], p1["id"], "member"),
        (f_p2_prp, elena["id"], p2["id"], "lead"),
    ):
        db.execute(
            "INSERT OR REPLACE INTO subsystem_members (folder_id, user_id, project_id, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (fid, uid, pid, role, now),
        )

    def tb(pn: str, desc: str, mat: str, rev: str = "A") -> dict:
        return {"PART_NO": pn, "DESCRIPTION": desc, "MATERIAL": mat, "REV": rev}

    # --- Propulsion: Nozzle (Rev A -> B) + Chamber ---
    nozzle_l = (50, 60, 120, 60, 50)
    nozzle = _put(elena, f_p1_prp, "PRP-100-010 Graphite Nozzle.dxf",
                  W.shaft(nozzle_l, (60, 75, 95, 75, 65), values=tb("PRP-100-010", "GRAPHITE NOZZLE", "Graphite", "A")),
                  comment="Initial throat geometry")
    _release(alex, nozzle["id"], "Rev A released for machining", submitter=elena)
    lifecycle.revise(elena, nozzle["id"], "Expand exit bell diameter for altitude performance")
    lifecycle.checkout(elena, nozzle["id"])
    _put(elena, f_p1_prp, "PRP-100-010 Graphite Nozzle.dxf",
         W.shaft(nozzle_l, (60, 80, 105, 80, 70), values=tb("PRP-100-010", "GRAPHITE NOZZLE", "Graphite", "B")),
         comment="Expanded exit bell Ø105", doc_id=nozzle["id"])
    _release(alex, nozzle["id"], "Rev B released", submitter=elena)

    nozzle_stl = _put(elena, f_p1_prp, "PRP-100-010 Graphite Nozzle.stl",
                      M.write_stl(M.shaft_mesh(nozzle_l, (60, 80, 105, 80, 70)), "PRP-100-010"),
                      comment="Solid mesh for nozzle rev B")
    _release(alex, nozzle_stl["id"], material="Graphite", description="GRAPHITE NOZZLE", submitter=elena)

    chamber = _put(elena, f_p1_prp, "PRP-100-020 Motor Casing Tube.step",
                   _step_bytes("PRP-100-020 Motor Casing Tube.step", "Elena Chen", "PRP-100-020", "MOTOR CASING TUBE"),
                   comment="6061-T6 pressure vessel casing",
                   props={"Material": "6061-T6", "Description": "MOTOR CASING TUBE"})
    _release(alex, chamber["id"], material="6061-T6", description="MOTOR CASING TUBE", submitter=elena)

    # --- Airframe: Fin + Nosecone ---
    fin = _put(maya, f_p1_arf, "ARF-100-010 Stabilizer Fin.dxf",
               W.flange(240, 160, 4, 10, 60, values=tb("ARF-100-010", "STABILIZER FIN", "Carbon/Al")),
               comment="CNC fin template")
    _release(elena, fin["id"], material="Carbon/Al", description="STABILIZER FIN")

    asm_stl = _put(maya, f_p1_arf, "ARF-100-000 Vehicle Airframe Assembly.stl",
                   M.write_stl(M.box_mesh(480, 160, 160), "ARF-100-000"),
                   comment="Top-level demo vehicle mesh",
                   props={"Material": "Carbon Composite", "Description": "VEHICLE AIRFRAME ASSEMBLY"})
    _release(elena, asm_stl["id"], material="Carbon Composite", description="VEHICLE AIRFRAME ASSEMBLY")

    # --- Recovery & Ejection ---
    well = _put(maya, f_p1_ejc, "EJC-100-010 Charge Well.dxf",
                W.bearing_housing(60, 120, 80, 10, values=tb("EJC-100-010", "CHARGE WELL", "SS304")),
                comment="Black powder charge well")
    _release(maya, well["id"], material="SS304", description="CHARGE WELL")

    drogue = _put(maya, f_p1_rcv, "RCV-100-010 Drogue Swivel Mount.step",
                  _step_bytes("RCV-100-010 Drogue Swivel Mount.step", "Maya Patel", "RCV-100-010", "DROGUE SWIVEL MOUNT"),
                  comment="Drogue shock cord anchor",
                  props={"Material": "7075-T6", "Description": "DROGUE SWIVEL MOUNT"})
    _release(maya, drogue["id"], material="7075-T6", description="DROGUE SWIVEL MOUNT")

    # --- Avionics: KiCad PCB + Schematic (shared base PN) ---
    pcb = _put(rohan, f_p1_avn, "AVN-200-001 Flight Computer.kicad_pcb", _kicad_pcb_bytes("Flight Computer v1"),
               comment="Dual-deploy altimeter and telemetry PCB",
               props={"Material": "FR4", "Description": "FLIGHT COMPUTER PCB"})
    _release(rohan, pcb["id"], "Avionics Lead fast-track release", material="FR4", description="FLIGHT COMPUTER PCB")
    sch = _put(rohan, f_p1_avn, "AVN-200-001 Flight Computer.kicad_sch", _kicad_sch_bytes("Flight Computer v1 Schematic"),
               comment="Dual-deploy altimeter schematic",
               props={"Material": "KiCad", "Description": "FLIGHT COMPUTER SCHEMATIC"})
    _release(rohan, sch["id"], "Avionics Lead fast-track release", material="KiCad", description="FLIGHT COMPUTER SCHEMATIC")

    # Link items to PRJ-01
    for doc in (nozzle, chamber, fin, asm_stl, well, drogue, pcb):
        if doc.get("item_id"):
            projects.link_item(alex, p1["id"], doc["item_id"])

    # Draft concept inside PRJ-02
    _put(elena, f_p2_prp, "injector_plate_concept.step",
         _step_bytes("injector_plate_concept.step", "Elena Chen", "PRP-DRAFT", "INJECTOR CONCEPT"),
         comment="Early injector swirl study")

    # Standard hardware & long-lead buy item for BOM alert demo
    bolt_id = boms.ensure_item("STD-BLT-M6X20", "SOCKET HEAD CAP SCREW ISO 4762 M6X20", alex["id"], material="SS304", make_buy="buy")
    sensor_id = boms.ensure_item("AVN-200-050", "BAROMETRIC ALTIMETER MODULE", rohan["id"], material="COTS", make_buy="buy")

    asm_item_id = lifecycle.doc_or_404(asm_stl["id"])["item_id"]
    bom_id = boms.create(maya["id"], asm_item_id, "A", source="solidworks", note="PRJ-01 baseline eBOM")
    boms.set_lines(maya["id"], bom_id, [
        {"part_number": "PRP-100-010", "qty": 1},
        {"part_number": "PRP-100-020", "qty": 1},
        {"part_number": "ARF-100-010", "qty": 3},
        {"part_number": "EJC-100-010", "qty": 2},
        {"part_number": "RCV-100-010", "qty": 1},
        {"part_number": "AVN-200-001", "qty": 1},
        {"item_id": sensor_id, "qty": 1, "make_or_buy": "Buy", "lead_time_days": 21, "order_status": "Not Ordered"},
        {"item_id": bolt_id, "qty": 12, "make_or_buy": "Buy", "lead_time_days": 3, "order_status": "Ordered"},
    ])
    db.update("boms", bom_id, {"state": "released", "updated_at": db.now()})

    # Deviations & Discussion
    d1 = deviations.create(maya, {
        "title": "Substitute 6061-T6 for fin retainer plate, Static Fire #1",
        "departure": "6061-T6 allowed instead of 7075-T6 for ground test retainer",
        "reason": "7075-T6 sheet delayed at supplier",
        "serials": "PRJ-01 Ground Test Article #1",
        "affected": [{"document_id": fin["id"], "revision": "A"}],
    })
    deviations.add_approver(maya, d1, elena["id"])
    deviations.submit(maya, d1)
    deviations.decide(elena, d1, "approved", "Cleared for ground test article #1.")

    discussions.start(
        maya, "document", nozzle["id"],
        "@elena throat erosion checked after cold-flow check. Ready for Static Fire #1.",
        title="Nozzle throat check", revision="B",
    )

    co1 = changes.create(
        maya, "Update exit bell profile on Graphite Nozzle",
        reason="Thrust simulation showed improved expansion ratio",
        description="Review PRP-100-010 Rev B before CDR freeze.",
        doc_ids=[nozzle["id"]],
        approver_ids=[elena["id"], alex["id"]],
    )
    assert co1 > 0

    # Sample Test Campaign & Deliverables (including 1 overdue deliverable for Team Health demo)
    projects.create_test_campaign(alex, p1["id"], {
        "title": "Static Fire #1 — Cold Flow & Ignition Check",
        "campaign_type": "Static Fire",
        "bom_id": bom_id,
        "deviation_ids": [d1],
        "outcome": "Pass",
        "summary": "Nominal chamber pressure trace; no leaks observed at forward closure.",
        "conducted_at": (today - timedelta(days=5)).isoformat(),
    })
    projects.create_deliverable(alex, p1["id"], {
        "title": "CDR Nozzle Thermal Analysis Report",
        "subsystem_folder_id": f_p1_prp,
        "subsystem_name": "Propulsion",
        "assignee_id": elena["id"],
        "due_date": (today - timedelta(days=3)).isoformat(),
        "status": "in_progress",
    })
    projects.create_deliverable(alex, p1["id"], {
        "title": "Flight Computer Drop-Test Verification",
        "subsystem_folder_id": f_p1_avn,
        "subsystem_name": "Avionics",
        "assignee_id": rohan["id"],
        "due_date": (today + timedelta(days=6)).isoformat(),
        "status": "todo",
    })

    # Numbering counters cleanly past demo allocations
    for prefix, nxt in (("PRP-100-", 25), ("ARF-100-", 15), ("AVN-200-", 55), ("RCV-100-", 12), ("EJC-100-", 12)):
        db.execute("INSERT INTO numbering (prefix, next_value, width) VALUES (?, ?, 3) "
                   "ON CONFLICT (prefix) DO UPDATE SET next_value = excluded.next_value", (prefix, nxt))

    itemmaster.add_oem(alex["id"], "STD", "Standard Aerospace Hardware")
    from .inputs import seed_demo as seed_inputs
    seed_inputs()
