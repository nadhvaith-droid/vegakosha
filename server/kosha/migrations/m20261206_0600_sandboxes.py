# SPDX-License-Identifier: AGPL-3.0-or-later
"""Copy-on-Write Sandboxes: lightweight folder/assembly pointers allowing trunk-free experimentation."""

SQL = """
CREATE TABLE IF NOT EXISTS sandboxes (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  source_folder_id INTEGER REFERENCES folders(id),
  owner_id INTEGER NOT NULL REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  promoted_at TEXT,
  archived_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_sandboxes_owner ON sandboxes(owner_id, status);

CREATE TABLE IF NOT EXISTS sandbox_files (
  id INTEGER PRIMARY KEY,
  sandbox_id INTEGER NOT NULL REFERENCES sandboxes(id) ON DELETE CASCADE,
  source_document_id INTEGER NOT NULL REFERENCES documents(id),
  base_version_id INTEGER NOT NULL REFERENCES versions(id),
  base_version INTEGER NOT NULL,
  filename TEXT NOT NULL,
  ext TEXT NOT NULL,
  blob_sha TEXT NOT NULL,
  size INTEGER NOT NULL DEFAULT 0,
  comment TEXT NOT NULL DEFAULT '',
  dirty INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_sandbox_doc ON sandbox_files(sandbox_id, source_document_id);
"""
