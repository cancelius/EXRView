"""Burn-in: text written into exported frames (frame number, timecode, file name, date, your own text)."""
import datetime
import os

import numpy as np

POSITIONS = [("bl", "Bottom left"), ("bc", "Bottom centre"), ("br", "Bottom right"),
             ("tl", "Top left"), ("tc", "Top centre"), ("tr", "Top right")]
SIZES = [(0.022, "Small"), (0.032, "Medium"), (0.048, "Large")]
FIELDS = [("frame", "Frame number"), ("tc", "Timecode"), ("file", "File name"), ("seq", "Sequence name"),
          ("date", "Date"), ("step", "Stepped playback"), ("text", "Your text")]


def timecode(index, fps):
    fps_i = max(1, int(round(fps)))
    f = index % fps_i
    s = index // fps_i
    return f"{s // 3600:02d}:{(s // 60) % 60:02d}:{s % 60:02d}:{f:02d}"


def text_for(o, i):
    b = o.burn
    seq = o.seq
    parts = []
    for key, _label in FIELDS:
        if not b.get(key):
            continue
        if key == "frame":
            parts.append(f"{seq.frames[i] if seq is not None and i < len(seq.frames) else i}")
        elif key == "tc":
            parts.append(timecode(i, o.fps or 30.0))
        elif key == "file":
            parts.append(os.path.basename(seq.paths[i]) if seq is not None and i < len(seq.paths) else "")
        elif key == "seq":
            parts.append(getattr(seq, "label", ""))
        elif key == "step":
            parts.append(getattr(o, "step", "") or "")
        elif key == "date":
            parts.append(datetime.date.today().isoformat())
        elif key == "text":
            if b.get("custom"):
                parts.append(str(b["custom"]))
    return "     ".join(p for p in parts if p)


