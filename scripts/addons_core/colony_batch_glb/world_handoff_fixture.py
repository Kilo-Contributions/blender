"""Trusted procedural world tile: Geometry Nodes -> evaluated mesh -> GLB."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def material(name, color, roughness):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Roughness"].default_value = roughness
    return m


def box(name, pos, size, mat):
    bpy.ops.mesh.primitive_cube_add(size=1, location=pos)
    obj = bpy.context.object
    obj.name = name
    obj.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(mat)
    return obj


def make_visual_export_instances(points, material):
    """Create export-only linked meshes from the authored GN point domain."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 0))
    prototype = bpy.context.object
    prototype.name = "VisualPostPrototype"
    prototype.scale = (0.45, 0.45, 1.2)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    prototype.data.materials.append(material)
    prototype.hide_render = True
    result = []
    for index, position in enumerate(points):
        obj = prototype.copy()
        obj.data = prototype.data
        obj.name = f"VisualPost_{index:02d}"
        obj.location = position
        obj.hide_render = False
        bpy.context.collection.objects.link(obj)
        result.append(obj)
    return prototype, result


def build(out):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    stone = material("Basalt", (0.12, 0.18, 0.22), 0.86)
    trim = material("Copper", (0.32, 0.13, 0.06), 0.4)
    floor = box("WalkableFloor", (0, 0, -0.25), (12, 8, 0.5), stone)
    wall = box("TraversalBarrier", (0, 0, 1.1), (0.6, 4, 2.2), stone)

    # Four authored points, one procedural geometry recipe. Explicitly realize
    # instances before export so downstream collision can use ordinary meshes.
    authored_points = [(-5, -3.4, 0.6), (-5, 3.4, 0.6),
                       (5, -3.4, 0.6), (5, 3.4, 0.6)]
    points = bpy.data.meshes.new("PostPositions")
    points.from_pydata(authored_points, [], [])
    points.update()
    posts = bpy.data.objects.new("ProceduralPosts", points)
    bpy.context.collection.objects.link(posts)
    group = bpy.data.node_groups.new("PostRecipe", "GeometryNodeTree")
    group.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    group.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    inp = group.nodes.new("NodeGroupInput")
    output = group.nodes.new("NodeGroupOutput")
    cube = group.nodes.new("GeometryNodeMeshCube")
    cube.inputs["Size"].default_value = (0.45, 0.45, 1.2)
    inst = group.nodes.new("GeometryNodeInstanceOnPoints")
    realize = group.nodes.new("GeometryNodeRealizeInstances")
    set_mat = group.nodes.new("GeometryNodeSetMaterial")
    set_mat.inputs["Material"].default_value = trim
    group.links.new(inp.outputs["Geometry"], inst.inputs["Points"])
    group.links.new(cube.outputs["Mesh"], inst.inputs["Instance"])
    group.links.new(inst.outputs["Instances"], realize.inputs["Geometry"])
    group.links.new(realize.outputs["Geometry"], set_mat.inputs["Geometry"])
    group.links.new(set_mat.outputs["Geometry"], output.inputs["Geometry"])
    mod = posts.modifiers.new("ProceduralPostRecipe", "NODES")
    mod.node_group = group

    graph = bpy.context.evaluated_depsgraph_get()
    rows = []
    for obj in (floor, wall, posts):
        evaluated = obj.evaluated_get(graph)
        mesh = evaluated.to_mesh()
        try:
            mesh.calc_loop_triangles()
            rows.append({"name": obj.name, "source_vertices": len(obj.data.vertices),
                         "evaluated_vertices": len(mesh.vertices),
                         "evaluated_triangles": len(mesh.loop_triangles)})
        finally:
            evaluated.to_mesh_clear()
    assert rows[2]["source_vertices"] == 4
    assert rows[2]["evaluated_vertices"] == 32 and rows[2]["evaluated_triangles"] == 48, rows
    source = out / "world.blend"
    glb = out / "world.glb"
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    before = sha(source)

    # The editable source keeps the Geometry Nodes recipe. The transport asset
    # deliberately separates visual repetition from collision/navigation:
    # four linked visual objects share one mesh datablock, while floor/barrier
    # remain the only collision proxy candidates downstream.
    prototype, visual_instances = make_visual_export_instances(authored_points, trim)
    assert len(visual_instances) == 4
    assert len({id(obj.data) for obj in visual_instances}) == 1
    bpy.ops.object.select_all(action="DESELECT")
    for obj in (floor, wall, *visual_instances):
        obj.hide_set(False)
        obj.select_set(True)
    bpy.context.view_layer.objects.active = floor
    result = bpy.ops.export_scene.gltf(
        filepath=str(glb),
        export_format="GLB",
        export_apply=True,
        use_selection=True,
        export_extras=True,
    )
    assert "FINISHED" in result
    assert glb.is_file() and glb.stat().st_size > 0 and sha(source) == before
    for obj in visual_instances:
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.objects.remove(prototype, do_unlink=True)
    assert sha(source) == before

    report = {"schema": "colony.world-handoff.blender.v2", "blender_version": list(bpy.app.version),
              "source_sha256": before, "glb_sha256": sha(glb), "objects": rows,
              "glb_bytes": glb.stat().st_size,
              "collision_proxy_names": ["WalkableFloor", "TraversalBarrier"],
              "visual_instance_prefix": "VisualPost_",
              "visual_instances": len(authored_points),
              "visual_unique_meshes": 1,
              "source_geometry_nodes_preserved": True,
              "scope": "editable_gn_source_plus_shared_visual_instances_and_collision_proxy_transport_not_render_or_runtime"}
    with (out / "blender-report.json").open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2, allow_nan=False)
    print(json.dumps(report))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output-dir", type=Path, required=True)
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if not args.output_dir.is_absolute():
        p.error("output directory must be absolute")
    args.output_dir.mkdir(parents=True, exist_ok=False)
    build(args.output_dir)


if __name__ == "__main__":
    main()
