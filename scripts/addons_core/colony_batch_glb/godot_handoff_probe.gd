extends SceneTree
## Native GLTFDocument handoff fixture; no gameplay or render claims.
func _initialize() -> void:
	call_deferred("_run")

func _walk(node: Node, rows: Array) -> void:
	if node is MeshInstance3D and node.mesh != null:
		var mesh: Mesh = node.mesh
		var bounds: AABB = node.global_transform * node.get_aabb()
		var materials: Array = []
		var triangles := 0
		for i in range(mesh.get_surface_count()):
			var material := mesh.surface_get_material(i)
			if material != null:
				materials.append(material.resource_name)
			var arrays := mesh.surface_get_arrays(i)
			var indices = arrays[Mesh.ARRAY_INDEX]
			var vertices = arrays[Mesh.ARRAY_VERTEX]
			triangles += int((indices.size() if indices != null and not indices.is_empty() else vertices.size()) / 3)
		rows.append({"name":String(node.name), "parent":String(node.get_parent().name),
			"triangles":triangles, "materials":materials,
			"center": [bounds.get_center().x,bounds.get_center().y,bounds.get_center().z],
			"size":[bounds.size.x,bounds.size.y,bounds.size.z]})
	for child in node.get_children():
		_walk(child, rows)

func _run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2 or not args[0].is_absolute_path() or not args[1].is_absolute_path() or FileAccess.file_exists(args[1]):
		quit(2)
		return
	var before := FileAccess.get_sha256(args[0])
	if before.length() != 64:
		quit(1)
		return
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_file(args[0], state)
	if err != OK:
		printerr("GLB import failed: ", err)
		quit(1)
		return
	var scene := doc.generate_scene(state)
	if scene == null:
		quit(1)
		return
	root.add_child(scene)
	var rows: Array = []
	_walk(scene, rows)
	var unchanged := FileAccess.get_sha256(args[0]) == before
	var report := {"schema":"colony.godot.glb-handoff.v1","engine":Engine.get_version_info(),
		"glb_sha256":before,"source_unchanged":unchanged,"mesh_count":rows.size(),
		"meshes":rows,"runtime_render_proof":false}
	var output := FileAccess.open(args[1], FileAccess.WRITE)
	if output == null:
		scene.free()
		quit(2)
		return
	output.store_string(JSON.stringify(report) + "\n")
	output.flush()
	var write_error := output.get_error()
	output.close()
	scene.free()
	quit(0 if write_error == OK and unchanged and not rows.is_empty() else 1)
