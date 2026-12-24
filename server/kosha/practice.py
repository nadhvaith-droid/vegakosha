# SPDX-License-Identifier: AGPL-3.0-or-later
"""The practice folder, *Training — safe to try* (specification 5.6).

People try every action there with their own permissions. Once a day its files go to the recycle bin, so it starts
empty again. Nothing is lost: the bin keeps them for the usual number of days.
"""
from __future__ import annotations

from . import db

NAME = "Training — safe to try"
SETTING = "practice_folder_id"


def enabled() -> bool:
    return bool(db.get_setting("practice_folder"))


def folder_id() -> int | None:
    """The practice folder, if it exists (it is made when Kosha starts with the setting switched on)."""
    fid = db.get_setting(SETTING)
    if fid and db.one("SELECT id FROM folders WHERE id = ?", (fid,)):
        return int(fid)
    return None


def ensure() -> int | None:
    """Make the practice folder once, under the top folder. An admin who deletes it afterwards is not overruled."""
    if not enabled():
        return None
    if db.get_setting(SETTING):
        fid = folder_id()
        if fid:
            ensure_training_assembly(fid)
        return fid
    from .lifecycle import root_folder_id
    root = root_folder_id()
    with db.tx():
        row = db.one("SELECT id FROM folders WHERE parent_id = ? AND name = ? COLLATE NOCASE", (root, NAME))
        fid = row["id"] if row else db.insert("folders", {"parent_id": root, "name": NAME, "created_at": db.now()})
        db.set_setting(SETTING, fid)
    ensure_training_assembly(fid)
    return fid


def _mini_step(name: str) -> bytes:
    return (
        "ISO-10303-21;\nHEADER;\n"
        f"FILE_DESCRIPTION(('Training Sandbox {name}'),'2;1');\n"
        f"FILE_NAME('{name}.step','2026-12-24T00:00:00',('Training'),('VEGAKosha'),'','','');\n"
        "FILE_SCHEMA(('AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF'));\nENDSEC;\n"
        "DATA;\n#10 = PRODUCT_DEFINITION('id','v1',#20,#30);\n"
        "#20 = PRODUCT_DEFINITION_FORMATION('A','',#40);\n"
        f"#40 = PRODUCT('{name}','{name}','',());\nENDSEC;\nEND-ISO-10303-21;\n"
    ).encode("utf-8")


def _mini_dxf(title: str) -> bytes:
    return (
        "0\nSECTION\n2\nENTITIES\n"
        "0\nLINE\n8\n0\n10\n0\n20\n0\n30\n0\n11\n120\n21\n0\n31\n0\n"
        "0\nLINE\n8\n0\n10\n120\n20\n0\n30\n0\n11\n120\n21\n60\n31\n0\n"
        "0\nLINE\n8\n0\n10\n120\n20\n60\n30\n0\n11\n0\n21\n60\n31\n0\n"
        "0\nLINE\n8\n0\n10\n0\n20\n60\n30\n0\n11\n0\n21\n0\n31\n0\n"
        f"0\nTEXT\n8\n0\n10\n10\n20\n28\n30\n0\n40\n6\n1\n{title}\n"
        "0\nENDSEC\n0\nEOF\n"
    ).encode("utf-8")


