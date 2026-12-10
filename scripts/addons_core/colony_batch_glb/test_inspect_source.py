"""Native regression runner for the colony source .blend inspector.

Run with host Python: python test_inspect_source.py --blender /absolute/blender
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", required=True, type=Path)
    args = parser.parse_args()
    blender = args.blender.resolve(strict=True)
    inspector = Path(__file__).with_name("inspect_source.py").resolve(strict=True)
    prefix = [str(blender), "--background", "--factory-startup", "--disable-autoexec"]
    with tempfile.TemporaryDirectory(prefix="colony-blend-test-") as tmp:
        root = Path(tmp)
        source = root / "fixture.blend"
        maker = root / "make.py"
        maker.write_text(
            "import bpy\n"
            "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
            "bpy.ops.mesh.primitive_cube_add()\n"
            "a = bpy.context.object\n"
            "a.name = 'SourceMesh'\n"
            "a.modifiers.new('Detail', 'SUBSURF')\n"
            "a.data.materials.append(bpy.data.materials.new('PBRFixture'))\n"
            "a.keyframe_insert(data_path='location', frame=1)\n"
            "a.location.x = 2\n"
            "a.keyframe_insert(data_path='location', frame=24)\n"
            "c = a.copy()\n"
            "c.data = a.data\n"
            "c.name = 'SharedMesh'\n"
            "bpy.context.collection.objects.link(c)\n"
            "c.parent = a\n"
            "c.rotation_mode = 'QUATERNION'\n"
            "c.rotation_quaternion = (0.9238795, 0.0, 0.3826834, 0.0)\n"
            "c.delta_scale = (0.0, 1.0, -2.0)\n"
            "bpy.ops.object.armature_add()\n"
            "r = bpy.context.object\n"
            "r.name = 'Rig'\n"
            "r.rotation_mode = 'AXIS_ANGLE'\n"
            "r.rotation_axis_angle = (0.5, 0.0, 0.0, 1.0)\n"
            "i = bpy.data.images.new('MissingTexture', width=4, height=4)\n"
            "i.source = 'FILE'\n"
            "i.filepath = '//missing.png'\n"
            "i.use_fake_user = True\n"
            f"bpy.ops.wm.save_as_mainfile(filepath={str(source)!r})\n",
            encoding="utf-8",
        )

        def run(cmd, expected):
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if result.returncode != expected:
                raise AssertionError((cmd, result.returncode, result.stdout, result.stderr))
            return result

        run(prefix + ["--python-exit-code", "3", "--python", str(maker)], 0)
        before = hashlib.sha256(source.read_bytes()).hexdigest()

        def inspect(src, output, expected):
            run(prefix + [str(src), "--python-exit-code", "3", "--python", str(inspector),
                          "--", "--output", str(output)], expected)
            return json.loads(output.read_text(encoding="utf-8"))

        output = root / "report.json"
        report = inspect(source, output, 0)
        assert report["schema"] == "colony.blender.source-inspection.v1"
        assert report["object_count"] == 3
        assert report["object_types"] == {"ARMATURE": 1, "MESH": 2}
        assert report["unique_mesh_count"] == 1 and report["unique_mesh_vertices"] == 8
        assert report["unique_mesh_polygons"] == 6
        rows = {row["name"]: row for row in report["objects"]}
        assert rows["SharedMesh"]["parent"] == "SourceMesh"
        assert rows["SharedMesh"]["rotation_mode"] == "QUATERNION"
        assert rows["SharedMesh"]["rotation_euler"] is None
        assert all(abs(a - b) < 1e-6 for a, b in zip(
            rows["SharedMesh"]["rotation_quaternion"], [0.9238795, 0.0, 0.3826834, 0.0]))
        assert rows["SharedMesh"]["delta_scale"] == [0.0, 1.0, -2.0]
        assert rows["SharedMesh"]["effective_local_scale"] == [0.0, 1.0, -2.0]
        shared_codes = {row["code"] for row in report["issues"] if row.get("object") == "SharedMesh"}
        assert {"zero_scale", "negative_scale", "nonuniform_scale"} <= shared_codes
        assert rows["SourceMesh"]["rotation_mode"] == "XYZ"
        assert rows["SourceMesh"]["rotation_euler"] == [0.0, 0.0, 0.0]
        assert rows["SourceMesh"]["rotation_quaternion"] is None
        assert rows["SourceMesh"]["materials"] == ["PBRFixture"]
        assert rows["SourceMesh"]["modifiers"][0]["type"] == "SUBSURF"
        assert rows["Rig"]["bone_count"] == 1
        assert rows["Rig"]["rotation_mode"] == "AXIS_ANGLE"
        assert rows["Rig"]["rotation_euler"] is None
        assert all(abs(a - b) < 1e-6 for a, b in zip(
            rows["Rig"]["rotation_axis_angle"], [0.5, 0.0, 0.0, 1.0]))
        assert report["actions"][0]["frame_range"] == [1.0, 24.0]
        assert report["images"][0]["availability"] == "missing"
        assert report["source_sha256"] == before and not report["truncated"]
        assert report["render_proof"] is False and report["evaluated_geometry"] is False
        assert hashlib.sha256(source.read_bytes()).hexdigest() == before
        print("PASS source inventory, shared geometry, rig, action, material, missing image")

        report_bytes = output.read_bytes()
        inspect(source, output, 3)
        assert output.read_bytes() == report_bytes
        print("PASS existing output and source preserved")

        empty = root / "empty.blend"
        maker.write_text(
            "import bpy\nbpy.ops.wm.read_factory_settings(use_empty=True)\n"
            f"bpy.ops.wm.save_as_mainfile(filepath={str(empty)!r})\n", encoding="utf-8",
        )
        run(prefix + ["--python-exit-code", "3", "--python", str(maker)], 0)
        empty_report = inspect(empty, root / "empty.json", 3)
        assert empty_report["object_count"] == 0 and empty_report["render_proof"] is False
        print("PASS empty inventory rejected with evidence")
    print("3/3 native source inspection cases passed")


if __name__ == "__main__":
    main()
