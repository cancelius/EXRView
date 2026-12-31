"""Make PBR maps from a picture: Normal, Height, Occlusion and Roughness guessed from the colour (filters, no AI).

Good for flat, evenly lit surfaces (stone, concrete, bark, fabric, ground) and for adding fine relief to models that
come with a colour texture only (AI models: Trellis, Hunyuan …). The colour has the light baked in, so every map is a
guess: dark is taken as low, bright as high.

On a model the UV islands are respected: each island is stretched out past its edges before filtering, so the
filters never see a neighbouring island or the empty background – no false cliffs (seams) along the island edges."""
import os

import numpy as np

try:
    import cv2
except Exception:                                        # noqa: BLE001
    cv2 = None

DEFAULTS = {"strength": 1.0, "fine": 1.0, "light": 40.0, "invert": False, "dx": False, "ao": 0.6,
            "rough": 0.6, "rough_var": 0.5, "islands": True}
MAPS = ["Normal", "Bump / Height", "Occlusion", "Roughness"]
SUFFIX = {"Bump / Height": "Height", "Occlusion": "AO", "Roughness": "Roughness"}


def available():
    return cv2 is not None


# ---------------------------------------------------------------- UV islands
def island_mask(parts, w, h):
    """uint8 (h, w): 1 where the UVs of the parts [(uvs, indices), …] cover the texture. None when the UVs go outside
    0 … 1 (a tiling texture – islands mean nothing there) or there are none."""
    mask = np.zeros((h, w), np.uint8)
    any_ = False
    for uv, idx in parts:
        if uv is None or idx is None or len(idx) < 3:
            continue
        uv = np.asarray(uv, np.float32)
        off = np.floor(uv.min(axis=0) + 0.02)                        # a whole UDIM-like tile shift (glTF: 1 … 2)
        uv = uv - off
        if uv.min() < -0.02 or uv.max() > 1.02:
            return None
        t = uv[np.asarray(idx, np.int64).reshape(-1, 3)]
        pts = np.stack([t[..., 0] * w, (1.0 - t[..., 1]) * h], -1)
        pts = np.round(pts * 16).astype(np.int32)                   # 1/16 px (shift=4)
        fill = cv2.fillConvexPoly                                    # one by one: fillPoly with many polygons
        for tri in pts:                                              # fills even-odd (shared edges cancel out)
            fill(mask, tri, 1, cv2.LINE_8, 4)
        any_ = True
    if not any_ or not mask.any():
        return None
    return cv2.dilate(mask, np.ones((3, 3), np.uint8))               # the triangles' edge pixels too


