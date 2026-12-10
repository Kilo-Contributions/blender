# Colony Batch GLB Export

Colony-only Blender addon (Kilo-Contributions/blender fork,
branch `colony/5.3.0/batch-glb-export`, cut from tag `v5.3.0`).
It batch-exports a directory of `.blend` scenes — or round-trips `.glb`
files — to GLB, and writes a QA metadata JSON (`<stem>.qa.json`) alongside
each GLB, plus a `batch_receipt.json` for the whole run.

## Why this exists

The colony's asset pipeline (Foundry: hundreds of GLBs) had no
machine-readable QA at export time: triangle counts and PBR material /
texture inventories were audited by hand after the fact. This patch puts
the QA where the export happens, so the verification fabric can consume
it without scraping logs or re-parsing files.

## Implementation shape

Pure Python, no C++ rebuild. The glTF exporter (`io_scene_gltf2`) and the
mesh evaluation the QA counts rely on are already Python-accessible, so
an engine rebuild would buy nothing here; the addon is the minimal,
reviewable shape. A fork-built Blender binary is therefore NOT required
to use it — any Blender 5.3.x (including the stock 5.3.0/5.3.1) runs it —
but it ships in the fork so every colony build carries it.

## Placement

`scripts/addons_core/colony_batch_glb/`. In Blender 5.3 the in-repo addon
directory is `scripts/addons_core` (`scripts/addons_contrib` does not
exist in the main repo; contrib addons live in a separate repo). The
addon is disabled by default; the CLI entry enables it explicitly, and
editor users enable it in Preferences like any other addon.

## Files

- `__init__.py` — addon, operator `colony.batch_glb_export`
  (File > Export > Colony Batch GLB (+QA)), QA collection, batch runner.
- `cli.py` — headless entry: `blender --background --python cli.py -- ...`.

## Usage

```sh
blender --background --python cli.py -- \
  --input-dir <dir-of-.blend> --output-dir <out>
blender --background --python cli.py -- \
  --input-dir <dir-of-.glb> --output-dir <out> --import-glb
```

Options: `--recursive` mirrors the input tree into the output dir.
Exit code 0 only when every found file exported; 1 on any failure or
on an empty batch (zero files found is a failure, not a pass).

## QA JSON schema (`colony-batch-glb-qa/1`)

- `source`: input path, kind (`blend` | `glb`), stem.
- `blender`: Blender + addon versions. `exported_at_utc`.
- `output_glb`, `output_glb_bytes`.
- `counts`: objects, mesh_objects, **triangles**, vertices, materials, images.
  `triangles` is the count in the **written GLB** (parsed from the file
  after export, so it agrees with the file by construction); the scene
  sum lives in `scene_triangles` (every instance counted — scatter scenes
  instance a few meshes dozens of times, so the scene sum is much larger
  than the file count). `mesh_datablocks` / `mesh_instances` record the
  instancing. `output_glb_inventory` carries the file's own inventory
  (triangles, materials + names, images + names) parsed from the GLB.
- `objects[]`: per mesh object — name, triangles, vertices, materials.
  Triangle counts come from the **evaluated** depsgraph mesh
  (`calc_loop_triangles`), i.e. the same geometry the exporter writes
  with `export_apply=True`.
- `materials[]`: per material — Principled BSDF socket images
  (`base_color`, `metallic`, `roughness`, `normal`, `emission`) by image
  datablock name (+ file basename for base color), and the material's
  image list. The walk follows Mix (Legacy), Bump, Normal Map, Math,
  Hue/Saturation, Bright/Contrast, Gamma, Invert and curve nodes to reach
  the image texture. Materials on no mesh object are listed with
  `unused_by_any_mesh_object: true` (the exporter writes only used
  materials, so the file inventory is smaller by exactly that count).
- `pbr`: totals + `texture_slots_populated` counts per slot, plus
  `image_details[]` — per referenced image: name, file, `exists_on_disk`,
  `packed`, width, height. Foundry .blends reference `//textures/*.png`
  files that are not on disk; the exporter writes a single placeholder
  image named `Image` for those, which the QA makes explicable instead
  of mysterious.
- `export_settings`: `{format: GLB, apply_modifiers: true}`.

`batch_receipt.json` (`colony-batch-glb-receipt/1`) records the
denominator — `found` / `processed_ok` / `failed` — and per-file status.

## Provenance

Colony work, 2026-12-10, fork-patch lane 3 of 3 (Keath picked all three
first patches in tandem, 08:08 CST). Spec: FORK-OPS.md, "Colony batch-GLB
export". One concern per branch; no changes outside this addon directory.
Prefer-upstream note: the addon is colony-specific (colony QA schema),
so it is marked colony-only rather than proposed upstream; the general
pattern (structured export QA) could be proposed upstream separately.

## Licensing

Blender is GNU GPL v2. Internal colony use of a build carrying this
addon is fine. Do NOT distribute a modified Blender binary outside the
colony without the GPL source offer.
