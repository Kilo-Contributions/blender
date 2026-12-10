# SPDX-License-Identifier: GPL-2.0-or-later
# Colony-only addon: batch GLB export with QA metadata.
# See README.md in this directory for the what/why and the QA schema.
#
# Colony provenance: this addon is colony work for the Kilo-Contributions
# Blender fork (branch colony/5.3.0/batch-glb-export, cut from tag v5.3.0).
# It adds no C++ code: the whole patch is this Python addon plus cli.py.
# Internal colony use only; do not distribute a modified Blender binary
# built from this fork outside the colony without the GPL source offer.

bl_info = {
    "name": "Colony Batch GLB Export",
    "author": "XiNuSyQ Colony",
    "version": (1, 0, 0),
    "blender": (5, 3, 0),
    "location": "File > Export > Colony Batch GLB (+QA)",
    "description": (
        "Colony-only: batch-export .blend scenes (or round-trip .glb files) "
        "to GLB and write a QA metadata JSON alongside each file "
        "(triangle counts, PBR material/texture inventory)."
    ),
    "warning": "Colony-only addon; not an upstream Blender feature.",
    "doc_url": "",
    "tracker_url": "",
    "support": "COMMUNITY",
    "category": "Import-Export",
}

import datetime
import json
import os
import traceback

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy.types import Operator

QA_SCHEMA = "colony-batch-glb-qa/1"
RECEIPT_SCHEMA = "colony-batch-glb-receipt/1"
ADDON_VERSION = ".".join(str(v) for v in bl_info["version"])

# Node types the PBR walk follows through to reach an image texture node,
# and which input of each node carries the image onward. Foundry materials
# route Base Color through a Mix (Legacy) node and Normal through a Bump
# node, so both must be followed -- an earlier version of this walk only
# followed NORMAL_MAP / MATH and silently dropped base_color and normal.
_NEXT_INPUT = {
    "NORMAL_MAP": "Color",
    "MIX_RGB": "Color1",
    "BUMP": "Normal",
    "HUE_SAT": "Color",
    "BRIGHTCONTRAST": "Color",
    "GAMMA": "Color",
    "INVERT": "Color",
    "CURVE_RGB": "Color",
    "SEPARATE_RGB": "Image",
    "SEPARATE_COLOR": "Image",
    "MAPPING": "Vector",
    "MATH": "Value",
    "MIX": "A",
}


def log(msg):
    print("[colony_batch_glb] " + str(msg), flush=True)


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _linked_image(socket):
    """Follow a shader socket's link chain to an image texture node.

    Returns (image_name, image_filepath_basename, terminal_node_type) where
    the first two are None when no image texture node is reached.
    """
    node_type = None
    current = socket
    for _ in range(6):
        if not current.is_linked or not current.links:
            break
        from_node = current.links[0].from_node
        node_type = from_node.type
        if node_type == "TEX_IMAGE":
            image = from_node.image
            if image is None:
                return None, None, node_type
            filepath = ""
            try:
                filepath = os.path.basename(image.filepath) if image.filepath else ""
            except Exception:
                filepath = ""
            return image.name, (filepath or None), node_type
        next_input = _NEXT_INPUT.get(node_type)
        if next_input is None or next_input not in from_node.inputs:
            break
        current = from_node.inputs[next_input]
    return None, None, node_type


def _pbr_inventory_for_material(mat):
    """Inventory one material's PBR texture slots.

    Returns a dict with the image (datablock name + file basename) behind
    each Principled BSDF socket, or None per slot when untextured.
    """
    entry = {
        "name": mat.name,
        "has_nodes": bool(mat.use_nodes and mat.node_tree is not None),
        "base_color": None,
        "base_color_file": None,
        "metallic": None,
        "roughness": None,
        "normal": None,
        "emission": None,
        "images": [],
    }
    if not entry["has_nodes"]:
        return entry
    principled = None
    for node in mat.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            principled = node
            break
    if principled is None:
        return entry
    slot_map = (
        ("Base Color", "base_color", "base_color_file"),
        ("Metallic", "metallic", None),
        ("Roughness", "roughness", None),
        ("Normal", "normal", None),
        ("Emission Color", "emission", None),
    )
    seen_images = []
    for socket_name, key, file_key in slot_map:
        if socket_name not in principled.inputs:
            continue
        image_name, image_file, _ = _linked_image(principled.inputs[socket_name])
        entry[key] = image_name
        if file_key is not None:
            entry[file_key] = image_file
        if image_name is not None and image_name not in seen_images:
            seen_images.append(image_name)
    entry["images"] = sorted(seen_images)
    return entry


