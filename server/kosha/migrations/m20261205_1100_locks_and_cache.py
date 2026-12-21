# SPDX-License-Identifier: AGPL-3.0-or-later
"""Document lock metadata (reason, machine) and per-user local workspace cache version tracking."""

SQL = """
ALTER TABLE documents ADD COLUMN lock_reason TEXT NOT NULL DEFAULT '';
ALTER TABLE documents ADD COLUMN lock_machine TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS workspace_cache (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    document_id     INTEGER NOT NULL REFERENCES documents(id),
    machine_name    TEXT    NOT NULL DEFAULT '',
    file_version_id INTEGER REFERENCES versions(id),
    local_version   INTEGER NOT NULL DEFAULT 0,
    local_path      TEXT    NOT NULL DEFAULT '',
    backup_pending  INTEGER NOT NULL DEFAULT 0,
    updated_at      TEXT    NOT NULL,
    UNIQUE(user_id, document_id, machine_name)
);

CREATE INDEX IF NOT EXISTS idx_ws_cache_user ON workspace_cache(user_id, document_id);
"""
