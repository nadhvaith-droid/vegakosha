# SPDX-License-Identifier: AGPL-3.0-or-later
"""File references graph, recursive Contains/Where-Used trees, copy-tree with remap manifest, and safe rename/move."""
import json


def _root_id(c):
    return next(f["id"] for f in c.call("GET", "/api/folders")["folders"] if not f["parent_id"])


def test_file_references_recursive_contains_and_where_used(kosha):
    admin = kosha.client()
    eng = kosha.add_user("ref-eng", "engineer")
    root = _root_id(admin)
    fld = eng.call("POST", "/api/folders", {"parent_id": root, "name": "FrontCorner"})["folder"]["id"]

    # Leaf part + sub-assembly + top assembly + drawing
    bolt = eng.call("POST", "/api/addin/checkin",
                    files={"file": ("RF-100-010 Spindle Pin.SLDPRT", b"pin-bytes-v1")},
                    fields={"folder": "Kosha/FrontCorner", "props": json.dumps({"PartNo": "RF-100-010", "Material": "4130"})})
    upright = eng.call("POST", "/api/addin/checkin",
                       files={"file": ("RF-100-005 Upright Subasm.SLDASM", b"subasm-bytes-v1")},
                       fields={"folder": "Kosha/FrontCorner",
                               "props": json.dumps({"PartNo": "RF-100-005"}),
                               "structure": json.dumps([
                                   {"file": "RF-100-010 Spindle Pin.SLDPRT", "configuration": "Machined", "qty": 2}
                               ])})
    corner = eng.call("POST", "/api/addin/checkin",
                      files={"file": ("RF-100-000 Corner Assembly.SLDASM", b"topasm-bytes-v1")},
                      fields={"folder": "Kosha/FrontCorner",
                              "props": json.dumps({"PartNo": "RF-100-000"}),
                              "structure": json.dumps([
                                  {"file": "RF-100-005 Upright Subasm.SLDASM", "configuration": "Default", "qty": 1}
                              ])})
    drw = eng.call("POST", "/api/documents/upload",
                   files={"file": ("RF-100-010 Spindle Pin.SLDDRW", b"drw-bytes-v1")},
                   fields={"folder_id": fld,
                           "references": json.dumps([{"filename": "RF-100-010 Spindle Pin.SLDPRT", "ref_type": "cad_drawing"}])})["documents"][0]

    # Recursive Contains on top assembly -> subasm -> pin (with configuration_name = Machined)
    c = eng.call("GET", f"/api/files/{corner['id']}/contains")
    assert c["filename"] == "RF-100-000 Corner Assembly.SLDASM"
    assert len(c["children"]) == 1
    sub = c["children"][0]
    assert sub["document_id"] == upright["id"] and sub["ref_type"] == "cad_assembly" and sub["configuration_name"] == "Default"
    assert len(sub["children"]) == 1
    leaf = sub["children"][0]
    assert leaf["document_id"] == bolt["id"] and leaf["configuration_name"] == "Machined" and leaf["cycle"] is False

    # Recursive Where-Used from leaf pin -> upward to subasm (-> topasm) and drawing
    wu = eng.call("GET", f"/api/files/{bolt['id']}/where-used")
    by_type = {p["ref_type"]: p for p in wu["parents"]}
    assert set(by_type) == {"cad_assembly", "cad_drawing"}
    assert by_type["cad_drawing"]["document_id"] == drw["id"]
    p_sub = by_type["cad_assembly"]
    assert p_sub["document_id"] == upright["id"] and p_sub["configuration_name"] == "Machined"
    assert p_sub["parents"][0]["document_id"] == corner["id"]

    # Cycle safety: adding an edge from bolt -> top assembly must terminate cleanly with cycle=True
    eng.call("POST", f"/api/files/{bolt['id']}/references",
             {"references": [{"child_document_id": corner["id"], "ref_type": "ecad_sheet"}]})
    cyclic = eng.call("GET", f"/api/files/{corner['id']}/contains")
    leaf_cycle = cyclic["children"][0]["children"][0]["children"][0]
    assert leaf_cycle["document_id"] == corner["id"] and leaf_cycle["cycle"] is True and leaf_cycle["children"] == []


