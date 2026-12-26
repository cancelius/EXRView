"""Tileable textures: preview a texture repeated 2×2 / 3×3, shift it by half (seams to the middle)
and blend its edges so it repeats without seams ("Make seamless"). Works on a picture file
(images mode) or on a model's textures (3D mode); the result is saved as a new file."""
import os

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

try:
    import OpenImageIO as oiio
except Exception:          # noqa: BLE001
    oiio = None
try:
    import cv2
except Exception:          # noqa: BLE001
    cv2 = None

PREVIEW_MAX = 1024         # long side of the working copy used for the live preview


# ---------------------------------------------------------------- reading / writing
class Texture:
    """Pixels as float32 (h, w, c) plus what is needed to save them back the same way."""

    def __init__(self, px, linear=False, path=None, fmt="uint8"):
        self.px = px
        self.linear = linear           # True: scene-linear (EXR / HDR) – shown through sRGB
        self.path = path
        self.fmt = fmt                 # "uint8", "uint16", "half", "float"


def load(path):
    """Read a picture at full resolution."""
    if oiio is not None:
        inp = oiio.ImageInput.open(path)
        if inp is not None:
            spec = inp.spec()
            nch = min(spec.nchannels, 4)
            px = inp.read_image(0, 0, 0, nch, oiio.FLOAT)
            inp.close()
            if px is not None:
                px = np.asarray(px, np.float32)
                if px.ndim == 2:
                    px = px[:, :, None]
                f = spec.format
                fmt = ("half" if f == oiio.HALF else "float" if f == oiio.FLOAT else
                       "uint16" if f == oiio.UINT16 else "uint8")
                return Texture(px, fmt in ("half", "float"), path, fmt)
    if cv2 is None:
        raise RuntimeError("cannot read " + path)
    img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise RuntimeError("cannot read " + path)
    if img.ndim == 2:
        img = img[:, :, None]
    if img.shape[2] >= 3:
        img = img[:, :, [2, 1, 0] + ([3] if img.shape[2] == 4 else [])]
    if img.dtype == np.uint16:
        return Texture(img.astype(np.float32) / 65535.0, False, path, "uint16")
    if img.dtype in (np.float32, np.float16):
        return Texture(img.astype(np.float32), True, path, "float")
    return Texture(img.astype(np.float32) / 255.0, False, path, "uint8")


def from_array(arr, path=None):
    """A model texture already in memory (uint8 sRGB)."""
    a = np.asarray(arr)
    if a.ndim == 2:
        a = a[:, :, None]
    if a.dtype == np.uint8:
        return Texture(a.astype(np.float32) / 255.0, False, path, "uint8")
    return Texture(a.astype(np.float32), False, path, "float")


def save(path, tex, px):
    ext = os.path.splitext(path)[1].lower()
    fmt = tex.fmt
    if ext == ".exr":
        fmt = "float" if fmt == "float" else "half"
    elif ext == ".hdr":
        fmt = "float"
    elif ext in (".jpg", ".jpeg", ".bmp", ".tga"):
        fmt = "uint8"
    elif fmt in ("half", "float"):
        fmt = "uint16" if ext in (".png", ".tif", ".tiff") else "uint8"
    out = px
    if fmt in ("uint8", "uint16") and tex.linear:
        out = _to_srgb(np.clip(px, 0, 1))      # an HDR texture saved as an 8/16-bit picture
    if ext in (".jpg", ".jpeg") and out.shape[2] == 4:
        out = out[:, :, :3]
    if oiio is not None:
        h, w, c = out.shape
        t = {"uint8": oiio.UINT8, "uint16": oiio.UINT16, "half": oiio.HALF, "float": oiio.FLOAT}[fmt]
        spec = oiio.ImageSpec(w, h, c, t)
        if ext == ".exr":
            spec.attribute("compression", "zip")
        o = oiio.ImageOutput.create(path)
        if o is None or not o.open(path, spec):
            raise RuntimeError(oiio.geterror() or "cannot write " + path)
        data = np.ascontiguousarray(out, np.float32)
        if fmt in ("uint8", "uint16"):
            data = np.clip(data, 0, 1)
        ok = o.write_image(data)
        o.close()
        if not ok:
            raise RuntimeError(o.geterror() or "cannot write " + path)
        return
    if cv2 is None:
        raise RuntimeError("no image writer available")
    data = out
    if fmt == "uint16":
        data = (np.clip(data, 0, 1) * 65535 + 0.5).astype(np.uint16)
    elif fmt == "uint8":
        data = (np.clip(data, 0, 1) * 255 + 0.5).astype(np.uint8)
    else:
        data = data.astype(np.float32)
    if data.shape[2] >= 3:
        data = data[:, :, [2, 1, 0] + ([3] if data.shape[2] == 4 else [])]
    if not cv2.imwrite(path, data):
        raise RuntimeError("cannot write " + path)


