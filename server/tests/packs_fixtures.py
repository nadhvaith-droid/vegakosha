# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixtures for the pack, numbering and library unit tests: a fresh database and a copy of the packs folder."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from kosha import config, db
from kosha.packs import PackConfig, PackLoader, Rec

REPO_PACKS = Path(__file__).resolve().parents[2] / "packs"


@pytest.fixture
def kdb(tmp_path, monkeypatch):
    """An empty Kosha database in a temporary folder (each thread opens its own connection)."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "BLOB_DIR", tmp_path / "blobs")
    monkeypatch.setattr(config, "WORK_DIR", tmp_path / "work")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "kosha.db")
    db.close_thread_connection()
    db.init()
    yield tmp_path
    db.close_thread_connection()


_SYNTH_GENERAL_MACHINERY = """\
# SPDX-License-Identifier: CC-BY-4.0
id: general-machinery
name: General machinery
version: 2.0.0
licence: CC-BY-4.0
description: Synthetic general machinery test pack
families:
  - {code: MX, name: Mixers and agitators}
  - {code: PU, name: Pumps}
categories:
  - {code: ASM, name: Assembly, item_type: assembly, make_buy: make}
  - {code: SHF, name: "Shaft, spindle, axle", item_type: part, make_buy: make, required: [description, material]}
  - {code: FLG, name: "Flange, ring, adapter", item_type: part, make_buy: make}
  - {code: FRM, name: "Frame, base, stand, structure", item_type: part, make_buy: make}
  - {code: GER, name: "Gear, pinion, sprocket", item_type: configured, make_buy: make, required: [description, material]}
  - {code: FST, name: Fasteners, item_type: standard-hardware, make_buy: buy}
item_types:
  - {code: assembly, name: Assembly, base: assembly}
  - {code: part, name: Manufactured part, base: part}
  - {code: configured, name: Configured product, base: part}
  - {code: standard-hardware, name: Standard hardware, base: part}
units:
  - {code: Nos, name: Numbers}
  - {code: Set, name: Sets}
dictionaries:
  materials:
    - {code: C45, name: "C45 (1.0503)"}
    - {code: 42CrMo4, name: "42CrMo4 (1.7225)"}
    - {code: S235JR, name: "S235JR (1.0038)"}
  flange_types:
    - {code: EN11, name: "EN 1092-1 type 11 (weld-neck)"}
numbering:
  - {id: project, label: Project number, pattern: "PRJ-{yy}-{seq:3}", creates_item: false}
  - id: general-arrangement
    label: General arrangement
    pattern: "{kind}-{project}-{seq:3}"
    item_type: assembly
    fields:
      kind: {type: choice, choices: [GAD, PID]}
      project: {type: text, pattern: "^[0-9]{4,6}$"}
spec_codes:
  - spec-codes/spur-gear.yaml
  - spec-codes/shaft.yaml
  - spec-codes/flange.yaml
"""

_SYNTH_SPUR_GEAR = """\
id: spur-gear
category: GER
label: Spur gear
code: "GR-{module}-{teeth}-{face_width_mm}-{material}"
description: "Spur gear m{module} z{teeth} b{face_width_mm} {material.name}"
item:
  material: "{material.name}"
fields:
  module: {type: decimal, unit: mm, choices: [1, 1.5, 2, 2.5, 3]}
  teeth: {type: int, min: 8, max: 300}
  face_width_mm: {type: int, min: 5, max: 400}
  material: {type: choice, dictionary: materials}
"""

_SYNTH_SHAFT = """\
id: shaft
category: SHF
label: Cylindrical shaft
code: "SH-{diameter_mm}X{length_mm}-{material}"
description: "Shaft Ø{diameter_mm} x {length_mm} {material.name}"
fields:
  diameter_mm: {type: decimal, min: 5, max: 500, places: 1}
  length_mm: {type: int, min: 10, max: 12000}
  material: {type: choice, dictionary: materials}
