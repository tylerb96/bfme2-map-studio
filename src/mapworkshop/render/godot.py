"""Pictures of a map by the viewer (viewer/godot/) on OpenBFME's library, and
the scene it reads: mw render's pictures (render), the build's minimap and
mw battle's plots (top_picture), mw item's (shoot), and what `mw view` opens.

- A project's build goes into OpenBFME's user maps folder
  (native/openbfme.py, install_user_map()), where the library opens it by
  name; a stock map opens from RotWK's archives; any other map is copied into
  the user maps folder for the viewer (loose_map), as a Preview is (preview_map:
  the map with a weather preset or a sun, which the library draws as its file
  and map.ini say). remove_copies takes the copies out again.
- The scene, local/openbfme/scenes/<map>/: scene.json (the map, the camera,
  the shots to take, the View switches, what to check) and surface.f32, the
  visible surface (terrain raised to standing water) on the height map's
  samples, on which the viewer picks the ground.
- Pictures are shots (shoot): the viewer opens the map once on a hidden desktop
  of its own (debugger.run_hidden), so no window shows, and saves each view in
  turn; the walkability and the river strips come worked out in the scene.

A view (`--view`, the key=value words of `mw render --view`) is resolved here
(resolve) on the terrain's own heights, and the viewer puts its camera at the
eye and target it gets, so pixel() says where a map point lands. A view with
an aperture or an exposure is taken in Photo mode with its lens.
"""

import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

from mapworkshop import project
from mapworkshop.config import GAME_DATA, PROFILE, RENDERS
from mapworkshop.formats.map import Map
from mapworkshop.formats.terrain import Heights
from mapworkshop.mapkit.checks.analyze import records
from mapworkshop.mapkit.lines import inside
from mapworkshop.native import openbfme
from mapworkshop.render.camera import parse_view
from mapworkshop.render.photo import fov_from_focal
from mapworkshop.render.water_look import water_look

SCENES = openbfme.HOME/'scenes'
SIZE = (1600, 1000)
# Preview's choice when it shows the map as it is: the map's own weather and the weather's own sun, every object the
# map places drawn (not only what the game's tree and shrub buffers hold), the units too
OWN = dict(weather='map', sun='own', limits=False, units=True)
PREVIEW = ' studio preview'               # the name of a preview copy in the user maps folder: '<map> studio preview'
LOOSE = ' studio map'                     # and of a map that is neither a project's build nor in RotWK's archives
FOV = 50.0            # degrees across the width: the Edit camera's (orbit_camera.gd)


def starting_positions(m):
    """Numbered skirmish starts from the map's waypoint objects, in player order."""
    starts = []
    for obj in m.objects():
        name = next((value for key, _, value in obj['properties'] if key == 'waypointName'), '')
        match = re.fullmatch(r'Player_(\d+)_Start', str(name), re.IGNORECASE)
        if match:
            starts.append(dict(number=int(match[1]), x=float(obj['x']), y=float(obj['y'])))
    return sorted(starts, key=lambda start: start['number'])


class Surface(Heights):
    """The visible surface on the height map's samples: terrain heights, raised to each standing water area's level
    where the area covers a sample; `terrain` keeps the terrain's own, on which
    mw render resolves views."""

    def __init__(self, m):
        self.terrain = Heights.of(m)
        super().__init__(self.terrain.heights.copy(), self.terrain.border, self.terrain.playable)
        ys, xs = np.indices(self.heights.shape)
        xs, ys = (xs - self.border)*10.0, (ys - self.border)*10.0
        for area in records(m, 'StandingWaterAreas'):
            level = float(area['water_height'])
            covered = inside(area['points'], xs, ys) & (self.heights < level)
            self.heights[covered] = level


def source(name):
    """(map file, the name the viewer opens it by, whether it is a user map, its project or None) for a project, a
    stock map or any .map file. A project's build is the user map its build installs; a stock map opens from
    OpenBFME's RotWK archives under the RotWK profile; any other map (a BFME2 stock map, a loose file) is copied
    into the user maps folder as '<map> studio map' (loose_map), removed again with the copies (remove_copies)."""
    path = project.map_path(name)
    owner = project.for_map_file(path)
    if owner is not None:
        return path, owner.native_name, True, owner
    if PROFILE == 'rotwk' and path.resolve().is_relative_to((GAME_DATA/'maps').resolve()):
        return path, path.stem.lower(), False, None
    return path, loose_map(path), True, None


