"""PBR look for the 3D view: all texture maps at once (base colour, normal, roughness, metallic, occlusion / ORM,
emissive, opacity), lit by an HDRI (image-based light) – no ray tracing: diffuse light from spherical harmonics,
reflections from the HDRI's mip levels (blurrier for rougher surfaces), a split-sum approximation for the rest.
"""
import ctypes
import math
import os

import numpy as np
from OpenGL import GL

PBR_KEY = "__pbr__"
SETTINGS_KEY = "__pbr_settings__"

VERT = """
#version 130
attribute vec3 aPos;
attribute vec3 aNrm;
attribute vec2 aUV;
uniform mat4 mvp;
uniform mat4 mv;
varying vec3 vN;
varying vec2 vUV;
varying vec3 vPos;
void main() {
    vec4 p = mv * vec4(aPos, 1.0);
    vPos = p.xyz;
    vN = mat3(mv) * aNrm;
    vUV = aUV;
    gl_Position = mvp * vec4(aPos, 1.0);
}
"""

COMMON = """
uniform sampler2D env;
uniform float envMaxLod;
uniform float envRot;        // radians around the up axis
uniform float exposure;      // linear multiplier
uniform vec3 sh[9];          // irradiance, spherical harmonics (world space)
const float PI = 3.14159265358979;

vec3 rotY(vec3 d, float a) { float c = cos(a), s = sin(a); return vec3(c * d.x + s * d.z, d.y, -s * d.x + c * d.z); }

vec2 dirUV(vec3 d) {
    d = normalize(d);
    return vec2(0.5 + atan(d.x, -d.z) / (2.0 * PI), acos(clamp(d.y, -1.0, 1.0)) / PI);
}

vec3 safe(vec3 c) {                     // no NaN / infinity reaches the tone curve (they show as black)
    if (isnan(c.r) || isnan(c.g) || isnan(c.b)) return vec3(0.0);
    return min(c, vec3(60000.0));
}

vec3 envAt(vec3 d, float lod) {
    vec2 uv = dirUV(rotY(d, -envRot));
    return safe(textureLod(env, uv, lod).rgb);    // the picture's first row (its top) is t = 0
}

vec3 irradiance(vec3 n) {
    n = rotY(n, -envRot);
    float x = n.x, y = n.y, z = n.z;
    vec3 r = sh[0] * 0.886227
           + sh[1] * (1.023328 * y) + sh[2] * (1.023328 * z) + sh[3] * (1.023328 * x)
           + sh[4] * (0.858086 * x * y) + sh[5] * (0.858086 * y * z)
           + sh[6] * (0.247708 * (3.0 * z * z - 1.0))
           + sh[7] * (0.858086 * x * z) + sh[8] * (0.429043 * (x * x - y * y));
    return max(r, vec3(0.0)) / PI;
}

vec3 aces(vec3 x) {                     // filmic tone curve (Narkowicz ACES fit)
    x = min(x, vec3(1000.0)) * 0.6;
    return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0);
}
"""

