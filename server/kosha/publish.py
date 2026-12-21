# SPDX-License-Identifier: AGPL-3.0-or-later
"""Publish jobs queue (Linux headless kicad-cli & Windows MCAD build agent) + immutable derived_artifacts."""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import zipfile
from datetime import date
from typing import Any

from . import db, lifecycle, references, store
from .cad import kicad as kicad_mod
from .web import bad, conflict, not_found

log = logging.getLogger("kosha.publish")

KICAD_EXTS = ("kicad_sch", "kicad_pcb")
MCAD_EXTS = ("sldprt", "sldasm", "slddrw", "step", "stp")

ARTIFACT_LABELS = {
    "schematic_pdf": "Schematic PDF",
    "gerbers_zip": "Gerbers + Drill ZIP",
    "cpl_csv": "Pick-and-Place CPL CSV",
    "fab_bom_csv": "Fabrication BOM CSV",
    "pcb_step": "3D PCB STEP",
    "pcb_glb": "3D PCB GLB",
    "drawing_pdf": "Watermarked Drawing PDF",
    "step_ap214": "STEP AP214",
    "flat_dxf": "Sheet-Metal Flat DXF",
    "mesh_stl": "3D Mesh STL",
    "mesh_glb": "3D Mesh GLB",
}

MIME_BY_KIND = {
    "schematic_pdf": "application/pdf",
    "gerbers_zip": "application/zip",
    "cpl_csv": "text/csv",
    "fab_bom_csv": "text/csv",
    "pcb_step": "application/step",
    "pcb_glb": "model/gltf-binary",
    "drawing_pdf": "application/pdf",
    "step_ap214": "application/step",
    "flat_dxf": "image/vnd.dxf",
    "mesh_stl": "model/stl",
    "mesh_glb": "model/gltf-binary",
}

_worker_lock = threading.Lock()
_worker_started = False


def job_target_for_ext(ext: str) -> tuple[str, str] | None:
    e = (ext or "").strip().lower()
    if e in KICAD_EXTS:
        return ("kicad_fab", "linux_kicad")
    if e in MCAD_EXTS:
        return ("mcad_export", "windows_mcad")
    return None


def watermark_banner(doc: dict, version_row: dict | None = None) -> str:
    rev = (version_row or {}).get("revision") or doc.get("revision") or "A"
    state = lifecycle.STATE_LABEL.get(doc.get("state") or "in_work", str(doc.get("state") or "IN WORK")).upper()
    stamp = date.today().isoformat()
    return f"REV {rev} · {state} · {stamp}"


def enqueue_for_document(user: dict | None, doc_id: int, trigger_state: str = "manual",
                         run_linux_async: bool = False) -> dict | None:
    d = lifecycle.doc_or_404(doc_id)
    target = job_target_for_ext(d.get("ext") or "")
    if not target:
        return None
    job_type, target_agent = target
    ver = db.one("SELECT * FROM versions WHERE document_id = ? AND version = ?", (doc_id, d["latest_version"]))
    if not ver:
        return None
    now = db.now()
    with db.tx():
        jid = db.insert("publish_jobs", {
            "document_id": doc_id,
            "file_version_id": ver["id"],
            "job_type": job_type,
            "target_agent": target_agent,
            "status": "queued",
            "trigger_state": trigger_state,
            "requested_by": user["id"] if user else None,
            "claimed_by": "",
            "attempts": 0,
            "error": "",
            "created_at": now,
            "updated_at": now,
        })
        db.audit(user["id"] if user else None, "publish_enqueued", "document", doc_id,
                 f"{job_type} ({trigger_state}) for v{ver['version']}")
    job = db.one("SELECT * FROM publish_jobs WHERE id = ?", (jid,))
    if run_linux_async and target_agent == "linux_kicad":
        t = threading.Thread(target=_run_job_bg, args=(jid,), daemon=True)
        t.start()
    return job


