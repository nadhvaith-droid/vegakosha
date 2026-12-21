# SPDX-License-Identifier: AGPL-3.0-or-later
"""AI assistance end to end, with the Demo Engineering data and a fake AI provider add-in (no model, no network).

Off by default; the admin chooses a provider and features; suggestions change nothing until a person accepts
them (audited); Ask Kosha only sees what the asking person may open; a failing provider leaves work untouched.
"""
import json
import time

import pytest

from ai_fake import FAKE, make_fake_provider, requests_made, set_mode
from harness import KoshaServer

OFFICIAL = "org.kosha.openai-compatible"
UNREACHABLE = "The AI assistant could not be reached; your work is safe. Try again later or ask your administrator."


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("addins")
    make_fake_provider(root)
    s = KoshaServer(demo=True, env={"KOSHA_ADDIN_DIR": str(root)}).start()
    yield s
    s.stop()


def _item(client, pn):
    return next(i for i in client.call("GET", f"/api/items?q={pn}")["items"] if i["part_number"] == pn)


def _poll(client, sug, timeout=15):
    deadline = time.time() + timeout
    while sug["status"] == "pending" and time.time() < deadline:
        time.sleep(0.2)
        sug = client.call("GET", f"/api/ai/suggestions/{sug['id']}")
    return sug


def test_ai_is_off_until_the_admin_switches_it_on(server):
    maya = server.client("maya")
    st = maya.call("GET", "/api/ai/status")
    assert st == {"on": False, "features": {"changelog": False, "ask": False, "drawing_check": False,
                                            "ocr": False, "voice": False}, "provider": "", "why": ""}
    r = maya.call("POST", "/api/ai/ask", {"question": "Which shaft?"}, expect=409)
    assert r["code"] == "ai_off" and "switched off" in r["error"]
    maya.call("POST", "/api/ai/classify", {"subject": "item", "id": 1}, expect=404)
    maya.call("GET", "/api/ai/settings", expect=403)

    admin = server.client()
    s = admin.call("GET", "/api/ai/settings")
    assert s["settings"]["provider"] == "" and not any(s["settings"]["features"].values())
    assert s["settings"]["send_properties"] and not s["settings"]["send_file_text"] and not s["settings"]["send_people"]
    prov = {p["id"]: p for p in s["providers"]}
    assert prov[OFFICIAL]["status"] == "enabled" and not prov[OFFICIAL]["ready"]
    assert "Model name" in prov[OFFICIAL]["why"]                  # installed, but sends nothing until set up
    assert prov[FAKE]["status"] == "awaiting_approval" and not prov[FAKE]["ready"]
    assert admin.call("PUT", "/api/ai/settings", {"provider": "com.example.nothing"}, expect=400)["error"]
    admin.call("PUT", "/api/ai/settings", {"features": {"weather": True}}, expect=400)
    admin.call("PUT", "/api/ai/settings", {"features": {"classify": True}}, expect=400)
    admin.call("PUT", "/api/ai/settings", {"timeout_s": 5}, expect=400)

    # a chosen provider that is not ready yet: the features stay off, and the admin is told why
    admin.call("PUT", "/api/ai/settings", {"provider": FAKE, "features": {"changelog": True, "ask": True}})
    st = maya.call("GET", "/api/ai/status")
    assert not st["on"] and "not ready" in st["why"]

    admin.call("POST", f"/api/addins/{FAKE}/enable")
    st = maya.call("GET", "/api/ai/status")
    assert st["on"] and st["features"] == {"changelog": True, "ask": True, "drawing_check": False,
                                           "ocr": False, "voice": False}
    assert st["provider"] == "Fake AI"
    t = admin.call("POST", "/api/ai/test")
    assert t["ok"] and '"OK"' in t["message"]
    audit = admin.call("GET", "/api/audit?limit=20")["entries"]
    assert any(e["action"] == "ai_settings" and FAKE in e["details"] for e in audit)


def test_change_log_draft_is_editable_and_its_use_is_audited(server):
    maya, admin = server.client("maya"), server.client()
    co = next(c for c in maya.call("GET", "/api/changes")["changes"] if c["title"].startswith("Increase pushrod"))
    server.client("sam").call("POST", "/api/ai/changelog", {"subject": "change_order", "id": co["id"]}, expect=403)
    sug = _poll(maya, maya.call("POST", "/api/ai/changelog", {"subject": "change_order", "id": co["id"],
                                                              "note": "Fretting seen at two sites"}))
    assert sug["status"] == "ready", sug
    sec = sug["result"]["sections"]
    assert sec["what"].startswith("- Hub seat") and sec["effect"] == "- Shafts in stock need rework"
    assert sug["result"]["from_rules"] == []
    sent = admin.call("GET", f"/api/ai/requests/{sug['id']}/sent")["sent"]["messages"][1]["content"]
    assert f"Change order {co['number']}" in sent and "Fretting seen at two sites" in sent
    assert "Maya" not in sent                                        # people's names are not sent by default
    with server.db() as con:
        gens = [r[0] for r in con.execute("SELECT generator FROM changelog_drafts WHERE subject = 'change_order' AND "
                                          "subject_id = ?", (co["id"],)).fetchall()]
    assert f"ai:{FAKE}" in gens

    # nothing is saved until the engineer saves; the save names the draft, and the audit log says so
    assert maya.call("GET", f"/api/changes/{co['id']}/changelog")["saved"] is None
    sec = dict(sec, why="Fretting at the hub seat, seen at two sites.")
    maya.call("PUT", f"/api/changes/{co['id']}/changelog", {"note": "Fretting seen at two sites", "sections": sec,
                                                            "ai_suggestion_id": sug["id"]})
    assert maya.call("GET", f"/api/ai/suggestions/{sug['id']}")["decision"] == "edited"
    audit = admin.call("GET", f"/api/audit?entity=change_order&entity_id={co['id']}")["entries"]
    assert any(e["action"] == "ai_accept" and f"#{sug['id']} accepted with changes" in e["details"] for e in audit)