def loose_map(path):
    """A copy of the map at `path` in the user maps folder, with the map.ini and map.str beside it; its name."""
    copy = path.stem.lower() + LOOSE
    folder = openbfme.user_maps()/copy
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, folder/f'{copy}.map')
    for other in ('map.ini', 'map.str'):
        if path.with_name(other).is_file():
            shutil.copyfile(path.with_name(other), folder/other)
    return copy


def resolve(view, terrain, size):
    """A view (key=value words or a render.camera view) resolved as mw render resolves it on the terrain's heights:
    eye, target, the field of view across the width, roll, near and far, the Edit camera's orbit around the target,
    the lens (render.photo's settings: focal, aperture, focus, ev; with an aperture or an exposure the viewer opens in
    Photo mode) and the view-projection matrix it projects with."""
    view = parse_view(view.split()) if isinstance(view, str) else view
    if view.kind != 'orbit':
        raise RuntimeError('the Godot viewer takes orbit views (target=X,Y ...), not top views')
    camera = view.resolve(terrain, size[0]/size[1])
    eye, target = np.asarray(camera['eye'], float), np.asarray(camera['target'], float)
    offset = eye - target
    distance = float(np.linalg.norm(offset))
    return dict(eye=eye.tolist(), target=target.tolist(),
                fov=fov_from_focal(view.focal, camera['sensor']) if view.focal else float(view.fov),
                roll=float(view.roll or 0.0), near=float(camera['near']), far=float(camera['far']),
                # orbit_camera.gd's aim: orbit the target from the eye
                orbit=dict(x=float(target[0]), y=float(target[1]), distance=distance,
                           heading=math.degrees(math.atan2(-offset[0], -offset[1])),
                           elevation=math.degrees(math.asin(max(-1.0, min(1.0, offset[2]/(distance or 1.0)))))),
                photo={k: (float(v) if v is not None else None) for k, v in camera['photo'].items()},
                view_projection=camera['view_projection'])


def pixel(view_projection, point, size):
    """Where a map point lands in a picture of `size` (pixels, origin top left), as mw render projects it."""
    clip = view_projection @ np.array([*point, 1.0])
    ndc = clip[:3]/clip[3]
    return float((ndc[0] + 1)/2*size[0]), float((1 - ndc[1])/2*size[1])


def preview_map(map_path, name, weather='map', sun='own', limits=False, units=True):
    """A copy of the map as Preview and the View switches show it, in the user maps folder (mapkit.weather): a
    weather preset's world weather and lighting, and its Weather block in place of the map's in map.ini; a sun's
    light rig over it, and its fog after; the sky they bring on the map's WaterReflectionSkydome objects (a copy can
    only change these templates). `limits`: without the trees and shrubs past the game's buffers
    (mapkit.vegetation.past_buffers); `units` False: without the units. The map's map.str and solo.ini go with it.
    Returns the copy's name."""
    from mapworkshop.mapkit import vegetation, weather as presets
    m = Map(map_path.read_bytes())
    weather, sun = (None if weather == 'map' else weather), (None if sun == 'own' else sun)
    if weather:
        presets.apply_weather(m, weather)
    if sun:
        presets.apply_sun_to_map(m, sun)
    sky = presets.sky(weather, sun)
    if sky or limits or not units:
        objects = m.objects()
        for o in objects:
            if sky and o['template'].lower().startswith('waterreflectionskydome_'):
                o['template'] = presets.skydome_template(sky)
        left_out = set()
        if limits or not units:
            from mapworkshop.assets.library import GameAssets
            assets = GameAssets.shared()
            if limits:
                left_out |= vegetation.past_buffers(objects, assets)
            if not units:
                left_out |= {o['index'] for o in objects
                             if (r := assets.template_model(o['template'])) and r['unit'] and not r['tree']}
        m.set_objects([o for o in objects if o['index'] not in left_out])
    ini = map_path.with_name('map.ini')
    text = ini.read_bytes().decode('latin-1') if ini.is_file() else ''      # byte for byte, whatever the code page
    if weather:
        text = presets.without_weather(text) + '\n' + presets.ini_block(weather)
    if sun:
        text += '\n' + presets.sun_ini(sun)                                # the last Weather block's keys win
    copy = name + PREVIEW
    folder = openbfme.user_maps()/copy
    folder.mkdir(parents=True, exist_ok=True)
    (folder/f'{copy}.map').write_bytes(m.encode())
    (folder/'map.ini').write_bytes(text.encode('latin-1'))
    for other in ('map.str', 'solo.ini'):
        if map_path.with_name(other).is_file():
            shutil.copyfile(map_path.with_name(other), folder/other)
    return copy


