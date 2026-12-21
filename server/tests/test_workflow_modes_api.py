# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dual workflow modes (Fast-Track / Prototyping vs Controlled / Freeze) and non-blocking releases."""
from kosha.cad import dxfwriter as W


def _dxf(pn, desc, material="S355"):
    return W.flange(values={"PART_NO": pn, "DESCRIPTION": desc, "MATERIAL": material})


def _upload(c, folder_id, filename, pn, desc):
    r = c.call("POST", "/api/documents/upload", files={"file": (filename, _dxf(pn, desc))},
               fields={"folder_id": folder_id})
    assert not r["errors"], r
    return r["documents"][0]


def _root(admin):
    return next(f["id"] for f in admin.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_fast_track_default_and_prototyping_state(kosha):
    admin = kosha.client()
    eng = kosha.add_user("ft-eng", "engineer")
    root = _root(admin)
    sub = eng.call("POST", "/api/folders", {"parent_id": root, "name": "Proto Subsystem"})["folder"]["id"]
    # Even when ECO-for-release is switched on globally, Fast-Track folders do not require a formal ECO
    admin.call("PUT", "/api/settings", {"require_eco_for_release": True})
    try:
        doc = _upload(eng, sub, "FT-100-001 Arm.dxf", "FT-100-001", "PROTOTYPE ARM")
        assert doc["workflow_mode"] == "fast_track"

        # Engineer moves In work -> Prototyping without ECO
        proto = eng.call("POST", f"/api/documents/{doc['id']}/state", {"to": "prototyping"})
        assert proto["state"] == "prototyping" and proto["state_label"] == "Prototyping"

        # Engineer self-releases directly from Prototyping (no ECO, no approver gate)
        rel = eng.call("POST", f"/api/documents/{doc['id']}/state", {"to": "released", "comment": "Bench tested ok"})
        assert rel["state"] == "released" and rel["released_revision"] == "A"

        # Direct In work -> Released also works for engineers in Fast-Track mode
        doc2 = _upload(eng, sub, "FT-100-002 Link.dxf", "FT-100-002", "LINK")
        rel2 = eng.call("POST", f"/api/documents/{doc2['id']}/state", {"to": "released"})
        assert rel2["state"] == "released"
    finally:
        admin.call("PUT", "/api/settings", {"require_eco_for_release": False})


def test_controlled_mode_inheritance_and_subsystem_lead(kosha):
    admin = kosha.client()
    eng = kosha.add_user("ct-eng", "engineer")
    lead = kosha.add_user("ct-lead", "engineer")
    appr = kosha.add_user("ct-appr", "approver")
    root = _root(admin)
    parent = admin.call("POST", "/api/folders", {"parent_id": root, "name": "Drive Subsystem"})["folder"]["id"]
    child = eng.call("POST", "/api/folders", {"parent_id": parent, "name": "CAD"})["folder"]["id"]

    # Switch parent to Controlled and designate lead
    lead_id = next(u["id"] for u in admin.call("GET", "/api/users")["users"] if u["username"] == "ct-lead")
    admin.call("PATCH", f"/api/folders/{parent}", {"workflow_mode": "controlled", "lead_user_id": lead_id})
    contents = eng.call("GET", f"/api/folders/{child}/contents")
    assert contents["folder"]["effective_workflow_mode"] == "controlled"
    assert contents["folder"]["effective_lead_user_id"] == lead_id

    doc = _upload(eng, child, "CT-100-001 Hub.dxf", "CT-100-001", "DRIVE HUB")
    assert doc["workflow_mode"] == "controlled"
    # Direct In work -> Released blocked in Controlled mode (must enter In review first)
    err = eng.call("POST", f"/api/documents/{doc['id']}/state", {"to": "released"}, expect=409)
    assert err["code"] == "review_required"

    # Submitted to In review: non-lead engineer cannot release; subsystem lead CAN release
    eng.call("POST", f"/api/documents/{doc['id']}/state", {"to": "in_review"})
    eng.call("POST", f"/api/documents/{doc['id']}/state", {"to": "released"}, expect=403)
    rel = lead.call("POST", f"/api/documents/{doc['id']}/state", {"to": "released"})
    assert rel["state"] == "released"

    # Extra role subsystem_lead works across subsystems too
    extra = kosha.add_user("ct-extra", "engineer")
    extra_id = next(u["id"] for u in admin.call("GET", "/api/users")["users"] if u["username"] == "ct-extra")
    admin.call("PATCH", f"/api/users/{extra_id}", {"roles": ["subsystem_lead"]})
    other = admin.call("POST", "/api/folders", {"parent_id": root, "name": "Chassis", "workflow_mode": "controlled"})["folder"]["id"]
    d2 = _upload(eng, other, "CT-100-002 Rail.dxf", "CT-100-002", "RAIL")
    eng.call("POST", f"/api/documents/{d2['id']}/state", {"to": "in_review"})
    assert extra.call("POST", f"/api/documents/{d2['id']}/state", {"to": "released"})["state"] == "released"
    assert appr.call("GET", f"/api/documents/{d2['id']}")["state"] == "released"


def test_non_blocking_release_branches_next_revision_in_work(kosha):
    admin = kosha.client()
    eng = kosha.add_user("nb-eng", "engineer")
    mate = kosha.add_user("nb-mate", "engineer")
    root = _root(admin)
    doc = _upload(eng, root, "NB-100-001 Mount.dxf", "NB-100-001", "MOTOR MOUNT")

    # Release Rev A with continue_working=True -> Rev A release outputs created and Rev B immediately In work
    nxt = eng.call("POST", f"/api/documents/{doc['id']}/state", {"to": "released", "continue_working": True})
    assert nxt["revision"] == "B" and nxt["state"] == "in_work" and nxt["released_revision"] == "A"

    events = eng.call("GET", f"/api/documents/{doc['id']}")["events"]
    assert any(e["revision"] == "A" and e["to_state"] == "released" for e in events)
    outs = eng.call("GET", f"/api/documents/{doc['id']}/outputs")["outputs"]
    assert outs and any(o["revision"] == "A" for o in outs)

    # Teammate can immediately check out and iterate on Rev B In work
    co = mate.call("POST", f"/api/documents/{doc['id']}/checkout")
    assert co["revision"] == "B" and co["checked_out_by"] is not None
