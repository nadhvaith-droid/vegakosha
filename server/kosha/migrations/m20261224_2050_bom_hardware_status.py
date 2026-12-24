# SPDX-License-Identifier: AGPL-3.0-or-later
"""Add optional hardware_status audit tag on bom_lines for legacy overhaul verification."""
from __future__ import annotations


def up(conn) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(bom_lines)").fetchall()}
    if "hardware_status" not in cols:
        conn.execute("ALTER TABLE bom_lines ADD COLUMN hardware_status TEXT NOT NULL DEFAULT 'unset'")
