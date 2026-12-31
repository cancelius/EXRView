"""
EXR View - a fast image sequence viewer for EXR renders.

Run:  python exrview.py [file_or_folder]
"""
import bisect
import math
import json
import collections
import copy
import ctypes
import os
import sys
import time

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from OpenGL import GL

import core
import color
import model3d
import view3d
import exporter
import packing
import grade as gradelib
import audio
import rename
import overlays
import meshcheck
import checker
import model_export
import gizmo
import anim3d

APP_NAME = "EXR View"
VERSION = "2.71.0"

IMG_PATTERNS = " ".join("*" + x for x in sorted(core.IMAGE_EXTS)) + " *.EXR"
VIDEO_PATTERNS = " ".join("*" + x for x in sorted(core.VIDEO_EXTS))
MODEL_PATTERNS = " ".join("*" + x for x in sorted(model3d.MODEL_EXTS))
VIEW_MODES = ["Linear (raw)", "sRGB", "Rec.709", "Gamma 2.2", "OCIO"]
EYES = [("Full", (0.0, 0.0, 1.0, 1.0)),
        ("Top eye", (0.0, 0.0, 1.0, 0.5)),
        ("Bottom eye", (0.0, 0.5, 1.0, 1.0)),
        ("Left half", (0.0, 0.0, 0.5, 1.0)),
        ("Right half", (0.5, 0.0, 1.0, 1.0))]
CHANNELS = ["RGB", "R", "G", "B", "A", "L"]

VERT = """
#version 120
varying vec2 uv;
void main() {
    uv = gl_MultiTexCoord0.xy;
    gl_Position = vec4(gl_Vertex.xy, 0.0, 1.0);
}
"""

FRAG_HEAD = """
uniform sampler2D img;
uniform sampler2D imgB;    // A|B difference: the second image
uniform int diffMode;      // 1: show |A - B| * diffGain
uniform int wipeSide;      // A|B wipe: 0 off, -1 keep the A side of the line, 1 keep the B side
uniform vec2 wipeP;        // a point on the wipe line (window pixels, y up)
uniform vec2 wipeN;        // line normal, pointing to the B side
uniform float diffGain;
uniform sampler3D lut;
uniform float gain;
uniform float gammaInv;
uniform int mode;
uniform int chan;
uniform int nch;
uniform int flipG;         // 1: green turned over (normal map OpenGL <-> DirectX)
uniform int checker;
uniform vec3 checkA;       // the two checker colours (display values); equal = solid background
uniform vec3 checkB;
uniform float checkSize;   // square size in screen pixels
uniform float lo;
uniform float hi;
uniform float lutN;

""" + gradelib.GLSL + """
float srgb(float c) { c = max(c, 0.0); return c <= 0.0031308 ? 12.92 * c : 1.055 * pow(c, 1.0 / 2.4) - 0.055; }
float r709(float c) { c = max(c, 0.0); return c < 0.018 ? 4.5 * c : 1.099 * pow(c, 0.45) - 0.099; }

vec3 viewTransform(vec3 c) {
    vec3 o;
    if (mode == 0) o = c;
    else if (mode == 1) o = vec3(srgb(c.r), srgb(c.g), srgb(c.b));
    else if (mode == 2) o = vec3(r709(c.r), r709(c.g), r709(c.b));
    else if (mode == 3) o = pow(max(c, vec3(0.0)), vec3(1.0 / 2.2));
    else {
        vec3 x = (log2(max(c, vec3(0.0)) + exp2(lo)) - lo) / (hi - lo);
        x = clamp(x, 0.0, 1.0) * ((lutN - 1.0) / lutN) + 0.5 / lutN;
        o = texture3D(lut, x).rgb;
    }
    if (gammaInv != 1.0) o = pow(max(o, vec3(0.0)), vec3(gammaInv));
    return lookCube(o);
}

vec4 shade(vec4 t) {
    if (flipG == 1 && nch >= 3) t.g = 1.0 - t.g;
    vec3 c;
    float a = 1.0;
    if (nch == 1) { c = vec3(t.r); }
    else if (nch == 2) { c = vec3(t.r); a = t.g; }
    else { c = t.rgb; if (nch == 4) a = t.a; }

    if (chan == 4) return vec4(vec3(clamp(a, 0.0, 1.0)), 1.0);
    if (chan == 1) c = vec3(c.r);
    else if (chan == 2) c = vec3(c.g);
    else if (chan == 3) c = vec3(c.b);
    else if (chan == 5) c = vec3(dot(c, vec3(0.2126, 0.7152, 0.0722)));

    if (checker == 1 && (nch == 4 || nch == 2)) {
        // premultiplied EXR: un-premultiply, transform, composite over a checkerboard
        float aa = clamp(a, 0.0, 1.0);
        vec3 cu = a > 0.00001 ? c / a : vec3(0.0);
        vec2 q = floor(gl_FragCoord.xy / checkSize);
        float k = mod(q.x + q.y, 2.0);
        vec3 bg = mix(checkA, checkB, k);
        return vec4(mix(bg, viewTransform(grade(cu * gain)), aa), 1.0);
    }
    return vec4(viewTransform(grade(c * gain)), 1.0);
}
"""

FRAG = "#version 120\n" + FRAG_HEAD + """
varying vec2 uv;
void main() {
    if (wipeSide != 0 && dot(gl_FragCoord.xy - wipeP, wipeN) * float(wipeSide) < 0.0) discard;
    vec4 c = texture2D(img, uv);
    if (diffMode == 1) c = vec4(abs(c.rgb - texture2D(imgB, uv).rgb) * diffGain, 1.0);
    gl_FragColor = shade(c);
}
"""

# 360 view: every screen pixel is a view ray; the equirectangular frame is
# sampled by longitude/latitude (we stand in the centre of the sphere).
# Compose layers on the GPU: the base and each layer into a float buffer, in linear light, premultiplied
VERT_COMP = """
#version 120
varying vec2 uv;
void main() { uv = gl_MultiTexCoord0.xy; gl_Position = gl_Vertex; }
"""
FRAG_COMP = """
#version 120
uniform sampler2D acc;
uniform sampler2D lay;
uniform int stage;        // 0 = the base, 1 = a layer over it, 2 = back to display colour
uniform int nch;
uniform int lin;          // 1 = the picture is linear already (EXR), 0 = display colour (PNG, video …)
uniform int alphaMode;    // 0 as stored, 1 straight (premultiply), 2 ignore
uniform int blend;        // index in compose.BLENDS
uniform float opacity;
uniform int showBase;
uniform vec4 rect;        // the layer on the canvas (x0, y0, x1, y1 in texture coordinates)
uniform vec3 aGain;       // adjustment layer: exposure × temperature × tint
uniform mat3 aMat;        //   saturation and hue
uniform float aGamma;
uniform float aCon;
uniform float aOff;
uniform int lAdj;         // 1: the layer's own colour adjustment (the a* uniforms) before blending
varying vec2 uv;
vec3 s2l(vec3 c) { return mix(c / 12.92, pow((max(c, 0.0) + 0.055) / 1.055, vec3(2.4)), step(0.04045, c)); }
vec3 l2s(vec3 c) { c = max(c, 0.0); return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c)); }
float lum(vec3 c) { return dot(c, vec3(0.3, 0.59, 0.11)); }
vec3 clipColor(vec3 c) {
    float l = lum(c); float n = min(c.r, min(c.g, c.b)); float x = max(c.r, max(c.g, c.b));
    if (n < 0.0) c = l + (c - l) * l / max(l - n, 0.000001);
    if (x > 1.0) c = l + (c - l) * (1.0 - l) / max(x - l, 0.000001);
    return c;
}
vec3 setLum(vec3 c, float l) { return clipColor(c + (l - lum(c))); }
float sat(vec3 c) { return max(c.r, max(c.g, c.b)) - min(c.r, min(c.g, c.b)); }
vec3 setSat(vec3 c, float s) {
    float mx = max(c.r, max(c.g, c.b)); float mn = min(c.r, min(c.g, c.b)); float r = mx - mn;
    return r > 0.000001 ? (c - mn) * s / r : vec3(0.0);
}
float dodge(float b, float s) { return b <= 0.0 ? 0.0 : (s >= 1.0 ? 1.0 : min(1.0, b / (1.0 - s))); }
float burn(float b, float s) { return b >= 1.0 ? 1.0 : (s <= 0.0 ? 0.0 : 1.0 - min(1.0, (1.0 - b) / s)); }
float softL(float b, float s) {
    float d = b <= 0.25 ? ((16.0 * b - 12.0) * b + 4.0) * b : sqrt(max(b, 0.0));
    return s <= 0.5 ? b - (1.0 - 2.0 * s) * b * (1.0 - b) : b + (2.0 * s - 1.0) * (d - b);
}
float hardL(float b, float s) { return s <= 0.5 ? b * 2.0 * s : b + (2.0 * s - 1.0) - b * (2.0 * s - 1.0); }
float vivid(float b, float s) { return s <= 0.5 ? burn(b, 2.0 * s) : dodge(b, 2.0 * (s - 0.5)); }
float pinL(float b, float s) { return s <= 0.5 ? min(b, 2.0 * s) : max(b, 2.0 * s - 1.0); }
// the mode numbers follow compose.BLENDS
vec3 blendFn(int m, vec3 b, vec3 s) {
    if (m == 1) return min(b, s);
    if (m == 2) return b * s;
    if (m == 3) return vec3(burn(b.r, s.r), burn(b.g, s.g), burn(b.b, s.b));
    if (m == 4) return max(b + s - 1.0, 0.0);
    if (m == 5) return lum(s) < lum(b) ? s : b;
    if (m == 7) return max(b, s);
    if (m == 8) return b + s - b * s;
    if (m == 9) return vec3(dodge(b.r, s.r), dodge(b.g, s.g), dodge(b.b, s.b));
    if (m == 10) return lum(s) > lum(b) ? s : b;
    if (m == 11) return vec3(hardL(s.r, b.r), hardL(s.g, b.g), hardL(s.b, b.b));
    if (m == 12) return vec3(softL(b.r, s.r), softL(b.g, s.g), softL(b.b, s.b));
    if (m == 13) return vec3(hardL(b.r, s.r), hardL(b.g, s.g), hardL(b.b, s.b));
    if (m == 14) return max(b + 2.0 * s - 1.0, 0.0);
    if (m == 15) return vec3(vivid(b.r, s.r), vivid(b.g, s.g), vivid(b.b, s.b));
    if (m == 16) return vec3(pinL(b.r, s.r), pinL(b.g, s.g), pinL(b.b, s.b));
    if (m == 17) return step(1.0, b + s);
    if (m == 18) return abs(b - s);
    if (m == 19) return b + s - 2.0 * b * s;
    if (m == 20) return max(b - s, 0.0);
    if (m == 21) return b / max(s, 0.0001);
    if (m == 22) return setLum(setSat(s, sat(b)), lum(b));
    if (m == 23) return setLum(setSat(b, sat(s)), lum(b));
    if (m == 24) return setLum(s, lum(b));
    if (m == 25) return setLum(b, lum(s));
    return s;
}
vec3 adjustColor(vec3 c) {
    c = aMat * (c * aGain);
    if (aGamma != 1.0) c = sign(c) * pow(abs(c), vec3(1.0 / max(aGamma, 0.01)));
    if (aCon != 0.0) {
        float f = aCon < 0.0 ? 1.0 + aCon : 1.0 / max(1.0 - aCon * 0.98, 0.02);
        vec3 pc = 0.18 * pow(max(c, 0.0) / 0.18, vec3(f));
        c = mix(c, pc, step(0.0, c));
    }
    return c + aOff;
}
vec4 fetch(vec2 p) {
    vec4 v = texture2D(lay, p);
    if (nch == 1) return vec4(v.rrr, 1.0);
    if (nch == 2) return vec4(v.rrr, v.g);
    if (nch == 3) return vec4(v.rgb, 1.0);
    return v;
}
vec4 toLin(vec4 c) {
    if (lin == 1) return c;
    if (c.a >= 0.9999) return vec4(s2l(c.rgb), c.a);
    if (c.a <= 0.000001) return vec4(0.0, 0.0, 0.0, c.a);
    return vec4(s2l(c.rgb / c.a) * c.a, c.a);
}
void main() {
    if (stage == 0) {
        vec4 c = toLin(fetch(uv));
        gl_FragColor = showBase == 1 ? c : vec4(0.0);
        return;
    }
    vec4 o = texture2D(acc, uv);
    if (stage == 3) {                                   // an adjustment layer over everything below
        vec3 c = adjustColor(o.a > 0.000001 ? o.rgb / o.a : vec3(0.0));
        gl_FragColor = vec4(o.rgb * (1.0 - opacity) + c * o.a * opacity, o.a);
        return;
    }
    if (stage == 2) {
        if (o.a >= 0.9999) gl_FragColor = vec4(l2s(o.rgb), o.a);
        else if (o.a <= 0.000001) gl_FragColor = vec4(0.0, 0.0, 0.0, o.a);
        else gl_FragColor = vec4(l2s(o.rgb / o.a) * o.a, o.a);
        return;
    }
    vec2 q = (uv - rect.xy) / (rect.zw - rect.xy);
    vec4 L = vec4(0.0);
    if (q.x >= 0.0 && q.x <= 1.0 && q.y >= 0.0 && q.y <= 1.0) {
        L = fetch(q);
        if (alphaMode == 1) L.rgb *= L.a;
        if (alphaMode == 2) L.a = 1.0;
        L = toLin(L);
        if (lAdj == 1 && L.a > 0.000001) L.rgb = adjustColor(L.rgb / L.a) * L.a;
    }
    float a = L.a * opacity;
    if (blend == 6) { o.rgb += L.rgb * opacity; o.a += a * (1.0 - o.a); }          // Add
    else if (blend == 26) { o *= 1.0 - opacity + opacity * L.a; }                   // Stencil Alpha
    else if (blend == 27) { o *= 1.0 - a; }                                         // Silhouette Alpha
    else if (blend == 0) { o.rgb = L.rgb * opacity + o.rgb * (1.0 - a); o.a = a + o.a * (1.0 - a); }
    else {
        float ab = o.a;
        vec3 cb = ab > 0.000001 ? o.rgb / ab : vec3(0.0);
        vec3 cs = L.a > 0.000001 ? L.rgb / L.a : vec3(0.0);
        o.rgb = cs * a * (1.0 - ab) + cb * ab * (1.0 - a) + a * ab * blendFn(blend, cb, cs);
        o.a = a + ab * (1.0 - a);
    }
    o.a = clamp(o.a, 0.0, 1.0);
    gl_FragColor = o;
}
"""


class _CompFD:
    """What the display pass needs to know about the composed picture (it lives on the GPU only)."""
    def __init__(self, base, w, h):
        self.pixels = base.pixels                      # for the checks and the pixel readout (the base)
        self.width, self.height, self.nch = w, h, 4
        self.full_width, self.full_height = base.full_width, base.full_height
        self.channel_names = ["R", "G", "B", "A"]
        self.error = None


VERT_PANO = VERT.replace("#version 120", "#version 130")

FRAG_PANO = "#version 130\n" + FRAG_HEAD + """
varying vec2 uv;            // here: normalized screen position, -1..1
uniform float yaw;
uniform float pitch;
uniform float tanHalf;      // tan(horizontal FOV / 2)
uniform float aspect;       // width / height
uniform vec4 eye;           // u0, v0, u1, v1 of the eye area in the texture
const float PI = 3.14159265358979;

void main() {
    if (wipeSide != 0 && dot(gl_FragCoord.xy - wipeP, wipeN) * float(wipeSide) < 0.0) discard;
    vec3 d = normalize(vec3(uv.x * tanHalf, uv.y * tanHalf / aspect, 1.0));
    float cp = cos(pitch), sp = sin(pitch);
    d = vec3(d.x, d.y * cp + d.z * sp, -d.y * sp + d.z * cp);
    float cy = cos(yaw), sy = sin(yaw);
    d = vec3(d.x * cy + d.z * sy, d.y, -d.x * sy + d.z * cy);
    float lon = atan(d.x, d.z);
    float lat = asin(clamp(d.y, -1.0, 1.0));
    vec2 st = vec2(0.5 + lon / (2.0 * PI), 0.5 - lat / PI);
    vec2 size = eye.zw - eye.xy;
    // texture gradients without the jump at the left/right seam (no blurry line)
    vec2 dx = dFdx(st), dy = dFdy(st);
    float w = fract(st.x + 0.5);
    float dxw = dFdx(w), dyw = dFdy(w);
    if (abs(dxw) < abs(dx.x)) dx.x = dxw;
    if (abs(dyw) < abs(dy.x)) dy.x = dyw;
    vec4 c = textureGrad(img, eye.xy + st * size, dx * size, dy * size);
    if (diffMode == 1)
        c = vec4(abs(c.rgb - textureGrad(imgB, eye.xy + st * size, dx * size, dy * size).rgb) * diffGain, 1.0);
    gl_FragColor = shade(c);
}
"""


def _compile(src, kind):
    sh = GL.glCreateShader(kind)
    GL.glShaderSource(sh, src)
    GL.glCompileShader(sh)
    if not GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS):
        raise RuntimeError(GL.glGetShaderInfoLog(sh).decode(errors="replace"))
    return sh





_HP_TAILS = ("_highpoly", "_high_poly", "-highpoly", " highpoly", "_hipoly", "_hi_poly", "_high", "_hp", "-hp",
             " hp", ".hp", "_hi", "_sculpt", "_hires", "_hi_res", "_highres", "_high_res", "_raw", "_scan", "_dense")


def lp_name(name, taken=()):
    """The retopologised mesh's name: the high-poly tail (_HP, _HighPoly, _high …) dropped, _LP added."""
    base = (name or "mesh").strip()
    low = base.lower()
    for tail in sorted(_HP_TAILS, key=len, reverse=True):
        if low.endswith(tail) and len(base) > len(tail):
            base = base[:-len(tail)]
            break
    import re
    base = re.sub(r"[ _\-.]\d+(\.\d+)?[kKmM](_?(tris|polys|faces))?$", "", base) or base   # Coat_200k -> Coat
    out = base.rstrip(" _-.") + "_LP"
    k = 2
    while out in taken:
        out = f"{base.rstrip(' _-.')}_LP{k}"
        k += 1
    return out


class _FullSignal(QtCore.QObject):
    """Full when paused: the background read hands the frame to the main thread."""
    done = QtCore.Signal(object)

class _PosSaver(QtCore.QObject):
    """Remembers where the user moved a window (only moves while it is shown)."""

    def __init__(self, settings, key, parent):
        super().__init__(parent)
        self.settings, self.key = settings, key

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Move and obj.isVisible() and not obj.isMinimized():
            self.settings.setValue(self.key, f"{obj.x()},{obj.y()}")
        return False

def _gl_pixel_defaults():
    """Pixel upload settings back to OpenGL's defaults before QPainter draws text over the view.
    Our frame uploads use 1-byte rows (EXR / half float); Qt's glyph cache expects 4 – letters came out
    as diagonal stripes at sizes Qt draws from its glyph cache (small text)."""
    try:
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 4)
        GL.glPixelStorei(GL.GL_PACK_ALIGNMENT, 4)
        GL.glPixelStorei(GL.GL_UNPACK_ROW_LENGTH, 0)
        GL.glActiveTexture(GL.GL_TEXTURE0)
    except Exception:                                  # noqa: BLE001
        pass

class Viewer(QOpenGLWidget):
    pixelHover = QtCore.Signal(float, float)   # image coords (full-res pixels), or -1
    zoomChanged = QtCore.Signal(float)
    fileDropped = QtCore.Signal(str)
    scrubStart = QtCore.Signal()
    scrubMove = QtCore.Signal(float)     # horizontal drag as fraction of the view width
    infoRequested = QtCore.Signal(QtCore.QPoint)
    bg3d = (0.20, 0.205, 0.22)                           # 3D background (Settings in 3D)
    modelClicked = QtCore.Signal(float, float, bool)      # physical pixels, Ctrl held
    wipeMoved = QtCore.Signal(float)
    compFailed = QtCore.Signal(str)      # Compose on the GPU gave up (out of graphics memory …): CPU instead
    compNote = QtCore.Signal(str)        # Compose: e.g. the layers shown at ½ (not enough graphics memory)
    glReady = QtCore.Signal()            # the graphics context is set up (Compose can move to the GPU)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setAcceptDrops(True)
        self.prog = None
        self.tex = None
        self.lut_tex = None
        self.tex_shape = None
        self.frame = None          # FrameData currently on GPU (or to upload)
        self.dirty = False
        # A|B compare: the second image and how the two are shown
        self.comp = None           # Compose on the GPU: {"layers": [...], "base_linear", "show_base"} or None
        self.comp_dirty = True
        self.prog_comp = None
        self.comp_fbo = None
        self.comp_tex = [None, None]
        self.comp_size = None
        self.comp_result = None    # (texture, _CompFD) of the last composition
        self.layer_tex = {}        # layer key -> [texture, shape, FrameData uploaded]
        self.layer_step = 1        # layers shown at 1/step when the graphics memory is short
        self.layer_mover = None    # Compose ▸ Move on the view: drags the selected layer (press / move / release / paint)
        self.comp_note = ""
        self.frame_b = None
        self.tex_b = None
        self.tex_b_shape = None
        self.dirty_b = False
        self.cmp_mode = "off"      # off (one image) | wipe | side | diff
        self.show_b = False        # in "off" mode: show B instead of A
        self.wipe = 0.5            # wipe point x: fraction of the image (360 view: of the window)
        self.wipe_y = 0.5          # wipe point y
        self.wipe_ang = 0.0        # wipe line angle, radians; 0 = vertical, B on the right
        self.diff_gain = 1.0
        self.label_a = ""
        self.label_b = ""
        self.show_labels = True    # A / B name tags on the image
        self.labels_bottom = False  # … in the bottom corners (the pictures' own burn-ins are often at the top)
        self.b_missing = ""        # text when B's frame for this position is missing or broken
        self.hover_b = False       # the last hovered pixel belongs to B
        self.wipe_drag = None      # None | "move" | "rot"
        self.overlays = None       # overlays.Overlays (set by the main window)
        self.guide_drag = None     # index of the guide being dragged
        self.mouse_pos = None      # last mouse position (for the ruler marks)
        self.side_swap = False     # side by side: B on the left
        self.info_b = False        # the last right-click was on B
        self.zoom = 1.0
        self.pan = QtCore.QPointF(0, 0)
        self.fit_mode = True
        self.drag_start = None
        self.pano = False          # 360 view
        self.yaw = 0.0             # radians
        self.pitch = 0.0
        self.fov = 90.0            # horizontal, degrees
        self.prog_pano = None
        self.pano_error = None
        self.r3d = view3d.ModelRenderer()   # simple 3D model viewer
        self.model = None
        self.model_error = None
        self.mode = 1
        self.gain = 1.0
        self.gamma = 1.0
        self.chan = 0
        self.flip_g = False                 # normal map: green turned over (OpenGL <-> DirectX)
        self.checker = False
        self.check_a = (0.33, 0.33, 0.33)   # checker colours and square size (see CHECKER_STYLES)
        self.check_b = (0.39, 0.39, 0.39)
        self.check_size = 12.0
        self.eye = EYES[0][1]
        self.scrub_x0 = None
        self.pending_lut = None
        self.mode_b = None         # A|B: B's own view transform (None = same as A)
        self.lut_b_tex = None      # B's own OCIO LUT (input space of B)
        self.lut_b_n = 2.0
        self.pending_lut_b = None
        self.use_lut_b = False
        self.b_colour_tag = ""     # shown next to B's name, e.g. "sRGB"
        self.grade_vals = None     # colour adjust: (slope, offset, power, sat) or None
        self.look_vals = None      # opened CDL (slope, offset, power, sat) or None
        self.cube_data = None      # opened .cube LUT (n, n, n, 3) or None
        self._cube_uploaded = None
        self.cube_n = 2.0
        self.grade_b = True        # also on B
        self.lut_n = 2.0
        self.overlay = QtWidgets.QLabel(self)
        self.overlay.setStyleSheet("color:#ffd36b; background:rgba(0,0,0,150); padding:6px 10px; "
                                   "border-radius:4px; font-size:13px;")
        self.overlay.hide()
        self.freeze_badge = QtWidgets.QLabel(self)
        self.freeze_badge.setStyleSheet("color:#bfe3ff; background:rgba(20,60,100,190); padding:4px 9px; "
                                        "border-radius:4px; font-size:12px; font-weight:bold;")
        self.freeze_badge.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        self.freeze_badge.hide()
        self.freeze_a = None       # frame number A is frozen at (shown with the names / in the badge)
        self.freeze_b = None
        self.hint = QtWidgets.QLabel(
            "Drop an EXR file or folder here\nor press Ctrl+O", self)
        self.hint.setAlignment(QtCore.Qt.AlignCenter)
        self.hint.setStyleSheet("color:#777; font-size:16px; background:transparent;")

    # ---- state setters ----
    def set_frame(self, fd):
        first = self.frame is None
        self.frame = fd
        self.dirty = True
        self.comp_dirty = True
        self.hint.hide()
        if (first or self.fit_mode) and not self.pano:
            self.fit()
        self.update()

    def set_compose(self, spec):
        self.comp = spec
        self.comp_dirty = True
        self.update()

    def gpu_compose_ok(self):
        return self.prog_comp is not None

    def set_frame_b(self, fd):
        first = self.frame_b is None
        self.frame_b = fd
        self.dirty_b = fd is not None
        if first and fd is not None and self.fit_mode and not self.pano and self.cmp_mode == "side":
            self.fit()                     # side by side is twice as wide: fit again
        self.update()

    def compare_active(self):
        return self.frame_b is not None and self.cmp_mode in ("wipe", "side", "diff")

    def _side(self):
        return self.cmp_mode == "side" and self.frame_b is not None

    def set_model(self, model):
        self.model = model
        self.r3d.set_model(model)
        if model is not None:
            self.unsetCursor()              # no guide / wipe cursor from the image view in 3D
            self.hint.hide()
        self.update()

    def render_model_image(self, w, h, transparent=False, grid=True, axes=True, bg_picture=True):
        """Render the current 3D view off-screen at w x h pixels -> QImage (labels included)."""
        from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat
        if self.model is None:
            return None
        r = self.r3d
        self.makeCurrent()
        try:
            maxsz = int(GL.glGetIntegerv(GL.GL_MAX_RENDERBUFFER_SIZE))
            k = min(1.0, maxsz / max(w, h))
            w, h = max(1, int(w * k)), max(1, int(h * k))
            fmt = QOpenGLFramebufferObjectFormat()
            fmt.setAttachment(QOpenGLFramebufferObject.CombinedDepthStencil)
            fmt.setSamples(4)
            fbo = QOpenGLFramebufferObject(w, h, fmt)
            fbo.bind()
            GL.glViewport(0, 0, w, h)
            if transparent:      # premultiplied alpha: an empty pixel must be (0,0,0,0)
                GL.glClearColor(0.0, 0.0, 0.0, 0.0)
            else:
                GL.glClearColor(*self.bg3d, 1.0)
            GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
            keep = (r.show_grid, r.show_axes)
            r.show_grid, r.show_axes = grid, axes
            pic = r.bg_pic
            if transparent or not bg_picture:
                r.bg_pic = None                           # see-through (or left out): no background picture
            try:
                r.draw(w, h)
            finally:
                r.bg_pic = pic
            img = fbo.toImage()
            fbo.release()
            if axes:
                scale = w / max(1.0, self.width() * self._dpr())
                p = QtGui.QPainter(img)
                r.paint_overlay(p, w, h, 1.0, gizmo=False, scale=max(1.0, scale))
                p.end()
            r.show_grid, r.show_axes = keep
        finally:
            self.doneCurrent()
            self.update()
        return img

    def set_freeze_badge(self, text, bottom=False):
        if text:
            if self.freeze_badge.text() != text:
                self.freeze_badge.setText(text)
                self.freeze_badge.adjustSize()
            self._freeze_bottom = bottom
            self._place_freeze_badge()
            if not self.freeze_badge.isVisible():
                self.freeze_badge.show()
        elif self.freeze_badge.isVisible():
            self.freeze_badge.hide()

    def _ruler_gap(self):
        """Extra space at the top / left while the rulers are shown, so notes do not cover them."""
        ov = self.overlays
        return overlays.RULER if (ov is not None and ov.s["rulers"] and self.model is None and not self.pano) else 0

    def _place_freeze_badge(self):
        b = self.freeze_badge
        if getattr(self, "_freeze_bottom", False):
            b.move((self.width() - b.width()) // 2, self.height() - b.height() - 12)
        else:
            b.move(self.width() - b.width() - 12, 12 + self._ruler_gap())

    def _update_freeze_badge(self, in_compare):
        """Frozen info: next to the A / B names in compare, otherwise a small badge."""
        fa, fb = self.freeze_a, self.freeze_b
        if in_compare and self.show_labels:
            self.set_freeze_badge("")          # shown with the names instead
        elif in_compare:
            parts = ([f"A frozen at frame {fa}"] if fa is not None else []) + \
                    ([f"B frozen at frame {fb}"] if fb is not None else [])
            self.set_freeze_badge("   ·   ".join(parts), bottom=True)
        else:
            self.set_freeze_badge(f"Frozen at frame {fa}" if fa is not None else "")

    def set_overlay(self, text):
        if text:
            self.overlay.setText(text)
            self.overlay.adjustSize()
            g = self._ruler_gap()
            self.overlay.move(12 + g, 12 + g)
            self.overlay.show()
        else:
            self.overlay.hide()

    def set_lut(self, lut):
        self.pending_lut = lut
        self.update()

    def set_lut_b(self, lut):
        self.pending_lut_b = lut
        self.use_lut_b = lut is not None
        self.update()

    # ---- geometry ----
    def _dpr(self):
        return self.devicePixelRatioF()

    def disp_size(self):
        if not self.frame:
            return 1.0, 1.0
        u0, v0, u1, v1 = self.eye
        w, h = self.frame.full_width * (u1 - u0), self.frame.full_height * (v1 - v0)
        return (w * 2, h) if self._side() else (w, h)

    def set_pano(self, on):
        self.pano = bool(on)
        if not self.pano and self.fit_mode:
            self.fit()
        self.zoomChanged.emit(self.zoom)
        self.update()

    def reset_pano(self):
        self.yaw = self.pitch = 0.0
        self.fov = 90.0
        self.zoomChanged.emit(self.zoom)
        self.update()

    def set_fov(self, fov):
        self.fov = max(10.0, min(150.0, fov))
        self.zoomChanged.emit(self.zoom)
        self.update()

    def fit(self):
        if self.model is not None:
            if self._cam_locked():
                return
            self.r3d.fit()
            self.update()
            return
        if self.pano:
            self.reset_pano()
            return
        if not self.frame:
            return
        dw, dh = self.disp_size()
        W, H = self.width() * self._dpr(), self.height() * self._dpr()
        ov = self.overlays
        r = overlays.RULER * self._dpr() if (ov is not None and ov.s.get("rulers")) else 0.0
        self.zoom = max(1e-4, min((W - r) / dw, (H - r) / dh))     # rulers on: fit the space beside them
        self.pan = QtCore.QPointF(r / 2, r / 2)
        self.fit_mode = True
        self.zoomChanged.emit(self.zoom)
        self.update()

    def set_zoom(self, z, anchor=None):
        if not self.frame:
            return
        if self.pano:
            # 100% = one image pixel per screen pixel in the middle of the view
            eye_w = self.frame.full_width * (self.eye[2] - self.eye[0])
            W = self.width() * self._dpr()
            self.set_fov(360.0 * W / max(1.0, eye_w * z))
            return
        z = max(0.01, min(64.0, z))
        if anchor is not None:
            # keep the image point under the cursor fixed
            W, H = self.width() * self._dpr(), self.height() * self._dpr()
            ax, ay = anchor.x() * self._dpr(), anchor.y() * self._dpr()
            cx, cy = W / 2 + self.pan.x(), H / 2 + self.pan.y()
            k = z / self.zoom
            ncx, ncy = ax - (ax - cx) * k, ay - (ay - cy) * k
            self.pan = QtCore.QPointF(ncx - W / 2, ncy - H / 2)
        else:
            self.pan *= z / self.zoom
        self.zoom = z
        self.fit_mode = False
        self.zoomChanged.emit(self.zoom)
        self.update()

    def image_rect(self):
        dw, dh = self.disp_size()
        W, H = self.width() * self._dpr(), self.height() * self._dpr()
        w, h = dw * self.zoom, dh * self.zoom
        cx, cy = W / 2 + self.pan.x(), H / 2 + self.pan.y()
        return cx - w / 2, cy - h / 2, w, h, W, H

    # ---- GL ----
    def initializeGL(self):
        self.prog = GL.glCreateProgram()
        GL.glAttachShader(self.prog, _compile(VERT, GL.GL_VERTEX_SHADER))
        GL.glAttachShader(self.prog, _compile(FRAG, GL.GL_FRAGMENT_SHADER))
        GL.glLinkProgram(self.prog)
        if not GL.glGetProgramiv(self.prog, GL.GL_LINK_STATUS):
            raise RuntimeError(GL.glGetProgramInfoLog(self.prog).decode(errors="replace"))
        try:
            self.prog_pano = GL.glCreateProgram()
            GL.glAttachShader(self.prog_pano, _compile(VERT_PANO, GL.GL_VERTEX_SHADER))
            GL.glAttachShader(self.prog_pano, _compile(FRAG_PANO, GL.GL_FRAGMENT_SHADER))
            GL.glLinkProgram(self.prog_pano)
            if not GL.glGetProgramiv(self.prog_pano, GL.GL_LINK_STATUS):
                raise RuntimeError(GL.glGetProgramInfoLog(self.prog_pano).decode(errors="replace"))
        except Exception as e:   # very old GPU/driver: 360 view not available
            self.prog_pano = None
            self.pano_error = str(e)
        try:                                       # Compose on the GPU (old drivers: on the CPU instead)
            pc = GL.glCreateProgram()
            GL.glAttachShader(pc, _compile(VERT_COMP, GL.GL_VERTEX_SHADER))
            GL.glAttachShader(pc, _compile(FRAG_COMP, GL.GL_FRAGMENT_SHADER))
            GL.glLinkProgram(pc)
            if not GL.glGetProgramiv(pc, GL.GL_LINK_STATUS):
                raise RuntimeError(GL.glGetProgramInfoLog(pc).decode(errors="replace"))
            self.comp_fbo = GL.glGenFramebuffers(1)
            self.prog_comp = pc
            QtCore.QTimer.singleShot(0, self.glReady.emit)     # after this setup, not inside it
        except Exception as e:                     # noqa: BLE001
            self.prog_comp = None
            self.comp_error = str(e)
        try:
            self.r3d.init_gl()
        except Exception as ex:
            self.model_error = str(ex)
        self.tex = GL.glGenTextures(1)
        self.tex_b = GL.glGenTextures(1)
        self.lut_tex = GL.glGenTextures(1)
        self.lut_b_tex = GL.glGenTextures(1)
        self.cube_tex = GL.glGenTextures(1)
        ident = np.zeros((2, 2, 2, 3), np.float32)
        for b in range(2):
            for g in range(2):
                for r in range(2):
                    ident[b, g, r] = (r, g, b)
        self._upload_lut(ident)

    def _upload_cube(self):
        """The opened .cube on texture unit 3 (only when it changed)."""
        d = self.cube_data
        if d is None or self._cube_uploaded is d:
            return
        n = d.shape[0]
        GL.glActiveTexture(GL.GL_TEXTURE3)
        GL.glBindTexture(GL.GL_TEXTURE_3D, self.cube_tex)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        arr = np.ascontiguousarray(d, np.float32)
        GL.glTexImage3D(GL.GL_TEXTURE_3D, 0, GL.GL_RGB32F, n, n, n, 0, GL.GL_RGB, GL.GL_FLOAT,
                        ctypes.c_void_p(arr.ctypes.data))
        for p in (GL.GL_TEXTURE_MIN_FILTER, GL.GL_TEXTURE_MAG_FILTER):
            GL.glTexParameteri(GL.GL_TEXTURE_3D, p, GL.GL_LINEAR)
        for p in (GL.GL_TEXTURE_WRAP_S, GL.GL_TEXTURE_WRAP_T, GL.GL_TEXTURE_WRAP_R):
            GL.glTexParameteri(GL.GL_TEXTURE_3D, p, GL.GL_CLAMP_TO_EDGE)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        self._cube_keep = arr
        self._cube_uploaded = d
        self.cube_n = float(n)

    def _upload_lut(self, lut, b=False):
        n = lut.shape[0]
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_3D, self.lut_b_tex if b else self.lut_tex)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glTexImage3D(GL.GL_TEXTURE_3D, 0, GL.GL_RGB32F, n, n, n, 0, GL.GL_RGB, GL.GL_FLOAT,
                        ctypes.c_void_p(lut.ctypes.data))
        for p in (GL.GL_TEXTURE_MIN_FILTER, GL.GL_TEXTURE_MAG_FILTER):
            GL.glTexParameteri(GL.GL_TEXTURE_3D, p, GL.GL_LINEAR)
        for p in (GL.GL_TEXTURE_WRAP_S, GL.GL_TEXTURE_WRAP_T, GL.GL_TEXTURE_WRAP_R):
            GL.glTexParameteri(GL.GL_TEXTURE_3D, p, GL.GL_CLAMP_TO_EDGE)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        if b:
            self.lut_b_n = float(n)
        else:
            self.lut_n = float(n)

    def _upload_frame(self, fd, b=False):
        px = fd.pixels
        h, w, n = px.shape
        fmt = {1: GL.GL_RED, 2: GL.GL_RG, 3: GL.GL_RGB, 4: GL.GL_RGBA}[n]
        ifmt = {1: GL.GL_R16F, 2: GL.GL_RG16F, 3: GL.GL_RGB16F, 4: GL.GL_RGBA16F}[n]
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex_b if b else self.tex)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        ptr = ctypes.c_void_p(px.ctypes.data)
        shape = self.tex_b_shape if b else self.tex_shape
        if shape != (w, h, n):
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, ifmt, w, h, 0, fmt, GL.GL_HALF_FLOAT, ptr)
            if b:
                self.tex_b_shape = (w, h, n)
            else:
                self.tex_shape = (w, h, n)
        else:
            GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, w, h, fmt, GL.GL_HALF_FLOAT, ptr)
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)

    def paintGL(self):
        GL.glClearColor(0.16, 0.16, 0.17, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        if self.pending_lut is not None:
            self._upload_lut(self.pending_lut)
            self.pending_lut = None
        if self.pending_lut_b is not None:
            self._upload_lut(self.pending_lut_b, b=True)
            self.pending_lut_b = None
        if self.model is not None:
            GL.glClearColor(*self.bg3d, 1.0)
            GL.glClear(GL.GL_COLOR_BUFFER_BIT)
            dpr = self._dpr()
            self.r3d.draw(self.width() * dpr, self.height() * dpr)
            if getattr(self.r3d.pbr, "_shadow_waiting", False):     # the ground shadow still owes a frame
                self.r3d.pbr._shadow_waiting = False
                QtCore.QTimer.singleShot(110, self.update)
            _gl_pixel_defaults()
            if getattr(self, "crop", None):
                # the 3D background is cleared see-through (alpha 0): make it opaque first, or the crop's dark
                # veil would let the window show through (lighter instead of darker)
                GL.glColorMask(GL.GL_FALSE, GL.GL_FALSE, GL.GL_FALSE, GL.GL_TRUE)
                GL.glClearColor(0.0, 0.0, 0.0, 1.0)
                GL.glClear(GL.GL_COLOR_BUFFER_BIT)
                GL.glColorMask(GL.GL_TRUE, GL.GL_TRUE, GL.GL_TRUE, GL.GL_TRUE)
            p = QtGui.QPainter(self)
            if self.overlays is not None and self.overlays.s.get("on"):    # centre, grid, thirds, safe, aspect
                overlays.paint_overlays(p, self.overlays, [QtCore.QRectF(0, 0, self.width(), self.height())],
                                        False, self.width(), self.height())
            self._paint_crop(p)
            r3 = self.r3d
            if getattr(r3, "show_target", False) or getattr(self, "drag3d", None) or \
                    QtCore.QDateTime.currentMSecsSinceEpoch() < getattr(r3, "show_target_until", 0):
                import camanim
                camanim.paint_target(p, r3, self.width(), self.height())
                if not getattr(r3, "show_target", False) and not getattr(self, "drag3d", None):
                    QtCore.QTimer.singleShot(300, self.update)
            self.r3d.paint_overlay(p, self.width(), self.height(), dpr)
            fr = getattr(self.r3d, "frozen_rect", None)
            bt = getattr(self.window(), "btn_unfreeze", None)
            if bt is not None and bt.isVisible() and fr is not None:
                pos = QtCore.QPoint(int(fr[0]), int(fr[1] + (fr[2] - bt.sizeHint().height()) / 2))
                if bt.pos() != pos:
                    QtCore.QTimer.singleShot(0, lambda b=bt, q=pos: b.move(q))
            ab = getattr(self.window(), "anim_bar", None)
            y_cam = max(10, int(getattr(self.r3d, "notes_bottom", 0) or 0))
            if ab is not None and ab.sk is not None:
                ab.paint_bones(p, self)
                ab.info_bottom = 0
                ab.paint_info(p, self.width(), self.height())
                if ab.info_bottom:
                    y_cam = max(y_cam, int(ab.info_bottom) + 6)
            self.r3d.paint_cam_note(p, y_cam)
            p.end()
            return
        if not self.frame or self.frame.pixels is None:
            return
        if self.dirty:
            self._upload_frame(self.frame)
            self.dirty = False
        fb = self.frame_b if (self.frame_b is not None and self.frame_b.pixels is not None) else None
        if self.dirty_b and fb is not None:
            self._upload_frame(fb, b=True)
            self.dirty_b = False

        pano = self.pano and self.prog_pano is not None
        x, y, w, h, W, H = self.image_rect()
        mode = self.cmp_mode if fb is not None else "off"
        if self.b_missing and mode == "diff":
            mode = "off"                   # nothing to subtract: show A with the warning
        A = (self.tex, self.frame)
        if self.comp is not None and self.prog_comp is not None:
            try:
                res = self._composite()
            except Exception as e:                       # noqa: BLE001 - a GL error: compose on the CPU
                self._comp_give_up(str(e))
                res = None
            if res is not None:
                A = res
        B = (self.tex_b, fb)
        if mode == "off":
            passes = [(B if (self.show_b and fb is not None) else A, None, None, False)]
        elif mode == "diff":
            passes = [(A, None, None, True)]
        elif mode == "wipe":
            passes = [(A, -1, None, False), (B, 1, None, False)]
        else:   # side by side
            L, R = (B, A) if self.side_swap else (A, B)
            if pano:
                hw = int(W) // 2
                passes = [(L, None, (0, 0, hw, int(H)), False), (R, None, (hw, 0, int(W) - hw, int(H)), False)]
            else:
                passes = [(L, None, ("left",), False), (R, None, ("right",), False)]
        for (tex, fd), side, vp, diff in passes:
            if self.b_missing and tex == self.tex_b and not (mode == "off" and self.show_b):
                continue                   # B frame missing: leave its side empty
            if self.b_missing and mode == "off" and self.show_b:
                continue
            if vp is not None and vp[0] != "left" and vp[0] != "right":
                GL.glViewport(*vp)
            self._draw_pass(tex, fd, pano, diff, vp, x, y, w, h, W, H, side or 0)
            GL.glViewport(0, 0, int(W), int(H))
        GL.glUseProgram(0)
        _gl_pixel_defaults()                   # Qt's text (glyph) uploads expect the defaults – else striped letters
        in_cmp = bool(self.compare_active() or (fb is not None and self.label_b) or self.b_missing)
        self._update_freeze_badge(in_cmp)
        self._paint_view_aids(pano)            # overlays first, so the A / B names stay readable on top
        if getattr(self, "crop", None) and not pano:
            pc = QtGui.QPainter(self)
            self._paint_crop(pc)
            pc.end()
        self._paint_pixel_marks(pano)
        self._paint_packing_note()
        self._paint_normal_note()
        self._paint_meta_fields()
        self._paint_burn_preview()
        self._paint_notes()
        if self.layer_mover is not None and self.model is None and not pano:
            pm = QtGui.QPainter(self)
            try:
                self.layer_mover.paint(pm)
            finally:
                pm.end()
        ann = self._ann()
        if ann is not None and not pano and self.model is None:
            pa = QtGui.QPainter(self)
            ann.paint(pa)
            pa.end()
        if in_cmp:
            self._paint_compare_overlay(mode, pano, x, y, w, h, W, H)

    # ---- view crop (Snip & Sketch style) ----
    # self.crop: [x0, y0, x1, y1] as fractions – of the view in 3D, of the picture for images (so it stays on the
    # same part of the picture when zooming / panning); self.crop_edit: the mouse draws / moves / resizes it
    def _crop_space(self):
        """The rectangle (logical px) the crop's fractions refer to, and its size in real pixels."""
        if self.model is not None:
            d = self._dpr()
            return QtCore.QRectF(0, 0, self.width(), self.height()), (self.width() * d, self.height() * d)
        rects = self.image_rects() if self.frame else []
        if not rects:
            return None, (1, 1)
        iw, ih = self.img_dims()
        return rects[0], (iw, ih)

    def _crop_follow_size(self):
        """3D: the view keeps its height when the window changes (the Outliner opens / closes …) – keep the crop
        on the same part of the picture with the same shape: fractions -> units of the view height around the
        middle -> fractions of the new size."""
        c = getattr(self, "crop", None)
        if not c or self.model is None:
            self._crop_size = (self.width(), self.height())
            return
        old = getattr(self, "_crop_size", None)
        W, H = self.width(), self.height()
        if old is None or old == (W, H) or old[0] <= 0 or old[1] <= 0:
            self._crop_size = (W, H)
            return
        ow, oh = old
        hu = [(c[0] * ow - ow / 2) / oh, (c[1] * oh - oh / 2) / oh, (c[2] * ow - ow / 2) / oh, (c[3] * oh - oh / 2) / oh]
        nc = [(hu[0] * H + W / 2) / W, (hu[1] * H + H / 2) / H, (hu[2] * H + W / 2) / W, (hu[3] * H + H / 2) / H]
        # still inside the view: slide it in, shrink only when it is bigger than the view
        w_, h_ = nc[2] - nc[0], nc[3] - nc[1]
        if w_ > 1.0:
            k = 1.0 / w_
            cx, cy = (nc[0] + nc[2]) / 2, (nc[1] + nc[3]) / 2
            w_, h_ = 1.0, h_ * k                          # same shape, as wide as the view
            nc = [cx - w_ / 2, cy - h_ / 2, cx + w_ / 2, cy + h_ / 2]
        dx = -nc[0] if nc[0] < 0 else (1.0 - nc[2] if nc[2] > 1.0 else 0.0)
        dy = -nc[1] if nc[1] < 0 else (1.0 - nc[3] if nc[3] > 1.0 else 0.0)
        self.crop = [min(1.0, max(0.0, nc[0] + dx)), min(1.0, max(0.0, nc[1] + dy)),
                     min(1.0, max(0.0, nc[2] + dx)), min(1.0, max(0.0, nc[3] + dy))]
        self._crop_size = (W, H)

    def crop_rect(self):
        """The crop on screen (QRectF, logical px) or None."""
        self._crop_follow_size()
        c = getattr(self, "crop", None)
        sp, _px = self._crop_space()
        if not c or sp is None:
            return None
        return QtCore.QRectF(sp.left() + c[0] * sp.width(), sp.top() + c[1] * sp.height(),
                             (c[2] - c[0]) * sp.width(), (c[3] - c[1]) * sp.height())

    def crop_pixels(self):
        """(w, h) of the crop in real pixels: the picture's pixels, or the 3D view's at 1×."""
        self._crop_follow_size()
        c = getattr(self, "crop", None)
        if not c:
            return None
        _sp, (pw, ph) = self._crop_space()
        return max(1, int(round((c[2] - c[0]) * pw))), max(1, int(round((c[3] - c[1]) * ph)))

    def _paint_crop(self, p):
        r = self.crop_rect()
        if r is None or (getattr(self, "crop_hidden", False) and not getattr(self, "crop_edit", False)):
            return
        p.save()
        path = QtGui.QPainterPath()
        path.addRect(QtCore.QRectF(0, 0, self.width(), self.height()))
        path.addRect(r)
        path.setFillRule(QtCore.Qt.OddEvenFill)
        edit = getattr(self, "crop_edit", False)
        dim = float(getattr(self, "crop_dim", 0.5))       # Crop ▸ Darkness outside
        p.fillPath(path, QtGui.QColor(0, 0, 0, int(round(255 * max(0.0, min(1.0, dim))))))
        pen = QtGui.QPen(QtGui.QColor(255, 255, 255, 230), 1.0)
        pen.setCosmetic(True)
        if not edit:
            pen.setStyle(QtCore.Qt.DashLine)
        p.setPen(pen)
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawRect(r)
        if edit:
            p.setBrush(QtGui.QColor(255, 255, 255))
            for hx, hy in self._crop_handles(r).values():
                p.drawRect(QtCore.QRectF(hx - 3.5, hy - 3.5, 7, 7))
        wh = self.crop_pixels()
        if wh:
            f = p.font()
            f.setPointSizeF(8.5)
            f.setBold(True)
            p.setFont(f)
            a_ = getattr(self, "crop_aspect", 0.0) or 0.0
            txt = f"CROP  {wh[0]} × {wh[1]}" + (" px" if self.model is None else " px at 1×") + \
                (f"  ·  {wh[0] / wh[1]:.3g} : 1" if a_ <= 0 else "")
            fm = QtGui.QFontMetrics(f)
            tr = QtCore.QRectF(r.left(), max(0.0, r.top() - fm.height() - 6), fm.horizontalAdvance(txt) + 12,
                               fm.height() + 4)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(0, 0, 0, 190))
            p.drawRoundedRect(tr, 3, 3)
            p.setPen(QtGui.QColor(255, 255, 255))
            p.drawText(tr, QtCore.Qt.AlignCenter, txt)
        p.restore()

    @staticmethod
    def _crop_handles(r):
        cx, cy = r.center().x(), r.center().y()
        return {"tl": (r.left(), r.top()), "t": (cx, r.top()), "tr": (r.right(), r.top()), "r": (r.right(), cy),
                "br": (r.right(), r.bottom()), "b": (cx, r.bottom()), "bl": (r.left(), r.bottom()),
                "l": (r.left(), cy)}

    def _crop_hit(self, x, y):
        r = self.crop_rect()
        if r is None:
            return None
        for k, (hx, hy) in self._crop_handles(r).items():
            if abs(x - hx) <= 7 and abs(y - hy) <= 7:
                return k
        if r.contains(QtCore.QPointF(x, y)):
            return "move"
        return None

    def _crop_set_px(self, x0, y0, x1, y1, anchor=None):
        """Set the crop from screen px (kept inside its space, the aspect kept when one is chosen)."""
        sp, (pw, ph) = self._crop_space()
        if sp is None:
            return
        a_ = getattr(self, "crop_aspect", 0.0) or 0.0
        if a_ > 0:                                        # the ratio in real pixels
            kx, ky = pw / max(1e-6, sp.width()), ph / max(1e-6, sp.height())
            w, h = abs(x1 - x0) * kx, abs(y1 - y0) * ky
            if w / max(1e-6, h) > a_:
                h = w / a_
            else:
                w = h * a_
            x1 = x0 + (w / kx) * (1 if x1 >= x0 else -1)
            y1 = y0 + (h / ky) * (1 if y1 >= y0 else -1)
        fx = lambda v: min(1.0, max(0.0, (v - sp.left()) / max(1e-6, sp.width())))
        fy = lambda v: min(1.0, max(0.0, (v - sp.top()) / max(1e-6, sp.height())))
        c = [fx(min(x0, x1)), fy(min(y0, y1)), fx(max(x0, x1)), fy(max(y0, y1))]
        if c[2] - c[0] > 1e-4 and c[3] - c[1] > 1e-4:
            self.crop = c
            self._crop_size = (self.width(), self.height())
            self._crop_changed()

    def _crop_changed(self):
        w = self.window()
        if hasattr(w, "_crop_sync"):
            w._crop_sync()
        self.update()

    def crop_press(self, e):
        """Crop editing: True when the crop took the mouse."""
        if not getattr(self, "crop_edit", False) or e.button() != QtCore.Qt.LeftButton:
            return False
        x, y = e.position().x(), e.position().y()
        hit = self._crop_hit(x, y)
        r = self.crop_rect()
        self._crop_drag = (hit or "new", x, y, QtCore.QRectF(r) if r is not None else None)
        return True

    def crop_move(self, e):
        d = getattr(self, "_crop_drag", None)
        x, y = e.position().x(), e.position().y()
        if d is None:
            if getattr(self, "crop_edit", False):
                hit = self._crop_hit(x, y)
                cur = {"tl": QtCore.Qt.SizeFDiagCursor, "br": QtCore.Qt.SizeFDiagCursor,
                       "tr": QtCore.Qt.SizeBDiagCursor, "bl": QtCore.Qt.SizeBDiagCursor,
                       "t": QtCore.Qt.SizeVerCursor, "b": QtCore.Qt.SizeVerCursor, "l": QtCore.Qt.SizeHorCursor,
                       "r": QtCore.Qt.SizeHorCursor, "move": QtCore.Qt.SizeAllCursor}.get(hit, QtCore.Qt.CrossCursor)
                self.setCursor(cur)
                return True
            return False
        kind, x0, y0, r0 = d
        if kind == "new" or r0 is None:
            self._crop_set_px(x0, y0, x, y)
        elif kind == "move":
            sp, _px = self._crop_space()
            dx = min(max(x - x0, sp.left() - r0.left()), sp.right() - r0.right())
            dy = min(max(y - y0, sp.top() - r0.top()), sp.bottom() - r0.bottom())
            a_, self.crop_aspect = getattr(self, "crop_aspect", 0.0), 0.0       # a move keeps the size
            self._crop_set_px(r0.left() + dx, r0.top() + dy, r0.right() + dx, r0.bottom() + dy)
            self.crop_aspect = a_
        else:
            L, T, R, B = r0.left(), r0.top(), r0.right(), r0.bottom()
            if "l" in kind:
                L = x
            if "r" in kind:
                R = x
            if "t" in kind:
                T = y
            if "b" in kind:
                B = y
            # the opposite side / corner stays put
            ax = R if "l" in kind else L
            ay = B if "t" in kind else T
            bx = L if "l" in kind else R
            by = T if "t" in kind else B
            if kind in ("t", "b") and (getattr(self, "crop_aspect", 0) or 0) > 0:
                self._crop_set_px(L, ay, R, by)
            else:
                self._crop_set_px(ax, ay, bx, by)
        return True

    def crop_release(self, e):
        if getattr(self, "_crop_drag", None) is None:
            return False
        self._crop_drag = None
        return True

    # ---- overlays, rulers and guides ----
    def img_dims(self):
        if not self.frame:
            return 1.0, 1.0
        u0, v0, u1, v1 = self.eye
        return self.frame.full_width * (u1 - u0), self.frame.full_height * (v1 - v0)

    def image_rects(self):
        """The shown image(s) on screen in logical px: one, or two side by side."""
        x, y, w, h, W, H = self.image_rect()
        d = self._dpr()
        if self._side():
            return [QtCore.QRectF(x / d, y / d, w / 2 / d, h / d), QtCore.QRectF((x + w / 2) / d, y / d, w / 2 / d, h / d)]
        return [QtCore.QRectF(x / d, y / d, w / d, h / d)]

    def _paint_burn_preview(self):
        """The burn-in of the export, drawn over the picture as it would be written."""
        w = self.window()
        b = getattr(w, "burn_preview", None)
        if not b or self.model is not None or getattr(w, "seq", None) is None:
            return
        import burnin
        import types
        o = types.SimpleNamespace(burn=b, seq=w.seq, fps=w.sp_fps.value(),
                                  step=w.cb_step.currentText() if w.cb_step.currentData() else "")
        text = burnin.text_for(o, w.cur)
        if not text:
            return
        r = self.image_rects()[0]
        size = float(b.get("size", 0.032))
        px = max(6, int(r.height() * size))
        f = QtGui.QFont("Consolas")
        f.setStyleHint(QtGui.QFont.Monospace)
        f.setPixelSize(px)
        f.setBold(True)
        fm = QtGui.QFontMetrics(f)
        pad = max(2, int(px * 0.35))
        tw, th = fm.horizontalAdvance(text) + 2 * pad, fm.height() + pad
        m = max(2, int(r.height() * 0.015))
        pos = b.get("pos", "bl")
        y = r.top() + m if pos.startswith("t") else r.bottom() - th - m
        x = {"l": r.left() + m, "c": r.center().x() - tw / 2, "r": r.right() - tw - m}[pos[1]]
        box = QtCore.QRectF(x, y, tw, th)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.TextAntialiasing)
        p.setClipRect(r)
        p.setFont(f)
        if b.get("box", True):
            p.fillRect(box, QtGui.QColor(0, 0, 0, 150))
        else:
            p.setPen(QtGui.QColor(0, 0, 0, 220))
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
                p.drawText(box.translated(dx, dy), QtCore.Qt.AlignCenter, text)
        p.setPen(QtGui.QColor(255, 255, 255))
        p.drawText(box, QtCore.Qt.AlignCenter, text)
        p.setClipping(False)
        tag = "BURN-IN – written by Export; the Burn-in button (Ctrl+Shift+B) hides it"                   # so it is not taken for part of the picture
        p.setFont(QtGui.QFont(self.font().family(), 8))
        fm2 = p.fontMetrics()
        p.setPen(QtGui.QColor(230, 170, 60))
        p.drawText(QtCore.QPointF(box.left(), box.top() - 4 if pos.startswith("b") else box.bottom() + fm2.ascent() + 2),
                   tag)
        p.end()

    def _paint_notes(self):
        """The notes of the frame on screen: a yellow note in the top-right corner."""
        w = self.window()
        seq = getattr(w, "seq", None)
        if self.model is not None or seq is None or not getattr(w, "notes", None):
            return
        if w.settings.value("notes_in_view", "true") not in (True, "true"):
            return
        fr = seq.frames[min(w.cur, len(seq.frames) - 1)]
        here = [n for n in w.notes if n["frame"] == fr]
        if not here:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        f = QtGui.QFont(self.font().family())
        f.setPointSizeF(9.5)
        p.setFont(f)
        fm = QtGui.QFontMetrics(f)
        maxw = min(380, max(160, self.width() // 3))
        lines = []
        for n in here:
            head = ("✓ " if n["done"] else "") + (n["author"] or "note")
            lines.append((head, n["text"], n["done"]))
        y = (overlays.RULER + 8) if (self.overlays is not None and self.overlays.s.get("rulers")) else 10
        pp = getattr(w, "perf_panel", None)
        if pp is not None and pp.isVisible():             # below the performance panel, not under it
            y = max(y, pp.geometry().bottom() + 8)
        for head, text, done in lines:
            tr = fm.boundingRect(QtCore.QRect(0, 0, maxw - 20, 2000), QtCore.Qt.TextWordWrap, text)
            h = tr.height() + fm.height() + 14
            r = QtCore.QRectF(self.width() - maxw - 12, y, maxw, h)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(255, 216, 74, 120 if done else 235))
            p.drawRoundedRect(r, 4, 4)
            p.setPen(QtGui.QColor(70, 55, 0))
            p.drawText(r.adjusted(10, 5, -10, 0), QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop,
                       f"Frame {fr}  ·  {head}")
            p.setPen(QtGui.QColor(25, 20, 0))
            p.drawText(r.adjusted(10, 5 + fm.height() + 2, -10, -5), QtCore.Qt.TextWordWrap, text)
            y += h + 6
            if y > self.height() * 0.6:
                break
        p.end()

    def _paint_meta_fields(self):
        """Chosen metadata fields of the frame on screen, top-left (under the corner notes)."""
        w = self.window()
        seq = getattr(w, "seq", None)
        fields = getattr(w, "meta_fields", None)
        if self.model is not None or seq is None or not fields or not w.meta_overlay_on():
            return
        import metadata
        path = seq.paths[min(w.cur, len(seq.paths) - 1)]
        vals = dict((n, v) for n, v, _t in metadata.read(path))
        lines = []
        for name in fields:
            v = vals.get(name)
            short = name.rsplit("/", 1)[-1] if name.count("/") >= 1 else name
            if "/" in name and short in ("x", "y", "z", "yaw", "pitch", "roll"):
                short = "/".join(name.split("/")[-2:])
            lines.append((short, "—" if v is None else v.replace("\n", "  |  ")))
        p = QtGui.QPainter(self)
        f = QtGui.QFont("Consolas")
        f.setStyleHint(QtGui.QFont.Monospace)
        f.setPointSizeF(9)
        p.setFont(f)
        fm = QtGui.QFontMetrics(f)
        rul = self.overlays is not None and self.overlays.s.get("rulers")
        top = (overlays.RULER + 6) if rul else 10
        left = (overlays.RULER + 6) if rul else 10
        if getattr(w, "packing", None):
            top += fm.height() + 16
        if packing.normal_kind(path)[1] or self.flip_g:
            top += fm.height() + 16
        kw = max(fm.horizontalAdvance(k) for k, _v in lines)
        maxw = max(200, self.width() // 2)
        vw = min(maxw, max(fm.horizontalAdvance(v) for _k, v in lines))
        h = fm.height() * len(lines) + 10
        r = QtCore.QRectF(left, top, kw + vw + 30, h)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 165))
        p.drawRoundedRect(r, 4, 4)
        y = top + 5
        for k, v in lines:
            p.setPen(QtGui.QColor(140, 190, 230))
            p.drawText(QtCore.QRectF(left + 8, y, kw, fm.height()), QtCore.Qt.AlignLeft, k)
            p.setPen(QtGui.QColor(235, 235, 235))
            p.drawText(QtCore.QRectF(left + 18 + kw, y, vw + 4, fm.height()), QtCore.Qt.AlignLeft,
                       fm.elidedText(v, QtCore.Qt.ElideRight, int(vw)))
            y += fm.height()
        p.end()

    def _paint_normal_note(self):
        """Normal map: which way its green points (from the name) and whether it is shown flipped."""
        w = self.window()
        if self.model is not None or getattr(w, "seq", None) is None:
            return
        try:
            path = w.seq.paths[min(w.cur, len(w.seq.paths) - 1)]
        except (AttributeError, IndexError):
            return
        kind, is_n = packing.normal_kind(path)
        if not is_n and not self.flip_g:
            return
        names = {"gl": "OpenGL (+Y, green up)", "dx": "DirectX (−Y, green down)"}
        if self.flip_g:
            shown = {"gl": names["dx"], "dx": names["gl"]}.get(kind, "")
            txt = "NORMAL MAP – GREEN FLIPPED" + (f": the file is {names[kind]}, shown as {shown}" if kind else
                                                  " (G → 1 − G)") + "   ·   Maps ▸ Flip green / Ctrl+Alt+G"
            col = QtGui.QColor(110, 200, 255)
        else:
            txt = "NORMAL MAP" + (f" – {names[kind]} by its name" if kind else
                                  " – OpenGL or DirectX not in the name") + \
                "   ·   Maps ▸ Flip green (Ctrl+Alt+G) turns it over"
            col = QtGui.QColor(170, 190, 210)
        p = QtGui.QPainter(self)
        f = p.font()
        f.setPointSizeF(8.5)
        f.setBold(self.flip_g)
        p.setFont(f)
        fm = QtGui.QFontMetrics(f)
        top = (overlays.RULER + 6) if (self.overlays is not None and self.overlays.s.get("rulers")) else 10
        if getattr(w, "packing", None):
            top += fm.height() + 16                     # under the PACKED MAPS note
        left = (overlays.RULER + 6) if (self.overlays is not None and self.overlays.s.get("rulers")) else 10
        r = QtCore.QRectF(left, top, fm.horizontalAdvance(txt) + 16, fm.height() + 8)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 160))
        p.drawRoundedRect(r, 4, 4)
        p.setPen(col)
        p.drawText(r, QtCore.Qt.AlignCenter, txt)
        p.end()

    def _paint_packing_note(self):
        """While a packed-maps layout is used (ORM …): say so in the corner, the channels mean other things."""
        w = self.window()
        lay = getattr(w, "packing", None)
        if not lay or self.model is not None:
            return
        slots = [s_ for s_ in lay.get("slots", []) if s_]
        names = "  ".join(f"{c} = {s_}" for c, s_ in zip("RGBA", lay.get("slots", [])) if s_)
        txt = f"PACKED MAPS: {lay.get('suffix') or lay.get('name')}  –  {names}  (Maps ▸ Show channels as ▸ Off: plain RGB)"
        p = QtGui.QPainter(self)
        f = p.font()
        f.setBold(True)
        f.setPointSizeF(9)
        p.setFont(f)
        fm = QtGui.QFontMetrics(f)
        top = (overlays.RULER + 6) if (self.overlays is not None and self.overlays.s.get("rulers")) else 10
        left = (overlays.RULER + 6) if (self.overlays is not None and self.overlays.s.get("rulers")) else 10
        r = QtCore.QRectF(left, top, fm.horizontalAdvance(txt) + 16, fm.height() + 8)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 175))
        p.drawRoundedRect(r, 4, 4)
        p.setPen(QtGui.QColor(230, 170, 60))
        p.drawText(r, QtCore.Qt.AlignCenter, txt)
        p.end()
        del slots

    def _paint_pixel_marks(self, pano):
        """Dots where Find NaN / fireflies found problems in the frame on screen."""
        w = self.window()
        fn = getattr(w, "pixel_marks_now", None)
        data = fn() if fn else None
        if not data or pano:
            return
        import pixelcheck
        pts, kinds, (fw, fh) = data
        rects = self.image_rects()
        r = rects[0]
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        sx, sy = r.width() / max(1, fw), r.height() / max(1, fh)
        rad = max(8.0, min(14.0, 3 * sx + 4))
        for k in np.unique(kinds):
            col = QtGui.QColor(*pixelcheck.KIND_COLOURS[int(k)])
            sel = pts[kinds == k]
            for pen in (QtGui.QPen(QtGui.QColor(0, 0, 0, 200), 3.5), QtGui.QPen(col, 1.8)):
                p.setPen(pen)
                p.setBrush(QtCore.Qt.NoBrush)
                for x_, y_ in sel[:1500]:
                    p.drawEllipse(QtCore.QPointF(r.left() + (x_ + 0.5) * sx, r.top() + (y_ + 0.5) * sy), rad, rad)
        p.end()

    def _paint_view_aids(self, pano):
        ov = self.overlays
        if ov is None or not (ov.s["on"] or ov.s["rulers"] or (ov.s["guides_on"] and ov.guides)):
            return
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 4)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        vw, vh = self.width(), self.height()
        rects = self.image_rects()
        iw, ih = self.img_dims()
        overlays.paint_overlays(p, ov, rects, pano, vw, vh)
        if not pano:
            overlays.paint_guides(p, ov, rects, iw, ih, vw, vh, self.guide_drag)
            if ov.s["rulers"]:
                um = self.unit_map()
                overlays.paint_rulers(p, rects[0], iw, ih, vw, vh, self.mouse_pos, um)
                if getattr(self, "origin_drag", False) and self.mouse_pos is not None:
                    pen = QtGui.QPen(QtGui.QColor(120, 200, 235, 220), 1, QtCore.Qt.DashLine)
                    pen.setCosmetic(True)
                    p.setPen(pen)
                    mp = self.mouse_pos
                    ox, oy = self._origin_value(mp.x(), mp.y(), QtWidgets.QApplication.queryKeyboardModifiers())
                    r0 = rects[0]
                    sx = r0.left() + ox / max(1e-6, iw) * r0.width()     # snapped spot on screen
                    sy = r0.top() + oy / max(1e-6, ih) * r0.height()
                    p.drawLine(QtCore.QPointF(sx, overlays.RULER), QtCore.QPointF(sx, vh))
                    p.drawLine(QtCore.QPointF(overlays.RULER, sy), QtCore.QPointF(vw, sy))
                    um0 = overlays.UnitMap(um.unit, iw, ih, um.dpi)
                    txt = f"0 at  x {round(um0.to_unit(ox, 'x'), 4):g}   y {round(um0.to_unit(oy, 'y'), 4):g} {um.unit}"
                    fm = p.fontMetrics()
                    box = QtCore.QRectF(sx + 8, sy - 10 - fm.height(), fm.horizontalAdvance(txt) + 10, fm.height() + 4)
                    p.fillRect(box, QtGui.QColor(20, 20, 22, 220))
                    p.setPen(QtGui.QColor(255, 255, 255))
                    p.drawText(box, QtCore.Qt.AlignCenter, txt)
                if self.guide_drag is not None and self.guide_drag < len(ov.guides):
                    o, pos = ov.guides[self.guide_drag]
                    txt = f"{'x' if o == 'v' else 'y'} {um.text(pos, 'x' if o == 'v' else 'y')}"
                    mp = self.mouse_pos or QtCore.QPointF(40, 40)
                    fm = p.fontMetrics()
                    r = QtCore.QRectF(mp.x() + 12, mp.y() + 12, fm.horizontalAdvance(txt) + 10, fm.height() + 4)
                    p.fillRect(r, QtGui.QColor(0, 0, 0, 190))
                    p.setPen(QtGui.QColor(95, 215, 255))
                    p.drawText(r, QtCore.Qt.AlignCenter, txt)
        p.end()

    def _ruler_menu(self, gpos):
        ov = self.overlays
        main = self.window()
        menu = QtWidgets.QMenu(self)
        hdr = menu.addAction("Ruler units")
        hdr.setEnabled(False)
        cur = ov.s.get("ruler_unit", "px")
        for k, n in overlays.UNITS:
            a = menu.addAction("    " + n)
            a.setCheckable(True)
            a.setChecked(cur == k)
            a.triggered.connect(lambda _=False, k=k: (ov.set(ruler_unit=k), self._overlays_refresh(main)))
        menu.addSeparator()
        fd = self.file_dpi()
        auto = bool(ov.s.get("dpi_auto", True))
        a = menu.addAction(f"DPI from the file ({fd:g})" if fd else "DPI from the file (this file has none)")
        a.setCheckable(True)
        a.setChecked(auto)
        a.triggered.connect(lambda on: (ov.set(dpi_auto=bool(on)), self._overlays_refresh(main)))
        a = menu.addAction(f"Set DPI…  (now {float(ov.s.get('dpi', 300)):g})")
        a.triggered.connect(lambda: self._ask_dpi(main))
        menu.addSeparator()
        gc = menu.addMenu(overlays.swatch(ov.s.get("guide_colour", "#5fd7ff")), "Guide colour")
        overlays.fill_guide_colour_menu(gc, ov, lambda: self._overlays_refresh(main), self)
        a = menu.addAction("Reset the 0 to the image corner  (double-click the corner)")
        a.setEnabled(ov.origin is not None)
        a.triggered.connect(self.reset_ruler_origin)
        menu.addAction("Hide rulers\tCtrl+R").triggered.connect(
            lambda: (ov.set(rulers=False), self._overlays_refresh(main)))
        menu.exec(gpos)

    def _ask_dpi(self, main):
        ov = self.overlays
        v, ok = QtWidgets.QInputDialog.getDouble(self, "Print resolution", "DPI (used for mm / cm / inches when "
                                                 "the file has none):", float(ov.s.get("dpi", 300)), 1, 4800, 0)
        if ok:
            ov.set(dpi=v)
            self._overlays_refresh(main)

    def _overlays_refresh(self, main):
        if hasattr(main, "overlays_changed"):
            main.overlays_changed()
        self.update()

    def file_dpi(self):
        """Print resolution of the image on screen (from its file), or None."""
        src = getattr(self, "dpi_source", None)
        try:
            return src() if src else None
        except Exception:
            return None

    def unit_map(self):
        """Pixels <-> the ruler units chosen in Overlays (DPI from the file or the one set there)."""
        ov = self.overlays
        iw, ih = self.img_dims()
        s = ov.s if ov is not None else {}
        dpi = (self.file_dpi() if s.get("dpi_auto", True) else None) or float(s.get("dpi", 300))
        return overlays.UnitMap(s.get("ruler_unit", "px"), iw, ih, dpi, getattr(ov, "origin", None))

    def _image_px_at(self, mx, my):
        """Image pixel (x, y) under the logical point (mx, my), on the first image."""
        iw, ih = self.img_dims()
        r = self.image_rects()[0]
        return ((mx - r.left()) / max(1e-6, r.width()) * iw, (my - r.top()) / max(1e-6, r.height()) * ih)

    def reset_ruler_origin(self):
        if self.overlays is not None and self.overlays.origin is not None:
            self.overlays.origin = None
            self.update()

    def _guide_tools(self):
        return (self.overlays is not None and self.model is None and not self.pano and self.frame is not None)

    def guide_at(self, mx, my, reach=None):
        """Index of the guide under the mouse (within reach logical px), or None."""
        ov = self.overlays
        if not self._guide_tools() or not ov.s["guides_on"] or not ov.guides:
            return None
        iw, ih = self.img_dims()
        best = None
        for k, (o, pos) in enumerate(ov.guides):
            for r in self.image_rects():
                v = overlays.guide_screen_pos(o, pos, r, iw, ih)
                d = abs((mx if o == "v" else my) - v)
                if d <= (reach or overlays.GUIDE_HIT) and (best is None or d < best[0]):
                    best = (d, k)
        return best[1] if best else None

    def _guide_value(self, o, mx, my, step=1.0):
        """Guide position in image pixels, snapped to step × the base step of the ruler units
        (pixels: 0.1, 1, 10 or 100 px; mm: 0.1, 1, 10, 100 mm …)."""
        iw, ih = self.img_dims()
        rects = self.image_rects()
        r = rects[-1] if (len(rects) > 1 and mx >= rects[1].left()) else rects[0]
        if o == "v":
            v = (mx - r.left()) / max(1e-6, r.width()) * iw
        else:
            v = (my - r.top()) / max(1e-6, r.height()) * ih
        um = self.unit_map()
        ax = "x" if o == "v" else "y"
        st = overlays.BASE_STEP.get(um.unit, 1.0) * step
        u = round(um.to_unit(v, ax) / st) * st
        return round(um.to_px(u, ax), 3)

    def _edge_at(self, axis, mx, my):
        """Image px of the strongest edge in the picture near the mouse, for a guide along axis
        ("x": a vertical line, "y": a horizontal one), or None. Edges sit between two pixels;
        transparency edges count more than colour edges."""
        fr = self.frame
        if not fr or fr.pixels is None:
            return None
        px = fr.pixels
        ph, pw = px.shape[:2]
        iw, ih = self.img_dims()
        r = self.image_rects()[0]
        if r.width() <= 0 or r.height() <= 0:
            return None
        u0, v0, u1, v1 = self.eye
        sx, sy = pw / max(1.0, fr.full_width), ph / max(1.0, fr.full_height)   # proxy: fewer pixels
        ix = (mx - r.left()) / r.width() * iw                  # image px under the mouse
        iy = (my - r.top()) / r.height() * ih
        spp = iw / r.width()                                   # image px per screen px
        reach, side = max(2.0, 20 * spp), max(3.0, 40 * spp)   # search ±20 px, look ±40 px along the line
        here, along, n_here, n_along = (ix, iy, iw, ih) if axis == "x" else (iy, ix, ih, iw)
        # the image's own border counts as an edge too
        border = min((0.0, n_here), key=lambda b: abs(b - here))
        a0, a1 = here - reach, here + reach
        # look along the line near the mouse – moved inside the picture when the mouse is beside it
        b0, b1 = along - side, along + side
        if b1 > n_along:
            b0, b1 = n_along - 2 * side, n_along
        if b0 < 0:
            b0, b1 = 0.0, min(n_along, 2 * side)
        if axis == "x":
            b0, b1, a0, a1 = b0, b1, a0, a1
        # to pixel indices of the (maybe proxy) frame
        ox, oy = u0 * fr.full_width, v0 * fr.full_height
        if axis == "x":
            c0, c1 = int(max(0, (ox + a0) * sx)), int(min(pw - 1, (ox + a1) * sx))
            r0, r1 = int(max(0, (oy + b0) * sy)), int(min(ph, (oy + b1) * sy) + 1)
            if c1 - c0 < 1 or r1 - r0 < 1:
                return None
            blk = np.asarray(px[r0:r1, c0:c1 + 1], np.float32)
            d = np.diff(blk, axis=1)                           # between column k and k+1
        else:
            r0, r1 = int(max(0, (oy + a0) * sy)), int(min(ph - 1, (oy + a1) * sy))
            c0, c1 = int(max(0, (ox + b0) * sx)), int(min(pw, (ox + b1) * sx) + 1)
            if r1 - r0 < 1 or c1 - c0 < 1:
                return None
            blk = np.asarray(px[r0:r1 + 1, c0:c1], np.float32)
            d = np.diff(blk, axis=0)
        n = blk.shape[2]
        col = np.abs(d[..., :min(3, n)] if n >= 3 else d[..., :1])
        col = np.minimum(col, 4.0).mean(axis=2)                # bright HDR spots do not take over
        score = col
        if n in (2, 4):
            score = col + 3.0 * np.abs(d[..., -1])             # alpha edge: the shape's outline
        prof = score.sum(axis=0) if axis == "x" else score.sum(axis=1)
        near_border = abs(border - here) <= reach
        if prof.size == 0 or float(prof.max()) <= 1e-6:
            return float(border) if near_border else None
        k = int(np.argmax(prof))
        if near_border:
            pos_k = ((c0 if axis == "x" else r0) + k + 1) / (sx if axis == "x" else sy) - (ox if axis == "x" else oy)
            if abs(border - here) < abs(pos_k - here):
                return float(border)                           # the picture's border is nearer
        if axis == "x":
            edge_px = (c0 + k + 1) / sx - ox                   # the boundary after column k
            return float(min(iw, max(0.0, round(edge_px, 3))))
        edge_px = (r0 + k + 1) / sy - oy
        return float(min(ih, max(0.0, round(edge_px, 3))))

    def _edge_note(self, found):
        w = self.window()
        if hasattr(w, "statusBar"):
            w.statusBar().showMessage("Ctrl+Alt: snapped to an edge in the picture" if found is not None else
                                      "Ctrl+Alt: no edge in the picture within 20 px of the mouse", 1500)

    def _origin_value(self, mx, my, mods):
        """Where the rulers' 0 goes for the mouse at (mx, my): steps like the guides,
        counted from the image corner (Shift ×10, Ctrl+Shift ×100, Ctrl ×0.1); Alt: the image centre."""
        if mods & QtCore.Qt.AltModifier and mods & QtCore.Qt.ControlModifier:   # Ctrl+Alt: picture edges
            ov = self.overlays
            keep, ov.origin = ov.origin, None
            try:
                ex, ey = self._edge_at("x", mx, my), self._edge_at("y", mx, my)
                self._edge_note(ex if ex is not None else ey)
                return (ex if ex is not None else self._guide_value("v", mx, my),
                        ey if ey is not None else self._guide_value("h", mx, my))
            finally:
                ov.origin = keep
        if mods & QtCore.Qt.AltModifier:                 # Alt: exactly the image centre
            iw, ih = self.img_dims()
            return (iw / 2.0, ih / 2.0)
        ctrl, shift = bool(mods & QtCore.Qt.ControlModifier), bool(mods & QtCore.Qt.ShiftModifier)
        step = 100.0 if (ctrl and shift) else 10.0 if shift else 0.1 if ctrl else 1.0
        ov = self.overlays
        keep, ov.origin = ov.origin, None
        try:
            return (self._guide_value("v", mx, my, step), self._guide_value("h", mx, my, step))
        finally:
            ov.origin = keep

    def clear_guides(self):
        if self.overlays is not None:
            self.overlays.guides = []
            self.overlays.save()
            self.update()

    def new_guide_dialog(self, orient="v", pos=None, index=None):
        if self.overlays is None or not self.frame:
            return
        iw, ih = self.img_dims()
        if pos is None:
            pos = iw / 2 if orient == "v" else ih / 2
        dlg = overlays.GuideDialog(self, orient, pos, iw, ih, existing=index is not None, um=self.unit_map())
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        ov = self.overlays
        if dlg.deleted and index is not None:
            del ov.guides[index]
        elif index is not None:
            ov.guides[index] = dlg.value()
        else:
            ov.guides.append(dlg.value())
            ov.s["guides_on"] = True
        ov.save()
        self.update()

    # ---- Compose on the GPU ----
    def _upload_layer(self, key, fd):
        ent = self.layer_tex.get(key)
        if ent is None:
            ent = self.layer_tex[key] = [GL.glGenTextures(1), None, None]
        if ent[2] is fd:
            return ent[0]
        px = fd.pixels
        h, w, n = px.shape
        fmt = {1: GL.GL_RED, 2: GL.GL_RG, 3: GL.GL_RGB, 4: GL.GL_RGBA}[n]
        ifmt = {1: GL.GL_R16F, 2: GL.GL_RG16F, 3: GL.GL_RGB16F, 4: GL.GL_RGBA16F}[n]
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, ent[0])
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        ptr = ctypes.c_void_p(np.ascontiguousarray(px).ctypes.data)
        if ent[1] != (w, h, n):
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, ifmt, w, h, 0, fmt, GL.GL_HALF_FLOAT, ptr)
            ent[1] = (w, h, n)
        else:
            GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, w, h, fmt, GL.GL_HALF_FLOAT, ptr)
        for p_, v_ in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR),
                       (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
            GL.glTexParameteri(GL.GL_TEXTURE_2D, p_, v_)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        ent[2] = fd
        return ent[0]

    def _vram_free(self):
        """Free graphics memory in bytes (NVIDIA / AMD tell it), or None when the driver does not say."""
        for enum, kind in ((0x9049, "nv"), (0x87FC, "ati")):   # GPU_MEMORY_INFO_CURRENT_AVAILABLE_VIDMEM_NVX,
            try:                                                  # TEXTURE_FREE_MEMORY_ATI
                v = GL.glGetIntegerv(enum)
                while GL.glGetError() != GL.GL_NO_ERROR:
                    pass
                v = int(np.ravel(v)[0])
                if v > 0:
                    return v * 1024                              # both report kilobytes
            except Exception:                                    # noqa: BLE001
                while GL.glGetError() != GL.GL_NO_ERROR:
                    pass
        return None

    def _layer_bytes(self, items, step):
        n = 0
        for it, fd in items:
            h, w, c = fd.pixels.shape
            n += (h // step) * (w // step) * c * 2
        return n

    def _shrink(self, fd, step):
        """The layer at 1/step (for the view only) – kept per frame so it is made once."""
        if step == 1:
            return fd
        cache = getattr(fd, "_small", None)
        if cache is not None and cache[0] == step:
            return cache[1]
        px = fd.pixels
        try:
            import cv2
            sm = cv2.resize(px.astype(np.float32), (max(1, px.shape[1] // step), max(1, px.shape[0] // step)),
                            interpolation=cv2.INTER_AREA).astype(np.float16)
            if sm.ndim == 2:
                sm = sm[..., None]
        except Exception:                                        # noqa: BLE001
            sm = np.ascontiguousarray(px[::step, ::step])
        import core
        out = core.FrameData()
        out.pixels = np.ascontiguousarray(sm)
        out.height, out.width, out.nch = out.pixels.shape
        out.full_width, out.full_height = fd.full_width, fd.full_height
        out.channel_names = fd.channel_names
        try:
            fd._small = (step, out)
        except Exception:                                        # noqa: BLE001
            pass
        return out

    def _comp_targets(self, w, h):
        if self.comp_size == (w, h) and self.comp_tex[0] is not None:
            return
        for k in range(2):
            if self.comp_tex[k] is None:
                self.comp_tex[k] = GL.glGenTextures(1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.comp_tex[k])
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA16F, w, h, 0, GL.GL_RGBA, GL.GL_HALF_FLOAT, None)
            for p_, v_ in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR),
                           (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
                GL.glTexParameteri(GL.GL_TEXTURE_2D, p_, v_)
        self.comp_size = (w, h)

    def _comp_give_up(self, why):
        """Free what Compose holds on the GPU and let the main window compose on the CPU instead."""
        try:
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())
            GL.glUseProgram(0)
            for e in self.layer_tex.values():
                GL.glDeleteTextures([e[0]])
            self.layer_tex = {}
            for k in range(2):
                if self.comp_tex[k] is not None:
                    GL.glDeleteTextures([self.comp_tex[k]])
                    self.comp_tex[k] = None
            self.comp_size = None
            dpr = self._dpr()
            GL.glViewport(0, 0, int(self.width() * dpr), int(self.height() * dpr))
            GL.glActiveTexture(GL.GL_TEXTURE0)
            while GL.glGetError() != GL.GL_NO_ERROR:
                pass
        except Exception:                                        # noqa: BLE001
            pass
        self.comp = None
        self.comp_result = None
        QtCore.QTimer.singleShot(0, lambda: self.compFailed.emit(why))

    def _composite(self):
        """The base (already uploaded) and the layers into a float texture; (texture, fd) for the display pass."""
        base = self.frame
        spec = self.comp
        if base is None or base.pixels is None or not spec:
            return None
        if not self.comp_dirty and self.comp_result is not None:
            return self.comp_result
        w, h = base.width, base.height
        self._comp_targets(w, h)
        # the layers that have a picture now (the others are skipped until their frame is loaded)
        ready = [(it, it["fd"]) for it in spec.get("layers", [])
                 if it.get("adjust") is None and it.get("fd") is not None and it["fd"].pixels is not None]
        # graphics memory: will the layers fit? (what we hold now is given back first, so it counts as free)
        step = 1
        free = self._vram_free()
        if free is not None:
            held = sum((e[1][0] * e[1][1] * e[1][2] * 2) for e in self.layer_tex.values() if e[1])
            room = (free + held) * 0.8 - w * h * 8 * 3          # the two buffers and their mip chain
            while step < 8 and self._layer_bytes(ready, step) > room:
                step *= 2
        note = f"Layers shown at 1/{step} – not enough graphics memory (Export is full size)" if step > 1 else ""
        if step != self.layer_step or note != self.comp_note:
            self.layer_step, self.comp_note = step, note
            for e in self.layer_tex.values():
                e[2] = None                                      # upload again at the new size
            self.compNote.emit(note)
        live = []
        try:
            for it in spec.get("layers", []):                   # in order; adjustments have no picture
                if it.get("adjust") is not None:
                    live.append((it, None, None))
                    continue
                fd = it.get("fd")
                if fd is None or fd.pixels is None:
                    continue
                fd2 = self._shrink(fd, step)
                live.append((it, self._upload_layer(it["key"], fd2), fd2))
            if GL.glGetError() == GL.GL_OUT_OF_MEMORY:
                raise MemoryError("out of graphics memory")
        except Exception as e:                                   # noqa: BLE001
            self._comp_give_up(f"{e}")
            return None
        for k in list(self.layer_tex):                     # textures of layers no longer there
            if k not in {it["key"] for it in spec.get("layers", [])}:
                GL.glDeleteTextures([self.layer_tex.pop(k)[0]])
        p = self.prog_comp
        GL.glUseProgram(p)
        loc = lambda n: GL.glGetUniformLocation(p, n)
        GL.glUniform1i(loc("acc"), 0)
        GL.glUniform1i(loc("lay"), 1)
        GL.glDisable(GL.GL_BLEND)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.comp_fbo)
        GL.glViewport(0, 0, w, h)
        src, dst = 0, 1

        def draw_into(k):
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D,
                                      self.comp_tex[k], 0)
            if GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) != GL.GL_FRAMEBUFFER_COMPLETE:
                raise RuntimeError("the graphics card cannot draw into a float buffer")
            GL.glBegin(GL.GL_QUADS)
            GL.glTexCoord2f(0, 0); GL.glVertex2f(-1, -1)
            GL.glTexCoord2f(1, 0); GL.glVertex2f(1, -1)
            GL.glTexCoord2f(1, 1); GL.glVertex2f(1, 1)
            GL.glTexCoord2f(0, 1); GL.glVertex2f(-1, 1)
            GL.glEnd()

        # 0: the base, made linear
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glUniform1i(loc("stage"), 0)
        GL.glUniform1i(loc("nch"), base.nch)
        GL.glUniform1i(loc("lin"), 1 if spec.get("base_linear", True) else 0)
        GL.glUniform1i(loc("showBase"), 1 if spec.get("show_base", True) else 0)
        draw_into(src)
        ba = spec.get("base_adjust")
        if ba and spec.get("show_base", True):                 # the base's own colour (an adjustment on it alone)
            import compose as _cmp
            gain, M, g_, con, off = _cmp.adjust_params(ba)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.comp_tex[src])
            GL.glUniform1i(loc("stage"), 3)
            GL.glUniform1f(loc("opacity"), 1.0)
            GL.glUniform3f(loc("aGain"), *[float(v) for v in gain])
            GL.glUniformMatrix3fv(loc("aMat"), 1, GL.GL_TRUE, np.ascontiguousarray(M, np.float32))
            GL.glUniform1f(loc("aGamma"), g_)
            GL.glUniform1f(loc("aCon"), con)
            GL.glUniform1f(loc("aOff"), off)
            draw_into(dst)
            src, dst = dst, src
        # 1: each layer over what is there
        bw, bh = max(1, base.full_width), max(1, base.full_height)
        for it, tex, fd in live:
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.comp_tex[src])
            if tex is None:                                    # an adjustment layer
                import compose as _cmp
                gain, M, g_, con, off = _cmp.adjust_params(it["adjust"])
                GL.glUniform1i(loc("stage"), 3)
                GL.glUniform1f(loc("opacity"), float(it.get("opacity", 1.0)))
                GL.glUniform3f(loc("aGain"), *[float(v) for v in gain])
                GL.glUniformMatrix3fv(loc("aMat"), 1, GL.GL_TRUE, np.ascontiguousarray(M, np.float32))
                GL.glUniform1f(loc("aGamma"), g_)
                GL.glUniform1f(loc("aCon"), con)
                GL.glUniform1f(loc("aOff"), off)
                draw_into(dst)
                src, dst = dst, src
                continue
            GL.glActiveTexture(GL.GL_TEXTURE1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
            import compose as _cmp
            x0, y0, x1, y1 = _cmp.layer_rect(it.get("size", "fit"), it.get("scale", 1.0), it.get("pos", (0, 0)),
                                             bw, bh, fd.full_width, fd.full_height)
            fw, fh = x1 - x0, y1 - y0
            if abs(fw * w - round(fw * w)) < 0.01 and abs(fh * h - round(fh * h)) < 0.01:
                x0, y0 = round(x0 * w) / w, round(y0 * h) / h          # on whole pixels, like Export
            # one layer pixel on one canvas pixel: take it as it is (no blur of hard edges), else smooth
            one = abs(fw * w - fd.width) < 0.5 and abs(fh * h - fd.height) < 0.5
            flt = GL.GL_NEAREST if one else GL.GL_LINEAR
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, flt)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, flt)
            la = it.get("ladj")
            GL.glUniform1i(loc("lAdj"), 1 if la else 0)
            if la:
                import compose as _cmp
                gain, M, g_, con, off = _cmp.adjust_params(la)
                GL.glUniform3f(loc("aGain"), *[float(v) for v in gain])
                GL.glUniformMatrix3fv(loc("aMat"), 1, GL.GL_TRUE, np.ascontiguousarray(M, np.float32))
                GL.glUniform1f(loc("aGamma"), g_)
                GL.glUniform1f(loc("aCon"), con)
                GL.glUniform1f(loc("aOff"), off)
            GL.glUniform1i(loc("stage"), 1)
            GL.glUniform1i(loc("nch"), fd.nch)
            GL.glUniform1i(loc("lin"), 1 if it.get("linear") else 0)
            GL.glUniform1i(loc("alphaMode"), {"straight": 1, "ignore": 2}.get(it.get("alpha"), 0))
            import compose as _cmp
            bn = it.get("blend")
            GL.glUniform1i(loc("blend"), _cmp.BLENDS.index(bn) if bn in _cmp.BLENDS else 0)
            GL.glUniform1f(loc("opacity"), float(it.get("opacity", 1.0)))
            GL.glUniform4f(loc("rect"), x0, y0, x0 + fw, y0 + fh)
            draw_into(dst)
            src, dst = dst, src
        # 2: back to the base's display colour (the view settings expect what the base is)
        if not spec.get("base_linear", True):
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.comp_tex[src])
            GL.glUniform1i(loc("stage"), 2)
            draw_into(dst)
            src, dst = dst, src
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.comp_tex[src])
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        err = GL.glGetError()
        if err == GL.GL_OUT_OF_MEMORY:
            GL.glUseProgram(0)
            dpr = self._dpr()
            GL.glViewport(0, 0, int(self.width() * dpr), int(self.height() * dpr))
            self._comp_give_up("out of graphics memory")
            return None
        dpr = self._dpr()
        GL.glViewport(0, 0, int(self.width() * dpr), int(self.height() * dpr))
        GL.glUseProgram(0)
        self.comp_result = (self.comp_tex[src], _CompFD(base, w, h))
        self.comp_dirty = False
        return self.comp_result

    def _draw_pass(self, tex, fd, pano, diff, vp, x, y, w, h, W, H, side=0):
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        if pano:
            minf, magf = GL.GL_LINEAR_MIPMAP_LINEAR, GL.GL_LINEAR
        else:
            # texel size on screen decides filtering
            texel = self.zoom * fd.full_width / max(1, fd.width)
            if texel >= 2.0:
                minf, magf = GL.GL_NEAREST, GL.GL_NEAREST
            elif texel >= 1.0:
                minf, magf = GL.GL_LINEAR, GL.GL_LINEAR
            else:
                minf, magf = GL.GL_LINEAR_MIPMAP_LINEAR, GL.GL_LINEAR
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, minf)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, magf)
        if diff:
            GL.glActiveTexture(GL.GL_TEXTURE2)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex_b)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, minf)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, magf)
        is_b = tex == self.tex_b and not diff
        mode = self.mode_b if (is_b and self.mode_b is not None) else self.mode
        b_lut = is_b and mode == 4 and self.use_lut_b
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_3D, self.lut_b_tex if b_lut else self.lut_tex)
        GL.glActiveTexture(GL.GL_TEXTURE0)

        p = self.prog_pano if pano else self.prog
        GL.glUseProgram(p)
        loc = lambda n: GL.glGetUniformLocation(p, n)
        GL.glUniform1i(loc("img"), 0)
        GL.glUniform1i(loc("lut"), 1)
        GL.glUniform1i(loc("imgB"), 2)
        GL.glUniform1i(loc("diffMode"), 1 if diff else 0)
        g_on = self.grade_vals is not None and not diff and (not is_b or self.grade_b)
        GL.glUniform1i(loc("gradeOn"), 1 if g_on else 0)
        if g_on:
            s, o, pw, sat = self.grade_vals[:4]
            GL.glUniform3f(loc("gSlope"), *s)
            GL.glUniform3f(loc("gOffset"), *o)
            GL.glUniform3f(loc("gPower"), *pw)
            GL.glUniform1f(loc("gSat"), sat)
            GL.glUniform1f(loc("gSepia"), self.grade_vals[4] if len(self.grade_vals) > 4 else 0.0)
        GL.glUniform1i(loc("lookOn"), 1 if (g_on and self.look_vals is not None) else 0)
        if g_on and self.look_vals is not None:
            s, o, pw, sat = self.look_vals
            GL.glUniform3f(loc("lSlope"), *s)
            GL.glUniform3f(loc("lOffset"), *o)
            GL.glUniform3f(loc("lPower"), *pw)
            GL.glUniform1f(loc("lSat"), sat)
        cube_on = g_on and self.cube_data is not None
        if cube_on:
            self._upload_cube()
            GL.glActiveTexture(GL.GL_TEXTURE3)
            GL.glBindTexture(GL.GL_TEXTURE_3D, self.cube_tex)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glUniform1f(loc("cubeN"), self.cube_n)
        GL.glUniform1i(loc("cubeLut"), 3)
        GL.glUniform1i(loc("cubeOn"), 1 if cube_on else 0)
        GL.glUniform1i(loc("wipeSide"), int(side))
        if side:
            (px, py), (nx, ny), _ = self.wipe_geom(device=True)
            GL.glUniform2f(loc("wipeP"), px, H - py)      # window coordinates have y up
            GL.glUniform2f(loc("wipeN"), nx, -ny)
        GL.glUniform1f(loc("diffGain"), float(self.diff_gain))
        GL.glUniform1f(loc("gain"), self.gain)
        GL.glUniform1f(loc("gammaInv"), 1.0 / max(0.01, self.gamma))
        GL.glUniform1i(loc("mode"), mode)
        GL.glUniform1i(loc("chan"), self.chan)
        GL.glUniform1i(loc("flipG"), 1 if (self.flip_g and not diff) else 0)
        GL.glUniform1i(loc("nch"), 3 if diff else fd.nch)
        GL.glUniform1i(loc("checker"), 1 if self.checker else 0)
        GL.glUniform3f(loc("checkA"), *self.check_a)
        GL.glUniform3f(loc("checkB"), *self.check_b)
        GL.glUniform1f(loc("checkSize"), float(self.check_size) * self.devicePixelRatioF())
        GL.glUniform1f(loc("lo"), color.SHAPER_LO)
        GL.glUniform1f(loc("hi"), color.SHAPER_HI)
        GL.glUniform1f(loc("lutN"), self.lut_b_n if b_lut else self.lut_n)

        if pano:
            import math
            vw, vh = (vp[2], vp[3]) if vp is not None else (W, H)
            GL.glUniform1f(loc("yaw"), self.yaw)
            GL.glUniform1f(loc("pitch"), self.pitch)
            GL.glUniform1f(loc("tanHalf"), math.tan(math.radians(self.fov) / 2))
            GL.glUniform1f(loc("aspect"), vw / max(1.0, vh))
            GL.glUniform4f(loc("eye"), *self.eye)
            GL.glBegin(GL.GL_QUADS)
            GL.glTexCoord2f(-1, 1); GL.glVertex2f(-1, 1)
            GL.glTexCoord2f(1, 1); GL.glVertex2f(1, 1)
            GL.glTexCoord2f(1, -1); GL.glVertex2f(1, -1)
            GL.glTexCoord2f(-1, -1); GL.glVertex2f(-1, -1)
            GL.glEnd()
            return

        def ndc(px, py):
            return 2.0 * px / W - 1.0, 1.0 - 2.0 * py / H

        if vp is not None and vp[0] == "left":
            w = w / 2
        elif vp is not None and vp[0] == "right":
            x, w = x + w / 2, w / 2
        u0, v0, u1, v1 = self.eye
        x0, y0 = ndc(x, y)
        x1, y1 = ndc(x + w, y + h)
        GL.glBegin(GL.GL_QUADS)
        GL.glTexCoord2f(u0, v0); GL.glVertex2f(x0, y0)
        GL.glTexCoord2f(u1, v0); GL.glVertex2f(x1, y0)
        GL.glTexCoord2f(u1, v1); GL.glVertex2f(x1, y1)
        GL.glTexCoord2f(u0, v1); GL.glVertex2f(x0, y1)
        GL.glEnd()

    WIPE_KNOB = 70     # distance of the rotate handle from the wipe centre, logical pixels

    def wipe_geom(self, device=False):
        """(point, normal towards B, line direction) of the wipe line, in logical or device pixels."""
        import math
        x, y, w, h, W, H = self.image_rect()
        if self.pano and self.prog_pano is not None:
            px, py = self.wipe * W, self.wipe_y * H
        else:
            px, py = x + self.wipe * w, y + self.wipe_y * h
        k = 1.0 if device else 1.0 / self._dpr()
        a = self.wipe_ang
        return (px * k, py * k), (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))

    def wipe_hit(self, mx, my):
        """'rot' near the rotate handle, 'move' near the centre or the line, else None."""
        if self.cmp_mode != "wipe" or self.frame_b is None or self.model is not None:
            return None
        (px, py), (nx, ny), (dx, dy) = self.wipe_geom()
        kx, ky = px + dx * self.WIPE_KNOB, py + dy * self.WIPE_KNOB
        if (mx - kx) ** 2 + (my - ky) ** 2 <= 10 ** 2:
            return "rot"
        if (mx - px) ** 2 + (my - py) ** 2 <= 11 ** 2:
            return "move"
        if abs((mx - px) * nx + (my - py) * ny) <= 6:
            return "move"
        return None

    def is_b_at(self, mx, my):
        """True when the image under this widget position is B (A|B compare)."""
        if self.frame_b is None or self.model is not None:
            return False
        if self.cmp_mode == "off":
            return self.show_b
        if self.cmp_mode == "wipe":
            return self.wipe_side_b(mx, my)
        if self.cmp_mode == "side":
            if self.pano and self.prog_pano is not None:
                return (mx >= self.width() / 2) != self.side_swap
            x, y, w, h, W, H = self.image_rect()
            return ((mx * self._dpr() - x) / max(1.0, w) >= 0.5) != self.side_swap
        return False

    def wipe_side_b(self, mx, my):
        (px, py), (nx, ny), _ = self.wipe_geom()
        return (mx - px) * nx + (my - py) * ny > 0

    def reset_wipe(self, angle=0.0):
        self.wipe, self.wipe_y, self.wipe_ang = 0.5, 0.5, angle
        self.update()

    def _paint_compare_overlay(self, mode, pano, x, y, w, h, W, H):
        # reset what QPainter's text drawing depends on (see the 3D overlay)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 4)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        dpr = self._dpr()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        f = p.font()
        f.setPointSizeF(9.5)
        f.setBold(True)
        p.setFont(f)
        vw, vh = self.width(), self.height()

        def tag(text, px, py, right=False):
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(text) + 14
            rx = px - tw if right else px
            rect = QtCore.QRectF(rx, py, tw, fm.height() + 6)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(0, 0, 0, 160))
            p.drawRoundedRect(rect, 4, 4)
            p.setPen(QtGui.QColor(255, 214, 107))
            p.drawText(rect, QtCore.Qt.AlignCenter, text)

        la = "A  " + self.label_a if self.label_a else "A"
        lb = "B  " + self.label_b if self.label_b else "B"
        if self.freeze_a is not None:
            la += f"  · frozen at {self.freeze_a}"
        if self.freeze_b is not None:
            lb += f"  · frozen at {self.freeze_b}"
        if self.b_colour_tag:
            lb += "  · " + self.b_colour_tag
        if not self.show_labels:
            tag = lambda *a, **k: None
        low = self.labels_bottom
        y_low = vh - p.fontMetrics().height() - 16
        if mode == "off":
            tag(lb if self.show_b else la, 10, y_low if low else 10)
        elif mode == "diff":
            g = f"  ×{self.diff_gain:g}" if self.diff_gain != 1 else ""
            tag(f"Difference |A − B|{g}", 10, y_low if low else 10)
        elif mode == "wipe":
            (cx, cy), (nx, ny), (dx, dy) = self.wipe_geom()
            clip = QtCore.QRectF(0, 0, vw, vh) if pano else \
                QtCore.QRectF(x / dpr, y / dpr, w / dpr, h / dpr).intersected(QtCore.QRectF(0, 0, vw, vh))
            L = (vw + vh) * 4
            p1, p2 = QtCore.QPointF(cx - dx * L, cy - dy * L), QtCore.QPointF(cx + dx * L, cy + dy * L)
            p.save()
            p.setClipRect(clip)
            p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 140), 3))
            p.drawLine(p1, p2)
            p.setPen(QtGui.QPen(QtGui.QColor(255, 214, 107), 1.2))
            p.drawLine(p1, p2)
            p.restore()
            gold, dark = QtGui.QColor(255, 214, 107), QtGui.QPen(QtGui.QColor(0, 0, 0, 170), 1)
            p.setPen(dark)
            p.setBrush(gold)
            p.drawEllipse(QtCore.QPointF(cx, cy), 7, 7)                    # move handle
            kx, ky = cx + dx * self.WIPE_KNOB, cy + dy * self.WIPE_KNOB
            p.setPen(QtGui.QPen(gold, 2))
            p.setBrush(QtGui.QColor(0, 0, 0, 120))
            p.drawEllipse(QtCore.QPointF(kx, ky), 6, 6)                    # rotate handle
            if self.show_labels:
                # each name on its own side of the line, fully; at the bottom when asked, slid along the edge
                import compare_export
                fm = p.fontMetrics()
                th = fm.height() + 6
                sizes = [(fm.horizontalAdvance(la) + 14, th), (fm.horizontalAdvance(lb) + 14, th)]
                ox, oy = clip.left(), clip.top()
                avoid = []
                pp = getattr(self.window(), "perf_panel", None)
                if pp is not None and pp.isVisible():      # not under the performance panel
                    g_ = pp.geometry()
                    avoid.append((g_.x() - ox - 6, g_.y() - oy - 6, g_.width() + 12, g_.height() + 12))
                pos = compare_export.place_tags(clip.width(), clip.height(), 8, sizes, (cx - ox, cy - oy), (nx, ny),
                                                "bottom" if low else None, avoid)
                for text, (tx, ty) in zip((la, lb), pos):
                    tag(text, ox + tx, oy + ty)
        else:
            if self.side_swap:
                la, lb = lb, la
            if pano:
                tag(la, 10, 10)
                tag(lb, vw / 2 + 10, 10)
                p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0), 2))
                p.drawLine(QtCore.QPointF(vw / 2, 0), QtCore.QPointF(vw / 2, vh))
            else:
                ty = min(vh - p.fontMetrics().height() - 16, (y + h) / dpr - p.fontMetrics().height() - 12) if low \
                    else max(4, y / dpr + 6)
                tag(la, max(4, x / dpr + 6), ty)
                tag(lb, max(4, (x + w / 2) / dpr + 6), ty)
        if self.b_missing:
            fm = p.fontMetrics()
            text = "⚠ " + self.b_missing
            tw = fm.horizontalAdvance(text) + 18
            rect = QtCore.QRectF((vw - tw) / 2, vh - fm.height() - 22, tw, fm.height() + 10)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(179, 38, 30, 230))
            p.drawRoundedRect(rect, 4, 4)
            p.setPen(QtGui.QColor(255, 255, 255))
            p.drawText(rect, QtCore.Qt.AlignCenter, text)
        p.end()

    def resizeGL(self, w, h):
        self.hint.setGeometry(0, 0, self.width(), self.height())
        if self.freeze_badge.isVisible():
            self._place_freeze_badge()
        if self.fit_mode and not self.pano and self.model is None:
            self.fit()                       # images refit; a 3D camera keeps its view on resize

    def _cam_locked(self):
        """True (with a note in the status bar) while View ▸ Lock camera is on."""
        if not getattr(self.r3d, "cam_locked", False):
            return False
        w = self.window()
        if hasattr(w, "statusBar") and not w.statusBar().currentMessage().startswith("Camera locked"):
            w.statusBar().showMessage("Camera locked – Alt+L (or View ▸ Lock camera) unlocks it", 3000)
        return True

    # ---- mouse ----
    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120.0
        if steps:
            if self.model is not None:
                if self._cam_locked():
                    return
                k = getattr(self.r3d, "cam_speed", 1.0) * (0.2 if e.modifiers() & QtCore.Qt.ControlModifier else 1.0)
                if e.modifiers() & QtCore.Qt.ShiftModifier:   # Shift + wheel: the lens (zoom, the camera stays)
                    import camanim
                    r_ = self.r3d
                    lens = camanim.lens_of(r_.FOV) * (1.08 ** (steps * k))
                    r_.FOV = camanim.fov_of(max(4.0, min(1200.0, lens)))
                    w = self.window()
                    if hasattr(w, "statusBar"):
                        w.statusBar().showMessage(f"Lens {camanim.lens_of(r_.FOV):.0f} mm  (FOV {r_.FOV:.1f}°) – "
                                                  "Shift + wheel; View ▸ Camera… for exact values", 2500)
                    self.update()
                    return
                self.r3d.zoom(steps * k)                  # Ctrl: fine
                self.update()
            elif self.pano:
                self.set_fov(self.fov / (1.15 ** steps))
            else:
                self.set_zoom(self.zoom * (1.25 ** steps), e.position())

    def _ann(self):
        return getattr(self.window(), "ann", None)

    def mousePressEvent(self, e):
        if self.crop_press(e):                             # drawing / editing the view crop
            return
        if self.layer_mover is not None and self.model is None and self.layer_mover.press(e):
            return
        alt = bool(e.modifiers() & QtCore.Qt.AltModifier)
        mx, my = e.position().x(), e.position().y()
        ov = self.overlays
        ann = self._ann()
        if ann is not None and e.button() == QtCore.Qt.LeftButton and not alt and ann.active() and not (
                ov is not None and ov.s["rulers"] and (mx < overlays.RULER or my < overlays.RULER)):
            if ann.press(e):                               # Draw tools open: the left button draws / edits
                return
        if e.button() == QtCore.Qt.RightButton and ov is not None and ov.s["rulers"] and self._guide_tools() \
                and (mx < overlays.RULER or my < overlays.RULER):
            self._ruler_menu(e.globalPosition().toPoint())      # right-click on a ruler: its units
            return
        if e.button() == QtCore.Qt.RightButton and self.guide_at(mx, my) is not None:
            k = self.guide_at(mx, my)
            menu = QtWidgets.QMenu(self)
            menu.addAction("Set position…").triggered.connect(
                lambda: self.new_guide_dialog(ov.guides[k][0], ov.guides[k][1], k))
            menu.addAction("Delete guide").triggered.connect(lambda: (ov.guides.pop(k), ov.save(), self.update()))
            menu.addAction("Delete all guides").triggered.connect(self.clear_guides)
            menu.addSeparator()
            gc = menu.addMenu(overlays.swatch(ov.s.get("guide_colour", "#5fd7ff")), "Guide colour")
            overlays.fill_guide_colour_menu(gc, ov, lambda: self._overlays_refresh(self.window()), self)
            menu.exec(e.globalPosition().toPoint())
            return
        if e.button() == QtCore.Qt.LeftButton and self._guide_tools() and ov.s["rulers"] \
                and mx < overlays.RULER and my < overlays.RULER:
            self.origin_drag = True                      # from the corner: move the rulers' 0
            self.mouse_pos = e.position()
            return
        if e.button() == QtCore.Qt.LeftButton and self._guide_tools():
            if ov.s["rulers"] and (my < overlays.RULER or mx < overlays.RULER) and not (
                    my < overlays.RULER and mx < overlays.RULER):
                o = "h" if my < overlays.RULER else "v"       # top ruler: horizontal guide, left: vertical
                ov.guides.append((o, self._guide_value(o, mx, my)))
                ov.s["guides_on"] = True
                self.guide_drag = len(ov.guides) - 1
                self.update()
                return
            mods = e.modifiers()
            held = bool(mods & (QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier))
            # Ctrl / Shift held: grab the nearest guide from further away (the frames are not scrubbed then)
            k = self.guide_at(mx, my, overlays.GUIDE_HIT_MOD if held else None)
            if k is not None and ov.s["guides_locked"] and self.wipe_hit(mx, my):
                k = None                                         # a locked guide never blocks the wipe line
            if k is not None and not ov.s["guides_locked"]:
                self.guide_drag = k
                return
            if k is not None and ov.s["guides_locked"]:          # say why the guide does not move
                w = self.window()
                if hasattr(w, "statusBar"):
                    w.statusBar().showMessage("Guides are locked – Ctrl+L or Overlays ▸ Lock guides unlocks them", 5000)
                return
        if self.model is not None and e.button() == QtCore.Qt.RightButton and \
                e.modifiers() & QtCore.Qt.ShiftModifier and self.r3d.pbr_on():
            self.env_drag = e.position().x()               # Shift + right-drag: turn the HDRI (as in Painter)
            return
        if e.button() == QtCore.Qt.RightButton:
            self.info_b = self.is_b_at(e.position().x(), e.position().y())
            self.infoRequested.emit(e.globalPosition().toPoint())
            return
        if self.model is not None:
            g = getattr(self, "gizmo", None)
            if e.button() == QtCore.Qt.LeftButton and g is not None and not alt and g.hit(e.position().x(), e.position().y()) is not None:
                w = self.window()
                if hasattr(w, "lod_back_to_base"):
                    w.lod_back_to_base()                  # the gizmo edits the full model, not a made LOD
            if e.button() == QtCore.Qt.LeftButton and g is not None and not alt and \
                    g.press(e.position().x(), e.position().y()):
                self.gizmo_drag = True                    # a gizmo handle took the click
                self.click3d = None
                return
            # 3D: left = orbit, middle / Alt+left / Shift+left = pan
            shift = bool(e.modifiers() & QtCore.Qt.ShiftModifier)
            ab = getattr(self.window(), "anim_bar", None)
            if (shift and not alt and e.button() == QtCore.Qt.LeftButton and ab is not None and ab.sk is not None
                    and ab.anim() is not None):
                # an animated model: Shift + left-drag scrubs the animation (as dragging over a sequence);
                # the width of the view = the whole take (or In – Out); pan stays on the middle button / Alt
                ab.set_playing(False)
                ab.bt_rest.setChecked(False)
                self.anim_scrub = [e.position().x(), 0.0, ab.idx_of(ab.t)]   # last x, dragged px, start frame
                self.click3d = None
                return
            if e.button() in (QtCore.Qt.LeftButton, QtCore.Qt.MiddleButton):
                pan = e.button() == QtCore.Qt.MiddleButton or alt or shift
                self.drag3d = ("pan" if pan else "orbit")
                self.look_last = e.position()
                self.click3d = (e.position(), e.button() == QtCore.Qt.LeftButton and not (alt or shift))
            return
        if e.button() == QtCore.Qt.MiddleButton or (e.button() == QtCore.Qt.LeftButton and alt):
            self.drag_start = (e.position(), QtCore.QPointF(self.pan), self.yaw, self.pitch)
            self.look_last = e.position()
        elif e.button() == QtCore.Qt.LeftButton and self.wipe_hit(e.position().x(), e.position().y()):
            self.wipe_drag = self.wipe_hit(e.position().x(), e.position().y())   # move / rotate the wipe line
        elif e.button() == QtCore.Qt.LeftButton:
            self.scrub_x0 = e.position().x()
            self.scrub_last = self.scrub_x0
            self.scrub_accum = 0.0
            self.scrubStart.emit()

    def _wrap_cursor(self, pos):
        """Endless dragging: jump the cursor to the other side at the window edges."""
        w, h, m = max(1, self.width()), max(1, self.height()), 6
        nx, ny = pos.x(), pos.y()
        if w > 8 * m:
            if nx <= m:
                nx = w - 1 - 3 * m
            elif nx >= w - 1 - m:
                nx = 3 * m
        if h > 8 * m:
            if ny <= m:
                ny = h - 1 - 3 * m
            elif ny >= h - 1 - m:
                ny = 3 * m
        if (nx, ny) != (pos.x(), pos.y()):
            self.look_last = QtCore.QPointF(nx, ny)
            QtGui.QCursor.setPos(self.mapToGlobal(QtCore.QPoint(int(nx), int(ny))))

    def mouseMoveEvent(self, e):
        if self.crop_move(e):
            return
        if self.layer_mover is not None and self.model is None and self.layer_mover.move(e):
            return
        if getattr(self, "anim_scrub", None) is not None:
            ab = self.window().anim_bar
            last, acc, i0 = self.anim_scrub
            x = e.position().x()
            acc += x - last
            self.look_last = None
            self._wrap_cursor(e.position())               # endless: at the edge the cursor jumps across
            nx = self.look_last.x() if self.look_last is not None else x
            self.anim_scrub = [nx, acc, i0]
            rg = ab.range_idx() or (0, ab.nframes() - 1)
            span = max(1, rg[1] - rg[0] + 1)
            i = i0 + int(round(acc / max(1.0, self.width()) * span))
            i = rg[0] + (i - rg[0]) % span                    # goes round inside In – Out
            if i != ab.idx_of(ab.t):
                ab._scrubbed(i)
            return
        if getattr(self, "env_drag", None) is not None:
            x = e.position().x()
            pb = self.r3d.pbr
            pb.rotation = ((pb.rotation + (x - self.env_drag) * 0.4 + 180.0) % 360.0) - 180.0
            self.env_drag = x
            w = self.window()
            if hasattr(w, "statusBar"):
                w.statusBar().showMessage(f"HDRI turned {pb.rotation:+.0f}°  (Shift + right-drag)", 1500)
            self.update()
            return
        ann = self._ann()
        if ann is not None and self.model is None:
            if ann.drag is not None:
                ann.move(e)
                return
            if ann.active() and not e.buttons():
                self.setCursor(ann.cursor_at(e.position().x(), e.position().y()))
            elif not ann.active() and self.cursor().shape() in (QtCore.Qt.CrossCursor, QtCore.Qt.IBeamCursor,
                                                                QtCore.Qt.SizeFDiagCursor, QtCore.Qt.SizeBDiagCursor):
                self.unsetCursor()
        if self.model is not None:
            if self.cursor().shape() in (QtCore.Qt.SplitHCursor, QtCore.Qt.SplitVCursor, QtCore.Qt.ForbiddenCursor,
                                         QtCore.Qt.SizeAllCursor, QtCore.Qt.PointingHandCursor):
                self.unsetCursor()          # a guide / wipe cursor left from the image view
            g = getattr(self, "gizmo", None)
            if getattr(self, "gizmo_drag", False) and g is not None:
                g.move(e.position().x(), e.position().y())
                self.update()
                return
            if g is not None and g.mode == "measure" and not e.buttons():
                w = self.window()
                if hasattr(w, "measure_hover"):
                    r = self.devicePixelRatioF()
                    w.measure_hover(e.position().x() * r, e.position().y() * r,
                                    bool(e.modifiers() & QtCore.Qt.AltModifier))
            if g is not None and not getattr(self, "drag3d", None):
                g.move(e.position().x(), e.position().y())      # hover highlight
            if getattr(self, "drag3d", None):
                pos = e.position()
                dx, dy = pos.x() - self.look_last.x(), pos.y() - self.look_last.y()
                self.look_last = pos
                if self.r3d.cam_locked:
                    self._cam_locked()                  # (says so; clicks still select)
                elif abs(dx) < self.width() * 0.5 and abs(dy) < self.height() * 0.5:
                    k = getattr(self.r3d, "cam_speed", 1.0) * \
                        (0.2 if e.modifiers() & QtCore.Qt.ControlModifier else 1.0)     # Ctrl: fine
                    if self.drag3d == "orbit":
                        self.r3d.orbit(dx * k, dy * k)
                    else:
                        self.r3d.pan(dx * k, dy * k, self.height())
                    self.update()
                    self._wrap_cursor(pos)
            return
        ov = self.overlays
        if getattr(self, "origin_drag", False):
            self.mouse_pos = e.position()
            self.update()
            return
        if ov is not None and (ov.s["rulers"] or self.guide_drag is not None):
            self.mouse_pos = e.position()
            self.update()
        if self.guide_drag is not None and ov is not None and self.guide_drag < len(ov.guides):
            o = ov.guides[self.guide_drag][0]
            mods = e.modifiers() | QtWidgets.QApplication.queryKeyboardModifiers()
            sh, ct = bool(mods & QtCore.Qt.ShiftModifier), bool(mods & QtCore.Qt.ControlModifier)
            step = 100.0 if (sh and ct) else 10.0 if sh else 0.1 if ct else 1.0   # Shift 10, Ctrl+Shift 100, Ctrl 0.1
            if mods & QtCore.Qt.AltModifier and ct:          # Ctrl+Alt: the nearest edge in the picture
                ev = self._edge_at("x" if o == "v" else "y", e.position().x(), e.position().y())
                self._edge_note(ev)
                ov.guides[self.guide_drag] = (o, ev if ev is not None else
                                              self._guide_value(o, e.position().x(), e.position().y()))
            elif mods & QtCore.Qt.AltModifier:                # Alt: exactly the image centre
                iw, ih = self.img_dims()
                ov.guides[self.guide_drag] = (o, (iw if o == "v" else ih) / 2.0)
            else:
                ov.guides[self.guide_drag] = (o, self._guide_value(o, e.position().x(), e.position().y(), step))
            self.update()
            return
        if ov is not None and self.wipe_drag is None and self.scrub_x0 is None and not self.drag_start:
            held = bool(e.modifiers() & (QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier))
            k = self.guide_at(e.position().x(), e.position().y(), overlays.GUIDE_HIT_MOD if held else None)
            if k is not None and ov.s["guides_locked"] and self.wipe_hit(e.position().x(), e.position().y()):
                k = None                                         # the wipe line under a locked guide wins
            if k is not None:
                if ov.s["guides_locked"]:
                    want = QtCore.Qt.ForbiddenCursor                  # locked: it cannot be moved
                else:
                    want = QtCore.Qt.SplitHCursor if ov.guides[k][0] == "v" else QtCore.Qt.SplitVCursor
                if self.cursor().shape() != want:
                    self.setCursor(want)
            elif self.cursor().shape() in (QtCore.Qt.SplitHCursor, QtCore.Qt.SplitVCursor, QtCore.Qt.ForbiddenCursor):
                self.unsetCursor()
        if self.wipe_drag == "move":
            X, Y = e.position().x() * self._dpr(), e.position().y() * self._dpr()
            ix, iy, iw, ih, W, H = self.image_rect()
            if self.pano and self.prog_pano is not None:
                self.wipe, self.wipe_y = X / max(1.0, W), Y / max(1.0, H)
            else:
                self.wipe, self.wipe_y = (X - ix) / max(1.0, iw), (Y - iy) / max(1.0, ih)
            self.wipe = min(1.0, max(0.0, self.wipe))
            self.wipe_y = min(1.0, max(0.0, self.wipe_y))
            ov = self.overlays
            if e.modifiers() & QtCore.Qt.ShiftModifier and not self.pano and ov is not None \
                    and ov.s["guides_on"] and ov.guides:
                # Shift: the line sticks to the nearest guide (within 30 screen px)
                gw, gh = self.img_dims()
                reach = 30 * self._dpr()
                bx = by = None
                for o, gpos in ov.guides:
                    if o == "v":
                        d = abs(ix + gpos / max(1e-6, gw) * iw - X)
                        if d <= reach and (bx is None or d < bx[0]):
                            bx = (d, gpos / max(1e-6, gw))
                    else:
                        d = abs(iy + gpos / max(1e-6, gh) * ih - Y)
                        if d <= reach and (by is None or d < by[0]):
                            by = (d, gpos / max(1e-6, gh))
                if bx is not None:
                    self.wipe = min(1.0, max(0.0, bx[1]))
                if by is not None:
                    self.wipe_y = min(1.0, max(0.0, by[1]))
            self.update()
        elif self.wipe_drag == "rot":
            import math
            (px, py), _, _ = self.wipe_geom()
            a = math.atan2(e.position().y() - py, e.position().x() - px) - math.pi / 2
            if e.modifiers() & QtCore.Qt.ShiftModifier:          # snap to 15 degrees
                a = round(a / (math.pi / 12)) * (math.pi / 12)
            self.wipe_ang = math.atan2(math.sin(a), math.cos(a))
            self.update()
        elif self.frame_b is not None and self.cmp_mode == "wipe" and self.model is None:
            hit = self.wipe_hit(e.position().x(), e.position().y())
            want = {"move": QtCore.Qt.SizeAllCursor, "rot": QtCore.Qt.PointingHandCursor}.get(hit)
            if want is None:
                if self.cursor().shape() in (QtCore.Qt.SizeAllCursor, QtCore.Qt.PointingHandCursor):
                    self.unsetCursor()
            elif self.cursor().shape() != want:
                self.setCursor(want)
        if self.scrub_x0 is not None:
            x, w = e.position().x(), max(1, self.width())
            dx = x - self.scrub_last
            self.scrub_last = x
            # A jump of more than half the view can only be a stale event from
            # before/after a cursor wrap -> ignore it (no frame jump, no new wrap).
            if abs(dx) < w * 0.5:
                self.scrub_accum += dx
                self.scrubMove.emit(self.scrub_accum / w)
                # endless scrubbing: at the left/right edge jump the cursor to the
                # other side; only relative movement is counted, so nothing jumps
                m = 6
                if w > 8 * m and (x <= m or x >= w - 1 - m):
                    new_x = (w - 1 - 3 * m) if x <= m else 3 * m
                    self.scrub_last = new_x
                    QtGui.QCursor.setPos(self.mapToGlobal(QtCore.QPoint(int(new_x), int(e.position().y()))))
        if self.drag_start:
            p0, pan0, yaw0, pitch0 = self.drag_start
            if self.pano:
                import math
                # "grab the scene": the point under the cursor follows the mouse.
                # Only relative movement is used, and the cursor wraps at the window
                # edges, so you can keep turning without hitting the screen border.
                pos = e.position()
                w, h = max(1, self.width()), max(1, self.height())
                dx, dy = pos.x() - self.look_last.x(), pos.y() - self.look_last.y()
                self.look_last = pos
                if abs(dx) < w * 0.5 and abs(dy) < h * 0.5:      # ignore stale events after a wrap
                    k = math.radians(self.fov) / w
                    self.yaw -= dx * k
                    self.pitch = max(-1.5703, min(1.5703, self.pitch + dy * k))
                    self.update()
                    m = 6
                    nx, ny = pos.x(), pos.y()
                    if w > 8 * m:
                        if nx <= m:
                            nx = w - 1 - 3 * m
                        elif nx >= w - 1 - m:
                            nx = 3 * m
                    if h > 8 * m:
                        if ny <= m:
                            ny = h - 1 - 3 * m
                        elif ny >= h - 1 - m:
                            ny = 3 * m
                    if (nx, ny) != (pos.x(), pos.y()):
                        self.look_last = QtCore.QPointF(nx, ny)
                        QtGui.QCursor.setPos(self.mapToGlobal(QtCore.QPoint(int(nx), int(ny))))
            else:
                d = (e.position() - p0) * self._dpr()
                self.pan = pan0 + d
                self.fit_mode = False
                self.update()
        if self.frame and self.pano:
            mx, my = e.position().x(), e.position().y()
            self.hover_b = False
            if self._side():
                half = self.width() / 2
                right = mx >= half
                self.hover_b = right != self.side_swap
                u, v = self.pano_uv(mx - half if right else mx, my, half)
            else:
                if self.cmp_mode == "wipe" and self.frame_b is not None:
                    self.hover_b = self.wipe_side_b(mx, my)
                elif self.cmp_mode == "off":
                    self.hover_b = self.show_b and self.frame_b is not None
                u, v = self.pano_uv(mx, my)
            fd = self.frame_b if self.hover_b else self.frame
            u0, v0, u1, v1 = self.eye
            self.pixelHover.emit((u0 + u * (u1 - u0)) * fd.full_width,
                                 (v0 + v * (v1 - v0)) * fd.full_height)
        elif self.frame:
            x, y, w, h, W, H = self.image_rect()
            px = (e.position().x() * self._dpr() - x) / w
            py = (e.position().y() * self._dpr() - y) / h
            self.hover_b = False
            if self._side():
                right = px >= 0.5
                self.hover_b = right != self.side_swap
                px = (px - 0.5) * 2 if right else px * 2
            elif self.cmp_mode == "wipe" and self.frame_b is not None:
                self.hover_b = self.wipe_side_b(e.position().x(), e.position().y())
            elif self.cmp_mode == "off":
                self.hover_b = self.show_b and self.frame_b is not None
            if 0 <= px < 1 and 0 <= py < 1:
                fd = self.frame_b if self.hover_b else self.frame
                u0, v0, u1, v1 = self.eye
                ix = (u0 + px * (u1 - u0)) * fd.full_width
                iy = (v0 + py * (v1 - v0)) * fd.full_height
                self.pixelHover.emit(ix, iy)
            else:
                self.pixelHover.emit(-1, -1)

    def pano_uv(self, mx, my, view_w=None):
        """Widget position -> (u, v) 0..1 inside the eye area, same maths as the shader."""
        import math
        W, H = max(1, view_w or self.width()), max(1, self.height())
        nx, ny = 2.0 * mx / W - 1.0, 1.0 - 2.0 * my / H
        t = math.tan(math.radians(self.fov) / 2)
        d = (nx * t, ny * t * H / W, 1.0)
        n = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)
        x, y, z = d[0] / n, d[1] / n, d[2] / n
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        y, z = y * cp + z * sp, -y * sp + z * cp
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        x, z = x * cy + z * sy, -x * sy + z * cy
        lon, lat = math.atan2(x, z), math.asin(max(-1.0, min(1.0, y)))
        u = 0.5 + lon / (2 * math.pi)
        v = 0.5 - lat / math.pi
        return min(max(u, 0.0), 0.999999), min(max(v, 0.0), 0.999999)

    def mouseReleaseEvent(self, e):
        if self.crop_release(e):
            return
        if self.layer_mover is not None and self.model is None and self.layer_mover.release(e):
            return
        if getattr(self, "anim_scrub", None) is not None:
            self.anim_scrub = None
            return
        if getattr(self, "env_drag", None) is not None:
            self.env_drag = None
            w = self.window()
            import pbr as _pbr
            _pbr.save_settings(self.r3d.pbr, w.settings)
            pw = getattr(w, "_pbr_win", None)
            if pw is not None:
                pw.sl_rot[1].setValue(int(round(self.r3d.pbr.rotation)))
            return
        ann = self._ann()
        if ann is not None and ann.drag is not None and e.button() == QtCore.Qt.LeftButton:
            ann.release(e)
            return
        if getattr(self, "origin_drag", False):
            self.origin_drag = False
            mx, my = e.position().x(), e.position().y()
            if self.overlays is not None and not (mx < overlays.RULER and my < overlays.RULER):
                self.overlays.origin = self._origin_value(mx, my, e.modifiers() | QtWidgets.QApplication.queryKeyboardModifiers())
            self.update()
            return
        if getattr(self, "gizmo_drag", False):
            self.gizmo_drag = False
            if getattr(self, "gizmo", None) is not None:
                self.gizmo.release()
            self.update()
            return
        if self.guide_drag is not None:
            ov = self.overlays
            k = self.guide_drag
            self.guide_drag = None
            if ov is not None and k < len(ov.guides):
                mx, my = e.position().x(), e.position().y()
                o = ov.guides[k][0]
                outside = not self.rect().contains(e.position().toPoint())
                on_ruler = ov.s["rulers"] and (my < overlays.RULER or mx < overlays.RULER)   # either ruler
                if outside or on_ruler:
                    del ov.guides[k]          # dropped back on the ruler: delete
                ov.save()
            self.update()
            return
        if self.wipe_drag:
            self.wipe_drag = None
        c = getattr(self, "click3d", None)
        self.click3d = None
        if self.model is not None and c and not c[1] and e.button() == QtCore.Qt.LeftButton and \
                e.modifiers() & QtCore.Qt.AltModifier:
            d = e.position() - c[0]
            if abs(d.x()) + abs(d.y()) < 4:              # Alt+click: that point becomes the camera's target
                r = self.devicePixelRatioF()
                w = self.window()
                if hasattr(w, "look_at_point"):
                    w.look_at_point(e.position().x() * r, e.position().y() * r)
        if self.model is not None and c and c[1] and e.button() == QtCore.Qt.LeftButton:
            d = e.position() - c[0]
            if abs(d.x()) + abs(d.y()) < 4:              # a click, not a drag: select what is under it
                r = self.devicePixelRatioF()
                self.modelClicked.emit(e.position().x() * r, e.position().y() * r,
                                       bool(e.modifiers() & QtCore.Qt.ControlModifier))
        self.drag3d = None
        self.drag_start = None
        self.scrub_x0 = None

    def mouseDoubleClickEvent(self, e):
        w = self.window()
        if self.model is not None and e.button() == QtCore.Qt.LeftButton and hasattr(w, "_face_pick_on") and \
                w._face_pick_on():
            r = self.devicePixelRatioF()
            w._face_clicked(e.position().x() * r, e.position().y() * r,
                            bool(e.modifiers() & QtCore.Qt.ControlModifier), island=True)
            return
        if self.model is not None and e.button() == QtCore.Qt.LeftButton and \
                any(getattr(self.model.meshes[i], "prim", None) for i in getattr(w, "sel_meshes", ()) if
                    i < len(self.model.meshes)):
            w.edit_simple_mesh()                      # double-click a simple mesh: its sizes
            return
        ov = self.overlays
        if ov is not None and ov.s["rulers"] and self._guide_tools() and \
                e.position().x() < overlays.RULER and e.position().y() < overlays.RULER:
            self.reset_ruler_origin()                    # double-click the corner: 0 back at the top-left
            return
        k = self.guide_at(e.position().x(), e.position().y())
        if k is not None:
            o, pos = self.overlays.guides[k]
            self.new_guide_dialog(o, pos, k)     # exact position
            return
        if self.overlays is not None and self.overlays.s["rulers"] and \
                (e.position().y() < overlays.RULER or e.position().x() < overlays.RULER):
            return
        if self.wipe_hit(e.position().x(), e.position().y()):
            self.reset_wipe()                 # double-click a wipe handle: back to a vertical line
            return
        self.fit()

    def leaveEvent(self, e):
        self.pixelHover.emit(-1, -1)
        if self.mouse_pos is not None:
            self.mouse_pos = None
            self.update()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            self.fileDropped.emit(urls[0].toLocalFile())


MARKER_COLOURS = [("Red", "#ff5a50"), ("Orange", "#ff9f40"), ("Yellow", "#ffd66b"), ("Green", "#6bdc7a"),
                  ("Cyan", "#5fd7ff"), ("Blue", "#5a8cff"), ("Purple", "#b77bff"), ("Pink", "#ff7bc4"),
                  ("White", "#e8e8e8")]


class MarkerDialog(QtWidgets.QDialog):
    """Name, frame and colour of a timeline marker."""

    def __init__(self, parent, frame, name="", colour="#ff9f40", frames=None, existing=False, length=1):
        super().__init__(parent)
        self.setWindowTitle("Edit marker" if existing else "Add marker")
        lay = QtWidgets.QFormLayout(self)
        self.ed = QtWidgets.QLineEdit(name)
        self.ed.setPlaceholderText("e.g. camera cut, check hair, v2 changes here")
        lay.addRow("Name", self.ed)
        self.sp = QtWidgets.QSpinBox()
        lo, hi = (frames[0], frames[-1]) if frames else (-10 ** 7, 10 ** 7)
        self.sp.setRange(lo, hi)
        self.sp.setValue(frame)
        lay.addRow("Frame", self.sp)
        self.sp_len = QtWidgets.QSpinBox()                 # a marker can span frames (like After Effects)
        self.sp_len.setRange(1, max(1, (hi - lo + 1) if frames else 10 ** 7))
        self.sp_len.setValue(max(1, int(length or 1)))
        self.sp_len.setSuffix(" frames")
        self.sp_len.setToolTip("How many frames the marker covers – 1: a single frame; more: a range\n"
                               "(drawn as a bar above the timeline, e.g. a shot, a take, a part to fix)")
        self.lb_len = QtWidgets.QLabel()
        self.lb_len.setStyleSheet("color:#999;")
        lr = QtWidgets.QHBoxLayout()
        lr.addWidget(self.sp_len)
        lr.addWidget(self.lb_len, 1)
        lay.addRow("Length", lr)
        upd = lambda *_: self.lb_len.setText("" if self.sp_len.value() <= 1 else
                                             f"  to frame {self.sp.value() + self.sp_len.value() - 1}")
        self.sp.valueChanged.connect(upd)
        self.sp_len.valueChanged.connect(upd)
        upd()
        self.colour = colour
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(3)
        self.btns = []
        for n, c in MARKER_COLOURS:
            b = QtWidgets.QToolButton()
            b.setToolTip(n)
            b.setCheckable(True)
            b.setFixedSize(22, 22)
            b.clicked.connect(lambda _=False, c=c: self._pick(c))
            self.btns.append((b, c))
            row.addWidget(b)
        other = QtWidgets.QToolButton()
        other.setText("…")
        other.setToolTip("Other colour")
        other.clicked.connect(self._other)
        row.addWidget(other)
        row.addStretch(1)
        lay.addRow("Colour", row)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.deleted = False
        if existing:
            d = bb.addButton("Delete", QtWidgets.QDialogButtonBox.DestructiveRole)
            d.clicked.connect(self._delete)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addRow(bb)
        self._pick(colour)
        self.ed.setFocus()

    def _pick(self, c):
        self.colour = c
        for b, bc in self.btns:
            sel = bc.lower() == c.lower()
            b.setChecked(sel)
            b.setStyleSheet(f"QToolButton {{ background:{bc}; border:{'2px solid #fff' if sel else '1px solid #333'}; "
                            "border-radius:3px; }")

    def _other(self):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.colour), self, "Marker colour")
        if c.isValid():
            self._pick(c.name())

    def _delete(self):
        self.deleted = True
        self.accept()

    def value(self):
        v = {"frame": self.sp.value(), "name": self.ed.text().strip(), "colour": self.colour}
        if self.sp_len.value() > 1:
            v["length"] = self.sp_len.value()
        return v


class Timeline(QtWidgets.QWidget):
    scrubbed = QtCore.Signal(int)
    markerMenu = QtCore.Signal(int, QtCore.QPoint)      # index under the mouse, global position
    markerEdit = QtCore.Signal(int)                     # index of the marker frame double-clicked
    camKeyMoved = QtCore.Signal(int, int)               # a camera key dragged: from index, to index

    def __init__(self, parent=None):
        super().__init__(parent)
        self.n = 0
        self.cur = 0
        self.frames = []
        self.cached = set()
        self.loading = set()
        self.bad = set()          # unreadable / empty frames (red)
        self.small = set()        # suspiciously small files (orange)
        self.pixel_bad = set()    # frames with NaN / Inf / fireflies (magenta, above the track)
        self.gaps = []            # indices i: frames are missing between i and i+1
        self.rng = None           # In / Out (first, last index) or None
        self.markers = []         # [(index, frame, name, colour)]
        self.notes = {}           # index -> [(text, done)] (yellow marks under the track)
        self.marker_show = {"frame": True, "colour": True, "name": True}
        self.wave = None          # (peaks 0..1, seconds per peak, sound start frame, fps, muted) or None
        self.setMinimumHeight(36)
        self.setMouseTracking(True)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.setCursor(QtCore.Qt.PointingHandCursor)

    WAVE_H = 26
    seconds = False               # all timelines: ticks and labels in seconds (else frames); right-click to switch
    fps = 30.0

    def sizeHint(self):
        return QtCore.QSize(400, 36 + (self.WAVE_H if self.wave is not None else 0))

    def time_text(self, idx):
        """Seconds of frame index idx from the start: 4.5 s, 1:02.5 (with the frame number when asked)."""
        t = idx / max(1e-6, self.fps)
        if t < 60:
            return f"{t:.1f} s"
        mnt = int(t // 60)
        return f"{mnt}:{t - mnt * 60:04.1f}"

    def _paint_ticks(self, p, track):
        """Small marks every 10 frames, brighter every 100 – or every 10 s, brighter every minute (seconds)."""
        n = self.n
        if n < 2:
            return
        px_per = track.width() / n
        if self.seconds:
            f = max(1e-6, self.fps)
            choices = [(f, f * 10), (f * 10, f * 60), (f * 60, f * 600), (f * 600, f * 3600)]
        else:
            choices = [(1, 10), (10, 100), (100, 1000), (1000, 10000), (10000, 100000)]
        minor, major = choices[-1]
        for mi, ma in choices:
            if mi * px_per >= 5:
                minor, major = mi, ma
                break
        small = QtGui.QPen(QtGui.QColor(230, 230, 235, 90), 1)
        big = QtGui.QPen(QtGui.QColor(255, 255, 255, 170), 1)
        labels, minors = [], []
        # frames: on round frame numbers (100, 200 … even when the shot starts at 1001); seconds: from the start
        f0 = int(self.frames[0]) if (self.frames and not self.seconds) else 0
        pos = (-f0) % minor if not self.seconds else minor
        if pos == 0:
            pos = minor
        while pos < n:
            x = track.left() + track.width() * (pos + (0.5 if not self.seconds else 0)) / n
            v = f0 + pos
            is_big = abs(v / major - round(v / major)) < 1e-6
            if is_big:
                p.setPen(big)
                p.drawLine(QtCore.QPointF(x, track.top()), QtCore.QPointF(x, track.bottom()))
                labels.append((x, pos))
            else:
                p.setPen(small)
                p.drawLine(QtCore.QPointF(x, track.bottom() - 4), QtCore.QPointF(x, track.bottom()))
                minors.append((x, pos))
            pos += minor
        return labels or minors                         # a short shot: its small marks get the numbers

    def _paint_tick_labels(self, p, labels, x_cur, m):
        if not labels:
            return
        f = p.font()
        f.setPointSizeF(7.5)
        p.setFont(f)
        fm = p.fontMetrics()
        p.setPen(QtGui.QColor(115, 115, 120))
        last = -1e9
        for x, pos in labels:
            if self.seconds:
                t = pos / max(1e-6, self.fps)
                txt = f"{int(t // 60)}:{int(round(t % 60)):02d}" if t >= 60 else f"{int(round(t))} s"
            else:
                txt = str(self.frames[int(round(pos))] if int(round(pos)) < len(self.frames) else int(pos))
            tw = fm.horizontalAdvance(txt)
            if x - tw / 2 < last + 8 or abs(x - x_cur) < 55 or x - tw / 2 < m + 45 or \
                    x + tw / 2 > self.width() - m - 45:
                continue
            p.drawText(QtCore.QRectF(x - tw / 2 - 2, 19, tw + 4, 14), QtCore.Qt.AlignHCenter, txt)
            last = x + tw / 2

    def set_wave(self, wave):
        had = self.wave is not None
        self.wave = wave
        if had != (wave is not None):
            self.setFixedHeight(36 + (self.WAVE_H if wave is not None else 0))
            self.updateGeometry()
        self.update()

    def _paint_wave(self, p, track):
        """The sound's waveform in a strip under the track, lined up with the frames."""
        pk, sec, f0, fps, muted = self.wave
        top = 36.0
        h = self.WAVE_H - 4
        mid = top + h / 2 + 1
        p.fillRect(QtCore.QRectF(track.left(), top, track.width(), h + 2), QtGui.QColor(28, 28, 30))
        if self.n == 0 or not len(pk) or fps <= 0:
            return
        import numpy as np
        W = max(1, int(track.width()))
        xs = np.arange(W + 1, dtype=np.float64)
        idx = xs / W * self.n - 0.5                       # frame index at each pixel edge
        fr = np.asarray(self.frames, np.float64)
        frames_at = np.interp(idx, np.arange(self.n), fr)
        t = (frames_at - f0) / fps
        b = np.clip((t / sec).astype(np.int64), 0, len(pk))
        b0, b1 = b[:-1], np.maximum(b[1:], b[:-1] + 1)
        inside = (t[:-1] < len(pk) * sec) & (t[1:] > 0)
        # loudest peak per pixel: reduceat over the bins it covers
        b0c = np.clip(b0, 0, len(pk) - 1)
        vals = np.maximum.reduceat(pk, b0c) if len(b0c) else np.zeros(0)
        # reduceat takes [b0c[k], b0c[k+1]) – pixels narrower than a bin get the bin itself
        vals = np.where(b1 - b0 <= 1, pk[b0c], vals)
        vals = np.where(inside, vals, 0.0)
        col = QtGui.QColor(150, 130, 70) if muted else QtGui.QColor(255, 200, 90)
        p.setPen(QtGui.QPen(col, 1))
        x0 = track.left()
        amp = h / 2
        for k in np.nonzero(vals > 0.002)[0]:
            a = max(0.5, float(np.sqrt(vals[k])) * amp)     # square root: quiet parts stay visible
            x = x0 + k + 0.5
            p.drawLine(QtCore.QPointF(x, mid - a), QtCore.QPointF(x, mid + a))
        p.setPen(QtGui.QPen(QtGui.QColor(70, 70, 74), 1))
        p.drawLine(QtCore.QPointF(x0, mid), QtCore.QPointF(x0 + W, mid))
        # where the sound starts and ends (when inside the range)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 200, 90, 120), 1, QtCore.Qt.DashLine))
        for tt in (0.0, len(pk) * sec):
            fnum = f0 + tt * fps
            i = np.interp(fnum, fr, np.arange(self.n), left=-1, right=-1)
            if 0 <= i <= self.n - 1:
                x = x0 + track.width() * (i + 0.5) / self.n
                p.drawLine(QtCore.QPointF(x, top), QtCore.QPointF(x, top + h + 2))

    def set_state(self, n, cur, frames, cached, loading):
        self.n, self.cur, self.frames = n, cur, frames
        self.cached, self.loading = cached, loading
        self.update()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        r = self.rect()
        p.fillRect(r, QtGui.QColor(34, 34, 36))
        if self.n == 0:
            return
        m = 8
        track = QtCore.QRectF(m, 6, self.width() - 2 * m, 10)
        p.fillRect(track, QtGui.QColor(60, 60, 64))
        # cached / loading spans
        if self.n > 0:
            seg_w = max(1.0, track.width() / max(1, self.n))

            def spans(s):
                arr = np.zeros(self.n + 1, bool)
                if s:
                    arr[list(s)] = True
                d = np.diff(np.concatenate([[0], arr.astype(np.int8)]))
                starts = np.where(d == 1)[0]
                ends = np.where(d == -1)[0]
                return zip(starts, ends)

            for s, en in spans(self.loading):
                x0 = track.left() + track.width() * s / self.n
                p.fillRect(QtCore.QRectF(x0, track.top(), max(seg_w, track.width() * (en - s) / self.n),
                                         track.height()), QtGui.QColor(200, 160, 40))
            for s, en in spans(self.cached):
                x0 = track.left() + track.width() * s / self.n
                p.fillRect(QtCore.QRectF(x0, track.top(), max(seg_w, track.width() * (en - s) / self.n),
                                         track.height()), QtGui.QColor(70, 170, 90))
            # problems: suspicious files (orange), unreadable / empty (red), missing frames (red ticks)
            for marks, col in ((self.small, QtGui.QColor(235, 150, 40)), (self.bad, QtGui.QColor(225, 50, 50))):
                for s, en in spans(marks):
                    x0 = track.left() + track.width() * s / self.n
                    p.fillRect(QtCore.QRectF(x0, track.top() - 3, max(3.0, track.width() * (en - s) / self.n),
                                             track.height() + 6), col)
            for s, en in spans(self.pixel_bad):          # NaN / fireflies: a magenta strip above the track
                x0 = track.left() + track.width() * s / self.n
                p.fillRect(QtCore.QRectF(x0, track.top() - 7, max(3.0, track.width() * (en - s) / self.n), 4),
                           QtGui.QColor(255, 60, 220))
            p.setPen(QtGui.QPen(QtGui.QColor(225, 50, 50), 2))
            for i in self.gaps:
                xg = track.left() + track.width() * (i + 1) / self.n
                p.drawLine(QtCore.QPointF(xg, 1), QtCore.QPointF(xg, track.bottom() + 4))
                p.setBrush(QtGui.QColor(225, 50, 50))
                p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(xg - 4, 0), QtCore.QPointF(xg + 4, 0),
                                               QtCore.QPointF(xg, 5)]))
            p.setBrush(QtCore.Qt.NoBrush)
            if self.rng:
                # In / Out: dim what is outside, gold brackets at both ends
                a, b = self.rng
                xa = track.left() + track.width() * a / self.n
                xb = track.left() + track.width() * (b + 1) / self.n
                dim = QtGui.QColor(20, 20, 22, 190)
                p.fillRect(QtCore.QRectF(track.left(), track.top() - 3, xa - track.left(), track.height() + 6), dim)
                p.fillRect(QtCore.QRectF(xb, track.top() - 3, track.right() - xb, track.height() + 6), dim)
                gold = QtGui.QColor(255, 214, 107)
                p.setPen(QtGui.QPen(gold, 2))
                for xx, s in ((xa, 1), (xb, -1)):
                    p.drawLine(QtCore.QPointF(xx, track.top() - 4), QtCore.QPointF(xx, track.bottom() + 4))
                    p.drawLine(QtCore.QPointF(xx, track.top() - 4), QtCore.QPointF(xx + 5 * s, track.top() - 4))
                    p.drawLine(QtCore.QPointF(xx, track.bottom() + 4), QtCore.QPointF(xx + 5 * s, track.bottom() + 4))
        tick_labels = self._paint_ticks(p, track)
        if self.wave is not None:
            self._paint_wave(p, track)
        # notes: a small yellow note under the track (grey when all its notes are done)
        for idx, lst in self.notes.items():
            xn = track.left() + track.width() * (idx + 0.5) / self.n
            done = all(d for _t, d in lst)
            c = QtGui.QColor(150, 150, 150) if done else QtGui.QColor(255, 216, 74)
            p.fillRect(QtCore.QRectF(xn - 3, track.bottom() + 1, 6, 5), c)
        # markers: a flag above the track, a line through it, and frame number / name below
        if self.markers:
            f = p.font()
            f.setPointSizeF(8.0)
            p.setFont(f)
            fm = p.fontMetrics()
            last_right = -1e9
            # ranges (markers with a length): thin bars above the track, overlapping ones in lanes
            for (idx, _fr, _nm, colour, i_end, _ln), lane in self._range_lanes():
                c = QtGui.QColor(colour if self.marker_show["colour"] else "#d8d8d8")
                xa = track.left() + track.width() * idx / self.n
                xb = track.left() + track.width() * (i_end + 1) / self.n
                y = self.RANGE_Y + lane * self.RANGE_STEP
                c.setAlpha(230)
                p.fillRect(QtCore.QRectF(xa, y, max(2.0, xb - xa), self.RANGE_H), c)
                c.setAlpha(45)                            # a faint band over the track
                p.fillRect(QtCore.QRectF(xa, track.top(), max(2.0, xb - xa), track.height()), c)
                c.setAlpha(230)
                p.setPen(QtGui.QPen(c, 1))
                p.drawLine(QtCore.QPointF(xb - 0.5, y), QtCore.QPointF(xb - 0.5, track.bottom()))   # its end
            for idx, frame, name, colour, *_r in sorted(self.markers, key=lambda mk: mk[0]):
                xm = track.left() + track.width() * (idx + 0.5) / self.n
                c = QtGui.QColor(colour if self.marker_show["colour"] else "#d8d8d8")
                p.setPen(QtGui.QPen(c, 2))
                p.drawLine(QtCore.QPointF(xm, 3), QtCore.QPointF(xm, track.bottom() + 2))
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(c)
                p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(xm - 4, 0), QtCore.QPointF(xm + 4, 0),
                                               QtCore.QPointF(xm, 6)]))
                p.setBrush(QtCore.Qt.NoBrush)
                parts = []
                if self.marker_show["frame"]:
                    parts.append(str(frame))
                if self.marker_show["name"] and name:
                    parts.append(name)
                txt = "  ".join(parts)
                if txt and xm + 3 > last_right + 6:
                    tw = fm.horizontalAdvance(txt)
                    p.setPen(c)
                    p.drawText(QtCore.QRectF(xm + 3, 18, tw + 2, 16), QtCore.Qt.AlignLeft, txt)
                    last_right = xm + 3 + tw
        # camera keys: small blue diamonds on the track
        ck = getattr(self, "cam_keys", None)
        if ck:
            p.setPen(QtGui.QPen(QtGui.QColor(10, 20, 40), 1))
            p.setBrush(QtGui.QColor(120, 175, 255))
            yc = track.center().y()
            for idx in ck:
                if 0 <= idx < self.n:
                    xk = track.left() + track.width() * (idx + 0.5) / self.n
                    p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(xk, yc - 5), QtCore.QPointF(xk + 5, yc),
                                                   QtCore.QPointF(xk, yc + 5), QtCore.QPointF(xk - 5, yc)]))
            p.setBrush(QtCore.Qt.NoBrush)
        # labels
        p.setPen(QtGui.QColor(150, 150, 150))
        f = p.font()
        f.setPointSizeF(8.5)
        p.setFont(f)
        x = track.left() + track.width() * (self.cur + 0.5) / self.n
        if self.frames:
            if not self.markers:
                self._paint_tick_labels(p, tick_labels, x, m)
                f.setPointSizeF(8.5)
                p.setFont(f)
                p.setPen(QtGui.QColor(150, 150, 150))
            first = "0 s" if self.seconds else str(self.frames[0])
            last = self.time_text(self.n) if self.seconds else str(self.frames[-1])
            if x - m > 70:
                p.drawText(QtCore.QRectF(m, 18, 100, 16), QtCore.Qt.AlignLeft, first)
            if self.width() - m - x > 70:
                p.drawText(QtCore.QRectF(self.width() - m - 100, 18, 100, 16), QtCore.Qt.AlignRight, last)
        # playhead
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255), 2))
        p.drawLine(QtCore.QPointF(x, 2), QtCore.QPointF(x, 20))
        if self.wave is not None:
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 200), 1))
            p.drawLine(QtCore.QPointF(x, 36), QtCore.QPointF(x, 36 + self.WAVE_H - 2))
        if self.frames:
            txt = (f"{self.time_text(self.cur)}  ·  {self.frames[self.cur]}" if self.seconds
                   else str(self.frames[self.cur]))
            if self.markers or self.seconds:
                tw = p.fontMetrics().horizontalAdvance(txt) + 6
                p.fillRect(QtCore.QRectF(x - tw / 2, 19, tw, 14), QtGui.QColor(34, 34, 36))
            p.setPen(QtGui.QColor(255, 255, 255))
            p.drawText(QtCore.QRectF(x - 70, 18, 140, 16), QtCore.Qt.AlignHCenter, txt)

    def _index_at(self, x):
        m = 8
        t = (x - m) / max(1, self.width() - 2 * m)
        return int(max(0, min(self.n - 1, t * self.n)))

    def note_at(self, x, tol=4):
        if not self.notes or self.n == 0:
            return None
        m = 8
        w = self.width() - 2 * m
        best = None
        for idx in self.notes:
            d = abs(m + w * (idx + 0.5) / self.n - x)
            if d <= tol and (best is None or d < best[0]):
                best = (d, idx)
        return best[1] if best else None

    RANGE_Y, RANGE_H, RANGE_STEP, RANGE_LANES = 7, 3, 4, 4

    def _range_lanes(self):
        """[(marker, lane)] for the markers with a length: overlapping ones go to the next lane (at most 4)."""
        rs = sorted((mk for mk in self.markers if len(mk) > 5 and mk[5] > 1), key=lambda mk: (mk[0], -mk[4]))
        ends, out = [], []
        for mk in rs:
            lane = next((k for k, e in enumerate(ends) if e < mk[0]), None)
            if lane is None:
                if len(ends) < self.RANGE_LANES:
                    ends.append(-1)
                    lane = len(ends) - 1
                else:
                    lane = self.RANGE_LANES - 1
            ends[lane] = max(ends[lane], mk[4])
            out.append((mk, lane))
        return out

    def range_at(self, x, y):
        """The range marker whose bar is under (x, y), or None."""
        if not self.markers or self.n == 0:
            return None
        m = 8
        w = self.width() - 2 * m
        for mk, lane in reversed(self._range_lanes()):
            yb = self.RANGE_Y + lane * self.RANGE_STEP
            if yb - 2 <= y <= yb + self.RANGE_H + 2 and m + w * mk[0] / self.n - 2 <= x <= m + w * (mk[4] + 1) / self.n + 2:
                return mk
        return None

    def marker_at(self, x, tol=5):
        """The marker near x (closest), or None."""
        if not self.markers or self.n == 0:
            return None
        m = 8
        w = self.width() - 2 * m
        best = None
        for mk in self.markers:
            xm = m + w * (mk[0] + 0.5) / self.n
            d = abs(xm - x)
            if d <= tol and (best is None or d < best[0]):
                best = (d, mk)
        return best[1] if best else None

    SNAP_PX = 16

    def snap_points(self):
        """Frames the playhead snaps to with Shift held: [(index, what)]."""
        pts = [(0, "Start"), (self.n - 1, "End")]
        if self.rng:
            pts += [(self.rng[0], "In"), (self.rng[1], "Out")]
        for mk in self.markers:
            nm = mk[2] if len(mk) > 2 and mk[2] else "Marker"
            pts.append((mk[0], nm))
            if len(mk) > 5 and mk[5] > 1:
                pts.append((mk[4], f"{nm} (end)"))
        pts += [(i, "Note") for i in self.notes]
        pts += [(i, "Bad frame") for i in self.bad] + [(i, "Small file") for i in self.small]
        pts += [(i, "NaN / fireflies") for i in self.pixel_bad]
        for i in self.gaps:
            pts += [(i, "Missing frames"), (i + 1, "Missing frames")]
        pts += [(i, "Camera key") for i in (getattr(self, "cam_keys", None) or [])]
        return [(int(i), w) for i, w in pts if 0 <= i < self.n]

    def _scrub(self, x):
        if self.n == 0:
            return
        i = self._index_at(x)
        if QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.ShiftModifier:
            m = 8
            w = max(1, self.width() - 2 * m)
            px = lambda k: m + w * (k + 0.5) / self.n
            best = min(self.snap_points(), key=lambda p: abs(px(p[0]) - x), default=None)
            if best is not None and abs(px(best[0]) - x) <= self.SNAP_PX:
                i = best[0]
                fr = self.frames[i] if i < len(self.frames) else i + 1
                QtWidgets.QToolTip.showText(self.mapToGlobal(QtCore.QPoint(int(px(i)), -8)),
                                            f"▼ {best[1]} – frame {fr}", self)
            else:
                QtWidgets.QToolTip.hideText()
        self.scrubbed.emit(i)

    def cam_key_at(self, x, y):
        """The camera key (index) whose diamond is under (x, y), or None."""
        ck = getattr(self, "cam_keys", None)
        if not ck or self.n == 0 or not (6 - 7 <= y <= 16 + 7):
            return None
        m = 8
        w = self.width() - 2 * m
        best = None
        for idx in ck:
            d = abs(m + w * (idx + 0.5) / self.n - x)
            if d <= 6 and (best is None or d < best[0]):
                best = (d, idx)
        return best[1] if best else None

    def mouseReleaseEvent(self, e):
        d = getattr(self, "_ck_drag", None)
        if d is not None:
            self._ck_drag = None
            src, to = d
            self.cam_keys = getattr(self, "_ck_keep", self.cam_keys)
            if to != src:
                self.camKeyMoved.emit(src, to)
            self.update()

    def mousePressEvent(self, e):
        if self.n == 0:
            return
        if e.button() == QtCore.Qt.LeftButton:
            ck = self.cam_key_at(e.position().x(), e.position().y())
            if ck is not None and getattr(self, "cam_keys_locked", False):
                self.scrubbed.emit(ck)            # locked keys: a click only goes to the key
                return
            if ck is not None:                    # drag a camera key to another frame
                self._ck_drag = [ck, ck]
                self._ck_keep = list(self.cam_keys)
                self.scrubbed.emit(ck)
                return
        if e.button() == QtCore.Qt.RightButton:
            mk = self.marker_at(e.position().x()) or self.range_at(e.position().x(), e.position().y())
            self.markerMenu.emit(mk[0] if mk else self._index_at(e.position().x()), e.globalPosition().toPoint())
            return
        mk = self.marker_at(e.position().x())
        if mk is not None:
            self.scrubbed.emit(mk[0])         # click on a marker: exactly its frame
            return
        if e.position().y() > 15:
            ni = self.note_at(e.position().x())
            if ni is not None:
                self.scrubbed.emit(ni)        # click on a note: exactly its frame
                return
        self._scrub(e.position().x())

    def mouseDoubleClickEvent(self, e):
        mk = self.marker_at(e.position().x()) or self.range_at(e.position().x(), e.position().y())
        if mk is not None and e.button() == QtCore.Qt.LeftButton:
            self.markerEdit.emit(mk[0])

    def mouseMoveEvent(self, e):
        d = getattr(self, "_ck_drag", None)
        if d is not None and e.buttons() & QtCore.Qt.LeftButton:
            to = self._index_at(e.position().x())
            if to != d[1] and (to == d[0] or to not in self._ck_keep):
                d[1] = to
                self.cam_keys = [to if k == d[0] else k for k in self._ck_keep]
                self.setToolTip(f"Camera key → frame {self.frames[to] if to < len(self.frames) else to + 1}")
                self.update()
            return
        if e.buttons() & QtCore.Qt.LeftButton:
            self._scrub(e.position().x())
            return
        if self.cam_key_at(e.position().x(), e.position().y()) is not None:
            tip = "Camera key – drag it to another frame, right-click for more"
            if tip != self.toolTip():
                self.setToolTip(tip)
            return
        mk = self.marker_at(e.position().x()) or self.range_at(e.position().x(), e.position().y())
        if mk and len(mk) > 5 and mk[5] > 1:
            tip = f"Frames {mk[1]} – {mk[1] + mk[5] - 1}  ({mk[5]} frames)" + (f" – {mk[2]}" if mk[2] else "") + \
                "\nDouble-click to edit, right-click for more (In / Out to this range)"
        else:
            tip = f"Frame {mk[1]}" + (f" – {mk[2]}" if mk[2] else "") + "\nDouble-click to edit, right-click for more" \
                if mk else self._problem_tip(e.position().x())
        ni = self.note_at(e.position().x()) if not mk else None
        if ni is not None:
            fr = self.frames[ni] if ni < len(self.frames) else ni
            body = "\n".join(("✓ " if d else "• ") + txt for txt, d in self.notes[ni])
            tip = f"Notes – frame {fr}\n{body}" + (f"\n\n{tip}" if tip else "")
        if tip != self.toolTip():
            self.setToolTip(tip)

    def _problem_tip(self, x):
        """What a red / orange / magenta mark under the mouse means."""
        if self.n == 0:
            return ""
        m = 8
        tw = max(1, self.width() - 2 * m)
        fr = lambda i: self.frames[i] if 0 <= i < len(self.frames) else i
        for i in self.gaps:                                  # missing frames: the red ticks between frames
            xg = m + tw * (i + 1) / self.n
            if abs(x - xg) <= 5 and i + 1 < len(self.frames):
                a, b = fr(i) + 1, fr(i + 1) - 1
                n = b - a + 1
                return (f"Missing frame {a}" if n == 1 else f"Missing frames {a}–{b}  ({n} frames)") + \
                    f"\nbetween frame {fr(i)} and {fr(i + 1)}"
        i = self._index_at(x)
        parts = []
        if i in self.bad:
            parts.append(f"Frame {fr(i)} cannot be read or is empty")
        if i in self.small:
            parts.append(f"Frame {fr(i)} is much smaller than the others (maybe broken)")
        if i in self.pixel_bad:
            parts.append(f"Frame {fr(i)} has NaN / Inf, negative values or fireflies (NaN / fireflies)")
        return "\n".join(parts)


def _fmt_size(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0


class _ResetHandle(QtWidgets.QSplitterHandle):
    """Splitter bar: double-click or right-click puts the panels back to their default sizes."""

    def mouseDoubleClickEvent(self, e):
        self.splitter().reset.emit()

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.RightButton:
            self.splitter().reset.emit()
            return
        super().mousePressEvent(e)


class ResetSplitter(QtWidgets.QSplitter):
    reset = QtCore.Signal()

    def createHandle(self):
        h = _ResetHandle(self.orientation(), self)
        h.setToolTip("Drag to resize · double-click or right-click: back to the default sizes")
        return h


class InfoPopup(QtWidgets.QFrame):
    """Right-click popup with information about the sequence; closes when clicking elsewhere."""

    def __init__(self, html, plain, actions, parent=None):
        super().__init__(parent, QtCore.Qt.Popup)
        self.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.setStyleSheet("InfoPopup { background:#1f1f22; border:1px solid #555; border-radius:4px; }"
                           "QLabel { color:#ddd; }"
                           "QPushButton { padding:4px 10px; }")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lbl = QtWidgets.QLabel(html)
        lbl.setTextFormat(QtCore.Qt.RichText)
        lbl.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        lay.addWidget(lbl)
        row = QtWidgets.QHBoxLayout()
        for text, fn in actions:
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda checked=False, f=fn: (f(), self.close()))
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.plain = plain

    def show_at(self, pos):
        self.adjustSize()
        scr = QtGui.QGuiApplication.screenAt(pos) or QtGui.QGuiApplication.primaryScreen()
        g = scr.availableGeometry()
        x = min(max(g.left(), pos.x() + 8), g.right() - self.width())
        y = min(max(g.top(), pos.y() + 8), g.bottom() - self.height())
        self.move(x, y)
        self.show()


class Bridge(QtCore.QObject):
    loaded = QtCore.Signal(int)
    loadedB = QtCore.Signal(int)                     # A|B compare: frame of the B sequence loaded
    loadedL = QtCore.Signal(object, int)             # Compose: a frame of a layer loaded (layer key, index)
    fullLayers = QtCore.Signal(object)               # Compose: the layers at full resolution (paused)
    audioReady = QtCore.Signal(object)               # a sound track finished decoding
    modelLoaded = QtCore.Signal(object, str, int)   # model or None, error text, request id
    verified = QtCore.Signal(int, str, int)          # frame index (-1 = done), error, job id


class PivotGridDialog(QtWidgets.QDialog):
    """The 27 points of the bounding box as three 3 × 3 grids (top, middle, bottom layer)."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Pivot on the box")
        self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
        lay = QtWidgets.QVBoxLayout(self)
        self.lb_who = QtWidgets.QLabel()
        self.lb_who.setStyleSheet("color:#aaa;")
        lay.addWidget(self.lb_who)
        row = QtWidgets.QHBoxLayout()
        self.btns = {}
        for su, title in ((1, "Top"), (0, "Middle"), (-1, "Bottom")):
            box = QtWidgets.QGroupBox(title)
            g = QtWidgets.QGridLayout(box)
            g.setSpacing(3)
            g.addWidget(QtWidgets.QLabel("back"), 0, 1, QtCore.Qt.AlignCenter)
            g.addWidget(QtWidgets.QLabel("front"), 4, 1, QtCore.Qt.AlignCenter)
            for r_, sf in enumerate((-1, 0, 1)):            # rows: back (far) … front (near), as seen from the front
                for c_, sx in enumerate((-1, 0, 1)):
                    key = f"box:{sx},{su},{sf}"
                    b = QtWidgets.QToolButton()
                    b.setCheckable(True)
                    b.setFixedSize(26, 26)
                    n_off = (sx != 0) + (su != 0) + (sf != 0)
                    b.setText(("◆", "●", "▪", "■")[n_off] if n_off else "◆")
                    b.setToolTip(model_export.pivot_name(key))
                    b.clicked.connect(lambda _=False, k=key: self._pick(k))
                    g.addWidget(b, r_ + 1, c_)
                    self.btns[key] = b
            row.addWidget(box)
        lay.addLayout(row)
        hint = QtWidgets.QLabel("Seen from the front: left / right across, back at the top, front at the bottom of "
                                "each grid. ■ corners, ▪ edge middles, ● face centres, ◆ the centre.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#999;")
        lay.addWidget(hint)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        bb.rejected.connect(self.close)
        lay.addWidget(bb)

    def _pick(self, key):
        if self.main.viewer.model is None:
            self.close()
            return
        self.main.set_pivot(key)
        self.mark()

    def mark(self):
        grp = self.main._edit_groups()
        who = "the whole model" if grp is None else (grp[0][0] if len(grp) == 1 else f"{len(grp)} selected objects")
        self.lb_who.setText(f"For {who} – click a point (stays open)")
        cur = getattr(self.main, "last_box_pivot", None)
        for k, b in self.btns.items():
            b.setChecked(k == cur)


class ExportModelDialog(QtWidgets.QDialog):
    """Export the model, the selected objects or every object to its own file."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        s = main.settings
        m = main.viewer.model
        self.setWindowTitle("Export 3D model")
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.cb_fmt = QtWidgets.QComboBox()
        for label, ext in model_export.FORMATS:
            self.cb_fmt.addItem(f"{label}   ({ext})", ext)
        self.cb_fmt.setCurrentIndex(max(0, self.cb_fmt.findData(s.value("mexp_fmt", ".fbx"))))
        self.cb_fmt.currentIndexChanged.connect(self._update)
        form.addRow("Format", self.cb_fmt)
        self.cb_what = QtWidgets.QComboBox()
        n_sel = len(main._edit_groups() or [])
        self.cb_what.addItem("Whole model", "all")
        self.cb_what.addItem("Only the objects shown", "visible")
        if n_sel:
            self.cb_what.addItem(f"Selected objects ({n_sel})", "selected")
        self.cb_what.addItem("Every object to its own file" + (" (the selected ones)" if n_sel else
                                                             " (the ones shown)"), "each")
        self.cb_what.setCurrentIndex(max(0, self.cb_what.findData(s.value("mexp_what", "all"))))
        self.cb_what.currentIndexChanged.connect(self._update)
        form.addRow("Export", self.cb_what)
        self.ck_origin = QtWidgets.QCheckBox("Put each object at 0, 0, 0 (its pivot at the origin)")
        self.ck_origin.setToolTip("Every object is moved so its pivot sits at the origin – handy for single assets.\n"
                                  "Off: objects stay where they are in the scene")
        self.ck_origin.setChecked(s.value("mexp_origin", "false") in (True, "true"))
        self.ck_origin.clicked.connect(lambda *_: setattr(self, "_origin_touched", True))
        form.addRow("", self.ck_origin)
        self.cb_fbx_up = QtWidgets.QComboBox()
        for label, data in (("Z up, centimetres – 3ds Max, Unreal", "z_cm"), ("Z up, metres – Blender", "z_m"),
                            ("Y up, centimetres – Maya", "y_cm"), ("Y up, metres – Unity", "y_m")):
            self.cb_fbx_up.addItem(label, data)
        self.cb_fbx_up.setToolTip("The points are converted to these axes and units, so the program reading the FBX\n"
                                  "has nothing to convert: objects come in with 0° rotation and 100 % scale")
        self.cb_fbx_up.setCurrentIndex(max(0, self.cb_fbx_up.findData(s.value("mexp_fbx_axes", "z_cm"))))
        self.lb_fbx_up = QtWidgets.QLabel("FBX for")
        form.addRow(self.lb_fbx_up, self.cb_fbx_up)
        self.ck_fbx_ascii = QtWidgets.QCheckBox("Write FBX as text (ASCII) – rarely needed; Blender can't open it")
        self.ck_fbx_ascii.setToolTip("Off (default): binary FBX, which every program reads.\n"
                                     "On: FBX 7.4 text – readable in a text editor; 3ds Max, Maya and Unreal open it")
        self.ck_fbx_ascii.setChecked(s.value("mexp_fbx_ascii", "false") in (True, "true"))
        self.ck_fbx_ascii.toggled.connect(self._update)
        form.addRow("", self.ck_fbx_ascii)
        self.cb_fbx_up.currentIndexChanged.connect(self._update)   # Blender: the text choice is not shown
        self.cb_pose = None
        if getattr(m, "skeleton", None) is not None:      # an animated model: which pose goes into the file
            self.cb_pose = QtWidgets.QComboBox()
            self.cb_pose.addItem("Rest pose (T-pose) – as the model is rigged", "rest")
            self.cb_pose.addItem("The frame shown now – the pose on the animation bar", "frame")
            self.cb_pose.addItem("Animated – skeleton, skin and animation  (FBX / GLB / glTF)", "animated")
            self.cb_pose.setCurrentIndex(max(0, self.cb_pose.findData(s.value("mexp_pose", "rest"))))
            self.cb_pose.setToolTip("Still meshes in a pose (every format), or animated: the skeleton, the skin\n"
                                    "weights and the takes (FBX / GLB / glTF)")
            self.cb_pose.currentIndexChanged.connect(self._update)
            form.addRow("Pose", self.cb_pose)
            self.cb_takes = QtWidgets.QComboBox()
            ab = main.anim_bar
            rg = ab.range_idx()
            self.cb_takes.addItem(f"All takes, whole  ({len(m.skeleton.anims)})", "all")
            tk = ab.anim().name if ab.anim() is not None else "the take shown"
            self.cb_takes.addItem(f"In – Out of “{tk}”" + (f"  (frames {rg[0] + 1} – {rg[1] + 1})" if rg else
                                                         "  (no In / Out set: the whole take)"), "inout")
            self.cb_takes.setToolTip("All takes from start to end, or only the part between In and Out (Alt+I / Alt+O\n"
                                     "on the animation bar) of the take shown")
            # an In / Out set on the timeline: that is most likely what is wanted
            self.cb_takes.setCurrentIndex(1 if rg else max(0, self.cb_takes.findData(s.value("mexp_takes", "all"))))
            self.lb_takes = QtWidgets.QLabel("Animation")
            form.addRow(self.lb_takes, self.cb_takes)
            self.ck_keep_fr = QtWidgets.QCheckBox("Keep the frame numbers (In – Out starts at its own frame, not at 1)")
            self.ck_keep_fr.setToolTip("Off: the In – Out part starts at frame 1 (Blender) / 0 (Unreal).\n"
                                       "On: it keeps EXR View's frame numbers – frame 61 here is frame 61 in Blender\n"
                                       "(Unreal counts from 0: frame 60). Use the same choice for the camera.")
            self.ck_keep_fr.setChecked(s.value("exp_keep_frames", "false") in (True, "true"))
            form.addRow("", self.ck_keep_fr)
            self.cb_takes.currentIndexChanged.connect(
                lambda *_: self.ck_keep_fr.setEnabled(self.cb_takes.currentData() == "inout"))
            self.ck_keep_fr.setEnabled(self.cb_takes.currentData() == "inout")
        self.ck_shown_tex = None
        shown = self._shown_texture_name()
        if shown:                       # the UV checker or a temporary picture is on the model now
            self.ck_shown_tex = QtWidgets.QCheckBox(f"Use the {shown} shown as the base colour texture")
            self.ck_shown_tex.setToolTip("Every material gets the picture you see in the viewport as its base colour\n"
                                         "(written next to the model, or inside a GLB). Off: the model's own textures")
            self.ck_shown_tex.setChecked(s.value("mexp_shown_tex", "true") in (True, "true"))
            form.addRow("Texture", self.ck_shown_tex)
        row = QtWidgets.QHBoxLayout()
        self.ed_path = QtWidgets.QLineEdit()
        b = QtWidgets.QPushButton("Browse…")
        b.clicked.connect(self._browse)
        row.addWidget(self.ed_path, 1)
        row.addWidget(b)
        form.addRow("Save to", row)
        lay.addLayout(form)
        self.lbl = QtWidgets.QLabel()
        self.lbl.setWordWrap(True)
        self.lbl.setStyleSheet("color:#aaa;")
        lay.addWidget(self.lbl)
        bb = QtWidgets.QDialogButtonBox()
        self.btn_ok = bb.addButton("Export", QtWidgets.QDialogButtonBox.AcceptRole)
        bb.addButton(QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._export)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        folder = s.value("mexp_dir", "") or os.path.dirname(m.path)
        self._stem = os.path.splitext(os.path.basename(m.path))[0]
        self._folder = folder
        self.resize(560, 10)
        self._update()

    def _ext(self):
        return self.cb_fmt.currentData()

    def _shown_texture_name(self):
        """'UV checker' / 'picture "x.png"' when one is on the model in the viewport, else None."""
        r = self.main.viewer.r3d
        if r is None or not r.use_textures:
            return None
        if r.map_name.startswith(view3d.CHECKER_PREFIX):
            return "UV checker"
        pb = getattr(r, "pbr_base_map", None)          # PBR on, with the checker as the base colour
        if pb and pb.startswith(view3d.CHECKER_PREFIX) and r.pbr_on() and not getattr(r, "pbr_maps_off", False):
            return "UV checker"
        pic = r.picture_name()
        return f"picture \"{os.path.basename(pic)}\"" if pic else None

    def _shown_texture_image(self):
        """The image of the UV checker / picture shown, registered with a file name for the export."""
        import model3d
        r = self.main.viewer.r3d
        pic = r.picture_name()
        if pic:
            return model3d._load_image_file(pic)        # keeps its file: copied as it is
        import checker, tempfile
        img = np.ascontiguousarray(checker.image())
        d = os.path.join(tempfile.gettempdir(), "EXRView")
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, "UV_checker.png")
        with open(f, "wb") as fh:
            fh.write(model_export.png_bytes(img))
        model3d.TEXTURE_SOURCES[id(img)] = (f, img.shape)
        return img

    def _what(self):
        return self.cb_what.currentData()

    def _update(self, *_):
        ext, what = self._ext(), self._what()
        each = what == "each"
        p = self.ed_path.text().strip()
        if each:
            self.ed_path.setText(p if p and not os.path.splitext(p)[1] else os.path.join(self._folder, self._stem + "_objects"))
        else:
            base = os.path.splitext(p)[0] if p and os.path.splitext(p)[1] else os.path.join(self._folder, self._stem + "_export")
            self.ed_path.setText(base + ext)
        if each and not self.ck_origin.isChecked() and not getattr(self, "_origin_touched", False):
            self.ck_origin.setChecked(True)
        objs = self._objects()
        notes = [f"{len(objs)} object(s)" + (" – one file each, named after the object" if each else "")]
        if self.cb_pose is not None:
            animated = self.cb_pose.currentData() == "animated"
            self.cb_takes.setVisible(animated)
            self.lb_takes.setVisible(animated)
            self.ck_keep_fr.setVisible(animated)
            if animated and ext not in (".glb", ".gltf", ".fbx"):
                notes.insert(0, "<b style='color:#e6aa3c'>Animated export writes FBX, GLB or glTF – choose one of "
                                "them above</b>")
            elif animated:
                notes.insert(0, "<b>Animated: the skeleton, the skin weights and the animation are written</b> – the "
                                "meshes as rigged; your texture / material changes and the objects chosen go along"
                         + ("; FBX: every frame keyed, one take each (Unreal: one animation per take)"
                            if ext == ".fbx" else ""))
            else:
                notes.insert(0, "<b>Animated model: written as still meshes – the skeleton and the animation are not "
                                "exported</b> (pose: " + ("rest pose" if self.cb_pose.currentData() == "rest" else
                                                         "the frame shown now") + ")")
        if ext == ".obj":
            notes.append("OBJ has no pivots or object positions: the vertices are written where they are; "
                         "one UV set only")
        else:
            notes.append("each object is written at its pivot (its position in the scene)")
        notes.append("textures go along when the model has them (copied next to the file, or packed into "
                     "GLB / USDZ)")
        self.cb_fbx_up.setVisible(ext == ".fbx")
        self.lb_fbx_up.setVisible(ext == ".fbx")
        blender = self.cb_fbx_up.currentData() == "z_m"
        if blender and self.ck_fbx_ascii.isChecked():     # Blender reads only binary FBX
            self.ck_fbx_ascii.blockSignals(True)
            self.ck_fbx_ascii.setChecked(False)
            self.ck_fbx_ascii.blockSignals(False)
        self.ck_fbx_ascii.setVisible(ext == ".fbx" and not blender)
        if ext == ".fbx":
            notes.append(("FBX as text (7.4 ASCII) – 3ds Max, Maya and Unreal read it, <b>Blender does not</b>"
                          if self.ck_fbx_ascii.isChecked() else
                          "FBX 7.4 binary – Blender, 3ds Max, Maya, Unreal and Unity read it")
                         + "; converted to the axes and units chosen above")
        mpu = self.main._effective_units()[0]
        if ext in (".glb", ".gltf"):
            notes.append("glTF is always Y-up in metres – converted" + ("" if mpu else " (units not known: 1 unit = 1 m)"))
        if getattr(self.main.viewer.model, "edited", False) and getattr(self.main.viewer.model, "skeleton", None) is None:
            notes.append("with your pivot / move changes")      # (animated models cannot be changed so)
        turned = [n for n in getattr(self.main, "pivot_turned", set()) if any(o.name == n for o in objs)]
        if turned:
            if ext in (".fbx", ".glb", ".gltf"):
                notes.append("<span style='color:#e6aa3c'>turned pivots (" + ", ".join(sorted(turned)[:4])
                             + (" …" if len(turned) > 4 else "") + ") are written as the objects' rotation. "
                             "<b>Unreal:</b> on import turn off <i>Transform Vertex to Absolute</i> to keep it – "
                             "otherwise Unreal bakes the rotation into the vertices.</span>")
            else:
                notes.append("<span style='color:#e6aa3c'>turned pivots: this format keeps no rotation – the "
                             "objects are written as they look, without their own axes</span>")
        self.lbl.setText("• " + "<br>• ".join(notes))
        self.btn_ok.setEnabled(bool(objs) and not (self.cb_pose is not None and self.cb_pose.currentData() == "animated"
                                                   and ext not in (".glb", ".gltf", ".fbx")))

    def _objects(self):
        main = self.main
        m = main.viewer.model
        hid = main.viewer.r3d.hidden
        what = self._what()
        sel = main._edit_groups()
        out = []
        for n, ix, _t in main.objects_panel.groups or [(me.name, [k], 0) for k, me in enumerate(m.meshes)]:
            if what == "visible" and all(i in hid for i in ix):
                continue
            if what == "selected" and not (sel and any(n == g[0] for g in sel)):
                continue
            if what == "each" and (sel and not any(n == g[0] for g in sel) or (not sel and all(i in hid for i in ix))):
                continue
            out.append(model_export.Obj(n, [m.meshes[i] for i in ix]))
        if not main.objects_panel.groups:
            out = [model_export.Obj(m.meshes[0].name if m.meshes else "model", list(m.meshes))] if what != "selected" else []
        return out

    def _browse(self):
        if self._what() == "each":
            p = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder for the object files", self._folder)
            if p:
                self.ed_path.setText(p)
        else:
            ext = self._ext()
            p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export 3D model", self.ed_path.text(),
                                                         f"{ext[1:].upper()} (*{ext})")
            if p:
                if not p.lower().endswith(ext):
                    p += ext
                self.ed_path.setText(p)
        self._folder = os.path.dirname(self.ed_path.text()) if self._what() != "each" else self.ed_path.text()

    def _export(self):
        main = self.main
        s = main.settings
        ext, what = self._ext(), self._what()
        path = self.ed_path.text().strip()
        objs = self._objects()
        if not path or not objs:
            return
        s.setValue("mexp_fmt", ext)
        if self.cb_pose is not None:
            s.setValue("mexp_pose", self.cb_pose.currentData())
            s.setValue("mexp_takes", self.cb_takes.currentData())
            s.setValue("exp_keep_frames", "true" if self.ck_keep_fr.isChecked() else "false")
        s.setValue("mexp_what", what)
        if self.ck_shown_tex is not None:
            s.setValue("mexp_shown_tex", self.ck_shown_tex.isChecked())
        s.setValue("mexp_origin", self.ck_origin.isChecked())
        s.setValue("mexp_fbx_axes", self.cb_fbx_up.currentData())
        s.setValue("mexp_fbx_ascii", self.ck_fbx_ascii.isChecked())
        model_export.FBX_BINARY = not self.ck_fbx_ascii.isChecked()
        s.setValue("mexp_dir", os.path.dirname(path) if what != "each" else os.path.dirname(path.rstrip("/\\")))
        pivots = {}
        for n, ix, _t in main.objects_panel.groups:
            pivots[n] = main._obj_pivot(n, ix)
        rotations = {n: np.array(main.obj_frames[n]) for n in getattr(main, "pivot_turned", set())
                     if n in main.obj_frames}
        z_up, mpu = main.viewer.r3d.z_up, main._effective_units()[0]
        targets = []
        if what == "each":
            os.makedirs(path, exist_ok=True)
            used = set()
            for o in objs:
                nm = model_export.safe_name(o.name)
                b, k = nm, 1
                while nm.lower() in used:
                    nm, k = f"{b}_{k}", k + 1
                used.add(nm.lower())
                targets.append((os.path.join(path, nm + ext), [o]))
        else:
            targets.append((path, objs))
        exist = [p for p, _o in targets if os.path.exists(p)]
        if exist and QtWidgets.QMessageBox.question(
                self, "Export 3D model", f"{len(exist)} file(s) already exist, e.g.\n{exist[0]}\n\nReplace them?") \
                != QtWidgets.QMessageBox.Yes:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            if self.ck_shown_tex is not None and self.ck_shown_tex.isChecked():
                model_export.BASE_OVERRIDE = self._shown_texture_image()
            for p, ob in targets:
                os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
                import anim3d
                import contextlib
                frame = self.cb_pose is not None and self.cb_pose.currentData() == "frame"
                obs_ = [ob] if not isinstance(ob, list) else ob
                sk_ = main.viewer.model.skeleton
                ids_ = {id(me) for o_ in obs_ for me in getattr(o_, "meshes", [])}
                any_anim = sk_ is not None and any(id(main.viewer.model.meshes[i]) in ids_ for i in sk_.skins
                                                    if i < len(main.viewer.model.meshes))
                if self.cb_pose is not None and self.cb_pose.currentData() == "animated" and any_anim:
                    import gltf_anim
                    takes = None
                    ab = main.anim_bar
                    if self.cb_takes.currentData() == "inout" and ab.anim() is not None:
                        lo, hi = ab.play_bounds()
                        takes = [(ab.cb_take.currentIndex(), lo, hi)]
                    keep_t = bool(takes) and self.ck_keep_fr.isChecked()
                    obl = [ob] if not isinstance(ob, list) else ob
                    if p.lower().endswith(".fbx"):
                        import fbx_anim
                        fbx_anim.write(p, main.viewer.model, obl, z_up, mpu,
                                       fbx_z_up=self.cb_fbx_up.currentData().startswith("z"),
                                       fbx_metres=self.cb_fbx_up.currentData().endswith("_m"), takes=takes,
                                       binary=model_export.FBX_BINARY, keep_time=keep_t)
                    else:
                        gltf_anim.write(p, main.viewer.model, obl, z_up, mpu,
                                        binary=p.lower().endswith(".glb"), takes=takes, keep_time=keep_t)
                    continue
                with (contextlib.nullcontext() if frame else anim3d.at_rest(main.viewer.model)):
                    model_export.export(p, main.viewer.model, ob, z_up, mpu, at_origin=self.ck_origin.isChecked(),
                                    pivots=pivots, fbx_z_up=self.cb_fbx_up.currentData().startswith("z"),
                                    fbx_metres=self.cb_fbx_up.currentData().endswith("_m"), rotations=rotations)
        except Exception as e:
            model_export.BASE_OVERRIDE = None
            model_export.FBX_BINARY = True
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, "Export 3D model", f"Could not export:\n{e}")
            return
        model_export.BASE_OVERRIDE = None
        model_export.FBX_BINARY = True
        QtWidgets.QApplication.restoreOverrideCursor()
        main.mark_exported()
        main.statusBar().showMessage(f"Exported {len(targets)} file(s): {targets[0][0]}" +
                                     (" …" if len(targets) > 1 else ""), 8000)
        self.accept()


LOCK_SEL_COLOUR = (255, 165, 60)      # orange: cannot be selected
LOCK_MOVE_COLOUR = (255, 80, 80)      # red: cannot be moved
_LOCK_ICONS = {}


def lock_icon(colour, locked):
    """A small padlock: closed and coloured when locked, open and faint when not."""
    key = (colour, locked)
    if key in _LOCK_ICONS:
        return _LOCK_ICONS[key]
    pm = QtGui.QPixmap(32, 32)
    pm.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    c = QtGui.QColor(*colour) if locked else QtGui.QColor(150, 150, 155, 90)
    pen = QtGui.QPen(c, 3.2)
    p.setPen(pen)
    p.setBrush(QtCore.Qt.NoBrush)
    if locked:
        p.drawArc(QtCore.QRectF(9, 4, 14, 16), 0, 180 * 16)
        p.drawLine(QtCore.QPointF(9, 12), QtCore.QPointF(9, 15))
        p.drawLine(QtCore.QPointF(23, 12), QtCore.QPointF(23, 15))
    else:                                         # open: the shackle lifted to one side
        p.drawArc(QtCore.QRectF(15, 1, 14, 16), 0, 180 * 16)
        p.drawLine(QtCore.QPointF(29, 9), QtCore.QPointF(29, 13))
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(c)
    p.drawRoundedRect(QtCore.QRectF(5, 15, 22, 15), 3, 3)
    p.end()
    ic = QtGui.QIcon(pm)
    _LOCK_ICONS[key] = ic
    return ic


class _ObjTree(QtWidgets.QTreeWidget):
    """The objects tree: a click on empty space clears the selection (also in the 3D view);
    a click in the lock columns toggles that lock without selecting."""
    emptyClicked = QtCore.Signal()
    lockClicked = QtCore.Signal(object, int)

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        it = self.itemAt(pos)
        if it is None:
            self.clearSelection()
            self.emptyClicked.emit()
        else:
            col = self.columnAt(pos.x())
            if col in (1, 2) and e.button() == QtCore.Qt.LeftButton:
                self.lockClicked.emit(it, col)
                return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.columnAt(e.position().toPoint().x()) in (1, 2):
            return
        super().mouseDoubleClickEvent(e)


def _short_n(n):
    """1 234 -> 1.2k, 1 234 567 -> 1.23M (the Outliner's size column)."""
    n = int(n)
    if n >= 1_000_000:
        return f"{n / 1e6:.2f}M"
    if n >= 10_000:
        return f"{n / 1e3:.0f}k"
    if n >= 1_000:
        return f"{n / 1e3:.1f}k"
    return str(n)


def _translate4(off):
    P = np.identity(4)
    P[:3, 3] = off
    return P


class ObjectsPanel(QtWidgets.QWidget):
    """The objects of a 3D model in a tree (the Outliner): a tick shows / hides an object, a click selects
    it; its LOD levels are shown under it as children – a click on one shows that level."""

    ROLE = QtCore.Qt.UserRole

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.groups = []            # (name, [mesh indices], triangles)
        self.parents = []           # top rows: (label, [group indices]) – a file's LOD objects share one row
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.ed = QtWidgets.QLineEdit()
        self.ed.setPlaceholderText("Filter by name…")
        self.ed.setClearButtonEnabled(True)
        self.ed.textChanged.connect(self._filter)
        lay.addWidget(self.ed)
        self.lst = _ObjTree()
        self.lst.setColumnCount(4)
        # the header row: one box for all ticks and one for each kind of lock; column 3 (shown second): sizes
        self.lst.setHeaderLabels(["All objects", "", "", "Faces"])
        self.lst.setHeaderHidden(False)
        self.lst.setIconSize(QtCore.QSize(16, 16))
        hd = self.lst.header()
        hd.setStretchLastSection(False)
        hd.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for c in (1, 2):
            hd.setSectionResizeMode(c, QtWidgets.QHeaderView.Fixed)
            hd.resizeSection(c, 24)
        hd.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        hd.moveSection(3, 1)                              # sizes right after the name, the locks at the end
        hd.setSectionsClickable(True)
        hd.setHighlightSections(False)
        hd.sectionClicked.connect(self._header_clicked)
        hi = self.lst.headerItem()
        hi.setToolTip(0, "Tick: show every object; untick: hide every object")
        hi.setToolTip(1, "Lock every object against selecting (orange) – or unlock them all")
        hi.setToolTip(2, "Lock every object against moving (red) – or unlock them all")
        hi.setToolTip(3, "Faces of each object: quads (Retopo) or triangles – the tooltip has the vertices too")
        self.lst.lockClicked.connect(self._lock_clicked)
        self.lst.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.lst.setMinimumSize(200, 160)
        self.lst.setIndentation(16)
        self.lst.itemChanged.connect(self._changed)
        self.lst.itemDoubleClicked.connect(self._only)
        self.lst.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.lst.customContextMenuRequested.connect(self._row_menu)
        self.lst.itemClicked.connect(self._clicked)
        self.lst.emptyClicked.connect(lambda: self.main.select_objects(set(), None))
        lay.addWidget(self.lst, 1)
        # sizes of the selection (or of all shown objects), folded away with the arrow
        self.bt_det = QtWidgets.QToolButton()
        self.bt_det.setCheckable(True)
        self.bt_det.setAutoRaise(True)
        self.bt_det.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.bt_det.setChecked(main.settings.value("outl_details", "true") in (True, "true"))
        self.lb_det = QtWidgets.QLabel()
        self.lb_det.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.lb_det.setStyleSheet("color:#bbb; padding-left: 18px;")

        def det_toggled(on):
            main.settings.setValue("outl_details", bool(on))
            self.update_details()
        self.bt_det.toggled.connect(det_toggled)
        lay.addWidget(self.bt_det)
        lay.addWidget(self.lb_det)
        row = QtWidgets.QHBoxLayout()
        for txt, tip, fn in (("Show all", "Show every object (Alt+H)", lambda: self._set_all(True)),
                             ("Hide all", "Hide every object", lambda: self._set_all(False)),
                             ("Invert", "Show the hidden ones, hide the shown ones", self._invert),
                             ("Fit", "Frame the objects that are shown", self._fit)):
            b = QtWidgets.QPushButton(txt)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        row2 = QtWidgets.QHBoxLayout()
        for txt, tip, fn in (("Hide selected", "Hide the selected objects (H)", lambda: self.main.hide_selected()),
                             ("Hide unselected", "Hide all but the selected objects (Shift+H)",
                              lambda: self.main.hide_unselected())):
            b = QtWidgets.QPushButton(txt)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row2.addWidget(b)
        lay.addLayout(row2)
        row3 = QtWidgets.QHBoxLayout()
        for txt, tip, fn in (("Unlock all", "Take every lock off (selecting and moving)", self._unlock_all),
                             ("Lock selected", "Lock the selected objects against moving (red lock)",
                              lambda: self._lock_selected("move"))):
            b = QtWidgets.QPushButton(txt)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row3.addWidget(b)
        lay.addLayout(row3)
        hint = QtWidgets.QLabel("Click an object to select it (also in the 3D view), click empty space to "
                                "select none; double-click to show only that one. Under an object: its LODs – "
                                "click one to see it.  H / Shift+H / Alt+H: hide selected / unselected / show all.  "
                                "<span style='color:#ffa53c'>Orange lock</span>: cannot be selected (clicks go "
                                "through it); <span style='color:#ff5050'>red lock</span>: cannot be moved "
                                "(gizmo, Ctrl+B, Move to 0,0,0).")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#999;")
        lay.addWidget(hint)

    # ---- model
    def load(self, model):
        by = {}
        for k, me in enumerate(model.meshes):
            name = (me.name or "").strip() or f"Mesh {k + 1}"
            by.setdefault(name, []).append(k)
        self.groups = [(n, ix, sum(len(model.meshes[i].indices) // 3 for i in ix)) for n, ix in by.items()]
        self.main.viewer.r3d.box_groups = [list(ix) for _n, ix, _t in self.groups]
        self.refresh()
        self.main.act_objects.setVisible(True)

    def _make_parents(self):
        """One row per object – the LOD objects of a file (Name_LOD0, Name_LOD1 …) under one Name row."""
        st = getattr(self.main, "lod_state", None)
        if st and st["mode"] == "file":
            import re
            rows, where = [], {}
            for gi, (n, _ix, _t) in enumerate(self.groups):
                base = re.sub(r"_LOD\d+$", "", n, flags=re.IGNORECASE)
                if base not in where:
                    where[base] = len(rows)
                    rows.append((base, []))
                rows[where[base]][1].append(gi)
            return rows
        return [(n, [gi]) for gi, (n, _ix, _t) in enumerate(self.groups)]

    def _meshes_of(self, prow):
        out = []
        for gi in self.parents[prow][1]:
            out += self.groups[gi][1]
        return out

    def update_details(self):
        """The Details box: vertices, triangles and quads of the selected objects, else of all shown ones."""
        on = self.bt_det.isChecked()
        self.bt_det.setArrowType(QtCore.Qt.DownArrow if on else QtCore.Qt.RightArrow)
        m = self.main.viewer.model
        sel = set(getattr(self.main, "sel_meshes", set()) or set())
        if m is None:
            self.bt_det.setText("Details")
            self.lb_det.setVisible(False)
            return
        hid = self.main.viewer.r3d.hidden
        ix = sorted(sel) if sel else [i for i in range(len(m.meshes)) if i not in hid]
        ms = [m.meshes[i] for i in ix if i < len(m.meshes)]
        nv = sum(len(me.positions) for me in ms)
        import retopo
        cq = [retopo.counts(me) for me in ms]
        nq, nt = sum(c[0] for c in cq), sum(c[1] for c in cq)
        nmat = len({me.material for me in ms})
        who = (self.main.sel_name or f"{len(ix)} selected") if sel else "Shown objects"
        self.bt_det.setText(f"Details – {who}")
        f = lambda n: f"{n:,}".replace(",", " ")
        rows = [("Objects", f(len({me.name for me in ms}))), ("Vertices", f(nv))]
        if nq:
            rows.append(("Quads", f"{f(nq)}  ({f(2 * nq)} triangles)"))
        if nt or not nq:
            rows.append(("Triangles", f(nt)))
        rows.append(("Materials", f(nmat)))
        self.lb_det.setText("<table>" + "".join(f"<tr><td>{a}&nbsp;&nbsp;</td><td align='right'>{b}</td></tr>"
                                                for a, b in rows) + "</table>")
        self.lb_det.setVisible(on)

    def refresh(self):
        r3 = self.main.viewer.r3d
        hid = r3.hidden
        st = getattr(self.main, "lod_state", None)
        self.parents = self._make_parents()
        self.lst.blockSignals(True)
        self.lst.clear()
        for pr, (label, gis) in enumerate(self.parents):
            ix = self._meshes_of(pr)
            it = QtWidgets.QTreeWidgetItem([label])
            it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable)
            it.setData(0, self.ROLE, ("obj", pr))
            if st and st["mode"] == "file":
                shown = [i for i in ix if i not in hid]
                it.setCheckState(0, QtCore.Qt.Checked if shown else QtCore.Qt.Unchecked)
            else:
                it.setCheckState(0, QtCore.Qt.Unchecked if all(i in hid for i in ix) else QtCore.Qt.Checked)
            tris = sum(self.groups[g][2] for g in gis)
            mm = self.main.viewer.model
            meshes_ = [mm.meshes[i] for i in ix if i < len(mm.meshes)] if mm is not None else []
            nv = sum(len(me.positions) for me in meshes_)
            import retopo
            cq = [retopo.counts(me) for me in meshes_]
            nq, nt = sum(c[0] for c in cq), sum(c[1] for c in cq)
            parts_ = ([f"{_short_n(nq)} quads"] if nq else []) + ([f"{_short_n(nt)} tris"] if nt or not nq else [])
            it.setText(3, " + ".join(parts_))
            it.setForeground(3, QtGui.QColor(150, 152, 158))
            it.setTextAlignment(3, QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            tip = (f"{label}\n{nv:,} vertices\n" + (f"{nq:,} quads ({2 * nq:,} triangles)\n" if nq else "")
                   + (f"{nt:,} triangles" if nt or not nq else "")).replace(",", " ").rstrip()
            it.setToolTip(0, tip)
            it.setToolTip(3, tip)
            ls, lm = self._row_locked(pr, "sel"), self._row_locked(pr, "move")
            it.setIcon(1, lock_icon(LOCK_SEL_COLOUR, ls))
            it.setIcon(2, lock_icon(LOCK_MOVE_COLOUR, lm))
            it.setToolTip(1, "Locked: cannot be selected – click to unlock" if ls else
                          "Click to lock against selecting (clicks in the view go through it)")
            it.setToolTip(2, "Locked: cannot be moved – click to unlock" if lm else
                          "Click to lock against moving (gizmo, Ctrl+B, Move to 0,0,0)")
            if ls:
                it.setForeground(0, QtGui.QColor(150, 150, 155))
            self.lst.addTopLevelItem(it)
            if st:
                for k in range(len(st["tris"])):
                    if st["mode"] == "file":
                        n_k = sum(len(self.main.viewer.model.meshes[i].indices) // 3
                                  for g in gis for i in self.groups[g][1] if i in st["groups"][k])
                    else:
                        lv = st["levels"][k]
                        n_k = sum(len(lv[i].indices) // 3 for g in gis for i in self.groups[g][1] if i < len(lv))
                    ch = QtWidgets.QTreeWidgetItem([f"LOD{k}    {n_k:,} triangles".replace(",", " ")])
                    ch.setData(0, self.ROLE, ("lod", k))
                    ch.setToolTip(0, f"Show LOD{k} (all objects)")
                    if k == st["shown"]:
                        f = ch.font(0)
                        f.setBold(True)
                        ch.setFont(0, f)
                        ch.setText(0, "● " + ch.text(0))
                    else:
                        ch.setForeground(0, QtGui.QColor(160, 160, 165))
                    it.addChild(ch)
                it.setExpanded(len(self.parents) <= 12)
        cs = getattr(self.main, "coll_state", None)
        if cs and cs["shapes"]:
            top = QtWidgets.QTreeWidgetItem([f"Collision – {cs['label']}  ({len(cs['shapes'])})"])
            top.setFlags(top.flags() | QtCore.Qt.ItemIsUserCheckable)
            top.setData(0, self.ROLE, ("coll", -1))
            top.setCheckState(0, QtCore.Qt.Checked if cs["show"] else QtCore.Qt.Unchecked)
            top.setForeground(0, QtGui.QColor(110, 230, 125))
            top.setToolTip(0, "Show / hide the collision in the view.\nUntick a shape below to leave it out "
                              "of the view and of the exported FBX.")
            self.lst.addTopLevelItem(top)
            for k, nm in enumerate(cs["names"]):
                ch = QtWidgets.QTreeWidgetItem([f"{nm}    {len(cs['shapes'][k].P)} points"])
                ch.setFlags(ch.flags() | QtCore.Qt.ItemIsUserCheckable)
                ch.setData(0, self.ROLE, ("collpart", k))
                ch.setCheckState(0, QtCore.Qt.Checked if cs["on"][k] else QtCore.Qt.Unchecked)
                top.addChild(ch)
            top.setExpanded(len(cs["names"]) <= 8)
        self.lst.blockSignals(False)
        self._filter(self.ed.text())
        self._update_button()
        self.show_selection(getattr(self.main, "sel_meshes", set()))
        self.update_details()

    # ---- locks (by object name; a file's LOD objects share the row's lock)
    def _row_names(self, prow):
        return [self.groups[gi][0] for gi in self.parents[prow][1]]

    def _row_locked(self, prow, kind):
        s = self.main.lock_sel if kind == "sel" else self.main.lock_move
        return all(n in s for n in self._row_names(prow))

    def _lock_clicked(self, item, col):
        d = item.data(0, self.ROLE)
        if not d or d[0] != "obj" or not (0 <= d[1] < len(self.parents)):
            return
        kind = "sel" if col == 1 else "move"
        rows = [d[1]]
        if item.isSelected():                  # a click on a selected row: all the selected rows
            rows = [r for r in range(min(self.lst.topLevelItemCount(), len(self.parents)))
                    if self.lst.topLevelItem(r).isSelected()] or rows
        on = not self._row_locked(d[1], kind)
        names = [n for r in rows for n in self._row_names(r)]
        self.main.set_locks(names, kind, on)

    def _unlock_all(self):
        self.main.lock_sel.clear()
        self.main.lock_move.clear()
        self.main.locks_changed()

    def _lock_selected(self, kind):
        names = self.names_of(self.main.sel_meshes)
        if not names:
            self.main.statusBar().showMessage("Nothing selected – click an object first", 4000)
            return
        self.main.set_locks(names, kind, True)

    def _filter(self, txt):
        txt = txt.lower().strip()
        for r in range(self.lst.topLevelItemCount()):
            it = self.lst.topLevelItem(r)
            it.setHidden(bool(txt) and txt not in it.text(0).lower())

    def _apply(self):
        st = getattr(self.main, "lod_state", None)
        hid = set()
        for r in range(min(self.lst.topLevelItemCount(), len(self.parents))):
            it = self.lst.topLevelItem(r)
            ix = self._meshes_of(r)
            if it.checkState(0) != QtCore.Qt.Checked:
                hid.update(ix)
            elif st and st["mode"] == "file":                 # shown: only the level that is shown
                hid.update(i for i in ix if i not in st["groups"][st["shown"]])
        self.main.viewer.r3d.hidden = hid
        self.main.viewer.r3d._grid_dirty = True
        self.main.viewer.update()
        self._update_button()

    @staticmethod
    def _box_icon(state):
        """A check box picture (on / off / some) for the header row."""
        key = ("box", state.value if hasattr(state, "value") else int(state))
        if key in _LOCK_ICONS:
            return _LOCK_ICONS[key]
        pm = QtGui.QPixmap(16, 16)
        pm.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(pm)
        opt = QtWidgets.QStyleOptionButton()
        opt.rect = QtCore.QRect(0, 0, 16, 16)
        opt.state = QtWidgets.QStyle.State_Enabled | {QtCore.Qt.Checked: QtWidgets.QStyle.State_On,
                                                      QtCore.Qt.Unchecked: QtWidgets.QStyle.State_Off,
                                                      QtCore.Qt.PartiallyChecked: QtWidgets.QStyle.State_NoChange}[state]
        QtWidgets.QApplication.style().drawPrimitive(QtWidgets.QStyle.PE_IndicatorCheckBox, opt, p)
        p.end()
        ic = QtGui.QIcon(pm)
        _LOCK_ICONS[key] = ic
        return ic

    def _all_names(self):
        return [g[0] for g in self.groups]

    def _update_header(self):
        hi = self.lst.headerItem()
        rows = self._visible_rows()
        if rows:
            ticks = [self.lst.topLevelItem(r).checkState(0) == QtCore.Qt.Checked for r in rows]
            st = QtCore.Qt.Checked if all(ticks) else QtCore.Qt.Unchecked if not any(ticks) else \
                QtCore.Qt.PartiallyChecked
        else:
            st = QtCore.Qt.Unchecked
        hi.setIcon(0, self._box_icon(st))
        names = self._all_names()
        for col, kind, colour in ((1, "sel", LOCK_SEL_COLOUR), (2, "move", LOCK_MOVE_COLOUR)):
            s = self.main.lock_sel if kind == "sel" else self.main.lock_move
            hi.setIcon(col, lock_icon(colour, bool(names) and all(n in s for n in names)))

    def _header_clicked(self, col):
        if not self.parents or col not in (0, 1, 2):
            return
        if col == 0:
            rows = self._visible_rows()
            all_on = rows and all(self.lst.topLevelItem(r).checkState(0) == QtCore.Qt.Checked for r in rows)
            self._set_all(not all_on)
            return
        kind = "sel" if col == 1 else "move"
        names = self._all_names()
        s = self.main.lock_sel if kind == "sel" else self.main.lock_move
        self.main.set_locks(names, kind, not all(n in s for n in names))

    def _update_button(self):
        self._update_header()
        n = len(self.parents) or len(self.groups)
        hid = self.main.viewer.r3d.hidden
        shown = sum(1 for r in range(len(self.parents)) if not all(i in hid for i in self._meshes_of(r)))
        self.main.btn_objects.setText(f"Outliner ({shown}/{n})" if shown < n else "Outliner")
        self.main.viewer.r3d.hidden_note = (f"{n - shown} OF {n} OBJECTS HIDDEN  –  Alt+H shows all"
                                            if shown < n else "")

    def _changed(self, item, _col=0):
        d = item.data(0, self.ROLE)
        if not d:
            return
        if d[0] == "obj":
            self._apply()
        elif d[0] == "coll":
            self.main.show_collision(item.checkState(0) == QtCore.Qt.Checked)
        elif d[0] == "collpart":
            self.main.collision_part_on(d[1], item.checkState(0) == QtCore.Qt.Checked)

    def _visible_rows(self):
        return [r for r in range(min(self.lst.topLevelItemCount(), len(self.parents)))
                if not self.lst.topLevelItem(r).isHidden()]

    def _set_all(self, on):
        self.lst.blockSignals(True)
        for r in self._visible_rows():               # with a filter: only the objects listed
            self.lst.topLevelItem(r).setCheckState(0, QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)
        self.lst.blockSignals(False)
        self._apply()

    def _invert(self):
        self.lst.blockSignals(True)
        for r in self._visible_rows():
            it = self.lst.topLevelItem(r)
            it.setCheckState(0, QtCore.Qt.Unchecked if it.checkState(0) == QtCore.Qt.Checked else QtCore.Qt.Checked)
        self.lst.blockSignals(False)
        self._apply()

    def _row_menu(self, pos):
        it = self.lst.itemAt(pos)
        d = it.data(0, self.ROLE) if it is not None else None
        if not d or d[0] != "obj":
            return
        mn = QtWidgets.QMenu(self)
        mn.addAction("Rename…\tF2").triggered.connect(lambda: self.rename_row(it))
        mn.addAction("Show only this one\tDouble-click").triggered.connect(lambda: self._only(it))
        mn.exec(self.lst.viewport().mapToGlobal(pos))

    def rename_row(self, item):
        """F2 / right-click ▸ Rename…: a new name for an object (all its meshes) – one Undo step."""
        d = item.data(0, self.ROLE) if item is not None else None
        if not d or d[0] != "obj" or not (0 <= d[1] < len(self.parents)):
            return
        names = self._row_names(d[1])
        if len(names) != 1:
            self.main.statusBar().showMessage("Objects with LODs keep their names (…_LOD0, _LOD1 …)", 4000)
            return
        old = names[0]
        new, ok = QtWidgets.QInputDialog.getText(self, "Rename", "New name:", text=old)
        new = (new or "").strip()
        if not ok or not new or new == old:
            return
        self.main.rename_object(old, new)

    def _only(self, item, _col=0):
        d = item.data(0, self.ROLE)
        if not d or d[0] != "obj":
            return
        self.lst.blockSignals(True)
        for r in range(min(self.lst.topLevelItemCount(), len(self.parents))):
            it = self.lst.topLevelItem(r)
            it.setCheckState(0, QtCore.Qt.Checked if it is item else QtCore.Qt.Unchecked)
        self.lst.blockSignals(False)
        self._apply()

    def _clicked(self, item, _col=0):
        d = item.data(0, self.ROLE)
        if not d:
            return
        if d[0] == "lod":
            self.main.show_lod_level(d[1])
            return
        if d[0] in ("coll", "collpart"):
            return
        r = d[1]
        if 0 <= r < len(self.parents) and self._row_locked(r, "sel"):
            self.lst.blockSignals(True)
            item.setSelected(False)
            self.lst.blockSignals(False)
            self.main.statusBar().showMessage(f"{self.parents[r][0]} is locked against selecting – click its "
                                              "orange lock to unlock", 4000)
            return
        if 0 <= r < len(self.parents):
            st = getattr(self.main, "lod_state", None)
            mods = QtWidgets.QApplication.keyboardModifiers()
            rows = [r]
            if mods & (QtCore.Qt.ShiftModifier | QtCore.Qt.ControlModifier):
                # Shift / Ctrl: every object row the list has selected (a range, or added one by one)
                rows = []
                for it in self.lst.selectedItems():
                    dd = it.data(0, self.ROLE)
                    if dd and dd[0] == "obj" and 0 <= dd[1] < len(self.parents) and \
                            not self._row_locked(dd[1], "sel"):
                        rows.append(dd[1])
                if not rows:
                    self.main.select_objects(set())
                    return
            ix = []
            for rr in rows:
                ix += self._meshes_of(rr)
            if st and st["mode"] == "file":
                ix = [i for i in ix if i in st["groups"][st["shown"]]]
            name = self.parents[rows[0]][0] if len(rows) == 1 else f"{len(rows)} objects"
            self.main.select_objects(set(ix), name)

    def group_of(self, mesh_index):
        for n, ix, _t in self.groups:
            if mesh_index in ix:
                return n, ix
        return None

    def names_of(self, meshes):
        return [n for n, ix, _t in self.groups if set(ix) <= set(meshes)]

    def show_selection(self, meshes):
        self.lst.blockSignals(True)
        self.lst.clearSelection()
        for r in range(min(self.lst.topLevelItemCount(), len(self.parents))):
            ix = self._meshes_of(r)
            if ix and (set(ix) <= meshes or (meshes and set(meshes) <= set(ix))):
                self.lst.topLevelItem(r).setSelected(True)
        self.lst.blockSignals(False)

    def _fit(self):
        self.main.viewer.r3d.fit()
        self.main.viewer.update()

    def hidden_names(self):
        hid = self.main.viewer.r3d.hidden
        return [n for n, ix, _t in self.groups if all(i in hid for i in ix)]

    def set_hidden_names(self, names):
        names = set(names)
        hid = set()
        for n, ix, _t in self.groups:
            if n in names:
                hid.update(ix)
        self.main.viewer.r3d.hidden = hid
        self.main.viewer.r3d._grid_dirty = True
        self.refresh()
        self.main.viewer.update()


class OutlinerPanel(QtWidgets.QWidget):
    """Left side panel in 3D (like the Outliner of 3D programs): the objects, and the LOD levels."""

    def __init__(self, main, objects):
        super().__init__()
        self.main = main
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        head = QtWidgets.QHBoxLayout()
        t = QtWidgets.QLabel("<b>Outliner</b>")
        head.addWidget(t)
        head.addStretch(1)
        x = QtWidgets.QToolButton()
        x.setText("✕")
        x.setAutoRaise(True)
        x.setToolTip("Hide the Outliner (O)")
        x.clicked.connect(lambda: main.toggle_outliner(False))
        head.addWidget(x)
        lay.addLayout(head)
        box = QtWidgets.QGroupBox("Objects")
        bl = QtWidgets.QVBoxLayout(box)
        bl.setContentsMargins(2, 4, 2, 2)
        bl.addWidget(objects)
        lay.addWidget(box, 1)
        self.lod_box = QtWidgets.QGroupBox("LODs")
        ll = QtWidgets.QVBoxLayout(self.lod_box)
        ll.setContentsMargins(6, 4, 6, 6)
        self.lod_btns = QtWidgets.QHBoxLayout()
        self.lod_btns.setSpacing(3)
        ll.addLayout(self.lod_btns)
        self.lod_info = QtWidgets.QLabel()
        self.lod_info.setWordWrap(True)
        self.lod_info.setStyleSheet("color:#999;")
        ll.addWidget(self.lod_info)
        b = QtWidgets.QPushButton("LODs and collision…  (Ctrl+Shift+L)")
        b.setToolTip("Make LODs, change their triangle shares and export them")
        b.clicked.connect(main.show_lods)
        self.lod_button = b
        ll.addWidget(b)
        lay.addWidget(self.lod_box)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.idClicked.connect(lambda k: main.show_lod_level(k))
        self.refresh_lods()

    def refresh_lods(self):
        while self.lod_btns.count():
            w = self.lod_btns.takeAt(0).widget()
            if w is not None:
                self._group.removeButton(w)
                w.deleteLater()
        st = getattr(self.main, "lod_state", None)
        if not st:
            self.lod_button.setText("LODs and collision…  (Ctrl+Shift+L)")
            if getattr(self.main.viewer.model, "skeleton", None) is not None:
                self.lod_button.setText("Collision…  (Ctrl+Shift+L)")
                self.lod_info.setText("Animated model: no LODs here – Unreal makes skeletal-mesh LODs itself. "
                                      "The button below makes collision.")
                return
            self.lod_info.setText("No LODs yet. Make them with the button below – or open an FBX with LODs "
                                  "(…_LODs.fbx, objects named …_LOD0, _LOD1 …).")
            return
        for k, tris in enumerate(st["tris"]):
            b = QtWidgets.QToolButton()
            b.setText(f"LOD{k}")
            b.setCheckable(True)
            b.setChecked(k == st["shown"])
            b.setToolTip(f"Show LOD{k}: {tris:,} triangles".replace(",", " "))
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            self._group.addButton(b, k)
            self.lod_btns.addWidget(b)
        k = st["shown"]
        src = "from the file" if st["mode"] == "file" else "made here – export them in LODs…"
        self.lod_info.setText(f"Showing LOD{k}: {st['tris'][k]:,} triangles ({src})".replace(",", " "))


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QtCore.QSettings("ExrView", "ExrView")
        checker.load(self.settings)
        try:
            import textures
            textures.load_search_dirs(self.settings)        # folders shown before: searched for missing maps
        except Exception:                                   # noqa: BLE001
            pass
        model3d.MAX_TEXTURE = int(self.settings.value("max_texture", 4096))
        model3d.LOAD_ANIMATION = self.settings.value("anim_open", "animated") != "still"
        meshcheck.CACHE_LIMIT = int(self.settings.value("check_cache_mb", 1024)) * 1024 ** 2
        self.setWindowTitle(f"{APP_NAME} {VERSION}")
        self.resize(1400, 860)
        self.seq = None
        self._seq_sessions = []
        self.in_idx = None         # In / Out: play only this part of the sequence (indices)
        self.out_idx = None
        self.freeze_a = None       # (index, FrameData): the picture of A held on one frame
        self.freeze_b = None       # (index in B, FrameData)
        self.packing = None            # channel layout shown (packing.BUILTIN entry) or None
        self.packing_auto = False      # True when chosen automatically from the file name
        self.health = self._empty_health()
        self.verify_job = None
        self.layers = []
        self.layer_name = None
        self.cur = 0
        self.playing = 0          # 0 stopped, 1 forward, -1 backward
        self.shown_index = -1
        self.play_times = collections.deque(maxlen=30)
        self.ocio = color.OcioManager()

        total = core.total_ram_bytes()
        self.total_ram_gb = total / 1024 ** 3
        ram_gb = float(self.settings.value("ram_gb", round(self.total_ram_gb * 0.5)))
        cpu = os.cpu_count() or 4
        workers = int(self.settings.value("workers", max(2, min(8, cpu // 2))))

        self.bridge = Bridge()
        self.bridge.loaded.connect(self.on_loaded)
        self.bridge.modelLoaded.connect(self.on_model_loaded)
        self.bridge.verified.connect(self.on_verified)
        self.model_req = 0
        self.cache = core.FrameCache(self.bridge.loaded.emit, workers=workers,
                                     budget_bytes=ram_gb * 1024 ** 3,
                                     proxy=int(self.settings.value("proxy", 1)))

        self.viewer = Viewer()
        self.overlays = overlays.Overlays(self.settings)
        self.viewer.overlays = self.overlays
        self.viewer.pixelHover.connect(self.on_hover)
        self.viewer.zoomChanged.connect(self.on_zoom)
        self.viewer.fileDropped.connect(self._on_drop)
        self.viewer.scrubStart.connect(self.on_view_scrub_start)
        self.viewer.scrubMove.connect(self.on_view_scrub_move)
        self.viewer.infoRequested.connect(self.show_info)
        self.viewer.modelClicked.connect(self._model_clicked)
        self.viewer.dpi_source = self._current_dpi
        self._apply_3d_settings()
        self.sel_meshes, self.sel_name = set(), ""
        self.lock_sel, self.lock_move = set(), set()     # object names locked against selecting / moving
        self.pivot_turned = set()                         # objects whose pivot axes were turned (exported)
        self.pixel_issues, self.pixel_seq = {}, None      # Find NaN / fireflies: {frame index: result}
        self.burn_preview = None                          # burn-in drawn over the picture (from Export)
        self._load_burn_preview()
        self.model_frame = np.identity(3)                 # the whole model's pivot axes (several objects)
        self.obj_pivots, self.model_pivot, self.edit_undo = {}, np.zeros(3), []
        self.show_pivots = self.settings.value("show_pivots", "true") in (True, "true")
        self.obj_frames = {}
        st = self.settings
        b = lambda k, d: st.value(k, d) in (True, "true")
        self.gizmo_local = b("gizmo_local", "false")
        self.snap_grid, self.snap_angle, self.snap_scale = b("snap_grid", "false"), b("snap_angle", "true"), \
            b("snap_scale", "false")
        self.snap_vertex = b("snap_vertex", "false")
        self.angle_step = int(st.value("angle_step", 15))
        self.scale_step = int(st.value("scale_step", 10))
        self.gizmo = gizmo.Gizmo(self)
        self.viewer.gizmo = self.gizmo
        self.viewer.r3d.overlay_cb = self.gizmo.paint
        self.viewer.r3d.length_text = self._length_text
        self.bridge.loadedB.connect(self.on_loaded_b)
        self.bridge.loadedL.connect(self._on_loaded_layer)
        self.bridge.fullLayers.connect(self._on_full_layers)
        self.viewer.compFailed.connect(self._on_comp_failed)
        self.viewer.glReady.connect(self._on_gl_ready)
        self.viewer.compNote.connect(lambda t: self.statusBar().showMessage(t, 8000) if t else None)
        self._full_layers = {}                            # layer key -> (frame index, full-resolution FrameData)
        self._full_layers_want = None
        self.layer_caches = {}                            # Compose on the GPU: layer key -> its FrameCache
        self.seq_b = None          # A|B compare: second sequence and its own RAM cache
        self.grade = gradelib.Grade()
        self.grade.from_json(self.settings.value("grade", ""))
        self.grade_changed(save=False)
        self.viewer.show_labels = self.settings.value("cmp_labels", True) in (True, "true")
        self.viewer.labels_bottom = self.settings.value("cmp_names_bottom", False) in (True, "true")
        self.cache_b = None
        self.b_index = {}          # frame number -> index in seq_b
        self.b_by_number = False   # B follows A by frame number (else by position)
        self.health_b = None
        self.shown_b = -1
        self.scrub_origin = 0
        self.timeline = Timeline()
        self.timeline.scrubbed.connect(self.on_scrub)
        self.timeline.markerMenu.connect(self.timeline_menu)
        self.timeline.markerEdit.connect(lambda i: self.edit_marker_at(i))
        self.markers = []          # [{"frame", "name", "colour"}] of the open sequence (kept in session files)
        try:
            self.meta_fields = [str(x) for x in json.loads(self.settings.value("meta_fields", "[]") or "[]")]
        except ValueError:
            self.meta_fields = []      # metadata fields shown over the picture
        self.shapes = []           # drawn rectangles / ellipses / arrows / texts (beside the sequence, with notes)
        import annotate
        self.ann = annotate.Controller(self)
        import pbr
        pbr.load_settings(self.viewer.r3d.pbr, self.settings)
        self.notes3d = []          # notes on the 3D model [{"kind": object / point / frame, …}] (beside the model)
        self._note_pick = None     # a note waiting for its point (the next click on the model)
        self.notes = []            # notes on frames [{"frame", "text", "author", "time", "done"}] (beside the sequence)
        self.settings.remove("markers_map")        # markers were remembered per sequence in 1.29
        try:
            self.timeline.marker_show.update(json.loads(self.settings.value("marker_show", "{}") or "{}"))
        except Exception:
            pass

        self._build_toolbars(ram_gb, workers)
        self._build_toolbar_b()
        self._build_transport()

        central = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # the view can be split: 3D model | UV map | model check (side panels only in 3D)
        self.split = ResetSplitter(QtCore.Qt.Horizontal)
        self.split.reset.connect(self._split_sizes)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(5)
        self.lod_state = None
        self.coll_state = None
        self.outliner = OutlinerPanel(self, self.objects_panel)
        self.outliner.hide()
        self.split.addWidget(self.outliner)
        self.split.addWidget(self.viewer)
        self.check_bar, self.uv_panel = meshcheck.make_widgets(self)
        self.split.addWidget(self.uv_panel)
        self.split.addWidget(self.check_bar)
        self.uv_panel.hide()
        self.check_bar.hide()
        self.split.setStretchFactor(1, 1)
        lay.addWidget(self.split, 1)
        import anim3d
        self.anim_bar = anim3d.make_bar(self)              # play animated 3D models (shown only for them)
        import camanim
        self.cam_bar = camanim.make_bar(self)              # camera keys (View ▸ Camera animation, Ctrl+K)
        lay.addWidget(self.cam_bar)
        lay.addWidget(self.anim_bar)
        lay.addWidget(self.transport)
        self.setCentralWidget(central)

        # Status line: one container (pixel readout on the left, info on the right).
        # The info text is fitted to the real width in refresh_ui(), so nothing is cut.
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self.status_box = QtWidgets.QWidget()
        hb = QtWidgets.QHBoxLayout(self.status_box)
        hb.setContentsMargins(4, 0, 12, 0)
        hb.setSpacing(16)
        self.status_px = QtWidgets.QLabel("")
        self.status_px.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.status_px.setMinimumWidth(0)
        self.status_info = QtWidgets.QLabel("")
        self.status_info.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.status_info.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.status_info.setMinimumWidth(0)
        self.banner = QtWidgets.QPushButton("")
        self.banner.setCursor(QtCore.Qt.PointingHandCursor)
        self.banner.setFocusPolicy(QtCore.Qt.NoFocus)
        self.banner.setToolTip("Problems in this sequence – click for the list and to check every frame")
        self.banner.clicked.connect(self.show_health)
        self.banner.hide()
        hb.addWidget(self.banner, 0)
        self.btn_sessions = QtWidgets.QToolButton()
        self.btn_sessions.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.btn_sessions.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_sessions.setStyleSheet("QToolButton { color:#bfe3ff; background:#1f3f5f; border-radius:3px; "
                                        "padding:1px 8px; } QToolButton::menu-indicator { image:none; }")
        self.btn_sessions.setToolTip("Session files saved for this sequence – click to open one")
        self.sessions_menu = QtWidgets.QMenu(self)
        self.sessions_menu.aboutToShow.connect(lambda: self._fill_sessions_menu(self.sessions_menu))
        self.btn_sessions.setMenu(self.sessions_menu)
        self.btn_sessions.hide()
        sb.addPermanentWidget(self.btn_sessions, 0)      # stays visible while messages are shown
        import worktime
        self.worktime = worktime.Tracker(self)           # work time per sequence / model, carried on next time
        self.lbl_worktime = worktime.TimeLabel(self, self.worktime)
        sb.addPermanentWidget(self.lbl_worktime, 0)
        self.btn_perf = QtWidgets.QToolButton()
        self.btn_perf.setText("📊")
        self.btn_perf.setCheckable(True)
        self.btn_perf.setAutoRaise(True)
        self.btn_perf.setToolTip("Performance panel: RAM, CPU, GPU, disk – show / hide: Ctrl+Shift+U\nPurge memory: Ctrl+Alt+/")
        self.btn_perf.toggled.connect(self.toggle_perf)
        sb.addPermanentWidget(self.btn_perf, 0)
        if self.settings.value("perf_on", "false") in (True, "true"):
            QtCore.QTimer.singleShot(0, lambda: self.toggle_perf(True))
        hb.addWidget(self.status_px, 2)
        hb.addWidget(self.status_info, 3)
        sb.addWidget(self.status_box, 1)

        self._look_timer = QtCore.QTimer(self)
        self._look_timer.setSingleShot(True)
        self._look_timer.timeout.connect(self._look_save)
        self.audio = audio.make_player(self)     # sound: video's own track or an attached file
        self.track = None
        self.sound_on = self.settings.value("sound_on", "true") in (True, "true")
        self.audio.set_volume(float(self.settings.value("volume", 0.8)))
        self._audio_done = False
        self.bridge.audioReady.connect(self._on_audio_ready)
        self.play_timer = QtCore.QTimer(self)
        self.play_timer.setTimerType(QtCore.Qt.PreciseTimer)
        self.play_timer.timeout.connect(self.on_tick)
        self.ui_timer = QtCore.QTimer(self)
        self.ui_timer.timeout.connect(self.refresh_ui)
        self.ui_timer.start(120)

        self._shortcuts()
        self.grade_changed(save=False)       # button text for a grade kept from last time
        self._fix_focus()
        self.setAcceptDrops(True)
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self.viewer.checker = self.act_checker.isChecked()
        self.viewer.pano = self.act_pano.isChecked()
        self.apply_view_settings()

    # ---------- UI building ----------
    def _build_toolbars(self, ram_gb, workers):
        tb = self.addToolBar("Main")
        self.tb_main = tb
        tb.setMovable(False)
        tb.setIconSize(QtCore.QSize(16, 16))
        self.btn_open = QtWidgets.QToolButton()
        self.btn_open.setText("Open…")
        self.btn_open.setToolTip("Open a sequence (Ctrl+O). The arrow shows recently opened sequences.\n"
                                 "You can also drag a file or folder into the window.")
        self.btn_open.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self.btn_open.clicked.connect(self.open_dialog)
        self.recent_menu = QtWidgets.QMenu(self)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.btn_open.setMenu(self.recent_menu)
        tb.addWidget(self.btn_open)
        a = tb.addAction("Export…")
        self.act_export_main = a
        self.EXPORT_TIP_2D = ("Save the current frame, a range, the whole sequence or the folder as PNG, JPEG, TIFF,\n"
                              "EXR, TGA, DPX or BMP – as seen on screen or with raw values (Ctrl+E)")
        self.EXPORT_TIP_3D = ("Export the model: FBX, OBJ, GLB / glTF, USD / USDA / USDZ – the whole model, the objects\n"
                              "shown, the selected objects or every object to its own file (Ctrl+E)")
        a.setToolTip(self.EXPORT_TIP_2D)
        a.setCheckable(True)                               # coloured while its window is open
        a.triggered.connect(lambda *_: self._lit("export", self._do_export))
        b = QtWidgets.QToolButton()
        b.setText("Print")
        b.setToolTip("Print the current frame as it looks on screen, on an A4 page (Ctrl+P);\n"
                     "the arrow: Print or save as an A4 PDF page")
        b.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        b.setCheckable(True)
        self.btn_print = b
        b.clicked.connect(lambda *_: self._lit("print", lambda: exporter.print_view(self)))
        m_pr = QtWidgets.QMenu(b)
        m_pr.addAction("Print…\tCtrl+P").triggered.connect(lambda: self._lit("print", lambda: exporter.print_view(self)))
        m_pr.addAction("PDF…").triggered.connect(lambda: self._lit("print", lambda: exporter.print_view(self, to_pdf=True)))
        m_pr.addSeparator()
        m_pr.addAction("Contact sheet…\tCtrl+Shift+K").triggered.connect(self.show_contact_sheet)
        b.setMenu(m_pr)
        tb.addWidget(b)
        a = tb.addAction("Rename…")
        a.setToolTip("Rename the frames of this sequence (or this file): new name, find / replace,\n"
                     "separator, case and frame numbers – with a preview and Undo (F2)")
        a.setCheckable(True)
        self.act_rename = a
        a.triggered.connect(lambda *_: self._lit("rename", lambda: rename.run_rename(self)))
        self.btn_maps = QtWidgets.QToolButton()
        self.btn_maps.setText("Maps")
        self.btn_maps.setCheckable(True)                   # coloured while a packed-maps layout is used
        self.btn_maps.setToolTip("Channel-packed texture maps (ORM, ARM, RMA, MRA, Unity Mask Map ...):\n"
                                 "show the channels with their map names, extract them or pack maps together")
        self.btn_maps.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.maps_menu = QtWidgets.QMenu(self)
        self.maps_menu.aboutToShow.connect(self._fill_maps_menu)
        self.btn_maps.setMenu(self.maps_menu)
        self._maps_action = tb.addWidget(self.btn_maps)
        a = tb.addAction("Tile…")
        a.setToolTip("Tileable texture (Ctrl+T): see the picture – or a model texture in 3D – repeated 2×2 / 3×3,\n"
                     "offset it by half and make it seamless; saves a new file")
        a.setCheckable(True)                               # coloured while its window is open
        a.triggered.connect(self.show_tile_dialog)
        self.act_tile = a
        self.btn_cmp = QtWidgets.QToolButton()
        self.btn_cmp.setText("Compare")
        self.btn_cmp.setToolTip("A|B compare: open a second sequence (B) and compare it with the current one (A)\n"
                                "Wipe, side by side, difference, or flip between A and B (Q).\n"
                                "Tip: drop a file with Ctrl held to open it as B.")
        self.btn_cmp.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.btn_cmp.setCheckable(True)                    # coloured while B is open (compare on)
        self.cmp_menu = QtWidgets.QMenu(self)
        self.cmp_menu.setToolTipsVisible(True)
        self.cmp_menu.aboutToShow.connect(self._fill_compare_menu)
        self.btn_cmp.setMenu(self.cmp_menu)
        tb.addWidget(self.btn_cmp)
        a = tb.addAction("Compose")
        a.setToolTip("Compose layers: put sequences, videos or pictures over the open one (the base) – Normal, Add,\n"
                     "Multiply, Screen, opacity, frame offset – in linear light; Export writes the composed frames.\n"
                     "Also the colour: Look (over everything – the old Grade, Ctrl+G) and the base's own Colour.\n"
                     "Coloured while layers or colour are on. Saved as .exrlayers")
        a.setCheckable(True)
        a.triggered.connect(lambda *_: self.show_layers())
        self.act_layers = a
        tb.addSeparator()

        tb.addWidget(QtWidgets.QLabel(" View "))
        self.cb_mode = QtWidgets.QComboBox()
        self.cb_mode.addItems(VIEW_MODES)
        self.cb_mode.setToolTip("How linear EXR data is shown on screen")
        self.cb_mode.setCurrentIndex(int(self.settings.value("mode", 1)))
        self.cb_mode.currentIndexChanged.connect(self.apply_view_settings)
        tb.addWidget(self.cb_mode)

        self.cb_in = QtWidgets.QComboBox()
        self.cb_in.setToolTip("OCIO: colour space of the files (Unreal Engine renders are usually Linear Rec.709 (sRGB))")
        self.cb_disp = QtWidgets.QComboBox()
        self.cb_disp.setToolTip("OCIO: display")
        self.cb_view = QtWidgets.QComboBox()
        self.cb_view.setToolTip("OCIO: view transform")
        self.lbl_in = QtWidgets.QLabel(" In ")
        self.lbl_out = QtWidgets.QLabel(" → ")
        self.act_in_lbl = tb.addWidget(self.lbl_in)
        self.act_in = tb.addWidget(self.cb_in)
        self.act_out_lbl = tb.addWidget(self.lbl_out)
        self.act_disp = tb.addWidget(self.cb_disp)
        self.act_view = tb.addWidget(self.cb_view)
        self.btn_cfg = QtWidgets.QToolButton()
        self.btn_cfg.setText("Config…")
        self.btn_cfg.setToolTip("Load your own OCIO config (.ocio). Otherwise the built-in ACES studio config is used.")
        self.btn_cfg.clicked.connect(self.choose_ocio_config)
        self.act_cfg = tb.addWidget(self.btn_cfg)
        self._fill_ocio()
        for cb in (self.cb_in, self.cb_view):
            cb.currentIndexChanged.connect(self.rebuild_lut)
        self.cb_disp.currentIndexChanged.connect(self._disp_changed)
        tb.addSeparator()

        b = QtWidgets.QPushButton("Exposure")
        b.setFlat(True)
        b.setCheckable(True)                               # coloured while the exposure is not 0
        b.setToolTip("Click to reset exposure to 0 (coloured while it is changed)")
        b.clicked.connect(lambda: self.sl_exp.setValue(0))
        b.clicked.connect(lambda *_: QtCore.QTimer.singleShot(0, self._sync_view_buttons))
        self.btn_exp_word = b
        b.setFixedWidth(b.fontMetrics().horizontalAdvance(b.text()) + 18)
        tb.addWidget(b)
        self.sl_exp = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl_exp.setRange(-100, 100)
        self.sl_exp.setFixedWidth(140)
        self.sl_exp.setToolTip("Exposure in stops (click the number to reset to 0)")
        self.sl_exp.valueChanged.connect(self.apply_view_settings)
        tb.addWidget(self.sl_exp)
        self.lbl_exp = QtWidgets.QPushButton("+0.0")
        self.lbl_exp.setFlat(True)
        self.lbl_exp.setFixedWidth(46)
        self.lbl_exp.setToolTip("Click to reset exposure to 0")
        self.lbl_exp.clicked.connect(lambda: self.sl_exp.setValue(0))
        tb.addWidget(self.lbl_exp)

        b = QtWidgets.QPushButton("Gamma")
        b.setFlat(True)
        b.setCheckable(True)                               # coloured while the gamma is not 1.00
        b.setToolTip("Click to reset gamma to 1.00 (coloured while it is changed)")
        b.clicked.connect(lambda: self.sp_gamma.setValue(1.0))
        b.clicked.connect(lambda *_: QtCore.QTimer.singleShot(0, self._sync_view_buttons))
        self.btn_gamma_word = b
        b.setFixedWidth(b.fontMetrics().horizontalAdvance(b.text()) + 18)
        tb.addWidget(b)
        self.sp_gamma = QtWidgets.QDoubleSpinBox()
        self.sp_gamma.setRange(0.1, 5.0)
        self.sp_gamma.setSingleStep(0.1)
        self.sp_gamma.setValue(1.0)
        self.sp_gamma.setToolTip("Extra gamma applied after the view transform (1.0 = no change)")
        self.sp_gamma.valueChanged.connect(self.apply_view_settings)
        tb.addWidget(self.sp_gamma)
        # Grade is no longer its own button: it lives in Compose as the Look (the action stays for Ctrl+G & co.)
        self.act_grade = QtGui.QAction("Grade", self)
        self.act_grade.setToolTip("Colour adjust: temperature, tint, contrast, saturation, lift / gamma / gain\n"
                                  "(view, export, print; LUT and CDL). A click switches it off / on (Ctrl+G);\n"
                                  "the arrow: its settings. Nothing set yet: a click opens the settings.")
        self.act_grade.triggered.connect(lambda *_: self.grade_clicked())
        self.grade_menu = QtWidgets.QMenu(self)
        self.grade_menu.addAction("Grade settings…").triggered.connect(self.show_grade)
        self.grade_menu.addAction("Switch off / on\tCtrl+G").triggered.connect(self.toggle_grade)
        self.act_sepia = self.grade_menu.addAction("Sepia")
        self.act_sepia.setCheckable(True)
        self.act_sepia.setToolTip("Quick sepia: brown-toned black and white (the amount: Sepia in Grade settings)")
        self.act_sepia.triggered.connect(self.toggle_sepia)
        self.grade_menu.aboutToShow.connect(
            lambda: self.act_sepia.setChecked(self.grade.on and self.grade.sepia > 0))
        self.grade_menu.setToolTipsVisible(True)
        self.grade_menu.addSeparator()
        self.grade_menu.addAction("Reset (no colour adjust)…").triggered.connect(
            lambda: self.grade.is_identity() or QtWidgets.QMessageBox.question(
                self, "Grade", "Reset the colour adjust (all sliders, CDL and LUT)?") != QtWidgets.QMessageBox.Yes
            or self.reset_grade())
        self.act_grade.setMenu(self.grade_menu)
        w_ = tb.widgetForAction(self.act_grade)
        if isinstance(w_, QtWidgets.QToolButton):
            w_.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self.act_pixel = tb.addAction("NaN / fireflies")
        self.act_pixel.setCheckable(True)
        self.act_pixel.setToolTip("Find frames with NaN / Inf, negative values or fireflies (single far-too-bright\n"
                                  "pixels): a list, magenta marks on the timeline and dots in the picture (Ctrl+Shift+N)")
        self.act_pixel.triggered.connect(self.show_pixel_check)
        self.act_flicker = tb.addAction("Flicker")
        self.act_flicker.setCheckable(True)
        self.act_flicker.setToolTip("Brightness graph: the average brightness of every frame, with jumps (red) and\n"
                                    "flicker frames (orange) marked; click in the graph to go there (Ctrl+Shift+G)")
        self.act_flicker.triggered.connect(self.show_flicker)
        self.act_scopes = tb.addAction("Scopes")
        self.act_scopes.setCheckable(True)
        self.act_scopes.setToolTip("Histogram, waveform, RGB parade and vectorscope of the frame as shown on screen\n"
                                   "(Ctrl+Shift+S); they follow the frame, exposure, view and grade")
        self.act_scopes.triggered.connect(self.show_scopes)
        self.act_notes = tb.addAction("Notes")
        self.act_notes.setCheckable(True)
        self.act_notes.setToolTip("Notes on frames (Alt+N): coloured while they are shown – yellow marks under the\n"
                                  "timeline and a yellow note in the picture. A click hides / shows them.\n"
                                  "The arrow: the Notes window (N writes a note for the frame on screen).\n"
                                  "Kept in a small file beside the sequence, so colleagues see them too.")
        self.act_notes.triggered.connect(lambda *_: self.toggle_notes_shown())
        self.notes_menu = QtWidgets.QMenu(self)
        self.notes_menu.addAction("Notes window…").triggered.connect(lambda: self.show_notes(focus_text=False, keep=True))
        self.notes_menu.addAction("Add note at this frame…\tN").triggered.connect(lambda: self.show_notes(focus_text=True))
        self.notes_menu.addSeparator()
        self.notes_menu.addAction("Previous note\tAlt+Shift+←").triggered.connect(lambda: self.jump_note(-1))
        self.notes_menu.addAction("Next note\tAlt+Shift+→").triggered.connect(lambda: self.jump_note(1))
        self.notes_menu.addSeparator()
        self.notes_menu.addAction("Hide notes\tAlt+N").triggered.connect(lambda: self.set_notes_shown(False))
        self.act_notes.setMenu(self.notes_menu)
        w_ = tb.widgetForAction(self.act_notes)
        if isinstance(w_, QtWidgets.QToolButton):
            w_.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self.act_meta = tb.addAction("Metadata")
        self.act_meta.setCheckable(True)
        self.act_meta.setToolTip("Metadata – everything written in the file's header (Unreal camera, sequence, render\n"
                                 "time …). Coloured while chosen fields are shown over the picture: a click hides /\n"
                                 "shows them (Alt+M). The arrow: the Metadata window (Ctrl+Shift+M) – search, compare\n"
                                 "all frames, tick fields to show.")
        self.act_meta.triggered.connect(lambda *_: self.toggle_meta_overlay())
        self.meta_menu = QtWidgets.QMenu(self)
        self.meta_menu.addAction("Metadata window…\tCtrl+Shift+M").triggered.connect(lambda: self.show_metadata(keep=True))
        self.meta_menu.addAction("Hide fields over the picture\tAlt+M").triggered.connect(
            lambda: self.set_meta_overlay(False))
        self.meta_menu.addAction("Clear the chosen fields").triggered.connect(lambda: self.set_meta_fields([]))
        self.act_meta.setMenu(self.meta_menu)
        self.act_draw = None
        w_ = tb.widgetForAction(self.act_meta)
        if isinstance(w_, QtWidgets.QToolButton):
            w_.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self.act_draw = tb.addAction("Draw")
        self.act_draw.setCheckable(True)
        self.act_draw.setToolTip("Draw rectangles, ellipses, arrows and texts on the picture to show where a problem\n"
                                 "is. Coloured while shapes are shown: a click hides / shows them (Alt+D); with no\n"
                                 "shapes yet it opens the Draw tools. The arrow: Draw tools (Shift+D), delete.\n"
                                 "Kept beside the sequence with the notes, so colleagues see them too.")
        self.act_draw.triggered.connect(lambda *_: self.draw_clicked())
        self.draw_menu = QtWidgets.QMenu(self)
        self.draw_menu.addAction("Draw tools…\tShift+D").triggered.connect(self.show_draw)
        self.draw_menu.addAction("Hide shapes\tAlt+D").triggered.connect(lambda: self.set_shapes_shown(False))
        self.draw_menu.addSeparator()
        self.draw_menu.addAction("Delete the shapes on this frame…").triggered.connect(
            lambda: self._delete_all_shapes(frame_only=True))
        self.draw_menu.addAction("Delete all shapes…").triggered.connect(lambda: self._delete_all_shapes())
        self.act_draw.setMenu(self.draw_menu)
        w_ = tb.widgetForAction(self.act_draw)
        if isinstance(w_, QtWidgets.QToolButton):
            w_.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self.act_grade.triggered.connect(lambda *_: QtCore.QTimer.singleShot(0, self._sync_grade_button))

        tb2 = QtWidgets.QToolBar("View")
        tb2.setMovable(False)
        self.addToolBarBreak()
        self.addToolBar(tb2)
        self.tb_view = tb2
        self._build_toolbar_3d()
        self._apply_grid_colour()
        tip = ("EXR layers (AOVs) – the render passes stored inside one multilayer EXR file:\n"
               "beauty, diffuse, specular, depth, normals, cryptomatte …\n"
               "Pick which one is shown (PageUp / PageDown).\n\n"
               "These are not compositing layers: EXR View shows and checks renders,\n"
               "the compositing stays in After Effects / Nuke.\n"
               "Greyed out when the file has only one layer (e.g. PNG, JPEG or a plain EXR).")
        lb_layer = QtWidgets.QLabel(" EXR layer ")
        lb_layer.setToolTip(tip)
        tb2.addWidget(lb_layer)
        self.cb_layer = QtWidgets.QComboBox()
        self.cb_layer.setMinimumWidth(150)
        self.cb_layer.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.cb_layer.setToolTip(tip)
        self.cb_layer.setEnabled(False)
        self.cb_layer.currentIndexChanged.connect(self.on_layer)
        tb2.addWidget(self.cb_layer)
        tb2.addSeparator()
        tb2.addWidget(QtWidgets.QLabel(" Channel "))
        self.chan_group = QtGui.QActionGroup(self)
        for i, name in enumerate(CHANNELS):
            act = tb2.addAction(name)
            act.setCheckable(True)
            act.setData(i)
            act.setToolTip({"L": "Luminance", "A": "Alpha channel", "RGB": "All colour channels"}.get(name, f"Channel {name}"))
            self.chan_group.addAction(act)
            if i == 0:
                act.setChecked(True)
        self.chan_group.triggered.connect(lambda a: self.set_channel(a.data()))
        self.act_checker = tb2.addAction("Checker")
        self.act_checker.setCheckable(True)
        self.act_checker.setToolTip("Show alpha as real transparency over a checkerboard (T)")
        self.act_checker.setChecked(self.settings.value("checker", "false") in (True, "true"))
        self.act_checker.toggled.connect(self.set_checker)
        self.checker_menu = QtWidgets.QMenu(self)
        self.checker_menu.aboutToShow.connect(self._fill_checker_menu)
        self.act_checker.setMenu(self.checker_menu)
        w = tb2.widgetForAction(self.act_checker)
        if isinstance(w, QtWidgets.QToolButton):
            w.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)   # click: on/off, arrow: style
        self.act_checker.setToolTip("Show alpha as real transparency over a checkerboard (T)\n"
                                    "The arrow chooses the checker strength, size or a solid colour")
        self._apply_checker_style()
        self.act_overlays = tb2.addAction("Overlays")
        self.act_overlays.setCheckable(True)
        self.act_overlays.setChecked(bool(self.overlays.s["on"]))
        self.act_overlays.setToolTip("Centre cross, grid, thirds, safe areas, aspect masks … (Ctrl+')\n"
                                     "The arrow: choose overlays, rulers (Ctrl+R) and guides (Ctrl+;)")
        self.act_overlays.toggled.connect(lambda on: (self.overlays.set(on=bool(on)), self.overlays_changed()))
        if getattr(self, "overlay_menu", None) is None:   # (the 3D bar may have made it already)
            self.overlay_menu = QtWidgets.QMenu(self)
            self.overlay_menu.aboutToShow.connect(self._fill_overlay_menu)
        self.act_overlays.setMenu(self.overlay_menu)
        w = tb2.widgetForAction(self.act_overlays)
        if isinstance(w, QtWidgets.QToolButton):
            w.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self._add_crop_action(tb2)
        # Guides: coloured while guides are shown; a click hides / shows them; the arrow: rulers and guides
        self.act_guides = tb2.addAction("Guides")
        self.act_guides.setCheckable(True)
        self.act_guides.setToolTip("Guides (Ctrl+;): coloured while guides are shown – a click hides / shows them.\n"
                                   "No guides yet: a click shows the rulers – drag from a ruler to make one.\n"
                                   "The arrow: rulers (Ctrl+R), lock (Ctrl+L), colour, new guide, clear")
        self.act_guides.triggered.connect(self._guides_clicked)
        self.guides_menu = QtWidgets.QMenu(self)
        self.guides_menu.aboutToShow.connect(self._fill_guides_menu)
        self.act_guides.setMenu(self.guides_menu)
        w = tb2.widgetForAction(self.act_guides)
        if isinstance(w, QtWidgets.QToolButton):
            w.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        # Burn-in: coloured while the burn-in preview is drawn over the picture; a click turns it off / on
        self.act_burn = tb2.addAction("Burn-in")
        self.act_burn.setCheckable(True)
        self.act_burn.setToolTip("Burn-in (Ctrl+Shift+B): text on the frames – frame number, timecode, file name, your text.\n"
                                 "Click: shows / hides it. The arrow next to it: its settings (shown over the picture at once).\n"
                                 "While coloured, Export writes it on the frames.")
        self.act_burn.triggered.connect(self.burn_clicked)
        self.burn_menu = QtWidgets.QMenu(self)
        self.burn_menu.addAction("Burn-in settings…").triggered.connect(lambda: self.show_burn_panel())
        self.burn_menu.addAction("Hide burn-in").triggered.connect(lambda: self.set_burn(False))
        self.act_burn.setMenu(self.burn_menu)
        w = tb2.widgetForAction(self.act_burn)
        if isinstance(w, QtWidgets.QToolButton):
            w.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self._guides_timer = QtCore.QTimer(self)          # guides come and go in many ways: follow them
        self._guides_timer.timeout.connect(self._sync_guides_button)
        self._guides_timer.start(250)
        tb2.addSeparator()

        tb2.addWidget(QtWidgets.QLabel(" Stereo "))
        self.cb_eye = QtWidgets.QComboBox()
        self.cb_eye.addItems([n for n, _ in EYES])
        self.cb_eye.setToolTip("360 stereo: show the whole frame or only one eye (Top/Bottom or Left/Right layouts)")
        self.cb_eye.setCurrentIndex(int(self.settings.value("eye", 0)))
        self.cb_eye.currentIndexChanged.connect(self.apply_view_settings)
        self.cb_eye.currentIndexChanged.connect(lambda _=None: self._mark_combo(self.cb_eye))
        self._mark_combo(self.cb_eye)
        tb2.addWidget(self.cb_eye)
        self.act_pano = tb2.addAction("360°")
        self.act_pano.setCheckable(True)
        self.act_pano.setToolTip("360 view: look around inside the equirectangular frame (P)\n"
                                 "Middle-drag or Alt+left-drag: look around · wheel: field of view ·\n"
                                 "double-click or F: reset view · left-drag still scrubs frames")
        self.act_pano.setChecked(self.settings.value("pano", "false") in (True, "true"))
        self.act_pano.toggled.connect(self.set_pano)
        tb2.addSeparator()

        tb2.addWidget(QtWidgets.QLabel(" Proxy "))
        self.cb_proxy = QtWidgets.QComboBox()
        self.cb_proxy.addItems(["Full", "1/2", "1/4", "1/8"])
        self.cb_proxy.setToolTip("Keep downscaled frames in RAM: 1/2 = 4x less RAM, 1/4 = 16x less, 1/8 = 64x less.\n"
                                 "Useful for long 8K sequences (1/8 of 8K is about 1K).")
        self.cb_proxy.setCurrentIndex({1: 0, 2: 1, 4: 2, 8: 3}.get(self.cache.proxy, 0))
        self.cb_proxy.currentIndexChanged.connect(self.on_proxy)
        tb2.addWidget(self.cb_proxy)
        self.ck_full_paused = QtWidgets.QCheckBox("Full when paused")
        self.ck_full_paused.setToolTip("Play at the Proxy size, but show the stopped frame at full resolution\n"
                                       "(read again from the file – a moment after stopping or scrubbing).\n"
                                       "Only does something when Proxy is not Full.")
        self.ck_full_paused.setChecked(self.settings.value("full_paused", "false") in (True, "true"))
        self.ck_full_paused.toggled.connect(self.on_full_paused)
        tb2.addWidget(self.ck_full_paused)
        self._full = None                    # (key, FrameData): the paused frame at full resolution
        self._full_want = None
        self._full_b = None                  # the same for B (A|B compare)
        self._full_b_want = None
        self._full_sig = _FullSignal()
        self._full_sig.done.connect(self._full_loaded)
        self._full_timer = QtCore.QTimer(self)
        self._full_timer.setSingleShot(True)
        self._full_timer.setInterval(180)    # scrubbing stays at proxy speed; the full frame comes when it rests
        self._full_timer.timeout.connect(self._full_request)

        # RAM cache and threads live in the Settings window (set once, not while viewing)
        self.sp_ram = QtWidgets.QDoubleSpinBox()
        self.sp_ram.setRange(1, max(2.0, round(self.total_ram_gb * 0.9)))
        self.sp_ram.setDecimals(0)
        self.sp_ram.setSuffix(" GB")
        self.sp_ram.setValue(ram_gb)
        self.sp_ram.setToolTip(f"How much RAM to use for cached frames (this computer has {self.total_ram_gb:.0f} GB)")
        self.sp_ram.valueChanged.connect(self.on_ram)
        self.sp_workers = QtWidgets.QSpinBox()
        self.sp_workers.setRange(1, 32)
        self.sp_workers.setValue(workers)
        self.sp_workers.setToolTip("How many frames are read in parallel. More = faster, if the disk keeps up.")
        self.sp_workers.valueChanged.connect(self.on_workers)
        tb2.addSeparator()

        a = tb2.addAction("Fit")
        a.setToolTip("Fit to window (F or double-click)")
        a.triggered.connect(self.viewer.fit)
        a = tb2.addAction("1:1")
        a.setToolTip("100% – one image pixel = one screen pixel (1)")
        a.triggered.connect(lambda: self.viewer.set_zoom(1.0))
        self.lbl_zoom = QtWidgets.QLabel("  100%")
        tb2.addWidget(self.lbl_zoom)
        # Settings and About are on the right of the top bar (for images and 3D alike)

    def _build_transport(self):
        self.transport = QtWidgets.QWidget()
        self.transport.setObjectName("transport")
        self.transport.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.transport.setStyleSheet("#transport { background:#222224; }")   # only the bar, not its buttons
        h = QtWidgets.QHBoxLayout(self.transport)
        h.setContentsMargins(6, 4, 6, 4)

        import glyphs

        def btn(text, tip, fn):
            b = glyphs.GlyphButton(text)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.setMinimumWidth(30)
            b.clicked.connect(fn)
            h.addWidget(b)
            return b

        btn("⏮", "Go to start (Home) – to In when set; press again for the first frame", self.go_start)
        btn("◀|", "Previous frame (← or ,)", lambda: self.step(-1))
        self.btn_rev = btn("◀", "Play backwards (Shift+Space)", lambda: self.toggle_play(-1))
        self.btn_play = btn("▶", "Play / pause (Space)", lambda: self.toggle_play(1))
        btn("|▶", "Next frame (→ or .)", lambda: self.step(1))
        btn("⏭", "Go to end (End) – to Out when set; press again for the last frame", self.go_end)

        self.sp_frame = QtWidgets.QSpinBox()
        self.sp_frame.setRange(0, 0)
        self.sp_frame.setToolTip("Frame number")
        self.sp_frame.setKeyboardTracking(False)
        self.sp_frame.valueChanged.connect(self.on_frame_spin)
        h.addWidget(self.sp_frame)

        h.addWidget(QtWidgets.QLabel(" FPS"))
        self.sp_fps = QtWidgets.QDoubleSpinBox()
        self.sp_fps.setRange(1, 240)
        self.sp_fps.setDecimals(2)
        self.sp_fps.setValue(float(self.settings.value("fps", 30)))
        self.sp_fps.valueChanged.connect(self._update_timer)
        Timeline.fps = self.sp_fps.value()
        Timeline.seconds = self.settings.value("tl_seconds", "false") in (True, "true")
        self.sp_fps.valueChanged.connect(lambda v: (setattr(Timeline, "fps", float(v)), self.timeline.update()))
        h.addWidget(self.sp_fps)
        self.cb_step = QtWidgets.QComboBox()             # stepped playback (hand-drawn look)
        for label, v in (("Every frame", 0), ("On 2s", 2), ("On 3s", 3), ("12 fps look", -12), ("8 fps look", -8)):
            self.cb_step.addItem(label, v)
        self.cb_step.setToolTip("Stepped playback, like hand-drawn animation: On 2s holds every frame for two\n"
                                "(24 fps → 12 drawings a second), On 3s for three; '12 / 8 fps look' shows 12 / 8\n"
                                "different frames a second whatever the FPS. The speed stays natural. Export can\n"
                                "bake it into the files.")
        self.cb_step.view().setMinimumWidth(120)
        self.cb_step.setCurrentIndex(max(0, self.cb_step.findData(int(self.settings.value("seq_step", 0)))))
        self.cb_step.currentIndexChanged.connect(self._seq_step_changed)
        if self.cb_step.currentData():
            self.cb_step.setStyleSheet("QComboBox { color: #ffffff; background: #c46f12; border: 1px solid #f0a040; }")
        h.addWidget(self.cb_step)

        self.btn_sound = QtWidgets.QToolButton()
        self.btn_sound.setText("♪")
        self.btn_sound.setAutoRaise(True)
        self.btn_sound.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.sound_menu = QtWidgets.QMenu(self)
        self.sound_menu.aboutToShow.connect(self._fill_sound_menu)
        self.btn_sound.setMenu(self.sound_menu)
        self.btn_sound.installEventFilter(self)          # the mouse wheel over ♪ sets the volume
        h.addWidget(self.btn_sound)

        self.btn_folder = QtWidgets.QToolButton()
        self.btn_folder.setText("Folder")
        self.btn_folder.setCheckable(True)
        self.btn_folder.setAutoRaise(True)
        self.btn_folder.setToolTip("Show all images in the folder, not only the numbered sequence (like Windows Photos).\n"
                                   "A single image that is not part of a sequence always opens with its folder.")
        self.btn_folder.setChecked(self.settings.value("folder_mode", "false") in (True, "true"))
        self.btn_folder.toggled.connect(self.on_folder_mode)
        h.addWidget(self.btn_folder)
        self.btn_freeze = QtWidgets.QToolButton()
        self.btn_freeze.setText("Freeze")
        self.btn_freeze.setCheckable(True)
        self.btn_freeze.setAutoRaise(True)
        self.btn_freeze.setToolTip("Freeze the picture on this frame (Shift+F): the timeline, playback and\n"
                                   "sound go on, the picture stays. With A|B this freezes A – B keeps playing.")
        self.btn_freeze.toggled.connect(lambda on: self.set_freeze("a", on))
        h.addWidget(self.btn_freeze)
        self.btn_in = QtWidgets.QToolButton()
        self.btn_in.setText("In")
        self.btn_in.setAutoRaise(True)
        self.btn_in.setCheckable(True)                     # coloured while an In point is set
        self.btn_in.setToolTip("Play from this frame (I).  Right-click: clear In.\n"
                               "Shift+I: go to In.  Alt+X: clear In / Out\nCtrl+Alt+T: trim to In / Out (keep only those frames)")
        self.btn_in.clicked.connect(self.set_in)
        self.btn_in.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.btn_in.customContextMenuRequested.connect(lambda _: self.clear_in_out(out=False))
        h.addWidget(self.btn_in)
        self.btn_out = QtWidgets.QToolButton()
        self.btn_out.setText("Out")
        self.btn_out.setAutoRaise(True)
        self.btn_out.setCheckable(True)                    # coloured while an Out point is set
        self.btn_out.setToolTip("Play up to this frame (O).  Right-click: clear Out.\n"
                                "Shift+O: go to Out.  Alt+X: clear In / Out\nCtrl+Alt+T: trim to In / Out (keep only those frames)")
        self.btn_out.clicked.connect(self.set_out)
        self.btn_out.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.btn_out.customContextMenuRequested.connect(lambda _: self.clear_in_out(in_=False))
        h.addWidget(self.btn_out)
        self.btn_inout_clear = QtWidgets.QToolButton()
        self.btn_inout_clear.setText("✕")
        self.btn_inout_clear.setAutoRaise(True)
        self.btn_inout_clear.setToolTip("Clear In / Out – play the whole sequence again (Alt+X)")
        self.btn_inout_clear.clicked.connect(lambda: self.clear_in_out())
        self.btn_inout_clear.setVisible(False)
        h.addWidget(self.btn_inout_clear)
        self.cb_loop = QtWidgets.QComboBox()
        self.cb_loop.addItems(["Loop", "Ping-Pong", "Once"])
        self.cb_loop.setToolTip("Loop – start again from the beginning\nPing-Pong – forwards and backwards\nOnce – stop at the end")
        self.cb_loop.setCurrentIndex(int(self.settings.value("loop_mode", 0)))
        self.cb_loop.currentIndexChanged.connect(self.on_loop_mode)
        self.cache.set_loop(self.cb_loop.currentIndex() == 0)
        h.addWidget(self.cb_loop)
        h.addWidget(self.timeline, 1)

    def _shortcuts(self):
        def sc(key, fn):
            s = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            s.setContext(QtCore.Qt.ApplicationShortcut)
            s.activated.connect(fn)

        sc("Ctrl+O", self.open_dialog)
        sc("Shift+Up", lambda: self.change_volume(0.05))
        sc("Shift+Down", lambda: self.change_volume(-0.05))
        sc("Ctrl+T", self.show_tile_dialog)
        sc("F1", lambda: self._lit("about", self.show_about))
        sc("Ctrl+E", lambda: self._lit("export", self._do_export))
        sc("Ctrl+P", lambda: self._lit("print", lambda: exporter.print_view(self)))
        sc("F2", lambda: self.rename_selected_object() if self.viewer.model is not None else
           self._lit("rename", lambda: rename.run_rename(self)))
        sc("Ctrl+Alt+O", self.replace_a_dialog)
        sc("Shift+F", lambda: self.set_freeze("a", self.freeze_a is None))
        sc("Ctrl+'", lambda: self.act_overlays.toggle())
        sc("Ctrl+R", lambda: self._toggle_overlay("rulers"))
        sc("Ctrl+;", lambda: self._toggle_overlay("guides_on"))
        sc("Ctrl+L", self.toggle_guides_lock)
        sc("I", self.set_in)
        sc("Alt+I", self.set_in)                           # 3D: Alt+I / Alt+O (O is the Outliner there)
        sc("Alt+O", lambda: self.anim_bar.set_out() if self._anim_on() else (self.seq and self.set_out()))
        sc("O", lambda: self.toggle_outliner(not self.outliner.isVisible()) if self.viewer.model is not None
           else self.set_out())                  # 3D: the Outliner; images: out point
        sc("Alt+X", self.clear_in_out)
        sc("Shift+I", lambda: self.anim_bar.goto_in_out(False) if self._anim_on() else
           (self.seq and self.goto(self.play_range_full()[0])))
        sc("Shift+O", lambda: self.anim_bar.goto_in_out(True) if self._anim_on() else
           (self.seq and self.goto(self.play_range_full()[1])))
        sc("Ctrl+Shift+F", lambda: self.seq_b is not None and self.set_freeze("b", self.freeze_b is None))
        sc("PgUp", lambda: self.cycle_layer(-1))
        sc("PgDown", lambda: self.cycle_layer(1))
        sc("Space", lambda: self.toggle_play(1))
        sc("Shift+Space", lambda: self.toggle_play(-1))
        sc("Ctrl+M", lambda: self.anim_bar.edit_marker() if self._anim_on() else
           (self.seq and self.edit_marker_at(self.cur)))
        sc("Alt+Left", lambda: self.jump_marker(-1))
        sc("Alt+Right", lambda: self.jump_marker(1))
        sc("Left", lambda: self.step(-1))
        sc("Right", lambda: self.step(1))
        sc(",", lambda: self.step(-1))
        sc(".", lambda: self.step(1))
        sc("Home", self.go_start)
        sc("End", self.go_end)
        sc("F", self.viewer.fit)
        sc("Ctrl+F", self.fit_selected)
        # 3D: Ctrl+0 … 9 keeps the camera view, 0 … 9 brings it back (as in Unreal); sequences: 1 / 2 zoom, 0 exposure
        for k in range(10):
            kp = QtGui.QShortcut(QtGui.QKeySequence(QtCore.QKeyCombination(QtCore.Qt.ControlModifier | QtCore.Qt.KeypadModifier, QtCore.Qt.Key(QtCore.Qt.Key_0.value + k))),
                                 self)
            kp.setContext(QtCore.Qt.ApplicationShortcut)
            kp.activated.connect(lambda k=k: self.cam_bookmark(k, save=True))
            sc(f"Ctrl+{k}", lambda k=k: self.cam_bookmark(k, save=True))
            kp = QtGui.QShortcut(QtGui.QKeySequence(QtCore.QKeyCombination(QtCore.Qt.KeypadModifier, QtCore.Qt.Key(QtCore.Qt.Key_0.value + k))), self)
            kp.setContext(QtCore.Qt.ApplicationShortcut)
            kp.activated.connect(lambda k=k: self._digit_key(k))
            if k > 2:
                sc(str(k), lambda k=k: self._digit_key(k))
        sc("1", lambda: self._digit_key(1))
        sc("2", lambda: self._digit_key(2))
        sc("+", lambda: self.sl_exp.setValue(self.sl_exp.value() + 5))
        sc("=", lambda: self.sl_exp.setValue(self.sl_exp.value() + 5))
        sc("-", lambda: self.sl_exp.setValue(self.sl_exp.value() - 5))
        sc("0", lambda: self._digit_key(0))
        sc("R", lambda: self.set_gizmo_mode("scale") if self.viewer.model is not None else self._chan_key(1))
        sc("E", lambda: self.set_gizmo_mode("rotate"))
        sc("G", lambda: self.act_grid3d.toggle() if self.viewer.model is not None else self._chan_key(2))
        sc("B", lambda: self._chan_key(3))
        sc("A", lambda: self._chan_key(4))
        sc("L", lambda: self.toggle_pbr() if self.viewer.model is not None else self._chan_key(5))
        sc("Shift+L", self.toggle_hdri_bg)
        sc("C", lambda: self._chan_key(0))
        sc("Ctrl+Z", lambda: self.undo_edit() if self.viewer.model is not None else None)
        sc("Ctrl+Y", lambda: self.redo_edit() if self.viewer.model is not None else None)
        sc("Ctrl+Shift+Z", lambda: self.redo_edit() if self.viewer.model is not None else None)
        sc("Ctrl+B", lambda: self.drop_to_origin() if self.viewer.model is not None else None)
        sc("Alt+B", lambda: self.restore_transforms() if self.viewer.model is not None else None)
        for k_, (key_, _lab) in enumerate(self.VIEW_PRESETS):
            sc(f"Alt+{k_ + 1}", lambda kk=key_: self.view_preset(kk) if self.viewer.model is not None else None)
        sc("Alt+0", lambda: self.toggle_ortho() if self.viewer.model is not None else None)
        sc("Alt+L", lambda: self.toggle_cam_lock() if self.viewer.model is not None else None)
        sc("Ctrl+K", lambda: self.cam_bar.key_here() if self.viewer.model is not None else None)
        sc("Ctrl+Alt+K", lambda: self.cam_bar.delete_here() if self.viewer.model is not None else None)
        sc("Ctrl+Shift+V", lambda: self.show_camera_window() if self.viewer.model is not None else None)
        sc("Ctrl+Shift+X", lambda: self.show_textures() if self.viewer.model is not None else None)
        sc("Ctrl+Shift+L", lambda: self.show_lods() if self.viewer.model is not None else None)
        sc("Ctrl+Shift+W", lambda: self.auto_uv() if self.viewer.model is not None else None)
        sc("Ctrl+Shift+J", lambda: self.bake_textures() if self.viewer.model is not None else None)
        sc("Ctrl+Shift+T", lambda: self.show_turntable() if self.viewer.model is not None else None)
        sc("Alt+R", lambda: self.toggle_retopo_compare() if self.viewer.model is not None else None)
        sc("Ctrl+Shift+R", lambda: self.show_record() if self.viewer.model is not None else None)
        sc("Ctrl+Shift+U", lambda: self.toggle_perf())
        sc("Ctrl+Alt+/", self.purge_memory)               # as Purge All Memory in After Effects
        s_np = QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.CTRL | QtCore.Qt.ALT | QtCore.Qt.KeypadModifier
                                                  | QtCore.Qt.Key_Slash), self)
        s_np.setContext(QtCore.Qt.ApplicationShortcut)    # the / on the number pad too
        s_np.activated.connect(self.purge_memory)
        sc("Ctrl+Shift+P", lambda: self.show_asset_preview() if self.viewer.model is not None else None)
        sc("Ctrl+Shift+E", lambda: self._lit("saveview", lambda: exporter.save_3d_view(self))
           if self.viewer.model is not None else None)
        sc("Ctrl+Shift+N", self.show_pixel_check)
        sc("Ctrl+Shift+G", self.show_flicker)
        sc("Ctrl+Shift+S", self.show_scopes)
        sc("Ctrl+Shift+B", self.burn_clicked)
        sc("Ctrl+Shift+K", self.show_contact_sheet)
        sc("Ctrl+Alt+T", self.show_trim)
        sc("Ctrl+Alt+G", lambda: self.viewer.model is None and self.toggle_flip_g())
        sc("N", lambda: self.show_notes(focus_text=True))
        sc("Alt+N", self.toggle_notes_shown)
        sc("Ctrl+Shift+M", lambda: self.show_metadata())
        sc("Ctrl+Shift+I", lambda: self.merge_model() if self.viewer.model is not None else None)
        sc("Shift+A", lambda: self.add_simple_mesh("box") if self.viewer.model is not None else None)
        sc("Ctrl+Shift+Q", lambda: self.retopology() if self.viewer.model is not None else None)
        sc("Delete", lambda: self.delete_simple_meshes() if self.viewer.model is not None else None)
        sc("Alt+M", self.toggle_meta_overlay)
        sc("Alt+D", self.draw_clicked)
        sc("Shift+D", lambda: self.cb_disp3d.setCurrentIndex(       # 3D: the display modes backwards
            (self.cb_disp3d.currentIndex() - 1) % self.cb_disp3d.count()) if self.viewer.model is not None
            else self.show_draw())
        sc("Alt+Shift+Left", lambda: self.jump_note(-1))
        sc("Alt+Shift+Right", lambda: self.jump_note(1))
        sc("H", lambda: self.hide_selected() if self.viewer.model is not None else None)
        sc("Shift+H", lambda: self.hide_unselected() if self.viewer.model is not None else None)
        sc("Alt+H", lambda: self.show_all_objects() if self.viewer.model is not None else None)
        sc("T", lambda: self.act_tex3d.toggle() if self.viewer.model is not None else self.act_checker.toggle())
        sc("W", lambda: self.set_gizmo_mode("move"))
        sc("K", lambda: self.set_gizmo_mode("measure"))
        sc("Shift+P", lambda: self.show_pivot_grid() if self.viewer.model is not None else None)
        sc("Insert", lambda: self.toggle_pivot_only() if self.viewer.model is not None else None)
        sc("V", lambda: self.btn_snap_vertex.toggle() if self.viewer.model is not None and self.btn_snap.isEnabled()
           else None)
        sc("Escape", lambda: self.toggle_clean_view(False) if getattr(self, "clean_state", None) else
           self.crop_edit_toggle(False) if getattr(self.viewer, "crop_edit", False) else
           (None if self._note_pick_cancel() else
            self.set_uv_faces({}) if getattr(self, "uv_face_sel", None) else self.measure_escape()))
        sc("Shift+C", lambda: self.crop_edit_toggle())
        sc("Ctrl+Shift+C", lambda: self.copy_view())
        tab = QtGui.QShortcut(QtGui.QKeySequence("Tab"), self)  # this window only: dialogs keep their Tab
        tab.setContext(QtCore.Qt.WindowShortcut)
        tab.activated.connect(lambda: self.toggle_clean_view())
        sc("Return", self._enter_key)
        sc("Enter", self._enter_key)
        sc("Backspace", lambda: self.measure_back() if self.viewer.model is not None else None)
        sc("Ctrl+C", lambda: self.measure_copy() if self.viewer.model is not None else None)
        sc("D", lambda: self.viewer.model is not None and self.cb_disp3d.setCurrentIndex(
            (self.cb_disp3d.currentIndex() + 1) % self.cb_disp3d.count()))
        sc("U", lambda: self.viewer.model is not None and self.act_zup.toggle())
        sc("X", lambda: self.viewer.model is not None and self.act_axes3d.toggle())
        sc("P", lambda: self._toggle_pivots(not self.show_pivots) if self.viewer.model is not None
           else self.act_pano.toggle())          # 3D: show pivots; images: 360 view
        sc("Q", lambda: self.set_gizmo_mode("select") if self.viewer.model is not None else self.toggle_ab())
        sc("Shift+Q", self.cycle_compare)
        sc("Ctrl+Shift+O", self.open_b_dialog)
        sc("Shift+N", self.toggle_cmp_labels)
        sc("Ctrl+G", self.toggle_grade)
        sc("M", self.toggle_sound)
        sc("Alt+S", self.toggle_sound)
        sc("S", self.toggle_wave)
        sc("Ctrl+S", lambda: self.save_scene(ask=not self._is_scene()) if self.viewer.model is not None
           else self.save_session())

    # ---------- A|B compare toolbar (shown only while B is open) ----------
    def _build_toolbar_b(self):
        tb = QtWidgets.QToolBar("Compare B")
        tb.setMovable(False)
        self.addToolBarBreak()
        self.addToolBar(tb)
        self.tb_b = tb
        tb.setStyleSheet("QToolBar { border-top: 1px solid #5a4a1e; background: #2b2820; }")
        self.lbl_b = QtWidgets.QLabel()
        self.lbl_b.setStyleSheet("color:#ffd66b; font-weight:bold; padding: 0 6px;")
        self.lbl_b.setMaximumWidth(360)
        tb.addWidget(self.lbl_b)
        tb.addSeparator()
        self.b_mode_btns = {}
        grp = QtWidgets.QButtonGroup(tb)
        grp.setExclusive(True)
        for key, text, tip in (("A", "A", "Show A only (Q flips)"), ("B", "B", "Show B only (Q flips)"),
                               ("wipe", "Wipe", "A and B divided by a line – drag the dot to move, the ring to turn"),
                               ("side", "Side by side", "A and B next to each other"),
                               ("diff", "Difference", "|A − B|: black where they are equal")):
            b = QtWidgets.QToolButton()
            b.setText(text)
            b.setToolTip(tip + ("\nShift+Q: next mode" if key in ("wipe", "side", "diff") else ""))
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.set_compare("off", False) if k == "A" else
                              self.set_compare("off", True) if k == "B" else self.set_compare(k))
            grp.addButton(b)
            tb.addWidget(b)
            self.b_mode_btns[key] = b
        tb.addSeparator()
        self.b_wipe_lbl = QtWidgets.QLabel(" Line ")
        self.act_b_wipe_lbl = tb.addWidget(self.b_wipe_lbl)
        import math
        self.b_wipe_acts = []
        for text, ang, tip in (("|", 0.0, "Vertical line"), ("—", math.pi / 2, "Horizontal line"),
                               ("/", math.pi / 4, "Diagonal line")):
            a = tb.addAction(text)
            a.setToolTip(tip + " (or drag the ring on the line; Shift: 15° steps)")
            a.triggered.connect(lambda _=False, g=ang: (self.set_compare("wipe"), self.viewer.reset_wipe(g)))
            self.b_wipe_acts.append(a)
        self.b_diff_lbl = QtWidgets.QLabel(" Strength ")
        self.act_b_diff_lbl = tb.addWidget(self.b_diff_lbl)
        self.cb_b_diff = QtWidgets.QComboBox()
        for k in (1, 4, 16, 64):
            self.cb_b_diff.addItem(f"×{k}", k)
        self.cb_b_diff.setToolTip("Makes small differences (noise, flicker) visible")
        self.cb_b_diff.currentIndexChanged.connect(lambda _: self._set_diff_gain(self.cb_b_diff.currentData()))
        self.act_b_diff = tb.addWidget(self.cb_b_diff)
        tb.addSeparator()
        tb.addWidget(QtWidgets.QLabel(" B colour "))
        self.cb_b_colour = QtWidgets.QComboBox()
        self.cb_b_colour.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.cb_b_colour.setToolTip("How B is shown when it was made differently from A:\n"
                                    "Linear (raw) for a display-ready PNG / JPG, another view,\n"
                                    "or (with View = OCIO) B's own OCIO input space")
        self.cb_b_colour.activated.connect(lambda _: self.set_b_colour(self.cb_b_colour.currentData()))
        tb.addWidget(self.cb_b_colour)
        self.ck_b_grade = QtWidgets.QCheckBox("Look on B")
        self.ck_b_grade.setToolTip("Apply the Look (Compose ▸ Look: the colour over the whole picture) to B too")
        self.ck_b_grade.toggled.connect(self._b_grade_toggled)
        tb.addWidget(self.ck_b_grade)
        self.ck_b_names = QtWidgets.QCheckBox("Names")
        self.ck_b_names.setToolTip("Show the A / B names on the image (Shift+N)")
        self.ck_b_names.toggled.connect(lambda on: on != self.viewer.show_labels and self.toggle_cmp_labels())
        tb.addWidget(self.ck_b_names)
        tb.addSeparator()
        self.btn_freeze_a = QtWidgets.QToolButton()
        self.btn_freeze_a.setText("Freeze A")
        self.btn_freeze_a.setCheckable(True)
        self.btn_freeze_a.setToolTip("A stays on its current frame, B keeps playing (Shift+F)")
        self.btn_freeze_a.toggled.connect(lambda on: self.set_freeze("a", on))
        tb.addWidget(self.btn_freeze_a)
        self.btn_freeze_b = QtWidgets.QToolButton()
        self.btn_freeze_b.setText("Freeze B")
        self.btn_freeze_b.setCheckable(True)
        self.btn_freeze_b.setToolTip("B stays on its current frame, A keeps playing (Ctrl+Shift+F)")
        self.btn_freeze_b.toggled.connect(lambda on: self.set_freeze("b", on))
        tb.addWidget(self.btn_freeze_b)
        tb.addSeparator()
        a = tb.addAction("Swap A ↔ B")
        a.setToolTip("Swap the sides of A and B on screen\n(Compare → Make B the main sequence: B drives the timeline)")
        a.triggered.connect(self.swap_sides)
        a = tb.addAction("Close B")
        a.setToolTip("Stop comparing")
        a.triggered.connect(self.close_b)
        tb.setVisible(False)

    def _b_grade_toggled(self, on):
        self.grade.apply_b = bool(on)
        if getattr(self, "_grade_panel", None):
            self._grade_panel.load()
        self.grade_changed()

    def _sync_b_toolbar(self):
        if not hasattr(self, "tb_b"):
            return
        has_b = self.seq_b is not None and self.viewer.model is None
        self.tb_b.setVisible(has_b)
        if not has_b:
            return
        v = self.viewer
        name = self.viewer.label_b or (self.seq_b.label if self.seq_b else "")
        self.lbl_b.setText("B  " + name)
        self.lbl_b.setToolTip(self.seq_b.paths[0] if self.seq_b else "")
        key = ("B" if v.show_b else "A") if v.cmp_mode == "off" else v.cmp_mode
        for k, b in self.b_mode_btns.items():
            b.setChecked(k == key)
        wipe = v.cmp_mode == "wipe"
        self.act_b_wipe_lbl.setVisible(wipe)
        for a in self.b_wipe_acts:
            a.setVisible(wipe)
        diff = v.cmp_mode == "diff"
        self.act_b_diff_lbl.setVisible(diff)
        self.act_b_diff.setVisible(diff)
        self.cb_b_diff.blockSignals(True)
        self.cb_b_diff.setCurrentIndex(max(0, self.cb_b_diff.findData(v.diff_gain)))
        self.cb_b_diff.blockSignals(False)
        # B colour choices (OCIO input spaces only while View = OCIO)
        cur = str(self.settings.value("b_colour", "same"))
        cb = self.cb_b_colour
        cb.blockSignals(True)
        cb.clear()
        cb.addItem("Same as A", "same")
        for k in range(4):
            cb.addItem(VIEW_MODES[k], str(k))
        if self.ocio.available and self.cb_mode.currentIndex() == 4:
            cb.insertSeparator(cb.count())
            for i in range(self.cb_in.count()):
                cb.addItem("OCIO: " + self.cb_in.itemText(i), "ocio:" + self.cb_in.itemText(i))
        i = cb.findData(cur)
        cb.setCurrentIndex(i if i >= 0 else 0)
        cb.blockSignals(False)
        self.ck_b_grade.blockSignals(True)
        self.ck_b_grade.setChecked(self.grade.apply_b)
        self.ck_b_grade.setEnabled(not self.grade.is_identity())
        self.ck_b_grade.blockSignals(False)
        self.ck_b_names.blockSignals(True)
        self.ck_b_names.setChecked(v.show_labels)
        self.ck_b_names.blockSignals(False)

    # ---------- 3D model viewer ----------
    def _build_toolbar_3d(self):
        tb = QtWidgets.QToolBar("3D")
        tb.setMovable(False)
        self.addToolBar(tb)
        self.tb_3d = tb
        tb.addWidget(QtWidgets.QLabel(" Display "))
        self.cb_disp3d = QtWidgets.QComboBox()
        self.cb_disp3d.addItems(view3d.DISPLAY_MODES)
        self.cb_disp3d.setToolTip("Shaded / wireframe / normals / X-Ray / bounding box\n"
                                  "D: the next mode · Shift+D: back to the previous one")
        self.cb_disp3d.setCurrentIndex(int(self.settings.value("disp3d", 0)))
        self.cb_disp3d.currentIndexChanged.connect(self._apply_3d)
        tb.addWidget(self.cb_disp3d)
        self.btn_lines3d = QtWidgets.QToolButton()
        self.btn_lines3d.setText("Lines")
        self.btn_lines3d.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.btn_lines3d.setToolTip("Colour of the lines: Shaded + Wire has its own colour,\n"
                                    "Wireframe and X-Ray share one")
        self.lines_menu = QtWidgets.QMenu(self)
        self.lines_menu.aboutToShow.connect(self._fill_lines_menu)
        self.btn_lines3d.setMenu(self.lines_menu)
        self.act_lines3d = tb.addWidget(self.btn_lines3d)
        self._set_line_colour(self.settings.value("swire_col3d", "#141417"), save=False, key="swire_col3d")
        self._set_line_colour(self.settings.value("line_col3d", "#d9dee8"), save=False, key="line_col3d")
        self.btn_shade3d = QtWidgets.QToolButton()
        self.btn_shade3d.setText("Colour")
        self.btn_shade3d.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.btn_shade3d.setToolTip("Colour of the model where no texture is shown (textures off, or none):\n"
                                    "the material colour from the file, greys, clay, blue-grey or any other")
        self.shade_menu = QtWidgets.QMenu(self)
        self.shade_menu.aboutToShow.connect(self._fill_shade_menu)
        self.btn_shade3d.setMenu(self.shade_menu)
        self.act_shade3d = tb.addWidget(self.btn_shade3d)
        self._set_shade_colour(self.settings.value("shade_col3d", ""), save=False)
        self.pbr3d = self.settings.value("map3d_pbr", "false") in (True, "true")
        self.btn_pbr3d = QtWidgets.QToolButton()
        self.btn_pbr3d.setText("PBR")
        self.btn_pbr3d.setStatusTip("PBR on / off: L")
        self.btn_pbr3d.setCheckable(True)
        self.btn_pbr3d.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self.btn_pbr3d.setToolTip("PBR (L): all texture maps at once – base colour, normal, roughness, metallic,\n"
                                  "occlusion / ORM, emissive, opacity – lit by an HDRI (no ray tracing).\n"
                                  "Textures switches the maps on / off (off: the material colours, lit by the HDRI).\n"
                                  "Shift + right-drag in the view turns the HDRI.\n"
                                  "The arrow: HDRI behind the model (Shift+L), ground, light, normal map GL / DX, settings")
        self.btn_pbr3d.clicked.connect(lambda on: self.toggle_pbr(on))
        self.pbr_menu = QtWidgets.QMenu(self)
        self.pbr_menu.aboutToShow.connect(self._fill_pbr_menu)
        self.btn_pbr3d.setMenu(self.pbr_menu)
        self.act_pbr3d = tb.addWidget(self.btn_pbr3d)
        self.act_tex3d = tb.addAction("Textures")
        self.act_tex3d.setCheckable(True)
        self.act_tex3d.setChecked(self.settings.value("tex3d", "true") in (True, "true"))
        self.act_tex3d.setToolTip("Show textures (T); the list next to it chooses which map –\n"
                                  "or a UV checker (large / medium / small) to see stretching and seams")
        self.act_tex3d.toggled.connect(self._apply_3d)
        self.cb_map3d = QtWidgets.QComboBox()
        self.cb_map3d.setToolTip("Which texture map of the model is shown: base colour, normal, roughness ...")
        self.cb_map3d.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_map3d.setMinimumContentsLength(14)
        self.cb_map3d.view().setMinimumWidth(320)
        self.cb_map3d.currentIndexChanged.connect(self._apply_3d)
        self.act_map3d = tb.addWidget(self.cb_map3d)
        self.cb_uvset3d = QtWidgets.QComboBox()
        self.cb_uvset3d.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)   # names like "UV 1 (new · baked)"
        self.cb_uvset3d.setToolTip("Which UV set the textures (and the UV checker) use – e.g. UV 2 is often\n"
                                   "the lightmap UV in Unreal Engine")
        self.cb_uvset3d.activated.connect(lambda *_: self.set_uv_set(self.cb_uvset3d.currentData() or 0))
        self.act_uvset3d = tb.addWidget(self.cb_uvset3d)
        self.act_uvset3d.setVisible(False)
        self.act_grid3d = tb.addAction("Grid")
        self.act_grid3d.setCheckable(True)
        self.act_grid3d.setChecked(self.settings.value("grid3d", "true") in (True, "true"))
        self.act_grid3d.setToolTip("Ground grid (G). The arrow: at the world's 0 (Y = 0) or under the model")
        self.act_grid3d.toggled.connect(self._apply_3d)
        gb = tb.widgetForAction(self.act_grid3d)
        if isinstance(gb, QtWidgets.QToolButton):
            gm = QtWidgets.QMenu(gb)
            grp_g = QtGui.QActionGroup(gm)
            self.grid_world = self.settings.value("grid_world", "true") in (True, "true")
            for text, val in (("Grid at the world's 0  (Y = 0, with the axes)", True),
                              ("Grid under the model  (at its lowest point)", False)):
                a = gm.addAction(text)
                a.setCheckable(True)
                a.setChecked(self.grid_world == val)
                grp_g.addAction(a)
                a.triggered.connect(lambda _=False, v=val: self._set_grid_world(v))
            gm.addSeparator()
            gcm = gm.addMenu("Grid colour")
            gcm.aboutToShow.connect(lambda m_=gcm: self._fill_grid_colour_menu(m_))
            gb.setMenu(gm)
            gb.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self.act_axes3d = tb.addAction("Axes")
        self.act_axes3d.setCheckable(True)
        self.act_axes3d.setChecked(self.settings.value("axes3d", "true") in (True, "true"))
        self.act_axes3d.setToolTip("Coloured X / Y / Z world axes at 0, 0, 0 (X).\n"
                                   "The small axes in the bottom-left corner are always shown.")
        self.act_axes3d.toggled.connect(self._apply_3d)
        self.act_zup = tb.addAction("Z-up")
        self.act_zup.setCheckable(True)
        self.act_zup.setToolTip("The model uses Z as up (e.g. exported from 3ds Max) – rotate it upright (U)")
        self.act_zup.toggled.connect(self._toggle_zup)
        self.act_zup_mem = tb.addAction("Remember")
        self.act_zup_mem.setCheckable(True)
        self.act_zup_mem.setToolTip("Remember Z-up (on or off) for this file: next time it opens already turned the\n"
                                    "right way. Click again to forget it.")
        self.act_zup_mem.toggled.connect(self._toggle_zup_memory)
        tb.addWidget(QtWidgets.QLabel("  Units "))
        self.cb_units3d = QtWidgets.QComboBox()
        self.cb_units3d.addItems(["from file"] + [n for n, _ in model3d.UNIT_CHOICES])
        self.cb_units3d.setToolTip("What one unit in the file means.\n"
                                   "FBX, USD, DAE and glTF store their units; OBJ, STL, PLY and 3DS do not,\n"
                                   "so choose the unit your program exported with (e.g. cm from 3ds Max).")
        i = self.cb_units3d.findText(self.settings.value("units3d", "from file"))
        self.cb_units3d.setCurrentIndex(max(0, i))
        self.cb_units3d.currentIndexChanged.connect(self._apply_units)
        tb.addWidget(self.cb_units3d)
        tb.addSeparator()
        self.act_overlays3d = tb.addAction("Overlays")
        self.act_overlays3d.setCheckable(True)
        self.act_overlays3d.setChecked(bool(self.overlays.s["on"]))
        self.act_overlays3d.setToolTip("Centre cross, grid, thirds, golden ratio, diagonals, safe areas and aspect masks\n"
                                       "over the 3D view (Ctrl+') – the same ones as for pictures; the arrow chooses")
        self.act_overlays3d.toggled.connect(lambda on: (self.overlays.set(on=bool(on)), self.overlays_changed()))
        if getattr(self, "overlay_menu", None) is None:
            self.overlay_menu = QtWidgets.QMenu(self)
            self.overlay_menu.aboutToShow.connect(self._fill_overlay_menu)
        self.act_overlays3d.setMenu(self.overlay_menu)
        w3 = tb.widgetForAction(self.act_overlays3d)
        if isinstance(w3, QtWidgets.QToolButton):
            w3.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self._add_crop_action(tb)
        self.btn_view3d = QtWidgets.QToolButton()
        self.btn_view3d.setText("View")
        self.btn_view3d.setToolTip("Front, back, left, right, top, bottom and isometric views (Alt+1 … 7) and\n"
                                   "perspective / orthographic (Alt+0)")
        self.btn_view3d.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        m_v = QtWidgets.QMenu(self.btn_view3d)
        m_v.aboutToShow.connect(lambda: self._fill_view_menu(m_v))
        self.btn_view3d.setMenu(m_v)
        tb.addWidget(self.btn_view3d)
        a = tb.addAction("Fit")
        a.setToolTip("Frame the model (F or double-click); Ctrl+F frames only the selected objects")
        a.triggered.connect(self.viewer.fit)
        self._tb3d_top, self._act_fit3d = tb, a                # Notes go next to View (below)
        # the editing tools in a second row (one row no longer fits)
        tb = QtWidgets.QToolBar("3D tools")
        tb.setMovable(False)
        self.addToolBarBreak()
        self.addToolBar(tb)
        self.tb_3d2 = tb
        self.btn_objects = QtWidgets.QToolButton()
        self.btn_objects.setText("Outliner")
        self.btn_objects.setCheckable(True)
        self.btn_objects.setToolTip("Outliner (O): the objects of the model – show / hide, select – and its LODs,\n"
                                    "in a panel on the left")
        self.objects_panel = ObjectsPanel(self)
        self.btn_objects.toggled.connect(self.toggle_outliner)
        self.act_objects = tb.addWidget(self.btn_objects)
        self.act_objects.setVisible(False)
        self.btn_model = QtWidgets.QToolButton()
        self.btn_model.setText("Model")
        self.btn_model.setToolTip("Pivot, move to 0, 0, 0, undo and back to the file")
        self.btn_model.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        m_mod = QtWidgets.QMenu(self.btn_model)
        m_mod.aboutToShow.connect(lambda: self._fill_model_menu(m_mod))
        self.btn_model.setMenu(m_mod)
        tb.addWidget(self.btn_model)
        self.btn_prims = QtWidgets.QToolButton()
        self.btn_prims.setText("Simple meshes")
        self.btn_prims.setToolTip("Box, plane, sphere, cylinder, cone, capsule – quick stand-ins for checks\n"
                                  "(Shift+A: a box; double-click one for its sizes, Delete removes it)")
        self.btn_prims.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        m_pr = QtWidgets.QMenu(self.btn_prims)
        m_pr.aboutToShow.connect(lambda: self._fill_prims_menu(m_pr))
        self.btn_prims.setMenu(m_pr)
        tb.addWidget(self.btn_prims)
        tb.addSeparator()
        self.gizmo_btns = {}
        for mode, txt, key, tip in (("select", "Select", "Q", "Select objects (click), no gizmo"),
                                    ("move", "Move", "W", "Move the selected objects (or the whole model)\nHold Shift / Ctrl+Shift / Ctrl: 1 / 10 / 0.1 grid steps"),
                                    ("rotate", "Rotate", "E", "Rotate around each object's pivot\nHold Shift / Ctrl+Shift / Ctrl: 15° / 45° / 1° steps"),
                                    ("scale", "Scale", "R", "Scale around each object's pivot (centre box: uniform)\nHold Shift / Ctrl+Shift / Ctrl: 10 / 50 / 1 % steps"),
                                    ("measure", "Measure", "K", "Measure distances and areas: click points on the model")):
            b = QtWidgets.QToolButton()
            b.setText(txt)
            b.setCheckable(True)
            b.setChecked(mode == "select")
            b.setToolTip(f"{tip} ({key})" + (" – changes go straight into the vertices; Ctrl+Z undoes"
                                              if mode in ("move", "rotate", "scale") else
                                              ".\nEach click goes on from the last point; click the first point again to close an\n"
                                              "area. Snaps to corners (Alt: anywhere). Enter / Esc ends the line, Backspace takes\n"
                                              "a point back, Esc again clears all; Ctrl+C copies as text. Measure again: hide / show"
                                              if mode == "measure" else ""))
            b.clicked.connect(lambda _=False, m_=mode: self.set_gizmo_mode(m_))
            tb.addWidget(b)
            self.gizmo_btns[mode] = b
        self.cb_gizmo_axes = QtWidgets.QComboBox()
        self.cb_gizmo_axes.addItems(["World", "Local"])
        self.cb_gizmo_axes.setToolTip("Gizmo axes: World (the file's X / Y / Z) or Local (the object's own)")
        self.cb_gizmo_axes.setCurrentIndex(1 if self.gizmo_local else 0)
        self.cb_gizmo_axes.currentIndexChanged.connect(self._gizmo_axes_changed)
        tb.addWidget(self.cb_gizmo_axes)
        self.btn_snap_grid = QtWidgets.QToolButton()
        self.btn_snap_grid.setText("Snap grid")
        self.btn_snap_grid.setCheckable(True)
        self.btn_snap_grid.setChecked(self.snap_grid)
        self.btn_snap_grid.setToolTip("Move in steps of the ground grid")
        self.btn_snap_grid.toggled.connect(lambda on: self._set_snap("snap_grid", on))
        self.btn_snap_vertex = QtWidgets.QToolButton()
        self.btn_snap_vertex.setText("Snap vertex")
        self.btn_snap_vertex.setCheckable(True)
        self.btn_snap_vertex.setChecked(self.snap_vertex)
        self.btn_snap_vertex.setToolTip("Moving with the gizmo: the pivot sticks to a vertex near the cursor\n"
                                        "(a square marks it). Moving the pivot by hand (Insert): any vertex;\n"
                                        "moving objects: a vertex of the other objects. (V)")
        self.btn_snap_vertex.toggled.connect(lambda on: self._set_snap("snap_vertex", on))
        self.btn_snap_angle = self._snap_button("angle", gizmo.ANGLE_STEPS, "°", "Rotate in steps of")
        self.btn_snap_scale = self._snap_button("scale", gizmo.SCALE_STEPS, " %", "Scale in steps of")
        # one Snap button for all four (the separate buttons stay as the switches behind it)
        self.btn_snap = QtWidgets.QToolButton()
        self.btn_snap.setText("Snap")
        self.btn_snap.setCheckable(True)
        self.btn_snap.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.snap_menu = QtWidgets.QMenu(self)
        self.snap_menu.aboutToShow.connect(self._fill_snap_menu)
        self.btn_snap.setMenu(self.snap_menu)
        tb.addWidget(self.btn_snap)
        for b_ in (self.btn_snap_grid, self.btn_snap_vertex, self.btn_snap_angle, self.btn_snap_scale):
            b_.toggled.connect(lambda _=None: self._sync_snap_button())
        self._sync_snap_button()
        self.act_check = tb.addAction("Check model")
        self.act_check.setCheckable(True)
        self.act_check.setToolTip("Open / non-manifold edges, flipped normals, degenerate and duplicate faces,\n"
                                  "loose parts, n-gons, loose vertices and UV problems – in a panel on the right")
        self.act_check.toggled.connect(self.toggle_check_panel)
        self.act_uv = tb.addAction("UV map")
        self.act_uv.setCheckable(True)
        self.act_uv.setToolTip("Show the UV map next to the model: islands, overlaps, wire, checker;\n"
                               "drag the bar between them to change the sizes")
        self.act_uv.toggled.connect(self.toggle_uv_panel)
        self.act_drop = tb.addAction("Drop to origin")
        self.act_drop.setToolTip("Pivot to the bottom, move to 0, 0, 0 and reset the transforms – the whole model\n"
                                 "or the selected objects (Ctrl+B; also in the Model menu)")
        self.act_drop.triggered.connect(self.drop_to_origin)
        tb.removeAction(self.act_drop)
        tb.insertAction(self.act_uv, self.act_drop)          # before UV map: UV map and Auto UV side by side
        self.act_autouv = tb.addAction("Auto UV")
        self.act_autouv.setToolTip("Unwrap the model (or the selected objects) automatically: new UVs – smart\n"
                                   "projection or xatlas, packed into the UV square (Ctrl+Shift+W)")
        self.act_autouv.triggered.connect(self.auto_uv)
        self.act_bake = tb.addAction("Bake")
        self.act_bake.setToolTip("Bake the textures from one UV set to another (e.g. onto the UV 2 Auto UV made):\n"
                                 "every map, exact; normal maps turned into the new tangent frame (Ctrl+Shift+J)")
        self.act_bake.triggered.connect(self.bake_textures)
        self.act_retopo = tb.addAction("Retopo")
        self.act_retopo.setToolTip("Retopology: a new, light mesh over a heavy one (AI models, scans) – quads or\n"
                                   "triangles – with new UVs and the original's look baked on (Ctrl+Shift+Q)\n"
                                   "Alt+R: the result ↔ the original, for a quick comparison")
        self.act_retopo.triggered.connect(self.retopology)
        b = QtWidgets.QToolButton()
        b.setText("Notes")
        b.setCheckable(True)
        b.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        b.setToolTip("Notes on the model (Alt+N): on an object, pinned to a point with a pointer, or on a frame of\n"
                     "an animation. Coloured while they are shown; a click hides / shows them. The arrow: the Notes\n"
                     "window (N). Kept in a small file beside the model, so colleagues see them too.")
        b.clicked.connect(lambda *_: self.toggle_notes3d_shown())
        m_n3 = QtWidgets.QMenu(b)
        m_n3.addAction("Notes window…\tN").triggered.connect(self.show_notes3d)
        m_n3.addSeparator()
        m_n3.addAction("Hide / show notes\tAlt+N").triggered.connect(self.toggle_notes3d_shown)
        b.setMenu(m_n3)
        self.btn_notes3d = b
        self._tb3d_top.insertWidget(self._act_fit3d, b)    # in the upper bar, next to View
        # Set maps: the Textures window and the tools for the maps, right after Retopo
        b = QtWidgets.QToolButton()
        b.setText("Set Maps")
        b.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        b.setToolTip("The textures of the model: find missing ones, set, adjust (brightness, contrast, tint …)\n"
                     "(Ctrl+Shift+X). The arrow: Make PBR maps from the colour texture, Adjust …")
        b.clicked.connect(lambda *_: self.show_textures() if self.viewer.model is not None else None)
        m_sm = QtWidgets.QMenu(b)
        m_sm.aboutToShow.connect(lambda: self._fill_setmaps_menu(m_sm))
        b.setMenu(m_sm)
        self.btn_setmaps = b
        tb.addWidget(b)
        b = QtWidgets.QToolButton()
        b.setText("Save view")
        b.setToolTip("Save the 3D view as a PNG / JPEG image, up to 4× the window size, optionally with a\n"
                     "transparent background (Ctrl+Shift+E); the arrow: Print (Ctrl+P) and PDF")
        b.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        b.setCheckable(True)
        self.btn_saveview = b
        b.clicked.connect(lambda *_: self._lit("saveview", lambda: exporter.save_3d_view(self)))
        m_sv = QtWidgets.QMenu(b)
        m_sv.addAction("Save view…\tCtrl+Shift+E").triggered.connect(
            lambda: self._lit("saveview", lambda: exporter.save_3d_view(self)))
        m_sv.addAction("Print…\tCtrl+P").triggered.connect(lambda: self._lit("print", lambda: exporter.print_view(self)))
        m_sv.addAction("PDF…").triggered.connect(lambda: self._lit("print", lambda: exporter.print_view(self, to_pdf=True)))
        m_sv.addSeparator()
        m_sv.addAction("Asset preview…\tCtrl+Shift+P").triggered.connect(self.show_asset_preview)
        m_sv.addAction("Turntable…\tCtrl+Shift+T").triggered.connect(self.show_turntable)
        m_sv.addAction("Record the view (animation → video / pictures)…\tCtrl+Shift+R").triggered.connect(
            self.show_record)
        b.setMenu(m_sv)
        # in the top bar, right after Export (shown in 3D only)
        acts = self.tb_main.actions()
        k = acts.index(self.act_export_main)
        before = acts[k + 1] if k + 1 < len(acts) else None
        sv = self.tb_main.insertWidget(before, b) if before is not None else self.tb_main.addWidget(b)
        self._save_view_action = sv
        self.act_scene_tb = QtGui.QAction("Save scene", self)
        self.act_scene_tb.setToolTip("Save the whole 3D scene as it is now – merged characters, simple meshes, moves,\n"
                                     "Retopo, UVs, pivots, locks, camera, animation – in one .exrscene file that opens\n"
                                     "again exactly so (Ctrl+S; Ctrl+S again saves into the same file)")
        self.act_scene_tb.triggered.connect(lambda: self.save_scene(ask=True))
        self.tb_main.insertAction(self.act_export_main, self.act_scene_tb)
        self.act_merge_tb = QtGui.QAction("Merge", self)
        self.act_merge_tb.setToolTip("Merge another model (still or animated) into the open one – e.g. two characters\n"
                                     "talking (Ctrl+Shift+I)")
        self.act_merge_tb.triggered.connect(lambda: self.merge_model() if self.viewer.model is not None else None)
        self.tb_main.insertAction(self.act_export_main, self.act_merge_tb)
        self.act_convert_tb = QtGui.QAction("Convert folder", self)
        self.act_convert_tb.setToolTip("Convert a whole folder of 3D models to another format in one go")
        self.act_convert_tb.triggered.connect(self.show_convert)
        self.tb_main.insertAction(sv, self.act_convert_tb)
        # the mouse hint and About go to the top bar in 3D (this bar is full): see _set_model_mode
        tm = self.tb_main
        self._tb_main_3d_only = [self._save_view_action, self.act_scene_tb, self.act_merge_tb, self.act_convert_tb]
        self._tb_main_always = []
        spacer = QtWidgets.QWidget()
        spacer.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
        self._tb_main_always.append(tm.addWidget(spacer))
        hint = QtWidgets.QLabel("Drag: orbit · Middle-drag: pan · Wheel: zoom   ")
        hint.setToolTip("Left-drag: orbit · Middle / Alt / Shift + drag: pan · Wheel: zoom · double-click: fit")
        hint.setStyleSheet("color:#999;")
        self._tb_main_3d_only.append(tm.addWidget(hint))
        a = tm.addAction("Clean view")
        a.setToolTip("Only the picture / the 3D view: every bar and panel hidden, the keys keep working;\n"
                     "the timeline comes up at the bottom edge (Tab; Tab or Esc to come back)")
        a.triggered.connect(lambda *_: self.toggle_clean_view())
        self._tb_main_always.append(a)
        a = tm.addAction("Settings")
        a.setToolTip("Images: RAM cache, frame rate and reading threads\n"
                     "3D: background, largest texture size and saved model checks")
        a.setCheckable(True)                               # coloured while Settings is open
        self.act_settings = a
        a.triggered.connect(lambda *_: self._lit("settings", self.show_settings))
        self._tb_main_always.append(a)
        a = tm.addAction(f"About  v{VERSION}")
        a.setToolTip("Version, libraries, license and shortcuts (F1)")
        a.setCheckable(True)
        self.act_about = a
        a.triggered.connect(lambda *_: self._lit("about", self.show_about))
        self._tb_main_always.append(a)
        for a in self._tb_main_3d_only:
            a.setVisible(False)
        self.tb_3d.setVisible(False)
        self.tb_3d2.setVisible(False)

    def _split_sizes(self):
        """Viewer | UV map | check bar: the check bar about 1/5, the UV map half of the rest."""
        W = max(400, self.split.width())
        out = 270 if self.outliner.isVisible() else 0
        chk = 0
        if self.check_bar.isVisible():                    # one width for both tabs (Problems, Budget)
            chk = max(310, min(int(W * 0.24), 400))
        rest = W - chk - out
        uv = rest // 2 if self.uv_panel.isVisible() else 0
        self.split.setSizes([out, rest - uv, uv, chk])

    def toggle_outliner(self, on):
        """The Outliner panel on the left (3D only); remembered."""
        on = bool(on) and self.viewer.model is not None
        self.btn_objects.blockSignals(True)
        self.btn_objects.setChecked(on)
        self.btn_objects.blockSignals(False)
        if self.viewer.model is not None:
            self.settings.setValue("outliner", on)
        if on:
            self.objects_panel.refresh()
            self.outliner.refresh_lods()
        self.outliner.setVisible(on)
        self._split_sizes()

    # ---- LODs: made in the LODs window, or read from a file with ..._LOD0, _LOD1 … objects
    def _lod_note(self):
        """The warning in the view while a LOD other than LOD0 is shown."""
        st = getattr(self, "lod_state", None)
        if not st or not st.get("shown"):
            return ""
        k, tr = st["shown"], st["tris"]
        f = lambda v: f"{v:,}".replace(",", " ")
        return (f"SHOWING LOD{k} of LOD0–{len(tr) - 1}:  {f(tr[k])} triangles (LOD0: {f(tr[0])})  –  "
                "Outliner or Model ▸ LODs and collision… to go back")

    def show_lod_level(self, k):
        st = self.lod_state
        if not st:
            return
        k = max(0, min(int(k), len(st["tris"]) - 1))
        v, r = self.viewer, self.viewer.r3d
        if st["mode"] == "file":                       # all levels are in the model: show one of them
            hid = set()
            for j, ix in enumerate(st["groups"]):
                if j != k:
                    hid.update(ix)
            r.hidden = hid
            self.objects_panel.refresh()
        else:                                          # made here: show that level's meshes instead
            cam = (r.yaw, r.pitch, r.dist, np.array(r.target), r.radius)
            keep = (set(r.hidden), set(r.selected))
            import lods
            mdl = st["base"] if k == 0 else lods.level_model(st["base"], st["levels"][k])
            v.model = mdl
            r.set_model(mdl)
            r.hidden, r.selected = keep
            r.yaw, r.pitch, r.dist, r.target, r.radius = cam
        st["shown"] = k
        self.objects_panel.refresh()
        self.outliner.refresh_lods()
        dlg = getattr(self, "_lod_dlg", None)
        if dlg is not None and dlg.isVisible():
            dlg.sync_from_main()
        self.statusBar().showMessage(f"LOD{k}: {st['tris'][k]:,} triangles".replace(",", " "), 2500)
        v.update()

    # ---- collision shapes (made in the LODs and collision window), listed in the Outliner
    def _rebuild_collision(self):
        """Make the collision again from the model as it is now, with the same settings (after a move)."""
        cs = getattr(self, "coll_state", None)
        if not cs or not cs.get("params") or self.viewer.model is None:
            return
        import collision
        kind, pts, mn = cs["params"]
        try:
            groups = [(n, ix) for n, ix, _t in self.objects_panel.groups]
            shapes = collision.build(self.viewer.model, groups, kind, pts, self.viewer.r3d.hidden, mn)
        except Exception:                                 # noqa: BLE001
            shapes = []
        self.set_collision(shapes, cs["label"], cs["params"])
        dlg = getattr(self, "_lod_dlg", None)
        if dlg is not None:
            dlg.coll = shapes

    def set_collision(self, shapes, label, params=None):
        import collision
        if not shapes:
            self.coll_state = None
        else:
            names = [o.name for o in collision.as_objects(shapes, "")]
            names = [n.replace("__", "_") for n in names]
            old = getattr(self, "coll_state", None)
            show = old["show"] if old else bool(self.settings.value("coll_show", "true") in (True, "true"))
            on = (list(old["on"]) if old and old["label"] == label and len(old["on"]) == len(shapes)
                  else [True] * len(shapes))             # the same shapes again: keep what was unticked
            self.coll_state = {"shapes": list(shapes), "names": names, "on": on, "show": show, "label": label,
                               "params": params or (old.get("params") if old else None)}
        self._collision_lines()
        self.objects_panel.refresh()

    def collision_enabled(self):
        cs = getattr(self, "coll_state", None)
        if not cs:
            return []
        return [s for s, on in zip(cs["shapes"], cs["on"]) if on]

    def show_collision(self, on):
        cs = getattr(self, "coll_state", None)
        if cs:
            cs["show"] = bool(on)
            self.settings.setValue("coll_show", cs["show"])
            self._collision_lines()
            dlg = getattr(self, "_lod_dlg", None)
            if dlg is not None and dlg.isVisible():
                dlg.ck_coll_show.blockSignals(True)
                dlg.ck_coll_show.setChecked(cs["show"])
                dlg.ck_coll_show.blockSignals(False)

    def collision_part_on(self, k, on):
        cs = getattr(self, "coll_state", None)
        if cs and 0 <= k < len(cs["on"]):
            cs["on"][k] = bool(on)
            self._collision_lines()

    def _collision_lines(self):
        import collision
        cs = getattr(self, "coll_state", None)
        shapes = self.collision_enabled() if (cs and cs["show"]) else []
        self.viewer.r3d.collision_lines = collision.lines(shapes) if shapes else None
        self.viewer.update()

    def lod_back_to_base(self):
        """Edits and exports work on the model as opened: a made LOD shown in its place goes back to LOD0."""
        st = self.lod_state
        if st and st["mode"] == "made" and st["shown"] != 0:
            self.show_lod_level(0)
            self.statusBar().showMessage("Back to LOD0 – edits and exports work on the full model", 3000)

    def set_made_lods(self, base, levels, pcts):
        self.lod_state = {"mode": "made", "base": base, "levels": levels, "pcts": list(pcts), "shown": 0,
                          "tris": [sum(len(me.indices) // 3 for me in lv) for lv in levels]}
        self.objects_panel.refresh()
        self.outliner.refresh_lods()

    def _lods_from_file(self, model):
        """Objects named Name_LOD0, Name_LOD1 … (e.g. an exported …_LODs.fbx): the levels of the file."""
        import re
        levels = {}
        for n, ix, _t in self.objects_panel.groups:
            mt = re.search(r"_LOD(\d+)$", n, re.IGNORECASE)
            if not mt:
                return None
            levels.setdefault(int(mt.group(1)), []).extend(ix)
        if len(levels) < 2 or sorted(levels) != list(range(len(levels))):
            return None
        groups = [levels[k] for k in range(len(levels))]
        tris = [sum(len(model.meshes[i].indices) // 3 for i in g) for g in groups]
        return {"mode": "file", "groups": groups, "tris": tris, "shown": 0}

    def toggle_check_panel(self, on):
        if on and self._needs_opencv("Check model"):
            on = False
        on = bool(on) and self.viewer.model is not None
        self.act_check.blockSignals(True)
        self.act_check.setChecked(on)
        self.act_check.blockSignals(False)
        self.check_bar.setVisible(on)
        if on:
            self.check_bar.run(fresh=False)
        else:
            self.viewer.r3d.set_check_highlights([])
            self.viewer.update()
        self._split_sizes()

    def _needs_opencv(self, what):
        """Check model and the UV map draw with OpenCV (an optional part): say so when it is missing."""
        if core.cv2 is not None:
            return False
        QtWidgets.QMessageBox.information(
            self, what, f"{what} needs OpenCV, which comes with the optional parts “3D models” or “Video files”.\n\n"
            "Close EXR View, run install.bat in the EXR View folder, answer N to “Keep these parts?”,\n"
            "choose 3D models, then start EXR View again.")
        return True

    def toggle_uv_panel(self, on):
        if on and self._needs_opencv("UV map"):
            on = False
        on = bool(on) and self.viewer.model is not None
        self.act_uv.blockSignals(True)
        self.act_uv.setChecked(on)
        self.act_uv.blockSignals(False)
        self.uv_panel.setVisible(on)
        if not on:
            self.viewer.r3d.set_heat([])            # the texel density heatmap goes with the panel
            self.viewer.update()
        self._split_sizes()
        if on:
            self.uv_panel.run()

    LINE_COLOURS = [("White", "#d9dee8"), ("Light grey", "#9aa0a8"), ("Dark grey", "#4a4d52"), ("Black", "#000000"),
                    ("Yellow", "#ffd66b"), ("Orange", "#ff9f40"), ("Cyan", "#5fd7ff"), ("Green", "#6bdc7a"),
                    ("Magenta", "#ff6bd6"), ("Red", "#ff5a50")]

    def _line_key(self):
        """Which line colour the Lines button changes: Shaded + Wire has its own."""
        return "swire_col3d" if self.cb_disp3d.currentIndex() == 1 else "line_col3d"

    def _line_default(self, key):
        return "#141417" if key == "swire_col3d" else "#d9dee8"

    SHADE_COLOURS = [("Material colour (from the file)", ""), ("Light grey", "#b8bac0"), ("Mid grey", "#8a8c92"),
                     ("Dark grey", "#55575c"), ("Clay", "#b08a6e"), ("Blue-grey", "#7d8ea3")]

    def _fill_shade_menu(self):
        m = self.shade_menu
        m.clear()
        cur = self.settings.value("shade_col3d", "")
        for label, col in self.SHADE_COLOURS:
            pm = QtGui.QPixmap(12, 12)
            pm.fill(QtGui.QColor(col) if col else QtGui.QColor(0, 0, 0, 0))
            a = m.addAction(QtGui.QIcon(pm), label)
            a.setCheckable(True)
            a.setChecked(cur == col)
            a.triggered.connect(lambda _=False, c=col: self._set_shade_colour(c))
        m.addSeparator()
        a = m.addAction("Other colour…")
        a.triggered.connect(self._pick_shade_colour)

    def _pick_shade_colour(self):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.settings.value("shade_col3d", "") or "#b8bac0"),
                                            self, "Model colour")
        if c.isValid():
            self._set_shade_colour(c.name())

    def _set_shade_colour(self, hexcol, save=True):
        r = self.viewer.r3d
        if hexcol:
            c = QtGui.QColor(hexcol)
            r.shade_color = (c.redF(), c.greenF(), c.blueF())
        else:
            r.shade_color = None
        if save:
            self.settings.setValue("shade_col3d", hexcol or "")
        pm = QtGui.QPixmap(12, 12)
        pm.fill(QtGui.QColor(hexcol) if hexcol else QtGui.QColor(225, 225, 225))
        self.btn_shade3d.setIcon(QtGui.QIcon(pm))
        self.btn_shade3d.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.viewer.update()

    def _fill_lines_menu(self):
        m = self.lines_menu
        m.clear()
        key = self._line_key()
        cur = self.settings.value(key, self._line_default(key)).lower()
        for n, c in self.LINE_COLOURS:
            pm = QtGui.QPixmap(12, 12)
            pm.fill(QtGui.QColor(c))
            a = m.addAction(QtGui.QIcon(pm), n)
            a.setCheckable(True)
            a.setChecked(c.lower() == cur)
            a.triggered.connect(lambda _=False, c=c: self._set_line_colour(c))
        m.addSeparator()
        m.addAction("Other colour…").triggered.connect(self._other_line_colour)

    def _other_line_colour(self):
        key = self._line_key()
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.settings.value(key, self._line_default(key))), self,
                                            "Line colour")
        if c.isValid():
            self._set_line_colour(c.name())

    def _set_line_colour(self, hexcol, save=True, key=None):
        key = key or self._line_key()
        c = QtGui.QColor(hexcol)
        rgb = (c.redF(), c.greenF(), c.blueF())
        if key == "swire_col3d":
            self.viewer.r3d.shaded_wire_color = rgb
        else:
            self.viewer.r3d.line_color = rgb
        if save:
            self.settings.setValue(key, c.name())
        self._update_lines_button()
        self.viewer.update()

    def _update_lines_button(self):
        key = self._line_key()
        pm = QtGui.QPixmap(12, 12)
        pm.fill(QtGui.QColor(self.settings.value(key, self._line_default(key))))
        self.btn_lines3d.setIcon(QtGui.QIcon(pm))
        self.btn_lines3d.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)

    def _apply_3d(self):
        r = self.viewer.r3d
        r.display = self.cb_disp3d.currentIndex()
        self.act_lines3d.setVisible(r.display in (1, 2, 4, 5, 6))  # Shaded + Wire, Wireframe, X-Ray, boxes
        self._update_lines_button()
        r.use_textures = self.act_tex3d.isChecked()
        if r.grid_world != getattr(self, "grid_world", True):
            r.grid_world = getattr(self, "grid_world", True)
            r._grid_dirty = True
        data = self.cb_map3d.currentData()
        picked = self.cb_map3d.currentIndex() != getattr(self, "_map3d_prev", -1)   # a new choice in the list
        if data and data[0] == "__picture__":
            data = self._pick_picture()
        import pbr
        if data and data[0] == "__checker__":              # open the checker window, show the checker
            self.show_checker_settings()
            k = self.cb_map3d.findText(view3d.CHECKER_PREFIX)
            self.cb_map3d.blockSignals(True)
            self.cb_map3d.setCurrentIndex(k if k >= 0 else max(0, getattr(self, "_map3d_prev", 0)))
            self.cb_map3d.blockSignals(False)
            data = self.cb_map3d.currentData()
        if data:
            self._map3d_prev = self.cb_map3d.currentIndex()
            r.map_name, r.tex_chan = data
        elif not self.pbr3d and r.map_name == pbr.PBR_KEY:
            # a model without maps (empty list): the PBR choice must not stay behind, or Textures on
            # would light the model with PBR again although the PBR button is off
            r.map_name, r.tex_chan = "", -1
        # PBR with the UV checker (or a picture) picked in the list: lit by PBR, with it as the base colour
        choice = data[0] if data else ""
        r.pbr_base_map = choice if (self.pbr3d and choice.startswith((view3d.CHECKER_PREFIX,
                                                                    view3d.PICTURE_PREFIX))) else None
        # PBR on: Textures only switches the maps (and the checker) on / off – PBR itself stays on
        r.pbr_maps_off = bool(self.pbr3d and not self.act_tex3d.isChecked())
        if self.pbr3d:
            r.use_textures = True
            r.map_name, r.tex_chan = pbr.PBR_KEY, -1          # PBR button: all maps
            # picking the checker or a picture shows it; Textures can still be switched off afterwards
            if picked and choice.startswith((view3d.CHECKER_PREFIX, view3d.PICTURE_PREFIX)) and \
                    not self.act_tex3d.isChecked():
                self.act_tex3d.blockSignals(True)
                self.act_tex3d.setChecked(True)          # picking the checker shows it
                self.act_tex3d.blockSignals(False)
                r.pbr_maps_off = False
        self.cb_map3d.setEnabled(self.act_tex3d.isChecked() and self.cb_map3d.count() > 1)   # PBR: the checker too
        self.btn_pbr3d.blockSignals(True)
        self.btn_pbr3d.setChecked(self.pbr3d and r.use_textures)
        self.btn_pbr3d.blockSignals(False)
        self.cb_uvset3d.setEnabled(r.use_textures)
        r.show_grid = self.act_grid3d.isChecked()
        r.show_axes = self.act_axes3d.isChecked()
        self.settings.setValue("axes3d", r.show_axes)
        self.settings.setValue("disp3d", r.display)
        self.settings.setValue("tex3d", r.use_textures)
        self.settings.setValue("grid3d", r.show_grid)
        self.viewer.update()
        if self.viewer.model is not None:
            self.refresh_ui()

    def show_pbr_settings(self):
        import pbr
        w = getattr(self, "_pbr_win", None)
        first = w is None
        if w is None:
            w = self._pbr_win = pbr.make_window(self, QtCore, QtWidgets, QtGui)
        w.sync()
        if first or not w.isVisible():
            self._place_pbr_window(w)
        w.show()
        w.raise_()
        w.activateWindow()

    def _place_tool_window(self, w, key):
        """Tool windows of the top bar (Overlays, Any of 27 box points, LODs and collision, Grade, NaN / fireflies, Flicker, Scopes, Notes, Draw, Burn-in; not Metadata,
        which would cover its own fields drawn in that corner):
        the first time in the top-left corner of the view (like PBR settings); moved elsewhere, they open there
        the next time."""
        if getattr(w, "_placed", False):
            return
        w._placed = True
        saved = self.settings.value(f"win_pos_{key}", None)
        pos = None
        if saved:
            try:
                x, y = (int(v) for v in str(saved).split(","))
                pos = QtCore.QPoint(x, y)
                if QtGui.QGuiApplication.screenAt(pos + QtCore.QPoint(40, 20)) is None:
                    pos = None                                   # that screen is gone
            except ValueError:
                pos = None
        if pos is None:                                  # the view starts right of the Outliner when it is open
            pos = self.viewer.mapToGlobal(QtCore.QPoint(12, 12))
        w.move(pos)
        w._pos_saver = _PosSaver(self.settings, f"win_pos_{key}", w)
        w.installEventFilter(w._pos_saver)

    def _place_pbr_window(self, w):
        """Where it was left last time; the first time: the top-left corner of the 3D view."""
        w.adjustSize()
        saved = self.settings.value("pbr_win_pos", None)
        pos = None
        if saved:
            try:
                x, y = (int(v) for v in str(saved).split(","))
                pos = QtCore.QPoint(x, y)
                if QtGui.QGuiApplication.screenAt(pos + QtCore.QPoint(40, 20)) is None:
                    pos = None                                   # that screen is gone
            except ValueError:
                pos = None
        if pos is None:
            pos = self.viewer.mapToGlobal(QtCore.QPoint(12, 12))
        w.move(pos)

    def _model_clicked(self, x, y, ctrl):
        if getattr(self, "_note_pick", None) is not None:   # a note waiting for its point
            self._note_pick_place(x, y)
            return
        if self._face_pick_on():                            # the UV panel picks faces
            self._face_clicked(x, y, ctrl)
            return
        if getattr(self, "pivot_only", False) and self.gizmo.mode == "move" and \
                QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.ShiftModifier:
            self.pivot_to_point(x, y)
            return
        if self.gizmo.mode == "measure":
            mods = QtWidgets.QApplication.keyboardModifiers()
            self.measure_click(x, y, False, bool(mods & QtCore.Qt.AltModifier))
            return
        k = self.viewer.r3d.pick(x, y)
        if k is None:
            if not ctrl:
                self.select_objects(set())
            return
        self._select_mesh(k, ctrl)

    def _select_mesh(self, k, ctrl=False):
        """Select the object that mesh k belongs to (Ctrl: add / remove it)."""
        grp = self.objects_panel.group_of(k)
        if grp is None:
            return
        name, ix = grp
        if ctrl and self.sel_meshes:                       # Ctrl+click: add / remove an object
            ix = set(ix)
            new = (self.sel_meshes - ix) if ix <= self.sel_meshes else (self.sel_meshes | ix)
            names = self.objects_panel.names_of(new)
            self.select_objects(new, names[0] if len(names) == 1 else f"{len(names)} objects")
        else:
            self.select_objects(set(ix), name)

    # ---------- pivots, move to the origin, export
    def set_locks(self, names, kind, on):
        s = self.lock_sel if kind == "sel" else self.lock_move
        if on:
            s.update(names)
        else:
            s.difference_update(names)
        what = "selecting" if kind == "sel" else "moving"
        n = len(set(names))
        self.statusBar().showMessage(f"{n} object(s) " + (f"locked against {what}" if on else f"unlocked for {what}"),
                                     4000)
        self.locks_changed()

    def _locked_meshes(self, names):
        out = set()
        for n, ix, _t in self.objects_panel.groups:
            if n in names:
                out.update(ix)
        return out

    def locks_changed(self):
        r = self.viewer.r3d
        r.pick_skip = self._locked_meshes(self.lock_sel)
        if self.sel_meshes & r.pick_skip:                   # a selected object that is now locked: let go
            keep = self.sel_meshes - r.pick_skip
            names = self.objects_panel.names_of(keep)
            self.select_objects(keep, names[0] if len(names) == 1 else f"{len(names)} objects")
        self.objects_panel.refresh()
        self.viewer.update()

    def _move_groups(self):
        """For moving (gizmo, Ctrl+B, Move to 0,0,0): (groups, note). groups None = the whole model,
        [] = nothing may move. Objects locked against moving are left out."""
        grp = self._edit_groups()
        locked = getattr(self, "lock_move", set())
        m = self.viewer.model
        sk = getattr(m, "skeleton", None) if m is not None else None
        if sk is not None:                                # animated: a character moves as a whole (its skeleton)
            if grp is None:
                if locked:
                    return [], "Some objects are locked against moving – select the objects to move"
                return None, ""
            out, done, k = [], set(), 0
            chars = anim3d.characters(sk)
            for n, ix in grp:
                if n in locked:
                    k += 1
                    continue
                sk_ix = [i for i in ix if i in sk.skins]
                if not sk_ix:
                    out.append((n, ix))
                    continue
                for roots, meshes in chars:
                    if meshes & set(sk_ix) and not (meshes & done):
                        done |= meshes
                        names = {m.meshes[i].name for i in meshes}
                        if names & locked:
                            k += 1
                            continue
                        out.append((n, sorted(meshes)))   # all its parts, around this object's pivot
            if not out:
                return [], "The selected object(s) are locked against moving – click the red lock to unlock"
            return out, (f"{k} locked object(s) left where they are" if k else "")
        if grp is None:
            if locked:
                return [], "Some objects are locked against moving – select the objects to move"
            return None, ""
        ok = [(n, ix) for n, ix in grp if n not in locked]
        k = len(grp) - len(ok)
        if not ok:
            return [], "The selected object(s) are locked against moving – click the red lock to unlock"
        return ok, (f"{k} locked object(s) left where they are" if k else "")

    def _edit_groups(self):
        """[(name, mesh indices)] the pivot commands work on: the selected objects, else None (whole model)."""
        if not self.sel_meshes:
            return None
        return [(n, ix) for n, ix, _t in self.objects_panel.groups if set(ix) <= self.sel_meshes]

    def _single_object(self):
        """The name of the only object, when the model has just one (its pivot = the model's pivot)."""
        g = getattr(self.objects_panel, "groups", None) or []
        return g[0][0] if len(g) == 1 else None

    def _obj_pivot(self, name, ix):
        m = self.viewer.model
        if name not in self.obj_pivots:
            self.obj_pivots[name] = model_export.original_pivot([m.meshes[i] for i in ix])
        return self.obj_pivots[name]

    def _length_text(self, v):
        """A length in model units as text in the units chosen in the toolbar (or 'units')."""
        mpu = self._effective_units()[0]
        if not mpu:
            return f"{model3d.plain_number(v)} units"
        for name, u in model3d.UNIT_CHOICES:            # the unit in use (chosen, or the file's own)
            if abs(mpu - u) / u < 1e-4:
                x = v * mpu / u
                if abs(x) >= 1e5:
                    return model3d.format_length(v * mpu)
                return f"{model3d.plain_number(x)} {name}"
        return model3d.format_length(v * mpu)

    def _obj_frame(self, name, ix):
        """The object's own axes (Local): from the file, turned along when it is rotated."""
        if name not in self.obj_frames:
            m = self.viewer.model
            rot = next((getattr(m.meshes[i], "node_rot", None) for i in ix
                        if getattr(m.meshes[i], "node_rot", None) is not None), None)
            self.obj_frames[name] = gizmo.orthonormal(rot) if rot is not None else np.identity(3)
        return self.obj_frames[name]

    def _geometry_edited(self):
        self._rebuild_collision()                         # the shapes follow the model (Ctrl+B, gizmo …)
        if self.lod_state and self.lod_state["mode"] == "made":     # made from the old shape: gone
            self.lod_state = None
            self.objects_panel.refresh()
            self.outliner.refresh_lods()
        """After a gizmo drag or its undo: bounds, panels and saved checks follow the new vertices."""
        m = self.viewer.model
        m.finish()
        m.edited = True
        r = self.viewer.r3d
        r._grid_dirty = True
        meshcheck.forget()
        self._update_pivot_marks()
        if self.check_bar.isVisible():
            self.check_bar.run(fresh=False)
        if self.uv_panel.isVisible():
            self.uv_panel.run()
        self.viewer.update()

    # ---------- measuring (tape measure in 3D) ----------
    MEASURE_SNAP_PX = 14

    def _measure_point(self, x, y, free=False):
        """The point under (x, y): the nearest corner of the face under the cursor when it is close
        on screen (snapped), else the point on the surface. (point, snapped) or None."""
        r = self.viewer.r3d
        h = r.ray_hit(x, y, skip_locked=False)
        if h is None:                                     # just off the outline: a corner close by
            v = None if free else r.nearest_vertex(x, y, self.MEASURE_SNAP_PX * self.viewer.devicePixelRatioF())
            return (np.array(v, np.float64), True) if v is not None else None
        _k, p, tri = h
        if not free:
            best, bd = None, self.MEASURE_SNAP_PX * self.viewer.devicePixelRatioF()
            for c in tri:
                s = r._project(c)
                if s:
                    dd = float(np.hypot(s[0] - x, s[1] - y))
                    if dd < bd:
                        best, bd = c, dd
            if best is not None:
                return np.array(best, np.float64), True
        return np.array(p, np.float64), False

    def _near_first(self, x, y):
        """Is (x, y) on the first point of the line being drawn (to close it into an area)?"""
        r = self.viewer.r3d
        pth = r.measure_path
        if not pth or len(pth["pts"]) < 3:
            return False
        s = r._project(pth["pts"][0])
        return bool(s) and float(np.hypot(s[0] - x, s[1] - y)) < self.MEASURE_SNAP_PX * self.viewer.devicePixelRatioF()

    def measure_hover(self, x, y, free=False):
        t = getattr(self, "_meas_timer", None)
        if t is None:
            t = self._meas_timer = QtCore.QElapsedTimer()
            t.start()
        elif t.elapsed() < 30:                            # big models: not on every mouse move
            return
        t.restart()
        r = self.viewer.r3d
        if self._near_first(x, y):
            r.measure_hover = (np.array(r.measure_path["pts"][0]), True)
        else:
            r.measure_hover = self._measure_point(x, y, free)
        self.viewer.update()

    def _path_status(self, pth):
        r = self.viewer.r3d
        info = r.path_info(pth)
        if pth["closed"]:
            return f"Area {info['area']}   ·   perimeter {info['total']}" + ("   (not flat: area of its outline)"
                                                                            if not info["flat"] else "")
        seg = info["segs"][-1] if info["segs"] else ""
        return f"Last {seg}" + (f"   ·   total {info['total']} ({len(info['segs'])} parts)"
                                 if len(info["segs"]) > 1 else "")

    def measure_click(self, x, y, chain=False, free=False):
        r = self.viewer.r3d
        r.measures_shown = True
        self._update_measure_button()
        pth = r.measure_path
        if self._near_first(x, y):                        # back on the first point: an area
            pth["closed"] = True
            r.measures.append(pth)
            r.measure_path = None
            self.statusBar().showMessage(self._path_status(pth) + "   – Esc clears all, Ctrl+C copies as text", 20000)
            self.viewer.update()
            return
        hit = self._measure_point(x, y, free)
        if hit is None:
            self.statusBar().showMessage("Click on the model – nothing there to measure", 3000)
            return
        p = hit[0]
        if pth is None:
            r.measure_path = {"pts": [p], "closed": False}
            self.statusBar().showMessage("First point – click the next ones; click the first point again to "
                                         "close an area. Enter / Esc ends the line, Backspace takes a point back.",
                                         10000)
            self.viewer.update()
            return
        if float(np.linalg.norm(p - pth["pts"][-1])) <= 1e-12:
            return
        pth["pts"].append(p)
        self.statusBar().showMessage(self._path_status(pth) + "   – go on clicking; Enter / Esc ends, "
                                     "the first point closes an area, Ctrl+C copies as text", 20000)
        self.viewer.update()

    def measure_finish(self):
        """Enter: end the line being drawn (one point alone is dropped)."""
        r = self.viewer.r3d
        pth = r.measure_path
        if pth is None:
            return False
        r.measure_path = None
        if len(pth["pts"]) >= 2:
            r.measures.append(pth)
            self.statusBar().showMessage(self._path_status(pth) + "   – Ctrl+C copies as text", 15000)
        else:
            self.statusBar().showMessage("Measuring: point cancelled", 3000)
        self.viewer.update()
        return True

    def measure_back(self):
        """Backspace: take the last point of the line being drawn back."""
        r = self.viewer.r3d
        pth = r.measure_path
        if pth is None:
            return
        pth["pts"].pop()
        if not pth["pts"]:
            r.measure_path = None
        self.viewer.update()

    def measure_escape(self):
        r = self.viewer.r3d
        if self.viewer.model is None:
            return
        if self.measure_finish():
            return
        if r.measures:
            r.measures = []
            self.statusBar().showMessage("Measurements cleared – Esc again leaves Measure", 3000)
        elif self.gizmo.mode == "measure":
            self.set_gizmo_mode("select")                 # nothing left to clear: back to Select
            self.statusBar().showMessage("Measure off", 2000)
        self.viewer.update()

    def measure_copy(self):
        r = self.viewer.r3d
        paths = list(r.measures) + ([r.measure_path] if r.measure_path and len(r.measure_path["pts"]) > 1 else [])
        if not paths:
            return False
        lines = []
        for i, pth in enumerate(paths, 1):
            info = r.path_info(pth)
            if pth["closed"]:
                lines.append(f"{i}. Area {info['area']}   perimeter {info['total']}   ({len(info['segs'])} sides)"
                             + ("   not flat: area of its outline" if not info["flat"] else ""))
            elif len(info["segs"]) == 1:
                lines.append(f"{i}. {info['segs'][0]}   ({info['axes']})")
            else:
                lines.append(f"{i}. {' + '.join(info['segs'])} = {info['total']}")
        QtGui.QGuiApplication.clipboard().setText("\n".join(lines))
        self.statusBar().showMessage(f"{len(lines)} measurement(s) copied as text", 3000)
        return True

    def _area_text(self, a):
        """An area in model units² as text: metric ones in mm², cm² or m², whichever reads best."""
        num = model3d.plain_number
        mpu = self._effective_units()[0]
        if not mpu:
            return f"{num(a)} units²"
        m2 = a * mpu * mpu
        name = model3d.unit_label(mpu)
        if name in ("inch", "ft"):
            return f"{num(a * (mpu / dict(model3d.UNIT_CHOICES)[name]) ** 2)} {name}²"
        if m2 >= 1.0:
            return f"{num(m2)} m²"
        if m2 >= 1e-4:
            return f"{num(m2 * 1e4)} cm²"
        return f"{num(m2 * 1e6)} mm²"

    def _volume_text(self, v):
        """A volume in model units³ as text: metric ones in mm³, cm³ or m³, whichever reads best."""
        num = model3d.plain_number
        mpu = self._effective_units()[0]
        if not mpu:
            return f"{num(v)} units³"
        name = model3d.unit_label(mpu)
        if name in ("inch", "ft"):
            return f"{num(v * (mpu / dict(model3d.UNIT_CHOICES)[name]) ** 3)} {name}³"
        m3 = v * mpu ** 3
        if m3 >= 1.0:
            return f"{num(m3)} m³"
        if m3 >= 1e-6:
            return f"{num(m3 * 1e6)} cm³"
        return f"{num(m3 * 1e9)} mm³"

    def _update_measure_button(self):
        b = self.gizmo_btns.get("measure")
        if b is not None:
            hidden = not self.viewer.r3d.measures_shown
            b.setText("Measure (hidden)" if hidden else "Measure")

    def set_gizmo_mode(self, mode):
        if self.viewer.model is None:
            return
        if mode in ("move", "rotate", "scale") and getattr(self.viewer.model, "skeleton", None) is not None:
            self.statusBar().showMessage("Animated model: a character moves, turns and scales as a whole – the "
                                         "animation goes along" + ("; scale is the same on all axes" if mode == "scale"
                                                                   else ""), 5000)
        r = self.viewer.r3d
        if mode not in ("move", "rotate") and getattr(self, "pivot_only", False):
            self.pivot_only = False
            self.statusBar().showMessage("Pivot only: off", 3000)
        if mode != "measure":
            r.measure_hover = None
            self.measure_finish()
        elif self.gizmo.mode == "measure" and (r.measures or r.measure_path):
            self.measure_finish()                         # Measure again: hide / show the measurements
            r.measures_shown = not r.measures_shown
            self._update_measure_button()
            self.statusBar().showMessage("Measurements hidden – press Measure (K) again to see them" if not
                                         r.measures_shown else "Measurements shown", 4000)
            self.viewer.update()
            return
        else:
            r.measures_shown = True
            self._update_measure_button()
            self.statusBar().showMessage("Measure: click points on the model (snaps to corners; Alt: anywhere). "
                                         "Each click goes on from the last point; the first point closes an area. "
                                         "Enter / Esc ends, Measure again hides / shows.", 10000)
        self.gizmo.mode = mode
        for k, b in self.gizmo_btns.items():
            b.setChecked(k == mode)
        self.viewer.update()

    def _fill_model_menu(self, menu):
        menu.clear()
        m = self.viewer.model
        if m is None:
            return
        grp = self._edit_groups()
        who = "whole model" if grp is None else (grp[0][0] if len(grp) == 1 else f"{len(grp)} selected objects")
        # the shortcut is only written in the menu (\t): a real one here would clash with the window's own
        hdr = menu.addAction(f"Pivot – {who}")
        hdr.setEnabled(False)
        sk_ = getattr(m, "skeleton", None)                    # animated: the skeleton places its parts
        locked = False                                    # animated characters move as a whole (2.47)
        first = len(menu.actions())
        for key, label in model_export.PIVOTS:
            a = menu.addAction("    " + label)
            a.triggered.connect(lambda _=False, k=key: self.set_pivot(k))
        menu.addAction("    Any of 27 box points…\tShift+P").triggered.connect(self.show_pivot_grid)
        a = menu.addAction("    Move the pivot by hand (gizmo moves the pivot only)\tInsert")
        a.setCheckable(True)
        a.setChecked(bool(getattr(self, "pivot_only", False)))
        a.toggled.connect(self.toggle_pivot_only)
        menu.addSeparator()
        a = menu.addAction(f"Move to 0, 0, 0  ({who}: pivot to the origin)")
        a.triggered.connect(self.move_to_origin)
        a = menu.addAction(f"Drop to origin – {who}  (pivot to the bottom, move to 0, 0, 0, reset transforms)\tCtrl+B")
        a.triggered.connect(self.drop_to_origin)
        a = menu.addAction(f"Restore transforms – {who}  (undo only Move / Rotate / Scale / Drop, keep the rest)"
                           "\tAlt+B")
        a.triggered.connect(self.restore_transforms)
        if locked:
            for x in menu.actions()[first:]:
                if not x.isSeparator():
                    x.setEnabled(False)
            note = menu.addAction("    (animated parts: the animation places them – select a still object)")
            note.setEnabled(False)
        a = menu.addAction("Show pivots\tP")
        a.setCheckable(True)
        a.setChecked(self.show_pivots)
        a.toggled.connect(self._toggle_pivots)
        menu.addSeparator()
        a = menu.addAction("Undo\tCtrl+Z")
        a.setEnabled(bool(self.edit_undo))
        a.triggered.connect(self.undo_edit)
        a = menu.addAction("Redo\tCtrl+Y")
        a.setEnabled(self._redo_valid())
        a.triggered.connect(self.redo_edit)
        menu.addAction("Why and how to fix – preparing a model…").triggered.connect(self.show_model_guide)
        a = menu.addAction("Back to the file (reload)")
        a.setEnabled(bool(getattr(m, "edited", False)))
        a.triggered.connect(lambda: self._reopen_model(m.path))
        mid = next((getattr(m.meshes[i], "merge_id", None) for i in sorted(self.sel_meshes) if i < len(m.meshes)
                    and getattr(m.meshes[i], "merge_id", None)), None)
        import merge3d
        cur_mode = merge3d.part_mode(m, mid) if mid else None
        if cur_mode is not None:
            menu.addSeparator()
            mm = menu.addMenu("Merged animation – when it ends")
            for k_, lab in (("hold", "Hold its last pose"), ("loop", "Loop"), ("pingpong", "Ping-Pong")):
                x = mm.addAction(lab)
                x.setCheckable(True)
                x.setChecked(cur_mode == k_)
                x.triggered.connect(lambda _=False, k=k_, mid_=mid: self.set_merged_after(mid_, k))
        menu.addSeparator()
        nmiss = sum(len(getattr(mt, "missing", {})) for mt in m.materials)
        menu.addAction("Textures…  (find missing, set maps)" + (f"  –  {nmiss} missing" if nmiss else "")
                       + "\tCtrl+Shift+X").triggered.connect(self.show_textures)
        menu.addAction("Make PBR maps from the colour texture…  (Normal, Height, AO, Roughness)").triggered.connect(
            self.show_pbrgen)
        a_rc = menu.addAction("Retopo: result ↔ original  (quick comparison)\tAlt+R")
        a_rc.setEnabled(bool(self._retopo_pairs()))
        a_rc.triggered.connect(self.toggle_retopo_compare)
        menu.addAction(("Collision…  (animated model: no LODs)" if getattr(m, "skeleton", None) is not None else
                        "LODs and collision…  (for Unreal, Unity …)") + "\tCtrl+Shift+L").triggered.connect(self.show_lods)


    def _sync_snap_button(self):
        """Snap is coloured while any snap is on; its tooltip says which."""
        b = getattr(self, "btn_snap", None)
        if b is None:
            return
        on = []
        if self.btn_snap_grid.isChecked():
            on.append("grid")
        if self.btn_snap_vertex.isChecked():
            on.append("vertices")
        if self.btn_snap_angle.isChecked():
            on.append(f"{self.angle_step}°")
        if self.btn_snap_scale.isChecked():
            on.append(f"{self.scale_step} %")
        b.blockSignals(True)
        b.setChecked(bool(on))
        b.blockSignals(False)
        b.setText("Snap" + (f" ({len(on)})" if on else ""))
        b.setToolTip("Snapping for the gizmo – on: " + (", ".join(on) if on else "none") +
                     "\nGrid steps, vertices (V), rotate in steps, scale in steps")

    def _fill_snap_menu(self):
        m = self.snap_menu
        m.clear()
        for text, btn in (("Move in grid steps", self.btn_snap_grid), ("Snap to vertices\tV", self.btn_snap_vertex)):
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(btn.isChecked())
            a.setToolTip(btn.toolTip())
            a.triggered.connect(lambda on, btn=btn: btn.setChecked(on))
        m.addSeparator()
        for kind, btn, steps, unit, label in (("angle", self.btn_snap_angle, gizmo.ANGLE_STEPS, "°", "Rotate in steps"),
                                              ("scale", self.btn_snap_scale, gizmo.SCALE_STEPS, " %", "Scale in steps")):
            cur = self.angle_step if kind == "angle" else self.scale_step
            a = m.addAction(f"{label} of {cur}{unit}")
            a.setCheckable(True)
            a.setChecked(btn.isChecked())
            a.triggered.connect(lambda on, btn=btn: btn.setChecked(on))
            sub = m.addMenu(f"    {label.split()[0]} step")
            grp = QtGui.QActionGroup(sub)
            for st in steps:
                x = sub.addAction(f"{st}{unit}")
                x.setCheckable(True)
                x.setChecked(st == cur)
                grp.addAction(x)
                x.triggered.connect(lambda _=False, k=kind, st=st, btn=btn, u=unit:
                                    (self._set_step(k, st, btn, u), self._sync_snap_button()))

    # ---------- PBR (all maps lit by an HDRI) ----------
    def toggle_pbr(self, on=None):
        """PBR button / L: all maps at once, lit by an HDRI – or back to one map."""
        if self.viewer.model is None:
            return
        self.pbr3d = (not self.pbr3d) if on is None else bool(on)
        self.settings.setValue("map3d_pbr", self.pbr3d)
        # PBR is the lighting only: Textures stays as you set it (off: the material colours, lit by the HDRI)
        self._apply_3d()
        self.statusBar().showMessage(("PBR: lit by " + self.viewer.r3d.pbr.env_name +
                                      (" – with all maps" if self.act_tex3d.isChecked() else
                                       " – material colours (Textures off)"))
                                     if self.pbr3d else "PBR off – the list shows one map", 3000)

    def toggle_hdri_bg(self):
        """Shift+L: the HDRI behind the model (PBR)."""
        if self.viewer.model is None:
            return
        import pbr
        pb = self.viewer.r3d.pbr
        pb.show_bg = not pb.show_bg
        if pb.show_bg and not self.pbr3d:
            self.toggle_pbr(True)
        pbr.save_settings(pb, self.settings)
        self._pbr_sync()
        self.statusBar().showMessage("HDRI behind the model " + ("on" if pb.show_bg else "off"), 2000)

    def _pbr_sync(self):
        w = getattr(self, "_pbr_win", None)
        if w is not None:
            w.sync()
        self.viewer.update()

    def _pbr_set(self, **kw):
        import pbr
        pb = self.viewer.r3d.pbr
        for k, v in kw.items():
            if k == "ground":
                pb.set_ground(v)
            else:
                setattr(pb, k, v)
        if not self.pbr3d:
            self.toggle_pbr(True)
        pbr.save_settings(pb, self.settings)
        self._pbr_sync()

    def _pbr_env(self, path):
        import pbr
        pb = self.viewer.r3d.pbr
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            pb.set_env(path)
        except Exception as ex:                                # noqa: BLE001
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, "HDRI", f"Could not read the HDRI:\n{ex}")
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        if path:
            pbr.remember_hdri(self.settings, path)
        if not self.pbr3d:
            self.toggle_pbr(True)
        pbr.save_settings(pb, self.settings)
        self._pbr_sync()

    def _fill_pbr_menu(self):
        import pbr
        m = self.pbr_menu
        m.clear()
        pb = self.viewer.r3d.pbr
        a = m.addAction("PBR on\tL")
        a.setCheckable(True)
        a.setChecked(self.pbr3d)
        a.triggered.connect(lambda on: self.toggle_pbr(on))
        m.addAction("PBR settings…  (exposure, turn the light, blur …)").triggered.connect(self.show_pbr_settings)
        m.addSeparator()
        a = m.addAction("HDRI behind the model\tShift+L")
        a.setCheckable(True)
        a.setChecked(pb.show_bg)
        a.triggered.connect(lambda on: self._pbr_set(show_bg=on))
        a = m.addAction("Ground – soft shadow, no light from below")
        a.setCheckable(True)
        a.setChecked(pb.ground)
        a.triggered.connect(lambda on: self._pbr_set(ground=on))
        a = m.addAction("    Ground floor seen in the HDRI (off: shadow only)")
        a.setCheckable(True)
        a.setChecked(pb.ground_floor)
        a.setEnabled(pb.ground)
        a.triggered.connect(lambda on: self._pbr_set(ground_floor=on))
        m.addSection("Light (HDRI)")
        grp = QtGui.QActionGroup(m)
        for name, path in [("Studio (built in)", "")] + [(os.path.basename(p_), p_) for p_ in pbr.recent_hdris(self.settings)]:
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(os.path.normcase(pb.env_path or "") == os.path.normcase(path))
            if path:
                a.setToolTip(path)
            grp.addAction(a)
            a.triggered.connect(lambda _=False, p_=path: self._pbr_env(p_))
        m.addAction("Load HDRI…").triggered.connect(
            lambda: (lambda p_: p_ and self._pbr_env(p_))(pbr.choose_hdri(self, self.settings, pb)))
        m.addSection("Normal map")
        grp2 = QtGui.QActionGroup(m)
        for name, k in (("Auto – by the name (_GL / _DX)", "auto"), ("OpenGL (+Y) – Blender, Substance, glTF", "gl"),
                        ("DirectX (−Y) – Unreal, 3ds Max", "dx")):
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(pb.normal_mode == k)
            grp2.addAction(a)
            a.triggered.connect(lambda _=False, k=k: self._pbr_set(normal_mode=k))

    def _snap_button(self, kind, steps, unit, tip):
        b = QtWidgets.QToolButton()
        b.setCheckable(True)
        b.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        on = self.snap_angle if kind == "angle" else self.snap_scale
        step = self.angle_step if kind == "angle" else self.scale_step
        b.setChecked(on)
        b.setText(f"Snap {step}{unit}")
        b.setToolTip(f"{tip} … (the arrow chooses the step)")
        menu = QtWidgets.QMenu(b)
        for s in steps:
            a = menu.addAction(f"{s}{unit}")
            a.triggered.connect(lambda _=False, s=s: self._set_step(kind, s, b, unit))
        b.setMenu(menu)
        b.toggled.connect(lambda v: self._set_snap("snap_angle" if kind == "angle" else "snap_scale", v))
        return b

    def _set_step(self, kind, s, btn, unit):
        if kind == "angle":
            self.angle_step = s
        else:
            self.scale_step = s
        self.settings.setValue(f"{kind}_step", s)
        btn.setText(f"Snap {s}{unit}")
        btn.setChecked(True)

    def _set_snap(self, key, on):
        setattr(self, key, bool(on))
        self.settings.setValue(key, bool(on))

    def _gizmo_axes_changed(self, i):
        self.gizmo_local = i == 1
        self.settings.setValue("gizmo_local", self.gizmo_local)
        self.viewer.update()

    def _toggle_pivots(self, on):
        self.show_pivots = bool(on)
        self.settings.setValue("show_pivots", self.show_pivots)
        self._update_pivot_marks()
        self.statusBar().showMessage("Pivots shown (P hides them)" if self.show_pivots else "Pivots hidden", 2500)

    def _update_pivot_marks(self):
        """The pivots drawn in the view: of the selected objects, else of the whole model."""
        self._refresh_since_later()
        r = self.viewer.r3d
        marks = []
        if self.show_pivots and self.viewer.model is not None:
            grp = self._edit_groups()
            turned = getattr(self, "pivot_turned", set())
            if grp is None:
                single = self._single_object()
                fr = self.obj_frames.get(single) if single in turned else (
                    self.model_frame if turned and not np.allclose(self.model_frame, np.identity(3)) else None)
                marks.append((np.asarray(self.model_pivot), "pivot", fr))
            else:
                for n, ix in grp[:50]:
                    marks.append((np.asarray(self._obj_pivot(n, ix)), n if len(grp) > 1 else "pivot",
                                  self.obj_frames.get(n) if n in turned else None))
        r.pivot_marks = marks
        self.viewer.update()

    def _anim_locked(self):
        """Animated model: pivots, Move to 0, 0, 0 and Drop to origin are off – the skeleton places the mesh on
        every frame, so such changes would not stay. True (with a note) when locked."""
        return False                                      # since 2.47 animated characters move as a whole

    def set_pivot(self, which):
        if self._anim_locked():
            return
        self.lod_back_to_base()
        m = self.viewer.model
        r = self.viewer.r3d
        grp = self._edit_groups()
        self.edit_undo.append(("pivot", dict(self.obj_pivots), self.model_pivot.copy(), None))
        single = self._single_object()
        if grp is None:
            meshes = [me for k, me in enumerate(m.meshes) if k not in r.hidden] or m.meshes
            self.model_pivot = np.zeros(3) if which == "origin" else (
                model_export.original_pivot(m.meshes) if (which == "original" and single) else
                model_export.original_pivot(m.meshes) * 0 if which == "original" else
                model_export.anchor(meshes, which, r.z_up))
            if single:                                # one object: the model's pivot is the object's
                self.obj_pivots[single] = np.array(self.model_pivot, np.float64)
        else:
            for n, ix in grp:
                ms = [m.meshes[i] for i in ix]
                self.obj_pivots[n] = np.zeros(3) if which == "origin" else (
                    model_export.original_pivot(ms) if which == "original" else model_export.anchor(ms, which, r.z_up))
            if single and single in self.obj_pivots:
                self.model_pivot = np.array(self.obj_pivots[single], np.float64)
        if not self.show_pivots:
            self.show_pivots = True
        self._update_pivot_marks()
        self.last_box_pivot = which if which.startswith("box:") else None
        self.statusBar().showMessage(f"Pivot: {model_export.pivot_name(which)}", 4000)
        dlg = getattr(self, "_pivot_grid", None)
        if dlg is not None and dlg.isVisible():
            dlg.mark()

    def toggle_pivot_only(self, on=None):
        """Insert: the Move gizmo moves only the pivot (the geometry stays); Shift+click on the model
        puts the pivot on that point (snapping to corners)."""
        if on is not False and not getattr(self, "pivot_only", False) and self._anim_locked():
            return
        if self.viewer.model is None:
            return
        self.pivot_only = (not getattr(self, "pivot_only", False)) if on is None else bool(on)
        if self.pivot_only:
            self.lod_back_to_base()
            if self.gizmo.mode not in ("move", "rotate"):
                self.set_gizmo_mode("move")
            if not self.show_pivots:
                self.show_pivots = True
                self._update_pivot_marks()
            self.statusBar().showMessage("Pivot only: Move (W) moves the pivot (centre circle: freely; grid / vertex "
                                         "snap work), Rotate (E) turns its axes; Shift+click puts it on a point of "
                                         "the model. Insert again ends it; Ctrl+Z undoes.", 12000)
        else:
            self.statusBar().showMessage("Pivot only: off – the gizmo moves the geometry again", 4000)
        self.viewer.update()

    def pivot_to_point(self, x, y):
        """Shift+click while moving the pivot by hand: the pivot goes to that point of the model."""
        if self._anim_locked():
            return
        hit = self._measure_point(x, y)
        if hit is None:
            self.statusBar().showMessage("Shift+click on the model to put the pivot there", 3000)
            return
        p = hit[0]
        self.edit_undo.append(("pivot", dict(self.obj_pivots), self.model_pivot.copy(), None))
        grp = self._edit_groups()
        single = self._single_object()
        if grp is None:
            self.model_pivot = np.array(p, np.float64)
            if single:
                self.obj_pivots[single] = np.array(p, np.float64)
        else:
            for n, _ix in grp:
                self.obj_pivots[n] = np.array(p, np.float64)
            if single and single in self.obj_pivots:
                self.model_pivot = np.array(self.obj_pivots[single], np.float64)
        self._update_pivot_marks()
        self.viewer.update()
        self.statusBar().showMessage("Pivot put " + ("on a corner" if hit[1] else "on the surface")
                                     + " – Ctrl+Z undoes", 4000)

    def _refresh_since_later(self):
        """Since opening in Check model follows pivot changes too (soon, not on every gizmo step)."""
        if not self.check_bar.isVisible():
            return
        tm = getattr(self, "_since_timer", None)
        if tm is None:
            tm = self._since_timer = QtCore.QTimer(self)
            tm.setSingleShot(True)
            tm.timeout.connect(self._refresh_since)
        tm.start(250)

    def _refresh_since(self):
        cb = self.check_bar
        if self.viewer.model is None or not cb.isVisible() or not cb.checks:
            return
        try:
            cb._show_since(self.viewer.model, getattr(self, "sel_meshes", set()))
            if cb.tabs.currentIndex() == 1:
                cb.budget.refresh()
        except Exception:                                 # noqa: BLE001
            pass

    def show_convert(self):
        """Convert a folder of 3D models to another format, in one go."""
        import convert
        dlg = getattr(self, "_convert_dlg", None)
        if dlg is None or not dlg.isVisible():
            dlg = self._convert_dlg = convert.make_dialog(self, QtCore, QtWidgets, QtGui)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def show_pivot_grid(self):
        """Shift+P: a small window with the 27 points of the bounding box (corners, edge middles, face
        centres, centre) – a click puts the pivot there, for the selected objects or the whole model."""
        if self._anim_locked():
            return
        if self.viewer.model is None:
            return
        dlg = getattr(self, "_pivot_grid", None)
        if dlg is None:
            dlg = self._pivot_grid = PivotGridDialog(self)
            self._place_tool_window(dlg, "pivot_grid")
        dlg.mark()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def drop_to_origin(self):
        """Ctrl+B: pivot to the lowest point (centre of the base), move to 0, 0, 0 and reset the transforms
        (the object's own axes become the world axes) – for the selected objects (each), else the whole model.
        One step for Undo."""
        if self._anim_locked():
            return
        self.lod_back_to_base()
        m = self.viewer.model
        if m is None:
            return
        r = self.viewer.r3d
        grp, note = self._move_groups()
        if grp == []:
            self.statusBar().showMessage(note, 5000)
            return
        if grp is None:
            parts = [(None, [k for k in range(len(m.meshes))])]
        else:
            parts = [(n, list(ix)) for n, ix in grp]
        idx = sorted({i for _n, ix in parts for i in ix})
        snap = {i: (m.meshes[i].positions.astype(np.float64).copy(), m.meshes[i].normals.astype(np.float64).copy(),
                    None if m.meshes[i].edges is None else m.meshes[i].edges.astype(np.float64).copy(),
                    None if getattr(m.meshes[i], "node_pivot", None) is None else np.array(m.meshes[i].node_pivot))
                for i in idx}
        sk = getattr(m, "skeleton", None)
        psnap = anim3d.place_snapshot(sk, anim3d.roots_of(sk, idx)) if sk is not None else None
        self.edit_undo.append(("xform", snap, (dict(self.obj_pivots), np.array(self.model_pivot)),
                               dict(self.obj_frames), psnap, self._xf_snapshot(idx)))
        self._drop_parts(parts)
        r.set_check_highlights([])
        r.set_heat([])
        self._geometry_edited()
        r.fit()
        self.viewer.update()
        who = "the whole model" if grp is None else (grp[0][0] if len(grp) == 1 else f"{len(grp)} objects")
        self.statusBar().showMessage(f"Dropped to the origin: {who} – pivot at the bottom, at 0, 0, 0, transforms "
                                     "reset (Ctrl+Z undoes)" + (f"  ·  {note}" if note else ""), 6000)

    def _drop_parts(self, parts):
        """Drop to origin of [(name or None, mesh indices)] – no Undo step (the callers keep one)."""
        m = self.viewer.model
        r = self.viewer.r3d
        sk = getattr(m, "skeleton", None)
        idx = sorted({i for _n, ix in parts for i in ix})
        for name, ix in parts:
            meshes = [m.meshes[i] for i in ix]
            for i in ix:
                m.meshes[i].xf_dropped = True             # Restore transforms drops it again
            if sk is not None and any(i in sk.skins for i in ix):
                # animated: the bottom centre as the take's FIRST frame has it (a walk may start far away)
                ixs = [i for i in ix if name is not None or i not in r.hidden] or ix
                pts = [anim3d.first_frame_points(sk, m, [i for i in ixs if i in sk.skins], self.anim_bar.anim())]
                pts += [m.meshes[i].positions for i in ixs if i not in sk.skins and len(m.meshes[i].positions)]
                P = np.concatenate(pts).astype(np.float64)
                up = 2 if r.z_up else 1
                piv = (P.min(0) + P.max(0)) / 2.0
                piv[up] = P[:, up].min()
                still = self._place_animated(ix, _translate4(-piv))
                self._xf_conj([i for i in ix if i not in still], _translate4(-piv))
                meshes = [m.meshes[i] for i in still]
            elif name is None:                            # the whole model: its base (shown objects)
                shown = [me for k, me in enumerate(m.meshes) if k not in r.hidden] or meshes
                piv = model_export.anchor(shown, "bottom", r.z_up)
            else:
                piv = model_export.anchor(meshes, "bottom", r.z_up)
            model_export.move_meshes(meshes, -piv)
            self._xf_conj([i for i in ix if m.meshes[i] in meshes], _translate4(-piv))
            for me in meshes:                             # reset transforms: at the origin, world axes
                if not hasattr(me, "xf_node0"):           # Restore transforms brings these back
                    me.xf_node0 = (None if getattr(me, "node_pivot", None) is None else np.array(me.node_pivot),
                                   None if getattr(me, "node_rot", None) is None else np.array(me.node_rot))
                me.node_pivot = np.zeros(3)
                me.node_rot = np.identity(3)
            if name is None:
                self.model_pivot = np.zeros(3)
                for n, gix, _t in self.objects_panel.groups:
                    gm = [m.meshes[i] for i in gix]
                    self.obj_pivots[n] = model_export.original_pivot(gm)   # their pivots go along (now 0)
                    self.obj_frames[n] = np.identity(3)
            else:
                self.obj_pivots[name] = np.zeros(3)
                self.obj_frames[name] = np.identity(3)
        r.dirty_meshes |= set(idx)

    def move_to_origin(self):
        """Move the whole model (or each selected object) so its pivot is at 0, 0, 0."""
        if self._anim_locked():
            return
        self.lod_back_to_base()
        m = self.viewer.model
        grp, note = self._move_groups()
        if grp == []:
            self.statusBar().showMessage(note, 5000)
            return
        moves = []
        if grp is None:
            off = -np.asarray(self.model_pivot, np.float64)
            moves.append((list(range(len(m.meshes))), off))
        else:
            for n, ix in grp:
                moves.append((list(ix), -np.asarray(self._obj_pivot(n, ix), np.float64)))
        if all(not np.any(o) for _ix, o in moves):
            self.statusBar().showMessage("Already at 0, 0, 0", 4000)
            return
        self.edit_undo.append(("move", dict(self.obj_pivots), self.model_pivot.copy(), moves))
        self._apply_moves(moves, grp is None)
        self.statusBar().showMessage((f"{note}  ·  " if note else "") + "Moved to 0, 0, 0 – Model ▸ Export… saves it; Undo (Ctrl+Z) or "
                                     "Back to the file undoes it", 6000)

    def _apply_moves(self, moves, whole, sign=1.0):
        m = self.viewer.model
        for ix, off in moves:
            still = self._place_animated(ix, _translate4(sign * off))
            model_export.move_meshes([m.meshes[i] for i in still], sign * off)
            self._xf_conj(ix, _translate4(sign * off))  # kept by Restore transforms (not a Move)
            if whole:
                self.model_pivot = self.model_pivot + sign * off
                for n in list(self.obj_pivots):
                    self.obj_pivots[n] = self.obj_pivots[n] + sign * off
            else:
                for n, gix, _t in self.objects_panel.groups:
                    if set(gix) == set(ix) and n in self.obj_pivots:
                        self.obj_pivots[n] = self.obj_pivots[n] + sign * off
                if self._single_object():             # one object: the model's pivot goes along
                    self.model_pivot = self.model_pivot + sign * off
        self._model_geometry_changed(refit=whole)

    def _drop_on_open(self, model):
        if self.viewer.model is not model:
            return
        self.select_objects(set())
        self.drop_to_origin()
        model.edited = False                              # opened like this: nothing to save yet
        self.statusBar().showMessage("Animated model dropped to the origin (Settings ▸ Animated) – Ctrl+Z undoes it",
                                     6000)

    def _xf_add(self, ix, X):
        """Keep what Move / Rotate / Scale / Drop to origin did to each mesh (Restore transforms undoes it)."""
        m = self.viewer.model
        for i in ix:
            if i < len(m.meshes):
                me = m.meshes[i]
                me.xf = np.asarray(X, np.float64) @ getattr(me, "xf", np.identity(4))

    def _xf_conj(self, ix, T):
        """A placement that Restore transforms keeps (Drop to origin, Move to 0, 0, 0): the moves made before
        are seen from the new place (T·X·T⁻¹), so taking them back leaves the object where T put it."""
        m = self.viewer.model
        Ti = np.linalg.inv(T)
        for i in ix:
            if i < len(m.meshes):
                me = m.meshes[i]
                X = getattr(me, "xf", None)
                if X is not None:
                    me.xf = T @ X @ Ti

    def _xf_snapshot(self, ix):
        m = self.viewer.model
        return {i: (np.array(getattr(m.meshes[i], "xf", np.identity(4))), getattr(m.meshes[i], "xf_dropped", False))
                for i in ix if i < len(m.meshes)}

    def restore_transforms(self):
        """Model ▸ Restore transforms: only what Move / Rotate / Scale, Drop to origin and Move to 0, 0, 0 did
        is taken back (the selected objects, else all) – other changes (Retopo, UVs, fixes …) stay."""
        m = self.viewer.model
        if m is None:
            return
        grp, _note = self._move_groups()
        ix = sorted(set(range(len(m.meshes)))) if grp in (None, []) and not self.sel_meshes else \
            sorted({i for _n, gix in (grp or []) for i in gix})
        todo = [i for i in ix if not np.allclose(getattr(m.meshes[i], "xf", np.identity(4)), np.identity(4),
                                                 atol=1e-9)]
        if not todo:
            self.statusBar().showMessage("Nothing to restore – not moved, turned or scaled since opening", 4000)
            return
        self.lod_back_to_base()
        sk = getattr(m, "skeleton", None)
        snap = {i: (m.meshes[i].positions.astype(np.float64).copy(), m.meshes[i].normals.astype(np.float64).copy(),
                    None if m.meshes[i].edges is None else m.meshes[i].edges.astype(np.float64).copy(),
                    None if getattr(m.meshes[i], "node_pivot", None) is None else np.array(m.meshes[i].node_pivot))
                for i in todo}
        psnap = anim3d.place_snapshot(sk, anim3d.roots_of(sk, todo)) if sk is not None else None
        self.edit_undo.append(("xform", snap, (dict(self.obj_pivots), np.array(self.model_pivot)),
                               dict(self.obj_frames), psnap, self._xf_snapshot(todo)))
        done = set()
        if sk is not None:                                # characters: their placement taken back
            for roots, meshes in anim3d.characters(sk):
                mine = [i for i in todo if i in meshes]
                if not mine:
                    continue
                inv = np.linalg.inv(getattr(m.meshes[mine[0]], "xf"))
                anim3d.place_apply(sk, anim3d.place_snapshot(sk, roots), inv)
                for i in meshes:
                    m.meshes[i].xf = np.identity(4)
                done |= set(meshes)
            self.anim_bar.apply()
        for i in todo:
            if i in done:
                continue
            me = m.meshes[i]
            inv = np.linalg.inv(me.xf)
            R, tt = inv[:3, :3], inv[:3, 3]
            me.positions = np.ascontiguousarray(me.positions.astype(np.float64) @ R.T + tt, np.float32)
            nn = me.normals.astype(np.float64) @ np.linalg.inv(R)
            me.normals = np.ascontiguousarray(nn / np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-30),
                                              np.float32)
            if me.edges is not None:
                me.edges = np.ascontiguousarray(me.edges.astype(np.float64) @ R.T + tt, np.float32)
            n0 = getattr(me, "xf_node0", None)
            if n0 is not None:
                me.node_pivot, me.node_rot = n0
                del me.xf_node0
            elif getattr(me, "node_pivot", None) is not None:
                me.node_pivot = np.asarray(me.node_pivot) @ R.T + tt
            me.xf = np.identity(4)
            self.viewer.r3d.dirty_meshes.add(i)
        names = {m.meshes[i].name for i in todo}
        for n, gix, _t in self.objects_panel.groups:     # pivots and axes as the file has them again
            if n in names:
                self.obj_pivots[n] = model_export.original_pivot([m.meshes[i] for i in gix])
                self.obj_frames.pop(n, None)
        if self._single_object():
            self.model_pivot = np.array(self.obj_pivots[self._single_object()], np.float64)
        elif not self.sel_meshes:
            self.model_pivot = np.zeros(3)
        # dropped to the origin before: it stays there (pivot under the feet), only turned / scaled back
        if any(getattr(m.meshes[i], "xf_dropped", False) for i in todo):
            if not self.sel_meshes and all(getattr(me, "xf_dropped", False) for me in m.meshes):
                self._drop_parts([(None, list(range(len(m.meshes))))])
            else:
                parts, seen = [], set()
                for n, gix in (self._move_groups()[0] or [(g[0], g[1]) for g in self.objects_panel.groups]):
                    gix = [i for i in gix if i in todo or i in done]
                    if gix and any(getattr(m.meshes[i], "xf_dropped", False) for i in gix) and not seen & set(gix):
                        seen |= set(gix)
                        parts.append((n, gix))
                if parts:
                    self._drop_parts(parts)
            for i in todo:
                m.meshes[i].xf = np.identity(4)
        self._update_pivot_marks()
        self._geometry_edited()
        self.viewer.update()
        self.statusBar().showMessage(f"Transforms restored: {len(names)} object(s) as in the file – other changes "
                                     "kept (Ctrl+Z undoes)", 6000)

    def _place_animated(self, ix, P):
        """Animated model: the characters among these meshes are placed by P (their top nodes and keys, so
        the animation goes along); the still meshes among them are returned for the caller to move."""
        m = self.viewer.model
        sk = getattr(m, "skeleton", None) if m is not None else None
        if sk is None:
            return list(ix)
        skinned = [i for i in ix if i in sk.skins]
        roots = anim3d.roots_of(sk, skinned)
        if roots:
            anim3d.place_apply(sk, anim3d.place_snapshot(sk, roots), P)
            self.anim_bar.apply()
        return [i for i in ix if i not in sk.skins]

    def _model_geometry_changed(self, refit=False):
        self._rebuild_collision()                         # the shapes follow the model
        if self.lod_state and self.lod_state["mode"] == "made":     # made from the old shape: gone
            self.lod_state = None
            self.objects_panel.refresh()
            self.outliner.refresh_lods()
        m = self.viewer.model
        r = self.viewer.r3d
        m.finish()
        m.edited = True
        r.pbr.shadow_dirty = True                         # the ground shadow follows new sizes / parts
        r._release()
        r.pending_upload = True
        r._grid_dirty = True
        r.set_check_highlights([])
        r.set_heat([])
        meshcheck.forget()
        if refit:
            r.fit()
        self._update_pivot_marks()
        if self.check_bar.isVisible():
            self.check_bar.run(fresh=False)
        if self.uv_panel.isVisible():
            self.uv_panel.run()
        self.viewer.update()

    def fix_model(self, which):
        """Check model ▸ Fix: simple repairs on the selected objects (else the whole model); one Undo step."""
        import meshfix
        self.lod_back_to_base()
        m = self.viewer.model
        if m is None:
            return
        if getattr(m, "skeleton", None) is not None:      # animated: only fixes that keep every vertex
            which = [w for w in which if w not in ("smallparts", "unused")]
            if not which:
                self.statusBar().showMessage("Animated model: fixes that remove vertices are off", 5000)
                return
            self.anim_bar.go_rest("Fix")
        idx = sorted(self.sel_meshes) if self.sel_meshes else list(range(len(m.meshes)))
        snap = {i: meshfix.snapshot(m.meshes[i]) for i in idx}
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            counts = meshfix.run([m.meshes[i] for i in idx], which)
        except Exception as ex:                          # noqa: BLE001
            for i, s in snap.items():
                meshfix.restore(m.meshes[i], s)
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"The fix failed (nothing was changed):\n{ex}")
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        text = meshfix.summary(counts)
        if not any(counts.values()):
            if "unused" in which and not self.sel_meshes and not getattr(m, "loose_removed", False):
                m.loose_removed = True                    # the file has them, the loaded model does not
                meshcheck.forget()
                if self.check_bar.isVisible():
                    self.check_bar.run(fresh=False)
                text = "The loaded model has no unused vertices – Model ▸ Export… writes none"
            self.statusBar().showMessage(text, 6000)
            return
        for i in idx:
            me = m.meshes[i]
            if me.edges is not None:
                me.edges = model3d.feature_edges(me.positions, me.indices)
        self.edit_undo.append(("geom", snap, getattr(m, "loose_removed", False)))
        if "unused" in which and not self.sel_meshes:
            m.loose_removed = True
        self._after_geom_change()
        who = "" if not self.sel_meshes else f" ({self.sel_name})"
        self.statusBar().showMessage(f"Fixed{who}: {text} – Ctrl+Z undoes, Model ▸ Export… saves", 8000)

    def _refresh_uv_sets(self, pick=None):
        """The UV set list after the UVs changed; pick: the set to show (None keeps the one shown)."""
        m = self.viewer.model
        n_sets = meshcheck.uv_set_count(m)
        cur = self.viewer.r3d.uv_set if pick is None else pick
        cur = max(0, min(cur, n_sets - 1))
        self.cb_uvset3d.blockSignals(True)
        self.cb_uvset3d.clear()
        for k in range(n_sets):
            self.cb_uvset3d.addItem(meshcheck.uv_set_label(m, k), k)
        self.cb_uvset3d.setCurrentIndex(cur)
        self.cb_uvset3d.blockSignals(False)
        self.act_uvset3d.setVisible(n_sets > 1)
        self.set_uv_set(cur)

    def auto_uv(self):
        """Auto UV: unwrap the selected objects (or the whole model) – one Undo step."""
        import uvunwrap
        m = self.viewer.model
        if m is None or not self.viewer.r3d:
            self.statusBar().showMessage("Auto UV works on 3D models – open one first", 4000)
            return
        self.lod_back_to_base()
        d = uvunwrap.make_dialog(self)
        if d.exec() != QtWidgets.QDialog.Accepted:
            return
        o = d.options()
        if getattr(m, "skeleton", None) is not None:
            self.anim_bar.go_rest("Auto UV")
        idx = sorted(self.sel_meshes) if (o["what"] == "selected" and self.sel_meshes) else list(range(len(m.meshes)))
        if o["layout"] == "each":
            groups = [[i for i in ix if i in idx] for _n, ix, _t in self.objects_panel.groups]
            groups = [g for g in groups if g]
            rest = sorted(set(idx) - {i for g in groups for i in g})
            groups += [[i] for i in rest]
        else:
            groups = [idx]
        snap, skins = uvunwrap.snapshot(m, idx)
        t_uv = time.perf_counter()
        try:
            n_isl, added, changes = self._run_busy(
                "Auto UV", "Unwrapping and packing the islands …",
                lambda: uvunwrap.unwrap_groups(m, groups, method=o["method"], angle=o["angle"], pad_px=o["pad"],
                                               res=o["res"], quality=o["quality"], target=o["target"], defer=True))
            uvunwrap.apply_changes(changes)
        except Exception as ex:                          # noqa: BLE001
            uvunwrap.restore(m, snap, skins)
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"Auto UV failed (nothing was changed):\n{ex}")
            return
        self.edit_undo.append(("uv", snap, skins, dict(getattr(m, "uv_labels", {}) or {})))
        meth = "xatlas" if o["method"] == "xatlas" and uvunwrap.HAVE_XATLAS else "smart projection"
        what = "new UV set" if o["target"] == "add" else "UV 1 replaced"
        who_ = "" if len(idx) == len(m.meshes) else f", {self.sel_name or f'{len(idx)} meshes'}"
        m.uv_changes = list(getattr(m, "uv_changes", []) or []) + [
            f"Auto UV ({meth}, {what}{who_}): {n_isl} islands in {time.perf_counter() - t_uv:.1f} s"]
        self._after_geom_change()
        new_set = 0
        if o["target"] == "add":
            new_set = max(len(getattr(m.meshes[i], "uv_list", []) or []) for i in idx) - 1
        labels = dict(getattr(m, "uv_labels", {}) or {})
        labels[new_set] = "Auto UV"
        m.uv_labels = labels
        # a new set (lightmap UVs): the textures keep using the set shown so far; UV 1 replaced: shown
        self._refresh_uv_sets(None if o["target"] == "add" else 0)
        keep = self.cb_map3d.currentText()               # a model that had no UVs gets the checker / pictures now
        self._fill_map_combo(m)
        if keep and self.cb_map3d.findText(keep) >= 0:
            self.cb_map3d.blockSignals(True)
            self.cb_map3d.setCurrentIndex(self.cb_map3d.findText(keep))
            self.cb_map3d.blockSignals(False)
        has_tex = any((mt.maps or mt.texture is not None) for mt in m.materials)
        if not has_tex:                                  # nothing else to see the UVs with: the checker
            k = self.cb_map3d.findText(view3d.CHECKER_PREFIX)
            if k >= 0:
                if not self.act_tex3d.isChecked():
                    self.act_tex3d.setChecked(True)
                self.cb_map3d.setCurrentIndex(k)
                self._apply_3d()
        if not self.act_uv.isChecked():
            self.act_uv.setChecked(True)
        elif self.uv_panel.isVisible():
            self.uv_panel.run()
        who = "" if len(idx) == len(m.meshes) else f" ({self.sel_name or f'{len(idx)} meshes'})"
        tip = (f" – shown: UV {self.viewer.r3d.uv_set + 1}; pick UV {new_set + 1} in the UV list (or UV checker) to "
               "see the new ones" if o["target"] == "add" and self.viewer.r3d.uv_set != new_set else "")
        self.statusBar().showMessage(f"Auto UV{who}: {n_isl} islands in {time.perf_counter() - t_uv:.1f} s, {added} vertices split on seams – UV "
                                     f"{new_set + 1}{tip}; Ctrl+Z undoes, Export saves", 12000)

    def _run_busy(self, title, text, func):
        """Run func beside the window (it keeps drawing and answering) behind a busy box; its result, or its
        exception raised here."""
        import threading
        import time as _time
        pd = QtWidgets.QProgressDialog(text, "", 0, 0, self)
        pd.setWindowTitle(title)
        pd.setCancelButton(None)
        pd.setMinimumDuration(300)
        pd.setWindowModality(QtCore.Qt.WindowModal)
        box = {}

        def work():
            try:
                box["res"] = func()
            except Exception as ex:                      # noqa: BLE001
                box["err"] = ex
        th = threading.Thread(target=work, daemon=True)
        th.start()
        while th.is_alive():
            QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 30)
            _time.sleep(0.02)
        pd.close()
        if "err" in box:
            raise box["err"]
        return box["res"]

    def retopology(self):
        """Retopo: a new, light mesh over each chosen object (quads or triangles), new UVs, and the original's
        textures and surface detail baked onto it; the original stays, hidden. One Undo step."""
        import retopo
        import uvunwrap
        import bake
        m = self.viewer.model
        if m is None:
            return
        sk = getattr(m, "skeleton", None)
        grp = self._edit_groups()
        groups = grp if grp is not None else [(n, ix) for n, ix, _t in self.objects_panel.groups]
        groups = [(n, [i for i in ix if i not in self.viewer.r3d.hidden]) for n, ix in groups]
        skinned = [n for n, ix in groups if sk is not None and any(i in sk.skins for i in ix)]
        groups = [(n, ix) for n, ix in groups if ix and n not in skinned and
                  not getattr(m.meshes[ix[0]], "prim", None)]
        if not groups:
            QtWidgets.QMessageBox.information(
                self, "Retopo", "Nothing to do here: " + ("animated parts keep their mesh (their bones and weights "
                "would not fit a new one)." if skinned else "no shown objects."))
            return
        faces = sum(len(m.meshes[i].indices) // 3 for _n, ix in groups for i in ix)
        s = self.settings
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Retopology")
        form = QtWidgets.QFormLayout(dlg)
        who = groups[0][0] if len(groups) == 1 else f"{len(groups)} objects"
        form.addRow("Objects", QtWidgets.QLabel(f"{who} – {faces:,} triangles now".replace(",", " ")
                                                + (f"  (animated, left as they are: {', '.join(skinned)})"
                                                   if skinned else "")))
        cb_m = QtWidgets.QComboBox()
        cb_m.addItem("Quads – even, flowing (Instant Meshes)", "quads")
        cb_m.addItem("Triangles – keeps the shape closest (simplify)", "tris")
        for k, ok in ((0, retopo.HAVE_QUADS), (1, retopo.HAVE_TRIS)):
            if not ok:
                cb_m.model().item(k).setEnabled(False)
                cb_m.setItemText(k, cb_m.itemText(k) + " – not installed (install.bat)")
        cb_m.setCurrentIndex(max(0, cb_m.findData(s.value("retopo_method", "quads"))))
        if not cb_m.model().item(cb_m.currentIndex()).isEnabled():
            cb_m.setCurrentIndex(1 if retopo.HAVE_TRIS else 0)
        form.addRow("Method", cb_m)
        sp_f = QtWidgets.QSpinBox()
        sp_f.setRange(50, 2000000)
        sp_f.setSingleStep(500)
        sp_f.setValue(int(s.value("retopo_faces", 5000) or 5000))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(sp_f)
        for lab, v in (("2k", 2000), ("5k", 5000), ("10k", 10000), ("20k", 20000), ("50k", 50000)):
            bt = QtWidgets.QPushButton(lab)
            bt.setFixedWidth(42)
            bt.clicked.connect(lambda _=False, v=v: sp_f.setValue(v))
            row.addWidget(bt)
        form.addRow("Faces (about, for all)", row)
        sp_c = QtWidgets.QDoubleSpinBox()
        sp_c.setRange(0, 180)
        sp_c.setSuffix(" °")
        sp_c.setValue(float(s.value("retopo_crease", 0.0) or 0.0))
        sp_c.setToolTip("Quads: edges sharper than this stay sharp (hard-surface models); 0 = off")
        form.addRow("Keep sharp edges over", sp_c)
        cb_out = QtWidgets.QComboBox()
        cb_out.addItem("Auto – for messy (AI / scan) meshes only", "auto")
        cb_out.addItem("Yes – leave out inner layers and hidden bits", "on")
        cb_out.addItem("No – everything (clean models, a coat with its lining)", "off")
        cb_out.setToolTip("AI models (Trellis, Hunyuan3D …) often have a second layer under the skin; two layers so\n"
                          "close make holes in the new mesh, so only what can be seen from outside is used.\n"
                          "Auto: only for meshes with tangled edges (edges shared by more than two triangles) – a\n"
                          "clean model keeps its inner surfaces (a coat's lining).")
        cb_out.setCurrentIndex(max(0, cb_out.findData(s.value("retopo_outer_mode", "auto"))))
        if not retopo.HAVE_RAYS:
            cb_out.setCurrentIndex(2)
            cb_out.setEnabled(False)
        form.addRow("Only the outside", cb_out)
        ck_bake = QtWidgets.QCheckBox("New UVs, and bake the original's textures and detail (normal map) onto it")
        ck_bake.setChecked(s.value("retopo_bake", "true") in (True, "true"))
        form.addRow("", ck_bake)
        cb_size = QtWidgets.QComboBox()
        for v in (512, 1024, 2048, 4096):
            cb_size.addItem(f"{v} px", v)
        cb_size.setCurrentIndex(max(0, cb_size.findData(int(s.value("retopo_size", 2048) or 2048))))
        form.addRow("Baked texture size", cb_size)
        ck_bake.toggled.connect(cb_size.setEnabled)
        cb_size.setEnabled(ck_bake.isChecked())
        if ck_bake.isChecked() and not retopo.HAVE_RAYS:
            ck_bake.setChecked(False)
            ck_bake.setEnabled(False)
            ck_bake.setText(ck_bake.text() + " – Embree not installed (install.bat)")
        note = QtWidgets.QLabel("<span style='color:#999'>The original stays in the model, hidden (Outliner: "
                                "“… (original)”) – Ctrl+Z puts everything back. Export: hide or untick the "
                                "original to leave it out.</span>")
        note.setWordWrap(True)
        form.addRow(note)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Ok).setText("Retopo")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        method, target, crease = cb_m.currentData(), sp_f.value(), sp_c.value()
        do_bake, size = ck_bake.isChecked(), cb_size.currentData()
        outer_mode = cb_out.currentData()
        s.setValue("retopo_outer_mode", outer_mode)
        s.setValue("retopo_method", method)
        s.setValue("retopo_faces", target)
        s.setValue("retopo_crease", crease)
        s.setValue("retopo_bake", do_bake)
        s.setValue("retopo_size", size)
        import pbr as pbr_
        del pbr_
        dx_of = {}
        for _n, ix in groups:
            for mi in {m.meshes[i].material for i in ix}:
                try:
                    dx_of[mi] = bool(self.viewer.r3d.pbr.normal_is_dx(m, mi))
                except Exception:                          # noqa: BLE001
                    dx_of[mi] = False

        retry_notes = []

        def work():
            res = []
            for gi, (name, ix) in enumerate(groups):
                share = sum(len(m.meshes[i].indices) // 3 for i in ix) / max(1, faces)
                tgt = max(50, int(round(target * share)))
                Ps, Ts, base = [], [], 0
                for i in ix:
                    Ps.append(m.meshes[i].positions.astype(np.float64))
                    Ts.append(m.meshes[i].indices.reshape(-1, 3).astype(np.int64) + base)
                    base += len(m.meshes[i].positions)
                Pc, Tc = np.concatenate(Ps), np.concatenate(Ts)
                t_r = time.perf_counter()
                inner = 0
                src_meshes = [m.meshes[i] for i in ix]
                outer = outer_mode == "on" or (outer_mode == "auto" and retopo.messy(Pc, Tc))
                Tc0 = Tc

                def outer_only():
                    nonlocal Tc, inner, src_meshes
                    if not (retopo.HAVE_RAYS and len(Tc0) > 200):
                        return False
                    seen = retopo.outer_faces(Pc, Tc0)    # inner layers (AI models) would tear holes
                    if seen.sum() <= 0.05 * len(Tc0) or seen.all():
                        return False
                    inner = int(len(Tc0) - seen.sum())
                    Tc = Tc0[seen]
                    # the originals as seen from outside, for baking too (rays would hit the inner layer)
                    src_meshes, k0 = [], 0
                    for i in ix:
                        n_ = len(m.meshes[i].indices) // 3
                        keep_ = seen[k0:k0 + n_]
                        c_ = copy.copy(m.meshes[i])
                        c_.indices = np.ascontiguousarray(m.meshes[i].indices.reshape(-1, 3)[keep_].reshape(-1),
                                                          np.uint32)
                        src_meshes.append(c_)
                        k0 += n_
                    return True

                if outer:
                    outer_only()
                rinfo = {}
                try:
                    P, T, quad = retopo.remesh(Pc, Tc, method, tgt, crease, outer_only=False, info=rinfo)
                    bad = method == "quads" and rinfo.get("open_edges", 0) > 0.01 * max(1, rinfo.get("edges", 1))
                    err_ = None
                except RuntimeError as e_:
                    bad, err_ = True, e_
                # holes or a failure with the whole mesh: hidden inner layers are the usual reason – once more
                # with only what can be seen from outside (unless "No" was chosen on purpose)
                if bad and not outer and outer_mode == "auto" and outer_only():
                    rinfo = {}
                    P, T, quad = retopo.remesh(Pc, Tc, method, tgt, crease, outer_only=False, info=rinfo)
                    retry_notes.append("inner layers left out by itself (the whole mesh gave holes)")
                elif err_ is not None:
                    raise err_
                if rinfo.get("retry"):
                    retry_notes.append(rinfo["retry"])
                nq_, nt_ = (int((quad == 4).sum()), int((quad == 3).sum())) if quad is not None else (0, len(T))
                vmap, nrm, ind = model3d.auto_smooth(P, T.reshape(-1), 30.0)
                P2, T2 = P[vmap], ind.reshape(-1, 3)
                uvs = None
                baked = None
                if do_bake:
                    vm, newT, uv, _nc = uvunwrap.smart_project(P2, T2)
                    uvs = uv.copy()
                    uvs[:, 1] = 1.0 - uvs[:, 1]
                    P2, nrm2, T2 = P2[vm], nrm[vm], newT
                else:
                    nrm2 = nrm
                low = model3d.Mesh(name, P2.astype(np.float32), nrm2.astype(np.float32),
                                   None if uvs is None else uvs.astype(np.float32),
                                   np.ascontiguousarray(T2.reshape(-1), np.uint32), m.meshes[ix[0]].material)
                low.poly_sizes = quad                      # 4 / 3 per polygon (quads), or None
                if do_bake:
                    dx = any(dx_of.get(m.meshes[i].material, False) for i in ix)
                t_u = time.perf_counter()
                if do_bake:
                    baked, cover = retopo.bake_from(src_meshes, m, low, size, dx=dx)
                else:
                    cover = None
                times = (t_u - t_r, time.perf_counter() - t_u)
                try:
                    low.edges = model3d.feature_edges(low.positions, low.indices)
                except Exception:                          # noqa: BLE001
                    low.edges = None
                res.append((name, ix, low, baked, cover, (nq_, nt_), times, inner))
            return res
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            results = self._run_busy("Retopology", f"New mesh for {who} …" + (" and baking" if do_bake else ""), work)
        except Exception as ex:                          # noqa: BLE001
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, "Retopo", f"Retopology did not work (nothing was changed):\n{ex}")
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        state = (list(m.meshes), list(m.materials), set(self.viewer.r3d.hidden),
                 dict(sk.skins) if sk is not None else None)
        hidden = set(self.viewer.r3d.hidden)
        lines = []
        for name, ix, low, baked, cover, nf, times, inner in results:
            if baked:
                src_mat = m.materials[low.material] if low.material is not None else model3d.Material(name)
                mat = model3d.Material(f"{src_mat.name or name} (retopo)", (1.0, 1.0, 1.0))
                mat.maps = dict(baked)
                mat.texture = baked.get("Base colour")
                if mat.texture is None:
                    mat.color = src_mat.color
                m.materials.append(mat)
                low.material = len(m.materials) - 1
            low.name = lp_name(name, {me_.name for me_ in m.meshes})
            orig_name = f"{name} (original)"
            low.retopo_src = orig_name                     # Alt+R: the new mesh ↔ its original
            old = [m.meshes[i] for i in ix]
            for me_ in old:                                # the originals stay where they are, renamed and hidden
                me_.name = orig_name
            hidden |= set(ix)
            m.meshes.append(low)                           # the new mesh after them (skins keep their indices)
            kind = (f"{nf[0]:,} quads" + (f" + {nf[1]:,} triangles (holes closed)" if nf[1] else "")
                    if nf[0] else f"{nf[1]:,} triangles")
            lines.append(f"Retopology: {name} {sum(len(o.indices) // 3 for o in old):,} triangles → {kind}"
                         .replace(",", " ") + f" in {times[0]:.1f} s" + (f", UVs + baked {size} px in {times[1]:.1f} s"
                                                                       if baked else "")
                         + (f" ({inner:,} inner triangles left out)".replace(",", " ") if inner else ""))
        self.viewer.r3d.hidden = hidden
        self.edit_undo.append(("retopo", state))
        m.uv_changes = list(getattr(m, "uv_changes", []) or []) + lines
        self.select_objects(set(), "")
        self._objects_changed()
        self._refresh_uv_sets(0)
        if any(r[3] for r in results) and not self.act_tex3d.isChecked():
            self.act_tex3d.setChecked(True)
        self._apply_3d()
        cov = [r[4] for r in results if r[4] is not None]
        msg = "; ".join(lines)
        if retry_notes:
            msg += " – " + "; ".join(dict.fromkeys(retry_notes))
        if cov and min(cov) < 0.97:
            msg += f" – {100 * (1 - min(cov)):.0f} % of texels found no original surface nearby"
        self.statusBar().showMessage(msg + " – Alt+R compares with the original – Ctrl+Z undoes", 12000)

    def _retopo_pairs(self):
        """[(new mesh indices, original mesh indices, new name, original name)] of Retopo results in the model."""
        m = self.viewer.model
        if m is None:
            return []
        names = {}
        for i, me in enumerate(m.meshes):
            names.setdefault(me.name, []).append(i)
        pairs, used = [], set()
        for nm, ix in names.items():
            src = next((getattr(m.meshes[i], "retopo_src", None) for i in ix
                        if getattr(m.meshes[i], "retopo_src", None)), None)
            if src and src in names and src != nm:
                pairs.append((set(ix), set(names[src]), nm, src))
                used.add(nm)
        for nm, ix in names.items():                       # results made before 2.63.1: by their names
            if nm.endswith(" (original)"):
                base = nm[:-len(" (original)")]
                lp = lp_name(base)
                if lp in names and lp not in used:
                    pairs.append((set(names[lp]), set(ix), lp, nm))
        return pairs

    def toggle_retopo_compare(self):
        """Alt+R: the Retopo result ↔ its original (one hidden, the other shown) – the selected pair, or all."""
        if self.viewer.model is None:
            return
        pairs = self._retopo_pairs()
        if not pairs:
            self.statusBar().showMessage("No Retopo result in this model – Alt+R switches between a Retopo result "
                                         "and its original", 5000)
            return
        if self.sel_meshes:
            sel = [p_ for p_ in pairs if (p_[0] | p_[1]) & self.sel_meshes]
            pairs = sel or pairs
        hid = set(self.viewer.r3d.hidden)
        show_new = all(p_[0] <= hid for p_ in pairs)       # all results hidden: show them again
        sel_new = set()
        for lp, hp, _n, _o in pairs:
            if show_new:
                hid = (hid - lp) | hp
            else:
                hid = (hid | lp) - hp
            if self.sel_meshes & (lp | hp):
                sel_new |= lp if show_new else hp
        self._set_hidden(hid)
        if sel_new:
            nm = self.viewer.model.meshes[min(sel_new)].name
            self.select_objects(sel_new, nm)
        which = ", ".join((p_[2] if show_new else p_[3]) for p_ in pairs[:3]) + (" …" if len(pairs) > 3 else "")
        tris = sum(len(self.viewer.model.meshes[i].indices) // 3 for p_ in pairs for i in (p_[0] if show_new else p_[1]))
        self.statusBar().showMessage(f"{'Retopo result' if show_new else 'Original'}: {which} – "
                                     f"{tris:,} triangles".replace(",", " ") + " – Alt+R switches back", 6000)

    def bake_textures(self):
        """Bake: the model's textures moved from one UV set to another – one Undo step."""
        import bake
        m = self.viewer.model
        if m is None or not self.viewer.r3d:
            self.statusBar().showMessage("Bake works on 3D models – open one first", 4000)
            return
        if meshcheck.uv_set_count(m) < 2:
            QtWidgets.QMessageBox.information(
                self, "Bake", "Bake moves the textures from one UV set to another – this model has one UV set.\n\n"
                "Make new UVs first: Auto UV ▸ Write to: Add as a new UV set. Then Bake moves the textures onto them.")
            return
        self.lod_back_to_base()
        d = bake.make_dialog(self)
        if d.exec() != QtWidgets.QDialog.Accepted:
            return
        o = d.options()
        snap = bake.snapshot(m)
        pd = QtWidgets.QProgressDialog("Baking …", "Cancel", 0, 1000, self)
        pd.setWindowTitle("Bake")
        pd.setMinimumDuration(0)
        pd.setWindowModality(QtCore.Qt.WindowModal)
        pd.setValue(0)
        import threading
        import time as _time
        state = {"f": 0.0, "text": "", "done": False, "err": None, "res": None, "cancel": False}

        class _Cancelled(Exception):
            pass

        def prog(i, n, text):                            # called in the worker thread
            state["f"] = float(i) / max(1, n)
            state["text"] = text
            if state["cancel"]:
                raise _Cancelled()
        pbr_ = self.viewer.r3d.pbr

        def work():                                      # the heavy part runs beside the window
            try:
                baked_ = bake.transfer(m, o["src"], o["dst"], res=o["res"], pad_px=o["pad"],
                                       dx_of=lambda mi: pbr_.normal_is_dx(m, mi), progress=prog)
                state["text"] = ""
                files_ = bake.save_maps(m, baked_, o["folder"])
                state["res"] = (baked_, files_)
            except _Cancelled:
                state["err"] = "cancel"
            except Exception as ex:                      # noqa: BLE001
                state["err"] = ex
            finally:
                state["done"] = True
        th = threading.Thread(target=work, daemon=True)
        t_bk = time.perf_counter()
        th.start()
        while not state["done"]:                         # the window keeps drawing and answering
            QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 30)
            if pd.wasCanceled():
                state["cancel"] = True
                pd.setLabelText("Stopping …")
            else:
                pd.setValue(min(999, int(state["f"] * 1000)))
                pd.setLabelText(f"Baking {state['text']} …" if state["text"] else "Saving the textures …")
            _time.sleep(0.02)
        th.join()
        if state["err"] is not None:
            pd.close()
            if state["err"] == "cancel":
                self.statusBar().showMessage("Bake stopped – nothing was changed", 5000)
            else:
                QtWidgets.QMessageBox.warning(self, APP_NAME, f"Bake failed (nothing was changed):\n{state['err']}")
            return
        baked, files = state["res"]
        try:
            bake.apply(m, baked, o["dst"], make_first=o["first"])
        except Exception as ex:                          # noqa: BLE001
            bake.restore(m, snap)
            pd.close()
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"Bake failed (nothing was changed):\n{ex}")
            return
        pd.close()
        self.edit_undo.append(("bake", snap, dict(getattr(m, "uv_labels", {}) or {})))
        labels = dict(getattr(m, "uv_labels", {}) or {})
        if o["first"] and o["dst"] > 0:
            labels[0], labels[o["dst"]] = "new · baked", "old"
        else:
            labels[o["dst"]] = "new · baked"
            labels[o["src"]] = "old"
        m.uv_labels = labels
        n_maps = sum(len(v) for v in baked.values())
        m.uv_changes = list(getattr(m, "uv_changes", []) or []) + [
            f"Baked {n_maps} map(s) from UV {o['src'] + 1} to UV {o['dst'] + 1} in {time.perf_counter() - t_bk:.1f} s"
            + (" – now UV 1" if o["first"] and o["dst"] > 0 else "")]
        self._after_geom_change()
        self._refresh_uv_sets(0 if o["first"] else o["dst"])
        self._fill_map_combo(m)
        self._apply_3d()
        where = (f"the new UVs are now UV 1 (the old ones moved to UV {o['dst'] + 1})" if o["first"] and o["dst"] > 0
                 else f"the textures now use UV {o['dst'] + 1}")
        self.statusBar().showMessage(f"Baked {n_maps} map(s) in {time.perf_counter() - t_bk:.1f} s – {where}; PNG in {o['folder']} – Ctrl+Z undoes, "
                                     "Export takes them along", 15000)

    def renormal_model(self, angle):
        """Check model ▸ Fix ▸ Normals: new normals from the faces (smooth by angle, flat or smooth) on the
        selected objects, else the whole model – one Undo step."""
        import meshfix
        m = self.viewer.model
        if m is None or getattr(m, "skeleton", None) is not None:
            return
        idx = sorted(self.sel_meshes) if self.sel_meshes else list(range(len(m.meshes)))
        snap = {i: meshfix.snapshot(m.meshes[i]) for i in idx}
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            for i in idx:
                me = m.meshes[i]
                vmap, nrm, ind = model3d.auto_smooth(me.positions, me.indices, max(0.01, float(angle)))
                n_old = len(me.positions)
                me.positions = np.ascontiguousarray(me.positions[vmap], np.float32)
                me.normals = np.ascontiguousarray(nrm, np.float32)
                me.uv_list = [np.ascontiguousarray(u[vmap], np.float32) for u in (getattr(me, "uv_list", []) or [])
                              if u is not None and len(u) == n_old]
                me.uvs = me.uv_list[0] if me.uv_list else None
                me.indices = np.ascontiguousarray(ind, np.uint32)
        except Exception as ex:                          # noqa: BLE001
            for i, s in snap.items():
                meshfix.restore(m.meshes[i], s)
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"Normals could not be made (nothing was changed):\n{ex}")
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        self.edit_undo.append(("geom", snap, getattr(m, "loose_removed", False)))
        what = ("flat" if angle <= 0.01 else "smooth" if angle >= 180 else f"auto smooth {angle:g}°")
        m.uv_changes = list(getattr(m, "uv_changes", []) or []) + [f"Normals: {what}"]
        self._after_geom_change()
        who = "" if not self.sel_meshes else f" ({self.sel_name})"
        self.statusBar().showMessage(f"Normals{who}: {what} – Ctrl+Z undoes, Export saves", 8000)

    # ---- simple meshes (box, sphere, cylinder …) for checks: a table to sit at, a wall, a step
    def _model_unit(self):
        """Model units per metre (1 when the file does not say)."""
        m = self.viewer.model
        mpu = self._effective_units()[0] or (m.mpu if m is not None else None)
        return 1.0 / float(mpu) if mpu else 1.0

    def _prim_dialog(self, kind, params, name, title, edit=False):
        """The size fields of a simple mesh (in the units shown) – (kind, params, name) or None."""
        import prims
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(title)
        form = QtWidgets.QFormLayout(dlg)
        unit = self._model_unit()
        mpu = self._effective_units()[0]
        ulab = model3d.unit_label(mpu) if mpu else "units"
        k_ = 1.0 / unit if mpu else 1.0                  # model units -> metres
        shown = {"m": 1.0, "cm": 100.0, "mm": 1000.0}.get(ulab, None)
        if shown is None:                               # inches, feet …: show the model's own units
            shown, k_ = 1.0, 1.0
        cb = QtWidgets.QComboBox()
        for kk, lab in prims.KINDS:
            cb.addItem(lab, kk)
        cb.setCurrentIndex(max(0, cb.findData(kind)))
        cb.setEnabled(not edit)
        form.addRow("Shape", cb)
        ed_name = QtWidgets.QLineEdit(name)
        form.addRow("Name", ed_name)
        box = QtWidgets.QWidget()
        bl = QtWidgets.QFormLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        form.addRow(box)
        spins = {}

        def fill():
            while bl.rowCount():
                bl.removeRow(0)
            spins.clear()
            kd = cb.currentData()
            vals = params if (edit or kd == kind) and params else prims.defaults(kd, unit)
            for key, lab in prims.FIELDS[kd]:
                sp = QtWidgets.QDoubleSpinBox()
                sp.setDecimals(2 if shown >= 100 else 3)
                sp.setRange(0.001, 1e7)
                sp.setSuffix(f" {ulab}")
                sp.setValue(float(vals.get(key, prims.defaults(kd, unit)[key])) * k_ * shown)
                bl.addRow(lab, sp)
                spins[key] = sp
        cb.currentIndexChanged.connect(lambda _i: (fill(), ed_name.setText(cb.currentText()) if not edit else None))
        fill()
        note = QtWidgets.QLabel("<span style='color:#999'>" + (
            "New sizes keep where it stands and how it is turned (a gizmo scale is replaced by these sizes)."
            if edit else "It stands on the floor where the view looks; move it with the gizmo (W / E / R). "
            "Simple meshes ▸ Sizes… changes it later, Delete removes it.") + "</span>")
        note.setWordWrap(True)
        form.addRow(note)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Ok).setText("Apply" if edit else "Add")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        out = {key: sp.value() / shown / k_ for key, sp in spins.items()}
        return cb.currentData(), out, ed_name.text().strip() or cb.currentText()

    def _fill_prims_menu(self, sm):
        import prims
        sm.clear()
        m = self.viewer.model
        for kk, lab in prims.KINDS:
            sm.addAction(f"Add {lab.lower()}…" + ("\tShift+A" if kk == "box" else "")).triggered.connect(
                lambda _=False, k=kk: self.add_simple_mesh(k))
        sm.addSeparator()
        has_sel = m is not None and any(getattr(m.meshes[i], "prim", None) for i in self.sel_meshes
                                        if i < len(m.meshes))
        a = sm.addAction("Sizes of the selected simple mesh…\tDouble-click")
        a.setEnabled(has_sel)
        a.triggered.connect(self.edit_simple_mesh)
        a = sm.addAction("Delete the selected simple meshes\tDelete")
        a.setEnabled(has_sel)
        a.triggered.connect(self.delete_simple_meshes)

    def _prim_meshes(self):
        m = self.viewer.model
        return [i for i, me in enumerate(m.meshes) if getattr(me, "prim", None)] if m is not None else []

    def add_simple_mesh(self, kind="box"):
        """Model ▸ Simple meshes ▸ Add …: a box, plane, sphere, cylinder, cone or capsule – one Undo step."""
        import prims
        m = self.viewer.model
        if m is None:
            return
        n_same = sum(1 for i in self._prim_meshes() if m.meshes[i].prim["kind"] == kind)
        lab = dict(prims.KINDS)[kind]
        res = self._prim_dialog(kind, None, f"{lab} {n_same + 1}" if n_same else lab, f"Add a simple mesh")
        if res is None:
            return
        kind, params, name = res
        names = {me.name for me in m.meshes}
        base, k = name, 2
        while name in names:
            name = f"{base} {k}"
            k += 1
        r = self.viewer.r3d
        P, N, U, I = prims.build(kind, params)
        P, N = prims.to_up(P, N, r.z_up)
        up = 2 if r.z_up else 1
        spot = np.asarray(r.target, np.float64).copy()   # where the view looks, on the floor
        spot[up] = 0.0
        P = P + spot
        mat = model3d.Material(f"{name} (simple mesh)", (0.72, 0.72, 0.74))
        m.materials.append(mat)
        me = model3d.Mesh(name, P.astype(np.float32), N.astype(np.float32), U, I, len(m.materials) - 1)
        try:
            me.edges = model3d.feature_edges(me.positions, me.indices)
        except Exception:                                # noqa: BLE001
            me.edges = None
        me.prim = {"kind": kind, "p": dict(params), "local": prims.to_up(*prims.build(kind, params)[:2],
                                                                       r.z_up)[0]}
        m.meshes.append(me)
        idx = len(m.meshes) - 1
        self.edit_undo.append(("prim_add", idx))
        m.uv_changes = list(getattr(m, "uv_changes", []) or []) + [f"Simple mesh added: {name}"]
        self._objects_changed()
        self.obj_pivots[name] = spot.copy()              # its pivot: the centre of its base
        self.select_objects({idx}, name)
        self._update_pivot_marks()
        self.statusBar().showMessage(f"{name} added – move it with the gizmo (W / E / R), Delete removes it, "
                                     "Ctrl+Z undoes", 8000)

    def _objects_changed(self):
        """Meshes were added or removed: the object list, buffers and checks follow."""
        if getattr(self, "uv_face_sel", None):
            self.set_uv_faces({})                         # face numbers of other meshes now
        m = self.viewer.model
        hid = set(self.viewer.r3d.hidden)
        self.objects_panel.load(m)
        self.viewer.r3d.hidden = {i for i in hid if i < len(m.meshes)}
        self.viewer.r3d.pick_skip = self._locked_meshes(self.lock_sel)
        self._model_geometry_changed()
        self._fill_map_combo(m)

    def edit_simple_mesh(self):
        """Model ▸ Simple meshes ▸ Sizes…: new sizes for the selected simple mesh, where it stands now."""
        import prims
        m = self.viewer.model
        sel = [i for i in sorted(self.sel_meshes) if getattr(m.meshes[i], "prim", None)] if m is not None else []
        if not sel:
            self.statusBar().showMessage("Select a simple mesh first (click it, or in the Outliner)", 5000)
            return
        i = sel[0]
        me = m.meshes[i]
        pr = me.prim
        M = prims.fit_transform(pr["local"], me.positions.astype(np.float64))
        R, s = prims.split_scale(M)
        # the sizes as they are now (a gizmo scale included), along the shape's own axes
        loc = pr["local"]
        ext = loc.max(0) - loc.min(0)
        r3 = self.viewer.r3d
        up = 2 if r3.z_up else 1
        horiz = [a for a in range(3) if a != up]
        p_now = dict(pr["p"])
        for key in p_now:
            if key == "h":
                p_now[key] *= s[up]
            elif key == "w":
                p_now[key] *= s[0]
            elif key == "d":
                p_now[key] *= s[horiz[1]]
            elif key == "r":
                p_now[key] *= float(np.mean([s[a] for a in horiz]))
        del ext
        res = self._prim_dialog(pr["kind"], p_now, me.name, f"Sizes – {me.name}", edit=True)
        if res is None:
            return
        kind, params, name = res
        import meshfix
        snap = {i: meshfix.snapshot(me)}
        P, N, U, I = prims.build(kind, params)
        P, N = prims.to_up(P, N, r3.z_up)
        o = M[:3, 3]
        me.positions = np.ascontiguousarray(P @ R.T + o, np.float32)
        Nn = N @ R.T
        me.normals = np.ascontiguousarray(Nn / np.maximum(np.linalg.norm(Nn, axis=1, keepdims=True), 1e-12), np.float32)
        me.uvs = U
        me.uv_list = [U]
        me.indices = np.ascontiguousarray(I, np.uint32)
        try:
            me.edges = model3d.feature_edges(me.positions, me.indices)
        except Exception:                                # noqa: BLE001
            me.edges = None
        old = dict(pr)
        me.prim = {"kind": kind, "p": dict(params), "local": P}
        renamed = name != me.name
        old_name = me.name
        if renamed:
            me.name = name
        self.edit_undo.append(("prim_edit", i, snap, old, old_name))
        self._objects_changed()
        if renamed and old_name in self.obj_pivots:
            self.obj_pivots[name] = self.obj_pivots.pop(old_name)
        self.select_objects({i}, me.name)
        self.statusBar().showMessage(f"{me.name}: new sizes – Ctrl+Z undoes", 5000)

    def delete_simple_meshes(self):
        """Delete: the selected simple meshes go (other objects of the file stay) – one Undo step."""
        m = self.viewer.model
        if m is None:
            return
        def deletable(me):
            return getattr(me, "prim", None) or getattr(me, "merged_from", None)
        sel = [i for i in sorted(self.sel_meshes) if i < len(m.meshes) and deletable(m.meshes[i])]
        if not sel:
            if self.sel_meshes:
                self.statusBar().showMessage("Only simple meshes and merged models can be deleted – the file's own "
                                             "objects stay (H hides them)", 5000)
            return
        sk = getattr(m, "skeleton", None)
        # an animated merged model goes as a whole (no half character, no bones without a body)
        ids = {m.meshes[i].merge_id for i in sel if getattr(m.meshes[i], "merge_id", None) and sk is not None
               and any(getattr(m.meshes[k], "merge_id", None) == m.meshes[i].merge_id and k in sk.skins
                       for k in range(len(m.meshes)))}
        if ids:
            whole = [k for k, me in enumerate(m.meshes) if getattr(me, "merge_id", None) in ids]
            extra = sorted(set(whole) - set(sel))
            if extra:
                names = ", ".join(sorted({os.path.basename(m.meshes[k].merged_from) for k in whole}))
                if QtWidgets.QMessageBox.question(
                        self, "Delete", f"{names} is an animated merged model – delete all of it "
                        f"({len(whole)} objects, with its animation)?") != QtWidgets.QMessageBox.Yes:
                    return
            sel = sorted(set(sel) | set(whole))
        skins = {i: sk.skins[i] for i in sel if sk is not None and i in sk.skins}
        gone = [(i, m.meshes[i]) for i in sel]
        self._remove_meshes(sel)
        self.edit_undo.append(("prim_del", gone, skins))
        self.select_objects(set(), "")
        names = ", ".join(me.name for _i, me in gone)
        m.uv_changes = list(getattr(m, "uv_changes", []) or []) + [f"Simple mesh deleted: {names}"]
        self._objects_changed()
        self.statusBar().showMessage(f"Deleted: {names} – Ctrl+Z brings it back", 5000)

    def _remove_meshes(self, idx):
        """Take meshes out of the model; the skeleton's skins keep pointing at the right meshes."""
        m = self.viewer.model
        drop = set(idx)
        keep = [k for k in range(len(m.meshes)) if k not in drop]
        new_of = {old: new for new, old in enumerate(keep)}
        m.meshes = [m.meshes[k] for k in keep]
        sk = getattr(m, "skeleton", None)
        if sk is not None:
            sk.skins = {new_of[k]: s for k, s in sk.skins.items() if k in new_of}

    def _insert_meshes(self, items):
        """Put meshes back at their old places (undo of Delete)."""
        m = self.viewer.model
        sk = getattr(m, "skeleton", None)
        for i, me in sorted(items, key=lambda x: x[0]):
            if sk is not None:
                sk.skins = {(k + 1 if k >= i else k): s for k, s in sk.skins.items()}
            m.meshes.insert(i, me)

    def rename_selected_object(self):
        """F2 with a 3D model: rename the selected object (sequences: F2 renames the files)."""
        m = self.viewer.model
        names = sorted({m.meshes[i].name for i in self.sel_meshes if i < len(m.meshes)})
        if len(names) != 1:
            self.statusBar().showMessage("Select one object to rename it (click it, or in the Outliner)", 4000)
            return
        new, ok = QtWidgets.QInputDialog.getText(self, "Rename", "New name:", text=names[0])
        new = (new or "").strip()
        if ok and new and new != names[0]:
            self.rename_object(names[0], new)

    def rename_object(self, old, new, undo=True, mat_names=None):
        """An object's new name: its meshes, pivots, axes and locks follow."""
        m = self.viewer.model
        if m is None:
            return
        taken = {me.name for me in m.meshes}
        if new in taken:
            base, k = new, 2
            while f"{base} {k}" in taken:
                k += 1
            new = f"{base} {k}"
        ix = [i for i, me in enumerate(m.meshes) if me.name == old]
        if not ix:
            return
        for i in ix:
            m.meshes[i].name = new
        for me_ in m.meshes:                               # a Retopo result keeps knowing its original
            if getattr(me_, "retopo_src", None) == old:
                me_.retopo_src = new
        sk_ = getattr(m, "skeleton", None)                 # the object's own node in an animated file (glTF / FBX)
        if sk_ is not None:
            jn_ = getattr(sk_, "joint_nodes", set()) or set()      # bones keep their names
            sk_.names = [new if (n_ == old and k_ not in jn_) else n_ for k_, n_ in enumerate(sk_.names)]
        # its materials (only those no other object uses) – the exported texture files are named after them
        mats_before = {}
        if mat_names is not None:                          # Undo: the names they had
            for mi_, nm_ in mat_names.items():
                if mi_ < len(m.materials):
                    m.materials[mi_].name = nm_
        else:
            mine = {m.meshes[i].material for i in ix if m.meshes[i].material is not None}
            others = {me_.material for j, me_ in enumerate(m.meshes) if j not in ix}
            excl = sorted(mi_ for mi_ in mine - others if mi_ < len(m.materials))
            for mi_ in excl:
                mt_ = m.materials[mi_]
                on = mt_.name or ""
                lo_ = on.lower().find(old.lower()) if old else -1
                if lo_ >= 0:
                    nn = on[:lo_] + new + on[lo_ + len(old):]
                elif len(excl) == 1:
                    nn = f"{new}_material"
                else:
                    nn = f"{new}_{on or 'material' + str(mi_)}"
                if nn != on:
                    mats_before[mi_] = on
                    mt_.name = nn
        for dct in (self.obj_pivots, self.obj_frames):
            if old in dct:
                dct[new] = dct.pop(old)
        for st in (self.lock_sel, self.lock_move):
            if old in st:
                st.discard(old)
                st.add(new)
        if self.sel_name == old:
            self.sel_name = new
            self.viewer.r3d.selected_label = new
        m.edited = True
        if undo:
            self.edit_undo.append(("rename", new, old, mats_before))
            m.uv_changes = list(getattr(m, "uv_changes", []) or []) + [f"Renamed: {old} → {new}"]
        sel = set(self.sel_meshes)
        self.objects_panel.load(m)
        self.objects_panel.show_selection(sel)
        self.viewer.update()
        self.statusBar().showMessage(f"Renamed: {old} → {new}" + (" – Ctrl+Z undoes" if undo else ""), 4000)

    def merge_model(self):
        """Model ▸ Merge another model…: a second file (still or animated) put into the open model – e.g. two
        characters talking. One Undo step takes it out again."""
        import merge3d
        a = self.viewer.model
        if a is None:
            return
        s = self.settings
        exts = " ".join("*" + e for e in sorted(model3d.MODEL_EXTS))
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Merge another model", s.value("merge_dir", "")
                                                     or os.path.dirname(a.path), f"3D models ({exts});;All (*)")
        if not p:
            return
        s.setValue("merge_dir", os.path.dirname(p))
        try:
            b = self._run_busy("Merge", f"Reading {os.path.basename(p)} …", lambda: model3d.load_model(p))
        except Exception as ex:                          # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Merge", f"Could not read the model:\n{ex}")
            return
        ska, skb = getattr(a, "skeleton", None), getattr(b, "skeleton", None)
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(f"Merge {os.path.basename(p)}")
        form = QtWidgets.QFormLayout(dlg)
        cb_where = QtWidgets.QComboBox()
        for k, lab in (("front", "In front of it (where it looks)"), ("behind", "Behind it"),
                       ("right", "On its right"), ("left", "On its left"), ("same", "At the same place (as in its file)"),
                       ("origin", "At 0, 0, 0 (dropped to the origin, like Ctrl+B)")):
            cb_where.addItem(lab, k)
        cb_where.setCurrentIndex(max(0, cb_where.findData(s.value("merge_where", "front"))))
        form.addRow("Place", cb_where)
        cb_face = QtWidgets.QComboBox()
        cb_face.addItem("Towards it (face to face)", "towards")
        cb_face.addItem("The way it looks", "same")
        cb_face.addItem("As in its file", "")
        cb_face.setToolTip("Which way the merged character looks (found from its left / right joints) – turn it more\n"
                           "later with Rotate (E, Shift for 15° steps)")
        cb_face.setCurrentIndex(max(0, cb_face.findData(s.value("merge_face", "towards"))))
        form.addRow("Looking", cb_face)
        unit_m = (1.0 / float(a.mpu)) if a.mpu else 1.0
        mpu_e = self._effective_units()[0]
        ulab = model3d.unit_label(mpu_e) if mpu_e else "units"
        shown = {"m": 1.0, "cm": 100.0, "mm": 1000.0}.get(ulab, 1.0) if a.mpu else 1.0
        sp_gap = QtWidgets.QDoubleSpinBox()
        sp_gap.setRange(-1e6, 1e6)
        sp_gap.setDecimals(1 if shown >= 100 else 3)
        sp_gap.setSuffix(f" {ulab}")
        gap_m = {"front": 0.8, "behind": 0.8}.get(s.value("merge_where", "front"), 0.3)
        sp_gap.setValue(float(s.value("merge_gap_m", gap_m) or gap_m) * shown)
        sp_gap.setToolTip("How far apart they stand (between the nearest sides)")
        form.addRow("Distance between them", sp_gap)
        def where_changed(_i=None):
            w_ = cb_where.currentData()
            sp_gap.setEnabled(w_ not in ("same", "origin"))
            if _i is not None:
                sp_gap.setValue((0.8 if w_ in ("front", "behind") else 0.3) * shown)
        cb_where.currentIndexChanged.connect(where_changed)
        where_changed()
        cb_take = sp_t0 = None
        if skb is not None and skb.anims:
            cb_take = QtWidgets.QComboBox()
            for an in skb.anims:
                cb_take.addItem(f"{an.name}  ({an.duration:.2f} s)")
            if ska is not None and ska.anims:
                form.addRow("Its take (plays with every take of the open model)", cb_take)
            else:
                cb_take.setEnabled(False)
                form.addRow("Its takes", QtWidgets.QLabel(f"all {len(skb.anims)} – the open model is still"))
            sp_t0 = QtWidgets.QDoubleSpinBox()
            sp_t0.setRange(0, 3600)
            sp_t0.setDecimals(2)
            sp_t0.setSuffix(" s")
            sp_t0.setValue(float(s.value("merge_t0", 0.0) or 0.0))
            sp_t0.setToolTip("Its animation starts this many seconds later (it waits in its first pose)")
            form.addRow("It starts after", sp_t0)
        cb_after = None
        if skb is not None and skb.anims and ska is not None and ska.anims:
            cb_after = QtWidgets.QComboBox()
            for k_, lab in (("hold", "Holds its last pose"), ("loop", "Loops (starts again)"),
                            ("pingpong", "Ping-Pong (back and forth)")):
                cb_after.addItem(lab, k_)
            cb_after.setCurrentIndex(max(0, cb_after.findData(s.value("merge_after", "hold"))))
            cb_after.setToolTip("When its animation is shorter than the open model's take – can be changed later\n"
                                "(select it ▸ Model menu ▸ Merged animation)")
            form.addRow("When its animation ends", cb_after)
        units = ""
        if a.mpu and b.mpu and abs(float(a.mpu) - float(b.mpu)) > 1e-9:
            units = f"Units: {b.units or '?'} → {a.units or '?'} (scaled ×{float(b.mpu) / float(a.mpu):g})"
        elif not (a.mpu and b.mpu):
            units = "Units: one of the files does not say – no scaling"
        if b.up_axis != a.up_axis:
            units += ("  ·  " if units else "") + f"Up axis {b.up_axis} → {a.up_axis}"
        lb = QtWidgets.QLabel(("<span style='color:#999'>" + units + "<br>" if units else "<span style='color:#999'>") +
                              "Afterwards move / turn it like any object (W / E / R). Ctrl+Z takes it out again. "
                              "Export saves both in one file (animated FBX / glTF too)."
                              "</span>")
        lb.setWordWrap(True)
        form.addRow(lb)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Ok).setText("Merge")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        where, turn = cb_where.currentData(), 0.0
        s.setValue("merge_where", where)
        t0 = sp_t0.value() if sp_t0 is not None else 0.0
        if sp_t0 is not None:
            s.setValue("merge_t0", t0)
        ab = self.anim_bar
        keep = (ab.t, ab.cb_take.currentIndex()) if ska is not None else None
        bt = cb_take.currentIndex() if cb_take is not None else 0
        s.setValue("merge_face", cb_face.currentData())
        gap_m = sp_gap.value() / shown
        s.setValue("merge_gap_m", gap_m)
        ab_ = self.anim_bar
        a_pose = (ab_.cb_take.currentIndex(), ab_.pose_time(ab_.t)) if ska is not None else None
        try:                                              # placed beside the open model as shown now
            M = merge3d.placement(a, b, turn, where, gap=gap_m * unit_m if a.mpu else gap_m, b_take=bt,
                                  a_pose=a_pose, align=cb_face.currentData())
            after = cb_after.currentData() if cb_after is not None else "hold"
            if cb_after is not None:
                s.setValue("merge_after", after)
            out = merge3d.merge(a, b, M, bt, t0, after=after)
        except Exception as ex:                          # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Merge", f"Could not merge the models (nothing was changed):\n{ex}")
            return
        r = self.viewer.r3d
        cam = (r.yaw, r.pitch, r.dist, np.array(r.target), r.z_up)
        undo = list(self.edit_undo)
        self.show_model_now(out)
        self.edit_undo = undo + [("unmerge", a, keep)]
        out.uv_changes = list(getattr(a, "uv_changes", []) or []) + [f"Merged: {os.path.basename(p)}"]
        if keep is not None and out.skeleton is not None:
            ab.cb_take.setCurrentIndex(max(0, keep[1]))
            ab.t = keep[0]
            ab.apply()
        r.yaw, r.pitch, r.dist, r.target = cam[0], cam[1], cam[2], cam[3]
        self.viewer.update()
        self.statusBar().showMessage(f"Merged {os.path.basename(p)} – F fits both, Ctrl+Z takes it out", 8000)

    def set_merged_after(self, merge_id, mode, undo=True):
        """The merged character's animation (shorter than the take) holds / loops / ping-pongs to the end."""
        import merge3d
        m = self.viewer.model
        old = merge3d.set_part_mode(m, merge_id, mode)
        if old is None:
            return
        if undo and old != mode:
            self.edit_undo.append(("mergeafter", merge_id, old))
        m.edited = True
        ab = self.anim_bar
        ab.last_off = None
        ab.apply()
        self.viewer.update()
        self.statusBar().showMessage({"hold": "The merged animation holds its last pose", "loop": "The merged "
                                      "animation loops", "pingpong": "The merged animation goes back and forth"}[mode]
                                     + " (Ctrl+Z undoes; export keeps it)", 5000)

    def freeze_pose(self):
        """Freeze pose: the animated model becomes a still mesh in the pose shown now (no bones, no
        animation) – Export then saves that pose. One Undo step brings the animation back."""
        m = self.viewer.model
        ab = self.anim_bar
        sk = getattr(m, "skeleton", None) if m is not None else None
        if sk is None:
            return
        ab.set_playing(False)
        ab.apply()                                       # the meshes hold the pose shown
        a = None if ab.bt_rest.isChecked() else ab.anim()
        what = "rest pose" if a is None else f"{a.name}, frame {ab.sp_frame.value()}"
        state = (sk, ab.t, ab.cb_take.currentIndex(), ab.loops, ab.bt_rest.isChecked())
        m.skeleton = None
        QtCore.QTimer.singleShot(0, self._sync_gizmo_buttons)
        ab.set_model(m)                                  # no skeleton: the bar goes away
        self.edit_undo.append(("unskin", state))
        m.uv_changes = list(getattr(m, "uv_changes", []) or []) + [f"Pose frozen: {what} (no bones)"]
        self._after_geom_change()
        self.viewer.r3d.frozen_note = (f"FROZEN POSE – {what}: a still mesh, no bones, no animation.  "
                                       "Ctrl+Z or the button brings the animation back")
        self._sync_unfreeze()
        self.statusBar().showMessage(f"Pose frozen ({what}): a still mesh now – Export saves it, Ctrl+Z undoes", 9000)

    def _sync_unfreeze(self):
        """The Back to the animation button over the 3D view, while a frozen pose is shown."""
        b = getattr(self, "btn_unfreeze", None)
        if b is None:
            b = self.btn_unfreeze = QtWidgets.QPushButton("Back to the animation", self.viewer)
            b.setToolTip("Undo Freeze pose: the bones and the animation come back (Ctrl+Z)")
            b.setStyleSheet("QPushButton { background: #c8782a; color: white; font-weight: bold; "
                            "border-radius: 4px; padding: 3px 10px; }")
            b.clicked.connect(self.unfreeze_pose)
        on = bool(getattr(self.viewer.r3d, "frozen_note", "")) and any(e[0] == "unskin" for e in self.edit_undo)
        if not on:
            self.viewer.r3d.frozen_note = ""
        b.setVisible(on)
        self.viewer.update()

    def unfreeze_pose(self):
        """The button: undo back to before Freeze pose (later changes too, after asking)."""
        k = max((i for i, e in enumerate(self.edit_undo) if e[0] == "unskin"), default=-1)
        if k < 0:
            self._sync_unfreeze()
            return
        later = len(self.edit_undo) - 1 - k
        if later and QtWidgets.QMessageBox.question(
                self, "Back to the animation", f"This also undoes the {later} change(s) made after Freeze pose. "
                "Go on?") != QtWidgets.QMessageBox.Yes:
            return
        for _ in range(later + 1):
            self.undo_edit()

    def _after_geom_change(self):
        m = self.viewer.model
        n = len(m.meshes)
        self.objects_panel.groups = [(g[0], g[1], sum(len(m.meshes[i].indices) // 3 for i in g[1] if i < n))
                                     for g in self.objects_panel.groups]
        self._model_geometry_changed()
        self.objects_panel.refresh()

    REDO_MAX = 10

    def _redo_snapshot(self):
        """The open model and its state as they are now (pickled), to come back to with Redo."""
        import pickle
        m = self.viewer.model
        keep = m.__dict__.pop("scene_state", None)
        try:
            data = pickle.dumps(m, protocol=pickle.HIGHEST_PROTOCOL)
        finally:
            if keep is not None:
                m.scene_state = keep
        return data, self._scene_state(), bool(getattr(m, "edited", False))

    def undo_edit(self):
        if not self.edit_undo or self.viewer.model is None:
            return
        try:
            snap = self._redo_snapshot()
        except Exception:                                 # noqa: BLE001
            snap = None
        entry = self.edit_undo[-1]
        st = getattr(self, "redo_stack", []) if self._redo_valid() else []   # an edit since: the old redos go
        self._undo_edit_entry()
        if snap is not None and self.viewer.model is not None:
            st.append((snap, entry, len(self.edit_undo), id(self.edit_undo[-1]) if self.edit_undo else None))
            self.redo_stack = st[-self.REDO_MAX:]

    def _redo_valid(self):
        """Redo holds only while nothing new was done after the last Undo."""
        st = getattr(self, "redo_stack", [])
        if not st or self.viewer.model is None:
            return False
        _snap, _e, n, top = st[-1]
        return len(self.edit_undo) == n and (id(self.edit_undo[-1]) if self.edit_undo else None) == top

    def redo_edit(self):
        """Redo (Ctrl+Y / Ctrl+Shift+Z): the model as it was before the last Undo."""
        import pickle
        if not self._redo_valid():
            self.redo_stack = []
            self.statusBar().showMessage("Nothing to redo", 3000)
            return
        (data, state, edited), entry, _n, _top = self.redo_stack.pop()
        rest = list(self.edit_undo) + [entry]
        later = list(self.redo_stack)
        old = self.viewer.model
        model = pickle.loads(data)
        model.path = old.path
        model.scene_state = state
        model.scene_app = ""
        self._redo_restoring = True
        try:
            self.show_model_now(model)
        finally:
            self._redo_restoring = False
        self.edit_undo = rest
        model.edited = edited
        self.redo_stack = [(sn, e, n, top) for sn, e, n, top in later]
        # the stack's checks point at the list as it is now
        if self.redo_stack:
            sn, e, _n2, _t2 = self.redo_stack[-1]
            self.redo_stack[-1] = (sn, e, len(self.edit_undo), id(self.edit_undo[-1]) if self.edit_undo else None)
        self.statusBar().showMessage("Redone – Ctrl+Z undoes it again", 3000)

    def _undo_edit_entry(self):
        if not self.edit_undo or self.viewer.model is None:
            return
        entry = self.edit_undo.pop()
        if entry[0] == "camkeys":                          # camera keys: as they were
            self.cam_bar.restore_keys(entry[1])
            self.statusBar().showMessage("Undone (camera keys)", 3000)
            return
        if entry[0] == "frames":                           # a turned pivot: its axes back
            self.obj_frames = dict(entry[1])
            self.pivot_turned = set(entry[2])
            if len(entry) > 3 and entry[3] is not None:
                self.model_frame = np.array(entry[3])
            self._update_pivot_marks()
            self.statusBar().showMessage("Undone", 3000)
            return
        if entry[0] == "bake":                             # Bake: the old textures and UV order back
            import bake
            bake.restore(self.viewer.model, entry[1])
            if len(entry) > 2:
                self.viewer.model.uv_labels = entry[2]
            if getattr(self.viewer.model, "uv_changes", None):
                self.viewer.model.uv_changes = self.viewer.model.uv_changes[:-1]
            self._after_geom_change()
            self._refresh_uv_sets(0)
            self._fill_map_combo(self.viewer.model)
            self._apply_3d()
            self.statusBar().showMessage("Undone", 3000)
            return
        if entry[0] == "uv":                               # Auto UV: the old UVs (and vertices) back
            import uvunwrap
            uvunwrap.restore(self.viewer.model, entry[1], entry[2])
            if len(entry) > 3:
                self.viewer.model.uv_labels = entry[3]
            self._fill_map_combo(self.viewer.model)
            self._apply_3d()
            if getattr(self.viewer.model, "uv_changes", None):
                self.viewer.model.uv_changes = self.viewer.model.uv_changes[:-1]
            self._after_geom_change()
            self._refresh_uv_sets(0)
            self.statusBar().showMessage("Undone", 3000)
            return
        if entry[0] == "rename":
            _k, new, old = entry[:3]
            self.rename_object(new, old, undo=False, mat_names=entry[3] if len(entry) > 3 else {})
            ch = getattr(self.viewer.model, "uv_changes", None)
            if ch and ch[-1].startswith("Renamed:"):
                self.viewer.model.uv_changes = ch[:-1]
            return
        if entry[0] == "retopo":                           # Retopo: the meshes, materials and hidden ones back
            m = self.viewer.model
            meshes, mats, hid, skins = entry[1]
            for me in meshes:
                if me.name.endswith(" (original)"):
                    me.name = me.name[:-len(" (original)")]
            m.meshes, m.materials = list(meshes), list(mats)
            if skins is not None and getattr(m, "skeleton", None) is not None:
                m.skeleton.skins = dict(skins)
            self.viewer.r3d.hidden = set(hid)
            ch = getattr(m, "uv_changes", None)
            while ch and ch[-1].startswith("Retopology:"):
                ch = ch[:-1]
            m.uv_changes = ch
            self.select_objects(set(), "")
            self._objects_changed()
            self._refresh_uv_sets(0)
            self._apply_3d()
            self.statusBar().showMessage("Undone", 3000)
            return
        if entry[0] in ("prim_add", "prim_del", "prim_edit"):   # simple meshes
            m = self.viewer.model
            if entry[0] == "prim_add":
                self._remove_meshes([entry[1]])
                ch = getattr(m, "uv_changes", None)
                if ch and ch[-1].startswith("Simple mesh added"):
                    m.uv_changes = ch[:-1]
            elif entry[0] == "prim_del":
                self._insert_meshes(entry[1])
                sk_ = getattr(m, "skeleton", None)
                if len(entry) > 2 and sk_ is not None:
                    sk_.skins.update(entry[2])              # the deleted animated parts' skins back
                ch = getattr(m, "uv_changes", None)
                if ch and ch[-1].startswith("Simple mesh deleted"):
                    m.uv_changes = ch[:-1]
            else:
                import meshfix
                _k, i, snap, old, old_name = entry
                me = m.meshes[i]
                meshfix.restore(me, snap[i])
                me.prim = old
                if me.name != old_name:
                    self.obj_pivots[old_name] = self.obj_pivots.pop(me.name, self.obj_pivots.get(old_name))
                    me.name = old_name
            self.select_objects(set(), "")
            self._objects_changed()
            self.statusBar().showMessage("Undone", 3000)
            return
        if entry[0] == "unmerge":                          # Merge: the model as it was before
            _k, old, keep = entry
            r = self.viewer.r3d
            cam = (r.yaw, r.pitch, r.dist, np.array(r.target))
            rest = list(self.edit_undo)
            self.show_model_now(old)
            self.edit_undo = rest
            if keep is not None and getattr(old, "skeleton", None) is not None:
                self.anim_bar.cb_take.setCurrentIndex(max(0, keep[1]))
                self.anim_bar.t = keep[0]
                self.anim_bar.apply()
            r.yaw, r.pitch, r.dist, r.target = cam
            self.viewer.update()
            self.statusBar().showMessage("Undone – the merged model is out again", 3000)
            return
        if entry[0] == "mergeafter":
            self.set_merged_after(entry[1], entry[2], undo=False)
            return
        if entry[0] == "unskin":                           # Freeze pose: the bones and the animation back
            sk, t0, take, loops, rest = entry[1]
            m = self.viewer.model
            m.skeleton = sk
            QtCore.QTimer.singleShot(0, self._sync_gizmo_buttons)
            ab = self.anim_bar
            ab.set_model(m)
            ab.cb_take.setCurrentIndex(max(0, take))
            ab.bt_rest.setChecked(rest)
            ab.t, ab.loops = t0, loops
            ab.apply()
            ch = getattr(m, "uv_changes", None)
            if ch and ch[-1].startswith("Pose frozen"):
                m.uv_changes = ch[:-1]
            self._after_geom_change()
            self.viewer.r3d.frozen_note = ""
            self._sync_unfreeze()
            self.statusBar().showMessage("Undone – the model is animated again", 3000)
            return
        if entry[0] == "geom":                             # Check model ▸ Fix: put the meshes back
            import meshfix
            for i, s in entry[1].items():
                meshfix.restore(self.viewer.model.meshes[i], s)
            ch = getattr(self.viewer.model, "uv_changes", None)
            if ch and ch[-1].startswith("Normals:"):
                self.viewer.model.uv_changes = ch[:-1]
            self.viewer.model.loose_removed = entry[2]
            self._after_geom_change()
            self.statusBar().showMessage("Undone", 3000)
            return
        if entry[0] == "xform":                            # a gizmo drag: put the vertices back
            _k, snap, (piv, mpiv), frames = entry[:4]
            m = self.viewer.model
            if len(entry) > 5 and entry[5]:
                for i, x in entry[5].items():
                    if i < len(m.meshes):
                        m.meshes[i].xf, m.meshes[i].xf_dropped = x
            if len(entry) > 4 and entry[4] and getattr(m, "skeleton", None) is not None:
                anim3d.place_restore(m.skeleton, entry[4])  # the characters' placement back
                self.anim_bar.apply()
            for i, (p0, n0, e0, np0) in snap.items():
                me = m.meshes[i]
                me.positions = np.ascontiguousarray(p0, np.float32)
                me.normals = np.ascontiguousarray(n0, np.float32)
                if e0 is not None:
                    me.edges = np.ascontiguousarray(e0, np.float32)
                if np0 is not None:
                    me.node_pivot = np0
            self.viewer.r3d.dirty_meshes |= set(snap)
            self.obj_pivots, self.model_pivot, self.obj_frames = dict(piv), np.array(mpiv), dict(frames)
            self._geometry_edited()
            self.statusBar().showMessage("Undone", 3000)
            return
        kind, piv, mpiv, moves = entry
        if kind == "move":
            self._apply_moves(list(reversed(moves)), whole=(len(moves) == 1 and
                                                            len(moves[0][0]) == len(self.viewer.model.meshes)),
                              sign=-1.0)
        self.obj_pivots, self.model_pivot = dict(piv), mpiv.copy()
        self._update_pivot_marks()
        self.statusBar().showMessage("Undone", 3000)

    def export_model_dialog(self):
        self.lod_back_to_base()
        if self.viewer.model is None:
            return
        ExportModelDialog(self).exec()

    def _set_hidden(self, hid):
        self.viewer.r3d.hidden = set(hid)
        self.viewer.r3d._grid_dirty = True                # the grid stays under what is shown
        self.objects_panel.refresh()
        self.viewer.update()

    def hide_selected(self):
        """H: hide the selected objects."""
        if not self.sel_meshes:
            self.statusBar().showMessage("Nothing selected – click an object first", 4000)
            return
        hid = self.viewer.r3d.hidden | self.sel_meshes
        self.select_objects(set())                         # a hidden object is not selected any more
        self._set_hidden(hid)

    def hide_unselected(self):
        """Shift+H: hide everything but the selected objects."""
        if not self.sel_meshes:
            self.statusBar().showMessage("Nothing selected – click an object first", 4000)
            return
        self._set_hidden(set(range(len(self.viewer.model.meshes))) - self.sel_meshes)

    def show_all_objects(self):
        """Alt+H: show every object again."""
        self._set_hidden(set())

    def select_objects(self, meshes, name=""):
        """Select an object (its meshes): highlighted in 3D; Check model and the UV map show only it."""
        meshes = set(meshes)
        if meshes == self.sel_meshes:
            return
        self.sel_meshes, self.sel_name = meshes, (name if meshes else "")
        self.viewer.r3d.selected = set(meshes)
        try:
            self.objects_panel.update_details()
        except Exception:                                 # noqa: BLE001
            pass
        self.viewer.r3d.selected_label = self.sel_name
        self.viewer.update()
        self.objects_panel.show_selection(meshes)
        self._update_pivot_marks()
        self._sync_gizmo_buttons()
        if meshes:
            tris = sum(len(self.viewer.model.meshes[i].indices) // 3 for i in meshes)
            self.statusBar().showMessage(f"Selected: {self.sel_name}  ({tris:,} triangles)".replace(",", " ")
                                         + "  –  click an empty place to clear", 5000)
        if self.check_bar.isVisible():
            self.check_bar.run(fresh=False)
        if self.uv_panel.isVisible():
            self.uv_panel.run()

    def show_checker_settings(self):
        if getattr(self, "_checker_dlg", None) is None:
            self._checker_dlg = checker.make_dialog(self, self.checker_changed)
            self._place_tool_window(self._checker_dlg, "uv_checker")   # top-left of the view
        self._checker_dlg.show()
        self._checker_dlg.raise_()
        self._checker_dlg.activateWindow()

    def checker_changed(self):
        """The UV checker options changed: save them, redraw the model and the UV map."""
        checker.save(self.settings)
        self.viewer.update()
        if self.uv_panel.isVisible():
            self.uv_panel._checker = None
            self.uv_panel.compose(True)

    def set_uv_set(self, k, from_panel=False):
        """Use UV set k on the model (and show it in the UV map panel)."""
        k = int(k)
        self.viewer.r3d.uv_set = k
        i = self.cb_uvset3d.findData(k)
        if i >= 0:
            self.cb_uvset3d.setCurrentIndex(i)
        if not from_panel and self.uv_panel.isVisible():
            self.uv_panel.select_set(k)
        if self.check_bar.isVisible():                   # the UV checks follow the set shown
            self.check_bar.run(fresh=False)
        self.viewer.update()

    def _picture_index(self):
        """Index of the 'Picture…' entry, or -1."""
        for i in range(self.cb_map3d.count()):
            d = self.cb_map3d.itemData(i)
            if d and d[0] == "__picture__":
                return i
        return -1

    def _add_picture_item(self, path):
        """Add (or replace) the 'Picture: name' entry just above 'Picture…'; returns its index."""
        for i in range(self.cb_map3d.count()):
            d = self.cb_map3d.itemData(i)
            if d and str(d[0]).startswith(view3d.PICTURE_PREFIX):
                self.cb_map3d.removeItem(i)
                break
        k = self._picture_index()
        k = self.cb_map3d.count() if k < 0 else k
        self.cb_map3d.insertItem(k, "Picture: " + os.path.basename(path), (view3d.PICTURE_PREFIX + path, -1))
        self.cb_map3d.setItemData(k, path + "\nTemporary – not one of the model's maps", QtCore.Qt.ToolTipRole)
        return k

    def _pick_picture(self):
        """Choose a picture to put on the model; returns its combo data, or the previous choice's."""
        start = self.settings.value("pic3d", "") or (os.path.dirname(self.viewer.model.path)
                                                     if self.viewer.model is not None else "")
        p, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Picture to put on the model (temporary – not one of its maps)", start,
            "Pictures (*.png *.jpg *.jpeg *.tga *.tif *.tiff *.exr *.hdr *.bmp *.webp *.psd);;All files (*)")
        self.cb_map3d.blockSignals(True)
        if p:
            self.settings.setValue("pic3d", p)
            k = self._add_picture_item(p)
        else:
            k = min(getattr(self, "_map3d_prev", 0), self.cb_map3d.count() - 1)
        self.cb_map3d.setCurrentIndex(k)
        self.cb_map3d.blockSignals(False)
        if p:
            self.statusBar().showMessage("Temporary picture on the model – it is not one of the model's maps", 6000)
        return self.cb_map3d.currentData()

    def _effective_units(self):
        """(metres per unit or None, note for the viewport)."""
        m = self.viewer.model
        choice = self.cb_units3d.currentText()
        if choice != "from file":
            mpu = dict(model3d.UNIT_CHOICES)[choice]
            return mpu, f"Units: {choice} (set by you)"
        if m is not None and m.mpu:
            return m.mpu, f"Units: {model3d.unit_label(m.mpu)} ({m.units_source})"
        return None, "Units: not stored in this file – choose them in the toolbar"

    def _apply_units(self):
        self.settings.setValue("units3d", self.cb_units3d.currentText())
        r = self.viewer.r3d
        r.mpu, r.units_note = self._effective_units()
        r._grid_dirty = True
        self.viewer.update()
        if self.uv_panel.isVisible():
            self.uv_panel.compose(True)              # texel density depends on the units

    def _toggle_zup(self, on):
        r = self.viewer.r3d
        if r.model is not None and r.z_up != on:
            r.toggle_up()
            self.viewer.update()
        if getattr(self, "act_zup_mem", None) is not None and self.act_zup_mem.isChecked():
            self._zup_memory_set(on)                      # remembered: the new state is the one kept

    def _zup_key(self):
        m = self.viewer.model
        p = getattr(m, "path", "") if m is not None else ""
        return os.path.normcase(os.path.abspath(p)) if p else ""

    def _zup_memory(self):
        try:
            return json.loads(self.settings.value("zup_memory", "{}") or "{}")
        except (TypeError, ValueError):
            return {}

    def _zup_memory_set(self, value):
        k = self._zup_key()
        if not k:
            return
        mem = self._zup_memory()
        if value is None:
            mem.pop(k, None)
        else:
            mem[k] = bool(value)
        self.settings.setValue("zup_memory", json.dumps(mem))

    def _toggle_zup_memory(self, on):
        if not self._zup_key():
            return
        self._zup_memory_set(self.viewer.r3d.z_up if on else None)
        self.statusBar().showMessage(("Remembered: this file opens with Z-up " + ("on" if self.viewer.r3d.z_up else "off"))
                                     if on else "Forgotten: this file opens as the file says again", 4000)

    def _sync_gizmo_buttons(self):
        """Animated model: Move / Rotate / Scale and Drop to origin are greyed out unless only still objects are
        selected (simple meshes, still merged models) – the skeleton places the animated parts on every frame."""
        m = self.viewer.model
        if m is None or not hasattr(self, "gizmo_btns"):
            return
        sk = getattr(m, "skeleton", None)
        ok = True                                          # animated characters move as a whole now (2.47)
        for k in ("move", "rotate", "scale"):
            if k in self.gizmo_btns:
                self.gizmo_btns[k].setEnabled(ok)
        for w in (self.btn_snap, self.cb_gizmo_axes, getattr(self, "act_drop", None)):
            if w is not None:
                w.setEnabled(ok)
        if not ok and self.gizmo.mode in ("move", "rotate", "scale"):
            self.set_gizmo_mode("select")

    def _set_model_mode(self, on):
        if getattr(self, "_crop_mode", on) != on and getattr(self.viewer, "crop", None):
            self.crop_clear()                             # a picture's crop means nothing for 3D, and back
        self._crop_mode = on
        if not on:
            self.toggle_check_panel(False)       # the side panels belong to the 3D view
            self.toggle_uv_panel(False)
            self.outliner.hide()
            self.lod_state = None
            self.coll_state = None
            self.viewer.r3d.collision_lines = None
            if getattr(self, "_checker_dlg", None) is not None:
                self._checker_dlg.close()        # so does the UV checker window
        self.tb_view.setVisible(not on)
        if on and hasattr(self, "tb_b"):
            self.tb_b.setVisible(False)
        self.tb_3d.setVisible(on)
        self.tb_3d2.setVisible(on)
        maps_act = getattr(self, "_maps_action", None)
        exp_act = getattr(self, "act_export_main", None)
        only3d = getattr(self, "_tb_main_3d_only", [])
        always = getattr(self, "_tb_main_always", [])
        for a in self.tb_main.actions()[1:]:
            if a in always:
                a.setVisible(True)                       # spacer, Settings, About
            elif a in only3d:
                a.setVisible(on)                         # mouse hint and About (the 3D bar has no room)
            else:
                a.setVisible(not on or a is maps_act or a is exp_act or a is getattr(self, "act_tile", None))   # Maps, Export, Tile stay
        if exp_act is not None:
            exp_act.setToolTip(self.EXPORT_TIP_3D if on else self.EXPORT_TIP_2D)
        self.transport.setVisible(not on)
        if not on and getattr(self, "cam_bar", None) is not None:
            self.cam_bar.reset()
            self._cam_model_path = None
        if not on:
            self.apply_view_settings()       # restores the OCIO widgets' visibility

    def open_model(self, path):
        self.stop()
        if self.seq_b is not None:
            self.close_b()
        if self.viewer.model_error:
            QtWidgets.QMessageBox.warning(self, APP_NAME, "The 3D viewer could not start on this GPU/driver:\n\n"
                                          + self.viewer.model_error)
            return
        self.stop()
        self._clear_freeze()
        self.seq = None
        self.btn_sessions.hide()
        self.layers = []
        self.health = self._empty_health()
        if self.verify_job:
            self.verify_job["cancel"] = True
            self.verify_job = None
        self.banner.hide()
        self.cache.set_sequence(None)
        self.settings.setValue("last_dir", os.path.dirname(path))
        self._add_recent(os.path.abspath(path))
        self.model_req += 1
        req = self.model_req
        self.viewer.set_overlay(f"Loading model {os.path.basename(path)}…")
        self.setWindowTitle(f"{os.path.basename(path)}  —  {APP_NAME} {VERSION}")

        def work():
            try:
                m = model3d.load_model(path)
                self.bridge.modelLoaded.emit(m, "", req)
            except Exception as ex:
                self.bridge.modelLoaded.emit(None, str(ex) or type(ex).__name__, req)

        import threading
        threading.Thread(target=work, daemon=True).start()

    def show_asset_preview(self):
        self.lod_back_to_base()
        import preview
        preview.show(self)

    GRID_COLOURS = [("Grey (default)", "#6b6b73"), ("Light", "#c8c8d0"), ("White", "#ffffff"), ("Dark", "#2a2a2e"),
                    ("Black", "#000000"), ("Yellow", "#ffd84a"), ("Cyan", "#32d7ff")]

    def _apply_grid_colour(self):
        c = QtGui.QColor(self.settings.value("grid_col3d", "#6b6b73"))
        r = self.viewer.r3d
        r.grid_color = (c.redF(), c.greenF(), c.blueF())
        r.grid_alpha = float(self.settings.value("grid_alpha3d", 0.6))
        self.viewer.update()

    def _fill_grid_colour_menu(self, m):
        m.clear()
        cur = str(self.settings.value("grid_col3d", "#6b6b73")).lower()
        for name, col in self.GRID_COLOURS:
            pm = QtGui.QPixmap(12, 12)
            pm.fill(QtGui.QColor(col))
            a = m.addAction(QtGui.QIcon(pm), name)
            a.setCheckable(True)
            a.setChecked(cur == col)
            a.triggered.connect(lambda _=False, c=col: (self.settings.setValue("grid_col3d", c), self._apply_grid_colour()))

        def other():
            c = QtWidgets.QColorDialog.getColor(QtGui.QColor(cur), self, "Grid colour")
            if c.isValid():
                self.settings.setValue("grid_col3d", c.name())
                self._apply_grid_colour()
        m.addAction("Other…").triggered.connect(other)
        m.addSeparator()
        al = float(self.settings.value("grid_alpha3d", 0.6))
        for name, v in (("Faint", 0.3), ("Normal", 0.6), ("Strong", 0.9)):
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(abs(al - v) < 0.05)
            a.triggered.connect(lambda _=False, v=v: (self.settings.setValue("grid_alpha3d", v), self._apply_grid_colour()))

    def _set_grid_world(self, on):
        self.grid_world = bool(on)
        self.settings.setValue("grid_world", self.grid_world)
        r = self.viewer.r3d
        r.grid_world = self.grid_world
        r._grid_dirty = True
        if not self.act_grid3d.isChecked():
            self.act_grid3d.setChecked(True)
        self.viewer.update()

    def show_lods(self):
        import lods
        lods.show(self)

    def _fill_map_combo(self, model):
        """The Textures list of the 3D toolbar: the model's maps, the UV checkers and Picture…"""
        self.cb_map3d.blockSignals(True)
        self.cb_map3d.clear()
        names = model.map_names

        for n in names:
            if n == "Roughness / Metallic":           # glTF: G = roughness, B = metallic (R often occlusion)
                self.cb_map3d.addItem("Roughness / Metallic (all channels)", (n, -1))
                self.cb_map3d.addItem("    Roughness (G channel)", (n, 1))
                self.cb_map3d.addItem("    Metallic (B channel)", (n, 2))
                if "Occlusion" not in names:
                    self.cb_map3d.addItem("    R channel", (n, 0))
            elif n == "Occlusion" and model.format.startswith("glTF"):
                self.cb_map3d.addItem("Occlusion (R channel)", (n, 0))
            else:
                self.cb_map3d.addItem(n, (n, -1))
        if any(me.uvs is not None for me in model.meshes):
            if self.cb_map3d.count():
                self.cb_map3d.insertSeparator(self.cb_map3d.count())
            for label, _cells in view3d.CHECKER_SIZES:
                self.cb_map3d.addItem(label, (label, -1))      # UV test texture instead of the model's maps
            self.cb_map3d.addItem("UV checker settings…", ("__checker__", -1))
            self.cb_map3d.setItemData(self.cb_map3d.count() - 1, "Colours, cells, labels, arrows and lines of the "
                                      "UV checker (also used in the UV map)", QtCore.Qt.ToolTipRole)
            self.cb_map3d.insertSeparator(self.cb_map3d.count())
            last = self.settings.value("pic3d", "")
            if last and os.path.isfile(last):
                self._add_picture_item(last)
            self.cb_map3d.addItem("Picture…", ("__picture__", -1))
            self.cb_map3d.setItemData(self.cb_map3d.count() - 1,
                                      "Put any picture on the model for a look – a temporary texture,\n"
                                      "not one of the model's maps", QtCore.Qt.ToolTipRole)
        first = 0                                 # base colour first
        self.cb_map3d.setCurrentIndex(first)
        self._map3d_prev = first
        self.cb_map3d.blockSignals(False)
        import pbr
        self.viewer.r3d.map_name = pbr.PBR_KEY if self.pbr3d else (names[0] if names else "Base colour")
        if not names and self.cb_map3d.count():
            self.cb_map3d.setCurrentIndex(-1)     # no maps: nothing chosen until a checker is picked
        self.act_map3d.setVisible(self.cb_map3d.count() > 0)        # e.g. a model without UVs got some

    def textures_changed(self):
        """After maps were found or set in the Textures window: show them (same view, same objects)."""
        v, r = self.viewer, self.viewer.r3d
        m = v.model
        if m is None:
            return
        cam = (r.yaw, r.pitch, r.dist, np.array(r.target), r.radius)
        keep = (set(r.hidden), set(r.selected), r.use_textures)
        r.set_model(m)
        r.hidden, r.selected, _u = keep
        r.yaw, r.pitch, r.dist, r.target, r.radius = cam
        cur = self.cb_map3d.currentData()
        self._fill_map_combo(m)
        if cur:
            k = self.cb_map3d.findData(cur)
            if k >= 0:
                self.cb_map3d.setCurrentIndex(k)
        if m.map_names and not self.act_tex3d.isChecked():
            self.act_tex3d.setChecked(True)
        self._apply_3d()
        v.update()

    def show_textures(self):
        import textures
        textures.show(self)

    def _fill_setmaps_menu(self, menu):
        menu.clear()
        m = self.viewer.model
        menu.addAction("Textures – find, set, adjust…\tCtrl+Shift+X").triggered.connect(self.show_textures)
        menu.addAction("Make PBR maps from the colour texture…  (Normal, Height, AO, Roughness)").triggered.connect(
            self.show_pbrgen)
        if m is None:
            return
        sub = menu.addMenu("Adjust")
        n = 0
        for mi, mt in enumerate(m.materials):
            for name in model3d.MAP_ORDER + sorted(set(mt.maps) - set(model3d.MAP_ORDER)):
                if mt.maps.get(name) is None:
                    continue
                adj = (mi, name) in (getattr(m, "tex_adjust", None) or {})
                lab = (f"{mt.name or 'material ' + str(mi)} – " if len(m.materials) > 1 else "") + name + \
                    ("  · adjusted" if adj else "")
                sub.addAction(lab + "…").triggered.connect(
                    lambda _=False, mi=mi, name=name: __import__("texadjust").show(self, mi, name))
                n += 1
        sub.setEnabled(n > 0)

    def show_pbrgen(self):
        """Make PBR maps (Normal, Height, Occlusion, Roughness) from a colour picture or the model's colour texture."""
        import pbrgen
        pbrgen.show(self)

    def show_turntable(self):
        self.lod_back_to_base()
        import turntable
        turntable.show(self)

    def toggle_perf(self, on=None):
        """The performance panel (RAM, CPU, GPU, disk) in the top-right corner of the view."""
        import perf
        if getattr(self, "perf_panel", None) is None:
            self.perf_panel = perf.PerfPanel(self)
        on = (not self.perf_panel.isVisible()) if on is None else bool(on)
        self.perf_panel.set_on(on)
        self.viewer.update()                              # corner notes move below / back up
        self.btn_perf.blockSignals(True)
        self.btn_perf.setChecked(on)
        self.btn_perf.blockSignals(False)
        self.settings.setValue("perf_on", on)

    def purge_memory(self):
        """Purge memory (as in After Effects): the frame caches are emptied and read again from the playhead."""
        import perf
        freed = perf.purge(self)
        if self.cache_b is not None:
            freed += self.cache_b.purge()
        self.shown_index = -1
        if self.seq is not None:
            self.cache.set_playhead(self.cur)
            self.show_current()
        self.statusBar().showMessage(f"Purged: {freed / 1024 ** 2:.0f} MB of frames freed – reading again from "
                                     "the current frame", 5000)

    def show_record(self):
        """Record the 3D view (an animated model's animation) as a video or picture sequence."""
        if self.viewer.model is None:
            return
        import viewrec
        viewrec.show(self)

    def show_model_now(self, model):
        """Show an already loaded model (asset previews of a folder)."""
        self.model_req += 1
        self.on_model_loaded(model, "", self.model_req)

    def on_model_loaded(self, model, err, req):
        if req != self.model_req:
            return                            # another file was opened meanwhile
        if model is None:
            self.viewer.set_overlay(f"Could not load the model: {err}")
            return
        self.viewer.set_overlay("")
        self.viewer.frame = None
        r_ = self.viewer.r3d
        keep_cam = (r_.yaw, r_.pitch, r_.dist, np.array(r_.target), r_.z_up) if r_.cam_locked else None
        self.viewer.set_model(model)
        if keep_cam is not None:                          # Lock camera: the next model is seen the same way
            r_.yaw, r_.pitch, r_.dist, r_.target = keep_cam[0], keep_cam[1], keep_cam[2], keep_cam[3]
        self.anim_bar.set_model(model)
        if getattr(self, "btn_unfreeze", None) is not None:
            self.btn_unfreeze.hide()
        animated = getattr(model, "skeleton", None) is not None
        for w in [self.gizmo_btns[k] for k in ("move", "rotate", "scale") if k in self.gizmo_btns] + \
                [self.btn_snap, self.cb_gizmo_axes]:      # animated: they work on the still objects only
            w.setEnabled(True)
            w.setToolTip(w.toolTip().split("\n\n(off")[0].split("\n\n(animated")[0] +
                         ("\n\n(animated model: a character moves as a whole, its animation goes along)"
                          if animated else ""))
        meshcheck.forget()
        if self.check_bar.isVisible():
            QtCore.QTimer.singleShot(0, lambda: self.check_bar.run(fresh=False))   # the panels follow the new model
        if self.uv_panel.isVisible():
            QtCore.QTimer.singleShot(0, self.uv_panel.run)
        k = self._zup_key()
        mem = self._zup_memory()
        if k in mem and bool(mem[k]) != bool(self.viewer.r3d.z_up):
            self.viewer.r3d.z_up = bool(mem[k])           # remembered for this file
            self.viewer.r3d.fit()
        self.act_zup_mem.blockSignals(True)
        self.act_zup_mem.setChecked(k in mem)
        self.act_zup_mem.blockSignals(False)
        self.act_zup.blockSignals(True)
        self.act_zup.setChecked(self.viewer.r3d.z_up)
        self.act_zup.blockSignals(False)
        self._sync_gizmo_buttons()
        self.viewer.r3d.cam_note = ""
        if getattr(self, "cam_bar", None) is not None and getattr(self, "_cam_model_path", None) != model.path:
            self._cam_model_path = model.path
            self.cam_bar.reset()                          # camera keys belong to the scene they were made in
            if not self.viewer.r3d.cam_locked:
                self.viewer.r3d.FOV = 35.0                # the default lens again (about 38 mm)
            r9 = self.viewer.r3d
            try:
                r9.cam_speed = float(self.settings.value("cam_speed", 1.0))
            except (TypeError, ValueError):
                r9.cam_speed = 1.0
        if not getattr(self, "_bg_pic_loaded", False):    # the background picture of the last session
            self._bg_pic_loaded = True
            r3_ = self.viewer.r3d
            r3_.bg_pic_mode = self.settings.value("bg_pic_mode", "fill") or "fill"
            try:
                r3_.bg_pic_dim = float(self.settings.value("bg_pic_dim", 1.0))
            except (TypeError, ValueError):
                r3_.bg_pic_dim = 1.0
            bp = self.settings.value("bg_pic_path", "") or ""
            if bp and os.path.isfile(bp):
                self.set_bg_picture(bp, quiet=True)
        if self.viewer.r3d.ortho_auto:                    # a Front / Top … view of the last model
            self.viewer.r3d.ortho = self.viewer.r3d.ortho_auto = False
        if animated and model.path and self.settings.value("anim_drop_on_open", "false") == "true" and \
                not getattr(model, "merged", None) and getattr(model, "scene_state", None) is None:
            QtCore.QTimer.singleShot(0, lambda: self._drop_on_open(model))
        self._fill_map_combo(model)
        self.viewer.r3d.tex_chan = -1
        n_sets = meshcheck.uv_set_count(model)
        self.cb_uvset3d.blockSignals(True)
        self.cb_uvset3d.clear()
        for k in range(n_sets):
            self.cb_uvset3d.addItem(meshcheck.uv_set_label(model, k), k)
        self.cb_uvset3d.blockSignals(False)
        self.viewer.r3d.uv_set = 0
        self.act_uvset3d.setVisible(n_sets > 1)
        self._map3d_prev = self.cb_map3d.currentIndex()
        self.sel_meshes, self.sel_name = set(), ""
        if not getattr(self, "_keep_lods", False):
            self.lock_sel, self.lock_move = set(), set()
            self.pivot_only = False
            self.pivot_turned = set()
            self.model_frame = np.identity(3)
            r3 = self.viewer.r3d
            r3.measures, r3.measure_path, r3.measure_hover, r3.measures_shown = [], None, None, True
        self.obj_pivots, self.model_pivot, self.edit_undo = {}, np.zeros(3), []
        self.obj_frames = {}
        self.viewer.r3d.pivot_marks = []
        self.objects_panel.load(model)
        self.viewer.r3d.pick_skip = self._locked_meshes(self.lock_sel)
        # every object's own pivot from the start, so moving the whole model carries them along
        for n, gix, _t in self.objects_panel.groups:
            self.obj_pivots[n] = model_export.original_pivot([model.meshes[i] for i in gix])
        if self._single_object():                     # one object: its pivot is the model's pivot
            self.model_pivot = np.array(self.obj_pivots[self._single_object()], np.float64)
        self.viewer.r3d.length_fmt = self._length_text   # distances in the units in use
        self.viewer.r3d.area_fmt = self._area_text
        self.viewer.r3d.lod_note_fn = self._lod_note
        self.viewer.r3d.notes3d_fn = self._notes3d_items
        self.viewer.r3d.corner_top_fn = self._corner_top
        nmiss = sum(len(getattr(mt, "missing", {})) for mt in model.materials)
        if nmiss:
            QtCore.QTimer.singleShot(300, lambda n=nmiss: self.statusBar().showMessage(
                f"{n} texture(s) not found – Model ▸ Textures… (Ctrl+Shift+X) finds or sets them", 8000))
        if not getattr(self, "_keep_lods", False):
            self.coll_state = None
            self.viewer.r3d.collision_lines = None
            self.lod_state = self._lods_from_file(model)
            if self.lod_state:
                self.show_lod_level(0)                   # only LOD0 shown, the others one click away
            self.outliner.refresh_lods()
        if not getattr(self, "_keep_lods", False):
            try:                                          # for "Since opening" in the Budget tab
                import budget
                self.budget_open = {k: budget.summary(model, self.lod_state, None, k) for _n, k in budget.TARGETS}
            except Exception:                             # noqa: BLE001
                self.budget_open = None
            try:
                import budget
                import anim3d
                with anim3d.at_rest(model):               # compared later in the rest pose too
                    self.xform_open = budget.xform_snapshot(model, self.objects_panel.groups, self.obj_pivots,
                                                            {n: np.array(self._obj_frame(n, ix)) for n, ix, _t in
                                                             self.objects_panel.groups})
            except Exception:                             # noqa: BLE001
                self.xform_open = None
            self.pivot_open = (np.array(self.model_pivot, np.float64),
                               {n: np.array(p, np.float64) for n, p in self.obj_pivots.items()})
            self.exported_sig = ()                        # nothing changed yet, so nothing to export
        if self.settings.value("outliner", "false") in (True, "true"):
            self.toggle_outliner(True)
        self._update_pivot_marks()                    # Show pivots on: the new model's pivot at once
        self._apply_3d()
        self._apply_units()
        self._set_model_mode(True)
        self.act_map3d.setVisible(self.cb_map3d.count() > 0)
        folder = os.path.dirname(model.path)
        self.setWindowTitle(f"{os.path.basename(model.path)}  —  {folder}  —  {APP_NAME} {VERSION}")
        pend = getattr(self, "_pending_model_session", None)
        self._pending_model_session = None
        self.session_path = ""
        if pend and os.path.normcase(pend[0]) == os.path.normcase(os.path.abspath(model.path)):
            self._apply_model_session(pend[1], pend[2])
        self._notes3d_load(model)
        self.set_uv_faces({})
        if getattr(model, "scene_state", None) is not None:
            self._apply_scene_state(model)
        if model.warnings:
            self.statusBar().showMessage(f"{len(model.warnings)} warning(s) – right-click the model for details", 6000)

    # ---------- scenes (.exrscene) ----------
    def save_scene(self, ask=True):
        """Save scene (Ctrl+S in 3D): the open model as it is now, with everything done to it, in one file."""
        import scene3d
        m = self.viewer.model
        if m is None:
            return
        cur = m.path if m.path.lower().endswith(scene3d.EXT) else ""
        p = cur
        if ask or not p:
            start = cur or os.path.splitext(m.path)[0] + scene3d.EXT
            p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save scene", start,
                                                         f"EXR View scene (*{scene3d.EXT})")
            if not p:
                return
            if not p.lower().endswith(scene3d.EXT):
                p += scene3d.EXT
        state = self._scene_state()
        old_path, old_edited = m.path, getattr(m, "edited", False)
        try:
            m.source_path = getattr(m, "source_path", None) or m.path
            m.path = p                                    # the scene is its file from now on
            size = self._run_busy("Save scene", f"Saving {os.path.basename(p)} …",
                                  lambda: scene3d.save(p, m, state, VERSION))
        except Exception as ex:                          # noqa: BLE001
            m.path, m.edited = old_path, old_edited
            QtWidgets.QMessageBox.warning(self, "Save scene", f"Could not save the scene:\n{ex}")
            return
        self._after_scene_saved(m, p, old_path, size)

    def _scene_state(self):
        """Everything about the open 3D model that is not in the model itself (pivots, locks, camera …)."""
        m = self.viewer.model
        r = self.viewer.r3d
        ab = self.anim_bar
        state = {
            "pivots": {k: np.asarray(v, np.float64) for k, v in self.obj_pivots.items()},
            "model_pivot": np.asarray(self.model_pivot, np.float64),
            "frames": {k: np.asarray(v, np.float64) for k, v in self.obj_frames.items()},
            "model_frame": np.asarray(getattr(self, "model_frame", np.identity(3)), np.float64),
            "lock_sel": set(self.lock_sel), "lock_move": set(self.lock_move),
            "pivot_turned": set(getattr(self, "pivot_turned", set())),
            "hidden": self.objects_panel.hidden_names(),
            "z_up": bool(r.z_up),
            "camera": (float(r.yaw), float(r.pitch), float(r.dist), np.asarray(r.target, np.float64)),
            "fov": float(r.FOV),
            "display": self.cb_disp3d.currentIndex(),
            "map": self.cb_map3d.currentText(), "textures": self.act_tex3d.isChecked(),
            "grid": self.act_grid3d.isChecked(), "axes": self.act_axes3d.isChecked(),
            "ortho": (bool(r.ortho), bool(r.ortho_auto)),
            "camanim": self.cam_bar.state(),
            "crop": (list(self.viewer.crop) if getattr(self.viewer, "crop", None) else None,
                     float(getattr(self.viewer, "crop_aspect", 0.0) or 0.0),
                     (self.viewer.width(), self.viewer.height()), bool(getattr(self.viewer, "crop_hidden", False))),
            "bg_pic": (getattr(r, "bg_pic_path", "") if r.bg_pic is not None else "", r.bg_pic_mode, r.bg_pic_dim),
            "units": self.cb_units3d.currentText(),
            "anim": None if getattr(m, "skeleton", None) is None else {
                "take": ab.cb_take.currentIndex(), "t": float(ab.t), "marks": copy.deepcopy(ab.marks),
                "rest": ab.bt_rest.isChecked(), "place": ab.cb_place.currentIndex()},
            "frozen_note": getattr(r, "frozen_note", ""),
            "notes3d": [dict(n) for n in getattr(self, "notes3d", [])],
        }
        return state

    def _after_scene_saved(self, m, p, old_path, size):
        # the camera views kept for the source file come along
        try:
            allv = json.loads(self.settings.value("cam_views", "{}") or "{}")
            ok_ = os.path.normcase(os.path.abspath(old_path))
            nk = os.path.normcase(os.path.abspath(p))
            if ok_ in allv and nk not in allv:
                allv[nk] = allv[ok_]
                self.settings.setValue("cam_views", json.dumps(allv))
        except Exception:                                 # noqa: BLE001
            pass
        self._add_recent(os.path.abspath(p))
        self.mark_exported()                              # leaving now asks nothing: it is saved
        self.setWindowTitle(f"{os.path.basename(p)}  —  {os.path.dirname(p)}  —  {APP_NAME} {VERSION}")
        self.statusBar().showMessage(f"Scene saved: {os.path.basename(p)} ({size / 1024 ** 2:.1f} MB) – open it "
                                     "like any model; Ctrl+S saves it again", 6000)

    def _apply_scene_state(self, model):
        st = model.scene_state or {}
        r = self.viewer.r3d
        self.obj_pivots = dict(st.get("pivots", self.obj_pivots))
        self.model_pivot = np.asarray(st.get("model_pivot", self.model_pivot), np.float64)
        self.obj_frames = dict(st.get("frames", {}))
        self.model_frame = np.asarray(st.get("model_frame", np.identity(3)))
        self.lock_sel, self.lock_move = set(st.get("lock_sel", ())), set(st.get("lock_move", ()))
        self.pivot_turned = set(st.get("pivot_turned", ()))
        r.pick_skip = self._locked_meshes(self.lock_sel)
        if bool(st.get("z_up", r.z_up)) != bool(r.z_up):
            r.z_up = bool(st["z_up"])
            self.act_zup.blockSignals(True)
            self.act_zup.setChecked(r.z_up)
            self.act_zup.blockSignals(False)
        d = st.get("display")
        if d is not None and 0 <= d < self.cb_disp3d.count():
            self.cb_disp3d.setCurrentIndex(d)
        for act, key in ((self.act_tex3d, "textures"), (self.act_grid3d, "grid"), (self.act_axes3d, "axes")):
            if key in st:
                act.setChecked(bool(st[key]))
        mi = self.cb_map3d.findText(st.get("map", ""))
        if mi >= 0:
            self.cb_map3d.setCurrentIndex(mi)
        u = self.cb_units3d.findText(st.get("units", ""))
        if u >= 0:
            self.cb_units3d.setCurrentIndex(u)
        an = st.get("anim")
        ab = self.anim_bar
        if an and getattr(model, "skeleton", None) is not None:
            ab.marks = an.get("marks", {}) or {}
            ab.cb_take.setCurrentIndex(max(0, min(an.get("take", 0), ab.cb_take.count() - 1)))
            ab.bt_rest.setChecked(bool(an.get("rest", False)))
            if 0 <= an.get("place", -1) < ab.cb_place.count():
                ab.cb_place.setCurrentIndex(an["place"])
            ab.t = float(an.get("t", 0.0))
            ab.apply()
            try:
                ab._marks_changed()
            except Exception:                             # noqa: BLE001
                pass
        if st.get("frozen_note"):
            r.frozen_note = st["frozen_note"]
        self.objects_panel.refresh()
        self.objects_panel.set_hidden_names(st.get("hidden", []))
        r.ortho, r.ortho_auto = st.get("ortho", (False, False))
        r.FOV = float(st.get("fov", 35.0))
        if "camanim" in st:
            self.cam_bar.load_state(st["camanim"])
        if "crop" in st:
            c_, a_, sz = st["crop"][:3]
            self.viewer.crop_hidden = bool(st["crop"][3]) if len(st["crop"]) > 3 else False
            v_ = self.viewer
            v_.crop = list(c_) if c_ else None
            v_.crop_aspect = float(a_ or 0.0)
            v_.crop_edit = False
            v_._crop_size = tuple(sz)                    # it follows the view's size from the one it was saved at
            self._crop_sync()
        if "bg_pic" in st:
            bp, r.bg_pic_mode, r.bg_pic_dim = st["bg_pic"]
            if bp and os.path.isfile(bp):
                self.set_bg_picture(bp, quiet=True)
            elif not bp:
                r.set_bg_picture(None)
        cam = st.get("camera")
        if cam:
            r.yaw, r.pitch, r.dist = cam[0], cam[1], cam[2]
            r.target = np.asarray(cam[3], np.float32)
            r._grid_dirty = True
        self._update_pivot_marks()
        self.exported_sig = ()
        model.edited = False
        model.scene_state = None
        self.viewer.update()
        if getattr(self, "_redo_restoring", False):
            return
        self.statusBar().showMessage(f"Scene opened: {os.path.basename(model.path)}"
                                     + (f"  (saved by EXR View {model.scene_app})" if getattr(model, "scene_app", "")
                                        else ""), 6000)

    def _is_scene(self):
        m = self.viewer.model
        return m is not None and m.path.lower().endswith(".exrscene")

    def _apply_model_session(self, d, p):
        import numpy as np
        r = self.viewer.r3d
        ds = d.get("display", {})
        for act, k in ((self.act_tex3d, "textures"), (self.act_grid3d, "grid"), (self.act_axes3d, "axes")):
            if k in ds:
                act.setChecked(bool(ds[k]))
        if "mode" in ds and 0 <= int(ds["mode"]) < self.cb_disp3d.count():
            self.cb_disp3d.setCurrentIndex(int(ds["mode"]))
        if ds.get("lines"):
            self._set_line_colour(ds["lines"], key="line_col3d")
        if "hidden" in ds:
            self.objects_panel.set_hidden_names(ds.get("hidden") or [])
        if ds.get("shaded_wire"):
            self._set_line_colour(ds["shaded_wire"], key="swire_col3d")
        pic = ds.get("picture", "")
        if pic and os.path.isfile(pic) and self._picture_index() >= 0:
            self.cb_map3d.blockSignals(True)
            self._add_picture_item(pic)
            self.cb_map3d.blockSignals(False)
        i = self.cb_map3d.findText(ds.get("map", ""))
        if i >= 0:
            self.cb_map3d.setCurrentIndex(i)
        i = self.cb_units3d.findText(ds.get("units", ""))
        if i >= 0:
            self.cb_units3d.setCurrentIndex(i)
        cam = d.get("camera", {})
        if "z_up" in cam and bool(cam["z_up"]) != bool(r.z_up):
            r.z_up = bool(cam["z_up"])
            r.fit()
            self.act_zup.blockSignals(True)
            self.act_zup.setChecked(r.z_up)
            self.act_zup.blockSignals(False)
        try:
            r.yaw, r.pitch, r.dist = float(cam["yaw"]), float(cam["pitch"]), float(cam["dist"])
            r.target = np.array(cam["target"], np.float32)
        except (KeyError, TypeError, ValueError):
            pass
        r._grid_dirty = True
        self._apply_3d()
        self._apply_units()
        self.viewer.update()
        self.session_path = p
        self._add_recent(p)
        self.statusBar().showMessage(f"Session opened: {os.path.basename(p)}", 6000)

    def _size_text(self, size):
        mpu, _ = self._effective_units()
        if not mpu:
            return f"{size[0]:.4g} × {size[1]:.4g} × {size[2]:.4g} (units unknown)"
        unit = model3d.unit_label(mpu)
        txt = f"{size[0]:.4g} × {size[1]:.4g} × {size[2]:.4g} {unit}"
        return txt + "   =  " + " × ".join(model3d.format_length(s * mpu) for s in size)

    def show_model_info(self, gpos):
        m = self.viewer.model
        lo, hi = m.bmin, m.bmax
        size = hi - lo
        try:
            fsize = os.path.getsize(m.path)
        except OSError:
            fsize = 0
        import retopo as retopo_
        rows = [("Format", m.format), ("Meshes", f"{len(m.meshes)}"),
                ("Vertices", f"{m.n_vertices:,}".replace(",", " ")),
                ("Triangles", f"{m.n_triangles:,}".replace(",", " ")),
                *([("Faces", (f"{sum(retopo_.counts(me)[0] for me in m.meshes):,} quads"
                              f" + {sum(retopo_.counts(me)[1] for me in m.meshes):,}"
                              " triangles  (quads are drawn as 2 triangles each)").replace(",", " "))]
                  if any(retopo_.counts(me)[0] for me in m.meshes) else []),
                ("Materials", f"{len(m.materials)}"), ("Textures", f"{m.n_textures}" + (f"  ({', '.join(m.map_names)})" if m.map_names else "")),
                ("Size (bounding box)", self._size_text(size)),
                ("Units", self._effective_units()[1].replace("Units: ", "")),
                ("Up axis", m.up_axis + ("  (shown Z-up)" if self.viewer.r3d.z_up else "")),
                ("File size", _fmt_size(fsize)), ("Loaded in", f"{m.load_ms:.0f} ms"),
                *([("Animation", ", ".join(f"{a.name} ({a.duration:.2f} s)" for a in m.skeleton.anims))]
                  if getattr(m, "skeleton", None) is not None and m.skeleton.anims else []),
                *([("Animation", f"{m.anim_skipped} take(s) – not read (opened as Still)")]
                  if getattr(m, "anim_skipped", 0) else []),
                ("File", m.path)]
        mats = [f"{x.name}" + (f"  –  {', '.join(x.maps)}" if x.maps else "  –  no textures") for x in m.materials[:12]]
        esc = lambda t: (t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        html = (f"<div style='font-size:14px; font-weight:bold; margin-bottom:6px'>{esc(os.path.basename(m.path))}</div>"
                "<table cellspacing='0' cellpadding='2'>")
        for k, v in rows:
            html += f"<tr><td style='color:#999; padding-right:14px'>{esc(k)}</td><td>{esc(v)}</td></tr>"
        if mats:
            html += "<tr><td colspan='2' style='color:#777; padding-top:8px'>Materials</td></tr>"
            for t in mats:
                html += f"<tr><td colspan='2' style='color:#bbb'>{esc(t)}</td></tr>"
        ops = list(getattr(m, "uv_changes", []) or [])     # what was done to it (fast – no model check)
        if ops:
            html += "<tr><td colspan='2' style='color:#777; padding-top:8px'>Changes since opening</td></tr>"
            for c in ops[-14:]:
                html += f"<tr><td colspan='2' style='color:#9fd39f'>{esc(c)}</td></tr>"
        if m.warnings:
            html += "<tr><td colspan='2' style='color:#d9a441; padding-top:8px'>Warnings</td></tr>"
            for w in m.warnings[:10]:
                html += f"<tr><td colspan='2' style='color:#d9a441'>{esc(w)}</td></tr>"
        html += "</table>"
        plain = os.path.basename(m.path) + "\n" + "\n".join(f"{k}: {v}" for k, v in rows) + \
            ("\nWarnings:\n" + "\n".join(m.warnings) if m.warnings else "") + \
            ("\nChanges since opening:\n" + "\n".join(ops) if ops else "")

        def show_in_explorer():
            if sys.platform == "win32":
                import subprocess
                subprocess.Popen(["explorer", "/select,", os.path.normpath(m.path)])
            else:
                QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(os.path.dirname(m.path)))

        self._info_popup = InfoPopup(html, plain, [
            ("Copy info", lambda: QtGui.QGuiApplication.clipboard().setText(plain)),
            ("Copy path", lambda: QtGui.QGuiApplication.clipboard().setText(m.path)),
            ("Show in Explorer", show_in_explorer)], self)
        self._info_popup.show_at(gpos)

    # ---------- info popup (right click) ----------
    def show_info(self, gpos):
        if self.viewer.model is not None:
            self.show_model_info(gpos)
            return
        if not self.seq:
            return
        is_b = self.seq_b is not None and self.viewer.info_b
        seq, cur, health = self.seq, self.cur, self.health
        layers = self.layers
        frozen = False
        if not is_b and self.freeze_a is not None and self.freeze_a[0] < len(seq):
            cur, frozen = self.freeze_a[0], True      # the info of the frame that is on screen
        if is_b:
            bi = self.freeze_b[0] if self.freeze_b is not None else self.b_idx()
            frozen = self.freeze_b is not None
            seq, health, layers = self.seq_b, (self.health_b or self._empty_health()), []
            if bi < 0:
                QtWidgets.QToolTip.showText(gpos, f"B: {seq.label}\n{self._b_problem()}", self)
                return
            cur = bi
        path = seq.paths[cur]
        try:
            info = core.file_info(path)
        except Exception as e:
            info = {"error": str(e)}
        n = len(seq)
        first, last = seq.frames[0], seq.frames[-1]
        missing = (last - first + 1) - n
        # sequence size on disk (exact for normal sizes, estimated for huge sequences)
        try:
            cur_size = os.path.getsize(path)
        except OSError:
            cur_size = 0
        if seq.video is not None:
            total_txt = _fmt_size(cur_size)
        elif n <= 3000:
            total = 0
            for p in seq.paths:
                try:
                    total += os.path.getsize(p)
                except OSError:
                    pass
            total_txt = _fmt_size(total)
        else:
            total_txt = "≈ " + _fmt_size(cur_size * n)
        fps = self.sp_fps.value()
        dur = n / fps if fps else 0
        rows = []

        def row(k, v):
            rows.append((k, str(v)))

        if "error" in info:
            row("Error", info["error"])
        else:
            row("Format", info["format"] + (f"  ({info['parts']} parts)" if info.get("parts", 1) > 1 else ""))
            row("Resolution", f"{info['width']} × {info['height']}")
            if "display_window" in info:
                row("Display window", info["display_window"])
                row("Data window", info["data_window"])
            if "pixel_aspect" in info:
                row("Pixel aspect", info["pixel_aspect"])
            nch = len(info["channels"])
            row("Bit depth", info["bit_depth"])
            row("Channels", f"{nch}{'  (with alpha)' if info['alpha'] else '  (no alpha)'}: "
                            + ", ".join(info["channels"][:12]) + (" …" if nch > 12 else ""))
            if len(layers) > 1:
                row("Layers (AOVs)", f"{len(layers)}: " + ", ".join(l.name for l in layers[:10])
                    + (" …" if len(layers) > 10 else ""))
            if info.get("compression"):
                row("Compression", info["compression"])
            if info.get("colorspace"):
                row("Colour space", info["colorspace"])
        if seq.is_folder:
            row("Files in folder", f"{n}   (this is file {cur + 1})")
        else:
            row("Frames", f"{n}   ({first} – {last})")
            if missing > 0:
                row("⚠ Missing frames", f"{missing}: {core.format_ranges(health['missing'], 8)}")
            bad = sorted(health["errors"] | set(health["empty"]))
            if bad:
                row("⚠ Unreadable / empty", f"{len(bad)}")
        if seq.video is not None:
            vf = seq.video.fps
            row("Duration", f"{n / vf:.2f} s at {vf:g} fps (from the file)" if vf else f"{dur:.2f} s at {fps:g} fps")
            row("Size on disk", total_txt)
        else:
            row("Duration", f"{dur:.2f} s at {fps:g} fps")
            row("Size on disk", f"{total_txt}   (this frame {_fmt_size(cur_size)})")
        if len(seq) == 1 and is_b:
            row("Current frame", f"{os.path.basename(path)}   (still image, shown on every frame)")
        else:
            row("Frozen frame" if frozen else "Current frame", f"{seq.frames[cur]}   {os.path.basename(path)}")
        row("Folder", os.path.dirname(path))
        meta = info.get("metadata", {}) if "error" not in info else {}
        meta_rows = list(meta.items())[:12]

        esc = lambda t: (t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        title = (("B  " if is_b else "A  ") if self.seq_b is not None else "") + seq.label
        html = (f"<div style='font-size:14px; font-weight:bold; margin-bottom:6px'>{esc(title)}</div>"
                "<table cellspacing='0' cellpadding='2'>")
        for k, v in rows:
            html += f"<tr><td style='color:#999; padding-right:14px'>{esc(k)}</td><td>{esc(v)}</td></tr>"
        if meta_rows:
            html += "<tr><td colspan='2' style='color:#777; padding-top:8px'>Metadata</td></tr>"
            for k, v in meta_rows:
                html += f"<tr><td style='color:#888; padding-right:14px'>{esc(k)}</td><td style='color:#bbb'>{esc(v)}</td></tr>"
        html += "</table>"
        plain = title + "\n" + "\n".join(f"{k}: {v}" for k, v in rows + meta_rows)
        changes = self.changes_since_open()          # the same list for A and B (B items are in it)
        if changes is not None:
            html += ("<div style='color:#9ad0ff; font-weight:bold; margin-top:10px'>Changes since opening</div>"
                     "<table cellspacing='0' cellpadding='1'>")
            if changes:
                for c in changes[:30]:
                    html += f"<tr><td>• {esc(c)}</td></tr>"
                if len(changes) > 30:
                    html += f"<tr><td style='color:#999'>… and {len(changes) - 30} more</td></tr>"
            else:
                html += "<tr><td style='color:#999'>No changes.</td></tr>"
            html += "</table>"
            plain += "\n\nChanges since opening:\n" + ("\n".join("- " + c for c in changes) if changes else "No changes.")

        def copy_info():
            QtGui.QGuiApplication.clipboard().setText(plain)

        def copy_path():
            QtGui.QGuiApplication.clipboard().setText(path)

        def show_in_explorer():
            if sys.platform == "win32":
                import subprocess
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            else:
                QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(os.path.dirname(path)))

        acts = [("Copy info", copy_info), ("Copy path", copy_path), ("Show in Explorer", show_in_explorer),
                ("All metadata…", lambda: self.show_metadata(keep=True))]
        if changes:
            txt = self.seq.label + " – changes since opening:\n" + "\n".join("- " + c for c in changes)
            acts.insert(1, ("Copy changes", lambda: QtGui.QGuiApplication.clipboard().setText(txt)))
        self._info_popup = InfoPopup(html, plain, acts, self)
        self._info_popup.show_at(gpos)

    # ---------- sequence health: missing / empty / broken frames ----------
    @staticmethod
    def _empty_health():
        return {"missing": [], "n_missing": 0, "gap_idx": [], "empty": [], "small": [],
                "errors": set(), "error_text": {}, "verified": False}

    def _check_health(self, seq):
        if self.verify_job:
            self.verify_job["cancel"] = True
            self.verify_job = None
        self.health = self._compute_health(seq)
        self._update_banner()

    def _compute_health(self, seq):
        h = self._empty_health()
        h["missing"] = core.missing_ranges(seq)
        h["n_missing"] = sum(b - a + 1 for a, b in h["missing"])
        if h["missing"]:
            h["gap_idx"] = [i for i, (a, b) in enumerate(zip(seq.frames, seq.frames[1:])) if b - a > 1]
        try:
            h["empty"], h["small"] = core.suspicious_sizes(seq)
        except Exception:
            pass
        return h

    def _health_parts(self):
        parts = self._health_parts_of(self.health)
        if self.seq_b is not None and self.health_b is not None:
            pb = self._health_parts_of(self.health_b)
            parts = ["A: " + p for p in parts] + ["B: " + p for p in pb]
        return parts

    def _health_parts_of(self, h):
        parts = []
        if h["n_missing"]:
            parts.append(f"{h['n_missing']} missing frame{'s' if h['n_missing'] > 1 else ''}: "
                         f"{core.format_ranges(h['missing'], 4)}")
        bad = sorted(h["errors"] | set(h["empty"]))
        if bad:
            parts.append(f"{len(bad)} unreadable / empty file{'s' if len(bad) > 1 else ''}")
        small = [i for i in h["small"] if i not in h["errors"]]
        if small:
            parts.append(f"{len(small)} suspiciously small file{'s' if len(small) > 1 else ''}")
        return parts

    def _update_banner(self):
        parts = self._health_parts()
        job = self.verify_job
        if job and not job["cancel"]:
            parts.append(f"checking {job['done']} / {job['total']}…")
        elif self.health["verified"] and not parts:
            self.banner.setText("✓ All frames checked: OK")
            self.banner.setStyleSheet("QPushButton { background:#2f6b3a; color:white; border:none; "
                                      "border-radius:3px; padding:2px 10px; font-weight:bold; }")
            self.banner.show()
            return
        if not parts:
            self.banner.hide()
            return
        severe = self.health["errors"] or self.health["empty"] or self.health["n_missing"]
        col = "#b3261e" if severe else "#b86a12"
        self.banner.setText("⚠ " + "   ·   ".join(parts))
        self.banner.setStyleSheet(f"QPushButton {{ background:{col}; color:white; border:none; border-radius:3px; "
                                  f"padding:2px 10px; font-weight:bold; }}")
        self.banner.show()

    def show_health(self):
        seq, h = self.seq, self.health
        if not seq:
            return
        lines = []
        if h["missing"]:
            lines.append(f"Missing frames ({h['n_missing']}):")
            lines.append("    " + core.format_ranges(h["missing"], 200))
        bad = sorted(h["errors"] | set(h["empty"]))
        if bad:
            lines.append(f"Unreadable or empty files ({len(bad)}):")
            for i in bad[:200]:
                why = "empty file (0 bytes)" if i in h["empty"] else h["error_text"].get(i, "cannot be read")
                lines.append(f"    {os.path.basename(seq.paths[i])}  –  {why}")
        small = [i for i in h["small"] if i not in h["errors"]]
        if small:
            lines.append(f"Suspiciously small files ({len(small)}) – much smaller than the others, "
                         f"maybe not fully written:")
            for i in small[:200]:
                try:
                    sz = _fmt_size(os.path.getsize(seq.paths[i]))
                except OSError:
                    sz = "?"
                lines.append(f"    {os.path.basename(seq.paths[i])}  ({sz})")
        if self.seq_b is not None and self.health_b is not None:
            hb, sb = self.health_b, self.seq_b
            blines = []
            if hb["missing"]:
                blines.append(f"Missing frames ({hb['n_missing']}):  " + core.format_ranges(hb["missing"], 200))
            for i in sorted(hb["errors"] | set(hb["empty"]))[:200]:
                why = "empty file (0 bytes)" if i in hb["empty"] else hb["error_text"].get(i, "cannot be read")
                blines.append(f"    {os.path.basename(sb.paths[i])}  –  {why}")
            for i in [i for i in hb["small"] if i not in hb["errors"]][:200]:
                blines.append(f"    {os.path.basename(sb.paths[i])}  – suspiciously small")
            if lines:
                lines.insert(0, f"A  {seq.label}:")
            lines.append(f"\nB  {sb.label}:")
            lines += blines or ["    No missing or broken frames found."]
        if not lines:
            lines.append("No missing or broken frames found." + ("" if h["verified"] else
                         "\n(Only files that were already loaded have been read. "
                         "'Check all frames' reads every file.)"))
        text = "\n".join(lines)
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("Sequence check")
        box.setIcon(QtWidgets.QMessageBox.Warning if self._health_parts() else QtWidgets.QMessageBox.Information)
        box.setText(f"{seq.label}  –  {len(seq)} files")
        box.setInformativeText(text if len(text) < 1500 else text[:1500] + "\n…")
        box.setDetailedText(text)
        copy_btn = box.addButton("Copy list", QtWidgets.QMessageBox.ActionRole)
        verify_btn = box.addButton("Check all frames", QtWidgets.QMessageBox.ActionRole)
        verify_btn.setToolTip("Read every file completely in the background, to find frames that are cut off or broken")
        verify_btn.setEnabled(not (self.verify_job and not self.verify_job["cancel"]))
        box.addButton(QtWidgets.QMessageBox.Close)
        box.exec()
        if box.clickedButton() is copy_btn:
            QtGui.QGuiApplication.clipboard().setText(f"{seq.label}\n{os.path.dirname(seq.paths[0])}\n{text}")
        elif box.clickedButton() is verify_btn:
            self.verify_all()

    def verify_all(self):
        """Read every frame in the background and mark the ones that cannot be read."""
        seq = self.seq
        if not seq:
            return
        if seq.video is not None:
            QtWidgets.QMessageBox.information(self, APP_NAME, "Check all frames works with image sequences; "
                                              "a video is one file.")
            return
        import threading
        from concurrent.futures import ThreadPoolExecutor
        self.verify_counter = getattr(self, "verify_counter", 0) + 1
        job = {"done": 0, "total": len(seq), "cancel": False, "id": self.verify_counter}
        self.verify_job = job
        self.health["verified"] = False
        self._update_banner()
        paths = list(seq.paths)

        def work():
            def one(i):
                if job["cancel"]:
                    return
                err = core.verify_frame(paths[i])
                job["done"] += 1
                self.bridge.verified.emit(i, err or "", job["id"])
            with ThreadPoolExecutor(max_workers=max(1, min(self.cache.n_workers, 6))) as ex:
                list(ex.map(one, range(len(paths))))
            self.bridge.verified.emit(-1, "", job["id"])

        threading.Thread(target=work, daemon=True).start()

    def on_verified(self, idx, err, job_id):
        job = self.verify_job
        if job is None or job["id"] != job_id:
            return
        if idx >= 0:
            if err:
                self.health["errors"].add(idx)
                self.health["error_text"][idx] = err
            if job["done"] % 10 == 0 or err:
                self._update_banner()
            return
        self.verify_job = None
        self.health["verified"] = not job["cancel"]
        self._update_banner()
        self.update_timeline()

    # ---------- layers / AOVs ----------
    def _setup_layers(self, path):
        try:
            self.layers = core.probe_layers(path)
        except Exception:
            self.layers = []
        idx = core.default_layer_index(self.layers, self.layer_name)
        self.cb_layer.blockSignals(True)
        self.cb_layer.clear()
        for l in self.layers:
            self.cb_layer.addItem(f"{l.name}   ({len(l.channels)} ch)")
        if idx >= 0:
            self.cb_layer.setCurrentIndex(idx)
        self.cb_layer.setEnabled(len(self.layers) > 1)
        self.cb_layer.blockSignals(False)
        # single-layer files use the fast default path (no layer filtering)
        self.cache.set_layer(self.layers[idx] if len(self.layers) > 1 and idx >= 0 else None)

    def on_layer(self, i):
        if not (0 <= i < len(self.layers)):
            return
        layer = self.layers[i]
        self.layer_name = layer.name
        self._clear_freeze()
        self.cache.set_layer(layer)
        self.shown_index = -1
        if self.seq:
            self.goto(self.cur)

    def cycle_layer(self, d):
        n = self.cb_layer.count()
        if n > 1:
            self.cb_layer.setCurrentIndex((self.cb_layer.currentIndex() + d) % n)

    # ---------- colour adjust ----------
    # ---------- overlays, rulers, guides ----------
    def overlays_changed(self):
        v = self.viewer
        if v.fit_mode and not v.pano and v.model is None and v.frame:
            want = overlays.RULER * v._dpr() / 2 if self.overlays.s.get("rulers") else 0.0
            if abs(v.pan.x() - want) > 0.5 or abs(v.pan.y() - want) > 0.5:
                v.fit()                                   # rulers shown / hidden: Fit makes room for them
        for a_ in (self.act_overlays, getattr(self, "act_overlays3d", None)):
            if a_ is not None:
                a_.blockSignals(True)
                a_.setChecked(bool(self.overlays.s["on"]))
                a_.blockSignals(False)
        if v.model is not None:
            v.update()
        if getattr(self, "_overlay_panel", None) is not None and self._overlay_panel.isVisible():
            self._overlay_panel.load()
        self.viewer.update()

    def toggle_guides_lock(self):
        self._toggle_overlay("guides_locked")
        on = self.overlays.s["guides_locked"]
        self.statusBar().showMessage("Guides locked (Ctrl+L unlocks)" if on else "Guides unlocked", 3000)

    def _toggle_overlay(self, key):
        ov = self.overlays
        if key in ("center", "grid", "thirds", "golden", "diagonals", "safe", "aspect"):
            ov.s[key] = not ov.s[key]
            if ov.s[key]:
                ov.s["on"] = True               # choosing an overlay shows the overlays
        else:
            ov.s[key] = not ov.s[key]
        ov.save()
        self.overlays_changed()

    def _fill_overlay_menu(self):
        m = self.overlay_menu
        m.clear()
        ov = self.overlays
        for key, text in (("center", "Centre cross"), ("grid", f"Grid  ({ov.s['rows']} × {ov.s['cols']})"),
                          ("thirds", "Rule of thirds"), ("golden", "Golden ratio"), ("diagonals", "Diagonals"),
                          ("safe", f"Safe areas  ({ov.s['action']:g} % / {ov.s['title']:g} %)")):
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(bool(ov.s[key]))
            a.triggered.connect(lambda _=False, k=key: self._toggle_overlay(k))
        am = m.addMenu("Aspect ratio mask")
        a = am.addAction("Off")
        a.setCheckable(True)
        a.setChecked(not ov.s["aspect"])
        a.triggered.connect(lambda: (ov.set(aspect=False), self.overlays_changed()))
        am.addSeparator()
        for n, v in overlays.ASPECTS:
            a = am.addAction(n)
            a.setCheckable(True)
            a.setChecked(bool(ov.s["aspect"]) and abs(float(ov.s["ratio"]) - v) < 1e-3)
            a.triggered.connect(lambda _=False, v=v: (ov.set(aspect=True, ratio=v, on=True), self.overlays_changed()))
        am.addSeparator()
        a = am.addAction(f"Custom: {overlays.custom_label(ov.s)}")
        a.setCheckable(True)
        a.setChecked(bool(ov.s["aspect"]) and float(ov.s["ratio"]) <= 0)
        a.triggered.connect(lambda: (ov.set(aspect=True, ratio=0.0, on=True), self.overlays_changed()))
        am.addAction("Custom ratio…").triggered.connect(self._custom_aspect)
        m.addSeparator()
        if self.viewer.model is None:                     # pictures only
            a = m.addAction("Burn-in\tCtrl+Shift+B")
            a.setCheckable(True)
            a.setChecked(self.burn_preview is not None)
            a.triggered.connect(lambda *_: self.burn_clicked())
            m.addSeparator()
            m.addAction("Rulers and guides: the Guides button next to this one").setEnabled(False)
            m.addSeparator()
        m.addAction("Overlay settings…").triggered.connect(self.show_overlay_panel)

    def _custom_aspect(self):
        """Overlays ▸ Aspect ratio mask ▸ Custom ratio…: any width × height (projections, LED walls …)."""
        ov = self.overlays
        cur = f"{float(ov.s.get('custom_w', ov.s['custom_ratio'])):g} x {float(ov.s.get('custom_h', 1.0)):g}"
        while True:
            txt, ok = QtWidgets.QInputDialog.getText(
                self, "Custom aspect ratio", "Width × height – e.g. 5760 x 1080, 32:9 or 2.4:", text=cur)
            if not ok:
                return
            wh = overlays.parse_ratio(txt)
            if wh:
                break
            QtWidgets.QMessageBox.information(self, "Custom aspect ratio",
                                              "Type two numbers like 5760 x 1080 or 32:9, or one like 2.4 "
                                              "(between 1 : 100 and 100 : 1).")
            cur = txt
        ov.set(aspect=True, on=True, ratio=0.0, custom_w=wh[0], custom_h=wh[1], custom_ratio=wh[0] / wh[1])
        self.overlays_changed()
        self.statusBar().showMessage(f"Aspect ratio mask: {overlays.custom_label(ov.s)}", 4000)

    def _guides_clicked(self, *_):
        ov = self.overlays
        if not ov.guides:                                  # nothing to show yet: the rulers, to make guides
            if not ov.s["rulers"]:
                ov.s["rulers"] = True
                ov.save()
                self.overlays_changed()
            self.statusBar().showMessage("No guides yet – drag from the top ruler (horizontal) or the left ruler "
                                         "(vertical), or Guides ▸ New guide…", 6000)
        else:
            ov.s["guides_on"] = not ov.s["guides_on"]
            ov.save()
            self.overlays_changed()
            self.statusBar().showMessage(("Guides shown" if ov.s["guides_on"] else "Guides hidden – click Guides "
                                          "to show them again") + f"  ({len(ov.guides)})", 3000)
        self._sync_guides_button()

    def show_pixel_check(self):
        """Find NaN / Inf, negative values and fireflies in the frames (Ctrl+Shift+N)."""
        if self.viewer.model is not None:
            return
        import pixelcheck
        dlg = getattr(self, "_pixel_dlg", None)
        if dlg is not None and dlg.isVisible():
            dlg.close()
            self._sync_window_buttons()
            return
        if dlg is None:
            dlg = self._pixel_dlg = pixelcheck.make_dialog(self, QtCore, QtWidgets, QtGui)
            self._place_tool_window(dlg, "pixel")
        dlg._fill()
        dlg.show()
        dlg.raise_()
        self._sync_window_buttons()

    def show_flicker(self):
        """Brightness graph of the sequence (Ctrl+Shift+G)."""
        if self.viewer.model is not None:
            return
        import flicker
        dlg = getattr(self, "_flicker_dlg", None)
        if dlg is not None and dlg.isVisible():
            dlg.close()
            self._sync_window_buttons()
            return
        if dlg is None:
            dlg = self._flicker_dlg = flicker.make_dialog(self, QtCore, QtWidgets, QtGui)
            self._place_tool_window(dlg, "flicker")
        dlg.show()
        dlg.raise_()
        self._sync_window_buttons()

    def _do_export(self):
        if self.viewer.model is not None:
            self.export_model_dialog()
        else:
            exporter.run_export(self)

    def _lit(self, key, fn):
        """Run fn (it opens a window and waits) with its button coloured meanwhile."""
        w = {"export": getattr(self, "act_export_main", None), "print": None,
             "rename": getattr(self, "act_rename", None), "saveview": getattr(self, "btn_saveview", None),
             "settings": getattr(self, "act_settings", None), "about": getattr(self, "act_about", None)}[key]
        ws = [w] if w is not None else []
        if key == "print":                                 # one Print in each mode
            ws = [x for x in (getattr(self, "btn_print", None), getattr(self, "btn_saveview", None)) if x is not None]
        for x in ws:
            x.blockSignals(True)
            x.setChecked(True)
            x.blockSignals(False)
        QtWidgets.QApplication.processEvents()
        self._lit_now = key
        try:
            return fn()
        finally:
            self._lit_now = None
            for x in ws:
                x.blockSignals(True)
                x.setChecked(False)
                x.blockSignals(False)

    def _load_burn_preview(self):
        import burnin
        self.burn_preview = burnin.load(self.settings) if burnin.is_on(self.settings) else None

    def set_burn(self, on):
        """Burn-in on (shown over the picture and written by Export) or off. One setting for both."""
        self.settings.setValue("burn_on", bool(on))
        self._load_burn_preview()
        if not on:
            p = getattr(self, "_burn_panel", None)
            if p is not None and p.isVisible():
                p.close()
        self._sync_window_buttons()
        self.viewer.update()

    def toggle_burn_preview(self, on):                 # older name, kept for menus / tests
        self.set_burn(on)

    def show_burn_panel(self, parent=None):
        """The Burn-in settings window; burn-in is turned on while you set it."""
        import burnin
        self.set_burn(True)
        if parent is not None:                         # from Export (a modal window): its own modal copy
            burnin.make_panel(self, parent).exec()
            p = getattr(self, "_burn_panel", None)     # the button's window, if open, shows the changes too
            if p is not None:
                p.refresh()
            return
        p = getattr(self, "_burn_panel", None)
        if p is None:
            p = self._burn_panel = burnin.make_panel(self)
            self._place_tool_window(p, "burnin")
            p.setModal(False)
        p.show()
        p.raise_()
        p.activateWindow()

    def burn_clicked(self, *_):
        """Burn-in button / Ctrl+Shift+B: shows / hides the burn-in (its settings: the arrow next to it)."""
        if self.viewer.model is not None:
            return
        if self.burn_preview is None:
            self.set_burn(True)
            self.statusBar().showMessage("Burn-in on – shown here and written by Export (settings: the arrow next "
                                         "to the Burn-in button)", 4000)
        else:
            self.set_burn(False)
            self.statusBar().showMessage("Burn-in off", 2000)

    def _trim_restorable(self):
        import trim
        try:
            return bool(self.seq is not None and trim.restorable(self.seq))
        except OSError:
            return False

    def show_trim(self):
        """Trim to In / Out (Ctrl+Alt+T): copy the In / Out frames to a folder, move the others aside, or cut a
        video."""
        if self.seq is None or self.viewer.model is not None:
            return
        if self.play_range() is None and not self._trim_restorable():
            self.statusBar().showMessage("Trim: set In (I) and Out (O) first", 4000)
            return
        import trim
        d = trim.make_dialog(self, QtCore, QtWidgets, QtGui)
        d.exec()

    def show_contact_sheet(self):
        """Contact sheet: the frames of the sequence as small pictures in a grid (Ctrl+Shift+K)."""
        if self.seq is None or self.viewer.model is not None:
            self.statusBar().showMessage("Contact sheet: open a sequence first", 3000)
            return
        import contactsheet
        d = contactsheet.make_dialog(self, QtCore, QtWidgets, QtGui)
        self._lit("print", d.exec)

    def show_scopes(self):
        """Histogram, waveform, RGB parade, vectorscope (Ctrl+Shift+S)."""
        if self.viewer.model is not None:
            return
        import scopes
        dlg = getattr(self, "_scopes_win", None)
        if dlg is not None and dlg.isVisible():
            dlg.close()
            self._sync_window_buttons()
            return
        if dlg is None:
            dlg = self._scopes_win = scopes.make_window(self, QtCore, QtWidgets, QtGui)
            self._place_tool_window(dlg, "scopes")
        dlg.show()
        dlg.raise_()
        dlg._sig = None
        self._sync_window_buttons()

    def pixel_marks_changed(self):
        import pixelcheck
        res = self.pixel_issues if (self.pixel_seq is not None and self.pixel_seq is self.seq) else {}
        self.timeline.pixel_bad = {i for i, r in res.items() if pixelcheck.has_problem(r)}
        self.timeline.update()
        self.viewer.update()

    def pixel_marks_now(self):
        """(points, kinds, frame size) to draw on the frame on screen, or None."""
        dlg = getattr(self, "_pixel_dlg", None)
        if not self.pixel_issues or self.pixel_seq is not self.seq or self.seq is None:
            return None
        if dlg is None or not dlg.ck_show.isChecked():
            return None
        r = self.pixel_issues.get(self.cur)
        if not r or not len(r["pts"]):
            return None
        return r["pts"], r["kinds"], r["size"]

    def _sync_window_buttons(self):
        """Buttons that open a window are coloured while it is open (Tile)."""
        self._update_wave()
        nw = getattr(self, "_notes_win", None)            # the Notes window follows the frame shown
        if nw is not None and nw.isVisible() and getattr(self, "_notes_cur", None) != (self.seq, self.cur):
            self._notes_cur = (self.seq, self.cur)
            nw.frame_changed()
        an_ = getattr(self, "act_notes", None)
        if an_ is not None:
            an_.setEnabled(self.viewer.model is None)
        ad_ = getattr(self, "act_draw", None)
        if ad_ is not None:
            dw = getattr(self, "_draw_win", None)
            on = self.viewer.model is None and ((self.shapes_shown() and bool(self.shapes)) or
                                                (dw is not None and dw.isVisible()))
            if ad_.isChecked() != on:
                ad_.blockSignals(True)
                ad_.setChecked(on)
                ad_.blockSignals(False)
            txt = f"Draw ({len(self.shapes)})" if self.shapes else "Draw"
            if ad_.text() != txt:
                ad_.setText(txt)
            ad_.setEnabled(self.viewer.model is None)
            if dw is not None and dw.isVisible() and getattr(self, "_draw_cur", None) != (self.seq, self.cur):
                self._draw_cur = (self.seq, self.cur)
                dw.refresh()
        am_ = getattr(self, "act_meta", None)
        if am_ is not None:
            on = self.meta_overlay_on() and bool(self.meta_fields) and self.viewer.model is None
            if am_.isChecked() != on:
                am_.blockSignals(True)
                am_.setChecked(on)
                am_.blockSignals(False)
            am_.setEnabled(self.viewer.model is None)
        mw = getattr(self, "_meta_win", None)               # the Metadata window follows the frame shown
        if mw is not None and mw.isVisible():
            mw.frame_changed()
        if an_ is not None:
            on = self.notes_shown() and self.viewer.model is None and bool(self.notes)   # no notes: not lit
            if an_.isChecked() != on:
                an_.blockSignals(True)
                an_.setChecked(on)
                an_.blockSignals(False)
            txt = f"Notes ({len(self.notes)})" if self.notes else "Notes"
            if an_.text() != txt:
                an_.setText(txt)
        for an, dn in (("act_pixel", "_pixel_dlg"), ("act_flicker", "_flicker_dlg"), ("act_scopes", "_scopes_win"),
                       ("act_settings", "_settings_dlg")):
            b = getattr(self, an, None)
            if b is not None and not (an == "act_settings" and getattr(self, "_lit_now", None) == "settings"):
                d = getattr(self, dn, None)
                on = d is not None and d.isVisible()
                if b.isChecked() != on:
                    b.blockSignals(True)
                    b.setChecked(on)
                    b.blockSignals(False)
        fd = getattr(self, "_flicker_dlg", None)          # the graph's frame line follows the frame shown
        if fd is not None and fd.isVisible() and getattr(self, "_flk_cur", None) != self.cur:
            self._flk_cur = self.cur
            fd.graph.update()
        a = getattr(self, "act_burn", None)
        if a is not None:
            on = getattr(self, "burn_preview", None) is not None
            if a.isChecked() != on:
                a.blockSignals(True)
                a.setChecked(on)
                a.blockSignals(False)
            a.setEnabled(self.viewer.model is None)
        a = getattr(self, "act_tile", None)
        if a is not None:
            d = getattr(self, "_tile_dlg", None)
            on = d is not None and d.isVisible()
            if a.isChecked() != on:
                a.blockSignals(True)
                a.setChecked(on)
                a.blockSignals(False)

    def _sync_guides_button(self):
        self._sync_window_buttons()
        a = getattr(self, "act_guides", None)
        ov = getattr(self, "overlays", None)
        if a is None or ov is None:
            return
        on = bool(ov.s.get("guides_on")) and bool(ov.guides)
        if a.isChecked() != on:
            a.blockSignals(True)
            a.setChecked(on)
            a.blockSignals(False)
        n = len(ov.guides)
        txt = f"Guides ({n})" if n and not ov.s.get("guides_on") else "Guides"
        if a.text() != txt:
            a.setText(txt)

    def _fill_guides_menu(self):
        m = self.guides_menu
        m.clear()
        ov = self.overlays
        for key, text in (("guides_on", "Show guides\tCtrl+;"), ("guides_locked", "Lock guides\tCtrl+L"),
                          ("rulers", "Rulers\tCtrl+R")):
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(bool(ov.s[key]))
            a.triggered.connect(lambda _=False, k=key: self._toggle_overlay(k))
        um_menu = m.addMenu("Ruler units")
        for k_, n_ in overlays.UNITS:
            a = um_menu.addAction(n_)
            a.setCheckable(True)
            a.setChecked(ov.s.get("ruler_unit", "px") == k_)
            a.triggered.connect(lambda _=False, k=k_: (ov.set(ruler_unit=k), self.overlays_changed()))
        fd = self.viewer.file_dpi()
        um_menu.addSeparator()
        info = um_menu.addAction(f"DPI: {fd:g} (from the file)" if fd and ov.s.get("dpi_auto", True)
                                 else f"DPI: {float(ov.s.get('dpi', 300)):g} (set in Overlays…)")
        info.setEnabled(False)
        gc = m.addMenu(overlays.swatch(ov.s.get("guide_colour", "#5fd7ff")), "Guide colour")
        overlays.fill_guide_colour_menu(gc, ov, self.overlays_changed, self)
        m.addAction("New guide…").triggered.connect(lambda: self.viewer.new_guide_dialog())
        a = m.addAction(f"Clear guides  ({len(ov.guides)})")
        a.setEnabled(bool(ov.guides))
        a.triggered.connect(self.viewer.clear_guides)
        m.addSeparator()
        m.addAction("Overlay settings… (rulers, DPI)").triggered.connect(self.show_overlay_panel)

    def show_overlay_panel(self):
        p = getattr(self, "_overlay_panel", None)
        if p is None:
            p = self._overlay_panel = overlays.OverlayPanel(self)
            self._place_tool_window(p, "overlays")
        p.load()
        p.show()
        p.raise_()
        p.activateWindow()

    def show_grade(self):
        """The colour over the whole picture: Compose ▸ Look."""
        self.show_layers()
        d = getattr(self, "_layers_dlg", None)
        if d is not None:
            try:
                d.select_look()
            except RuntimeError:
                pass

    @staticmethod
    def _mark_combo(cb):
        """Coloured like a button that is on while not on its first (normal) choice."""
        on = cb.currentIndex() > 0
        if cb.property("on") != on:
            cb.setProperty("on", on)
            cb.style().unpolish(cb)
            cb.style().polish(cb)
            cb.update()

    def grade_clicked(self):
        """Grade button: switches the colour adjust off / on; nothing set yet: opens its settings."""
        if self.grade.is_identity():
            self._sync_grade_button()
            self.show_grade()
            return
        self.toggle_grade()

    def toggle_sepia(self):
        """Quick sepia on / off (full strength; the slider in Grade settings sets less)."""
        g = self.grade
        g.sepia = 0.0 if (g.on and g.sepia > 0) else 1.0
        if g.sepia > 0:
            g.on = True
        if getattr(self, "_grade_panel", None):
            self._grade_panel.load()
        self.grade_changed()
        self.statusBar().showMessage("Sepia " + ("on" if g.sepia > 0 else "off"), 2000)

    def reset_grade(self):
        self.grade.reset()
        self.grade.on = True
        if getattr(self, "_grade_panel", None):
            self._grade_panel.load()
        self.grade_changed()
        self.statusBar().showMessage("Colour adjust reset", 2000)

    def toggle_grade(self):
        self.grade.on = not self.grade.on
        if getattr(self, "_grade_panel", None):
            self._grade_panel.load()
        self.grade_changed()
        self.statusBar().showMessage("Colour adjust " + ("on" if self.grade.on else "off (before)"), 2000)

    def grade_changed(self, save=True):
        g = self.grade
        v = self.viewer
        raw_maps = getattr(self, "packing", None) is not None
        v.grade_vals = g.shader_values() if (g.active() and not raw_maps) else None
        v.look_vals = g.look_values() if v.grade_vals is not None else None
        v.cube_data = g.cube_in["data"] if (v.grade_vals is not None and g.cube_in is not None) else None
        v.grade_b = g.apply_b
        if save:
            self.settings.setValue("grade", g.to_json())
            self._look_changed()
        if getattr(self, "seq_b", None) is not None:
            self._sync_b_toolbar()
        if hasattr(self, "act_layers"):
            self.act_layers.setChecked(self._compose_on())
        d = getattr(self, "_layers_dlg", None)
        if d is not None:
            try:
                d.look_changed()
            except (RuntimeError, AttributeError):
                pass
        if hasattr(self, "act_grade"):
            active = not g.is_identity() and g.on
            self.act_grade.setText("Grade (off)" if (not g.is_identity() and not g.on) else "Grade")
            self.act_grade.setCheckable(True)              # coloured like the other buttons that are on
            self.act_grade.blockSignals(True)
            self.act_grade.setChecked(active)
            self.act_grade.blockSignals(False)
            self.act_grade.setToolTip(("Colour adjust: " + g.summary() + ("" if g.on else "  (switched off)")
                                       + "\nA click (or Ctrl+G) switches it off / on; the arrow: its settings") if not g.is_identity() else
                                      "Colour adjust: temperature, tint, contrast, saturation, lift / gamma / gain\n"
                                      "(view, export, print; LUT and CDL). A click switches it off / on (Ctrl+G);\n"
                                  "the arrow: its settings. Nothing set yet: a click opens the settings.")
        v.update()

    def _sync_grade_button(self):
        """A click must not change the colour: it only shows whether a colour adjust is on."""
        g = getattr(self, "grade", None)
        if g is None or not hasattr(self, "act_grade"):
            return
        self.act_grade.blockSignals(True)
        self.act_grade.setChecked(not g.is_identity() and g.on)
        self.act_grade.blockSignals(False)

    def default_fps(self):
        try:
            return float(self.settings.value("default_fps", 30.0))
        except (TypeError, ValueError):
            return 30.0

    BG3D = [("Dark grey (default)", "#33343a"), ("Mid grey", "#5a5c62"), ("Light grey", "#a8aab0"),
            ("Black", "#000000"), ("White", "#ffffff")]
    TEX_SIZES = [2048, 4096, 8192, 16384]
    CHECK_CACHE_MB = [256, 512, 1024, 2048, 5120, 10240]

    def _apply_3d_settings(self):
        """Background, largest texture size and saved-check limit from the settings."""
        s = self.settings
        c = QtGui.QColor(s.value("bg3d", "#33343a"))
        self.viewer.bg3d = (c.redF(), c.greenF(), c.blueF())
        model3d.MAX_TEXTURE = int(s.value("max_texture", 4096))
        meshcheck.CACHE_LIMIT = int(s.value("check_cache_mb", 1024)) * 1024 ** 2
        self.viewer.update()

    def show_settings(self):
        if self.viewer.model is not None:               # 3D has its own settings
            self.show_settings_3d()
            return
        dlg = getattr(self, "_settings_dlg", None)
        if dlg is None:
            dlg = QtWidgets.QDialog(self)
            dlg.setWindowTitle("Settings")
            lay = QtWidgets.QVBoxLayout(dlg)
            form = QtWidgets.QFormLayout()
            form.addRow("RAM cache", self.sp_ram)
            form.addRow("", QtWidgets.QLabel(f"<span style='color:#999'>How much memory cached frames may use. "
                                             f"This computer has {self.total_ram_gb:.0f} GB.<br>"
                                             f"With A|B compare it is shared half and half.</span>"))
            self.sp_def_fps = QtWidgets.QDoubleSpinBox()
            self.sp_def_fps.setRange(1, 240)
            self.sp_def_fps.setDecimals(3)
            self.sp_def_fps.setValue(self.default_fps())
            self.sp_def_fps.valueChanged.connect(lambda v: self.settings.setValue("default_fps", v))
            form.addRow("Frame rate", self.sp_def_fps)
            form.addRow("", QtWidgets.QLabel("<span style='color:#999'>Used for every image sequence you open. "
                                             "Videos play at their own rate.<br>The FPS field below the image "
                                             "changes it for the sequence you are looking at.</span>"))
            form.addRow("Threads", self.sp_workers)
            form.addRow("", QtWidgets.QLabel("<span style='color:#999'>How many frames are read at the same time. "
                                             "More is faster if the disk keeps up<br>(fast SSD: 8–16, network or "
                                             "hard disk: 2–4).</span>"))
            import appearance
            appearance.add_controls(form, self)
            lay.addLayout(form)
            bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
            bb.rejected.connect(dlg.close)
            lay.addWidget(bb)
            self._settings_dlg = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def show_settings_3d(self):
        s = self.settings
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("3D settings")
        lay = QtWidgets.QVBoxLayout(dlg)
        form = QtWidgets.QFormLayout()
        note = lambda txt: QtWidgets.QLabel(f"<span style='color:#999'>{txt}</span>")
        # background
        cb_bg = QtWidgets.QComboBox()
        for label, col in self.BG3D:
            cb_bg.addItem(label, col)
        cb_bg.addItem("Other colour…", "")
        cur = s.value("bg3d", "#33343a")
        k = cb_bg.findData(cur)
        if k < 0:
            cb_bg.insertItem(cb_bg.count() - 1, f"Custom {cur}", cur)
            k = cb_bg.count() - 2
        cb_bg.setCurrentIndex(k)

        def bg_chosen(i):
            col = cb_bg.itemData(i)
            if not col:
                c = QtWidgets.QColorDialog.getColor(QtGui.QColor(s.value("bg3d", "#33343a")), dlg, "3D background")
                if not c.isValid():
                    cb_bg.setCurrentIndex(max(0, cb_bg.findData(s.value("bg3d", "#33343a"))))
                    return
                col = c.name()
                cb_bg.blockSignals(True)
                cb_bg.insertItem(cb_bg.count() - 1, f"Custom {col}", col)
                cb_bg.setCurrentIndex(cb_bg.count() - 2)
                cb_bg.blockSignals(False)
            s.setValue("bg3d", col)
            self._apply_3d_settings()
        cb_bg.activated.connect(bg_chosen)
        bg_rows = [("Background", cb_bg),
                   ("", note("Behind the model in the 3D view and in Save view (unless transparent)."))]
        cb_anim = QtWidgets.QComboBox()
        cb_anim.addItem("Animated  (default)", "animated")
        cb_anim.addItem("Still", "still")
        cb_anim.setCurrentIndex(1 if s.value("anim_open", "animated") == "still" else 0)
        cb_anim.activated.connect(lambda _i: self.set_anim_open(cb_anim.currentData(), dlg))
        form.addRow("Animated models", cb_anim)
        form.addRow("", note("Animated: the animation bar (play, takes, root motion). Still: the animation is not "
                             "read – the model in its rest pose, like any still model.<br>Also in the arrow of Open…"))
        # largest texture
        cb_tex = QtWidgets.QComboBox()
        for v in self.TEX_SIZES:
            cb_tex.addItem(f"{v} px" + ("  (default)" if v == 4096 else ""), v)
        cb_tex.setCurrentIndex(max(0, cb_tex.findData(int(s.value("max_texture", 4096)))))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(cb_tex, 1)
        b_reload = QtWidgets.QPushButton("Open the model again")
        b_reload.setToolTip("Load the model again so the new size is used (pivot / gizmo changes are lost)")
        row.addWidget(b_reload)

        def tex_chosen(_i):
            s.setValue("max_texture", cb_tex.currentData())
            self._apply_3d_settings()
        cb_tex.activated.connect(tex_chosen)

        def reload_model():
            m = self.viewer.model
            if m is None:
                return
            if getattr(m, "edited", False) and QtWidgets.QMessageBox.question(
                    dlg, "3D settings", "Your pivot / move changes will be lost. Open the model again?") \
                    != QtWidgets.QMessageBox.Yes:
                return
            self._reopen_model(m.path)
        b_reload.clicked.connect(reload_model)
        form.addRow("Largest texture", row)
        form.addRow("", note("Bigger textures are made smaller when a model is opened (saves video memory).<br>"
                             "8192 or 16384 keeps 8K / 16K maps sharp – also when they are exported from GLB."))
        # saved checks
        cb_cc = QtWidgets.QComboBox()
        for v in self.CHECK_CACHE_MB:
            cb_cc.addItem((f"{v // 1024} GB" if v >= 1024 else f"{v} MB") + ("  (default)" if v == 1024 else ""), v)
        cb_cc.setCurrentIndex(max(0, cb_cc.findData(int(s.value("check_cache_mb", 1024)))))
        cb_cc.activated.connect(lambda _i: (s.setValue("check_cache_mb", cb_cc.currentData()),
                                            self._apply_3d_settings()))
        row2 = QtWidgets.QHBoxLayout()
        row2.addWidget(cb_cc, 1)
        b_clear = QtWidgets.QPushButton("Clear saved checks")
        row2.addWidget(b_clear)
        form.addRow("Saved checks", row2)
        lb_use = note("")
        form.addRow("", lb_use)

        def usage():
            folder = meshcheck.cache_dir()
            n, size = 0, 0
            if os.path.isdir(folder):
                for f in os.listdir(folder):
                    if f.endswith(".chk"):
                        n += 1
                        size += os.path.getsize(os.path.join(folder, f))
            lb_use.setText(f"<span style='color:#999'>Check model results kept so unchanged models open their check "
                           f"at once.<br>Now: {n} model(s), {size / 1024 ** 2:.0f} MB in {folder}</span>")
        usage()

        def clear():
            n = meshcheck.clear_disk_cache()
            usage()
            self.statusBar().showMessage(f"Removed {n} saved check(s)", 4000)
        b_clear.clicked.connect(clear)
        ck_drop = QtWidgets.QCheckBox("Drop animated models to the origin when they open")
        ck_drop.setToolTip("Like Ctrl+B at once: the character's bottom centre on the first frame goes to 0, 0, 0\n"
                           "(handy for motion capture that stands far from the origin). Ctrl+Z undoes it.")
        ck_drop.setChecked(s.value("anim_drop_on_open", "false") == "true")
        ck_drop.toggled.connect(lambda v: s.setValue("anim_drop_on_open", "true" if v else "false"))
        form.addRow("Animated", ck_drop)
        import appearance
        appearance.add_controls(form, self, bg_rows)
        lay.addLayout(form)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        bb.rejected.connect(dlg.close)
        lay.addWidget(bb)
        dlg.resize(560, 10)
        dlg.exec()

    def show_about(self):
        import OpenImageIO as oiio
        import PySide6
        ocio_v = getattr(color.OCIO, "__version__", "not installed") if color.OCIO else "not installed"
        html = f"""
        <h2 style="margin-bottom:0">{APP_NAME} {VERSION}</h2>
        <p><b>Fast viewer for render sequences, images and 3D models.</b><br>
        <b>Images:</b> EXR sequences with AOVs, OCIO and a 360° view · smooth playback from RAM ·
        missing / broken frame check · NaN / Inf / firefly finder · brightness (flicker) graph · scopes (histogram, waveform, RGB parade, vectorscope) · burn-in on export · changes since opening (right-click info) · folder browsing · export to PNG, JPEG, TIFF, EXR and more ·
        print and PDF · session files and per-sequence looks · sound for videos and sequences ·
        video: open MP4 / MOV, export MP4 (H.264 / H.265, NVENC, 360°) and ProRes ·
        colour adjust with .cube / .cdl · A|B compare (wipe, side by side, difference) ·
        overlays, rulers (px, %, UV, mm, cm, inch) and guides · batch rename ·
        channel-packed maps (ORM, Unity Mask Map): view, extract, pack ·
        tileable textures: repeat preview, offset, make seamless, split channels ·
        notes on frames · drawing (rectangles, ellipses, arrows, texts) · metadata (Unreal camera …) · contact sheet ·
        animated GIF / WebP · trim to In / Out · sound waveform · normal map flip green (OpenGL ↔ DirectX).<br>
        <b>3D:</b> OBJ, FBX, glTF and USD · display modes, textures and maps, UV checker ·
        objects list (Outliner), select, hide, lock against selecting / moving · missing textures found or set by hand · move / rotate / scale gizmo, pivots, drop to origin ·
        model check, UV map, texel density · export to FBX, OBJ, glTF / GLB, USD / USDZ ·
        LODs and collision for Unreal / Unity · tape measure – lengths, paths and areas · convert a whole folder of models · simple model fixes (degenerate, duplicate, flipped faces, tiny parts) · Unreal budget (triangles, draw calls, texture memory, changes since opening) · asset previews and turntables (MP4, GIF, WebP, PNG sequence, sprite sheet).</p>
        <p>Python {sys.version.split()[0]}<br>
        OpenImageIO {oiio.VERSION_STRING}<br>
        OpenColorIO {ocio_v}<br>
        Qt / PySide6 {PySide6.__version__}<br>
        NumPy {np.__version__}<br>
        OpenCV {core.cv2.__version__ if core.cv2 is not None else "not installed (video files, Check model, UV map off; slower proxy)"}<br>
        Pillow {_pkg_version("pillow")} (GIF / WebP) · ffmpeg via imageio-ffmpeg {_pkg_version("imageio-ffmpeg")}<br>
        assimp-py {_pkg_version("assimp-py")} · usd-core {_pkg_version("usd-core")} (3D models) · PyMeshLab {_pkg_version("pymeshlab")} (LODs)</p>
        <p><b>Shortcuts:</b> Space play/pause · Shift+Space play backwards · ←/→ or , / . step ·
        Home/End · F fit · 1/2 zoom 100%/200% · +/−/0 exposure · R G B A L C channels ·
        T checker · P 360 view · Q flip A/B · Shift+Q compare mode · Shift+N A/B names · Ctrl+G grade ·
        Alt+S (or M) sound on / off · S waveform · Shift+↑/↓ volume · Ctrl+S save session (3D: save scene) · F2 rename · Shift+F freeze · I / O in / out · Alt+X clear in / out ·
        Ctrl+M marker · Alt+←/→ markers · N note · Alt+N show / hide notes · Shift+D draw tools · Alt+D show / hide shapes · Ctrl+Shift+M metadata · Alt+M metadata fields · Alt+Shift+←/→ notes · Ctrl+' overlays · Ctrl+R rulers · Ctrl+; guides · Ctrl+L lock guides ·
        PgUp/PgDn layer · Ctrl+O open · Ctrl+Shift+O open B · Ctrl+E export · Ctrl+P print · Ctrl+T tileable texture<br>
        <b>Mouse:</b> left-drag scrub · middle-drag or Alt+left-drag pan · wheel zoom ·
        double-click fit · right-click sequence info · right-click a ruler: units<br>
        <b>Guides:</b> drag from a ruler · Shift / Ctrl+Shift / Ctrl: 10 / 100 / 0.1 steps · Alt: centre ·
        Ctrl+Alt: picture edge · drag from the ruler corner: move the 0 (double-click resets)<br>
        <b>360 view:</b> middle-drag or Alt+left-drag look around · wheel field of view ·
        double-click or F reset · left-drag scrubs frames<br>
        <b>3D models:</b> left-drag orbit · middle / Alt / Shift + drag pan · wheel zoom · F fit ·
        D display mode · T textures · L PBR · Shift+L HDRI background · Shift+right-drag turn the HDRI · G grid · X axes · U Z-up · P pivots · Shift+P pivot on 27 box points · Insert move / turn the pivot by hand (W / E; Shift+click: pivot on a point) · V snap to vertices · O Outliner · Q / W / E / R select / move / rotate / scale · K measure (again: hide / show; Enter / Esc ends, Esc again clears, once more leaves Measure; Ctrl+C copies as text) ·
        H / Shift+H / Alt+H hide / hide others / show all · Ctrl+B drop to origin · Ctrl+Z undo ·
        Ctrl+E export model · Ctrl+Shift+E save view · Ctrl+Shift+P asset preview · Ctrl+Shift+T turntable · Ctrl+Shift+L LODs and collision · Ctrl+Shift+X textures</p>
        <p>Authors: cancelius and Claude (Anthropic)<br>License: MIT</p>
        """
        # a window that fits the screen, with a scroll bar for the long text
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(f"About {APP_NAME}")
        dlg.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
        lay = QtWidgets.QHBoxLayout(dlg)
        icon = QtWidgets.QLabel()
        pm = self.windowIcon().pixmap(64, 64)
        icon.setPixmap(pm)
        icon.setAlignment(QtCore.Qt.AlignTop)
        lay.addWidget(icon)
        right = QtWidgets.QVBoxLayout()
        tb_ = QtWidgets.QTextBrowser()
        tb_.setOpenExternalLinks(True)
        tb_.setHtml(html)
        tb_.setFrameShape(QtWidgets.QFrame.NoFrame)
        right.addWidget(tb_, 1)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok)
        bc = bb.addButton("Copy", QtWidgets.QDialogButtonBox.ActionRole)
        bc.setToolTip("Copy the text (versions, shortcuts) – handy for a bug report")
        bc.clicked.connect(lambda: QtGui.QGuiApplication.clipboard().setText(tb_.toPlainText()))
        bp = bb.addButton("Print…", QtWidgets.QDialogButtonBox.ActionRole)
        bp.setToolTip("Print the text (features, versions, all shortcuts) – or save it as a PDF")

        def print_about():
            from PySide6 import QtPrintSupport
            pr = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.HighResolution)
            pd = QtPrintSupport.QPrintDialog(pr, dlg)
            pd.setWindowTitle(f"Print – About {APP_NAME}")
            if pd.exec() == QtWidgets.QDialog.Accepted:
                doc = tb_.document().clone()
                doc.setDefaultStyleSheet("body { color: black; }")
                doc.setHtml(html.replace("<h2", "<h2 style='color:black'"))
                doc.print_(pr)
        bp.clicked.connect(print_about)
        bb.accepted.connect(dlg.accept)
        right.addWidget(bb)
        lay.addLayout(right, 1)
        scr = (self.screen() or QtGui.QGuiApplication.primaryScreen()).availableGeometry()
        dlg.resize(min(640, int(scr.width() * 0.9)), min(620, int(scr.height() * 0.75)))
        dlg.exec()

    def _fix_focus(self):
        # Buttons/combos/sliders never keep keyboard focus, so Space/arrows always
        # control playback. Number fields hand focus back to the viewer when done.
        for cls in (QtWidgets.QComboBox, QtWidgets.QSlider, QtWidgets.QAbstractButton):
            for w in self.findChildren(cls):
                w.setFocusPolicy(QtCore.Qt.NoFocus)
        for w in self.findChildren(QtWidgets.QAbstractSpinBox):
            w.editingFinished.connect(self.viewer.setFocus)

    def _chan_key(self, i):
        if self.viewer.chan == i:
            i = 0
        for a in self.chan_group.actions():
            a.setChecked(a.data() == i)
        self.set_channel(i)

    # ---------- OCIO ----------
    def _fill_ocio(self):
        ok = self.ocio.available
        for w in (self.cb_in, self.cb_disp, self.cb_view):
            w.blockSignals(True)
            w.clear()
        if ok:
            self.cb_in.addItems(self.ocio.colorspaces())
            self.cb_disp.addItems(self.ocio.displays())
            want_in = self.settings.value("ocio_in", self.ocio.default_input())
            i = self.cb_in.findText(want_in)
            self.cb_in.setCurrentIndex(i if i >= 0 else max(0, self.cb_in.findText(self.ocio.default_input())))
            want_d = self.settings.value("ocio_disp", "")
            i = self.cb_disp.findText(want_d)
            self.cb_disp.setCurrentIndex(max(0, i))
            self._fill_views()
            want_v = self.settings.value("ocio_view", "")
            i = self.cb_view.findText(want_v)
            if i >= 0:
                self.cb_view.setCurrentIndex(i)
        for w in (self.cb_in, self.cb_disp, self.cb_view):
            w.blockSignals(False)

    def _fill_views(self):
        self.cb_view.blockSignals(True)
        self.cb_view.clear()
        self.cb_view.addItems(self.ocio.views(self.cb_disp.currentText()))
        self.cb_view.blockSignals(False)

    def _disp_changed(self):
        self._fill_views()
        self.rebuild_lut()

    def choose_ocio_config(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "OCIO config", "", "OCIO config (*.ocio);;All (*)")
        if not path:
            return
        if not self.ocio.load_config(path):
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"Could not load the config:\n{self.ocio.error}")
            self.ocio.load_config("")
        self._fill_ocio()
        self.rebuild_lut()

    def rebuild_lut(self):
        if self.cb_mode.currentIndex() != 4 or not self.ocio.available:
            return
        try:
            lut = self.ocio.bake_lut(self.cb_in.currentText(), self.cb_disp.currentText(),
                                     self.cb_view.currentText())
            self.viewer.set_lut(lut)
            self.statusBar().showMessage("OCIO: " + self.cb_view.currentText(), 2500)
            if getattr(self, "seq_b", None) is not None and str(self.settings.value("b_colour", "same")).startswith("ocio:"):
                self._apply_b_colour()
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"OCIO error:\n{e}")

    # ---------- view settings ----------
    def _sync_view_buttons(self):
        """Exposure / Gamma words coloured while they are not at 0 / 1.00."""
        for b, on in ((getattr(self, "btn_exp_word", None), self.sl_exp.value() != 0),
                      (getattr(self, "btn_gamma_word", None), abs(self.sp_gamma.value() - 1.0) > 1e-6)):
            if b is not None:
                b.blockSignals(True)
                b.setChecked(on)
                b.blockSignals(False)

    def apply_view_settings(self):
        self._sync_view_buttons()
        mode = self.cb_mode.currentIndex()
        ocio_vis = mode == 4
        for a in (self.act_in_lbl, self.act_in, self.act_out_lbl, self.act_disp, self.act_view, self.act_cfg):
            a.setVisible(ocio_vis)
        if ocio_vis and not self.ocio.available and getattr(self, "_last_mode", None) != mode:
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"OCIO is not available: {self.ocio.error}")
        self._last_mode = mode
        ev = self.sl_exp.value() / 10.0
        self.lbl_exp.setText(f"{ev:+.1f}")
        v = self.viewer

        packed = getattr(self, "packing", None) is not None
        self.cb_mode.setEnabled(not packed)
        self.cb_mode.setToolTip("Channel layout is on (Maps): the maps are shown as raw values"
                                if packed else "How linear EXR data is shown on screen")
        if packed:
            mode = 0
            for a in (self.act_in_lbl, self.act_in, self.act_out_lbl, self.act_disp, self.act_view, self.act_cfg):
                a.setVisible(False)
            ocio_vis = False
        v.mode = mode
        v.gain = 2.0 ** ev
        v.gamma = self.sp_gamma.value()
        v.eye = EYES[self.cb_eye.currentIndex()][1]
        # another eye: the zoom and position stay as they were (no jump to Fit)
        if ocio_vis:
            self.rebuild_lut()
        if getattr(self, "seq_b", None) is not None:
            self._apply_b_colour()
            self._sync_b_toolbar()
        v.update()
        self._look_changed()

    def set_pano(self, on):
        self.settings.setValue("pano", bool(on))
        if on and self.viewer.pano_error:
            QtWidgets.QMessageBox.warning(self, APP_NAME, "The 360 view needs OpenGL 3.0 shaders, which this "
                                          f"GPU/driver did not accept:\n\n{self.viewer.pano_error}")
        self.viewer.set_pano(on)

    def CHANNEL_NAME(self):
        return CHANNELS[self.viewer.chan]

    CHECKER_STYLES = [
        ("Checker – soft", (0.33, 0.33, 0.33), (0.39, 0.39, 0.39)),
        ("Checker – medium", (0.30, 0.30, 0.30), (0.45, 0.45, 0.45)),
        ("Checker – strong", (0.18, 0.18, 0.18), (0.62, 0.62, 0.62)),
        ("Checker – light", (0.78, 0.78, 0.78), (0.90, 0.90, 0.90)),
        ("Solid dark grey", (0.20, 0.20, 0.20), (0.20, 0.20, 0.20)),
        ("Solid black", (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
        ("Solid white", (1.0, 1.0, 1.0), (1.0, 1.0, 1.0)),
    ]
    CHECKER_SIZES = [("Small squares", 6), ("Medium squares", 12), ("Large squares", 24)]

    def _fill_checker_menu(self):
        m = self.checker_menu
        m.clear()
        cur = self.settings.value("checker_style", "Checker – soft")
        g1 = QtGui.QActionGroup(m)
        for name, a, b in self.CHECKER_STYLES:
            act = m.addAction(name)
            act.setCheckable(True)
            act.setChecked(cur == name)
            act.triggered.connect(lambda _=False, n=name: self._set_checker_style(n))
            g1.addAction(act)
        act = m.addAction("Solid colour…")
        act.setCheckable(True)
        act.setChecked(cur == "custom")
        act.triggered.connect(self._pick_checker_colour)
        g1.addAction(act)
        m.addSeparator()
        size = int(self.settings.value("checker_size", 12))
        g2 = QtGui.QActionGroup(m)
        for name, s in self.CHECKER_SIZES:
            act = m.addAction(name)
            act.setCheckable(True)
            act.setChecked(size == s)
            act.triggered.connect(lambda _=False, s=s: (self.settings.setValue("checker_size", s), self._apply_checker_style()))
            g2.addAction(act)

    def _set_checker_style(self, name):
        self.settings.setValue("checker_style", name)
        self._apply_checker_style()
        if not self.act_checker.isChecked():
            self.act_checker.setChecked(True)

    def _pick_checker_colour(self):
        old = QtGui.QColor(self.settings.value("checker_colour", "#333333"))
        c = QtWidgets.QColorDialog.getColor(old, self, "Background colour behind transparency")
        if c.isValid():
            self.settings.setValue("checker_colour", c.name())
            self._set_checker_style("custom")
        else:
            self._apply_checker_style()

    def _apply_checker_style(self):
        v = self.viewer
        name = self.settings.value("checker_style", "Checker – soft")
        if name == "custom":
            c = QtGui.QColor(self.settings.value("checker_colour", "#333333"))
            v.check_a = v.check_b = (c.redF(), c.greenF(), c.blueF())
        else:
            style = next((s for s in self.CHECKER_STYLES if s[0] == name), self.CHECKER_STYLES[0])
            v.check_a, v.check_b = style[1], style[2]
        v.check_size = int(self.settings.value("checker_size", 12))
        v.update()

    def set_checker(self, on):
        self.settings.setValue("checker", bool(on))
        self.viewer.checker = bool(on)
        self.viewer.update()

    # ---------- recent ----------
    def _recent_list(self):
        r = self.settings.value("recent", [])
        if isinstance(r, str):
            r = [r]
        return [p for p in (r or []) if p]

    @staticmethod
    def _recent_key(path):
        """Same key for every frame of one sequence (shot.0001.exr and shot.0050.exr)."""
        folder, name = os.path.split(os.path.normcase(os.path.abspath(path)))
        stem, ext = os.path.splitext(name)
        mm = None if (core.is_video(name) or name.lower().endswith(".exrv")) else core._SEQ_RE.match(stem)
        if mm:
            name = f"{mm.group(1)}{'#' * len(mm.group(2))}{mm.group(3)}{ext}"
        return os.path.join(folder, name)

    def _add_recent(self, path):
        key = self._recent_key(path)
        r = [p for p in self._recent_list() if self._recent_key(p) != key]
        r.insert(0, path)
        self.settings.setValue("recent", r[:15])

    def _fill_recent(self):
        m = self.recent_menu
        m.clear()
        items, seen = [], set()
        for p in self._recent_list():          # older lists may hold one sequence twice
            k = self._recent_key(p)
            if k not in seen:
                seen.add(k)
                items.append(p)
        if not items:
            a = m.addAction("(list is empty)")
            a.setEnabled(False)
            m.addSeparator()
            m.addAction("Convert a folder of 3D models…").triggered.connect(self.show_convert)
            return
        for p in items:
            folder, name = os.path.split(p)
            stem, ext = os.path.splitext(name)
            mm = None if (core.is_video(name) or name.lower().endswith(".exrv")) else core._SEQ_RE.match(stem)
            label = f"{mm.group(1)}{'#' * len(mm.group(2))}{mm.group(3)}{ext}" if mm else name
            a = m.addAction(f"{label}      {folder}")
            a.setToolTip(p)
            a.setEnabled(os.path.exists(p))
            a.triggered.connect(lambda checked=False, path=p: self.open_path(path))
        m.addSeparator()
        m.addAction("Clear list").triggered.connect(lambda: self.settings.setValue("recent", []))
        m.addSeparator()
        self._add_anim_open_menu(m)
        a = m.addAction("Convert a folder of 3D models…")
        a.setToolTip("Every model in a folder to another format at once (FBX, OBJ, GLB, glTF, USD), with the same\n"
                     "pivots, units and axes; optionally the simple fixes; a report of what worked")
        a.triggered.connect(self.show_convert)
        m.addSeparator()
        a = m.addAction("Open session…")
        a.setToolTip("Open a saved review: sequences, compare, grade, sound, view settings")
        a.triggered.connect(self.open_session_dialog)
        a = m.addAction("Save scene…\tCtrl+S" if self.viewer.model is not None else "Save session…\tCtrl+S")
        a.setToolTip("3D: the whole scene in one .exrscene file" if self.viewer.model is not None else
                     "Save everything as it is now into one small .exrv file")
        a.setEnabled(self.seq is not None or self.viewer.model is not None)
        a.triggered.connect(self.save_session)
        ss = m.addMenu("Sessions of this sequence")
        ss.setEnabled(self.seq is not None and not self.seq.is_folder and self.viewer.model is None)
        ss.aboutToShow.connect(lambda ss=ss: self._fill_sessions_menu(ss))
        m.addSeparator()
        a = m.addAction("Replace A with…\tCtrl+Alt+O")
        a.setToolTip("Open other files (a new render, video or image) in place of A and keep\n"
                     "the look, overlays, guides, In / Out, markers, sound and B")
        a.setEnabled(self.seq is not None and self.viewer.model is None)
        a.triggered.connect(self.replace_a_dialog)
        a = m.addAction("Save look…")
        a.setToolTip("Save everything except the files (colour, overlays, guides, In / Out, markers, sound, B)\n"
                     f"as a small {self.LOOK_EXT} file, to apply to other sequences later")
        a.setEnabled(self.seq is not None and self.viewer.model is None)
        a.triggered.connect(self.save_look)
        a = m.addAction("Apply look…")
        a.setToolTip(f"Apply a saved {self.LOOK_EXT} (or the look of a session file) to what is open")
        a.setEnabled(self.seq is not None and self.viewer.model is None)
        a.triggered.connect(self.apply_look_dialog)
        m.addSeparator()
        a = m.addAction("Rename files…\tF2")
        a.setToolTip("Rename the frames of this sequence (or this file): new name, find / replace,\n"
                     "separator, case and frame numbers – with a preview and Undo")
        a.setEnabled(self.seq is not None and self.viewer.model is None)
        a.triggered.connect(lambda: self._lit("rename", lambda: rename.run_rename(self)))
        last = self._last_rename()
        a = m.addAction("Undo rename" + (f"  ({len(last['pairs'])} file(s))" if last else ""))
        a.setEnabled(bool(last))
        if last:
            a.setToolTip(f"{os.path.basename(last['pairs'][0][0])} → {os.path.basename(last['pairs'][0][1])} …")
        a.triggered.connect(self.undo_rename)

    # ---------- renaming files ----------
    def _last_rename(self):
        import json
        try:
            d = json.loads(self.settings.value("last_rename", "") or "null")
        except Exception:
            return None
        return d if isinstance(d, dict) and d.get("pairs") else None

    def apply_rename(self, pairs, frame_map, links=True, undo=False):
        """Rename [(old, new)] in place and keep EXR View's links. frame_map: old frame -> new frame."""
        import json
        norm = lambda p: os.path.normcase(os.path.abspath(p))
        mapping = {norm(a): b for a, b in pairs}
        seq = self.seq
        affects = seq is not None and any(norm(p) in mapping for p in seq.paths)
        whole = affects and (seq.video is not None or (not seq.is_folder and
                                                         all(norm(p) in mapping for p in seq.paths)))
        if affects and seq.is_folder and len(pairs) == 1:
            whole = False
        cur_path = seq.paths[self.cur] if seq is not None else None
        old_key, new_key = self._recent_key(pairs[0][0]), self._recent_key(pairs[0][1])
        delta = 0
        if whole and seq.video is None and seq.frames[0] in frame_map:
            delta = frame_map[seq.frames[0]] - seq.frames[0]
        if affects:
            # let go of the files: stop playback and loading, close a video
            self.stop()
            self._look_save()
            self.cache.set_sequence(None)
            if seq.video is not None:
                seq.video.close()
            self.seq = None
            QtWidgets.QApplication.processEvents()
        prog = None
        if len(pairs) > 200:
            prog = QtWidgets.QProgressDialog("Renaming…", None, 0, 2 * len(pairs), self)
            prog.setWindowModality(QtCore.Qt.WindowModal)
            prog.setMinimumDuration(300)
        error = None
        try:
            rename.rename_files(pairs, (lambda k, n: prog.setValue(k)) if prog else None)
        except Exception as ex:
            error = ex
        if prog:
            prog.close()
        if error is not None:
            if affects and cur_path:
                keep = list(self.markers)
                keep_g = list(self.viewer.overlays.guides) if self.viewer.overlays is not None else []
                self.open_path(cur_path)
                self.markers = keep
                self._markers_to_timeline()
                if self.viewer.overlays is not None:
                    self.viewer.overlays.guides = keep_g
            QtWidgets.QMessageBox.warning(self, "Rename files",
                                          f"Nothing was renamed:\n{error}\n\n"
                                          "Is one of the files open in another program?")
            return False
        notes = []
        if links:
            if whole and old_key != new_key:
                for setting in ("look_map", "audio_map"):
                    try:
                        mm = json.loads(self.settings.value(setting, "{}") or "{}")
                    except Exception:
                        mm = {}
                    if old_key in mm:
                        v = mm.pop(old_key)
                        if setting == "audio_map" and isinstance(v, dict) and delta:
                            v["frame0"] = int(v.get("frame0", 0)) + delta
                        mm[new_key] = v
                        self.settings.setValue(setting, json.dumps(mm))
            r = []
            for p in self._recent_list():
                if norm(p) in mapping:
                    r.append(mapping[norm(p)])
                elif whole and self._recent_key(p) == old_key:
                    r.append(pairs[0][1])
                else:
                    r.append(p)
            self.settings.setValue("recent", r)
            folders = set()
            for a, _ in pairs[:1]:
                d = os.path.dirname(os.path.abspath(a))
                for _k in range(3):
                    folders.add(d)
                    d = os.path.dirname(d)
            extra = [p for p in r if p.lower().endswith(self.SESSION_EXT)] + [self.session_path]
            changed = rename.update_sessions(folders, extra, mapping, frame_map)
            if changed:
                notes.append(f"{len(changed)} session file(s) updated")
        if not undo:
            back = {str(v): k for k, v in frame_map.items()}
            self.settings.setValue("last_rename", json.dumps(
                {"pairs": [[b, a] for a, b in pairs], "frames": back, "links": bool(links)}))
        else:
            self.settings.setValue("last_rename", "")
        if affects and cur_path:
            keep = [dict(mk, frame=frame_map.get(mk["frame"], mk["frame"] + delta)) for mk in self.markers] \
                if whole else list(self.markers)
            keep_g = list(self.viewer.overlays.guides) if self.viewer.overlays is not None else []
            self.open_path(mapping.get(norm(cur_path), cur_path))
            if self.viewer.overlays is not None:
                self.viewer.overlays.guides = keep_g      # guides stay on the renamed sequence
            if keep and self.seq is not None:
                self.markers = keep            # markers follow the renamed / renumbered frames
                self._markers_to_timeline()
        what = "Undone – names restored" if undo else f"Renamed {len(pairs)} file(s)"
        tail = "" if undo else "   (Open ▾ → Undo rename puts them back)"
        self.statusBar().showMessage(what + (" · " + ", ".join(notes) if notes else "") + tail, 10000)
        return True

    def undo_rename(self):
        last = self._last_rename()
        if not last:
            return
        pairs = [(a, b) for a, b in last["pairs"]]
        missing = [a for a, _ in pairs if not os.path.exists(a)]
        if missing:
            QtWidgets.QMessageBox.warning(self, "Undo rename", f"{len(missing)} renamed file(s) are no longer there "
                                          f"(e.g. {os.path.basename(missing[0])}), so the rename cannot be undone.")
            self.settings.setValue("last_rename", "")
            return
        clash = [b for _, b in pairs if os.path.exists(b) and
                 os.path.normcase(os.path.abspath(b)) not in {os.path.normcase(os.path.abspath(a)) for a, _ in pairs}]
        if clash:
            QtWidgets.QMessageBox.warning(self, "Undo rename", f"{os.path.basename(clash[0])} exists again, "
                                          "so the old names cannot be given back.")
            return
        if QtWidgets.QMessageBox.question(
                self, "Undo rename", f"Give {len(pairs)} file(s) their old names back?\n\n"
                f"{os.path.basename(pairs[0][0])}  →  {os.path.basename(pairs[0][1])}"
                + ("\n…" if len(pairs) > 1 else "")) != QtWidgets.QMessageBox.Yes:
            return
        frames = {int(k): v for k, v in (last.get("frames") or {}).items()}
        self.apply_rename(pairs, frames, last.get("links", True), undo=True)

    # ---------- scrubbing on the image ----------
    def on_view_scrub_start(self):
        self.stop()
        lo, hi = self.play_range_full() if self.seq else (0, 0)
        self.scrub_origin = min(max(self.cur, lo), hi)     # with In / Out: scrub inside the range

    def on_view_scrub_move(self, frac):
        if not self.seq:
            return
        lo, hi = self.play_range_full()            # the whole sequence when In / Out are not set
        n = hi - lo + 1                            # one view width = the whole range
        i = self.scrub_origin + int(round(frac * n))
        # at the start/end shift the origin, so dragging back responds immediately
        if i > hi:
            self.scrub_origin -= i - hi
            i = hi
        elif i < lo:
            self.scrub_origin += lo - i
            i = lo
        if i != self.cur:
            self.goto(i)

    def on_loop_mode(self, i):
        self.audio.stop()
        self.settings.setValue("loop_mode", i)
        self.cache.set_loop(i == 0)

    # ---------- channel-packed maps ----------
    def _fill_maps_menu(self):
        m = self.maps_menu
        m.clear()
        model = self.viewer.model
        sub = m.addMenu("Show channels as")
        if model is not None:
            sub.setEnabled(False)
            sub.setToolTip("In 3D choose the texture map and channel in the 3D toolbar")
        grp = QtGui.QActionGroup(sub)
        act = sub.addAction("Off (R, G, B, A)")
        act.setCheckable(True)
        act.setChecked(self.packing is None)
        act.triggered.connect(lambda: self.set_packing(None))
        grp.addAction(act)
        sub.addSeparator()
        for l in packing.all_layouts():
            txt = l["name"] + "   (" + ", ".join(f"{n}={t}" for n, t in zip(packing.SLOT_NAMES, l["slots"]) if t) + ")"
            act = sub.addAction(txt)
            act.setCheckable(True)
            act.setChecked(self.packing is not None and self.packing["name"] == l["name"])
            act.triggered.connect(lambda _=False, l=l: self.set_packing(l))
            grp.addAction(act)
        sub.addSeparator()
        sub.addAction("Edit custom layouts…").triggered.connect(self.edit_layouts)
        m.addSeparator()
        a = m.addAction("Flip green – normal map OpenGL ↔ DirectX\tCtrl+Alt+G")
        a.setCheckable(True)
        a.setChecked(self.viewer.flip_g)
        a.setEnabled(model is None)
        a.setToolTip("Turn the green channel over (G → 1 − G): an OpenGL normal map (+Y: Blender, Substance, Unity)\n"
                     "becomes DirectX (−Y: Unreal, 3ds Max) and back. Export writes it so – a quick converter.")
        a.triggered.connect(lambda on: self.toggle_flip_g(on))
        m.addSeparator()
        a = m.addAction("Make PBR maps from this picture…  (Normal, Height, AO, Roughness)")
        a.setToolTip("Guess a normal, height, occlusion and roughness map from a colour texture (filters, no AI)")
        a.setEnabled(self._current_image_path() is not None or model is not None)
        a.triggered.connect(self.show_pbrgen)
        a = m.addAction("Extract channels…")
        a.setToolTip("Save each channel of the current packed texture as a greyscale PNG")
        a.setEnabled(self._current_image_path() is not None or model is not None)
        a.triggered.connect(self.extract_channels)
        m.addAction("Pack channels…").triggered.connect(self.pack_channels)
        m.addAction("Pack folder…").triggered.connect(self.pack_folder)
        if model is not None:
            m.addSeparator()
            n = len(packing.model_texture_files(model, ""))
            a = m.addAction(f"Save model textures…  ({n})")
            a.setToolTip("Save every texture of this model as a PNG – also the ones packed inside a GLB / FBX.\n"
                         "glTF metallic-roughness maps are saved as _ORM (R = AO, G = Roughness, B = Metallic)")
            a.setEnabled(n > 0)
            a.triggered.connect(lambda: packing.save_model_textures(self, self.viewer.model))

    def _model_dir(self):
        m = self.viewer.model
        return os.path.dirname(m.path) if m is not None else None

    def _ask_source(self, title, model_text, disk_text="A texture file on disk…"):
        """3D: work on the open model's textures, or on any picture from the disk? 'model' / 'disk' / None."""
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(f"{title}: which textures?")
        b_model = box.addButton(model_text, QtWidgets.QMessageBox.AcceptRole)
        b_disk = box.addButton(disk_text, QtWidgets.QMessageBox.ActionRole)
        box.addButton(QtWidgets.QMessageBox.Cancel)
        box.setDefaultButton(b_model)
        box.exec()
        c = box.clickedButton()
        return "model" if c is b_model else "disk" if c is b_disk else None

    def _pick_texture_file(self, title):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, title, self._model_dir() or self.settings.value("last_dir", ""),
            f"Images ({IMG_PATTERNS});;All (*)")
        return p or None

    def show_tile_dialog(self):
        import tiling
        dlg = getattr(self, "_tile_dlg", None)
        if dlg is not None and dlg.isVisible():            # open: the button (or Ctrl+T) closes it
            dlg.close()
            self._sync_window_buttons()
            return
        sources, current = [], 0
        model = self.viewer.model
        disk = None
        if model is not None:
            pick = self._ask_source("Tileable texture", "This model's textures")
            if pick is None:
                return
            if pick == "disk":
                disk = self._pick_texture_file("Tileable texture – choose a picture")
                if not disk:
                    return
        if disk:
            lay = packing.layout_for_file(disk)
            sources = [(os.path.basename(disk), lambda: tiling.load(disk), list(lay["slots"]) if lay else None,
                        lay["suffix"] if lay else None)]
        elif model is not None:
            want = None
            uv = getattr(self, "uv_panel", None)
            try:
                if uv is not None and uv.isVisible():
                    data = uv.cb_bg.currentData() or ""
                    if data.startswith("map:"):
                        want = (uv.cb_mat.currentText(), data[4:])
            except Exception:                         # noqa: BLE001
                want = None
            seen = set()
            for mat in model.materials:
                maps = dict(mat.maps or {})
                if not maps and mat.texture is not None:
                    maps = {"Base colour": mat.texture}
                for n, img in maps.items():
                    if img is None or id(img) in seen:
                        continue
                    seen.add(id(img))
                    if want == (mat.name, n):
                        current = len(sources)
                    src = model3d.texture_source(img)

                    def loader(img=img, src=src):
                        return tiling.load(src) if src else tiling.from_array(img)
                    lab = f"{mat.name} – {n}" + (f"   ({os.path.basename(src)})" if src else "")
                    slots, suf = None, None
                    if n == "Roughness / Metallic":                     # glTF metallic-roughness
                        slots = ["Occlusion", "Roughness", "Metallic", None]
                    if src:
                        lay = packing.layout_for_file(src)
                        if lay:
                            slots, suf = list(lay["slots"]), lay["suffix"]
                    sources.append((lab, loader, slots, suf))
            if not sources:
                QtWidgets.QMessageBox.information(self, "Tileable texture", "This model has no textures.")
                return
        else:
            path = self._current_image_path()
            if not path:
                QtWidgets.QMessageBox.information(self, "Tileable texture", "Open a picture first.")
                return
            lay = self.packing or packing.layout_for_file(path)
            sources = [(os.path.basename(path), lambda: tiling.load(path), list(lay["slots"]) if lay else None,
                        lay["suffix"] if lay else None)]
        dlg = getattr(self, "_tile_dlg", None)
        if dlg is not None:
            dlg.close()
        self._tile_dlg = tiling.TileDialog(self, sources, current, self.settings)
        self._tile_dlg.show()
        self._sync_window_buttons()

    def _current_image_path(self):
        if self.seq and 0 <= self.cur < len(self.seq):
            return self.seq.paths[self.cur]
        return None

    def set_packing(self, layout, auto=False):
        self.packing = layout
        self.packing_auto = auto and layout is not None
        for act in self.chan_group.actions():
            name = CHANNELS[act.data()]
            k = "RGBA".find(name) if name in ("R", "G", "B", "A") else -1
            t = layout["slots"][k] if (layout and k >= 0) else None
            act.setText(f"{name} {packing.SHORT[t]}" if t else name)
            act.setToolTip(f"{name} channel = {t}" if t else
                           {"L": "Luminance", "A": "Alpha channel", "RGB": "All colour channels"}.get(name, f"Channel {name}"))
        self.apply_view_settings()
        self._update_maps_button()
        self.grade_changed(save=False)

    def _update_maps_button(self):
        if self.packing:
            self.btn_maps.setText(f"Maps: {self.packing['suffix'] or self.packing['name']}")
        else:
            self.btn_maps.setText("Maps")
        if self.viewer.flip_g:
            self.btn_maps.setText(self.btn_maps.text() + "  ·  G flipped")
        self.btn_maps.setChecked(bool(self.packing) or self.viewer.flip_g)

    def toggle_flip_g(self, on=None):
        """Normal map: show (and export) with the green channel turned over – OpenGL (+Y) <-> DirectX (-Y)."""
        self.viewer.flip_g = (not self.viewer.flip_g) if on is None else bool(on)
        self._update_maps_button()
        self.viewer.update()
        self.statusBar().showMessage("Green flipped (normal map OpenGL ↔ DirectX) – Export writes it so"
                                     if self.viewer.flip_g else "Green as in the file", 3000)

    def _auto_packing(self, path):
        l = packing.layout_for_file(path) if path else None
        if l is not None and (self.packing is None or self.packing_auto):
            if self.packing is None or self.packing["name"] != l["name"]:
                self.set_packing(l, auto=True)
        elif l is None and self.packing_auto:
            self.set_packing(None)

    def edit_layouts(self):
        if packing.LayoutsDialog(self).exec() == QtWidgets.QDialog.Accepted and self.packing and self.packing.get("custom"):
            match = [l for l in packing.all_layouts() if l["name"] == self.packing["name"]]
            self.set_packing(match[0] if match else None)

    def _model_texture_choice(self, title):
        """A texture file of the open model, picked from a list (None: cancelled / none)."""
        m = self.viewer.model
        files = []
        for mat in m.materials:
            for n, img in dict(mat.maps or {}).items():
                src = model3d.texture_source(img) if img is not None else None
                if src and os.path.isfile(src) and src not in [f for f, _l in files]:
                    files.append((src, f"{mat.name} – {n}   ({os.path.basename(src)})"))
        if not files:
            QtWidgets.QMessageBox.information(self, title, "This model has no texture files on the disk\n"
                                              "(packed textures: Maps ▸ Save model textures… first).")
            return None
        item, ok = QtWidgets.QInputDialog.getItem(self, title, "Texture of the model:", [l for _f, l in files], 0, False)
        if not ok:
            return None
        return files[[l for _f, l in files].index(item)][0]

    def extract_channels(self):
        p = self._current_image_path()
        if not p and self.viewer.model is not None:
            pick = self._ask_source("Extract channels", "A texture of this model")
            if pick is None:
                return
            p = (self._model_texture_choice("Extract channels") if pick == "model"
                 else self._pick_texture_file("Extract channels – choose a packed texture"))
        if not p:
            return
        layout = self.packing or packing.layout_for_file(p) or packing.BUILTIN[0]
        dlg = packing.ExtractDialog(self, p, layout)
        if dlg.exec() == QtWidgets.QDialog.Accepted:
            dlg.run()

    def pack_channels(self):
        p = self._current_image_path()
        layout = self.packing or packing.BUILTIN[0]
        start = p if p and packing.split_map_name(p)[1] else None
        if start is None and self.viewer.model is not None:
            pick = self._ask_source("Pack channels", "The maps next to this model", "Maps from another folder…")
            if pick is None:
                return
            if pick == "disk":
                start = self._pick_texture_file("Pack channels – choose one of the maps (the others are found by name)")
                if not start:
                    return
            else:
                d = self._model_dir()          # 3D: look for maps next to the model
                maps = [os.path.join(d, f) for f in sorted(os.listdir(d))] if d and os.path.isdir(d) else []
                start = next((f for f in maps if os.path.isfile(f) and packing.split_map_name(f)[1]), None)
        dlg = packing.PackDialog(self, start, layout)
        if dlg.exec() == QtWidgets.QDialog.Accepted and dlg.ck_open.isChecked():
            self.open_path(dlg.result_path)

    def pack_folder(self):
        p = self._current_image_path()
        folder = os.path.dirname(p) if p else (self._model_dir() or self.settings.value("last_dir", ""))
        if not p and self.viewer.model is not None:
            pick = self._ask_source("Pack folder", "The model's folder", "Another folder…")
            if pick is None:
                return
            if pick == "disk":
                folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Pack folder – choose the folder", folder)
                if not folder:
                    return
        packing.PackFolderDialog(self, folder, self.packing or packing.BUILTIN[0]).exec()

    def set_channel(self, i):
        self.viewer.chan = i
        self.viewer.update()

    def on_zoom(self, z):
        if self.viewer.pano:
            self.lbl_zoom.setText(f"  FOV {self.viewer.fov:.0f}°")
        else:
            self.lbl_zoom.setText(f"  {z * 100:.0f}%")

    # ---------- open ----------
    # ---------- A|B compare ----------
    CMP_MODES = [("off", "A / B (flip with Q)"), ("wipe", "Wipe"), ("side", "Side by side"), ("diff", "Difference")]

    def _fill_compare_menu(self):
        m = self.cmp_menu
        m.clear()
        m.addAction("Open B…\tCtrl+Shift+O").triggered.connect(lambda: self.open_b_dialog())
        a = m.addAction("Open one image as B…")
        a.setToolTip("Only the chosen file, even when it is numbered like a sequence (photo_01.jpg)")
        a.triggered.connect(lambda: self.open_b_dialog(still=True))
        rec = m.addMenu("Open recent as B")
        items, seen = [], set()
        for p in self._recent_list():
            k = self._recent_key(p)
            if k not in seen and os.path.exists(p):
                seen.add(k)
                items.append(p)
        for p in items[:15]:
            folder, name = os.path.split(p)
            rec.addAction(f"{name}      {folder}").triggered.connect(lambda _=False, p=p: self.open_b(p))
        rec.setEnabled(bool(items) and self.seq is not None)
        m.actions()[0].setEnabled(self.seq is not None)
        m.actions()[1].setEnabled(self.seq is not None)
        has_b = self.seq_b is not None
        m.addSeparator()
        g = QtGui.QActionGroup(m)
        for key, text in self.CMP_MODES:
            if key == "off":
                for show_b, t in ((False, "Show A\tQ"), (True, "Show B\tQ")):
                    a = m.addAction(t)
                    a.setCheckable(True)
                    a.setChecked(self.viewer.cmp_mode == "off" and self.viewer.show_b == show_b)
                    a.setEnabled(has_b)
                    a.triggered.connect(lambda _=False, s=show_b: self.set_compare("off", s))
                    g.addAction(a)
                continue
            a = m.addAction(text + ("\tShift+Q" if key == "wipe" else ""))
            a.setCheckable(True)
            a.setChecked(self.viewer.cmp_mode == key)
            a.setEnabled(has_b)
            a.triggered.connect(lambda _=False, k=key: self.set_compare(k))
            g.addAction(a)
        csub = m.addMenu("B colour")
        csub.setEnabled(has_b)
        cur = self.settings.value("b_colour", "same")
        g3 = QtGui.QActionGroup(csub)

        def opt(menu, text, val, tip=""):
            a = menu.addAction(text)
            a.setCheckable(True)
            a.setChecked(cur == val)
            if tip:
                a.setToolTip(tip)
            a.triggered.connect(lambda _=False, v=val: self.set_b_colour(v))
            g3.addAction(a)
        opt(csub, "Same as A", "same")
        csub.addSeparator()
        hints = {0: "  – for B that is already display-ready (PNG / JPG)", 1: "", 2: "", 3: ""}
        for k in range(4):
            opt(csub, VIEW_MODES[k] + hints[k], str(k))
        if self.ocio.available and self.cb_mode.currentIndex() == 4:
            osub = csub.addMenu("OCIO input space for B")
            for i in range(self.cb_in.count()):
                name = self.cb_in.itemText(i)
                opt(osub, name, "ocio:" + name)
        else:
            t = csub.addAction("(OCIO input for B: switch View to OCIO first)")
            t.setEnabled(False)
        csub.setToolTipsVisible(True)
        wsub = m.addMenu("Wipe line")
        wsub.setEnabled(has_b)
        import math
        for text, ang in (("Vertical", 0.0), ("Horizontal", math.pi / 2), ("Diagonal", math.pi / 4)):
            wsub.addAction(text).triggered.connect(lambda _=False, a=ang: (self.set_compare("wipe"), self.viewer.reset_wipe(a)))
        wsub.addSeparator()
        t = wsub.addAction("Drag the dot to move the line, the ring to turn it (Shift: 15° steps)")
        t.setEnabled(False)
        sub = m.addMenu("Difference strength")
        sub.setEnabled(has_b)
        g2 = QtGui.QActionGroup(sub)
        for k in (1, 4, 16, 64):
            a = sub.addAction(f"×{k}")
            a.setCheckable(True)
            a.setChecked(self.viewer.diff_gain == k)
            a.triggered.connect(lambda _=False, k=k: self._set_diff_gain(k))
            g2.addAction(a)
        a = m.addAction("Show A / B names\tShift+N")
        a.setCheckable(True)
        a.setChecked(self.viewer.show_labels)
        a.triggered.connect(self.toggle_cmp_labels)
        a = m.addAction("A / B names at the bottom")
        a.setCheckable(True)
        a.setChecked(self.viewer.labels_bottom)
        a.setToolTip("The names in the bottom corners – e.g. when the pictures have their own burn-in at the top")
        a.triggered.connect(lambda on: (setattr(self.viewer, "labels_bottom", on),
                                        self.settings.setValue("cmp_names_bottom", on), self.viewer.update()))
        m.addSeparator()
        a = m.addAction("Swap A ↔ B (sides)")
        a.setEnabled(has_b)
        a.triggered.connect(self.swap_sides)
        a = m.addAction("Make B the main sequence (timeline)")
        a.setToolTip("B becomes A: its frame numbers, length and checks drive the timeline")
        a.setEnabled(has_b and len(self.seq_b) > 1)
        a.triggered.connect(self.swap_ab)
        a = m.addAction("Close B")
        a.setEnabled(has_b)
        a.triggered.connect(self.close_b)

    def open_b_dialog(self, still=False):
        if self.seq is None:
            return
        start = os.path.dirname(self.seq.paths[0])
        p, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open one image as B" if still else "Open B (to compare with A)", start,
            f"Images and videos ({IMG_PATTERNS} {VIDEO_PATTERNS});;All (*)")
        if p:
            self.open_b(p, still=still)

    def open_b(self, path, still=False):
        if self.seq is None or not path or not os.path.exists(path):
            return
        if os.path.isfile(path) and model3d.is_model(path):
            QtWidgets.QMessageBox.information(self, APP_NAME, "A|B compare works with images and sequences.")
            return
        # B is a sequence or one still image – never "all images of the folder"
        try:
            if still and os.path.isfile(path):
                seq = core.find_sequence(path)
                if seq is not None and seq.video is None:
                    seq = core.Sequence([path], [0], os.path.basename(path))
            else:
                seq = core.find_sequence(path)
        except Exception as ex:
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"Cannot open B:\n{ex}")
            return
        if not seq or len(seq) == 0:
            QtWidgets.QMessageBox.information(self, APP_NAME, "No images found for B.")
            return
        # could B be shown as one still image instead? (the picked file belongs to a sequence)
        self.b_pick = os.path.abspath(path) if os.path.isfile(path) else None
        self.b_still = bool(still) and len(seq) == 1
        self.b_can_still = self.b_pick is not None and (self.b_still or (len(seq) > 1 and seq.video is None))
        swapped = False
        a_still = self.seq.is_folder or len(self.seq) == 1
        if a_still and len(seq) > 1:
            # A is a still image and B a sequence: the sequence drives the timeline, so it becomes A
            still = self.seq.paths[self.cur]
            self.open_path(path, browse=False)
            seq = core.Sequence([still], [0], os.path.basename(still))
            path = still
            swapped = True

        self._clear_freeze(a=False, b=True)
        if self.cache_b is None:
            self.cache_b = core.FrameCache(self.bridge.loadedB.emit, workers=max(2, self.sp_workers.value() // 2),
                                           budget_bytes=1, proxy=self.cache.proxy)
        self.seq_b = seq
        self.b_index = {f: i for i, f in enumerate(seq.frames)}
        # follow by frame number when the numbers overlap, else by position in the sequence
        self.b_by_number = len(seq) > 1 and seq.frames[0] <= self.seq.frames[-1] and self.seq.frames[0] <= seq.frames[-1]
        self.health_b = self._compute_health(seq) if len(seq) > 1 else self._empty_health()
        self._bad_b_cache = None
        self.cache_b.set_proxy(self.cache.proxy)
        self.cache_b.set_sequence(seq)
        self._split_ram()
        self.shown_b = -1
        self.viewer.label_b = self._seq_label(seq)
        self.viewer.label_a = self._seq_label(self.seq)
        if self.viewer.cmp_mode == "off" and not self.viewer.show_b:
            self.viewer.cmp_mode = self.settings.value("cmp_mode", "wipe")
        self._add_recent(os.path.abspath(path))
        self._sync_b(self.playing or 1)
        self._apply_b_colour()
        self._update_cmp_button()
        self._update_banner()
        self.update_timeline()
        self.viewer.update()
        if swapped:
            self.b_can_still = False
            self.statusBar().showMessage("The sequence became A (it drives the timeline); "
                                         "the still image is B and stays on every frame.", 8000)
        elif self.b_still:
            self.statusBar().showMessage(f"B: only {os.path.basename(path)} – a still image on every frame", 6000)
        elif self.b_can_still and not self.b_still:
            self.statusBar().showMessage(
                f"B was opened as a sequence of {len(seq)} files ({seq.label}). To keep one of them on screen, "
                f"go to it and press Freeze B (Ctrl+Shift+F).", 10000)
        self._sync_b_toolbar()

    def _seq_label(self, seq):
        if seq is None:
            return ""
        return os.path.basename(seq.paths[self.cur]) if seq.is_folder and 0 <= self.cur < len(seq) else seq.label

    def _split_ram(self):
        total = self.sp_ram.value() * 1024 ** 3
        lc = list(getattr(self, "layer_caches", {}).values())
        parts = 1 + (1 if self.seq_b is not None else 0) + len(lc)
        share = total // parts
        self.cache.set_budget(share)
        if self.seq_b is not None:
            self.cache_b.set_budget(share)
        for c_ in lc:
            c_.set_budget(share)

    def b_idx(self, i=None):
        """Index in B for A's index i: the same frame number, otherwise the same position."""
        if self.seq_b is None or self.seq is None:
            return -1
        i = self.cur if i is None else i
        if len(self.seq_b) == 1:
            return 0                                 # a still image: the same on every frame
        f = self.seq.frames[i] if 0 <= i < len(self.seq) else None
        if f in self.b_index:
            return self.b_index[f]
        if self.b_by_number:
            return -1                                # B has no such frame: missing
        return max(0, min(len(self.seq_b) - 1, i))

    def _b_problem(self, i=None):
        """Text when B's frame for A's index i is missing or broken, else ''."""
        if self.seq_b is None:
            return ""
        i = self.cur if i is None else i
        bi = self.b_idx(i)
        f = self.seq.frames[i] if 0 <= i < len(self.seq) else "?"
        if bi < 0:
            return f"B: frame {f} missing"
        hb = self.health_b or {}
        if bi in hb.get("errors", ()) or bi in hb.get("empty", ()):
            return f"B: frame {self.seq_b.frames[bi]} unreadable"
        return ""

    def _b_bad_indices(self):
        """A indices whose B frame is missing or broken (for the timeline marks)."""
        if self.seq_b is None or len(self.seq_b) == 1:
            return set()
        hb = self.health_b or {}
        badb = set(hb.get("errors", ())) | set(hb.get("empty", ()))
        out = set()
        for i in range(len(self.seq)):
            bi = self.b_idx(i)
            if bi < 0 or bi in badb:
                out.add(i)
        return out

    # ---------- timeline markers ----------
    def _markers_key(self):
        return self._recent_key(self.seq.paths[0]) if self.seq else ""

    def _current_dpi(self):
        """Print resolution stored in the file on screen (the frozen one when frozen), or None."""
        seq = self.seq
        if seq is None or not getattr(seq, "paths", None):
            return None
        i = self.cur
        fz = getattr(self, "freeze_a", None)
        if isinstance(fz, tuple) and fz:
            i = fz[0]                                   # (index, frame): the frozen picture
        p = seq.paths[min(max(0, i), len(seq.paths) - 1)]
        if core.is_video(p):
            return None
        return overlays.file_dpi(p)

    def createPopupMenu(self):
        """No right-click menu on the toolbars: it could hide them all with no way back."""
        return None

    def _markers_load(self):
        """A newly opened sequence starts without markers and guides (they live in session / look files)."""
        self._notes_load()
        self.markers = []
        self._markers_to_timeline()
        ov = self.viewer.overlays
        if ov is not None and (ov.guides or ov.origin is not None):
            ov.guides = []
            ov.origin = None                              # the rulers' 0 belongs to the sequence too
            self.viewer.update()

    def _markers_save(self):
        self._markers_to_timeline()

    def _markers_to_timeline(self):
        tl = []
        if self.seq is not None:
            fr = self.seq.frames
            for m in self.markers:
                i = min(len(fr) - 1, bisect.bisect_left(fr, m["frame"]))
                ln = max(1, int(m.get("length", 1) or 1))
                ie = min(len(fr) - 1, max(i, bisect.bisect_right(fr, m["frame"] + ln - 1) - 1))
                tl.append((i, m["frame"], m["name"], m["colour"], ie, ln))
        self.timeline.markers = tl
        self.timeline.update()

    def _marker_index(self, frame):
        return next((k for k, m in enumerate(self.markers) if m["frame"] == frame), None)

    def edit_marker_at(self, i):
        """Add a marker at index i, or edit the one that is there."""
        if self.seq is None or not (0 <= i < len(self.seq)):
            return
        frame = self.seq.frames[i]
        k = self._marker_index(frame)
        last = self.settings.value("marker_colour", "#ff9f40")
        cur = self.markers[k] if k is not None else {"name": "", "colour": last}
        dlg = MarkerDialog(self, frame, cur["name"], cur["colour"], self.seq.frames, existing=k is not None,
                           length=cur.get("length", 1))
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        if dlg.deleted and k is not None:
            del self.markers[k]
        else:
            v = dlg.value()
            if k is not None:
                del self.markers[k]
            j = self._marker_index(v["frame"])
            if j is not None:
                del self.markers[j]                 # one marker per frame
            self.markers.append(v)
            self.markers.sort(key=lambda m: m["frame"])
            self.settings.setValue("marker_colour", v["colour"])
        self._markers_save()

    def delete_marker_at(self, i):
        k = self._marker_index(self.seq.frames[i]) if self.seq else None
        if k is not None:
            del self.markers[k]
            self._markers_save()

    # ---------- notes on frames ----------
    def _notes_load(self):
        import notes
        self.notes = notes.load(self.seq) if (self.seq is not None and self.viewer.model is None) else []
        self.shapes = notes.load_shapes(self.seq) if (self.seq is not None and self.viewer.model is None) else []
        if getattr(self, "ann", None) is not None:
            self.ann.sel = None
            self.ann.drag = None
            self.ann.undo_stack = []
            self.ann.changed.emit()
        self._notes_to_timeline()
        w = getattr(self, "_notes_win", None)
        if w is not None:
            w.fill()

    def _notes_to_timeline(self):
        tl = {}
        if self.seq is not None and self.notes_shown():
            for n in self.notes:
                k = bisect.bisect_left(self.seq.frames, n["frame"])
                if k < len(self.seq.frames) and self.seq.frames[k] == n["frame"]:
                    tl.setdefault(k, []).append((n["text"], n["done"]))
        self.timeline.notes = tl
        self.timeline.update()

    def shapes_changed(self):
        """After drawing: written beside the sequence at once (with the notes)."""
        import notes
        if self.seq is not None and notes.save(self.seq, self.notes, self.shapes) == "" and self.shapes:
            self.statusBar().showMessage("Shapes could not be saved (the folder cannot be written)", 5000)
        self._sync_window_buttons()
        self.viewer.update()

    def shapes_shown(self):
        return self.settings.value("shapes_show", "true") in (True, "true")

    def set_shapes_shown(self, on):
        self.settings.setValue("shapes_show", bool(on))
        self._sync_window_buttons()
        self.viewer.update()

    def draw_clicked(self):
        """Draw button / Alt+D: show / hide the shapes; none yet: open the Draw tools."""
        if self.viewer.model is not None:
            return
        if not self.shapes:
            self._sync_window_buttons()
            self.show_draw()
            return
        on = not self.shapes_shown()
        if not on:
            w = getattr(self, "_draw_win", None)
            if w is not None and w.isVisible():
                w.close()
        self.set_shapes_shown(on)
        self.statusBar().showMessage(("Shapes shown" if on else "Shapes hidden") + f" ({len(self.shapes)})", 2500)

    def show_draw(self):
        """The Draw tools (rectangle, ellipse, arrow, text) – the left button draws while it is open."""
        if self.viewer.model is not None or self.seq is None:
            self.statusBar().showMessage("Draw: open a sequence or an image first (not in 3D)", 3000)
            return
        if self.viewer.pano:
            self.statusBar().showMessage("Draw: switch off the 360° view first", 3000)
            return
        import annotate
        if not self.shapes_shown():
            self.set_shapes_shown(True)
        w = getattr(self, "_draw_win", None)
        if w is None:
            w = self._draw_win = annotate.DrawWindow(self, self.ann)
            self._place_tool_window(w, "draw")
        w.refresh()
        w.show()
        w.raise_()
        w.activateWindow()
        self._sync_window_buttons()
        self.viewer.update()

    def _delete_all_shapes(self, frame_only=False):
        if not self.shapes:
            return
        if frame_only:
            gone = {s["id"] for s in self.ann.visible_shapes()}
            what = f"the {len(gone)} shape(s) on this frame"
        else:
            gone = {s["id"] for s in self.shapes}
            what = f"all {len(gone)} shapes of this sequence"
        if not gone or QtWidgets.QMessageBox.question(self, "Draw", f"Delete {what}?") != QtWidgets.QMessageBox.Yes:
            return
        self.ann.push_undo()
        self.shapes[:] = [s for s in self.shapes if s["id"] not in gone]
        self.ann.sel = None
        self.ann.commit()

    def notes_changed(self):
        """After an edit: written beside the sequence at once."""
        import notes
        if notes.save(self.seq, self.notes, self.shapes) == "" and (self.notes or self.shapes):
            self.statusBar().showMessage("Notes could not be saved (the folder cannot be written)", 5000)
        self._notes_to_timeline()
        w = getattr(self, "_notes_win", None)
        if w is not None:
            w.fill()
        self.viewer.update()

    def notes_shown(self):
        return self.settings.value("notes_in_view", "true") in (True, "true")

    def set_notes_shown(self, on):
        """Notes shown (timeline marks and the note in the picture) or hidden; the notes themselves stay."""
        self.settings.setValue("notes_in_view", bool(on))
        self._notes_to_timeline()
        w = getattr(self, "_notes_win", None)
        if w is not None:
            w.ck_pic.blockSignals(True)
            w.ck_pic.setChecked(bool(on))
            w.ck_pic.blockSignals(False)
        self._sync_window_buttons()
        self.viewer.update()

    def toggle_notes_shown(self):
        """Notes button / Alt+N: hide or show the notes."""
        if self.viewer.model is not None:
            self.toggle_notes3d_shown()
            return
        if not self.notes:                               # nothing to show or hide: write the first one
            self._sync_window_buttons()
            self.show_notes(focus_text=True)
            return
        on = not self.notes_shown()
        self.set_notes_shown(on)
        n = len(self.notes)
        self.statusBar().showMessage((f"Notes shown ({n})" if on else f"Notes hidden ({n} kept)")
                                     + " – the arrow next to Notes: the Notes window", 3000)

    def show_notes(self, focus_text=False, keep=False):
        """The Notes window (N: write a note for the frame on screen)."""
        if self.viewer.model is not None:
            self.show_notes3d()
            return
        import notes
        if not self.notes_shown():
            self.set_notes_shown(True)                 # writing or reading notes: show them
        w = getattr(self, "_notes_win", None)
        if w is None:
            w = self._notes_win = notes.make_window(self, QtCore, QtWidgets, QtGui)
            self._place_tool_window(w, "notes")
        w.fill()
        w.show()
        w.raise_()
        w.activateWindow()
        if focus_text or not self.notes:
            w.ed.setFocus()
        self._sync_window_buttons()

    # ---------- notes in 3D (on an object, a point, a frame) ----------
    def _selected_object_name(self):
        if not self.sel_meshes:
            return ""
        names = self.objects_panel.names_of(self.sel_meshes)
        if len(names) == 1:
            return names[0]
        return self.sel_name if self.sel_name in names else ""

    def _corner_top(self):
        """Where notes in the top-right corner start: below the performance panel when it is shown."""
        pp = getattr(self, "perf_panel", None)
        return float(pp.geometry().bottom() + 8) if pp is not None and pp.isVisible() else 10.0

    def _take_name(self):
        an = self.anim_bar.anim() if self.viewer.model is not None else None
        return (an.name or "") if an is not None else ""

    def notes3d_frame(self):
        """The frame number shown (1-based) of an animated model, or None."""
        ab = self.anim_bar
        if self.viewer.model is None or getattr(self.viewer.model, "skeleton", None) is None or ab.anim() is None:
            return None
        return ab.idx_of(ab.t) + 1

    def notes3d_shown(self):
        return self.settings.value("notes3d_in_view", "true") in (True, "true")

    def set_notes3d_shown(self, on):
        self.settings.setValue("notes3d_in_view", bool(on))
        w = getattr(self, "_notes3d_win", None)
        if w is not None:
            w.ck_view.blockSignals(True)
            w.ck_view.setChecked(bool(on))
            w.ck_view.blockSignals(False)
        self._notes3d_to_timeline()
        self._sync_notes3d_button()
        self.viewer.update()

    def _notes3d_load(self, model):
        import notes3d
        if getattr(self, "_redo_restoring", False):
            return                                        # Redo: the notes stay as they are
        got = notes3d.load(model.path) if model is not None and model.path else None
        if got is None:
            st = getattr(model, "scene_state", None) or {}
            got = [notes3d.clean(n) for n in st.get("notes3d", []) or []]
        self.notes3d = got
        self._note_pick_cancel()
        self._notes3d_refresh()

    def notes3d_changed(self, refill=True):
        """After an edit: written beside the model at once."""
        import notes3d
        m = self.viewer.model
        if m is not None and m.path and notes3d.save(m.path, self.notes3d) == "" and self.notes3d:
            self.statusBar().showMessage("Notes could not be saved (the folder cannot be written)", 5000)
        if refill:
            self._notes3d_refresh()
        else:
            self._notes3d_to_timeline()
            self.viewer.update()

    def _notes3d_refresh(self):
        self._notes3d_to_timeline()
        w = getattr(self, "_notes3d_win", None)
        if w is not None:
            w.fill()
        self._sync_notes3d_button()
        self.viewer.update()

    def _notes3d_to_timeline(self):
        ab = getattr(self, "anim_bar", None)
        tl = getattr(ab, "tl", None)
        if tl is None:
            return
        marks = {}
        if self.notes3d_shown() and self.viewer.model is not None:
            take = self._take_name()
            for n in self.notes3d:
                if n["kind"] == "frame" and n.get("frame") and (not n.get("take") or n["take"] == take):
                    marks.setdefault(int(n["frame"]) - 1, []).append((n["text"], n["done"]))
        tl.notes = marks
        tl.update()

    def _sync_notes3d_button(self):
        b = getattr(self, "btn_notes3d", None)
        if b is None:
            return
        n = len(getattr(self, "notes3d", []))
        w = getattr(self, "_notes3d_win", None)
        on = (self.notes3d_shown() and n > 0) or (w is not None and w.isVisible())
        b.blockSignals(True)
        b.setChecked(on)
        b.blockSignals(False)
        b.setText(f"Notes ({n})" if n else "Notes")

    def toggle_notes3d_shown(self):
        if not self.notes3d:
            self.show_notes3d()
            return
        on = not self.notes3d_shown()
        self.set_notes3d_shown(on)
        self.statusBar().showMessage((f"Notes shown ({len(self.notes3d)})" if on
                                      else f"Notes hidden ({len(self.notes3d)} kept)") +
                                     " – the arrow next to Notes: the Notes window", 3000)

    def show_notes3d(self):
        import notes3d
        if self.viewer.model is None:
            return
        if not self.notes3d_shown():
            self.set_notes3d_shown(True)
        w = getattr(self, "_notes3d_win", None)
        if w is None:
            w = self._notes3d_win = notes3d.make_window(self, QtCore, QtWidgets, QtGui)
            self._place_tool_window(w, "notes3d")
            t = self._notes3d_timer = QtCore.QTimer(self)
            t.setInterval(300)
            t.timeout.connect(lambda: w.state_changed() if w.isVisible() else None)
            t.start()
        w.fill()
        w.show()
        w.raise_()
        w.activateWindow()
        w.ed.setFocus()
        self._sync_notes3d_button()

    def _note_pick_pending(self):
        return getattr(self, "_note_pick", None) is not None

    def _note_pick_cancel(self):
        if getattr(self, "_note_pick", None) is not None:
            self._note_pick = None
            self.viewer.unsetCursor()
            self.statusBar().showMessage("Note on a point: cancelled", 2500)
            w = getattr(self, "_notes3d_win", None)
            if w is not None:
                w.state_changed()
            return True
        return False

    def notes3d_add(self, kind, text, author):
        import notes3d
        m = self.viewer.model
        if m is None:
            return False
        if kind == "point":
            self._note_pick = (text, author)
            self.viewer.setCursor(QtCore.Qt.CrossCursor)
            self.statusBar().showMessage("Click the model where the note goes – Esc cancels", 15000)
            w = getattr(self, "_notes3d_win", None)
            if w is not None:
                w.state_changed()
            return True
        if kind == "object":
            name = self._selected_object_name()
            if not name:
                self.statusBar().showMessage("Select one object first (click it, or in the Outliner)", 4000)
                return False
            self.notes3d.append(notes3d.new("object", text, author, object=name))
        else:
            fr = self.notes3d_frame()
            if fr is None:
                self.statusBar().showMessage("Frame notes are for animated models", 4000)
                return False
            self.notes3d.append(notes3d.new("frame", text, author, frame=fr, take=self._take_name()))
        self.notes3d_changed()
        return True

    def show_compose_guide(self):
        import helptext
        self._compose_guide = helptext.show(self, "Compose – layers, memory and speed", helptext.COMPOSE, QtCore,
                                            QtWidgets)
        self._compose_guide.resize(720, 780)

    def show_model_guide(self):
        import helptext
        self._model_guide = helptext.show(self, "3D models – why and how to fix", helptext.MODEL_3D, QtCore,
                                          QtWidgets)
        self._model_guide.resize(720, 760)

    # ---------- faces picked in the UV panel (and on the model) ----------
    def set_uv_faces(self, sel):
        self.uv_face_sel = {int(k): np.asarray(v, np.int64) for k, v in (sel or {}).items() if len(v)}
        self.viewer.r3d.face_sel = self.uv_face_sel
        n = sum(len(v) for v in self.uv_face_sel.values())
        try:
            self.uv_panel.canvas.update()
        except Exception:                                 # noqa: BLE001
            pass
        self.viewer.update()
        if n:
            self.statusBar().showMessage(f"{n} face(s) picked – Ctrl+click adds / takes away, double-click: the "
                                         "whole island, Esc clears", 6000)

    def _face_pick_on(self):
        return self.viewer.model is not None and self.uv_panel.isVisible() and self.uv_panel.face_mode() and \
            self.gizmo.mode == "select"

    def _face_clicked(self, x, y, ctrl, island=False):
        """A click on the model while the UV panel picks faces: the face there (double-click: its island)."""
        import meshcheck
        r = self.viewer.r3d
        h = r.ray_hit(x, y)
        if h is None:
            if not ctrl:
                self.set_uv_faces({})
            return
        k, t = h[0], int(getattr(r, "last_hit_tri", 0))
        tris = meshcheck.island_of(self.viewer.model.meshes[k], t, self.uv_panel.uv_set) if island else [t]
        self.uv_panel._pick(k, tris, ctrl, add_only=island)

    def notes3d_move(self, k, kind):
        """The selected note to another place: a point (the next click), the selected object or this frame."""
        if not 0 <= k < len(self.notes3d):
            return
        n = self.notes3d[k]
        if kind == "point":
            self._note_pick = ("move", k)
            self.viewer.setCursor(QtCore.Qt.CrossCursor)
            self.statusBar().showMessage("Click the model where the note goes now – Esc cancels", 15000)
            w = getattr(self, "_notes3d_win", None)
            if w is not None:
                w.state_changed()
            return
        if kind == "object":
            name = self._selected_object_name()
            if not name:
                self.statusBar().showMessage("Select one object first (click it, or in the Outliner)", 4000)
                return
            for key in ("vert", "point", "mesh", "frame", "take"):
                n.pop(key, None)
            n.update(kind="object", object=name)
            where = f"object {name}"
        else:
            fr = self.notes3d_frame()
            if fr is None:
                return
            for key in ("vert", "point", "mesh", "frame", "take"):
                n.pop(key, None)
            n.update(kind="frame", object="", frame=fr, take=self._take_name())
            where = f"frame {fr}"
        self.notes3d_changed()
        self.statusBar().showMessage(f"Note moved to {where}", 3000)

    def _note_pick_place(self, x, y):
        import notes3d
        r = self.viewer.r3d
        m = self.viewer.model
        h = r.ray_hit(x, y, skip_locked=False)
        if h is None:
            self.statusBar().showMessage("Click on the model – Esc cancels", 4000)
            return
        k, p, _tri = h
        me = m.meshes[k]
        P = np.asarray(me.positions, np.float64)
        vi = int(np.argmin(((P - np.asarray(p, np.float64)) ** 2).sum(1))) if len(P) else None
        grp = self.objects_panel.group_of(k)
        text, author = self._note_pick
        self._note_pick = None
        self.viewer.unsetCursor()
        where = dict(object=grp[0] if grp else me.name, mesh=me.name, vert=vi, point=[float(v) for v in p])
        if text == "move":                                 # an existing note moved to this point
            if 0 <= author < len(self.notes3d):
                n = self.notes3d[author]
                for key in ("frame", "take"):
                    n.pop(key, None)
                n.update(kind="point", **where)
                self.notes3d_changed()
                self.statusBar().showMessage("Note moved to this point", 3000)
            w = getattr(self, "_notes3d_win", None)
            if w is not None:
                w.state_changed()
            return
        self.notes3d.append(notes3d.new("point", text, author, **where))
        self.notes3d_changed()
        w = getattr(self, "_notes3d_win", None)
        if w is not None:
            w.note_placed()
        self.statusBar().showMessage("Note placed – it follows the object (Notes window: edit, tick Done)", 4000)

    def _notes3d_anchor(self, n):
        """Where a note points, in model space (now – moved or animated), or None."""
        m = self.viewer.model
        if m is None:
            return None
        r = self.viewer.r3d
        if n["kind"] == "point":
            for k, me in enumerate(m.meshes):
                if me.name == n.get("mesh", n.get("object")):
                    if k in r.hidden:
                        return None
                    vi = n.get("vert")
                    if vi is not None and 0 <= vi < len(me.positions):
                        return np.asarray(me.positions[vi], np.float64)
                    break
            return np.asarray(n["point"], np.float64) if n.get("point") else None
        if n["kind"] == "object":
            ix = next((ix for nm, ix, _t in self.objects_panel.groups if nm == n.get("object")), None)
            if ix is None:
                return None
            ix = [i for i in ix if i < len(m.meshes) and i not in r.hidden]
            if not ix:
                return None
            P = np.concatenate([np.asarray(m.meshes[i].positions, np.float64) for i in ix])
            lo, hi = P.min(0), P.max(0)
            c = (lo + hi) / 2
            up = 2 if r.z_up else 1
            c[up] = hi[up]                                 # the top of the object
            return c
        return None

    def _notes3d_items(self):
        """What the 3D view draws: [(kind, anchor or None, head, text, done)]."""
        if self.viewer.model is None or not self.notes3d or not self.notes3d_shown():
            return []
        show_done = self.settings.value("notes3d_show_done", "true") in (True, "true")
        fr = self.notes3d_frame()
        take = self._take_name() if fr is not None else ""
        out = []
        for n in self.notes3d:
            if n["done"] and not show_done:
                continue
            head = ("✓ " if n["done"] else "") + (n["author"] or "Note")
            if n["kind"] == "frame":
                if fr is None or n.get("frame") != fr or (n.get("take") and n["take"] != take):
                    continue
                out.append(("frame", None, f"Frame {fr}  ·  {head}", n["text"], n["done"]))
                continue
            a = self._notes3d_anchor(n)
            if a is not None:
                out.append((n["kind"], a, (f"{n.get('object')}  ·  " if n["kind"] == "object" else "") + head,
                            n["text"], n["done"]))
        return out

    def notes3d_goto(self, n, turn=False):
        """A note clicked in the list: its object selected (Where double-clicked: the view turns to it)."""
        m = self.viewer.model
        if m is None:
            return
        if n["kind"] == "frame":
            sk = getattr(m, "skeleton", None)
            if n.get("take") and sk is not None:
                i = next((k for k, an in enumerate(sk.anims) if an.name == n["take"]), -1)
                if i >= 0 and i != self.anim_bar.cb_take.currentIndex():
                    self.anim_bar.cb_take.setCurrentIndex(i)
            self.anim_bar._scrubbed(int(n.get("frame", 1)) - 1)
            return
        ix = next((ix for nm, ix, _t in self.objects_panel.groups if nm == n.get("object")), None)
        if ix is not None:
            self.select_objects(set(ix), n.get("object"))
        if turn:
            a = self._notes3d_anchor(n)
            r = self.viewer.r3d
            if n["kind"] == "point" and a is not None and not self.viewer._cam_locked():
                pw = (np.asarray(r.model_matrix(), np.float64) @ np.append(a, 1.0))[:3]
                self._cam_fly({"yaw": r.yaw, "pitch": r.pitch, "dist": r.dist, "target": pw})
            elif ix is not None:
                self.fit_selected()

    # ---------- metadata ----------
    def meta_overlay_on(self):
        return self.settings.value("meta_overlay", "true") in (True, "true")

    def set_meta_overlay(self, on):
        self.settings.setValue("meta_overlay", bool(on))
        w = getattr(self, "_meta_win", None)
        if w is not None:
            w.ck_show.blockSignals(True)
            w.ck_show.setChecked(bool(on))
            w.ck_show.blockSignals(False)
        self._sync_window_buttons()
        self.viewer.update()

    def set_meta_fields(self, fields):
        self.meta_fields = list(fields)
        self.settings.setValue("meta_fields", json.dumps(self.meta_fields))
        if fields and not self.meta_overlay_on():
            self.set_meta_overlay(True)
        w = getattr(self, "_meta_win", None)
        if w is not None and w.isVisible() and not fields:
            w.fill()
        self._sync_window_buttons()
        self.viewer.update()

    def toggle_meta_overlay(self):
        """Metadata button / Alt+M: hide or show the chosen fields; none chosen: open the window."""
        if self.viewer.model is not None:
            return
        if not self.meta_fields:
            self._sync_window_buttons()
            self.show_metadata(keep=True)
            return
        self.set_meta_overlay(not self.meta_overlay_on())

    def show_metadata(self, keep=False):
        """The Metadata window (Ctrl+Shift+M)."""
        if self.viewer.model is not None:
            return
        import metadata
        w = getattr(self, "_meta_win", None)
        if w is not None and w.isVisible() and not keep:
            w.close()
            return
        if w is None:
            w = self._meta_win = metadata.make_window(self, QtCore, QtWidgets, QtGui)
        w.fill()
        w.show()
        w.raise_()
        w.activateWindow()

    def goto_frame_number(self, fr):
        if self.seq is not None:
            self.goto(min(len(self.seq) - 1, bisect.bisect_left(self.seq.frames, fr)))

    def jump_note(self, d):
        """Alt+Shift+Left / Right: previous / next frame with a note."""
        if not self.seq or not self.notes:
            return
        cf = self.seq.frames[self.cur]
        frames = sorted({n["frame"] for n in self.notes})
        cand = [f for f in frames if (f > cf if d > 0 else f < cf)]
        if cand:
            self.goto_frame_number(cand[0] if d > 0 else cand[-1])

    def jump_marker(self, d):
        """Alt+Left / Alt+Right: previous / next marker."""
        if self._anim_on():
            self.anim_bar.jump_marker(d)
            return
        if not self.seq or not self.markers:
            return
        cf = self.seq.frames[self.cur]
        frames = sorted(m["frame"] for m in self.markers)
        cand = [f for f in frames if (f > cf if d > 0 else f < cf)]
        if not cand:
            return
        f = cand[0] if d > 0 else cand[-1]
        self.goto(min(len(self.seq) - 1, bisect.bisect_left(self.seq.frames, f)))

    def _timeline_units_action(self, menu):
        a = menu.addAction("Timeline in seconds  (marks every 10 s, minutes brighter)")
        a.setCheckable(True)
        a.setChecked(Timeline.seconds)
        a.toggled.connect(self.set_timeline_seconds)
        return a

    def set_timeline_seconds(self, on):
        Timeline.seconds = bool(on)
        self.settings.setValue("tl_seconds", bool(on))
        self.timeline.update()
        ab = getattr(self, "anim_bar", None)
        if ab is not None and getattr(ab, "tl", None) is not None:
            ab.tl.update()

    def timeline_menu(self, i, gpos):
        """Right-click on the timeline: markers (all together), notes, trim."""
        if self.seq is None:
            return
        frame = self.seq.frames[i]
        k = self._marker_index(frame)
        m = QtWidgets.QMenu(self)
        self._timeline_units_action(m)
        m.addSection("Markers")
        if k is None:
            m.addAction(f"Add marker at frame {frame}…\tCtrl+M").triggered.connect(lambda: self.edit_marker_at(i))
        else:
            mk = self.markers[k]
            m.addAction(f"Edit marker  {frame}" + (f" – {mk['name']}" if mk["name"] else "") + "…").triggered.connect(
                lambda: self.edit_marker_at(i))
            m.addAction("Delete marker").triggered.connect(lambda: self.delete_marker_at(i))
            m.addAction("Go to this marker").triggered.connect(lambda: self.goto(i))
            ln = int(mk.get("length", 1) or 1)
            if ln > 1:
                m.addAction(f"In / Out to this range  ({frame} – {frame + ln - 1})").triggered.connect(
                    lambda: self._inout_to_marker(frame, ln))
        a = m.addAction("Previous marker\tAlt+←")
        a.setEnabled(bool(self.markers))
        a.triggered.connect(lambda: self.jump_marker(-1))
        a = m.addAction("Next marker\tAlt+→")
        a.setEnabled(bool(self.markers))
        a.triggered.connect(lambda: self.jump_marker(1))
        sub = m.addMenu("Marker labels")
        show = self.timeline.marker_show
        for key, text in (("frame", "Frame numbers"), ("colour", "Colours"), ("name", "Names")):
            a = sub.addAction(text)
            a.setCheckable(True)
            a.setChecked(bool(show[key]))
            a.triggered.connect(lambda on, key=key: self._marker_show(key, on))
        a = m.addAction(f"Delete all markers  ({len(self.markers)})…")
        a.setEnabled(bool(self.markers))
        a.triggered.connect(self._delete_all_markers)
        m.addSection("Notes")
        nk = sum(1 for n in self.notes if n["frame"] == frame)
        m.addAction(f"Add note at frame {frame}…\tN" + (f"   ({nk} here)" if nk else "")).triggered.connect(
            lambda: (self.goto(i), self.show_notes(focus_text=True)))
        m.addSection("In / Out")
        rg = self.play_range()
        a = m.addAction("Trim to In / Out…\tCtrl+Alt+T" + (f"   ({self.seq.frames[rg[0]]} – {self.seq.frames[rg[1]]})"
                                                          if rg else "   (set In and Out first)"))
        a.setEnabled(rg is not None or self._trim_restorable())
        a.triggered.connect(self.show_trim)
        m.exec(gpos)

    def _inout_to_marker(self, frame, ln):
        fr = self.seq.frames
        a = min(len(fr) - 1, bisect.bisect_left(fr, frame))
        b = min(len(fr) - 1, max(a, bisect.bisect_right(fr, frame + ln - 1) - 1))
        self.goto(a)
        self.set_in()
        self.goto(b)
        self.set_out()
        self.goto(a)

    def _marker_show(self, key, on):
        self.timeline.marker_show[key] = bool(on)
        self.settings.setValue("marker_show", json.dumps(self.timeline.marker_show))
        self.timeline.update()

    def _delete_all_markers(self):
        if QtWidgets.QMessageBox.question(self, "Markers", f"Delete all {len(self.markers)} markers of this sequence?") \
                == QtWidgets.QMessageBox.Yes:
            self.markers = []
            self._markers_save()

    # ---------- In / Out ----------
    def play_range(self):
        """(first, last) index of the In / Out range, or None when the whole sequence plays."""
        if self.seq is None or (self.in_idx is None and self.out_idx is None):
            return None
        return self.play_range_full()

    def play_range_full(self):
        n = len(self.seq) if self.seq else 1
        lo = self.in_idx if self.in_idx is not None else 0
        hi = self.out_idx if self.out_idx is not None else n - 1
        return max(0, min(lo, n - 1)), max(0, min(hi, n - 1))

    def go_start(self):
        """Home: to In when it is set (and not there yet), otherwise to the first frame."""
        if self._anim_on():
            self.anim_bar.go_edge(False)
            return
        if not self.seq:
            return
        lo = self.play_range_full()[0]
        self.goto(lo if self.in_idx is not None and self.cur != lo else 0)

    def go_end(self):
        """End: to Out when it is set (and not there yet), otherwise to the last frame."""
        if self._anim_on():
            self.anim_bar.go_edge(True)
            return
        if not self.seq:
            return
        hi = self.play_range_full()[1]
        self.goto(hi if self.out_idx is not None and self.cur != hi else len(self.seq) - 1)

    def _digit_key(self, k):
        """0 … 9: in 3D a kept camera view; for pictures 1 / 2 zoom 1:1 / 2:1 and 0 resets the exposure."""
        if self.viewer.model is not None:
            self.cam_bookmark(k)
        elif k == 1:
            self.viewer.set_zoom(1.0)
        elif k == 2:
            self.viewer.set_zoom(2.0)
        elif k == 0:
            self.sl_exp.setValue(0)

    def _cam_key(self):
        m = self.viewer.model
        return os.path.normcase(os.path.abspath(m.path)) if m is not None and getattr(m, "path", "") else ""

    def cam_bookmark(self, k, save=False):
        """Camera views for 3D, kept per model file: Ctrl+0 … 9 keeps the view, 0 … 9 goes back to it."""
        import json
        if self.viewer.model is None:
            return
        r = self.viewer.r3d
        try:
            allv = json.loads(self.settings.value("cam_views", "{}") or "{}")
        except Exception:                                  # noqa: BLE001
            allv = {}
        key = self._cam_key()
        views = allv.get(key, {})
        if save:
            views[str(k)] = {"yaw": float(r.yaw), "pitch": float(r.pitch), "dist": float(r.dist),
                             "target": [float(v) for v in np.asarray(r.target, np.float64)], "z_up": bool(r.z_up),
                             "ortho": bool(r.ortho), "fov": float(r.FOV)}
            allv[key] = views
            if len(allv) > 300:                            # keep the newest models
                for old in list(allv)[:len(allv) - 300]:
                    allv.pop(old, None)
            self.settings.setValue("cam_views", json.dumps(allv))
            r.cam_note = f"CAMERA {k}" + ("  ·  ORTHOGRAPHIC" if r.ortho else "") + "  –  kept"
            r.cam_note_state = (r.yaw, r.pitch, r.dist, *np.asarray(r.target, np.float64))
            self.viewer.update()
            self.statusBar().showMessage(f"Camera view {k} kept – press {k} to come back to it", 3500)
            return
        v = views.get(str(k))
        if v is None:
            self.statusBar().showMessage(f"No camera view {k} for this model yet – Ctrl+{k} keeps the view shown",
                                         3500)
            return
        if self.viewer._cam_locked():
            return
        if bool(v.get("z_up", r.z_up)) != r.z_up and hasattr(self, "act_zup"):
            self.act_zup.toggle()                          # the view was kept with the other up axis
        if "ortho" in v:                                   # kept orthographic: back to that too
            r.ortho, r.ortho_auto = bool(v["ortho"]), False
            r._grid_dirty = True
        r.cam_note, r.cam_note_state = f"CAMERA {k}" + ("  ·  ORTHOGRAPHIC" if r.ortho else ""), None
        self._cam_fly(v)
        self.statusBar().showMessage(f"Camera view {k}", 1500)

    VIEW_PRESETS = [("front", "Front"), ("back", "Back"), ("left", "Left"), ("right", "Right"), ("top", "Top"),
                    ("bottom", "Bottom"), ("iso", "Isometric")]

    def _fill_view_menu(self, menu):
        menu.clear()
        r = self.viewer.r3d
        for k_, (key_, lab) in enumerate(self.VIEW_PRESETS):
            menu.addAction(f"{lab}\tAlt+{k_ + 1}").triggered.connect(lambda _=False, kk=key_: self.view_preset(kk))
        menu.addSeparator()
        a = menu.addAction("Orthographic\tAlt+0")
        a.setCheckable(True)
        a.setChecked(bool(r.ortho))
        a.triggered.connect(lambda _=False: self.toggle_ortho())
        menu.addAction("Clean view\tTab").triggered.connect(lambda: self.toggle_clean_view())
        menu.addSeparator()
        a = menu.addAction("Camera animation (keys on the timeline)")
        a.setCheckable(True)
        a.setChecked(self.cam_bar.isVisible())
        a.triggered.connect(lambda on: self.cam_bar.show_bar(bool(on)))
        menu.addAction("Camera… (exact numbers)\tCtrl+Shift+V").triggered.connect(self.show_camera_window)
        a = menu.addAction("Show the camera target")
        a.setCheckable(True)
        a.setChecked(bool(getattr(r, "show_target", False)))
        a.triggered.connect(lambda on: (setattr(r, "show_target", bool(on)), self.viewer.update()))
        sm = menu.addMenu("Mouse speed (Ctrl while dragging: fine)")
        for k_, lab in ((0.35, "Slow"), (0.6, "Medium"), (1.0, "Normal"), (1.6, "Fast")):
            x = sm.addAction(lab)
            x.setCheckable(True)
            x.setChecked(abs(getattr(r, "cam_speed", 1.0) - k_) < 1e-3)
            x.triggered.connect(lambda _=False, k=k_: (setattr(r, "cam_speed", k),
                                                       self.settings.setValue("cam_speed", k)))
        a = menu.addAction("Lock camera\tAlt+L")
        a.setCheckable(True)
        a.setChecked(bool(r.cam_locked))
        a.triggered.connect(lambda _=False: self.toggle_cam_lock())
        menu.addSeparator()
        bm = menu.addMenu("Background picture" + ("  (on)" if r.bg_pic is not None else ""))
        bm.addAction("Choose a picture…").triggered.connect(self.choose_bg_picture)
        rec = [p_ for p_ in (self.settings.value("bg_pic_recent", []) or []) if isinstance(p_, str)][:6]
        if isinstance(self.settings.value("bg_pic_recent", []), str):
            rec = [self.settings.value("bg_pic_recent")]
        for p_ in rec:
            if os.path.isfile(p_):
                bm.addAction(os.path.basename(p_)).triggered.connect(lambda _=False, q=p_: self.set_bg_picture(q))
        bm.addSeparator()
        for k_, lab in (("fill", "Fill the view (cut to fit)"), ("fit", "Whole picture (bars)"), ("stretch", "Stretch")):
            x = bm.addAction(lab)
            x.setCheckable(True)
            x.setChecked(r.bg_pic_mode == k_)
            x.triggered.connect(lambda _=False, k=k_: self._bg_pic_opt(mode=k))
        dm = bm.addMenu("Brightness")
        for d_ in (1.0, 0.75, 0.5, 0.3):
            x = dm.addAction(f"{int(d_ * 100)} %")
            x.setCheckable(True)
            x.setChecked(abs(r.bg_pic_dim - d_) < 1e-3)
            x.triggered.connect(lambda _=False, d=d_: self._bg_pic_opt(dim=d))
        bm.addSeparator()
        x = bm.addAction("No background picture")
        x.setEnabled(r.bg_pic is not None)
        x.triggered.connect(lambda: self.set_bg_picture(None))


    def view_preset(self, key):
        """Front / Back / Left / Right / Top / Bottom (orthographic, as in Blender) or Isometric – the camera
        glides there around the point it looks at; turning the view by hand goes back to perspective."""
        r = self.viewer.r3d
        if self.viewer._cam_locked():
            return
        top = math.pi / 2 - 1e-4
        yaw, pitch = {"front": (0.0, 0.0), "back": (math.pi, 0.0), "left": (-math.pi / 2, 0.0),
                      "right": (math.pi / 2, 0.0), "top": (0.0, top), "bottom": (0.0, -top),
                      "iso": (math.pi / 4, math.atan(1 / math.sqrt(2)))}[key]
        if not r.ortho:
            r.ortho, r.ortho_auto = True, True            # Alt+0 keeps it on for good
        lab = dict(self.VIEW_PRESETS)[key]
        r.cam_note, r.cam_note_state = f"{lab.upper()}  ·  ORTHOGRAPHIC", None
        self._cam_fly({"yaw": yaw, "pitch": pitch, "dist": r.dist, "target": np.asarray(r.target, np.float64)})

    def choose_bg_picture(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Background picture", self.settings.value("bg_pic_dir", "") or "",
            "Pictures (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp *.exr *.hdr *.tga);;All (*)")
        if p:
            self.settings.setValue("bg_pic_dir", os.path.dirname(p))
            self.set_bg_picture(p)

    def set_bg_picture(self, path, quiet=False):
        """Your own picture behind the 3D model (PBR: the HDRI still lights it; also without PBR).
        Kept for the next start; None takes it away."""
        r = self.viewer.r3d
        if not path:
            r.set_bg_picture(None)
            self.settings.setValue("bg_pic_path", "")
            self.viewer.update()
            if not quiet:
                self.statusBar().showMessage("Background picture off", 3000)
            return
        img = QtGui.QImage(path)
        if img.isNull():                                  # EXR / HDR and others: through OpenImageIO
            try:
                import OpenImageIO as oiio_
                buf = oiio_.ImageBuf(path)
                px = np.asarray(buf.get_pixels(oiio_.FLOAT), np.float32)
                if px.ndim == 2:
                    px = px[:, :, None]
                rgb = px[:, :, :3] if px.shape[2] >= 3 else np.repeat(px[:, :, :1], 3, axis=2)
                rgb = np.clip(np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.power(np.maximum(rgb, 0), 1 / 2.4)
                                       - 0.055), 0, 1)
                rgba = np.concatenate([rgb, np.ones(rgb.shape[:2] + (1,), np.float32)], axis=2)
                arr = (rgba * 255 + 0.5).astype(np.uint8)
            except Exception as ex:                      # noqa: BLE001
                if not quiet:
                    QtWidgets.QMessageBox.warning(self, "Background picture", f"Could not read the picture:\n{ex}")
                return
        else:
            big = max(img.width(), img.height())
            if big > 8192:
                img = img.scaled(8192, 8192, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
            img = img.convertToFormat(QtGui.QImage.Format_RGBA8888)
            arr = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())[
                :, :img.width() * 4].reshape(img.height(), img.width(), 4).copy()
        r.set_bg_picture(arr)
        r.bg_pic_path = path
        self.settings.setValue("bg_pic_path", path)
        rec = self.settings.value("bg_pic_recent", []) or []
        rec = [rec] if isinstance(rec, str) else list(rec)
        rec = [path] + [q for q in rec if q != path]
        self.settings.setValue("bg_pic_recent", rec[:6])
        self.viewer.update()
        if not quiet:
            self.statusBar().showMessage(f"Background picture: {os.path.basename(path)} – View ▸ Background picture "
                                         "for fill / fit, brightness or off (PBR: the HDRI still lights)", 6000)

    def _bg_pic_opt(self, mode=None, dim=None):
        r = self.viewer.r3d
        if mode:
            r.bg_pic_mode = mode
            self.settings.setValue("bg_pic_mode", mode)
        if dim is not None:
            r.bg_pic_dim = float(dim)
            self.settings.setValue("bg_pic_dim", float(dim))
        self.viewer.update()

    def export_camera(self):
        """Camera bar ▸ Export…: the camera (its keys, every frame; or the view as it is) as FBX / GLB."""
        import camexport
        m = self.viewer.model
        if m is None:
            return
        cb = self.cam_bar
        anim = cb.animated()
        n = cb.nframes() if cb.cam.keys else 1
        fps = (self.anim_bar.fps()[0] if anim else cb.cam.fps) or 30.0
        s = self.settings
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Export camera")
        form = QtWidgets.QFormLayout(dlg)
        cb_fmt = QtWidgets.QComboBox()
        for k_, lab in (("fbx_ue", "FBX – Z up, centimetres (Unreal)"), ("fbx_max", "FBX – Z up, centimetres (3ds Max)"),
                        ("fbx_zm", "FBX – Z up, metres (Blender)"),
                        ("fbx_ycm", "FBX – Y up, centimetres (Maya)"), ("glb", "GLB – glTF, Y up, metres (lens not animated)"),
                        ("ms", "3ds Max script (.ms) – makes the camera in 3ds Max (Scripting ▸ Run Script…)")):
            cb_fmt.addItem(lab, k_)
        cb_fmt.setCurrentIndex(max(0, cb_fmt.findData(s.value("camexp_fmt", "fbx_ue"))))
        form.addRow("Format", cb_fmt)
        cb_rng = QtWidgets.QComboBox()
        cb_rng.addItem(f"All frames (1 – {n})", (1, n))
        rg = self.anim_bar.range_idx() if anim else None
        if rg:
            cb_rng.addItem(f"In – Out (frames {rg[0] + 1} – {rg[1] + 1})", (rg[0] + 1, rg[1] + 1))
        if len(cb.cam.keys) >= 2:
            k0, k1 = cb.cam.keys[0]["f"], cb.cam.keys[-1]["f"]
            cb_rng.addItem(f"First to last key (frames {k0} – {k1})", (k0, k1))
        if rg:
            cb_rng.setCurrentIndex(1)
        form.addRow("Frames", cb_rng)
        ck_keep = QtWidgets.QCheckBox("Keep the frame numbers (not starting at 1)")
        ck_keep.setToolTip("On: frame 61 here is frame 61 in Blender (Unreal counts from 0: frame 60) – as with the\n"
                           "model export's option of the same name. Off: the range starts at frame 1 (Unreal: 0).")
        ck_keep.setChecked(s.value("exp_keep_frames", "false") in (True, "true"))
        form.addRow("", ck_keep)
        cb_rng.currentIndexChanged.connect(lambda *_: ck_keep.setEnabled(cb_rng.currentData()[0] != 1))
        ck_keep.setEnabled(cb_rng.currentData()[0] != 1)
        v = self.viewer
        crop = None
        cb_pic = QtWidgets.QComboBox()
        sp_w, sp_h = QtWidgets.QSpinBox(), QtWidgets.QSpinBox()
        for sp_, val in ((sp_w, 1920), (sp_h, 1080)):
            sp_.setRange(16, 16384)
            sp_.setValue(val)
        if getattr(v, "crop", None) and not getattr(v, "crop_hidden", False):
            cw, ch = v.crop_pixels()
            crop = list(v.crop)                           # the camera sees just the crop (longer lens, shifted)
            cb_pic.addItem(f"The crop's shape ({cw} × {ch})", ("view", cw / max(1, ch)))
        else:
            vw, vh = v.width(), v.height()
            import viewrec
            try:                                          # the size Record view is set to
                rec = viewrec.SIZES[int(s.value("rec_size", 2))][1]
            except (ValueError, IndexError):
                rec = (1920, 1080)
            dpr_ = v.devicePixelRatioF()
            rec = rec or (int(vw * dpr_) // 2 * 2, int(vh * dpr_) // 2 * 2)
            cb_pic.addItem(f"Like Record view ({rec[0]} × {rec[1]})", ("size", tuple(rec)))
            for lab, wh in (("1920 × 1080 (HD 16:9)", (1920, 1080)), ("1280 × 720 (HD 16:9)", (1280, 720)),
                            ("3840 × 2160 (4K 16:9)", (3840, 2160)), ("2048 × 858 (2.39 : 1)", (2048, 858)),
                            ("1080 × 1920 (vertical)", (1080, 1920)), ("1024 × 1024 (square)", (1024, 1024)),
                            ("Custom size", "custom")):
                cb_pic.addItem(lab, ("size", wh))
            cb_pic.addItem(f"The view's shape ({vw} × {vh})", ("view", vw / max(1, vh)))
            saved = s.value("camexp_pic2", "")
            k_ = -1 if not saved or saved.startswith("Like Record view") else cb_pic.findText(saved)
            cb_pic.setCurrentIndex(max(0, k_))
            sp_w.setValue(int(s.value("camexp_w", 1920)))
            sp_h.setValue(int(s.value("camexp_h", 1080)))
        cb_pic.setToolTip("The shape of the picture the other program renders – and Record view: the same size there.\n"
                          "EXR View keeps its vertical field of view; the sides follow the shape. With a crop shown,\n"
                          "the camera sees just the crop (its shape).")
        row_p = QtWidgets.QHBoxLayout()
        row_p.addWidget(cb_pic, 1)
        row_p.addWidget(sp_w)
        lbx = QtWidgets.QLabel("×")
        row_p.addWidget(lbx)
        row_p.addWidget(sp_h)
        form.addRow("Picture", row_p)

        def pic_size():
            kind, val = cb_pic.currentData()
            if kind == "view":
                return 1920, int(round(1920 / max(0.01, val)))
            if val == "custom":
                return sp_w.value(), sp_h.value()
            return val

        info = QtWidgets.QLabel()
        info.setWordWrap(True)

        def pic_changed(*_):
            custom = cb_pic.currentData()[1] == "custom"
            for w_ in (sp_w, lbx, sp_h):
                w_.setVisible(custom)
            W_, H_ = pic_size()
            r0, r1 = cb_rng.currentData()
            info.setText(
                f"{int(r1) - int(r0) + 1} frame(s) at {fps:g} fps" + (" – the camera keys" if cb.cam.keys
                                                                      else " – the view as it is now (no keys)")
                + f"<br>Picture: <b>{W_} × {H_}</b> ({W_ / max(1, H_):.3g} : 1) – set the same size in the other program "
                  "<b>and in Record view</b>, so the pictures match"
                  "<br>Lens: film 24 mm high in the picture's shape, focal length animated in FBX"
                  "<br><span style='color:#999'>Use the same axes / units and the same In – Out as for the model. "
              "Blender: Output ▸ Format ▸ Resolution and Frame Rate, Frame End = the number of frames "
              "(Keep the frame numbers: Frame Start / End = the first / last frame). "
              "Unreal: Sequencer ▸ a Cine Camera ▸ right-click ▸ Import… (FBX, Match by Name Only off) – "
              "not the Content Browser (a camera is not an asset).</span>")
        cb_pic.currentIndexChanged.connect(pic_changed)
        cb_rng.currentIndexChanged.connect(pic_changed)
        sp_w.valueChanged.connect(pic_changed)
        sp_h.valueChanged.connect(pic_changed)
        pic_changed()
        form.addRow(info)
        row = QtWidgets.QHBoxLayout()
        stem = os.path.splitext(os.path.basename(m.path))[0]
        ed = QtWidgets.QLineEdit(os.path.join(s.value("camexp_dir", "") or os.path.dirname(m.path), stem + "_camera.fbx"))
        b = QtWidgets.QPushButton("Browse…")
        row.addWidget(ed, 1)
        row.addWidget(b)
        form.addRow("Save to", row)

        def ext_fix(*_):
            e_ = {"glb": ".glb", "ms": ".ms"}.get(cb_fmt.currentData(), ".fbx")
            p_ = ed.text()
            if p_ and not p_.lower().endswith(e_):
                ed.setText(os.path.splitext(p_)[0] + e_)
        cb_fmt.currentIndexChanged.connect(ext_fix)
        ext_fix()
        b.clicked.connect(lambda: (lambda r_: ed.setText(r_[0]) if r_[0] else None)(
            QtWidgets.QFileDialog.getSaveFileName(dlg, "Export camera", ed.text(), "FBX (*.fbx);;GLB (*.glb);;3ds Max script (*.ms)")))
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Ok).setText("Export")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        ext_fix()
        path, fmt = ed.text().strip(), cb_fmt.currentData()
        if not path:
            return
        s.setValue("camexp_fmt", fmt)
        s.setValue("camexp_dir", os.path.dirname(path))
        r = v.r3d
        mpu = self._effective_units()[0]
        f0, f1 = cb_rng.currentData()
        frames = list(range(int(f0), int(f1) + 1))
        keep = ck_keep.isChecked() and int(f0) != 1
        s.setValue("exp_keep_frames", "true" if ck_keep.isChecked() else "false")
        pw, ph = pic_size()
        aspect = pw / max(1, ph)
        if crop is None:
            s.setValue("camexp_pic2", cb_pic.currentText())
            s.setValue("camexp_w", sp_w.value())
            s.setValue("camexp_h", sp_h.value())
        try:
            if fmt == "ms":
                k = camexport.write_maxscript(path, r, cb.cam, frames, fps, r.z_up, mpu, aspect=aspect, crop=crop,
                                              keep_time=keep, size=(pw, ph))
            elif fmt == "glb":
                k = camexport.write_glb(path, r, cb.cam, frames, fps, r.z_up, mpu, aspect=aspect, crop=crop,
                                        keep_time=keep)
            else:
                k = camexport.write_fbx(path, r, cb.cam, frames, fps, r.z_up, mpu, fbx_z_up=fmt != "fbx_ycm",
                                        fbx_metres=fmt == "fbx_zm", aspect=aspect, crop=crop,
                                        unreal=fmt == "fbx_ue", keep_time=keep)
        except Exception as ex:                          # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Export camera", f"Could not write the camera:\n{ex}")
            return
        self.statusBar().showMessage(f"Camera exported: {k} frame(s) → {path}", 8000)

    def show_camera_window(self):
        import camanim
        w = getattr(self, "_cam_win", None)
        if w is None:
            w = self._cam_win = camanim.CameraWindow(self)
        w.show()
        w.raise_()

    def target_to_selection(self):
        """The camera turns around the selected objects (their centre) – the view glides there."""
        r = self.viewer.r3d
        if self.viewer._cam_locked():
            return
        sel = [i for i in self.sel_meshes if i not in r.hidden]
        b = r.bounds_of(sel) if sel else r.visible_bounds()
        if b is None:
            return
        c = (np.asarray(b[0], np.float64) + np.asarray(b[1], np.float64)) / 2
        self._cam_fly({"yaw": r.yaw, "pitch": r.pitch, "dist": r.dist, "target": c})

    def look_at_point(self, x, y):
        """Alt+click on the model: that point becomes the camera's target (it turns around it now)."""
        r = self.viewer.r3d
        if self.viewer._cam_locked():
            return
        hit = r.ray_hit(x, y)
        if hit is None:
            self.statusBar().showMessage("Alt+click on the model to make that point the camera's target", 3000)
            return
        pw = (np.asarray(r.model_matrix(), np.float64) @ np.append(np.asarray(hit[1], np.float64), 1.0))[:3]
        eye = r._eye()
        d = float(np.linalg.norm(eye - pw)) or r.dist
        self._cam_fly({"yaw": r.yaw, "pitch": r.pitch, "dist": d, "target": pw})
        r.show_target_until = QtCore.QDateTime.currentMSecsSinceEpoch() + 1500
        self.statusBar().showMessage("Camera target here – the view turns around this point", 3000)

    def toggle_cam_lock(self):
        """View ▸ Lock camera (Alt+L): turning, panning, zooming, F, camera views and the preset views do nothing
        – the view stays put while you select, move objects or play; CAMERA LOCKED shows in the corner."""
        r = self.viewer.r3d
        r.cam_locked = not r.cam_locked
        self.viewer.update()
        self.statusBar().showMessage("Camera locked – Alt+L unlocks it" if r.cam_locked else "Camera unlocked", 3000)

    def toggle_ortho(self):
        r = self.viewer.r3d
        r.ortho = not r.ortho
        r.ortho_auto = False
        r._grid_dirty = True
        self.viewer.update()
        self.statusBar().showMessage("Orthographic (Alt+0: perspective again)" if r.ortho else "Perspective", 3000)

    def fit_selected(self):
        """Ctrl+F (3D): the camera glides to frame the selected objects; the angle stays (F frames everything)."""
        r = self.viewer.r3d
        if self.viewer.model is None or self.viewer._cam_locked():
            return
        sel = [i for i in self.sel_meshes if i not in r.hidden]
        b = r.bounds_of(sel) if sel else None
        if b is None:
            self.statusBar().showMessage("Select an object first (click it, or in the Outliner) – F frames everything",
                                         4000)
            return
        lo, hi = b
        rad = max(1e-6, float(np.linalg.norm(hi - lo)) / 2)
        self._cam_fly({"yaw": r.yaw, "pitch": r.pitch, "target": (lo + hi) / 2.0,
                       "dist": rad / math.sin(math.radians(r.FOV) / 2) * 1.05})

    def _cam_fly(self, v):
        """A short glide to the kept view (0.25 s)."""
        r = self.viewer.r3d
        a = (float(r.yaw), float(r.pitch), float(r.dist), np.asarray(r.target, np.float64).copy())
        yaw_b = float(v["yaw"])
        yaw_b = a[0] + ((yaw_b - a[0] + math.pi) % (2 * math.pi) - math.pi)   # the short way round
        b = (yaw_b, float(v["pitch"]), float(v["dist"]), np.asarray(v["target"], np.float64))
        fov_a, fov_b = float(r.FOV), float(v.get("fov", r.FOV))
        tm = QtCore.QElapsedTimer()
        tm.start()
        old = getattr(self, "_cam_timer", None)
        if old is not None:
            old.stop()
        timer = self._cam_timer = QtCore.QTimer(self)
        timer.setInterval(15)

        def step():
            u = min(1.0, tm.elapsed() / 250.0)
            s = u * u * (3 - 2 * u)
            r.yaw = a[0] + (b[0] - a[0]) * s
            r.pitch = a[1] + (b[1] - a[1]) * s
            r.dist = math.exp(math.log(max(a[2], 1e-9)) + (math.log(max(b[2], 1e-9)) - math.log(max(a[2], 1e-9))) * s)
            r.target = a[3] + (b[3] - a[3]) * s
            r.FOV = fov_a + (fov_b - fov_a) * s
            r._grid_dirty = True
            self.viewer.update()
            if u >= 1.0:
                timer.stop()
                if getattr(r, "cam_note", "") and getattr(r, "cam_note_state", 0) is None:
                    r.cam_note_state = (r.yaw, r.pitch, r.dist, *np.asarray(r.target, np.float64))
        timer.timeout.connect(step)
        timer.start()
        step()

    def _anim_on(self):
        """An animated 3D model is open (In / Out, markers and steps go to its animation)."""
        return self.viewer.model is not None and getattr(self, "anim_bar", None) is not None \
            and self.anim_bar.sk is not None and self.anim_bar.anim() is not None

    def set_in(self):
        if self._anim_on():
            self.anim_bar.set_in()
            return
        if not self.seq or len(self.seq) < 2:
            return
        self.in_idx = self.cur
        if self.out_idx is not None and self.out_idx < self.cur:
            self.out_idx = None                 # In after Out: Out goes back to the end
        self._apply_range()

    def set_out(self):
        if not self.seq or len(self.seq) < 2:
            return
        self.out_idx = self.cur
        if self.in_idx is not None and self.in_idx > self.cur:
            self.in_idx = None
        self._apply_range()

    def clear_in_out(self, in_=True, out=True):
        """Clear In and / or Out (right-click on the In or Out button clears just that one)."""
        if self._anim_on():
            self.anim_bar.clear_in_out(in_, out)
            return
        if in_:
            self.in_idx = None
        if out:
            self.out_idx = None
        if self.seq is not None:
            self._apply_range()

    def _apply_range(self):
        rg = self.play_range()
        if rg and rg == (0, len(self.seq) - 1):
            self.in_idx = self.out_idx = None
            rg = None
        self.cache.set_range(rg)
        self.timeline.rng = rg
        on = rg is not None
        self.btn_inout_clear.setVisible(on)
        for b, on_ in ((self.btn_in, self.in_idx is not None), (self.btn_out, self.out_idx is not None)):
            b.blockSignals(True)
            b.setChecked(on_)
            b.blockSignals(False)
        if on:
            f = self.seq.frames
            self.btn_in.setText(f"In {f[rg[0]]}" if self.in_idx is not None else "In")
            self.btn_out.setText(f"Out {f[rg[1]]}" if self.out_idx is not None else "Out")
            self.statusBar().showMessage(f"Playing frames {f[rg[0]]}–{f[rg[1]]} ({rg[1] - rg[0] + 1} frames). "
                                         "Alt+X or ✕ plays the whole sequence again.", 6000)
        else:
            self.btn_in.setText("In")
            self.btn_out.setText("Out")
        if self.audio.playing():
            self.audio.stop()                   # the sound loop follows the new range
        self.update_timeline()

    # ---------- freeze ----------
    def set_freeze(self, side, on):
        """Hold the picture of A (or B) on its current frame; the timeline, playback and sound go on."""
        on = bool(on)
        if side == "a":
            if on and self.freeze_a is None and self.seq is not None:
                fd = self.cache.get(self.cur)
                if fd is None or fd.error:
                    self.statusBar().showMessage("Wait until this frame is loaded, then freeze.", 4000)
                    on = False
                else:
                    self.freeze_a = (self.cur, fd)
            elif not on:
                self.freeze_a = None
        else:
            if on and self.freeze_b is None and self.seq_b is not None:
                bi = self.b_idx()
                fd = self.cache_b.get(bi) if bi >= 0 else None
                if fd is None or fd.error:
                    self.statusBar().showMessage("B has no loaded frame here to freeze.", 4000)
                    on = False
                else:
                    self.freeze_b = (bi, fd)
            elif not on:
                self.freeze_b = None
        self._sync_freeze_ui()
        self.shown_index = -1
        self.shown_b = -1
        if self.seq is not None:
            self.show_current()
            self._sync_b()

    def _restore_freeze(self, fz):
        """Freeze from a session file: load the frozen frame(s) directly and hold them."""
        for side in ("a", "b"):
            num = fz.get(side)
            seq = self.seq if side == "a" else self.seq_b
            cache = self.cache if side == "a" else self.cache_b
            if num is None or seq is None or cache is None or num not in seq.frames:
                continue
            i = seq.frames.index(num)
            try:
                fd = core.load_index(seq, i, cache.proxy, cache.layer)
            except Exception:
                continue
            if fd is None or fd.error:
                continue
            if side == "a":
                self.freeze_a = (i, fd)
            else:
                self.freeze_b = (i, fd)
        if fz:
            self._sync_freeze_ui()
            self.shown_index = self.shown_b = -1
            self.show_current()
            self._sync_b()

    def _clear_freeze(self, a=True, b=True):
        if a:
            self.freeze_a = None
        if b:
            self.freeze_b = None
        self._sync_freeze_ui()

    def _sync_freeze_ui(self):
        fa, fb = self.freeze_a, self.freeze_b
        for btn, val in ((getattr(self, "btn_freeze", None), fa), (getattr(self, "btn_freeze_a", None), fa),
                         (getattr(self, "btn_freeze_b", None), fb)):
            if btn is not None:
                btn.blockSignals(True)
                btn.setChecked(val is not None)
                btn.blockSignals(False)
        v = self.viewer
        v.freeze_a = self.seq.frames[fa[0]] if fa is not None and self.seq is not None and fa[0] < len(self.seq) else None
        v.freeze_b = (self.seq_b.frames[fb[0]] if fb is not None and self.seq_b is not None and fb[0] < len(self.seq_b)
                      else None)
        if v.freeze_a is None and v.freeze_b is None:
            v.set_freeze_badge("")
        v.update()

    def _sync_b(self, direction=None):
        if self.seq_b is None:
            return
        if self.freeze_b is not None:
            bi, fd = self.freeze_b
            if self.viewer.frame_b is not fd:
                self.viewer.set_frame_b(fd)
                self.shown_b = bi
            self.viewer.b_missing = ""
            self.viewer.update()
            return
        bi = self.b_idx()
        prob = self._b_problem()
        if bi < 0:
            self.viewer.b_missing = prob
            self.viewer.update()
            return
        self.cache_b.set_playhead(bi, direction)
        fd = self.cache_b.get(bi)
        if fd is not None and fd.error is None and self._full_b_active():
            key = self._full_b_key()
            if self._full_b is not None and self._full_b[0] == key:
                fd = self._full_b[1]                     # Full when paused: B at full resolution too
            elif self._full_b_want != key:
                self._full_timer.start()
        if fd is not None and fd.error:
            prob = prob or f"B: frame {self.seq_b.frames[bi]} unreadable"
        self.viewer.b_missing = prob
        if fd is not None and fd.error is None and (self.shown_b != bi or self.viewer.frame_b is not fd):
            self.viewer.set_frame_b(fd)
            self.shown_b = bi
        self.viewer.update()
        if self.seq_b.is_folder:
            self.viewer.label_b = self._seq_label(self.seq_b)

    def on_loaded_b(self, idx):
        if self.seq_b is None or self.cache_b is None:
            return
        fd = self.cache_b.get(idx)
        hb = self.health_b
        if fd is not None and fd.error and hb is not None and idx not in hb["errors"]:
            hb["errors"].add(idx)
            hb["error_text"][idx] = fd.error
            self._update_banner()
            self.update_timeline()
        if idx == self.b_idx():
            self._sync_b()

    def set_compare(self, mode, show_b=None):
        v = self.viewer
        v.cmp_mode = mode
        if show_b is not None:
            v.show_b = show_b
        if mode != "off":
            self.settings.setValue("cmp_mode", mode)
        if v.fit_mode and not v.pano:
            v.fit()                        # side by side needs twice the width
        self._update_cmp_button()
        v.update()

    def set_b_colour(self, val):
        self.settings.setValue("b_colour", val)
        self._apply_b_colour()
        self._sync_b_toolbar()

    def _apply_b_colour(self):
        """B's own view transform / OCIO input space (A|B compare)."""
        v = self.viewer
        val = str(self.settings.value("b_colour", "same"))
        v.mode_b, v.b_colour_tag = None, ""
        if self.seq_b is None or val == "same" or getattr(self, "packing", None) is not None:
            v.set_lut_b(None)
            v.update()
            return
        if val.startswith("ocio:"):
            name = val[5:]
            if self.ocio.available and self.cb_mode.currentIndex() == 4:
                try:
                    lut = self.ocio.bake_lut(name, self.cb_disp.currentText(), self.cb_view.currentText())
                    v.set_lut_b(lut)
                    v.mode_b, v.b_colour_tag = 4, name
                except Exception as ex:
                    self.statusBar().showMessage(f"OCIO error for B: {ex}", 6000)
                    v.set_lut_b(None)
            else:
                v.set_lut_b(None)          # A is not in OCIO: B follows A until OCIO is chosen again
        else:
            k = int(val)
            v.set_lut_b(None)
            v.mode_b, v.b_colour_tag = k, VIEW_MODES[k]
        v.update()

    def toggle_cmp_labels(self):
        v = self.viewer
        v.show_labels = not v.show_labels
        self.settings.setValue("cmp_labels", v.show_labels)
        v.update()
        self._sync_b_toolbar()

    def toggle_ab(self):
        if self.seq_b is None:
            return
        v = self.viewer
        self.set_compare("off", not v.show_b if v.cmp_mode == "off" else True)

    def cycle_compare(self):
        if self.seq_b is None:
            return
        order = ["wipe", "side", "diff"]
        cur = self.viewer.cmp_mode
        self.set_compare(order[(order.index(cur) + 1) % 3] if cur in order else "wipe")

    def _set_diff_gain(self, k):
        self.viewer.diff_gain = k
        self.viewer.update()
        self._sync_b_toolbar()

    def swap_sides(self):
        """Swap where A and B are shown (the timeline stays with A)."""
        import math
        v = self.viewer
        if self.seq_b is None:
            return
        if v.cmp_mode == "wipe":
            a = v.wipe_ang + math.pi
            v.wipe_ang = math.atan2(math.sin(a), math.cos(a))
        elif v.cmp_mode == "side":
            v.side_swap = not v.side_swap
        elif v.cmp_mode == "off":
            v.show_b = not v.show_b
        else:
            self.statusBar().showMessage("Difference |A − B| looks the same both ways.", 3000)
        self._update_cmp_button()
        v.update()

    def swap_ab(self):
        if self.seq_b is None:
            return
        a_path = self.seq.paths[self.cur]
        b_path = self.seq_b.paths[self.b_idx()]
        mode, show_b = self.viewer.cmp_mode, self.viewer.show_b
        self.close_b()
        self.open_path(b_path, browse=False)
        self.open_b(a_path)                 # a still image swapped into A goes straight back to B
        self.set_compare(mode, not show_b if mode == "off" else show_b)

    def close_b(self):
        self._clear_freeze(a=False, b=True)
        if self.cache_b is not None:
            self.cache_b.shutdown()
            self.cache_b = None
        self.seq_b = None
        self.b_index = {}
        self.health_b = None
        self.shown_b = -1
        self._update_banner()
        v = self.viewer
        v.b_missing = ""
        v.set_frame_b(None)
        v.label_b = ""
        v.mode_b, v.b_colour_tag = None, ""
        v.set_lut_b(None)
        v.show_b = False
        v.cmp_mode = "off"
        self._split_ram()
        if v.fit_mode and not v.pano:
            v.fit()
        self._update_cmp_button()

    def _update_cmp_button(self):
        self._sync_b_toolbar()
        self.btn_cmp.setChecked(self.seq_b is not None)
        if self.seq_b is None:
            self.btn_cmp.setText("Compare")
            return
        v = self.viewer
        txt = {"wipe": "Wipe", "side": "Side by side", "diff": "Difference"}.get(
            v.cmp_mode, "showing B" if v.show_b else "showing A")
        self.btn_cmp.setText(f"Compare: {txt}")

    # ---------- compose layers ----------
    def show_layers(self):
        import compose
        compose.show(self)
        self._layers_sync()

    def _compose_on(self):
        """The Compose button is coloured while it changes the picture: layers, the base's colour or the Look."""
        c = getattr(self.seq, "compose", None) if self.seq is not None else None
        return bool((c is not None and c.active and c.has_work()) or self.grade.active())

    def _layers_sync(self):
        self._layer_caches_sync()
        self._sync_layers()
        c = getattr(self.seq, "compose", None) if self.seq is not None else None
        if hasattr(self, "act_layers"):
            self.act_layers.setChecked(self._compose_on())
        d = getattr(self, "_layers_dlg", None)
        if d is not None:
            try:
                if d.isVisible():
                    d.fill()
            except RuntimeError:
                self._layers_dlg = None

    def _layer_caches_sync(self):
        """One cache per layer while the viewer composes on the GPU; gone when the layers go."""
        c = getattr(self.seq, "compose", None) if self.seq is not None else None
        want = {id(ly): ly for ly in c.layers if ly.kind == "file"} if (c is not None and c.gpu and c.active) else {}
        changed = False
        for k in list(self.layer_caches):
            if k not in want:
                self.layer_caches.pop(k).shutdown()
                changed = True
        for k, ly in want.items():
            if k not in self.layer_caches:
                lc = core.FrameCache(lambda idx, k=k: self.bridge.loadedL.emit(k, idx), workers=2,
                                     budget_bytes=1, proxy=self.cache.proxy)
                lc.set_sequence(ly.seq)
                self.layer_caches[k] = lc
                changed = True
        if changed:
            self._split_ram()

    def _sync_layers(self, direction=None):
        """The layers' pictures for this frame to the viewer (it composes them on the GPU)."""
        c = getattr(self.seq, "compose", None) if self.seq is not None else None
        v = self.viewer
        if c is None or not c.gpu or not c.active or not c.has_work():
            if v.comp is not None:
                v.set_compose(None)
            return
        import compose
        use = [ly for ly in c.layers if ly.visible and ly.opacity > 0]
        show_base = True
        if c.base_solo or any(ly.solo for ly in use):
            use = [ly for ly in use if ly.solo]
            show_base = c.base_solo
        items, waiting = [], 0
        c.fps = self.sp_fps.value()
        bfd = self.viewer.frame
        bfw = bfd.full_width if bfd is not None else 1
        bfh = bfd.full_height if bfd is not None else 1
        n_base = len(self.seq)
        for ly in use:
            if ly.kind == "adjust":
                if ly.frame_index(self.cur) is not None:
                    items.append({"key": id(ly), "fd": None, "adjust": dict(ly.adjust),
                                  "opacity": float(ly.opacity) * ly.fade(self.cur, n_base)})
                continue
            if ly.kind != "file":
                if ly.kind == "srt":
                    ly.fps = c.fps
                fd = None
                if ly.frame_index(self.cur) is not None:
                    sc = 1.0 if (self._full_active() or self.cache.proxy <= 1) else 1.0 / self.cache.proxy
                    if bfd is not None and bfd.full_width:
                        sc = bfd.width / bfd.full_width            # the size the base is shown at
                    fd = ly.picture(self.cur, sc)
                if fd is not None:
                    items.append({"key": id(ly), "fd": fd, "blend": ly.blend,
                                  "opacity": float(ly.opacity) * ly.fade(self.cur, n_base), "alpha": "auto",
                                  "size": "center", "linear": False, "scale": float(ly.scale),
                                  "pos": tuple(ly.pos_at(self.cur, n_base, bfw, bfh)),
                                  "ladj": None if compose.colour_of(ly.adjust, ly.adjust_on) is None else dict(ly.adjust)})
                continue
            lc = self.layer_caches.get(id(ly))
            j = ly.frame_index(self.cur)
            fd = None
            if lc is not None and j is not None:
                if lc.proxy != self.cache.proxy:
                    lc.set_proxy(self.cache.proxy)
                lc.set_playhead(j, direction)
                fd = lc.get(j)
                if fd is not None and fd.error:
                    fd = None
                if fd is None:
                    waiting += 1
            fl = self._full_layers.get(id(ly))
            if fd is not None and fl is not None and fl[0] == j and self._full_active():
                fd = fl[1]                                 # Full when paused: the layer at full resolution too
            items.append({"key": id(ly), "fd": fd, "blend": ly.blend,
                          "opacity": float(ly.opacity) * ly.fade(self.cur, len(self.seq)),
                          "alpha": ly.alpha, "size": ly.size, "linear": ly.linear, "scale": float(ly.scale),
                          "pos": tuple(ly.pos_at(self.cur, n_base, bfw, bfh)),
                          "ladj": None if compose.colour_of(ly.adjust, ly.adjust_on) is None else dict(ly.adjust)})
        v.set_compose({"layers": items, "show_base": show_base,
                       "base_linear": compose.is_linear(self.seq.paths[0], self.seq),
                       "base_adjust": None if compose.colour_of(c.base_adjust, c.base_adjust_on) is None
                       else dict(c.base_adjust)})
        if self._full_active() and not waiting:
            want = (self.cur, tuple((id(ly), ly.frame_index(self.cur)) for ly in use if ly.kind == "file"))
            have = all(self._full_layers.get(k_, (None,))[0] == j_ for k_, j_ in want[1] if j_ is not None)
            if not have and self._full_layers_want != want:
                self._full_layers_want = want
                pairs = [(id(ly), ly.seq, ly.frame_index(self.cur)) for ly in use
                         if ly.kind == "file" and ly.frame_index(self.cur) is not None]

                def work(pairs=pairs, want=want):
                    out = {}
                    for k_, sq, j_ in pairs:
                        try:
                            fd_ = core.load_plain(sq, j_, 1, None)
                            if fd_.error is None:
                                out[k_] = (j_, fd_)
                        except Exception:              # noqa: BLE001
                            pass
                    self.bridge.fullLayers.emit((want, out))
                import threading
                threading.Thread(target=work, daemon=True).start()
        if waiting and not self.playing:
            v.set_overlay(f"Loading {waiting} layer{'s' if waiting > 1 else ''}…")
        elif v.overlay.isVisible() and v.overlay.text().startswith("Loading") and "layer" in v.overlay.text():
            v.set_overlay("")

    def _on_gl_ready(self):
        """A composition made before the graphics card was ready (a .exrlayers opened at start-up, e.g. by a
        double-click) went to the CPU – slow, the timeline seemed stuck. Now it moves to the graphics card."""
        c = getattr(self.seq, "compose", None) if self.seq is not None else None
        if c is None or c.gpu or getattr(c, "gpu_failed", False) or not self.viewer.gpu_compose_ok():
            return
        c.gpu = True
        self.cache.purge()                                 # it held CPU-composed frames
        self._full = None
        self._full_want = None
        self.shown_index = -1
        self.layers_changed()
        self.goto(self.cur)

    def _on_comp_failed(self, why):
        c = getattr(self.seq, "compose", None) if self.seq is not None else None
        if c is None or not c.gpu:
            return
        c.gpu_failed = True                                # it stays on the CPU (not moved back by glReady)
        c.gpu = False                                      # this composition: on the CPU from now on
        self._layer_caches_sync()                          # the layer caches go (the main cache composes)
        self.layers_changed()
        self.statusBar().showMessage(f"Compose moved to the CPU ({why}) – it works the same, only changes take "
                                     "longer to show", 12000)

    def _on_full_layers(self, res):
        want, out = res
        if want != self._full_layers_want:
            return                                         # the playhead moved on meanwhile
        self._full_layers = out
        self._sync_layers()

    def _on_loaded_layer(self, key, idx):
        c = getattr(self.seq, "compose", None) if self.seq is not None else None
        if c is None:
            return
        for ly in c.layers:
            if id(ly) == key and ly.frame_index(self.cur) == idx:
                self._sync_layers()
                return

    def layers_changed(self):
        """A layer changed. On the GPU: just drawn again (the caches keep their frames); on the CPU: the composed
        frames are made again from the playhead on."""
        if self.seq is None:
            return
        c = getattr(self.seq, "compose", None)
        if hasattr(self, "act_layers"):
            self.act_layers.setChecked(self._compose_on())
        if c is not None and c.gpu:
            self._layer_caches_sync()
            self._sync_layers()
            self._update_title()
            return
        self.cache.purge()
        self._full = None                                   # Full when paused: made again too
        self._full_want = None
        self.shown_index = -1
        self.goto(self.cur)
        self._update_title()

    def open_layers_file(self, path):
        import compose
        try:
            d = compose.read_file(path)
        except Exception as e:                                  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Open layers", f"{os.path.basename(path)}: {e}")
            return
        base = d.get("base")
        if not base or not os.path.exists(base):
            QtWidgets.QMessageBox.warning(self, "Open layers", f"The base is not found:\n{base}")
            return
        self.open_path(base)
        if self.seq is None or self.viewer.model is not None:
            return
        c = compose.Composition(self.seq)
        c.gpu = self.viewer.gpu_compose_ok()
        c.fps = self.sp_fps.value()
        c.base_solo = bool(d.get("base_solo", False))
        import compose as _cmp
        c.base_adjust = dict(_cmp.ADJUST)
        c.base_adjust.update(d.get("base_adjust") or {})
        c.base_adjust_on = bool(d.get("base_adjust_on", True))
        c.active = bool(d.get("active", True))
        missing = []
        for ld in d.get("layers", []):
            try:
                ly = compose.layer_from_dict(ld)
            except Exception:                                   # noqa: BLE001
                missing.append(ld.get("path") or "?")
                continue
            c.layers.append(ly)
        self.seq.compose = c
        self.layers_changed()
        self.show_layers()
        if missing:
            QtWidgets.QMessageBox.warning(self, "Open layers", "Not found (left out):\n" + "\n".join(missing))

    def open_dialog(self):
        if not self.confirm_leave_model("open another file"):     # ask before the file dialog
            return
        start = self.settings.value("last_dir", "")
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open sequence", start,
            f"Images, videos, 3D models and sessions ({IMG_PATTERNS} {VIDEO_PATTERNS} {MODEL_PATTERNS} *.exrv *.exrlayers);;"
            f"Images ({IMG_PATTERNS});;Videos ({VIDEO_PATTERNS});;EXR View sessions (*.exrv);;EXR View layers (*.exrlayers);;"
            f"3D models ({MODEL_PATTERNS});;All (*)")
        if path:
            self._no_leave_ask = True                      # already asked above
            try:
                self.open_path(path)
            finally:
                self._no_leave_ask = False

    # ---------- view crop ----------
    def _add_crop_action(self, tb):
        a = getattr(self, "act_crop", None)
        if a is None:
            a = self.act_crop = QtGui.QAction("Crop", self)
            a.setCheckable(True)
            a.setToolTip("View crop (Shift+C): draw a rectangle on the view – outside it goes dark; drag it, its\n"
                         "sides or corners to change it. Save view, Record, Export (pictures) and Copy (Ctrl+Shift+C)\n"
                         "can keep only that part. The arrow: aspect ratio, copy, clear")
            a.triggered.connect(lambda *_: self.crop_clicked())
            m = self.crop_menu = QtWidgets.QMenu(self)
            m.aboutToShow.connect(self._fill_crop_menu)
            QtCore.QTimer.singleShot(0, self._crop_dim_load)
            a.setMenu(m)
        tb.addAction(a)
        w = tb.widgetForAction(a)
        if isinstance(w, QtWidgets.QToolButton):
            w.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)

    def _fill_crop_menu(self):
        m = self.crop_menu
        m.clear()
        v = self.viewer
        a = m.addAction("Draw / change the crop\tShift+C")
        a.setCheckable(True)
        a.setChecked(bool(getattr(v, "crop_edit", False)))
        a.triggered.connect(lambda: self.crop_edit_toggle())
        a = m.addAction("Show the crop  (click on Crop)")
        a.setCheckable(True)
        a.setEnabled(bool(getattr(v, "crop", None)))
        a.setChecked(bool(getattr(v, "crop", None)) and not getattr(v, "crop_hidden", False))
        a.triggered.connect(lambda on: self.crop_show(bool(on)))
        am = m.addMenu("Aspect ratio")
        cur = getattr(v, "crop_aspect", 0.0) or 0.0
        ov = self.overlays
        cust = float(ov.s.get("custom_w", ov.s["custom_ratio"])) / max(1e-6, float(ov.s.get("custom_h", 1.0)))
        for n, val in [("Free", 0.0)] + list(overlays.ASPECTS) + [(f"Custom: {overlays.custom_label(ov.s)}", cust)]:
            x = am.addAction(n)
            x.setCheckable(True)
            x.setChecked(abs(cur - val) < 1e-4)
            x.triggered.connect(lambda _=False, val=val: self._crop_aspect(val))
        am.addAction("Custom ratio… (as for the overlays)").triggered.connect(
            lambda: (self._custom_aspect(), self._crop_aspect(
                float(ov.s.get("custom_w", 2.0)) / max(1e-6, float(ov.s.get("custom_h", 1.0))))))
        # darkness outside the crop: a slider in the menu
        wa = QtWidgets.QWidgetAction(m)
        box = QtWidgets.QWidget()
        hl = QtWidgets.QHBoxLayout(box)
        hl.setContentsMargins(24, 4, 12, 4)
        hl.addWidget(QtWidgets.QLabel("Darkness outside"))
        sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        sl.setRange(0, 100)
        sl.setFixedWidth(130)
        sl.setValue(int(round(100 * float(getattr(v, "crop_dim", 0.5)))))
        lbv = QtWidgets.QLabel(f"{sl.value()} %")
        lbv.setFixedWidth(40)

        def dim_changed(val):
            v.crop_dim = val / 100.0
            self.settings.setValue("crop_dim", v.crop_dim)
            lbv.setText(f"{val} %")
            v.update()
        sl.valueChanged.connect(dim_changed)
        hl.addWidget(sl)
        hl.addWidget(lbv)
        wa.setDefaultWidget(box)
        m.addAction(wa)
        m.addSeparator()
        has = bool(getattr(v, "crop", None))
        a = m.addAction("Copy the view (the crop) to the clipboard\tCtrl+Shift+C")
        a.triggered.connect(self.copy_view)
        a = m.addAction("Clear the crop")
        a.setEnabled(has)
        a.triggered.connect(self.crop_clear)

    def _crop_aspect(self, val):
        v = self.viewer
        v.crop_aspect = float(val)
        r = v.crop_rect()
        if r is not None and val > 0:                     # the crop takes the ratio around its centre
            sp, (pw, ph) = v._crop_space()
            kx, ky = pw / max(1e-6, sp.width()), ph / max(1e-6, sp.height())
            w, h = r.width() * kx, r.height() * ky
            if w / max(1e-6, h) > val:
                w = h * val
            else:
                h = w / val
            c = r.center()
            v._crop_set_px(c.x() - w / kx / 2, c.y() - h / ky / 2, c.x() + w / kx / 2, c.y() + h / ky / 2)
        v.update()

    def _crop_dim_load(self):
        try:
            self.viewer.crop_dim = float(self.settings.value("crop_dim", 0.5))
        except (TypeError, ValueError):
            self.viewer.crop_dim = 0.5

    def crop_clicked(self):
        """The Crop button: no crop yet – draw one; a crop – show / hide it (Shift+C changes it)."""
        v = self.viewer
        if getattr(v, "crop_edit", False):
            self.crop_edit_toggle(False)
        elif getattr(v, "crop", None):
            self.crop_show(bool(getattr(v, "crop_hidden", False)))
        else:
            self.crop_edit_toggle(True)

    def crop_show(self, on):
        v = self.viewer
        v.crop_hidden = not on
        self._crop_sync()
        v.update()
        self.statusBar().showMessage("Crop shown" if on else "Crop hidden – kept; click Crop to show it again (Save view"
                                     " / Record / Export leave it out while hidden)", 4000)

    def crop_edit_toggle(self, on=None):
        v = self.viewer
        if v.model is None and not self.seq:
            return
        on = (not getattr(v, "crop_edit", False)) if on is None else on
        v.crop_edit = on
        if on:
            v.crop_hidden = False                         # changing it shows it
        if not on:
            v.unsetCursor()
            v._crop_drag = None
        else:
            v.setCursor(QtCore.Qt.CrossCursor)
        self._crop_sync()
        v.update()
        self.statusBar().showMessage("Crop: drag on the view to draw it, drag inside to move it, the sides / corners "
                                     "to resize – Shift+C or Esc when done" if on else
                                     ("Crop kept – Save view, Record, Export and Ctrl+Shift+C can use it; Crop ▸ Clear "
                                      "removes it" if getattr(v, "crop", None) else "Crop off"), 6000)

    def crop_clear(self):
        v = self.viewer
        v.crop = None
        v.crop_edit = False
        v.crop_hidden = False
        v.unsetCursor()
        self._crop_sync()
        v.update()

    def _crop_sync(self):
        a = getattr(self, "act_crop", None)
        if a is not None:
            a.blockSignals(True)
            v = self.viewer
            a.setChecked((bool(getattr(v, "crop", None)) and not getattr(v, "crop_hidden", False)) or
                         bool(getattr(v, "crop_edit", False)))
            a.blockSignals(False)

    def copy_view(self):
        """Ctrl+Shift+C: the view as seen (only the crop, when there is one) to the clipboard."""
        import exporter
        v = self.viewer
        img = None
        try:
            if v.model is not None:
                d = v._dpr()
                img = v.render_model_image(int(v.width() * d), int(v.height() * d),
                                           grid=self.act_grid3d.isChecked(), axes=self.act_axes3d.isChecked())
            elif self.seq:
                img = exporter.current_frame_as_seen(self)
        except Exception as ex:                          # noqa: BLE001
            self.statusBar().showMessage(f"Could not copy the view: {ex}", 5000)
            return
        if img is None:
            return
        use = getattr(v, "crop", None) and not getattr(v, "crop_hidden", False)
        if use:
            img = exporter.crop_qimage(img, v.crop)
        QtWidgets.QApplication.clipboard().setImage(img)
        self.statusBar().showMessage(f"Copied {img.width()} × {img.height()} to the clipboard"
                                     + ("  (the crop)" if use else ""), 4000)

    # ---------- clean view ----------
    def toggle_clean_view(self, on=None):
        """Clean view (Tab): only the picture / 3D view – bars, panels and the status line hidden; every key
        and the mouse keep working. The timeline (or the animation bar) comes up when the mouse is at the
        bottom edge. Tab or Esc brings everything back."""
        st = getattr(self, "clean_state", None)
        on = (st is None) if on is None else on
        if on and st is None:
            if self.viewer.model is None and self.seq is None:
                return
            ws = [w for w in self.findChildren(QtWidgets.QToolBar) if w.isVisible()]
            ws += [w for w in (self.statusBar(), self.outliner, self.uv_panel, self.check_bar, self.banner,
                               getattr(self, "cam_bar", None))
                   if w is not None and w.isVisible()]
            bar = None
            for b in (self.anim_bar, self.transport):
                if b.isVisible():
                    bar = b
            for w in ws:
                w.hide()
            if bar is not None:
                bar.hide()
            self.clean_state = {"widgets": ws, "bar": bar, "bar_shown": False}
            tm = getattr(self, "_clean_timer", None)
            if tm is None:
                tm = self._clean_timer = QtCore.QTimer(self)
                tm.setInterval(80)
                tm.timeout.connect(self._clean_tick)
            tm.start()
            self._clean_hint("CLEAN VIEW  –  Tab or Esc brings the bars back  ·  timeline at the bottom edge")
        elif not on and st is not None:
            self._clean_timer.stop()
            for w in st["widgets"]:
                w.show()
            if st["bar"] is not None:
                st["bar"].show()
            self.clean_state = None
            self._clean_hint("")
        self.viewer.update()

    def _clean_tick(self):
        st = self.clean_state
        bar = st and st["bar"]
        if not bar:
            return
        pos = self.mapFromGlobal(QtGui.QCursor.pos())
        inside = self.rect().contains(pos)
        reach = (bar.height() + 12) if st["bar_shown"] else 28
        want = inside and pos.y() >= self.height() - reach
        if QtWidgets.QApplication.mouseButtons() != QtCore.Qt.NoButton and st["bar_shown"]:
            want = True                                   # scrubbing: keep it while the button is held
        if want != st["bar_shown"]:
            st["bar_shown"] = want
            bar.setVisible(want)

    def _clean_hint(self, text):
        lb = getattr(self, "_clean_lb", None)
        if lb is None:
            lb = self._clean_lb = QtWidgets.QLabel(self.viewer)
            lb.setStyleSheet("background: rgba(20,20,22,210); color: #e8e8e8; padding: 6px 12px; border-radius: 5px;")
            lb.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        if not text:
            lb.hide()
            return
        lb.setText(text)
        lb.adjustSize()
        lb.move(max(0, (self.viewer.width() - lb.width()) // 2), 12)
        lb.show()
        lb.raise_()
        QtCore.QTimer.singleShot(3000, lb.hide)

    def open_path(self, path, browse=True):
        if getattr(self, "clean_state", None):
            self.toggle_clean_view(False)
        if not path or not os.path.exists(path):
            return
        if not path.lower().endswith(self.LOOK_EXT) and not self.confirm_leave_model("open another file"):
            return
        if os.path.isfile(path) and path.lower().endswith(self.SESSION_EXT):
            self.open_session(path)
            return
        if os.path.isfile(path) and path.lower().endswith(".exrlayers"):
            self.open_layers_file(path)
            return
        if os.path.isfile(path) and path.lower().endswith(self.LOOK_EXT):
            self.apply_look_file(path)
            return
        if os.path.isfile(path) and model3d.is_model(path):
            self.open_model(path)
            return
        seq = None
        if os.path.isfile(path) and core.is_video(path):
            try:
                seq = core.find_sequence(path)
            except Exception as ex:
                QtWidgets.QMessageBox.warning(self, APP_NAME, f"Cannot open the video:\n{path}\n\n{ex}")
                return
        elif self.btn_folder.isChecked() and browse:
            seq = core.folder_images(path)
            # a folder that holds just one numbered sequence is that sequence: keep its frame
            # numbers, so missing frames are still found
            sseq = core.find_sequence(path) if seq else None
            if sseq and len(sseq) > 1 and seq and set(sseq.paths) == set(seq.paths):
                seq = sseq
        else:
            seq = core.find_sequence(path)
            # a lone image (no numbered siblings): browse its folder, like Windows Photos
            if seq and len(seq) == 1 and browse:
                fseq = core.folder_images(path)
                if fseq and len(fseq) > 1:
                    seq = fseq
        if not seq or len(seq) == 0:
            QtWidgets.QMessageBox.information(self, APP_NAME, "No images found.")
            return
        self.stop()
        if self.seq is not None:
            self._look_save()                      # keep the look of the sequence we leave
        if self.viewer.model is not None:          # leaving the 3D viewer
            self.model_req += 1
            self.viewer.set_model(None)
            self.anim_bar.set_model(None)
            self._set_model_mode(False)
        self.settings.setValue("last_dir", os.path.dirname(seq.paths[0]))
        self._add_recent(os.path.abspath(path))
        self._clear_freeze(a=True, b=False)
        self.in_idx = self.out_idx = None
        self.cache.set_range(None)
        self.timeline.rng = None
        if hasattr(self, "btn_inout_clear"):
            self.btn_inout_clear.setVisible(False)
            self.btn_in.setText("In")
            self.btn_out.setText("Out")
            for b in (self.btn_in, self.btn_out):
                b.blockSignals(True)
                b.setChecked(False)
                b.blockSignals(False)
            self.btn_in.setStyleSheet("")
            self.btn_out.setStyleSheet("")
        self.seq = seq
        start = 0
        if os.path.isfile(path):
            try:
                start = seq.paths.index(os.path.abspath(path))
            except ValueError:
                start = 0
        self.shown_index = -1
        self.viewer.frame = None
        self.viewer.fit_mode = True
        if seq.is_folder:
            self.layers = []                          # files may differ: no layer list in folder mode
            self.cb_layer.blockSignals(True)
            self.cb_layer.clear()
            self.cb_layer.setEnabled(False)
            self.cb_layer.blockSignals(False)
            self.cache.set_layer(None)
        else:
            self._setup_layers(seq.paths[start])
        self.opened_path = os.path.abspath(path)
        self._setup_audio(seq)
        self.session_path = ""
        if seq.video is not None and seq.video.fps > 0:
            self.sp_fps.setValue(round(seq.video.fps, 3))      # play a video at its own speed
        elif self.sp_fps.value() != self.default_fps():
            self.sp_fps.setValue(self.default_fps())          # image sequences: the default frame rate
        self._check_health(seq)
        self.cache.set_sequence(seq)
        self.sp_frame.blockSignals(True)
        self.sp_frame.setRange(seq.frames[0], seq.frames[-1])
        self.sp_frame.blockSignals(False)
        self.cur = start
        self.viewer.label_a = self._seq_label(seq)
        self._update_title()
        self._look_open(seq)
        self._markers_load()
        self.pixel_marks_changed()                        # marks belong to the sequence they were found in
        self.goto(start)
        self._update_sessions_button()
        self.open_state = None
        QtCore.QTimer.singleShot(400, lambda s=seq: self._remember_open_state(s))
        self._layers_sync()
        n = len(self._seq_sessions)
        if n:
            self.statusBar().showMessage(
                f"This sequence has {n} saved session{'s' if n > 1 else ''} – open one with 'Sessions ({n})' "
                "at the bottom right (or Open… ▾ → Sessions of this sequence).", 10000)

    # ---------- stepped playback ----------
    def held_index(self, i, first=0):
        """The frame shown at index i with stepped playback on (counted from index first)."""
        v = int(self.cb_step.currentData() or 0) if hasattr(self, "cb_step") else 0
        if not v or self.seq is None:
            return i
        k = i - first
        if v > 0:
            k = (k // v) * v
        else:
            fps = float(self.sp_fps.value() or 30.0)
            k = int(round(np.floor(k * (-v) / fps + 1e-6) * fps / (-v)))
        return max(0, min(len(self.seq) - 1, first + k))

    def _seq_step_changed(self, *_):
        on = bool(self.cb_step.currentData())
        self.settings.setValue("seq_step", int(self.cb_step.currentData() or 0))
        self.cb_step.setStyleSheet("QComboBox { color: #ffffff; background: #c46f12; border: 1px solid #f0a040; }"
                                   if on else "")
        self.shown_index = -1
        self.show_current()

    # ---------- navigation ----------
    def goto(self, i, direction=None):
        if not self.seq:
            return
        n = len(self.seq)
        i = max(0, min(n - 1, i))
        if self.audio.playing():
            self.audio.stop()                 # a jump while playing: the sound restarts from here
        self._audio_done = False
        self.cur = i
        self.cache.set_playhead(i, direction or (self.playing or 1))
        self._sync_b(direction or (self.playing or 1))
        self.show_current()

    def step(self, d):
        if self._anim_on():
            self.anim_bar.step(d)                      # ← / →: one frame of the animation
            return
        if not self.seq:
            return
        self.stop()
        n = len(self.seq)
        i = self.cur + d
        if self.cb_loop.currentIndex() == 0:
            i %= n
        self.goto(i, d)

    def on_scrub(self, i):
        self.goto(i)

    def _enter_key(self):
        """Enter: a number box being typed in takes it (the frame box jumps at once); else 3D measure finishes."""
        fw = QtWidgets.QApplication.focusWidget()
        if isinstance(fw, QtWidgets.QAbstractSpinBox):
            fw.interpretText()                            # the value is set → valueChanged → e.g. goto
            fw.selectAll()
            return
        if isinstance(fw, QtWidgets.QLineEdit):
            fw.returnPressed.emit()
            fw.editingFinished.emit()
            return
        if self.viewer.model is not None:
            self.measure_finish()

    def on_frame_spin(self, frame):
        if not self.seq:
            return
        i = bisect.bisect_left(self.seq.frames, frame)
        i = min(i, len(self.seq) - 1)
        if i != self.cur:
            self.goto(i)

    def show_current(self):
        if self.seq is None:
            return
        if self.freeze_a is not None:
            fi, ffd = self.freeze_a
            if self.viewer.frame is not ffd:
                self.viewer.set_frame(ffd)
                self.shown_index = fi
            self.viewer.set_overlay("")
            self.sp_frame.blockSignals(True)
            self.sp_frame.setValue(self.seq.frames[self.cur])
            self.sp_frame.blockSignals(False)
            self.update_timeline()
            return
        fd = self.cache.get(self.held_index(self.cur))     # stepped playback: the held frame
        if fd is not None and fd.error is None and self._full_active():
            key = self._full_key()
            if self._full is not None and self._full[0] == key:
                fd = self._full[1]                       # Full when paused: the full-resolution frame
            elif self._full_want != key:
                self._full_timer.start()
        if fd is not None and fd.error is None:
            if self.shown_index != self.cur or self.viewer.frame is not fd:
                self.viewer.set_frame(fd)
                self.shown_index = self.cur
            self.viewer.set_overlay("")
            if self.layer_caches or self.viewer.comp is not None:
                self._sync_layers(self.playing or None)
        elif fd is not None and fd.error:
            self.viewer.set_overlay(f"Error in frame {self.seq.frames[self.cur]}: {fd.error}")
        else:
            self.viewer.set_overlay(f"Loading frame {self.seq.frames[self.cur]}…")
        self.sp_frame.blockSignals(True)
        self.sp_frame.setValue(self.seq.frames[self.cur])
        self.sp_frame.blockSignals(False)
        if self.seq.is_folder:
            self._update_title()
        self.update_timeline()

    def _update_title(self):
        seq = self.seq
        if not seq:
            return
        if 0 <= self.cur < len(seq):
            self._auto_packing(seq.paths[self.cur])
        folder = os.path.dirname(seq.paths[0])
        if seq.is_folder:
            name = os.path.basename(seq.paths[self.cur]) if 0 <= self.cur < len(seq) else ""
            self.setWindowTitle(f"{name}  [{self.cur + 1} / {len(seq)}]  —  {folder}  —  {APP_NAME} {VERSION}")
        else:
            c = getattr(seq, "compose", None)
            lay = f"  + {len(c.layers)} layer{'s' if len(c.layers) > 1 else ''}" if c and c.active and c.layers else ""
            self.setWindowTitle(f"{seq.label}{lay}  [{len(seq)} frames]  —  {folder}  —  {APP_NAME} {VERSION}")

    def on_folder_mode(self, on):
        self.settings.setValue("folder_mode", bool(on))
        if self.seq and 0 <= self.cur < len(self.seq):
            self.open_path(self.seq.paths[self.cur])     # reopen the current file in the other mode

    def on_loaded(self, idx):
        if self.seq is None:
            return                         # a frame arrived after switching to a 3D model
        fd = self.cache.get(idx)
        if fd is not None and fd.error and idx not in self.health["errors"]:
            self.health["errors"].add(idx)
            self.health["error_text"][idx] = fd.error
            self._update_banner()
        if idx == self.cur:
            self.show_current()

    # ---------- playback ----------
    def _update_timer(self):
        self.settings.setValue("fps", self.sp_fps.value())
        self._look_changed()
        self.audio.stop()
        self._update_sound_button()
        if self.playing:
            self.play_timer.start(max(1, int(round(1000.0 / self.sp_fps.value()))))

    # ---------- per-sequence look (remembered automatically) ----------
    LOOK_MAX = 300

    def _look_key(self, seq=None):
        seq = seq or self.seq
        if seq is None or seq.is_folder:
            return ""
        return self._recent_key(seq.paths[0])

    def _look_capture(self):
        d = {"grade": self.grade.to_json(), "exp": self.sl_exp.value(), "gamma": self.sp_gamma.value(),
             "mode": self.cb_mode.currentIndex(), "fps": self.sp_fps.value()}
        if self.ocio.available and self.cb_mode.currentIndex() == 4:
            d.update(ocio_in=self.cb_in.currentText(), ocio_disp=self.cb_disp.currentText(),
                     ocio_view=self.cb_view.currentText())
        return d

    def _look_apply(self, d):
        self._look_restoring = True
        try:
            if "mode" in d and 0 <= int(d["mode"]) < self.cb_mode.count():
                if int(d["mode"]) != 4 or self.ocio.available:
                    self.cb_mode.setCurrentIndex(int(d["mode"]))
            if d.get("ocio_in") and self.ocio.available:
                for cb, k in ((self.cb_in, "ocio_in"), (self.cb_disp, "ocio_disp"), (self.cb_view, "ocio_view")):
                    i = cb.findText(d.get(k, ""))
                    if i >= 0:
                        cb.setCurrentIndex(i)
            self.sl_exp.setValue(int(d.get("exp", 0)))
            self.sp_gamma.setValue(float(d.get("gamma", 1.0)))
            if "fps" in d and self.seq is not None and self.seq.video is None:
                self.sp_fps.setValue(float(d["fps"]))
            self.grade.from_json(d.get("grade", ""))
            if getattr(self, "_grade_panel", None):
                self._grade_panel.load()
            self.grade_changed()
            self.apply_view_settings()
        finally:
            self._look_restoring = False

    def _look_neutral(self):
        """A sequence seen for the first time: no grade, exposure 0, gamma 1 (view kept)."""
        self._look_restoring = True
        try:
            self.sl_exp.setValue(0)
            self.sp_gamma.setValue(1.0)
            apply_b = self.grade.apply_b
            self.grade.reset()
            self.grade.on = True
            self.grade.apply_b = apply_b
            if getattr(self, "_grade_panel", None):
                self._grade_panel.load()
            self.grade_changed()
        finally:
            self._look_restoring = False

    def _look_map(self):
        import json
        try:
            return json.loads(self.settings.value("look_map", "{}") or "{}")
        except Exception:
            return {}

    def _look_save(self):
        """Store the current look for the current sequence (only once it differs from how it opened)."""
        key = self._look_key()
        if not key or getattr(self, "_look_restoring", False):
            return
        cur = self._look_capture()
        m = self._look_map()
        if key not in m and cur == getattr(self, "_look_base", None):
            return
        m.pop(key, None)
        m[key] = cur                              # newest last
        if len(m) > self.LOOK_MAX:
            for k in list(m)[:len(m) - self.LOOK_MAX]:
                m.pop(k, None)
        import json
        self.settings.setValue("look_map", json.dumps(m))

    def _look_changed(self):
        if getattr(self, "_look_restoring", False) or not hasattr(self, "_look_timer"):
            return
        self._look_timer.start(800)

    def _look_open(self, seq):
        """After a sequence opened: bring back its look, or start neutral."""
        d = self._look_map().get(self._look_key(seq)) if not seq.is_folder else None
        if d:
            self._look_apply(d)
        else:
            self._look_neutral()
        self._look_base = self._look_capture()

    # ---------- changes since the sequence was opened (shown in the info popup) ----------
    def _state_now(self):
        d = self._session_state(lambda p: {"path": os.path.abspath(p)})
        d["volume"] = int(round(self.audio.volume * 100))
        return d

    def _remember_open_state(self, seq):
        if seq is not self.seq or self.viewer.model is not None:
            return
        try:
            self.open_state = self._state_now()
        except Exception:                                 # noqa: BLE001
            self.open_state = None
        import copy
        self._open_shapes = copy.deepcopy(getattr(self, "shapes", []))
        self._open_notes = copy.deepcopy(getattr(self, "notes", []))

    def _shape_notes_changes(self):
        """Drawn shapes and notes changed since opening: short lines."""
        out = []
        kinds = {"rect": "rectangle", "ellipse": "ellipse", "arrow": "arrow", "text": "text"}
        was = {s["id"]: s for s in getattr(self, "_open_shapes", []) or []}
        now = {s["id"]: s for s in getattr(self, "shapes", []) or []}

        def name(s):
            k = kinds.get(s.get("type"), "shape")
            return k + (f" “{s['text']}”" if (s.get("text") or "").strip() else "")

        def where(s):
            if s.get("range"):
                return f"frames {s['range'][0]}–{s['range'][1]}"
            return "all frames" if s.get("frame") is None else f"frame {s.get('frame')}"
        for sid, s in now.items():
            if sid not in was:
                out.append(f"Shape drawn: {name(s)} on {where(s)}")
                continue
            o = s, was[sid]
            a, b = o[1], o[0]
            what = []
            ga = (a["x0"], a["y0"], a["x1"], a["y1"])
            gb = (b["x0"], b["y0"], b["x1"], b["y1"])
            if ga != gb:
                same_size = abs((ga[2] - ga[0]) - (gb[2] - gb[0])) < 0.5 and abs((ga[3] - ga[1]) - (gb[3] - gb[1])) < 0.5
                if same_size:
                    what.append(f"moved by {gb[0] - ga[0]:+.0f}, {gb[1] - ga[1]:+.0f} px")
                elif b.get("type") == "arrow":
                    what.append("ends moved")
                else:
                    what.append(f"resized {abs(ga[2] - ga[0]):.0f}×{abs(ga[3] - ga[1]):.0f} → "
                                f"{abs(gb[2] - gb[0]):.0f}×{abs(gb[3] - gb[1]):.0f} px")
            if (a.get("text") or "") != (b.get("text") or ""):
                what.append(f"text “{a.get('text') or ''}” → “{b.get('text') or ''}”")
            if where(a) != where(b):
                what.append(f"shown on {where(a)} → {where(b)}")
            look = [k for k in ("stroke", "stroke_alpha", "width", "outline", "fill", "fill_on", "fill_alpha", "text_size", "heads")
                    if a.get(k) != b.get(k)]
            if look:
                what.append("look changed (" + ", ".join(k.replace("_", " ") for k in look) + ")")
            if what:
                out.append(f"Shape {name(b)}: " + "; ".join(what))
        for sid, s in was.items():
            if sid not in now:
                out.append(f"Shape deleted: {name(s)} on {where(s)}")
        nw = [(n["frame"], n["text"], n.get("done", False), n.get("author", "")) for n in getattr(self, "_open_notes", []) or []]
        nn = [(n["frame"], n["text"], n.get("done", False), n.get("author", "")) for n in getattr(self, "notes", []) or []]
        if nw != nn:
            tw, tn = {(f, t_) for f, t_, _d, _a in nw}, {(f, t_) for f, t_, _d, _a in nn}
            for f, t_ in sorted(tn - tw):
                out.append(f"Note added on frame {f}: {t_[:40]}")
            for f, t_ in sorted(tw - tn):
                out.append(f"Note removed / edited on frame {f}: {t_[:40]}")
            dw = {(f, t_): d for f, t_, d, _a in nw}
            for f, t_, d, _a in nn:
                if (f, t_) in dw and dw[(f, t_)] != d:
                    out.append(f"Note on frame {f} marked " + ("done" if d else "open again"))
        return out

    def changes_since_open(self):
        """What was changed since the sequence was opened: a list of short lines (empty = nothing)."""
        was = getattr(self, "open_state", None)
        if was is None or self.seq is None or self.viewer.model is not None:
            return None
        import json
        now = self._state_now()
        out = []

        def num(v):
            return f"{v:g}" if isinstance(v, (int, float)) else str(v)

        def ch(label, a, b, fmt=num):
            if a != b:
                out.append(f"{label}: {fmt(a)} → {fmt(b)}")
        if was.get("layer") != now.get("layer"):
            ch("Layer", was.get("layer") or "default", now.get("layer") or "default", str)
        lw, ln = was["look"], now["look"]
        ch("Exposure", round(lw.get("exp", 0) / 10.0, 2), round(ln.get("exp", 0) / 10.0, 2),
           lambda v: f"{v:+g} EV")
        ch("Gamma", lw.get("gamma"), ln.get("gamma"))
        mode = lambda i: VIEW_MODES[i] if isinstance(i, int) and 0 <= i < len(VIEW_MODES) else str(i)
        ch("View", lw.get("mode"), ln.get("mode"), mode)
        for k, nm in (("ocio_in", "OCIO input"), ("ocio_disp", "OCIO display"), ("ocio_view", "OCIO view")):
            if lw.get(k) and ln.get(k):
                ch(nm, lw.get(k), ln.get(k), str)
        ch("Frame rate", lw.get("fps"), ln.get("fps"), lambda v: f"{v:g} fps")
        try:
            gw, gn = json.loads(lw.get("grade") or "{}"), json.loads(ln.get("grade") or "{}")
        except ValueError:
            gw, gn = {}, {}
        moved = [k for k in gradelib.Grade.FIELDS
                 if abs(float(gw.get(k, gradelib.Grade.DEFAULT[k])) - float(gn.get(k, gradelib.Grade.DEFAULT[k]))) > 1e-6]
        for k in moved:
            out.append(f"Colour adjust {k}: {float(gw.get(k, gradelib.Grade.DEFAULT[k])):g} → "
                       f"{float(gn.get(k, gradelib.Grade.DEFAULT[k])):g}")
        if bool(gw.get("on", True)) != bool(gn.get("on", True)):
            out.append("Colour adjust " + ("turned on" if gn.get("on", True) else "turned off"))
        for k, nm in (("cdl_in", "CDL"), ("cube_in", "LUT (.cube)")):
            if (gw.get(k) is None) != (gn.get(k) is None) or (k == "cube_in" and gw.get(k) != gn.get(k)):
                out.append(f"{nm} " + ("taken off" if gn.get(k) is None else
                                       "loaded" + (f": {os.path.basename(gn[k])}" if k == "cube_in" else "")))
        vw, vn = was["view"], now["view"]
        chans = {0: "RGB", 1: "R", 2: "G", 3: "B", 4: "Alpha", 5: "Luminance"}
        ch("Channel", vw.get("chan"), vn.get("chan"), lambda v: chans.get(v, str(v)))
        if vw.get("checker") != vn.get("checker"):
            out.append("Alpha checker " + ("on" if vn.get("checker") else "off"))
        ch("Eye", vw.get("eye"), vn.get("eye"), lambda i: EYES[i][0] if isinstance(i, int) and i < len(EYES) else str(i))
        if vw.get("pano") != vn.get("pano"):
            out.append("360 view " + ("on" if vn.get("pano") else "off"))
        ch("Proxy", vw.get("proxy"), vn.get("proxy"), lambda i: ["Full", "1/2", "1/4", "1/8"][i]
           if isinstance(i, int) and 0 <= i < 4 else str(i))
        ch("Playback", vw.get("loop"), vn.get("loop"), lambda i: ["Loop", "Ping-Pong", "Once"][i]
           if isinstance(i, int) and 0 <= i < 3 else str(i))
        if vw.get("in_out") != vn.get("in_out"):
            io = vn.get("in_out")
            if io:
                cut = len(self.seq) - sum(1 for f in self.seq.frames if io[0] <= f <= io[1])
                out.append(f"In / Out: {io[0]} – {io[1]}  ({cut} frame(s) left out)")
            else:
                out.append("In / Out cleared (the whole sequence)")
        sw, sn = was.get("sound"), now.get("sound")
        if (sw or {}).get("path") != (sn or {}).get("path"):
            out.append("Sound file " + (f"attached: {os.path.basename(sn['path'])}" if sn else "removed"))
        elif sw and sn and sw.get("frame0") != sn.get("frame0"):
            out.append(f"Sound offset: frame {sw.get('frame0')} → {sn.get('frame0')}")
        if was.get("sound_on") != now.get("sound_on"):
            out.append("Sound " + ("on" if now.get("sound_on") else "muted"))
        ch("Volume", was.get("volume"), now.get("volume"), lambda v: f"{v} %")
        out += self._shape_notes_changes()
        mw, mn = len(was.get("markers", [])), len(now.get("markers", []))
        if was.get("markers") != now.get("markers"):
            out.append(f"Markers: {mw} → {mn}" if mw != mn else f"Markers edited ({mn})")
        ow, on_ = was.get("overlays", {}), now.get("overlays", {})
        names = {"on": "Overlays", "center": "Centre mark", "grid": "Grid", "thirds": "Thirds", "golden": "Golden ratio",
                 "diagonals": "Diagonals", "safe": "Safe areas", "aspect": "Aspect mask", "rulers": "Rulers",
                 "guides_on": "Guides shown", "guides_locked": "Guides locked"}
        for k, nm in names.items():
            if bool(ow.get(k)) != bool(on_.get(k)):
                out.append(f"{nm} " + ("on" if on_.get(k) else "off"))
        other = [k for k in set(ow) | set(on_) if k not in names and ow.get(k) != on_.get(k)]
        if other:
            out.append("Overlay settings: " + ", ".join(sorted(k.replace("_", " ") for k in other)))
        gw_, gn_ = was.get("guides", []), now.get("guides", [])
        if gw_ != gn_:
            out.append(f"Guides: {len(gw_)} → {len(gn_)}" if len(gw_) != len(gn_) else f"Guides moved ({len(gn_)})")
        if was.get("ruler_origin") != now.get("ruler_origin"):
            out.append("Ruler 0 point " + ("moved" if now.get("ruler_origin") else "reset"))
        if was.get("freeze") != now.get("freeze"):
            fz = now.get("freeze") or {}
            out.append("Frozen frame: " + (", ".join(f"{k.upper()} {v}" for k, v in fz.items()) if fz else "none"))
        bw, bn = was.get("b"), now.get("b")
        if (bw or {}).get("path") != (bn or {}).get("path"):
            out.append("B " + (f"opened: {os.path.basename(bn['path'])}" if bn else "closed"))
        cw, cn = was.get("compare") or {}, now.get("compare") or {}
        if bn and cw and cn:
            ch("Compare", cw.get("mode"), cn.get("mode"), str)
            if cw.get("diff_gain") != cn.get("diff_gain"):
                ch("Difference strength", cw.get("diff_gain"), cn.get("diff_gain"))
            if (cw.get("wipe"), cw.get("wipe_y"), cw.get("wipe_ang")) != (cn.get("wipe"), cn.get("wipe_y"),
                                                                          cn.get("wipe_ang")):
                out.append("Wipe line moved")
            if cw.get("show_b") != cn.get("show_b"):
                out.append("Showing " + ("B" if cn.get("show_b") else "A"))
            if cw.get("b_colour") != cn.get("b_colour"):
                ch("B colour", cw.get("b_colour"), cn.get("b_colour"), str)
            if cw.get("labels") != cn.get("labels"):
                out.append("A / B labels " + ("on" if cn.get("labels") else "off"))
        elif bn and cn and not bw:
            out.append(f"Compare: {cn.get('mode')}")
        return out

    # ---------- session files (.exrv) ----------
    SESSION_EXT = ".exrv"
    LOOK_EXT = ".exrlook"

    def save_session(self):
        model = self.viewer.model
        if not self.seq and model is None:
            QtWidgets.QMessageBox.information(self, APP_NAME, "Open a sequence or a 3D model first.")
            return
        if model is not None:                             # 3D: a scene keeps all a session did, and more
            self.save_scene(ask=True)
            return
        if model is not None:
            start = getattr(self, "session_path", "") or os.path.splitext(model.path)[0] + self.SESSION_EXT
        else:
            start = getattr(self, "session_path", "") or os.path.join(
                os.path.dirname(self.seq.paths[0]),
                os.path.splitext(self.seq.label.replace("#", "").rstrip("._- "))[0] + self.SESSION_EXT)
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save session", start, f"EXR View session (*{self.SESSION_EXT})")
        if not p:
            return
        if not p.lower().endswith(self.SESSION_EXT):
            p += self.SESSION_EXT
        import json
        v = self.viewer
        base = os.path.dirname(os.path.abspath(p))

        def ref(path):
            path = os.path.abspath(path)
            try:
                rel = os.path.relpath(path, base)
            except ValueError:                    # another drive
                rel = None
            return {"path": path, "rel": rel}
        if model is not None:
            r = v.r3d
            d = {"app": APP_NAME, "version": VERSION, "kind": "model",
                 "model": ref(model.path),
                 "camera": {"yaw": float(r.yaw), "pitch": float(r.pitch), "dist": float(r.dist),
                            "target": [float(x) for x in r.target], "z_up": bool(r.z_up)},
                 "display": {"mode": self.cb_disp3d.currentIndex(), "map": self.cb_map3d.currentText(),
                             "picture": (self.viewer.r3d.map_name[len(view3d.PICTURE_PREFIX):]
                                         if self.viewer.r3d.map_name.startswith(view3d.PICTURE_PREFIX) else ""),
                             "textures": self.act_tex3d.isChecked(), "grid": self.act_grid3d.isChecked(),
                             "axes": self.act_axes3d.isChecked(), "units": self.cb_units3d.currentText(),
                             "lines": self.settings.value("line_col3d", "#d9dee8"),
                             "shaded_wire": self.settings.value("swire_col3d", "#141417"),
                             "hidden": self.objects_panel.hidden_names()}}
            return self._write_session(p, d)
        d = self._session_state(ref)
        d["a"] = dict(ref(self.seq.paths[self.cur]), frame=self.seq.frames[self.cur],
                      folder=bool(self.seq.is_folder), layer=(self.cache.layer.name if self.cache.layer else None))
        self._write_session(p, d)

    def _source_size(self, seq, i=None):
        """Full width and height of the image(s) of a sequence (from the file header)."""
        if seq is None:
            return (0, 0)
        if seq.video is not None:
            return (seq.video.width, seq.video.height)
        if self.viewer.frame is not None and seq is self.seq and i is None:
            return (self.viewer.frame.full_width, self.viewer.frame.full_height)
        try:
            info = core.file_info(seq.paths[self.cur if i is None and seq is self.seq else (i or 0)])
            return (int(info.get("width", 0)), int(info.get("height", 0)))
        except Exception:
            return (0, 0)

    def _session_state(self, ref):
        """Everything about the current view except the A files: look, view, In / Out, markers, sound,
        overlays, guides, freeze and B. Used by session files, look files and Replace A."""
        v = self.viewer
        d = {"app": APP_NAME, "version": VERSION, "kind": "session",
             "layer": (self.cache.layer.name if self.cache.layer else None),
             "frame": self.seq.frames[self.cur],
             "frames": [self.seq.frames[0], self.seq.frames[-1]],
             "size": list(self._source_size(self.seq)),
             "look": self._look_capture(),
             "view": {"chan": v.chan, "checker": self.act_checker.isChecked(), "eye": self.cb_eye.currentIndex(),
                      "pano": self.act_pano.isChecked(), "proxy": self.cb_proxy.currentIndex(),
                      "loop": self.cb_loop.currentIndex(),
                      "in_out": ([self.seq.frames[self.play_range()[0]], self.seq.frames[self.play_range()[1]]]
                                 if self.play_range() else None)}}
        if self.track is not None and not self.track.from_video:
            d["sound"] = dict(ref(self.track.path), frame0=self.track.frame0)
        d["sound_on"] = self.sound_on
        d["markers"] = [dict(m) for m in self.markers]
        d["marker_show"] = dict(self.timeline.marker_show)
        d["overlays"] = dict(self.overlays.s)
        d["guides"] = [list(g) for g in self.overlays.guides]
        if self.overlays.origin is not None:
            d["ruler_origin"] = list(self.overlays.origin)
        fz = {}
        if self.freeze_a is not None and self.freeze_a[0] < len(self.seq):
            fz["a"] = self.seq.frames[self.freeze_a[0]]
        if self.freeze_b is not None and self.seq_b is not None and self.freeze_b[0] < len(self.seq_b):
            fz["b"] = self.seq_b.frames[self.freeze_b[0]]
        if fz:
            d["freeze"] = fz
        if self.seq_b is not None:
            if getattr(self, "b_still", False) and getattr(self, "b_pick", None):
                d["b"] = dict(ref(self.b_pick), still=True)
            else:
                d["b"] = dict(ref(self.seq_b.paths[0]))
            d["compare"] = {"mode": v.cmp_mode, "show_b": v.show_b, "wipe": v.wipe, "wipe_y": v.wipe_y,
                            "wipe_ang": v.wipe_ang, "side_swap": v.side_swap, "diff_gain": v.diff_gain,
                            "labels": v.show_labels, "b_colour": str(self.settings.value("b_colour", "same"))}
        return d

    def _write_session(self, p, d):
        import json
        try:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=2)
        except OSError as ex:
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"Could not save the session:\n{ex}")
            return
        self.session_path = p
        self._add_recent(p)
        if self.seq is not None:
            self._update_sessions_button()
        self.statusBar().showMessage(f"Session saved: {os.path.basename(p)}", 5000)

    def open_session_dialog(self):
        if not self.confirm_leave_model("open another file"):
            return
        start = self.settings.value("last_dir", "")
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open session", start, f"EXR View session (*{self.SESSION_EXT})")
        if p:
            self.open_session(p)

    def open_session(self, p):
        import json
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
        except Exception as ex:
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"Could not read the session:\n{ex}")
            return
        base = os.path.dirname(os.path.abspath(p))
        missing = []

        def find(r):
            if not r:
                return None
            if r.get("path") and os.path.exists(r["path"]):
                return r["path"]
            if r.get("rel"):
                q = os.path.normpath(os.path.join(base, r["rel"]))
                if os.path.exists(q):
                    return q
            missing.append(r.get("path") or r.get("rel"))
            return None
        if d.get("kind") == "model" or "model" in d:
            mp = find(d.get("model"))
            if not mp:
                QtWidgets.QMessageBox.warning(self, APP_NAME, "The 3D model of this session was not found:\n"
                                              + "\n".join(str(m) for m in missing))
                return
            self._pending_model_session = (os.path.abspath(mp), d, p)
            self.open_model(mp)
            return
        a = find(d.get("a"))
        if not a:
            QtWidgets.QMessageBox.warning(self, APP_NAME, "The sequence of this session was not found:\n"
                                          + "\n".join(str(m) for m in missing))
            return
        self.close_b()
        folder = bool(d["a"].get("folder"))
        self.btn_folder.blockSignals(True)
        self.btn_folder.setChecked(folder)
        self.btn_folder.blockSignals(False)
        self.open_path(a, browse=folder)
        if not self.seq:
            return
        self._apply_state(d, find)
        self.session_path = p
        self._add_recent(p)
        self._update_sessions_button()
        msg = f"Session opened: {os.path.basename(p)}"
        if missing:
            msg += "   ·   not found: " + ", ".join(os.path.basename(str(m)) for m in missing)
        self.statusBar().showMessage(msg, 8000)

    # ---------- sessions saved for the open sequence ----------
    def sessions_for(self, seq):
        """[(session path, modified time)] of .exrv files next to the sequence (and one folder up)
        whose A is a file of this sequence – newest first."""
        if seq is None or seq.video is None and not seq.paths:
            return []
        norm = lambda q: os.path.normcase(os.path.abspath(q))
        own = {norm(q) for q in seq.paths}
        folder = os.path.dirname(os.path.abspath(seq.paths[0]))
        found = []
        for d in (folder, os.path.dirname(folder)):
            try:
                names = [n for n in os.listdir(d) if n.lower().endswith(self.SESSION_EXT)]
            except OSError:
                continue
            for n in names:
                sp = os.path.join(d, n)
                try:
                    if os.path.getsize(sp) > 2_000_000:
                        continue
                    with open(sp, "r", encoding="utf-8") as f:
                        s = json.load(f)
                    a = s.get("a") or {}
                    cands = [a.get("path")]
                    if a.get("rel"):
                        cands.append(os.path.join(d, a["rel"]))
                    if any(c and norm(c) in own for c in cands):
                        found.append((sp, os.path.getmtime(sp)))
                except Exception:
                    continue
        found.sort(key=lambda x: -x[1])
        return found

    def _update_sessions_button(self):
        self._seq_sessions = self.sessions_for(self.seq) if self.seq is not None and not self.seq.is_folder else []
        n = len(self._seq_sessions)
        if n:
            self.btn_sessions.setText(f"Sessions ({n}) ▾")
            self.btn_sessions.show()
        else:
            self.btn_sessions.hide()

    def _fill_sessions_menu(self, m):
        m.clear()
        items = self.sessions_for(self.seq) if self.seq is not None and not self.seq.is_folder else []
        if not items:
            a = m.addAction("No session files for this sequence")
            a.setEnabled(False)
            return
        cur = os.path.normcase(os.path.abspath(self.session_path)) if self.session_path else ""
        for sp, mt in items:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(mt))
            a = m.addAction(f"{os.path.basename(sp)}    {when}")
            a.setToolTip(sp)
            if os.path.normcase(os.path.abspath(sp)) == cur:
                a.setCheckable(True)
                a.setChecked(True)
            a.triggered.connect(lambda _=False, sp=sp: self.open_session(sp))

    # ---------- carrying the look to other files ----------
    def _abs_ref(self, path):
        return {"path": os.path.abspath(path), "rel": None}

    def _state_finder(self, base, missing):
        def find(r):
            if not r:
                return None
            if r.get("path") and os.path.exists(r["path"]):
                return r["path"]
            if r.get("rel") and base:
                q = os.path.normpath(os.path.join(base, r["rel"]))
                if os.path.exists(q):
                    return q
            missing.append(r.get("path") or r.get("rel"))
            return None
        return find

    def _report_carry(self, what, notes, missing):
        msg = what
        if notes:
            msg += "   ·   " + "; ".join(notes)
        if missing:
            msg += "   ·   not found: " + ", ".join(os.path.basename(str(m)) for m in missing)
        self.statusBar().showMessage(msg, 12000)

    def replace_a_dialog(self):
        if self.seq is None:
            QtWidgets.QMessageBox.information(self, APP_NAME, "Open a sequence first – Replace A keeps its look "
                                              "and puts other files in its place.")
            return
        start = os.path.dirname(self.seq.paths[0])
        p, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Replace A with (keeps the look, overlays, guides, In / Out, markers …)", start,
            f"Images and videos ({IMG_PATTERNS} {VIDEO_PATTERNS});;All (*)")
        if p:
            self.replace_a(p)

    def replace_a(self, path):
        """Put other files in place of A and keep everything else as it is."""
        if self.seq is None:
            self.open_path(path)
            return
        state = self._session_state(self._abs_ref)
        old_label = self.seq.label
        self.open_path(path)
        if self.seq is None:
            return
        missing = []
        notes = self._apply_state(state, self._state_finder("", missing), adapt="replace")
        self._report_carry(f"Replaced {old_label} with {self.seq.label} – the look was kept", notes, missing)

    def save_look(self):
        if self.seq is None:
            QtWidgets.QMessageBox.information(self, APP_NAME, "Open a sequence first.")
            return
        start = os.path.join(self.settings.value("look_dir", "") or os.path.dirname(self.seq.paths[0]),
                             os.path.splitext(self.seq.label.replace("#", "").rstrip("._- "))[0] + self.LOOK_EXT)
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save look (everything except the files)", start,
                                                     f"EXR View look (*{self.LOOK_EXT})")
        if not p:
            return
        if not p.lower().endswith(self.LOOK_EXT):
            p += self.LOOK_EXT
        base = os.path.dirname(os.path.abspath(p))

        def ref(path):
            path = os.path.abspath(path)
            try:
                rel = os.path.relpath(path, base)
            except ValueError:
                rel = None
            return {"path": path, "rel": rel}
        d = self._session_state(ref)
        d["kind"] = "look"
        d["source"] = self.seq.label
        try:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=2)
        except OSError as ex:
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"Could not save the look:\n{ex}")
            return
        self.settings.setValue("look_dir", base)
        self.statusBar().showMessage(f"Look saved: {os.path.basename(p)}", 6000)

    def apply_look_dialog(self):
        if self.seq is None:
            QtWidgets.QMessageBox.information(self, APP_NAME, "Open a sequence, video or image first, "
                                              "then apply the look to it.")
            return
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Apply look", self.settings.value("look_dir", ""),
                                                     f"EXR View look (*{self.LOOK_EXT});;All (*)")
        if p:
            self.apply_look_file(p)

    def apply_look_file(self, p):
        if self.seq is None:
            QtWidgets.QMessageBox.information(self, APP_NAME, "Open a sequence, video or image first, "
                                              "then apply the look to it.")
            return
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
        except Exception as ex:
            QtWidgets.QMessageBox.warning(self, APP_NAME, f"Could not read the look:\n{ex}")
            return
        d.pop("a", None)                           # a look (or a session used as a look) never changes A
        missing = []
        self.settings.setValue("look_dir", os.path.dirname(os.path.abspath(p)))
        notes = self._apply_state(d, self._state_finder(os.path.dirname(os.path.abspath(p)), missing), adapt="look")
        self._report_carry(f"Look applied: {os.path.basename(p)}", notes, missing)

    def _apply_state(self, d, find, adapt=None, notes=None):
        """Apply a session / look state to the open sequence. adapt: None (session), "replace" or "look":
        frame numbers, In / Out, markers and guides are fitted to the new files; notes collect what changed."""
        notes = [] if notes is None else notes
        shift = 0
        if adapt:
            self._clear_freeze()
            # numbered differently (old 1–40, new 101–130, no overlap): move frame-based things along
            of, fr = d.get("frames"), self.seq.frames
            if of and len(fr) > 1 and (of[1] < fr[0] or of[0] > fr[-1]):
                shift = fr[0] - int(of[0])
                notes.append(f"frame numbers moved by {shift:+d} (frames {of[0]}–{of[1]} → {fr[0]}–{fr[-1]})")
                d = json.loads(json.dumps(d))
                vw0 = d.get("view") or {}
                if vw0.get("in_out"):
                    vw0["in_out"] = [int(x) + shift for x in vw0["in_out"]]
                for mk in d.get("markers") or []:
                    mk["frame"] = int(mk["frame"]) + shift
                if (d.get("freeze") or {}).get("a") is not None:
                    d["freeze"]["a"] = int(d["freeze"]["a"]) + shift
                if d.get("frame") is not None:
                    d["frame"] = int(d["frame"]) + shift
                if isinstance(d.get("sound"), dict) and "frame0" in d["sound"]:
                    d["sound"]["frame0"] = int(d["sound"]["frame0"]) + shift
        vw = d.get("view", {})
        if "loop" in vw:
            self.cb_loop.setCurrentIndex(int(vw["loop"]))
        io = vw.get("in_out")
        if adapt:
            self.in_idx = self.out_idx = None
            self._apply_range()
        if io and self.seq is not None and len(io) == 2:
            fr = self.seq.frames
            if len(fr) < 2:
                notes.append("In / Out left out (a single image)")
            elif int(io[1]) < fr[0] or int(io[0]) > fr[-1]:
                notes.append(f"In / Out {io[0]}–{io[1]} left out (outside frames {fr[0]}–{fr[-1]})")
            else:
                self.in_idx = min(len(fr) - 1, bisect.bisect_left(fr, int(io[0])))
                self.out_idx = min(len(fr) - 1, max(0, bisect.bisect_right(fr, int(io[1])) - 1))
                if fr[self.in_idx] != int(io[0]) or fr[self.out_idx] != int(io[1]):
                    notes.append(f"In / Out moved to {fr[self.in_idx]}–{fr[self.out_idx]}")
                self._apply_range()
        if "proxy" in vw:
            self.cb_proxy.setCurrentIndex(int(vw["proxy"]))
        if "eye" in vw:
            self.cb_eye.setCurrentIndex(int(vw["eye"]))
        lname = (d.get("a") or {}).get("layer", d.get("layer"))
        if lname and self.cb_layer.isEnabled():
            i = self.cb_layer.findText(lname)
            if i < 0:
                i = next((k for k in range(self.cb_layer.count()) if self.cb_layer.itemText(k).startswith(lname)), -1)
            if i >= 0:
                self.cb_layer.setCurrentIndex(i)
        if "look" in d:
            self._look_apply(d["look"])
            self._look_base = None                # a session's look counts as chosen: remember it
            self._look_save()
            self._look_base = self._look_capture()
        if "chan" in vw:
            self.set_channel(int(vw["chan"]))
            for act in self.chan_group.actions():
                act.setChecked(act.data() == int(vw["chan"]))
        if "checker" in vw:
            self.act_checker.setChecked(bool(vw["checker"]))
        if "pano" in vw:
            self.act_pano.setChecked(bool(vw["pano"]))
        snd = find(d.get("sound")) if d.get("sound") else None
        if snd:
            m = self._audio_map()
            m[self._audio_key()] = {"path": snd, "frame0": int(d["sound"].get("frame0", self.seq.frames[0]))}
            self.settings.setValue("audio_map", json.dumps(m))
            self._setup_audio(self.seq)
        if "sound_on" in d and bool(d["sound_on"]) != self.sound_on:
            self.toggle_sound()
        b = find(d.get("b")) if d.get("b") else None
        if b and adapt == "replace" and self.seq_b is not None:
            b = None                              # Replace A keeps the open B as it is
        if b:
            c = d.get("compare", {})
            self.settings.setValue("b_colour", c.get("b_colour", "same"))
            self.open_b(b, still=bool(d["b"].get("still")))
            v = self.viewer
            v.wipe, v.wipe_y = float(c.get("wipe", 0.5)), float(c.get("wipe_y", 0.5))
            v.wipe_ang = float(c.get("wipe_ang", 0.0))
            v.side_swap = bool(c.get("side_swap", False))
            v.diff_gain = c.get("diff_gain", 1)
            v.show_labels = bool(c.get("labels", True))
            self.set_compare(c.get("mode", "wipe"), bool(c.get("show_b", False)))
            self._apply_b_colour()
        fr = (d.get("a") or {}).get("frame", d.get("frame") if adapt == "replace" else None)
        if fr in self.seq.frames:
            self.goto(self.seq.frames.index(fr))
        fz = d.get("freeze") or {}
        if adapt and fz.get("a") is not None and fz["a"] not in self.seq.frames:
            notes.append(f"freeze at frame {fz['a']} left out (no such frame)")
        self._restore_freeze(fz)
        if isinstance(d.get("markers"), list):
            mk = [dict(frame=int(m["frame"]), name=str(m.get("name", "")),
                       colour=str(m.get("colour", "#ff9f40"))) for m in d["markers"] if "frame" in m]
            if adapt:
                fr = self.seq.frames
                keep = [m for m in mk if len(fr) > 1 and fr[0] <= m["frame"] <= fr[-1]]
                if len(keep) < len(mk):
                    notes.append(f"{len(mk) - len(keep)} marker(s) left out (outside the frames)")
                mk = keep
            self.markers = mk
            self._markers_save()
        if isinstance(d.get("marker_show"), dict):
            self.timeline.marker_show.update(d["marker_show"])
            self.timeline.update()
        if isinstance(d.get("overlays"), dict):
            self.overlays.s.update(d["overlays"])
        if isinstance(d.get("guides"), list):
            gl = [(g[0], float(g[1])) for g in d["guides"] if len(g) == 2 and g[0] in ("v", "h")]
            old, new = d.get("size") or [0, 0], self._source_size(self.seq)
            if adapt and gl and old[0] and old[1] and new[0] and new[1] and tuple(old) != tuple(new):
                sx, sy = new[0] / old[0], new[1] / old[1]
                gl = [(o, round(v * (sx if o == "v" else sy), 1)) for o, v in gl]
                notes.append(f"guides scaled from {old[0]}×{old[1]} to {new[0]}×{new[1]}")
            self.overlays.guides = gl
        ro = d.get("ruler_origin")
        if isinstance(ro, list) and len(ro) == 2:
            ox, oy = float(ro[0]), float(ro[1])
            old, new = d.get("size") or [0, 0], self._source_size(self.seq)
            if adapt and old[0] and old[1] and new[0] and new[1] and tuple(old) != tuple(new):
                ox, oy = ox * new[0] / old[0], oy * new[1] / old[1]
            self.overlays.origin = (round(ox, 1), round(oy, 1))
        if "overlays" in d or "guides" in d:
            self.overlays.save()
            self.overlays_changed()
        return notes

    # ---------- sound ----------
    def _audio_key(self, seq=None):
        seq = seq or self.seq
        return self._recent_key(seq.paths[0]) if seq else ""

    def _audio_map(self):
        import json
        try:
            return json.loads(self.settings.value("audio_map", "{}") or "{}")
        except Exception:
            return {}

    def _setup_audio(self, seq):
        """After opening: the video's own sound, or the file attached to this sequence."""
        self.audio.stop()
        self.track = None
        att = self._audio_map().get(self._audio_key(seq))
        if att and os.path.exists(att.get("path", "")):
            self.track = audio.Track(att["path"], int(att.get("frame0", seq.frames[0])))
        elif seq.video is not None:
            self.track = audio.Track(seq.paths[0], 0, from_video=True)
        if self.track is not None:
            audio.load_async(self.track, self.bridge.audioReady.emit)
        self._update_sound_button()

    def _on_audio_ready(self, track):
        if track is not self.track:
            return
        if track.error:
            self.statusBar().showMessage(f"Sound: {track.error}", 6000)
        if track.pcm is None and track.from_video:
            self.track = None                  # a video without sound
        self._update_sound_button()

    def _sound_usable(self):
        t = self.track
        if not (self.sound_on and t is not None and t.ready and t.pcm is not None and self.audio.available):
            return False
        if t.from_video and self.seq is not None and self.seq.video is not None and self.seq.video.fps > 0:
            # the sound has its own speed: at another frame rate the picture could not follow it
            return abs(self.sp_fps.value() - self.seq.video.fps) < 0.02 * self.seq.video.fps
        return True

    def change_volume(self, step):
        """Volume up / down by step (0.05 = 5 %), shown in the status bar and remembered."""
        v = min(1.0, max(0.0, round((self.audio.volume + step) * 20) / 20))
        self.audio.set_volume(v)
        self.settings.setValue("volume", v)
        self.statusBar().showMessage(f"Volume {int(round(v * 100))} %" + ("   (sound is off – Alt+S / M)" if not self.sound_on
                                                                           else ""), 1500)
        self._update_sound_button()
        if getattr(self, "_vol_slider", None) is not None:
            try:
                self._vol_slider.blockSignals(True)
                self._vol_slider.setValue(int(round(v * 100)))
                self._vol_slider.blockSignals(False)
            except RuntimeError:                         # the menu was closed
                self._vol_slider = None

    def eventFilter(self, obj, ev):
        if obj in (getattr(self, "btn_sound", None), getattr(getattr(self, "anim_bar", None), "bt_snd", None)) \
                and ev.type() == QtCore.QEvent.Wheel:
            d = ev.angleDelta().y()
            if d:
                self.change_volume(0.05 if d > 0 else -0.05)
            return True
        return super().eventFilter(obj, ev)

    def _update_sound_button(self):
        if not hasattr(self, "btn_sound"):
            return
        self._update_sound_button_text()
        vol = f"\nVolume {int(round(self.audio.volume * 100))} %  (wheel over ♪ or Shift+↑ / Shift+↓)"
        self.btn_sound.setToolTip(self.btn_sound.toolTip() + vol)
        ab = getattr(self, "anim_bar", None)
        if ab is not None and getattr(ab, "sk", None) is not None:
            ab._snd_button()                           # the 3D ♪ shows the volume / mute too

    def _update_sound_button_text(self):
        t = self.track
        b = self.btn_sound
        if t is None:
            b.setText("♪")
            b.setStyleSheet("color:#666;")
            b.setToolTip("Sound: none. Click to attach a sound file (WAV, MP3 …) to this sequence.")
        elif not t.ready:
            b.setText("♪ …")
            b.setStyleSheet("")
            b.setToolTip(f"Sound: reading {t.name} …")
        elif not t.from_video:
            # an attached sound is remembered for the sequence: always show that it is there
            nm = t.name if len(t.name) <= 28 else t.name[:25] + "…"
            b.setText(("♪ off · " if not self.sound_on else "♪ ") + nm)
            b.setStyleSheet("QToolButton { color:#ffd66b; background:#4a3d18; border:1px solid #8a6d22;"
                            " border-radius:3px; padding:1px 6px; }" if self.sound_on else
                            "QToolButton { color:#bba060; background:#3a3220; border:1px solid #6a5522;"
                            " border-radius:3px; padding:1px 6px; }")
            over = "\nIt replaces the video's own sound." if (self.seq is not None and self.seq.video is not None) else ""
            b.setToolTip(f"Attached sound: {t.path}\nStarts at frame {t.frame0}"
                         + (f"   ({t.seconds:.1f} s)" if t.ready and t.pcm is not None else "")
                         + over + "\nRemembered for this sequence – ♪ → Remove attached sound to take it off."
                         + ("\nSound is off (Alt+S or M)." if not self.sound_on else "  ·  Alt+S / M mutes  ·  S: waveform"))
        elif not self.sound_on:
            b.setText("♪ off")
            b.setStyleSheet("color:#888;")
            b.setToolTip(f"Sound off (Alt+S / M): {t.name}")
        else:
            b.setText("♪")
            b.setStyleSheet("color:#ffd66b;")
            tip = f"Sound: {t.name}  ({t.seconds / 60:.0f}:{t.seconds % 60:04.1f})  –  Alt+S / M mutes  ·  S shows / hides the waveform"
            if t.from_video and not self._sound_usable() and self.audio.available:
                tip += "\nSilent at this frame rate – set FPS to the video's own rate to hear it."
            if not self.audio.available:
                tip += "\nNo sound device was found."
            b.setToolTip(tip)

    def toggle_wave(self):
        """S: show / hide the sound's waveform under the timeline."""
        on = not (self.settings.value("wave_show", "true") in (True, "true"))
        self.settings.setValue("wave_show", on)
        self._wave_sig = None
        self._update_wave()
        t = self.track
        if t is None:
            msg = "Waveform " + ("on" if on else "off") + " – this sequence has no sound (♪ attaches one)"
        else:
            msg = "Waveform " + ("shown" if on else "hidden") + "   (S)"
        self.statusBar().showMessage(msg, 2500)

    def _update_wave(self):
        """The waveform strip under the timeline: there while a sound is attached / in the video (and shown)."""
        tl = getattr(self, "timeline", None)
        if tl is None:
            return
        t = getattr(self, "track", None)
        show = self.settings.value("wave_show", "true") in (True, "true")
        ok = (show and t is not None and t.ready and t.pcm is not None and self.seq is not None
              and self.viewer.model is None)
        fps = self.sp_fps.value()
        sig = (id(t), ok, t.frame0 if t is not None else None, fps, self.sound_on, id(self.seq))
        if sig == getattr(self, "_wave_sig", None):
            return
        self._wave_sig = sig
        if not ok:
            tl.set_wave(None)
            return
        import audio as _audio
        pk = t.peaks()
        tl.set_wave((pk, t.PEAK_BIN / _audio.RATE, float(t.frame0), float(fps), not self.sound_on))

    def _fill_sound_menu(self):
        m = self.sound_menu
        m.clear()
        t = self.track
        a = m.addAction("Sound on\tAlt+S")
        a.setCheckable(True)
        a.setChecked(self.sound_on)
        a.setEnabled(t is not None)
        a.triggered.connect(self.toggle_sound)
        self.add_volume_row(m)
        m.addSeparator()
        if t is not None:
            info = m.addAction(("From the video: " if t.from_video else "Attached: ") + t.name
                               + ("" if not t.ready else f"   ({t.seconds:.1f} s)" if t.pcm is not None else "   (no sound)"))
            info.setEnabled(False)
        self._sound_menu_rest(m, t)

    def add_volume_row(self, m):
        """The Volume slider row of a ♪ menu (sequences and the 3D animation bar share the volume)."""
        wa = QtWidgets.QWidgetAction(m)
        box = QtWidgets.QWidget()
        hl = QtWidgets.QHBoxLayout(box)
        hl.setContentsMargins(24, 2, 12, 2)
        hl.addWidget(QtWidgets.QLabel("Volume"))
        sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        sl.setRange(0, 100)
        sl.setSingleStep(5)
        sl.setPageStep(10)
        sl.setValue(int(round(self.audio.volume * 100)))
        sl.setMinimumWidth(140)
        lb = QtWidgets.QLabel(f"{sl.value()} %")
        lb.setMinimumWidth(40)

        def vol_changed(v, lb=lb):
            self.audio.set_volume(v / 100.0)
            self.settings.setValue("volume", v / 100.0)
            lb.setText(f"{v} %")
            self._update_sound_button()
        sl.valueChanged.connect(vol_changed)
        hl.addWidget(sl)
        hl.addWidget(lb)
        self._vol_slider = sl
        wa.setDefaultWidget(box)
        m.addAction(wa)

    def _sound_menu_rest(self, m, t):
        a = m.addAction("Show waveform on the timeline\tS")
        a.setCheckable(True)
        a.setChecked(self.settings.value("wave_show", "true") in (True, "true"))
        a.setToolTip("The sound's waveform in a strip under the timeline, lined up with the frames")
        a.triggered.connect(lambda on: (self.settings.setValue("wave_show", bool(on)), self._update_wave()))
        m.addSeparator()
        a = m.addAction("Attach sound file…")
        a.setToolTip("Play a WAV, MP3, AAC, FLAC … file with this sequence (also used for MP4 export)")
        a.setEnabled(self.seq is not None)
        a.triggered.connect(self.attach_sound)
        a = m.addAction("Sound starts at frame…")
        a.setEnabled(t is not None and not t.from_video)
        a.triggered.connect(self.set_sound_offset)
        a = m.addAction("Remove attached sound")
        a.setEnabled(t is not None and not t.from_video)
        a.triggered.connect(self.remove_sound)
        if not self.audio.available:
            m.addSeparator()
            x = m.addAction("(no sound device found)")
            x.setEnabled(False)

    def toggle_sound(self):
        self.sound_on = not self.sound_on
        self.settings.setValue("sound_on", self.sound_on)
        if not self.sound_on:
            self.audio.stop()
        self._update_sound_button()
        ab = getattr(self, "anim_bar", None)
        if ab is not None and ab.sk is not None:
            ab._snd_button()
            self.statusBar().showMessage("Sound on" if self.sound_on else "Sound off (M)", 1500)

    def attach_sound(self):
        if not self.seq:
            return
        pats = " ".join("*" + x for x in sorted(audio.AUDIO_EXTS | core.VIDEO_EXTS))
        start = os.path.dirname(self.seq.paths[0])
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Sound for this sequence", start,
                                                     f"Sound or video ({pats});;All (*)")
        if not p:
            return
        m = self._audio_map()
        frame0 = self.seq.frames[0] if self.seq.video is None else 0
        m[self._audio_key()] = {"path": p, "frame0": frame0}
        import json
        self.settings.setValue("audio_map", json.dumps(m))
        self._setup_audio(self.seq)
        self.statusBar().showMessage(f"Sound attached: {os.path.basename(p)} – it starts at frame {frame0} "
                                     "(♪ → Sound starts at frame… to move it)", 7000)

    def set_sound_offset(self):
        t = self.track
        if t is None or t.from_video:
            return
        v, ok = QtWidgets.QInputDialog.getInt(self, "Sound start",
                                              "The sound starts at frame:", t.frame0, -10 ** 7, 10 ** 7)
        if ok:
            m = self._audio_map()
            m[self._audio_key()] = {"path": t.path, "frame0": v}
            import json
            self.settings.setValue("audio_map", json.dumps(m))
            t.frame0 = v
            self.audio.stop()
            self._update_sound_button()

    def remove_sound(self):
        m = self._audio_map()
        m.pop(self._audio_key(), None)
        import json
        self.settings.setValue("audio_map", json.dumps(m))
        self._setup_audio(self.seq)

    def _audio_time(self, i):
        return (self.seq.frames[i] - self.track.frame0) / max(0.001, self.sp_fps.value())

    def _audio_tick(self):
        """Forward playback with sound: the picture follows the sound clock. False = normal stepping."""
        if self.playing != 1 or self._audio_done or not self._sound_usable():
            if self.audio.playing() and self.playing != 1:
                self.audio.stop()
            return False
        seq, n, fps = self.seq, len(self.seq), self.sp_fps.value()
        lo, hi = self.play_range_full()
        if not (lo <= self.cur <= hi):
            return False                       # outside In / Out: on_tick steps back into the range
        looping = self.cb_loop.currentIndex() == 0 and hi > lo
        if not self.audio.playing():
            t = self._audio_time(self.cur)
            # Loop: the sound goes round with the sequence (or In / Out) without stopping the device
            loop = (self._audio_time(lo), self._audio_time(hi) + 1.0 / fps) if looping else None
            if (t >= self.track.seconds and not loop) or not self.audio.play(self.track, t, loop):
                self._audio_done = True        # past the end of the sound: carry on without it
                return False
            return True
        pos = self.audio.position()
        if pos is None:
            return False
        if pos >= self.track.seconds and not looping:
            self.audio.stop()
            self._audio_done = True
            return False
        import bisect
        fnum = self.track.frame0 + pos * fps + 1e-6
        if not looping and fnum >= seq.frames[hi] + 1:
            # the last frame has had its time: the sequence ends here, not the sound
            self.audio.stop()
            self._audio_done = True            # silent until the sequence starts again (loop)
            if self.cur < hi and self.cache.get(hi) is not None:
                self.cur = hi
                self.cache.set_playhead(self.cur, 1)
                self._sync_b(1)
                self.show_current()
            return False
        target = max(0, bisect.bisect_right(seq.frames, fnum) - 1)
        if target == self.cur or (target < self.cur and not looping):
            return True                        # not yet time for the next frame
        if not looping and target >= hi and self.cur >= hi:
            self.audio.stop()                  # end of the range: ping-pong / once as usual
            return False
        target = max(lo, min(target, hi))

        def ready(i):
            if self.freeze_a is None and self.cache.get(i) is None:
                return False
            nb = self.b_idx(i) if self.seq_b is not None and self.freeze_b is None else -1
            return not (nb >= 0 and self.cache_b.get(nb) is None and nb not in (self.health_b or {}).get("empty", ()))
        if not ready(target):
            # the frame the sound wants is not loaded yet: show the newest loaded one before it and
            # keep the sound going (frames are skipped, as in a video player); wait only if none is loaded
            for i in range(target - 1, self.cur, -1):
                if ready(i):
                    target = i
                    break
        fd = self.cache.get(target) if self.freeze_a is None else True
        nb = self.b_idx(target) if self.seq_b is not None else -1
        b_wait = self.seq_b is not None and fd is not None and not ready(target)
        if fd is None or b_wait:
            self.audio.suspend()               # wait for the frame, then go on in sync
            self.cache.set_playhead(target, 1)
            if b_wait:
                self.cache_b.set_playhead(nb, 1)
            self.viewer.set_overlay(f"Buffering… {seq.frames[target]}")
            return True
        if self.audio.suspended():
            self.audio.resume()
        self.play_times.append(time.perf_counter())
        self.cur = target
        self.cache.set_playhead(target, 1)
        self._sync_b(1)
        self.show_current()
        return True

    def toggle_play(self, d):
        cb = getattr(self, "cam_bar", None)
        if self.viewer.model is not None and cb is not None and cb.cam.keys and not cb.animated():
            cb.toggle_play()                               # a still model with camera keys: play the camera
            return
        if self.viewer.model is not None and getattr(self, "anim_bar", None) is not None and self.anim_bar.sk:
            self.anim_bar.toggle(d)                        # Space / Shift+Space: play / pause the 3D animation
            return
        if not self.seq:
            return
        if self.playing == d:
            self.stop()
            return
        lo, hi = self.play_range_full()
        if not (lo <= self.cur <= hi) or (self.play_range() and self.cb_loop.currentIndex() == 2 and
                                          self.cur == (hi if d > 0 else lo)):
            self.goto(lo if d > 0 else hi)     # start inside In / Out
        self.playing = d
        self._audio_done = False
        self.cache.set_playhead(self.cur, d)
        self.play_times.clear()
        self.btn_play.setText("⏸" if d == 1 else "▶")
        self.btn_rev.setText("⏸" if d == -1 else "◀")
        self._update_timer()

    def stop(self):
        was = self.playing
        self.playing = 0
        self.play_timer.stop()
        self.audio.stop()
        self.btn_play.setText("▶")
        self.btn_rev.setText("◀")
        if was and self._full_active():
            self.show_current()                           # Full when paused: fetch the stopped frame

    # ---------- Full when paused ----------
    def _full_active(self):
        return (self.ck_full_paused.isChecked() and not self.playing and self.seq is not None
                and self.cache.proxy > 1 and self.freeze_a is None)   # videos too (the decoders are shared safely)

    def _full_key(self):
        c = getattr(self.seq, "compose", None)
        return (id(self.seq), self.cur, self.cache.layer, self.seq.paths[self.cur] if 0 <= self.cur < len(self.seq)
                else "", (c.version, c.active) if (c is not None and not c.gpu) else None)

    def _full_b_active(self):
        cb = self.cache_b
        return (self.ck_full_paused.isChecked() and not self.playing and self.seq_b is not None and cb is not None
                and cb.proxy > 1 and self.freeze_b is None and self.viewer.model is None)

    def _full_b_key(self):
        bi = self.b_idx()
        return (id(self.seq_b), bi, self.cache_b.layer,
                self.seq_b.paths[bi] if 0 <= bi < len(self.seq_b) else "")

    def on_full_paused(self, on):
        self.settings.setValue("full_paused", bool(on))
        self._full = None
        self._full_want = None
        self._full_b = None
        self._full_b_want = None
        self.shown_index = -1
        self.shown_b = -1
        if self.seq:
            self.show_current()
        if self.seq_b is not None:
            self._sync_b()

    def _full_request(self):
        """Read the current frame (A, and B when compared) again at full size, in the background."""
        jobs = []
        if self._full_active():
            key = self._full_key()
            if not (self._full is not None and self._full[0] == key):
                self._full_want = key
                jobs.append(("a", key, self.seq, self.cur, self.cache.layer))
        if self._full_b_active():
            bi = self.b_idx()
            key = self._full_b_key()
            if bi >= 0 and not (self._full_b is not None and self._full_b[0] == key):
                self._full_b_want = key
                jobs.append(("b", key, self.seq_b, bi, self.cache_b.layer))
        if not jobs:
            return
        sig = self._full_sig

        q = getattr(self, "_full_q", None)
        if q is None:                                      # one reader thread, kept for the session
            import queue
            import threading
            q = self._full_q = queue.Queue()

            def worker():
                while True:
                    batch = q.get()
                    while not q.empty():                   # only the newest request matters
                        batch = q.get()
                    jl, sg = batch
                    for tag, k, s, ix, ly in jl:
                        try:
                            fdx = core.load_index(s, ix, 1, ly)
                        except Exception:                  # noqa: BLE001
                            fdx = None
                        sg.done.emit((tag, k, fdx))
                        del s, fdx
                    del batch, jl

            threading.Thread(target=worker, name="exr-full-paused", daemon=True).start()
        q.put((jobs, sig))

    def _full_loaded(self, res):
        tag, key, fd = res
        if tag == "b":
            if self._full_b_want == key:
                self._full_b_want = None
            if fd is None or fd.error or not self._full_b_active() or key != self._full_b_key():
                return
            self._full_b = (key, fd)
            self.shown_b = -1
            self._sync_b()
            return
        if self._full_want == key:
            self._full_want = None
        if fd is None or fd.error or not self._full_active() or key != self._full_key():
            return
        self._full = (key, fd)
        self.shown_index = -1
        self.show_current()

    def on_tick(self):
        if not self.seq or not self.playing:
            return
        if self._audio_tick():
            return
        lo, hi = self.play_range_full()        # In / Out (the whole sequence when not set)
        nxt = self.cur + self.playing
        if not (lo <= self.cur <= hi):
            nxt = lo if self.playing > 0 else hi   # scrubbed outside In / Out: back into the range
        elif nxt < lo or nxt > hi:
            mode = self.cb_loop.currentIndex()
            self._audio_done = False           # a new pass: the sound starts again with it
            if mode == 0:
                nxt = lo if self.playing > 0 else hi
            elif mode == 1 and hi > lo:
                self.playing = -self.playing
                self.btn_play.setText("⏸" if self.playing == 1 else "▶")
                self.btn_rev.setText("⏸" if self.playing == -1 else "◀")
                nxt = self.cur + self.playing
            else:
                self.stop()
                return
        fd = self.cache.get(nxt) if self.freeze_a is None else True     # a frozen side never waits
        nb = self.b_idx(nxt) if self.seq_b is not None else -1
        fdb_missing = nb >= 0 and self.freeze_b is None and self.cache_b.get(nb) is None
        if fdb_missing and nb in (self.health_b or {}).get("empty", ()):
            fdb_missing = False
        if fd is None or fdb_missing:
            # not loaded yet: wait (keeps every frame, like a flipbook); with A|B both must be ready
            if fdb_missing:
                self.cache_b.set_playhead(self.b_idx(nxt), self.playing)
            self.viewer.set_overlay(f"Buffering… {self.seq.frames[nxt]}" + (" (B)" if fd is not None else ""))
            return
        self.play_times.append(time.perf_counter())
        self.cur = nxt
        self.cache.set_playhead(nxt, self.playing)
        self._sync_b(self.playing)
        self.show_current()

    # ---------- settings ----------
    def on_proxy(self, i):
        p = [1, 2, 4, 8][i]
        self._clear_freeze()
        self._full = None
        self._full_b = None
        self.settings.setValue("proxy", p)
        self.cache.set_proxy(p)
        if self.cache_b is not None:
            self.cache_b.set_proxy(p)
            self.shown_b = -1
        self.shown_index = -1
        if self.seq:
            self.goto(self.cur)

    def on_ram(self, v):
        self.settings.setValue("ram_gb", v)
        self._split_ram()

    def on_workers(self, v):
        self.settings.setValue("workers", v)
        self.cache.set_workers(v)

    # ---------- status ----------
    def update_timeline(self):
        if not self.seq:
            return
        cached, loading = self.cache.cached_indices()
        h = self.health
        self.timeline.bad = h["errors"] | set(h["empty"])
        if self.seq_b is not None:
            self.timeline.bad = self.timeline.bad | self._b_bad_indices()
        self.timeline.small = set(h["small"]) - self.timeline.bad
        self.timeline.gaps = h["gap_idx"]
        self.timeline.set_state(len(self.seq), self.cur, self.seq.frames, cached, loading)

    def refresh_ui(self):
        m = self.viewer.model
        if m is not None:
            txt = (f"{m.format}   {len(m.meshes)} meshes   {m.n_vertices:,} vertices   "
                   f"{m.n_triangles:,} triangles   {m.n_textures} textures").replace(",", " ")
            self.status_info.setText(txt)
            self.status_info.setToolTip(txt)
            # a white model is often just switched-off textures: say so
            self.status_px.setText("<span style='color:#e6aa3c'>Textures are off – press T to show them</span>"
                                   if (m.n_textures and not self.act_tex3d.isChecked()) else
                                   "<span style='color:#e6aa3c'>Temporary picture – not one of the model's maps</span>"
                                   if self.viewer.r3d.showing_picture() else "")
            return
        self.update_timeline()
        used, budget, count, load_ms = self.cache.stats()
        # (priority, text): lower priority parts are dropped first when the window is narrow
        parts = [(0, f"Cache: {used / 1024 ** 3:.1f} / {budget / 1024 ** 3:.0f} GB ({count} frames)")]
        if load_ms:
            parts.append((2, f"Read: {load_ms:.0f} ms/frame"))
        if self.playing and len(self.play_times) > 2:
            dt = self.play_times[-1] - self.play_times[0]
            if dt > 0:
                parts.append((1, f"Playing: {(len(self.play_times) - 1) / dt:.1f} fps"))
        fd = self.viewer.frame
        if fd:
            parts.append((1, f"{fd.full_width}×{fd.full_height}"))
            if fd.width != fd.full_width:
                parts.append((4, f"(proxy {fd.width}×{fd.height})"))
            if len(self.layers) > 1 and self.cache.layer is not None:
                parts.append((3, f"[{self.cache.layer.name}]"))
            if fd.compression:
                parts.append((5, fd.compression))
        full = "   ".join(t for _, t in parts)
        fm = self.status_info.fontMetrics()
        # the info label may use the whole line when there is no pixel readout
        avail = self.status_box.width() - 40
        if self.status_px.text():
            avail = self.status_info.width() - 8
        avail = max(60, avail)
        shown = list(parts)
        while len(shown) > 1 and fm.horizontalAdvance("   ".join(t for _, t in shown)) > avail:
            worst = max(range(len(shown)), key=lambda k: shown[k][0])
            shown.pop(worst)
        txt = "   ".join(t for _, t in shown)
        if fm.horizontalAdvance(txt) > avail:
            txt = fm.elidedText(txt, QtCore.Qt.ElideRight, avail)
        self.status_info.setText(txt)
        self.status_info.setToolTip(full)

    def on_hover(self, ix, iy):
        from_b = self.viewer.hover_b and self.viewer.frame_b is not None
        fd = self.viewer.frame_b if from_b else self.viewer.frame
        if ix < 0 or not fd or fd.pixels is None:
            self.status_px.setText("")
            return
        sx = fd.width / fd.full_width
        sy = fd.height / fd.full_height
        px = min(fd.width - 1, int(ix * sx))
        py = min(fd.height - 1, int(iy * sy))
        v = fd.pixels[py, px].astype(np.float32)
        names = fd.channel_names or ["R", "G", "B", "A"][: fd.nch]
        names = [n.split('.')[-1] for n in names]
        if self.packing:
            names = [(self.packing["slots"]["RGBA".index(n)] or n) if n in ("R", "G", "B", "A") else n for n in names]
        vals = "  ".join(f"{n}: {x:.4f}" for n, x in zip(names, v))
        self.status_px.setText(("B  " if from_b else ("A  " if self.seq_b is not None else ""))
                               + f"x {int(ix)}  y {int(iy)}    {vals}")

    # ---------- window ----------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            self._on_drop(urls[0].toLocalFile())

    def _on_drop(self, path):
        mods = QtWidgets.QApplication.keyboardModifiers()
        if mods & QtCore.Qt.ControlModifier and self.seq is not None:
            self.open_b(path)
        elif mods & QtCore.Qt.AltModifier and self.seq is not None and not path.lower().endswith(
                (self.SESSION_EXT, self.LOOK_EXT)) and not model3d.is_model(path):
            self.replace_a(path)                   # Alt + drop: replace A, keep the look
        else:
            self.open_path(path)

    # ---------- unexported changes to a 3D model ----------
    def model_changes(self):
        """What was changed in the open model since it was opened (the Since opening list + pivots)."""
        if self.viewer.model is None:
            return []
        try:
            import budget
            import anim3d
            with anim3d.at_rest(self.viewer.model):       # an animation pose is not a change to the model
                out = list(budget.since_opening(self) or [])
        except Exception:                                 # noqa: BLE001
            out = []
        po = getattr(self, "pivot_open", None)
        if po is not None:
            same = np.allclose(po[0], self.model_pivot, atol=1e-7) and set(po[1]) == set(self.obj_pivots) and \
                all(np.allclose(po[1][n], self.obj_pivots[n], atol=1e-7) for n in po[1])
            if not same and not any("pivot" in x.lower() for x in out):
                out.append("Pivot changed")
        return out

    def _add_anim_open_menu(self, menu):
        """Open ▸ Animated models: Animated / Still (with or without their animation)."""
        sub = menu.addMenu("Animated 3D models open as")
        sub.setToolTipsVisible(True)
        cur = self.settings.value("anim_open", "animated")
        grp = QtGui.QActionGroup(sub)
        for key, label, tip in (("animated", "Animated", "The animation is read: the animation bar under the 3D view "
                                 "(play, takes, root motion …)"),
                                ("still", "Still", "The animation is not read: the model in its rest pose (T-pose), "
                                 "as a plain still model – opens a little faster")):
            a = sub.addAction(label)
            a.setCheckable(True)
            a.setChecked(cur == key)
            a.setToolTip(tip)
            grp.addAction(a)
            a.triggered.connect(lambda _=False, k=key: self.set_anim_open(k))

    def set_anim_open(self, key, parent=None):
        """Animated / Still: remembered; an open model that has animation is opened again the new way."""
        if self.settings.value("anim_open", "animated") == key:
            return
        self.settings.setValue("anim_open", key)
        model3d.LOAD_ANIMATION = key != "still"
        m = self.viewer.model
        if m is None:
            return
        has_anim = getattr(m, "skeleton", None) is not None or getattr(m, "anim_skipped", 0)
        if not has_anim:
            return
        if self.model_changes() and QtWidgets.QMessageBox.question(
                parent or self, "Animated 3D models",
                "Open the model again " + ("with" if key == "animated" else "without") + " its animation?\n"
                "Your changes since opening will be lost.") != QtWidgets.QMessageBox.Yes:
            return
        self._reopen_model(m.path)

    def _reopen_model(self, path):
        """Back to the file: the changes are dropped on purpose, so no question."""
        self._no_leave_ask = True
        try:
            self.open_path(path)
        finally:
            self._no_leave_ask = False

    def mark_exported(self):
        """Called after a successful export: closing asks again only after further changes."""
        self.exported_sig = tuple(self.model_changes())

    def confirm_leave_model(self, what="close the model"):
        """True if it is fine to leave the open model: nothing changed, the changes were exported,
        or the user says so."""
        if self.viewer.model is None or getattr(self, "_no_leave_ask", False):
            return True
        ch = self.model_changes()
        if not ch or tuple(ch) == tuple(getattr(self, "exported_sig", ())):
            return True
        exported = bool(getattr(self, "exported_sig", ()))
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIcon(QtWidgets.QMessageBox.Question)
        box.setText(("The model was changed again after the last export." if exported else
                     "The model was changed and not exported.") + f" {what[0].upper() + what[1:]} anyway?")
        box.setInformativeText("Since opening:\n" + "\n".join("• " + c for c in ch[:15]) +
                               (f"\n… and {len(ch) - 15} more" if len(ch) > 15 else ""))
        b_exp = box.addButton("Export…", QtWidgets.QMessageBox.AcceptRole)
        b_go = box.addButton("Close without exporting", QtWidgets.QMessageBox.DestructiveRole)
        box.addButton(QtWidgets.QMessageBox.Cancel)
        box.setDefaultButton(b_exp)
        box.exec()
        if box.clickedButton() is b_go:
            return True
        if box.clickedButton() is b_exp:
            self.export_model_dialog()
            ch = self.model_changes()                     # exported now: go on
            return tuple(ch) == tuple(getattr(self, "exported_sig", ()))
        return False

    def closeEvent(self, e):
        if not self.confirm_leave_model("quit"):
            e.ignore()
            return
        self.worktime.save()
        if self.seq is not None:
            self._look_save()
        s = self.settings
        s.setValue("geometry", self.saveGeometry())
        s.setValue("mode", self.cb_mode.currentIndex())
        s.setValue("eye", self.cb_eye.currentIndex())
        if self.ocio.available:
            s.setValue("ocio_in", self.cb_in.currentText())
            s.setValue("ocio_disp", self.cb_disp.currentText())
            s.setValue("ocio_view", self.cb_view.currentText())
        self.stop()
        self.cache.shutdown()
        if self.cache_b is not None:
            self.cache_b.shutdown()
        for c_ in self.layer_caches.values():
            c_.shutdown()
        super().closeEvent(e)


def dark_palette(app):
    app.setStyle("Fusion")
    p = QtGui.QPalette()
    c = QtGui.QColor
    p.setColor(QtGui.QPalette.Window, c(45, 45, 48))
    p.setColor(QtGui.QPalette.WindowText, c(220, 220, 220))
    p.setColor(QtGui.QPalette.Base, c(30, 30, 32))
    p.setColor(QtGui.QPalette.AlternateBase, c(45, 45, 48))
    p.setColor(QtGui.QPalette.ToolTipBase, c(30, 30, 32))
    p.setColor(QtGui.QPalette.ToolTipText, c(230, 230, 230))
    p.setColor(QtGui.QPalette.Text, c(220, 220, 220))
    p.setColor(QtGui.QPalette.Button, c(55, 55, 58))
    p.setColor(QtGui.QPalette.ButtonText, c(220, 220, 220))
    p.setColor(QtGui.QPalette.Highlight, c(60, 120, 200))
    p.setColor(QtGui.QPalette.HighlightedText, c(255, 255, 255))
    p.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.Text, c(120, 120, 120))
    p.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.ButtonText, c(120, 120, 120))
    app.setPalette(p)


def _pkg_version(name):
    try:
        from importlib.metadata import version
        return version(name)
    except Exception:
        return "not installed"


def _install_error_handler():
    log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exrview_error.log")

    def hook(etype, value, tb):
        import traceback
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            with open(log, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S\n") + text + "\n")
        except Exception:
            pass
        sys.__excepthook__(etype, value, tb)
        if QtWidgets.QApplication.instance():
            QtWidgets.QMessageBox.critical(None, APP_NAME, f"Error (written to {log}):\n\n{value}")

    sys.excepthook = hook


def _disable_windows_power_throttling():
    """Ask Windows not to slow this process down when its window is in the background
    (Power Throttling / EcoQoS), so frames keep loading at full speed in another app."""
    if sys.platform != "win32":
        return
    try:
        class PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
            _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong),
                        ("StateMask", ctypes.c_ulong)]
        PROCESS_POWER_THROTTLING_CURRENT_VERSION = 1
        PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 0x1
        PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION = 0x4
        ProcessPowerThrottling = 4
        mask = PROCESS_POWER_THROTTLING_EXECUTION_SPEED | PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION
        st = PROCESS_POWER_THROTTLING_STATE(PROCESS_POWER_THROTTLING_CURRENT_VERSION, mask, 0)
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetProcessInformation(ctypes.c_void_p(k32.GetCurrentProcess()), ProcessPowerThrottling,
                                  ctypes.byref(st), ctypes.sizeof(st))
    except Exception:
        pass   # older Windows: nothing to do


def main():
    _install_error_handler()
    _disable_windows_power_throttling()
    import OpenImageIO as oiio
    oiio.attribute("threads", os.cpu_count() or 4)
    fmt = QtGui.QSurfaceFormat()
    fmt.setRenderableType(QtGui.QSurfaceFormat.OpenGL)
    fmt.setProfile(QtGui.QSurfaceFormat.CompatibilityProfile)
    fmt.setVersion(2, 1)
    fmt.setSwapInterval(1)
    fmt.setDepthBufferSize(24)
    fmt.setSamples(4)
    QtGui.QSurfaceFormat.setDefaultFormat(fmt)
    QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_ShareOpenGLContexts)
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("EXRView.Viewer")
        except Exception:
            pass
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico")
    if os.path.exists(ico):
        app.setWindowIcon(QtGui.QIcon(ico))
    import appearance
    appearance.apply(app, QtCore.QSettings("ExrView", "ExrView"))
    w = MainWindow()
    w.show()
    if len(sys.argv) > 1:
        QtCore.QTimer.singleShot(0, lambda: w.open_path(sys.argv[1]))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