FRAG = """
#version 130
""" + COMMON + """
uniform sampler2D tBase;
uniform sampler2D tNormal;
uniform sampler2D tRough;
uniform sampler2D tMetal;
uniform sampler2D tAO;
uniform sampler2D tORM;
uniform sampler2D tEmis;
uniform sampler2D tOpac;
uniform sampler2D tGloss;
uniform int hasBase, hasNormal, hasRough, hasMetal, hasAO, hasORM, hasEmis, hasOpac, hasGloss, ormAO;
uniform int normalDX;        // 1: DirectX normal map (green down)
uniform float normalStrength;
uniform int useAO;
uniform vec3 color;          // material colour (no base colour map)
uniform float roughDefault;
uniform float metalDefault;
uniform mat3 viewToWorld;
uniform int debug;           // 0 lit, 1 base, 2 normal, 3 rough, 4 metal, 5 ao, 6 emissive, 7 opacity
varying vec3 vN;
varying vec2 vUV;
varying vec3 vPos;

vec3 toLin(vec3 c) { return pow(max(c, vec3(0.0)), vec3(2.2)); }

void main() {
    vec3 n = normalize(vN);
    if (!gl_FrontFacing) n = -n;
    vec3 V = normalize(-vPos);
    vec3 base = hasBase == 1 ? toLin(texture2D(tBase, vUV).rgb) * color : toLin(color);
    float alpha = 1.0;
    if (hasOpac == 1) alpha = texture2D(tOpac, vUV).r;
    else if (hasBase == 1) alpha = texture2D(tBase, vUV).a;
    if (debug == 7) { gl_FragColor = vec4(vec3(alpha), 1.0); return; }
    if (alpha < 0.35) discard;                       // cut-out (leaves, fences)
    float rough = roughDefault, metal = metalDefault, ao = 1.0;
    if (hasORM == 1) {
        vec3 o = texture2D(tORM, vUV).rgb;
        rough = o.g; metal = o.b;
        if (ormAO == 1) ao = o.r;
    }
    if (hasRough == 1) rough = texture2D(tRough, vUV).r;
    else if (hasGloss == 1) rough = 1.0 - texture2D(tGloss, vUV).r;     // glossiness / smoothness maps
    if (hasMetal == 1) metal = texture2D(tMetal, vUV).r;
    if (hasAO == 1) ao = texture2D(tAO, vUV).r;
    if (useAO == 0) ao = 1.0;
    rough = clamp(rough, 0.03, 1.0);
    if (hasNormal == 1) {
        // tangent frame from the screen-space changes of position and UV (no tangents needed)
        vec3 dp1 = dFdx(vPos), dp2 = dFdy(vPos);
        vec2 du1 = dFdx(vUV), du2 = dFdy(vUV);
        vec3 dp2perp = cross(dp2, n), dp1perp = cross(n, dp1);
        vec3 T = dp2perp * du1.x + dp1perp * du2.x;
        vec3 B = dp2perp * du1.y + dp1perp * du2.y;
        float inv = inversesqrt(max(max(dot(T, T), dot(B, B)), 1e-20));
        vec3 tn = texture2D(tNormal, vUV).rgb * 2.0 - 1.0;
        if (normalDX == 1) tn.y = -tn.y;
        tn.xy *= normalStrength;
        vec3 nm = normalize(T * inv * tn.x + B * inv * tn.y + n * max(tn.z, 0.001));
        if (dot(nm, nm) > 0.0) n = nm;
    }
    if (debug == 1) { gl_FragColor = vec4(pow(base, vec3(1.0 / 2.2)), 1.0); return; }
    if (debug == 2) { gl_FragColor = vec4(n * 0.5 + 0.5, 1.0); return; }
    if (debug == 3) { gl_FragColor = vec4(vec3(rough), 1.0); return; }
    if (debug == 4) { gl_FragColor = vec4(vec3(metal), 1.0); return; }
    if (debug == 5) { gl_FragColor = vec4(vec3(ao), 1.0); return; }
    if (debug == 6) { gl_FragColor = vec4(hasEmis == 1 ? texture2D(tEmis, vUV).rgb : vec3(0.0), 1.0); return; }
    vec3 Nw = normalize(viewToWorld * n);
    vec3 Vw = normalize(viewToWorld * V);
    float NoV = clamp(dot(Nw, Vw), 0.0, 1.0);
    vec3 F0 = mix(vec3(0.04), base, metal);
    // environment BRDF, analytic fit (Karis, "Physically Based Shading on Mobile")
    vec4 c0 = vec4(-1.0, -0.0275, -0.572, 0.022), c1 = vec4(1.0, 0.0425, 1.04, -0.04);
    vec4 r = rough * c0 + c1;
    float a004 = min(r.x * r.x, exp2(-9.28 * NoV)) * r.x + r.y;
    vec2 AB = vec2(-1.04, 1.04) * a004 + r.zw;
    vec3 specCol = F0 * AB.x + AB.y;
    vec3 R = reflect(-Vw, Nw);
    vec3 pref = envAt(R, rough * envMaxLod);
    vec3 diff = irradiance(Nw) * base * (1.0 - metal);
    float specAO = clamp(pow(NoV + ao, exp2(-16.0 * rough - 1.0)) - 1.0 + ao, 0.0, 1.0);
    vec3 col = diff * ao + pref * specCol * specAO;
    if (hasEmis == 1) col += toLin(texture2D(tEmis, vUV).rgb);
    col = safe(col * exposure);
    gl_FragColor = vec4(pow(aces(col), vec3(1.0 / 2.2)), 1.0);
}
"""

BG_VERT = """
#version 130
attribute vec2 aPos;
varying vec2 vNdc;
void main() { vNdc = aPos; gl_Position = vec4(aPos, 0.9999, 1.0); }
"""

BG_FRAG = """
#version 130
""" + COMMON + """
uniform mat4 invProjView;    // clip -> world direction (rotation only)
uniform float bgBlur;
varying vec2 vNdc;
void main() {
    vec4 p = invProjView * vec4(vNdc, 1.0, 1.0);
    vec3 d = normalize(p.xyz / p.w);
    vec3 c = envAt(d, bgBlur) * exposure;
    gl_FragColor = vec4(pow(aces(c), vec3(1.0 / 2.2)), 1.0);
}
"""

GROUND_VERT = """
#version 130
attribute vec3 aPos;
attribute vec2 aUV;
uniform mat4 mvp;
varying vec2 vUV;
void main() { vUV = aUV; gl_Position = mvp * vec4(aPos, 1.0); }
"""

GROUND_FRAG = """
#version 130
uniform sampler2D shadowMap;
uniform float strength;
varying vec2 vUV;
void main() {
    float a = 1.0 - exp(-2.2 * texture2D(shadowMap, vUV).r * strength);
    gl_FragColor = vec4(0.0, 0.0, 0.0, clamp(a, 0.0, 0.92));
}
"""

DEBUG_VIEWS = [("Lit (PBR)", 0), ("Base colour only", 1), ("Normals with the normal map", 2), ("Roughness", 3),
               ("Metallic", 4), ("Occlusion", 5), ("Emissive", 6), ("Opacity", 7)]


# ---------------------------------------------------------------- environments
def studio_env(w=512, h=256):
    """A soft studio: bright sky, grey horizon, dark floor, two big soft boxes – float RGB, equirectangular."""
    v = (np.arange(h) + 0.5) / h                      # 0 top … 1 bottom
    u = (np.arange(w) + 0.5) / w
    lat = (0.5 - v) * math.pi                         # +pi/2 up
    lon = (u - 0.5) * 2 * math.pi
    LON, LAT = np.meshgrid(lon, lat)
    y = np.sin(LAT)
    sky = np.array([0.95, 0.97, 1.0]) * 1.1
    hor = np.array([0.55, 0.55, 0.56])
    flo = np.array([0.12, 0.11, 0.10])
    t_up = np.clip(y, 0, 1)[..., None] ** 0.6
    t_dn = np.clip(-y * 3.0, 0, 1)[..., None]
    img = hor * (1 - t_up) + sky * t_up
    img = img * (1 - t_dn) + flo * t_dn
    d = np.stack([np.cos(LAT) * np.sin(LON), y, -np.cos(LAT) * np.cos(LON)], axis=-1)

    def box(dirv, size, power, col=(1.0, 0.98, 0.95)):
        dv = np.array(dirv, np.float64)
        dv /= np.linalg.norm(dv)
        c = np.clip(d @ dv, -1, 1)
        ang = np.arccos(c)
        m = np.clip((size - ang) / (size * 0.25), 0, 1)
        return m[..., None] * np.array(col) * power
    img = img + box((-0.6, 0.55, -0.6), 0.32, 6.0) + box((0.8, 0.35, 0.45), 0.22, 3.5, (0.95, 0.97, 1.0)) \
        + box((0.0, 0.9, 0.2), 0.35, 1.5)
    return img.astype(np.float32)


