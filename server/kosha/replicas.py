# SPDX-License-Identifier: AGPL-3.0-or-later
"""Copies of the stored files in storage add-ins (kind ``storage``): another disk, a NAS or an object store.

Kosha's own file store stays the master copy. Every hour the background worker copies the files that a storage
add-in does not have yet (a limited amount per run, oldest first), and records each confirmed copy in
``storage_copies``. When a stored file is missing or damaged, ``fetch`` gets it back from a copy, but only after
checking that its SHA-256 fingerprint still matches; a copy that does not match is never used.

Every call goes through the add-in guard (time-out, failure count, automatic switch-off). A failed copy is tried
again on the next runs, up to MAX_TRIES, and the admin sees why it failed.
"""
from __future__ import annotations

import hashlib
import logging
import threading

from . import db, store

log = logging.getLogger("kosha.replicas")

KIND = "storage"
RUN_FILES = 500
RUN_BYTES = 2 * 1024 ** 3
MAX_TRIES = 5
_busy = threading.Lock()


def _providers() -> list:
    from .addins import registry
    return registry.by_kind(KIND)


def copy_due(max_files: int = RUN_FILES, max_bytes: int = RUN_BYTES) -> dict:
    """Copy the stored files each storage add-in does not have yet. Never raises."""
    from kosha_sdk import AddinError

    from .addins import registry
    from .health import stored_files
    if not _busy.acquire(blocking=False):
        return {"busy": True}
    try:
        out = {"at": db.now(), "copied": 0, "failed": 0, "providers": []}
        provs = _providers()
        if not provs:
            return out
        files = stored_files()
        for a in provs:
            done = {r["sha"]: r for r in db.rows("SELECT sha, status, tries FROM storage_copies WHERE addin_id = ?",
                                                 (a.id,))}
            todo = [s for s in sorted(files) if s not in done or (done[s]["status"] != "copied"
                                                                   and done[s]["tries"] < MAX_TRIES)]
            n = sent = failed = 0
            for sha in todo:
                if n >= max_files or sent >= max_bytes:
                    break
                n += 1
                try:
                    data = store.read_bytes(sha)
                    if hashlib.sha256(data).hexdigest() != sha:
                        raise ValueError("the stored file does not match its fingerprint; the health check repairs it")
                    registry.call(a.id, "put", sha, data, timeout=300)
                    ok, err = True, ""
                    sent += len(data)
                except (AddinError, OSError, ValueError) as e:
                    ok, err = False, str(e)
                    failed += 1
                db.execute("INSERT INTO storage_copies(sha, addin_id, status, tries, error, size, copied_at) "
                           "VALUES (?, ?, ?, 1, ?, ?, ?) ON CONFLICT(sha, addin_id) DO UPDATE SET "
                           "status = excluded.status, tries = storage_copies.tries + 1, error = excluded.error, "
                           "size = excluded.size, copied_at = COALESCE(excluded.copied_at, storage_copies.copied_at)",
                           (sha, a.id, "copied" if ok else "failed", err[:500], files.get(sha, 0),
                            db.now() if ok else None))
                if not ok and "switched off" in err:
                    break           # the guard switched the add-in off: stop asking it
            out["copied"] += n - failed
            out["failed"] += failed
            out["providers"].append({"id": a.id, "name": a.manifest.name, "copied": n - failed, "failed": failed,
                                     "waiting": max(0, len(todo) - n)})
        db.set_setting("storage_copies_last", out)
        return out
    except Exception:
        log.exception("Copying to storage add-ins failed")
        return {"at": db.now(), "error": "see the server log"}
    finally:
        _busy.release()


def fetch(sha: str) -> bytes | None:
    """A good copy of a stored file from a storage add-in, or None. The fingerprint is checked first."""
    from kosha_sdk import AddinError

    from .addins import registry
    have = {r["addin_id"] for r in db.rows("SELECT addin_id FROM storage_copies WHERE sha = ? AND status = 'copied'",
                                           (sha,))}
    for a in sorted(_providers(), key=lambda x: x.id not in have):
        try:
            data = registry.call(a.id, "get", sha, timeout=300)
        except AddinError as e:
            log.info("No copy of %s in %s: %s", sha[:12], a.id, e)
            continue
        if isinstance(data, (bytes, bytearray)) and hashlib.sha256(data).hexdigest() == sha:
            return bytes(data)
        log.warning("The copy of %s in %s does not match its fingerprint; not used", sha[:12], a.id)
    return None


