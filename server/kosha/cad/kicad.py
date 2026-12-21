# SPDX-License-Identifier: AGPL-3.0-or-later
"""Native KiCad (.kicad_pro, .kicad_sch, .kicad_pcb, .kicad_sym, .kicad_mod) & Gerber ZIP parser."""
from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Any

KICAD_EXTS = {"kicad_pro", "kicad_sch", "kicad_pcb", "kicad_sym", "kicad_mod"}
GERBER_EXTS = {"gbr", "gtl", "gbl", "gto", "gbo", "gts", "gbs", "gtp", "gbp", "gm1", "gm2", "gko", "drl", "xln"}


def _natural_ref_key(ref: str) -> tuple[str, int, str]:
    m = re.match(r"^([A-Za-z_]+)(\d+)(.*)$", (ref or "").strip())
    if m:
        return (m.group(1).upper(), int(m.group(2)), m.group(3))
    return ((ref or "").upper(), 0, "")


def parse_sexpr(text: str) -> list[Any]:
    """Iterative S-expression parser for KiCad 6/7/8 files (safe for arbitrary nesting depth)."""
    stack: list[list[Any]] = [[]]
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c == "(":
            new: list[Any] = []
            stack[-1].append(new)
            stack.append(new)
            i += 1
        elif c == ")":
            if len(stack) > 1:
                stack.pop()
            i += 1
        elif c == '"':
            i += 1
            buf: list[str] = []
            while i < n:
                ch = text[i]
                if ch == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    buf.append("\n" if nxt == "n" else "\t" if nxt == "t" else nxt)
                    i += 2
                elif ch == '"':
                    i += 1
                    break
                else:
                    buf.append(ch)
                    i += 1
            stack[-1].append("".join(buf))
        elif c == ";":
            while i < n and text[i] != "\n":
                i += 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in "()\"":
                j += 1
            tok = text[i:j]
            try:
                if "." in tok or "e" in tok or "E" in tok:
                    val: Any = float(tok)
                else:
                    val = int(tok)
            except ValueError:
                val = tok
            stack[-1].append(val)
            i = j
    return stack[0]


def _tag(node: Any) -> str:
    return str(node[0]) if isinstance(node, list) and node and isinstance(node[0], str) else ""


def _children(node: Any, name: str) -> list[list[Any]]:
    return [c for c in node[1:] if isinstance(c, list) and _tag(c) == name] if isinstance(node, list) else []


def _first(node: Any, name: str) -> list[Any] | None:
    for c in node[1:] if isinstance(node, list) else ():
        if isinstance(c, list) and _tag(c) == name:
            return c
    return None