def ensure_training_assembly(fid: int | None = None) -> int:
    """Seed a minimal 4-file practice mini-assembly in Training Sandbox if it currently has zero active files."""
    fid = fid or folder_id()
    if not fid:
        return 0
    existing = db.scalar("SELECT COUNT(*) FROM documents WHERE folder_id = ? AND deleted = 0", (fid,)) or 0
    if existing > 0:
        return 0
    admin = db.one("SELECT * FROM users ORDER BY id LIMIT 1")
    if not admin:
        return 0
    import io
    from . import lifecycle
    files = [
        ("TRN-100-001 Mounting Bracket.step", _mini_step("TRN-100-001 Mounting Bracket"), "TRN-100-001", "Mounting Bracket"),
        ("TRN-100-002 Hex Bolt M6.step", _mini_step("TRN-100-002 Hex Bolt M6"), "TRN-100-002", "Hex Bolt M6"),
        ("TRN-100-000 Bracket Assembly.sldasm", b"VEGAKosha Training Assembly Placeholder", "TRN-100-000", "Bracket Assembly"),
        ("TRN-100-000 Bracket Assembly.dxf", _mini_dxf("TRN-100-000 Bracket Assembly"), "TRN-100-000", "Bracket Assembly Drawing"),
    ]
    created: dict[str, dict] = {}
    for fname, raw, pn, desc in files:
        try:
            doc = lifecycle.checkin(admin, fid, fname, io.BytesIO(raw), comment="Training Sandbox starter",
                                    props={"part_number": pn, "description": desc})
            created[fname] = doc
        except Exception:
            continue
    # Link assembly -> bracket/bolt and drawing -> assembly in file_references
    def _latest_vid(d: dict | None) -> int | None:
        if not d:
            return None
        return db.scalar("SELECT id FROM versions WHERE document_id = ? ORDER BY version DESC LIMIT 1", (d["id"],))
    asm_v = _latest_vid(created.get("TRN-100-000 Bracket Assembly.sldasm"))
    brk_v = _latest_vid(created.get("TRN-100-001 Mounting Bracket.step"))
    blt_v = _latest_vid(created.get("TRN-100-002 Hex Bolt M6.step"))
    drw_v = _latest_vid(created.get("TRN-100-000 Bracket Assembly.dxf"))
    now = db.now()
    for pvid, cvid, rtype in ((asm_v, brk_v, "assembly_child"), (asm_v, blt_v, "assembly_child"), (drw_v, asm_v, "drawing_ref")):
        if pvid and cvid:
            try:
                db.execute(
                    "INSERT OR IGNORE INTO file_references (parent_file_version_id, child_file_version_id, ref_type, configuration_name, created_at) "
                    "VALUES (?, ?, ?, '', ?)",
                    (pvid, cvid, rtype, now),
                )
            except Exception:
                pass
    return len(created)


def _subtree(fid: int) -> list[int]:
    ids, todo = [], [fid]
    while todo:
        f = todo.pop()
        ids.append(f)
        todo += [r["id"] for r in db.rows("SELECT id FROM folders WHERE parent_id = ?", (f,))]
    return ids


def in_practice(doc: dict) -> bool:
    """A file in the practice folder, or one that was cleared out of it into the recycle bin."""
    fid = folder_id()
    if not fid:
        return False
    if doc.get("deleted") and doc.get("deleted_path") is not None:
        top = db.scalar("SELECT name FROM folders WHERE id = ?", (fid,)) or NAME
        return doc["deleted_path"] == top or doc["deleted_path"].startswith(top + "/")
    return doc["folder_id"] in _subtree(fid)


def is_practice_item(item_id: int | None) -> bool:
    """An item made only from practice files (an item with no files at all is a real one)."""
    if not item_id or not folder_id():
        return False
    docs = db.rows("SELECT id, folder_id, deleted, deleted_path FROM documents WHERE item_id = ?", (item_id,))
    return bool(docs) and all(in_practice(d) for d in docs)


def clear() -> dict:
    """Once a day: every file in the practice folder goes to the recycle bin (its folders stay)."""
    fid = folder_id()
    if not fid:
        return {"cleared": 0}
    from .filesafety import to_bin
    ids = _subtree(fid)
    marks = ",".join("?" * len(ids))
    with db.tx():
        docs = db.rows(f"SELECT * FROM documents WHERE folder_id IN ({marks}) AND deleted = 0", ids)
        for d in docs:
            to_bin(None, d)
        if docs:
            db.audit(None, "practice_clear", "folder", fid, f"{len(docs)} file{'s' if len(docs) != 1 else ''} "
                     "from the practice folder to the recycle bin")
    return {"cleared": len(docs)}