def extend(img, mask, _cache={}):
    """Each pixel outside the mask takes the value of the nearest pixel inside – the islands stretched out."""
    if mask is None or mask.all():
        return img
    key = (id(mask), mask.shape)
    nearest = _cache.get(key)
    if nearest is None:
        src = (mask == 0).astype(np.uint8)                           # distance to the nearest zero = mask pixel
        _d, lab = cv2.distanceTransformWithLabels(src, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        ys, xs = np.nonzero(mask)                                    # the labels count the zero pixels row by row
        li = np.clip(lab.astype(np.int64) - 1, 0, len(ys) - 1)
        nearest = (ys[li], xs[li])
        _cache.clear()
        _cache[key] = nearest
    return img[nearest]


# ---------------------------------------------------------------- the maps
def _blur(a, sigma):
    if sigma <= 0.05:
        return a
    if sigma > 6:                                                    # big blurs: on a smaller copy (fast, same look)
        f = int(sigma / 3)
        h, w = a.shape[:2]
        sm = cv2.resize(a, (max(1, w // f), max(1, h // f)), interpolation=cv2.INTER_AREA)
        sm = cv2.GaussianBlur(sm, (0, 0), sigma / f, borderType=cv2.BORDER_REFLECT)
        return cv2.resize(sm, (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(a, (0, 0), sigma, borderType=cv2.BORDER_REFLECT)


def compute(rgba, p=None, mask=None):
    """rgba: uint8 (h, w, 3|4), first row = top. p: settings (DEFAULTS). Returns {map name: uint8 (h, w, 4)} and the
    height as float32 0 … 1 under '_height'."""
    q = dict(DEFAULTS)
    q.update(p or {})
    h_, w_ = rgba.shape[:2]
    s = max(w_, h_) / 1024.0                                         # sizes are given for a 1024 px texture
    rgb = rgba[..., :3].astype(np.float32) / 255.0
    lum = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]).astype(np.float32)
    lum = extend(lum, mask)
    height = _blur(lum, q["fine"] * s)
    if q["light"] > 0:                                               # big light / shade changes are not relief
        height = height - _blur(lum, q["light"] * s)
    m = mask.astype(bool) if mask is not None else None
    vals = height[m] if m is not None and m.any() else height
    lo, hi = np.percentile(vals[:: max(1, vals.size // 400000)], (1, 99))
    height = np.clip((height - lo) / max(hi - lo, 1e-6), 0, 1).astype(np.float32)
    if q["invert"]:
        height = 1.0 - height
    # normal (tangent space): +X = +U (right), +Y = +V (up in the picture = rows going up); OpenGL, DirectX flips Y
    k = 4.0 * q["strength"] * s
    gx = cv2.Sobel(height, cv2.CV_32F, 1, 0, ksize=3, borderType=cv2.BORDER_REFLECT) / 8.0
    gy = cv2.Sobel(height, cv2.CV_32F, 0, 1, ksize=3, borderType=cv2.BORDER_REFLECT) / 8.0   # down the rows
    nx, ny, nz = -gx * k, gy * k, np.ones_like(gx)
    if q["dx"]:
        ny = -ny
    ln = np.sqrt(nx * nx + ny * ny + nz * nz)
    nrm = np.stack([nx / ln, ny / ln, nz / ln], -1) * 0.5 + 0.5
    # occlusion: lower than the surroundings = darker
    cav = np.maximum(_blur(height, 6.0 * s) - height, 0) + 0.5 * np.maximum(_blur(height, 24.0 * s) - height, 0)
    ao = np.clip(1.0 - cav * 6.0 * q["ao"], 0, 1)
    # roughness: darker = rougher (dirt, pores), around the chosen value
    lv = lum[m] if m is not None and m.any() else lum
    lmid = float(np.median(lv[:: max(1, lv.size // 400000)]))
    rough = np.clip(q["rough"] + (lmid - lum) * q["rough_var"] * 1.5, 0.02, 1)

    def u8(a):
        a = np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8)
        if a.ndim == 2:
            a = np.repeat(a[..., None], 3, axis=2)
        return np.ascontiguousarray(np.concatenate([a, np.full(a.shape[:2] + (1,), 255, np.uint8)], axis=2))

    return {"Normal": u8(nrm), "Bump / Height": u8(height), "Occlusion": u8(ao), "Roughness": u8(rough),
            "_height": height}


def save(maps, folder, stem, dx=False, which=None):
    """Writes the maps as PNG (height as 16-bit). Returns {map name: path}."""
    out = {}
    for name in which or MAPS:
        if name not in maps:
            continue
        if name == "Normal":
            path = os.path.join(folder, f"{stem}_Normal_{'DX' if dx else 'GL'}.png")
            img = cv2.cvtColor(maps[name][..., :3], cv2.COLOR_RGB2BGR)
        elif name == "Bump / Height":
            path = os.path.join(folder, f"{stem}_Height.png")
            img = np.clip(maps["_height"] * 65535 + 0.5, 0, 65535).astype(np.uint16)
        else:
            path = os.path.join(folder, f"{stem}_{SUFFIX[name]}.png")
            img = maps[name][..., 0]
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            raise RuntimeError(f"could not write {path}")
        buf.tofile(path)                                             # works with non-ASCII paths on Windows too
        out[name] = path
    return out


# ---------------------------------------------------------------- the window
def show(main):
    from PySide6 import QtWidgets
    if not available():
        QtWidgets.QMessageBox.information(main, "Make PBR maps", "This needs OpenCV (the Video files part of the "
                                          "install). Run install.bat again and tick it.")
        return
    d = getattr(main, "_pbrgen_dlg", None)
    if d is not None:
        try:
            d.close()
        except RuntimeError:
            pass
    d = PbrGenDialog(main)
    main._pbrgen_dlg = d
    d.show()
    d.raise_()


def _dialog_class():
    from PySide6 import QtCore, QtGui, QtWidgets

    class _Dlg(QtWidgets.QDialog):
        def __init__(self, main):
            super().__init__(main)
            self.main = main
            self.setWindowTitle("Make PBR maps from a picture")
            self.resize(900, 640)
            self.model = main.viewer.model
            self.maps = None
            self.applied = {}                                        # material index -> the maps it had before
            self.src = None
            self.mask = None
            s = main.settings
            self.p = dict(DEFAULTS)
            for k_, v in DEFAULTS.items():
                raw = s.value("pbrgen_" + k_, None)
                if raw is not None:
                    self.p[k_] = (raw in (True, "true")) if isinstance(v, bool) else float(raw)
            lay = QtWidgets.QHBoxLayout(self)
            left = QtWidgets.QVBoxLayout()
            lay.addLayout(left, 0)
            self.lb_info = QtWidgets.QLabel()
            self.lb_info.setWordWrap(True)
            self.lb_info.setMaximumWidth(330)
            left.addWidget(self.lb_info)
            form = QtWidgets.QFormLayout()
            left.addLayout(form)
            self.cb_mat = QtWidgets.QComboBox()
            if self.model is not None:
                for i, mt in enumerate(self.model.materials):
                    base = mt.maps.get("Base colour", mt.texture)
                    if base is not None:
                        self.cb_mat.addItem(f"{mt.name or 'material ' + str(i)}  ({base.shape[1]} × {base.shape[0]})", i)
                form.addRow("Material", self.cb_mat)
                self.cb_mat.currentIndexChanged.connect(lambda *_: self.load_source())
            self.sl = {}

            def slider(key, label, lo, hi, scale, tip):
                w = QtWidgets.QSlider(QtCore.Qt.Horizontal)
                w.setRange(int(lo * scale), int(hi * scale))
                w.setValue(int(round(self.p[key] * scale)))
                w.setToolTip(tip)
                lb = QtWidgets.QLabel()
                lb.setMinimumWidth(36)

                def ch(v, key=key, lb=lb, scale=scale):
                    self.p[key] = v / scale
                    lb.setText(f"{v / scale:g}")
                    self.later()
                w.valueChanged.connect(ch)
                lb.setText(f"{self.p[key]:g}")
                row = QtWidgets.QHBoxLayout()
                row.addWidget(w, 1)
                row.addWidget(lb)
                form.addRow(label, row)
                self.sl[key] = w

            slider("strength", "Relief strength", 0, 10, 10, "How strongly the normal map tilts the surface")
            slider("fine", "Smoothing", 0, 8, 10, "Blur before: higher = softer relief, less noise and JPEG blocks")
            slider("light", "Ignore light / shade", 0, 200, 1, "Big bright and dark areas (light, shadows, stains)\n"
                   "are not taken as relief. Lower = only small details; 0 = off")
            slider("ao", "Occlusion", 0, 2, 20, "How dark the cracks and hollows get in the Occlusion map")
            slider("rough", "Roughness", 0, 1, 100, "The basic roughness: 0 = mirror, 1 = matte")
            slider("rough_var", "Roughness variation", 0, 2, 20, "How much darker parts get rougher")
            self.ck_inv = QtWidgets.QCheckBox("Invert – dark is high")
            self.ck_inv.setToolTip("For pictures where the raised parts are darker (dark stones in light mortar …)")
            self.ck_inv.setChecked(self.p["invert"])
            self.ck_inv.toggled.connect(lambda on: (self.p.__setitem__("invert", on), self.later()))
            form.addRow("", self.ck_inv)
            self.ck_isl = QtWidgets.QCheckBox("Respect the UV islands (no seams)")
            self.ck_isl.setToolTip("Each UV island is stretched out past its edges before filtering, so the filters\n"
                                   "do not see the neighbouring islands or the empty background")
            self.ck_isl.setChecked(self.p["islands"])
            self.ck_isl.toggled.connect(lambda on: (self.p.__setitem__("islands", on), self.load_source()))
            if self.model is not None:
                form.addRow("", self.ck_isl)
            self.cb_dx = QtWidgets.QComboBox()
            self.cb_dx.addItem("OpenGL (Blender, Unity, glTF)", False)
            self.cb_dx.addItem("DirectX (Unreal, 3ds Max)", True)
            self.cb_dx.setCurrentIndex(1 if self.p["dx"] else 0)
            self.cb_dx.currentIndexChanged.connect(lambda *_: (self.p.__setitem__("dx", bool(self.cb_dx.currentData())),
                                                               self.later()))
            form.addRow("Normal map", self.cb_dx)
            self.ck_live = QtWidgets.QCheckBox("Show on the model while changing")
            self.ck_live.setChecked(True)
            self.ck_live.toggled.connect(lambda on: self.apply_to_model() if on else self.take_off())
            if self.model is not None:
                form.addRow("", self.ck_live)
            b = QtWidgets.QPushButton("Defaults")
            b.clicked.connect(self.defaults)
            form.addRow("", b)
            left.addStretch(1)
            row = QtWidgets.QHBoxLayout()
            self.bt_save = QtWidgets.QPushButton("Save maps…")
            self.bt_save.setToolTip("PNG files next to the picture (or a folder you choose): _Normal_GL / _DX, "
                                    "_Height (16-bit),\n_AO, _Roughness. On a model they are also set as its maps "
                                    "(and go into exports).")
            self.bt_save.clicked.connect(self.save_maps)
            row.addWidget(self.bt_save)
            if self.model is not None:
                b = QtWidgets.QPushButton("Take off")
                b.setToolTip("Give the model back the maps it had before")
                b.clicked.connect(lambda: (self.ck_live.setChecked(False), self.take_off()))
                row.addWidget(b)
            b = QtWidgets.QPushButton("Close")
            b.clicked.connect(self.close)
            row.addWidget(b)
            left.addLayout(row)
            self.lb_status = QtWidgets.QLabel()
            self.lb_status.setWordWrap(True)
            self.lb_status.setMaximumWidth(330)
            self.lb_status.setStyleSheet("color:#999;")
            left.addWidget(self.lb_status)
            right = QtWidgets.QVBoxLayout()
            lay.addLayout(right, 1)
            tabs = QtWidgets.QHBoxLayout()
            self.grp = QtWidgets.QButtonGroup(self)
            for i, n in enumerate(["Picture"] + MAPS):
                bt = QtWidgets.QToolButton()
                bt.setText({"Bump / Height": "Height"}.get(n, n))
                bt.setCheckable(True)
                bt.setChecked(n == "Normal")
                self.grp.addButton(bt, i)
                tabs.addWidget(bt)
            tabs.addStretch(1)
            self.grp.idClicked.connect(lambda *_: self.show_preview())
            right.addLayout(tabs)
            self.lb_img = QtWidgets.QLabel()
            self.lb_img.setAlignment(QtCore.Qt.AlignCenter)
            self.lb_img.setMinimumSize(380, 380)
            self.lb_img.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Ignored)
            self.lb_img.setStyleSheet("background:#1b1b1b;")
            right.addWidget(self.lb_img, 1)
            hint = QtWidgets.QLabel("Guessed from the colour: dark is taken as low, bright as high. Best on flat, "
                                    "evenly lit surfaces; shadows in the picture become hollows.")
            hint.setWordWrap(True)
            hint.setStyleSheet("color:#999;")
            right.addWidget(hint)
            self.timer = QtCore.QTimer(self)
            self.timer.setSingleShot(True)
            self.timer.setInterval(250)
            self.timer.timeout.connect(self.run)
            self.load_source()

        # ---- source
        def load_source(self):
            import model3d
            self.mask = None
            self.mi = None
            if self.model is not None:
                self.mi = self.cb_mat.currentData()
                if self.mi is None:
                    self.src = None
                    self.lb_info.setText("This model has no colour texture (Base colour) – nothing to make the "
                                         "maps from. Set one in Model ▸ Textures… first.")
                    self._enable(False)
                    return
                mt = self.model.materials[self.mi]
                self.src = mt.maps.get("Base colour", mt.texture)
                srcp = model3d._TEXSRC(self.src)
                self.src_path = srcp
                note = ""
                if self.p["islands"]:
                    parts = [(m.uvs, m.indices) for m in self.model.meshes if m.material == self.mi]
                    self.mask = island_mask(parts, self.src.shape[1], self.src.shape[0])
                    note = (" UV islands: respected." if self.mask is not None else
                            " UV islands: none (the UVs repeat the texture – it is treated as tiling).")
                self.lb_info.setText(f"From the colour texture of <b>{mt.name or 'the material'}</b> "
                                     f"({self.src.shape[1]} × {self.src.shape[0]}).{note}")
            else:
                path = self.main._current_image_path()
                self.src_path = path
                self.src = model3d._load_image_file_raw(path) if path else None
                if self.src is None:
                    self.lb_info.setText("Open a picture (a colour texture) first.")
                    self._enable(False)
                    return
                self.lb_info.setText(f"From <b>{os.path.basename(path)}</b> ({self.src.shape[1]} × "
                                     f"{self.src.shape[0]}).")
            self._enable(True)
            self.run()

        def _enable(self, on):
            self.bt_save.setEnabled(on)
            for w in self.sl.values():
                w.setEnabled(on)

        def later(self):
            self.timer.start()

        def defaults(self):
            keep = self.p["islands"]
            self.p = dict(DEFAULTS)
            self.p["islands"] = keep
            for k_, w in self.sl.items():
                w.blockSignals(True)
                w.setValue(int(round(self.p[k_] * (w.maximum() / max({"strength": 10, "fine": 8, "light": 200,
                                                                       "ao": 2, "rough": 1, "rough_var": 2}[k_], 1)))))
                w.blockSignals(False)
            for w in (self.ck_inv, self.cb_dx):
                w.blockSignals(True)
            self.ck_inv.setChecked(False)
            self.cb_dx.setCurrentIndex(0)
            for w in (self.ck_inv, self.cb_dx):
                w.blockSignals(False)
            self.run()

        def run(self):
            if self.src is None:
                return
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
            try:
                import time
                t0 = time.time()
                self.maps = compute(self.src, self.p, self.mask)
                self.lb_status.setText(f"Made in {time.time() - t0:.2f} s.")
            except Exception as e:                              # noqa: BLE001
                self.maps = None
                self.lb_status.setText(f"Could not make the maps: {e}")
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
            for k_, v in self.p.items():
                self.main.settings.setValue("pbrgen_" + k_, v)
            self.show_preview()
            if self.model is not None and self.ck_live.isChecked():
                self.apply_to_model()

        def show_preview(self):
            i = self.grp.checkedId()
            img = self.src if i <= 0 or self.maps is None else self.maps[MAPS[i - 1]]
            if img is None:
                self.lb_img.clear()
                return
            a = np.ascontiguousarray(img[..., :4] if img.shape[2] == 4 else img)
            q = QtGui.QImage(a.data, a.shape[1], a.shape[0], a.strides[0], QtGui.QImage.Format_RGBA8888).copy()
            self.lb_img.setPixmap(QtGui.QPixmap.fromImage(q).scaled(self.lb_img.size(), QtCore.Qt.KeepAspectRatio,
                                                                    QtCore.Qt.SmoothTransformation))

        def resizeEvent(self, e):
            super().resizeEvent(e)
            self.show_preview()

        # ---- the model
        def _model_maps(self):
            m = dict(self.maps)
            if self.p["dx"]:                                 # the 3D view reads a map without a name as OpenGL
                n = m["Normal"].copy()
                n[..., 1] = 255 - n[..., 1]
                m["Normal"] = n
            return m

        def apply_to_model(self):
            if self.model is None or self.maps is None or self.mi is None or self.main.viewer.model is not self.model:
                return
            mt = self.model.materials[self.mi]
            if self.mi not in self.applied:
                self.applied[self.mi] = {n: mt.maps.get(n) for n in MAPS}
            mm = self._model_maps()
            had_all = all(mt.maps.get(n) is not None for n in MAPS)
            for n in MAPS:
                mt.maps[n] = mm[n]
                (getattr(self.model, "tex_adjust", None) or {}).pop((self.mi, n), None)
            if had_all and hasattr(self.main.viewer.r3d, "update_texture"):   # only the textures go to the GPU
                for n in MAPS:
                    self.main.viewer.r3d.update_texture(self.mi, n, mm[n])
                self.main.viewer.update()
            else:
                self.main.textures_changed()
            r = self.main.viewer.r3d
            if not getattr(self, "_pbr_set", False):        # the first time: the PBR look, to see the relief
                self._pbr_set = True
                b_ = getattr(self.main, "btn_pbr3d", None)
                if b_ is not None and not b_.isChecked() and not r.pbr_on():
                    b_.click()

        def take_off(self):
            if self.model is None or not self.applied or self.main.viewer.model is not self.model:
                self.applied = {}
                return
            for mi, old in self.applied.items():
                mt = self.model.materials[mi]
                for n, img in old.items():
                    if img is None:
                        mt.maps.pop(n, None)
                    else:
                        mt.maps[n] = img
            self.applied = {}
            self.main.textures_changed()

        def save_maps(self):
            import model3d
            if self.maps is None:
                return
            sp = self.src_path or (self.model.path if self.model is not None else "")
            folder = os.path.dirname(sp) if sp else ""
            stem = os.path.splitext(os.path.basename(sp))[0] if sp else "texture"
            for t in ("_BaseColor", "_basecolor", "_Albedo", "_albedo", "_Diffuse", "_diffuse", "_Color", "_color",
                      "_Base_Color"):
                if stem.endswith(t):
                    stem = stem[: -len(t)]
            if self.model is not None and not (self.src_path and os.path.isfile(self.src_path)):
                stem = os.path.splitext(os.path.basename(self.model.path))[0] + "_" + \
                    (self.model.materials[self.mi].name or "material")
            folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Save the maps into", folder or os.getcwd())
            if not folder:
                return
            try:
                paths = save(self.maps if not self.p["dx"] else self._model_maps() | {"_height": self.maps["_height"]},
                             folder, stem, self.p["dx"])
            except Exception as e:                              # noqa: BLE001
                QtWidgets.QMessageBox.warning(self, "Save maps", str(e))
                return
            if self.model is not None and self.mi is not None:
                mt = self.model.materials[self.mi]
                if self.mi not in self.applied:
                    self.applied[self.mi] = {n: mt.maps.get(n) for n in MAPS}
                mm = self._model_maps()
                for n, pth in paths.items():
                    img = mm[n]
                    mt.maps[n] = img
                    mt.found_by[n] = "made by Make PBR maps"
                    mt.missing.pop(n, None)
                    model3d.TEXTURE_SOURCES[id(img)] = (pth, img.shape)
                self.applied = {}                            # saved = kept (Take off does nothing now)
                self.model.edited = True
                self.main.textures_changed()
            self.lb_status.setText("Saved: " + ", ".join(os.path.basename(x) for x in paths.values()))

        def closeEvent(self, e):
            if self.applied:                                 # shown but not saved: keep them on the model?
                r = QtWidgets.QMessageBox.question(
                    self, "Make PBR maps", "Keep the new maps on the model?\n(They are not saved as files – "
                    "Save maps… does that; exports write them in any case.)",
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.Yes)
                if r == QtWidgets.QMessageBox.No:
                    self.take_off()
                else:
                    if self.model is not None:
                        self.model.edited = True
                    self.applied = {}
            super().closeEvent(e)

    return _Dlg


def PbrGenDialog(main):
    global _CLS
    try:
        _CLS
    except NameError:
        _CLS = _dialog_class()
    return _CLS(main)