"""

_SYNTH_FLANGE = """\
id: flange
category: FLG
label: Pipe flange
code: "FL-DN{dn}-PN{pn}-{type}-{material}"
description: "Flange DN{dn} PN{pn} {type.name} {material.name}"
fields:
  dn: {type: int, choices: [50, 100, 150, 200]}
  pn: {type: int, choices: [10, 16, 40]}
  type: {type: choice, dictionary: flange_types}
  material: {type: choice, dictionary: materials}
"""

_SYNTH_SPARES = """\
# SPDX-License-Identifier: CC-BY-4.0
id: spares-and-service
name: Spares and service
version: 1.0.0
licence: CC-BY-4.0
description: Synthetic spares pack
categories:
  - {code: FLT, name: Filter element, item_type: part, make_buy: buy}
dictionaries:
  filter_media:
    - {code: GF, name: Glass fibre}
spec_codes:
  - spec-codes/filter-element.yaml
"""

_SYNTH_FILTER = """\
id: filter-element
category: FLT
label: Filter element
code: "FE-{media}-{micron}-{od_mm}X{length_mm}"
description: "Filter element {media.name} {micron} µm Ø{od_mm} x {length_mm}"
fields:
  media: {type: choice, dictionary: filter_media}
  micron: {type: int, choices: [5, 10, 25]}
  od_mm: {type: int, min: 20, max: 400}
  length_mm: {type: int, min: 50, max: 1200}
"""

_SYNTH_INDIA = """\
# SPDX-License-Identifier: CC-BY-4.0
id: india-localisation
name: India localisation
version: 1.0.0
licence: CC-BY-4.0
description: Synthetic India localisation test pack
units:
  - {code: Nos, name: "Numbers (pieces)", uqc: NOS}
fields:
  - {key: hsn_code, label: HSN code, type: text}
  - {key: gst_rate, label: GST rate, type: decimal}
"""


def write_synth_packs(dest: Path) -> Path:
    gm = dest / "general-machinery"
    (gm / "spec-codes").mkdir(parents=True, exist_ok=True)
    (gm / "pack.yaml").write_text(_SYNTH_GENERAL_MACHINERY, encoding="utf-8")
    (gm / "spec-codes" / "spur-gear.yaml").write_text(_SYNTH_SPUR_GEAR, encoding="utf-8")
    (gm / "spec-codes" / "shaft.yaml").write_text(_SYNTH_SHAFT, encoding="utf-8")
    (gm / "spec-codes" / "flange.yaml").write_text(_SYNTH_FLANGE, encoding="utf-8")
    sp = dest / "spares-and-service"
    (sp / "spec-codes").mkdir(parents=True, exist_ok=True)
    (sp / "pack.yaml").write_text(_SYNTH_SPARES, encoding="utf-8")
    (sp / "spec-codes" / "filter-element.yaml").write_text(_SYNTH_FILTER, encoding="utf-8")
    ind = dest / "india-localisation"
    ind.mkdir(parents=True, exist_ok=True)
    (ind / "pack.yaml").write_text(_SYNTH_INDIA, encoding="utf-8")
    return dest


@pytest.fixture
def packs_copy(tmp_path):
    """A writable copy of the repository's packs folder plus synthetic test packs."""
    dest = tmp_path / "packs"
    shutil.copytree(REPO_PACKS, dest)
    return write_synth_packs(dest)


def config_of(*pack_ids: str, root: Path | None = None) -> PackConfig:
    """An in-memory configuration built straight from pack files, without a database."""
    if root is None:
        import tempfile
        root = Path(tempfile.mkdtemp(prefix="kosha-synth-packs-"))
        shutil.copytree(REPO_PACKS, root, dirs_exist_ok=True)
        write_synth_packs(root)
    loader = PackLoader(root)
    recs: dict = {}
    for pid in pack_ids:
        for r in loader.load(pid).records:
            recs.setdefault((r.kind, r.key), Rec(r.kind, r.key, r.scope, r.value, "pack", pid, [pid], r.value))
    return PackConfig(list(recs.values()), [], 0)
