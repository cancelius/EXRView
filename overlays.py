"""
EXR View - view overlays: centre cross, grid, rule of thirds, golden ratio, diagonals,
safe areas, aspect-ratio masks, rulers and guides. Only drawn on screen – never exported.
"""
import json
import math

from PySide6 import QtCore, QtGui, QtWidgets

RULER = 18                     # ruler thickness in logical pixels
GUIDE_HIT = 8                  # how close (logical px) the mouse must be to grab a guide
GUIDE_HIT_MOD = 40             # … with Ctrl or Shift held (grabs the nearest guide from further away)

COLOURS = [("Yellow", "#ffd66b"), ("White", "#ffffff"), ("Cyan", "#5fd7ff"), ("Magenta", "#ff6bd6"),
           ("Green", "#6bff8a"), ("Red", "#ff5a50"), ("Black", "#000000")]
def swatch(colour, size=12):
    pm = QtGui.QPixmap(size, size)
    pm.fill(QtGui.QColor(colour))
    return QtGui.QIcon(pm)


def fill_guide_colour_menu(menu, ov, changed, parent=None):
    """Guide colour choices (presets + Custom…) into menu; changed() is called after a pick."""
    cur = QtGui.QColor(ov.s.get("guide_colour", "#5fd7ff")).name().lower()
    known = False
    for n, c in COLOURS:
        a = menu.addAction(swatch(c), n)
        a.setCheckable(True)
        a.setChecked(cur == c.lower())
        known = known or cur == c.lower()
        a.triggered.connect(lambda _=False, c=c: (ov.set(guide_colour=c), changed()))
    menu.addSeparator()
    a = menu.addAction(swatch(cur), "Custom…" if known else f"Custom…  ({cur})")
    a.setCheckable(True)
    a.setChecked(not known)

    def pick():
        col = QtWidgets.QColorDialog.getColor(QtGui.QColor(cur), parent, "Guide colour")
        if col.isValid():
            ov.set(guide_colour=col.name())
            changed()
    a.triggered.connect(pick)


ASPECTS = [("2.39 : 1  (scope)", 2.39), ("2.35 : 1", 2.35), ("2 : 1", 2.0), ("1.85 : 1  (flat)", 1.85),
           ("16 : 9", 16 / 9), ("4 : 3", 4 / 3), ("1 : 1", 1.0), ("4 : 5  (portrait)", 0.8),
           ("9 : 16  (vertical)", 9 / 16)]

def _num(v):
    return f"{v:g}"


def custom_label(s):
    """The custom ratio as it was typed: 5760 × 1080 (5.333 : 1) – or 2.4 : 1 for a bare number."""
    w, h = float(s.get("custom_w", s.get("custom_ratio", 2.0))), float(s.get("custom_h", 1.0))
    if abs(h - 1.0) < 1e-9:
        return f"{_num(w)} : 1"
    return f"{_num(w)} × {_num(h)}  ({w / h:.3g} : 1)"


def parse_ratio(text):
    """'5760 x 1080', '5760×1080', '32:9', '32/9' or '2.4' -> (w, h), or None."""
    import re
    s = (text or "").strip().lower().replace(",", ".")
    m = re.fullmatch(r"\s*([0-9]*\.?[0-9]+)\s*(?:[x×*:/]\s*([0-9]*\.?[0-9]+))?\s*(?::\s*1)?\s*", s)
    if not m:
        return None
    w = float(m.group(1))
    h = float(m.group(2)) if m.group(2) else 1.0
    if w <= 0 or h <= 0 or not (0.01 <= w / h <= 100):
        return None
    return w, h


DEFAULTS = {
    "on": False,               # master switch for the overlays (rulers and guides have their own)
    "center": True,
    "grid": False, "rows": 4, "cols": 4,
    "thirds": False,
    "golden": False,
    "diagonals": False,
    "safe": False, "action": 93.0, "title": 90.0,
    "aspect": False, "ratio": 2.39, "custom_ratio": 2.0, "custom_w": 2.0, "custom_h": 1.0, "mask": 0.6,
    "colour": "#ffd66b", "opacity": 0.8,
    "rulers": False,
    "guides_on": True, "guides_locked": False, "guide_colour": "#5fd7ff",
    "ruler_unit": "px", "dpi": 300.0, "dpi_auto": True,
}

UNITS = [("px", "Pixels"), ("%", "Percent"), ("uv", "UV 0–1"), ("mm", "Millimetres"), ("cm", "Centimetres"),
         ("in", "Inches")]
