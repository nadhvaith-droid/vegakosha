# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deterministic IntelliSense part-naming autocomplete, clash guard, and version-junk detector (zero AI)."""
from __future__ import annotations

import re

from . import db, numbering

BANNED_MSG = "Kosha tracks versions and revisions automatically—omit version suffixes."

BANNED_VERSION_RE = re.compile(
    r"(?:^\s*copy\s+of\s+)|(?:[\s_\-.]+(?:v\d+|rev\s*\d+|final\d*|new\d*|copy\d*|old\d*|bak|draft\d*))\s*$",
    re.IGNORECASE,
)

STANDARD_MODIFIERS = [
    "Front",
    "Rear",
    "LH",
    "RH",
    "Upper",
    "Lower",
    "Inner",
    "Outer",
    "Master",
    "Assembly",
]

DEFAULT_SUBSYSTEM_NOUNS = {
    "chassis": ["Frame", "Bulkhead", "Bracket", "Mount", "Gusset", "Roll Hoop", "Floor", "Crossmember"],
    "suspension": ["Upright", "Bellcrank", "Wishbone", "Pushrod", "Pullrod", "Hub", "Shaft", "Spacer", "Bracket"],
    "avionics-pcb": ["PCB", "BMS", "PDU", "Enclosure", "Harness", "Sensor", "Controller", "Mount"],
    "avionics": ["PCB", "BMS", "PDU", "Enclosure", "Harness", "Sensor", "Controller", "Mount"],
    "powertrain": ["Motor Mount", "Gearbox", "Sprocket", "Shaft", "Flange", "Cooling Plate", "Bracket", "Shroud"],
    "aero": ["Wing", "Endplate", "Undertray", "Diffuser", "Flap", "Fin", "Mount", "Bracket"],
    "aerodynamics": ["Wing", "Endplate", "Undertray", "Diffuser", "Flap", "Fin", "Mount", "Bracket"],
    "default": ["Bracket", "Mount", "Plate", "Housing", "Shaft", "Spacer", "Enclosure", "Harness", "PCB"],
}

_PN_PREFIX_RE = re.compile(r"^\s*[A-Z]{2,6}-\d{2,4}-\d{2,4}[\s_\-:]*", re.IGNORECASE)
_STOPWORDS = {"the", "and", "for", "with", "rev", "part", "file", "new", "assy", "asm", "drw", "prt", "stp", "dxf", "pdf", "stl"}


def _stem(filename: str) -> tuple[str, str]:
    text = (filename or "").strip()
    m = re.match(r"^(.*?)(\.[A-Za-z0-9_]+)$", text)
    if m and m.group(1):
        return m.group(1), m.group(2)
    return text, ""


def check_banned_suffix(filename: str) -> str | None:
    stem, _ = _stem(filename)
    if not stem:
        return None
    if BANNED_VERSION_RE.search(stem):
        return BANNED_MSG
    return None


def sanitize_filename(filename: str) -> str:
    stem, ext = _stem(filename)
    cleaned = stem
    for _ in range(3):
        nxt = re.sub(r"^\s*copy\s+of\s+", "", cleaned, flags=re.IGNORECASE)
        nxt = re.sub(
            r"[\s_\-.]+(?:v\d+|rev\s*\d+|final\d*|new\d*|copy\d*|old\d*|bak|draft\d*)\s*$",
            "",
            nxt,
            flags=re.IGNORECASE,
        )
        if nxt == cleaned:
            break
        cleaned = nxt
    cleaned = re.sub(r"[_\s]+", " ", cleaned).strip(" -_.")
    return (cleaned or stem) + ext


def normalize_name(filename: str) -> str:
    stem, _ = _stem(filename)
    stem = _PN_PREFIX_RE.sub("", stem)
    stem = re.sub(r"[\s_\-.]+(?:v\d+|final\d*|copy\d*|new\d*)\s*$", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"[_\-.,/]+", " ", stem.lower())
    stem = re.sub(r"\s+", " ", stem).strip()
    return stem


def _tokens(text: str) -> set[str]:
    norm = normalize_name(text)
    return {t for t in norm.split() if len(t) >= 2 and t not in _STOPWORDS}


def _collect_subsystem_folder_ids(sub_id: int | None) -> list[int]:
    if not sub_id:
        return []
    out: list[int] = []
    queue = [sub_id]
    seen: set[int] = set()
    while queue:
        fid = queue.pop(0)
        if fid in seen:
            continue
        seen.add(fid)
        out.append(fid)
        for ch in db.rows("SELECT id FROM folders WHERE parent_id = ?", (fid,)):
            queue.append(ch["id"])
    return out


def _subsystem_nouns(folder_id: int | None) -> list[str]:
    cfg = numbering.resolve_subsystem_config(folder_id)
    sub_name = (cfg.get("subsystem_name") or "").strip().lower()
    nouns: list[str] = list(cfg.get("nouns") or [])

    defaults = DEFAULT_SUBSYSTEM_NOUNS.get(sub_name)
    if not defaults:
        for k, vals in DEFAULT_SUBSYSTEM_NOUNS.items():
            if k != "default" and k in sub_name:
                defaults = vals
                break
    nouns.extend(defaults or DEFAULT_SUBSYSTEM_NOUNS["default"])

    # Mine capitalized word tokens from existing valid parts in that subsystem
    fids = _collect_subsystem_folder_ids(cfg.get("folder_id"))
    if fids:
        ph = ",".join("?" for _ in fids)
        docs = db.rows(
            f"SELECT filename FROM documents WHERE deleted = 0 AND folder_id IN ({ph}) LIMIT 200",
            tuple(fids),
        )
        mod_low = {m.lower() for m in STANDARD_MODIFIERS}
        for d in docs:
            stem, _ = _stem(d["filename"])
            stem = _PN_PREFIX_RE.sub("", stem)
            for tok in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", stem):
                if tok.lower() in _STOPWORDS or tok.lower() in mod_low or tok.isupper():
                    continue
                if tok[0].isupper():
                    nouns.append(tok)

    dedup: list[str] = []
    seen: set[str] = set()
    for n in nouns:
        ns = n.strip()
        if ns and ns.lower() not in seen:
            seen.add(ns.lower())
            dedup.append(ns)
    return dedup[:40]


