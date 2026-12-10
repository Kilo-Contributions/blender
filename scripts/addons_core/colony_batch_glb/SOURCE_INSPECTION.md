# Colony source scene inventory

For trusted files only, run `blender --background --factory-startup --disable-autoexec INPUT.blend --python-exit-code 3 --python ABSOLUTE_INSPECT_SCRIPT -- --output ABSOLUTE_NEW_JSON_PATH`. Use isolated workers; disable auto-execution before file loading. Inspects saved active-scene objects, base mesh counts (unique datablocks), hierarchy, modifiers, constraints, armature bones, file-wide images and action frame ranges. No saved source modifications, no exports, no evaluated geometry, no render proof. Missing single-file images identified; sequence, movie and UDIM availability not checked. Output is exclusive and explicit about row truncation. Empty or truncated inventory is a nonzero exit with the report retained. `--python-exit-code` is required to surface script exceptions. No C++ rebuild required. Native qualification required.

The JSON also records source transforms, mesh edge/loop/UV/color/shape-key/vertex-group counts, modifier viewport/render flags, and advisory `issues` for zero/negative/nonuniform scale, empty meshes, missing UVs, armature modifiers without targets, and missing external single-file images. Advisory issues do not make inspection fail; truncation and an empty active scene still do. These are source-readiness signals only, not evaluated-geometry, deformation, export, render, topology-quality, or aesthetic proof.

## Cross-engine metrology canary

`python test_godot_handoff.py --blender ABSOLUTE_BLENDER --godot ABSOLUTE_GODOT --output ABSOLUTE_NEW_DIRECTORY` (Windows colony: add `--slot C:\dev\tools\colony\godot_slot.ps1`). Manufactures a disposable asymmetric two-mesh `.blend`, calls the existing source inspector and batch exporter, then loads the actual GLB using Godot `GLTFDocument` in an isolated fixture project. Checks nonzero batch denominator, 24 triangles, named materials, parent-child relationship, world-space centers and dimensions across Z-up/Y-up conversion, and source/artifact hash stability. Retains the blend, GLB, native reports, logs and final receipt. Tests headless resource loading, not editor import settings, renderer quality or gameplay. No engine rebuild required; engine pins and native build identity remain separate qualification conditions.


## Policy gate

Keep measurement separate from acceptance. The Blender-side inspector reports source facts; `asset_accept.py` consumes that JSON plus an explicit per-asset policy and never opens Blender:

```sh
python asset_accept.py --report source.json --policy hero_character.policy.json --output acceptance.json
```

Policy schema `colony.blender.asset-policy/v1` can bound object, vertex, polygon, image, action, bone and image-dimension counts; require complete inventory, UVs or an armature; restrict object types; and forbid named source issue codes. Unknown policy keys are errors so typos cannot silently weaken a budget. A PASS receipt is `colony.blender.asset-acceptance/v1` with `promotion_authority=false`; evaluated geometry, deformation, GLB export, Godot import, runtime rendering, collision, animation playback, performance, visual quality and artistic acceptance remain explicitly unverified. This lets each game/asset class own its budget without baking arbitrary colony-wide limits into Blender.

Rotation inventory records `rotation_mode` plus only the active representation: Euler values for Euler modes, quaternion values for `QUATERNION`, or axis-angle values for `AXIS_ANGLE`. Scale readiness records base `scale`, `delta_scale`, and componentwise `effective_local_scale`; zero/mirrored/nonuniform advisories use the effective local scale Blender applies before constraints/modifiers.
