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
    issues = []
    rows = []
    for o in objects[:LIMIT]:
        scale = [float(v) for v in o.scale]
        delta_scale = [float(v) for v in o.delta_scale]
        effective_scale = [scale[i] * delta_scale[i] for i in range(3)]
        rotation_mode = o.rotation_mode
        row = {"name": o.name, "type": o.type,
               "parent": o.parent.name if o.parent else None,
               "collections": sorted(c.name for c in o.users_collection),
               "location": [float(v) for v in o.location],
               "rotation_mode": rotation_mode,
               "rotation_euler": ([float(v) for v in o.rotation_euler]
                                  if rotation_mode not in {"QUATERNION", "AXIS_ANGLE"} else None),
               "rotation_quaternion": ([float(v) for v in o.rotation_quaternion]
                                       if rotation_mode == "QUATERNION" else None),
               "rotation_axis_angle": ([float(v) for v in o.rotation_axis_angle]
                                       if rotation_mode == "AXIS_ANGLE" else None),
               "scale": scale, "delta_scale": delta_scale,
               "effective_local_scale": effective_scale,
               "hide_render": bool(o.hide_render),
               "modifiers": [{"name": m.name, "type": m.type,
                              "show_viewport": bool(m.show_viewport),
                              "show_render": bool(m.show_render)} for m in o.modifiers],
               "constraints": [c.type for c in o.constraints],
               "action": o.animation_data.action.name
               if o.animation_data and o.animation_data.action else None}
        if any(abs(v) < 1e-8 for v in effective_scale):
            issues.append({"severity": "warning", "code": "zero_scale", "object": o.name})
        if any(v < 0.0 for v in effective_scale):
            issues.append({"severity": "info", "code": "negative_scale", "object": o.name})
        mags = [abs(v) for v in effective_scale]
        if max(mags) - min(mags) > 1e-5:
            issues.append({"severity": "info", "code": "nonuniform_scale", "object": o.name})
        if o.type == "MESH":
            row.update(mesh=o.data.name,
                       vertices=len(o.data.vertices), edges=len(o.data.edges),
                       loops=len(o.data.loops), polygons=len(o.data.polygons),
                       uv_layers=[uv.name for uv in o.data.uv_layers],
                       color_attributes=[a.name for a in o.data.color_attributes],
                       shape_key_blocks=(len(o.data.shape_keys.key_blocks)
                                         if o.data.shape_keys else 0),
                       vertex_groups=len(o.vertex_groups),
                       materials=[s.material.name if s.material else None
                                  for s in o.material_slots])
            if not len(o.data.vertices) or not len(o.data.polygons):
                issues.append({"severity": "warning", "code": "empty_mesh", "object": o.name})
            if not len(o.data.uv_layers):
                issues.append({"severity": "info", "code": "mesh_without_uv", "object": o.name})
            for m in o.modifiers:
                if m.type == "ARMATURE" and getattr(m, "object", None) is None:
                    issues.append({"severity": "warning", "code": "armature_modifier_without_target",
                                   "object": o.name, "modifier": m.name})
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
        if availability == "missing":
            issues.append({"severity": "warning", "code": "missing_external_image", "image": i.name})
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
            "issue_count": len(issues), "issues": issues,
            "issues_are_advisory": True,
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