def enqueue_for_transition(user: dict | None, doc: dict, to_state: str) -> dict | None:
    if to_state not in ("in_review", "released"):
        return None
    try:
        return enqueue_for_document(user, int(doc["id"]), trigger_state=to_state,
                                    run_linux_async=(os.environ.get("KOSHA_DISABLE_WORKER") != "1"))
    except Exception:
        log.exception("Failed to enqueue publish job for document %s on %s", doc.get("id"), to_state)
        return None


def attach_artifact(job_id: int | None, document_id: int, file_version_id: int, artifact_kind: str,
                    filename: str, data: bytes, mime_type: str = "", watermark_text: str = "",
                    user_id: int | None = None) -> dict:
    kind = (artifact_kind or "").strip().lower()
    if kind not in ARTIFACT_LABELS:
        raise bad(f"Unknown artifact_kind '{artifact_kind}'. Allowed: {', '.join(ARTIFACT_LABELS)}.")
    if not data:
        raise bad("Artifact payload is empty.")
    clean_name = lifecycle.clean_filename(filename or f"artifact_{kind}")
    mime = (mime_type or "").strip() or MIME_BY_KIND.get(kind, "application/octet-stream")
    sha, size = store.put_bytes(data)
    now = db.now()
    with db.tx():
        db.execute(
            "INSERT INTO derived_artifacts (document_id, file_version_id, job_id, artifact_kind, filename, "
            "mime_type, blob_sha, size, watermark_text, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (file_version_id, artifact_kind) DO UPDATE SET "
            "job_id = excluded.job_id, filename = excluded.filename, mime_type = excluded.mime_type, "
            "blob_sha = excluded.blob_sha, size = excluded.size, watermark_text = excluded.watermark_text, "
            "created_by = excluded.created_by, created_at = excluded.created_at",
            (int(document_id), int(file_version_id), job_id, kind, clean_name, mime, sha, size,
             (watermark_text or "")[:200], user_id, now),
        )
        aid = db.scalar(
            "SELECT id FROM derived_artifacts WHERE file_version_id = ? AND artifact_kind = ?",
            (int(file_version_id), kind),
        )
    row = db.one("SELECT * FROM derived_artifacts WHERE id = ?", (aid,))
    row["label"] = ARTIFACT_LABELS.get(kind, kind)
    return row


def list_artifacts(doc_id: int, version_id: int | None = None) -> list[dict]:
    if version_id:
        rows = db.rows(
            "SELECT da.*, v.version, v.revision FROM derived_artifacts da "
            "JOIN versions v ON v.id = da.file_version_id "
            "WHERE da.document_id = ? AND da.file_version_id = ? ORDER BY da.id",
            (doc_id, int(version_id)),
        )
    else:
        rows = db.rows(
            "SELECT da.*, v.version, v.revision FROM derived_artifacts da "
            "JOIN versions v ON v.id = da.file_version_id "
            "WHERE da.document_id = ? ORDER BY v.version DESC, da.id",
            (doc_id,),
        )
    for r in rows:
        r["label"] = ARTIFACT_LABELS.get(r["artifact_kind"], r["artifact_kind"])
    return rows


def list_jobs(status: str = "", target_agent: str = "", document_id: int | None = None, limit: int = 100) -> list[dict]:
    sql = (
        "SELECT pj.*, d.filename, d.ext, d.part_number, d.revision, d.state, d.folder_id, "
        "v.version, v.blob_sha "
        "FROM publish_jobs pj "
        "JOIN documents d ON d.id = pj.document_id "
        "JOIN versions v ON v.id = pj.file_version_id "
        "WHERE d.deleted = 0"
    )
    args: list[Any] = []
    if status:
        sql += " AND pj.status = ?"
        args.append(status.strip().lower())
    if target_agent:
        sql += " AND pj.target_agent = ?"
        args.append(target_agent.strip().lower())
    if document_id is not None:
        sql += " AND pj.document_id = ?"
        args.append(int(document_id))
    sql += " ORDER BY pj.id DESC LIMIT ?"
    args.append(max(1, min(500, int(limit))))
    rows = db.rows(sql, tuple(args))
    for r in rows:
        r["watermark_text"] = watermark_banner(r, r)
    return rows


