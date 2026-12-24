# SPDX-License-Identifier: AGPL-3.0-or-later
"""Procurement metadata validation, subsystem cost rollup, and 1-click purchasing exports."""
from __future__ import annotations

import csv
import io
import json
import re
import urllib.parse
import zipfile
from typing import Any

from . import boms, db, publish, store
from .web import bad, not_found

MAKE_OR_BUY_OPTIONS = (
    "COTS",
    "CNC",
    "Waterjet/Laser",
    "3D Print",
    "Sheet Metal",
    "Composite",
    "PCB Fab",
    "PCBA",
)

ORDER_STATUSES = ("Not Ordered", "Requested", "Ordered", "Shipped", "Received")


def clean_procurement_fields(body: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "make_or_buy" in body:
        v = str(body.get("make_or_buy") or "").strip()
        if v and v not in MAKE_OR_BUY_OPTIONS:
            raise bad(f"make_or_buy must be one of: {', '.join(MAKE_OR_BUY_OPTIONS)}")
        out["make_or_buy"] = v
    if "order_status" in body:
        v = str(body.get("order_status") or "Not Ordered").strip() or "Not Ordered"
        if v not in ORDER_STATUSES:
            raise bad(f"order_status must be one of: {', '.join(ORDER_STATUSES)}")
        out["order_status"] = v
    if "hardware_status" in body:
        v = str(body.get("hardware_status") or "unset").strip().lower()
        if v not in boms.HARDWARE_STATUSES:
            raise bad(f"hardware_status must be one of: {', '.join(boms.HARDWARE_STATUSES)}")
        out["hardware_status"] = v
    for txt, maxl in (
        ("vendor_name", 120),
        ("vendor_sku", 120),
        ("product_url", 500),
        ("currency", 12),
        ("subsystem_budget_code", 64),
    ):
        if txt in body:
            out[txt] = str(body.get(txt) or "").strip()[:maxl]
    for num_col in ("unit_price", "qty_ordered", "qty_received"):
        if num_col in body:
            raw = body.get(num_col)
            if raw in (None, "") and num_col == "unit_price":
                out[num_col] = None
            else:
                try:
                    val = float(raw or 0)
                except (TypeError, ValueError):
                    raise bad(f"{num_col} must be numeric") from None
                if val < 0:
                    raise bad(f"{num_col} cannot be negative")
                out[num_col] = val
    if "lead_time_days" in body:
        raw = body.get("lead_time_days")
        if raw in (None, ""):
            out["lead_time_days"] = None
        else:
            try:
                days = int(raw)
            except (TypeError, ValueError):
                raise bad("lead_time_days must be an integer") from None
            if days < 0:
                raise bad("lead_time_days cannot be negative")
            out["lead_time_days"] = days
    return out


def update_bom_line(user_id: int, line_id: int, body: dict[str, Any]) -> dict:
    ln = db.one("SELECT * FROM bom_lines WHERE id = ?", (line_id,))
    if not ln:
        raise not_found("BOM line not found")
    bom = boms.bom_or_404(ln["bom_id"])
    if bom["state"] == "released":
        raise bad("This BOM is released; revise it before editing procurement metadata.")
    upd = clean_procurement_fields(body)
    if upd:
        db.update("bom_lines", line_id, upd)
        db.update("boms", ln["bom_id"], {"updated_at": db.now()})
        db.audit(user_id, "bom_line_procurement", "bom", ln["bom_id"], f"line {ln['line_no']}")
    return next((r for r in boms.lines(ln["bom_id"]) if r["id"] == line_id), {})


def bom_cost_rollup(bom_id: int) -> dict[str, Any]:
    bom = boms.bom_or_404(bom_id)
    rows = boms.explode(bom_id)
    by_subsystem: dict[str, dict[str, Any]] = {}
    by_process: dict[str, dict[str, Any]] = {}
    by_order_status: dict[str, int] = {s: 0 for s in ORDER_STATUSES}
    total_cost = 0.0
    max_lead = 0
    priced_lines = 0
    currency = "USD"

    for r in rows:
        qty = float(r.get("ext_qty") or r.get("qty") or 0)
        unit = r.get("unit_price")
        ext_cost = round(qty * float(unit), 2) if unit is not None else 0.0
        if unit is not None:
            priced_lines += 1
        total_cost += ext_cost
        if r.get("currency"):
            currency = r["currency"]
        lt = int(r.get("lead_time_days") or 0)
        if lt > max_lead:
            max_lead = lt

        sub_code = (r.get("subsystem_budget_code") or "").strip() or "Unassigned"
        sb = by_subsystem.setdefault(sub_code, {"code": sub_code, "line_count": 0, "total_cost": 0.0, "ordered_qty": 0.0, "received_qty": 0.0})
        sb["line_count"] += 1
        sb["total_cost"] = round(sb["total_cost"] + ext_cost, 2)
        sb["ordered_qty"] = round(sb["ordered_qty"] + float(r.get("qty_ordered") or 0), 2)
        sb["received_qty"] = round(sb["received_qty"] + float(r.get("qty_received") or 0), 2)

        proc = (r.get("make_or_buy") or "").strip() or ("COTS" if r.get("make_buy") == "buy" else "CNC")
        pr = by_process.setdefault(proc, {"process": proc, "line_count": 0, "total_cost": 0.0})
        pr["line_count"] += 1
        pr["total_cost"] = round(pr["total_cost"] + ext_cost, 2)

        st = r.get("order_status") or "Not Ordered"
        by_order_status[st] = by_order_status.get(st, 0) + 1

    return {
        "bom_id": bom["id"],
        "part_number": bom["part_number"],
        "revision": bom["revision"],
        "currency": currency,
        "total_cost": round(total_cost, 2),
        "line_count": len(rows),
        "priced_lines": priced_lines,
        "max_lead_time_days": max_lead,
        "by_subsystem": sorted(by_subsystem.values(), key=lambda x: (-x["total_cost"], x["code"])),
        "by_process": sorted(by_process.values(), key=lambda x: (-x["total_cost"], x["process"])),
        "by_order_status": by_order_status,
    }


def _find_pcb_cpl_csv(bom: dict) -> bytes:
    """Locate CPL CSV from derived artifacts on the item's PCB documents, or emit a clean template header."""
    docs = db.rows(
        "SELECT id, filename, latest_version FROM documents WHERE item_id = ? AND ext = 'kicad_pcb' AND deleted = 0 ORDER BY id DESC",
        (bom["item_id"],),
    )
    if not docs:
        # Also search sibling PCBs in the same folder as the schematic document
        sch = db.one("SELECT folder_id FROM documents WHERE item_id = ? AND deleted = 0 ORDER BY id DESC LIMIT 1", (bom["item_id"],))
        if sch and sch.get("folder_id"):
            docs = db.rows(
                "SELECT id, filename, latest_version FROM documents WHERE folder_id = ? AND ext = 'kicad_pcb' AND deleted = 0 ORDER BY id DESC",
                (sch["folder_id"],),
            )
    for d in docs:
        for art in publish.list_artifacts(d["id"]):
            if art.get("artifact_kind") == "cpl_csv" and store.exists(art["blob_sha"]):
                return store.read_bytes(art["blob_sha"])
        # Build directly from PCB viewer payload if present
        ver = db.one("SELECT viewer_kind, viewer_sha FROM versions WHERE document_id = ? AND version = ?",
                     (d["id"], d["latest_version"]))
        if ver and ver.get("viewer_kind") == "ecad" and ver.get("viewer_sha") and store.exists(ver["viewer_sha"]):
            try:
                vjson = json.loads(store.read_bytes(ver["viewer_sha"]).decode("utf-8"))
                return publish._generate_cpl_csv(vjson)
            except Exception:
                pass
    return b"Designator,Mid X,Mid Y,Layer,Rotation\n"


def export_purchasing(bom_id: int, fmt: str = "mcmaster") -> tuple[bytes, str, str]:
    bom = boms.bom_or_404(bom_id)
    rows = boms.explode(bom_id)
    kind = (fmt or "mcmaster").strip().lower()
    base = f"{bom['part_number']}_rev{bom['revision']}"

    if kind == "mcmaster":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([
            "Part Number", "Vendor", "Vendor SKU", "Description", "Process", "Qty",
            "Unit Price", "Extended Cost", "Currency", "Lead Time (days)",
            "Qty Ordered", "Order Status", "Budget Code", "Product URL",
        ])
        for r in rows:
            qty = float(r.get("ext_qty") or r.get("qty") or 0)
            up = r.get("unit_price")
            ext = round(qty * float(up), 2) if up is not None else ""
            w.writerow([
                r["part_number"], r.get("vendor_name") or "", r.get("vendor_sku") or "",
                r.get("description") or "", r.get("make_or_buy") or r.get("make_buy") or "",
                qty, up if up is not None else "", ext, r.get("currency") or "USD",
                r.get("lead_time_days") if r.get("lead_time_days") is not None else "",
                r.get("qty_ordered") or 0, r.get("order_status") or "Not Ordered",
                r.get("subsystem_budget_code") or "", r.get("product_url") or "",
            ])
        return buf.getvalue().encode("utf-8-sig"), f"{base}_McMaster_Order.csv", "text/csv"

    if kind in ("digikey", "mouser", "digikey_mouser"):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([
            "Part Number (SKU)", "Manufacturer Part Number", "Manufacturer",
            "Customer Reference", "Quantity", "Description", "Value", "Footprint", "Unit Price",
        ])
        for r in rows:
            qty = float(r.get("ext_qty") or r.get("qty") or 0)
            ref = r["part_number"] + (f" ({r['refdes']})" if r.get("refdes") else "")
            w.writerow([
                r.get("vendor_sku") or "",
                r.get("mpn") or r.get("item_mpn") or "",
                r.get("manufacturer") or r.get("item_manufacturer") or r.get("vendor_name") or "",
                ref,
                int(qty) if qty.is_integer() else qty,
                r.get("description") or "",
                r.get("value") or "",
                r.get("footprint") or r.get("item_footprint") or "",
                r.get("unit_price") if r.get("unit_price") is not None else "",
            ])
        return buf.getvalue().encode("utf-8-sig"), f"{base}_DigiKey_Mouser_BOM.csv", "text/csv"

    if kind in ("jlcpcb", "pcbway"):
        bom_buf = io.StringIO()
        w = csv.writer(bom_buf)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for r in rows:
            if r.get("dnp"):
                continue
            comment = r.get("value") or r.get("mpn") or r.get("description") or r["part_number"]
            des = r.get("refdes") or r["part_number"]
            fp = (r.get("footprint") or r.get("item_footprint") or "").split(":")[-1]
            lcsc = r.get("vendor_sku") or r.get("note") or ""
            w.writerow([comment, des, fp, lcsc])
        cpl_bytes = _find_pcb_cpl_csv(bom)
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f"{base}_JLCPCB_BOM.csv", bom_buf.getvalue().encode("utf-8-sig"))
            zf.writestr(f"{base}_JLCPCB_CPL.csv", cpl_bytes)
        return zbuf.getvalue(), f"{base}_JLCPCB_BOM_CPL.zip", "application/zip"

    raise bad("format must be 'mcmaster', 'digikey', or 'jlcpcb'")


