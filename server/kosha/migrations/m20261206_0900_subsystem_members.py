# SPDX-License-Identifier: AGPL-3.0-or-later
"""Subsystem membership table so Home surfaces each user's assigned subsystems first."""
from __future__ import annotations


def up(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS subsystem_members (
            folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL DEFAULT 'member',
            created_at TEXT NOT NULL,
            PRIMARY KEY (folder_id, user_id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_subsystem_members_user ON subsystem_members(user_id)"
    )