PHYSICAL = ("mm", "cm", "in")
BASE_STEP = {"px": 1.0, "%": 1.0, "uv": 0.01, "mm": 1.0, "cm": 0.1, "in": 0.1}   # guide step without keys


class UnitMap:
    """Image pixels <-> ruler units along x or y (UV v runs from the bottom up)."""

    def __init__(self, unit, img_w, img_h, dpi, origin=None):
        self.unit, self.w, self.h, self.dpi = unit, max(1e-9, float(img_w)), max(1e-9, float(img_h)), float(dpi or 300)
        self.origin = origin       # (x, y) image px of the rulers' 0, or None

    def per_px(self, axis):
        u = self.unit
        n = self.w if axis == "x" else self.h
        return {"px": 1.0, "%": 100.0 / n, "uv": 1.0 / n, "mm": 25.4 / self.dpi, "cm": 2.54 / self.dpi,
                "in": 1.0 / self.dpi}[u]

    def _o(self, axis):
        if self.origin is None:
            return self.h if (self.unit == "uv" and axis == "y") else 0.0   # UV v: 0 at the bottom
        return float(self.origin[0] if axis == "x" else self.origin[1])

    def to_unit(self, px, axis):
        if self.unit == "uv" and axis == "y":
            return (self._o(axis) - px) / self.h          # v grows upwards
        return (px - self._o(axis)) * self.per_px(axis)

    def to_px(self, v, axis):
        if self.unit == "uv" and axis == "y":
            return self._o(axis) - v * self.h
        return v / self.per_px(axis) + self._o(axis)

    def text(self, px, axis, decimals=None):
        v = self.to_unit(px, axis)
        if decimals is None:
            decimals = {"px": 1, "%": 2, "uv": 4, "mm": 1, "cm": 2, "in": 3}[self.unit]
        s = f"{v:.{decimals}f}".rstrip("0").rstrip(".")
        return s + {"px": " px", "%": " %", "uv": "", "mm": " mm", "cm": " cm", "in": " in"}[self.unit]


_DPI_CACHE = {}


def file_dpi(path):
    """Print resolution stored in an image file (dots per inch), or None."""
    if not path:
        return None
    if path in _DPI_CACHE:
        return _DPI_CACHE[path]
    dpi = None
    try:
        import OpenImageIO as oiio
        inp = oiio.ImageInput.open(path)
        if inp is not None:
            sp = inp.spec()
            x = sp.getattribute("XResolution")
            unit = str(sp.getattribute("ResolutionUnit") or "").lower()
            inp.close()
            if x and float(x) > 0:
                if unit in ("in", "inch", "2"):
                    dpi = float(x)
                elif unit in ("cm", "3"):
                    dpi = float(x) * 2.54
    except Exception:
        dpi = None
    _DPI_CACHE[path] = dpi
    return dpi


class Overlays:
    def __init__(self, settings):
        self.settings = settings
        self.s = dict(DEFAULTS)
        try:
            self.s.update(json.loads(settings.value("overlays", "{}") or "{}"))
        except Exception:
            pass
        # [("v" | "h", position in image pixels)] – they belong to the open sequence (kept in session and
        # look files), so a newly opened sequence starts without guides
        self.guides = []
        self.origin = None         # (x, y) image pixels where the rulers' 0 is (None: the image's top-left)

    def __getitem__(self, k):
        return self.s[k]

    def set(self, **kw):
        self.s.update(kw)
        self.save()

    def save(self):
        self.settings.setValue("overlays", json.dumps(self.s))

    def any_overlay(self):
        s = self.s
        return s["on"] and any(s[k] for k in ("center", "grid", "thirds", "golden", "diagonals", "safe", "aspect"))


# ------------------------------------------------------------------ drawing
def _pen(colour, opacity, width=1.0, dash=False):
    c = QtGui.QColor(colour)
    c.setAlphaF(max(0.05, min(1.0, opacity)))
    pen = QtGui.QPen(c, width)
    pen.setCosmetic(True)
    if dash:
        pen.setStyle(QtCore.Qt.DashLine)
    return pen


