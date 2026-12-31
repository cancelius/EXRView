"""Simple colour adjustment (grade) for viewing, export and LUT / CDL output.

Applied to scene-linear values after exposure, before the view transform:

    c = c * slope + offset          slope = gain x white balance, offset = lift
    c = max(c, 0) ^ power           power = 1 / gamma
    c = pivot * (c / pivot) ^ k     contrast k around 18 % grey
    c = luma + (c - luma) * sat     saturation (Rec.709 luma)

The contrast step folds exactly into the CDL power, so the whole grade can be written
as a standard ASC CDL (slope, offset, power, saturation).
"""
import json
import math
import os

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

PIVOT = 0.18
LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


class Grade:
    FIELDS = ("temp", "tint", "contrast", "saturation", "lift", "gamma", "gain", "sepia")
    DEFAULT = {"temp": 0.0, "tint": 0.0, "contrast": 1.0, "saturation": 1.0,
               "lift": 0.0, "gamma": 1.0, "gain": 1.0, "sepia": 0.0}

    def __init__(self):
        self.on = True
        self.apply_b = True
        self.cdl_in = None         # opened ASC CDL: {"slope", "offset", "power", "sat", "name", "path"}
        self.cube_in = None        # opened .cube: {"path", "name", "n", "data" (n, n, n, 3) [b][g][r]}
        for k, v in self.DEFAULT.items():
            setattr(self, k, v)

    # ---- state
    def sliders_identity(self):
        return all(abs(getattr(self, k) - v) < 1e-6 for k, v in self.DEFAULT.items())

    def is_identity(self):
        return self.sliders_identity() and self.cdl_in is None and self.cube_in is None

    def active(self):
        return self.on and not self.is_identity()

    def reset(self):
        for k, v in self.DEFAULT.items():
            setattr(self, k, v)
        self.cdl_in = None
        self.cube_in = None

    def to_json(self):
        d = {k: getattr(self, k) for k in self.FIELDS}
        d["on"], d["apply_b"] = self.on, self.apply_b
        if self.cdl_in is not None:
            d["cdl_in"] = {k: (list(map(float, v)) if isinstance(v, (list, tuple, np.ndarray)) else v)
                           for k, v in self.cdl_in.items()}
        if self.cube_in is not None:
            d["cube_in"] = self.cube_in["path"]
        return json.dumps(d)

    def from_json(self, s):
        try:
            d = json.loads(s or "{}")
            for k in self.FIELDS:
                if k in d:
                    setattr(self, k, float(d[k]))
            self.on = bool(d.get("on", True))
            self.apply_b = bool(d.get("apply_b", True))
            c = d.get("cdl_in")
            self.cdl_in = None
            if isinstance(c, dict) and all(k in c for k in ("slope", "offset", "power", "sat")):
                self.cdl_in = {"slope": [float(x) for x in c["slope"]], "offset": [float(x) for x in c["offset"]],
                               "power": [float(x) for x in c["power"]], "sat": float(c["sat"]),
                               "name": str(c.get("name", "CDL")), "path": str(c.get("path", ""))}
            cp = d.get("cube_in")
            old = self.cube_in
            self.cube_in = None
            if cp:
                if old is not None and old["path"] == cp:
                    self.cube_in = old              # already loaded
                elif os.path.isfile(cp):
                    try:
                        self.cube_in = read_cube(cp)
                    except Exception:
                        self.cube_in = None
        except Exception:
            self.reset()

    def copy(self):
        g = Grade()
        g.cube_in = self.cube_in               # share the loaded LUT data
        g.from_json(self.to_json())
        return g

    # ---- maths
    def white_balance(self):
        """RGB multipliers for temperature / tint, normalised to keep the brightness."""
        r = 2.0 ** (0.5 * self.temp)
        b = 2.0 ** (-0.5 * self.temp)
        g = 2.0 ** (-0.4 * self.tint)
        v = np.array([r, g, b], np.float32)
        return v / float(v @ LUMA)

    def cdl(self, exposure_gain=1.0):
        """(slope, offset, power, saturation) of the whole grade, contrast folded in."""
        slope = self.white_balance() * self.gain * exposure_gain
        offset = np.full(3, self.lift, np.float32)
        p = 1.0 / max(1e-3, self.gamma)
        k = max(1e-3, self.contrast)
        m = PIVOT ** ((1.0 - k) / (p * k))
        return slope * m, offset * m, np.full(3, p * k, np.float32), self.saturation

    def shader_values(self):
        s, o, p, sat = self.cdl()
        return tuple(map(float, s)), tuple(map(float, o)), tuple(map(float, p)), float(sat), float(self.sepia)

    def look_values(self):
        """The opened CDL for the shader, or None."""
        c = self.cdl_in
        if c is None:
            return None
        return tuple(c["slope"]), tuple(c["offset"]), tuple(c["power"]), float(c["sat"])

    @staticmethod
    def _apply_cdl(rgb, s, o, p, sat):
        c = np.power(np.maximum(rgb * np.asarray(s, np.float32) + np.asarray(o, np.float32), 0.0),
                     np.asarray(p, np.float32))
        if sat != 1.0:
            l = (c @ LUMA)[..., None]
            c = l + (c - l) * sat
        return c

    def apply_np(self, rgb):
        """rgb: float32 (..., 3), scene-linear (after exposure). Opened CDL first, then the sliders."""
        if self.cdl_in is not None:
            rgb = self._apply_cdl(rgb, *self.look_values())
        s, o, p, sat = self.cdl()
        c = self._apply_cdl(rgb, s, o, p, sat)
        if self.sepia > 0:
            l = (c @ LUMA)[..., None]
            c = c + (l * SEPIA - c) * float(self.sepia)
        return c.astype(np.float32)

    def apply_cube_np(self, rgb):
        """The opened .cube on display values (after the view transform)."""
        if self.cube_in is None:
            return rgb
        return apply_cube(rgb, self.cube_in["data"])

    def summary(self):
        parts = []
        if self.temp:
            parts.append(f"temp {self.temp * 100:+.0f}")
        if self.tint:
            parts.append(f"tint {self.tint * 100:+.0f}")
        if self.contrast != 1:
            parts.append(f"contrast {self.contrast:.2f}")
        if self.saturation != 1:
            parts.append(f"saturation {self.saturation * 100:.0f}%")
        if self.lift:
            parts.append(f"lift {self.lift:+.3f}")
        if self.gamma != 1:
            parts.append(f"gamma {self.gamma:.2f}")
        if self.gain != 1:
            parts.append(f"gain {self.gain:.2f}")
        if self.sepia:
            parts.append(f"sepia {self.sepia * 100:.0f}%")
        if self.cdl_in is not None:
            parts.append(f"CDL {self.cdl_in['name']}")
        if self.cube_in is not None:
            parts.append(f"LUT {self.cube_in['name']}")
        return ", ".join(parts) or "no change"