def _count_mesh(obj, depsgraph):
    """Evaluated triangle/vertex counts for one mesh object.

    Uses the evaluated depsgraph mesh, so modifiers are included -- the
    same geometry the exporter writes when export_apply=True.
    """
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        return len(mesh.loop_triangles), len(mesh.vertices)
    finally:
        evaluated.to_mesh_clear()


def collect_qa(source_path, source_kind):
    """Collect QA metadata for the currently open scene.

    Must be called after the source file is loaded/imported.
    """
    depsgraph = bpy.context.evaluated_depsgraph_get()
    objects = []
    materials = {}
    total_triangles = 0
    total_vertices = 0
    mesh_objects = 0
    mesh_datablocks = set()
    for obj in sorted(bpy.context.scene.objects, key=lambda o: o.name):
        if obj.type != "MESH":
            continue
        mesh_objects += 1
        if obj.data is not None:
            mesh_datablocks.add(obj.data.name)
        triangles, vertices = _count_mesh(obj, depsgraph)
        total_triangles += triangles
        total_vertices += vertices
        mat_names = []
        for slot in obj.material_slots:
            if slot.material is not None:
                mat_names.append(slot.material.name)
                if slot.material.name not in materials:
                    materials[slot.material.name] = _pbr_inventory_for_material(
                        slot.material
                    )
        objects.append(
            {
                "name": obj.name,
                "triangles": triangles,
                "vertices": vertices,
                "materials": sorted(set(mat_names)),
            }
        )
    # Materials present in the file but on no mesh object are still listed
    # (marked unused) so the QA inventory is complete, not just exported.
    for mat in sorted(bpy.data.materials, key=lambda m: m.name):
        if mat.name not in materials:
            entry = _pbr_inventory_for_material(mat)
            entry["unused_by_any_mesh_object"] = True
            materials[mat.name] = entry
    all_images = sorted(
        {img for entry in materials.values() for img in entry["images"]}
    )
    # Per-image file state: the exporter writes a placeholder image named
    # 'Image' for textures whose file is missing on disk, so a scene/file
    # image delta is only explicable when existence is recorded.
    image_details = []
    for image in sorted(bpy.data.images, key=lambda i: i.name):
        if image.name not in all_images:
            continue
        filepath = image.filepath or ""
        exists = False
        if filepath:
            try:
                exists = os.path.exists(bpy.path.abspath(filepath))
            except Exception:
                exists = False
        image_details.append(
            {
                "name": image.name,
                "file": os.path.basename(filepath) if filepath else None,
                "exists_on_disk": exists,
                "packed": bool(image.packed_file),
                "width": image.size[0],
                "height": image.size[1],
            }
        )
    slot_counts = {
        slot: sum(1 for e in materials.values() if e[slot] is not None)
        for slot in ("base_color", "metallic", "roughness", "normal", "emission")
    }
    qa = {
        "schema": QA_SCHEMA,
        "source": {
            "path": source_path,
            "kind": source_kind,
            "stem": os.path.splitext(os.path.basename(source_path))[0],
        },
        "blender": {
            "version": ".".join(str(v) for v in bpy.app.version),
            "addon": ADDON_VERSION,
        },
        "exported_at_utc": _utc_now(),
        "counts": {
            "objects": len(bpy.context.scene.objects),
            "mesh_objects": mesh_objects,
            # triangles is overwritten by run_batch() with the count parsed
            # from the written GLB (see _parse_glb_inventory); the scene
            # sum lives in scene_triangles below.
            "triangles": total_triangles,
            "scene_triangles": total_triangles,
            "mesh_datablocks": len(mesh_datablocks),
            "mesh_instances": mesh_objects - len(mesh_datablocks),
            "vertices": total_vertices,
            "materials": len(materials),
            "images": len(all_images),
        },
        "objects": objects,
        "materials": [materials[name] for name in sorted(materials)],
        "pbr": {
            "materials": len(materials),
            "images": len(all_images),
            "image_names": all_images,
            "image_details": image_details,
            "texture_slots_populated": slot_counts,
        },
        "export_settings": {"format": "GLB", "apply_modifiers": True},
    }
    return qa


