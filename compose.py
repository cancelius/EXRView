"""Compose layers (Sequences mode): sequences, videos and pictures stacked over the open sequence.

The open sequence is the base (the canvas: its size, frame count and frame rate). Layers go over it with
Normal / Add / Multiply / Screen, an opacity, a frame offset, an alpha mode and a size mode (Fit / Center /
Stretch). Everything is put together in linear light: display pictures (PNG, JPEG, video …) are turned linear
first and the result goes back to the base's encoding, so the view settings stay right. The result is an
ordinary frame for the cache, the viewer and Export (core.load_index asks the composition).

A layer of one picture (a logo, a background) holds for every frame. Saved as a small .exrlayers file (JSON)."""
import json
import os

import numpy as np

try:
    import cv2
except Exception:                                        # noqa: BLE001
    cv2 = None

# grouped like After Effects (a separator between the groups in the menu)
BLEND_GROUPS = [["Normal"],
                ["Darken", "Multiply", "Color Burn", "Linear Burn", "Darker Color"],
                ["Add", "Lighten", "Screen", "Color Dodge", "Lighter Color"],
                ["Overlay", "Soft Light", "Hard Light", "Linear Light", "Vivid Light", "Pin Light", "Hard Mix"],
                ["Difference", "Exclusion", "Subtract", "Divide"],
                ["Hue", "Saturation", "Color", "Luminosity"],
                ["Stencil Alpha", "Silhouette Alpha"]]
BLENDS = [b for g in BLEND_GROUPS for b in g]
ADJUST = {"exposure": 0.0, "gamma": 1.0, "contrast": 0.0, "saturation": 0.0, "hue": 0.0, "temperature": 0.0,
          "tint_amt": 0.0, "tint": (255, 200, 150), "offset": 0.0, "sepia": 0.0}


def adjust_is_default(a):
    """True when the adjustment changes nothing (the tint colour alone does nothing while Tint is 0)."""
    if not a:
        return True
    return all(a.get(k, v) == v for k, v in ADJUST.items() if k != "tint")


BLEND_TIPS = {
    "Normal": "Over, by its alpha", "Add": "Light added (glows, emission passes) – also called Linear Dodge",
    "Multiply": "Darkens (AO, shadows, dirt)", "Screen": "Lightens softly", "Darken": "The darker of the two",
    "Lighten": "The lighter of the two", "Color Burn": "Darkens with more contrast",
    "Linear Burn": "Darkens: base + layer − 1", "Darker Color": "The darker colour (by brightness)",
    "Color Dodge": "Brightens with more contrast", "Lighter Color": "The lighter colour (by brightness)",
    "Overlay": "Contrast: multiply in the darks, screen in the lights (by the base)",
    "Soft Light": "Gentle contrast", "Hard Light": "Overlay by the layer instead of the base",
    "Linear Light": "Base + 2 × layer − 1", "Vivid Light": "Burn or dodge by the layer",
    "Pin Light": "Darken or lighten by the layer", "Hard Mix": "Posterised: each channel black or white",
    "Difference": "|base − layer| – find what changed", "Exclusion": "A softer Difference",
    "Subtract": "Base − layer", "Divide": "Base ÷ layer", "Hue": "The layer's hue, the base's saturation and "
    "brightness", "Saturation": "The layer's saturation", "Color": "The layer's hue and saturation (tinting)",
    "Luminosity": "The layer's brightness", "Stencil Alpha": "The layer's alpha cuts out everything below it",
    "Silhouette Alpha": "The layer's alpha punches a hole in everything below it"}
ALPHAS = {"auto": "Auto (as stored)", "straight": "Straight – premultiply it", "ignore": "Ignore (opaque)"}
SIZES = {"fit": "Fit (keep the shape)", "center": "Center (original size)", "stretch": "Stretch to the canvas"}
TIMES = {"once": "Once – then gone", "loop": "Loop", "pingpong": "Ping-Pong",
         "hold": "Hold the last frame"}
BEFORES = {"gone": "Not there yet", "hold": "Hold the first frame"}
KEYS = ("visible", "solo", "opacity", "blend", "offset", "alpha", "size", "time", "before", "pos", "scale",
        "freeze", "length", "fade_in", "fade_out", "adjust", "adjust_on")
LINEAR_EXTS = {".exr", ".hdr", ".sxr", ".pfm"}
FILE_EXT = ".exrlayers"


def is_linear(path, seq=None):
    if seq is not None and getattr(seq, "video", None) is not None:
        return False
    return os.path.splitext(path)[1].lower() in LINEAR_EXTS


