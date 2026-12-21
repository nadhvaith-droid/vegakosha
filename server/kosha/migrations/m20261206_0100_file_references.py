# SPDX-License-Identifier: AGPL-3.0-or-later
"""Versioned parent-child file_references table (CAD assemblies, drawings, exports, ECAD sheets/PCBs)."""

SQL = """
CREATE TABLE IF NOT EXISTS file_references (
  id INTEGER PRIMARY KEY,
  parent_file_version_id INTEGER NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  child_file_version_id INTEGER NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  ref_type TEXT NOT NULL,
  configuration_name TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE(parent_file_version_id, child_file_version_id, ref_type, configuration_name)
);
CREATE INDEX IF NOT EXISTS ix_fref_parent ON file_references(parent_file_version_id);
CREATE INDEX IF NOT EXISTS ix_fref_child ON file_references(child_file_version_id);
"""