def load_env(path, max_w=2048):
    """An HDRI (.hdr / .exr / any picture) as float RGB, at most max_w wide."""
    import OpenImageIO as oiio
    buf = oiio.ImageBuf(path)
    if buf.has_error:
        raise IOError(buf.geterror() or "cannot read the picture")
    spec = buf.spec()
    px = buf.get_pixels(oiio.FLOAT)
    if px is None:
        raise IOError("cannot read the picture")
    px = np.asarray(px, np.float32).reshape(spec.height, spec.width, spec.nchannels)
    if spec.nchannels == 1:
        px = np.repeat(px, 3, axis=2)
    px = px[:, :, :3]
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".hdr", ".exr"):                   # an ordinary picture: sRGB -> linear
        px = np.power(np.clip(px, 0, 1), 2.2)
    if px.shape[1] > max_w:
        try:
            import cv2
            px = cv2.resize(px, (max_w, max_w // 2), interpolation=cv2.INTER_AREA)
        except Exception:                             # noqa: BLE001
            step = px.shape[1] // max_w
            px = px[::step, ::step]
    # half floats on the GPU end at 65504: a brighter sun would become infinite and turn the reflections black
    return np.ascontiguousarray(np.clip(np.nan_to_num(px, nan=0.0, posinf=60000.0, neginf=0.0), 0.0, 60000.0),
                                np.float32)


def sh9(img):
    """9 spherical-harmonic coefficients (RGB) of an equirectangular float image (for diffuse light)."""
    h, w = img.shape[:2]
    step = max(1, w // 128)
    sm = img[::step, ::step]
    hh, ww = sm.shape[:2]
    v = (np.arange(hh) + 0.5) / hh
    u = (np.arange(ww) + 0.5) / ww
    theta = v * math.pi                               # 0 at the top
    phi = (u - 0.5) * 2 * math.pi
    PH, TH = np.meshgrid(phi, theta)
    x = np.sin(TH) * np.sin(PH)
    y = np.cos(TH)
    z = -np.sin(TH) * np.cos(PH)
    dw = (2 * math.pi / ww) * (math.pi / hh) * np.sin(TH)
    basis = [0.282095 * np.ones_like(x), 0.488603 * y, 0.488603 * z, 0.488603 * x,
             1.092548 * x * y, 1.092548 * y * z, 0.315392 * (3 * z * z - 1), 1.092548 * x * z,
             0.546274 * (x * x - y * y)]
    out = np.zeros((9, 3), np.float32)
    for k, b in enumerate(basis):
        out[k] = (sm * (b * dw)[..., None]).reshape(-1, 3).sum(axis=0)
    return out


# ---------------------------------------------------------------- GL side
def _compile(src, kind):
    sh = GL.glCreateShader(kind)
    GL.glShaderSource(sh, src)
    GL.glCompileShader(sh)
    if not GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS):
        raise RuntimeError(GL.glGetShaderInfoLog(sh).decode(errors="replace"))
    return sh


def _link(vs, fs, attribs):
    p = GL.glCreateProgram()
    GL.glAttachShader(p, _compile(vs, GL.GL_VERTEX_SHADER))
    GL.glAttachShader(p, _compile(fs, GL.GL_FRAGMENT_SHADER))
    for k, n in enumerate(attribs):
        GL.glBindAttribLocation(p, k, n)
    GL.glLinkProgram(p)
    if not GL.glGetProgramiv(p, GL.GL_LINK_STATUS):
        raise RuntimeError(GL.glGetProgramInfoLog(p).decode(errors="replace"))
    return p


MAP_SLOTS = [("tBase", "hasBase", ("Base colour",)), ("tNormal", "hasNormal", ("Normal",)),
             ("tRough", "hasRough", ("Roughness",)), ("tMetal", "hasMetal", ("Metallic",)),
             ("tAO", "hasAO", ("Occlusion",)), ("tORM", "hasORM", ("Roughness / Metallic",)),
             ("tEmis", "hasEmis", ("Emissive",)), ("tOpac", "hasOpac", ("Opacity",)),
             ("tGloss", "hasGloss", ("Glossiness",))]
ENV_UNIT = 15


class PBR:
    """GL programs, the environment texture and settings; draws the filled pass of the model."""

    def __init__(self):
        self.prog = None
        self.bg_prog = None
        self.env_tex = None
        self.env_dirty = True
        self.env_img = None
        self.env_path = ""            # "" = the built-in studio
        self.env_name = "Studio (built in)"
        self.sh = np.zeros((9, 3), np.float32)
        self.max_lod = 8.0
        self.rotation = 0.0           # degrees
        self.exposure = 0.0           # EV
        self.show_bg = False
        self.bg_blur = 2.5
        self.normal_mode = "auto"     # auto | gl | dx
        self.normal_strength = 1.0
        self.use_ao = True
        self.debug = 0
        self.error = ""
        self.bg_vbo = 0
        self.ground = False           # a ground: soft contact shadow under the model, no light from below
        self.ground_strength = 1.0
        self.ground_floor = True      # False: shadow only – the HDRI behind stays as it is (no dark floor seen)
        self.bg_tex = None            # the un-grounded HDRI for the background (ground on, floor hidden)
        self.bg_dirty = True
        self.ground_prog = None
        self.shadow_tex = None
        self.shadow_dirty = True
        self.shadow_sig = None
        self.shadow_quad = None       # (vbo, uv vbo)
        self.env_orig = None

    def set_env(self, path):
        """Load an HDRI (or '' for the built-in studio). Raises on errors."""
        img = studio_env() if not path else load_env(path)
        self.env_orig = img
        img = self._grounded(img)
        self.env_img = img
        self.env_path = path or ""
        self.env_name = os.path.basename(path) if path else "Studio (built in)"
        self.sh = sh9(img)
        self.env_dirty = True
        self.bg_dirty = True

    def _grounded(self, img):
        """With the ground on: the lower half of the light becomes a dark floor (nothing lights from below)."""
        if not self.ground:
            return img
        h = img.shape[0]
        out = img.copy()
        below = out[h // 2:]
        floor = below.reshape(-1, 3).mean(axis=0) * 0.35
        ramp = np.clip((np.arange(below.shape[0]) + 0.5) / max(1, below.shape[0] * 0.06), 0, 1)[:, None, None]
        out[h // 2:] = below * (1 - ramp) + floor * ramp
        return out

    def set_ground(self, on):
        self.ground = bool(on)
        if self.env_orig is not None:
            self.env_img = self._grounded(self.env_orig)
            self.sh = sh9(self.env_img)
            self.env_dirty = True
        self.shadow_dirty = True

    def _ensure(self):
        if self.prog is None:
            self.prog = _link(VERT, FRAG, ["aPos", "aNrm", "aUV"])
            self.bg_prog = _link(BG_VERT, BG_FRAG, ["aPos"])
            self.ground_prog = _link(GROUND_VERT, GROUND_FRAG, ["aPos", "aNrm", "aUV"])
            tri = np.array([-1, -1, 3, -1, -1, 3], np.float32)
            self.bg_vbo = GL.glGenBuffers(1)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.bg_vbo)
            GL.glBufferData(GL.GL_ARRAY_BUFFER, tri.nbytes, ctypes.c_void_p(tri.ctypes.data), GL.GL_STATIC_DRAW)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        if self.env_img is None:
            try:
                self.set_env(getattr(self, "wanted_env", "") or "")
            except Exception as ex:                            # noqa: BLE001 – a missing HDRI: the studio
                self.error = f"HDRI: {ex}"
                self.set_env("")
        if self.env_dirty:
            if self.env_tex is None:
                self.env_tex = GL.glGenTextures(1)
            img = self.env_img
            h, w = img.shape[:2]
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.env_tex)
            GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 4)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGB16F, w, h, 0, GL.GL_RGB, GL.GL_FLOAT,
                            ctypes.c_void_p(img.ctypes.data))
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
            GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
            self.max_lod = max(1.0, math.log2(max(w, h)) - 2.0)
            self.env_dirty = False
        if self.ground and not self.ground_floor and self.env_orig is not None and (self.bg_dirty or
                                                                                    self.bg_tex is None):
            if self.bg_tex is None:
                self.bg_tex = GL.glGenTextures(1)
            img = np.ascontiguousarray(self.env_orig, np.float32)
            h, w = img.shape[:2]
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.bg_tex)
            GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 4)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGB16F, w, h, 0, GL.GL_RGB, GL.GL_FLOAT,
                            ctypes.c_void_p(img.ctypes.data))
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
            GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
            self.bg_dirty = False

    def _common(self, p):
        loc = lambda n: GL.glGetUniformLocation(p, n)
        GL.glActiveTexture(GL.GL_TEXTURE0 + ENV_UNIT)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.env_tex)
        GL.glUniform1i(loc("env"), ENV_UNIT)
        GL.glUniform1f(loc("envMaxLod"), float(self.max_lod))
        GL.glUniform1f(loc("envRot"), math.radians(float(self.rotation)))
        GL.glUniform1f(loc("exposure"), float(2.0 ** self.exposure))
        GL.glUniform3fv(loc("sh"), 9, np.ascontiguousarray(self.sh, np.float32))
        return loc

    def draw_background(self, proj, view):
        self._ensure()
        p = self.bg_prog
        GL.glUseProgram(p)
        loc = self._common(p)
        if self.ground and not self.ground_floor and self.bg_tex is not None:
            GL.glActiveTexture(GL.GL_TEXTURE0 + ENV_UNIT)      # shadow only: the HDRI behind without the floor
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.bg_tex)
        rot = np.identity(4, np.float32)
        rot[:3, :3] = view[:3, :3]
        inv = np.linalg.inv(proj @ rot).astype(np.float32)
        GL.glUniformMatrix4fv(loc("invProjView"), 1, GL.GL_TRUE, inv)
        GL.glUniform1f(loc("bgBlur"), float(self.bg_blur))
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.bg_vbo)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glActiveTexture(GL.GL_TEXTURE0)

    def normal_is_dx(self, model, mi):
        if self.normal_mode in ("gl", "dx"):
            return self.normal_mode == "dx"
        img = model.materials[mi].maps.get("Normal")
        try:
            import model3d
            import packing
            src = model3d._TEXSRC(img) if img is not None else None
            kind = packing.normal_kind(src)[0] if src else ""
        except Exception:                                  # noqa: BLE001
            kind = ""
        if kind:
            return kind == "dx"
        return False                                       # no hint in the name: OpenGL (glTF, Blender, Substance)

    def draw_model(self, r, vis, bind_mesh, mvp, mv, view):
        """The filled pass with all maps. r: the ModelRenderer (its textures and model)."""
        self._ensure()
        p = self.prog
        GL.glUseProgram(p)
        loc = self._common(p)
        GL.glUniformMatrix4fv(loc("mvp"), 1, GL.GL_TRUE, mvp)
        GL.glUniformMatrix4fv(loc("mv"), 1, GL.GL_TRUE, mv)
        v2w = np.ascontiguousarray(view[:3, :3].T, np.float32)        # view rotation inverse
        GL.glUniformMatrix3fv(loc("viewToWorld"), 1, GL.GL_TRUE, v2w)
        GL.glUniform1f(loc("normalStrength"), float(self.normal_strength))
        GL.glUniform1i(loc("useAO"), 1 if self.use_ao else 0)
        GL.glUniform1i(loc("debug"), int(self.debug))
        for k, (samp, _flag, _names) in enumerate(MAP_SLOTS):
            GL.glUniform1i(loc(samp), k)
        model = r.model
        for g in vis:
            mi = g["mat"]
            mat = model.materials[mi]
            texs = r.textures.get(mi, {})
            has_uv = bool(r._uv_buffer(g))
            override = getattr(r, "pbr_base_map", None)       # the UV checker / a picture as the base colour
            ov_tex = None
            if getattr(r, "pbr_maps_off", False):              # Textures off: PBR light, plain colours
                has_uv = False
            if override and has_uv:
                import view3d as _v3
                ov_tex = r._checker_tex() if override.startswith(_v3.CHECKER_PREFIX) else \
                    (r._picture_tex(override[len(_v3.PICTURE_PREFIX):]) or None)
            for k, (_samp, flag, names) in enumerate(MAP_SLOTS):
                t = next((texs.get(n) for n in names if texs.get(n)), None) if has_uv else None
                if k == 0 and ov_tex:
                    t = ov_tex
                GL.glActiveTexture(GL.GL_TEXTURE0 + k)
                GL.glBindTexture(GL.GL_TEXTURE_2D, t or 0)
                GL.glUniform1i(loc(flag), 1 if t else 0)
            # glTF ORM: R is occlusion when the model has no separate occlusion map or it is the same picture
            orm = texs.get("Roughness / Metallic")
            GL.glUniform1i(loc("ormAO"), 1 if (orm and (texs.get("Occlusion") in (None, orm))) else 0)
            base_tex = texs.get("Base colour") if has_uv else None
            col = mat.color if base_tex else (getattr(r, "shade_color", None) or mat.color)
            if ov_tex:
                col = (1.0, 1.0, 1.0)
            GL.glUniform3f(loc("color"), *[float(c) for c in col[:3]])
            GL.glUniform1f(loc("roughDefault"), 0.55)
            GL.glUniform1f(loc("metalDefault"), 0.0)
            GL.glUniform1i(loc("normalDX"), 1 if self.normal_is_dx(model, mi) else 0)
            bind_mesh(g)
            GL.glDrawElements(GL.GL_TRIANGLES, g["count"], GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
        for k in range(len(MAP_SLOTS)):
            GL.glActiveTexture(GL.GL_TEXTURE0 + k)
            GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glUseProgram(r.prog)


# ---------------------------------------------------------------- settings (QSettings) and the window
FIELDS = [("rotation", float, 0.0), ("exposure", float, 0.0), ("show_bg", bool, False), ("bg_blur", float, 2.5),
          ("normal_mode", str, "auto"), ("normal_strength", float, 1.0), ("use_ao", bool, True),
          ("ground", bool, False), ("ground_strength", float, 1.0), ("ground_floor", bool, True)]


def load_settings(pb, s):
    for k, typ, dflt in FIELDS:
        v = s.value("pbr_" + k, None)
        if v is None:
            setattr(pb, k, dflt)
        elif typ is bool:
            setattr(pb, k, v in (True, "true"))
        else:
            try:
                setattr(pb, k, typ(v))
            except (TypeError, ValueError):
                setattr(pb, k, dflt)
    pb.wanted_env = str(s.value("pbr_hdri", "") or "")


def save_settings(pb, s):
    for k, _typ, _d in FIELDS:
        s.setValue("pbr_" + k, getattr(pb, k))
    s.setValue("pbr_hdri", pb.env_path)


def recent_hdris(s):
    import json
    try:
        return [p for p in json.loads(s.value("pbr_recent", "[]") or "[]") if os.path.isfile(p)]
    except ValueError:
        return []


def remember_hdri(s, p):
    import json
    rec = [p] + [x for x in recent_hdris(s) if os.path.normcase(x) != os.path.normcase(p)]
    s.setValue("pbr_recent", json.dumps(rec[:8]))


def choose_hdri(parent, s, pb):
    from PySide6 import QtWidgets
    start = os.path.dirname(pb.env_path) if pb.env_path else s.value("pbr_dir", "")
    p, _ = QtWidgets.QFileDialog.getOpenFileName(parent, "HDRI for the light", start,
                                                 "HDRI (*.hdr *.exr);;Pictures (*.hdr *.exr *.png *.jpg *.tif)")
    if p:
        s.setValue("pbr_dir", os.path.dirname(p))
    return p


def make_window(main, QtCore, QtWidgets, QtGui):
    s = main.settings
    viewer = main.viewer
    pb = viewer.r3d.pbr

    class PBRWindow(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(main)
            self.setWindowTitle("PBR – light and maps")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            self.setModal(False)
            form = QtWidgets.QFormLayout(self)
            hr = QtWidgets.QHBoxLayout()
            self.cb_env = QtWidgets.QComboBox()
            self.cb_env.setMinimumWidth(260)
            self.cb_env.setToolTip("The picture all around the model that lights it (and is seen in reflections):\n"
                                   "an HDRI (.hdr / .exr, equirectangular), or the built-in soft studio")
            hr.addWidget(self.cb_env, 1)
            b = QtWidgets.QPushButton("Load HDRI…")
            b.setAutoDefault(False)
            b.clicked.connect(self.load)
            hr.addWidget(b)
            form.addRow("Light (HDRI)", hr)
            self.sl_rot = self._slider(-180, 180, int(round(pb.rotation)), " °")
            form.addRow("Turn the light", self.sl_rot[0])
            self.sl_exp = self._slider(-40, 40, int(round(pb.exposure * 10)), " EV", scale=10)
            form.addRow("Exposure", self.sl_exp[0])
            br = QtWidgets.QHBoxLayout()
            self.ck_bg = QtWidgets.QCheckBox("Show the HDRI behind the model")
            self.ck_bg.setChecked(pb.show_bg)
            br.addWidget(self.ck_bg)
            br.addWidget(QtWidgets.QLabel("  blur"))
            self.sp_blur = QtWidgets.QDoubleSpinBox()
            self.sp_blur.setRange(0, 8)
            self.sp_blur.setSingleStep(0.5)
            self.sp_blur.setValue(pb.bg_blur)
            br.addWidget(self.sp_blur)
            br.addStretch(1)
            form.addRow("Background", br)
            nr = QtWidgets.QHBoxLayout()
            self.cb_norm = QtWidgets.QComboBox()
            for name, k in (("Auto – by the file name (_GL / _DX), else OpenGL", "auto"),
                            ("OpenGL (+Y, green up) – Blender, Substance, glTF", "gl"),
                            ("DirectX (−Y, green down) – Unreal, 3ds Max", "dx")):
                self.cb_norm.addItem(name, k)
            self.cb_norm.setCurrentIndex(max(0, self.cb_norm.findData(pb.normal_mode)))
            self.cb_norm.setToolTip("Which way the normal map's green points. Wrong: bumps look dented and the\n"
                                    "light seems to come from the wrong side – try the other one.")
            nr.addWidget(self.cb_norm, 1)
            nr.addWidget(QtWidgets.QLabel("  strength"))
            self.sp_ns = QtWidgets.QDoubleSpinBox()
            self.sp_ns.setRange(0, 4)
            self.sp_ns.setSingleStep(0.25)
            self.sp_ns.setValue(pb.normal_strength)
            nr.addWidget(self.sp_ns)
            form.addRow("Normal map", nr)
            self.ck_ao = QtWidgets.QCheckBox("Use the occlusion map (AO, or the R of ORM)")
            self.ck_ao.setChecked(pb.use_ao)
            form.addRow("Occlusion", self.ck_ao)
            gr = QtWidgets.QHBoxLayout()
            self.ck_ground = QtWidgets.QCheckBox("Ground: soft shadow under the model, no light from below")
            self.ck_ground.setChecked(pb.ground)
            self.ck_ground.setToolTip("The model stands on the ground: a soft contact shadow where it is near the floor\n"
                                      "(darker where closer), and the lower half of the HDRI turns into a dark floor so\n"
                                      "nothing lights the model from below. No ray tracing; no shadows of the sun.")
            gr.addWidget(self.ck_ground)
            gr.addWidget(QtWidgets.QLabel("  shadow"))
            self.sp_gs = QtWidgets.QDoubleSpinBox()
            self.sp_gs.setRange(0, 2)
            self.sp_gs.setSingleStep(0.1)
            self.sp_gs.setValue(pb.ground_strength)
            gr.addWidget(self.sp_gs)
            self.ck_floor = QtWidgets.QCheckBox("floor seen")
            self.ck_floor.setChecked(pb.ground_floor)
            self.ck_floor.setToolTip("On: the dark floor shows in the HDRI behind the model.\n"
                                     "Off: shadow only – the HDRI behind stays as it is (a shadow catcher);\n"
                                     "the model is still not lit from below.")
            gr.addWidget(self.ck_floor)
            gr.addStretch(1)
            form.addRow("Ground", gr)
            self.cb_dbg = QtWidgets.QComboBox()
            for name, k in DEBUG_VIEWS:
                self.cb_dbg.addItem(name, k)
            self.cb_dbg.setCurrentIndex(max(0, self.cb_dbg.findData(pb.debug)))
            self.cb_dbg.setToolTip("Check one input of the look: what the model gets from each map")
            form.addRow("Show", self.cb_dbg)
            self.lbl = QtWidgets.QLabel()
            self.lbl.setWordWrap(True)
            self.lbl.setStyleSheet("color:#999;")
            form.addRow(self.lbl)
            bb = QtWidgets.QDialogButtonBox()
            rb = bb.addButton("Defaults", QtWidgets.QDialogButtonBox.ResetRole)
            rb.clicked.connect(self.defaults)
            bb.addButton(QtWidgets.QDialogButtonBox.Close).clicked.connect(self.close)
            form.addRow(bb)
            self._fill_envs()
            self.cb_env.currentIndexChanged.connect(self._env_chosen)
            for w in (self.ck_bg, self.ck_ao):
                w.toggled.connect(self.apply)
            self.ck_ground.toggled.connect(lambda on: (pb.set_ground(on), self.apply()))
            self.ck_floor.toggled.connect(self.apply)
            for w in (self.sp_blur, self.sp_ns, self.sp_gs):
                w.valueChanged.connect(self.apply)
            for w in (self.cb_norm, self.cb_dbg):
                w.currentIndexChanged.connect(self.apply)
            self._note()
            self.resize(560, 10)

        def _slider(self, lo, hi, val, unit, scale=1):
            w = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            sl.setRange(lo, hi)
            sl.setValue(val)
            lb = QtWidgets.QLabel()
            lb.setMinimumWidth(60)
            fmt = (lambda v: f"{v / scale:+.1f}{unit}") if scale != 1 else (lambda v: f"{v}{unit}")
            lb.setText(fmt(val))
            sl.valueChanged.connect(lambda v: (lb.setText(fmt(v)), self.apply()))
            sl.setToolTip("Double-click the number to reset")
            h.addWidget(sl, 1)
            h.addWidget(lb)
            return w, sl

        def _recent(self):
            return recent_hdris(s)

        def _fill_envs(self):
            self.cb_env.blockSignals(True)
            self.cb_env.clear()
            self.cb_env.addItem("Studio (built in)", "")
            for p in self._recent():
                self.cb_env.addItem(os.path.basename(p), p)
                self.cb_env.setItemData(self.cb_env.count() - 1, p, QtCore.Qt.ToolTipRole)
            k = self.cb_env.findData(pb.env_path or getattr(pb, "wanted_env", "") or "")
            self.cb_env.setCurrentIndex(max(0, k))
            self.cb_env.blockSignals(False)

        def load(self):
            p = choose_hdri(self, s, pb)
            if p and self._use(p):
                remember_hdri(s, p)
                self._fill_envs()

        def _load_old(self):
            start = os.path.dirname(pb.env_path) if pb.env_path else s.value("pbr_dir", "")
            p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "HDRI for the light", start,
                                                         "HDRI (*.hdr *.exr);;Pictures (*.hdr *.exr *.png *.jpg *.tif)")
            if not p:
                return
            s.setValue("pbr_dir", os.path.dirname(p))
            if self._use(p):
                import json
                rec = [p] + [x for x in self._recent() if os.path.normcase(x) != os.path.normcase(p)]
                s.setValue("pbr_recent", json.dumps(rec[:8]))
                self._fill_envs()

        def _env_chosen(self, *_):
            self._use(self.cb_env.currentData() or "")

        def _use(self, path):
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
            try:
                pb.set_env(path)
                ok = True
            except Exception as ex:                                # noqa: BLE001
                ok = False
                QtWidgets.QMessageBox.warning(self, "HDRI", f"Could not read the HDRI:\n{ex}")
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
            save_settings(pb, s)
            self._note()
            viewer.update()
            return ok

        def apply(self, *_):
            pb.rotation = float(self.sl_rot[1].value())
            pb.exposure = self.sl_exp[1].value() / 10.0
            pb.show_bg = self.ck_bg.isChecked()
            pb.bg_blur = self.sp_blur.value()
            pb.normal_mode = self.cb_norm.currentData()
            pb.normal_strength = self.sp_ns.value()
            pb.use_ao = self.ck_ao.isChecked()
            pb.ground_strength = self.sp_gs.value()
            pb.ground_floor = self.ck_floor.isChecked()
            pb.debug = int(self.cb_dbg.currentData())
            save_settings(pb, s)
            self._note()
            viewer.update()

        def hideEvent(self, e):
            s.setValue("pbr_win_pos", f"{self.x()},{self.y()}")    # opens there again next time
            super().hideEvent(e)

        def sync(self):
            """Show the current values (changed from the PBR button's menu or the keys)."""
            for w, v in ((self.ck_bg, pb.show_bg), (self.ck_ground, pb.ground), (self.ck_ao, pb.use_ao),
                         (self.ck_floor, pb.ground_floor)):
                w.blockSignals(True)
                w.setChecked(bool(v))
                w.blockSignals(False)
            self.cb_norm.blockSignals(True)
            self.cb_norm.setCurrentIndex(max(0, self.cb_norm.findData(pb.normal_mode)))
            self.cb_norm.blockSignals(False)
            self._fill_envs()
            self._note()

        def defaults(self):
            for w, v in ((self.sl_rot[1], 0), (self.sl_exp[1], 0)):
                w.setValue(v)
            self.ck_bg.setChecked(False)
            self.sp_blur.setValue(2.5)
            self.cb_norm.setCurrentIndex(0)
            self.sp_ns.setValue(1.0)
            self.ck_ao.setChecked(True)
            self.ck_ground.setChecked(False)
            self.sp_gs.setValue(1.0)
            self.ck_floor.setChecked(True)
            self.cb_dbg.setCurrentIndex(0)
            self.apply()

        def _note(self):
            m = viewer.model
            parts = []
            if m is not None:
                have = sorted({n for mat in m.materials for n in mat.maps})
                parts.append("Maps used: " + (", ".join(have) if have else "none – the model's colours"))
            parts.append(f"Light: {pb.env_name}")
            if pb.error:
                parts.append("⚠ " + pb.error)
            self.lbl.setText("\n".join(parts) + "\nNo ray tracing: reflections come from the HDRI (blurrier "
                             "for rough surfaces), no shadows between objects.")

    return PBRWindow()


# ---------------------------------------------------------------- the ground's contact shadow (no ray tracing)
def contact_shadow(model, matrix, hidden, size=256):
    """(alpha image size × size float32, (x0, z0, x1, z1), ground y) – a soft dark patch under the model: parts
    near the ground darken more; made from the triangles seen from above, blurred."""
    import cv2
    pts, tris = [], []
    off = 0
    for k, me in enumerate(model.meshes):
        if k in hidden or me.positions is None or not len(me.positions):
            continue
        p = me.positions @ matrix[:3, :3].T + matrix[:3, 3]
        pts.append(p)
        tris.append(me.indices.reshape(-1, 3) + off)
        off += len(p)
    if not pts:
        return None
    P = np.concatenate(pts).astype(np.float64)
    T = np.concatenate(tris)
    lo, hi = P.min(axis=0), P.max(axis=0)
    y0 = lo[1]
    ext = max(hi[0] - lo[0], hi[2] - lo[2], 1e-9)
    pad = ext * 0.35
    x0, x1 = lo[0] - pad, hi[0] + pad
    z0, z1 = lo[2] - pad, hi[2] + pad
    span = max(x1 - x0, z1 - z0)
    cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
    x0, x1, z0, z1 = cx - span / 2, cx + span / 2, cz - span / 2, cz + span / 2
    height = max(hi[1] - lo[1], 1e-9)
    reach = max(height * 0.35, ext * 0.08)            # how high above the ground a part still darkens it
    uv = np.empty((len(P), 2), np.float64)
    uv[:, 0] = (P[:, 0] - x0) / span * size
    uv[:, 1] = (P[:, 2] - z0) / span * size
    tri_h = P[T][:, :, 1].min(axis=1) - y0
    img = np.zeros((size, size), np.float32)
    bins = [(0.0, 0.05, 1.0), (0.05, 0.15, 0.75), (0.15, 0.35, 0.5), (0.35, 0.7, 0.3), (0.7, 1.0, 0.15)]
    for a, b, val in bins:
        sel = (tri_h >= a * reach) & (tri_h < b * reach)
        if not sel.any():
            continue
        layer = np.zeros((size, size), np.float32)
        poly = np.round(uv[T[sel]] * 4).astype(np.int32)        # subpixel precision (shift 2)
        cv2.fillPoly(layer, list(poly), float(val), lineType=cv2.LINE_8, shift=2)
        np.maximum(img, layer, out=img)
    near = cv2.GaussianBlur(img, (0, 0), size * 0.012)
    wide = cv2.GaussianBlur(img, (0, 0), size * 0.05)
    out = np.clip(near * 0.55 + wide * 0.75, 0, 1).astype(np.float32)
    return out, (x0, z0, x1, z1), y0, span


def _ground_update(pb, r):
    """Make the shadow texture and the quad when the model, its hidden parts or its placement changed."""
    import time
    sig = (id(r.model), tuple(sorted(r.hidden)), r.model_matrix().tobytes())
    if not pb.shadow_dirty and sig == pb.shadow_sig and pb.shadow_tex is not None:
        return True
    now = time.monotonic()
    every = 0.08 if getattr(r, "pose_bounds", None) is not None else 0.25   # a playing animation: ~12 a second
    if pb.shadow_tex is not None and sig == pb.shadow_sig and now - getattr(pb, "_shadow_t", 0) < every:
        pb._shadow_waiting = True                     # the view asks for one more frame, so the last pose
        return True                                   # gets its shadow too (it stayed behind after stopping)
    pb._shadow_waiting = False
    pb._shadow_t = now
    res = contact_shadow(r.model, r.model_matrix(), r.hidden)
    pb.shadow_sig, pb.shadow_dirty = sig, False
    if res is None:
        return False
    img, (x0, z0, x1, z1), y0, span = res
    y = y0 - span * 0.0005
    if pb.shadow_tex is None:
        pb.shadow_tex = GL.glGenTextures(1)
    GL.glBindTexture(GL.GL_TEXTURE_2D, pb.shadow_tex)
    GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
    a = np.ascontiguousarray(img, np.float32)
    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_R16F, a.shape[1], a.shape[0], 0, GL.GL_RED, GL.GL_FLOAT,
                    ctypes.c_void_p(a.ctypes.data))
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
    GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
    pos = np.array([[x0, y, z0], [x1, y, z0], [x1, y, z1], [x0, y, z0], [x1, y, z1], [x0, y, z1]], np.float32)
    uvs = np.array([[0, 0], [1, 0], [1, 1], [0, 0], [1, 1], [0, 1]], np.float32)
    if pb.shadow_quad is None:
        pb.shadow_quad = (GL.glGenBuffers(1), GL.glGenBuffers(1))
    for vbo, arr in zip(pb.shadow_quad, (pos, uvs)):
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, arr.nbytes, ctypes.c_void_p(arr.ctypes.data), GL.GL_STATIC_DRAW)
    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
    return True


