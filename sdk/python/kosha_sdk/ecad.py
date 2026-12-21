# SPDX-FileCopyrightText: Kosha contributors
# SPDX-License-Identifier: Apache-2.0
"""ECAD parser interface for add-ins (KiCad, Altium, EasyEDA, Fusion Electronics).

An ECAD parser extracts schematic hierarchies, PCB board metadata, grouped eBOM components,
and cross-file references without tying the Kosha core to a proprietary vendor format.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from .context import AddinContext, Health


@dataclass
class EcadComponent:
    """One placed schematic or PCB component before BOM grouping."""
    refdes: str
    value: str = ""
    footprint: str = ""
    mpn: str = ""
    manufacturer: str = ""
    vendor_sku: str = ""
    dnp: bool = False
    lib_id: str = ""
    x: float = 0.0
    y: float = 0.0
    layer: str = ""


@dataclass
class EcadReference:
    """Cross-file ECAD reference (hierarchical sub-sheet, schematic<->PCB link, library ref)."""
    target_filename: str
    ref_type: str = "ecad_sheet"   # ecad_sheet | ecad_pcb_link | derived_export
    sheet_name: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class EcadSchematicInfo:
    """Structured parse output for an ECAD schematic file."""
    title: str = ""
    sheets: list[EcadReference] = field(default_factory=list)
    libraries: list[str] = field(default_factory=list)
    components: list[EcadComponent] = field(default_factory=list)
    viewer: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class EcadBoardInfo:
    """Structured parse output for an ECAD PCB layout file."""
    width_mm: float = 0.0
    height_mm: float = 0.0
    layer_count: int = 0
    layers: list[str] = field(default_factory=list)
    net_count: int = 0
    timestamp: str = ""
    components: list[EcadComponent] = field(default_factory=list)
    references: list[EcadReference] = field(default_factory=list)
    viewer: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)


class ECADParser(ABC):
    """Base contract for pluggable ECAD parsers (Altium .PrjPcb/.SchDoc/.PcbDoc, EasyEDA, Fusion Electronics)."""

    extensions: tuple[str, ...] = ()

    def __init__(self, ctx: AddinContext | None = None):
        self.ctx = ctx

    def health(self) -> Health:
        return Health.up(f"ECAD parser for {', '.join(self.extensions) or 'no extensions'}")

    @abstractmethod
    def parse_schematic(self, filename: str, data: bytes) -> EcadSchematicInfo | None:
        """Parse a schematic file and return hierarchical sheets, symbol refs, and placed components."""

    @abstractmethod
    def parse_pcb(self, filename: str, data: bytes) -> EcadBoardInfo | None:
        """Parse a PCB layout file and return board dimensions, layer count, net/timestamp metadata, and links."""

    def extract_bom(self, filename: str, data: bytes) -> list[dict[str, Any]]:
        """Group non-DNP components by (mpn, value, footprint) with Qty and sorted RefDes list."""
        sch = self.parse_schematic(filename, data)
        if not sch:
            return []
        grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
        for comp in sch.components:
            if comp.dnp:
                continue
            key = (comp.mpn.strip(), comp.value.strip(), comp.footprint.strip())
            bucket = grouped.setdefault(key, {
                "mpn": comp.mpn.strip(),
                "manufacturer": comp.manufacturer.strip(),
                "vendor_sku": comp.vendor_sku.strip(),
                "value": comp.value.strip(),
                "footprint": comp.footprint.strip(),
                "qty": 0,
                "refdes_list": [],
            })
            bucket["qty"] += 1
            if comp.refdes:
                bucket["refdes_list"].append(comp.refdes)
            if not bucket["manufacturer"] and comp.manufacturer:
                bucket["manufacturer"] = comp.manufacturer.strip()
            if not bucket["vendor_sku"] and comp.vendor_sku:
                bucket["vendor_sku"] = comp.vendor_sku.strip()
        out = []
        for b in grouped.values():
            refs = ", ".join(b.pop("refdes_list"))
            b["refdes"] = refs
            out.append(b)
        return out

    def extract_references(self, filename: str, data: bytes) -> list[EcadReference]:
        """Extract child references from either schematic or PCB."""
        sch = self.parse_schematic(filename, data)
        if sch and sch.sheets:
            return sch.sheets
        pcb = self.parse_pcb(filename, data)
        return pcb.references if pcb else []
