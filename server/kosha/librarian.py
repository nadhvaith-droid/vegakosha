# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deterministic, read-only idle Librarian Advisor (zero AI, zero silent mutations).

* Tracks ``last_user_activity_at`` across API/SSE requests via ``touch_activity()``.
* A lightweight background daemon wakes every 60 seconds and scans ONLY when the server has been
  idle (default >= 15 minutes) and no active upload/publish jobs are running.
* Strictly read-only on vault files/folders: writes proposals into ``librarian_suggestions`` only.
* If any user sends a request during a scan, ``abort_on_activity=True`` yields cleanly with no
  rollback required.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from . import db, lifecycle, naming, notifications, numbering
from .addins import registry
from .packs import PackConfig

log = logging.getLogger("kosha.librarian")

DEFAULT_IDLE_SECONDS = 900.0
POLL_INTERVAL_SECONDS = 60.0

_activity_lock = threading.Lock()
_last_activity_mono: float = time.monotonic()
_worker_started = False

_STD_PATTERNS = [
    (re.compile(r"(?:^|[^A-Za-z0-9])ISO[\s_\-]*4762(?:$|[^A-Za-z0-9])", re.IGNORECASE), "ISO 4762", "Socket head cap screw"),
    (re.compile(r"(?:^|[^A-Za-z0-9])ISO[\s_\-]*4017(?:$|[^A-Za-z0-9])", re.IGNORECASE), "ISO 4017", "Hex head bolt"),
    (re.compile(r"(?:^|[^A-Za-z0-9])ISO[\s_\-]*4014(?:$|[^A-Za-z0-9])", re.IGNORECASE), "ISO 4014", "Hex head bolt (partial thread)"),
    (re.compile(r"(?:^|[^A-Za-z0-9])ISO[\s_\-]*4032(?:$|[^A-Za-z0-9])", re.IGNORECASE), "ISO 4032", "Hex nut"),
    (re.compile(r"(?:^|[^A-Za-z0-9])ISO[\s_\-]*7089(?:$|[^A-Za-z0-9])", re.IGNORECASE), "ISO 7089", "Plain washer"),
    (re.compile(r"(?:^|[^A-Za-z0-9])DIN[\s_\-]*912(?:$|[^A-Za-z0-9])", re.IGNORECASE), "ISO 4762 (DIN 912)", "Socket head cap screw"),
    (re.compile(r"(?:^|[^A-Za-z0-9])DIN[\s_\-]*933(?:$|[^A-Za-z0-9])", re.IGNORECASE), "ISO 4017 (DIN 933)", "Hex head bolt"),
    (re.compile(r"(?:^|[^A-Za-z0-9])620[0-9](?:-[0-9A-Z]+)?(?:$|[^A-Za-z0-9])", re.IGNORECASE), "ISO 15 Bearing", "Deep groove ball bearing"),
    (re.compile(r"(?:^|[^A-Za-z0-9])M(?:3|4|5|6|8|10|12|14|16|20|24)\s*[xX×]\s*\d+(?:$|[^A-Za-z0-9])"), "ISO Fastener", "Metric fastener"),
]


def touch_activity() -> None:
    global _last_activity_mono
    with _activity_lock:
        _last_activity_mono = time.monotonic()


def set_last_activity_mono(ts: float) -> None:
    """For deterministic unit testing of the idle gate."""
    global _last_activity_mono
    with _activity_lock:
        _last_activity_mono = ts


def idle_seconds_elapsed() -> float:
    with _activity_lock:
        return max(0.0, time.monotonic() - _last_activity_mono)


def _has_active_jobs() -> bool:
    try:
        if db.scalar("SELECT 1 FROM publish_jobs WHERE status IN ('queued', 'running') LIMIT 1"):
            return True
    except Exception:
        pass
    try:
        if db.scalar("SELECT 1 FROM uploads WHERE finished_at IS NULL LIMIT 1"):
            return True
    except Exception:
        pass
    return False


