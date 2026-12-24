# SPDX-License-Identifier: AGPL-3.0-or-later
"""Configurable project properties, subsystems, custom stage pipeline, and stage links on deliverables/test logs."""
from __future__ import annotations


def _add_column_if_missing(conn, table: str, column: str, definition: str) -> None:
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def up(conn) -> None:
    _add_column_if_missing(conn, "projects", "category", "TEXT NOT NULL DEFAULT 'Internal R&D'")
    _add_column_if_missing(conn, "projects", "lead_user_id", "INTEGER REFERENCES users(id) ON DELETE SET NULL")
    _add_column_if_missing(conn, "projects", "properties_json", "TEXT NOT NULL DEFAULT '{}'")
    _add_column_if_missing(conn, "projects", "subsystems_json", "TEXT NOT NULL DEFAULT '[]'")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS project_stages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 0,
            name TEXT NOT NULL,
            target_date TEXT,
            status TEXT NOT NULL DEFAULT 'upcoming',
            checklist_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_project_stages_proj_pos ON project_stages(project_id, position)")

    _add_column_if_missing(conn, "project_deliverables", "stage_id", "INTEGER REFERENCES project_stages(id) ON DELETE SET NULL")
    _add_column_if_missing(conn, "test_campaigns", "stage_id", "INTEGER REFERENCES project_stages(id) ON DELETE SET NULL")
