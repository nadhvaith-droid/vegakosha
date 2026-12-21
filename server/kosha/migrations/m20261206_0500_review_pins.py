# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spatial 3D/2D/ECAD review_pins anchored per file_version_id with severity, assignee, and status workflow."""

SQL = """
CREATE TABLE IF NOT EXISTS review_pins (
  id INTEGER PRIMARY KEY,
  document_id INTEGER NOT NULL REFERENCES documents(id),
  file_version_id INTEGER NOT NULL REFERENCES versions(id),
  author_id INTEGER NOT NULL REFERENCES users(id),
  view_type TEXT NOT NULL,
  coordinates_json TEXT NOT NULL DEFAULT '{}',
  body TEXT NOT NULL,
  assignee_id INTEGER REFERENCES users(id),
  due_date TEXT NOT NULL DEFAULT '',
  severity TEXT NOT NULL DEFAULT 'comment',
  status TEXT NOT NULL DEFAULT 'open',
  resolved_by INTEGER REFERENCES users(id),
  resolved_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_review_pins_doc ON review_pins(document_id, file_version_id, status);
CREATE INDEX IF NOT EXISTS ix_review_pins_assignee ON review_pins(assignee_id, status);
"""
