# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tables for subsystem auto part numbering, canonical naming nouns, and read-only Librarian hygiene suggestions."""
from __future__ import annotations


def up(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS subsystem_numbering (
            folder_id INTEGER PRIMARY KEY REFERENCES folders(id) ON DELETE CASCADE,
            prefix TEXT NOT NULL,
            default_series TEXT NOT NULL DEFAULT '100',
            class_series_json TEXT NOT NULL DEFAULT '{}',
            nouns_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS librarian_suggestions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rule TEXT NOT NULL,
            severity TEXT NOT NULL DEFAULT 'info',
            status TEXT NOT NULL DEFAULT 'pending',
            fingerprint TEXT NOT NULL UNIQUE,
            document_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
            target_document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
            folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
            subsystem_folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
            title TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',
            before_text TEXT NOT NULL DEFAULT '',
            after_text TEXT NOT NULL DEFAULT '',
            action_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            resolved_at TEXT,
            resolved_by INTEGER REFERENCES users(id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_librarian_status_sub ON librarian_suggestions(status, subsystem_folder_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_librarian_doc ON librarian_suggestions(document_id)"
    )
