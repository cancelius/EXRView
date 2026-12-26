"""
EXR View - view overlays: centre cross, grid, rule of thirds, golden ratio, diagonals,
safe areas, aspect-ratio masks, rulers and guides. Only drawn on screen – never exported.
"""
import json
import math

from PySide6 import QtCore, QtGui, QtWidgets

RULER = 18                     # ruler thickness in logical pixels
GUIDE_HIT = 5                  # how close (logical px) the mouse must be to grab a guide

COLOURS = [("Yellow", "#ffd66b"), ("White", "#ffffff"), ("Cyan", "#5fd7ff"), ("Magenta", "#ff6bd6"),
           ("Green", "#6bff8a"), ("Red", "#ff5a50"), ("Black", "#000000")]
ASPECTS = [("2.39 : 1  (scope)", 2.39), ("2.35 : 1", 2.35), ("2 : 1", 2.0), ("1.85 : 1  (flat)", 1.85),
           ("16 : 9", 16 / 9), ("4 : 3", 4 / 3), ("1 : 1", 1.0), ("4 : 5  (portrait)", 0.8),
           ("9 : 16  (vertical)", 9 / 16)]

DEFAULTS = {
    "on": False,               # master switch for the overlays (rulers and guides have their own)
    "center": True,
    "grid": False, "rows": 4, "cols": 4,
    "thirds": False,
    "golden": False,
    "diagonals": False,
    "safe": False, "action": 93.0, "title": 90.0,
    "aspect": False, "ratio": 2.39, "custom_ratio": 2.0, "mask": 0.6,
    "colour": "#ffd66b", "opacity": 0.8,
    "rulers": False,
    "guides_on": True, "guides_locked": False, "guide_colour": "#5fd7ff",
}


class Overlays:
    def __init__(self, settings):
        self.settings = settings
        self.s = dict(DEFAULTS)
        try:
            self.s.update(json.loads(settings.value("overlays", "{}") or "{}"))
        except Exception:
            pass
        self.guides = []           # [("v" | "h", position in image pixels)]
        try:
            self.guides = [(o, float(p)) for o, p in json.loads(settings.value("guides", "[]") or "[]")
                           if o in ("v", "h")]
        except Exception:
            self.guides = []

    def __getitem__(self, k):
        return self.s[k]

    def set(self, **kw):
        self.s.update(kw)
        self.save()

    def save(self):
        self.settings.setValue("overlays", json.dumps(self.s))
        self.settings.setValue("guides", json.dumps(self.guides))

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