def test_copy_tree_and_safe_rename_manifest(kosha):
    admin = kosha.client()
    eng = kosha.add_user("ct-eng", "engineer")
    root = _root_id(admin)
    src = eng.call("POST", "/api/folders", {"parent_id": root, "name": "PowertrainV1"})["folder"]["id"]
    dst_parent = eng.call("POST", "/api/folders", {"parent_id": root, "name": "PowertrainV2"})["folder"]["id"]

    p1 = eng.call("POST", "/api/addin/checkin",
                  files={"file": ("PT-100-010 Housing Plate.SLDPRT", b"unique-plate-blob-xyz")},
                  fields={"folder": "Kosha/PowertrainV1", "props": json.dumps({"PartNo": "PT-100-010"})})
    asm = eng.call("POST", "/api/addin/checkin",
                   files={"file": ("PT-100-000 Gearbox Asm.SLDASM", b"unique-asm-blob-xyz")},
                   fields={"folder": "Kosha/PowertrainV1", "props": json.dumps({"PartNo": "PT-100-000"}),
                           "structure": json.dumps([
                               {"file": "PT-100-010 Housing Plate.SLDPRT", "configuration": "As-Welded", "qty": 2}
                           ])})
    eng.call("POST", "/api/documents/upload",
             files={"file": ("PT-100-010 Housing Plate.SLDDRW", b"unique-drw-blob-xyz")},
             fields={"folder_id": src,
                     "references": json.dumps([{"child_document_id": p1["id"], "ref_type": "cad_drawing"}])})

    # Copy tree with prefix PT-200- and new folder name
    res = eng.call("POST", "/api/folders/copy-tree", {
        "root_document_id": asm["id"],
        "target_folder_id": dst_parent,
        "new_folder_name": "Rev2 Prototype",
        "prefix": "PT-200-",
        "include_drawings": True,
    })
    assert len(res["created"]) == 3
    manifest = res["remapping_manifest"]
    assert manifest["schema"] == "kosha.remap.v1" and manifest["operation"] == "copy_tree"
    by_old = {f["old_filename"]: f for f in manifest["files"]}
    new_asm_id = by_old["PT-100-000 Gearbox Asm.SLDASM"]["target_document_id"]
    new_p1_fn = by_old["PT-100-010 Housing Plate.SLDPRT"]["new_filename"]
    assert new_p1_fn.startswith("PT-200-")
    asm_refs = by_old["PT-100-000 Gearbox Asm.SLDASM"]["references"]
    assert len(asm_refs) == 1 and asm_refs[0]["new_filename"] == new_p1_fn and asm_refs[0]["configuration_name"] == "As-Welded"

    # Zero byte duplication: cloned versions share the exact same blob_sha
    with kosha.db() as con:
        orig_sha = con.execute("SELECT blob_sha FROM versions WHERE document_id = ?", (asm["id"],)).fetchone()[0]
        copy_sha = con.execute("SELECT blob_sha FROM versions WHERE document_id = ?", (new_asm_id,)).fetchone()[0]
    assert orig_sha == copy_sha

    # Contains on cloned assembly points to cloned plate (not original)
    copied_contains = eng.call("GET", f"/api/files/{new_asm_id}/contains")
    assert copied_contains["children"][0]["filename"] == new_p1_fn

    # Safe Rename / Move emits rename_manifest referencing parent assembly & drawing
    eng.call("POST", f"/api/documents/{p1['id']}/checkout")
    moved = eng.call("PATCH", f"/api/documents/{p1['id']}",
                     {"folder_id": dst_parent, "filename": "PT-100-010 Housing Plate Renamed.SLDPRT"})
    rm = moved["rename_manifest"]
    assert rm["schema"] == "kosha.remap.v1" and rm["operation"] == "rename_move"
    assert rm["old_filename"] == "PT-100-010 Housing Plate.SLDPRT"
    assert rm["new_filename"] == "PT-100-010 Housing Plate Renamed.SLDPRT"
    parent_names = {p["filename"] for p in rm["affected_parents"]}
    assert parent_names == {"PT-100-000 Gearbox Asm.SLDASM", "PT-100-010 Housing Plate.SLDDRW"}
