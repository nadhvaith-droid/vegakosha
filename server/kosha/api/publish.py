# SPDX-License-Identifier: AGPL-3.0-or-later
"""Publish jobs queue and derived_artifacts API routes."""
from __future__ import annotations

from starlette.responses import Response

from .. import access, db, lifecycle, publish, store
from ..web import Req, api, bad, not_found
from .files import SAFE_HEADERS


@api("GET", "/api/documents/{id:int}/artifacts")
@api("GET", "/api/files/{id:int}/artifacts")
def document_artifacts(req: Req):
    did = req.int_param("id")
    lifecycle.doc_or_404(did)
    vid_raw = req.q("version_id")
    artifacts = publish.list_artifacts(did, int(vid_raw) if vid_raw else None)
    jobs = publish.list_jobs(document_id=did, limit=25)
    return {"artifacts": artifacts, "jobs": jobs}


@api("GET", "/api/artifacts/{id:int}/download")
def download_artifact(req: Req):
    aid = req.int_param("id")
    art = db.one("SELECT * FROM derived_artifacts WHERE id = ?", (aid,))
    if not art:
        raise not_found("Derived artifact not found")
    lifecycle.doc_or_404(art["document_id"])
    if not store.exists(art["blob_sha"]):
        raise not_found("Artifact file is missing from storage")
    data = store.read_bytes(art["blob_sha"])
    disp = "inline" if req.q("inline") == "1" else "attachment"
    name = art["filename"].replace('"', "'")
    hdrs = dict(SAFE_HEADERS)
    hdrs["Content-Disposition"] = f'{disp}; filename="{name}"'
    return Response(data, media_type=art["mime_type"] or "application/octet-stream", headers=hdrs)


@api("POST", "/api/documents/{id:int}/publish", role="engineer")
def publish_document(req: Req):
    did = req.int_param("id")
    d = lifecycle.doc_or_404(did)
    run_now = bool(req.b("run_now"))
    job = publish.enqueue_for_document(req.user, did, trigger_state="manual", run_linux_async=False)
    if not job:
        raise bad(f"Automatic publish is not configured for .{d.get('ext') or ''} files.")
    artifacts: list[dict] = []
    if run_now and job["target_agent"] == "linux_kicad":
        res = publish.run_linux_kicad_job(job["id"], user_id=req.uid)
        job = res["job"]
        artifacts = res["artifacts"]
    return {"job": job, "artifacts": artifacts}


@api("GET", "/api/publish/jobs", role="engineer")
def get_publish_jobs(req: Req):
    did = req.q("document_id")
    return {
        "jobs": publish.list_jobs(
            status=req.q("status") or "",
            target_agent=req.q("target_agent") or "",
            document_id=int(did) if did else None,
            limit=int(req.q("limit") or 100),
        )
    }


@api("POST", "/api/publish/jobs/{id:int}/run", role="engineer")
def run_publish_job(req: Req):
    jid = req.int_param("id")
    job = db.one("SELECT * FROM publish_jobs WHERE id = ?", (jid,))
    if not job:
        raise not_found("Publish job not found")
    lifecycle.doc_or_404(job["document_id"])
    if job["target_agent"] != "linux_kicad":
        raise bad("Only linux_kicad jobs run on the server; Windows MCAD jobs are claimed by a Windows build agent.")
    return publish.run_linux_kicad_job(jid, user_id=req.uid)


@api("POST", "/api/publish/jobs/claim", role="engineer")
def claim_publish_job(req: Req):
    target_agent = (req.b("target_agent") or "windows_mcad").strip().lower()
    agent_name = (req.b("agent_name") or req.request.headers.get("x-kosha-machine") or "build-agent").strip()
    job = publish.claim_next_job(target_agent, agent_name)
    if job:
        sc = access.scope()
        doc = db.one("SELECT * FROM documents WHERE id = ?", (job["document_id"],))
        if doc and not sc.can_see_document(doc):
            publish.complete_job(job["id"], "failed", "Scope restricted", user_id=req.uid)
            job = None
    return {"job": job}


@api("POST", "/api/publish/jobs/{id:int}/artifacts", role="engineer")
def upload_job_artifact(req: Req):
    jid = req.int_param("id")
    job = db.one("SELECT * FROM publish_jobs WHERE id = ?", (jid,))
    if not job:
        raise not_found("Publish job not found")
    lifecycle.doc_or_404(job["document_id"])
    files = req.files.get("file") or []
    if not files:
        raise bad("Attach a file under the 'file' form field.")
    f = files[0]
    raw = f.file if isinstance(f.file, (bytes, bytearray)) else f.file.read()
    kind = (req.b("artifact_kind") or "").strip().lower()
    wm = (req.b("watermark_text") or "").strip()
    fn = (req.b("filename") or f.filename or f"artifact_{kind}").strip()
    art = publish.attach_artifact(
        jid, job["document_id"], job["file_version_id"], kind, fn, bytes(raw),
        watermark_text=wm, user_id=req.uid,
    )
    return {"artifact": art}


@api("POST", "/api/publish/jobs/{id:int}/complete", role="engineer")
def complete_publish_job(req: Req):
    jid = req.int_param("id")
    job = db.one("SELECT * FROM publish_jobs WHERE id = ?", (jid,))
    if not job:
        raise not_found("Publish job not found")
    lifecycle.doc_or_404(job["document_id"])
    status = (req.b("status") or "succeeded").strip().lower()
    error = (req.b("error") or "").strip()
    return {"job": publish.complete_job(jid, status, error, user_id=req.uid)}
