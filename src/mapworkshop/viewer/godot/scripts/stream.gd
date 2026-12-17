## Streaming the view to the picture server (render.godot.PictureServer.stream): every frame drawn goes over the link
## as a JPEG, tagged with the camera it was drawn from, so a page can show the engine's picture live and draw its own
## tools over it with that same camera.
##
## Each drawn frame is read back from the graphics card without waiting for it (texture_get_data_async; get_image(),
## which stalls a frame, where the viewport's format is not plain 8-bit RGBA), encoded on a worker thread and sent
## as a frame message: its JSON line, then its bytes. At most IN_FLIGHT frames are being read or encoded at once;
## a frame drawn while they are busy is skipped, so a slow encoder lowers the frame rate rather than adding lag.
class_name Streamer
extends RefCounted

const IN_FLIGHT := 4

var on := false
## Shots are being taken (PictureServer.picture): no frames meanwhile.
var paused := false
var quality := 0.7
## The camera's number from the page (its camera message), sent back with the frames drawn from it.
var camera := 0
var sent := 0

var _link: Link
var _viewport: Viewport
var _busy := 0
var _async := true


func _init(link: Link, viewport: Viewport) -> void:
	_link = link
	_viewport = viewport
	RenderingServer.frame_post_draw.connect(_drawn)


func start(fps: int, picture_quality: float) -> void:
	on = true
	quality = clampf(picture_quality, 0.3, 0.95)
	Engine.max_fps = fps


func stop() -> void:
	on = false


func _drawn() -> void:
	if not on or paused or _busy >= IN_FLIGHT:
		return
	var tagged := camera
	var texture := _viewport.get_texture()
	var size := Vector2i(_viewport.get_visible_rect().size)
	if _async:
		var rd := RenderingServer.get_rendering_device()
		var rid := RenderingServer.texture_get_rd_texture(texture.get_rid())
		if rd != null and rid.is_valid():
			var format := rd.texture_get_format(rid)
			if format.format in [RenderingDevice.DATA_FORMAT_R8G8B8A8_UNORM, RenderingDevice.DATA_FORMAT_R8G8B8A8_SRGB]:
				var w := format.width
				var h := format.height
				_busy += 1
				var error := rd.texture_get_data_async(rid, 0, func(data: PackedByteArray) -> void:
					_encode_later(Image.create_from_data(w, h, false, Image.FORMAT_RGBA8, data), tagged))
				if error == OK:
					return
				_busy -= 1
		print("VIEWER stream: reading frames back the slow way (get_image)")
		_async = false
	_busy += 1
	var image := texture.get_image()
	if image == null or image.get_size() != size:
		_busy -= 1
		return
	_encode_later(image, tagged)


func _encode_later(image: Image, tagged: int) -> void:
	WorkerThreadPool.add_task(_encode.bind(image, tagged))


func _encode(image: Image, tagged: int) -> void:
	if image.get_format() != Image.FORMAT_RGB8:
		image.convert(Image.FORMAT_RGB8)
	var data := image.save_jpg_to_buffer(quality)
	_send.call_deferred(data, image.get_width(), image.get_height(), tagged)


func _send(data: PackedByteArray, w: int, h: int, tagged: int) -> void:
	_busy -= 1
	if not on:
		return
	sent += 1
	_link.send_bytes({"type": "frame", "camera": tagged, "w": w, "h": h, "n": sent, "bytes": data.size()}, data)
