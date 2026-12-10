# Colony Batch GLB Export -- headless CLI entry.
#
# Usage (colony headless shape):
#   blender --background --python <fork>/scripts/addons_core/colony_batch_glb/cli.py \
#       -- --input-dir <dir> --output-dir <dir> [--import-glb] [--recursive]
#
# The CLI imports the colony_batch_glb addon package (the directory this
# file lives in), registers it, enables the bundled glTF exporter, and
# runs the batch. Exit code 0 when every file processed, 1 otherwise
# (including zero files found -- an empty batch is a failure, not a pass).

import argparse
import os
import sys

# Make the addon package importable: its parent is scripts/addons_core.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import colony_batch_glb  # noqa: E402
import bpy  # noqa: E402


def main(argv):
    parser = argparse.ArgumentParser(
        description="Colony batch GLB export with QA metadata."
    )
    parser.add_argument("--input-dir", required=True,
                        help="Directory of .blend files (or .glb with --import-glb).")
    parser.add_argument("--output-dir", required=True,
                        help="Directory for .glb + .qa.json outputs.")
    parser.add_argument("--import-glb", action="store_true",
                        help="Treat inputs as .glb: import, QA, re-export.")
    parser.add_argument("--recursive", action="store_true",
                        help="Walk the input directory recursively.")
    args = parser.parse_args(argv)

    colony_batch_glb.register()
    try:
        bpy.ops.preferences.addon_enable(module="io_scene_gltf2")
    except Exception as exc:
        colony_batch_glb.log("could not enable io_scene_gltf2: %s" % (exc,))

    receipt = colony_batch_glb.run_batch(
        args.input_dir,
        args.output_dir,
        import_glb=args.import_glb,
        recursive=args.recursive,
    )
    denom = receipt["denominator"]
    if denom["found"] == 0:
        colony_batch_glb.log("FAIL: no source files found in %s" % args.input_dir)
        return 1
    if denom["failed"] > 0:
        colony_batch_glb.log(
            "FAIL: %d of %d files failed" % (denom["failed"], denom["found"])
        )
        return 1
    colony_batch_glb.log(
        "PASS: %d of %d files exported with QA" % (denom["processed_ok"], denom["found"])
    )
    return 0


if __name__ == "__main__":
    # Blender passes its own args, then '--', then ours.
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = []
    sys.exit(main(argv))