def falling(map_path, preview, playable, folder):
    """The rain or snow the map's weather lets fall (render.weather: weather.ini's Weather under map.ini's, or under
    the Preview's weather and sun), for the viewer's falling.gd: its settings, the game's emitters as falling.f32 and
    the drop's texture as falling.png in `folder`. None when nothing falls."""
    from PIL import Image
    from mapworkshop.assets.library import GameAssets
    from mapworkshop.mapkit import weather as presets
    from mapworkshop.render import weather
    ini = map_path.with_name('map.ini')
    local = ini.read_text(encoding='cp1252', errors='replace') if ini.is_file() else ''
    if preview['weather'] != 'map':
        local = presets.ini_block(preview['weather'])
    sun = presets.sun_ini(preview['sun']) if preview['sun'] != 'own' else ''
    assets = GameAssets.shared()
    w = weather.parse(assets.ini_text('weather.ini'), local, sun)
    emitters = weather.emitters(w, *playable)
    image = assets.image(w['snowtexture']) if len(emitters) else None
    if image is None:
        return None
    Image.fromarray(weather.bleed_alpha(image), 'RGBA').save(folder/'falling.png')
    (folder/'falling.f32').write_bytes(emitters.astype('<f4').tobytes())
    box, speed = float(max(int(w['snowboxheight']), 1)), float(w['snowspeed'])
    return dict(emitters='falling.f32', texture='falling.png', count=len(emitters), size=w['snowquadsize'], box=box,
                speed=speed, amplitude=w['snowamplitude'],
                frequency=[w['snowfrequencyscalex'], w['snowfrequencyscaley']], xy_speed=list(w['snowxyspeed']),
                drift_per_cycle=[v*box/(speed or 1.0) for v in w['snowxyspeed']])


def remove_copies():
    """The preview copies and the loose maps' copies out of the user maps folder (they would show in OpenBFME's
    Skirmish list)."""
    for kind in (PREVIEW, LOOSE):
        for folder in openbfme.user_maps().glob('*' + kind):
            shutil.rmtree(folder, ignore_errors=True)


def scene(name, view=None, *, probes=(), shots=(), size=SIZE, check=False, port=None, drive=None, views=None,
          preview=None, fps='60', extra=None, m=None, marks=None):
    """Write the scene for map `name` (a project, stock map or .map file); (scene.json, its contents, the project or
    None, the Surface). A probe without a z stands on the terrain. `preview` ({weather, sun}, OWN's keys) opens a
    preview copy of the map (preview_map) instead of the map. `shots`: [{path, view (a render.camera view, None for
    the start's), size, or for a top view without one `scale` (pixels per cell)}], resolved here on the terrain.
    `extra` goes into the scene as it is (mw render's overlays); `m` is the map read already; `marks(map_path,
    surface)` gives the marks the viewer draws (viewer.godot_link.marks_state), none without it."""
    map_path, native, user_map, owner = source(name)
    map_data = m or Map(map_path.read_bytes())
    surface = Surface(map_data)
    folder = SCENES/native
    folder.mkdir(parents=True, exist_ok=True)
    (folder/'surface.f32').write_bytes(surface.heights.astype('<f4').tobytes())
    preview = dict(OWN, **(preview or {}))
    shown = native
    if preview != OWN:
        shown, user_map = preview_map(map_path, native, **preview), True
    data = dict(map=shown, user_map=user_map, title=owner.title if owner else native, map_path=str(map_path),
                asset_packs=openbfme.asset_packs(),
                preview=preview,
                user_map_folder=str(openbfme.user_maps()) if user_map else '', size=list(size),
                surface=dict(file='surface.f32', columns=surface.heights.shape[1], rows=surface.heights.shape[0],
                             border=surface.border, cell=10.0),
                playable=list(surface.playable), starts=starting_positions(map_data), fov=FOV, check=check,
                screenshots=str(RENDERS/'godot'), port=port, drive=drive or [], views=views or {},
                fps=fps, **(extra or {}))
    data['falling'] = falling(map_path, preview, surface.playable, folder)
    ini = map_path.with_name('map.ini')
    data['water'] = water_look(map_data, ini.read_text(encoding='cp1252', errors='replace') if ini.is_file() else '', folder)
    if marks is not None:
        data['marks'] = marks(map_path, surface)
    if view:
        camera = resolve(view, surface.terrain, size)
        data['view'] = {k: v for k, v in camera.items() if k != 'view_projection'}
        points = [list(p) if len(p) == 3 else [*p, float(surface.terrain.height_at(*p))] for p in probes]
        data['probes'] = [dict(point=p, pixel=pixel(camera['view_projection'], p, size)) for p in points]
    data['shots'] = [shot_of(s, surface.terrain, data.get('view')) for s in shots]
    (folder/'scene.json').write_text(json.dumps(data, indent=1), encoding='utf-8')
    return folder/'scene.json', data, owner, surface