def _parse_glb_inventory(path):
    """Inventory a written .glb by parsing its JSON chunk (stdlib only).

    Returns triangles / materials / images as the file stores them. The
    exporter writes each unique mesh once and references it from as many
    nodes as instance it, so this count is the file truth, while the
    scene sum counts every instance. The independent verifier re-derives
    these numbers with its own parser; this copy exists so the QA can
    carry the file inventory next to the scene inventory.
    """
    import struct

    with open(path, "rb") as fh:
        data = fh.read()
    if len(data) < 20 or data[0:4] != b"glTF":
        raise ValueError("%s: not a GLB file" % path)
    _magic, version, _length = struct.unpack("<III", data[0:12])
    if version != 2:
        raise ValueError("%s: unsupported glTF version %d" % (path, version))
    offset = 12
    json_doc = None
    while offset + 8 <= len(data):
        chunk_len, chunk_type = struct.unpack("<II", data[offset:offset + 8])
        if chunk_type == 0x4E4F534A:  # 'JSON'
            json_doc = json.loads(data[offset + 8:offset + 8 + chunk_len].decode("utf-8"))
            break
        offset += 8 + chunk_len
    if json_doc is None:
        raise ValueError("%s: no JSON chunk" % path)
    accessors = json_doc.get("accessors", [])
    triangles = 0
    for mesh in json_doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            pos_count = None
            if "POSITION" in prim.get("attributes", {}):
                pos_count = accessors[prim["attributes"]["POSITION"]]["count"]
            if "indices" in prim:
                triangles += accessors[prim["indices"]]["count"] // 3
            elif pos_count is not None:
                triangles += pos_count // 3
    materials = json_doc.get("materials", [])
    images = json_doc.get("images", [])
    return {
        "triangles": triangles,
        "materials": len(materials),
        "material_names": sorted(m.get("name", "") for m in materials),
        "images": len(images),
        "image_names": sorted(i.get("name", "") for i in images),
    }


def _reset_scene():
    """Empty scene for the next file in a batch."""
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    except Exception:
        log("read_factory_settings failed; falling back to object delete")
        log(traceback.format_exc())
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.delete(use_global=False)


def _load_source(source_path, source_kind):
    if source_kind == "blend":
        bpy.ops.wm.open_mainfile(filepath=source_path)
    elif source_kind == "glb":
        _reset_scene()
        bpy.ops.import_scene.gltf(filepath=source_path)
    else:
        raise ValueError("unknown source kind: %r" % (source_kind,))


def _export_glb(output_path):
    bpy.ops.export_scene.gltf(
        filepath=output_path, export_format="GLB", export_apply=True
    )