# ---------------------------------------------------------------- the operations
def offset_half(px):
    """Move the picture by half its width and height (wrapping round): the edges meet in the middle."""
    h, w = px.shape[:2]
    return np.roll(np.roll(px, h // 2, axis=0), w // 2, axis=1)


def _edge_weight(n, width):
    """1 in the middle, falling smoothly to 0 at both ends over width × n pixels."""
    span = max(1.0, width * n)
    d = np.minimum(np.arange(n) + 0.5, n - (np.arange(n) + 0.5)) / span
    t = np.clip(d, 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def make_seamless(px, width=0.25):
    """Blend each edge with the picture shifted by half, first across, then up and down.
    width: how far in from the edges the blend reaches (0.05 – 0.5 of the size)."""
    width = float(min(0.5, max(0.02, width)))
    h, w, c = px.shape
    wx = _edge_weight(w, width)[None, :]
    wy = _edge_weight(h, width)[:, None]
    out = np.empty_like(px, dtype=np.float32)
    for k in range(c):                          # one channel at a time: less memory for 8K maps
        a = px[:, :, k].astype(np.float32, copy=False)
        a = a * wx + np.roll(a, w // 2, axis=1) * (1.0 - wx)       # left / right edges
        out[:, :, k] = a * wy + np.roll(a, h // 2, axis=0) * (1.0 - wy)   # top / bottom edges
    return out


def process(px, seamless, width, offset):
    if seamless:
        px = make_seamless(px, width)
    if offset:
        px = offset_half(px)
    return px


# ---------------------------------------------------------------- showing
def _to_srgb(x):
    x = np.maximum(x, 0.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def to_qimage(px, linear):
    rgb = px[:, :, :3] if px.shape[2] >= 3 else np.repeat(px[:, :, :1], 3, axis=2)
    if linear:
        rgb = _to_srgb(rgb)
    if px.shape[2] in (2, 4):                   # over dark grey, so holes are visible
        a = np.clip(px[:, :, -1:], 0, 1)
        rgb = rgb * a + 0.18 * (1 - a)
    b = np.ascontiguousarray((np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8))
    h, w = b.shape[:2]
    return QtGui.QImage(b.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()


def _shrink(px, long_side):
    h, w = px.shape[:2]
    f = max(h, w) / float(long_side)
    if f <= 1.0:
        return px
    nw, nh = max(1, int(round(w / f))), max(1, int(round(h / f)))
    if cv2 is not None:
        r = cv2.resize(px, (nw, nh), interpolation=cv2.INTER_AREA)
        return r[:, :, None] if r.ndim == 2 else r
    step = int(np.ceil(f))
    return px[::step, ::step]


class TileView(QtWidgets.QWidget):
    """The texture repeated n × n, fitted to the widget; wheel zooms, drag pans."""

    def __init__(self):
        super().__init__()
        self.img = None
        self.n = 3
        self.borders = True
        self.zoom = 1.0
        self.pan = QtCore.QPointF(0, 0)
        self._drag = None
        self.setMinimumSize(420, 420)
        self.setMouseTracking(True)

    def set_image(self, img):
        self.img = img
        self.update()

    def reset(self):
        self.zoom, self.pan = 1.0, QtCore.QPointF(0, 0)
        self.update()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor(40, 40, 43))
        if self.img is None or self.img.isNull():
            return
        iw, ih = self.img.width(), self.img.height()
        W, H = self.width(), self.height()
        s = min(W / (iw * self.n), H / (ih * self.n)) * self.zoom
        tw, th = iw * s, ih * s
        x0 = W / 2 - tw * self.n / 2 + self.pan.x()
        y0 = H / 2 - th * self.n / 2 + self.pan.y()
        p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, s < 1.0)
        # repeat as far as the window reaches when zoomed in
        i0, i1 = int(np.floor(-x0 / tw)), int(np.ceil((W - x0) / tw))
        j0, j1 = int(np.floor(-y0 / th)), int(np.ceil((H - y0) / th))
        if self.zoom <= 1.0:
            i0, i1, j0, j1 = 0, self.n, 0, self.n
        for j in range(j0, j1):
            for i in range(i0, i1):
                p.drawImage(QtCore.QRectF(x0 + i * tw, y0 + j * th, tw + 0.5, th + 0.5), self.img)
        if self.borders:
            pen = QtGui.QPen(QtGui.QColor(255, 214, 107, 150), 1, QtCore.Qt.DashLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            for i in range(i0, i1 + 1):
                x = x0 + i * tw
                p.drawLine(QtCore.QPointF(x, max(0, y0 + j0 * th)), QtCore.QPointF(x, min(H, y0 + j1 * th)))
            for j in range(j0, j1 + 1):
                y = y0 + j * th
                p.drawLine(QtCore.QPointF(max(0, x0 + i0 * tw), y), QtCore.QPointF(min(W, x0 + i1 * tw), y))

    def wheelEvent(self, e):
        k = 1.25 if e.angleDelta().y() > 0 else 0.8
        nz = min(32.0, max(0.25, self.zoom * k))
        c = QtCore.QPointF(self.width() / 2, self.height() / 2)
        m = e.position()
        self.pan = (self.pan + c - m) * (nz / self.zoom) - c + m
        self.zoom = nz
        self.update()

    def mousePressEvent(self, e):
        self._drag = (e.position(), QtCore.QPointF(self.pan))

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.pan = self._drag[1] + e.position() - self._drag[0]
            self.update()

    def mouseReleaseEvent(self, e):
        self._drag = None

    def mouseDoubleClickEvent(self, e):
        self.reset()


def _slug(s):
    return "".join(ch for ch in s.title() if ch.isalnum()) or "Channel"


class TileDialog(QtWidgets.QDialog):
    """sources: list of (label, loader[, slots]) – loader() returns a Texture; slots names what
    R, G, B, A hold in a channel-packed map (e.g. ORM), None where unknown."""

    def __init__(self, parent, sources, current=0, settings=None):
        super().__init__(parent)
        self.setWindowTitle("Tileable texture")
        self.sources = sources
        self.settings = settings
        self.tex = None
        self.small = None
        self.resize(900, 760)
        lay = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        self.cb_src = QtWidgets.QComboBox()
        for s in sources:
            self.cb_src.addItem(s[0])
        self.cb_src.setVisible(len(sources) > 1)
        if len(sources) > 1:
            top.addWidget(QtWidgets.QLabel("Texture"))
        top.addWidget(self.cb_src, 1)
        self.lb_info = QtWidgets.QLabel()
        self.lb_info.setStyleSheet("color:#999;")
        top.addWidget(self.lb_info, 1)
        lay.addLayout(top)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Repeat"))
        self.cb_n = QtWidgets.QComboBox()
        for n in (1, 2, 3, 4):
            self.cb_n.addItem(f"{n} × {n}", n)
        self.cb_n.setCurrentIndex(2)
        row.addWidget(self.cb_n)
        row.addWidget(QtWidgets.QLabel("Channel"))
        self.cb_chan = QtWidgets.QComboBox()
        self.cb_chan.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.cb_chan.setToolTip("Show and save one channel as a grey texture – e.g. Roughness (G) or\n"
                                "Metallic (B) of an ORM / Roughness-Metallic map")
        row.addWidget(self.cb_chan)
        self.ck_borders = QtWidgets.QCheckBox("Tile borders")
        self.ck_borders.setChecked(True)
        row.addWidget(self.ck_borders)
        row.addSpacing(16)
        self.ck_offset = QtWidgets.QCheckBox("Offset by half")
        self.ck_offset.setToolTip("Move the texture by half its width and height, so its edges meet in the\n"
                                  "middle – fix them there (e.g. inpaint in ComfyUI) and save")
        row.addWidget(self.ck_offset)
        row.addSpacing(16)
        self.ck_seam = QtWidgets.QCheckBox("Make seamless")
        self.ck_seam.setToolTip("Blend the edges with the texture shifted by half, so it repeats without\n"
                                "a visible seam. Best for noisy textures (sand, concrete, grass); clear\n"
                                "details near the edges can show twice.")
        row.addWidget(self.ck_seam)
        row.addWidget(QtWidgets.QLabel("Blend"))
        self.sl_w = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl_w.setRange(5, 50)
        self.sl_w.setValue(25)
        self.sl_w.setFixedWidth(120)
        self.sl_w.setToolTip("How far in from the edges the blend reaches")
        row.addWidget(self.sl_w)
        self.lb_w = QtWidgets.QLabel("25 %")
        self.lb_w.setMinimumWidth(36)
        row.addWidget(self.lb_w)
        row.addStretch(1)
        lay.addLayout(row)

        self.view = TileView()
        lay.addWidget(self.view, 1)
        hint = QtWidgets.QLabel("Wheel: zoom · drag: pan · double-click: fit. The preview uses a smaller copy; "
                                "Save… works at full resolution.")
        hint.setStyleSheet("color:#999;")
        lay.addWidget(hint)
        br = QtWidgets.QHBoxLayout()
        self.bt_split = QtWidgets.QPushButton("Save channels separately…")
        self.bt_split.setToolTip("Write every channel as its own grey texture (e.g. ORM -> _Occlusion, _Roughness,\n"
                                 "_Metallic), with Offset / Make seamless applied; empty channels are skipped")
        self.bt_split.clicked.connect(self.save_split)
        br.addWidget(self.bt_split)
        br.addStretch(1)
        self.bt_save = QtWidgets.QPushButton("Save…")
        self.bt_save.setToolTip("Save the texture with Offset / Make seamless applied, as a new file")
        self.bt_save.clicked.connect(self.save_result)
        br.addWidget(self.bt_save)
        b = QtWidgets.QPushButton("Close")
        b.clicked.connect(self.close)
        br.addWidget(b)
        lay.addLayout(br)

        if settings is not None:
            self.cb_n.setCurrentIndex(max(0, self.cb_n.findData(int(settings.value("tile_n", 3)))))
            self.ck_borders.setChecked(settings.value("tile_borders", "true") in (True, "true"))
            self.sl_w.setValue(int(settings.value("tile_blend", 25)))
            self.lb_w.setText(f"{self.sl_w.value()} %")
        self.cb_src.currentIndexChanged.connect(self._load)
        self.cb_chan.currentIndexChanged.connect(self._refresh)
        self.cb_n.currentIndexChanged.connect(self._view_opts)
        self.ck_borders.toggled.connect(self._view_opts)
        for w in (self.ck_offset, self.ck_seam):
            w.toggled.connect(self._refresh)
        self.sl_w.valueChanged.connect(lambda v: (self.lb_w.setText(f"{v} %"), self._refresh()))
        self.cb_src.setCurrentIndex(max(0, min(current, len(sources) - 1)))
        self._view_opts()
        self._load()

    def _view_opts(self, *_):
        self.view.n = self.cb_n.currentData()
        self.view.borders = self.ck_borders.isChecked()
        self.view.reset()
        if self.settings is not None:
            self.settings.setValue("tile_n", self.view.n)
            self.settings.setValue("tile_borders", self.view.borders)

    def _load(self, *_):
        k = self.cb_src.currentIndex()
        if k < 0:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.tex = self.sources[k][1]()
        except Exception as ex:                   # noqa: BLE001
            self.tex = None
            self.lb_info.setText(f"Cannot read: {ex}")
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if self.tex is None:
            self.view.set_image(None)
            self.bt_save.setEnabled(False)
            return
        h, w, c = self.tex.px.shape
        slots = list(self.sources[k][2]) if len(self.sources[k]) > 2 and self.sources[k][2] else []
        slots = (slots + [None] * 4)[:4]
        self.slots = slots
        self.cb_chan.blockSignals(True)
        self.cb_chan.clear()
        self.cb_chan.addItem("All", -1)
        if c > 1:
            for i in range(c):
                nm = "RGBA"[i] if c >= 3 else ("L", "A")[i]
                self.cb_chan.addItem(f"{nm} – {slots[i]}" if slots[i] else nm, i)
        if any(slots[:c]) and c > 1:            # packed: the first named channel that is not empty
            sm = _shrink(self.tex.px, 256)
            named = [i for i in range(c) if slots[i]]
            full = [i for i in named if float(sm[:, :, i].std()) > 0.01]       # not (nearly) one flat value
            self.cb_chan.setCurrentIndex(1 + (full or named)[0])
        self.cb_chan.blockSignals(False)
        self.cb_chan.setEnabled(c > 1)
        self.bt_split.setEnabled(c > 1)
        src = os.path.basename(self.tex.path) if self.tex.path else "embedded in the model"
        self.lb_info.setText(f"{w} × {h}, {c} ch, {self.tex.fmt}  ·  {src}")
        self.small = _shrink(self.tex.px, PREVIEW_MAX)
        self.bt_save.setEnabled(True)
        self._refresh()

    def _refresh(self, *_):
        if self.small is None:
            return
        self.sl_w.setEnabled(self.ck_seam.isChecked())
        ch = self.cb_chan.currentData()
        src = self.small if ch is None or ch < 0 else self.small[:, :, ch:ch + 1]
        px = process(src, self.ck_seam.isChecked(), self.sl_w.value() / 100.0, self.ck_offset.isChecked())
        self.view.set_image(to_qimage(px, self.tex.linear and (ch is None or ch < 0)))
        if self.settings is not None:
            self.settings.setValue("tile_blend", self.sl_w.value())

    def _tex_for(self, ch):
        """A grey channel holds data (roughness …): never converted to sRGB."""
        if ch is None:
            return self.tex
        return Texture(None, False, self.tex.path, self.tex.fmt)

    def save_split(self):
        if self.tex is None:
            return
        seam, off = self.ck_seam.isChecked(), self.ck_offset.isChecked()
        if self.tex.path:
            base, ext = os.path.splitext(self.tex.path)
        else:
            d = self.settings.value("tile_dir", "") if self.settings is not None else ""
            base, ext = os.path.join(d or os.path.expanduser("~"), "texture"), ".png"
        ext = ext or ".png"
        tail = ("_seamless" if seam else "") + ("_offset" if off else "")
        k = self.cb_src.currentIndex()
        suf = self.sources[k][3] if len(self.sources[k]) > 3 else None
        if suf and base.lower().endswith(suf.lower()) and len(base) > len(suf):
            base = base[:-len(suf)].rstrip("_-. ") or base         # T_Rock_ORM -> T_Rock
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save channels – base name (each channel adds its own ending)", base + tail + ext,
            "Same as the source (*%s);;PNG (*.png);;TIFF (*.tif *.tiff);;EXR (*.exr);;TGA (*.tga)" % ext)
        if not path:
            return
        b2, e2 = os.path.splitext(path)
        e2 = e2 or ext
        if tail and b2.endswith(tail):
            b2 = b2[:-len(tail)]
        px = self.tex.px
        c = px.shape[2]
        done, skipped = [], []
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            for i in range(c):
                nm = self.slots[i] or ("RGBA"[i] if c >= 3 else ("L", "A")[i])
                one = px[:, :, i:i + 1]
                if float(one.max()) - float(one.min()) < 1e-6:
                    skipped.append(nm)                      # one flat value: nothing to save
                    continue
                out = f"{b2}_{_slug(nm)}{tail}{e2}"
                if self.tex.path and os.path.normcase(os.path.abspath(out)) == \
                        os.path.normcase(os.path.abspath(self.tex.path)):
                    raise RuntimeError("a channel file would replace the source – choose another name")
                save(out, self._tex_for(i), process(one, seam, self.sl_w.value() / 100.0, off))
                done.append(os.path.basename(out))
        except Exception as ex:                   # noqa: BLE001
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, "Save channels", f"Could not save:\n{ex}")
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        if self.settings is not None:
            self.settings.setValue("tile_dir", os.path.dirname(path))
        msg = "Saved: " + ", ".join(done)
        if skipped:
            msg += "  ·  skipped (one flat value): " + ", ".join(skipped)
        self.lb_info.setText(msg)

    def save_result(self):
        if self.tex is None:
            return
        seam, off = self.ck_seam.isChecked(), self.ck_offset.isChecked()
        ch = self.cb_chan.currentData()
        ch = None if ch is None or ch < 0 else ch
        suffix = ""
        if ch is not None:
            suffix = "_" + _slug(self.slots[ch] or "RGBA"[ch])
        suffix += "_seamless" if seam else ""
        suffix += "_offset" if off else ""
        if not suffix:
            suffix = "_copy"
        if self.tex.path:
            base, ext = os.path.splitext(self.tex.path)
        else:
            d = self.settings.value("tile_dir", "") if self.settings is not None else ""
            base, ext = os.path.join(d or os.path.expanduser("~"), "texture"), ".png"
        start = base + suffix + (ext or ".png")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save texture", start,
            "Same as the source (*%s);;PNG (*.png);;TIFF (*.tif *.tiff);;JPEG (*.jpg);;EXR (*.exr);;TGA (*.tga)"
            % (ext or ".png"))
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ext or ".png"
        if self.tex.path and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.tex.path)):
            QtWidgets.QMessageBox.warning(self, "Save texture", "Choose a new name – the source file is not "
                                          "overwritten.")
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            src = self.tex.px if ch is None else self.tex.px[:, :, ch:ch + 1]
            save(path, self._tex_for(ch), process(src, seam, self.sl_w.value() / 100.0, off))
        except Exception as ex:                   # noqa: BLE001
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, "Save texture", f"Could not save:\n{ex}")
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        if self.settings is not None:
            self.settings.setValue("tile_dir", os.path.dirname(path))
        self.lb_info.setText(f"Saved {os.path.basename(path)}")