def is_server_idle(idle_seconds: float = DEFAULT_IDLE_SECONDS) -> bool:
    if idle_seconds_elapsed() < idle_seconds:
        return False
    return not _has_active_jobs()


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    s = str(ts).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _rel_doc_path(doc_id: int) -> str:
    d = db.one("SELECT folder_id, filename FROM documents WHERE id = ?", (doc_id,))
    if not d:
        return ""
    parts = [p["name"] for p in lifecycle.folder_path(d["folder_id"]) if p.get("parent_id")]
    parts.append(d["filename"])
    return "/".join(parts)


def _fingerprint(rule: str, *parts) -> str:
    raw = "|".join([rule, *[str(p or "") for p in parts]])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _propose(*, rule: str, severity: str, fingerprint: str, doc: dict | None,
             target_doc_id: int | None = None, title: str, detail: str,
             before_text: str, after_text: str, action: dict) -> bool:
    folder_id = doc["folder_id"] if doc else None
    sub = numbering.top_subsystem_folder(folder_id) if folder_id else None
    sub_id = sub["id"] if sub and sub.get("parent_id") is not None else None
    rc = db.execute(
        "INSERT OR IGNORE INTO librarian_suggestions "
        "(rule, severity, status, fingerprint, document_id, target_document_id, folder_id, subsystem_folder_id, "
        "title, detail, before_text, after_text, action_json, created_at) "
        "VALUES (?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            rule,
            severity,
            fingerprint,
            doc["id"] if doc else None,
            target_doc_id,
            folder_id,
            sub_id,
            title[:200],
            detail[:1000],
            before_text[:300],
            after_text[:300],
            json.dumps(action),
            db.now(),
        ),
    )
    return bool(rc and rc > 0)


def _check_std_match(filename: str) -> tuple[str, str] | None:
    stem, _ = naming._stem(filename)
    for rx, std, label in _STD_PATTERNS:
        m = rx.search(stem)
        if m:
            return std, f"{label} ({m.group(0).strip()})"
    try:
        cfg = PackConfig.current()
        low = stem.lower()
        for tbl in getattr(cfg, "tables", {}).values():
            std = getattr(tbl, "standard", "") or ""
            if std and std.lower() in low:
                return std, getattr(tbl, "label", std)
    except Exception:
        pass
    return None


def _doc_has_valid_pn(doc: dict) -> bool:
    if doc.get("part_number"):
        return True
    rx = db.get_setting("part_number_regex") or ""
    stem, _ = naming._stem(doc.get("filename") or "")
    if rx:
        try:
            m = re.match(rx, stem, re.IGNORECASE)
            if m and m.group(1):
                return True
        except re.error:
            pass
    return bool(numbering._PN_STEM_RE.search(stem))