def restore_missing(limit: int = 200) -> dict:
    """Bring back stored files that the records use but the store no longer has, from storage add-in copies."""
    if not _providers():
        return {"missing": 0, "restored": 0, "not_restored": []}
    shas = set()
    for col in ("blob_sha", "preview_sha", "viewer_sha"):
        shas |= {r["s"] for r in db.rows(f"SELECT DISTINCT {col} AS s FROM versions WHERE {col} IS NOT NULL")}
    missing = [s for s in sorted(shas) if len(s or "") == 64 and not store.exists(s)][:limit]
    restored, failed = [], []
    for sha in missing:
        data = fetch(sha)
        if data is None:
            failed.append(sha)
            continue
        got, _ = store.put_bytes(data)
        (restored if got == sha else failed).append(sha)
    for sha in restored:
        db.audit(None, "file_restored", "blob", None, f"{sha} from a storage add-in copy")
    return {"missing": len(missing), "restored": len(restored), "not_restored": failed[:50]}


def status() -> dict:
    """Per storage add-in: how many stored files have a confirmed copy, how many failed, and the last run."""
    from .health import stored_files
    total = len(stored_files())
    provs = []
    for a in _providers():
        c = {r["status"]: r["n"] for r in db.rows("SELECT status, COUNT(*) AS n FROM storage_copies WHERE addin_id = ? "
                                                    "GROUP BY status", (a.id,))}
        last_err = db.one("SELECT error, sha FROM storage_copies WHERE addin_id = ? AND status = 'failed' "
                          "ORDER BY tries DESC LIMIT 1", (a.id,))
        provs.append({"id": a.id, "name": a.manifest.name, "copied": c.get("copied", 0), "failed": c.get("failed", 0),
                      "missing": max(0, total - c.get("copied", 0)), "last_error": (last_err or {}).get("error", "")})
    return {"files": total, "providers": provs, "last": db.get_setting("storage_copies_last") or {},
            "cold_tier": cold_tier_status()}


# ---------------------------------------------- Cold Google Drive Tiering --

COLD_ADDIN_ID = "rclone:cold"


