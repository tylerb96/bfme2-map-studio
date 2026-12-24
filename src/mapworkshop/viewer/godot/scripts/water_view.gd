## The map's standing water as the game draws it at High (water_view.gdshader), in place of OpenBFME's flat sheet: the
## scene's `water` (render/water_look.py) gives each area's look, and a second camera, the shown one mirrored about the
## water, draws what the water reflects. As in the game that is the sky dome and the objects, not the ground.
class_name WaterView
extends Node

const SHADER := preload("res://shaders/water_view.gdshader")
const TERRAIN_LAYER := 1 << 1        # the ground, water and roads: seen by every camera but the mirrored one
const TEXTURES := {"bump": "bump_tex", "env": "env_tex", "wave": "wave_tex", "depths": "lut_tex"}

var _mirror: SubViewport
var _camera: Camera3D
var _materials: Array[ShaderMaterial] = []
var _root: Node3D
var _height := 0.0
var clock := 0.0                     # the viewer's
var still := false                   # a picture is being taken: the mirror as sharp as the picture, not half its size


func _init() -> void:
	process_priority = 1000            # after the viewer has placed its camera


## The water of a map just built. `data`: the scene's water or null (OpenBFME's own sheet stays); `lighting`: the object
## builder's {ambient, diffuse, direction}.
func build(root: Node3D, data: Variant, folder: String, lighting: Dictionary) -> void:
	clear()
	var water: Node3D = root.get_node_or_null("StandingWater") if root != null else null
	if data == null or water == null or water.get_child_count() != data.areas.size():
		return                                         # an area that did not build: which look is whose is not known
	_root = root
	var textures := {}
	for i in data.areas.size():
		var look: Dictionary = data.areas[i]
		var material := ShaderMaterial.new()
		material.shader = SHADER
		material.render_priority = (water.get_child(i) as MeshInstance3D).mesh.surface_get_material(0).render_priority
		for key in look:
			if TEXTURES.has(key):
				if look[key] != null:
					if not textures.has(look[key]):
						textures[look[key]] = _texture(folder.path_join(look[key]))
					material.set_shader_parameter(TEXTURES[key], textures[look[key]])
			elif look[key] is Array:
				material.set_shader_parameter(key, Vector3(look[key][0], look[key][1], look[key][2]))
			elif key != "height":
				material.set_shader_parameter(key, look[key])
		material.set_shader_parameter("opaque_depth", data.opaque_depth)
		material.set_shader_parameter("deep_alpha", data.deep_alpha)
		material.set_shader_parameter("mirrors", data.mirrors)
		if not lighting.is_empty():
			material.set_shader_parameter("sun_direction", lighting.direction)
			material.set_shader_parameter("sun_colour", Vector3(lighting.diffuse.r, lighting.diffuse.g, lighting.diffuse.b))
			material.set_shader_parameter("ambient", Vector3(lighting.ambient.r, lighting.ambient.g, lighting.ambient.b))
		(water.get_child(i) as MeshInstance3D).material_override = material
		_materials.append(material)
	if data.mirrors:
		_height = float(data.areas[0].height)
		_build_mirror()


func _texture(path: String) -> ImageTexture:
	var image := Image.load_from_file(path)
	if image == null:
		return null
	image.generate_mipmaps()
	return ImageTexture.create_from_image(image)


func _build_mirror() -> void:
	for node in _root.find_children("*", "VisualInstance3D", true, false):
		(node as VisualInstance3D).layers = TERRAIN_LAYER
	_mirror = SubViewport.new()
	_mirror.transparent_bg = true
	_mirror.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	_mirror.msaa_3d = Viewport.MSAA_DISABLED
	_camera = Camera3D.new()
	_camera.cull_mask = 0xFFFFF & ~TERRAIN_LAYER
	_mirror.add_child(_camera)
	add_child(_mirror)
	_camera.make_current()
	for material in _materials:
		material.set_shader_parameter("mirror_tex", _mirror.get_texture())


func clear() -> void:
	_materials.clear()
	_root = null
	if _mirror != null:
		_mirror.queue_free()
		_mirror = null
		_camera = null


## The clock and the mirrored camera, after everything else has moved.
func _process(_delta: float) -> void:
	for material in _materials:
		material.set_shader_parameter("time", clock)
	if _mirror == null:
		return
	var shown := is_instance_valid(_root) and _root.is_visible_in_tree() and (_root.get_node("StandingWater") as Node3D).visible
	_mirror.render_target_update_mode = SubViewport.UPDATE_ALWAYS if shown else SubViewport.UPDATE_DISABLED
	var main := get_viewport().get_camera_3d()
	if not shown or main == null:
		return
	var size := Vector2i(get_viewport().get_visible_rect().size / (1.0 if still else 2.0)).maxi(2)
	if _mirror.size != size:
		_mirror.size = size
	var at := main.global_transform
	# Mirrored in the water, its own up turned over so that it stays a rotation: the picture comes out upside down.
	var basis := at.basis
	for axis in 3:
		var v := basis[axis]
		basis[axis] = Vector3(v.x, -v.y, v.z) * (-1.0 if axis == 1 else 1.0)
	_camera.global_transform = Transform3D(basis, Vector3(at.origin.x, 2.0 * _height - at.origin.y, at.origin.z))
	_camera.projection = main.projection
	_camera.keep_aspect = main.keep_aspect
	_camera.fov = main.fov
	_camera.size = main.size
	_camera.near = main.near
	_camera.far = main.far
	_camera.h_offset = main.h_offset
	_camera.v_offset = -main.v_offset