def run_scan(*, abort_on_activity: bool = False, idle_seconds: float = DEFAULT_IDLE_SECONDS,
             stale_checkout_hours: int = 72, orphan_days: int = 30) -> dict:
    """Run all 6 read-only deterministic hygiene rules and record proposals."""
    created = 0
    aborted = False

    def should_abort() -> bool:
        return abort_on_activity and not is_server_idle(idle_seconds)

    if should_abort():
        return {"aborted": True, "created": 0, "rules_checked": 0}

    docs = db.rows(
        "SELECT d.id, d.filename, d.ext, d.folder_id, d.item_id, d.state, d.latest_version, "
        "d.created_by, d.checked_out_by, d.checked_out_at, d.updated_at, "
        "v.id AS version_id, v.blob_sha, "
        "i.part_number, i.standard_item_id "
        "FROM documents d "
        "LEFT JOIN versions v ON v.document_id = d.id AND v.version = d.latest_version "
        "LEFT JOIN items i ON i.id = d.item_id "
        "WHERE d.deleted = 0 ORDER BY d.id ASC"
    )
    by_id = {d["id"]: d for d in docs}
    by_ver = {d["version_id"]: d for d in docs if d.get("version_id")}

    # Rule 1: Exact Binary Duplicates (identical sha256)
    by_sha: dict[str, list[dict]] = {}
    for d in docs:
        sha = d.get("blob_sha") or ""
        if sha:
            by_sha.setdefault(sha, []).append(d)
    for sha, group in by_sha.items():
        if should_abort():
            aborted = True
            break
        if len(group) < 2:
            continue
        primary = group[0]
        for dup in group[1:]:
            if dup.get("item_id") and dup.get("item_id") == primary.get("item_id"):
                continue
            fp = _fingerprint("exact_duplicate", sha, dup["id"], primary["id"])
            if _propose(
                rule="exact_duplicate",
                severity="warn",
                fingerprint=fp,
                doc=dup,
                target_doc_id=primary["id"],
                title=f"Exact duplicate binary: {dup['filename']}",
                detail=f"Identical SHA-256 ({sha[:12]}) to {primary['filename']}. Consolidate or link to the primary part.",
                before_text=dup["filename"],
                after_text=f"Link to {primary.get('part_number') or primary['filename']}",
                action={"op": "link_item", "target_document_id": primary["id"], "item_id": primary.get("item_id")},
            ):
                created += 1

    if aborted:
        return {"aborted": True, "created": created, "rules_checked": 1}

    # Rule 2: Normalized Name Clashes across folders/items
    by_norm: dict[str, list[dict]] = {}
    for d in docs:
        norm = naming.normalize_name(d["filename"])
        if len(norm) >= 4:
            by_norm.setdefault(norm, []).append(d)
    for norm, group in by_norm.items():
        if should_abort():
            aborted = True
            break
        if len(group) < 2:
            continue
        primary = group[0]
        for other in group[1:]:
            if other.get("item_id") and other.get("item_id") == primary.get("item_id"):
                continue
            if other.get("blob_sha") and other.get("blob_sha") == primary.get("blob_sha"):
                continue  # Already covered by Rule 1
            # Ignore same base PN part + drawing pair
            pn_a = primary.get("part_number") or numbering._linked_doc_pn(primary["id"])
            pn_b = other.get("part_number") or numbering._linked_doc_pn(other["id"])
            if pn_a and pn_a == pn_b:
                continue
            fp = _fingerprint("name_clash", norm, primary["id"], other["id"])
            if _propose(
                rule="name_clash",
                severity="warn",
                fingerprint=fp,
                doc=other,
                target_doc_id=primary["id"],
                title=f"Normalized name clash: {other['filename']}",
                detail=f"Shares normalized name '{norm}' with {primary['filename']}. Check if this is a duplicate part.",
                before_text=other["filename"],
                after_text=f"Review against {primary['filename']}",
                action={"op": "advisory", "target_document_id": primary["id"]},
            ):
                created += 1

    if aborted:
        return {"aborted": True, "created": created, "rules_checked": 2}

    # Rule 3: Filename Hygiene / Missing PN
    svc = numbering.NumberingService()
    for d in docs:
        if should_abort():
            aborted = True
            break
        banned = naming.check_banned_suffix(d["filename"])
        needs_pn = d.get("state") in ("prototyping", "in_review") and not _doc_has_valid_pn(d)
        if not banned and not needs_pn:
            continue
        clean = naming.sanitize_filename(d["filename"]) if banned else d["filename"]
        proposed_name = clean
        if needs_pn:
            prev = svc.preview_for_folder(d["folder_id"], part_class="Assembly" if (d.get("ext") or "").lower() == "sldasm" else "Part")
            if prev.get("part_number"):
                proposed_name = f"{prev['part_number']} {clean}"
        reasons = []
        if banned:
            reasons.append("contains version/junk suffix")
        if needs_pn:
            reasons.append(f"missing valid PN in {d['state']}")
        fp = _fingerprint("filename_hygiene", d["id"], d["filename"], proposed_name)
        if _propose(
            rule="filename_hygiene",
            severity="warn" if needs_pn else "info",
            fingerprint=fp,
            doc=d,
            title=f"Filename hygiene: {d['filename']}",
            detail="File " + " and ".join(reasons) + ". Approve to rename cleanly.",
            before_text=d["filename"],
            after_text=proposed_name,
            action={
                "op": "rename",
                "filename": proposed_name,
                "allocate_pn": needs_pn,
                "folder_id": d["folder_id"],
            },
        ):
            created += 1

    if aborted:
        return {"aborted": True, "created": created, "rules_checked": 3}

    # Rule 4: Subsystem Prefix Mismatch (PN prefix or parent assembly lives in another subsystem)
    sub_cfgs = numbering.list_subsystem_configs()
    prefix_to_sub: dict[str, dict] = {}
    for sc in sub_cfgs:
        prefix_to_sub.setdefault(sc["prefix"].upper(), sc)

    for d in docs:
        if should_abort():
            aborted = True
            break
        cur_sub = numbering.top_subsystem_folder(d["folder_id"])
        if not cur_sub or cur_sub.get("parent_id") is None:
            continue
        pn = (d.get("part_number") or numbering._linked_doc_pn(d["id"]) or "").upper()
        target_sub = None
        reason = ""
        if pn and "-" in pn:
            pfx = pn.split("-", 1)[0]
            cand = prefix_to_sub.get(pfx)
            if cand and cand["folder_id"] != cur_sub["id"]:
                target_sub = cand
                reason = f"Part number prefix '{pfx}-' belongs to subsystem '{cand['subsystem_name']}'."
        if not target_sub and d.get("version_id"):
            parent_rows = db.rows(
                "SELECT parent_file_version_id FROM file_references WHERE child_file_version_id = ?",
                (d["version_id"],),
            )
            parent_subs: set[int] = set()
            for pr in parent_rows:
                pd = by_ver.get(pr["parent_file_version_id"])
                if pd:
                    ps = numbering.top_subsystem_folder(pd["folder_id"])
                    if ps and ps.get("parent_id") is not None:
                        parent_subs.add(ps["id"])
            if len(parent_subs) == 1:
                only_sub_id = next(iter(parent_subs))
                if only_sub_id != cur_sub["id"]:
                    cand = next((c for c in sub_cfgs if c["folder_id"] == only_sub_id), None)
                    if cand:
                        target_sub = cand
                        reason = f"Only referenced by parent assemblies in '{cand['subsystem_name']}'."
        if target_sub:
            fp = _fingerprint("subsystem_mismatch", d["id"], cur_sub["id"], target_sub["folder_id"])
            if _propose(
                rule="subsystem_mismatch",
                severity="info",
                fingerprint=fp,
                doc=d,
                title=f"Subsystem mismatch: {d['filename']}",
                detail=reason,
                before_text=f"/{cur_sub['name']}/{d['filename']}",
                after_text=f"/{target_sub['subsystem_name']}/{d['filename']}",
                action={"op": "move", "target_folder_id": target_sub["folder_id"]},
            ):
                created += 1

    if aborted:
        return {"aborted": True, "created": created, "rules_checked": 4}

    # Rule 5: Standard-Library Match
    for d in docs:
        if should_abort():
            aborted = True
            break
        if d.get("standard_item_id"):
            continue
        hit = _check_std_match(d["filename"])
        if not hit:
            continue
        std, desc = hit
        fp = _fingerprint("library_match", d["id"], std)
        if _propose(
            rule="library_match",
            severity="info",
            fingerprint=fp,
            doc=d,
            title=f"Standard library match: {d['filename']}",
            detail=f"Matches {std} — {desc}. Consider replacing with or linking to the Standard Parts Library.",
            before_text=d["filename"],
            after_text=f"Use {std} ({desc})",
            action={"op": "link_standard", "standard": std, "designation": desc},
        ):
            created += 1

    if aborted:
        return {"aborted": True, "created": created, "rules_checked": 5}

    # Rule 6: Orphaned / Unlinked Files & Stale Checkouts
    now = datetime.now(timezone.utc)
    orphan_cutoff = now - timedelta(days=orphan_days)
    stale_cutoff = now - timedelta(hours=stale_checkout_hours)

    ref_parent_ids: set[int] = set()
    ref_child_ids: set[int] = set()
    for r in db.rows("SELECT parent_file_version_id, child_file_version_id FROM file_references"):
        ref_parent_ids.add(r["parent_file_version_id"])
        ref_child_ids.add(r["child_file_version_id"])

    for d in docs:
        if should_abort():
            aborted = True
            break
        vid = d.get("version_id")
        ext = (d.get("ext") or "").lower()
        has_ref = vid in ref_parent_ids or vid in ref_child_ids

        # 6a: Stale checkout (> 72h)
        if d.get("checked_out_by") and d.get("checked_out_at"):
            co_dt = _parse_iso(d["checked_out_at"])
            if co_dt and co_dt < stale_cutoff:
                hrs = int((now - co_dt).total_seconds() // 3600)
                fp = _fingerprint("orphan_or_stale", "checkout", d["id"], d["checked_out_at"])
                if _propose(
                    rule="orphan_or_stale",
                    severity="warn",
                    fingerprint=fp,
                    doc=d,
                    title=f"Stale checkout ({hrs}h): {d['filename']}",
                    detail=f"Checked out for {hrs} hours (limit: {stale_checkout_hours}h). Remind owner to check in or undo check-out.",
                    before_text=f"Locked {hrs}h ago",
                    after_text="Check in or unlock",
                    action={"op": "advisory", "kind": "stale_checkout"},
                ):
                    created += 1
                continue

        # 6b: Drawing / PCB missing file_references link
        if ext in ("slddrw", "kicad_pcb") and not has_ref:
            fp = _fingerprint("orphan_or_stale", "unlinked", d["id"], ext)
            if _propose(
                rule="orphan_or_stale",
                severity="info",
                fingerprint=fp,
                doc=d,
                title=f"Unlinked {ext.upper()}: {d['filename']}",
                detail=f"{d['filename']} has no file_references link to a parent assembly or schematic.",
                before_text="No reference link",
                after_text="Link to parent model / schematic",
                action={"op": "advisory", "kind": "unlinked"},
            ):
                created += 1
            continue

        # 6c: Orphaned in_work file untouched > 30 days
        if d.get("state") == "in_work" and not has_ref:
            upd_dt = _parse_iso(d.get("updated_at"))
            if upd_dt and upd_dt < orphan_cutoff:
                days = int((now - upd_dt).days)
                fp = _fingerprint("orphan_or_stale", "orphan", d["id"], (d.get("updated_at") or "")[:10])
                if _propose(
                    rule="orphan_or_stale",
                    severity="info",
                    fingerprint=fp,
                    doc=d,
                    title=f"Orphaned draft ({days}d): {d['filename']}",
                    detail=f"In work with no references and no updates for {days} days.",
                    before_text=f"Idle {days} days",
                    after_text="Archive, link, or promote",
                    action={"op": "advisory", "kind": "orphan"},
                ):
                    created += 1

    return {"aborted": aborted, "created": created, "rules_checked": 6, "scanned_documents": len(docs)}


def apply_suggestion(suggestion_id: int, actor: dict) -> dict:
    s = db.one("SELECT * FROM librarian_suggestions WHERE id = ?", (int(suggestion_id),))
    if not s:
        raise ValueError("Suggestion not found.")
    if s["status"] != "pending":
        raise ValueError(f"Suggestion is already {s['status']}.")
    action = json.loads(s.get("action_json") or "{}")
    op = action.get("op") or "advisory"
    doc = db.one("SELECT * FROM documents WHERE id = ? AND deleted = 0", (s["document_id"],)) if s.get("document_id") else None
    before_desc = s.get("before_text") or (doc["filename"] if doc else "")
    after_desc = s.get("after_text") or ""

    if doc and op == "rename":
        old_path = _rel_doc_path(doc["id"])
        new_name = (action.get("filename") or "").strip()
        if not new_name:
            raise ValueError("Proposed filename is empty.")
        new_item_id = doc.get("item_id")
        if action.get("allocate_pn") and not _doc_has_valid_pn({**doc, "part_number": None}):
            alloc = numbering.NumberingService().allocate_for_folder(
                doc["folder_id"], actor["id"],
                part_class="Assembly" if (doc.get("ext") or "").lower() == "sldasm" else "Part",
                description=naming.normalize_name(new_name),
            )
            if alloc.get("item"):
                new_item_id = alloc["item"]["id"]
            if alloc.get("part_number") and not new_name.upper().startswith(alloc["part_number"].upper()):
                new_name = f"{alloc['part_number']} {naming.sanitize_filename(doc['filename'])}"
            after_desc = new_name
        with db.tx():
            db.update("documents", doc["id"], {"filename": new_name, "item_id": new_item_id, "updated_at": db.now()})
            db.update("librarian_suggestions", s["id"], {"status": "applied", "resolved_at": db.now(), "resolved_by": actor["id"]})
            db.audit(actor["id"], "librarian_apply", "document", doc["id"], f"renamed {before_desc} -> {new_name}")
        new_path = _rel_doc_path(doc["id"])
        registry.emit("file.renamed", {
            "document_id": doc["id"], "folder_id": doc["folder_id"],
            "old_path": old_path, "new_path": new_path, "filename": new_name, "user_id": actor["id"],
        })
        if doc.get("created_by"):
            notifications.notify(
                doc["created_by"], "librarian",
                f"Librarian fix applied by {actor['full_name']}: renamed {before_desc} -> {new_name}",
                link=f"#/doc/{doc['id']}", actor_id=actor["id"],
            )
    elif doc and op == "move":
        target_fid = int(action.get("target_folder_id") or 0)
        if not db.one("SELECT id FROM folders WHERE id = ?", (target_fid,)):
            raise ValueError("Target subsystem folder no longer exists.")
        old_path = _rel_doc_path(doc["id"])
        with db.tx():
            db.update("documents", doc["id"], {"folder_id": target_fid, "updated_at": db.now()})
            db.update("librarian_suggestions", s["id"], {"status": "applied", "resolved_at": db.now(), "resolved_by": actor["id"]})
            db.audit(actor["id"], "librarian_apply", "document", doc["id"], f"moved {before_desc} -> {after_desc}")
        new_path = _rel_doc_path(doc["id"])
        registry.emit("file.moved", {
            "document_id": doc["id"], "folder_id": target_fid,
            "old_path": old_path, "new_path": new_path, "filename": doc["filename"], "user_id": actor["id"],
        })
        if doc.get("created_by"):
            notifications.notify(
                doc["created_by"], "librarian",
                f"Librarian fix applied by {actor['full_name']}: moved {before_desc} -> {after_desc}",
                link=f"#/doc/{doc['id']}", actor_id=actor["id"],
            )
    elif doc and op == "link_item" and action.get("item_id"):
        with db.tx():
            db.update("documents", doc["id"], {"item_id": int(action["item_id"]), "updated_at": db.now()})
            db.update("librarian_suggestions", s["id"], {"status": "applied", "resolved_at": db.now(), "resolved_by": actor["id"]})
            db.audit(actor["id"], "librarian_apply", "document", doc["id"], f"linked {doc['filename']} -> item #{action['item_id']}")
        if doc.get("created_by"):
            notifications.notify(
                doc["created_by"], "librarian",
                f"Librarian fix applied by {actor['full_name']}: linked {doc['filename']} -> {after_desc}",
                link=f"#/doc/{doc['id']}", actor_id=actor["id"],
            )
    else:
        with db.tx():
            db.update("librarian_suggestions", s["id"], {"status": "applied", "resolved_at": db.now(), "resolved_by": actor["id"]})
            db.audit(actor["id"], "librarian_apply", "librarian_suggestion", s["id"], f"acknowledged {s['title']}")
        if doc and doc.get("created_by"):
            notifications.notify(
                doc["created_by"], "librarian",
                f"Librarian fix applied by {actor['full_name']}: {s['title']}",
                link=f"#/doc/{doc['id']}", actor_id=actor["id"],
            )

    return db.one("SELECT * FROM librarian_suggestions WHERE id = ?", (s["id"],))


def dismiss_suggestion(suggestion_id: int, actor: dict) -> dict:
    s = db.one("SELECT * FROM librarian_suggestions WHERE id = ?", (int(suggestion_id),))
    if not s:
        raise ValueError("Suggestion not found.")
    with db.tx():
        db.update("librarian_suggestions", s["id"], {"status": "dismissed", "resolved_at": db.now(), "resolved_by": actor["id"]})
        db.audit(actor["id"], "librarian_dismiss", "librarian_suggestion", s["id"], s["title"])
    return db.one("SELECT * FROM librarian_suggestions WHERE id = ?", (s["id"],))


def _worker_loop() -> None:
    while True:
        time.sleep(POLL_INTERVAL_SECONDS)
        try:
            if is_server_idle(DEFAULT_IDLE_SECONDS):
                res = run_scan(abort_on_activity=True, idle_seconds=DEFAULT_IDLE_SECONDS)
                if res.get("created"):
                    log.info("Librarian idle scan created %d suggestion(s)", res["created"])
        except Exception:
            log.exception("Librarian idle scan error")


def start_worker() -> None:
    global _worker_started
    if _worker_started or os.environ.get("KOSHA_DISABLE_WORKER") == "1":
        return
    _worker_started = True
    t = threading.Thread(target=_worker_loop, name="kosha-librarian", daemon=True)
    t.start()


def find_root_assemblies(folder_id: int) -> list[dict]:
    """Candidate Master Assembly Finder for legacy rescue triage folders.
    Inspects file_references within the folder subtree and ranks .sldasm / .kicad_pro / .kicad_pcb
    roots that have zero parents and the most descendants."""
    folder_ids: list[int] = []
    queue = [int(folder_id)]
    seen_f: set[int] = set()
    while queue:
        fid = queue.pop(0)
        if fid in seen_f:
            continue
        seen_f.add(fid)
        folder_ids.append(fid)
        for ch in db.rows("SELECT id FROM folders WHERE parent_id = ?", (fid,)):
            queue.append(int(ch["id"]))
    if not folder_ids:
        return []

    ph = ",".join("?" * len(folder_ids))
    docs = db.rows(
        f"SELECT id, folder_id, filename, part_number, revision, state, updated_at, ext "
        f"FROM documents WHERE folder_id IN ({ph}) AND deleted = 0",
        tuple(folder_ids),
    )
    by_id = {int(d["id"]): d for d in docs}
    doc_ids = set(by_id.keys())
    if not doc_ids:
        return []

    children_map: dict[int, set[int]] = {did: set() for did in doc_ids}
    parent_count: dict[int, int] = {did: 0 for did in doc_ids}

    dph = ",".join("?" * len(doc_ids))
    refs = db.rows(
        f"SELECT pv.document_id AS parent_document_id, cv.document_id AS child_document_id "
        f"FROM file_references fr "
        f"JOIN versions pv ON pv.id = fr.parent_file_version_id "
        f"JOIN versions cv ON cv.id = fr.child_file_version_id "
        f"WHERE pv.document_id IN ({dph}) AND cv.document_id IN ({dph})",
        tuple(doc_ids) + tuple(doc_ids),
    )
    for r in refs:
        pid = int(r["parent_document_id"])
        cid = int(r["child_document_id"])
        if pid != cid and cid not in children_map[pid]:
            children_map[pid].add(cid)
            parent_count[cid] += 1

    def _descendants(root_did: int) -> int:
        visited: set[int] = set()
        stack = list(children_map.get(root_did, ()))
        while stack:
            cur = stack.pop()
            if cur in visited or cur == root_did:
                continue
            visited.add(cur)
            stack.extend(children_map.get(cur, ()))
        return len(visited)

    target_exts = {"sldasm", "kicad_pro", "kicad_pcb"}
    candidates = []
    for d in docs:
        ext = (d.get("ext") or (d["filename"].rsplit(".", 1)[-1] if "." in d["filename"] else "")).lower()
        if ext not in target_exts:
            continue
        did = int(d["id"])
        p_cnt = parent_count.get(did, 0)
        d_cnt = len(children_map.get(did, ()))
        tot = _descendants(did)
        candidates.append({
            "document_id": did,
            "filename": d["filename"],
            "part_number": d.get("part_number") or "",
            "revision": d.get("revision") or "",
            "state": d.get("state") or "in_work",
            "ext": ext,
            "folder_id": d["folder_id"],
            "direct_children": d_cnt,
            "total_descendants": tot,
            "parent_count": p_cnt,
            "is_root": p_cnt == 0,
            "updated_at": d.get("updated_at") or "",
        })

    candidates.sort(key=lambda c: (0 if c["is_root"] else 1, -c["total_descendants"], -c["direct_children"], c["filename"].lower()))
    return candidates
