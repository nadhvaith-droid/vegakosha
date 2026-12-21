# SPDX-License-Identifier: AGPL-3.0-or-later
"""One-Click Season Archive: builds a self-contained offline ZIP with CAD, PDFs, Gerbers, Master BOM, and review_pins.html."""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import zipfile
from datetime import date
from typing import Any

from . import access, boms, db, lifecycle, pins, publish, store

CAD_EXTS = {
    "sldprt", "sldasm", "slddrw", "step", "stp", "stl", "igs", "iges", "x_t", "dxf",
    "kicad_sch", "kicad_pcb", "kicad_pro", "kicad_sym", "kicad_mod",
}


def _safe_seg(name: str, fallback: str = "General") -> str:
    clean = "".join(c if c.isalnum() or c in "-_. " else "_" for c in (name or "").strip()).strip(" .")
    return clean or fallback


def _subsystem_name(folder_id: int | None) -> str:
    if not folder_id:
        return "General"
    chain = lifecycle.folder_path(folder_id)
    non_root = [p["name"] for p in chain if p.get("parent_id")]
    return _safe_seg(non_root[0], "General") if non_root else "General"


def _build_master_bom_csv(sub_by_item: dict[int, str]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([
        "Subsystem", "Assembly PN", "Assembly Description", "BOM Revision", "BOM State",
        "Level", "Find No.", "Part Number", "Description", "Qty", "Total Qty",
        "RefDes", "Value", "Footprint", "MPN", "Manufacturer", "Config",
        "Make/Process", "Vendor", "Vendor SKU", "Unit Price", "Ext Cost",
        "Order Status", "Budget Code",
    ])
    all_boms = db.rows(
        "SELECT b.id, b.item_id, b.revision, b.state, i.part_number, i.description "
        "FROM boms b JOIN items i ON i.id = b.item_id ORDER BY i.part_number, b.revision"
    )
    for b in all_boms:
        sub = sub_by_item.get(int(b["item_id"]), "General")
        for r in boms.explode(b["id"]):
            qty = float(r.get("ext_qty") or r.get("qty") or 0)
            up = r.get("unit_price")
            ext_cost = round(qty * float(up), 2) if up is not None else ""
            w.writerow([
                sub,
                b["part_number"],
                b["description"],
                b["revision"],
                b["state"],
                r.get("level", 1),
                r.get("find_number") or "",
                r.get("part_number") or "",
                r.get("description") or "",
                r.get("qty") or 0,
                qty,
                r.get("refdes") or "",
                r.get("value") or "",
                r.get("footprint") or r.get("item_footprint") or "",
                r.get("mpn") or r.get("item_mpn") or "",
                r.get("manufacturer") or r.get("item_manufacturer") or "",
                r.get("configuration_name") or "",
                r.get("make_or_buy") or r.get("make_buy") or "",
                r.get("vendor_name") or "",
                r.get("vendor_sku") or "",
                up if up is not None else "",
                ext_cost,
                r.get("order_status") or "Not Ordered",
                r.get("subsystem_budget_code") or "",
            ])
    return buf.getvalue().encode("utf-8-sig")


def _build_review_pins_html(pin_rows: list[dict], season: str) -> bytes:
    esc = html.escape
    total = len(pin_rows)
    open_cnt = sum(1 for p in pin_rows if p["status"] == "open")
    blocker_cnt = sum(1 for p in pin_rows if p["severity"] == "blocker" and p["status"] == "open")

    tr_list: list[str] = []
    for idx, p in enumerate(pin_rows, start=1):
        coords = esc(json.dumps(p.get("coordinates") or {}))
        sev_cls = "sev-blocker" if p["severity"] == "blocker" else "sev-comment"
        st_cls = f"st-{esc(p['status'])}"
        tr_list.append(
            f"<tr>"
            f"<td>#{idx}</td>"
            f"<td><strong>{esc(p.get('filename') or '')}</strong><div class='muted'>{esc(p.get('part_number') or '')} · Rev {esc(p.get('revision') or '')} · v{esc(str(p.get('version') or ''))}</div></td>"
            f"<td><span class='badge'>{esc(str(p.get('view_type') or '').upper())}</span></td>"
            f"<td><span class='badge {sev_cls}'>{esc(p['severity'])}</span></td>"
            f"<td><span class='badge {st_cls}'>{esc(p['status'])}</span></td>"
            f"<td>{esc(p.get('body') or '')}<div class='mono muted'>{coords}</div></td>"
            f"<td>{esc(p.get('author_name') or '')}</td>"
            f"<td>{esc(p.get('assignee_name') or '—')}</td>"
            f"<td>{esc(p.get('due_date') or '—')}</td>"
            f"</tr>"
        )

    rows_html = "\n".join(tr_list) if tr_list else "<tr><td colspan='9' class='muted'>No review pins recorded.</td></tr>"
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Kosha Season {esc(season)} Archive — Review Pins Report</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, sans-serif; margin: 28px; color: #16191d; background: #f7f9fc; }}
  h1 {{ margin: 0 0 6px; }}
  .muted {{ color: #5c6672; font-size: 12px; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; word-break: break-all; }}
  .kpis {{ display: flex; gap: 14px; margin: 16px 0 22px; flex-wrap: wrap; }}
  .kpi {{ background: #fff; border: 1px solid #d7dfe8; border-radius: 8px; padding: 12px 18px; min-width: 130px; }}
  .kpi b {{ display: block; font-size: 22px; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #d7dfe8; border-radius: 8px; overflow: hidden; }}
  th, td {{ padding: 10px 12px; border-bottom: 1px solid #e7edf3; text-align: left; vertical-align: top; font-size: 13px; }}
  th {{ background: #eef3f8; font-weight: 600; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; background: #e9eef5; }}
  .sev-blocker {{ background: #fde8e6; color: #b92b1d; }}
  .sev-comment {{ background: #fef3e2; color: #9c5700; }}
  .st-open {{ background: #fff4d6; color: #8a5300; }}
  .st-resolved, .st-verified {{ background: #e2f5e9; color: #176938; }}
</style>
</head>
<body>
  <h1>Kosha Season {esc(season)} — Design Review Pins</h1>
  <div class="muted">Offline engineering archive generated on {esc(date.today().isoformat())}</div>
  <div class="kpis">
    <div class="kpi"><b>{total}</b><span class="muted">Total Pins</span></div>
    <div class="kpi"><b>{open_cnt}</b><span class="muted">Open Pins</span></div>
    <div class="kpi"><b>{blocker_cnt}</b><span class="muted">Open Blockers</span></div>
  </div>
  <table>
    <thead>
      <tr><th>#</th><th>File</th><th>View</th><th>Severity</th><th>Status</th><th>Note &amp; Coordinates</th><th>Author</th><th>Assignee</th><th>Due</th></tr>
    </thead>
    <tbody>
      {rows_html}
    </tbody>
  </table>
</body>
</html>
"""
    return page.encode("utf-8")


def build_season_archive(season: str = "", released_only: bool = False) -> tuple[bytes, str]:
    clean_season = _safe_seg(season or str(date.today().year), str(date.today().year))
    sc = access.scope()
    where_state = " AND d.state IN ('released', 'spares_only')" if released_only else ""
    docs = db.rows(
        "SELECT d.*, v.id AS version_id, v.version, v.blob_sha, v.meta_json "
        "FROM documents d JOIN versions v ON v.document_id = d.id AND v.version = d.latest_version "
        f"WHERE d.deleted = 0{where_state}" + sc.documents() + " ORDER BY d.folder_id, d.filename",
    )

    zbuf = io.BytesIO()
    manifest_entries: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    sub_by_item: dict[int, str] = {}

    def put_entry(zf: zipfile.ZipFile, arc_path: str, payload: bytes) -> None:
        p = arc_path.lstrip("/")
        if p in seen_paths:
            base, dot, ext = p.rpartition(".")
            n = 2
            cand = f"{base}_{n}.{ext}" if dot else f"{p}_{n}"
            while cand in seen_paths:
                n += 1
                cand = f"{base}_{n}.{ext}" if dot else f"{p}_{n}"
            p = cand
        seen_paths.add(p)
        zf.writestr(p, payload)
        manifest_entries.append({
            "path": p,
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        })

    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
        for d in docs:
            sub = _subsystem_name(d.get("folder_id"))
            if d.get("item_id"):
                sub_by_item[int(d["item_id"])] = sub

            ext = str(d.get("ext") or "").lower()
            meta = {}
            try:
                meta = json.loads(d.get("meta_json") or "{}")
            except ValueError:
                pass

            if store.exists(d["blob_sha"]):
                raw = store.read_bytes(d["blob_sha"])
                if meta.get("ecad_kind") == "gerber_zip":
                    put_entry(zf, f"{sub}/Gerbers/{d['filename']}", raw)
                elif ext == "pdf":
                    put_entry(zf, f"{sub}/Drawings_PDF/{d['filename']}", raw)
                elif ext in CAD_EXTS:
                    put_entry(zf, f"{sub}/CAD/{d['filename']}", raw)
                else:
                    put_entry(zf, f"{sub}/CAD/{d['filename']}", raw)

            # Derived artifacts attached on this version
            for art in publish.list_artifacts(d["id"], version_id=d["version_id"]):
                if not store.exists(art["blob_sha"]):
                    continue
                kind = art["artifact_kind"]
                araw = store.read_bytes(art["blob_sha"])
                if kind in ("drawing_pdf", "schematic_pdf"):
                    put_entry(zf, f"{sub}/Drawings_PDF/{art['filename']}", araw)
                elif kind in ("gerbers_zip", "cpl_csv", "fab_bom_csv"):
                    put_entry(zf, f"{sub}/Gerbers/{art['filename']}", araw)
                else:
                    put_entry(zf, f"{sub}/CAD/{art['filename']}", araw)

            # Stamped released PDF from release_outputs if present
            for out_row in db.rows(
                "SELECT filename, blob_sha FROM release_outputs WHERE document_id = ? AND version = ? AND kind = 'released_pdf' AND status = 'ok' AND blob_sha IS NOT NULL",
                (d["id"], d["version"]),
            ):
                if store.exists(out_row["blob_sha"]):
                    put_entry(zf, f"{sub}/Drawings_PDF/{out_row['filename']}", store.read_bytes(out_row["blob_sha"]))

        # Consolidated Master BOM CSV
        put_entry(zf, "BOMs/Master_BOM.csv", _build_master_bom_csv(sub_by_item))

        # Offline Review Pins HTML report
        visible_doc_ids = {int(d["id"]) for d in docs}
        all_pins = [p for p in pins.list_pins() if not released_only or int(p["document_id"]) in visible_doc_ids]
        put_entry(zf, "review_pins.html", _build_review_pins_html(all_pins, clean_season))

        # Integrity Manifest
        manifest_bytes = json.dumps({
            "season": clean_season,
            "generated_at": date.today().isoformat(),
            "released_only": released_only,
            "file_count": len(manifest_entries),
            "files": manifest_entries,
        }, indent=2).encode("utf-8")
        zf.writestr("MANIFEST.json", manifest_bytes)

    return zbuf.getvalue(), f"Kosha_Season_{clean_season}_Archive.zip"