def test_ask_kosha_answers_from_records_the_person_may_open(server):
    maya, elena, sam, admin = server.client("maya"), server.client("elena"), server.client("sam"), server.client()
    a = _poll(sam, sam.call("POST", "/api/ai/ask", {"question": "Which material is the upright shaft SUS-100-020 made of?"}))
    assert a["status"] == "ready" and a["result"]["known"], a
    src = a["result"]["sources"]
    assert src and src[0]["ref"] == "R1" and src[0]["link"].startswith("#/")
    assert "[R1]" in a["result"]["answer"]
    maya.call("GET", f"/api/ai/suggestions/{a['id']}", expect=403)             # answers are private
    admin.call("GET", f"/api/ai/suggestions/{a['id']}", expect=403)

    # onboarding Q&A across subsystems: who last edited the battery enclosure?
    admin.call("PUT", "/api/ai/settings", {"send_people": True})
    try:
        who = _poll(maya, maya.call("POST", "/api/ai/ask", {"question": "Who last edited the battery enclosure?"}))
        assert who["status"] == "ready" and who["result"]["known"], who
        sent_who = admin.call("GET", f"/api/ai/requests/{who['id']}/sent")["sent"]["messages"][1]["content"]
        assert "PWR-100-001 Battery Enclosure.step" in sent_who
        assert "/Powertrain/Battery Pack" in sent_who
        assert "last edited by Maya Patel" in sent_who
    finally:
        admin.call("PUT", "/api/ai/settings", {"send_people": False})

    # a restricted input (approvers only) reaches Elena's question but never Maya's
    q = "What is the accumulator sponsor budget allocation?"
    mine = _poll(maya, maya.call("POST", "/api/ai/ask", {"question": q}))
    hers = _poll(elena, elena.call("POST", "/api/ai/ask", {"question": q}))
    sent_maya = admin.call("GET", f"/api/ai/requests/{mine['id']}/sent")["sent"]["messages"][1]["content"]
    sent_elena = admin.call("GET", f"/api/ai/requests/{hers['id']}/sent")["sent"]["messages"][1]["content"]
    assert "Sponsor powertrain budget allocation" in sent_elena and "Sponsor powertrain budget allocation" not in sent_maya
    assert all(r["label"] != "Sponsor powertrain budget allocation" for r in mine["result"]["records"])

    # nothing in Kosha matches: a plain "I don't know", and the provider is not even asked
    n = len(requests_made(server))
    none = maya.call("POST", "/api/ai/ask", {"question": "zqxv wobblefrotz?"})
    assert none["status"] == "ready" and not none["result"]["known"]
    assert none["result"]["answer"].startswith("I don't know") and len(requests_made(server)) == n
    maya.call("POST", "/api/ai/ask", {"question": "x"}, expect=400)


def test_a_failing_provider_leaves_work_untouched_and_says_so_plainly(server):
    maya, admin = server.client("maya"), server.client()
    sleeve = _item(maya, "SUS-100-021")
    co2 = next(c for c in maya.call("GET", "/api/changes")["changes"] if "battery" in c["title"].lower())
    set_mode(server, "broken")
    try:
        a = _poll(maya, maya.call("POST", "/api/ai/ask", {"question": "Who checked out the bearing sleeve?"}))
        c = _poll(maya, maya.call("POST", "/api/ai/changelog", {"subject": "change_order", "id": co2["id"], "note": "x"}))
    finally:
        set_mode(server, "ok")
    assert a["status"] == "failed" and a["error"] == UNREACHABLE and "detail" not in a
    assert c["status"] == "failed" and c["error"] == UNREACHABLE
    assert "fake AI service is down" in admin.call("GET", "/api/ai/settings")["requests"][0]["message"]
    assert _item(maya, "SUS-100-021")["description"] == sleeve["description"]
    # a failed request is not reused: "Try again" asks again
    ok = _poll(maya, maya.call("POST", "/api/ai/changelog", {"subject": "change_order", "id": co2["id"], "note": "x"}))
    assert ok["status"] == "ready" and ok["id"] != c["id"]

    set_mode(server, "garbage")
    try:
        g = _poll(maya, maya.call("POST", "/api/ai/changelog", {"subject": "change_order", "id": co2["id"], "note": "garbage"}))
    finally:
        set_mode(server, "ok")
    assert g["status"] == "failed" and "could not read the answer" in g["error"]

    set_mode(server, "slow")
    try:
        p = maya.call("POST", "/api/ai/ask", {"question": "Which upright shaft belongs to suspension?", "wait": 0})
        assert p["status"] == "pending"
        assert _poll(maya, p)["status"] == "ready"
    finally:
        set_mode(server, "ok")


def test_switching_a_feature_off_hides_it_again(server):
    admin, maya = server.client(), server.client("maya")
    admin.call("PUT", "/api/ai/settings", {"features": {"ask": False}})
    st = maya.call("GET", "/api/ai/status")
    assert st["features"] == {"changelog": True, "ask": False, "drawing_check": False, "ocr": False, "voice": False}
    maya.call("POST", "/api/ai/ask", {"question": "Which shaft?"}, expect=409)
    admin.call("PUT", "/api/ai/settings", {"provider": ""})
    assert not maya.call("GET", "/api/ai/status")["on"]
