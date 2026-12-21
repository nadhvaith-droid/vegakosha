# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end tests for freshman recruit invite tokens & OAuth auto-provisioning."""


from harness import Client


def test_invite_token_create_preview_accept_and_revoke(kosha):
    admin = kosha.client()
    lead = kosha.add_user("inv-lead", "approver")

    inv_res = lead.call("POST", "/api/invites", {
        "label": "Fall 2026 Recruits",
        "role": "engineer",
        "max_uses": 2,
        "expires_days": 7,
    })
    tok = inv_res["token"]
    inv_id = inv_res["invite"]["id"]
    assert inv_res["url"].endswith(tok)

    # Preview without auth
    anon = Client(kosha.base)
    prev = anon.call("GET", f"/api/invites/preview?token={tok}")
    assert prev["valid"] is True and prev["role"] == "engineer" and prev["remaining_uses"] == 2

    # Accept invite -> creates active engineer session immediately
    acc = anon.call("POST", "/api/invites/accept", {
        "token": tok,
        "username": "freshman1",
        "full_name": "Maya Patel",
        "email": "maya@gmail.com",
        "password": "StrongStudentPassword!2026",
    })
    assert acc["user"]["role"] == "engineer" and acc["token"]
    c_fresh = Client(kosha.base, acc["token"])
    assert c_fresh.call("GET", "/api/auth/me")["user"]["username"] == "freshman1"

    # Second use succeeds, third blocked (max_uses=2)
    anon.call("POST", "/api/invites/accept", {
        "token": tok,
        "username": "freshman2",
        "full_name": "Leo Kim",
        "password": "StrongStudentPassword!2026",
    })
    anon.call("POST", "/api/invites/accept", {
        "token": tok,
        "username": "freshman3",
        "full_name": "No Room",
        "password": "StrongStudentPassword!2026",
    }, expect=409)

    # Revoke another invite -> preview reports invalid
    inv2 = admin.call("POST", "/api/invites", {"label": "Temp Link", "role": "viewer"})
    admin.call("DELETE", f"/api/invites/{inv2['invite']['id']}")
    assert anon.call("GET", f"/api/invites/preview?token={inv2['token']}")["valid"] is False