def _srgb_to_linear_exact(c):
    return np.where(c <= 0.04045, c / 12.92, ((np.maximum(c, 0) + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb_exact(c):
    c = np.maximum(c, 0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


_LUT = {}


def _lut16(fn):
    """A table over every half-float value: the curve becomes one lookup (several times faster than pow)."""
    t = _LUT.get(fn)
    if t is None:
        with np.errstate(all="ignore"):
            v = np.arange(65536, dtype=np.uint16).view(np.float16).astype(np.float32)
            t = np.nan_to_num(fn(v), nan=0.0, posinf=65504.0, neginf=0.0).astype(np.float32)
        _LUT[fn] = t
    return t


def srgb_to_linear(c):
    return _lut16(_srgb_to_linear_exact)[np.asarray(c).astype(np.float16).view(np.uint16)]


def linear_to_srgb(c):
    return _lut16(_linear_to_srgb_exact)[np.asarray(c).astype(np.float16).view(np.uint16)]


class Layer:
    adjust_on = True                                      # (class default: every kind of layer has it)
    def __init__(self, path, seq=None):
        import core
        self.path = os.path.abspath(path)
        self.seq = seq or core.find_sequence(self.path)
        if self.seq is None or not len(self.seq):
            raise IOError(f"nothing to open in {path}")
        self.name = self.seq.label
        self.visible = True
        self.solo = False
        self.opacity = 1.0
        self.blend = "Normal"
        self.offset = 0
        self.alpha = "auto"
        self.size = "fit"
        self.time = "once"                                # after its last frame: once / loop / pingpong / hold
        self.before = "gone"                              # before its first frame: gone / hold (the first frame)
        self.freeze = None                                # frozen on this frame (index) the whole time, or None
        self.length = 0                                   # a picture: shown for this many frames (0 = to the end)
        self.fade_in = 0                                  # frames from nothing to full opacity at its start
        self.fade_out = 0                                 # frames from full to nothing at its end
        self.adjust = dict(ADJUST)                        # its own colour (exposure, saturation …), before blending
        self.adjust_on = True                             # that colour switched on (Compose ▸ the Colour tick)
        self.pos = (0.0, 0.0)                             # moved by (x, y) pixels of the base, right / down
        self.scale = 1.0
        self.full = None                                  # (width, height) of its pictures, found when needed
        self.linear = is_linear(self.path, self.seq)

    def to_dict(self, rel_to=None):
        d = {k: getattr(self, k) for k in KEYS}
        d["pos"] = list(self.pos)
        d["path"] = self.path
        if rel_to:
            try:
                d["rel"] = os.path.relpath(self.path, rel_to)
            except ValueError:                            # another drive
                pass
        return d

    def apply_dict(self, d):
        for k in KEYS:
            if k in d:
                setattr(self, k, d[k])
        self.pos = tuple(float(v) for v in (self.pos or (0, 0)))[:2]
        self.scale = float(self.scale or 1.0)
        a = dict(ADJUST)
        a.update(getattr(self, "adjust", None) or {})
        a["tint"] = tuple(a.get("tint", ADJUST["tint"]))
        self.adjust = a

    def frame_index(self, i):
        """The layer's own frame (index) for base frame i, or None when it is not there.
        Offset: where it starts. Length (0 = not set): how long it shows – shorter than the material trims it,
        longer goes on with After the end (Hold / Loop / Ping-Pong). Freeze: one frame the whole time."""
        n = len(self.seq)
        j = i - int(self.offset)
        if j < 0:
            if self.before != "hold":
                return None
            j = 0
        if self.length and j >= int(self.length):
            return None
        if self.freeze is not None:
            return max(0, min(n - 1, int(self.freeze)))
        if j < n:
            return j
        if n == 1:
            return 0                                      # a picture: the whole time (or for its Length)
        if self.time == "loop":
            return j % n
        if self.time == "pingpong":
            k = j % (2 * n - 2)
            return k if k < n else 2 * n - 2 - k
        if self.time == "hold":
            return n - 1
        return None

    def span(self, n_base):
        """(first, last) frame of the base where the layer shows."""
        n = len(self.seq)
        first = 0 if self.before == "hold" else int(self.offset)
        if self.length:
            last = int(self.offset) + int(self.length) - 1
        elif self.freeze is not None or self.time != "once" or n == 1:
            last = n_base - 1
        else:
            last = int(self.offset) + n - 1
        return max(0, first), min(n_base - 1, last)

    def fade(self, i, n_base):
        """Fade In / Fade Out: 0 … 1 for base frame i (1 when no fades)."""
        if not (self.fade_in or self.fade_out):
            return 1.0
        a, b = self.span(n_base)
        f = 1.0
        if self.fade_in:
            f = min(f, (i - a + 1) / (int(self.fade_in) + 1))
        if self.fade_out:
            f = min(f, (b - i + 1) / (int(self.fade_out) + 1))
        return max(0.0, min(1.0, f))

    kind = "file"

    def pos_at(self, i, n_base, bfw, bfh):
        return self.pos

    def picture(self, i, scale):
        """Generated layers (text, subtitles) draw their picture here; file layers load through the caches."""
        return None

    def full_size(self):
        if self.full is None:
            try:
                import core
                fd = core.load_plain(self.seq, 0, 8, None)
                self.full = (fd.full_width, fd.full_height) if fd.error is None else (1, 1)
            except Exception:                             # noqa: BLE001
                self.full = (1, 1)
        return self.full

    def frames_text(self):
        n = len(self.seq)
        if n == 1:
            return ("|◂ " if self.before == "hold" else "") + "still" + \
                (f" · {int(self.length)} fr" if self.length and self.time == "once" else "")
        if self.freeze is not None:
            return f"❄ {self.seq.frames[max(0, min(n - 1, int(self.freeze)))]}"
        fd_ = (" ◢" if self.fade_in else "") + (" ◣" if self.fade_out else "")
        used = min(n, int(self.length)) if self.length else n
        ln = f" → {int(self.length)}" if self.length and int(self.length) > n else ""
        return ("|◂ " if self.before == "hold" else "") + (f"{used}/{n} fr" if used != n else f"{n} fr") + ln + fd_ + \
            {"loop": " ⟳", "pingpong": " ⇄", "hold": " ▸|"}.get(self.time, "")


def layer_rect(size, scale, pos, bfw, bfh, lfw, lfh):
    """Where a layer goes on the canvas: (x0, y0, x1, y1) as fractions of the base (0, 0 = top-left).
    bfw / bfh: the base's full size, lfw / lfh: the layer's."""
    bfw, bfh, lfw, lfh = max(1, bfw), max(1, bfh), max(1, lfw), max(1, lfh)
    if size == "stretch" or ((lfw, lfh) == (bfw, bfh) and size != "center"):
        fw, fh = 1.0, 1.0
    elif size == "center":
        fw, fh = lfw / bfw, lfh / bfh
    else:
        sc = min(bfw / lfw, bfh / lfh)
        fw, fh = lfw * sc / bfw, lfh * sc / bfh
    fw, fh = fw * scale, fh * scale
    x0 = (1 - fw) / 2 + pos[0] / bfw
    y0 = (1 - fh) / 2 + pos[1] / bfh
    return x0, y0, x0 + fw, y0 + fh


# ---------------------------------------------------------------- generated layers: text, subtitles, adjustment
TEXT_STYLE = {"font": "Arial", "size": 72.0, "bold": False, "italic": False, "color": "#ffffff", "align": "center",
              "spacing": 1.15, "tracking": 0.0, "outline": 0.0, "outline_color": "#000000", "shadow": 4.0, "shadow_blur": 6.0,
              "shadow_color": "#000000", "shadow_opacity": 0.6, "box": 0.0, "box_color": "#000000", "box_pad": 0.35,
              "motion": "static"}
MOTIONS = {"static": "Still", "roll": "Roll up (credits)", "crawl": "Crawl left (a running line)"}


class _StillSeq:
    """What a generated layer needs to look like a one-picture sequence to the rest of Compose."""
    video = None

    def __init__(self, label):
        self.label = label
        self.paths = ["<" + label + ">"]
        self.frames = [0]

    def __len__(self):
        return 1


_TEXT_CACHE = {}


def render_text(text, st, scale):
    """The text as a premultiplied RGBA picture (display colour); FrameData with full_* = its size at scale 1."""
    import math
    import core
    from PySide6 import QtCore, QtGui
    key = (text, tuple(sorted((k, tuple(v) if isinstance(v, list) else v) for k, v in st.items())), round(scale, 4))
    fd = _TEXT_CACHE.get(key)
    if fd is not None:
        return fd
    sz = max(1.0, float(st["size"]) * scale)
    f = QtGui.QFont(st["font"])
    f.setPixelSize(max(1, int(round(sz))))
    f.setBold(bool(st["bold"]))
    f.setItalic(bool(st["italic"]))
    tr = float(st.get("tracking", 0.0)) * scale
    if tr:                                                # space between the letters (px at full size)
        f.setLetterSpacing(QtGui.QFont.AbsoluteSpacing, tr)
    fm = QtGui.QFontMetricsF(f)
    lines = (text or " ").split("\n")
    lh = fm.height() * float(st["spacing"])
    widths = [fm.horizontalAdvance(ln) for ln in lines]
    tw, th = max(widths + [1.0]), lh * (len(lines) - 1) + fm.height()
    ol = float(st["outline"]) * scale
    sh, bl = float(st["shadow"]) * scale, float(st["shadow_blur"]) * scale
    has_sh = float(st["shadow_opacity"]) > 0 and (sh > 0 or bl > 0)
    bp = float(st["box_pad"]) * sz if float(st["box"]) > 0 else 0.0
    pad = int(math.ceil(ol + bp + ((sh + bl * 2.5) if has_sh else 0) + 2))
    W, H = int(math.ceil(tw + 2 * pad)), int(math.ceil(th + 2 * pad))
    path = QtGui.QPainterPath()
    k_al = {"left": 0.0, "right": 1.0}.get(st["align"], 0.5)
    for k, ln in enumerate(lines):
        path.addText(pad + (tw - widths[k]) * k_al, pad + k * lh + fm.ascent(), f, ln)

    def paint(fn):
        img = QtGui.QImage(W, H, QtGui.QImage.Format_RGBA8888_Premultiplied)
        img.fill(0)
        p = QtGui.QPainter(img)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setRenderHint(QtGui.QPainter.TextAntialiasing)
        fn(p)
        p.end()
        a = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(H, img.bytesPerLine())[:, :W * 4]
        return a.reshape(H, W, 4).astype(np.float32) / 255.0

    def col(c, alpha=1.0):
        q = QtGui.QColor(c)
        q.setAlphaF(max(0.0, min(1.0, alpha)))
        return q

    def text_fn(p):
        if ol > 0:
            pen = QtGui.QPen(col(st["outline_color"]), ol * 2, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap,
                             QtCore.Qt.RoundJoin)
            p.strokePath(path, pen)
        p.fillPath(path, col(st["color"]))

    out = np.zeros((H, W, 4), np.float32)
    if bp > 0:
        out = paint(lambda p: (p.setPen(QtCore.Qt.NoPen), p.setBrush(col(st["box_color"], float(st["box"]))),
                               p.drawRoundedRect(QtCore.QRectF(pad - bp, pad - bp, tw + 2 * bp, th + 2 * bp),
                                                 bp * 0.4, bp * 0.4)))
    txt = paint(text_fn)
    if has_sh:
        m = txt[..., 3].copy()
        if cv2 is not None and bl > 0.3:
            m = cv2.GaussianBlur(m, (0, 0), bl)
        d = int(round(sh))
        m = np.roll(np.roll(m, d, 0), d, 1)
        if d > 0:
            m[:d] = 0
            m[:, :d] = 0
        a = (m * float(st["shadow_opacity"]))[..., None]
        q = QtGui.QColor(st["shadow_color"])
        shp = np.concatenate([np.array([q.redF(), q.greenF(), q.blueF()], np.float32) * a, a], -1)
        out = shp + out * (1 - shp[..., 3:4]) if bp <= 0 else shp + out * (1 - shp[..., 3:4])
    out = txt + out * (1 - txt[..., 3:4])
    fd = core.FrameData()
    fd.pixels = np.ascontiguousarray(out.astype(np.float16))
    fd.height, fd.width, fd.nch = fd.pixels.shape
    fd.full_width, fd.full_height = max(1, int(round(W / scale))), max(1, int(round(H / scale)))
    fd.channel_names = ["R", "G", "B", "A"]
    fd.nbytes = fd.pixels.nbytes
    if len(_TEXT_CACHE) > 200:
        _TEXT_CACHE.clear()
    _TEXT_CACHE[key] = fd
    return fd


class TextLayer(Layer):
    """Text typed in EXR View: a title, a caption, credits (Roll) or a running line (Crawl)."""
    kind = "text"

    def __init__(self, text="Title", style=None):
        self.path = ""
        self.text = text
        self.style = dict(TEXT_STYLE)
        self.style.update(style or {})
        self.seq = _StillSeq(self._label())
        self.name = self.seq.label
        self.visible, self.solo, self.opacity, self.blend = True, False, 1.0, "Normal"
        self.offset, self.alpha, self.size, self.time, self.before = 0, "auto", "center", "once", "gone"
        self.freeze, self.length, self.fade_in, self.fade_out = None, 0, 0, 0
        self.pos, self.scale, self.full, self.linear = (0.0, 0.0), 1.0, None, False
        self.adjust = dict(ADJUST)
        self._last = None

    def _label(self):
        t = (self.text or "").strip().split("\n")[0]
        return "T  " + (t[:28] + "…" if len(t) > 28 else t or "(empty)")

    def changed(self):
        self.seq.label = self.name = self._label()

    def picture(self, i, scale):
        fd = render_text(self.text, self.style, scale)
        self._last = (fd.full_width, fd.full_height)
        return fd

    def full_size(self):
        if self._last is None:
            self.picture(0, 0.25)
        return self._last

    def pos_at(self, i, n_base, bfw, bfh):
        m = self.style.get("motion", "static")
        if m == "static":
            return self.pos
        a, b = self.span(n_base)
        t = (i - a) / max(1, b - a)
        bw, bh = self.full_size()
        if m == "roll":
            return (self.pos[0], self.pos[1] + (bfh / 2 + bh / 2) * (1 - 2 * t))
        return (self.pos[0] + (bfw / 2 + bw / 2) * (1 - 2 * t), self.pos[1])

    def to_dict(self, rel_to=None):
        d = {k: getattr(self, k) for k in KEYS}
        d.update(kind="text", text=self.text, style=dict(self.style), pos=list(self.pos))
        return d

    def frames_text(self):
        return Layer.frames_text(self) + {"roll": " ⇡", "crawl": " ⇠"}.get(self.style.get("motion"), "")


def parse_srt(raw):
    import re
    cues = []
    for block in re.split(r"\n\s*\n", raw.replace("\r\n", "\n").replace("\r", "\n").strip()):
        ls = [x for x in block.split("\n") if x.strip()]
        k = next((n for n, x in enumerate(ls) if "-->" in x), None)
        if k is None:
            continue
        m = re.findall(r"(\d+):(\d+):(\d+)[,.](\d+)", ls[k])
        if len(m) < 2:
            continue
        t0, t1 = [int(h) * 3600 + int(mi) * 60 + int(se) + int(ms) / (10 ** len(ms)) for h, mi, se, ms in m[:2]]
        txt = "\n".join(ls[k + 1:])
        txt = re.sub(r"<[^>]+>|\{[^}]+\}", "", txt).strip()
        if txt:
            cues.append((t0, t1, txt))
    return sorted(cues)


def read_srt(path):
    data = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1257", "cp1252", "latin-1"):
        try:
            return parse_srt(data.decode(enc))
        except UnicodeDecodeError:
            continue
    return []


class SubtitleLayer(TextLayer):
    """Subtitles from an .srt file: each line shows at its own time (Offset moves them all)."""
    kind = "srt"

    def __init__(self, path, style=None):
        st = {"size": 54.0, "outline": 3.0, "shadow": 2.0, "shadow_blur": 3.0}
        st.update(style or {})
        TextLayer.__init__(self, "", st)
        self.path = os.path.abspath(path)
        self.cues = read_srt(self.path)
        if not self.cues:
            raise IOError("no subtitles found in it")
        self.fps = 30.0
        self.seq.label = self.name = "S  " + os.path.basename(path)
        self.fade_in = self.fade_out = 2

    def changed(self):
        pass

    def _cue(self, i):
        t = (i - int(self.offset)) / max(1e-6, self.fps)
        for k, (t0, t1, _x) in enumerate(self.cues):
            if t0 <= t < t1:
                return k
        return None

    def frame_index(self, i):
        return self._cue(i)

    def fade(self, i, n_base):
        k = self._cue(i)
        if k is None or not (self.fade_in or self.fade_out):
            return 1.0
        a = int(self.offset) + int(round(self.cues[k][0] * self.fps))
        b = int(self.offset) + int(round(self.cues[k][1] * self.fps)) - 1
        f = 1.0
        if self.fade_in:
            f = min(f, (i - a + 1) / (int(self.fade_in) + 1))
        if self.fade_out:
            f = min(f, (b - i + 1) / (int(self.fade_out) + 1))
        return max(0.0, min(1.0, f))

    def picture(self, i, scale):
        k = self._cue(i)
        if k is None:
            return None
        fd = render_text(self.cues[k][2], self.style, scale)
        self._last = (fd.full_width, fd.full_height)
        return fd

    def full_size(self):
        if self._last is None:
            fd = render_text(self.cues[0][2], self.style, 0.25)
            self._last = (fd.full_width, fd.full_height)
        return self._last

    def pos_at(self, i, n_base, bfw, bfh):
        return self.pos

    def frames_text(self):
        return f"{len(self.cues)} lines"

    def to_dict(self, rel_to=None):
        d = {k: getattr(self, k) for k in KEYS}
        d.update(kind="srt", style=dict(self.style), pos=list(self.pos), path=self.path)
        if rel_to:
            try:
                d["rel"] = os.path.relpath(self.path, rel_to)
            except ValueError:
                pass
        return d


class AdjustLayer(TextLayer):
    """An adjustment layer: changes the colour of everything below it (the whole canvas)."""
    kind = "adjust"

    def __init__(self, adjust=None):
        TextLayer.__init__(self, "", {})
        self.adjust = dict(ADJUST)
        self.adjust.update(adjust or {})
        self.seq.label = self.name = "A  Adjustment"

    def changed(self):
        pass

    def picture(self, i, scale):
        return None

    def full_size(self):
        return (1, 1)

    def pos_at(self, i, n_base, bfw, bfh):
        return self.pos

    def frames_text(self):
        return Layer.frames_text(self).replace("still", "adjust")

    def to_dict(self, rel_to=None):
        d = {k: getattr(self, k) for k in KEYS}
        d.update(kind="adjust", adjust=dict(self.adjust), pos=list(self.pos))
        return d


def adjust_params(a):
    """The adjustment as numbers for the GPU and the CPU: gain (rgb), 3×3 colour matrix, gamma, contrast, offset."""
    import math
    gain = np.full(3, 2.0 ** float(a.get("exposure", 0.0)), np.float32)
    t = float(a.get("temperature", 0.0)) / 100.0
    gain *= np.array([1 + 0.25 * t, 1 + 0.04 * t, 1 - 0.25 * t], np.float32)
    ta = float(a.get("tint_amt", 0.0)) / 100.0
    if ta:
        tc = np.array(a.get("tint", ADJUST["tint"]), np.float32) / 255.0
        gain *= 1 - ta + ta * tc
    s = 1.0 + float(a.get("saturation", 0.0)) / 100.0
    h = math.radians(float(a.get("hue", 0.0)))
    lr, lg, lb = 0.2126, 0.7152, 0.0722
    S = np.array([[lr + (1 - lr) * s, lg - lg * s, lb - lb * s],
                  [lr - lr * s, lg + (1 - lg) * s, lb - lb * s],
                  [lr - lr * s, lg - lg * s, lb + (1 - lb) * s]], np.float32)
    c, n = math.cos(h), math.sin(h)
    Hm = np.array([[lr + c * (1 - lr) - n * lr, lg - c * lg - n * lg, lb - c * lb + n * (1 - lb)],
                   [lr - c * lr + n * 0.143, lg + c * (1 - lg) + n * 0.140, lb - c * lb - n * 0.283],
                   [lr - c * lr - n * (1 - lr), lg - c * lg + n * lg, lb + c * (1 - lb) + n * lb]], np.float32)
    M = Hm @ S
    sp = float(a.get("sepia", 0.0)) / 100.0
    if sp:                                                # brown-toned black and white, brightness kept
        tone = np.array([1.07, 0.86, 0.60], np.float32)
        tone /= float(tone @ np.array([lr, lg, lb], np.float32))
        Sep = np.outer(tone, np.array([lr, lg, lb], np.float32))
        M = ((1 - sp) * np.eye(3, dtype=np.float32) + sp * Sep) @ M
    M = M.astype(np.float32)
    return gain, M, float(a.get("gamma", 1.0)), float(a.get("contrast", 0.0)) / 100.0, float(a.get("offset", 0.0))


def apply_adjust(out, a, op):
    """In place on premultiplied linear RGBA: the adjusted picture mixed in by op."""
    gain, M, g, con, off = adjust_params(a)
    al = out[..., 3:4]
    c = np.where(al > 1e-6, out[..., :3] / np.maximum(al, 1e-6), 0.0) * gain
    c = c @ M.T
    if g != 1.0:
        c = np.sign(c) * np.abs(c) ** (1.0 / max(g, 0.01))
    if con:
        f = 1.0 + con if con < 0 else 1.0 / max(1.0 - con * 0.98, 0.02)
        c = np.where(c > 0, 0.18 * (np.maximum(c, 0) / 0.18) ** f, c)
    c = c + off
    out[..., :3] = out[..., :3] * (1 - op) + c * al * op


def colour_of(adjust, on=True):
    """The colour change that applies (None: none, or switched off)."""
    return None if (not on or adjust_is_default(adjust)) else adjust


def layer_from_dict(d):
    k = d.get("kind", "file")
    if k == "text":
        ly = TextLayer(d.get("text", ""), d.get("style"))
    elif k == "srt":
        ly = SubtitleLayer(d["path"], d.get("style"))
    elif k == "adjust":
        ly = AdjustLayer(d.get("adjust"))
    else:
        ly = Layer(d["path"])
    ly.apply_dict(d)
    if k in ("text", "srt"):
        ly.style.update(d.get("style") or {})
    if k == "text":
        ly.changed()
    return ly


class Composition:
    def __init__(self, base_seq):
        self.base = base_seq
        self.base_solo = False
        self.base_adjust = dict(ADJUST)                    # the base's own colour (Compose ▸ Base ▸ Colour)
        self.base_adjust_on = True
        self.layers = []                                  # bottom → top (drawn in this order over the base)
        self.active = True
        self.gpu = False                                  # the viewer composes it (the cache holds the base only)
        self.fps = 30.0                                   # for subtitles (their times are in seconds)
        self.version = 0

    def changed(self):
        self.version += 1

    def has_work(self):
        """Anything to compose: layers, or a colour change on the base."""
        return bool(self.layers) or colour_of(self.base_adjust, self.base_adjust_on) is not None

    # ---- the frame
    def render(self, i, proxy=1, layer=None):
        import core
        base = core.load_plain(self.base, i, proxy, layer)
        if base.error is not None or not self.active:
            return base
        use = [ly for ly in self.layers if ly.visible and ly.opacity > 0]
        if self.base_solo or any(ly.solo for ly in use):         # solo: only the solo layers (and the base if solo)
            use = [ly for ly in use if ly.solo]
            show_base = self.base_solo
        else:
            show_base = True
        base_lin = is_linear(self.base.paths[0], self.base)
        h, w = base.height, base.width
        out = _rgba(base.pixels)
        if not base_lin:
            out = _to_linear(out)
        if not show_base:
            out[:] = 0
        elif colour_of(self.base_adjust, self.base_adjust_on) is not None:
            apply_adjust(out, self.base_adjust, 1.0)
        for ly in use:
            j = ly.frame_index(i)
            if j is None:
                continue
            if ly.kind == "adjust":
                apply_adjust(out, ly.adjust, float(ly.opacity) * ly.fade(i, len(self.base)))
                continue
            if ly.kind != "file":
                if ly.kind == "srt":
                    ly.fps = self.fps
                fd = ly.picture(i, 1.0 / max(1, proxy))
            else:
                fd = core.load_plain(ly.seq, j, proxy, None)
            if fd is None or fd.error is not None or fd.pixels is None:
                continue
            px = _rgba(fd.pixels)
            if ly.alpha == "straight":
                px[..., :3] *= px[..., 3:4]
            elif ly.alpha == "ignore":
                px[..., 3] = 1.0
            if not ly.linear:
                px = _to_linear(px)
            if colour_of(ly.adjust, ly.adjust_on) is not None:   # the layer's own colour, before it is blended
                apply_adjust(px, ly.adjust, 1.0)
            r = layer_rect(ly.size, ly.scale, ly.pos_at(i, len(self.base), base.full_width, base.full_height),
                           base.full_width, base.full_height, fd.full_width, fd.full_height)
            px = _place(px, w, h, r)
            _blend(out, px, ly.blend, float(ly.opacity) * ly.fade(i, len(self.base)))
        if not base_lin:
            out = _from_linear(out)
        fd = core.FrameData()
        np.nan_to_num(out, copy=False, nan=0.0, posinf=65000.0, neginf=-65000.0)
        np.clip(out, -65000.0, 65000.0, out=out)                 # Divide & co.: stay inside half float
        fd.pixels = np.ascontiguousarray(out.astype(np.float16))
        fd.height, fd.width, fd.nch = fd.pixels.shape
        fd.full_width, fd.full_height = base.full_width, base.full_height
        fd.channel_names = ["R", "G", "B", "A"]
        fd.nbytes = fd.pixels.nbytes
        fd.load_ms = base.load_ms
        fd.compression = base.compression
        return fd

    # ---- the file
    def to_dict(self, folder=None):
        d = {"exrview": "layers", "version": 1, "base": os.path.abspath(self.base.paths[0]),
             "base_solo": self.base_solo, "active": self.active, "base_adjust": dict(self.base_adjust),
             "base_adjust_on": self.base_adjust_on,
             "layers": [ly.to_dict(folder) for ly in self.layers]}
        if folder:
            try:
                d["base_rel"] = os.path.relpath(d["base"], folder)
            except ValueError:
                pass
        return d

    def save(self, path):
        folder = os.path.dirname(os.path.abspath(path))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(folder), f, indent=1)


def read_file(path):
    """{'base': path, 'layers': [dict]} with the paths found (absolute, or beside the file)."""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    folder = os.path.dirname(os.path.abspath(path))

    def find(p, rel):
        if p and os.path.exists(p):
            return p
        if rel:
            q = os.path.normpath(os.path.join(folder, rel))
            if os.path.exists(q):
                return q
        return p
    d["base"] = find(d.get("base"), d.get("base_rel"))
    for ly in d.get("layers", []):
        ly["path"] = find(ly.get("path"), ly.get("rel"))
    return d


# ---------------------------------------------------------------- pixels (float32, premultiplied RGBA)
def _rgba(px):
    a = np.asarray(px, np.float32)
    h, w, n = a.shape
    out = np.empty((h, w, 4), np.float32)
    if n == 1:
        out[..., :3] = a[..., :1]
        out[..., 3] = 1.0
    elif n == 2:
        out[..., :3] = a[..., :1]
        out[..., 3] = a[..., 1]
    else:
        out[..., :3] = a[..., :3]
        out[..., 3] = a[..., 3] if n >= 4 else 1.0
    return out


def _unpremult(px):
    a = px[..., 3:4]
    return np.where(a > 1e-6, px[..., :3] / np.maximum(a, 1e-6), 0.0)


def _to_linear(px):
    if (px[..., 3] >= 0.9999).all():
        px[..., :3] = srgb_to_linear(px[..., :3])
        return px
    rgb = srgb_to_linear(_unpremult(px))
    px[..., :3] = rgb * px[..., 3:4]
    return px


def _from_linear(px):
    if (px[..., 3] >= 0.9999).all():
        px[..., :3] = linear_to_srgb(px[..., :3])
        return px
    rgb = linear_to_srgb(_unpremult(px))
    px[..., :3] = rgb * px[..., 3:4]
    return px


def _resize(px, w, h):
    if cv2 is not None:
        interp = cv2.INTER_AREA if w < px.shape[1] else cv2.INTER_LINEAR
        return cv2.resize(px, (max(1, w), max(1, h)), interpolation=interp)
    ys = (np.arange(h) * px.shape[0] / h).astype(int)
    xs = (np.arange(w) * px.shape[1] / w).astype(int)
    return px[ys][:, xs]


def _place(px, w, h, r):
    """The layer on a canvas w × h at the rectangle r (fractions), transparent around it."""
    lh, lw = px.shape[:2]
    x0, y0 = r[0] * w, r[1] * h
    tw, th = max(1, int(round((r[2] - r[0]) * w))), max(1, int(round((r[3] - r[1]) * h)))
    ix, iy = int(round(x0)), int(round(y0))
    if (tw, th) == (w, h) and (ix, iy) == (0, 0) and (lw, lh) == (w, h):
        return px
    if (tw, th) != (lw, lh):
        px = _resize(px, tw, th)
    out = np.zeros((h, w, 4), np.float32)
    sx, sy = max(0, -ix), max(0, -iy)
    dx, dy = max(0, ix), max(0, iy)
    cw, ch = min(tw - sx, w - dx), min(th - sy, h - dy)
    if cw > 0 and ch > 0:
        out[dy:dy + ch, dx:dx + cw] = px[sy:sy + ch, sx:sx + cw]
    return out

def _lum(c):
    return c[..., 0:1] * 0.3 + c[..., 1:2] * 0.59 + c[..., 2:3] * 0.11


def _clip_color(c):
    l = _lum(c)
    n = c.min(-1, keepdims=True)
    x = c.max(-1, keepdims=True)
    c = np.where(n < 0, l + (c - l) * l / np.maximum(l - n, 1e-6), c)
    return np.where(x > 1, l + (c - l) * (1 - l) / np.maximum(x - l, 1e-6), c)


def _set_lum(c, l):
    return _clip_color(c + (l - _lum(c)))


def _sat(c):
    return c.max(-1, keepdims=True) - c.min(-1, keepdims=True)


def _set_sat(c, s):
    mx = c.max(-1, keepdims=True)
    mn = c.min(-1, keepdims=True)
    rng = mx - mn
    return np.where(rng > 1e-6, (c - mn) * s / np.maximum(rng, 1e-6), 0.0)


def _dodge(b, s):
    return np.where(b <= 0, 0.0, np.where(s >= 1, 1.0, np.minimum(1.0, b / np.maximum(1 - s, 1e-6))))


def _burn(b, s):
    return np.where(b >= 1, 1.0, np.where(s <= 0, 0.0, 1 - np.minimum(1.0, (1 - b) / np.maximum(s, 1e-6))))


def blend_fn(mode, b, s):
    """B(base, layer) on straight (unpremultiplied) colour – the W3C / After Effects formulas."""
    if mode == "Multiply":
        return b * s
    if mode == "Screen":
        return b + s - b * s
    if mode == "Darken":
        return np.minimum(b, s)
    if mode == "Lighten":
        return np.maximum(b, s)
    if mode == "Color Burn":
        return _burn(b, s)
    if mode == "Linear Burn":
        return np.maximum(b + s - 1, 0)
    if mode == "Color Dodge":
        return _dodge(b, s)
    if mode in ("Darker Color", "Lighter Color"):
        pick = (_lum(s) < _lum(b)) if mode == "Darker Color" else (_lum(s) > _lum(b))
        return np.where(pick, s, b)
    if mode == "Hard Light":
        return np.where(s <= 0.5, b * 2 * s, b + (2 * s - 1) - b * (2 * s - 1))
    if mode == "Overlay":
        return np.where(b <= 0.5, s * 2 * b, s + (2 * b - 1) - s * (2 * b - 1))
    if mode == "Soft Light":
        d = np.where(b <= 0.25, ((16 * b - 12) * b + 4) * b, np.sqrt(np.maximum(b, 0)))
        return np.where(s <= 0.5, b - (1 - 2 * s) * b * (1 - b), b + (2 * s - 1) * (d - b))
    if mode == "Linear Light":
        return np.maximum(b + 2 * s - 1, 0)
    if mode == "Vivid Light":
        return np.where(s <= 0.5, _burn(b, 2 * s), _dodge(b, 2 * (s - 0.5)))
    if mode == "Pin Light":
        return np.where(s <= 0.5, np.minimum(b, 2 * s), np.maximum(b, 2 * s - 1))
    if mode == "Hard Mix":
        return np.where(b + s >= 1, 1.0, 0.0)
    if mode == "Difference":
        return np.abs(b - s)
    if mode == "Exclusion":
        return b + s - 2 * b * s
    if mode == "Subtract":
        return np.maximum(b - s, 0)
    if mode == "Divide":
        return b / np.maximum(s, 1e-4)
    if mode == "Hue":
        return _set_lum(_set_sat(s, _sat(b)), _lum(b))
    if mode == "Saturation":
        return _set_lum(_set_sat(b, _sat(s)), _lum(b))
    if mode == "Color":
        return _set_lum(s, _lum(b))
    if mode == "Luminosity":
        return _set_lum(b, _lum(s))
    return s


def _blend(out, px, mode, op):
    """The layer px over out (both premultiplied RGBA float32), in place."""
    a = px[..., 3:4] * op
    if mode == "Add":
        out[..., :3] += px[..., :3] * op
        out[..., 3:4] += a * (1.0 - out[..., 3:4])
    elif mode == "Stencil Alpha":
        out *= 1.0 - op + op * px[..., 3:4]
    elif mode == "Silhouette Alpha":
        out *= 1.0 - a
    elif mode == "Normal" or mode not in BLENDS:          # premultiplied "over"
        out[..., :3] = px[..., :3] * op + out[..., :3] * (1.0 - a)
        out[..., 3:4] = a + out[..., 3:4] * (1.0 - a)
    else:                                                 # separable / non-separable modes (W3C compositing)
        ab = out[..., 3:4]
        cb = _unpremult(out)
        cs = _unpremult(px)
        bl = blend_fn(mode, cb, cs)
        out[..., :3] = cs * a * (1 - ab) + cb * ab * (1 - a) + a * ab * bl
        out[..., 3:4] = a + ab * (1.0 - a)
    np.clip(out[..., 3:4], 0.0, 1.0, out=out[..., 3:4])


# ---------------------------------------------------------------- the panel
def show(main):
    from PySide6 import QtWidgets
    if main.seq is None or main.viewer.model is not None:
        QtWidgets.QMessageBox.information(main, "Compose", "Open a sequence, video or picture first – it becomes "
                                          "the base (the canvas) and the layers go over it.")
        return
    d = getattr(main, "_layers_dlg", None)
    try:
        if d is not None and d.isVisible():
            d.raise_()
            d.activateWindow()
            return
    except RuntimeError:
        pass
    d = _cls()(main)
    main._layers_dlg = d
    d.show()


class _Mover:
    """Compose ▸ Move on the view: the left button drags the selected layer (Shift: along one axis only)."""

    def __init__(self, panel):
        self.panel = panel
        self.drag = None

    def _geom(self):
        v = self.panel.main.viewer
        fd = v.frame
        ly = self.panel._sel()
        if fd is None or ly is None:
            return None
        ix, iy, iw, ih, _W, _H = v.image_rect()
        d = v._dpr()
        if ly.kind == "adjust":
            return None
        lfw, lfh = ly.full_size()
        cur = self.panel.main.cur
        n_b = len(self.panel.main.seq)
        r = layer_rect(ly.size, ly.scale, ly.pos_at(cur, n_b, fd.full_width, fd.full_height),
                       fd.full_width, fd.full_height, lfw, lfh)
        return ly, (ix / d, iy / d, max(1e-6, iw / d), max(1e-6, ih / d)), r, (fd.full_width, fd.full_height)

    def press(self, e):
        from PySide6 import QtCore
        if e.button() != QtCore.Qt.LeftButton:
            return False
        g = self._geom()
        if g is None:
            return False
        self.drag = (e.position(), tuple(g[0].pos), g)
        self.panel.main.viewer.setCursor(QtCore.Qt.ClosedHandCursor)
        return True

    def move(self, e):
        from PySide6 import QtCore
        if self.drag is None:
            self.panel.main.viewer.setCursor(QtCore.Qt.OpenHandCursor)
            return False
        start, p0, (ly, img, _r, (bfw, bfh)) = self.drag
        dx = (e.position().x() - start.x()) * bfw / img[2]
        dy = (e.position().y() - start.y()) * bfh / img[3]
        if e.modifiers() & QtCore.Qt.ShiftModifier:          # along one axis
            if abs(dx) > abs(dy):
                dy = 0.0
            else:
                dx = 0.0
        nx, ny = p0[0] + dx, p0[1] + dy
        self.snapped = None
        if not (e.modifiers() & QtCore.Qt.ControlModifier):   # Ctrl: no snapping
            nx, ny = self._snap(ly, nx, ny, _r, p0, img, bfw, bfh)
        ly.pos = (round(nx), round(ny))
        self.panel._pos_to_controls()
        c = self.panel.comp()
        c.changed()
        if c.gpu:
            self.panel.main.layers_changed()                  # instant on the GPU
        else:
            self.panel.main.viewer.update()                   # the outline follows; composed on release
        return True

    def _lines(self, bfw, bfh):
        """Where the layer may snap: the picture's edges and middle, the guides, the grid / thirds when shown."""
        xs, ys = [0.0, bfw / 2, float(bfw)], [0.0, bfh / 2, float(bfh)]
        v = self.panel.main.viewer
        ov = getattr(v, "overlays", None)
        if ov is not None:
            st = ov.s
            if st.get("guides_on"):
                for o, p in ov.guides:
                    (xs if o == "v" else ys).append(float(p))
            if st.get("on"):
                grids = []
                if st.get("grid"):
                    grids.append((max(1, int(st.get("cols", 4))), max(1, int(st.get("rows", 4)))))
                if st.get("thirds"):
                    grids.append((3, 3))
                for cols, rows in grids:
                    xs += [bfw * k / cols for k in range(1, cols)]
                    ys += [bfh * k / rows for k in range(1, rows)]
        return xs, ys

    def _snap(self, ly, nx, ny, r0, p0, img, bfw, bfh):
        """Move (nx, ny) so an edge or the middle of the layer sits on a line, when within 8 screen pixels."""
        w = (r0[2] - r0[0]) * bfw
        h = (r0[3] - r0[1]) * bfh
        x0 = r0[0] * bfw + (nx - p0[0])                      # the layer's left / top where the mouse put it
        y0 = r0[1] * bfh + (ny - p0[1])
        thr_x = 8 * bfw / img[2]
        thr_y = 8 * bfh / img[3]
        xs, ys = self._lines(bfw, bfh)
        best = None
        for edge in (x0, x0 + w / 2, x0 + w):
            for L in xs:
                if abs(L - edge) <= thr_x and (best is None or abs(L - edge) < abs(best[0])):
                    best = (L - edge, L)
        bx = best
        best = None
        for edge in (y0, y0 + h / 2, y0 + h):
            for L in ys:
                if abs(L - edge) <= thr_y and (best is None or abs(L - edge) < abs(best[0])):
                    best = (L - edge, L)
        by = best
        self.snapped = (bx[1] if bx else None, by[1] if by else None)
        return nx + (bx[0] if bx else 0.0), ny + (by[0] if by else 0.0)

    def release(self, e):
        from PySide6 import QtCore
        if self.drag is None:
            return False
        self.drag = None
        self.snapped = None
        self.panel.main.viewer.setCursor(QtCore.Qt.OpenHandCursor)
        self.panel.main.layers_changed()
        return True

    def paint(self, p):
        from PySide6 import QtCore, QtGui
        g = self._geom()
        if g is None:
            return
        ly, (ix, iy, iw, ih), r, _b = g
        rect = QtCore.QRectF(ix + r[0] * iw, iy + r[1] * ih, (r[2] - r[0]) * iw, (r[3] - r[1]) * ih)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 160), 3))
        p.drawRect(rect)
        pen = QtGui.QPen(QtGui.QColor("#ffd24a"), 1.5, QtCore.Qt.DashLine)
        p.setPen(pen)
        p.drawRect(rect)
        f = p.font()
        f.setPointSizeF(9)
        p.setFont(f)
        txt = f"{ly.name}   x {int(ly.pos[0])}  y {int(ly.pos[1])}" + (f"   {ly.scale * 100:g} %" if ly.scale != 1 else "")
        fm = QtGui.QFontMetrics(f)
        tr = QtCore.QRectF(rect.left(), rect.top() - fm.height() - 6, fm.horizontalAdvance(txt) + 10, fm.height() + 4)
        if tr.top() < 2:
            tr.moveTop(rect.top() + 4)
        p.fillRect(tr, QtGui.QColor(0, 0, 0, 170))
        p.setPen(QtGui.QColor("#ffd24a"))
        p.drawText(tr, QtCore.Qt.AlignCenter, txt)
        sn = getattr(self, "snapped", None)
        if sn and self.drag is not None:
            bfw, bfh = _b
            p.setPen(QtGui.QPen(QtGui.QColor("#ff5fd7"), 1))
            if sn[0] is not None:
                x = ix + sn[0] / bfw * iw
                p.drawLine(QtCore.QPointF(x, iy), QtCore.QPointF(x, iy + ih))
            if sn[1] is not None:
                y = iy + sn[1] / bfh * ih
                p.drawLine(QtCore.QPointF(ix, y), QtCore.QPointF(ix + iw, y))


