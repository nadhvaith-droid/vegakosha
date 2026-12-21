# SPDX-License-Identifier: AGPL-3.0-or-later
"""Copy-on-Write Sandboxes API endpoints."""
from __future__ import annotations

from starlette.responses import Response

from .. import db, sandboxes, store
from ..web import Req, api, bad, not_found
from .files import SAFE_HEADERS


@api("GET", "/api/sandboxes")
def get_sandboxes(req: Req):
    fid = req.q("folder_id")
    st = req.q("status") or "active"
    return {"sandboxes": sandboxes.list_sandboxes(req.user, int(fid) if fid else None, status=st)}


@api("POST", "/api/sandboxes", role="engineer")
def create_sandbox(req: Req):
    body = req.body if isinstance(req.body, dict) else {}
    return {
        "sandbox": sandboxes.create_sandbox(
            req.user,
            body.get("name") or "",
            source_folder_id=body.get("source_folder_id"),
            document_ids=body.get("document_ids"),
            root_document_id=body.get("root_document_id"),
        )
    }


@api("GET", "/api/sandboxes/{id:int}")
def get_sandbox(req: Req):
    return {"sandbox": sandboxes.get_sandbox(req.int_param("id"))}


@api("POST", "/api/sandboxes/{id:int}/files/{sf_id:int}/checkin", role="engineer")
def sandbox_checkin_file(req: Req):
    sid = req.int_param("id")
    sf_id = req.int_param("sf_id")
    files = req.files.get("file") or []
    if files:
        f = files[0]
        raw = f.file if isinstance(f.file, (bytes, bytearray)) else f.file.read()
        comment = req.b("comment") or ""
    elif req.raw_body:
        raw = req.raw_body
        comment = req.q("comment") or ""
    else:
        raise bad("Attach a file under the 'file' form field.")
    return {"sandbox": sandboxes.checkin_sandbox_file(req.user, sid, sf_id, bytes(raw), comment)}


@api("GET", "/api/sandboxes/{id:int}/files/{sf_id:int}/download")
def sandbox_download_file(req: Req):
    sid = req.int_param("id")
    sf_id = req.int_param("sf_id")
    sandboxes.sandbox_or_404(sid)
    sf = db.one("SELECT * FROM sandbox_files WHERE id = ? AND sandbox_id = ?", (sf_id, sid))
    if not sf:
        raise not_found("Sandbox file not found")
    if not store.exists(sf["blob_sha"]):
        raise not_found("File bytes missing from store")
    hdrs = dict(SAFE_HEADERS)
    name = sf["filename"].replace('"', "'")
    hdrs["Content-Disposition"] = f'attachment; filename="{name}"'
    return Response(store.read_bytes(sf["blob_sha"]), media_type="application/octet-stream", headers=hdrs)


@api("POST", "/api/sandboxes/{id:int}/promote", role="engineer")
def promote_sandbox(req: Req):
    body = req.body if isinstance(req.body, dict) else {}
    res = sandboxes.promote_to_trunk(req.user, req.int_param("id"), comment=body.get("comment") or "")
    return {"sandbox": res, "promoted_documents": res.get("promoted_documents", [])}


@api("POST", "/api/sandboxes/{id:int}/archive", role="engineer")
def archive_sandbox(req: Req):
    return {"sandbox": sandboxes.archive_sandbox(req.user, req.int_param("id"))}


@api("GET", "/api/sandboxes/{id:int}/sync-manifest")
def sandbox_sync_manifest(req: Req):
    """Manifest for Kosha Desktop to sync an active sandbox under C:\\Kosha\\_Sandboxes\\<SandboxName>\\."""
    sid = req.int_param("id")
    sb = sandboxes.get_sandbox(sid)
    safe_name = "".join(c if c not in '\\/:*?"<>|' else "_" for c in (sb.get("name") or f"sandbox_{sid}")).strip()
    rel_root = f"_Sandboxes/{safe_name}"
    files = []
    for sf in sb.get("files") or []:
        files.append({
            "sandbox_file_id": sf["id"],
            "document_id": sf["source_document_id"],
            "version_id": sf.get("base_version_id") or 0,
            "filename": sf["filename"],
            "relative_path": f"{rel_root}/{sf['filename']}",
            "sha256": sf.get("blob_sha") or "",
            "modified": bool(sf.get("dirty")),
            "download_url": f"/api/sandboxes/{sid}/files/{sf['id']}/download",
        })
    return {
        "sandbox_id": sid,
        "name": sb.get("name") or "",
        "relative_root": rel_root,
        "status": sb.get("status") or "active",
        "files": files,
    }
