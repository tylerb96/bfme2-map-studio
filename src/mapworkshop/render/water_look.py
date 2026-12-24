"""How the game draws a map's standing water, for the viewer (viewer/godot/scripts/water_view.gd).

OpenBFME's own standing water is a flat tinted sheet, as its shader says. This gathers what the game's
`WaterShader.fx` works from at High (docs/game/renderer/water.md): each area's water model gives a colour, ripples
with their scale and drift, an environment texture, whitecaps and how strongly the water mirrors; EnvironmentData
gives the depth at which water turns opaque and how opaque it gets; `WaterTransparency` (water.ini, then map.ini)
says whether it mirrors at all."""
from mapworkshop.assets import models
from mapworkshop.assets.library import GameAssets
from mapworkshop.formats import sections
from mapworkshop.mapkit import properties

TEXTURES = dict(bump='WaterBumpTexture', env='WaterEnvTexture', wave='WaveTexture')
FLOATS = dict(dimming='DimmingFactor', exponent='SpecularExponent', wind_angle='WindAngle', wind_speed='WindSpeed',
              bump_scale='BumpScale', bump_rotation='BumpRotation', bump_uv='BumpUVScale', env_uv='EnvUVScale',
              wave_uv='WaveUVScale', wave_angle='WaveAngle', mirror='ReflectionStrength',
              mirror_ripple='ReflectionPerturbation')
COLOURS = dict(colour='MaterialColorDiffuse', specular='SpecularColor')
PLAIN = 'wtr_riv_pond'                # an area whose own model has no water settings


def _constants(assets, model):
    """The FX constants of a water model (its first FX shader), or {}."""
    key = next((k for k in assets.entries if k.endswith(f'/{model}.w3d')), None)

    def first(payload):
        for kind, chunk in models.chunks(payload):
            if kind == models.FX_SHADERS:
                return models.fx_constants(chunk)
            if kind == models.MESH and (found := first(chunk)):
                return found
        return {}
    return first(assets.read(key)) if key else {}


def water_look(m, ini, folder):
    """The scene's `water` for map `m` with map.ini text `ini`: {areas: [one look per StandingWaterAreas row, in
    order], opaque_depth, deep_alpha, mirrors}, its textures written to `folder` as PNG. None without water."""
    from PIL import Image
    if 'StandingWaterAreas' not in {m.names[c.name_id] for c in m.chunks}:
        return None
    rows = sections.read(m, 'StandingWaterAreas')
    if not rows:
        return None
    assets, looks, saved = GameAssets.shared(), {}, {}

    def texture(name):
        if name not in saved:
            image = assets.image(name) if name and name.lower() != 'none' else None
            saved[name] = None
            if image is not None:
                saved[name] = 'water_' + name.lower().rsplit('.', 1)[0] + '.png'
                Image.fromarray(image[..., :3].astype('u1'), 'RGB').save(folder/saved[name])
        return saved[name]

    def look(model):
        model = model.lower().removesuffix('.w3d')
        if model not in looks:
            c = _constants(assets, model)
            if 'MaterialColorDiffuse' not in c:
                c = _constants(assets, PLAIN)
            looks[model] = {k: float(c[v][0]) for k, v in FLOATS.items() if v in c}
            looks[model] |= {k: [float(x) for x in c[v][:3]] for k, v in COLOURS.items() if v in c}
            looks[model] |= {k: texture(c.get(v)) for k, v in TEXTURES.items()}
        return looks[model]
    env = sections.read(m, 'EnvironmentData')
    own = properties.ini_fields(assets.ini_text('water.ini'), 'WaterTransparency')
    own |= properties.ini_fields(ini, 'WaterTransparency')
    return dict(areas=[dict(look(r['shader']), height=float(r['water_height']), depths=texture(r['depth_colors'])) for r in rows],
                opaque_depth=float(env.get('water_max_alpha_depth', 3.0)), deep_alpha=float(env.get('deep_water_alpha', 1.0)),
                mirrors=own.get('ReflectionOn', 'No').split()[0].lower() in ('yes', 'true', '1'))
