# SPDX-License-Identifier: AGPL-3.0-or-later
"""Production readiness tests: KOSHA_PUBLIC_URL, CSP local bridge, Cold GDrive tiering/hydration (mocked rclone),
and external backup-status.json integration."""
from __future__ import annotations

import json
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace


def test_public_url_and_csp_local_bridge():
    from kosha import config, headers, notify_outbox

    assert "http://127.0.0.1:47321" in headers.APP_CSP
    assert "ws://127.0.0.1:47321" in headers.APP_CSP

    td = tempfile.mkdtemp(prefix="vegakosha_pub_")
    orig_db = config.DB_PATH
    orig_pub = config.PUBLIC_URL
    try:
        config.DB_PATH = Path(td) / "test.db"
        from kosha import db
        db.init()
        config.PUBLIC_URL = "https://pdm.teamvega.space"
        assert notify_outbox.base_url() == "https://pdm.teamvega.space"
    finally:
        config.DB_PATH = orig_db
        config.PUBLIC_URL = orig_pub
        shutil.rmtree(td, ignore_errors=True)


def test_cold_gdrive_offload_verify_and_hydrate(monkeypatch):
    from kosha import config, db, health, replicas, store

    td = tempfile.mkdtemp(prefix="vegakosha_cold_")
    orig_data = config.DATA_DIR
    orig_db = config.DB_PATH
    orig_blob = config.BLOB_DIR
    orig_work = config.WORK_DIR
    orig_remote = config.COLD_REMOTE
    try:
        root = Path(td)
        config.DATA_DIR = root / "vault"
        config.DB_PATH = root / "kosha.db"
        config.BLOB_DIR = config.DATA_DIR / "blobs"
        config.WORK_DIR = config.DATA_DIR / "work"
        config.COLD_REMOTE = "gdrive:Cold-Blobs"
        config.ensure_dirs()
        db.init()

        # Seed root folder + 1 document with v1 (old superseded) and v2 (active latest)
        fid = db.insert("folders", {"parent_id": None, "name": "Kosha", "created_at": db.now()})
        old_data = b"OLD-SUPERSEDED-CAD-BYTES-V1"
        hot_data = b"ACTIVE-LATEST-CAD-BYTES-V2"
        old_sha, old_sz = store.put_bytes(old_data)
        hot_sha, hot_sz = store.put_bytes(hot_data)

        old_ts = (datetime.now(timezone.utc) - timedelta(days=45)).replace(microsecond=0).isoformat()
        now_ts = db.now()
        did = db.insert("documents", {
            "folder_id": fid, "filename": "Bracket.sldprt", "ext": "sldprt", "doc_type": "part",
            "state": "in_work", "revision": "A", "latest_version": 2,
            "created_at": old_ts, "updated_at": now_ts,
        })
        db.insert("versions", {
            "document_id": did, "version": 1, "revision": "A",
            "blob_sha": old_sha, "size": old_sz, "created_at": old_ts,
        })
        db.insert("versions", {
            "document_id": did, "version": 2, "revision": "A",
            "blob_sha": hot_sha, "size": hot_sz, "created_at": now_ts,
        })

        # Mock rclone in-memory remote storage
        remote_store: dict[str, bytes] = {}
        fail_verify = {"on": False}
        corrupt_hydrate = {"on": False}

        def fake_rclone(args: list[str], timeout: int = 300):
            cmd = args[0]
            if cmd == "copyto":
                src, dst = args[1], args[2]
                if dst.startswith("gdrive:Cold-Blobs/"):
                    remote_store[dst] = Path(src).read_bytes()
                    return SimpleNamespace(returncode=0, stdout="", stderr="")
                if src.startswith("gdrive:Cold-Blobs/"):
                    if src not in remote_store:
                        return SimpleNamespace(returncode=1, stdout="", stderr="not found")
                    payload = b"CORRUPTED" if corrupt_hydrate["on"] else remote_store[src]
                    Path(dst).write_bytes(payload)
                    return SimpleNamespace(returncode=0, stdout="", stderr="")
            if cmd == "lsjson":
                target = args[1]
                if fail_verify["on"] or target not in remote_store:
                    return SimpleNamespace(returncode=1, stdout="[]", stderr="missing")
                return SimpleNamespace(returncode=0, stdout=json.dumps([{"Size": len(remote_store[target])}]), stderr="")
            return SimpleNamespace(returncode=1, stdout="", stderr="unsupported")

        monkeypatch.setattr(replicas, "_run_rclone", fake_rclone)

        # 1. If off-box verification fails, local SSD blob is NEVER evicted
        fail_verify["on"] = True
        r_fail = replicas.offload_cold_blobs(age_days=30)
        assert r_fail["offloaded"] == 0 and r_fail["failed"] == 1
        assert store.path_for(old_sha).is_file()

        # 2. Normal offload: old superseded blob evicted, hot latest blob stays on SSD
        fail_verify["on"] = False
        r_ok = replicas.offload_cold_blobs(age_days=30)
        assert r_ok["offloaded"] == 1 and r_ok["failed"] == 0
        assert not store.path_for(old_sha).is_file()
        assert store.path_for(hot_sha).is_file()
        assert store.exists(old_sha) is True  # Offloaded copy counts as existing

        # Consistency check accepts offloaded blobs without false missing_content alerts
        cons = health.check_consistency()
        assert cons["ok"] is True

        st = replicas.cold_tier_status()
        assert st["enabled"] is True and st["offloaded_count"] == 1 and st["offloaded_bytes"] == old_sz

        # 3. Corrupted cold download is refused (SHA-256 guard)
        corrupt_hydrate["on"] = True
        assert replicas.hydrate_cold_blob(old_sha) is None
        assert not store.path_for(old_sha).is_file()

        # 4. Transparent on-demand hydration via store.read_bytes() restores local SSD copy
        corrupt_hydrate["on"] = False
        hydrated = store.read_bytes(old_sha)
        assert hydrated == old_data
        assert store.path_for(old_sha).is_file()
    finally:
        config.DATA_DIR = orig_data
        config.DB_PATH = orig_db
        config.BLOB_DIR = orig_blob
        config.WORK_DIR = orig_work
        config.COLD_REMOTE = orig_remote
        shutil.rmtree(td, ignore_errors=True)


def test_external_backup_status_json_read_by_diagnostics():
    from kosha import config, db
    from kosha.api import diagnostics

    td = tempfile.mkdtemp(prefix="vegakosha_bkst_")
    orig_data = config.DATA_DIR
    orig_db = config.DB_PATH
    try:
        root = Path(td)
        config.DATA_DIR = root / "vault"
        config.DB_PATH = root / "kosha.db"
        config.ensure_dirs()
        db.init()

        ts = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        (root / "backup-status.json").write_text(
            json.dumps({"at": ts, "ok": True, "folder": "rclone:gdrive:Encrypted-Backups", "message": "Verified"}),
            encoding="utf-8",
        )
        bs = diagnostics.backup_status()
        assert bs["warning"] == ""
        assert bs["last"]["ok"] is True
        assert bs["last"]["folder"] == "rclone:gdrive:Encrypted-Backups"
    finally:
        config.DATA_DIR = orig_data
        config.DB_PATH = orig_db
        shutil.rmtree(td, ignore_errors=True)
