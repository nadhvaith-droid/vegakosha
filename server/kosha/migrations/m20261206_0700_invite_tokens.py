# SPDX-License-Identifier: AGPL-3.0-or-later
"""Invite tokens for onboarding freshman recruits via link or external OAuth2 sign-in."""

SQL = """
CREATE TABLE IF NOT EXISTS invite_tokens (
  id INTEGER PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,
  label TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT 'engineer',
  max_uses INTEGER NOT NULL DEFAULT 25,
  uses INTEGER NOT NULL DEFAULT 0,
  expires_at TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  revoked_at TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_invite_tokens_active ON invite_tokens(revoked_at, expires_at);
"""
