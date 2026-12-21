# SPDX-FileCopyrightText: Kosha contributors
# SPDX-License-Identifier: Apache-2.0
"""Contract tests for the ECADParser interface (for Altium / EasyEDA / Fusion Electronics adapters)."""
from kosha_sdk.ecad import (
    EcadBoardInfo,
    EcadComponent,
    ECADParser,
    EcadReference,
    EcadSchematicInfo,
)
from kosha_sdk.testing import check_ecad_parser


class DummyAltiumParser(ECADParser):
    extensions = ("schdoc", "pcbdoc", "prjpcb")

    def parse_schematic(self, filename: str, data: bytes) -> EcadSchematicInfo | None:
        if not filename.lower().endswith(".schdoc"):
            return None
        return EcadSchematicInfo(
            title="Power Stage",
            sheets=[EcadReference("BMS_Child.SchDoc", "ecad_sheet", sheet_name="Cells")],
            components=[
                EcadComponent(refdes="R1", value="10k", footprint="0603", mpn="RC0603FR-0710KL"),
                EcadComponent(refdes="R4", value="10k", footprint="0603", mpn="RC0603FR-0710KL"),
                EcadComponent(refdes="R99", value="0R", footprint="0603", mpn="DNP-0603", dnp=True),
            ],
        )

    def parse_pcb(self, filename: str, data: bytes) -> EcadBoardInfo | None:
        if not filename.lower().endswith(".pcbdoc"):
            return None
        return EcadBoardInfo(width_mm=80.0, height_mm=50.0, layer_count=4, net_count=42, timestamp="2026-03-01")


def test_ecad_parser_contract_and_bom_grouping():
    parser = DummyAltiumParser()
    assert check_ecad_parser(
        parser,
        sample_sch=("Main.SchDoc", b"dummy"),
        sample_pcb=("Main.PcbDoc", b"dummy"),
    ) == []
    bom = parser.extract_bom("Main.SchDoc", b"dummy")
    assert len(bom) == 1
    assert bom[0]["qty"] == 2 and bom[0]["refdes"] == "R1, R4"
    refs = parser.extract_references("Main.SchDoc", b"dummy")
    assert refs and refs[0].target_filename == "BMS_Child.SchDoc" and refs[0].ref_type == "ecad_sheet"
