# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end tests for 1:1 mirror continuity APIs: live SSE events, subsystem members, templates, push-order, and sandbox sync manifest."""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request


def _listen_sse(base: str, token: str, collected: list[tuple[str, dict]], stop_evt: threading.Event, ready_evt: threading.Event):
    url = f"{base}/api/events/stream?access_token={urllib.parse.quote(token)}"
    req = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            ready_evt.set()
            cur_ev = None
            while not stop_evt.is_set():
                raw = resp.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if line.startswith("event:"):
                    cur_ev = line[6:].strip()
                elif line.startswith("data:") and cur_ev:
                    try:
                        collected.append((cur_ev, json.loads(line[5:].strip())))
                    except Exception:
                        pass
                    cur_ev = None
    except Exception:
        ready_evt.set()


def test_folder_and_file_mirror_sse_events(kosha):
    admin = kosha.client()
    collected: list[tuple[str, dict]] = []
    stop_evt = threading.Event()
    ready_evt = threading.Event()
    t = threading.Thread(target=_listen_sse, args=(kosha.base, admin.token, collected, stop_evt, ready_evt), daemon=True)
    t.start()
    ready_evt.wait(timeout=5)
    time.sleep(0.15)

    try:
        root_id = admin.call("GET", "/api/folders")["folders"][0]["id"]

        # Create folder -> emits folder.created with relative path
        aero_id = admin.call("POST", "/api/folders", {"name": "Aero", "parent_id": root_id})["folder"]["id"]

        # Rename folder -> emits folder.renamed
        admin.call("PATCH", f"/api/folders/{aero_id}", {"name": "Aerodynamics"})

        # Upload a part file
        doc_id = admin.call(
            "POST",
            "/api/documents/upload",
            fields={"folder_id": str(aero_id)},
            files={"file": ("WingRib.sldprt", b"SOLIDWORKS-PART")},
        )["documents"][0]["id"]

        # Check out -> undo check out -> emits file.undo_checkout
        admin.call("POST", f"/api/documents/{doc_id}/checkout")
        admin.call("POST", f"/api/documents/{doc_id}/undo-checkout")

        # Check out -> rename -> emits file.renamed
        admin.call("POST", f"/api/documents/{doc_id}/checkout")
        admin.call("PATCH", f"/api/documents/{doc_id}", {"filename": "WingRib_V2.sldprt"})

        # Undo checkout & delete -> emits file.deleted
        admin.call("POST", f"/api/documents/{doc_id}/undo-checkout")
        admin.call("DELETE", f"/api/documents/{doc_id}")

        # Give SSE stream a brief moment to deliver all frames
        deadline = time.time() + 3.0
        while time.time() < deadline:
            if any(ev == "file.deleted" for ev, _ in collected):
                break
            time.sleep(0.05)
    finally:
        stop_evt.set()

    assert any(ev == "folder.created" and d.get("path") == "Aero" for ev, d in collected), collected
    assert any(
        ev == "folder.renamed" and d.get("old_path") == "Aero" and d.get("new_path") == "Aerodynamics"
        for ev, d in collected
    ), collected
    assert any(ev == "file.undo_checkout" and d.get("path") == "Aerodynamics/WingRib.sldprt" for ev, d in collected), collected
    assert any(
        ev == "file.renamed"
        and d.get("old_path") == "Aerodynamics/WingRib.sldprt"
        and d.get("new_path") == "Aerodynamics/WingRib_V2.sldprt"
        for ev, d in collected
    ), collected
    assert any(ev == "file.deleted" and d.get("path") == "Aerodynamics/WingRib_V2.sldprt" for ev, d in collected), collected


def test_subsystem_members_and_home_scoping(kosha):
    admin = kosha.client()
    me = admin.call("GET", "/api/auth/me")["user"]
    root_id = admin.call("GET", "/api/folders")["folders"][0]["id"]
    sub_id = admin.call("POST", "/api/folders", {"name": "Powertrain", "parent_id": root_id})["folder"]["id"]

    res = admin.call("PUT", f"/api/folders/{sub_id}/members", {"user_ids": [me["id"]]})
    assert any(m["user_id"] == me["id"] for m in res["members"])

    dash = admin.call("GET", "/api/dashboard/student")
    assert any(s["id"] == sub_id and s["name"] == "Powertrain" for s in dash.get("my_subsystems", []))


def test_templates_push_order_and_sandbox_sync_manifest(kosha):
    admin = kosha.client()
    tpls = admin.call("GET", "/api/templates")["templates"]
    exts = {t["ext"] for t in tpls}
    assert {"sldprt", "sldasm", "slddrw", "kicad_pro", "docx", "xlsx"}.issubset(exts)

    body = admin.call("POST", "/api/documents/push-order", {
        "files": [
            {"filename": "Suspension.slddrw", "path": "Chassis/Suspension.slddrw"},
            {"filename": "Suspension.sldasm", "path": "Chassis/Suspension.sldasm", "references": ["Upright.sldprt", "MissingBolt.sldprt"]},
            {"filename": "Upright.sldprt", "path": "Chassis/Upright.sldprt"},
        ]
    })
    names = [f["filename"] for f in body["ordered"]]
    assert names == ["Upright.sldprt", "Suspension.sldasm", "Suspension.slddrw"]
    assert any("MissingBolt.sldprt" in w for w in body["warnings"])

    root_id = admin.call("GET", "/api/folders")["folders"][0]["id"]
    f_id = admin.call("POST", "/api/folders", {"name": "Chassis", "parent_id": root_id})["folder"]["id"]
    admin.call("POST", "/api/documents/upload", fields={"folder_id": str(f_id)}, files={"file": ("Bracket.sldprt", b"PART-BYTES")})
    sb = admin.call("POST", "/api/sandboxes", {"name": "Aero CFD v2", "source_folder_id": f_id})["sandbox"]
    manifest = admin.call("GET", f"/api/sandboxes/{sb['id']}/sync-manifest")
    assert manifest["relative_root"].startswith("_Sandboxes/")
    assert len(manifest["files"]) == 1
    assert manifest["files"][0]["relative_path"].endswith("/Bracket.sldprt")