def paint_overlays(p, ov, rects, pano, view_w, view_h):
    """rects: image rectangles on screen (logical px), one per shown image."""
    s = ov.s
    if not s["on"]:
        return
    pen = _pen(s["colour"], s["opacity"])
    p.setBrush(QtCore.Qt.NoBrush)
    if pano:
        # 360 view: only the centre of the view makes sense (the image is projected)
        if s["center"]:
            _center(p, pen, QtCore.QRectF(0, 0, view_w, view_h))
        return
    for r in rects:
        p.save()
        p.setClipRect(QtCore.QRectF(0, 0, view_w, view_h))
        if s["aspect"]:
            ratio = s["ratio"] if s["ratio"] > 0 else s["custom_ratio"]
            _aspect(p, r, ratio, s["mask"], pen)
        if s["grid"]:
            _grid(p, pen, r, max(1, int(s["rows"])), max(1, int(s["cols"])))
        if s["thirds"]:
            _grid(p, pen, r, 3, 3)
        if s["golden"]:
            g = 1 / ((1 + 5 ** 0.5) / 2)            # 0.618
            p.setPen(pen)
            for f in (1 - g, g):
                x = r.left() + r.width() * f
                y = r.top() + r.height() * f
                p.drawLine(QtCore.QPointF(x, r.top()), QtCore.QPointF(x, r.bottom()))
                p.drawLine(QtCore.QPointF(r.left(), y), QtCore.QPointF(r.right(), y))
        if s["diagonals"]:
            p.setPen(pen)
            p.drawLine(r.topLeft(), r.bottomRight())
            p.drawLine(r.topRight(), r.bottomLeft())
        if s["safe"]:
            for pct, dash in ((s["action"], False), (s["title"], True)):
                k = max(1.0, min(100.0, pct)) / 100.0
                w, h = r.width() * k, r.height() * k
                p.setPen(_pen(s["colour"], s["opacity"], 1.0, dash))
                p.drawRect(QtCore.QRectF(r.center().x() - w / 2, r.center().y() - h / 2, w, h))
        if s["center"]:
            _center(p, pen, r)
        p.restore()


def _grid(p, pen, r, rows, cols):
    p.setPen(pen)
    for i in range(1, cols):
        x = r.left() + r.width() * i / cols
        p.drawLine(QtCore.QPointF(x, r.top()), QtCore.QPointF(x, r.bottom()))
    for j in range(1, rows):
        y = r.top() + r.height() * j / rows
        p.drawLine(QtCore.QPointF(r.left(), y), QtCore.QPointF(r.right(), y))


def _center(p, pen, r):
    c = r.center()
    k = max(8.0, min(40.0, min(r.width(), r.height()) * 0.04))
    p.setPen(pen)
    p.drawLine(QtCore.QPointF(c.x() - k, c.y()), QtCore.QPointF(c.x() + k, c.y()))
    p.drawLine(QtCore.QPointF(c.x(), c.y() - k), QtCore.QPointF(c.x(), c.y() + k))
    p.drawEllipse(c, k * 0.35, k * 0.35)


def _aspect(p, r, ratio, mask, pen):
    """Darken what lies outside the chosen aspect ratio (letterbox / pillarbox) and outline it."""
    if ratio <= 0:
        return
    if r.width() / max(1e-6, r.height()) > ratio:
        w, h = r.height() * ratio, r.height()
    else:
        w, h = r.width(), r.width() / ratio
    inner = QtCore.QRectF(r.center().x() - w / 2, r.center().y() - h / 2, w, h)
    path = QtGui.QPainterPath()
    path.addRect(r)
    path.addRect(inner)
    path.setFillRule(QtCore.Qt.OddEvenFill)
    p.fillPath(path, QtGui.QColor(0, 0, 0, int(255 * max(0.0, min(1.0, mask)))))
    p.setPen(pen)
    p.drawRect(inner)


def guide_screen_pos(orient, pos, rect, img_w, img_h):
    """Screen coordinate (logical) of a guide at image pixel pos, for one image rect."""
    if orient == "v":
        return rect.left() + rect.width() * pos / max(1.0, img_w)
    return rect.top() + rect.height() * pos / max(1.0, img_h)


def paint_guides(p, ov, rects, img_w, img_h, view_w, view_h, active=None):
    if not ov.s["guides_on"] or not ov.guides or not rects:
        return
    col = ov.s["guide_colour"]
    for k, (o, pos) in enumerate(ov.guides):
        pen = _pen(col, 1.0 if k == active else 0.85, 1.5 if k == active else 1.0)
        p.setPen(pen)
        for r in rects:
            v = guide_screen_pos(o, pos, r, img_w, img_h)
            if o == "v":
                p.drawLine(QtCore.QPointF(v, 0), QtCore.QPointF(v, view_h))
            else:
                p.drawLine(QtCore.QPointF(0, v), QtCore.QPointF(view_w, v))
            if o == "h":
                break                  # side by side: a horizontal guide is the same line for both


