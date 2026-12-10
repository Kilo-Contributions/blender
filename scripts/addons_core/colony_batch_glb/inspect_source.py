"""Colony-only source .blend inventory; does not export or save a scene."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

import bpy

LIMIT = 2000


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory():
    scene = bpy.context.scene
    source = Path(bpy.data.filepath)
    if not bpy.data.filepath or not source.is_file():
        raise ValueError("Open a saved .blend first")
    objects = sorted(scene.objects, key=lambda o: o.name)
    meshes = {o.data.as_pointer(): o.data for o in objects if o.type == "MESH"}
    counts = {}
    for o in objects:
        counts[o.type] = counts.get(o.type, 0) + 1
    rows = []
    for o in objects[:LIMIT]:
        row = {"name": o.name, "type": o.type,
               "parent": o.parent.name if o.parent else None,
               "collections": sorted(c.name for c in o.users_collection),
               "modifiers": [{"name": m.name, "type": m.type} for m in o.modifiers],
               "constraints": [c.type for c in o.constraints],
               "action": o.animation_data.action.name
               if o.animation_data and o.animation_data.action else None}
        if o.type == "MESH":
            row.update(mesh=o.data.name, vertices=len(o.data.vertices),
                       polygons=len(o.data.polygons),
                       materials=[s.material.name if s.material else None
                                  for s in o.material_slots])
        elif o.type == "ARMATURE":
            row["bones"] = [{"name": b.name, "parent": b.parent.name if b.parent else None,
                             "deform": b.use_deform} for b in o.data.bones[:LIMIT]]
            row["bone_count"] = len(o.data.bones)
        rows.append(row)
    images = sorted(bpy.data.images, key=lambda i: i.name)
    image_rows = []
    for i in images[:LIMIT]:
        packed = bool(i.packed_file or len(i.packed_files))
        resolved = bpy.path.abspath(i.filepath, library=i.library) if i.filepath else ""
        # Sequence, movie and UDIM availability is not established by a single path.
        availability = "packed" if packed else "not_checked"
        if i.source == "FILE" and not packed:
            availability = "present" if resolved and os.path.isfile(resolved) else "missing"
        image_rows.append({"name": i.name, "source": i.source, "packed": packed,
                           "availability": availability, "size": list(i.size)})
    actions = sorted(bpy.data.actions, key=lambda a: a.name)
    action_rows = [{"name": a.name, "frame_range": list(a.frame_range),
                    "slots": len(a.slots)} for a in actions[:LIMIT]]
    truncated = (len(objects) > LIMIT or len(images) > LIMIT or len(actions) > LIMIT
                 or any(o.type == "ARMATURE" and len(o.data.bones) > LIMIT for o in objects))
    return {"schema": "colony.blender.source-inspection.v1",
            "scope": "active_scene_objects_and_file_image_action_datablocks",
            "blender_version": list(bpy.app.version),
            "source_sha256": digest(source), "scene": scene.name,
            "object_count": len(objects), "object_types": counts,
            "unique_mesh_count": len(meshes),
            "unique_mesh_vertices": sum(len(m.vertices) for m in meshes.values()),
            "unique_mesh_polygons": sum(len(m.polygons) for m in meshes.values()),
            "objects": rows, "image_count": len(images), "images": image_rows,
            "action_count": len(actions), "actions": action_rows,
            "truncated": truncated, "evaluated_geometry": False,
            "render_proof": False, "export_proof": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if not args.output.is_absolute():
        parser.error("output must be absolute")
    report = inventory()
    # Exclusive creation; never replace an existing artifact or source file.
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        out.write("\n")
    if report["truncated"] or not report["object_count"]:
        raise RuntimeError("Source inventory incomplete or empty; see report")


if __name__ == "__main__":
    main()
