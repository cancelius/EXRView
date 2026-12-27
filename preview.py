"""Asset preview pictures of 3D models: a square thumbnail – transparent, one colour or a gradient –
from a 3/4 view from above or the current view, the object filling the frame. One model, or every
model in a folder; saved next to the model with the same name (Chair.fbx -> Chair.png)."""
import math
import os
import threading

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

import model3d

SIZES = [256, 512, 1024, 2048]
BACKGROUNDS = [("Transparent", "none"), ("One colour", "solid"), ("Gradient", "gradient")]
ANGLES = [("3/4 view from above – front right", "34"), ("3/4 view from above – front left", "34l"),
          ("Front, slightly from above", "front"), ("Current view", "current")]
CAMERA = {"34": (35, 25), "34l": (-35, 25), "front": (0, 10)}       # yaw, pitch in degrees


def _qimage_alpha_box(img):
    """(x0, y0, x1, y1) of the pixels that are not transparent, or None."""
    im = img.convertToFormat(QtGui.QImage.Format_RGBA8888_Premultiplied)
    w, h = im.width(), im.height()
    a = np.frombuffer(im.constBits(), np.uint8, im.sizeInBytes()).reshape(h, im.bytesPerLine())[:, :w * 4]
    a = a.reshape(h, w, 4)[:, :, 3]
    ys, xs = np.nonzero(a > 2)
    if xs.size == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def background(size, mode, c1, c2, height=None):
    h = height or size
    img = QtGui.QImage(size, h, QtGui.QImage.Format_ARGB32_Premultiplied)
    if mode == "none":
        img.fill(QtCore.Qt.transparent)
    elif mode == "solid":
        img.fill(QtGui.QColor(c1))
    else:
        img.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(img)
        g = QtGui.QLinearGradient(0, 0, 0, h)
        g.setColorAt(0.0, QtGui.QColor(c1))
        g.setColorAt(1.0, QtGui.QColor(c2))
        p.fillRect(img.rect(), g)
        p.end()
    return img


LOOKS = [("PBR – all maps, lit by the HDRI", "pbr"), ("Base colour, studio light", "base"),
         ("As in the viewport", "view")]


def apply_look(r, model, look, shadow):
    """Set the renderer for a picture: PBR (no HDRI behind – the picture has its own background, with or
    without the ground shadow), the base colour, or as in the viewport. Returns what restore_look needs."""
    import pbr
    keep = (r.use_textures, r.map_name, r.tex_chan, r.pbr.show_bg, r.pbr.ground)
    names = list(getattr(model, "map_names", []) or [])
    if look == "pbr":
        r.use_textures, r.map_name, r.tex_chan = True, pbr.PBR_KEY, -1
        r.pbr.show_bg = False
        if r.pbr.ground != bool(shadow):
            r.pbr.set_ground(bool(shadow))
    elif look == "base" and names:
        r.use_textures, r.tex_chan = True, -1
        r.map_name = "Base colour" if "Base colour" in names else names[0]
    return keep


def restore_look(r, keep):
    r.use_textures, r.map_name, r.tex_chan, r.pbr.show_bg = keep[:4]
    if r.pbr.ground != keep[4]:
        r.pbr.set_ground(keep[4])