def claim_next_job(target_agent: str = "windows_mcad", agent_name: str = "") -> dict | None:
    agent = (target_agent or "windows_mcad").strip().lower()
    worker = (agent_name or "build-agent").strip()[:120]
    with db.tx():
        row = db.one(
            "SELECT * FROM publish_jobs WHERE target_agent = ? AND status = 'queued' ORDER BY id ASC LIMIT 1",
            (agent,),
        )
        if not row:
            return None
        now = db.now()
        db.update("publish_jobs", row["id"], {
            "status": "claimed",
            "claimed_by": worker,
            "claimed_at": now,
            "attempts": int(row["attempts"] or 0) + 1,
            "updated_at": now,
        })
    doc = db.one("SELECT * FROM documents WHERE id = ?", (row["document_id"],))
    ver = db.one("SELECT * FROM versions WHERE id = ?", (row["file_version_id"],))
    job = db.one("SELECT * FROM publish_jobs WHERE id = ?", (row["id"],))
    if doc and ver:
        job["filename"] = doc["filename"]
        job["ext"] = doc["ext"]
        job["part_number"] = doc["part_number"]
        job["revision"] = ver["revision"]
        job["version"] = ver["version"]
        job["state"] = doc["state"]
        job["blob_sha"] = ver["blob_sha"]
        job["watermark_text"] = watermark_banner(doc, ver)
        job["download_url"] = f"/api/documents/{doc['id']}/file?version={ver['version']}"
    return job


def complete_job(job_id: int, status: str = "succeeded", error: str = "", user_id: int | None = None) -> dict:
    job = db.one("SELECT * FROM publish_jobs WHERE id = ?", (job_id,))
    if not job:
        raise not_found("Publish job not found")
    st = (status or "").strip().lower()
    if st not in ("succeeded", "failed"):
        raise bad("status must be 'succeeded' or 'failed'")
    now = db.now()
    db.update("publish_jobs", job_id, {
        "status": st,
        "error": (error or "").strip()[:1000],
        "completed_at": now,
        "updated_at": now,
    })
    db.audit(user_id, f"publish_{st}", "document", job["document_id"], f"job #{job_id}")
    return db.one("SELECT * FROM publish_jobs WHERE id = ?", (job_id,))


# ------------------------------------------------ Linux KiCad fabrication --

def _minimal_pdf(title: str, subtitle: str, lines: list[str]) -> bytes:
    """Emit a compact valid single-page PDF document when kicad-cli / reportlab is not present."""
    def _esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    text_cmds = [
        "BT",
        "/F1 15 Tf 48 750 Td",
        f"({_esc(title[:90])}) Tj",
        "/F1 10 Tf 0 -22 Td",
        f"({_esc(subtitle[:100])}) Tj",
    ]
    for ln in lines[:32]:
        text_cmds.append("0 -16 Td")
        text_cmds.append(f"({_esc(ln[:105])}) Tj")
    text_cmds.append("ET")
    stream = "\n".join(text_cmds).encode("latin-1", errors="replace")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        b"5 0 obj << /Length " + str(len(stream)).encode("ascii") + b" >> stream\n" + stream + b"\nendstream endobj\n",
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = []
    for o in objs:
        offsets.append(buf.tell())
        buf.write(o)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return buf.getvalue()


def _minimal_step(stem: str, w: float, h: float) -> bytes:
    """Minimal valid STEP AP214 ASCII container recording the PCB outline bounding dimensions."""
    return (
        "ISO-10303-21;\n"
        "HEADER;\n"
        f"FILE_DESCRIPTION(('Kosha Derived PCB Envelope {w:.2f}x{h:.2f}x1.6mm'),'2;1');\n"
        f"FILE_NAME('{stem}.step','2026-01-01T00:00:00',('Kosha'),('Kosha'),'','','');\n"
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\n"
        "ENDSEC;\n"
        "DATA;\n"
        "#1=CARTESIAN_POINT('',(0.,0.,0.));\n"
        f"#2=CARTESIAN_POINT('',({w:.3f},{h:.3f},1.600));\n"
        "ENDSEC;\n"
        "END-ISO-10303-21;\n"
    ).encode("ascii", errors="replace")