def _run_rclone(args: list[str], timeout: int = 300):
    import subprocess
    from . import config
    return subprocess.run(
        [config.RCLONE_BIN, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _remote_blob_path(sha: str) -> str:
    from . import config
    return f"{config.COLD_REMOTE}/{sha[:2]}/{sha}"


def _verify_cold_remote(sha: str, expected_size: int) -> bool:
    """Confirm the off-box blob exists in Cold-Blobs and matches expected byte size before local eviction."""
    import json
    res = _run_rclone(["lsjson", _remote_blob_path(sha)], timeout=60)
    if res.returncode != 0:
        return False
    try:
        items = json.loads(res.stdout or "[]")
    except ValueError:
        return False
    if not isinstance(items, list) or not items:
        return False
    entry = items[0]
    return int(entry.get("Size", -1)) == int(expected_size)


def offload_cold_blobs(age_days: int | None = None, limit: int = 200, dry_run: bool = False) -> dict:
    """Offload superseded/obsolete/archived blobs older than age_days to KOSHA_COLD_REMOTE (e.g. gdrive:Cold-Blobs).

    Never evicts any SHA referenced by an active document's latest_version, and ALWAYS verifies off-box
    presence + byte size before removing the local SSD file.
    """
    from datetime import datetime, timedelta, timezone
    from . import config

    if not config.COLD_REMOTE:
        return {"enabled": False, "offloaded": 0, "skipped": 0, "failed": 0}

    days = config.COLD_AGE_DAYS if age_days is None else int(age_days)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat()

    # SHAs that MUST stay hot on SSD: any active non-deleted, non-obsolete document's latest version
    hot_shas = {
        r["blob_sha"]
        for r in db.rows(
            "SELECT DISTINCT v.blob_sha FROM versions v "
            "JOIN documents d ON d.id = v.document_id AND d.latest_version = v.version "
            "WHERE d.deleted = 0 AND d.state != 'obsolete' AND v.blob_sha IS NOT NULL"
        )
    }

    cand_rows = db.rows(
        "SELECT DISTINCT v.blob_sha, v.size, v.created_at FROM versions v "
        "WHERE v.blob_sha IS NOT NULL AND v.created_at < ? "
        "ORDER BY v.created_at ASC LIMIT ?",
        (cutoff, limit * 3),
    )

    offloaded = skipped = failed = 0
    freed_bytes = 0
    for row in cand_rows:
        if offloaded >= limit:
            break
        sha = row["blob_sha"]
        if not sha or len(sha) != 64 or sha in hot_shas:
            skipped += 1
            continue
        local_path = store.path_for(sha)
        if not local_path.is_file():
            continue
        local_size = local_path.stat().st_size
        if dry_run:
            offloaded += 1
            freed_bytes += local_size
            continue

        remote_path = _remote_blob_path(sha)
        up = _run_rclone(["copyto", str(local_path), remote_path], timeout=300)
        if up.returncode != 0 or not _verify_cold_remote(sha, local_size):
            err = (up.stderr or up.stdout or "off-box verification failed").strip()[:500]
            db.execute(
                "INSERT INTO storage_copies(sha, addin_id, status, tries, error, size, copied_at) "
                "VALUES (?, ?, 'failed', 1, ?, ?, NULL) "
                "ON CONFLICT(sha, addin_id) DO UPDATE SET status = 'failed', tries = storage_copies.tries + 1, "
                "error = excluded.error",
                (sha, COLD_ADDIN_ID, err, local_size),
            )
            failed += 1
            continue

        # Verified off-box: record offloaded copy and evict local SSD blob
        try:
            with store.LOCK:
                if local_path.is_file():
                    local_path.unlink()
            db.execute(
                "INSERT INTO storage_copies(sha, addin_id, status, tries, error, size, copied_at) "
                "VALUES (?, ?, 'offloaded', 1, '', ?, ?) "
                "ON CONFLICT(sha, addin_id) DO UPDATE SET status = 'offloaded', error = '', "
                "size = excluded.size, copied_at = COALESCE(storage_copies.copied_at, excluded.copied_at)",
                (sha, COLD_ADDIN_ID, local_size, db.now()),
            )
            offloaded += 1
            freed_bytes += local_size
        except OSError as e:
            log.warning("Could not evict offloaded blob %s: %s", sha[:12], e)
            failed += 1

    summary = {
        "enabled": True,
        "remote": config.COLD_REMOTE,
        "at": db.now(),
        "offloaded": offloaded,
        "freed_bytes": freed_bytes,
        "skipped": skipped,
        "failed": failed,
        "dry_run": dry_run,
    }
    if not dry_run:
        db.set_setting("cold_tier_last", summary)
    return summary


def hydrate_cold_blob(sha: str) -> bytes | None:
    """Download an offloaded blob from KOSHA_COLD_REMOTE, verify its SHA-256, and restore it to local SSD."""
    import os
    import tempfile
    from . import config

    if not config.COLD_REMOTE or len(sha or "") != 64:
        return None
    config.ensure_dirs()
    fd, tmp = tempfile.mkstemp(dir=config.WORK_DIR, prefix="hydrate_")
    os.close(fd)
    try:
        res = _run_rclone(["copyto", _remote_blob_path(sha), tmp], timeout=300)
        if res.returncode != 0 or not os.path.isfile(tmp):
            log.warning("Cold hydrate failed for %s: %s", sha[:12], (res.stderr or "").strip())
            return None
        with open(tmp, "rb") as f:
            data = f.read()
        got = hashlib.sha256(data).hexdigest()
        if got != sha:
            log.error("Cold hydrate SHA-256 mismatch for %s (got %s); refusing corrupted bytes", sha[:12], got[:12])
            return None
        store._commit(tmp, sha)
        db.execute(
            "UPDATE storage_copies SET status = 'copied', error = '' WHERE sha = ? AND addin_id = ?",
            (sha, COLD_ADDIN_ID),
        )
        return data
    except Exception:
        log.exception("Cold hydrate error for %s", sha[:12])
        return None
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def is_offloaded(sha: str) -> bool:
    try:
        return bool(
            db.scalar(
                "SELECT 1 FROM storage_copies WHERE sha = ? AND addin_id = ? AND status = 'offloaded' LIMIT 1",
                (sha, COLD_ADDIN_ID),
            )
        )
    except Exception:
        return False


def cold_tier_status() -> dict:
    from . import config
    try:
        row = db.one(
            "SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS bytes FROM storage_copies "
            "WHERE addin_id = ? AND status = 'offloaded'",
            (COLD_ADDIN_ID,),
        ) or {"n": 0, "bytes": 0}
        failed = db.scalar(
            "SELECT COUNT(*) FROM storage_copies WHERE addin_id = ? AND status = 'failed'",
            (COLD_ADDIN_ID,),
        ) or 0
    except Exception:
        row, failed = {"n": 0, "bytes": 0}, 0
    return {
        "enabled": bool(config.COLD_REMOTE),
        "remote": config.COLD_REMOTE,
        "age_days": config.COLD_AGE_DAYS,
        "offloaded_count": int(row["n"]),
        "offloaded_bytes": int(row["bytes"]),
        "failed_count": int(failed),
        "last": db.get_setting("cold_tier_last") or {},
    }