_C = {}


def _cls():
    if "c" in _C:
        return _C["c"]
    from PySide6 import QtCore, QtGui, QtWidgets

    class _Tree(QtWidgets.QTreeWidget):
        """The layer list: a click on the colour icon switches that colour without selecting the row;
        a layer row dragged up or down with the mouse changes the order (a line shows where it goes)."""
        colourClicked = QtCore.Signal(object)
        layerDragged = QtCore.Signal(int, int)            # layer index, slot among the layer rows (0 = top)

        _press = None                                     # (pos, layer index) of a left press on a layer row
        _slot = None                                      # while dragging: where it would go

        def _n_layers(self):
            return sum(1 for r in range(self.topLevelItemCount())
                       if (self.topLevelItem(r).data(0, QtCore.Qt.UserRole) or 0) >= 0
                       and self.topLevelItem(r).data(0, QtCore.Qt.UserRole) is not None)

        def _slot_at(self, pos):
            n = self._n_layers()
            it = self.itemAt(pos)
            if it is None:
                return n
            r = self.indexOfTopLevelItem(it)
            k = it.data(0, QtCore.Qt.UserRole)
            if k == -2:
                return 0
            if k == -1:
                return n
            rc = self.visualItemRect(it)
            return (r - 1) + (1 if pos.y() > rc.center().y() else 0)

        def mousePressEvent(self, e):
            pos = e.position().toPoint()
            it = self.itemAt(pos)
            if it is not None and self.columnAt(pos.x()) == 6 and e.button() == QtCore.Qt.LeftButton:
                self.colourClicked.emit(it)
                return
            self._press, self._slot = None, None
            if it is not None and e.button() == QtCore.Qt.LeftButton:
                k = it.data(0, QtCore.Qt.UserRole)
                if k is not None and k >= 0:
                    self._press = (pos, k)
            super().mousePressEvent(e)

        def mouseMoveEvent(self, e):
            if self._press is not None and e.buttons() & QtCore.Qt.LeftButton:
                pos = e.position().toPoint()
                if self._slot is not None or (pos - self._press[0]).manhattanLength() >= \
                        QtWidgets.QApplication.startDragDistance():
                    if self._slot is None:
                        self.viewport().setCursor(QtCore.Qt.ClosedHandCursor)
                    self._slot = self._slot_at(pos)
                    self.viewport().update()
                    return
            super().mouseMoveEvent(e)

        def mouseReleaseEvent(self, e):
            if self._slot is not None and self._press is not None:
                k, slot = self._press[1], self._slot
                self._press, self._slot = None, None
                self.viewport().unsetCursor()
                self.viewport().update()
                self.layerDragged.emit(k, slot)
                return
            self._press, self._slot = None, None
            super().mouseReleaseEvent(e)

        def paintEvent(self, e):
            super().paintEvent(e)
            if self._slot is None:
                return
            # the line between rows: above layer row `slot`, or below the last layer
            rows = [self.topLevelItem(r) for r in range(self.topLevelItemCount())]
            lay_rows = [it for it in rows if (it.data(0, QtCore.Qt.UserRole) is not None
                                              and it.data(0, QtCore.Qt.UserRole) >= 0)]
            if not lay_rows:
                return
            if self._slot < len(lay_rows):
                y = self.visualItemRect(lay_rows[self._slot]).top()
            else:
                y = self.visualItemRect(lay_rows[-1]).bottom() + 1
            p = QtGui.QPainter(self.viewport())
            col = self.palette().color(QtGui.QPalette.Highlight).lighter(130)
            p.setPen(QtGui.QPen(col, 3))
            p.drawLine(4, y, self.viewport().width() - 4, y)
            p.setBrush(col)
            p.drawEllipse(QtCore.QPoint(6, y), 4, 4)
            p.end()

        def mouseDoubleClickEvent(self, e):
            if self.columnAt(e.position().toPoint().x()) == 6:
                return
            super().mouseDoubleClickEvent(e)

    _ICONS = {}

    def colour_icon(on):
        """A small colour wheel: full colour when the colour change is on, a faint grey ring when off."""
        if on in _ICONS:
            return _ICONS[on]
        pm = QtGui.QPixmap(32, 32)
        pm.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        r = QtCore.QRectF(4, 4, 24, 24)
        if on:
            g = QtGui.QConicalGradient(16, 16, 90)
            for t, col in ((0.0, "#ff4040"), (0.17, "#ffd040"), (0.33, "#60e060"), (0.5, "#40d0ff"),
                           (0.67, "#4060ff"), (0.83, "#e040e0"), (1.0, "#ff4040")):
                g.setColorAt(t, QtGui.QColor(col))
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QBrush(g))
            p.drawEllipse(r)
            p.setBrush(QtGui.QColor(255, 255, 255, 200))
            p.drawEllipse(QtCore.QRectF(12, 12, 8, 8))
        else:
            p.setPen(QtGui.QPen(QtGui.QColor(150, 150, 155, 110), 3))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawEllipse(r)
            p.drawLine(QtCore.QPointF(8, 24), QtCore.QPointF(24, 8))
        p.end()
        _ICONS[on] = QtGui.QIcon(pm)
        return _ICONS[on]

    class Panel(QtWidgets.QDialog):
        def __init__(self, main):
            super().__init__(main, QtCore.Qt.Tool)
            self.main = main
            self.setWindowTitle("Compose – layers over the open sequence")
            self.setAcceptDrops(True)                         # drop files here: they become layers
            self.resize(600, 820)
            lay = QtWidgets.QVBoxLayout(self)
            self.lb_base = QtWidgets.QLabel()
            self.lb_base.setWordWrap(True)
            lay.addWidget(self.lb_base)
            self.ck_on = QtWidgets.QCheckBox("Compose (off: only the base, as opened)")
            self.ck_on.toggled.connect(self._on_toggled)
            lay.addWidget(self.ck_on)
            self.tree = _Tree()
            self.tree.colourClicked.connect(self._colour_clicked)
            self.tree.layerDragged.connect(self._layer_dragged)
            self.tree.setHeaderLabels(["Layer", "Blend", "Opacity", "Start", "End", "Frames", ""])
            self.tree.headerItem().setIcon(6, colour_icon(True))
            self.tree.headerItem().setToolTip(6, "Its own colour (the Colour tab): click the icon to switch it off / "
                                                 "on – shown when the row has a colour change")
            self.tree.header().moveSection(6, 1)              # shown right after the name, like the 3D locks
            self.tree.header().setSectionResizeMode(6, QtWidgets.QHeaderView.Fixed)
            self.tree.setColumnWidth(6, 30)
            self.tree.setIconSize(QtCore.QSize(16, 16))
            self.tree.headerItem().setToolTip(3, "The base frame where the layer starts – double-click to type it")
            self.tree.headerItem().setToolTip(4, "The base frame where it ends – double-click to type it "
                                                 "(shortens a layer: Length)")
            self.tree.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked |
                                      QtWidgets.QAbstractItemView.EditKeyPressed)
            self.tree.setRootIsDecorated(False)
            self.tree.header().setStretchLastSection(False)
            self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
            self.tree.itemChanged.connect(self._item_changed)
            self.tree.currentItemChanged.connect(lambda *_: self._load_controls())
            lay.addWidget(self.tree, 1)
            row = QtWidgets.QHBoxLayout()
            for txt, fn, tip in (("Add layer…", self.add, "A sequence (pick one frame), a video or a picture; it goes on top"),
                                 ("Text", self.add_text, "A text layer: a title, a caption, credits (Roll) or a "
                                  "running line (Crawl)"),
                                 ("Subtitles…", self.add_srt, "Subtitles from an .srt file – each line at its own "
                                  "time"),
                                 ("Adjust", self.add_adjust, "An adjustment layer: exposure, contrast, saturation, "
                                  "hue, temperature, tint … for everything below it"),
                                 ("Remove", self.remove, "Take the selected layer out"),
                                 ("▲", lambda: self.move(+1), "Move the selected layer up (over more) – or drag its row in the list"),
                                 ("▼", lambda: self.move(-1), "Move the selected layer down")):
                b = QtWidgets.QPushButton(txt)
                b.setToolTip(tip)
                b.clicked.connect(fn)
                row.addWidget(b)
            row.addStretch(1)
            for txt, fn, tip in (("Guide", lambda: self.main.show_compose_guide(),
                                  "How Compose works: blend modes, colour, memory (RAM, VRAM), speed"),
                                 ("Open…", self.open_file, "Open a saved layer set (.exrlayers)"),
                                 ("Save…", self.save_file, "Save the layers as a small .exrlayers file – it opens the "
                                  "base and the layers again"),
                                 ("To AE…", self.export_ae, "A script for After Effects (.jsx) that builds the same comp: "
                                  "the files, order, blend, opacity, fades, timing, position, text, subtitles, colour.\n"
                                  "In After Effects: File ▸ Scripts ▸ Run Script File…")):
                b = QtWidgets.QPushButton(txt)
                b.setToolTip(tip)
                b.clicked.connect(fn)
                row.addWidget(b)
            lay.addLayout(row)
            box = QtWidgets.QGroupBox("Selected layer")
            form = QtWidgets.QFormLayout(box)
            self.cb_blend = QtWidgets.QComboBox()
            self.cb_blend.setMaxVisibleItems(40)
            for gi, grp in enumerate(BLEND_GROUPS):
                if gi:
                    self.cb_blend.insertSeparator(self.cb_blend.count())
                for b_ in grp:
                    self.cb_blend.addItem(b_)
                    self.cb_blend.setItemData(self.cb_blend.count() - 1, BLEND_TIPS.get(b_, ""),
                                              QtCore.Qt.ToolTipRole)
            self.cb_blend.setToolTip("How the layer mixes with what is below – grouped like After Effects. "
                                     "Hover a mode in the list for what it does.\nIn linear light (EXR) the "
                                     "contrast modes (Overlay, Soft Light …) act on values above 1 too, as in AE "
                                     "32-bit.")
            self.cb_blend.currentTextChanged.connect(lambda v: self._set("blend", v))
            form.addRow("Blend", self.cb_blend)
            self.sl_op = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            self.sl_op.setRange(0, 100)
            self.lb_op = QtWidgets.QLabel()
            self.sl_op.valueChanged.connect(lambda v: (self.lb_op.setText(f"{v} %"), self._set("opacity", v / 100)))
            r = QtWidgets.QHBoxLayout()
            r.addWidget(self.sl_op, 1)
            r.addWidget(self.lb_op)
            form.addRow("Opacity", r)
            self.sp_off = QtWidgets.QSpinBox()
            self.sp_off.setRange(-100000, 100000)
            self.sp_off.setToolTip("Frames: the layer's first frame comes at this frame of the base "
                                   "(0 = together; a picture holds for every frame anyway)")
            self.sp_off.valueChanged.connect(lambda v: self._set("offset", v))
            b = QtWidgets.QPushButton("Start here")
            b.setToolTip("The layer starts at the current frame")
            b.clicked.connect(lambda: self.sp_off.setValue(self.main.cur))
            r = QtWidgets.QHBoxLayout()
            r.addWidget(self.sp_off, 1)
            r.addWidget(b)
            form.addRow("Offset", r)
            self.sp_len = QtWidgets.QSpinBox()
            self.sp_len.setRange(0, 1000000)
            self.sp_len.setSpecialValueText("to the end")
            self.sp_len.setSuffix(" frames")
            self.sp_len.setToolTip("How many frames of the layer are used, from its Start (Offset) on – a picture: for "
                                   "how long it shows.\n0 = all of it (a picture: to the end). The End column in "
                                   "the list sets it too.")
            self.sp_len.valueChanged.connect(lambda v: self._set("length", v))
            bl = QtWidgets.QPushButton("End here")
            bl.setToolTip("The picture shows up to the current frame")
            bl.clicked.connect(lambda: self.sp_len.setValue(max(1, self.main.cur - int(self.sp_off.value()) + 1)))
            r = QtWidgets.QHBoxLayout()
            r.addWidget(self.sp_len, 1)
            r.addWidget(bl)
            bio = QtWidgets.QPushButton("From In / Out")
            bio.setToolTip("The layer starts at the timeline's In point and ends at its Out point")
            bio.clicked.connect(self._from_in_out)
            r.addWidget(bio)
            self.bt_len_here = bl
            form.addRow("Length", r)
            self.sp_fin = QtWidgets.QSpinBox()
            self.sp_fout = QtWidgets.QSpinBox()
            for sp, key, tip in ((self.sp_fin, "fade_in", "Frames from nothing to full opacity at the layer's start"),
                                 (self.sp_fout, "fade_out", "Frames from full opacity to nothing at the layer's end "
                                  "(its last frame, or the end of the shot when it loops / holds)")):
                sp.setRange(0, 100000)
                sp.setSuffix(" fr")
                sp.setSpecialValueText("off")
                sp.setToolTip(tip)
                sp.valueChanged.connect(lambda v, key=key: self._set(key, v))
            r = QtWidgets.QHBoxLayout()
            r.addWidget(QtWidgets.QLabel("In"))
            r.addWidget(self.sp_fin, 1)
            r.addWidget(QtWidgets.QLabel("Out"))
            r.addWidget(self.sp_fout, 1)
            form.addRow("Fade", r)
            self.cb_alpha = QtWidgets.QComboBox()
            for k, v in ALPHAS.items():
                self.cb_alpha.addItem(v, k)
            self.cb_alpha.setToolTip("Auto suits EXR and PNG; Straight for files saved with unpremultiplied "
                                     "colour (dark or light fringes); Ignore: the layer is opaque")
            self.cb_alpha.currentIndexChanged.connect(lambda *_: self._set("alpha", self.cb_alpha.currentData()))
            form.addRow("Alpha", self.cb_alpha)
            self.cb_size = QtWidgets.QComboBox()
            for k, v in SIZES.items():
                self.cb_size.addItem(v, k)
            self.cb_size.setToolTip("When the layer is not the size of the base")
            self.cb_size.currentIndexChanged.connect(lambda *_: self._set("size", self.cb_size.currentData()))
            form.addRow("Size", self.cb_size)
            self.cb_time = QtWidgets.QComboBox()
            for k, v in TIMES.items():
                self.cb_time.addItem(v, k)
            self.cb_time.setToolTip("After the layer's last frame: gone (Once), from the start again (Loop), back and "
                                    "forth (Ping-Pong) or its last frame stays (Hold)")
            self.cb_time.currentIndexChanged.connect(lambda *_: self._set("time", self.cb_time.currentData()))
            self.cb_before = QtWidgets.QComboBox()
            for k, v in BEFORES.items():
                self.cb_before.addItem(v, k)
            self.cb_before.setToolTip("Before the layer's first frame (when Offset moves it later): not there, or its "
                                      "first frame already shows")
            self.cb_before.currentIndexChanged.connect(lambda *_: self._set("before", self.cb_before.currentData()))
            form.addRow("Before the start", self.cb_before)
            self.ck_freeze = QtWidgets.QCheckBox("Freeze on frame")
            self.ck_freeze.setToolTip("The layer shows this one frame of its own the whole time (like Freeze Frame "
                                      "in After Effects)")
            self.sp_freeze = QtWidgets.QSpinBox()
            self.sp_freeze.setToolTip("The layer's own frame number")
            bf = QtWidgets.QPushButton("Freeze here")
            bf.setToolTip("Freeze on the layer's frame that shows now")
            self.ck_freeze.toggled.connect(lambda *_: self._freeze_changed())
            self.sp_freeze.valueChanged.connect(lambda *_: self._freeze_changed())
            bf.clicked.connect(self._freeze_here)
            r = QtWidgets.QHBoxLayout()
            r.addWidget(self.ck_freeze)
            r.addWidget(self.sp_freeze, 1)
            r.addWidget(bf)
            self.bt_freeze_here = bf
            form.addRow("Freeze", r)
            form.addRow("After the end", self.cb_time)
            self.sp_x = QtWidgets.QDoubleSpinBox()
            self.sp_y = QtWidgets.QDoubleSpinBox()
            for sp in (self.sp_x, self.sp_y):
                sp.setRange(-100000, 100000)
                sp.setDecimals(0)
                sp.setSuffix(" px")
                sp.setToolTip("Moved by this many pixels of the base (right / down) – or drag it on the view")
                sp.valueChanged.connect(lambda *_: self._set("pos", (self.sp_x.value(), self.sp_y.value())))
            self.sp_scale = QtWidgets.QDoubleSpinBox()
            self.sp_scale.setRange(1, 2000)
            self.sp_scale.setDecimals(1)
            self.sp_scale.setSuffix(" %")
            self.sp_scale.setToolTip("Size of the layer (after Fit / Center / Stretch)")
            self.sp_scale.valueChanged.connect(lambda v: self._set("scale", v / 100.0))
            self.bt_move = QtWidgets.QPushButton("✥ Move on the view")
            self.bt_move.setCheckable(True)
            self.bt_move.setToolTip("While on, drag on the picture with the left button to move the selected layer\n"
                                    "(Shift: only across or only up / down). It snaps to the picture's edges and "
                                    "middle,\nthe guides and the grid / thirds when shown (Ctrl: no snapping).")
            self.bt_move.toggled.connect(self._move_mode)
            b2 = QtWidgets.QPushButton("Reset")
            b2.setToolTip("Back to the middle, 100 %")
            b2.clicked.connect(self._reset_place)
            r = QtWidgets.QHBoxLayout()
            r.addWidget(QtWidgets.QLabel("X"))
            r.addWidget(self.sp_x)
            r.addWidget(QtWidgets.QLabel("Y"))
            r.addWidget(self.sp_y)
            r.addWidget(QtWidgets.QLabel("Scale"))
            r.addWidget(self.sp_scale)
            form.addRow("Position", r)
            r = QtWidgets.QHBoxLayout()
            r.addWidget(self.bt_move, 1)
            r.addWidget(b2)
            form.addRow("", r)
            self.ck_solo = QtWidgets.QCheckBox("Solo – show only the solo layers")
            self.ck_solo.toggled.connect(lambda on: self._set("solo", on))
            form.addRow("", self.ck_solo)
            self.tabs = QtWidgets.QTabWidget()
            self.tabs.addTab(box, "Layer")
            self.tabs.addTab(self._text_tab(), "Text")
            self.tabs.addTab(self._adjust_tab(), "Adjustment")
            import grade as _gradelib                      # the Look: the old Grade, over the whole picture
            self.look = _gradelib.GradePanel(main, embedded=True)
            main._grade_panel = self.look
            self.tabs.addTab(self.look, "Look")
            lay.addWidget(self.tabs)
            self.box = box
            hint = QtWidgets.QLabel("Put together in linear light, like Nuke – the view settings stay as they are. "
                                    "Composed on the graphics card: changes show at once, each layer loads in "
                                    "its own cache. Export writes the composed frames (EXR, PNG, ProRes 4444 "
                                    "with alpha, MP4).")
            hint.setWordWrap(True)
            hint.setStyleSheet("color:#999;")
            lay.addWidget(hint)
            self.hint, self.hint_gpu = hint, hint.text()
            self.timer = QtCore.QTimer(self)
            self.timer.setSingleShot(True)
            self.timer.setInterval(30 if main.viewer.gpu_compose_ok() else 120)
            self.timer.timeout.connect(self.main.layers_changed)
            self.fill()

        # ---- the composition of the open sequence
        def comp(self, create=False):
            seq = self.main.seq
            if seq is None:
                return None
            c = getattr(seq, "compose", None)
            if c is None and create:
                c = seq.compose = Composition(seq)
                c.gpu = self.main.viewer.gpu_compose_ok()
            return c

        def fill(self):
            c = self.comp()
            if c is not None and not c.gpu and c.has_work():
                self.hint.setText("Composed on the CPU (the graphics card could not) – it works the same, but each "
                                  "change and every new frame takes longer. Export writes the composed frames.")
            else:
                self.hint.setText(self.hint_gpu)
            seq = self.main.seq
            self.lb_base.setText(f"<b>Base</b> (the canvas): {seq.label if seq else '–'}" +
                                 (f" – {len(seq)} frames" if seq else ""))
            self.ck_on.blockSignals(True)
            self.ck_on.setChecked(bool(c is None or c.active))
            self.ck_on.blockSignals(False)
            cur = self.tree.currentItem()
            cur_ly = cur.data(0, QtCore.Qt.UserRole) if cur is not None else None
            self.tree.blockSignals(True)
            self.tree.clear()
            pick = None
            g = self.main.grade
            it = QtWidgets.QTreeWidgetItem(["Look – colour over the whole picture", "", "", "", "",
                                            self._look_state()])
            it.setData(0, QtCore.Qt.UserRole, -2)
            it.setFlags((it.flags() | QtCore.Qt.ItemIsUserCheckable) & ~QtCore.Qt.ItemIsEditable)
            it.setCheckState(0, QtCore.Qt.Checked if g.on else QtCore.Qt.Unchecked)
            it.setToolTip(0, "The final look over everything (the old Grade): temperature, tint, contrast, lift / "
                             "gamma / gain, sepia, LUT and CDL – after the layers, as seen on screen.\n"
                             "Tick or Ctrl+G: on / off to compare before and after.")
            self.tree.addTopLevelItem(it)
            if cur_ly == -2:
                pick = it
            if c is not None:
                for k in range(len(c.layers) - 1, -1, -1):          # top first
                    ly = c.layers[k]
                    st_, en_ = self._start_end(ly)
                    it = QtWidgets.QTreeWidgetItem([ly.name, ly.blend, f"{int(round(ly.opacity * 100))} %",
                                                    st_, en_, ly.frames_text()])
                    it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable | QtCore.Qt.ItemIsEditable)
                    it.setCheckState(0, QtCore.Qt.Checked if ly.visible else QtCore.Qt.Unchecked)
                    it.setData(0, QtCore.Qt.UserRole, k)
                    it.setToolTip(0, ly.path + ("  (solo)" if ly.solo else ""))
                    if ly.solo:
                        it.setText(0, ly.name + "  · solo")
                    if ly.kind != "adjust":
                        self._colour_cell(it, ly.adjust, ly.adjust_on)
                    self.tree.addTopLevelItem(it)
                    if cur_ly == k:
                        pick = it
            bf = seq.frames if seq else [0]
            it = QtWidgets.QTreeWidgetItem([f"Base – {seq.label if seq else ''}", "", "", str(bf[0]), str(bf[-1]),
                                            f"{len(seq) if seq else 0} fr"])
            it.setData(0, QtCore.Qt.UserRole, -1)
            it.setFlags(it.flags() & ~QtCore.Qt.ItemIsUserCheckable & ~QtCore.Qt.ItemIsEditable)
            if c is not None:
                self._colour_cell(it, c.base_adjust, c.base_adjust_on)
            it.setToolTip(0, "The open sequence – the canvas. Its Colour tab changes its own colour, before the "
                             "layers go over it.")
            self.tree.addTopLevelItem(it)
            if cur_ly == -1:
                pick = it
            self.tree.blockSignals(False)
            if pick is None:
                pick = self._item_for(len(c.layers) - 1 if (c is not None and c.layers) else -1)
            self.tree.setCurrentItem(pick)
            self._load_controls()

        def _layer_dragged(self, k, slot):
            """A layer dragged in the list: slot = its new place among the layer rows (0 = the top one)."""
            c = self.comp()
            if c is None or not 0 <= k < len(c.layers):
                return
            vis = list(reversed(c.layers))                    # as listed: top first
            ly = c.layers[k]
            vi = vis.index(ly)
            if slot in (vi, vi + 1):
                return                                        # dropped where it was
            vis.pop(vi)
            vis.insert(slot - (1 if slot > vi else 0), ly)
            c.layers = list(reversed(vis))
            c.changed()
            self.fill()
            it = self._item_for(c.layers.index(ly))
            if it is not None:
                self.tree.setCurrentItem(it)
            self.main.layers_changed()

        def _colour_clicked(self, it):
            """A click on the colour icon: that row's own colour off / on (the row is not selected)."""
            c = self.comp()
            k = it.data(0, QtCore.Qt.UserRole)
            if c is None or k is None or k == -2:
                return
            if k == -1:
                if adjust_is_default(c.base_adjust):
                    return
                c.base_adjust_on = not c.base_adjust_on
                a, on = c.base_adjust, c.base_adjust_on
            elif 0 <= k < len(c.layers) and c.layers[k].kind != "adjust":
                ly = c.layers[k]
                if adjust_is_default(ly.adjust):
                    return
                ly.adjust_on = not ly.adjust_on
                a, on = ly.adjust, ly.adjust_on
            else:
                return
            self.tree.blockSignals(True)
            self._colour_cell(it, a, on)
            self.tree.blockSignals(False)
            self._sync_adj_on()
            c.changed()
            self.timer.start()

        def _colour_cell(self, it, adjust, on):
            """The Colour column: a tick while the row has a colour change (on / off), empty without one."""
            if adjust_is_default(adjust):
                it.setIcon(6, QtGui.QIcon())
                it.setToolTip(6, "No colour change (Colour tab)")
            else:
                it.setIcon(6, colour_icon(on))
                it.setToolTip(6, "Its own colour is " + ("on" if on else "off") + " – click to switch (before / after)")

        def _look_state(self):
            g = self.main.grade
            return "–" if g.is_identity() else ("on" if g.on else "off")

        def _item_for(self, k):
            for r in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(r)
                if it.data(0, QtCore.Qt.UserRole) == k:
                    return it
            return None

        def _row(self):
            """The selected row: a layer index, -1 the base, -2 the Look, None nothing."""
            it = self.tree.currentItem()
            return it.data(0, QtCore.Qt.UserRole) if it is not None else None

        def select_look(self):
            it = self._item_for(-2)
            if it is not None:
                self.tree.setCurrentItem(it)
            self.tabs.setCurrentIndex(3)

        def look_changed(self):
            """Ctrl+G, Look on B …: the Look row follows."""
            it = self._item_for(-2)
            if it is None:
                return
            self.tree.blockSignals(True)
            it.setCheckState(0, QtCore.Qt.Checked if self.main.grade.on else QtCore.Qt.Unchecked)
            it.setText(5, self._look_state())
            self.tree.blockSignals(False)

        def _sel(self):
            c = self.comp()
            it = self.tree.currentItem()
            if c is None or it is None:
                return None
            k = it.data(0, QtCore.Qt.UserRole)
            return c.layers[k] if k is not None and 0 <= k < len(c.layers) else None

        def _load_controls(self):
            ly = self._sel()
            row = self._row()
            self.box.setEnabled(ly is not None)
            self.tabs.setTabVisible(0, row is None or row >= 0)
            self.tabs.setTabVisible(3, row == -2)
            if row == -2:                                    # the Look: only its page
                self.tabs.setTabVisible(1, False)
                self.tabs.setTabVisible(2, False)
                self.look.load()
                self.tabs.setCurrentIndex(3)
                return
            if row == -1:                                    # the base: its own colour
                self.tabs.setTabVisible(1, False)
                self.tabs.setTabVisible(2, True)
                self.tabs.setTabText(2, "Colour")
                self.lb_adj_hint.setText("The base's own colour, before the layers go over it (in linear light). "
                                         "For the colour over everything, layers included: Look. Double-click a "
                                         "number to put it back.")
                self._load_adjust(None)
                self.tabs.setCurrentIndex(2)
                return
            if ly is None:
                self.tabs.setTabVisible(1, False)
                self.tabs.setTabVisible(2, False)
                return
            ws = (self.cb_blend, self.sl_op, self.sp_off, self.cb_alpha, self.cb_size, self.ck_solo, self.cb_time,
                  self.sp_x, self.sp_y, self.sp_scale, self.cb_before, self.ck_freeze, self.sp_freeze, self.sp_len,
                  self.sp_fin, self.sp_fout)
            for w in ws:
                w.blockSignals(True)
            self.cb_blend.setCurrentText(ly.blend)
            self.sl_op.setValue(int(round(ly.opacity * 100)))
            self.lb_op.setText(f"{int(round(ly.opacity * 100))} %")
            self.sp_off.setValue(int(ly.offset))
            self.cb_alpha.setCurrentIndex(max(0, self.cb_alpha.findData(ly.alpha)))
            self.cb_size.setCurrentIndex(max(0, self.cb_size.findData(ly.size)))
            self.ck_solo.setChecked(ly.solo)
            self.cb_time.setCurrentIndex(max(0, self.cb_time.findData(ly.time)))
            self.cb_before.setCurrentIndex(max(0, self.cb_before.findData(ly.before)))
            self.cb_before.setEnabled(True)
            still = len(ly.seq) == 1
            self.sp_len.setValue(int(ly.length))
            self.sp_fin.setValue(int(ly.fade_in))
            self.sp_fout.setValue(int(ly.fade_out))
            self.sp_len.setEnabled(True)
            self.bt_len_here.setEnabled(True)
            self.cb_time.setEnabled(True)
            fr = ly.seq.frames
            self.sp_freeze.setRange(min(fr), max(fr))
            self.ck_freeze.setChecked(ly.freeze is not None)
            self.sp_freeze.setValue(fr[ly.freeze] if ly.freeze is not None else fr[0])
            for w_ in (self.ck_freeze, self.sp_freeze, self.bt_freeze_here):
                w_.setEnabled(len(fr) > 1)
            self.sp_freeze.setEnabled(len(fr) > 1 and ly.freeze is not None)
            self.sp_x.setValue(ly.pos[0])
            self.sp_y.setValue(ly.pos[1])
            self.sp_scale.setValue(ly.scale * 100)
            for w in ws:
                w.blockSignals(False)
            gen = ly.kind != "file"
            for w_ in (self.cb_alpha, self.cb_size):
                w_.setEnabled(not gen)
            for w_ in (self.ck_freeze, self.sp_freeze, self.bt_freeze_here):
                w_.setEnabled(not gen and len(ly.seq.frames) > 1)
            if ly.kind == "srt":
                for w_ in (self.sp_len, self.bt_len_here, self.cb_time, self.cb_before):
                    w_.setEnabled(False)
            if ly.kind == "adjust":
                for w_ in (self.sp_x, self.sp_y, self.sp_scale, self.bt_move, self.cb_blend):
                    w_.setEnabled(False)
            else:
                for w_ in (self.sp_x, self.sp_y, self.sp_scale, self.bt_move, self.cb_blend):
                    w_.setEnabled(True)
            self.tabs.setTabVisible(1, ly.kind in ("text", "srt"))
            self.tabs.setTabVisible(2, True)
            self.tabs.setTabText(2, "Adjustment" if ly.kind == "adjust" else "Colour")
            self.lb_adj_hint.setText(
                "Changes everything below this layer (in linear light). Its Opacity, Fade and time (Start, End) work "
                "as for any layer – e.g. a grade that fades in." if ly.kind == "adjust" else
                "This layer's own colour, before it is blended – the layers below are not touched. Double-click a "
                "number to put it back.")
            self._load_adjust(ly)
            if ly.kind in ("text", "srt"):
                self._load_text(ly)
                if self.tabs.currentIndex() in (2, 3):
                    self.tabs.setCurrentIndex(1)
            elif ly.kind == "adjust":
                if self.tabs.currentIndex() != 2:
                    self.tabs.setCurrentIndex(2)
            elif self.tabs.currentIndex() in (1, 3):
                self.tabs.setCurrentIndex(0)
            self.main.viewer.update()

        def _set(self, key, v):
            ly = self._sel()
            if ly is None or getattr(ly, key) == v:
                return
            setattr(ly, key, v)
            it = self.tree.currentItem()
            self.tree.blockSignals(True)
            it.setText(1, ly.blend)
            it.setText(2, f"{int(round(ly.opacity * 100))} %")
            st_, en_ = self._start_end(ly)
            it.setText(3, st_)
            it.setText(4, en_)
            it.setText(0, ly.name + ("  · solo" if ly.solo else ""))
            it.setText(5, ly.frames_text())
            self.tree.blockSignals(False)
            self.comp().changed()
            self.timer.start()

        # ---- text / subtitles
        def _color_button(self, getter, setter):
            b = QtWidgets.QToolButton()
            b.setFixedWidth(34)

            def paint():
                b.setStyleSheet(f"background:{getter()}; border:1px solid #666;")

            def pick():
                c = QtWidgets.QColorDialog.getColor(QtGui.QColor(getter()), self, "Colour")
                if c.isValid():
                    setter(c.name())
                    paint()
            b.clicked.connect(pick)
            b.repaint_colour = paint
            return b

        def _text_tab(self):
            w = QtWidgets.QWidget()
            g = QtWidgets.QGridLayout(w)
            self.ed_text = QtWidgets.QPlainTextEdit()
            self.ed_text.setMaximumHeight(90)
            self.ed_text.setPlaceholderText("Type the text (Enter = a new line)")
            self.ed_text.textChanged.connect(self._text_edited)
            g.addWidget(self.ed_text, 0, 0, 1, 6)
            self.cb_font = QtWidgets.QFontComboBox()
            self.cb_font.setToolTip("Every font installed in Windows")
            self.cb_font.currentFontChanged.connect(lambda f: self._st("font", f.family()))
            g.addWidget(QtWidgets.QLabel("Font"), 1, 0)
            g.addWidget(self.cb_font, 1, 1, 1, 3)
            self.bt_b = QtWidgets.QToolButton()
            self.bt_b.setText("B")
            self.bt_b.setCheckable(True)
            self.bt_b.toggled.connect(lambda on: self._st("bold", on))
            self.bt_i = QtWidgets.QToolButton()
            self.bt_i.setText("I")
            self.bt_i.setCheckable(True)
            self.bt_i.toggled.connect(lambda on: self._st("italic", on))
            g.addWidget(self.bt_b, 1, 4)
            g.addWidget(self.bt_i, 1, 5)
            self.sp_fsize = QtWidgets.QDoubleSpinBox()
            self.sp_fsize.setRange(2, 4000)
            self.sp_fsize.setDecimals(0)
            self.sp_fsize.setSuffix(" px")
            self.sp_fsize.setToolTip("Letter size in pixels of the base")
            self.sp_fsize.valueChanged.connect(lambda v: self._st("size", v))
            self.bt_col = self._color_button(lambda: self._cur_style("color"), lambda c: self._st("color", c))
            self.cb_align = QtWidgets.QComboBox()
            for k, v in (("left", "Left"), ("center", "Centre"), ("right", "Right")):
                self.cb_align.addItem(v, k)
            self.cb_align.currentIndexChanged.connect(lambda *_: self._st("align", self.cb_align.currentData()))
            self.sp_lsp = QtWidgets.QDoubleSpinBox()
            self.sp_lsp.setRange(0.5, 4)
            self.sp_lsp.setSingleStep(0.05)
            self.sp_lsp.setToolTip("Line spacing")
            self.sp_lsp.valueChanged.connect(lambda v: self._st("spacing", v))
            g.addWidget(QtWidgets.QLabel("Size"), 2, 0)
            g.addWidget(self.sp_fsize, 2, 1)
            g.addWidget(self.bt_col, 2, 2)
            g.addWidget(self.cb_align, 2, 3)
            g.addWidget(QtWidgets.QLabel("Lines"), 2, 4)
            g.addWidget(self.sp_lsp, 2, 5)
            self.sp_ol = QtWidgets.QDoubleSpinBox()
            self.sp_ol.setRange(0, 200)
            self.sp_ol.setDecimals(1)
            self.sp_ol.setSpecialValueText("off")
            self.sp_ol.setSuffix(" px")
            self.sp_ol.valueChanged.connect(lambda v: self._st("outline", v))
            self.bt_olc = self._color_button(lambda: self._cur_style("outline_color"),
                                             lambda c: self._st("outline_color", c))
            g.addWidget(QtWidgets.QLabel("Outline"), 3, 0)
            g.addWidget(self.sp_ol, 3, 1)
            g.addWidget(self.bt_olc, 3, 2)
            self.sp_sh = QtWidgets.QDoubleSpinBox()
            self.sp_sh.setRange(0, 500)
            self.sp_sh.setDecimals(1)
            self.sp_sh.setSuffix(" px")
            self.sp_sh.setToolTip("Shadow distance (down and right)")
            self.sp_sh.valueChanged.connect(lambda v: self._st("shadow", v))
            self.sp_shb = QtWidgets.QDoubleSpinBox()
            self.sp_shb.setRange(0, 500)
            self.sp_shb.setDecimals(1)
            self.sp_shb.setSuffix(" blur")
            self.sp_shb.valueChanged.connect(lambda v: self._st("shadow_blur", v))
            self.sp_sho = QtWidgets.QSpinBox()
            self.sp_sho.setRange(0, 100)
            self.sp_sho.setSuffix(" %")
            self.sp_sho.setSpecialValueText("off")
            self.sp_sho.valueChanged.connect(lambda v: self._st("shadow_opacity", v / 100))
            self.bt_shc = self._color_button(lambda: self._cur_style("shadow_color"),
                                             lambda c: self._st("shadow_color", c))
            g.addWidget(QtWidgets.QLabel("Shadow"), 4, 0)
            g.addWidget(self.sp_sh, 4, 1)
            g.addWidget(self.sp_shb, 4, 2, 1, 2)
            g.addWidget(self.sp_sho, 4, 4)
            g.addWidget(self.bt_shc, 4, 5)
            self.sp_box = QtWidgets.QSpinBox()
            self.sp_box.setRange(0, 100)
            self.sp_box.setSuffix(" %")
            self.sp_box.setSpecialValueText("off")
            self.sp_box.setToolTip("A box behind the text (its opacity)")
            self.sp_box.valueChanged.connect(lambda v: self._st("box", v / 100))
            self.sp_boxp = QtWidgets.QDoubleSpinBox()
            self.sp_boxp.setRange(0, 3)
            self.sp_boxp.setSingleStep(0.05)
            self.sp_boxp.setToolTip("Room around the text (× the letter size)")
            self.sp_boxp.valueChanged.connect(lambda v: self._st("box_pad", v))
            self.bt_boxc = self._color_button(lambda: self._cur_style("box_color"), lambda c: self._st("box_color", c))
            g.addWidget(QtWidgets.QLabel("Box"), 5, 0)
            g.addWidget(self.sp_box, 5, 1)
            g.addWidget(self.sp_boxp, 5, 2, 1, 2)
            g.addWidget(self.bt_boxc, 5, 4)
            self.cb_motion = QtWidgets.QComboBox()
            for k, v in MOTIONS.items():
                self.cb_motion.addItem(v, k)
            self.cb_motion.setToolTip("Roll: from below the picture to above it over the layer's time – end credits."
                                      "\nCrawl: from right to left – a running line. The time it takes sets the speed.")
            self.cb_motion.currentIndexChanged.connect(lambda *_: (self._st("motion", self.cb_motion.currentData()),
                                                                   self._dur_sync()))
            g.addWidget(QtWidgets.QLabel("Motion"), 6, 0)
            g.addWidget(self.cb_motion, 6, 1)
            self.sp_dur = QtWidgets.QDoubleSpinBox()
            self.sp_dur.setRange(0.1, 36000)
            self.sp_dur.setDecimals(1)
            self.sp_dur.setSingleStep(0.5)
            self.sp_dur.setPrefix("takes ")
            self.sp_dur.setSuffix(" s")
            self.sp_dur.setToolTip("How long the roll / crawl takes from start to end – more seconds = slower.\n"
                                   "It is the layer's Length (Layer tab), shown in seconds at the timeline's FPS.")
            self.sp_dur.valueChanged.connect(self._dur_changed)
            g.addWidget(self.sp_dur, 6, 2, 1, 2)
            self.sp_track = QtWidgets.QDoubleSpinBox()
            self.sp_track.setRange(-50, 500)
            self.sp_track.setDecimals(1)
            self.sp_track.setSuffix(" px")
            self.sp_track.setToolTip("Space between the letters (tracking), in pixels at full size; below 0 = tighter")
            self.sp_track.valueChanged.connect(lambda v: self._st("tracking", v))
            g.addWidget(QtWidgets.QLabel("Letters"), 3, 4)
            g.addWidget(self.sp_track, 3, 5)
            mv = QtWidgets.QPushButton("✥ Move on the view")      # the same switch as on the Layer tab
            mv.setCheckable(True)
            mv.setToolTip(self.bt_move.toolTip())
            mv.toggled.connect(self.bt_move.setChecked)
            self.bt_move.toggled.connect(lambda on: (mv.blockSignals(True), mv.setChecked(on), mv.blockSignals(False)))
            g.addWidget(mv, 7, 1, 1, 3)
            self.bt_move_text = mv
            g.setRowStretch(7, 1)
            return w

        def _cur_style(self, k):
            ly = self._sel()
            return (ly.style if ly is not None and ly.kind in ("text", "srt") else TEXT_STYLE)[k]

        def _load_text(self, ly):
            st = ly.style
            ws = (self.ed_text, self.cb_font, self.bt_b, self.bt_i, self.sp_fsize, self.cb_align, self.sp_lsp,
                  self.sp_ol, self.sp_sh, self.sp_shb, self.sp_sho, self.sp_box, self.sp_boxp, self.cb_motion)
            for w in ws:
                w.blockSignals(True)
            self.ed_text.setPlainText(ly.text if ly.kind == "text" else "")
            self.ed_text.setEnabled(ly.kind == "text")
            self.ed_text.setPlaceholderText("Type the text (Enter = a new line)" if ly.kind == "text" else
                                            f"Subtitles from {os.path.basename(ly.path)} – {len(ly.cues)} lines")
            self.cb_font.setCurrentFont(QtGui.QFont(st["font"]))
            self.bt_b.setChecked(bool(st["bold"]))
            self.bt_i.setChecked(bool(st["italic"]))
            self.sp_fsize.setValue(float(st["size"]))
            self.cb_align.setCurrentIndex(max(0, self.cb_align.findData(st["align"])))
            self.sp_lsp.setValue(float(st["spacing"]))
            self.sp_ol.setValue(float(st["outline"]))
            self.sp_sh.setValue(float(st["shadow"]))
            self.sp_shb.setValue(float(st["shadow_blur"]))
            self.sp_sho.setValue(int(round(float(st["shadow_opacity"]) * 100)))
            self.sp_box.setValue(int(round(float(st["box"]) * 100)))
            self.sp_boxp.setValue(float(st["box_pad"]))
            self.cb_motion.setCurrentIndex(max(0, self.cb_motion.findData(st.get("motion", "static"))))
            self.cb_motion.setEnabled(ly.kind == "text")
            self.sp_track.blockSignals(True)
            self.sp_track.setValue(float(st.get("tracking", 0.0)))
            self.sp_track.blockSignals(False)
            for w in ws:
                w.blockSignals(False)
            self._dur_sync()
            for b in (self.bt_col, self.bt_olc, self.bt_shc, self.bt_boxc):
                b.repaint_colour()

        def _fps(self):
            try:
                return max(1.0, float(self.main.sp_fps.value()))
            except Exception:                                    # noqa: BLE001
                return 30.0

        def _dur_sync(self):
            """The roll / crawl time in seconds (from the layer's span)."""
            ly = self._sel()
            moving = ly is not None and ly.kind == "text" and ly.style.get("motion", "static") != "static"
            self.sp_dur.setEnabled(moving)
            if ly is None or self.main.seq is None:
                return
            a, b = ly.span(len(self.main.seq))
            self.sp_dur.blockSignals(True)
            self.sp_dur.setValue(max(1, b - a + 1) / self._fps())
            self.sp_dur.blockSignals(False)

        def _dur_changed(self, v):
            ly = self._sel()
            if ly is None or ly.kind != "text":
                return
            n = max(1, int(round(v * self._fps())))
            self._set("length", n)
            self.sp_len.blockSignals(True)
            self.sp_len.setValue(n)
            self.sp_len.blockSignals(False)

        def _st(self, k, v):
            ly = self._sel()
            if ly is None or ly.kind not in ("text", "srt") or ly.style.get(k) == v:
                return
            ly.style[k] = v
            ly._last = None
            self.comp().changed()
            self.timer.start()

        def _text_edited(self):
            ly = self._sel()
            if ly is None or ly.kind != "text":
                return
            ly.text = self.ed_text.toPlainText()
            ly._last = None
            ly.changed()
            it = self.tree.currentItem()
            if it is not None:
                self.tree.blockSignals(True)
                it.setText(0, ly.name)
                self.tree.blockSignals(False)
            self.comp().changed()
            self.timer.start()

        # ---- adjustment
        def _adjust_tab(self):
            w = QtWidgets.QWidget()
            f = QtWidgets.QFormLayout(w)
            self.adj = {}
            self.ck_adj_on = QtWidgets.QCheckBox("Colour on (untick: before / after)")
            self.ck_adj_on.setToolTip("Switch this colour change off and on – the same as the tick in the Colour "
                                      "column of the list")
            self.ck_adj_on.toggled.connect(self._adj_on_toggled)
            f.addRow(self.ck_adj_on)
            spec = (("exposure", "Exposure (stops)", -5, 5, 100), ("gamma", "Gamma", 0.2, 3, 100),
                    ("contrast", "Contrast", -100, 100, 1), ("saturation", "Saturation", -100, 100, 1),
                    ("hue", "Hue", -180, 180, 1), ("temperature", "Temperature", -100, 100, 1),
                    ("tint_amt", "Tint", 0, 100, 1), ("offset", "Offset (lift)", -0.5, 0.5, 1000),
                    ("sepia", "Sepia", 0, 100, 1))
            for k, lab, lo, hi, sc in spec:
                sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
                sl.setRange(int(lo * sc), int(hi * sc))
                lb = QtWidgets.QLabel()
                lb.setMinimumWidth(42)
                lb.setToolTip("Double-click: back to the start value")
                lb.mouseDoubleClickEvent = lambda _e, k=k: self._adj_set(k, ADJUST[k], reload=True)
                sl.valueChanged.connect(lambda v, k=k, sc=sc, lb=lb: (lb.setText(f"{v / sc:g}"),
                                                                       self._adj_set(k, v / sc)))
                r = QtWidgets.QHBoxLayout()
                r.addWidget(sl, 1)
                r.addWidget(lb)
                if k == "tint_amt":
                    self.bt_tintc = self._color_button(
                        lambda: "#%02x%02x%02x" % tuple(self._cur_adj("tint")),
                        lambda c: self._adj_set("tint", tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))))
                    r.addWidget(self.bt_tintc)
                f.addRow(lab, r)
                self.adj[k] = (sl, lb, sc)
            hint = QtWidgets.QLabel()
            hint.setWordWrap(True)
            hint.setStyleSheet("color:#999;")
            self.lb_adj_hint = hint
            f.addRow(hint)
            b = QtWidgets.QPushButton("Reset all")
            b.clicked.connect(lambda: ([self._adj_set(k, v) for k, v in ADJUST.items()], self._load_adjust()))
            f.addRow("", b)
            return w

        def _adj_target(self, create=False):
            """The colour settings the Colour tab shows: the selected layer's, or the base's."""
            if self._row() == -1:
                c = self.comp(create=create)
                return c.base_adjust if c is not None else None
            ly = self._sel()
            return ly.adjust if ly is not None else None

        def _adj_on_get(self):
            if self._row() == -1:
                c = self.comp()
                return True if c is None else c.base_adjust_on
            ly = self._sel()
            return True if ly is None else ly.adjust_on

        def _sync_adj_on(self):
            row = self._row()
            ly = self._sel()
            self.ck_adj_on.blockSignals(True)
            self.ck_adj_on.setChecked(self._adj_on_get())
            self.ck_adj_on.blockSignals(False)
            self.ck_adj_on.setVisible(row == -1 or (ly is not None and ly.kind != "adjust"))

        def _adj_on_toggled(self, on):
            it = self.tree.currentItem()
            row = self._row()
            c = self.comp(create=row == -1)
            if c is None or it is None:
                return
            if row == -1:
                c.base_adjust_on = on
                a = c.base_adjust
            else:
                ly = self._sel()
                if ly is None:
                    return
                ly.adjust_on = on
                a = ly.adjust
            self.tree.blockSignals(True)
            self._colour_cell(it, a, on)
            self.tree.blockSignals(False)
            c.changed()
            self.timer.start()

        def _cur_adj(self, k):
            a = self._adj_target()
            return (a if a is not None else ADJUST).get(k, ADJUST[k])

        def _load_adjust(self, _ly=None):
            a = self._adj_target()
            if a is None:
                a = ADJUST
            for k, (sl, lb, sc) in self.adj.items():
                sl.blockSignals(True)
                sl.setValue(int(round(float(a.get(k, ADJUST[k])) * sc)))
                sl.blockSignals(False)
                lb.setText(f"{float(a.get(k, ADJUST[k])):g}")
            self.bt_tintc.repaint_colour()
            self._sync_adj_on()

        def _adj_set(self, k, v, reload=False):
            a = self._adj_target(create=True)
            if a is None:
                return
            a[k] = v
            if reload:
                self._load_adjust()
            it = self.tree.currentItem()
            if self._row() == -1:
                c = self.comp()
                if it is not None:
                    self.tree.blockSignals(True)
                    if not adjust_is_default(c.base_adjust) and not c.base_adjust_on:
                        c.base_adjust_on = True                    # touching a slider switches it on
                    self._colour_cell(it, c.base_adjust, c.base_adjust_on)
                    self.tree.blockSignals(False)
                self._sync_adj_on()
                c.active = True
                c.changed()
                self.timer.start()
                return
            ly = self._sel()
            if it is not None and ly.kind != "adjust":
                self.tree.blockSignals(True)
                if not ly.adjust_on and not adjust_is_default(ly.adjust):
                    ly.adjust_on = True                            # touching a slider switches it on
                self._colour_cell(it, ly.adjust, ly.adjust_on)
                self.tree.blockSignals(False)
                self._sync_adj_on()
            self.comp().changed()
            self.timer.start()

        # ---- adding generated layers
        def _base_h(self):
            fd = self.main.viewer.frame
            return fd.full_height if fd is not None else 1080

        def _push(self, ly):
            c = self.comp(create=True)
            c.layers.append(ly)
            c.active = True
            c.changed()
            self.fill()
            self.tree.setCurrentItem(self._item_for(len(c.layers) - 1))
            self.main.layers_changed()

        def add_text(self):
            h = self._base_h()
            ly = TextLayer("Title", {"size": round(h * 0.08), "shadow": max(1.0, round(h * 0.004)),
                                     "shadow_blur": max(1.0, round(h * 0.006))})
            self._push(ly)
            self.tabs.setCurrentIndex(1)
            self.ed_text.setFocus()
            self.ed_text.selectAll()

        def add_srt(self):
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Subtitles", self.main.settings.value("last_dir", ""),
                                                            "Subtitles (*.srt);;All files (*)")
            if not path:
                return
            h = self._base_h()
            try:
                ly = SubtitleLayer(path, {"size": round(h * 0.05), "outline": max(1.0, round(h * 0.0025)),
                                          "shadow": max(1.0, round(h * 0.002)),
                                          "shadow_blur": max(1.0, round(h * 0.003))})
            except Exception as e:                              # noqa: BLE001
                QtWidgets.QMessageBox.warning(self, "Subtitles", f"{os.path.basename(path)}: {e}")
                return
            ly.pos = (0.0, round(h * 0.38))                        # near the bottom
            ly.fps = self.main.sp_fps.value()
            self._push(ly)
            self.tabs.setCurrentIndex(1)

        def add_adjust(self):
            self._push(AdjustLayer())
            self.tabs.setCurrentIndex(2)

        def _from_in_out(self):
            ly = self._sel()
            m_ = self.main
            if ly is None or (m_.in_idx is None and m_.out_idx is None):
                m_.statusBar().showMessage("Set In and / or Out on the timeline first (the In / Out buttons)", 5000)
                return
            a = m_.in_idx if m_.in_idx is not None else int(ly.offset)
            b = m_.out_idx if m_.out_idx is not None else len(m_.seq) - 1
            ly.offset = int(a)
            n_ = len(ly.seq)
            ly.length = max(1, int(b) - int(a) + 1)
            if n_ > 1 and ly.length > n_ and ly.time == "once" and ly.freeze is None:
                ly.time = "hold"
            self.comp().changed()
            self.fill()
            self.main.layers_changed()

        def _pos_to_controls(self):
            ly = self._sel()
            if ly is None:
                return
            for sp, v in ((self.sp_x, ly.pos[0]), (self.sp_y, ly.pos[1])):
                sp.blockSignals(True)
                sp.setValue(v)
                sp.blockSignals(False)

        def _freeze_changed(self):
            ly = self._sel()
            if ly is None:
                return
            if self.ck_freeze.isChecked():
                fr = ly.seq.frames
                v = self.sp_freeze.value()
                k = min(range(len(fr)), key=lambda q: abs(fr[q] - v))   # the nearest frame that exists
                self._set("freeze", k)
            else:
                self._set("freeze", None)
            self.sp_freeze.setEnabled(self.ck_freeze.isChecked())

        def _freeze_here(self):
            ly = self._sel()
            if ly is None:
                return
            ly_f, ly.freeze = ly.freeze, None
            j = ly.frame_index(self.main.cur)
            ly.freeze = ly_f
            j = 0 if j is None else j
            self.sp_freeze.blockSignals(True)
            self.sp_freeze.setValue(ly.seq.frames[j])
            self.sp_freeze.blockSignals(False)
            self.ck_freeze.setChecked(True)
            self._freeze_changed()

        def _move_mode(self, on):
            v = self.main.viewer
            v.layer_mover = _Mover(self) if on else None
            v.setCursor(QtCore.Qt.OpenHandCursor if on else QtCore.Qt.ArrowCursor)
            v.update()

        def _reset_place(self):
            ly = self._sel()
            if ly is None:
                return
            ly.pos, ly.scale = (0.0, 0.0), 1.0
            self._load_controls()
            self.comp().changed()
            self.main.layers_changed()

        def _start_end(self, ly):
            """Start and end of the layer as base frame numbers (text for the list)."""
            bf = self.main.seq.frames
            a, b = ly.span(len(bf))
            if ly.kind == "srt":
                return str(bf[a]) if a < len(bf) else "–", "…"
            if ly.before == "hold":
                a = max(0, int(ly.offset))
            first = bf[0] + int(ly.offset)
            last = bf[0] + b if b >= a else first - 1
            return str(first), str(last)

        def _edit_start_end(self, it, col):
            ly = self._sel()
            k = it.data(0, QtCore.Qt.UserRole)
            c = self.comp()
            if c is None or k is None or k < 0 or k >= len(c.layers):
                return
            ly = c.layers[k]
            bf0 = self.main.seq.frames[0]
            try:
                v = int(round(float(it.text(col).strip().replace(",", "."))))
            except ValueError:
                v = None
            if v is not None and col == 3:                      # Start: the layer moves (Offset)
                ly.offset = v - bf0
            elif v is not None and col == 4 and ly.kind != "srt":   # End: the layer is shortened / lengthened
                n_ = len(ly.seq)
                want = max(1, v - bf0 - int(ly.offset) + 1)
                ly.length = want
                if n_ > 1 and want > n_ and ly.time == "once" and ly.freeze is None:
                    ly.time = "hold"                            # longer than it is: its last frame stays
            c.changed()
            self.tree.blockSignals(True)
            st_, en_ = self._start_end(ly)
            it.setText(3, st_)
            it.setText(4, en_)
            it.setText(5, ly.frames_text())
            self.tree.blockSignals(False)
            self._load_controls()
            self.main.layers_changed()

        def _item_changed(self, it, col):
            c = self.comp()
            k = it.data(0, QtCore.Qt.UserRole)
            if col in (3, 4):
                self._edit_start_end(it, col)
                return
            if k == -2 and col == 0:                            # the Look on / off (as Ctrl+G)
                if (it.checkState(0) == QtCore.Qt.Checked) != self.main.grade.on:
                    self.main.toggle_grade()
                return
            if c is None or k is None or k < 0 or col != 0:
                return
            on = it.checkState(0) == QtCore.Qt.Checked
            if c.layers[k].visible != on:
                c.layers[k].visible = on
                c.changed()
                self.timer.start()

        def _on_toggled(self, on):
            c = self.comp(create=on)
            if c is None:
                return
            c.active = on
            c.changed()
            self.main.layers_changed()

        # ---- buttons
        def add(self):
            import core
            exts = " ".join("*" + e for e in sorted(set(core.IMAGE_EXTS) | set(getattr(core, "VIDEO_EXTS", ()))))
            paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
                self, "Add a layer (one frame of a sequence is enough)", self.main.settings.value("last_dir", ""),
                f"Pictures, sequences and videos ({exts});;All files (*)")
            if not paths:
                return
            self.add_paths(paths)

        def add_paths(self, paths):
            c = self.comp(create=True)
            added = 0
            seen = {ly.seq.paths[0] for ly in c.layers}
            for p in paths:
                try:
                    ly = Layer(p)
                except Exception as e:                          # noqa: BLE001
                    QtWidgets.QMessageBox.warning(self, "Add a layer", f"{os.path.basename(p)}: {e}")
                    continue
                if ly.seq.paths[0] in seen:                    # several frames of one sequence picked: one layer
                    continue
                seen.add(ly.seq.paths[0])
                try:                                           # smaller than the canvas (a logo): its own size
                    import core
                    a_ = core.load_plain(ly.seq, 0, 1, None)
                    b_ = core.load_plain(self.main.seq, 0, 4, None)
                    if a_.error is None and b_.error is None and \
                            a_.full_width < b_.full_width and a_.full_height < b_.full_height:
                        ly.size = "center"
                except Exception:                              # noqa: BLE001
                    pass
                c.layers.append(ly)
                added += 1
            if added:
                c.active = True
                c.changed()
                self.fill()
                self.tree.setCurrentItem(self._item_for(len(c.layers) - 1))
                self.main.layers_changed()

        def remove(self):
            c = self.comp()
            ly = self._sel()
            if c is None or ly is None:
                return
            c.layers.remove(ly)
            c.changed()
            self.fill()
            self.main.layers_changed()

        def move(self, d):
            c = self.comp()
            ly = self._sel()
            if c is None or ly is None:
                return
            k = c.layers.index(ly)
            j = k + d
            if not 0 <= j < len(c.layers):
                return
            c.layers[k], c.layers[j] = c.layers[j], c.layers[k]
            c.changed()
            self.fill()
            for r in range(self.tree.topLevelItemCount()):
                if self.tree.topLevelItem(r).data(0, QtCore.Qt.UserRole) == j:
                    self.tree.setCurrentItem(self.tree.topLevelItem(r))
            self.main.layers_changed()

        def export_ae(self):
            c = self.comp()
            if c is None or not c.has_work():
                QtWidgets.QMessageBox.information(self, "To After Effects", "Add a layer first.")
                return
            import aeexport
            seq = self.main.seq
            start = os.path.join(self.main.settings.value("last_dir", "") or os.path.dirname(seq.paths[0]),
                                 os.path.splitext(seq.label.replace("#", ""))[0].rstrip("._- ") + "_compose.jsx")
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Compose for After Effects", start,
                                                            "After Effects script (*.jsx)")
            if not path:
                return
            if not path.lower().endswith(".jsx"):
                path += ".jsx"
            fd = self.main.viewer.frame
            size = (fd.full_width, fd.full_height) if fd is not None else self.main.seq_full_size() \
                if hasattr(self.main, "seq_full_size") else (1920, 1080)
            try:
                notes = aeexport.write(path, c, size, self._fps())
            except Exception as e:                               # noqa: BLE001
                QtWidgets.QMessageBox.warning(self, "To After Effects", f"Could not write it: {e}")
                return
            if self.main.grade.active():
                notes = notes + ["The Look (use Look ▸ Save .cube… and Apply Color LUT on an adjustment layer)"]
            msg = (f"Saved {os.path.basename(path)}.\n\nIn After Effects: File ▸ Scripts ▸ Run Script File… and pick "
                   "it – the comp is built with the files where they are now.")
            if notes:
                msg += "\n\nNot exported (no simple match in After Effects):\n• " + "\n• ".join(notes)
            QtWidgets.QMessageBox.information(self, "To After Effects", msg)

        def save_file(self):
            c = self.comp()
            if c is None or not c.has_work():
                QtWidgets.QMessageBox.information(self, "Save layers", "Add a layer (or change the base's colour) first.")
                return
            stem = os.path.splitext(self.main.seq.label.replace("#", "").rstrip("._ "))[0] or "layers"
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Save the layers", os.path.join(os.path.dirname(self.main.seq.paths[0]), stem + FILE_EXT),
                f"EXR View layers (*{FILE_EXT})")
            if not path:
                return
            if not path.lower().endswith(FILE_EXT):
                path += FILE_EXT
            try:
                c.save(path)
            except Exception as e:                              # noqa: BLE001
                QtWidgets.QMessageBox.warning(self, "Save layers", str(e))
                return
            self.main.statusBar().showMessage(f"Layers saved: {os.path.basename(path)} – open it like a sequence "
                                              "(Open…, drag and drop)", 8000)

        def open_file(self):
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open layers", self.main.settings.value(
                "last_dir", ""), f"EXR View layers (*{FILE_EXT})")
            if path:
                self.main.open_layers_file(path)

        def dragEnterEvent(self, e):
            if e.mimeData().hasUrls():
                e.acceptProposedAction()

        def dropEvent(self, e):
            paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            if paths:
                e.acceptProposedAction()
                self.add_paths(paths)

        def closeEvent(self, e):
            if self.bt_move.isChecked():
                self.bt_move.setChecked(False)
            if self.timer.isActive():
                self.timer.stop()
                self.main.layers_changed()
            super().closeEvent(e)

    _C["c"] = Panel
    return Panel