def _props_map(node: list[Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in _children(node, "property"):
        if len(p) >= 3:
            out[str(p[1])] = str(p[2])
    return out


def _xy(node: list[Any] | None) -> tuple[float, float, float]:
    if not node or len(node) < 3:
        return (0.0, 0.0, 0.0)
    try:
        x = float(node[1])
        y = float(node[2])
        ang = float(node[3]) if len(node) > 3 and isinstance(node[3], (int, float)) else 0.0
        return (x, y, ang)
    except (TypeError, ValueError):
        return (0.0, 0.0, 0.0)


def _norm_layer(layer: str) -> str:
    mapping = {
        "F.Silkscreen": "F.SilkS",
        "B.Silkscreen": "B.SilkS",
        "F.Courtyard": "F.CrtYd",
        "B.Courtyard": "B.CrtYd",
        "F.Fab": "F.Fab",
        "B.Fab": "B.Fab",
    }
    return mapping.get(layer, layer)


def aggregate_ecad_bom(components: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate non-DNP components by (MPN, Value, Footprint) into eBOM rows with Qty + sorted RefDes."""
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for c in components:
        if c.get("dnp"):
            continue
        ref = str(c.get("refdes") or "").strip()
        if not ref or ref.startswith("#"):
            continue
        mpn = str(c.get("mpn") or "").strip()
        val = str(c.get("value") or "").strip()
        fp = str(c.get("footprint") or "").strip()
        mfg = str(c.get("manufacturer") or "").strip()
        sku = str(c.get("vendor_sku") or "").strip()
        key = (mpn.upper(), val, fp)
        if key not in grouped:
            pn = mpn or re.sub(r"[^A-Z0-9._-]+", "-", f"ECAD-{val}-{fp.split(':')[-1]}".upper()).strip("-")[:48]
            desc = " ".join(x for x in (val, fp.split(":")[-1] if fp else "") if x) or pn
            grouped[key] = {
                "part_number": pn,
                "description": desc[:160],
                "mpn": mpn,
                "manufacturer": mfg,
                "vendor_sku": sku,
                "value": val,
                "footprint": fp,
                "qty": 0,
                "refs": [],
            }
        b = grouped[key]
        b["qty"] += 1
        b["refs"].append(ref)
        if not b["manufacturer"] and mfg:
            b["manufacturer"] = mfg
        if not b["vendor_sku"] and sku:
            b["vendor_sku"] = sku

    rows: list[dict[str, Any]] = []
    for b in grouped.values():
        refs = sorted(b.pop("refs"), key=_natural_ref_key)
        b["refdes"] = ", ".join(refs)
        rows.append(b)
    rows.sort(key=lambda r: _natural_ref_key(r["refdes"].split(",")[0]))
    return rows


def _svg_header(x0: float, y0: float, w: float, h: float) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0:.2f} {y0:.2f} {w:.2f} {h:.2f}" '
            f'width="420" height="300" style="background:#14171c">')


def parse_kicad_pro(filename: str, data: bytes) -> dict[str, Any]:
    try:
        proj = json.loads(data.decode("utf-8", errors="replace"))
    except ValueError:
        proj = {}
    meta_block = proj.get("meta") if isinstance(proj.get("meta"), dict) else {}
    board = proj.get("board") if isinstance(proj.get("board"), dict) else {}
    sheets = proj.get("sheets") if isinstance(proj.get("sheets"), list) else []
    libs = proj.get("libraries") if isinstance(proj.get("libraries"), dict) else {}
    netclasses = ((proj.get("net_settings") or {}).get("classes") or []) if isinstance(proj.get("net_settings"), dict) else []
    viewer = {
        "type": "ecad",
        "kind": "project",
        "title": filename,
        "sheets": sheets,
        "netclasses": [c.get("name") for c in netclasses if isinstance(c, dict) and c.get("name")],
        "libraries": libs,
    }
    svg = (
        f'{_svg_header(0, 0, 420, 300)}'
        f'<rect x="18" y="18" width="384" height="264" rx="10" fill="#1b212a" stroke="#3b4758"/>'
        f'<text x="36" y="64" fill="#ef5a28" font-family="sans-serif" font-size="20" font-weight="700">KiCad Project</text>'
        f'<text x="36" y="98" fill="#e6edf3" font-family="monospace" font-size="14">{filename[:40]}</text>'
        f'<text x="36" y="138" fill="#9da7b3" font-family="sans-serif" font-size="13">Sheets: {len(sheets)} · Netclasses: {len(netclasses)}</text>'
        f'</svg>'
    ).encode("utf-8")
    return {
        "preview": ("svg", svg),
        "viewer": ("ecad", json.dumps(viewer).encode("utf-8")),
        "meta": {
            "ecad_kind": "kicad_project",
            "kicad_version": meta_block.get("version"),
            "sheets": [s[1] for s in sheets if isinstance(s, list) and len(s) >= 2],
            "board_layers": (board.get("design_settings") or {}).get("defaults", {}),
        },
    }


def parse_kicad_sch(filename: str, data: bytes) -> dict[str, Any]:
    text = data.decode("utf-8", errors="replace")
    roots = parse_sexpr(text)
    doc_node = next((r for r in roots if isinstance(r, list) and _tag(r) == "kicad_sch"), None)
    if doc_node is None:
        doc_node = roots[0] if roots and isinstance(roots[0], list) else []

    tb = _first(doc_node, "title_block")
    title = filename
    if tb:
        t = _first(tb, "title")
        if t and len(t) >= 2:
            title = str(t[1])

    # Symbol library references
    lib_refs: list[str] = []
    lib_sym = _first(doc_node, "lib_symbols")
    if lib_sym:
        for sym in _children(lib_sym, "symbol"):
            if len(sym) >= 2:
                lib_refs.append(str(sym[1]))

    # Hierarchical sub-sheets -> file_references (ecad_sheet)
    sheets_out: list[dict[str, Any]] = []
    references: list[dict[str, Any]] = []
    for sh in _children(doc_node, "sheet"):
        props = _props_map(sh)
        x, y, _ = _xy(_first(sh, "at"))
        sz = _first(sh, "size")
        w = float(sz[1]) if sz and len(sz) >= 3 and isinstance(sz[1], (int, float)) else 40.0
        h = float(sz[2]) if sz and len(sz) >= 3 and isinstance(sz[2], (int, float)) else 25.0
        sf = props.get("Sheetfile") or props.get("Sheet file") or ""
        sn = props.get("Sheetname") or props.get("Sheet name") or sf
        sheets_out.append({"name": sn, "file": sf, "x": x, "y": y, "w": w, "h": h})
        if sf:
            references.append({"filename": sf, "ref_type": "ecad_sheet", "sheet_name": sn})

    # Wires
    wires: list[list[float]] = []
    for wr in _children(doc_node, "wire"):
        pts = _first(wr, "pts")
        xys = _children(pts, "xy") if pts else []
        if len(xys) >= 2:
            x1, y1, _ = _xy(xys[0])
            x2, y2, _ = _xy(xys[1])
            wires.append([x1, y1, x2, y2])

    # Placed schematic components
    components: list[dict[str, Any]] = []
    for sym in _children(doc_node, "symbol"):
        lib_n = _first(sym, "lib_id")
        lib_id = str(lib_n[1]) if lib_n and len(lib_n) >= 2 else ""
        if lib_id and lib_id not in lib_refs:
            lib_refs.append(lib_id)
        x, y, rot = _xy(_first(sym, "at"))
        props = _props_map(sym)
        refdes = props.get("Reference") or ""
        val = props.get("Value") or ""
        fp = props.get("Footprint") or ""
        mpn = (props.get("MPN") or props.get("Manufacturer_Part_Number")
               or props.get("Mfr_Part_Number") or props.get("PartNumber") or "")
        mfg = props.get("Manufacturer") or props.get("Mfr") or ""
        sku = props.get("LCSC") or props.get("DigiKey") or props.get("Mouser") or props.get("SKU") or ""
        dnp_node = _first(sym, "dnp")
        dnp = bool((dnp_node and len(dnp_node) >= 2 and str(dnp_node[1]).lower() in ("yes", "true", "1"))
                   or str(props.get("DNP") or "").strip().lower() in ("yes", "true", "1"))
        if not refdes or refdes.startswith("#"):
            continue
        components.append({
            "refdes": refdes, "value": val, "footprint": fp, "mpn": mpn,
            "manufacturer": mfg, "vendor_sku": sku, "dnp": dnp, "lib_id": lib_id,
            "x": x, "y": y, "rot": rot,
        })

    ebom = aggregate_ecad_bom(components)

    # Compute schematic bounding box
    xs = [c["x"] for c in components] + [s["x"] for s in sheets_out] + [s["x"] + s["w"] for s in sheets_out]
    ys = [c["y"] for c in components] + [s["y"] for s in sheets_out] + [s["y"] + s["h"] for s in sheets_out]
    for w in wires:
        xs.extend([w[0], w[2]])
        ys.extend([w[1], w[3]])
    if xs and ys:
        bx0, bx1 = min(xs) - 10, max(xs) + 10
        by0, by1 = min(ys) - 10, max(ys) + 10
    else:
        bx0, by0, bx1, by1 = 0.0, 0.0, 210.0, 148.0
    bw, bh = max(20.0, bx1 - bx0), max(20.0, by1 - by0)

    # SVG preview
    svg_els = [_svg_header(bx0, by0, bw, bh)]
    for w in wires[:600]:
        svg_els.append(f'<line x1="{w[0]:.2f}" y1="{w[1]:.2f}" x2="{w[2]:.2f}" y2="{w[3]:.2f}" stroke="#4fb370" stroke-width="0.6"/>')
    for s in sheets_out[:100]:
        svg_els.append(f'<rect x="{s["x"]:.2f}" y="{s["y"]:.2f}" width="{s["w"]:.2f}" height="{s["h"]:.2f}" fill="#1f3142" stroke="#539bf5" stroke-width="0.8"/>')
    for c in components[:400]:
        col = "#7d8590" if c["dnp"] else "#ef5a28"
        svg_els.append(f'<rect x="{c["x"] - 3:.2f}" y="{c["y"] - 2:.2f}" width="6" height="4" fill="none" stroke="{col}" stroke-width="0.7"/>')
    if not wires and not components and not sheets_out:
        svg_els.append(f'<text x="{bx0 + 14:.1f}" y="{by0 + 28:.1f}" fill="#e6edf3" font-size="8" font-family="sans-serif">{filename}</text>')
    svg_els.append("</svg>")

    viewer = {
        "type": "ecad",
        "kind": "schematic",
        "title": title,
        "bbox": [round(bx0, 2), round(by0, 2), round(bw, 2), round(bh, 2)],
        "layers": ["Wires", "Symbols", "Sheets"],
        "wires": wires,
        "sheets": sheets_out,
        "components": components,
        "libraries": lib_refs,
    }
    return {
        "preview": ("svg", "".join(svg_els).encode("utf-8")),
        "viewer": ("ecad", json.dumps(viewer).encode("utf-8")),
        "meta": {
            "ecad_kind": "kicad_schematic",
            "title": title,
            "sheets": [s["file"] for s in sheets_out if s["file"]],
            "libraries": lib_refs[:100],
            "component_count": len(components),
            "ebom": ebom,
            "references": references,
        },
    }


def parse_kicad_pcb(filename: str, data: bytes) -> dict[str, Any]:
    text = data.decode("utf-8", errors="replace")
    roots = parse_sexpr(text)
    pcb = next((r for r in roots if isinstance(r, list) and _tag(r) == "kicad_pcb"), None)
    if pcb is None:
        pcb = roots[0] if roots and isinstance(roots[0], list) else []

    # Layers
    layer_list: list[str] = []
    copper_layers: list[str] = []
    lnode = _first(pcb, "layers")
    if lnode:
        for entry in lnode[1:]:
            if isinstance(entry, list) and len(entry) >= 3:
                lname = _norm_layer(str(entry[1]))
                ltype = str(entry[2]).lower()
                layer_list.append(lname)
                if ltype in ("signal", "power", "mixed") or lname.endswith(".Cu"):
                    copper_layers.append(lname)

    nets = [n for n in _children(pcb, "net") if len(n) >= 3 and str(n[2]).strip()]
    net_names = {int(n[1]): str(n[2]) for n in nets if isinstance(n[1], int)}

    ts_node = _first(pcb, "tstamp") or _first(pcb, "uuid")
    tb = _first(pcb, "title_block")
    board_date = ""
    if tb:
        d = _first(tb, "date")
        if d and len(d) >= 2:
            board_date = str(d[1])
    timestamp = board_date or (str(ts_node[1]) if ts_node and len(ts_node) >= 2 else "")

    primitives: list[dict[str, Any]] = []
    edge_xs: list[float] = []
    edge_ys: list[float] = []

    def add_prim(layer: str, kind: str, **kw: Any) -> None:
        nl = _norm_layer(layer)
        primitives.append({"layer": nl, "kind": kind, **kw})
        if nl == "Edge.Cuts":
            for xk in ("x1", "x2", "cx", "x"):
                if xk in kw:
                    edge_xs.append(float(kw[xk]))
            for yk in ("y1", "y2", "cy", "y"):
                if yk in kw:
                    edge_ys.append(float(kw[yk]))

    for gl in _children(pcb, "gr_line"):
        st = _xy(_first(gl, "start"))
        en = _xy(_first(gl, "end"))
        ly = _first(gl, "layer")
        add_prim(str(ly[1]) if ly and len(ly) >= 2 else "Edge.Cuts", "line", x1=st[0], y1=st[1], x2=en[0], y2=en[1])

    for gr in _children(pcb, "gr_rect"):
        st = _xy(_first(gr, "start"))
        en = _xy(_first(gr, "end"))
        ly = _first(gr, "layer")
        x1, y1 = min(st[0], en[0]), min(st[1], en[1])
        x2, y2 = max(st[0], en[0]), max(st[1], en[1])
        add_prim(str(ly[1]) if ly and len(ly) >= 2 else "Edge.Cuts", "rect", x1=x1, y1=y1, x2=x2, y2=y2)

    for gc in _children(pcb, "gr_circle"):
        c = _xy(_first(gc, "center"))
        en = _xy(_first(gc, "end"))
        r = ((en[0] - c[0]) ** 2 + (en[1] - c[1]) ** 2) ** 0.5
        ly = _first(gc, "layer")
        add_prim(str(ly[1]) if ly and len(ly) >= 2 else "Edge.Cuts", "circle", cx=c[0], cy=c[1], r=r)

    # Tracks & Vias
    segments: list[dict[str, Any]] = []
    for seg in _children(pcb, "segment"):
        st = _xy(_first(seg, "start"))
        en = _xy(_first(seg, "end"))
        wn = _first(seg, "width")
        ly = _first(seg, "layer")
        nn = _first(seg, "net")
        net_id = int(nn[1]) if nn and len(nn) >= 2 and isinstance(nn[1], int) else 0
        segments.append({
            "x1": st[0], "y1": st[1], "x2": en[0], "y2": en[1],
            "w": float(wn[1]) if wn and len(wn) >= 2 and isinstance(wn[1], (int, float)) else 0.25,
            "layer": _norm_layer(str(ly[1]) if ly and len(ly) >= 2 else "F.Cu"),
            "net": net_names.get(net_id, ""),
        })

    drills: list[dict[str, Any]] = []
    for via in _children(pcb, "via"):
        at = _xy(_first(via, "at"))
        dn = _first(via, "drill")
        sn = _first(via, "size")
        drills.append({
            "x": at[0], "y": at[1],
            "drill": float(dn[1]) if dn and len(dn) >= 2 and isinstance(dn[1], (int, float)) else 0.3,
            "size": float(sn[1]) if sn and len(sn) >= 2 and isinstance(sn[1], (int, float)) else 0.6,
        })

    # Footprints & Pads
    footprints: list[dict[str, Any]] = []
    pads: list[dict[str, Any]] = []
    for fp_tag in ("footprint", "module"):
        for fp in _children(pcb, fp_tag):
            fp_name = str(fp[1]) if len(fp) >= 2 else ""
            fx, fy, fang = _xy(_first(fp, "at"))
            ly = _first(fp, "layer")
            flayer = _norm_layer(str(ly[1]) if ly and len(ly) >= 2 else "F.Cu")
            props = _props_map(fp)
            refdes = props.get("Reference") or ""
            val = props.get("Value") or ""
            if not refdes or not val:
                for ft in _children(fp, "fp_text"):
                    if len(ft) >= 3:
                        if str(ft[1]) == "reference" and not refdes:
                            refdes = str(ft[2])
                        elif str(ft[1]) == "value" and not val:
                            val = str(ft[2])
            footprints.append({"refdes": refdes, "value": val, "footprint": fp_name,
                               "layer": flayer, "x": fx, "y": fy, "rot": fang})
            for pad in _children(fp, "pad"):
                px, py, _ = _xy(_first(pad, "at"))
                sz = _first(pad, "size")
                pw = float(sz[1]) if sz and len(sz) >= 3 and isinstance(sz[1], (int, float)) else 0.8
                ph = float(sz[2]) if sz and len(sz) >= 3 and isinstance(sz[2], (int, float)) else 0.8
                ply = _first(pad, "layers")
                pad_layer = _norm_layer(str(ply[1])) if ply and len(ply) >= 2 else flayer
                if pad_layer == "*.Cu":
                    pad_layer = "F.Cu"
                pads.append({"x": fx + px, "y": fy + py, "w": pw, "h": ph, "layer": pad_layer, "refdes": refdes})

    all_xs = edge_xs or ([s["x1"] for s in segments] + [s["x2"] for s in segments] + [p["x"] for p in pads] + [f["x"] for f in footprints])
    all_ys = edge_ys or ([s["y1"] for s in segments] + [s["y2"] for s in segments] + [p["y"] for p in pads] + [f["y"] for f in footprints])
    if all_xs and all_ys:
        minx, maxx = min(all_xs), max(all_xs)
        miny, maxy = min(all_ys), max(all_ys)
    else:
        minx, miny, maxx, maxy = 0.0, 0.0, 100.0, 60.0

    width_mm = round(max(1.0, maxx - minx), 2)
    height_mm = round(max(1.0, maxy - miny), 2)
    pad_m = 4.0
    vx0, vy0 = minx - pad_m, miny - pad_m
    vw, vh = max(12.0, (maxx - minx) + pad_m * 2), max(12.0, (maxy - miny) + pad_m * 2)

    svg_els = [_svg_header(vx0, vy0, vw, vh)]
    for pr in primitives[:600]:
        col = "#e2b93b" if pr["layer"] == "Edge.Cuts" else "#8b949e"
        if pr["kind"] == "line":
            svg_els.append(f'<line x1="{pr["x1"]:.2f}" y1="{pr["y1"]:.2f}" x2="{pr["x2"]:.2f}" y2="{pr["y2"]:.2f}" stroke="{col}" stroke-width="0.4"/>')
        elif pr["kind"] == "rect":
            svg_els.append(f'<rect x="{pr["x1"]:.2f}" y="{pr["y1"]:.2f}" width="{pr["x2"] - pr["x1"]:.2f}" height="{pr["y2"] - pr["y1"]:.2f}" fill="none" stroke="{col}" stroke-width="0.4"/>')
    for sg in segments[:1200]:
        col = "#cf4336" if sg["layer"].startswith("F") else "#3578e5"
        svg_els.append(f'<line x1="{sg["x1"]:.2f}" y1="{sg["y1"]:.2f}" x2="{sg["x2"]:.2f}" y2="{sg["y2"]:.2f}" stroke="{col}" stroke-width="{max(0.25, sg["w"]):.2f}" stroke-linecap="round"/>')
    for pd in pads[:1200]:
        col = "#cf4336" if pd["layer"].startswith("F") else "#3578e5"
        svg_els.append(f'<rect x="{pd["x"] - pd["w"] / 2:.2f}" y="{pd["y"] - pd["h"] / 2:.2f}" width="{pd["w"]:.2f}" height="{pd["h"]:.2f}" fill="{col}" opacity="0.85"/>')
    if not primitives and not segments and not pads:
        svg_els.append(f'<rect x="{minx:.1f}" y="{miny:.1f}" width="{width_mm:.1f}" height="{height_mm:.1f}" fill="#1a3b2e" stroke="#e2b93b" stroke-width="0.8"/>')
    svg_els.append("</svg>")

    active_layers = [l for l in ("F.Cu", "B.Cu", "F.SilkS", "B.SilkS", "Edge.Cuts", "F.Mask", "B.Mask")
                     if l in layer_list or any(s["layer"] == l for s in segments) or any(p["layer"] == l for p in primitives) or l in ("F.Cu", "B.Cu", "Edge.Cuts")]
    if drills:
        active_layers.append("Drills")

    stem = filename[:-len(".kicad_pcb")] if filename.lower().endswith(".kicad_pcb") else filename
    references = [{"filename": f"{stem}.kicad_sch", "ref_type": "ecad_pcb_link"}]
    viewer = {
        "type": "ecad",
        "kind": "pcb",
        "title": filename,
        "bbox": [round(vx0, 2), round(vy0, 2), round(vw, 2), round(vh, 2)],
        "width_mm": width_mm,
        "height_mm": height_mm,
        "layers": active_layers,
        "primitives": primitives,
        "segments": segments,
        "pads": pads,
        "drills": drills,
        "components": footprints,
        "net_count": len(nets),
    }
    return {
        "preview": ("svg", "".join(svg_els).encode("utf-8")),
        "viewer": ("ecad", json.dumps(viewer).encode("utf-8")),
        "meta": {
            "ecad_kind": "kicad_pcb",
            "width_mm": width_mm,
            "height_mm": height_mm,
            "layer_count": len(copper_layers) or 2,
            "layers": layer_list[:32],
            "net_count": len(nets),
            "timestamp": timestamp,
            "component_count": len(footprints),
            "references": references,
        },
    }


def parse_kicad_lib_item(filename: str, ext: str, data: bytes) -> dict[str, Any]:
    text = data.decode("utf-8", errors="replace")
    roots = parse_sexpr(text)
    items: list[str] = []
    models: list[str] = []
    for r in roots:
        if not isinstance(r, list):
            continue
        t = _tag(r)
        if t == "kicad_symbol_lib":
            items.extend(str(s[1]) for s in _children(r, "symbol") if len(s) >= 2)
        elif t in ("footprint", "module"):
            if len(r) >= 2:
                items.append(str(r[1]))
            for m in _children(r, "model"):
                if len(m) >= 2:
                    models.append(str(m[1]))
    viewer = {"type": "ecad", "kind": ext, "title": filename, "symbols_or_footprints": items, "models_3d": models}
    svg = (
        f'{_svg_header(0, 0, 420, 300)}'
        f'<rect x="18" y="18" width="384" height="264" rx="10" fill="#1b212a" stroke="#3b4758"/>'
        f'<text x="36" y="64" fill="#539bf5" font-family="sans-serif" font-size="18" font-weight="700">KiCad {ext}</text>'
        f'<text x="36" y="96" fill="#e6edf3" font-family="monospace" font-size="13">{filename[:42]}</text>'
        f'<text x="36" y="132" fill="#9da7b3" font-family="sans-serif" font-size="12">Entries: {len(items)} · 3D packages: {len(models)}</text>'
        f'</svg>'
    ).encode("utf-8")
    return {
        "preview": ("svg", svg),
        "viewer": ("ecad", json.dumps(viewer).encode("utf-8")),
        "meta": {"ecad_kind": ext, "entries": items[:200], "models_3d": models[:50]},
    }


def _gerber_layer(name: str) -> str:
    low = name.lower()
    if low.endswith((".gtl", "f_cu.gbr", "f.cu.gbr", "top.gbr")):
        return "F.Cu"
    if low.endswith((".gbl", "b_cu.gbr", "b.cu.gbr", "bot.gbr")):
        return "B.Cu"
    if low.endswith((".gto", "f_silkscreen.gbr", "f_silks.gbr")):
        return "F.SilkS"
    if low.endswith((".gbo", "b_silkscreen.gbr", "b_silks.gbr")):
        return "B.SilkS"
    if low.endswith((".gts", "f_mask.gbr")):
        return "F.Mask"
    if low.endswith((".gbs", "b_mask.gbr")):
        return "B.Mask"
    if low.endswith((".gm1", ".gko", "edge_cuts.gbr", "outline.gbr")):
        return "Edge.Cuts"
    if low.endswith((".drl", ".xln")):
        return "Drills"
    return name.rsplit("/", 1)[-1][:24]


def is_gerber_zip(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                ext = info.filename.rsplit(".", 1)[-1].lower() if "." in info.filename else ""
                if ext in GERBER_EXTS:
                    return True
    except Exception:
        return False
    return False


def parse_gerber_zip(filename: str, data: bytes) -> dict[str, Any]:
    segments: list[dict[str, Any]] = []
    drills: list[dict[str, Any]] = []
    layers: list[str] = []
    xs: list[float] = []
    ys: list[float] = []

    coord_rx = re.compile(r"(?:X(-?\d+))?(?:Y(-?\d+))?(?:D0?([123]))?")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            ext = info.filename.rsplit(".", 1)[-1].lower() if "." in info.filename else ""
            if ext not in GERBER_EXTS:
                continue
            lname = _gerber_layer(info.filename)
            if lname not in layers:
                layers.append(lname)
            raw = zf.read(info)[:4 * 1024 * 1024].decode("latin-1", errors="replace")
            scale = 1e-4  # standard KiCad 4.6 mm format (2.54x / inch handled loosely cleanly)
            if "%MOIN" in raw:
                scale = 25.4 / 10000.0
            mfmt = re.search(r"%FS[LT][AI]X(\d)(\d)Y\d\d", raw)
            if mfmt:
                dec = int(mfmt.group(2))
                scale = (25.4 if "%MOIN" in raw else 1.0) / (10 ** dec)
            cx, cy = 0.0, 0.0
            for line in raw.splitlines():
                line = line.strip()
                if not line or line.startswith(("%", "G04")):
                    continue
                if lname == "Drills" and line.startswith(("X", "Y")):
                    mx = re.search(r"X(-?\d+(?:\.\d+)?)", line)
                    my = re.search(r"Y(-?\d+(?:\.\d+)?)", line)
                    if mx and my:
                        dx = float(mx.group(1)) * (1.0 if "." in mx.group(1) else 0.001)
                        dy = float(my.group(1)) * (1.0 if "." in my.group(1) else 0.001)
                        drills.append({"x": dx, "y": dy, "drill": 0.4, "size": 0.7})
                        xs.append(dx)
                        ys.append(dy)
                    continue
                m = coord_rx.match(line)
                if m and (m.group(1) or m.group(2)):
                    nx = int(m.group(1)) * scale if m.group(1) else cx
                    ny = int(m.group(2)) * scale if m.group(2) else cy
                    dcode = m.group(3)
                    if dcode == "1":
                        segments.append({"x1": cx, "y1": cy, "x2": nx, "y2": ny, "w": 0.3, "layer": lname})
                        xs.extend([cx, nx])
                        ys.extend([cy, ny])
                    elif dcode == "3":
                        drills.append({"x": nx, "y": ny, "drill": 0.4, "size": 0.8})
                        xs.append(nx)
                        ys.append(ny)
                    cx, cy = nx, ny

    minx, maxx = (min(xs), max(xs)) if xs else (0.0, 100.0)
    miny, maxy = (min(ys), max(ys)) if ys else (0.0, 60.0)
    vw, vh = max(12.0, (maxx - minx) + 8.0), max(12.0, (maxy - miny) + 8.0)
    svg_els = [_svg_header(minx - 4.0, miny - 4.0, vw, vh)]
    for sg in segments[:1200]:
        col = "#e2b93b" if sg["layer"] == "Edge.Cuts" else ("#cf4336" if sg["layer"].startswith("F") else "#3578e5")
        svg_els.append(f'<line x1="{sg["x1"]:.2f}" y1="{sg["y1"]:.2f}" x2="{sg["x2"]:.2f}" y2="{sg["y2"]:.2f}" stroke="{col}" stroke-width="0.35"/>')
    for dr in drills[:400]:
        svg_els.append(f'<circle cx="{dr["x"]:.2f}" cy="{dr["y"]:.2f}" r="0.45" fill="#e6edf3"/>')
    svg_els.append("</svg>")

    viewer = {
        "type": "ecad",
        "kind": "gerber",
        "title": filename,
        "bbox": [round(minx - 4.0, 2), round(miny - 4.0, 2), round(vw, 2), round(vh, 2)],
        "layers": layers,
        "segments": segments,
        "drills": drills,
        "primitives": [],
        "pads": [],
        "components": [],
    }
    return {
        "preview": ("svg", "".join(svg_els).encode("utf-8")),
        "viewer": ("ecad", json.dumps(viewer).encode("utf-8")),
        "meta": {"ecad_kind": "gerber_zip", "layers": layers, "segment_count": len(segments), "drill_count": len(drills)},
    }


def process_ecad(filename: str, ext: str, data: bytes) -> dict[str, Any] | None:
    if ext == "kicad_pro":
        return parse_kicad_pro(filename, data)
    if ext == "kicad_sch":
        return parse_kicad_sch(filename, data)
    if ext == "kicad_pcb":
        return parse_kicad_pcb(filename, data)
    if ext in ("kicad_sym", "kicad_mod"):
        return parse_kicad_lib_item(filename, ext, data)
    if ext == "zip" and is_gerber_zip(data):
        return parse_gerber_zip(filename, data)
    return None