def parse_cots_url(url: str) -> dict[str, str]:
    """Infer vendor_name, vendor_sku, and suggested part_number from a supplier URL."""
    raw = str(url or "").strip()
    if not raw:
        return {"vendor_name": "", "vendor_sku": "", "mpn": "", "part_number": ""}
    u = urllib.parse.urlsplit(raw)
    host = (u.netloc or "").lower()
    path = u.path.strip("/")
    segs = [s for s in path.split("/") if s]

    if "mcmaster.com" in host:
        sku = ""
        for seg in reversed(segs):
            if re.match(r"^[0-9]{4,}[A-Za-z0-9]*$", seg):
                sku = seg.upper()
                break
        return {"vendor_name": "McMaster-Carr", "vendor_sku": sku, "mpn": sku,
                "part_number": f"MC-{sku}" if sku else ""}
    if "digikey." in host:
        sku = segs[-1] if segs else ""
        return {"vendor_name": "DigiKey", "vendor_sku": sku, "mpn": segs[-2] if len(segs) >= 2 else sku,
                "part_number": f"DK-{sku[:24].upper()}" if sku else ""}
    if "mouser." in host:
        sku = segs[-1] if segs else ""
        return {"vendor_name": "Mouser", "vendor_sku": sku, "mpn": sku,
                "part_number": f"MS-{sku[:24].upper()}" if sku else ""}
    if "lcsc.com" in host or "jlcpcb.com" in host:
        m = re.search(r"\b(C\d{4,})\b", raw, re.I)
        sku = m.group(1).upper() if m else (segs[-1] if segs else "")
        return {"vendor_name": "LCSC", "vendor_sku": sku, "mpn": "",
                "part_number": f"LCSC-{sku}" if sku else ""}
    if "amazon." in host:
        m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", path, re.I)
        sku = m.group(1).upper() if m else ""
        return {"vendor_name": "Amazon", "vendor_sku": sku, "mpn": sku,
                "part_number": f"AMZ-{sku}" if sku else ""}

    vendor = host.removeprefix("www.").split(":")[0]
    return {"vendor_name": vendor, "vendor_sku": segs[-1] if segs else "", "mpn": "", "part_number": ""}