def _nice_step(px_per_unit, min_px=60):
    """Ruler step (in image pixels) so that labels are at least min_px apart."""
    raw = min_px / max(1e-9, px_per_unit)
    e = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if m * e >= raw:
            return m * e
    return 10 * e


def paint_rulers(p, rect, img_w, img_h, view_w, view_h, cursor=None, um=None):
    """Rulers along the top and left edge, in image pixels of the first image – or in the units of um."""
    um = um or UnitMap("px", img_w, img_h, 300)
    bg = QtGui.QColor(30, 30, 33, 235)
    fg = QtGui.QColor(170, 170, 175)
    p.setPen(QtCore.Qt.NoPen)
    p.fillRect(QtCore.QRectF(0, 0, view_w, RULER), bg)
    p.fillRect(QtCore.QRectF(0, 0, RULER, view_h), bg)
    f = p.font()
    f.setPointSizeF(7.5)
    f.setBold(False)
    p.setFont(f)
    tick = QtGui.QPen(fg, 1)
    tick.setCosmetic(True)
    for axis in ("x", "y"):
        n = img_w if axis == "x" else img_h
        start = rect.left() if axis == "x" else rect.top()
        size = rect.width() if axis == "x" else rect.height()
        end = view_w if axis == "x" else view_h
        if size <= 0 or n <= 0:
            continue
        s_px = size / n                                   # screen px per image px
        per = abs(um.per_px(axis))
        s_unit = s_px / per                               # screen px per unit
        step = _nice_step(s_unit)
        sub = step / 5 if (step / 5) * s_unit >= 4 else step / 2 if (step / 2) * s_unit >= 4 else step
        a = um.to_unit((RULER - start) / s_px, axis)
        b = um.to_unit((end - start) / s_px, axis)
        lo, hi = min(a, b), max(a, b)
        v = math.floor(lo / sub) * sub
        k = 0
        while v <= hi + sub and k < 4000:
            k += 1
            q = start + um.to_px(v, axis) * s_px
            if RULER <= q <= end:
                major = abs(v / step - round(v / step)) < 1e-6
                p.setPen(tick)
                if axis == "x":
                    p.drawLine(QtCore.QPointF(q, RULER - (8 if major else 4)), QtCore.QPointF(q, RULER))
                else:
                    p.drawLine(QtCore.QPointF(RULER - (8 if major else 4), q), QtCore.QPointF(RULER, q))
                if major:
                    txt = f"{round(v, 6):g}"
                    if axis == "x":
                        p.drawText(QtCore.QPointF(q + 2, 9), txt)
                    else:
                        tw = p.fontMetrics().horizontalAdvance(txt)
                        p.save()
                        p.translate(9, q + 2 + tw)
                        p.rotate(-90)
                        p.drawText(QtCore.QPointF(0, 0), txt)
                        p.restore()
            v += sub
    # the unit in the corner
    lab = {"px": "px", "%": "%", "uv": "uv", "mm": "mm", "cm": "cm", "in": "in"}.get(um.unit, "")
    # image edges and the cursor
    edge = QtGui.QPen(QtGui.QColor(255, 214, 107, 160), 1)
    edge.setCosmetic(True)
    p.setPen(edge)
    for x in (rect.left(), rect.right()):
        if RULER <= x <= view_w:
            p.drawLine(QtCore.QPointF(x, 0), QtCore.QPointF(x, RULER))
    for y in (rect.top(), rect.bottom()):
        if RULER <= y <= view_h:
            p.drawLine(QtCore.QPointF(0, y), QtCore.QPointF(RULER, y))
    if cursor is not None:
        cp = QtGui.QPen(QtGui.QColor(255, 255, 255, 200), 1)
        cp.setCosmetic(True)
        p.setPen(cp)
        if cursor.x() >= RULER:
            p.drawLine(QtCore.QPointF(cursor.x(), 0), QtCore.QPointF(cursor.x(), RULER))
        if cursor.y() >= RULER:
            p.drawLine(QtCore.QPointF(0, cursor.y()), QtCore.QPointF(RULER, cursor.y()))
    p.fillRect(QtCore.QRectF(0, 0, RULER, RULER), QtGui.QColor(30, 30, 33))
    p.setPen(QtGui.QColor(120, 200, 235))
    f2 = p.font()
    f2.setPointSizeF(6.5)
    p.setFont(f2)
    p.drawText(QtCore.QRectF(0, 0, RULER, RULER), QtCore.Qt.AlignCenter, lab)