def find_clashes(q: str, exclude_document_id: int | None = None, limit: int = 8) -> list[dict]:
    nq = normalize_name(q)
    q_toks = _tokens(q)
    if len(nq) < 3 or not q_toks:
        return []

    matches: list[dict] = []
    seen_docs: set[int] = set()
    rows = db.rows(
        "SELECT d.id, d.filename, d.state, d.folder_id, d.item_id, i.part_number, i.description "
        "FROM documents d LEFT JOIN items i ON i.id = d.item_id "
        "WHERE d.deleted = 0 ORDER BY d.updated_at DESC LIMIT 500"
    )
    for r in rows:
        if exclude_document_id and r["id"] == exclude_document_id:
            continue
        nd = normalize_name(r["filename"])
        d_toks = _tokens(r["filename"])
        if r.get("description"):
            d_toks |= _tokens(r["description"])
        if not d_toks:
            continue
        overlap = len(q_toks & d_toks)
        union = len(q_toks | d_toks)
        ratio = overlap / max(1, min(len(q_toks), len(d_toks)))
        jaccard = overlap / max(1, union)
        sub_hit = len(nq) >= 4 and (nq in nd or (len(nd) >= 4 and nd in nq))
        if ratio >= 0.6 or jaccard >= 0.5 or sub_hit:
            score = round(max(jaccard, 0.7 if sub_hit else 0.0, ratio * 0.85), 2)
            pn = r.get("part_number") or numbering._linked_doc_pn(r["id"])
            seen_docs.add(r["id"])
            matches.append({
                "document_id": r["id"],
                "item_id": r.get("item_id"),
                "part_number": pn,
                "filename": r["filename"],
                "state": r.get("state") or "in_work",
                "folder_id": r.get("folder_id"),
                "similarity": score,
            })

    # Also check items that don't have a matched document
    items = db.rows("SELECT id, part_number, description, state FROM items ORDER BY updated_at DESC LIMIT 300")
    existing_items = {m["item_id"] for m in matches if m.get("item_id")}
    for it in items:
        if it["id"] in existing_items or not it.get("description"):
            continue
        nd = normalize_name(it["description"])
        i_toks = _tokens(it["description"])
        if not i_toks:
            continue
        overlap = len(q_toks & i_toks)
        ratio = overlap / max(1, min(len(q_toks), len(i_toks)))
        sub_hit = len(nq) >= 4 and nq in nd
        if ratio >= 0.6 or sub_hit:
            matches.append({
                "document_id": None,
                "item_id": it["id"],
                "part_number": it["part_number"],
                "filename": it["description"],
                "state": it.get("state") or "in_work",
                "folder_id": None,
                "similarity": round(max(ratio * 0.85, 0.65 if sub_hit else 0.0), 2),
            })

    matches.sort(key=lambda x: (-x["similarity"], x["filename"].lower()))
    return matches[:limit]


def suggest(folder_id: int | None, q: str = "", exclude_document_id: int | None = None) -> dict:
    raw = (q or "").strip()
    nouns = _subsystem_nouns(folder_id)
    low = normalize_name(raw)
    last_tok = low.split()[-1] if low else ""

    q_toks = list(_tokens(raw))
    if q_toks:
        primary_nouns = [n for n in nouns if any(t in n.lower() for t in q_toks)]
        rest_nouns = [n for n in nouns if n not in primary_nouns]
        matched_nouns = (primary_nouns + rest_nouns) if primary_nouns else nouns[:10]
        primary_mods = [m for m in STANDARD_MODIFIERS if any(t in m.lower() for t in q_toks)]
        rest_mods = [m for m in STANDARD_MODIFIERS if m not in primary_mods]
        matched_mods = (primary_mods + rest_mods) if primary_mods else list(STANDARD_MODIFIERS)
    else:
        matched_nouns = nouns[:12]
        matched_mods = list(STANDARD_MODIFIERS)

    # Noun-First completions combining matched nouns and modifiers
    completions: list[str] = []
    if matched_nouns:
        top_n = matched_nouns[0]
        for other in matched_nouns[1:4]:
            completions.append(f"{top_n} {other}")
        for mod in matched_mods[:4]:
            completions.append(f"{top_n} {mod}")
        if len(matched_nouns) > 1:
            completions.append(f"{matched_nouns[0]}, {matched_nouns[1]}, {matched_mods[0]}")

    clashes = find_clashes(raw, exclude_document_id=exclude_document_id) if raw else []
    banned = check_banned_suffix(raw) if raw else None
    return {
        "query": raw,
        "nouns": matched_nouns[:12],
        "modifiers": matched_mods[:10],
        "completions": completions[:8],
        "clashes": clashes,
        "banned_warning": banned,
        "sanitized": sanitize_filename(raw) if banned else raw,
    }