# sepia tone (scene-linear), scaled so its brightness (luma) is 1: a warm brown on black and white
_SEP = np.array([1.0, 0.70, 0.42], np.float32)
SEPIA = _SEP / float(_SEP @ np.array([0.2126, 0.7152, 0.0722], np.float32))


# ---------------------------------------------------------------- GLSL
GLSL = """
const vec3 SEPIA_TONE = vec3(%.4f, %.4f, %.4f);
uniform int gradeOn;
uniform vec3 gSlope;
uniform vec3 gOffset;
uniform vec3 gPower;
uniform float gSat;
uniform float gSepia;      // 0 – 1: towards a brown-toned black and white
uniform int lookOn;        // opened CDL (applied before the sliders)
uniform vec3 lSlope;
uniform vec3 lOffset;
uniform vec3 lPower;
uniform float lSat;
uniform int cubeOn;        // opened .cube (applied to the display values)
uniform sampler3D cubeLut;
uniform float cubeN;
vec3 grade(vec3 c) {
    if (gradeOn == 0) return c;
    if (lookOn == 1) {
        c = pow(max(c * lSlope + lOffset, vec3(0.0)), lPower);
        float ll = dot(c, vec3(0.2126, 0.7152, 0.0722));
        c = vec3(ll) + (c - vec3(ll)) * lSat;
    }
    c = pow(max(c * gSlope + gOffset, vec3(0.0)), gPower);
    float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
    c = vec3(l) + (c - vec3(l)) * gSat;
    if (gSepia > 0.0) {
        float ls = dot(c, vec3(0.2126, 0.7152, 0.0722));
        c = mix(c, ls * SEPIA_TONE, gSepia);
    }
    return c;
}
vec3 lookCube(vec3 o) {
    if (gradeOn == 0 || cubeOn == 0) return o;
    vec3 x = clamp(o, 0.0, 1.0) * ((cubeN - 1.0) / cubeN) + 0.5 / cubeN;
    return texture3D(cubeLut, x).rgb;
}
""" % tuple(float(x) for x in SEPIA)


