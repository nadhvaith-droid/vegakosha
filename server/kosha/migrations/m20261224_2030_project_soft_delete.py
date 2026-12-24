# SPDX-License-Identifier: AGPL-3.0-or-later
"""Soft-delete and Recycle Bin restore columns for projects (safe mistake/scrap workflow)."""
from __future__ import annotations


def _add_column_if_missing(conn, table: str, column: str, definition: str) -> None:
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def up(conn) -> None:
    _add_column_if_missing(conn, "projects", "deleted", "INTEGER NOT NULL DEFAULT 0")
    _add_column_if_missing(conn, "projects", "deleted_at", "TEXT")
    _add_column_if_missing(conn, "projects", "deleted_by", "INTEGER REFERENCES users(id)")
    _add_column_if_missing(conn, "projects", "delete_reason", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "projects", "deleted_doc_ids_json", "TEXT NOT NULL DEFAULT '[]'")
