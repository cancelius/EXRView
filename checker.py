"""UV checker texture for the 3D view and the UV map: one set of options shared by both.

Styles: "checker" (two colours), "color" (a colour grid – hue left → right, brightness bottom → top)
and "lines" (grid lines on a plain background); each with optional cell labels (A1 …), direction
arrows (+V up, so rotated or mirrored UVs show) and subdivision lines."""

import json

import numpy as np

DEFAULT = {"style": "color", "cells": 8, "labels": True, "arrows": True, "subdiv": True,
           "c1": "#3a3a3a", "c2": "#d4d4d4", "size": 2048}
CELLS = [2, 4, 8, 16, 32, 64, 128, 256]
SIZES = [512, 1024, 2048, 4096, 8192]
MIN_LABEL_PX, MIN_ARROW_PX, MIN_SUBDIV_PX = 24, 12, 32     # smaller cells leave these out


def col_name(i):
    """A … Z, AA, AB … (spreadsheet style column names)."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def drawn(o=None, size=None):
    """Which of labels / arrows / subdivision lines fit in the cells at this size."""
    o = o or _opts
    c = int(size or o["size"]) / int(o["cells"])
    return {"labels": o["labels"] and c >= MIN_LABEL_PX, "arrows": o["arrows"] and c >= MIN_ARROW_PX,
            "subdiv": o["subdiv"] and c >= MIN_SUBDIV_PX}
STYLES = [("checker", "Checker"), ("color", "Color grid"), ("lines", "Grid lines")]

_opts = dict(DEFAULT)


def options():
    return dict(_opts)


def set_options(o):
    _opts.clear()
    _opts.update(DEFAULT)
    _opts.update({k: v for k, v in (o or {}).items() if k in DEFAULT})
    _opts["cells"] = int(_opts["cells"]) if int(_opts["cells"]) in CELLS else 8
    _opts["size"] = int(_opts["size"]) if int(_opts["size"]) in SIZES else 2048
    for k in ("labels", "arrows", "subdiv"):
        _opts[k] = _opts[k] in (True, "true", 1)


def key(o=None):
    o = o or _opts
    return tuple(sorted(o.items()))


def load(settings):
    try:
        set_options(json.loads(settings.value("checker_opts", "") or "{}"))
    except Exception:
        set_options({})


def save(settings):
    settings.setValue("checker_opts", json.dumps(_opts))


def image(o=None, size=None):
    """RGBA uint8 (size × size, first row = top) of the checker with these options."""
    from PySide6 import QtCore, QtGui
    o = dict(_opts if o is None else o)
    size = int(size or o["size"])
    n = int(o["cells"])
    c = size / n
    img = QtGui.QImage(size, size, QtGui.QImage.Format_RGBA8888)
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    c1, c2 = QtGui.QColor(o["c1"]), QtGui.QColor(o["c2"])
    style = o["style"]
    fit = drawn(o, size)                   # tiny cells: no labels / arrows / subdivision lines
    o["labels"], o["arrows"], o["subdiv"] = fit["labels"], fit["arrows"], fit["subdiv"]
    # cells
    for i in range(n):                     # column (u)
        for j in range(n):                 # row from the top
            rect = QtCore.QRectF(i * c, j * c, c + 0.5, c + 0.5)
            if style == "checker":
                p.fillRect(rect, c1 if (i + j) % 2 == 0 else c2)
            elif style == "color":
                up = n - 1 - j
                hue = int(360 * i / n) % 360
                p.fillRect(rect, QtGui.QColor.fromHsv(hue, 170, int(150 + 90 * up / max(1, n - 1))))
            else:
                p.fillRect(rect, c2)
    # subdivision lines (4 × 4 inside every cell)
    if o["subdiv"]:
        col = QtGui.QColor(0, 0, 0, 70) if style != "lines" else QtGui.QColor(c1)
        if style == "lines":
            col.setAlpha(110)
        p.setPen(QtGui.QPen(col, max(1.0, size / 2048)))
        for k in range(n * 4 + 1):
            if k % 4:
                v = k * c / 4
                p.drawLine(QtCore.QPointF(v, 0), QtCore.QPointF(v, size))
                p.drawLine(QtCore.QPointF(0, v), QtCore.QPointF(size, v))
    # cell borders
    if style == "lines":
        p.setPen(QtGui.QPen(c1, max(1.5, size / 512)))
    elif style == "color":
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 200), max(1.0, size / 1024)))
    else:
        p.setPen(QtCore.Qt.NoPen)
    if style == "color" and c < 6:
        p.setPen(QtCore.Qt.NoPen)                    # borders would cover the colours
    if style != "checker" and (style == "lines" or c >= 6):
        for k in range(n + 1):
            p.drawLine(QtCore.QPointF(k * c, 0), QtCore.QPointF(k * c, size))
            p.drawLine(QtCore.QPointF(0, k * c), QtCore.QPointF(size, k * c))
    # labels and arrows: the arrow points to +V, the label below it
    f = p.font()
    f.setBold(True)
    f.setPixelSize(max(8, int(c * 0.2)))
    p.setFont(f)
    for i in range(n if (o["labels"] or o["arrows"]) else 0):
        for j in range(n):
            up = n - 1 - j
            x0, y0 = i * c, j * c
            if style == "checker":
                ink = c2 if (i + j) % 2 == 0 else c1
            elif style == "color":
                ink = QtGui.QColor(255, 255, 255)
            else:
                ink = QtGui.QColor(c1)
            if o["arrows"]:
                L = c * 0.2
                ax, ay = x0 + c / 2, y0 + c * (0.45 if o["labels"] else 0.62)
                w = max(1.0, c * 0.035)
                p.setPen(QtGui.QPen(ink, w, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
                p.drawLine(QtCore.QPointF(ax, ay), QtCore.QPointF(ax, ay - L))
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(ink)
                p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(ax, ay - L - c * 0.08),
                                               QtCore.QPointF(ax - c * 0.07, ay - L + c * 0.02),
                                               QtCore.QPointF(ax + c * 0.07, ay - L + c * 0.02)]))
                p.setBrush(QtCore.Qt.NoBrush)
            if o["labels"]:
                lab = f"{col_name(i)}{up + 1}"
                r = QtCore.QRectF(x0, y0 + c * (0.55 if o["arrows"] else 0.3), c, c * 0.35)
                if style == "color":                 # a soft shadow keeps white text readable
                    p.setPen(QtGui.QColor(0, 0, 0, 120))
                    p.drawText(r.translated(max(1.0, c * 0.012), max(1.0, c * 0.012)), QtCore.Qt.AlignCenter, lab)
                p.setPen(ink)
                p.drawText(r, QtCore.Qt.AlignCenter, lab)
    p.end()
    arr = np.frombuffer(img.constBits(), np.uint8, size * size * 4).reshape(size, size, 4).copy()
    return arr


def make_dialog(parent, on_change):
    """A small window with a preview and every option; on_change() is called after each change."""
    from PySide6 import QtCore, QtGui, QtWidgets

    class CheckerDialog(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(parent)
            self.setWindowTitle("UV checker")
            self.setModal(False)
            lay = QtWidgets.QVBoxLayout(self)
            self.preview = QtWidgets.QLabel()
            self.preview.setFixedSize(300, 300)
            self.preview.setAlignment(QtCore.Qt.AlignCenter)
            lay.addWidget(self.preview, 0, QtCore.Qt.AlignHCenter)
            seg = QtWidgets.QHBoxLayout()
            self.style_btns = {}
            grp = QtWidgets.QButtonGroup(self)
            for s, label in STYLES:
                b = QtWidgets.QPushButton(label)
                b.setCheckable(True)
                grp.addButton(b)
                b.clicked.connect(lambda _=False, s=s: self._set("style", s))
                seg.addWidget(b)
                self.style_btns[s] = b
            lay.addLayout(seg)
            form = QtWidgets.QFormLayout()
            self.cb_cells = QtWidgets.QComboBox()
            for k in CELLS:
                self.cb_cells.addItem(f"{k} × {k}", k)
            self.cb_cells.activated.connect(lambda *_: self._set("cells", self.cb_cells.currentData()))
            form.addRow("Cells", self.cb_cells)
            self.cks = {}
            for k, label in (("labels", "Cell labels (A1 …)"), ("arrows", "Direction arrows (+V up)"),
                             ("subdiv", "Subdivision lines")):
                ck = QtWidgets.QCheckBox(label)
                ck.toggled.connect(lambda on, k=k: self._set(k, on))
                form.addRow(ck)
                self.cks[k] = ck
            self.btn_c1, self.btn_c2 = QtWidgets.QPushButton(), QtWidgets.QPushButton()
            for b, k in ((self.btn_c1, "c1"), (self.btn_c2, "c2")):
                b.setFixedWidth(60)
                b.clicked.connect(lambda _=False, k=k: self._pick(k))
            self.lb_c1, self.lb_c2 = QtWidgets.QLabel("Colour 1"), QtWidgets.QLabel("Colour 2")
            form.addRow(self.lb_c1, self.btn_c1)
            form.addRow(self.lb_c2, self.btn_c2)
            self.cb_size = QtWidgets.QComboBox()
            for s in SIZES:
                self.cb_size.addItem(f"{s} × {s} px", s)
            self.cb_size.activated.connect(lambda *_: self._set("size", self.cb_size.currentData()))
            form.addRow("Size", self.cb_size)
            lay.addLayout(form)
            self.lb_info = QtWidgets.QLabel()
            self.lb_info.setStyleSheet("color:#999;")
            lay.addWidget(self.lb_info)
            row = QtWidgets.QHBoxLayout()
            b = QtWidgets.QPushButton("Reset")
            b.setToolTip("Back to the default checker")
            b.clicked.connect(self._reset)
            row.addWidget(b)
            row.addStretch(1)
            b = QtWidgets.QPushButton("Save PNG…")
            b.setToolTip("Save the checker as a PNG – e.g. to use it as a texture in 3ds Max, Blender or Unreal")
            b.clicked.connect(self._save)
            row.addWidget(b)
            b = QtWidgets.QPushButton("Close")
            b.clicked.connect(self.close)
            row.addWidget(b)
            lay.addLayout(row)
            self._sync()

        def _sync(self):
            o = options()
            for s, b in self.style_btns.items():
                b.setChecked(s == o["style"])
            self.cb_cells.setCurrentIndex(max(0, self.cb_cells.findData(o["cells"])))
            self.cb_size.setCurrentIndex(max(0, self.cb_size.findData(o["size"])))
            for k, ck in self.cks.items():
                ck.blockSignals(True)
                ck.setChecked(bool(o[k]))
                ck.blockSignals(False)
            colours = o["style"] != "color"
            for w in (self.btn_c1, self.btn_c2, self.lb_c1, self.lb_c2):
                w.setVisible(colours)
            self.lb_c1.setText("Lines" if o["style"] == "lines" else "Colour 1")
            self.lb_c2.setText("Background" if o["style"] == "lines" else "Colour 2")
            for b, k in ((self.btn_c1, "c1"), (self.btn_c2, "c2")):
                b.setStyleSheet(f"background:{o[k]}; border:1px solid #888; min-height:18px;")
            fit = drawn(o)
            left = [nm for k, nm in (("labels", "labels"), ("arrows", "arrows"), ("subdiv", "subdivision lines"))
                    if o[k] and not fit[k]]
            self.lb_info.setText(f"{o['size']} × {o['size']} px · {o['cells']} × {o['cells']} cells of "
                                 f"{o['size'] / o['cells']:g} px"
                                 + (f"<br><span style='color:#e6aa3c'>Cells too small for {', '.join(left)} – "
                                    "pick a bigger size or fewer cells</span>" if left else ""))
            import cv2
            img = cv2.resize(image(o, min(o["size"], 4096)), (600, 600), interpolation=cv2.INTER_AREA)
            q = QtGui.QImage(img.data, 600, 600, 600 * 4,
                             QtGui.QImage.Format_RGBA8888).copy()
            self.preview.setPixmap(QtGui.QPixmap.fromImage(q).scaled(300, 300, QtCore.Qt.KeepAspectRatio,
                                                                     QtCore.Qt.SmoothTransformation))

        def _set(self, k, v):
            o = options()
            o[k] = v
            set_options(o)
            self._sync()
            on_change()

        def _pick(self, k):
            c = QtWidgets.QColorDialog.getColor(QtGui.QColor(options()[k]), self, "Checker colour")
            if c.isValid():
                self._set(k, c.name())

        def _reset(self):
            set_options({})
            self._sync()
            on_change()

        def _save(self):
            o = options()
            p, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Save UV checker", f"uv_checker_{o['style']}_{o['cells']}x{o['cells']}_{o['size']}.png",
                "PNG (*.png)")
            if not p:
                return
            img = image(o)
            q = QtGui.QImage(img.data, o["size"], o["size"], o["size"] * 4, QtGui.QImage.Format_RGBA8888).copy()
            if not q.save(p, "PNG"):
                QtWidgets.QMessageBox.warning(self, "Save UV checker", f"Could not save:\n{p}")

    return CheckerDialog()