# ---------------------------------------------------------------- files
def _srgb_to_lin(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _lin_to_srgb(x):
    x = np.maximum(x, 0.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def read_cube(path):
    """Read a 3D .cube LUT (Adobe / Resolve). Returns {"path", "name", "n", "data" (n, n, n, 3) [b][g][r]}."""
    n, dmin, dmax, vals = None, [0.0, 0.0, 0.0], [1.0, 1.0, 1.0], []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            key = s.split()[0].upper()
            if key == "LUT_3D_SIZE":
                n = int(s.split()[1])
            elif key == "LUT_1D_SIZE":
                raise ValueError("This is a 1D LUT – only 3D .cube LUTs can be opened.")
            elif key == "DOMAIN_MIN":
                dmin = [float(x) for x in s.split()[1:4]]
            elif key == "DOMAIN_MAX":
                dmax = [float(x) for x in s.split()[1:4]]
            elif key in ("TITLE", "LUT_3D_INPUT_RANGE", "LUT_1D_INPUT_RANGE"):
                continue
            else:
                parts = s.split()
                if len(parts) >= 3:
                    try:
                        vals.append((float(parts[0]), float(parts[1]), float(parts[2])))
                    except ValueError:
                        continue
    if not n or len(vals) < n ** 3:
        raise ValueError(f"Not a valid 3D .cube file (size {n}, {len(vals)} values).")
    data = np.asarray(vals[:n ** 3], np.float32).reshape(n, n, n, 3)    # red changes fastest: [b][g][r]
    if dmin != [0.0, 0.0, 0.0] or dmax != [1.0, 1.0, 1.0]:
        # resample the domain to 0..1 so the shader can index it directly
        g = np.linspace(0.0, 1.0, n, dtype=np.float32)
        b, gg, r = np.meshgrid(g, g, g, indexing="ij")
        pts = np.stack([r, gg, b], -1)
        mn, mx = np.asarray(dmin, np.float32), np.asarray(dmax, np.float32)
        data = apply_cube(pts * (mx - mn) + mn, data, mn, mx).reshape(n, n, n, 3)
    return {"path": os.path.abspath(path), "name": os.path.basename(path), "n": n, "data": np.ascontiguousarray(data)}


def apply_cube(rgb, data, dmin=0.0, dmax=1.0):
    """Trilinear lookup of rgb (..., 3) in a cube LUT data[b][g][r]."""
    n = data.shape[0]
    shp = rgb.shape
    x = (np.asarray(rgb, np.float32).reshape(-1, 3) - dmin) / (np.asarray(dmax, np.float32) - dmin)
    x = np.clip(x, 0.0, 1.0) * (n - 1)
    i0 = np.minimum(np.floor(x).astype(np.int32), n - 2 if n > 1 else 0)
    f = x - i0
    i1 = np.minimum(i0 + 1, n - 1)
    r0, g0, b0 = i0[:, 0], i0[:, 1], i0[:, 2]
    r1, g1, b1 = i1[:, 0], i1[:, 1], i1[:, 2]
    fr, fg, fb = f[:, 0:1], f[:, 1:2], f[:, 2:3]
    c000, c100 = data[b0, g0, r0], data[b0, g0, r1]
    c010, c110 = data[b0, g1, r0], data[b0, g1, r1]
    c001, c101 = data[b1, g0, r0], data[b1, g0, r1]
    c011, c111 = data[b1, g1, r0], data[b1, g1, r1]
    c00 = c000 + (c100 - c000) * fr
    c10 = c010 + (c110 - c010) * fr
    c01 = c001 + (c101 - c001) * fr
    c11 = c011 + (c111 - c011) * fr
    c0 = c00 + (c10 - c00) * fg
    c1 = c01 + (c11 - c01) * fg
    return (c0 + (c1 - c0) * fb).reshape(shp).astype(np.float32)


def read_cdl(path):
    """Slope / offset / power / saturation from an ASC CDL (.cdl, .cc, .ccc – the first correction)."""
    import re
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        txt = f.read()

    def nums(tag, k):
        m = re.search(rf"<(?:\w+:)?{tag}>\s*([^<]+)</", txt, re.IGNORECASE)
        if not m:
            return None
        v = [float(x) for x in m.group(1).replace(",", " ").split()]
        return v[:k] if len(v) >= k else None
    s, o, p = nums("Slope", 3), nums("Offset", 3), nums("Power", 3)
    sat = nums("Saturation", 1)
    if s is None and o is None and p is None and sat is None:
        raise ValueError("No slope / offset / power / saturation found – is this an ASC CDL file?")
    return {"slope": s or [1.0, 1.0, 1.0], "offset": o or [0.0, 0.0, 0.0], "power": p or [1.0, 1.0, 1.0],
            "sat": sat[0] if sat else 1.0, "name": os.path.basename(path), "path": os.path.abspath(path)}


def write_cube(path, grade, exposure_gain=1.0, size=33):
    """3D LUT for display-referred sRGB footage (PNG, JPG, video): sRGB in -> graded sRGB out."""
    n = size
    r = np.linspace(0.0, 1.0, n, dtype=np.float32)
    # .cube order: red changes fastest, then green, then blue
    b, g, rr = np.meshgrid(r, r, r, indexing="ij")
    rgb = np.stack([rr, g, b], axis=-1).reshape(-1, 3)
    lin = _srgb_to_lin(rgb) * exposure_gain
    out = np.clip(grade.apply_cube_np(_lin_to_srgb(grade.apply_np(lin))), 0.0, 1.0)
    with open(path, "w", newline="\n") as f:
        f.write(f"TITLE \"EXR View grade\"\n# {grade.summary()}\n# input and output: sRGB (display-referred)\n")
        f.write(f"LUT_3D_SIZE {n}\nDOMAIN_MIN 0.0 0.0 0.0\nDOMAIN_MAX 1.0 1.0 1.0\n")
        for v in out:
            f.write(f"{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")


def write_cdl(path, grade, exposure_gain=1.0):
    if grade.sepia > 0:
        raise ValueError("Sepia cannot be written into a CDL (slope, offset, power, saturation).\n"
                         "Save a .cube instead, or set Sepia to 0.")
    s, o, p, sat = grade.cdl(exposure_gain)
    if grade.cdl_in is not None:
        if not grade.sliders_identity():
            raise ValueError("An opened CDL and the sliders together cannot be written as one CDL.\n"
                             "Save a .cube instead, or reset the sliders.")
        c = grade.cdl_in
        s = np.asarray(c["slope"], np.float32) * exposure_gain
        o, p, sat = np.asarray(c["offset"], np.float32), np.asarray(c["power"], np.float32), c["sat"]
    f3 = lambda v: " ".join(f"{x:.6f}" for x in v)
    cc_id = os.path.splitext(os.path.basename(path))[0]
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<ColorDecisionList xmlns="urn:ASC:CDL:v1.2">
  <ColorDecision>
    <ColorCorrection id="{cc_id}">
      <Description>EXR View grade: {grade.summary()} (scene-linear)</Description>
      <SOPNode>
        <Slope>{f3(s)}</Slope>
        <Offset>{f3(o)}</Offset>
        <Power>{f3(p)}</Power>
      </SOPNode>
      <SatNode>
        <Saturation>{sat:.6f}</Saturation>
      </SatNode>
    </ColorCorrection>
  </ColorDecision>
</ColorDecisionList>
"""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(xml)


# ---------------------------------------------------------------- panel
class _Row:
    """Label (double-click resets) + slider + number."""

    def __init__(self, panel, grid, r, key, text, lo, hi, step, decimals, to_slider, from_slider, tip):
        self.panel, self.key = panel, key
        self.to_slider, self.from_slider = to_slider, from_slider
        self.lbl = QtWidgets.QPushButton(text)
        self.lbl.setFlat(True)
        self.lbl.setToolTip(tip + "\nClick the name to reset.")
        self.lbl.clicked.connect(self.reset)
        self.sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl.setRange(-1000, 1000)
        self.sl.setMinimumWidth(220)
        self.sp = QtWidgets.QDoubleSpinBox()
        self.sp.setRange(lo, hi)
        self.sp.setSingleStep(step)
        self.sp.setDecimals(decimals)
        self.sp.setFixedWidth(84)
        self.sl.valueChanged.connect(self._from_sl)
        self.sp.valueChanged.connect(self._from_sp)
        grid.addWidget(self.lbl, r, 0, QtCore.Qt.AlignLeft)
        grid.addWidget(self.sl, r, 1)
        grid.addWidget(self.sp, r, 2)

    def set(self, v):
        self.sp.blockSignals(True)
        self.sl.blockSignals(True)
        self.sp.setValue(v)
        self.sl.setValue(int(round(self.to_slider(v) * 1000)))
        self.sp.blockSignals(False)
        self.sl.blockSignals(False)

    def reset(self):
        self.set(Grade.DEFAULT[self.key])
        self.panel._changed(self.key, Grade.DEFAULT[self.key])

    def _from_sl(self, i):
        v = self.from_slider(i / 1000.0)
        self.sp.blockSignals(True)
        self.sp.setValue(v)
        self.sp.blockSignals(False)
        self.panel._changed(self.key, self.sp.value())

    def _from_sp(self, v):
        self.sl.blockSignals(True)
        self.sl.setValue(int(round(self.to_slider(v) * 1000)))
        self.sl.blockSignals(False)
        self.panel._changed(self.key, v)


def _log_map(lo, hi):
    """slider -1..1 -> value lo..1..hi on a log scale (1 in the middle)."""
    def to_s(v):
        v = max(1e-6, v)
        return math.log(v) / math.log(hi) if v >= 1 else -math.log(v) / math.log(lo)
    def from_s(s):
        return hi ** s if s >= 0 else lo ** (-s)
    return to_s, from_s


class GradePanel(QtWidgets.QDialog):
    def __init__(self, main, embedded=False):
        super().__init__(main)
        self.main = main
        self.g = main.grade
        self.setWindowTitle("Colour adjust")
        if embedded:                                       # Compose ▸ Look: a page inside the Compose window
            self.setWindowFlags(QtCore.Qt.Widget)
        else:
            self.setWindowFlags(self.windowFlags() | QtCore.Qt.Tool)
        lay = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        self.ck_on = QtWidgets.QCheckBox("Look on (Ctrl+G: before / after)" if embedded else "Enabled")
        self.ck_on.setToolTip("Switch the adjustment on / off to compare before and after (Ctrl+G)")
        self.ck_on.toggled.connect(self._on_toggled)
        top.addWidget(self.ck_on)
        self.ck_b = QtWidgets.QCheckBox("Also on B (A|B compare)")
        self.ck_b.setToolTip("Apply the same adjustment to B; untick to grade A only and compare with the original B")
        self.ck_b.toggled.connect(self._on_b)
        top.addWidget(self.ck_b)
        top.addStretch(1)
        lay.addLayout(top)

        grid = QtWidgets.QGridLayout()
        grid.setColumnStretch(1, 1)
        lin = (lambda v: v, lambda s: s)
        c_to, c_from = _log_map(0.25, 4.0)
        g_to, g_from = _log_map(0.2, 5.0)
        k_to, k_from = _log_map(0.25, 4.0)
        self.rows = {}
        spec = [
            ("temp", "Temperature", -1, 1, 0.01, 2, lin, "Cooler (blue) ← → warmer (orange)"),
            ("tint", "Tint", -1, 1, 0.01, 2, lin, "Green ← → magenta"),
            ("contrast", "Contrast", 0.25, 4, 0.01, 2, (k_to, k_from), "Around 18 % grey"),
            ("saturation", "Saturation", 0, 3, 0.01, 2, (lambda v: v - 1 if v <= 1 else (v - 1) / 2,
                                                       lambda s: 1 + s if s <= 0 else 1 + 2 * s),
             "0 = black and white, 1 = unchanged"),
            ("lift", "Lift", -0.1, 0.1, 0.001, 3, (lambda v: v * 10, lambda s: s / 10), "Raises or lowers the darks"),
            ("gamma", "Gamma", 0.2, 5, 0.01, 2, (g_to, g_from), "Brightens or darkens the mid-tones"),
            ("gain", "Gain", 0.25, 4, 0.01, 2, (c_to, c_from), "Brightness of the highlights (multiplier)"),
            ("sepia", "Sepia", 0, 1, 0.01, 2, (lambda v: v * 2 - 1, lambda s: (s + 1) / 2),
             "0 = off, 1 = brown-toned black and white"),
        ]
        for r, (key, text, lo, hi, step, dec, (ts, fs), tip) in enumerate(spec):
            self.rows[key] = _Row(self, grid, r, key, text, lo, hi, step, dec, ts, fs, tip)
        lay.addLayout(grid)

        btns = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Reset all")
        b.clicked.connect(self.reset_all)
        btns.addWidget(b)
        btns.addStretch(1)
        b = QtWidgets.QPushButton("Open .cube…")
        b.setToolTip("Apply a 3D LUT (.cube) to what you see – after the view transform\n"
                     "(e.g. a look LUT for sRGB / Rec.709 footage)")
        b.clicked.connect(self.open_cube)
        btns.addWidget(b)
        b = QtWidgets.QPushButton("Open .cdl…")
        b.setToolTip("Apply an ASC CDL (.cdl, .cc, .ccc) to the scene-linear image,\n"
                     "before the sliders and the view transform")
        b.clicked.connect(self.open_cdl)
        btns.addWidget(b)
        b = QtWidgets.QPushButton("Save .cube…")
        b.setToolTip("3D LUT for sRGB footage (PNG, JPG, video) – e.g. After Effects: Apply Color LUT.\n"
                     "Includes exposure and this adjustment.")
        b.clicked.connect(self.save_cube)
        btns.addWidget(b)
        b = QtWidgets.QPushButton("Save .cdl…")
        b.setToolTip("ASC CDL (slope, offset, power, saturation) for scene-linear footage –\n"
                     "Resolve, Nuke, OCIO. Includes exposure and this adjustment.")
        b.clicked.connect(self.save_cdl)
        btns.addWidget(b)
        if not embedded:
            b = QtWidgets.QPushButton("Close")
            b.clicked.connect(self.close)
            btns.addWidget(b)
        lay.addLayout(btns)
        self.loaded = QtWidgets.QHBoxLayout()
        self.lbl_cdl = QtWidgets.QLabel()
        self.btn_cdl_x = QtWidgets.QToolButton()
        self.btn_cdl_x.setText("✕")
        self.btn_cdl_x.setToolTip("Remove the opened CDL")
        self.btn_cdl_x.clicked.connect(self.remove_cdl)
        self.lbl_cube = QtWidgets.QLabel()
        self.btn_cube_x = QtWidgets.QToolButton()
        self.btn_cube_x.setText("✕")
        self.btn_cube_x.setToolTip("Remove the opened LUT")
        self.btn_cube_x.clicked.connect(self.remove_cube)
        for w in (self.lbl_cdl, self.btn_cdl_x, self.lbl_cube, self.btn_cube_x):
            self.loaded.addWidget(w)
        self.loaded.addStretch(1)
        lay.addLayout(self.loaded)
        note = QtWidgets.QLabel("Shown on screen and used by Export, Print and PDF (\"as seen\"). "
                                "Source files are never changed.")
        note.setStyleSheet("color:#999;")
        note.setWordWrap(True)
        lay.addWidget(note)
        self.load()

    def load(self):
        g = self.g
        self.ck_on.blockSignals(True)
        self.ck_on.setChecked(g.on)
        self.ck_on.blockSignals(False)
        self.ck_b.blockSignals(True)
        self.ck_b.setChecked(g.apply_b)
        self.ck_b.blockSignals(False)
        for k, row in self.rows.items():
            row.set(getattr(g, k))
        st = "color:#ffd66b;"
        has_cdl, has_cube = g.cdl_in is not None, g.cube_in is not None
        self.lbl_cdl.setText(f"CDL: {g.cdl_in['name']}" if has_cdl else "")
        self.lbl_cdl.setToolTip(g.cdl_in.get("path", "") if has_cdl else "")
        self.lbl_cube.setText(f"   LUT: {g.cube_in['name']}  ({g.cube_in['n']}³)" if has_cube else "")
        self.lbl_cube.setToolTip(g.cube_in["path"] if has_cube else "")
        for w in (self.lbl_cdl, self.lbl_cube):
            w.setStyleSheet(st)
        self.lbl_cdl.setVisible(has_cdl)
        self.btn_cdl_x.setVisible(has_cdl)
        self.lbl_cube.setVisible(has_cube)
        self.btn_cube_x.setVisible(has_cube)

    def _open_dir(self):
        return self.main.settings.value("lut_dir", "") or self.main.settings.value("last_dir", "")

    def open_cube(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open 3D LUT", self._open_dir(), "3D LUT (*.cube);;All (*)")
        if not p:
            return
        try:
            self.g.cube_in = read_cube(p)
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "Open .cube", str(e))
            return
        self.main.settings.setValue("lut_dir", os.path.dirname(p))
        self.g.on = True
        self.load()
        self.main.grade_changed()

    def open_cdl(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open CDL", self._open_dir(),
                                                     "ASC CDL (*.cdl *.cc *.ccc);;All (*)")
        if not p:
            return
        try:
            self.g.cdl_in = read_cdl(p)
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "Open .cdl", str(e))
            return
        self.main.settings.setValue("lut_dir", os.path.dirname(p))
        self.g.on = True
        self.load()
        self.main.grade_changed()

    def remove_cdl(self):
        self.g.cdl_in = None
        self.load()
        self.main.grade_changed()

    def remove_cube(self):
        self.g.cube_in = None
        self.load()
        self.main.grade_changed()

    def _changed(self, key, v):
        setattr(self.g, key, float(v))
        if not self.g.on and not self.g.is_identity():
            self.g.on = True
            self.ck_on.blockSignals(True)
            self.ck_on.setChecked(True)
            self.ck_on.blockSignals(False)
        self.main.grade_changed()

    def _on_toggled(self, on):
        self.g.on = bool(on)
        self.main.grade_changed()

    def _on_b(self, on):
        self.g.apply_b = bool(on)
        self.main.grade_changed()

    def reset_all(self):
        self.g.reset()
        self.load()
        self.main.grade_changed()

    def _ask(self, title, filt, ext):
        start = self.main.settings.value("last_dir", "")
        name = "grade" + ext
        if self.main.seq:
            name = os.path.splitext(os.path.basename(self.main.seq.paths[self.main.cur]))[0].rstrip("._0123456789") + "_grade" + ext
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, title, os.path.join(start, name), filt)
        if p and not p.lower().endswith(ext):
            p += ext
        return p

    def save_cube(self):
        p = self._ask("Save 3D LUT", "3D LUT (*.cube)", ".cube")
        if p:
            try:
                write_cube(p, self.g if self.g.on else Grade(), self.main.viewer.gain)
                self.main.statusBar().showMessage(f"Saved {os.path.basename(p)}", 5000)
            except Exception as e:
                QtWidgets.QMessageBox.warning(self, "Save .cube", str(e))

    def save_cdl(self):
        p = self._ask("Save CDL", "ASC CDL (*.cdl)", ".cdl")
        if p:
            try:
                write_cdl(p, self.g if self.g.on else Grade(), self.main.viewer.gain)
                self.main.statusBar().showMessage(f"Saved {os.path.basename(p)}", 5000)
            except Exception as e:
                QtWidgets.QMessageBox.warning(self, "Save .cdl", str(e))
