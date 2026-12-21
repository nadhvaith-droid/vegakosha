# SPDX-License-Identifier: AGPL-3.0-or-later
"""publish_jobs worker queue and immutable derived_artifacts attached per file_version_id."""

SQL = """
CREATE TABLE IF NOT EXISTS publish_jobs (
  id INTEGER PRIMARY KEY,
  document_id INTEGER NOT NULL REFERENCES documents(id),
  file_version_id INTEGER NOT NULL REFERENCES versions(id),
  job_type TEXT NOT NULL,
  target_agent TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  trigger_state TEXT NOT NULL DEFAULT 'in_review',
  requested_by INTEGER,
  claimed_by TEXT NOT NULL DEFAULT '',
  claimed_at TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  completed_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_publish_jobs_status ON publish_jobs(target_agent, status, id);
CREATE INDEX IF NOT EXISTS ix_publish_jobs_doc ON publish_jobs(document_id, id DESC);

CREATE TABLE IF NOT EXISTS derived_artifacts (
  id INTEGER PRIMARY KEY,
  document_id INTEGER NOT NULL REFERENCES documents(id),
  file_version_id INTEGER NOT NULL REFERENCES versions(id),
  job_id INTEGER REFERENCES publish_jobs(id),
  artifact_kind TEXT NOT NULL,
  filename TEXT NOT NULL,
  mime_type TEXT NOT NULL DEFAULT 'application/octet-stream',
  blob_sha TEXT NOT NULL,
  size INTEGER NOT NULL DEFAULT 0,
  watermark_text TEXT NOT NULL DEFAULT '',
  created_by INTEGER,
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_derived_ver_kind ON derived_artifacts(file_version_id, artifact_kind);
CREATE INDEX IF NOT EXISTS ix_derived_doc ON derived_artifacts(document_id, file_version_id);
"""