def shot_of(shot, terrain, start):
    """A shot as the viewer takes it: {path, size} and its resolved view, or a top view's region (centre, width,
    height) seen from above the highest ground, as render.camera.TopView resolves it; its background colour, another
    map to show and the time it is taken at (seconds after the map was built), when it has them."""
    from mapworkshop.render.camera import TopView
    view, out = shot.get('view'), dict(path=str(Path(shot['path']).resolve()))
    out.update({k: shot[k] for k in ('background', 'map', 'time') if shot.get(k) is not None})
    if isinstance(view, TopView):
        x0, y0, x1, y1 = view.bounds(terrain)
        out['size'] = list(shot.get('size') or (round((x1-x0)/10*shot['scale']), round((y1-y0)/10*shot['scale'])))
        out['top'] = dict(center=[(x0+x1)/2, (y0+y1)/2], width=x1-x0, height=y1-y0,
                          z=float(view.resolve(terrain)['eye'][2]))
        return out
    out['size'] = list(shot['size'])
    if view is not None:
        camera = resolve(view, terrain, shot['size'])
        out['view'] = {k: v for k, v in camera.items() if k != 'view_projection'}
    elif start is not None:
        out['view'] = start
    return out


def prepare(name, view=None, **options):
    """A map ready for the viewer: its build in the user maps folder (a project's) and its scene written (scene()'s
    options); what scene() returns. The companion prepares the map again for a new build, another map or another
    preview."""
    prepared = scene(name, view, **options)
    if prepared[2] is not None:
        openbfme.install_user_map(prepared[2])
    return prepared


def unseen(args, folder, headless, timeout=None):
    """Run the viewer without showing it: headless (it draws nothing), or on a hidden desktop when it draws
    pictures. Returns (exit code, its output lines)."""
    from mapworkshop.native.debugger import run_hidden
    env = openbfme.environment([])
    if headless:
        result = subprocess.run(args, env=env, cwd=openbfme.HOME, capture_output=True, text=True, encoding='utf-8',
                                errors='replace', timeout=timeout or 600, creationflags=openbfme.NO_WINDOW)
        return result.returncode, (result.stdout + result.stderr).splitlines()
    log = folder/'viewer.log'
    log.unlink(missing_ok=True)
    code = run_hidden([args[0], '--log-file', str(log), *args[1:]], env, openbfme.HOME, timeout or 600)
    return code, log.read_text(encoding='utf-8', errors='replace').splitlines() if log.is_file() else []


def shoot(name, shots, size=SIZE, switches=None, preview=None, extra=None, m=None, progress=print):
    """Take `shots` of map `name` (as shot_of takes them) in one run of the viewer on a hidden desktop, the marks
    left out; the shots as the scene resolved them. The caller removes any copies it made (remove_copies)."""
    switches = dict(dict(marks=False), **(switches or {}))      # the marks are the viewer's, not the map's
    openbfme.assets(progress)
    gui, console = openbfme.assemble(progress)
    path, data = prepare(name, shots=shots, size=size, views=switches, preview=preview, extra=extra, m=m)[:2]
    progress(f'Rendering {len(shots)} picture(s) of {data["title"]} in the Godot viewer...')
    code, lines = unseen([str(console), '--path', str(openbfme.VIEWER), '--', f'--scene={path}'], path.parent, False)
    failed = [line for line in lines if line.startswith('VIEWER failed')]
    if code != 0 or failed:
        raise RuntimeError('; '.join(failed) or f'the Godot viewer ended with {code}: see {path.parent/"viewer.log"}')
    return data['shots']


