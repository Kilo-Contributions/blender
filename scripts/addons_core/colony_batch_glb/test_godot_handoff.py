"""Native Blender -> colony batch exporter -> Godot GLTFDocument metrology.

Use an isolated trusted fixture; output must be a NEW absolute directory.
No production scenes, downloads, installation or rendering. Retain artifacts.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess


def require(ok, label):
    if not ok:
        raise AssertionError(label)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def close(actual, expected):
    return len(actual) == len(expected) and all(
        math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-5)
        for a, b in zip(actual, expected))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--blender", required=True, type=Path)
    p.add_argument("--godot", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--slot", type=Path, help="Existing Windows shared heavy-process slot")
    a = p.parse_args()
    blender = a.blender.resolve(strict=True)
    godot = a.godot.resolve(strict=True)
    slot = a.slot.resolve(strict=True) if a.slot else None
    if os.name == "nt" and slot is None:
        p.error("Windows colony runs require --slot")
    if not a.output.is_absolute():
        p.error("output must be absolute and new")
    root = a.output
    root.mkdir()
    inputs = root / "input"
    inputs.mkdir()
    exports = root / "export"
    exports.mkdir()
    project = root / "godot"
    project.mkdir()
    scripts = Path(__file__).resolve().parent
    source = inputs / "fixture.blend"
    maker = root / "make_fixture.py"
    maker.write_text(
        "import bpy\n"
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        "def box(name, dimensions, location, material):\n"
        "    bpy.ops.mesh.primitive_cube_add()\n"
        "    obj = bpy.context.object\n"
        "    obj.name = name\n"
        "    for v in obj.data.vertices:\n"
        "        for i in range(3): v.co[i] *= dimensions[i] / 2\n"
        "    obj.location = location\n"
        "    mat = bpy.data.materials.new(material)\n"
        "    mat.use_nodes = True\n"
        "    mat.node_tree.nodes.get('Principled BSDF').inputs['Roughness'].default_value = 0.37\n"
        "    obj.data.materials.append(mat)\n"
        "    return obj\n"
        "hull = box('Hull', (2, 4, 6), (3, 4, 5), 'HullMaterial')\n"
        "fin = box('Fin', (1, 2, 3), (0, 0, 0), 'FinMaterial')\n"
        "fin.parent = hull\n"
        "fin.location = (2, 1, -1)\n"
        f"bpy.ops.wm.save_as_mainfile(filepath={str(source)!r})\n",
        encoding="utf-8")
    (project / "project.godot").write_text(
        'config_version=5\n[application]\nconfig/name="ColonyHandoffFixture"\n',
        encoding="utf-8")

    def run(label, binary, argv, expected=0):
        cmd = [str(binary), *argv]
        if slot:
            cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                   str(slot), "-Exe", str(binary), "-WaitMin", "0.25",
                   "-TimeoutMin", "2", "-ArgLine", " " + subprocess.list2cmdline(argv)]
        result = subprocess.run(cmd, capture_output=True, timeout=155, check=False)
        (root / (label + ".stdout")).write_bytes(result.stdout)
        (root / (label + ".stderr")).write_bytes(result.stderr)
        require(result.returncode == expected,
                f"{label}: exit {result.returncode} expected {expected}; "
                f"{result.stdout[-1400:]!r} {result.stderr[-1400:]!r}")
        print("PASS " + label, flush=True)

    base = ["--background", "--factory-startup", "--disable-autoexec",
            "--python-exit-code", "3"]
    run("manufacture", blender, base + ["--python", str(maker)])
    source_hash = sha(source)
    inventory = root / "source.json"
    run("source_inspect", blender, base + [str(source), "--python",
        str(scripts / "inspect_source.py"), "--", "--output", str(inventory)])
    inv = read(inventory)
    require(inv["schema"] == "colony.blender.source-inspection.v1", "source schema")
    require(inv["object_count"] == 2 and inv["unique_mesh_count"] == 2
            and not inv["truncated"], "source inventory")
    require(inv["source_sha256"] == source_hash, "source digest")
    run("batch_export", blender, base + ["--python", str(scripts / "cli.py"),
        "--", "--input-dir", str(inputs), "--output-dir", str(exports)])
    batch = read(exports / "batch_receipt.json")
    require(batch["denominator"] == {"found": 1, "processed_ok": 1, "failed": 0}, "batch denominator")
    qa = read(exports / "fixture.qa.json")
    require(qa["counts"]["triangles"] == 24, "export triangles")
    glb = exports / "fixture.glb"
    glb_hash = sha(glb)
    native = root / "godot.json"
    godot_args = ["--headless", "--rendering-method", "gl_compatibility",
                  "--audio-driver", "Dummy", "--path", str(project),
                  "--script", str(scripts / "godot_handoff_probe.gd"), "--"]
    run("godot_handoff", godot, godot_args + [str(glb), str(native)])
    receipt = read(native)
    require(receipt["schema"] == "colony.godot.glb-handoff.v1", "native schema")
    require(receipt["glb_sha256"] == glb_hash and receipt["source_unchanged"], "GLB identity")
    require(receipt["mesh_count"] == 2, "native mesh count")
    rows = {row["name"]: row for row in receipt["meshes"]}
    require(set(rows) == {"Hull", "Fin"}, "named meshes")
    require(rows["Fin"]["parent"] == "Hull", "parent-child transform")
    require(sum(row["triangles"] for row in rows.values()) == 24, "native triangles")
    for name, size, center, material in [
        ("Hull", [2, 6, 4], [3, 5, -4], "HullMaterial"),
        ("Fin", [1, 3, 2], [5, 4, -5], "FinMaterial"),
    ]:
        row = rows[name]
        require(close(row["size"], size), f"{name} axis/size {row}")
        require(close(row["center"], center), f"{name} transform {row}")
        require(material in row["materials"], f"{name} material {row}")
    require(sha(source) == source_hash and sha(glb) == glb_hash, "artifact mutation")
    result = {"schema": "colony.cross-engine-handoff.v1",
              "blender_version": inv["blender_version"], "godot_engine": receipt["engine"],
              "source_sha256": source_hash, "glb_sha256": glb_hash,
              "source_report_sha256": sha(inventory), "native_report_sha256": sha(native),
              "batch_denominator": batch["denominator"], "meshes": receipt["meshes"],
              "triangles": 24, "render_proof": False, "passed": True}
    with (root / "handoff_receipt.json").open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, allow_nan=False)
        out.write("\n")
    print(json.dumps(result, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
