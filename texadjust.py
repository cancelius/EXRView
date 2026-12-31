"""Adjust a texture map of a 3D model (Textures window ▸ Adjust…): brightness, contrast, gamma, levels, saturation,
hue, temperature, tint and invert for colour maps; levels for data maps (roughness, metallic, occlusion, height),
channel by channel for packed maps (ORM); strength and green flip for normal maps.

Non-destructive: the original stays with the model (model.tex_adjust, also in saved scenes); Reset brings it
back. Fast: lookup tables and one 3 × 3 colour matrix, and only the changed texture goes to the GPU."""
import math

import numpy as np

try:
    import cv2
except Exception:                                        # noqa: BLE001
    cv2 = None

COLOR_MAPS = ("Base colour", "Emissive", "Specular")
PACKED = {"Roughness / Metallic": ("R – occlusion", "G – roughness", "B – metallic")}

COLOR_KEYS = ["brightness", "contrast", "gamma", "black", "white", "saturation", "hue", "temperature", "tint_amt",
              "invert"]
DATA_KEYS = ["brightness", "contrast", "gamma", "black", "white", "invert"]
NORMAL_KEYS = ["strength", "flip_g"]
DEFAULT = {"brightness": 0.0, "contrast": 0.0, "gamma": 1.0, "black": 0.0, "white": 255.0, "saturation": 0.0,
           "hue": 0.0, "temperature": 0.0, "tint": (255, 200, 150), "tint_amt": 0.0, "invert": False,
           "strength": 100.0, "flip_g": False}


def kind_of(name):
    if name == "Normal":
        return "normal"
    if name in PACKED:
        return "packed"
    if name in COLOR_MAPS:
        return "color"
    return "data"


def is_default(p):
    return all(p.get(k, DEFAULT[k]) == DEFAULT[k] for k in DEFAULT)


def _lut(p, chan=None):
    """256 → 0 … 255 for one channel (chan 0/1/2 for temperature and tint, None for grey data)."""
    x = np.arange(256, dtype=np.float64) / 255.0
    b, w = p.get("black", 0.0) / 255.0, p.get("white", 255.0) / 255.0
    if (b, w) != (0.0, 1.0):
        x = np.clip((x - b) / max(w - b, 1e-3), 0, 1)
    g = p.get("gamma", 1.0)
    if g != 1.0:
        x = np.clip(x, 0, 1) ** (1.0 / max(g, 0.01))
    c = p.get("contrast", 0.0) / 100.0
    if c:
        f = 1.0 + c if c < 0 else 1.0 / max(1.0 - c * 0.98, 0.02)
        x = (x - 0.5) * f + 0.5
    x = x + p.get("brightness", 0.0) / 100.0
    if chan is not None:
        t = p.get("temperature", 0.0) / 100.0
        if t:
            x = x * (1.0 + 0.25 * t * (1, 0.15, -1)[chan])
        a = p.get("tint_amt", 0.0) / 100.0
        if a:
            x = x * (1.0 - a + a * p.get("tint", DEFAULT["tint"])[chan] / 255.0)
    if p.get("invert"):
        x = 1.0 - x
    return np.clip(x * 255.0 + 0.5, 0, 255).astype(np.uint8)


def _matrix(p):
    """3 × 3 matrix for saturation and hue (luminance kept), or None."""
    s = 1.0 + p.get("saturation", 0.0) / 100.0
    h = math.radians(p.get("hue", 0.0))
    if s == 1.0 and h == 0.0:
        return None
    lr, lg, lb = 0.213, 0.715, 0.072
    S = np.array([[lr + (1 - lr) * s, lg - lg * s, lb - lb * s],
                  [lr - lr * s, lg + (1 - lg) * s, lb - lb * s],
                  [lr - lr * s, lg - lg * s, lb + (1 - lb) * s]])
    c, n = math.cos(h), math.sin(h)
    Hm = np.array([[lr + c * (1 - lr) - n * lr, lg - c * lg - n * lg, lb - c * lb + n * (1 - lb)],
                   [lr - c * lr + n * 0.143, lg + c * (1 - lg) + n * 0.140, lb - c * lb - n * 0.283],
                   [lr - c * lr - n * (1 - lr), lg - c * lg + n * lg, lb + c * (1 - lb) + n * lb]])
    return Hm @ S


