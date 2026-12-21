# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end: folder-scoped Subsystem Lead permissions (/Avionics vs /Chassis) and Machinist / Shop Read-Only preset."""
from __future__ import annotations

from kosha.cad import dxfwriter as W
from harness import Client


def _dxf(pn, desc, mat="6061-T6"):
    return W.flange(values={"PART_NO": pn, "DESCRIPTION": desc, "MATERIAL": mat})


def _root(admin):
    return next(f["id"] for f in admin.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_scoped_subsystem_lead_cannot_act_outside_their_folder(kosha):
    admin = kosha.client()
    av_lead = kosha.add_user("av-lead", "engineer")
    av_eng = kosha.add_user("av-eng", "engineer")
    ch_eng = kosha.add_user("ch-eng", "engineer")
    chief = kosha.add_user("chief", "approver")

    users = {u["username"]: u["id"] for u in admin.call("GET", "/api/users")["users"]}
    root = _root(admin)
    av_folder = admin.call("POST", "/api/folders", {
        "parent_id": root, "name": "Avionics", "workflow_mode": "controlled", "lead_user_id": users["av-lead"],
    })["folder"]["id"]
    av_pcb = av_eng.call("POST", "/api/folders", {"parent_id": av_folder, "name": "PCB"})["folder"]["id"]
    ch_folder = admin.call("POST", "/api/folders", {
        "parent_id": root, "name": "Chassis", "workflow_mode": "controlled",
    })["folder"]["id"]

    # Avionics Lead HAS authority inside /Avionics and nested /Avionics/PCB
    av_doc = av_eng.call("POST", "/api/documents/upload",
                         files={"file": ("AV-100-001 BMS.dxf", _dxf("AV-100-001", "BMS BOARD", "FR4"))},
                         fields={"folder_id": av_pcb})["documents"][0]
    av_eng.call("POST", f"/api/documents/{av_doc['id']}/state", {"to": "in_review"})
    # Lead can send back another engineer's file inside their subsystem, then approve/release it
    assert av_lead.call("POST", f"/api/documents/{av_doc['id']}/state", {"to": "in_work"})["state"] == "in_work"
    av_eng.call("POST", f"/api/documents/{av_doc['id']}/state", {"to": "in_review"})
    assert av_lead.call("POST", f"/api/documents/{av_doc['id']}/state", {"to": "released"})["state"] == "released"

    # Lead can change workflow mode & force-unlock inside /Avionics
    av_eng.call("POST", f"/api/documents/{av_doc['id']}/revise")
    av_eng.call("POST", f"/api/documents/{av_doc['id']}/checkout", {"machine_name": "AV-BENCH"})
    assert av_lead.call("POST", f"/api/documents/{av_doc['id']}/undo-checkout",
                        {"force": True, "reason": "Lead override"})["locked_by"] is None
    assert av_lead.call("PATCH", f"/api/folders/{av_pcb}", {"workflow_mode": "fast_track"})["folder"]["workflow_mode"] == "fast_track"

    # Scoped ECO whose files are all under /Avionics can be approved and implemented by Avionics Lead
    co_av = av_eng.call("POST", "/api/changes", {
        "title": "Release AV-100-001 Rev B", "document_ids": [av_doc["id"]], "approver_ids": [users["av-lead"]],
        "ic_fit": "yes", "ic_mix": "yes", "ic_function": "yes",
    })
    av_eng.call("POST", f"/api/changes/{co_av['id']}/submit")
    av_lead.call("POST", f"/api/changes/{co_av['id']}/decide", {"decision": "approved", "comment": "Looks good"})
    imp = av_lead.call("POST", f"/api/changes/{co_av['id']}/implement")
    assert any("released" in x for x in imp["done"])

    # Outside /Avionics (e.g. /Chassis), av-lead has NO approver/lead authority
    ch_doc = ch_eng.call("POST", "/api/documents/upload",
                         files={"file": ("CH-100-001 Tube.dxf", _dxf("CH-100-001", "MAIN HOOP"))},
                         fields={"folder_id": ch_folder})["documents"][0]
    ch_eng.call("POST", f"/api/documents/{ch_doc['id']}/state", {"to": "in_review"})
    av_lead.call("POST", f"/api/documents/{ch_doc['id']}/state", {"to": "in_work"}, expect=403)
    av_lead.call("POST", f"/api/documents/{ch_doc['id']}/state", {"to": "released"}, expect=403)
    av_lead.call("PATCH", f"/api/folders/{ch_folder}", {"workflow_mode": "fast_track"}, expect=403)

    ch_eng.call("POST", f"/api/documents/{ch_doc['id']}/state", {"to": "in_work"})
    ch_eng.call("POST", f"/api/documents/{ch_doc['id']}/checkout")
    av_lead.call("POST", f"/api/documents/{ch_doc['id']}/undo-checkout", {"force": True}, expect=403)

    ch_eng.call("POST", f"/api/documents/{ch_doc['id']}/undo-checkout")
    co_ch = ch_eng.call("POST", "/api/changes", {
        "title": "Chassis update", "document_ids": [ch_doc["id"]], "approver_ids": [users["chief"]],
    })
    ch_eng.call("POST", f"/api/changes/{co_ch['id']}/submit")
    av_lead.call("POST", f"/api/changes/{co_ch['id']}/decide", {"decision": "approved"}, expect=403)
    chief.call("POST", f"/api/changes/{co_ch['id']}/decide", {"decision": "approved"})
    av_lead.call("POST", f"/api/changes/{co_ch['id']}/implement", expect=403)


def test_machinist_shop_read_only_preset(kosha):
    admin = kosha.client()
    eng = kosha.add_user("shop-eng", "engineer")
    root = _root(admin)

    # Create user via Machinist preset
    created = admin.call("POST", "/api/users", {
        "username": "shop-sam", "full_name": "Sam Machinist", "password": "Machinist-Password-1", "preset": "machinist",
    })["user"]
    assert created["role"] == "viewer" and "machinist" in created["roles"] and not created["view_only"]

    sam = Client(kosha.base)
    sam.call("POST", "/api/auth/login", {"username": "shop-sam", "password": "Machinist-Password-1"})
    sam.token = sam.call("POST", "/api/auth/login", {"username": "shop-sam", "password": "Machinist-Password-1"})["token"]

    draft = eng.call("POST", "/api/documents/upload",
                     files={"file": ("concept_bracket.sldprt", b"draft-solidworks")},
                     fields={"folder_id": root})["documents"][0]
    rel = eng.call("POST", "/api/documents/upload",
                   files={"file": ("SH-100-001 Bracket.dxf", _dxf("SH-100-001", "BRACKET"))},
                   fields={"folder_id": root})["documents"][0]
    eng.call("POST", f"/api/documents/{rel['id']}/state", {"to": "released"})

    # Machinist sees ONLY released files in explorer & search, never unreleased drafts
    visible = {d["id"] for d in sam.call("GET", f"/api/folders/{root}/contents")["documents"]}
    assert rel["id"] in visible and draft["id"] not in visible
    sam.call("GET", f"/api/documents/{draft['id']}", expect=404)

    # Machinist CAN download released files for shop machining, CANNOT mutate anything
    raw, _ = sam.call("GET", f"/api/documents/{rel['id']}/file", raw=True)
    assert raw
    sam.call("POST", f"/api/documents/{rel['id']}/revise", expect=403)
    sam.call("POST", f"/api/documents/{draft['id']}/checkout", expect=403)
