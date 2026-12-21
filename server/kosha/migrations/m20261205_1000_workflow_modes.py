# SPDX-License-Identifier: AGPL-3.0-or-later
"""Folder-level workflow modes (fast_track vs controlled) and optional subsystem leads."""

SQL = """
ALTER TABLE folders ADD COLUMN workflow_mode TEXT NOT NULL DEFAULT '';
ALTER TABLE folders ADD COLUMN lead_user_id INTEGER REFERENCES users(id);
"""