def apply(orig, name, params):
    """orig: uint8 (h, w, 4). params: {channel key: settings} – key 'all', or 'R' / 'G' / 'B' for packed maps.
    Returns a new uint8 (h, w, 4)."""
    kind = kind_of(name)
    out = np.array(orig, copy=True)
    rgb = out[..., :3]
    if kind == "normal":
        p = params.get("all", {})
        s = p.get("strength", 100.0) / 100.0
        if s == 1.0 and not p.get("flip_g"):
            return out
        n = rgb.astype(np.float32) / 127.5 - 1.0
        if p.get("flip_g"):
            n[..., 1] = -n[..., 1]
        n[..., :2] *= s
        n[..., 2] = np.maximum(n[..., 2], 0.02)
        n /= np.linalg.norm(n, axis=-1, keepdims=True)
        out[..., :3] = np.clip((n + 1.0) * 127.5 + 0.5, 0, 255).astype(np.uint8)
        return out
    if kind == "packed":
        for ci, key in enumerate("RGB"):
            p = params.get(key)
            if p and not is_default(p):
                ch = np.ascontiguousarray(rgb[..., ci])
                out[..., ci] = cv2.LUT(ch, _lut(p))
        return out
    p = params.get("all", {})
    if kind == "color":
        M = _matrix(p)
        if M is not None:
            rgb = cv2.transform(np.ascontiguousarray(rgb), M)
        lut = np.stack([_lut(p, c) for c in range(3)], -1).reshape(256, 1, 3)
        out[..., :3] = cv2.LUT(np.ascontiguousarray(rgb), lut)
        return out
    lut = _lut(p)                                                       # data map (grey in RGB): all three alike
    out[..., :3] = cv2.LUT(np.ascontiguousarray(rgb), np.repeat(lut[:, None], 3, 1).reshape(256, 1, 3))
    return out


# ---------------------------------------------------------------- the model
def store(model):
    d = getattr(model, "tex_adjust", None)
    if d is None:
        d = model.tex_adjust = {}
    return d


def original(model, mi, name):
    e = store(model).get((mi, name))
    return e["orig"] if e else model.materials[mi].maps.get(name)


def set_map(main, mi, name, img):
    """Put the picture on the material and send just that texture to the GPU."""
    model = main.viewer.model
    mat = model.materials[mi]
    mat.maps[name] = img
    if name == "Base colour":
        mat.texture = img
    r = main.viewer.r3d
    if hasattr(r, "update_texture"):
        r.update_texture(mi, name, img)
    main.viewer.update()


def adjust(main, mi, name, params):
    model = main.viewer.model
    st = store(model)
    e = st.get((mi, name))
    if e is None:
        e = st[(mi, name)] = {"orig": model.materials[mi].maps.get(name), "p": {}}
    e["p"] = {k: dict(v) for k, v in params.items()}
    if all(is_default(v) for v in params.values()):
        img = e["orig"]
        st.pop((mi, name), None)
    else:
        img = apply(e["orig"], name, params)
    set_map(main, mi, name, img)
    model.edited = True
    return img


def params_of(model, mi, name):
    e = store(model).get((mi, name))
    return {k: dict(v) for k, v in e["p"].items()} if e else {}


# ---------------------------------------------------------------- the window
def show(main, mi, name):
    from PySide6 import QtWidgets
    if cv2 is None:
        QtWidgets.QMessageBox.information(main, "Adjust", "This needs OpenCV (the Video files part of the install).")
        return
    d = getattr(main, "_texadj_dlg", None)
    if d is not None:
        try:
            d.close()
        except RuntimeError:
            pass
    d = _cls()(main, mi, name)
    main._texadj_dlg = d
    d.show()
    d.raise_()


_CLIP = {}


