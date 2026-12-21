# SPDX-License-Identifier: AGPL-3.0-or-later
"""Invite tokens for onboarding freshman recruits via invite links or external OAuth2 sign-in."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from . import db, security, sessions
from .web import ROLE_LEVEL, bad, conflict, not_found


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _hash_token(raw: str) -> str:
    return hashlib.sha256((raw or "").encode("utf-8")).hexdigest()


def create_invite(user_id: int, label: str = "", role: str = "engineer", max_uses: int = 25,
                  expires_days: int = 14) -> dict[str, Any]:
    clean_role = (role or "engineer").strip().lower()
    if clean_role not in ROLE_LEVEL or clean_role == "admin":
        raise bad("Invite role must be viewer, engineer, subsystem_lead, or approver.")
    m = max(1, min(500, int(max_uses or 25)))
    days = max(1, min(90, int(expires_days or 14)))
    raw = "ksh_" + secrets.token_urlsafe(24)
    now = db.now()
    exp = (_now() + timedelta(days=days)).isoformat()
    iid = db.insert("invite_tokens", {
        "token_hash": _hash_token(raw),
        "label": " ".join(str(label or "New recruit invite").split())[:120],
        "role": clean_role,
        "max_uses": m,
        "uses": 0,
        "expires_at": exp,
        "created_by": user_id,
        "created_at": now,
    })
    row = db.one(
        "SELECT id, label, role, max_uses, uses, expires_at, created_by, revoked_at, created_at FROM invite_tokens WHERE id = ?",
        (iid,),
    )
    db.audit(user_id, "invite_create", "invite", iid, f"{row['label']} (role {clean_role}, max {m})")
    return {"invite": row, "token": raw, "url": f"/#/invite/{raw}"}


def list_invites() -> list[dict]:
    return db.rows(
        "SELECT it.id, it.label, it.role, it.max_uses, it.uses, it.expires_at, it.created_by, "
        "it.revoked_at, it.created_at, u.full_name AS created_by_name "
        "FROM invite_tokens it LEFT JOIN users u ON u.id = it.created_by ORDER BY it.id DESC LIMIT 100"
    )


def revoke_invite(user_id: int, invite_id: int) -> None:
    row = db.one("SELECT id, label FROM invite_tokens WHERE id = ?", (invite_id,))
    if not row:
        raise not_found("Invite token not found")
    db.update("invite_tokens", invite_id, {"revoked_at": db.now()})
    db.audit(user_id, "invite_revoke", "invite", invite_id, row["label"])


def validate_token(raw_token: str) -> dict | None:
    if not (raw_token or "").strip():
        return None
    row = db.one("SELECT * FROM invite_tokens WHERE token_hash = ?", (_hash_token(raw_token.strip()),))
    if not row or row.get("revoked_at"):
        return None
    if int(row["uses"]) >= int(row["max_uses"]):
        return None
    try:
        if datetime.fromisoformat(row["expires_at"]) < _now():
            return None
    except ValueError:
        return None
    return row


def consume_token(raw_token: str) -> dict:
    row = validate_token(raw_token)
    if not row:
        raise conflict("Invite link is invalid, expired, or has reached its maximum uses.", "invite_invalid")
    db.execute("UPDATE invite_tokens SET uses = uses + 1 WHERE id = ?", (row["id"],))
    return row


def accept_local(raw_token: str, username: str, password: str, full_name: str = "", email: str = "",
                 ip: str = "", user_agent: str = "") -> dict[str, Any]:
    uname = (username or "").strip()
    if len(uname) < 2 or len(uname) > 64:
        raise bad("Username must be 2 to 64 characters.")
    if db.one("SELECT id FROM users WHERE username = ? COLLATE NOCASE", (uname,)):
        raise conflict(f"Username '{uname}' is already taken.")
    prob = security.password_problem(password or "", uname)
    if prob:
        raise bad(prob)
    inv = consume_token(raw_token)
    now = db.now()
    with db.tx():
        uid = db.insert("users", {
            "username": uname,
            "full_name": (full_name or uname).strip()[:200],
            "email": (email or "").strip()[:200],
            "role": inv["role"],
            "password_hash": security.hash_password(password),
            "ui_mode": "expert",
            "created_at": now,
        })
        db.audit(uid, "invite_accept", "user", uid, f"joined via invite #{inv['id']} ({inv['label']}) as {inv['role']}")
    user = db.one("SELECT * FROM users WHERE id = ?", (uid,))
    token = sessions.create(uid, ip, user_agent)
    return {"user": user, "token": token, "invite_role": inv["role"]}