def _render(text, px_h, box):
    """The text as a float RGBA array (white on a dark plate when box)."""
    from PySide6 import QtCore, QtGui
    f = QtGui.QFont("Consolas")
    f.setStyleHint(QtGui.QFont.Monospace)
    f.setPixelSize(max(8, int(px_h)))
    f.setBold(True)
    fm = QtGui.QFontMetrics(f)
    pad = max(2, int(px_h * 0.35))
    w = fm.horizontalAdvance(text) + 2 * pad
    h = fm.height() + pad
    img = QtGui.QImage(w, h, QtGui.QImage.Format_RGBA8888)
    img.fill(QtGui.QColor(0, 0, 0, 150 if box else 0))
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing)
    p.setFont(f)
    if not box:                                     # no plate: a dark outline keeps it readable
        p.setPen(QtGui.QColor(0, 0, 0, 220))
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
            p.drawText(QtCore.QRectF(dx, dy, w, h), QtCore.Qt.AlignCenter, text)
    p.setPen(QtGui.QColor(255, 255, 255))
    p.drawText(QtCore.QRectF(0, 0, w, h), QtCore.Qt.AlignCenter, text)
    p.end()
    ptr = img.constBits()
    a = np.frombuffer(ptr, np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine() // 4, 4)[:, :w]
    return a.astype(np.float32) / 255.0


def apply(rgb, o, i):
    """rgb: float h × w × 3 (display values) – the text drawn over it (a new array)."""
    b = getattr(o, "burn", None)
    if not b:
        return rgb
    text = text_for(o, i)
    if not text:
        return rgb
    h, w = rgb.shape[:2]
    size = float(b.get("size", 0.032))
    t = _render(text, h * size, b.get("box", True))
    th, tw = t.shape[:2]
    if tw > w:                                      # longer than the picture: cut on the right
        t = t[:, :w]
        tw = w
    if th > h:
        return rgb
    m = max(2, int(h * 0.015))
    pos = b.get("pos", "bl")
    y = m if pos.startswith("t") else h - th - m
    x = {"l": m, "c": (w - tw) // 2, "r": w - tw - m}[pos[1]]
    out = np.array(rgb, np.float32, copy=True)
    region = out[y:y + th, x:x + tw, :3]
    al = t[:, :, 3:4]
    region[:] = region * (1 - al) + t[:, :, :3] * al
    return out


# ---- one set of burn-in settings, shared by the Burn-in button (view) and Export -------------------------------------

def is_on(s):
    return s.value("burn_on", "false") in (True, "true")


def load(s):
    """The saved burn-in settings as a dict (whether on or off)."""
    saved = str(s.value("burn_fields", "frame")).split(",")
    b = {k: (k in saved) for k, _l in FIELDS}
    sizes = [v for v, _l in SIZES]
    b.update(custom=str(s.value("burn_custom", "")).strip(), pos=str(s.value("burn_pos", "bl")),
             size=sizes[max(0, min(2, int(s.value("burn_size", 1))))],
             box=s.value("burn_box", "true") in (True, "true"))
    return b


def describe(s):
    b = load(s)
    names = [lab for k, lab in FIELDS if b.get(k) and (k != "text" or b.get("custom"))]
    pos = dict(POSITIONS).get(b["pos"], "")
    size = dict((v, lab) for v, lab in SIZES).get(b["size"], "")
    return (", ".join(names) or "nothing chosen") + f"  ·  {pos}, {size.lower()}" + ("" if b["box"] else ", no plate")


def make_panel(main, parent=None):
    """The Burn-in settings: every change is shown over the picture at once and is what Export writes."""
    from PySide6 import QtCore, QtWidgets
    s = main.settings

    class BurnInPanel(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(parent or main)
            self.setWindowTitle("Burn-in")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            lay = QtWidgets.QVBoxLayout(self)
            g = QtWidgets.QGridLayout()
            b = load(s)
            self.cks = {}
            for k, (key, label) in enumerate(FIELDS):
                ck = QtWidgets.QCheckBox(label)
                ck.setChecked(bool(b.get(key)))
                self.cks[key] = ck
                g.addWidget(ck, k // 3, k % 3)
            lay.addLayout(g)
            self.ed = QtWidgets.QLineEdit(s.value("burn_custom", ""))
            self.ed.setPlaceholderText("your text, e.g. Shot 012 v03 – for review")
            lay.addWidget(self.ed)
            row = QtWidgets.QHBoxLayout()
            self.cb_pos = QtWidgets.QComboBox()
            for key, label in POSITIONS:
                self.cb_pos.addItem(label, key)
            self.cb_pos.setCurrentIndex(max(0, self.cb_pos.findData(b["pos"])))
            self.cb_size = QtWidgets.QComboBox()
            for v, label in SIZES:
                self.cb_size.addItem(label, v)
            self.cb_size.setCurrentIndex(max(0, min(2, int(s.value("burn_size", 1)))))
            self.ck_box = QtWidgets.QCheckBox("Dark plate")
            self.ck_box.setChecked(b["box"])
            row.addWidget(QtWidgets.QLabel("Where"))
            row.addWidget(self.cb_pos)
            row.addWidget(self.cb_size)
            row.addWidget(self.ck_box)
            row.addStretch(1)
            lay.addLayout(row)
            note = QtWidgets.QLabel("Shown over the picture now, and written on the frames by Export ('As seen on "
                                    "screen').\nThe Burn-in button (or Ctrl+Shift+B) shows / hides it – hidden, Export "
                                    "writes nothing.")
            note.setStyleSheet("color:#999;")
            lay.addWidget(note)
            bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
            bb.rejected.connect(self.close)
            lay.addWidget(bb)
            self.ed.setFocus()
            for ck in list(self.cks.values()) + [self.ck_box]:
                ck.toggled.connect(self._changed)
            self.ed.textChanged.connect(self._changed)
            self.cb_pos.currentIndexChanged.connect(self._changed)
            self.cb_size.currentIndexChanged.connect(self._changed)

        def refresh(self):
            """Show the saved settings (they may have been changed from Export)."""
            b = load(s)
            ws = list(self.cks.values()) + [self.ed, self.cb_pos, self.cb_size, self.ck_box]
            for w in ws:
                w.blockSignals(True)
            for key, ck in self.cks.items():
                ck.setChecked(bool(b.get(key)))
            if self.ed.text() != s.value("burn_custom", ""):
                self.ed.setText(s.value("burn_custom", ""))
            self.cb_pos.setCurrentIndex(max(0, self.cb_pos.findData(b["pos"])))
            self.cb_size.setCurrentIndex(max(0, min(2, int(s.value("burn_size", 1)))))
            self.ck_box.setChecked(b["box"])
            for w in ws:
                w.blockSignals(False)

        def showEvent(self, e):
            self.refresh()
            super().showEvent(e)

        def _changed(self, *_):
            if self.ed.text().strip() and not self.cks["text"].isChecked() and self.sender() is self.ed:
                self.cks["text"].blockSignals(True)       # typing a text means you want it written
                self.cks["text"].setChecked(True)
                self.cks["text"].blockSignals(False)
            s.setValue("burn_fields", ",".join(k for k, ck in self.cks.items() if ck.isChecked()))
            s.setValue("burn_custom", self.ed.text())
            s.setValue("burn_pos", self.cb_pos.currentData())
            s.setValue("burn_size", self.cb_size.currentIndex())
            s.setValue("burn_box", self.ck_box.isChecked())
            main.set_burn(True)

    return BurnInPanel()
