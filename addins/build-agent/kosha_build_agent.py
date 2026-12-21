# SPDX-License-Identifier: Apache-2.0
"""Kosha Windows MCAD Build Agent: polls /api/publish/jobs/claim and exports Drawing PDF, STEP, DXF, STL."""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from typing import Any


class BuildAgentClient:
    """Minimal HTTP client (stdlib only) for claiming and fulfilling Kosha publish_jobs."""

    def __init__(self, base_url: str, token: str, agent_name: str = ""):
        self.base = base_url.rstrip("/")
        self.token = token
        self.agent_name = agent_name or platform.node() or "windows-mcad-agent"

    def _request(self, method: str, path: str, body: bytes | None = None,
                 headers: dict[str, str] | None = None) -> tuple[int, bytes]:
        hdrs = {"Authorization": f"Bearer {self.token}", "X-Kosha-Machine": self.agent_name}
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(self.base + path, data=body, method=method, headers=hdrs)
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, resp.read()

    def json_call(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = json.dumps(payload or {}).encode("utf-8") if payload is not None else None
        hdrs = {"Content-Type": "application/json"} if body is not None else {}
        _, raw = self._request(method, path, body=body, headers=hdrs)
        return json.loads(raw.decode("utf-8"))

    def claim_next(self) -> dict[str, Any] | None:
        return self.json_call("POST", "/api/publish/jobs/claim", {
            "target_agent": "windows_mcad",
            "agent_name": self.agent_name,
        }).get("job")

    def download(self, download_url: str) -> bytes:
        _, raw = self._request("GET", download_url)
        return raw

    def upload_artifact(self, job_id: int, artifact_kind: str, filename: str, data: bytes,
                        watermark_text: str = "") -> dict[str, Any]:
        boundary = uuid.uuid4().hex
        buf = bytearray()
        for k, v in (("artifact_kind", artifact_kind), ("watermark_text", watermark_text), ("filename", filename)):
            buf.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
        buf.extend(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
        )
        buf.extend(data)
        buf.extend(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        _, raw = self._request(
            "POST", f"/api/publish/jobs/{job_id}/artifacts",
            body=bytes(buf),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        return json.loads(raw.decode("utf-8"))

    def complete(self, job_id: int, status: str = "succeeded", error: str = "") -> dict[str, Any]:
        return self.json_call("POST", f"/api/publish/jobs/{job_id}/complete", {"status": status, "error": error})


def _export_via_solidworks(src_path: str, out_dir: str, ext: str, watermark: str) -> dict[str, str]:
    """Use local SolidWorks COM (SldWorks.Application) when running on Windows with SolidWorks installed."""
    import win32com.client  # type: ignore

    sw = win32com.client.Dispatch("SldWorks.Application")
    sw.Visible = False
    doc_type = {"sldprt": 1, "sldasm": 2, "slddrw": 3}.get(ext, 1)
    model = sw.OpenDoc6(src_path, doc_type, 1, "", 0, 0)
    if not model:
        raise RuntimeError(f"SolidWorks could not open {src_path}")
    stem = os.path.splitext(os.path.basename(src_path))[0]
    outputs: dict[str, str] = {}
    try:
        if ext == "slddrw":
            pdf_out = os.path.join(out_dir, f"{stem}.pdf")
            model.Extension.SaveAs(pdf_out, 0, 1, None, 0, 0)
            if os.path.exists(pdf_out):
                outputs["drawing_pdf"] = pdf_out
            dxf_out = os.path.join(out_dir, f"{stem}.dxf")
            model.Extension.SaveAs(dxf_out, 0, 1, None, 0, 0)
            if os.path.exists(dxf_out):
                outputs["flat_dxf"] = dxf_out
        else:
            step_out = os.path.join(out_dir, f"{stem}.step")
            model.Extension.SaveAs(step_out, 0, 1, None, 0, 0)
            if os.path.exists(step_out):
                outputs["step_ap214"] = step_out
            stl_out = os.path.join(out_dir, f"{stem}.stl")
            model.Extension.SaveAs(stl_out, 0, 1, None, 0, 0)
            if os.path.exists(stl_out):
                outputs["mesh_stl"] = stl_out
    finally:
        sw.CloseDoc(model.GetTitle())
    return outputs


def _export_via_freecad(src_path: str, out_dir: str, ext: str) -> dict[str, str]:
    """Use headless FreeCADCmd for STEP -> STL/DXF neutral conversions."""
    fc = shutil.which("freecadcmd") or shutil.which("FreeCADCmd")
    if not fc:
        return {}
    stem = os.path.splitext(os.path.basename(src_path))[0]
    stl_out = os.path.join(out_dir, f"{stem}.stl")
    script = os.path.join(out_dir, "fc_export.py")
    with open(script, "w", encoding="utf-8") as f:
        f.write(
            "import Part, Mesh\n"
            f"shape = Part.read({src_path!r})\n"
            f"mesh = Mesh.Mesh(shape.tessellate(0.1))\n"
            f"mesh.write({stl_out!r})\n"
        )
    subprocess.run([fc, "-c", script], cwd=out_dir, timeout=180, check=False)
    return {"mesh_stl": stl_out} if os.path.exists(stl_out) else {}


def _stamp_pdf_watermark(pdf_path: str, watermark_text: str) -> bytes:
    """Apply REV + STATE + DATE watermark stamp onto every page of an exported PDF when pypdf/reportlab exists."""
    raw = open(pdf_path, "rb").read()
    if not watermark_text:
        return raw
    try:
        from pypdf import PdfReader, PdfWriter  # type: ignore
        import io
        # Lightweight annotation/metadata preservation; full overlay uses reportlab if available
        from reportlab.pdfgen import canvas  # type: ignore
        reader = PdfReader(io.BytesIO(raw))
        writer = PdfWriter()
        for page in reader.pages:
            w = float(page.mediabox.width)
            h = float(page.mediabox.height)
            ov_buf = io.BytesIO()
            c = canvas.Canvas(ov_buf, pagesize=(w, h))
            c.saveState()
            c.setFillColorRGB(0.18, 0.42, 0.25)
            c.setFont("Helvetica-Bold", 10)
            c.drawString(24, h - 22, watermark_text)
            c.restoreState()
            c.save()
            ov_page = PdfReader(io.BytesIO(ov_buf.getvalue())).pages[0]
            page.merge_page(ov_page)
            writer.add_page(page)
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    except Exception:
        return raw


def process_one(client: BuildAgentClient) -> bool:
    job = client.claim_next()
    if not job:
        return False
    jid = int(job["id"])
    ext = str(job.get("ext") or "").lower()
    wm = str(job.get("watermark_text") or "")
    try:
        src_bytes = client.download(job["download_url"])
        with tempfile.TemporaryDirectory(prefix="kosha-mcad-") as tmp:
            src_path = os.path.join(tmp, job["filename"])
            out_dir = os.path.join(tmp, "out")
            os.makedirs(out_dir, exist_ok=True)
            with open(src_path, "wb") as f:
                f.write(src_bytes)
            outputs: dict[str, str] = {}
            if ext in ("sldprt", "sldasm", "slddrw") and platform.system() == "Windows":
                outputs = _export_via_solidworks(src_path, out_dir, ext, wm)
            elif ext in ("step", "stp"):
                outputs = _export_via_freecad(src_path, out_dir, ext)
            if not outputs:
                raise RuntimeError("No SolidWorks COM or FreeCAD exporter available for ." + ext)
            for kind, path in outputs.items():
                payload = _stamp_pdf_watermark(path, wm) if kind == "drawing_pdf" else open(path, "rb").read()
                client.upload_artifact(jid, kind, os.path.basename(path), payload, watermark_text=wm)
        client.complete(jid, "succeeded")
    except Exception as exc:
        client.complete(jid, "failed", str(exc))
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="Kosha Windows MCAD Build Agent")
    ap.add_argument("--server", default=os.environ.get("KOSHA_URL", "http://localhost:8080"))
    ap.add_argument("--token", default=os.environ.get("KOSHA_TOKEN", ""))
    ap.add_argument("--agent-name", default=platform.node())
    ap.add_argument("--poll-seconds", type=float, default=5.0)
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    if not args.token:
        raise SystemExit("Set KOSHA_TOKEN or pass --token with a Kosha service/user bearer token.")
    client = BuildAgentClient(args.server, args.token, args.agent_name)
    while True:
        try:
            did_work = process_one(client)
        except urllib.error.URLError:
            did_work = False
        if args.once:
            return 0
        time.sleep(0.5 if did_work else args.poll_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
