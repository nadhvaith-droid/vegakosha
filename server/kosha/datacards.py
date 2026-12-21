# SPDX-License-Identifier: AGPL-3.0-or-later
"""Admin-defined JSON-schema Data Cards per file category (MCAD, Drawing, PCB, Spec Doc)."""
from __future__ import annotations

import json
from typing import Any

from . import db, lifecycle
from .web import bad

CATEGORIES = ("mcad", "drawing", "pcb", "spec")

DEFAULT_SCHEMAS: dict[str, dict[str, Any]] = {
    "mcad": {
        "title": "MCAD Part / Assembly Data Card",
        "schema": {
            "type": "object",
            "required": [],
            "properties": {
                "finish": {"type": "string", "title": "Surface finish", "enum": ["Raw", "Anodize Black", "Powder Coat", "Zinc Plate", "Passivated", "Other"]},
                "mfg_process": {"type": "string", "title": "Primary process", "enum": ["CNC", "Waterjet/Laser", "3D Print", "Sheet Metal", "Composite", "COTS"]},
                "mass_g": {"type": "number", "title": "Target mass (g)"},
                "tolerance_spec": {"type": "string", "title": "Tolerance standard", "default": "ISO 2768-m"},
            },
        },
    },
    "drawing": {
        "title": "Engineering Drawing Data Card",
        "schema": {
            "type": "object",
            "required": [],
            "properties": {
                "sheet_size": {"type": "string", "title": "Sheet size", "enum": ["A4", "A3", "A2", "A1", "Letter", "Tabloid"]},
                "scale": {"type": "string", "title": "Primary scale", "default": "1:1"},
                "general_tolerance": {"type": "string", "title": "General tolerance", "default": "ISO 2768-mK"},
                "gdt_checked": {"type": "boolean", "title": "GD&T & datums verified"},
            },
        },
    },
    "pcb": {
        "title": "ECAD / PCB Data Card",
        "schema": {
            "type": "object",
            "required": [],
            "properties": {
                "layer_count": {"type": "integer", "title": "Copper layers", "default": 4},
                "board_thickness_mm": {"type": "number", "title": "Board thickness (mm)", "default": 1.6},
                "copper_weight_oz": {"type": "string", "title": "Copper weight", "enum": ["1 oz", "2 oz", "0.5 oz"]},
                "surface_finish": {"type": "string", "title": "Surface finish", "enum": ["ENIG", "HASL Lead-Free", "OSP", "Immersion Silver"]},
                "impedance_controlled": {"type": "boolean", "title": "Controlled impedance"},
            },
        },
    },
    "spec": {
        "title": "Specification / Test Document Data Card",
        "schema": {
            "type": "object",
            "required": [],
            "properties": {
                "subsystem": {"type": "string", "title": "Subsystem"},
                "test_status": {"type": "string", "title": "Validation status", "enum": ["Draft", "In Test", "Verified", "Signed Off"]},
                "owner_role": {"type": "string", "title": "Reviewing lead"},
                "notes": {"type": "string", "title": "Notes"},
            },
        },
    },
}


def category_for_doc(doc: dict) -> str:
    ext = str(doc.get("ext") or "").lower()
    if ext in ("slddrw", "dxf"):
        return "drawing"
    if ext in ("kicad_pcb", "kicad_sch", "kicad_pro", "kicad_sym", "kicad_mod"):
        return "pcb"
    if ext in ("sldprt", "sldasm", "step", "stp", "stl", "igs", "iges", "x_t") or doc.get("doc_type") in ("part", "assembly", "model"):
        return "mcad"
    return "spec"


def _ensure_defaults() -> None:
    now = db.now()
    for cat, spec in DEFAULT_SCHEMAS.items():
        if not db.one("SELECT id FROM data_card_schemas WHERE doc_category = ?", (cat,)):
            db.insert("data_card_schemas", {
                "doc_category": cat,
                "title": spec["title"],
                "schema_json": json.dumps(spec["schema"]),
                "updated_at": now,
            })


def list_schemas() -> list[dict]:
    _ensure_defaults()
    rows = db.rows("SELECT * FROM data_card_schemas ORDER BY id")
    out: list[dict] = []
    for r in rows:
        item = dict(r)
        try:
            item["schema"] = json.loads(item.pop("schema_json") or "{}")
        except ValueError:
            item["schema"] = {}
        out.append(item)
    return out


