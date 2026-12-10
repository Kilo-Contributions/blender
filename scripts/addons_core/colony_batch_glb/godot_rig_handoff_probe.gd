extends SceneTree
## Cross-engine rig/animation handoff fixture. Trusted generated GLB only.
func _initialize() -> void:
	call_deferred("_run")

func _walk(node: Node, skeletons: Array, meshes: Array, animations: Array) -> void:
	if node is Skeleton3D:
		var skeleton := node as Skeleton3D
		var bones: Array = []
		for i in range(skeleton.get_bone_count()):
			bones.append({
				"name": String(skeleton.get_bone_name(i)),
				"parent": skeleton.get_bone_parent(i),
			})
		skeletons.append({
			"name": String(skeleton.name),
			"path": String(skeleton.get_path()),
			"bone_count": skeleton.get_bone_count(),
			"bones": bones,
		})
	if node is MeshInstance3D and node.mesh != null:
		var mesh_node := node as MeshInstance3D
		var skin_ref := mesh_node.get_skin_reference()
		var bind_count := 0
		if skin_ref != null:
			var skin := skin_ref.get_skin()
			if skin != null:
				bind_count = skin.get_bind_count()
		meshes.append({
			"name": String(mesh_node.name),
			"skeleton_path": String(mesh_node.skeleton),
			"skin_bind_count": bind_count,
			"has_skin_reference": skin_ref != null,
		})
	if node is AnimationPlayer:
		var player := node as AnimationPlayer
		for animation_name in player.get_animation_list():
			var animation := player.get_animation(animation_name)
			if animation == null:
				continue
			var tracks: Array = []
			for track in range(animation.get_track_count()):
				tracks.append(String(animation.track_get_path(track)))
			animations.append({
				"player": String(player.name),
				"name": String(animation_name),
				"length": animation.length,
				"track_count": animation.get_track_count(),
				"tracks": tracks,
			})
	for child in node.get_children(true):
		if child is Node:
			_walk(child, skeletons, meshes, animations)

func _run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2 or not args[0].is_absolute_path() or not args[1].is_absolute_path() or FileAccess.file_exists(args[1]):
		quit(2)
		return
	var glb_path := String(args[0])
	var output_path := String(args[1])
	var before := FileAccess.get_sha256(glb_path)
	if before.length() != 64:
		quit(1)
		return
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_file(glb_path, state)
	if err != OK:
		printerr("GLB import failed: ", err)
		quit(1)
		return
	var scene := doc.generate_scene(state)
	if scene == null:
		quit(1)
		return
	root.add_child(scene)
	await process_frame

	var skeletons: Array = []
	var meshes: Array = []
	var animations: Array = []
	_walk(scene, skeletons, meshes, animations)
	var skinned := meshes.filter(func(row): return bool(row["has_skin_reference"]) and int(row["skin_bind_count"]) > 0)
	var unchanged := FileAccess.get_sha256(glb_path) == before
	var report := {
		"schema": "colony.godot.rig-handoff.v1",
		"engine": Engine.get_version_info(),
		"glb_sha256": before,
		"source_unchanged": unchanged,
		"skeleton_count": skeletons.size(),
		"skeletons": skeletons,
		"mesh_count": meshes.size(),
		"skinned_mesh_count": skinned.size(),
		"meshes": meshes,
		"animation_count": animations.size(),
		"animations": animations,
		"runtime_render_proof": false,
	}
	var output := FileAccess.open(output_path, FileAccess.WRITE)
	if output == null:
		scene.free()
		quit(2)
		return
	output.store_string(JSON.stringify(report) + "\n")
	output.flush()
	var write_error := output.get_error()
	output.close()
	scene.free()
	var complete := not skeletons.is_empty() and not skinned.is_empty() and not animations.is_empty()
	quit(0 if write_error == OK and unchanged and complete else 1)