def render(main, size, bg="none", c1="#3a3a3e", c2="#202024", angle="34", margin=0.06, fill=True,
           textured=True, look=None, shadow=False):
    """The open model as a size × size QImage."""
    v = main.viewer
    r = v.r3d
    if v.model is None:
        return None
    keep = (r.yaw, r.pitch, r.dist, np.array(r.target), r.radius, set(r.selected),
            getattr(r, "pivot_marks", []))
    keep_look = apply_look(r, v.model, look or ("base" if textured else "view"), shadow)
    try:
        r.selected = set()                       # no selection highlight in the picture
        r.pivot_marks = []
        if angle in CAMERA:
            r.fit()
            yaw, pitch = CAMERA[angle]
            r.yaw, r.pitch = math.radians(yaw), math.radians(pitch)
        ss = min(4096, size * 2)                 # rendered larger, then scaled down: smooth edges
        shot = v.render_model_image(ss, ss, transparent=True, grid=False, axes=False)
    finally:
        r.yaw, r.pitch, r.dist, r.target, r.radius, r.selected, r.pivot_marks = keep
        restore_look(r, keep_look)
        v.update()
    if shot is None:
        return None
    out = background(size, bg, c1, c2)
    box = _qimage_alpha_box(shot) if fill else (0, 0, shot.width(), shot.height())
    if box is None:
        return out
    x0, y0, x1, y1 = box
    crop = shot.copy(x0, y0, x1 - x0, y1 - y0)
    avail = size * (1.0 - 2.0 * margin) if fill else size
    s = avail / max(crop.width(), crop.height())
    tw, th = crop.width() * s, crop.height() * s
    p = QtGui.QPainter(out)
    p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.drawImage(QtCore.QRectF((size - tw) / 2, (size - th) / 2, tw, th), crop)
    p.end()
    return out


def preview_path(model_path):
    return os.path.splitext(model_path)[0] + ".png"


def _texture_files(model):
    """Files the model's textures were read from – never overwritten by a preview."""
    out = set()
    for m in getattr(model, "materials", []) or []:
        imgs = list((m.maps or {}).values()) + [getattr(m, "texture", None)]
        for img in imgs:
            src = model3d.texture_source(img)
            if src:
                out.add(os.path.normcase(os.path.abspath(src)))
    return out


def safe_target(model, path):
    """path, or Name_preview.png when path is one of the model's own textures."""
    if os.path.normcase(os.path.abspath(path)) in _texture_files(model):
        b, e = os.path.splitext(path)
        return b + "_preview" + e
    return path


class ColourButton(QtWidgets.QToolButton):
    changed = QtCore.Signal()

    def __init__(self, colour, title):
        super().__init__()
        self.title = title
        self.colour = colour
        self.clicked.connect(self._pick)
        self._paint()

    def _paint(self):
        pm = QtGui.QPixmap(28, 14)
        pm.fill(QtGui.QColor(self.colour))
        self.setIcon(QtGui.QIcon(pm))
        self.setIconSize(pm.size())
        self.setToolTip(f"{self.title}: {self.colour}")

    def _pick(self):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.colour), self, self.title)
        if c.isValid():
            self.colour = c.name()
            self._paint()
            self.changed.emit()


def look_controls(form, s, prefix):
    """The Look row (PBR / base colour / as in the viewport) and the Ground shadow box, from the settings."""
    cb = QtWidgets.QComboBox()
    for n, k in LOOKS:
        cb.addItem(n, k)
    cb.setToolTip("PBR: all texture maps, lit by the HDRI of PBR settings (not shown behind – the picture has its\n"
                  "own background). Base colour: the colour textures in the plain studio light.\n"
                  "As in the viewport: whatever the 3D view shows now.")
    cb.setCurrentIndex(max(0, cb.findData(s.value(prefix + "_look", "pbr"))))
    ck = QtWidgets.QCheckBox("Ground shadow")
    ck.setToolTip("PBR: a soft contact shadow under the model and no light from below – it stands on the ground")
    ck.setChecked(s.value(prefix + "_shadow", "true") in (True, "true"))
    row = QtWidgets.QHBoxLayout()
    row.addWidget(cb, 1)
    row.addWidget(ck)
    form.addRow("Look", row)

    def en(*_):
        ck.setEnabled(cb.currentData() == "pbr")
    cb.currentIndexChanged.connect(en)
    en()
    return cb, ck