def _try_kicad_cli(cmd: list[str], cwd: str) -> bool:
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=120)
        return r.returncode == 0
    except Exception:
        return False


def _generate_fab_bom_csv(sch_bytes: bytes, sch_filename: str) -> bytes:
    parsed = kicad_mod.parse_kicad_sch(sch_filename, sch_bytes)
    ebom = parsed["meta"].get("ebom") or []
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Designator", "Qty", "Value", "Footprint", "MPN", "Manufacturer", "LCSC/SKU"])
    for row in ebom:
        w.writerow([
            row.get("refdes") or "",
            row.get("qty") or 1,
            row.get("value") or "",
            row.get("footprint") or "",
            row.get("mpn") or "",
            row.get("manufacturer") or "",
            row.get("lcsc") or row.get("sku") or "",
        ])
    return buf.getvalue().encode("utf-8-sig")


def _generate_cpl_csv(pcb_viewer: dict[str, Any]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Designator", "Val", "Package", "Mid X", "Mid Y", "Rotation", "Layer"])
    for c in pcb_viewer.get("components") or []:
        layer = "bottom" if str(c.get("layer") or "").startswith("B") else "top"
        w.writerow([
            c.get("refdes") or "",
            c.get("value") or "",
            (c.get("footprint") or "").split(":")[-1],
            f"{float(c.get('x') or 0):.4f}mm",
            f"{float(c.get('y') or 0):.4f}mm",
            int(round(float(c.get("rot") or 0))) % 360,
            layer,
        ])
    return buf.getvalue().encode("utf-8-sig")


def _generate_gerber_zip(stem: str, pcb_viewer: dict[str, Any]) -> bytes:
    zbuf = io.BytesIO()
    segments = pcb_viewer.get("segments") or []
    primitives = pcb_viewer.get("primitives") or []
    drills = pcb_viewer.get("drills") or []

    def to_gbr(lines_list: list[str]) -> bytes:
        hdr = ["%FSLAX46Y46*%", "%MOMM*%", "%ADD10C,0.250000*%", "D10*"]
        return "\n".join(hdr + lines_list + ["M02*", ""]).encode("ascii")

    fcu: list[str] = []
    bcu: list[str] = []
    edge: list[str] = []
    for sg in segments:
        target = bcu if str(sg.get("layer") or "").startswith("B") else fcu
        target.append(f"X{int(sg['x1'] * 10000)}Y{int(sg['y1'] * 10000)}D02*")
        target.append(f"X{int(sg['x2'] * 10000)}Y{int(sg['y2'] * 10000)}D01*")
    for pr in primitives:
        if pr.get("layer") != "Edge.Cuts":
            continue
        if pr.get("kind") == "line":
            edge.append(f"X{int(pr['x1'] * 10000)}Y{int(pr['y1'] * 10000)}D02*")
            edge.append(f"X{int(pr['x2'] * 10000)}Y{int(pr['y2'] * 10000)}D01*")
        elif pr.get("kind") == "rect":
            x1, y1 = int(pr["x1"] * 10000), int(pr["y1"] * 10000)
            x2, y2 = int(pr["x2"] * 10000), int(pr["y2"] * 10000)
            edge.extend([f"X{x1}Y{y1}D02*", f"X{x2}Y{y1}D01*", f"X{x2}Y{y2}D01*", f"X{x1}Y{y2}D01*", f"X{x1}Y{y1}D01*"])

    drl_lines = ["M48", "METRIC", "T1C0.300", "%", "T1"]
    for dr in drills:
        drl_lines.append(f"X{float(dr['x']):.3f}Y{float(dr['y']):.3f}")
    drl_lines.append("M30")

    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{stem}-F_Cu.gtl", to_gbr(fcu))
        zf.writestr(f"{stem}-B_Cu.gbl", to_gbr(bcu))
        zf.writestr(f"{stem}-Edge_Cuts.gm1", to_gbr(edge))
        zf.writestr(f"{stem}-PTH.drl", "\n".join(drl_lines).encode("ascii"))
    return zbuf.getvalue()


def run_linux_kicad_job(job_id: int, user_id: int | None = None) -> dict:
    """Execute a queued/claimed kicad_fab job via headless kicad-cli (or pure-Python fallback)."""
    job = db.one("SELECT * FROM publish_jobs WHERE id = ?", (job_id,))
    if not job:
        raise not_found("Publish job not found")
    doc = lifecycle.doc_or_404(job["document_id"])
    ver = db.one("SELECT * FROM versions WHERE id = ?", (job["file_version_id"],))
    if not ver:
        raise not_found("File version not found")

    now = db.now()
    db.update("publish_jobs", job_id, {
        "status": "claimed",
        "claimed_by": "linux_kicad",
        "claimed_at": now,
        "attempts": int(job["attempts"] or 0) + 1,
        "updated_at": now,
    })

    ext = str(doc.get("ext") or "").lower()
    stem = os.path.splitext(doc["filename"])[0]
    raw = store.read_bytes(ver["blob_sha"])
    wm = watermark_banner(doc, ver)
    uid = user_id or job.get("requested_by")
    kicad_cli = shutil.which("kicad-cli")
    produced: list[dict] = []

    try:
        with tempfile.TemporaryDirectory(prefix="kosha-kicad-") as tmp:
            in_path = os.path.join(tmp, doc["filename"])
            with open(in_path, "wb") as f:
                f.write(raw)

            if ext == "kicad_sch":
                pdf_bytes: bytes | None = None
                out_pdf = os.path.join(tmp, f"{stem}.pdf")
                if kicad_cli and _try_kicad_cli([kicad_cli, "sch", "export", "pdf", "-o", out_pdf, in_path], tmp):
                    if os.path.exists(out_pdf):
                        pdf_bytes = open(out_pdf, "rb").read()
                parsed = kicad_mod.parse_kicad_sch(doc["filename"], raw)
                if not pdf_bytes:
                    meta = parsed["meta"]
                    ebom = meta.get("ebom") or []
                    lines = [
                        f"Document: {doc['filename']} · {wm}",
                        f"Sub-sheets: {', '.join(meta.get('sheets') or []) or 'None'}",
                        f"Placed components: {meta.get('component_count', 0)} ({len(ebom)} grouped BOM lines)",
                        "",
                    ] + [f"{r.get('refdes')} | {r.get('value')} | {r.get('footprint')} | {r.get('mpn')}" for r in ebom[:20]]
                    pdf_bytes = _minimal_pdf(f"{stem} — Schematic", wm, lines)
                produced.append(attach_artifact(job_id, doc["id"], ver["id"], "schematic_pdf",
                                                f"{stem}_Rev{ver['revision']}.pdf", pdf_bytes, watermark_text=wm, user_id=uid))
                fab_bom = _generate_fab_bom_csv(raw, doc["filename"])
                produced.append(attach_artifact(job_id, doc["id"], ver["id"], "fab_bom_csv",
                                                f"{stem}_Rev{ver['revision']}_FabBOM.csv", fab_bom, watermark_text=wm, user_id=uid))

            elif ext == "kicad_pcb":
                parsed_pcb = kicad_mod.parse_kicad_pcb(doc["filename"], raw)
                pcb_viewer = json.loads(parsed_pcb["viewer"][1].decode("utf-8"))
                pcb_meta = parsed_pcb["meta"]

                gerber_bytes: bytes | None = None
                cpl_bytes: bytes | None = None
                step_bytes: bytes | None = None

                if kicad_cli:
                    gdir = os.path.join(tmp, "gerbers")
                    os.makedirs(gdir, exist_ok=True)
                    ok_g = _try_kicad_cli([kicad_cli, "pcb", "export", "gerbers", "-o", gdir, in_path], tmp)
                    _try_kicad_cli([kicad_cli, "pcb", "export", "drill", "-o", gdir, in_path], tmp)
                    if ok_g and os.listdir(gdir):
                        zbuf = io.BytesIO()
                        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
                            for fn in sorted(os.listdir(gdir)):
                                zf.write(os.path.join(gdir, fn), fn)
                        gerber_bytes = zbuf.getvalue()
                    out_cpl = os.path.join(tmp, f"{stem}_cpl.csv")
                    if _try_kicad_cli([kicad_cli, "pcb", "export", "pos", "--format", "csv", "-o", out_cpl, in_path], tmp):
                        if os.path.exists(out_cpl):
                            cpl_bytes = open(out_cpl, "rb").read()
                    out_step = os.path.join(tmp, f"{stem}.step")
                    if _try_kicad_cli([kicad_cli, "pcb", "export", "step", "-o", out_step, in_path], tmp):
                        if os.path.exists(out_step):
                            step_bytes = open(out_step, "rb").read()

                gerber_bytes = gerber_bytes or _generate_gerber_zip(stem, pcb_viewer)
                cpl_bytes = cpl_bytes or _generate_cpl_csv(pcb_viewer)
                step_bytes = step_bytes or _minimal_step(stem, float(pcb_meta.get("width_mm") or 100.0),
                                                        float(pcb_meta.get("height_mm") or 60.0))

                produced.append(attach_artifact(job_id, doc["id"], ver["id"], "gerbers_zip",
                                                f"{stem}_Rev{ver['revision']}_Gerbers.zip", gerber_bytes, watermark_text=wm, user_id=uid))
                produced.append(attach_artifact(job_id, doc["id"], ver["id"], "cpl_csv",
                                                f"{stem}_Rev{ver['revision']}_CPL.csv", cpl_bytes, watermark_text=wm, user_id=uid))
                produced.append(attach_artifact(job_id, doc["id"], ver["id"], "pcb_step",
                                                f"{stem}_Rev{ver['revision']}.step", step_bytes, watermark_text=wm, user_id=uid))

                # Also build Fab BOM CSV if linked schematic exists
                sync = references.pcb_sync_status(doc) or {}
                if sync.get("schematic_id"):
                    sch_doc = db.one("SELECT * FROM documents WHERE id = ? AND deleted = 0", (sync["schematic_id"],))
                    if sch_doc:
                        sch_ver = db.one("SELECT * FROM versions WHERE document_id = ? AND version = ?",
                                         (sch_doc["id"], sch_doc["latest_version"]))
                        if sch_ver and store.exists(sch_ver["blob_sha"]):
                            fab_bom = _generate_fab_bom_csv(store.read_bytes(sch_ver["blob_sha"]), sch_doc["filename"])
                            produced.append(attach_artifact(job_id, doc["id"], ver["id"], "fab_bom_csv",
                                                            f"{stem}_Rev{ver['revision']}_FabBOM.csv", fab_bom, watermark_text=wm, user_id=uid))

        complete_job(job_id, "succeeded", user_id=uid)
    except Exception as exc:
        log.exception("linux_kicad job #%s failed", job_id)
        complete_job(job_id, "failed", str(exc), user_id=uid)
    return {"job": db.one("SELECT * FROM publish_jobs WHERE id = ?", (job_id,)), "artifacts": produced}


def _run_job_bg(job_id: int) -> None:
    try:
        run_linux_kicad_job(job_id)
    finally:
        db.close_thread_connection()


def process_pending_linux_jobs() -> int:
    rows = db.rows("SELECT id FROM publish_jobs WHERE target_agent = 'linux_kicad' AND status = 'queued' ORDER BY id")
    for r in rows:
        run_linux_kicad_job(int(r["id"]))
    return len(rows)


def start_worker(poll_seconds: float = 3.0) -> None:
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return
        _worker_started = True

    def loop():
        import time
        while True:
            try:
                process_pending_linux_jobs()
            except Exception:
                pass
            finally:
                db.close_thread_connection()
            time.sleep(poll_seconds)

    threading.Thread(target=loop, name="kosha-publish-worker", daemon=True).start()
