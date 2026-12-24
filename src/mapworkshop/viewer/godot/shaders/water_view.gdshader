// Standing water as the game draws it at High: WaterShader.fx's BumpSpecular (docs/game/renderer/water.md). Two bump
// samples in frames turned either way of the wind; the environment texture x 2 x dimming x the model's colour, lit;
// a Blinn highlight; whitecaps; blended towards the mirrored scene (water_view.gd's second camera) by the model's
// ReflectionStrength, and towards black where the map has reflections off, as the game does. Opaque by the water's
// own depth, measured on the drawn ground under it (the game stores it per vertex, 20 units apart).
// All colours are gamma values, as the transparent pass composites them (GodotGammaComposite.h).
// The ground under it is tinted by the area's depth colours, looked up at depth / water height, as the game's terrain is.
shader_type spatial;
render_mode unshaded, blend_mix, depth_draw_never, cull_disabled, shadows_disabled;

uniform sampler2D screen_tex : hint_screen_texture, filter_nearest, repeat_disable;      // the opaque scene, linear
uniform sampler2D lut_tex : filter_linear, repeat_disable, hint_default_white;
uniform sampler2D depth_tex : hint_depth_texture, filter_nearest, repeat_disable;
uniform sampler2D bump_tex : filter_linear_mipmap_anisotropic, repeat_enable, hint_normal;
uniform sampler2D env_tex : filter_linear_mipmap, repeat_enable;
uniform sampler2D wave_tex : filter_linear_mipmap, repeat_enable, hint_default_black;
uniform sampler2D mirror_tex : filter_linear, repeat_disable, hint_default_black;

uniform vec3 colour = vec3(0.0, 0.15, 0.28);
uniform vec3 specular = vec3(0.8);
uniform float dimming = 0.6;
uniform float exponent = 50.0;
uniform float wind_angle = 0.25;
uniform float wind_speed = 0.001;
uniform float bump_scale = 0.5;
uniform float bump_rotation = 0.2;
uniform float bump_uv = 1.2;
uniform float env_uv = 0.2;
uniform float wave_uv = 7.0;
uniform float wave_angle = 0.2;
uniform float mirror = 0.8;
uniform float mirror_ripple = 0.02;
uniform bool mirrors = true;
uniform float opaque_depth = 3.0;
uniform float deep_alpha = 1.0;
uniform vec3 sun_direction = vec3(0.6, -0.5, 0.6);     // the way the light travels
uniform vec3 sun_colour = vec3(1.0);
uniform vec3 ambient = vec3(0.3);
uniform float time;                                    // the viewer's clock, which View > Animate stops

varying vec3 world;

void vertex() {
	world = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

vec2 turned(vec2 v, float angle) {
	return vec2(v.x * cos(angle) - v.y * sin(angle), v.x * sin(angle) + v.y * cos(angle));
}

void fragment() {
	vec2 at = vec2(world.x, -world.z) / 100.0;
	float drift = time * wind_speed;
	vec2 a = turned(at, wind_angle - bump_rotation * 0.5) * bump_uv + vec2(drift * bump_uv, 0.0);
	vec2 b = turned(at, wind_angle + bump_rotation * 0.5) * bump_uv + vec2(0.0, drift * bump_uv);
	vec2 bump = (texture(bump_tex, a).xy + texture(bump_tex, b * 0.83).xy - 1.0) * bump_scale;
	vec3 n = normalize(vec3(bump.x, 1.0, -bump.y));

	vec3 to_light = -normalize(sun_direction);
	vec3 to_eye = normalize(CAMERA_POSITION_WORLD - world);
	float lambert = max(dot(n, to_light), 0.0);
	float glint = pow(max(dot(n, normalize(to_light + to_eye)), 0.0), exponent);
	vec3 env = texture(env_tex, at * env_uv + bump * mirror_ripple).rgb;
	vec3 lit = env * 2.0 * dimming * colour * (ambient + sun_colour * lambert);
	float caps = texture(wave_tex, turned(at, wave_angle) * wave_uv * 0.1 + drift).r
		* texture(wave_tex, turned(at, -wave_angle) * wave_uv * 0.13 - drift).r;

	vec2 seen = vec2(SCREEN_UV.x, 1.0 - SCREEN_UV.y) + bump * mirror_ripple;       // the mirrored camera's picture is upside down
	vec4 reflected = mirrors ? texture(mirror_tex, clamp(seen, 0.0, 1.0)) : vec4(0.0, 0.0, 0.0, 1.0);
	vec3 sky = mix(env, reflected.rgb, reflected.a);                               // no sky dome there: the environment texture
	vec3 c = mix(lit, sky, mirror) + specular * sun_colour * glint * 0.5 + caps * 0.5;

	float raw = texture(depth_tex, SCREEN_UV).r;
	vec4 ground = INV_PROJECTION_MATRIX * vec4(SCREEN_UV * 2.0 - 1.0, raw, 1.0);
	vec3 bed = (INV_VIEW_MATRIX * vec4(ground.xyz / ground.w, 1.0)).xyz;
	float depth = max(world.y - bed.y, 0.0);
	if (depth <= 0.0) {
		discard;
	}
	float cover = clamp(depth / max(opaque_depth, 0.01), 0.0, 1.0) * deep_alpha;
	vec3 under = max(texture(screen_tex, SCREEN_UV).rgb, vec3(0.0));
	under = mix(under * 12.92, 1.055 * pow(under, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), under));
	under *= texture(lut_tex, vec2(clamp(depth / max(world.y, 1.0), 0.0, 1.0), 0.5)).rgb;
	ALBEDO = mix(under, c, cover);
	ALPHA = 1.0;
}