def quick_add_cots(user_id: int, bom_id: int, body: dict[str, Any]) -> dict[str, Any]:
    """Quick-Add a lightweight COTS part by pasting a supplier URL or MPN and append to an eBOM."""
    bom = boms.bom_or_404(bom_id)
    if bom["state"] == "released":
        raise bad("This BOM is released; revise it before adding parts.")

    url = str(body.get("url") or body.get("product_url") or "").strip()
    parsed = parse_cots_url(url)
    vendor = str(body.get("vendor_name") or parsed["vendor_name"] or "COTS").strip()[:120]
    sku = str(body.get("vendor_sku") or parsed["vendor_sku"] or "").strip()[:120]
    mpn = str(body.get("mpn") or parsed["mpn"] or sku).strip()[:120]
    raw_pn = str(body.get("part_number") or parsed["part_number"] or mpn or sku).strip()
    if not raw_pn:
        raise bad("Enter a Part URL, MPN, Vendor SKU, or Part Number.")
    pn = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_pn.upper()).strip("-")[:48]
    desc = str(body.get("description") or (f"{vendor} {mpn or sku}".strip()) or pn).strip()[:200]
    try:
        qty = float(body.get("qty") or 1)
    except (TypeError, ValueError):
        raise bad("Quantity must be a number.") from None
    if qty <= 0:
        raise bad("Quantity must be above zero.")
    unit_price = None
    if body.get("unit_price") not in (None, ""):
        try:
            unit_price = float(body["unit_price"])
        except (TypeError, ValueError):
            raise bad("Unit price must be numeric.") from None
    budget = str(body.get("subsystem_budget_code") or "").strip()[:64]

    item_id = boms.ensure_item(
        pn, desc, user_id, uom="Nos", material="", make_buy="buy",
        mpn=mpn, manufacturer=vendor, footprint="",
    )
    if item_id == bom["item_id"]:
        raise bad(f"{bom['part_number']} cannot contain itself.")

    # Persist lightweight COTS procurement defaults on the item if blank
    it_upd: dict[str, Any] = {"make_or_buy": "COTS", "updated_at": db.now()}
    if vendor:
        it_upd["vendor_name"] = vendor
    if sku:
        it_upd["vendor_sku"] = sku
    if url:
        it_upd["product_url"] = url[:500]
    if unit_price is not None:
        it_upd["unit_price"] = unit_price
    if budget:
        it_upd["subsystem_budget_code"] = budget
    db.update("items", item_id, it_upd)

    max_no = db.scalar("SELECT IFNULL(MAX(line_no), 0) FROM bom_lines WHERE bom_id = ?", (bom_id,)) or 0
    line_no = int(max_no) + 1
    lid = db.insert("bom_lines", {
        "bom_id": bom_id,
        "line_no": line_no,
        "child_item_id": item_id,
        "qty": qty,
        "uom": "Nos",
        "find_number": str(line_no),
        "note": "",
        "mpn": mpn,
        "manufacturer": vendor,
        "make_or_buy": "COTS",
        "vendor_name": vendor,
        "vendor_sku": sku,
        "product_url": url[:500],
        "unit_price": unit_price,
        "currency": "USD",
        "order_status": "Not Ordered",
        "subsystem_budget_code": budget,
    })
    db.update("boms", bom_id, {"updated_at": db.now()})
    db.audit(user_id, "bom_quick_cots", "bom", bom_id, f"{pn} ({vendor} {sku})")
    return next((r for r in boms.lines(bom_id) if r["id"] == lid), {"id": lid})