class PreviewDialog(QtWidgets.QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        s = main.settings
        self.setWindowTitle("Asset preview")
        lay = QtWidgets.QHBoxLayout(self)
        form = QtWidgets.QFormLayout()
        left = QtWidgets.QVBoxLayout()
        left.addLayout(form)
        lay.addLayout(left)

        self.cb_size = QtWidgets.QComboBox()
        for n in SIZES:
            self.cb_size.addItem(f"{n} × {n}", n)
        self.cb_size.setCurrentIndex(max(0, self.cb_size.findData(int(s.value("pv_size", 512)))))
        form.addRow("Size", self.cb_size)

        self.cb_bg = QtWidgets.QComboBox()
        for n, k in BACKGROUNDS:
            self.cb_bg.addItem(n, k)
        self.cb_bg.setCurrentIndex(max(0, self.cb_bg.findData(s.value("pv_bg", "none"))))
        self.bt_c1 = ColourButton(s.value("pv_c1", "#3a3a3e"), "Background colour (top)")
        self.bt_c2 = ColourButton(s.value("pv_c2", "#1e1e22"), "Gradient bottom colour")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.cb_bg, 1)
        row.addWidget(self.bt_c1)
        row.addWidget(self.bt_c2)
        form.addRow("Background", row)

        self.cb_angle = QtWidgets.QComboBox()
        for n, k in ANGLES:
            self.cb_angle.addItem(n, k)
        self.cb_angle.setCurrentIndex(max(0, self.cb_angle.findData(s.value("pv_angle", "34"))))
        form.addRow("Angle", self.cb_angle)

        self.ck_fill = QtWidgets.QCheckBox("Object fills the frame")
        self.ck_fill.setToolTip("Crop to the object and centre it, leaving the margin around it.\n"
                                "Off: the view as framed (square)")
        self.ck_fill.setChecked(s.value("pv_fill", "true") in (True, "true"))
        self.sp_margin = QtWidgets.QSpinBox()
        self.sp_margin.setRange(0, 30)
        self.sp_margin.setSuffix(" %")
        self.sp_margin.setValue(int(s.value("pv_margin", 6)))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.ck_fill)
        row.addWidget(QtWidgets.QLabel("  Margin"))
        row.addWidget(self.sp_margin)
        row.addStretch(1)
        form.addRow("", row)

        self.cb_look, self.ck_shadow = look_controls(form, s, "pv")
        self.ck_tex = QtWidgets.QCheckBox("Model's base colour textures")
        self.ck_tex.setVisible(False)
        self.ck_tex.setToolTip("On: the model's own colour textures, whatever map is shown in the viewport.\n"
                               "Off: exactly as in the viewport (textures on / off, map, colour)")
        self.ck_tex.setChecked(s.value("pv_tex", "true") in (True, "true"))
        note = QtWidgets.QLabel("Uses the display mode (Shaded, Wire …) set in the 3D toolbar.\n"
                                "Grid, axes, selection and pivots are left out.")
        note.setStyleSheet("color:#999;")
        form.addRow("", note)

        box = QtWidgets.QGroupBox("Save to")
        bl = QtWidgets.QVBoxLayout(box)
        self.rb_next = QtWidgets.QRadioButton("Next to the model, same name  (Chair.fbx → Chair.png)")
        self.rb_pick = QtWidgets.QRadioButton("Choose the file…")
        (self.rb_pick if s.value("pv_where", "next") == "pick" else self.rb_next).setChecked(True)
        self.ck_over = QtWidgets.QCheckBox("Replace existing pictures")
        self.ck_over.setToolTip("Off: a model that already has a picture of that name is skipped (folder) or\n"
                                "asked about (one model). The model's own textures are never replaced –\n"
                                "the preview is then saved as Name_preview.png")
        self.ck_over.setChecked(s.value("pv_over", "false") in (True, "true"))
        bl.addWidget(self.rb_next)
        bl.addWidget(self.rb_pick)
        bl.addWidget(self.ck_over)
        left.addWidget(box)

        bb = QtWidgets.QHBoxLayout()
        self.bt_save = QtWidgets.QPushButton("Save preview")
        self.bt_save.setToolTip("Save the preview of the open model")
        self.bt_save.setDefault(True)
        self.bt_save.clicked.connect(self.save_one)
        self.bt_batch = QtWidgets.QPushButton("Folder…")
        self.bt_batch.setToolTip("Make a preview for every model in a folder (and its subfolders),\n"
                                 "saved next to each model with the same name")
        self.bt_batch.clicked.connect(self.run_batch)
        self.ck_sub = QtWidgets.QCheckBox("with subfolders")
        self.ck_sub.setChecked(s.value("pv_sub", "true") in (True, "true"))
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        bb.addWidget(self.bt_save)
        bb.addWidget(self.bt_batch)
        bb.addWidget(self.ck_sub)
        bb.addStretch(1)
        bb.addWidget(close)
        left.addLayout(bb)
        self.lb_status = QtWidgets.QLabel()
        self.lb_status.setStyleSheet("color:#999;")
        self.lb_status.setWordWrap(True)
        left.addWidget(self.lb_status)
        left.addStretch(1)

        self.lb_prev = QtWidgets.QLabel()
        self.lb_prev.setFixedSize(300, 300)
        self.lb_prev.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(self.lb_prev, 0, QtCore.Qt.AlignTop)

        for w in (self.cb_size, self.cb_bg, self.cb_angle):
            w.currentIndexChanged.connect(self._changed)
        self.ck_fill.toggled.connect(self._changed)
        self.ck_tex.toggled.connect(self._changed)
        self.cb_look.currentIndexChanged.connect(self._changed)
        self.ck_shadow.toggled.connect(self._changed)
        self.sp_margin.valueChanged.connect(self._changed)
        self.bt_c1.changed.connect(self._changed)
        self.bt_c2.changed.connect(self._changed)
        self._timer = QtCore.QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self._update_preview)
        self._changed()

    # ---- options
    def opts(self):
        return dict(bg=self.cb_bg.currentData(), c1=self.bt_c1.colour, c2=self.bt_c2.colour,
                    angle=self.cb_angle.currentData(), margin=self.sp_margin.value() / 100.0,
                    fill=self.ck_fill.isChecked(), textured=self.ck_tex.isChecked(),
                    look=self.cb_look.currentData(), shadow=self.ck_shadow.isChecked())

    def _remember(self):
        s = self.main.settings
        s.setValue("pv_size", self.cb_size.currentData())
        s.setValue("pv_bg", self.cb_bg.currentData())
        s.setValue("pv_c1", self.bt_c1.colour)
        s.setValue("pv_c2", self.bt_c2.colour)
        s.setValue("pv_angle", self.cb_angle.currentData())
        s.setValue("pv_fill", self.ck_fill.isChecked())
        s.setValue("pv_margin", self.sp_margin.value())
        s.setValue("pv_where", "pick" if self.rb_pick.isChecked() else "next")
        s.setValue("pv_over", self.ck_over.isChecked())
        s.setValue("pv_sub", self.ck_sub.isChecked())
        s.setValue("pv_tex", self.ck_tex.isChecked())
        s.setValue("pv_look", self.cb_look.currentData())
        s.setValue("pv_shadow", self.ck_shadow.isChecked())

    def _changed(self, *_):
        bg = self.cb_bg.currentData()
        self.bt_c1.setVisible(bg != "none")
        self.bt_c2.setVisible(bg == "gradient")
        self.sp_margin.setEnabled(self.ck_fill.isChecked())
        self._remember()
        self._timer.start()

    def _update_preview(self):
        if self.main.viewer.model is None:
            self.lb_prev.setText("No model open")
            return
        img = render(self.main, 300, **self.opts())
        if img is None:
            return
        shown = QtGui.QImage(img.size(), QtGui.QImage.Format_ARGB32_Premultiplied)
        shown.fill(QtGui.QColor(60, 60, 64))
        p = QtGui.QPainter(shown)
        if self.cb_bg.currentData() == "none":                # checkerboard behind a transparent preview
            for y in range(0, 300, 12):
                for x in range(0, 300, 12):
                    if (x // 12 + y // 12) % 2:
                        p.fillRect(x, y, 12, 12, QtGui.QColor(80, 80, 85))
        p.drawImage(0, 0, img)
        p.end()
        self.lb_prev.setPixmap(QtGui.QPixmap.fromImage(shown))

    # ---- saving
    def save_one(self):
        m = self.main.viewer.model
        if m is None:
            return
        self._remember()
        if self.rb_pick.isChecked():
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save asset preview", preview_path(m.path),
                                                            "PNG (*.png)")
            if not path:
                return
            if not path.lower().endswith(".png"):
                path += ".png"
        else:
            path = preview_path(m.path)
            if os.path.exists(path) and not self.ck_over.isChecked() and \
                    os.path.normcase(os.path.abspath(path)) not in _texture_files(m):
                b = QtWidgets.QMessageBox.question(self, "Asset preview",
                                                   f"{os.path.basename(path)} already exists. Replace it?")
                if b != QtWidgets.QMessageBox.Yes:
                    return
        path = safe_target(m, path)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            img = render(self.main, self.cb_size.currentData(), **self.opts())
            ok = img is not None and img.save(path, "PNG")
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.lb_status.setText(f"Saved {path}" if ok else f"Could not save {path}")

    def run_batch(self):
        self._remember()
        start = os.path.dirname(self.main.viewer.model.path) if self.main.viewer.model is not None else ""
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Make previews for the models in", start)
        if not folder:
            return
        files = []
        if self.ck_sub.isChecked():
            for root, _dirs, names in os.walk(folder):
                files += [os.path.join(root, n) for n in names if model3d.is_model(n)]
        else:
            files = [os.path.join(folder, n) for n in os.listdir(folder)
                     if model3d.is_model(n) and os.path.isfile(os.path.join(folder, n))]
        files.sort()
        if not files:
            QtWidgets.QMessageBox.information(self, "Asset preview", "No 3D models in this folder.")
            return
        over = self.ck_over.isChecked()
        todo = [f for f in files if over or not os.path.exists(preview_path(f))]
        skipped = len(files) - len(todo)
        if not todo:
            QtWidgets.QMessageBox.information(self, "Asset preview", f"All {len(files)} models already have a "
                                              "preview. Tick “Replace existing pictures” to make them again.")
            return
        back = self.main.viewer.model.path if self.main.viewer.model is not None else None
        prog = QtWidgets.QProgressDialog("Making previews…", "Stop", 0, len(todo), self)
        prog.setWindowTitle("Asset preview")
        prog.setWindowModality(QtCore.Qt.WindowModal)
        prog.setMinimumDuration(0)
        made, failed = 0, []
        size, opts = self.cb_size.currentData(), self.opts()
        for k, f in enumerate(todo):
            if prog.wasCanceled():
                break
            prog.setLabelText(f"{k + 1} / {len(todo)}   {os.path.relpath(f, folder)}")
            prog.setValue(k)
            res = {}

            def work(f=f, res=res):
                try:
                    res["m"] = model3d.load_model(f)
                except Exception as ex:          # noqa: BLE001
                    res["e"] = str(ex) or type(ex).__name__
            th = threading.Thread(target=work, daemon=True)
            th.start()
            while th.is_alive():
                QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 50)
                th.join(0.02)
            if "m" not in res:
                failed.append(os.path.basename(f))
                continue
            try:
                self.main.show_model_now(res["m"])
                QtWidgets.QApplication.processEvents()
                img = render(self.main, size, **opts)
                out = safe_target(res["m"], preview_path(f))
                if img is not None and img.save(out, "PNG"):
                    made += 1
                else:
                    failed.append(os.path.basename(f))
            except Exception:                    # noqa: BLE001
                failed.append(os.path.basename(f))
        prog.setValue(len(todo))
        prog.close()
        if back and os.path.isfile(back):
            self.main.open_path(back)            # the model you had open comes back
        msg = f"Made {made} preview(s)"
        if skipped:
            msg += f", skipped {skipped} that already had one"
        if failed:
            msg += f"; could not make {len(failed)}: " + ", ".join(failed[:8]) + (" …" if len(failed) > 8 else "")
        self.lb_status.setText(msg + ".")


def show(main):
    if main.viewer.model is None:
        QtWidgets.QMessageBox.information(main, "Asset preview", "Open a 3D model first.")
        return
    dlg = getattr(main, "_preview_dlg", None)
    if dlg is not None:
        dlg.close()
    main._preview_dlg = PreviewDialog(main)
    main._preview_dlg.show()