def render(name, views, out, size=(1600, 1200), top_scale=2.0, switches=None, preview=None, time=0.0,
           progress=print):
    """mw render on the Godot viewer: each (name, view) as out/<name>.png (shoot), `time` seconds after the map was
    built (the units' animations, the overlays, the falling weather). `switches`: the View switches mw render has
    (objects, fog, grid, border, walkable, flow, and terrain); the walkability and the river strips are worked out
    here. Returns [{name, file, size, view}]."""
    from mapworkshop.assets.library import GameAssets
    from mapworkshop.render.camera import TopView
    switches = dict(switches or {})
    remove_copies()
    out = Path(out).resolve()                     # the viewer runs elsewhere
    out.mkdir(parents=True, exist_ok=True)
    try:
        map_path, native = source(name)[:2]
        m = Map(map_path.read_bytes())
        extra = {}
        if switches.get('walkable'):
            progress('Computing walkability...')
            (SCENES/native).mkdir(parents=True, exist_ok=True)
            extra['walkable'] = walkability(m, GameAssets(), map_path.with_name('map.ini'), SCENES/native/'walkable.png')
        if switches.get('flow'):
            extra['flow'] = flow_strips(m)
        shots = [dict(path=out/f'{n}.png', view=v, size=None if isinstance(v, TopView) else size, scale=top_scale,
                      time=time) for n, v in views]
        resolved = shoot(name, shots, size, switches, preview, extra, m, progress)
    finally:
        remove_copies()
    return [dict(name=n, file=f'{n}.png', size=shot['size'], view=v.describe()) for (n, v), shot in zip(views, resolved)]