def paint_rulers(p, rect, img_w, img_h, view_w, view_h, cursor=None):
    """Rulers along the top and left edge, in image pixels of the first image."""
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
    # top
    sx = rect.width() / max(1.0, img_w)
    step = _nice_step(sx)
    sub = step / 5 if step >= 5 else step
    if sx > 0:
        first = math.floor((RULER - rect.left()) / sx / sub) * sub
        v = first
        while True:
            x = rect.left() + v * sx
            if x > view_w:
                break
            if x >= RULER:
                major = abs(v / step - round(v / step)) < 1e-6
                p.setPen(tick)
                p.drawLine(QtCore.QPointF(x, RULER - (8 if major else 4)), QtCore.QPointF(x, RULER))
                if major:
                    p.drawText(QtCore.QPointF(x + 2, 9), f"{v:g}")
            v += sub
    # left
    sy = rect.height() / max(1.0, img_h)
    step = _nice_step(sy)
    sub = step / 5 if step >= 5 else step
    if sy > 0:
        first = math.floor((RULER - rect.top()) / sy / sub) * sub
        v = first
        while True:
            y = rect.top() + v * sy
            if y > view_h:
                break
            if y >= RULER:
                major = abs(v / step - round(v / step)) < 1e-6
                p.setPen(tick)
                p.drawLine(QtCore.QPointF(RULER - (8 if major else 4), y), QtCore.QPointF(RULER, y))
                if major:
                    txt = f"{v:g}"
                    tw = p.fontMetrics().horizontalAdvance(txt)
                    p.save()
                    p.translate(9, y + 2 + tw)
                    p.rotate(-90)
                    p.drawText(QtCore.QPointF(0, 0), txt)
                    p.restore()
            v += sub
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
        self.sp_custom = QtWidgets.QDoubleSpinBox()
        self.sp_custom.setRange(0.1, 10.0)
        self.sp_custom.setDecimals(3)
        self.sp_custom.setSuffix(" : 1")
        self.sl_mask = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl_mask.setRange(0, 100)
        self.sl_mask.setFixedWidth(90)
        self.sl_mask.setToolTip("How dark the area outside the ratio is")
        g.addWidget(self.ck_aspect, r, 0)
        ar = QtWidgets.QHBoxLayout()
        ar.addWidget(self.cb_ratio)
        ar.addWidget(self.sp_custom)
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

        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.HLine)
        line.setStyleSheet("color:#444;")
        lay.addWidget(line)

        self.ck_rulers = QtWidgets.QCheckBox("Rulers  (Ctrl+R) – drag from a ruler to make a guide")
        lay.addWidget(self.ck_rulers)
        hr = QtWidgets.QHBoxLayout()
        self.ck_guides = QtWidgets.QCheckBox("Show guides  (Ctrl+;)")
        self.ck_lock = QtWidgets.QCheckBox("Lock guides")
        hr.addWidget(self.ck_guides)
        hr.addWidget(self.ck_lock)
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
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        bb.rejected.connect(self.close)
        lay.addWidget(bb)

        self.load()
        for w in (self.ck_on, self.ck_center, self.ck_grid, self.ck_thirds, self.ck_golden, self.ck_diag,
                  self.ck_safe, self.ck_aspect, self.ck_rulers, self.ck_guides, self.ck_lock):
            w.toggled.connect(self.apply)
        for w in (self.sp_rows, self.sp_cols, self.sp_action, self.sp_title, self.sp_custom, self.sl_mask,
                  self.sl_op):
            w.valueChanged.connect(self.apply)
        for w in (self.cb_ratio, self.cb_colour):
            w.currentIndexChanged.connect(self.apply)

    def load(self):
        s = self.ov.s
        ws = [self.ck_on, self.ck_center, self.ck_grid, self.ck_thirds, self.ck_golden, self.ck_diag, self.ck_safe,
              self.ck_aspect, self.ck_rulers, self.ck_guides, self.ck_lock, self.sp_rows, self.sp_cols,
              self.sp_action, self.sp_title, self.sp_custom, self.sl_mask, self.sl_op, self.cb_ratio, self.cb_colour]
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
        self.sp_custom.setValue(float(s["custom_ratio"]))
        self.sp_custom.setEnabled(self.cb_ratio.currentData() == 0.0)
        self.sl_mask.setValue(int(round(float(s["mask"]) * 100)))
        self.cb_colour.setCurrentIndex(max(0, self.cb_colour.findData(s["colour"])))
        self.sl_op.setValue(int(round(float(s["opacity"]) * 100)))
        self.ck_rulers.setChecked(s["rulers"])
        self.ck_guides.setChecked(s["guides_on"])
        self.ck_lock.setChecked(s["guides_locked"])
        for w in ws:
            w.blockSignals(False)

    def apply(self, *_):
        any_on = any(w.isChecked() for w in (self.ck_center, self.ck_grid, self.ck_thirds, self.ck_golden,
                                              self.ck_diag, self.ck_safe, self.ck_aspect))
        if self.sender() not in (self.ck_on, self.ck_rulers, self.ck_guides, self.ck_lock) and any_on \
                and not self.ck_on.isChecked() and isinstance(self.sender(), QtWidgets.QCheckBox) \
                and self.sender().isChecked():
            self.ck_on.blockSignals(True)
            self.ck_on.setChecked(True)            # ticking an overlay switches the overlays on
            self.ck_on.blockSignals(False)
        self.sp_custom.setEnabled(self.cb_ratio.currentData() == 0.0)
        self.ov.set(on=self.ck_on.isChecked(), center=self.ck_center.isChecked(), grid=self.ck_grid.isChecked(),
                    rows=self.sp_rows.value(), cols=self.sp_cols.value(), thirds=self.ck_thirds.isChecked(),
                    golden=self.ck_golden.isChecked(), diagonals=self.ck_diag.isChecked(),
                    safe=self.ck_safe.isChecked(), action=self.sp_action.value(), title=self.sp_title.value(),
                    aspect=self.ck_aspect.isChecked(), ratio=self.cb_ratio.currentData(),
                    custom_ratio=self.sp_custom.value(), mask=self.sl_mask.value() / 100.0,
                    colour=self.cb_colour.currentData(), opacity=self.sl_op.value() / 100.0,
                    rulers=self.ck_rulers.isChecked(), guides_on=self.ck_guides.isChecked(),
                    guides_locked=self.ck_lock.isChecked())
        self.main.overlays_changed()


class GuideDialog(QtWidgets.QDialog):
    """Exact position of a guide (new or existing)."""

    def __init__(self, parent, orient="v", pos=0.0, img_w=0, img_h=0, existing=False):
        super().__init__(parent)
        self.setWindowTitle("Guide")
        lay = QtWidgets.QFormLayout(self)
        self.cb_o = QtWidgets.QComboBox()
        self.cb_o.addItem("Vertical  (x)", "v")
        self.cb_o.addItem("Horizontal  (y)", "h")
        self.cb_o.setCurrentIndex(0 if orient == "v" else 1)
        lay.addRow("Orientation", self.cb_o)
        self.sp = QtWidgets.QDoubleSpinBox()
        self.sp.setRange(-100000, 100000)
        self.sp.setDecimals(1)
        self.sp.setSuffix(" px")
        self.sp.setValue(pos)
        lay.addRow("Position", self.sp)
        self.img = (img_w, img_h)
        hint = QtWidgets.QLabel()
        hint.setStyleSheet("color:#999;")
        lay.addRow("", hint)
        cr = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Centre")
        b.setToolTip("Put the guide in the middle of the image")
        b.clicked.connect(lambda: self.sp.setValue((self.img[0] if self.cb_o.currentData() == "v" else self.img[1]) / 2))
        cr.addWidget(b)
        cr.addStretch(1)
        lay.addRow("", cr)

        def upd():
            n = img_w if self.cb_o.currentData() == "v" else img_h
            hint.setText(f"0 = {'left' if self.cb_o.currentData() == 'v' else 'top'} edge, "
                         f"{n:g} = {'right' if self.cb_o.currentData() == 'v' else 'bottom'} edge")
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
        return self.cb_o.currentData(), self.sp.value()
