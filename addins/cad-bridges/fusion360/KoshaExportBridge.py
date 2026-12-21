# SPDX-License-Identifier: Apache-2.0
"""Autodesk Fusion 360 Export Bridge -> Kosha Check-In script."""
from __future__ import annotations

import json
import os
import tempfile
import urllib.request
import uuid


def run(_context=None):
    import adsk.core  # type: ignore
    import adsk.fusion  # type: ignore

    app = adsk.core.Application.get()
    ui = app.userInterface
    design = adsk.fusion.Design.cast(app.activeProduct)
    if not design:
        ui.messageBox("Open a Fusion 360 Design first.")
        return

    server_url = os.environ.get("KOSHA_URL", "http://localhost:8080")
    token = os.environ.get("KOSHA_TOKEN", "")
    folder = os.environ.get("KOSHA_FOLDER", "Kosha/Powertrain")
    if not token:
        ui.messageBox("Set KOSHA_TOKEN environment variable before running the Kosha Export Bridge.")
        return

    root = design.rootComponent
    name = "".join(c if c.isalnum() or c in "-_ ." else "_" for c in (root.name or "FusionAssembly"))
    export_mgr = design.exportManager

    with tempfile.TemporaryDirectory(prefix="kosha-f360-") as tmp:
        step_path = os.path.join(tmp, f"{name}.step")
        stl_path = os.path.join(tmp, f"{name}.stl")
        export_mgr.execute(export_mgr.createSTEPExportOptions(step_path, root))
        export_mgr.execute(export_mgr.createSTLExportOptions(root, stl_path))

        structure = []
        for occ in root.occurrences:
            comp = occ.component
            structure.append({
                "file": f"{comp.name}.step",
                "part_number": comp.partNumber or "",
                "description": comp.description or comp.name,
                "configuration": "Default",
                "qty": 1,
                "virtual": False,
            })

        boundary = uuid.uuid4().hex
        body = bytearray()
        for k, v in (
            ("folder", folder),
            ("comment", "Exported from Fusion 360"),
            ("source", "Fusion 360"),
            ("props", json.dumps({"PartNo": root.partNumber or "", "Description": root.description or root.name})),
            ("structure", json.dumps(structure)),
        ):
            body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))

        for field, path in (("file", step_path), ("mesh", stl_path)):
            fn = os.path.basename(path)
            body.extend(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{fn}\"\r\n"
                f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
            )
            body.extend(open(path, "rb").read())
            body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode("utf-8"))

        req = urllib.request.Request(
            f"{server_url.rstrip('/')}/api/addin/checkin",
            data=bytes(body),
            method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urllib.request.urlopen(req, timeout=90) as r:
            res = json.loads(r.read().decode("utf-8"))
        ui.messageBox(f"Checked into Kosha: {res.get('filename')} v{res.get('version')}")