class PictureServer:
    """render() without starting the viewer for every picture. shoot() starts the Godot viewer for each batch of
    shots, so every picture pays for the engine starting, the archives mounted and the map built (ten seconds and
    more). A PictureServer keeps the viewer open on a hidden desktop between pictures (the scene's serve: viewer.gd
    stays open and takes the shots each message brings).

    - The first picture() starts the viewer with its shots.
    - Later pictures go over the link, and come in about a second.
    - The map is read again first only when its file changed (a new build) or another map is asked for.

    It also streams the view live (an editor showing the engine's picture): show() opens a map without a picture,
    stream() starts or stops the frames, each handed to on_frame(message, jpeg bytes) on the link's reader thread,
    message {camera, w, h, n}; camera() moves the camera, and the frames drawn from it carry its number;
    views() sets what it shows (shadows, grass, weather ...) and its Quality. test() runs the map as a game
    (Test mode) under the stream, input() passes it the page's mouse and keys, test_off() ends it.

    close() ends the viewer; so does the end of this process, because the viewer quits when its link closes.
    One picture at a time: callers in several threads hold their own lock (camera() and stream() may come from
    any thread)."""

    def __init__(self, progress=print):
        import threading
        self.progress = progress
        self.hidden = self.listener = self.link = None
        self.key = self.surface = self.scene = None
        self.archives = []                            # mounted when the viewer starts (Test mode's packed map)
        self.packed = None                            # (map file, its SHA-256) packed into them
        self.port = 0
        self.on_frame = None
        self.messages = None
        self._sending = threading.Lock()

    def alive(self):
        """The viewer is running, linked, and ready for the next picture."""
        return self.hidden is not None and self.hidden.poll() is None and self.link is not None

    def picture(self, name, views, out, size=(1600, 1200), switches=None, timeout=300):
        """Each (name, view) of map `name` as out/<name>.png, as render() draws it (without its walkability and
        flow overlays or a time); [{name, file, size, view}] as render() returns."""
        from mapworkshop.render.camera import TopView
        out = Path(out).resolve()
        out.mkdir(parents=True, exist_ok=True)
        shots = [dict(path=out/f'{n}.png', view=v, size=None if isinstance(v, TopView) else size, scale=2.0)
                 for n, v in views]
        resolved = self._open(name, shots, size, switches, timeout)
        return [dict(name=n, file=f'{n}.png', size=shot['size'], view=v.describe())
                for (n, v), shot in zip(views, resolved)]

    def show(self, name, size=(1280, 800), switches=None, timeout=300, terrain_only=False):
        """Map `name` open in the viewer without a picture (to stream it): the viewer started or the map read
        again only when needed, as picture() does; `terrain_only`: only its ground changed since it was last read,
        so only the terrain is built again (about a second; the objects stay). Its Surface."""
        self._open(name, [], size, switches, timeout, terrain_only)
        return self.surface

    def _open(self, name, shots, size, switches, timeout, terrain_only=False):
        map_path = project.map_path(name)
        stat = map_path.stat()
        switches = dict(dict(marks=False), **(switches or {}))      # the marks are the viewer's, not the map's
        key = (str(map_path.resolve()), stat.st_mtime_ns, stat.st_size, tuple(sorted(switches.items())))
        if not self.alive():
            self.close()
            resolved = self._start(name, shots, size, switches, timeout)
        elif key != self.key:
            path, data, _, self.surface = prepare(name, shots=shots, size=size, views=switches,
                                                  extra=dict(serve=self.port))
            resolved = data['shots']
            same_map = self.key is not None and self.key[0] == key[0] and self.key[3] == key[3]
            self._ask(dict(type='shots', scene=str(path), shots=resolved, terrain_only=terrain_only and same_map),
                      timeout)
        else:
            resolved = [shot_of(shot, self.surface.terrain, None) for shot in shots]
            self._ask(dict(type='shots', shots=resolved), timeout)
        self.key = key
        return resolved

    def stream(self, on=True, size=(1280, 800), fps=30, quality=0.7, on_frame=None):
        """The live frames on (each to on_frame) or off. The map is the last one shown or pictured."""
        if on_frame is not None:
            self.on_frame = on_frame
        self._send(dict(type='stream', on=bool(on), size=[int(size[0]), int(size[1])], fps=int(fps),
                        quality=float(quality)))

    def views(self, views=None, quality=None):
        """The streamed view's display: view switches {name: on} (objects, water, roads, grass, shadows, fog,
        clouds, grid, border, starts; the viewer's VIEWS) and a Quality preset for this run (viewer_quality.gd
        NAMES: Very Low ... Ultra High). They last until the viewer quits, across maps read again."""
        message = dict(type='set_views', views={str(k): bool(v) for k, v in (views or {}).items()})
        if quality:
            message['quality'] = str(quality)
        self._send(message)

    def test(self, name, slots, size=(1280, 800), switches=None, timeout=300, options=None, speed=None):
        """Test mode (the viewer's test_mode.gd) on map `name`: the map run as a game on OpenBFME's GameWorld, the
        units selected and ordered with input(). `slots`: GameWorld's line-up (openbfme.world_slots' form). The game
        finds a map only in the archives mounted when the viewer starts, so a map not packed yet (or changed since)
        is packed (openbfme.pack_for_test) and the viewer started again on it (as long as a first start); then it
        streams as before, if it was. A slot with human False is the game's skirmish AI (every slot so: the map
        plays itself). `options`: {starting_money}; `speed`: the game's speed (test_speed). Returns the seconds
        the game took to load; RuntimeError when it didn't."""
        import hashlib
        import queue
        import time
        map_path = project.map_path(name)
        identity = (str(map_path.resolve()), hashlib.sha256(map_path.read_bytes()).hexdigest())
        if identity != self.packed or not self.alive():
            self.archives = openbfme.pack_for_test(map_path, map_path.stem, map_path.stem)
            self.packed = identity
            self.close()
        self._open(name, [], size, switches, timeout)
        while True:                                    # what the link said before
            try:
                self.messages.get_nowait()
            except queue.Empty:
                break
        message = dict(type='test_mode', map=map_path.stem, slots=list(slots), options=dict(options or {}))
        if speed is not None:
            message['speed'] = float(speed)
        self._send(message)
        until = time.monotonic() + timeout
        while True:
            try:
                message = self.messages.get(timeout=0.25)
            except queue.Empty:
                if self.hidden.poll() is not None or time.monotonic() > until:
                    self._failed('Test mode did not start')
                continue
            if message is None:
                self._failed('the Godot viewer closed its link')
            if message.get('type') == 'test_started':
                if message.get('failed'):
                    raise RuntimeError(f"Test mode did not start: {message.get('error', '')}")
                return message.get('ms', 0) / 1000

    def test_speed(self, speed, paused=None):
        """The test game's speed (0.5 to 20, the nearest of test_mode.gd's SPEEDS); paused True / False."""
        message = dict(type='test_speed', speed=float(speed))
        if paused is not None:
            message['paused'] = bool(paused)
        self._send(message)

    def test_report(self, timeout=10):
        """How the test game stands (test_mode.gd report()): {frame, seconds, speed, paused, kills, players:
        {Player_N: {objects, health}}, ai: {player index: [task kinds]}}; {} when no test runs."""
        self._send(dict(type='test_report'))
        import queue
        import time
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            try:
                message = self.messages.get(timeout=0.25)
            except queue.Empty:
                continue
            if message is None:
                self._failed('the Godot viewer closed its link')
            if message.get('type') == 'test_report':
                return message.get('report') or {}
        raise RuntimeError('no test report within %s s' % timeout)

    def test_off(self):
        """Test mode ended: the game goes, the map's still objects come back."""
        self._send(dict(type='test_off'))

    def input(self, events):
        """Mouse and keys for Test mode, in the streamed picture's pixels: [{kind: 'button', button: 1 left |
        2 right | 3 middle, pressed, x, y, shift}, {kind: 'motion', x, y}, {kind: 'key', key: 'X' | 'Escape',
        pressed}]. The left button selects (a click or a box), a right click orders, X stops, Escape lets go; the
        test's panel (pause, speed, paths) takes clicks too."""
        self._send(dict(type='input', events=list(events)))

    def camera(self, number, eye, target, fov, near=10.0, far=50000.0, size=None):
        """The camera at `eye` looking at `target` (map coordinates: x east, y north, z up), `fov` degrees across;
        the frames drawn from it carry `number`. `size` [w, h] resizes the view."""
        message = dict(type='camera', camera=int(number), eye=[float(v) for v in eye],
                       target=[float(v) for v in target], fov=float(fov), near=float(near), far=float(far))
        if size:
            message['size'] = [int(size[0]), int(size[1])]
        self._send(message)

    def _start(self, name, shots, size, switches, timeout):
        import queue
        import socket
        import threading
        import time
        from mapworkshop.native.debugger import start_hidden
        remove_copies()
        openbfme.assets(self.progress)
        gui, console = openbfme.assemble(self.progress)
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(1)
        self.port = self.listener.getsockname()[1]
        path, data, _, self.surface = prepare(name, shots=shots, size=size, views=switches,
                                              extra=dict(serve=self.port))
        self.scene = path
        self.progress(f'Starting the Godot viewer for {data["title"]}...')
        log = path.parent/'viewer.log'
        log.unlink(missing_ok=True)
        self.hidden = start_hidden([str(console), '--log-file', str(log), '--path', str(openbfme.VIEWER), '--',
                                    f'--scene={path}'], openbfme.environment(self.archives), openbfme.HOME)
        self.listener.settimeout(0.25)
        until = time.monotonic() + 60
        link = None
        while link is None:
            try:
                link, _ = self.listener.accept()
            except (TimeoutError, socket.timeout):
                if self.hidden.poll() is not None or time.monotonic() > until:
                    self._failed('the Godot viewer did not start')
        link.settimeout(0.25)
        self.messages = queue.Queue()
        self.link = link
        threading.Thread(target=self._read, args=(link, self.messages), daemon=True,
                         name='picture-server-link').start()
        self._wait(timeout, 'shots_done' if shots else 'ready')
        return data['shots']

    def _read(self, link, messages):
        """The link's reader: frames to on_frame, every other message to `messages`; None there when it closed."""
        import socket
        buffer = bytearray()
        frame = None                                  # a frame's message while its bytes come in
        while True:
            try:
                got = link.recv(1 << 20)
            except (TimeoutError, socket.timeout):
                continue
            except OSError:
                got = b''
            if not got:
                messages.put(None)
                return
            buffer += got
            while True:
                if frame is not None:
                    if len(buffer) < frame['bytes']:
                        break
                    data = bytes(buffer[:frame['bytes']])
                    del buffer[:frame['bytes']]
                    if self.on_frame is not None:
                        try:
                            self.on_frame(frame, data)
                        except Exception:              # the page's side; the link goes on
                            pass
                    frame = None
                    continue
                if b'\n' not in buffer:
                    break
                end = buffer.index(b'\n')
                line = bytes(buffer[:end])
                del buffer[:end + 1]
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if message.get('type') == 'frame':
                    frame = message
                else:
                    messages.put(message)

    def _send(self, message):
        if self.link is None:
            raise RuntimeError('the Godot viewer is not running')
        try:
            with self._sending:
                self.link.sendall((json.dumps(message) + '\n').encode('utf-8'))
        except OSError:
            self._failed('the Godot viewer has gone')

    def _ask(self, message, timeout):
        self._send(message)
        self._wait(timeout)

    def _wait(self, timeout, answer='shots_done'):
        """Until the viewer answers `answer` (RuntimeError when a shot failed, the viewer ended or the time ran
        out)."""
        import queue
        import time
        until = time.monotonic() + timeout
        while True:
            try:
                message = self.messages.get(timeout=0.25)
            except queue.Empty:
                if self.hidden.poll() is not None:
                    self._failed(f'the Godot viewer ended with {self.hidden.poll()}')
                if time.monotonic() > until:
                    self._failed(f'no picture within {timeout} s')
                continue
            if message is None:
                self._failed('the Godot viewer closed its link')
            if message.get('type') == answer:
                if message.get('failed'):
                    raise RuntimeError(f'a picture failed: see {self.scene.parent/"viewer.log"}')
                return

    def _failed(self, why):
        log = self.scene.parent/'viewer.log' if self.scene else None
        lines = [line for line in (log.read_text(encoding='utf-8', errors='replace').splitlines()
                                   if log and log.is_file() else []) if line.startswith('VIEWER failed')]
        self.close()
        raise RuntimeError('; '.join(lines) or (why + (f': see {log}' if log else '')))

    def close(self):
        """The viewer ended and the map copies removed."""
        for item in (self.link, self.listener):
            if item is not None:
                try:
                    item.close()
                except OSError:
                    pass
        if self.hidden is not None:
            self.hidden.stop()
        if self.hidden is not None or self.link is not None:
            remove_copies()
        self.hidden = self.listener = self.link = None
        self.key = None


