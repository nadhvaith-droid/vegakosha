# SPDX-License-Identifier: AGPL-3.0-or-later
"""Backup, restore test, restore and export of a running Demo Engineering installation, end to end.

The restored data folder is started as a second Kosha server, and its files are compared with the original's.
"""
import hashlib
import json
import os
import subprocess
import sys
import zipfile

import pytest

from harness import SERVER_DIR, TEST_DATABASE_URL, Client, KoshaServer

# The restore and the restore test read SQLite database copies; a PostgreSQL backup (pg_dump) is restored with
# pg_restore as the README describes, and its automated restore test is on the roadmap.
pytestmark = pytest.mark.skipif(bool(TEST_DATABASE_URL), reason="restore test covers SQLite database copies")


def _run(kosha, *args, expect=0):
    env = dict(os.environ, KOSHA_DATA_DIR=str(kosha.data_dir / "data"))
    p = subprocess.run([sys.executable, "-m", *args], cwd=SERVER_DIR, env=env, capture_output=True, text=True,
                       timeout=300)
    assert p.returncode == expect, f"{args}: exit {p.returncode}\n{p.stdout}\n{p.stderr}"
    return p.stdout + p.stderr


def _file(client, doc_id):
    data, _ = client.call("GET", f"/api/documents/{doc_id}/file", raw=True)
    return hashlib.sha256(data).hexdigest()


def test_backup_restore_test_restore_and_export(demo_kosha, tmp_path):
    admin = demo_kosha.client()
    maya = demo_kosha.client("maya")
    diag = admin.call("GET", "/api/admin/diagnostics")
    assert diag["backup"]["last"] is None and "No backup" in diag["backup"]["warning"]
    demo_kosha.client("sam").call("GET", "/api/admin/diagnostics", expect=403)

    bk = tmp_path / "backup"
    assert "Database saved and checked" in _run(demo_kosha, "kosha.backup", str(bk))
    out = _run(demo_kosha, "kosha.backup", "--verify", str(bk), "--work", str(tmp_path / "work"))
    assert "RESTORE TEST PASSED" in out and "Restore complete and checked" in out
    diag = admin.call("GET", "/api/admin/diagnostics")
    assert diag["backup"]["last"]["ok"] and diag["backup"]["warning"] == ""
    test = diag["restore_test"]["last"]
    assert test["ok"] and test["files_checked"] > 10 and test["missing"] == 0 and diag["restore_test"]["warning"] == ""
    assert diag["versions"]["latest_database_change"].startswith("m2026") and diag["disk"]["free_bytes"] > 0
    assert diag["addins"].get("enabled", 0) >= 1 and isinstance(diag["queues"], dict)
    assert diag["virus_scan"]["configured"] is False and diag["https"] is False

    # restore into a second installation and start it
    second = KoshaServer()
    try:
        out = _run(demo_kosha, "kosha.restore", str(bk), str(second.data_dir / "data"))
        assert "Restore complete and checked" in out
        _run(demo_kosha, "kosha.restore", str(bk), str(second.data_dir / "data"), expect=2)   # never overwrites
        second.start()
        maya2 = second.client("maya")
        docs = maya.call("GET", "/api/search?q=SUS-100")["documents"]
        docs2 = {d["id"]: d for d in maya2.call("GET", "/api/search?q=SUS-100")["documents"]}
        assert docs and {d["id"] for d in docs} == set(docs2)
        for d in docs[:5]:
            assert _file(maya, d["id"]) == _file(maya2, d["id"])
        Client(second.base, maya.token).call("GET", "/api/auth/me")      # same installation, same sessions
    finally:
        second.stop()

    # full export of the running installation
    zpath = tmp_path / "export.zip"
    assert "Exported" in _run(demo_kosha, "kosha.export", str(zpath))
    assert "EXPORT OK" in _run(demo_kosha, "kosha.export", "--verify", str(zpath))
    with zipfile.ZipFile(zpath) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        index = [json.loads(x) for x in zf.read("index/versions.jsonl").splitlines()]
    shaft = [i for i in index if i["filename"] == "SUS-100-020 Pushrod Upright Shaft.dxf"]
    assert len(shaft) == 3 and shaft[0]["path"].endswith("/SUS-100-020 Pushrod Upright Shaft.dxf")
    assert not manifest["problems"] and manifest["files"]["count"] >= test["files_checked"]
    _run(demo_kosha, "kosha.export", str(zpath), expect=2)                                # never overwrites
