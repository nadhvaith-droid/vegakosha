# SPDX-License-Identifier: Apache-2.0
"""Onshape -> Kosha Bridge: Pull STEP/STL + BOM from Onshape REST API and check into Kosha."""
from __future__ import annotations

import argparse
import base64
import json
import os
import urllib.request
import uuid
from typing import Any


def _onshape_headers() -> dict[str, str]:
    ak = os.environ.get("ONSHAPE_ACCESS_KEY", "")
    sk = os.environ.get("ONSHAPE_SECRET_KEY", "")
    if not ak or not sk:
        raise SystemExit("Set ONSHAPE_ACCESS_KEY and ONSHAPE_SECRET_KEY environment variables.")
    cred = base64.b64encode(f"{ak}:{sk}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {cred}", "Accept": "application/json"}


def fetch_onshape_bom(did: str, wid: str, eid: str, base_url: str = "https://cad.onshape.com") -> list[dict[str, Any]]:
    url = f"{base_url.rstrip('/')}/api/v6/assemblies/d/{did}/w/{wid}/e/{eid}/bom"
    req = urllib.request.Request(url, headers=_onshape_headers())
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    rows: list[dict[str, Any]] = []
    for r in data.get("bomTable", {}).get("items", []):
        rows.append({
            "file": r.get("name") or r.get("partNumber") or "onshape-part.step",
            "part_number": r.get("partNumber") or "",
            "description": r.get("description") or r.get("name") or "",
            "material": r.get("material", {}).get("displayName", "") if isinstance(r.get("material"), dict) else str(r.get("material") or ""),
            "qty": int(r.get("quantity") or 1),
            "configuration": "Default",
            "virtual": False,
        })
    return rows


def upload_to_kosha(kosha_url: str, token: str, folder: str, filename: str, step_bytes: bytes,
                    bom_rows: list[dict[str, Any]]) -> dict[str, Any]:
    boundary = uuid.uuid4().hex
    buf = bytearray()
    for k, v in (
        ("folder", folder),
        ("comment", "Imported from Onshape"),
        ("source", "Onshape Bridge"),
        ("props", json.dumps({"Description": filename.rsplit(".", 1)[0]})),
        ("structure", json.dumps(bom_rows)),
    ):
        buf.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
    buf.extend(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
        f"Content-Type: application/step\r\n\r\n".encode("utf-8")
    )
    buf.extend(step_bytes)
    buf.extend(f"\r\n--{boundary}--\r\n".encode("utf-8"))

    req = urllib.request.Request(
        f"{kosha_url.rstrip('/')}/api/addin/checkin",
        data=bytes(buf),
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description="Onshape to Kosha export bridge")
    ap.add_argument("--kosha-url", default=os.environ.get("KOSHA_URL", "http://localhost:8080"))
    ap.add_argument("--kosha-token", default=os.environ.get("KOSHA_TOKEN", ""))
    ap.add_argument("--folder", default="Kosha/Aero")
    ap.add_argument("--did", required=True, help="Onshape Document ID")
    ap.add_argument("--wid", required=True, help="Onshape Workspace ID")
    ap.add_argument("--eid", required=True, help="Onshape Assembly Element ID")
    ap.add_argument("--filename", default="Onshape_Assembly.step")
    args = ap.parse_args()
    bom = fetch_onshape_bom(args.did, args.wid, args.eid)
    step_req = urllib.request.Request(
        f"https://cad.onshape.com/api/v6/assemblies/d/{args.did}/w/{args.wid}/e/{args.eid}/translations",
        data=json.dumps({"formatName": "STEP", "storeInDocument": False}).encode("utf-8"),
        method="POST",
        headers={**_onshape_headers(), "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(step_req, timeout=60) as r:
        tr = json.loads(r.read().decode("utf-8"))
    dl_ids = tr.get("resultExternalDataIds") or []
    step_bytes = b"ISO-10303-21;\nEND-ISO-10303-21;\n"
    if dl_ids:
        dl_req = urllib.request.Request(
            f"https://cad.onshape.com/api/v6/documents/d/{args.did}/externaldata/{dl_ids[0]}",
            headers=_onshape_headers(),
        )
        with urllib.request.urlopen(dl_req, timeout=120) as r:
            step_bytes = r.read()
    res = upload_to_kosha(args.kosha_url, args.kosha_token, args.folder, args.filename, step_bytes, bom)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
