# Procedural world handoff lab

Run stock or fork Blender with `blender -b --factory-startup --disable-autoexec --python-exit-code 3 --python world_handoff_fixture.py -- --output-dir ABSOLUTE_NEW_DIRECTORY`.

The saved editable `.blend` keeps the four-point Geometry Nodes source recipe and proves its evaluated geometry through Blender's dependency graph. The transport GLB deliberately uses a different representation:
- `WalkableFloor` and `TraversalBarrier` are named collision/navigation proxy candidates.
- Four `VisualPost_XX` objects share one mesh datablock and are export-only visual instances.
- The original Geometry Nodes object is not exported as collision geometry.
- Source SHA-256 is recorded before transport generation and must remain unchanged after export.

This is the production lesson: preserve rich/procedural authoring in Blender, export repeated visual structure economically, and give Godot deliberate physics/navigation proxies instead of blindly turning every rendered triangle into collision.

The paired Godot lab consumes the exact GLB hash, verifies the shared visual mesh, collapses the four visual nodes into one `MultiMeshInstance3D`, creates trimesh collision only for the two named proxies, proves a ray through a visual post is collision-free, bakes navigation, verifies a blocked direct route and physically drives a `CharacterBody3D` around the barrier.

This tiny fixture is architecture proof, not artistic production or large-world performance proof. Large worlds should additionally cell visual batches for culling, maintain LOD/HLOD policy, budget collision proxies, and qualify import/runtime behavior on target hardware.

Pinned source reading remains anchored in Blender's dependency graph / evaluated mesh lifecycle. Blender 5.3's glTF exporter also exposes Geometry Nodes and GPU-instance export features, but this lab intentionally does not require runtime support for a particular glTF instancing extension; linked visual nodes are converted to Godot MultiMesh explicitly downstream.