def draw_ground(pb, r, mvp_world):
    """The soft contact shadow, after the model (the model hides it where it stands in front)."""
    pb._ensure()
    try:
        if not _ground_update(pb, r):
            return
    except Exception as ex:                                   # noqa: BLE001
        pb.error = f"Ground: {ex}"
        return
    p = pb.ground_prog
    GL.glUseProgram(p)
    loc = lambda n: GL.glGetUniformLocation(p, n)
    GL.glUniformMatrix4fv(loc("mvp"), 1, GL.GL_TRUE, mvp_world)
    GL.glUniform1f(loc("strength"), float(pb.ground_strength))
    GL.glActiveTexture(GL.GL_TEXTURE0)
    GL.glBindTexture(GL.GL_TEXTURE_2D, pb.shadow_tex)
    GL.glUniform1i(loc("shadowMap"), 0)
    GL.glEnable(GL.GL_BLEND)
    # colour: darken; alpha: add coverage, so the shadow also shows on a transparent picture (previews)
    GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
    GL.glDepthMask(GL.GL_FALSE)
    GL.glDisableVertexAttribArray(1)
    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, pb.shadow_quad[0])
    GL.glEnableVertexAttribArray(0)
    GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, pb.shadow_quad[1])
    GL.glEnableVertexAttribArray(2)
    GL.glVertexAttribPointer(2, 2, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
    GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)
    GL.glDisableVertexAttribArray(2)
    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
    GL.glDepthMask(GL.GL_TRUE)
    GL.glDisable(GL.GL_BLEND)
    GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
    GL.glUseProgram(r.prog)