def top_picture(name, size):
    """The whole map seen from above, `size` pixels along its longer side (the build's minimap, mw battle's plots):
    a PIL image, from one shot of the viewer."""
    import tempfile
    from PIL import Image
    from mapworkshop.render.camera import TopView
    width, height = Surface(Map(project.map_path(name).read_bytes())).playable
    scale = size / max(width, height) * 10                     # pixels per cell
    with tempfile.TemporaryDirectory(dir=SCENES.parent) as folder:
        render(name, [('top', TopView())], folder, top_scale=scale, progress=lambda line: None)
        with Image.open(Path(folder)/'top.png') as picture:
            return picture.convert('RGB')


def walkability(m, assets, map_ini, path):
    """The walkability estimate of map `m` (mapkit.pathing, mapkit.walkable), its image saved at `path`: the viewer's
    walkable message {image, size, cut_off}."""
    from PIL import Image
    from mapworkshop.assets.models import ModelCache
    from mapworkshop.mapkit import pathing, walkable
    text = map_ini.read_text(encoding='cp1252', errors='replace') if map_ini.is_file() else ''
    grid = pathing.compute(m, assets=getattr(assets, '_base', assets), map_ini=text, models=ModelCache(assets))
    result = walkable.analyse(grid, m)
    rgba = np.ascontiguousarray(walkable.overlay(result))
    Image.fromarray(rgba, 'RGBA').save(path)
    h, w = rgba.shape[:2]
    return dict(type='walkable', image=str(path), size=[w*walkable.CELL, h*walkable.CELL],
                cut_off=len(result['cut_off']))


def flow_strips(m):
    """The map's river strips for the flow arrows, every one as OpenBFME draws them: vertices [x, y, z, u, v] flat
    (u across the strip from 0 to 1, v along it), triangles flat, length in v (render.rivers.strips)."""
    from mapworkshop.render import rivers
    return [dict(vertices=vertices[:, [0, 1, 2, 4, 5]].round(2).ravel().tolist(),
                 triangles=triangles.ravel().tolist(), length=float(vertices[-1, 5]))
            for _, (vertices, triangles) in rivers.strips(m)]