def get_schema(category: str) -> dict:
    cat = (category or "").strip().lower()
    if cat not in CATEGORIES:
        raise bad(f"Unknown data card category '{category}'. Allowed: {', '.join(CATEGORIES)}.")
    _ensure_defaults()
    r = db.one("SELECT * FROM data_card_schemas WHERE doc_category = ?", (cat,))
    out = dict(r)
    out["schema"] = json.loads(out.pop("schema_json") or "{}")
    return out


def save_schema(user_id: int, category: str, title: str, schema: dict[str, Any]) -> dict:
    cat = (category or "").strip().lower()
    if cat not in CATEGORIES:
        raise bad(f"Unknown data card category '{category}'. Allowed: {', '.join(CATEGORIES)}.")
    if not isinstance(schema, dict) or not isinstance(schema.get("properties"), dict):
        raise bad("schema must be a JSON Schema object with a 'properties' map.")
    _ensure_defaults()
    clean_title = " ".join(str(title or DEFAULT_SCHEMAS[cat]["title"]).split())[:120]
    db.execute(
        "UPDATE data_card_schemas SET title = ?, schema_json = ?, updated_by = ?, updated_at = ? WHERE doc_category = ?",
        (clean_title, json.dumps(schema), user_id, db.now(), cat),
    )
    db.audit(user_id, "datacard_schema", "setting", None, f"{cat}: {len(schema['properties'])} fields")
    return get_schema(cat)


def _coerce_and_validate(values: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    props = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    cleaned: dict[str, Any] = {}
    for key, spec in props.items():
        if not isinstance(spec, dict):
            continue
        raw = values.get(key)
        ftype = str(spec.get("type") or "string").lower()
        empty = raw is None or (isinstance(raw, str) and not raw.strip())
        if empty:
            if key in required:
                label = spec.get("title") or key
                raise bad(f"Data Card field '{label}' is required.")
            continue
        if ftype == "integer":
            try:
                val: Any = int(raw)
            except (TypeError, ValueError):
                raise bad(f"Data Card field '{spec.get('title') or key}' must be an integer.") from None
        elif ftype == "number":
            try:
                val = float(raw)
            except (TypeError, ValueError):
                raise bad(f"Data Card field '{spec.get('title') or key}' must be numeric.") from None
        elif ftype == "boolean":
            val = bool(raw in (True, 1, "1", "true", "True", "yes"))
        else:
            val = str(raw).strip()[:500]
        enum = spec.get("enum")
        if isinstance(enum, list) and enum and val not in enum:
            raise bad(f"Data Card field '{spec.get('title') or key}' must be one of: {', '.join(map(str, enum))}.")
        cleaned[key] = val
    return cleaned


def get_for_document(doc: dict) -> dict:
    cat = category_for_doc(doc)
    sch = get_schema(cat)
    row = db.one("SELECT values_json, updated_at, updated_by FROM document_card_values WHERE document_id = ?", (doc["id"],))
    vals: dict[str, Any] = {}
    if row and row.get("values_json"):
        try:
            vals = json.loads(row["values_json"])
        except ValueError:
            vals = {}
    return {
        "category": cat,
        "title": sch["title"],
        "schema": sch["schema"],
        "values": vals,
        "updated_at": row["updated_at"] if row else None,
    }


def save_for_document(user: dict, doc_id: int, values: dict[str, Any]) -> dict:
    doc = lifecycle.doc_or_404(doc_id)
    cat = category_for_doc(doc)
    sch = get_schema(cat)
    cleaned = _coerce_and_validate(values if isinstance(values, dict) else {}, sch["schema"])
    now = db.now()
    db.execute(
        "INSERT INTO document_card_values (document_id, values_json, updated_by, updated_at) "
        "VALUES (?, ?, ?, ?) ON CONFLICT (document_id) DO UPDATE SET "
        "values_json = excluded.values_json, updated_by = excluded.updated_by, updated_at = excluded.updated_at",
        (doc_id, json.dumps(cleaned), user["id"], now),
    )
    db.audit(user["id"], "datacard_save", "document", doc_id, f"{doc['filename']} ({cat})")
    return get_for_document(doc)
