# SPDX-License-Identifier: AGPL-3.0-or-later
"""Demo Engineering data — student FSAE / Formula-style engineering team.

Builds a small, realistic multi-subsystem vehicle workspace so every screen, BOM, workflow mode, scoped-lead
permission, copy design, diff view, review pin, and onboarding Q&A has live data to work with right after setup.

Run with:  python -m kosha --demo   (only seeds an empty installation)
"""
from __future__ import annotations

import io
import logging

from . import access, boms, changes, db, deviations, discussions, itemmaster, lifecycle, packs, security
from .cad import dxfwriter as W
from .cad import mesh as M

log = logging.getLogger("kosha.seed")

DEMO_PASSWORD = "demo"


def _step_bytes(name: str, author: str, product: str, desc: str) -> bytes:
    """Minimal valid ISO-10303-21 STEP file so previews and checksums work reliably."""
    text = (
        "ISO-10303-21;\n"
        "HEADER;\n"
        "FILE_DESCRIPTION(('Student Engineering Team CAD Model'), '2;1');\n"
        f"FILE_NAME('{name}', '2026-03-01T12:00:00', ('{author}'), ('VEGAKosha Racing Team'), "
        "'VEGAKosha STEP Exporter', 'FreeCAD / SolidWorks', '');\n"
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\n"
        "ENDSEC;\n"
        "DATA;\n"
        f"#10 = PRODUCT('{product}', '{desc}', '', (#20));\n"
        "#20 = PRODUCT_CONTEXT('', #30, 'mechanical');\n"
        "#30 = APPLICATION_CONTEXT('automotive design');\n"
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
        f'  (title_block (title "{title}") (rev "A") (company "VEGAKosha Student Racing"))\n'
        f'  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))\n'
        f')\n'
    ).encode("utf-8")


def _kicad_sch_bytes(title: str) -> bytes:
    return (
        f'(kicad_sch (version 20231120) (generator "eeschema")\n'
        f'  (title_block (title "{title}") (rev "A") (company "VEGAKosha Student Racing"))\n'
        f')\n'
    ).encode("utf-8")


def _user(username: str) -> dict:
    u = db.one("SELECT * FROM users WHERE username = ?", (username,))
    if not u:
        raise RuntimeError(f"Missing seeded user: {username}")
    return u


