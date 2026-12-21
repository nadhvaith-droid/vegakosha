# SPDX-License-Identifier: AGPL-3.0-or-later
"""Immutable internal UUIDs (file_uuid on documents, item_uuid on items) so renames never break links."""
import uuid

SQL = """
ALTER TABLE documents ADD COLUMN file_uuid TEXT NOT NULL DEFAULT '';
ALTER TABLE items ADD COLUMN item_uuid TEXT NOT NULL DEFAULT '';
"""


def up(conn):
    for table, col in (("documents", "file_uuid"), ("items", "item_uuid")):
        rows = conn.execute(f"SELECT id FROM {table} WHERE {col} = '' OR {col} IS NULL").fetchall()
        for r in rows:
            conn.execute(f"UPDATE {table} SET {col} = ? WHERE id = ?", (str(uuid.uuid4()), r[0]))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_file_uuid ON documents(file_uuid) WHERE file_uuid != ''")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_items_item_uuid ON items(item_uuid) WHERE item_uuid != ''")