# ------------------------------------------------------------------ settings panel
class OverlayPanel(QtWidgets.QDialog):
    """Non-modal window with all overlay settings; every change shows at once."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.ov = main.overlays
        self.setWindowTitle("Overlays")
        self.setWindowFlag(QtCore.Qt.Tool, True)
        s = self.ov.s
        lay = QtWidgets.QVBoxLayout(self)
        self.ck_on = QtWidgets.QCheckBox("Show overlays  (Ctrl+')")
        self.ck_on.setChecked(s["on"])
        lay.addWidget(self.ck_on)

        g = QtWidgets.QGridLayout()
        lay.addLayout(g)
        r = 0
        self.ck_center = QtWidgets.QCheckBox("Centre cross")
        g.addWidget(self.ck_center, r, 0)
        r += 1
        self.ck_grid = QtWidgets.QCheckBox("Grid")
        self.sp_rows = QtWidgets.QSpinBox()
        self.sp_cols = QtWidgets.QSpinBox()
        for sp in (self.sp_rows, self.sp_cols):
            sp.setRange(1, 100)
        g.addWidget(self.ck_grid, r, 0)
        gr = QtWidgets.QHBoxLayout()
        gr.addWidget(QtWidgets.QLabel("Rows"))
        gr.addWidget(self.sp_rows)
        gr.addWidget(QtWidgets.QLabel("  Columns"))
        gr.addWidget(self.sp_cols)
        gr.addStretch(1)
        g.addLayout(gr, r, 1)
        r += 1
        self.ck_thirds = QtWidgets.QCheckBox("Rule of thirds")
        g.addWidget(self.ck_thirds, r, 0)
        r += 1
        self.ck_golden = QtWidgets.QCheckBox("Golden ratio")
        g.addWidget(self.ck_golden, r, 0)
        r += 1
        self.ck_diag = QtWidgets.QCheckBox("Diagonals")
        g.addWidget(self.ck_diag, r, 0)
        r += 1
        self.ck_safe = QtWidgets.QCheckBox("Safe areas")
        self.sp_action = QtWidgets.QDoubleSpinBox()
        self.sp_title = QtWidgets.QDoubleSpinBox()
        for sp in (self.sp_action, self.sp_title):
            sp.setRange(10, 100)
            sp.setDecimals(1)
            sp.setSuffix(" %")
        g.addWidget(self.ck_safe, r, 0)
        sr = QtWidgets.QHBoxLayout()
        sr.addWidget(QtWidgets.QLabel("Action"))
        sr.addWidget(self.sp_action)
        sr.addWidget(QtWidgets.QLabel("  Title (dashed)"))
        sr.addWidget(self.sp_title)
        sr.addStretch(1)
        g.addLayout(sr, r, 1)
        r += 1
        self.ck_aspect = QtWidgets.QCheckBox("Aspect ratio mask")
        self.cb_ratio = QtWidgets.QComboBox()
        for n, v in ASPECTS:
            self.cb_ratio.addItem(n, v)
        self.cb_ratio.addItem("Custom", 0.0)
        self.sp_custom = QtWidgets.QDoubleSpinBox()          # custom: width × height (or a ratio : 1)
        self.sp_custom.setRange(0.01, 100000)
        self.sp_custom.setDecimals(2)
        self.sp_custom.setToolTip("Custom: width (pixels, or a ratio like 32 – with 9 as height)")
        self.sp_custom_h = QtWidgets.QDoubleSpinBox()
        self.sp_custom_h.setRange(0.01, 100000)
        self.sp_custom_h.setDecimals(2)
        self.sp_custom_h.setToolTip("Custom: height – e.g. 5760 × 1080 for a projection, or 32 × 9; 1 for a plain ratio")
        self.lb_custom = QtWidgets.QLabel()
        self.lb_custom.setStyleSheet("color:#999;")
        self.sl_mask = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl_mask.setRange(0, 100)
        self.sl_mask.setFixedWidth(90)
        self.sl_mask.setToolTip("How dark the area outside the ratio is")
        g.addWidget(self.ck_aspect, r, 0)
        ar = QtWidgets.QHBoxLayout()
        ar.addWidget(self.cb_ratio)
        ar.addWidget(self.sp_custom)
        ar.addWidget(QtWidgets.QLabel("×"))
        ar.addWidget(self.sp_custom_h)
        ar.addWidget(self.lb_custom)
        ar.addWidget(QtWidgets.QLabel("  Mask"))
        ar.addWidget(self.sl_mask)
        ar.addStretch(1)
        g.addLayout(ar, r, 1)
        r += 1
        cr = QtWidgets.QHBoxLayout()
        self.cb_colour = QtWidgets.QComboBox()
        for n, c in COLOURS:
            pm = QtGui.QPixmap(12, 12)
            pm.fill(QtGui.QColor(c))
            self.cb_colour.addItem(QtGui.QIcon(pm), n, c)
        self.sl_op = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl_op.setRange(10, 100)
        self.sl_op.setFixedWidth(110)
        cr.addWidget(self.cb_colour)
        cr.addWidget(QtWidgets.QLabel("  Opacity"))
        cr.addWidget(self.sl_op)
        cr.addStretch(1)
        g.addWidget(QtWidgets.QLabel("Colour"), r, 0)
        g.addLayout(cr, r, 1)

        outer = lay
        self.w_rulers = QtWidgets.QWidget()               # rulers and guides: pictures only (hidden in 3D)
        lay = QtWidgets.QVBoxLayout(self.w_rulers)
        lay.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.w_rulers)
        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.HLine)
        line.setStyleSheet("color:#444;")
        lay.addWidget(line)

        self.ck_rulers = QtWidgets.QCheckBox("Rulers  (Ctrl+R) – drag from a ruler to make a guide")
        lay.addWidget(self.ck_rulers)
        ur = QtWidgets.QHBoxLayout()
        ur.addWidget(QtWidgets.QLabel("Units"))
        self.cb_unit = QtWidgets.QComboBox()
        for k_, n_ in UNITS:
            self.cb_unit.addItem(n_, k_)
        self.cb_unit.setToolTip("Units of the rulers and guides: pixels, percent of the image, UV 0–1,\n"
                                "or millimetres / centimetres / inches at the print resolution (DPI)")
        ur.addWidget(self.cb_unit)
        ur.addWidget(QtWidgets.QLabel("DPI"))
        self.sp_dpi = QtWidgets.QDoubleSpinBox()
        self.sp_dpi.setRange(1, 4800)
        self.sp_dpi.setDecimals(0)
        self.sp_dpi.setToolTip("Print resolution used for mm / cm / inches when the file does not have one")
        ur.addWidget(self.sp_dpi)
        self.ck_dpi_auto = QtWidgets.QCheckBox("from the file")
        self.ck_dpi_auto.setToolTip("Use the resolution stored in the image (PNG, TIFF, JPEG …) when it has one")
        ur.addWidget(self.ck_dpi_auto)
        self.lb_dpi = QtWidgets.QLabel()
        self.lb_dpi.setStyleSheet("color:#999;")
        ur.addWidget(self.lb_dpi)
        ur.addStretch(1)
        lay.addLayout(ur)
        hr = QtWidgets.QHBoxLayout()
        self.ck_guides = QtWidgets.QCheckBox("Show guides  (Ctrl+;)")
        self.ck_lock = QtWidgets.QCheckBox("Lock guides  (Ctrl+L)")
        hr.addWidget(self.ck_guides)
        hr.addWidget(self.ck_lock)
        self.bt_gcol = QtWidgets.QToolButton()
        self.bt_gcol.setText(" Colour")
        self.bt_gcol.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.bt_gcol.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.bt_gcol.setToolTip("Colour of the guides")
        gm = QtWidgets.QMenu(self.bt_gcol)
        gm.aboutToShow.connect(lambda: (gm.clear(), fill_guide_colour_menu(
            gm, self.ov, lambda: (self.main.overlays_changed(), self.load()), self)))
        self.bt_gcol.setMenu(gm)
        hr.addWidget(QtWidgets.QLabel("  Guides:"))
        hr.addWidget(self.bt_gcol)
        hr.addStretch(1)
        lay.addLayout(hr)
        br = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("New guide…")
        b.clicked.connect(lambda: main.viewer.new_guide_dialog())
        br.addWidget(b)
        b = QtWidgets.QPushButton("Clear guides")
        b.clicked.connect(lambda: main.viewer.clear_guides())
        br.addWidget(b)
        br.addStretch(1)
        lay.addLayout(br)
        tip = QtWidgets.QLabel("Guides: drag to move · double-click for an exact position · drag back onto "
                               "a ruler or right-click to delete.  Overlays are only shown on screen – "
                               "never exported.")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#999;")
        lay.addWidget(tip)
        lay = outer
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        bb.rejected.connect(self.close)
        lay.addWidget(bb)

        self.load()
        for w in (self.ck_on, self.ck_center, self.ck_grid, self.ck_thirds, self.ck_golden, self.ck_diag,
                  self.ck_safe, self.ck_aspect, self.ck_rulers, self.ck_guides, self.ck_lock):
            w.toggled.connect(self.apply)
        for w in (self.sp_rows, self.sp_cols, self.sp_action, self.sp_title, self.sp_custom, self.sp_custom_h,
                  self.sl_mask, self.sl_op):
            w.valueChanged.connect(self.apply)
        for w in (self.cb_ratio, self.cb_colour, self.cb_unit):
            w.currentIndexChanged.connect(self.apply)
        self.sp_dpi.valueChanged.connect(self.apply)
        self.ck_dpi_auto.toggled.connect(self.apply)

    def load(self):
        s = self.ov.s
        self.w_rulers.setVisible(self.main.viewer.model is None)
        self.adjustSize()
        ws = [self.ck_on, self.ck_center, self.ck_grid, self.ck_thirds, self.ck_golden, self.ck_diag, self.ck_safe,
              self.ck_aspect, self.ck_rulers, self.ck_guides, self.ck_lock, self.sp_rows, self.sp_cols,
              self.sp_action, self.sp_title, self.sp_custom, self.sp_custom_h, self.sl_mask, self.sl_op, self.cb_ratio,
              self.cb_colour,
              self.cb_unit, self.sp_dpi, self.ck_dpi_auto]
        for w in ws:
            w.blockSignals(True)
        self.ck_on.setChecked(s["on"])
        self.ck_center.setChecked(s["center"])
        self.ck_grid.setChecked(s["grid"])
        self.sp_rows.setValue(int(s["rows"]))
        self.sp_cols.setValue(int(s["cols"]))
        self.ck_thirds.setChecked(s["thirds"])
        self.ck_golden.setChecked(s["golden"])
        self.ck_diag.setChecked(s["diagonals"])
        self.ck_safe.setChecked(s["safe"])
        self.sp_action.setValue(float(s["action"]))
        self.sp_title.setValue(float(s["title"]))
        self.ck_aspect.setChecked(s["aspect"])
        k = next((i for i in range(self.cb_ratio.count())
                  if abs(self.cb_ratio.itemData(i) - float(s["ratio"])) < 1e-3), self.cb_ratio.count() - 1)
        self.cb_ratio.setCurrentIndex(k)
        self.sp_custom.setValue(float(s.get("custom_w", s["custom_ratio"])))
        self.sp_custom_h.setValue(float(s.get("custom_h", 1.0)))
        self._custom_ui()
        self.sl_mask.setValue(int(round(float(s["mask"]) * 100)))
        self.cb_colour.setCurrentIndex(max(0, self.cb_colour.findData(s["colour"])))
        self.sl_op.setValue(int(round(float(s["opacity"]) * 100)))
        self.ck_rulers.setChecked(s["rulers"])
        self.ck_guides.setChecked(s["guides_on"])
        self.ck_lock.setChecked(s["guides_locked"])
        self.bt_gcol.setIcon(swatch(s.get("guide_colour", "#5fd7ff"), 14))
        self.cb_unit.setCurrentIndex(max(0, self.cb_unit.findData(s.get("ruler_unit", "px"))))
        self.sp_dpi.setValue(float(s.get("dpi", 300)))
        self.ck_dpi_auto.setChecked(bool(s.get("dpi_auto", True)))
        for w in ws:
            w.blockSignals(False)
        self._dpi_note()

    def _custom_ui(self):
        on = self.cb_ratio.currentData() == 0.0
        for w in (self.sp_custom, self.sp_custom_h, self.lb_custom):
            w.setVisible(on)
        self.lb_custom.setText(f"= {self.sp_custom.value() / max(1e-6, self.sp_custom_h.value()):.3g} : 1")

    def _dpi_note(self):
        fd = self.main.viewer.file_dpi() if hasattr(self.main.viewer, "file_dpi") else None
        phys = self.cb_unit.currentData() in PHYSICAL
        for w in (self.sp_dpi, self.ck_dpi_auto, self.lb_dpi):
            w.setEnabled(phys)
        self.lb_dpi.setText(f"file: {fd:g} DPI" if fd else "file: no DPI")

    def apply(self, *_):
        any_on = any(w.isChecked() for w in (self.ck_center, self.ck_grid, self.ck_thirds, self.ck_golden,
                                              self.ck_diag, self.ck_safe, self.ck_aspect))
        if self.sender() not in (self.ck_on, self.ck_rulers, self.ck_guides, self.ck_lock) and any_on \
                and not self.ck_on.isChecked() and isinstance(self.sender(), QtWidgets.QCheckBox) \
                and self.sender().isChecked():
            self.ck_on.blockSignals(True)
            self.ck_on.setChecked(True)            # ticking an overlay switches the overlays on
            self.ck_on.blockSignals(False)
        self._custom_ui()
        self.ov.set(on=self.ck_on.isChecked(), center=self.ck_center.isChecked(), grid=self.ck_grid.isChecked(),
                    rows=self.sp_rows.value(), cols=self.sp_cols.value(), thirds=self.ck_thirds.isChecked(),
                    golden=self.ck_golden.isChecked(), diagonals=self.ck_diag.isChecked(),
                    safe=self.ck_safe.isChecked(), action=self.sp_action.value(), title=self.sp_title.value(),
                    aspect=self.ck_aspect.isChecked(), ratio=self.cb_ratio.currentData(),
                    custom_ratio=self.sp_custom.value() / max(1e-6, self.sp_custom_h.value()),
                    custom_w=self.sp_custom.value(), custom_h=self.sp_custom_h.value(),
                    mask=self.sl_mask.value() / 100.0,
                    colour=self.cb_colour.currentData(), opacity=self.sl_op.value() / 100.0,
                    rulers=self.ck_rulers.isChecked(), guides_on=self.ck_guides.isChecked(),
                    guides_locked=self.ck_lock.isChecked(), ruler_unit=self.cb_unit.currentData(),
                    dpi=self.sp_dpi.value(), dpi_auto=self.ck_dpi_auto.isChecked())
        self._dpi_note()
        self.main.overlays_changed()


class GuideDialog(QtWidgets.QDialog):
    """Exact position of a guide (new or existing)."""

    def __init__(self, parent, orient="v", pos=0.0, img_w=0, img_h=0, existing=False, um=None):
        super().__init__(parent)
        self.setWindowTitle("Guide")
        lay = QtWidgets.QFormLayout(self)
        self.cb_o = QtWidgets.QComboBox()
        self.cb_o.addItem("Vertical  (x)", "v")
        self.cb_o.addItem("Horizontal  (y)", "h")
        self.cb_o.setCurrentIndex(0 if orient == "v" else 1)
        lay.addRow("Orientation", self.cb_o)
        self.um = um or UnitMap("px", img_w, img_h, 300)
        ax = lambda: "x" if self.cb_o.currentData() == "v" else "y"
        self.sp = QtWidgets.QDoubleSpinBox()
        self.sp.setRange(-1000000, 1000000)
        self.sp.setDecimals({"px": 1, "%": 3, "uv": 5, "mm": 2, "cm": 3, "in": 4}[self.um.unit])
        self.sp.setSuffix({"px": " px", "%": " %", "uv": "", "mm": " mm", "cm": " cm", "in": " in"}[self.um.unit])
        self.sp.setValue(self.um.to_unit(pos, ax()))
        lay.addRow("Position", self.sp)
        self.img = (img_w, img_h)
        self._ax = ax
        hint = QtWidgets.QLabel()
        hint.setStyleSheet("color:#999;")
        lay.addRow("", hint)
        cr = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Centre")
        b.setToolTip("Put the guide in the middle of the image")
        b.clicked.connect(lambda: self.sp.setValue(self.um.to_unit(
            (self.img[0] if self.cb_o.currentData() == "v" else self.img[1]) / 2, self._ax())))
        cr.addWidget(b)
        cr.addStretch(1)
        lay.addRow("", cr)

        def upd():
            v = self.cb_o.currentData() == "v"
            n = img_w if v else img_h
            a, b = self.um.text(0, self._ax()), self.um.text(n, self._ax())
            hint.setText(f"{a} = {'left' if v else 'top'} edge, {b} = {'right' if v else 'bottom'} edge")
        self.cb_o.currentIndexChanged.connect(upd)
        upd()
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.deleted = False
        if existing:
            d = bb.addButton("Delete", QtWidgets.QDialogButtonBox.DestructiveRole)
            d.clicked.connect(self._delete)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addRow(bb)
        self.sp.selectAll()

    def _delete(self):
        self.deleted = True
        self.accept()

    def value(self):
        """(orientation, position in image pixels)."""
        return self.cb_o.currentData(), round(self.um.to_px(self.sp.value(), self._ax()), 3)