def _add_user(username: str, full_name: str, role: str, *, extra_roles: list[str] | None = None) -> dict:
    uid = db.insert("users", {
        "username": username, "full_name": full_name, "email": f"{username}@fsae.example",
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


def _seed_quality(maya: dict, elena: dict, alex: dict, shaft_doc: dict, key_item_id: int,
                  bracket_doc: dict, eco_number: str) -> None:
    d1 = deviations.create(maya, {
        "title": "Substitute 7075-T6 bellcrank spacer stock, batch 12",
        "departure": "7075-T6 extrusion allowed instead of 6061-T6 for CNC bellcrank spacer",
        "reason": "6061-T6 bar out of stock before competition shakedown",
        "serials": "Car #42 batch 12",
        "affected": [{"document_id": bracket_doc["id"], "revision": "A"}],
    })
    deviations.add_approver(maya, d1, elena["id"])
    deviations.submit(maya, d1)
    deviations.decide(elena, d1, "approved", "Cleared for shakedown batch 12.")

    d2 = deviations.create(maya, {
        "title": "Temporary parallel key chamfer tolerance",
        "departure": "Allow 0.8 mm chamfer instead of 0.5 mm on upright hub key",
        "reason": "Student machine shop tooling availability",
        "serials": "Front left corner batch 13",
        "affected": [{"item_id": key_item_id}],
    })
    deviations.add_approver(maya, d2, alex["id"])
    deviations.submit(maya, d2)

    discussions.start(
        maya, "document", shaft_doc["id"],
        f"@alex seeing minor fretting marks on the front upright hub seat during testing. Raised {eco_number} to bump seat to Ø115.",
        title="Hub seat fretting", revision="C",
    )


def _seed_change_requests(sam: dict, bracket_doc: dict) -> None:
    from . import change_requests
    change_requests.create(sam, "Add quick-jack lifting lugs on rear frame",
                           "Pit crew cannot hook the quick-jack cleanly without welded rear lifting lugs.",
                           bracket_doc["id"])


def _seed_item_master(alex: dict) -> None:
    itemmaster.add_oem(alex["id"], "OMW", "Oerlikon Motorsport Works")
    sleeve_id = boms.ensure_item("SUS-100-021", "SPHERICAL BEARING SLEEVE", alex["id"], material="42CrMo4")
    db.update("items", sleeve_id, {"family": "SUS", "spare": 1, "wear_part": 1, "updated_at": db.now()})
    itemmaster.add_oem_ref(alex["id"], sleeve_id, {
        "oem": "OMW", "oem_model": "FS-260", "oem_part_number": "S44.10-21",
        "source": "reverse_engineered", "fit": "direct",
    })


def seed() -> None:
    if db.scalar("SELECT COUNT(*) FROM users WHERE username != 'admin'") > 0:
        log.info("Demo seed skipped: users already exist")
        return

    admin = _user("admin")
    db.update("users", admin["id"], {"password_hash": security.hash_password(DEMO_PASSWORD)})
    _add_user("demo", "Demo User", "admin")                           # Simple demo login (demo / demo)
    maya = _add_user("maya", "Maya Patel", "engineer")                # Freshman
    rohan = _add_user("rohan", "Rohan Verma", "engineer")             # Avionics Lead
    elena = _add_user("elena", "Elena Chen", "approver")              # Powertrain & Chassis Lead
    alex = _add_user("alex", "Alex Rivera", "approver")               # Chief Engineer
    sam = _add_user("sam", "Sam Becker", "viewer")                    # Viewer (reads drawings & discussions)
    _add_user("machinist", "Jordan Lee", "viewer", extra_roles=["machinist"])  # Shop Read-Only preset

    packs.install_for_demo(["standard-parts"], admin["id"])

    root = lifecycle.root_folder_id()
    f_chassis = _folder(root, "Chassis", admin["id"], workflow_mode="controlled", lead_user_id=elena["id"])
    f_frame = _folder(f_chassis, "Frame Assembly", admin["id"])
    f_susp = _folder(root, "Suspension", admin["id"], workflow_mode="fast_track")
    f_front = _folder(f_susp, "Front Corner", admin["id"])
    f_pwr = _folder(root, "Powertrain", admin["id"], workflow_mode="controlled", lead_user_id=elena["id"])
    f_batt = _folder(f_pwr, "Battery Pack", admin["id"])
    f_avn = _folder(root, "Avionics-PCB", admin["id"], workflow_mode="fast_track", lead_user_id=rohan["id"])
    f_aero = _folder(root, "Aero", admin["id"], workflow_mode="fast_track")
    f_undertray = _folder(f_aero, "Undertray", admin["id"])
    f_std = _folder(root, "Standard Parts", admin["id"])
    _folder(f_std, "Bearings and Hardware", admin["id"])
    _folder(f_std, "Fasteners", admin["id"])

    def tb(pn: str, desc: str, mat: str, rev: str = "A") -> dict:
        return {"PART_NO": pn, "DESCRIPTION": desc, "MATERIAL": mat, "REV": rev}

    # --- Suspension: 3 released DXF revisions (A -> B -> C) + 3D STL + unstructured draft CAD file ---
    shaft_l = (60, 80, 220, 80, 80)
    shaft = _put(maya, f_front, "SUS-100-020 Pushrod Upright Shaft.dxf",
                 W.shaft(shaft_l, (80, 90, 100, 90, 80), values=tb("SUS-100-020", "UPRIGHT SHAFT", "C45", "A")),
                 comment="Initial pushrod upright shaft")
    _release(elena, shaft["id"], "Rev A released")

    lifecycle.revise(maya, shaft["id"], "Step up material to 42CrMo4 and hub seat Ø105")
    lifecycle.checkout(maya, shaft["id"])
    _put(maya, f_front, "SUS-100-020 Pushrod Upright Shaft.dxf",
         W.shaft(shaft_l, (80, 95, 105, 95, 80), values=tb("SUS-100-020", "UPRIGHT SHAFT", "42CrMo4", "B")),
         comment="Material 42CrMo4; hub seat Ø105", doc_id=shaft["id"])
    _release(elena, shaft["id"], "Rev B released")

    lifecycle.revise(maya, shaft["id"], "Enlarge hub seat to Ø110")
    lifecycle.checkout(maya, shaft["id"])
    _put(maya, f_front, "SUS-100-020 Pushrod Upright Shaft.dxf",
         W.shaft(shaft_l, (80, 95, 110, 95, 80), values=tb("SUS-100-020", "UPRIGHT SHAFT", "42CrMo4", "C")),
         comment="Hub seat enlarged to Ø110", doc_id=shaft["id"])
    _release(elena, shaft["id"], "Rev C released")

    shaft_stl = M.write_stl(M.shaft_mesh(shaft_l, (80, 95, 110, 95, 80)), "SUS-100-020")
    shaft_3d = _put(maya, f_front, "SUS-100-020 Pushrod Upright Shaft.stl", shaft_stl,
                    comment="Solid mesh for upright shaft rev C")
    _release(elena, shaft_3d["id"], material="42CrMo4", description="UPRIGHT SHAFT")

    upright = _put(maya, f_front, "SUS-100-010 Front Upright.dxf",
                   W.flange(240, 190, 6, 12, 110, values=tb("SUS-100-010", "FRONT UPRIGHT", "7075-T6")),
                   comment="Front upright bearing seat drawing")
    _release(elena, upright["id"])

    key_doc = _put(maya, f_front, "SUS-100-050 Parallel Key 28x16x100.dxf",
                   W.flange(100, 60, 2, 8, 28, values=tb("SUS-100-050", "PARALLEL KEY", "C45")),
                   comment="Drive shaft parallel key")
    _release(elena, key_doc["id"])

    # Draft CAD without strict PN in In work (Fast-Track mode supports natural draft names)
    _put(maya, f_susp, "upright_concept_v2.sldprt", b"KOSHA-DEMO-SLDPRT-UPRIGHT-CONCEPT-V2",
         comment="Early upright pocket study before PN assignment")

    # --- Chassis parts & Assembly STL/DXF ---
    bracket_doc = _put(maya, f_frame, "CHS-100-031 Bellcrank Bracket.dxf",
                       W.bearing_housing(80, 180, 110, 14, values=tb("CHS-100-031", "BELLCRANK BRACKET", "6061-T6")),
                       comment="Front bellcrank mount bracket")
    _release(elena, bracket_doc["id"])

    asm_mesh = M.write_stl(M.box_mesh(420, 280, 190), "CHS-100-000")
    asm_stl = _put(maya, f_frame, "CHS-100-000 Formula Chassis Assembly.stl", asm_mesh,
                   comment="Full spaceframe chassis & front corner mesh",
                   props={"Material": "4130 Chromoly", "Description": "CHASSIS ASSEMBLY"})
    _release(elena, asm_stl["id"], material="4130 Chromoly", description="CHASSIS ASSEMBLY")

    asm_dxf = _put(maya, f_frame, "CHS-100-000 Formula Chassis Assembly.dxf",
                   W.flange(420, 360, 8, 16, 140, values=tb("CHS-100-000", "CHASSIS ASSEMBLY", "4130")),
                   comment="Chassis general arrangement drawing")
    _release(elena, asm_dxf["id"])

    # --- Powertrain: Battery Enclosure STEP (v1 Elena -> v2 Maya, so Maya is the last editor!) ---
    batt_step_v1 = _step_bytes("PWR-100-001 Battery Enclosure.step", "Elena Chen", "PWR-100-001", "BATTERY ENCLOSURE")
    batt = _put(elena, f_batt, "PWR-100-001 Battery Enclosure.step", batt_step_v1,
                comment="Initial 600V accumulator enclosure shell",
                props={"Material": "5052-H32", "Description": "BATTERY ENCLOSURE"})
    lifecycle.checkout(maya, batt["id"], reason="Adding HV firewall flanges and BMS tabs")
    batt_step_v2 = _step_bytes("PWR-100-001 Battery Enclosure.step", "Maya Patel", "PWR-100-001",
                               "BATTERY ENCLOSURE - HV FIREWALL UPDATE")
    _put(maya, f_batt, "PWR-100-001 Battery Enclosure.step", batt_step_v2,
         comment="Added HV firewall flanges and BMS harness bulkhead cutout", doc_id=batt["id"],
         props={"Material": "5052-H32", "Description": "BATTERY ENCLOSURE"})
    _release(elena, batt["id"], "Enclosure rev A released for sheet metal bend",
             material="5052-H32", description="BATTERY ENCLOSURE")
    batt_item_id = lifecycle.doc_or_404(batt["id"])["item_id"]
    db.update("items", batt_item_id, {"material": "5052-H32", "description": "BATTERY ENCLOSURE", "updated_at": db.now()})

    # Bought-out powertrain item & standard hardware items for BOM + copy design
    cell_id = boms.ensure_item("PWR-100-040", "BMS HV CELL MODULE 6S", elena["id"], material="Li-NMC", make_buy="buy")
    brg_id = boms.ensure_item("STD-BRG-22220", "SPHERICAL BEARING SKF 22220", alex["id"], material="Bearing steel", make_buy="buy")
    bh_id = boms.ensure_item("STD-BH-2208", "BEARING HOUSING SNL 2208", alex["id"], material="EN-GJL-200", make_buy="buy")
    bolt_id = boms.ensure_item("STD-BLT-M16X60", "HEX BOLT ISO 4017 M16X60 8.8", alex["id"], material="8.8 Steel", make_buy="buy")
    wsh_id = boms.ensure_item("STD-WSH-M16", "PLAIN WASHER ISO 7089 M16", alex["id"], material="Steel", make_buy="buy")

    # Keep standard numbering counters clean for new prefixes (e.g. CHS-200-)
    for prefix, nxt in (("CHS-100-", 32), ("SUS-100-", 51), ("PWR-100-", 41)):
        db.execute("INSERT INTO numbering (prefix, next_value, width) VALUES (?, ?, 3) "
                   "ON CONFLICT (prefix) DO UPDATE SET next_value = excluded.next_value", (prefix, nxt))

    # Set clean descriptions & families for main engineering BOM parts
    for pn, desc, mat, fam in (
        ("CHS-100-000", "CHASSIS ASSEMBLY", "4130 Chromoly", "CHS"),
        ("SUS-100-010", "FRONT UPRIGHT", "7075-T6", "SUS"),
        ("SUS-100-020", "UPRIGHT SHAFT", "42CrMo4", "SUS"),
        ("CHS-100-031", "BELLCRANK BRACKET", "6061-T6", "CHS"),
        ("SUS-100-050", "PARALLEL KEY 28X16X100", "C45", "SUS"),
    ):
        iid = db.scalar("SELECT id FROM items WHERE part_number = ?", (pn,))
        if iid:
            db.update("items", iid, {"description": desc, "material": mat, "family": fam, "updated_at": db.now()})

    # Build and release top-level Engineering BOM (eBOM) for CHS-100-000
    asm_item_id = lifecycle.doc_or_404(asm_stl["id"])["item_id"]
    bom_id = boms.create(maya["id"], asm_item_id, "A", source="solidworks", note="FSAE Car #42 baseline eBOM")
    boms.set_lines(maya["id"], bom_id, [
        {"part_number": "SUS-100-010", "qty": 1},
        {"part_number": "SUS-100-020", "qty": 1},
        {"part_number": "PWR-100-001", "qty": 1},
        {"part_number": "CHS-100-031", "qty": 1},
        {"part_number": "SUS-100-050", "qty": 1},
        {"item_id": brg_id, "qty": 2},
        {"item_id": cell_id, "qty": 2},
        {"item_id": bolt_id, "qty": 8},
        {"item_id": wsh_id, "qty": 8},
    ])
    db.update("boms", bom_id, {"state": "released", "updated_at": db.now()})
    db.update("items", bh_id, {"updated_at": db.now()})

    # --- Avionics-PCB: KiCad files promoted via Fast-Track mode by Avionics Lead ---
    pcb = _put(rohan, f_avn, "AVN-100-001 BMS Master.kicad_pcb", _kicad_pcb_bytes("BMS Master 12S"),
               comment="12S HV BMS master PCB layout", props={"Material": "FR4", "Description": "BMS MASTER PCB"})
    _release(rohan, pcb["id"], "Avionics Lead fast-track release", material="FR4", description="BMS MASTER PCB")
    sch = _put(rohan, f_avn, "AVN-100-002 BMS Master.kicad_sch", _kicad_sch_bytes("BMS Master 12S Schematic"),
               comment="12S HV BMS master schematic", props={"Material": "KiCad", "Description": "BMS MASTER SCHEMATIC"})
    _release(rohan, sch["id"], "Avionics Lead fast-track release", material="KiCad", description="BMS MASTER SCHEMATIC")

    # --- Aero: STEP + released DXF ---
    wing = _put(maya, f_aero, "AER-100-001 Front Wing Endplate.step",
                _step_bytes("AER-100-001 Front Wing Endplate.step", "Maya Patel", "AER-100-001", "FRONT WING ENDPLATE"),
                comment="2026 front wing endplate STEP",
                props={"Material": "Carbon/Al", "Description": "FRONT WING ENDPLATE"})
    _release(maya, wing["id"], "Fast-track aero prototype release", material="Carbon/Al", description="FRONT WING ENDPLATE")

    diffuser = _put(maya, f_undertray, "AER-100-020 Undertray Diffuser Fin.dxf",
                    W.flange(300, 220, 4, 10, 80, values=tb("AER-100-020", "DIFFUSER FIN", "Carbon/Al")),
                    comment="CNC fixture profile for diffuser strake")
    _release(elena, diffuser["id"])

    # --- Change Orders: ECO-1 revises SUS-100-020 to rev D & SUS-100-010 to rev B ---
    co1 = changes.create(
        maya, "Increase pushrod shaft hub seat to Ø115",
        reason="Field report: fretting at upright hub seat during endurance test",
        description="Enlarge Ø110 hub seat to Ø115 h6 and check upright bore fit.",
        doc_ids=[shaft["id"], upright["id"]],
        approver_ids=[elena["id"]],
    )
    changes.revise_items(maya, co1)

    co2 = changes.create(
        maya, "Add BMS harness grommet on battery enclosure",
        reason="Telemetry harness strain relief clearance",
        doc_ids=[batt["id"]],
        approver_ids=[elena["id"], alex["id"]],
    )
    assert co2 > 0

    _seed_quality(maya, elena, alex, shaft, lifecycle.doc_or_404(key_doc["id"])["item_id"],
                  bracket_doc, changes.co_or_404(co1)["number"])
    _seed_item_master(alex)
    _seed_change_requests(sam, bracket_doc)

    from .inputs import seed_demo as seed_inputs
    seed_inputs()
