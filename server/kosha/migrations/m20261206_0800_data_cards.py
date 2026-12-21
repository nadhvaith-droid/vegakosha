# SPDX-License-Identifier: AGPL-3.0-or-later
"""JSON-schema Data Cards per document category (MCAD, Drawing, PCB, Spec Doc)."""

SQL = """
CREATE TABLE IF NOT EXISTS data_card_schemas (
  id INTEGER PRIMARY KEY,
  doc_category TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  schema_json TEXT NOT NULL,
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_card_values (
  document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
  values_json TEXT NOT NULL DEFAULT '{}',
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL
);
"""
