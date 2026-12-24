# SPDX-License-Identifier: AGPL-3.0-or-later
"""General-purpose team model extensions: scoped project memberships, stage gates, close-out gate, test campaigns, and deliverables."""
from __future__ import annotations


def _add_column_if_missing(conn, table: str, column: str, definition: str) -> None:
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def up(conn) -> None:
    _add_column_if_missing(conn, "subsystem_members", "project_id", "INTEGER REFERENCES projects(id) ON DELETE SET NULL")
    _add_column_if_missing(conn, "projects", "stage_gate", "TEXT NOT NULL DEFAULT 'Concept'")
    _add_column_if_missing(conn, "projects", "team_name", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "projects", "next_gate_date", "TEXT")
    _add_column_if_missing(conn, "projects", "closeout_archive_exported_at", "TEXT")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS test_campaigns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            campaign_type TEXT NOT NULL DEFAULT 'Test',
            bom_id INTEGER REFERENCES boms(id) ON DELETE SET NULL,
            as_built_snapshot_json TEXT NOT NULL DEFAULT '{}',
            deviation_ids_json TEXT NOT NULL DEFAULT '[]',
            outcome TEXT NOT NULL DEFAULT 'Pass',
            summary TEXT NOT NULL DEFAULT '',
            input_ids_json TEXT NOT NULL DEFAULT '[]',
            conducted_at TEXT,
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS project_deliverables (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            subsystem_folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
            subsystem_name TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            assignee_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            linked_item_id INTEGER REFERENCES items(id) ON DELETE SET NULL,
            linked_bom_id INTEGER REFERENCES boms(id) ON DELETE SET NULL,
            due_date TEXT,
            status TEXT NOT NULL DEFAULT 'todo',
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )

    conn.execute("CREATE INDEX IF NOT EXISTS idx_test_campaigns_project ON test_campaigns(project_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_deliverables_project_status ON project_deliverables(project_id, status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_deliverables_assignee ON project_deliverables(assignee_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_subsystem_members_user_proj ON subsystem_members(user_id, project_id)")
