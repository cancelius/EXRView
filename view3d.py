"""
EXR View - OpenGL renderer and orbit camera for the simple 3D model viewer.
"""
import ctypes
import math

import numpy as np
from OpenGL import GL

VERT = """
#version 120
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

FRAG = """
#version 120
uniform sampler2D tex;
uniform int hasTex;
uniform int texChan;       // -1 all channels, 0..3: show one channel (R, G, B, A) as grey
uniform vec3 lightDir;     // key light direction in view space
uniform vec3 color;
uniform int mode;          // 0 lit, 1 normals, 2 flat colour (wire / grid)
uniform float alpha;
varying vec3 vN;
varying vec2 vUV;
varying vec3 vPos;
void main() {
    if (mode == 2) { gl_FragColor = vec4(color, alpha); return; }
    vec3 n = normalize(vN);
    if (!gl_FrontFacing) n = -n;                    // two-sided
    if (mode == 1) { gl_FragColor = vec4(n * 0.5 + 0.5, alpha); return; }
    vec3 base = pow(max(color, vec3(0.0)), vec3(2.2));
    if (hasTex == 1) {
        vec4 tx = texture2D(tex, vUV);
        vec3 tc = tx.rgb;
        if (texChan == 0) tc = vec3(tx.r);
        else if (texChan == 1) tc = vec3(tx.g);
        else if (texChan == 2) tc = vec3(tx.b);
        else if (texChan == 3) tc = vec3(tx.a);
        base *= pow(tc, vec3(2.2));
    }
    vec3 V = normalize(-vPos);
    vec3 L = normalize(lightDir);                   // key light in view space (normally fixed to the camera)
    float d = max(dot(n, L), 0.0);
    float hemi = 0.5 + 0.5 * n.y;
    vec3 amb = mix(vec3(0.07, 0.07, 0.08), vec3(0.30, 0.31, 0.34), hemi);
    vec3 H = normalize(L + V);
    float spec = pow(max(dot(n, H), 0.0), 48.0) * 0.12;
    vec3 lin = base * (amb + d * vec3(0.95)) + spec;
    gl_FragColor = vec4(pow(lin, vec3(1.0 / 2.2)), alpha);
}
"""

def _tag(painter, x, y, text, colour):
    """A small label on a dark plate, readable over a light model too."""
    from PySide6 import QtCore, QtGui
    fm = painter.fontMetrics()
    r = QtCore.QRectF(x, y, fm.horizontalAdvance(text) + 10, fm.height() + 4)
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QColor(20, 20, 24, 185))
    painter.drawRoundedRect(r, 3, 3)
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.setPen(colour)
    painter.drawText(r, QtCore.Qt.AlignCenter, text)


LIGHT_VIEW = (0.45, 0.65, 0.6)       # the key light, fixed to the camera

DISPLAY_MODES = ["Shaded", "Shaded + Wire", "Wireframe", "Normals", "X-Ray", "Bounding box",
                 "Shaded + Bounding box"]
CHECKER_PREFIX = "UV checker"
PICTURE_PREFIX = "Picture: "          # + file path: a temporary picture, not one of the model's maps
CHECKER_SIZES = [("UV checker", 0)]       # one entry: its look is set in the UV checker window


def checker_image(cells=None, size=None):
    """The UV checker with the current options (see checker.py)."""
    import checker
    o = checker.options()
    if cells:
        o["cells"] = cells
    return checker.image(o, size)


AXIS_COLORS = [(0.90, 0.27, 0.27), (0.47, 0.80, 0.24), (0.27, 0.51, 0.95)]   # X, Y, Z


PIC_VERT = """
#version 120
attribute vec2 aPos;
attribute vec2 aUV;
varying vec2 vUV;
void main() { vUV = aUV; gl_Position = vec4(aPos, 0.9999, 1.0); }
"""

PIC_FRAG = """
#version 120
uniform sampler2D tex;
uniform float dim;
varying vec2 vUV;
void main() { gl_FragColor = vec4(texture2D(tex, vUV).rgb * dim, 1.0); }
"""


def _compile(src, kind):
    sh = GL.glCreateShader(kind)
    GL.glShaderSource(sh, src)
    GL.glCompileShader(sh)
    if not GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS):
        raise RuntimeError(GL.glGetShaderInfoLog(sh).decode(errors="replace"))
    return sh


def _perspective(fovy, aspect, near, far):
    f = 1.0 / math.tan(math.radians(fovy) / 2)
    m = np.zeros((4, 4), np.float32)
    m[0, 0] = f / aspect
    m[1, 1] = f
    m[2, 2] = (far + near) / (near - far)
    m[2, 3] = 2 * far * near / (near - far)
    m[3, 2] = -1
    return m


def _ortho(half_h, aspect, near, far):
    m = np.zeros((4, 4), np.float32)
    m[0, 0] = 1.0 / (half_h * aspect)
    m[1, 1] = 1.0 / half_h
    m[2, 2] = -2.0 / (far - near)
    m[2, 3] = -(far + near) / (far - near)
    m[3, 3] = 1.0
    return m


def _look_at(eye, target, up):
    f = target - eye
    f /= np.linalg.norm(f)
    s = np.cross(f, up)
    if np.linalg.norm(s) < 1e-8:
        s = np.cross(f, np.array([0, 0, 1.0]))
    s /= np.linalg.norm(s)
    u = np.cross(s, f)
    m = np.identity(4, np.float32)
    m[0, :3], m[1, :3], m[2, :3] = s, u, -f
    m[:3, 3] = -m[:3, :3] @ eye
    return m


Z_UP_TO_Y_UP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], np.float32)


class ModelRenderer:
    FOV = 35.0

    def __init__(self):
        self.prog = None
        self.model = None
        self.gpu = []            # per mesh: dict of buffers
        self.textures = {}       # material index -> {map name: GL texture}
        self.map_name = "Base colour"   # which texture map is shown on the model
        self.tex_chan = -1              # -1: all channels; 0..3: one channel as grey
        self.grid = None
        self.pending_upload = False
        self.to_delete = ([], [])
        self.tex_updates = {}     # (material index, map name) -> new picture: only that texture goes to the GPU
        self.display = 0
        self.use_textures = True
        self.show_grid = True
        self.show_axes = True
        self.mpu = None              # metres per file unit (None = unknown)
        self.units_note = ""
        self.uv_set = 0                 # which UV set the textures use
        self.hidden = set()             # indices of meshes switched off in the Objects list
        self.selected = set()           # indices of meshes of the selected object (drawn highlighted)
        self.heat, self._heat_gpu, self._heat_dirty = [], [], False   # texel density heatmap triangles
        self.dirty_meshes = set()       # meshes whose vertices changed (gizmo): their buffers are refilled
        self.overlay_cb = None          # extra 2D drawing over the view (the gizmo)
        self.light_view = None          # key light in view space; None: the usual one fixed to the camera
        self.grid_world = True          # True: the grid lies at the world's 0 (Y = 0); False: under the model
        self.collision_lines = None     # (n, 2, 3) float32 edges of the collision shapes (model space) or None
        self.grid_label = ""
        self.z_up = False
        self.bg_pic = None                 # background picture (H, W, 4 uint8, top row first) or None
        self.bg_pic_mode = "fill"          # fill (cover, cut) / fit (whole picture, bars) / stretch
        self.bg_pic_dim = 1.0              # 0..1: darker, so the model stands out
        self._bg_pic_tex = None
        self._bg_pic_dirty = False
        self.cam_locked = False            # View ▸ Lock camera: the mouse and the view keys leave it alone
        self.ortho = False                 # orthographic camera (View menu); ortho_auto: a preset view turned it on
        self.ortho_auto = False
        self.yaw, self.pitch, self.dist = math.radians(35), math.radians(20), 5.0
        self.target = np.zeros(3)
        self.radius = 1.0
        self.line_color = (0.85, 0.87, 0.91)   # X-Ray edges and Wireframe lines
        self.shaded_wire_color = (0.08, 0.08, 0.09)   # lines of Shaded + Wire
        # tape measures (model space): finished paths {"pts", "closed"}, the one being drawn, the cursor
        self.measures, self.measure_path, self.measure_hover, self.measures_shown = [], None, None, True
        self.check_hl = []           # model check highlights: [(kind "lines"/"tris"/"points", float32 array, rgb)]
        self.check_xray = True       # also show (faintly) the problems hidden behind the model
        self._check_gpu = []         # [(kind, vbo, count, rgb)]
        self._check_dirty = False
        import pbr as _pbr
        self.pbr = _pbr.PBR()                # all maps + HDRI light, when map_name is pbr.PBR_KEY

    def pbr_on(self):
        import pbr as _pbr
        return self.use_textures and self.map_name == _pbr.PBR_KEY

    # ---------- model ----------
    def set_model(self, model):
        self.frozen_note = ""
        self.pbr.shadow_dirty = True
        self._release()
        self.model = model
        self.hidden = set()
        self.selected = set()
        self.set_heat([])
        self.pending_upload = model is not None
        if model is not None:
            self.z_up = model.up_axis == "Z"
            self.fit()

    def set_heat(self, items):
        """Texel density heatmap: [("tris", float32 (3n, 3), rgb)], drawn over the model."""
        self.heat = list(items)
        self._heat_dirty = True

    def _draw_heat(self, loc):
        if self._heat_dirty:
            bufs = self.to_delete[0]
            bufs.extend(v for _, v, _, _ in getattr(self, "_heat_gpu", []) if v)
            self._heat_gpu = []
            for kind, arr, rgb in self.heat:
                if arr is not None and len(arr):
                    a = np.ascontiguousarray(arr, np.float32)
                    self._heat_gpu.append((kind, self._vbo(a), len(a), rgb))
            self._heat_dirty = False
        if not self._heat_gpu:
            return
        GL.glUniform1i(loc("mode"), 2)
        GL.glUniform1i(loc("hasTex"), 0)
        GL.glDisableVertexAttribArray(1)
        GL.glDisableVertexAttribArray(2)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glDepthFunc(GL.GL_LEQUAL)
        GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glPolygonOffset(-1.0, -2.0)
        GL.glUniform1f(loc("alpha"), 0.8)
        for kind, vbo, n, rgb in self._heat_gpu:
            GL.glUniform3f(loc("color"), *rgb)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
            GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, n)
        GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDisable(GL.GL_BLEND)
        GL.glUniform1f(loc("alpha"), 1.0)
        GL.glEnableVertexAttribArray(0)

    FACE_SEL_COLOR = (0.15, 0.85, 1.0)

    def _draw_face_sel(self, loc):
        """Faces picked in the UV panel: cyan on the model (faint through it), with their edges."""
        m = self.model
        parts = []
        for k, tri in (self.face_sel or {}).items():
            if k >= len(m.meshes) or k in self.hidden or not len(tri):
                continue
            me = m.meshes[k]
            T = me.indices.reshape(-1, 3)
            tri = tri[tri < len(T)]
            parts.append(np.asarray(me.positions, np.float32)[T[tri]].reshape(-1, 3))
        if not parts:
            return
        a = np.ascontiguousarray(np.concatenate(parts), np.float32)
        if getattr(self, "_fs_vbo", None) is None:
            self._fs_vbo = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._fs_vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, a.nbytes, ctypes.c_void_p(a.ctypes.data), GL.GL_DYNAMIC_DRAW)
        GL.glUniform1i(loc("mode"), 2)
        GL.glUniform1i(loc("hasTex"), 0)
        GL.glDisableVertexAttribArray(1)
        GL.glDisableVertexAttribArray(2)
        GL.glVertexAttrib3f(1, 0.0, 1.0, 0.0)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glPolygonOffset(-1.5, -4.0)
        GL.glUniform3f(loc("color"), *self.FACE_SEL_COLOR)
        for depth, al in ((False, 0.15), (True, 0.55)):
            (GL.glEnable if depth else GL.glDisable)(GL.GL_DEPTH_TEST)
            GL.glDepthFunc(GL.GL_LEQUAL)
            GL.glUniform1f(loc("alpha"), al)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(a))
        GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_LINE)
        GL.glLineWidth(1.5)
        GL.glUniform1f(loc("alpha"), 0.9)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(a))
        GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_FILL)
        GL.glLineWidth(1.0)
        GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_BLEND)
        GL.glUniform1f(loc("alpha"), 1.0)
        GL.glEnableVertexAttribArray(0)

    def set_check_highlights(self, items):
        """Problems found by the model check, drawn on top of the model."""
        self.check_hl = list(items)
        self._check_dirty = True

    def _upload_check(self):
        bufs = self.to_delete[0]
        bufs.extend(v for _, v, _, _ in self._check_gpu if v)
        self._check_gpu = []
        for kind, arr, rgb in self.check_hl:
            if arr is None or not len(arr):
                continue
            a = np.ascontiguousarray(arr, np.float32)
            self._check_gpu.append((kind, self._vbo(a), len(a), rgb))
        self._check_dirty = False

    def _draw_check(self, loc):
        if self._check_dirty:
            self._upload_check()
        if not self._check_gpu:
            return
        GL.glUniform1i(loc("mode"), 2)
        GL.glUniform1i(loc("hasTex"), 0)
        GL.glDisableVertexAttribArray(1)
        GL.glDisableVertexAttribArray(2)
        GL.glVertexAttrib3f(1, 0.0, 1.0, 0.0)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glPolygonOffset(-1.0, -2.0)
        size = float(getattr(self, "check_size", 1.0))          # 1 normal, 1.8 thick, 2.8 extra thick
        halo = getattr(self, "check_halo", True)               # a dark edge around lines and points
        lw, ps = 2.5 * size, 7.0 * size
        passes = ((False, 0.35 if size > 1 else 0.28), (True, 1.0)) if self.check_xray else ((True, 1.0),)
        for depth, a in passes:
            (GL.glEnable if depth else GL.glDisable)(GL.GL_DEPTH_TEST)
            GL.glDepthFunc(GL.GL_LEQUAL)
            for kind, vbo, n, rgb in self._check_gpu:
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
                GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
                if kind == "tris":
                    GL.glUniform3f(loc("color"), *rgb)
                    GL.glUniform1f(loc("alpha"), min(0.9, 0.55 * size) * a)
                    GL.glDrawArrays(GL.GL_TRIANGLES, 0, n)
                    if size > 1:                                # thick: outline the faces too
                        GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_LINE)
                        if halo:
                            GL.glUniform3f(loc("color"), 0.0, 0.0, 0.0)
                            GL.glUniform1f(loc("alpha"), 0.7 * a)
                            GL.glLineWidth(lw * 0.6 + 3.0)
                            GL.glDrawArrays(GL.GL_TRIANGLES, 0, n)
                        GL.glUniform3f(loc("color"), *rgb)
                        GL.glUniform1f(loc("alpha"), a)
                        GL.glLineWidth(lw * 0.6)
                        GL.glDrawArrays(GL.GL_TRIANGLES, 0, n)
                        GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_FILL)
                elif kind == "lines":
                    if halo:
                        GL.glUniform3f(loc("color"), 0.0, 0.0, 0.0)
                        GL.glUniform1f(loc("alpha"), 0.7 * a)
                        GL.glLineWidth(lw + 3.0)
                        GL.glDrawArrays(GL.GL_LINES, 0, n)
                    GL.glUniform3f(loc("color"), *rgb)
                    GL.glUniform1f(loc("alpha"), a)
                    GL.glLineWidth(lw)
                    GL.glDrawArrays(GL.GL_LINES, 0, n)
                else:
                    if halo:
                        GL.glUniform3f(loc("color"), 0.0, 0.0, 0.0)
                        GL.glUniform1f(loc("alpha"), 0.7 * a)
                        GL.glPointSize(ps + 4.0)
                        GL.glDrawArrays(GL.GL_POINTS, 0, n)
                    GL.glUniform3f(loc("color"), *rgb)
                    GL.glUniform1f(loc("alpha"), a)
                    GL.glPointSize(ps)
                    GL.glDrawArrays(GL.GL_POINTS, 0, n)
        GL.glLineWidth(1.0)
        GL.glPointSize(1.0)
        GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_BLEND)
        GL.glUniform1f(loc("alpha"), 1.0)

    SELECT_COLOR = (1.0, 0.62, 0.15)

    def _draw_boxes(self, loc):
        """Bounding box of every shown object (box_groups: [[mesh indices]], else one per mesh)."""
        groups = getattr(self, "box_groups", None) or [[k] for k in range(len(self.model.meshes))]
        GL.glUniform1i(loc("mode"), 2)
        GL.glUniform1i(loc("hasTex"), 0)
        GL.glDisableVertexAttribArray(1)
        GL.glDisableVertexAttribArray(2)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glLineWidth(1.5)
        edges = [(0, 1), (1, 3), (3, 2), (2, 0), (4, 5), (5, 7), (7, 6), (6, 4), (0, 4), (1, 5), (2, 6), (3, 7)]
        for depth, a in ((False, 0.30), (True, 1.0)):           # faint behind the model, full in front
            (GL.glEnable if depth else GL.glDisable)(GL.GL_DEPTH_TEST)
            GL.glDepthFunc(GL.GL_LEQUAL)
            GL.glUniform1f(loc("alpha"), a)
            for ix in groups:
                ix = [k for k in ix if k not in self.hidden and k < len(self.model.meshes)]
                if not ix:
                    continue
                pts = [self.model.meshes[k].positions for k in ix if len(self.model.meshes[k].positions)]
                if not pts:
                    continue
                lo = np.min([p.min(0) for p in pts], axis=0)
                hi = np.max([p.max(0) for p in pts], axis=0)
                c = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
                sel = bool(self.selected) and set(ix) <= self.selected
                GL.glUniform3f(loc("color"), *(self.SELECT_COLOR if sel else self.line_color))
                GL.glBegin(GL.GL_LINES)
                for i, j in edges:
                    GL.glVertexAttrib3f(0, *[float(v) for v in c[i]])
                    GL.glVertexAttrib3f(0, *[float(v) for v in c[j]])
                GL.glEnd()
        GL.glLineWidth(1.0)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_BLEND)
        GL.glUniform1f(loc("alpha"), 1.0)
        GL.glEnableVertexAttribArray(0)

    def _draw_collision(self, loc):
        """The collision shapes as green wire, faint where behind the model (Unreal's collision colour)."""
        GL.glUniform1i(loc("mode"), 2)
        GL.glUniform1i(loc("hasTex"), 0)
        GL.glDisableVertexAttribArray(1)
        GL.glDisableVertexAttribArray(2)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glLineWidth(1.5)
        seg = np.ascontiguousarray(self.collision_lines.reshape(-1, 3), np.float32)
        GL.glUniform3f(loc("color"), 0.35, 1.0, 0.45)
        for depth, a in ((False, 0.35), (True, 1.0)):
            (GL.glEnable if depth else GL.glDisable)(GL.GL_DEPTH_TEST)
            GL.glDepthFunc(GL.GL_LEQUAL)
            GL.glUniform1f(loc("alpha"), a)
            GL.glEnableVertexAttribArray(0)
            GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0, seg)
            GL.glDrawArrays(GL.GL_LINES, 0, len(seg))
        GL.glLineWidth(1.0)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_BLEND)
        GL.glUniform1f(loc("alpha"), 1.0)

    def _draw_selection(self, loc, groups, bind_mesh):
        """The selected object: an orange tint on its faces and its outline, faint where hidden."""
        if not groups:
            return
        GL.glUniform1i(loc("mode"), 2)
        GL.glUniform1i(loc("hasTex"), 0)
        GL.glUniform3f(loc("color"), *self.SELECT_COLOR)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glDepthFunc(GL.GL_LEQUAL)
        GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glPolygonOffset(-1.0, -2.0)
        for depth, a in ((False, 0.10), (True, 0.28)):          # faces: faint through the model, clearer in front
            (GL.glEnable if depth else GL.glDisable)(GL.GL_DEPTH_TEST)
            GL.glUniform1f(loc("alpha"), a)
            for g in groups:
                bind_mesh(g)
                GL.glDrawElements(GL.GL_TRIANGLES, g["count"], GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
        GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glDisableVertexAttribArray(1)
        GL.glDisableVertexAttribArray(2)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
        GL.glLineWidth(2.0)
        for depth, a in ((False, 0.35), (True, 1.0)):           # outline and creases
            (GL.glEnable if depth else GL.glDisable)(GL.GL_DEPTH_TEST)
            GL.glUniform1f(loc("alpha"), a)
            for g in groups:
                if g["edges"]:
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, g["edges"])
                    GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
                    GL.glDrawArrays(GL.GL_LINES, 0, g["ecount"])
        GL.glLineWidth(1.0)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_BLEND)
        GL.glUniform1f(loc("alpha"), 1.0)
        GL.glEnableVertexAttribArray(0)

    def pick(self, x, y):
        """Index of the nearest shown mesh under the pixel (x, y) (physical pixels), or None."""
        h = self.ray_hit(x, y)
        return h[0] if h else None

    def ray_hit(self, x, y, skip_locked=True):
        """What is under the pixel (x, y) (physical pixels): (mesh index, point, the hit triangle's
        three corners) in model space, or None."""
        if self.model is None or not getattr(self, "_last", None):
            return None
        proj, view, W, H = self._last
        try:
            inv = np.linalg.inv(proj @ view @ self.model_matrix())
        except np.linalg.LinAlgError:
            return None
        nx, ny = x / W * 2 - 1, 1 - y / H * 2
        a = inv @ np.array([nx, ny, -1.0, 1.0])
        b = inv @ np.array([nx, ny, 1.0, 1.0])
        o = a[:3] / a[3]
        d = b[:3] / b[3] - o
        d /= np.linalg.norm(d) or 1.0
        best, best_t = None, np.inf
        for k, me in enumerate(self.model.meshes):
            if k in self.hidden or (skip_locked and k in getattr(self, "pick_skip", ())) or not len(me.indices):
                continue
            P = me.positions
            lo, hi = P.min(0), P.max(0)
            with np.errstate(divide="ignore", invalid="ignore"):   # ray against the box first
                t1, t2 = (lo - o) / d, (hi - o) / d
            tn = np.nanmax(np.minimum(t1, t2))
            tf = np.nanmin(np.maximum(t1, t2))
            if not (tf >= max(tn, 0) and tn < best_t):
                continue
            tri = me.indices.reshape(-1, 3)
            for s in range(0, len(tri), 400_000):
                T = tri[s:s + 400_000]
                v0 = P[T[:, 0]].astype(np.float64)
                e1 = P[T[:, 1]] - v0
                e2 = P[T[:, 2]] - v0
                pv = np.cross(d, e2)
                det = np.einsum("ij,ij->i", e1, pv)
                ok = np.abs(det) > 1e-12
                inv_det = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
                tv = o - v0
                u = np.einsum("ij,ij->i", tv, pv) * inv_det
                qv = np.cross(tv, e1)
                v = (qv @ d) * inv_det
                tt = np.einsum("ij,ij->i", e2, qv) * inv_det
                hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (tt > 1e-9)
                if hit.any():
                    tmin = float(tt[hit].min())
                    if tmin < best_t:
                        j = int(np.flatnonzero(hit)[np.argmin(tt[hit])])
                        best, best_t = k, tmin
                        best_tri = P[T[j]].astype(np.float64)
                        self.last_hit_tri = s + j          # the triangle's index in its mesh
        if best is None:
            return None
        return best, o + d * best_t, best_tri

    def _release(self):
        bufs, texs = self.to_delete
        bufs.extend(v for _, v, _, _ in self._check_gpu if v)
        self._check_gpu = []
        self.check_hl = []
        for g in self.gpu:
            bufs.extend(b for b in (g["pos"], g["nrm"], g["uv"], g["idx"], g.get("edges", 0), g.get("wire", 0)) if b)
            bufs.extend(b for b in g.get("uvs", []) if b)
        texs.extend(t for d in self.textures.values() for t in d.values())
        if self.grid:
            bufs.append(self.grid[0])
        self.gpu, self.textures, self.grid = [], {}, None

    def _checker_tex(self, _cells=None):
        """GL texture of the UV checker with the current options (made again when they change)."""
        import checker
        if not hasattr(self, "_checkers"):
            self._checkers = {}
        k = checker.key()
        t = self._checkers.get(k)
        if t:
            return t
        old = [v for v in self._checkers.values() if v]
        if old:
            GL.glDeleteTextures(old)
        self._checkers = {}
        cells = k
        img = checker.image()
        t = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, t)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        h, w = img.shape[:2]
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE,
                        ctypes.c_void_p(img.ctypes.data))
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)
        self._checkers[cells] = t
        return t

    def _picture_tex(self, path):
        """GL texture of a temporary picture (one at a time; replaced when another is chosen)."""
        cur = getattr(self, "_pic", None)
        if cur and cur[0] == path:
            return cur[1]
        if cur and cur[1]:
            GL.glDeleteTextures([cur[1]])
        self._pic = (path, 0)
        from model3d import _load_image_file
        img = _load_image_file(path)
        if img is None:
            return 0
        img = np.ascontiguousarray(img)
        t = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, t)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        h, w = img.shape[:2]
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE,
                        ctypes.c_void_p(img.ctypes.data))
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)
        self._pic = (path, t)
        return t

    def _uv_buffer(self, g):
        """The UV buffer of the chosen UV set (meshes with fewer sets use their last one)."""
        if not g["uv"]:
            return 0
        sets = [g["uv"]] + g.get("uvs", [])
        return sets[min(max(0, getattr(self, "uv_set", 0)), len(sets) - 1)]

    def picture_name(self):
        """The temporary picture shown on the model (also as the PBR base colour), or None."""
        if not self.use_textures:
            return None
        if self.map_name.startswith(PICTURE_PREFIX):
            return self.map_name[len(PICTURE_PREFIX):]
        pb = getattr(self, "pbr_base_map", None)
        if pb and pb.startswith(PICTURE_PREFIX) and self.pbr_on() and not getattr(self, "pbr_maps_off", False):
            return pb[len(PICTURE_PREFIX):]
        return None

    def showing_picture(self):
        return self.picture_name() is not None

    def _material_texture(self, mi):
        """(GL texture or None, colour factor) for a material with the chosen map."""
        mat = self.model.materials[mi]
        base = getattr(self, "shade_color", None) or mat.color      # the colour where no texture is shown
        if not self.use_textures:
            return None, base
        if self.map_name.startswith(CHECKER_PREFIX):
            return self._checker_tex(), (1.0, 1.0, 1.0)
        if self.map_name.startswith(PICTURE_PREFIX):
            return (self._picture_tex(self.map_name[len(PICTURE_PREFIX):]) or None), (1.0, 1.0, 1.0)
        name = "Base colour" if self.map_name.startswith("__pbr") else self.map_name
        tex = self.textures.get(mi, {}).get(name)
        if name != "Base colour":
            return tex, ((1.0, 1.0, 1.0) if tex else (0.5, 0.5, 0.5))   # data maps: no colour tint
        return tex, (mat.color if tex else base)

    def model_matrix(self):
        return Z_UP_TO_Y_UP if self.z_up else np.identity(4, np.float32)

    def world_bounds(self):
        m = self.model
        pb = getattr(self, "pose_bounds", None)      # an animated model: as it is posed now
        bmin, bmax = (pb[0], pb[1]) if pb is not None else (m.bmin, m.bmax)
        c = np.array([[x, y, z, 1] for x in (bmin[0], bmax[0]) for y in (bmin[1], bmax[1])
                      for z in (bmin[2], bmax[2])], np.float32)
        w = (self.model_matrix() @ c.T).T[:, :3]
        return w.min(axis=0), w.max(axis=0)

    def visible_bounds(self):
        """World bounds of the meshes that are shown (all of them when none is hidden)."""
        m = self.model
        if not self.hidden:
            return self.world_bounds()
        shown = [me.positions for k, me in enumerate(m.meshes) if k not in self.hidden and len(me.positions)]
        if not shown:
            return self.world_bounds()
        lo = np.min([s.min(0) for s in shown], axis=0)
        hi = np.max([s.max(0) for s in shown], axis=0)
        c = np.array([[x, y, z, 1] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], np.float32)
        w = (self.model_matrix() @ c.T).T[:, :3]
        return w.min(axis=0), w.max(axis=0)

    def bounds_of(self, idx):
        """World bounds of some meshes (as they stand now – moved, posed); None if none has points."""
        m = self.model
        pts = [m.meshes[k].positions for k in idx if k < len(m.meshes) and len(m.meshes[k].positions)]
        if not pts:
            return None
        lo = np.min([s.min(0) for s in pts], axis=0)
        hi = np.max([s.max(0) for s in pts], axis=0)
        c = np.array([[x, y, z, 1] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], np.float32)
        w = (self.model_matrix() @ c.T).T[:, :3]
        return w.min(axis=0), w.max(axis=0)

    def fit(self):
        if self.model is None:
            return
        lo, hi = self.visible_bounds()
        self.target = (lo + hi) / 2.0
        self.radius = max(1e-6, float(np.linalg.norm(hi - lo)) / 2)
        self.dist = self.radius / math.sin(math.radians(self.FOV) / 2) * 1.05
        self.yaw, self.pitch = math.radians(35), math.radians(20)
        self._grid_dirty = True

    def toggle_up(self):
        """Z-up on / off: the model turns, the camera keeps its angle and zoom and looks at the same point of
        the model (no jump back to the default view)."""
        if self.model is None:
            self.z_up = not self.z_up
            return
        p = np.linalg.inv(self.model_matrix()) @ np.append(np.asarray(self.target, np.float64), 1.0)
        self.z_up = not self.z_up
        self.target = (np.asarray(self.model_matrix(), np.float64) @ p)[:3]
        self._grid_dirty = True

    # ---------- camera ----------
    def orbit(self, dx, dy):
        if self.ortho and self.ortho_auto:          # turned away from a Front / Top … view: perspective again
            self.ortho = self.ortho_auto = False
        self.yaw -= dx * 0.008
        self.pitch = max(-1.55, min(1.55, self.pitch + dy * 0.008))

    def pan(self, dx, dy, height):
        k = 2 * self.dist * math.tan(math.radians(self.FOV) / 2) / max(1, height)
        view = self._view()
        right, up = view[0, :3], view[1, :3]
        self.target = self.target - right * dx * k + up * dy * k

    def zoom(self, steps):
        self.dist = max(self.radius * 0.02, self.dist * (0.85 ** steps))

    def _eye(self):
        cp = math.cos(self.pitch)
        return self.target + self.dist * np.array([cp * math.sin(self.yaw), math.sin(self.pitch),
                                                   cp * math.cos(self.yaw)])

    def _view(self):
        return _look_at(self._eye().astype(np.float64), self.target.astype(np.float64),
                        np.array([0, 1.0, 0]))

    def axis_length(self):
        return self.radius * 0.7

    def _project(self, p_model):
        """Model-space point -> (x, y) in physical pixels, or None if behind the camera."""
        if not getattr(self, "_last", None):
            return None
        proj, view, W, H = self._last
        c = proj @ view @ self.model_matrix() @ np.array([p_model[0], p_model[1], p_model[2], 1.0])
        if c[3] <= 1e-9:
            return None
        return (c[0] / c[3] * 0.5 + 0.5) * W, (1 - (c[1] / c[3] * 0.5 + 0.5)) * H

    def paint_cam_note(self, painter, y):
        """The camera note (CAMERA 3, FRONT · ORTHOGRAPHIC) at y – below the other notes and the info box, so
        those don't jump when it comes and goes."""
        # the camera note, with ORTHOGRAPHIC added or taken out as the view is now (it may change meanwhile)
        cn = (getattr(self, "cam_note", "") or "").replace("  ·  ORTHOGRAPHIC", "")
        if self.ortho:
            if not cn:
                cn = "ORTHOGRAPHIC"
            elif "  –  kept" in cn:
                cn = cn.replace("  –  kept", "  ·  ORTHOGRAPHIC  –  kept")
            else:
                cn += "  ·  ORTHOGRAPHIC"
        notes = ([("CAMERA LOCKED  –  Alt+L", True)] if self.cam_locked else []) + ([(cn, False)] if cn else [])
        if not notes:
            return
        from PySide6 import QtCore, QtGui
        f = QtGui.QFont(painter.font())
        f.setBold(True)
        f.setPointSizeF(9)
        painter.setFont(f)
        fm = QtGui.QFontMetrics(f)
        for txt, lock in notes:
            r = QtCore.QRectF(10, y, fm.horizontalAdvance(txt) + 16, fm.height() + 8)
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(140, 60, 20, 220) if lock else QtGui.QColor(30, 70, 120, 210))
            painter.drawRoundedRect(r, 4, 4)
            painter.setPen(QtGui.QColor(255, 220, 180) if lock else QtGui.QColor(200, 225, 255))
            painter.drawText(r, QtCore.Qt.AlignCenter, txt)
            y += r.height() + 4

    def _paint_box_sizes(self, painter, dpr):
        """In the bounding box modes: width / height / depth along X, Y, Z next to the box edges
        (the selected objects; else every object when there are few; else the whole model)."""
        from PySide6 import QtCore, QtGui
        if self.display not in (5, 6) or self.model is None:
            return
        fmt = getattr(self, "length_text", None) or (lambda v: f"{v:.4g}")
        groups = getattr(self, "box_groups", None) or [[k] for k in range(len(self.model.meshes))]
        groups = [[k for k in g if k not in self.hidden] for g in groups]
        groups = [g for g in groups if g]
        sel = [g for g in groups if set(g) <= self.selected] if self.selected else []
        if sel:                       # the selected objects – if the selection is hidden, the shown ones again
            groups = sel
        elif len(groups) > 8:
            groups = [[k for g in groups for k in g]]
        f = painter.font()
        f2 = QtGui.QFont(f)
        f2.setPointSizeF(8.5)
        f2.setBold(True)
        painter.setFont(f2)
        fm = QtGui.QFontMetrics(f2)
        for g in groups[:40]:
            pts = [self.model.meshes[k].positions for k in g if len(self.model.meshes[k].positions)]
            if not pts:
                continue
            lo = np.min([p.min(0) for p in pts], axis=0).astype(np.float64)
            hi = np.max([p.max(0) for p in pts], axis=0).astype(np.float64)
            c = (lo + hi) / 2
            # the edge of each axis that sits nearest the camera (of the four parallel ones)
            eye_m = np.linalg.inv(self.model_matrix())[:3, :3] @ self._eye()
            for i in range(3):
                j, k = (i + 1) % 3, (i + 2) % 3
                best = None
                for a in (lo[j], hi[j]):
                    for b in (lo[k], hi[k]):
                        q = np.empty(3)
                        q[i], q[j], q[k] = c[i], a, b
                        dist = float(np.linalg.norm(q - eye_m))
                        if best is None or dist < best[0]:
                            best = (dist, q)
                s = self._project(best[1])
                if not s:
                    continue
                txt = f"{'XYZ'[i]} {fmt(float(hi[i] - lo[i]))}"
                x, y = s[0] / dpr, s[1] / dpr
                r = QtCore.QRectF(x - fm.horizontalAdvance(txt) / 2 - 5, y - fm.height() / 2 - 2,
                                  fm.horizontalAdvance(txt) + 10, fm.height() + 4)
                painter.setPen(QtCore.Qt.NoPen)
                painter.setBrush(QtGui.QColor(18, 18, 20, 190))
                painter.drawRoundedRect(r, 3, 3)
                col = AXIS_COLORS[i]
                painter.setPen(QtGui.QColor(int(col[0] * 255), int(col[1] * 255), int(col[2] * 255)))
                painter.drawText(r, QtCore.Qt.AlignCenter, txt)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.setFont(f)

    MEASURE_COLOR = (255, 214, 60)

    def nearest_vertex(self, x, y, max_px, skip=()):
        """The shown vertex nearest to the pixel (x, y) on screen, within max_px (physical pixels), or None.
        Used at the model's outline, where the cursor is just off the surface."""
        if self.model is None or not getattr(self, "_last", None):
            return None
        proj, view, W, H = self._last
        M = proj @ view @ self.model_matrix()
        best, bd = None, max_px * max_px
        for k, me in enumerate(self.model.meshes):
            if k in self.hidden or k in skip or not len(me.positions):
                continue
            P = me.positions.astype(np.float64)
            c = P @ M[:3, :3].T + M[:3, 3]
            w = P @ M[3, :3] + M[3, 3]
            ok = w > 1e-9
            if not ok.any():
                continue
            sx = (c[:, 0] / np.where(ok, w, 1) * 0.5 + 0.5) * W
            sy = (1 - (c[:, 1] / np.where(ok, w, 1) * 0.5 + 0.5)) * H
            d2 = np.where(ok, (sx - x) ** 2 + (sy - y) ** 2, np.inf)
            j = int(np.argmin(d2))
            if d2[j] < bd:
                best, bd = P[j].copy(), float(d2[j])
        return best

    def measure_text(self, a, b):
        fmt = getattr(self, "length_fmt", None) or (lambda v: f"{v:.4g}")
        d = np.asarray(b, np.float64) - np.asarray(a, np.float64)
        return fmt(float(np.linalg.norm(d))), "   ".join(f"{ax} {fmt(abs(float(v)))}" for ax, v in zip("XYZ", d))

    def path_info(self, pth):
        """Lengths of a measured path; for a closed one also its area (and whether it is flat)."""
        fmt = getattr(self, "length_fmt", None) or (lambda v: f"{v:.4g}")
        afmt = getattr(self, "area_fmt", None) or (lambda v: f"{v:.4g} units²")
        P = np.asarray(pth["pts"], np.float64)
        Q = np.vstack([P, P[:1]]) if pth["closed"] else P
        L = np.linalg.norm(np.diff(Q, axis=0), axis=1)
        out = {"segs": [fmt(float(v)) for v in L], "total": fmt(float(L.sum())), "flat": True,
               "axes": self.measure_text(P[0], P[-1])[1] if len(P) > 1 else ""}
        if pth["closed"] and len(P) >= 3:
            c = P.mean(0)
            va = 0.5 * np.cross(P - c, np.roll(P, -1, axis=0) - c).sum(0)     # vector area
            A = float(np.linalg.norm(va))
            out["area"] = afmt(A)
            out["area_value"] = A
            n = va / A if A > 0 else np.array([0, 1.0, 0])
            off = np.abs((P - c) @ n).max() if A > 0 else 0.0
            out["flat"] = bool(off <= 0.02 * max(float(L.sum()), 1e-12))
            out["centre"] = c
        return out

    def _paint_measures(self, painter, dpr, scale=1.0, live=True):
        """Tape measures: lines between the points with their lengths; closed ones with their area."""
        from PySide6 import QtCore, QtGui
        if not getattr(self, "measures_shown", True):
            return
        paths = [(p_, False) for p_ in (getattr(self, "measures", []) or [])]
        cur = getattr(self, "measure_path", None) if live else None
        hov = getattr(self, "measure_hover", None) if live else None
        if cur is not None:
            paths.append((cur, True))
        if not paths and hov is None:
            return
        col = QtGui.QColor(*self.MEASURE_COLOR)
        dark = QtGui.QColor(0, 0, 0, 170)
        grey = QtGui.QColor(215, 217, 222)
        f0 = painter.font()
        f = QtGui.QFont(f0)
        f.setBold(True)
        f.setPointSizeF(9.5 * scale)
        f2 = QtGui.QFont(f0)
        f2.setBold(False)
        f2.setPointSizeF(8 * scale)

        def scr(p):
            s = self._project(p)
            return QtCore.QPointF(s[0] / dpr, s[1] / dpr) if s else None

        def dot(c, r=4.0):
            painter.setPen(QtGui.QPen(dark, 2))
            painter.setBrush(col)
            painter.drawEllipse(c, r * scale, r * scale)

        def line(a, b, dashed=False):
            painter.setPen(QtGui.QPen(dark, 5 * scale, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
            painter.drawLine(a, b)
            painter.setPen(QtGui.QPen(col, 2 * scale, QtCore.Qt.DashLine if dashed else QtCore.Qt.SolidLine,
                                      QtCore.Qt.RoundCap))
            painter.drawLine(a, b)
        for pth, drawing in paths:
            pts = list(pth["pts"])
            S = [scr(p) for p in pts]
            if any(s is None for s in S):
                continue
            closed = pth["closed"]
            info = self.path_info(pth) if len(pts) > 1 else None
            if closed and len(S) >= 3:                     # the area: lightly filled
                poly = QtGui.QPolygonF(S)
                painter.setPen(QtCore.Qt.NoPen)
                painter.setBrush(QtGui.QColor(col.red(), col.green(), col.blue(), 45))
                painter.drawPolygon(poly)
            n = len(S)
            pairs = [(k, (k + 1) % n) for k in range(n if closed else n - 1)]
            for i, j in pairs:
                line(S[i], S[j])
            for c in S:
                dot(c)
            # labels: each part's length (the X / Y / Z split only for a single line)
            for idx, (i, j) in enumerate(pairs):
                mid = (S[i] + S[j]) / 2
                painter.setFont(f if len(pairs) == 1 else f2)
                _tag(painter, mid.x() + 8 * scale, mid.y() - 10 * scale, info["segs"][idx],
                     col if len(pairs) == 1 else grey)
                if len(pairs) == 1:
                    painter.setFont(f2)
                    _tag(painter, mid.x() + 8 * scale, mid.y() + 8 * scale, info["axes"], grey)
            if closed and info and "area" in info:
                c = scr(info["centre"])
                if c:
                    painter.setFont(f)
                    txt = ("≈ " if not info["flat"] else "") + info["area"]
                    _tag(painter, c.x() - 30 * scale, c.y() - 10 * scale, txt, col)
                    painter.setFont(f2)
                    _tag(painter, c.x() - 30 * scale, c.y() + 8 * scale, "perimeter " + info["total"], grey)
            elif len(pairs) > 1:
                painter.setFont(f)
                _tag(painter, S[-1].x() + 10 * scale, S[-1].y() + 6 * scale, "total " + info["total"], col)
            if drawing and hov is not None:              # the next part, from the last point to the cursor
                h = scr(hov[0])
                if h is not None:
                    line(S[-1], h, dashed=True)
                    a_t, _ax = self.measure_text(pts[-1], hov[0])
                    painter.setFont(f2)
                    mid = (S[-1] + h) / 2
                    _tag(painter, mid.x() + 8 * scale, mid.y() - 10 * scale, a_t, col)
        if hov is not None:                       # where the next click lands
            c = scr(hov[0])
            if c is not None:
                painter.setBrush(QtCore.Qt.NoBrush)
                for pen in (QtGui.QPen(dark, 4), QtGui.QPen(col, 2)):
                    painter.setPen(pen)
                    if hov[1]:                    # on a corner: a square
                        painter.drawRect(QtCore.QRectF(c.x() - 6 * scale, c.y() - 6 * scale, 12 * scale, 12 * scale))
                    else:
                        painter.drawEllipse(c, 6 * scale, 6 * scale)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.setFont(f0)

    def _paint_notes3d(self, painter, dpr, w, h):
        """Notes on the model: yellow notes with a pointer to their point / object; frame notes in the corner."""
        from PySide6 import QtCore, QtGui
        fn = getattr(self, "notes3d_fn", None)
        items = fn() if fn else []
        if not items:
            return
        W, H = float(w), float(h)                         # logical pixels (the overlay painter)
        f0 = painter.font()
        f = QtGui.QFont(f0)
        f.setBold(False)
        f.setPointSizeF(9.0)
        fb = QtGui.QFont(f)
        fb.setBold(True)
        fm, fmb = QtGui.QFontMetrics(f), QtGui.QFontMetrics(fb)
        maxw = 240
        boxes = []                                         # placed boxes, so notes do not cover each other

        def box(x, y, head, text, done):
            tr = fm.boundingRect(QtCore.QRect(0, 0, maxw - 16, 2000), QtCore.Qt.TextWordWrap, text)
            bw = max(tr.width(), fmb.horizontalAdvance(head)) + 16
            bw = min(maxw, bw)
            bh = tr.height() + fmb.height() + 10
            return QtCore.QRectF(x, y, bw, bh)

        def draw(rect, head, text, done):
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(0, 0, 0, 90))
            painter.drawRoundedRect(rect.translated(2, 2), 4, 4)
            painter.setBrush(QtGui.QColor(255, 216, 74, 130 if done else 240))
            painter.drawRoundedRect(rect, 4, 4)
            painter.setFont(fb)
            painter.setPen(QtGui.QColor(70, 55, 0))
            painter.drawText(rect.adjusted(8, 4, -8, 0), QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop,
                             fmb.elidedText(head, QtCore.Qt.ElideRight, int(rect.width() - 16)))
            painter.setFont(f)
            painter.setPen(QtGui.QColor(25, 20, 0))
            painter.drawText(rect.adjusted(8, 4 + fmb.height() + 1, -8, -4), QtCore.Qt.TextWordWrap, text)

        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        cf = getattr(self, "corner_top_fn", None)
        y_corner = float(cf()) if cf else 10.0
        for kind, anchor, head, text, done in items:
            if kind == "frame":                           # the frame's notes: top-right, like the sequence notes
                rect = box(0, 0, head, text, done)
                rect.moveTo(W - rect.width() - 12, y_corner)
                draw(rect, head, text, done)
                y_corner += rect.height() + 6
                continue
            s_ = self._project(anchor)
            if not s_:
                continue
            ax, ay = s_[0] / dpr, s_[1] / dpr
            if not (-50 <= ax <= W + 50 and -50 <= ay <= H + 50):
                continue
            rect = box(ax + 36, ay - 64, head, text, done)
            if rect.right() > W - 6:                       # no room on the right: the note goes left
                rect.moveRight(ax - 36)
            rect.moveTop(max(6.0, min(rect.top(), H - rect.height() - 6)))
            for _ in range(12):                             # step down past notes already drawn
                hit = next((b_ for b_ in boxes if b_.adjusted(-4, -4, 4, 4).intersects(rect)), None)
                if hit is None:
                    break
                rect.moveTop(hit.bottom() + 6)
            boxes.append(rect)
            tip = QtCore.QPointF(rect.left() if rect.left() > ax else rect.right(), rect.top() + rect.height() / 2)
            col = QtGui.QColor(255, 216, 74, 150 if done else 255)
            painter.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 160), 4, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
            painter.drawLine(QtCore.QPointF(ax, ay), tip)
            painter.setPen(QtGui.QPen(col, 2, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
            painter.drawLine(QtCore.QPointF(ax, ay), tip)
            painter.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 200), 2))
            painter.setBrush(col)
            if kind == "point":
                painter.drawEllipse(QtCore.QPointF(ax, ay), 4.5, 4.5)
            else:                                          # an object: a small diamond on its top
                painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(ax, ay - 6), QtCore.QPointF(ax + 6, ay),
                                                     QtCore.QPointF(ax, ay + 6), QtCore.QPointF(ax - 6, ay)]))
            draw(rect, head, text, done)
        painter.setFont(f0)

    def _paint_pivots(self, painter, dpr):
        """Small X / Y / Z tripods at the pivots (model space points)."""
        from PySide6 import QtCore, QtGui
        marks = getattr(self, "pivot_marks", None)
        if not marks:
            return
        L = 26.0
        z = self._project([0.0, 0.0, 0.0])                     # the world's 0, 0, 0 on screen
        f = painter.font()
        f.setBold(False)
        f.setPointSizeF(8.5)
        painter.setFont(f)
        for mk in marks:
            p, label = mk[0], mk[1]
            F = mk[2] if len(mk) > 2 and mk[2] is not None else None     # turned pivot: its own axes
            o = self._project(p)
            if not o:
                continue
            ox, oy = o[0] / dpr, o[1] / dpr
            at_zero = float(np.linalg.norm(np.asarray(p, np.float64))) <= max(1e-9, self.radius * 1e-4)
            if z and not at_zero:
                # a dashed line to 0, 0, 0: Move to 0, 0, 0 brings the pivot along it to the world axes
                pen = QtGui.QPen(QtGui.QColor(255, 158, 38, 150), 1.2, QtCore.Qt.DashLine)
                painter.setPen(pen)
                painter.drawLine(QtCore.QPointF(z[0] / dpr, z[1] / dpr), QtCore.QPointF(ox, oy))
                if len(marks) == 1:              # how far the pivot is from 0, 0, 0, along each axis
                    fmt = getattr(self, "length_fmt", None) or (lambda v: f"{v:.4g}")
                    pp = np.asarray(p, np.float64)
                    parts = [f"{n} {fmt(float(v))}" for n, v in zip("XYZ", pp) if abs(v) > self.radius * 1e-4]
                    if parts:
                        fh = painter.fontMetrics().height() + 4           # right under the Pivot label
                        _tag(painter, ox + 8, oy + 6 + fh + 3, "from 0, 0, 0:  " + "   ".join(parts),
                             QtGui.QColor(255, 190, 110))
            step = self.radius * 0.05
            for i, col in enumerate(AXIS_COLORS):
                e = np.array(p, np.float64).copy()
                if F is not None:
                    e += np.asarray(F, np.float64)[:, i] * step
                else:
                    e[i] += step
                q = self._project(e)
                if not q:
                    continue
                dx, dy = q[0] / dpr - ox, q[1] / dpr - oy
                ln = math.hypot(dx, dy)
                if ln < 1e-6:
                    continue
                painter.setPen(QtGui.QPen(QtGui.QColor(int(col[0] * 255), int(col[1] * 255), int(col[2] * 255)), 2.2))
                painter.drawLine(QtCore.QPointF(ox, oy), QtCore.QPointF(ox + dx / ln * L, oy + dy / ln * L))
            painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255), 1.5))
            painter.setBrush(QtGui.QColor(255, 158, 38))
            painter.drawEllipse(QtCore.QPointF(ox, oy), 6.0, 6.0)
            painter.setBrush(QtCore.Qt.NoBrush)
            if label and label != "pivot":
                painter.setPen(QtGui.QColor(230, 230, 230))
                painter.drawText(QtCore.QPointF(ox + 7, oy + 14), label)
            elif label == "pivot":
                _tag(painter, ox + 8, oy + 6, "Pivot  (at 0, 0, 0)" if at_zero else "Pivot", QtGui.QColor(255, 190, 110))

    def _paint_selection_label(self, painter, w, h, dpr):
        """The selected object's name in a small orange tag above it (kept inside the view)."""
        from PySide6 import QtCore, QtGui
        name = getattr(self, "selected_label", "")
        sel = [k for k in self.selected if k not in self.hidden and k < len(self.model.meshes)]
        if not name or not sel:
            return
        lo = np.min([self.model.meshes[k].positions.min(0) for k in sel], axis=0)
        hi = np.max([self.model.meshes[k].positions.max(0) for k in sel], axis=0)
        pts = [self._project((x, y, z)) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        pts = [q for q in pts if q]
        if not pts:
            return
        xs = [q[0] / dpr for q in pts]
        ys = [q[1] / dpr for q in pts]
        f = painter.font()
        f2 = QtGui.QFont(f)
        f2.setBold(True)
        f2.setPointSizeF(9)
        painter.setFont(f2)
        fm = QtGui.QFontMetrics(f2)
        tw, th = fm.horizontalAdvance(name) + 14, fm.height() + 6
        x = (min(xs) + max(xs)) / 2 - tw / 2
        y = min(ys) - th - 8
        x = max(6, min(x, w - tw - 6))
        y = max(40, min(y, h - th - 40))
        r = QtCore.QRectF(x, y, tw, th)
        painter.setPen(QtGui.QPen(QtGui.QColor(255, 158, 38), 1.2))
        painter.setBrush(QtGui.QColor(20, 20, 22, 200))
        painter.drawRoundedRect(r, 4, 4)
        painter.setPen(QtGui.QColor(255, 178, 80))
        painter.drawText(r, QtCore.Qt.AlignCenter, name)
        painter.setFont(f)

    def paint_overlay(self, painter, w, h, dpr, gizmo=True, scale=1.0):
        """2D overlay with QPainter (logical pixels): axis labels, grid info and the corner gizmo.
        gizmo=False draws only the axis labels (for saved images)."""
        from PySide6 import QtCore, QtGui
        if self.model is None or not getattr(self, "_last", None):
            return
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        f = painter.font()
        f.setBold(True)
        f.setPointSizeF(9 * scale)
        painter.setFont(f)
        qc = [QtGui.QColor(int(r * 255), int(g * 255), int(b * 255)) for r, g, b in AXIS_COLORS]
        if self.show_axes:
            L = self.axis_length() * 1.08
            for i, name in enumerate("XYZ"):
                e = [0.0, 0.0, 0.0]
                e[i] = L
                p = self._project(e)
                if p:
                    painter.setPen(qc[i])
                    painter.drawText(QtCore.QPointF(p[0] / dpr - 4 * scale, p[1] / dpr + 4 * scale), name)
            o0 = self._project([0.0, 0.0, 0.0])
            marks = getattr(self, "pivot_marks", None) or []
            piv_here = any(float(np.linalg.norm(np.asarray(mp, np.float64))) <= max(1e-9, self.radius * 1e-4)
                           for mp, *_r in marks)
            if o0 and not piv_here:          # the long axes are the world's: say so where they meet
                f0 = painter.font()
                f0.setBold(False)
                f0.setPointSizeF(8.5 * scale)
                painter.setFont(f0)
                _tag(painter, o0[0] / dpr + 6 * scale, o0[1] / dpr - 22 * scale, "World 0, 0, 0",
                     QtGui.QColor(215, 217, 222))
                painter.setFont(f)
        self._paint_measures(painter, dpr, scale, live=gizmo)
        if not gizmo:
            return
        self._paint_box_sizes(painter, dpr)
        self._paint_selection_label(painter, w, h, dpr)
        self._paint_pivots(painter, dpr)
        self._paint_notes3d(painter, dpr, w, h)
        if self.overlay_cb:
            self.overlay_cb(painter, dpr)
        notes = []
        self.notes_bottom = 0
        self.frozen_rect = None
        if getattr(self, "frozen_note", ""):
            notes.append(self.frozen_note)
        cn = getattr(self, "cam_note", "")
        if cn:                                 # "CAMERA 3": shown until the camera moves
            st = getattr(self, "cam_note_state", None)
            now = (self.yaw, self.pitch, self.dist, *np.asarray(self.target, np.float64))
            if st is not None and max(abs(a_ - b_) for a_, b_ in zip(st, now)) > 1e-6 * max(1.0, abs(self.dist)):
                self.cam_note = cn = ""                # drawn by paint_cam_note, below the info box
        if self.showing_picture():           # warn: this is not what the model really looks like
            import os
            notes.append(f"TEMPORARY PICTURE: {os.path.basename(self.picture_name())}"
                         "  –  not one of the model's maps")
        fn = getattr(self, "lod_note_fn", None)      # a LOD other than LOD0 is shown
        lod_note = fn() if fn else ""
        if lod_note:
            notes.insert(0, lod_note)
        if self.hidden and getattr(self, "hidden_note", "") and not lod_note:
            notes.append(self.hidden_note)  # not every object is shown
        if notes:
            f3 = painter.font()
            f3.setBold(True)
            f3.setPointSizeF(9)
            painter.setFont(f3)
            fm = QtGui.QFontMetrics(f3)
            y = 10
            for txt in notes:
                frozen = txt == getattr(self, "frozen_note", None)
                camn = txt == cn and bool(cn)
                r = QtCore.QRectF(10, y, fm.horizontalAdvance(txt) + 16, fm.height() + (14 if frozen else 8))
                painter.setPen(QtCore.Qt.NoPen)
                painter.setBrush(QtGui.QColor(120, 40, 20, 220) if frozen else
                                 QtGui.QColor(30, 70, 120, 210) if camn else QtGui.QColor(0, 0, 0, 170))
                painter.drawRoundedRect(r, 4, 4)
                painter.setPen(QtGui.QColor(255, 225, 190) if frozen else
                               QtGui.QColor(200, 225, 255) if camn else QtGui.QColor(230, 170, 60))
                painter.drawText(r, QtCore.Qt.AlignCenter, txt)
                if frozen:
                    self.frozen_rect = (r.right() + 8, r.top(), r.height())
                y += r.height() + 6
            self.notes_bottom = y
            painter.setFont(f)
        # grid size and units, next to the corner gizmo
        if self.show_grid or self.units_note:
            f2 = painter.font()
            f2.setBold(False)
            f2.setPointSizeF(8.5)
            painter.setFont(f2)
            painter.setPen(QtGui.QColor(175, 178, 185))
            txt = (f"Grid: {self.grid_label}" if self.show_grid else "") + \
                  (("    " if self.show_grid else "") + self.units_note if self.units_note else "")
            painter.drawText(QtCore.QPointF(98, h - 14), txt)
            painter.setFont(f)
        # corner gizmo: always visible, shows how the file's axes are turned
        _, view, _, _ = self._last
        R = view[:3, :3] @ self.model_matrix()[:3, :3]
        cx, cy, ln = 46.0, h - 46.0, 30.0
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(0, 0, 0, 70))
        painter.drawEllipse(QtCore.QPointF(cx, cy), ln + 12, ln + 12)
        items = []
        for i in range(3):
            v = R[:, i]
            items.append((v[2], i, v))
        for z, i, v in sorted(items):                       # far axes first
            tip = QtCore.QPointF(cx + v[0] * ln, cy - v[1] * ln)
            neg = QtCore.QPointF(cx - v[0] * ln, cy + v[1] * ln)
            c = qc[i]
            dim = QtGui.QColor(c)
            dim.setAlpha(110)
            painter.setBrush(dim)
            painter.setPen(QtCore.Qt.NoPen)
            painter.drawEllipse(neg, 3.5, 3.5)                # negative direction: small faint dot
            painter.setPen(QtGui.QPen(c, 2.2))
            painter.drawLine(QtCore.QPointF(cx, cy), tip)
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(c)
            painter.drawEllipse(tip, 8, 8)
            painter.setPen(QtGui.QColor(20, 20, 22))
            painter.drawText(QtCore.QRectF(tip.x() - 8, tip.y() - 8, 16, 16), QtCore.Qt.AlignCenter, "XYZ"[i])

    # ---------- GL ----------
    def init_gl(self):
        p = GL.glCreateProgram()
        GL.glAttachShader(p, _compile(VERT, GL.GL_VERTEX_SHADER))
        GL.glAttachShader(p, _compile(FRAG, GL.GL_FRAGMENT_SHADER))
        GL.glBindAttribLocation(p, 0, "aPos")
        GL.glBindAttribLocation(p, 1, "aNrm")
        GL.glBindAttribLocation(p, 2, "aUV")
        GL.glLinkProgram(p)
        if not GL.glGetProgramiv(p, GL.GL_LINK_STATUS):
            raise RuntimeError(GL.glGetProgramInfoLog(p).decode(errors="replace"))
        self.prog = p

    def set_bg_picture(self, rgba):
        """Your own picture behind the model (None: none)."""
        self.bg_pic = None if rgba is None else np.ascontiguousarray(rgba, np.uint8)
        self._bg_pic_dirty = True

    def _draw_bg_picture(self, W, H):
        if getattr(self, "_pic_prog", None) is None:
            pp = GL.glCreateProgram()
            GL.glAttachShader(pp, _compile(PIC_VERT, GL.GL_VERTEX_SHADER))
            GL.glAttachShader(pp, _compile(PIC_FRAG, GL.GL_FRAGMENT_SHADER))
            GL.glBindAttribLocation(pp, 0, "aPos")
            GL.glBindAttribLocation(pp, 3, "aUV")
            GL.glLinkProgram(pp)
            if not GL.glGetProgramiv(pp, GL.GL_LINK_STATUS):
                raise RuntimeError(GL.glGetProgramInfoLog(pp).decode(errors="replace"))
            self._pic_prog = pp
            self._pic_vbo = GL.glGenBuffers(1)
        if self._bg_pic_tex is None:
            self._bg_pic_tex = GL.glGenTextures(1)
            self._bg_pic_dirty = True
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._bg_pic_tex)
        if self._bg_pic_dirty:
            img = self.bg_pic
            h, w = img.shape[:2]
            GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, img)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
            GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 4)
            self._bg_pic_dirty = False
        ih, iw = self.bg_pic.shape[:2]
        va, ia = W / max(1.0, H), iw / max(1.0, ih)
        sx = sy = 1.0                                     # the quad in NDC
        u0, v0, u1, v1 = 0.0, 0.0, 1.0, 1.0
        if self.bg_pic_mode == "fit":
            if ia > va:
                sy = va / ia
            else:
                sx = ia / va
        elif self.bg_pic_mode == "fill":
            if ia > va:
                k = va / ia
                u0, u1 = 0.5 - k / 2, 0.5 + k / 2
            else:
                k = ia / va
                v0, v1 = 0.5 - k / 2, 0.5 + k / 2
        # the first row of the picture is its top: v = 0 at the top of the quad
        q = np.array([-sx, -sy, u0, v1, sx, -sy, u1, v1, -sx, sy, u0, v0, sx, sy, u1, v0], np.float32)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glUseProgram(self._pic_prog)
        GL.glUniform1i(GL.glGetUniformLocation(self._pic_prog, "tex"), 0)
        GL.glUniform1f(GL.glGetUniformLocation(self._pic_prog, "dim"), float(self.bg_pic_dim))
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._pic_vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, q.nbytes, q, GL.GL_DYNAMIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, False, 16, ctypes.c_void_p(0))
        GL.glEnableVertexAttribArray(3)
        GL.glVertexAttribPointer(3, 2, GL.GL_FLOAT, False, 16, ctypes.c_void_p(8))
        GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 4)
        GL.glDisableVertexAttribArray(3)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)

    @staticmethod
    def _vbo(arr, target=GL.GL_ARRAY_BUFFER):
        b = GL.glGenBuffers(1)
        GL.glBindBuffer(target, b)
        GL.glBufferData(target, arr.nbytes, ctypes.c_void_p(arr.ctypes.data), GL.GL_STATIC_DRAW)
        return b

    def _upload(self):
        bufs, texs = self.to_delete
        if bufs:
            GL.glDeleteBuffers(len(bufs), bufs)
        if texs:
            GL.glDeleteTextures(texs)
        self.to_delete = ([], [])
        self.gpu = []
        for m in self.model.meshes:
            wire = None
            if getattr(m, "poly_sizes", None) is not None:   # quads: the wireframe without the diagonals
                import retopo
                s_ = retopo.sizes_of(m)
                wire = retopo.wire(m.indices, s_) if s_ is not None else None
            self.gpu.append({
                "wire": self._vbo(wire, GL.GL_ELEMENT_ARRAY_BUFFER) if wire is not None and len(wire) else 0,
                "wcount": len(wire) if wire is not None else 0,
                "pos": self._vbo(m.positions), "nrm": self._vbo(m.normals),
                "uv": self._vbo(m.uvs) if m.uvs is not None else 0,
                "uvs": [self._vbo(np.ascontiguousarray(u, np.float32)) for u in getattr(m, "uv_list", [])[1:]],
                "idx": self._vbo(m.indices, GL.GL_ELEMENT_ARRAY_BUFFER), "count": len(m.indices),
                "edges": self._vbo(m.edges) if m.edges is not None and len(m.edges) else 0,
                "ecount": len(m.edges) if m.edges is not None else 0,
                "mat": m.material})
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
        seen = {}
        for i, mat in enumerate(self.model.materials):
          maps = dict(mat.maps) if mat.maps else ({"Base colour": mat.texture} if mat.texture is not None else {})
          self.textures[i] = {}
          for mname, img in maps.items():
            if img is None:
                continue
            if id(img) in seen:
                self.textures[i][mname] = seen[id(img)]
                continue
            t = GL.glGenTextures(1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, t)
            GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
            h, w = img.shape[:2]
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE,
                            ctypes.c_void_p(img.ctypes.data))
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)
            self.textures[i][mname] = seen[id(img)] = t
        self.pending_upload = False
        self._grid_dirty = True

    def update_texture(self, mi, name, img):
        """One map of one material changed (Adjust, Make PBR maps): only it is sent to the GPU, at the next draw."""
        self.tex_updates[(mi, name)] = img

    def _upload_tex_updates(self):
        ups, self.tex_updates = self.tex_updates, {}
        for (mi, name), img in ups.items():
            if img is None:
                continue
            img = np.ascontiguousarray(img)
            h, w = img.shape[:2]
            d = self.textures.setdefault(mi, {})
            t = d.get(name)
            shared = t and any(tt == t for (m_, dd) in self.textures.items() for (n_, tt) in dd.items()
                               if (m_, n_) != (mi, name))
            if not t or shared:                       # a texture of its own (others may still use the old one)
                t = GL.glGenTextures(1)
                d[name] = t
                GL.glBindTexture(GL.GL_TEXTURE_2D, t)
                GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
                GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE,
                                ctypes.c_void_p(img.ctypes.data))
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)
            else:
                GL.glBindTexture(GL.GL_TEXTURE_2D, t)
                GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
                tw = GL.glGetTexLevelParameteriv(GL.GL_TEXTURE_2D, 0, GL.GL_TEXTURE_WIDTH)
                th = GL.glGetTexLevelParameteriv(GL.GL_TEXTURE_2D, 0, GL.GL_TEXTURE_HEIGHT)
                if (int(tw), int(th)) == (w, h):
                    GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, w, h, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE,
                                       ctypes.c_void_p(img.ctypes.data))
                else:
                    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE,
                                    ctypes.c_void_p(img.ctypes.data))
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
            GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 4)

    def _build_grid(self):
        lo, hi = self.world_bounds()
        ab = getattr(self, "anim_bounds", None)     # a walking character (root motion): the grid reaches it too
        if ab is not None:
            c = np.array([[x, y, z, 1] for x in (ab[0][0], ab[1][0]) for y in (ab[0][1], ab[1][1])
                          for z in (ab[0][2], ab[1][2])], np.float32)
            w = (self.model_matrix() @ c.T).T[:, :3]
            lo, hi = np.minimum(lo, w.min(axis=0)), np.maximum(hi, w.max(axis=0))
        animated = getattr(self, "pose_bounds", None) is not None
        if animated:                     # an animated model: the grid under it, from its rest size (it does not
            m_ = self.model              # follow the model's every move, and the world origin may be metres away)
            rc = np.array([[x, y, z, 1] for x in (m_.bmin[0], m_.bmax[0]) for y in (m_.bmin[1], m_.bmax[1])
                           for z in (m_.bmin[2], m_.bmax[2])], np.float32)
            rw = (self.model_matrix() @ rc.T).T[:, :3]
            rest_ext = float(max(np.ptp(rw[:, 0]), np.ptp(rw[:, 2])))
        if self.grid_world and not animated:   # centred on 0, 0, 0 and reaching past the model, wherever it is
            reach = max(abs(lo[0]), abs(hi[0]), abs(lo[2]), abs(hi[2]), (hi[1] - lo[1]) / 2, 1e-6)
            size = reach * 2 * 1.25
        else:
            size = max(hi[0] - lo[0], hi[2] - lo[2], rest_ext if animated else 0.0) * 1.6
            if animated:
                size *= 2.0                # room to look around the character
        if self.mpu:
            # grid cells in round real-world sizes: 1 mm, 1 cm, 10 cm, 1 m, 10 m ...
            step_m = 10 ** math.floor(math.log10(max(size * self.mpu / 10, 1e-9)))
            step = step_m / self.mpu
            from model3d import format_length
            self.grid_label = format_length(step_m)
        else:
            step = 10 ** math.floor(math.log10(max(size / 10, 1e-9)))
            self.grid_label = f"{step:g} unit" + ("" if step == 1 else "s")
        self.grid_step = step
        if self.grid_world and not animated:
            # cells sized from the model, not from how far it is from 0, 0, 0
            msize = max(hi[0] - lo[0], hi[2] - lo[2]) * 1.6
            if getattr(self, "pose_bounds", None) is not None:      # an animated model: not finer than its rest
                rb = self.model.bmax - self.model.bmin
                msize = max(msize, float(max(rb[0], rb[2])) * 1.6)
            if self.mpu:
                step_m = 10 ** math.floor(math.log10(max(msize * self.mpu / 10, 1e-9)))
                step = step_m / self.mpu
                from model3d import format_length
                self.grid_label = format_length(step_m)
            else:
                step = 10 ** math.floor(math.log10(max(msize / 10, 1e-9)))
                self.grid_label = f"{step:g} unit" + ("" if step == 1 else "s")
            self.grid_step = step
            n = int(math.ceil(size / step / 2))
            n = min(n, 400)                         # a model far from 0: at most 800 cells across
            cx = cz = 0.0
            y = 0.0
        else:
            n = int(math.ceil(size / step / 2))
            if animated:                   # under the character (not the camera target), on its rest floor
                cx = round(((lo[0] + hi[0]) / 2) / step) * step
                cz = round(((lo[2] + hi[2]) / 2) / step) * step
                y = float(rw[:, 1].min())
            else:                          # under the shown objects (not under where the camera looks)
                vlo, vhi = self.visible_bounds()
                cx = round(((vlo[0] + vhi[0]) / 2) / step) * step
                cz = round(((vlo[2] + vhi[2]) / 2) / step) * step
                y = vlo[1]
        lines = []
        for k in range(-n, n + 1):
            lines += [(cx + k * step, y, cz - n * step), (cx + k * step, y, cz + n * step),
                      (cx - n * step, y, cz + k * step), (cx + n * step, y, cz + k * step)]
        arr = np.array(lines, np.float32)
        if self.grid:
            self.to_delete[0].append(self.grid[0])
        self.grid = (self._vbo(arr), len(arr))
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        self._grid_dirty = False
        self.grid_box = (arr.min(axis=0), arr.max(axis=0)) if len(arr) else None   # for the clip planes

    def draw(self, W, H):
        if self.model is None or self.prog is None:
            return
        if self.pending_upload:
            self._upload()
            self.tex_updates = {}
        if self.tex_updates:
            self._upload_tex_updates()
        bufs, texs = self.to_delete
        if bufs or texs:
            if bufs:
                GL.glDeleteBuffers(len(bufs), bufs)
            if texs:
                GL.glDeleteTextures(texs)
            self.to_delete = ([], [])
        if self.dirty_meshes:
            self.pbr.shadow_dirty = True                 # the ground's contact shadow follows the moved parts
        if self.dirty_meshes and not self.pending_upload:   # vertices moved by the gizmo: refill their buffers
            for k in sorted(self.dirty_meshes):
                if k < len(self.gpu) and k < len(self.model.meshes):
                    g, me = self.gpu[k], self.model.meshes[k]
                    for key, arr in (("pos", me.positions), ("nrm", me.normals), ("edges", me.edges)):
                        if g.get(key) and arr is not None and len(arr):
                            a = np.ascontiguousarray(arr, np.float32)
                            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, g[key])
                            GL.glBufferData(GL.GL_ARRAY_BUFFER, a.nbytes, ctypes.c_void_p(a.ctypes.data),
                                            GL.GL_STATIC_DRAW)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
            self.dirty_meshes = set()
        if getattr(self, "_grid_dirty", True):
            self._build_grid()

        # clip planes from the whole model (and its ground grid), not from the last Fit: after fitting a
        # small object or panning away, nearby parts of the model must not be cut off
        lo_w, hi_w = self.world_bounds()
        pbnd = getattr(self, "pose_bounds", None)       # an animated model as it is posed now
        if pbnd is not None:
            c = np.array([[x, y, z, 1] for x in (pbnd[0][0], pbnd[1][0]) for y in (pbnd[0][1], pbnd[1][1])
                          for z in (pbnd[0][2], pbnd[1][2])], np.float32)
            w = (self.model_matrix() @ c.T).T[:, :3]
            lo_w, hi_w = np.minimum(lo_w, w.min(axis=0)), np.maximum(hi_w, w.max(axis=0))
        if self.grid_world and self.show_grid:           # the grid at 0, 0, 0 must not be cut off
            lo_w, hi_w = np.minimum(lo_w, 0.0), np.maximum(hi_w, 0.0)
        gb = getattr(self, "grid_box", None)
        if self.show_grid and gb is not None:            # nor the far corners of the grid (zoomed far out)
            lo_w, hi_w = np.minimum(lo_w, gb[0]), np.maximum(hi_w, gb[1])
        if self.show_axes:                               # nor the axes at the file's 0, 0, 0
            o_w = (np.asarray(self.model_matrix(), np.float64) @ np.array([0.0, 0.0, 0.0, 1.0]))[:3]
            L = self.axis_length() * 1.1
            lo_w, hi_w = np.minimum(lo_w, o_w - L), np.maximum(hi_w, o_w + L)
        c_w = (lo_w + hi_w) / 2.0
        R_w = max(1e-6, float(np.linalg.norm(hi_w - lo_w)) / 2) * 2.2      # the grid reaches past the model
        d_w = float(np.linalg.norm(self._eye() - c_w))
        far = d_w + R_w
        # near plane: as far out as possible (depth precision – too small a near made touching parts flicker),
        # but before the nearest part of the model: its box, not the big sphere around model and grid
        eye = self._eye()
        boxes = [self.world_bounds()]                     # the model, the axes at 0, 0, 0 and the grid
        if self.show_axes:
            o_w = (np.asarray(self.model_matrix(), np.float64) @ np.array([0.0, 0.0, 0.0, 1.0]))[:3]
            L = self.axis_length() * 1.1
            boxes.append((o_w - L, o_w + L))
        if self.show_grid and gb is not None:
            boxes.append(gb)
        gaps = [float(np.linalg.norm(np.maximum(np.maximum(np.asarray(lo) - eye, 0.0), eye - np.asarray(hi))))
                for lo, hi in boxes]                      # 0 when the camera is inside that box
        gap = min(gaps)
        near = max(min(gap * 0.5, self.dist * 0.5) if gap > 0 else self.dist * 0.02, far * 2e-5, 1e-7)
        proj_p = _perspective(self.FOV, W / max(1.0, H), near, far)
        if self.ortho:                                    # the same framing as the perspective at the target
            half = self.dist * math.tan(math.radians(self.FOV) / 2)
            proj = _ortho(half, W / max(1.0, H), d_w - R_w * 1.5 - self.dist, far + R_w)
        else:
            proj = proj_p
        view = self._view()
        mv = (view @ self.model_matrix()).astype(np.float32)
        mvp = (proj @ mv).astype(np.float32)
        mvp_grid = (proj @ view).astype(np.float32)

        p = self.prog
        GL.glUseProgram(p)
        loc = lambda n: GL.glGetUniformLocation(p, n)
        GL.glUniform1i(loc("texChan"), int(self.tex_chan))
        GL.glUniform3f(loc("lightDir"), *[float(x) for x in (self.light_view if self.light_view is not None
                                                              else LIGHT_VIEW)])
        GL.glUniformMatrix4fv(loc("mvp"), 1, GL.GL_TRUE, mvp)
        GL.glUniformMatrix4fv(loc("mv"), 1, GL.GL_TRUE, mv)
        GL.glUniform1i(loc("tex"), 0)
        GL.glUniform1f(loc("alpha"), 1.0)
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glDisable(GL.GL_SCISSOR_TEST)
        GL.glDisable(GL.GL_STENCIL_TEST)
        GL.glColorMask(GL.GL_TRUE, GL.GL_TRUE, GL.GL_TRUE, GL.GL_TRUE)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glEnableVertexAttribArray(0)

        hid = self.hidden
        vis = [g for k, g in enumerate(self.gpu) if k not in hid] if hid else self.gpu
        use_pbr = self.pbr_on() and self.display in (0, 1, 6)
        if self.bg_pic is not None:                       # your own picture behind the model (the HDRI still lights)
            try:
                self._draw_bg_picture(W, H)
            except Exception as ex:                       # noqa: BLE001
                self.bg_pic_error = str(ex)
            GL.glUseProgram(p)
        elif use_pbr and self.pbr.show_bg:
            try:
                self.pbr.draw_background(proj_p, view)   # the HDRI around: always a perspective
            except Exception as ex:                       # noqa: BLE001
                self.pbr.error = str(ex)
            GL.glUseProgram(p)

        def bind_mesh(g):
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, g["pos"])
            GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, g["nrm"])
            GL.glEnableVertexAttribArray(1)
            GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
            uvb = self._uv_buffer(g)
            if uvb:
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, uvb)
                GL.glEnableVertexAttribArray(2)
                GL.glVertexAttribPointer(2, 2, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
            else:
                GL.glDisableVertexAttribArray(2)
                GL.glVertexAttrib2f(2, 0.0, 0.0)
            GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, g["idx"])

        disp = self.display
        if disp in (0, 1, 3, 6):                                # filled pass
            GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_FILL)
            if disp == 1:
                GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
                GL.glPolygonOffset(1.0, 1.0)
            GL.glUniform1i(loc("mode"), 1 if disp == 3 else 0)
            done_pbr = False
            if use_pbr:
                try:
                    self.pbr.draw_model(self, vis, bind_mesh, mvp, mv, view)
                    self.pbr.error = ""
                    done_pbr = True
                except Exception as ex:                   # noqa: BLE001 – fall back to the usual look
                    self.pbr.error = str(ex)
                    GL.glUseProgram(p)
                    GL.glActiveTexture(GL.GL_TEXTURE0)
            for g in ([] if done_pbr else vis):
                tex, col = self._material_texture(g["mat"])
                GL.glUniform3f(loc("color"), *col)
                if tex and g["uv"]:
                    GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
                    GL.glUniform1i(loc("hasTex"), 1)
                else:
                    GL.glUniform1i(loc("hasTex"), 0)
                bind_mesh(g)
                GL.glDrawElements(GL.GL_TRIANGLES, g["count"], GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
            GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
        if disp in (1, 2):                                      # wire pass
            GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_LINE)
            GL.glUniform1i(loc("mode"), 2)
            GL.glUniform3f(loc("color"), *(self.shaded_wire_color if disp == 1 else self.line_color))
            for g in vis:
                bind_mesh(g)
                if g.get("wire"):                         # quads: their own edges
                    GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_FILL)
                    GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, g["wire"])
                    GL.glDrawElements(GL.GL_LINES, g["wcount"], GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
                    GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_LINE)
                    continue
                GL.glDrawElements(GL.GL_TRIANGLES, g["count"], GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
            GL.glPolygonMode(GL.GL_FRONT_AND_BACK, GL.GL_FILL)

        if disp == 4:                                           # X-Ray: see-through faces + design edges
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
            GL.glDisable(GL.GL_DEPTH_TEST)
            GL.glDepthMask(GL.GL_FALSE)
            GL.glUniform1i(loc("mode"), 0)
            GL.glUniform1f(loc("alpha"), 0.30)
            for g in vis:
                tex, col = self._material_texture(g["mat"])
                GL.glUniform3f(loc("color"), *col)
                if tex and g["uv"]:
                    GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
                    GL.glUniform1i(loc("hasTex"), 1)
                else:
                    GL.glUniform1i(loc("hasTex"), 0)
                bind_mesh(g)
                GL.glDrawElements(GL.GL_TRIANGLES, g["count"], GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
            GL.glUniform1i(loc("mode"), 2)
            GL.glUniform3f(loc("color"), *self.line_color)
            GL.glUniform1f(loc("alpha"), 0.90)
            GL.glDisableVertexAttribArray(1)
            GL.glDisableVertexAttribArray(2)
            GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
            GL.glLineWidth(1.3)
            for g in vis:
                if g["edges"]:
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, g["edges"])
                    GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
                    GL.glDrawArrays(GL.GL_LINES, 0, g["ecount"])
            GL.glLineWidth(1.0)
            GL.glDepthMask(GL.GL_TRUE)
            GL.glEnable(GL.GL_DEPTH_TEST)
            GL.glDisable(GL.GL_BLEND)
            GL.glUniform1f(loc("alpha"), 1.0)

        if self.heat or self._heat_gpu:
            self._draw_heat(loc)

        if disp in (5, 6):
            self._draw_boxes(loc)
        if self.collision_lines is not None and len(self.collision_lines):
            self._draw_collision(loc)

        if self.selected:
            self._draw_selection(loc, [g for k, g in enumerate(self.gpu) if k in self.selected and k not in hid],
                                 bind_mesh)

        if use_pbr and self.pbr.ground:
            import pbr as _pbr
            _pbr.draw_ground(self.pbr, self, mvp_grid)
            GL.glUseProgram(p)

        if getattr(self, "face_sel", None):
            self._draw_face_sel(loc)

        if self.check_hl or self._check_gpu:
            self._draw_check(loc)

        if self.show_grid and self.grid:
            GL.glUniformMatrix4fv(loc("mvp"), 1, GL.GL_TRUE, mvp_grid)
            GL.glUniform1i(loc("mode"), 2)
            GL.glUniform3f(loc("color"), *[float(c) for c in getattr(self, "grid_color", (0.42, 0.42, 0.45))])
            GL.glUniform1f(loc("alpha"), float(getattr(self, "grid_alpha", 0.6)))
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
            GL.glDisableVertexAttribArray(1)
            GL.glDisableVertexAttribArray(2)
            GL.glVertexAttrib3f(1, 0.0, 1.0, 0.0)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.grid[0])
            GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0, ctypes.c_void_p(0))
            GL.glDrawArrays(GL.GL_LINES, 0, self.grid[1])
            GL.glDisable(GL.GL_BLEND)

        if self.show_axes:
            # the file's own X / Y / Z axes at its origin (0, 0, 0), in the model's space
            L = self.axis_length()
            GL.glUniformMatrix4fv(loc("mvp"), 1, GL.GL_TRUE, mvp)
            GL.glUniform1i(loc("mode"), 2)
            GL.glDisableVertexAttribArray(1)
            GL.glDisableVertexAttribArray(2)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
            GL.glLineWidth(2.0)
            for depth_pass, a in ((False, 0.30), (True, 1.0)):   # faint where hidden, full where visible
                (GL.glEnable if depth_pass else GL.glDisable)(GL.GL_DEPTH_TEST)
                GL.glUniform1f(loc("alpha"), a)
                for i, c in enumerate(AXIS_COLORS):
                    GL.glUniform3f(loc("color"), *c)
                    e = [0.0, 0.0, 0.0]
                    e[i] = L
                    GL.glBegin(GL.GL_LINES)
                    GL.glVertexAttrib3f(0, 0.0, 0.0, 0.0)
                    GL.glVertexAttrib3f(0, *e)
                    GL.glEnd()
            GL.glLineWidth(1.0)
            GL.glDisable(GL.GL_BLEND)

        GL.glDisableVertexAttribArray(0)
        GL.glDisableVertexAttribArray(1)
        GL.glDisableVertexAttribArray(2)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        self._last = (proj, view, W, H)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glUseProgram(0)
        # leave GL the way Qt's QPainter expects it (the overlay text uses Qt's glyph textures)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 4)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