def _cls():
    if "cls" in _CLIP:
        return _CLIP["cls"]
    from PySide6 import QtCore, QtGui, QtWidgets

    SL = {  # key: (label, lo, hi, scale, tip)
        "brightness": ("Brightness", -100, 100, 1, "Lighter / darker (adds or takes away)"),
        "contrast": ("Contrast", -100, 100, 1, "More / less difference between light and dark"),
        "gamma": ("Gamma", 0.2, 3.0, 100, "Mid tones lighter (> 1) or darker (< 1); black and white stay"),
        "black": ("Levels – black", 0, 254, 1, "Everything this dark or darker becomes black"),
        "white": ("Levels – white", 1, 255, 1, "Everything this light or lighter becomes white"),
        "saturation": ("Saturation", -100, 100, 1, "More / less colour; −100 = grey"),
        "hue": ("Hue", -180, 180, 1, "Turns all colours around the colour wheel (degrees)"),
        "temperature": ("Temperature", -100, 100, 1, "Warmer (orange) / cooler (blue)"),
        "tint_amt": ("Tint", 0, 100, 1, "Colours the texture with the tint colour (multiply)"),
        "strength": ("Strength %", 0, 300, 1, "How strong the relief of the normal map is"),
    }

    class Dlg(QtWidgets.QDialog):
        def __init__(self, main, mi, name):
            super().__init__(main)
            self.main, self.mi, self.name = main, mi, name
            self.model = main.viewer.model
            self.kind = kind_of(name)
            mat = self.model.materials[mi]
            self.setWindowTitle(f"Adjust – {name} of {mat.name or 'material ' + str(mi)}")
            self.resize(420, 10)
            self.params = params_of(self.model, mi, name)
            self.chan = "R" if self.kind == "packed" else "all"
            lay = QtWidgets.QVBoxLayout(self)
            img = original(self.model, mi, name)
            info = QtWidgets.QLabel(f"<b>{name}</b> of <b>{mat.name or 'material'}</b> – {img.shape[1]} × "
                                    f"{img.shape[0]}. The original is kept: Reset brings it back.")
            info.setWordWrap(True)
            lay.addWidget(info)
            form = QtWidgets.QFormLayout()
            lay.addLayout(form)
            if self.kind == "packed":
                self.cb_chan = QtWidgets.QComboBox()
                for key, lab in zip("RGB", PACKED[name]):
                    self.cb_chan.addItem(lab, key)
                self.cb_chan.currentIndexChanged.connect(self._chan_changed)
                form.addRow("Channel", self.cb_chan)
            keys = {"normal": NORMAL_KEYS, "color": COLOR_KEYS}.get(self.kind, DATA_KEYS)
            self.w = {}
            for k in keys:
                if k == "invert":
                    cb = QtWidgets.QCheckBox("Invert")
                    cb.setToolTip("Light ↔ dark (e.g. a glossiness map into roughness)")
                    cb.toggled.connect(lambda on, k=k: self._set(k, on))
                    form.addRow("", cb)
                    self.w[k] = cb
                    continue
                if k == "flip_g":
                    cb = QtWidgets.QCheckBox("Flip green (OpenGL ↔ DirectX)")
                    cb.setToolTip("When the relief looks pushed in instead of out (or the other way round)")
                    cb.toggled.connect(lambda on, k=k: self._set(k, on))
                    form.addRow("", cb)
                    self.w[k] = cb
                    continue
                lab, lo, hi, sc, tip = SL[k]
                s = QtWidgets.QSlider(QtCore.Qt.Horizontal)
                s.setRange(int(lo * sc), int(hi * sc))
                s.setToolTip(tip + "\nDouble-click the number to reset it")
                v = QtWidgets.QLabel()
                v.setMinimumWidth(40)
                v.mouseDoubleClickEvent = lambda _e, k=k: self._reset_one(k)
                s.valueChanged.connect(lambda val, k=k, sc=sc, v=v: (v.setText(f"{val / sc:g}"),
                                                                      self._set(k, val / sc)))
                row = QtWidgets.QHBoxLayout()
                row.addWidget(s, 1)
                row.addWidget(v)
                if k == "tint_amt":
                    self.bt_tint = QtWidgets.QToolButton()
                    self.bt_tint.setToolTip("The tint colour")
                    self.bt_tint.clicked.connect(self._pick_tint)
                    row.addWidget(self.bt_tint)
                form.addRow(lab, row)
                self.w[k] = (s, v, sc)
            row = QtWidgets.QHBoxLayout()
            self.bt_before = QtWidgets.QPushButton("Before")
            self.bt_before.setToolTip("Hold to see the original texture on the model")
            self.bt_before.pressed.connect(lambda: set_map(self.main, self.mi, self.name,
                                                           original(self.model, self.mi, self.name)))
            self.bt_before.released.connect(self._apply_now)
            row.addWidget(self.bt_before)
            for txt, fn, tip in (("Reset", self.reset, "Back to the original (all channels)"),
                                 ("Copy", self.copy, "Copy these settings"),
                                 ("Paste", self.paste, "Paste copied settings (from another map of the same kind)")):
                b = QtWidgets.QPushButton(txt)
                b.setToolTip(tip)
                b.clicked.connect(fn)
                row.addWidget(b)
                if txt == "Paste":
                    self.bt_paste = b
            lay.addLayout(row)
            row = QtWidgets.QHBoxLayout()
            b = QtWidgets.QPushButton("Save as…")
            b.setToolTip("Write the adjusted texture as a PNG (the original file is not changed); the model then\n"
                         "uses that file, so exports copy it")
            b.clicked.connect(self.save_as)
            row.addWidget(b)
            row.addStretch(1)
            b = QtWidgets.QPushButton("Close")
            b.clicked.connect(self.close)
            row.addWidget(b)
            lay.addLayout(row)
            self.lb = QtWidgets.QLabel()
            self.lb.setStyleSheet("color:#999;")
            self.lb.setWordWrap(True)
            lay.addWidget(self.lb)
            self.timer = QtCore.QTimer(self)
            self.timer.setSingleShot(True)
            self.timer.setInterval(40)
            self.timer.timeout.connect(self._apply_now)
            self._load_widgets()

        # ---- values
        def cur(self):
            return self.params.setdefault(self.chan, {})

        def _load_widgets(self):
            p = self.cur()
            for k, w in self.w.items():
                v = p.get(k, DEFAULT[k])
                if isinstance(w, QtWidgets.QCheckBox):
                    w.blockSignals(True)
                    w.setChecked(bool(v))
                    w.blockSignals(False)
                else:
                    s, lab, sc = w
                    s.blockSignals(True)
                    s.setValue(int(round(v * sc)))
                    s.blockSignals(False)
                    lab.setText(f"{v:g}")
            if hasattr(self, "bt_tint"):
                c = p.get("tint", DEFAULT["tint"])
                self.bt_tint.setStyleSheet(f"background: rgb({c[0]},{c[1]},{c[2]}); min-width: 22px;")
            self.bt_paste.setEnabled(_CLIP.get("kind") == self.kind)

        def _set(self, k, v):
            p = self.cur()
            if v == DEFAULT[k]:
                p.pop(k, None)
            else:
                p[k] = v
            self.timer.start()

        def _reset_one(self, k):
            self.cur().pop(k, None)
            self._load_widgets()
            self.timer.start()

        def _chan_changed(self):
            self.chan = self.cb_chan.currentData()
            self._load_widgets()

        def _pick_tint(self):
            c = self.cur().get("tint", DEFAULT["tint"])
            q = QtWidgets.QColorDialog.getColor(QtGui.QColor(*c), self, "Tint colour")
            if q.isValid():
                self.cur()["tint"] = (q.red(), q.green(), q.blue())
                if not self.cur().get("tint_amt"):
                    self.cur()["tint_amt"] = 50.0
                self._load_widgets()
                self.timer.start()

        def _apply_now(self):
            if self.main.viewer.model is not self.model:
                return
            import time
            t0 = time.time()
            clean = {k: v for k, v in self.params.items() if v}
            adjust(self.main, self.mi, self.name, clean or {"all": {}})
            self.lb.setText(f"Updated in {1000 * (time.time() - t0):.0f} ms.")

        def reset(self):
            self.params = {}
            self._load_widgets()
            self._apply_now()

        def copy(self):
            _CLIP["kind"] = self.kind
            _CLIP["p"] = {k: dict(v) for k, v in self.params.items()}
            self.bt_paste.setEnabled(True)
            self.lb.setText("Settings copied – open Adjust on another map and Paste.")

        def paste(self):
            if _CLIP.get("kind") != self.kind:
                return
            self.params = {k: dict(v) for k, v in _CLIP["p"].items()}
            self._load_widgets()
            self._apply_now()

        def save_as(self):
            import os
            import model3d
            mat = self.model.materials[self.mi]
            img = mat.maps.get(self.name)
            if img is None:
                return
            src = model3d.texture_source(original(self.model, self.mi, self.name))
            base = os.path.splitext(os.path.basename(src))[0] if src else \
                f"{os.path.splitext(os.path.basename(self.model.path))[0]}_{mat.name or 'material'}_" \
                f"{self.name.split(' ')[0]}"
            folder = os.path.dirname(src) if src else os.path.dirname(self.model.path)
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save the adjusted texture",
                                                            os.path.join(folder, base + "_adjusted.png"),
                                                            "PNG (*.png)")
            if not path:
                return
            a = img[..., :3] if (img[..., 3] == 255).all() else img
            ok, buf = cv2.imencode(".png", cv2.cvtColor(a, cv2.COLOR_RGB2BGR if a.shape[2] == 3 else
                                                        cv2.COLOR_RGBA2BGRA))
            if not ok:
                self.lb.setText("Could not write the file.")
                return
            buf.tofile(path)
            model3d.TEXTURE_SOURCES[id(img)] = (path, img.shape)
            mat.found_by[self.name] = "adjusted, saved by you"
            self.lb.setText(f"Saved: {os.path.basename(path)} – exports use this file.")

        def closeEvent(self, e):
            if self.timer.isActive():
                self.timer.stop()
                self._apply_now()
            tw = getattr(self.main, "_tex_dlg", None)
            if tw is not None:
                try:
                    tw.fill()
                except RuntimeError:
                    pass
            super().closeEvent(e)

    _CLIP["cls"] = Dlg
    return Dlg