def run_batch(input_dir, output_dir, import_glb=False, recursive=False):
    """Batch-export every source file in input_dir to GLB + QA JSON.

    Returns the batch receipt dict. Per-file failures are recorded, not
    raised; the caller decides the exit code from receipt['denominator'].
    """
    input_dir = os.path.abspath(input_dir)
    output_dir = os.path.abspath(output_dir)
    if not os.path.isdir(input_dir):
        raise ValueError("input directory does not exist: %s" % input_dir)
    os.makedirs(output_dir, exist_ok=True)
    source_kind = "glb" if import_glb else "blend"
    extension = ".glb" if import_glb else ".blend"

    sources = []
    if recursive:
        for root, dirs, files in os.walk(input_dir):
            dirs.sort()
            for name in sorted(files):
                if name.lower().endswith(extension):
                    sources.append(os.path.join(root, name))
    else:
        for name in sorted(os.listdir(input_dir)):
            path = os.path.join(input_dir, name)
            if os.path.isfile(path) and name.lower().endswith(extension):
                sources.append(path)
    sources.sort()

    log(
        "batch start: kind=%s files=%d input=%s output=%s"
        % (source_kind, len(sources), input_dir, output_dir)
    )
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "input_dir": input_dir,
        "output_dir": output_dir,
        "import_glb": import_glb,
        "recursive": recursive,
        "blender_version": ".".join(str(v) for v in bpy.app.version),
        "addon_version": ADDON_VERSION,
        "started_at_utc": _utc_now(),
        "denominator": {"found": len(sources), "processed_ok": 0, "failed": 0},
        "files": [],
    }
    for source_path in sources:
        stem = os.path.splitext(os.path.basename(source_path))[0]
        if recursive:
            rel = os.path.relpath(os.path.dirname(source_path), input_dir)
            out_subdir = output_dir if rel == "." else os.path.join(output_dir, rel)
        else:
            out_subdir = output_dir
        os.makedirs(out_subdir, exist_ok=True)
        output_glb = os.path.join(out_subdir, stem + ".glb")
        output_qa = os.path.join(out_subdir, stem + ".qa.json")
        record = {
            "source": source_path,
            "status": "failed",
            "qa": None,
            "triangles": None,
            "error": None,
        }
        try:
            _load_source(source_path, source_kind)
            qa = collect_qa(source_path, source_kind)
            _export_glb(output_glb)
            # Verify what was written: parse the output GLB and make the
            # file inventory the headline counts. The scene sum stays in
            # counts.scene_triangles (instances included); the file count
            # is what the GLB actually stores.
            file_inventory = _parse_glb_inventory(output_glb)
            qa["counts"]["triangles"] = file_inventory["triangles"]
            qa["output_glb"] = output_glb
            qa["output_glb_bytes"] = os.path.getsize(output_glb)
            qa["output_glb_inventory"] = file_inventory
            with open(output_qa, "w", encoding="utf-8") as fh:
                json.dump(qa, fh, indent=2, sort_keys=True)
                fh.write("\n")
            record["status"] = "ok"
            record["qa"] = output_qa
            record["triangles"] = qa["counts"]["triangles"]
            receipt["denominator"]["processed_ok"] += 1
            log(
                "ok: %s triangles=%d (scene %d) materials=%d images=%d -> %s"
                % (
                    os.path.basename(source_path),
                    qa["counts"]["triangles"],
                    qa["counts"]["scene_triangles"],
                    qa["counts"]["materials"],
                    qa["counts"]["images"],
                    output_glb,
                )
            )
        except Exception as exc:
            record["error"] = "%s: %s" % (type(exc).__name__, exc)
            receipt["denominator"]["failed"] += 1
            log("FAILED: %s: %s" % (source_path, record["error"]))
            log(traceback.format_exc())
        receipt["files"].append(record)
    receipt["finished_at_utc"] = _utc_now()
    receipt_path = os.path.join(output_dir, "batch_receipt.json")
    with open(receipt_path, "w", encoding="utf-8") as fh:
        json.dump(receipt, fh, indent=2, sort_keys=True)
        fh.write("\n")
    log(
        "batch done: found=%d ok=%d failed=%d receipt=%s"
        % (
            receipt["denominator"]["found"],
            receipt["denominator"]["processed_ok"],
            receipt["denominator"]["failed"],
            receipt_path,
        )
    )
    return receipt


class COLONY_OT_batch_glb_export(Operator):
    """Batch-export a directory of .blend (or .glb) files to GLB + QA JSON."""

    bl_idname = "colony.batch_glb_export"
    bl_label = "Colony Batch GLB Export (+QA)"
    bl_options = {"REGISTER"}

    input_directory: StringProperty(
        name="Input Directory",
        description="Directory of .blend files (or .glb files with Import GLB)",
        subtype="DIR_PATH",
    )
    output_directory: StringProperty(
        name="Output Directory",
        description="Directory for the exported .glb files and .qa.json files",
        subtype="DIR_PATH",
    )
    import_glb: BoolProperty(
        name="Import GLB",
        description="Treat inputs as .glb files: import, QA, and re-export",
        default=False,
    )
    recursive: BoolProperty(
        name="Recursive",
        description="Walk the input directory recursively (output mirrors it)",
        default=False,
    )

    def execute(self, context):
        if not self.input_directory or not os.path.isdir(self.input_directory):
            self.report({"ERROR"}, "Input directory does not exist")
            return {"CANCELLED"}
        if not self.output_directory:
            self.report({"ERROR"}, "Output directory is required")
            return {"CANCELLED"}
        try:
            receipt = run_batch(
                self.input_directory,
                self.output_directory,
                import_glb=self.import_glb,
                recursive=self.recursive,
            )
        except Exception as exc:
            self.report({"ERROR"}, "Batch failed: %s" % (exc,))
            return {"CANCELLED"}
        denom = receipt["denominator"]
        self.report(
            {"INFO"},
            "Batch GLB export: %d ok, %d failed of %d"
            % (denom["processed_ok"], denom["failed"], denom["found"]),
        )
        return {"FINISHED"}

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}


def _menu_export(self, context):
    self.layout.operator(
        COLONY_OT_batch_glb_export.bl_idname,
        text="Colony Batch GLB (+QA)",
    )


_CLASSES = (COLONY_OT_batch_glb_export,)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_export.append(_menu_export)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(_menu_export)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
