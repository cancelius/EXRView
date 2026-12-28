"""Asset preview pictures of 3D models: a square thumbnail – transparent, one colour or a gradient –
from a 3/4 view from above or the current view, the object filling the frame. One model, or every
model in a folder; saved next to the model with the same name (Chair.fbx -> Chair.png)."""
import math
import os
import re
import threading

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

import model3d

SIZES = [256, 512, 1024, 2048]
BACKGROUNDS = [("Transparent", "none"), ("One colour", "solid"), ("Gradient", "gradient")]
HDRI_BG = ("HDRI (with the PBR look)", "hdri")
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


def apply_look(r, model, look, shadow, hdri=False):
    """Set the renderer for a picture: PBR (no HDRI behind – the picture has its own background, with or
    without the ground shadow), the base colour, or as in the viewport. Returns what restore_look needs."""
    import pbr
    keep = (r.use_textures, r.map_name, r.tex_chan, r.pbr.show_bg, r.pbr.ground, getattr(r, "pbr_base_map", None))
    r.pbr_base_map = None                             # pictures: the model's own maps, not the UV checker
    names = list(getattr(model, "map_names", []) or [])
    if look == "pbr":
        r.use_textures, r.map_name, r.tex_chan = True, pbr.PBR_KEY, -1
        r.pbr.show_bg = bool(hdri)                   # the HDRI behind only when the background asks for it
        if r.pbr.ground != bool(shadow):
            r.pbr.set_ground(bool(shadow))
    elif look == "base":                             # never PBR, never the HDRI – even if the viewport has them
        r.pbr.show_bg = False
        if names:
            r.use_textures, r.tex_chan = True, -1
            r.map_name = "Base colour" if "Base colour" in names else names[0]
        else:
            r.use_textures = False
            if r.map_name == pbr.PBR_KEY:
                r.map_name = ""
    return keep


def restore_look(r, keep):
    r.use_textures, r.map_name, r.tex_chan, r.pbr.show_bg = keep[:4]
    if r.pbr.ground != keep[4]:
        r.pbr.set_ground(keep[4])
    if len(keep) > 5:
        r.pbr_base_map = keep[5]


def render(main, size, bg="none", c1="#3a3a3e", c2="#202024", angle="34", margin=0.06, fill=True,
           textured=True, look=None, shadow=False, turn=0.0, tilt=0.0, pose=None):
    """The open model as a size × size QImage. pose (animated models): 'shown', 'rest', 'in', 'out',
    or a time in seconds (a marker)."""
    v = main.viewer
    r = v.r3d
    if v.model is None:
        return None
    ab = getattr(main, "anim_bar", None)
    if pose not in (None, "shown") and ab is not None and ab.sk is not None:
        kp = ab.push_pose("time", pose) if isinstance(pose, (int, float)) else ab.push_pose(pose)
        try:
            return render(main, size, bg, c1, c2, angle, margin, fill, textured, look, shadow, turn, tilt, None)
        finally:
            ab.pop_pose(kp)
    keep = (r.yaw, r.pitch, r.dist, np.array(r.target), r.radius, set(r.selected),
            getattr(r, "pivot_marks", []))
    look = look or ("base" if textured else "view")
    hdri = bg == "hdri" and look == "pbr"
    if bg == "hdri" and not hdri:
        bg = "none"                              # the HDRI needs the PBR look
    keep_look = apply_look(r, v.model, look, shadow)
    try:
        r.selected = set()                       # no selection highlight in the picture
        r.pivot_marks = []
        if angle in CAMERA:
            r.fit()
            yaw, pitch = CAMERA[angle]
            r.yaw = math.radians(yaw + turn)              # Turn / Tilt: e.g. a character facing another way
            r.pitch = math.radians(max(-80.0, min(80.0, pitch + tilt)))
        ss = min(4096, size * 2)                 # rendered larger, then scaled down: smooth edges
        shot = v.render_model_image(ss, ss, transparent=True, grid=False, axes=False)
        scene = None
        if hdri:                                 # the same view again with the HDRI behind
            r.pbr.show_bg = True
            scene = v.render_model_image(ss, ss, transparent=True, grid=False, axes=False)
    finally:
        r.yaw, r.pitch, r.dist, r.target, r.radius, r.selected, r.pivot_marks = keep
        restore_look(r, keep_look)
        v.update()
    if shot is None:
        return None
    if scene is not None:                        # HDRI: a square crop of the full picture around the model
        box = _qimage_alpha_box(shot) if fill else None
        W = scene.width()
        if box is None:
            x0 = y0 = 0
            side = W
        else:
            bx0, by0, bx1, by1 = box
            side = int(min(W, max(bx1 - bx0, by1 - by0) / max(0.05, 1.0 - 2.0 * margin)))
            cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
            x0 = int(min(max(0, cx - side / 2), W - side))
            y0 = int(min(max(0, cy - side / 2), scene.height() - side))
        crop = scene.copy(x0, y0, side, side)
        return crop.scaled(size, size, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation).convertToFormat(
            QtGui.QImage.Format_ARGB32_Premultiplied)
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
        for n, k in BACKGROUNDS + [HDRI_BG]:
            self.cb_bg.addItem(n, k)
        self.cb_bg.setItemData(len(BACKGROUNDS), "The PBR light (HDRI) behind the model – with the PBR look",
                               QtCore.Qt.ToolTipRole)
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
        self.sp_turn = QtWidgets.QSpinBox()
        self.sp_turn.setRange(-180, 180)
        self.sp_turn.setSingleStep(15)
        self.sp_turn.setWrapping(True)
        self.sp_turn.setSuffix("°")
        self.sp_turn.setValue(int(s.value("pv_turn", 0)))
        self.sp_turn.setToolTip("Turn the camera around the model (e.g. to see a character from the front).\n"
                                "Or drag in the preview picture: left / right turns, up / down tilts")
        self.sp_tilt = QtWidgets.QSpinBox()
        self.sp_tilt.setRange(-60, 60)
        self.sp_tilt.setSingleStep(5)
        self.sp_tilt.setSuffix("°")
        self.sp_tilt.setValue(int(s.value("pv_tilt", 0)))
        self.sp_tilt.setToolTip("Look more from above (+) or from below (−)")
        bt0 = QtWidgets.QToolButton()
        bt0.setText("0")
        bt0.setToolTip("Turn and tilt back to 0")
        bt0.clicked.connect(lambda: (self.sp_turn.setValue(0), self.sp_tilt.setValue(0)))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Turn"))
        row.addWidget(self.sp_turn)
        row.addWidget(QtWidgets.QLabel("  Tilt"))
        row.addWidget(self.sp_tilt)
        row.addWidget(bt0)
        row.addStretch(1)
        form.addRow("", row)
        self._turn_widgets = (self.sp_turn, self.sp_tilt, bt0)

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
        self.cb_pose = QtWidgets.QComboBox()
        for n, k in (("As shown now", "shown"), ("Rest pose (T-pose)", "rest"), ("In", "in"), ("Out", "out"),
                     ("Each marker – one picture each (Name_marker.png)", "markers")):
            self.cb_pose.addItem(n, k)
        self.cb_pose.setCurrentIndex(max(0, self.cb_pose.findData(s.value("pv_pose", "shown"))))
        self.cb_pose.setToolTip("Animated models: the pose in the picture")
        self.lb_pose = QtWidgets.QLabel("Pose")
        form.addRow(self.lb_pose, self.cb_pose)
        animated = getattr(main.viewer.model, "skeleton", None) is not None
        self.cb_pose.setVisible(animated)
        self.lb_pose.setVisible(animated)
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
        self.lb_prev.setToolTip("Drag: left / right turns the camera, up / down tilts it")
        self.lb_prev.setCursor(QtCore.Qt.OpenHandCursor)
        self.lb_prev.installEventFilter(self)
        self._drag = None
        lay.addWidget(self.lb_prev, 0, QtCore.Qt.AlignTop)

        for w in (self.cb_size, self.cb_bg, self.cb_angle):
            w.currentIndexChanged.connect(self._changed)
        self.ck_fill.toggled.connect(self._changed)
        self.ck_tex.toggled.connect(self._changed)
        self.cb_look.currentIndexChanged.connect(self._changed)
        self.ck_shadow.toggled.connect(self._changed)
        self.sp_margin.valueChanged.connect(self._changed)
        self.sp_turn.valueChanged.connect(self._changed)
        self.cb_pose.currentIndexChanged.connect(self._changed)
        self.sp_tilt.valueChanged.connect(self._changed)
        self.cb_angle.currentIndexChanged.connect(self._sync_turn)
        self._sync_turn()
        self.cb_look.currentIndexChanged.connect(self._sync_hdri)
        self._sync_hdri()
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
                    look=self.cb_look.currentData(), shadow=self.ck_shadow.isChecked(),
                    turn=float(self.sp_turn.value()), tilt=float(self.sp_tilt.value()), pose=self._pose_one())

    def _pose_one(self):
        """The pose for the preview picture (with Each marker: the first marker)."""
        if not self.cb_pose.isVisible() and getattr(self.main.viewer.model, "skeleton", None) is None:
            return None
        k = self.cb_pose.currentData()
        if k == "markers":
            mt = self.main.anim_bar.marker_times()
            return mt[0][0] if mt else "shown"
        return k

    def _sync_hdri(self, *_):
        """The HDRI background only with the PBR look."""
        it = self.cb_bg.model().item(len(BACKGROUNDS))
        pbr_look = self.cb_look.currentData() == "pbr"
        if it is not None:
            it.setEnabled(pbr_look)
        if not pbr_look and self.cb_bg.currentData() == "hdri":
            self.cb_bg.setCurrentIndex(0)

    def _sync_turn(self, *_):
        on = self.cb_angle.currentData() != "current"     # Current view: the viewport's own angle
        for w in self._turn_widgets:
            w.setEnabled(on)

    def eventFilter(self, obj, ev):
        """Drag in the preview picture: turn (left / right) and tilt (up / down)."""
        if obj is self.lb_prev and self.cb_angle.currentData() != "current":
            et = ev.type()
            if et == QtCore.QEvent.MouseButtonPress and ev.button() == QtCore.Qt.LeftButton:
                self._drag = (ev.position(), self.sp_turn.value(), self.sp_tilt.value())
                self.lb_prev.setCursor(QtCore.Qt.ClosedHandCursor)
                return True
            if et == QtCore.QEvent.MouseMove and self._drag is not None:
                p0, t0, k0 = self._drag
                d = ev.position() - p0
                turn = int(round(t0 - d.x() * 0.6))
                turn = (turn + 180) % 360 - 180
                self.sp_turn.setValue(turn)
                self.sp_tilt.setValue(int(round(max(-60, min(60, k0 + d.y() * 0.4)))))
                return True
            if et == QtCore.QEvent.MouseButtonRelease and self._drag is not None:
                self._drag = None
                self.lb_prev.setCursor(QtCore.Qt.OpenHandCursor)
                return True
        return super().eventFilter(obj, ev)

    def _remember(self):
        s = self.main.settings
        s.setValue("pv_size", self.cb_size.currentData())
        s.setValue("pv_bg", self.cb_bg.currentData())
        s.setValue("pv_c1", self.bt_c1.colour)
        s.setValue("pv_c2", self.bt_c2.colour)
        s.setValue("pv_angle", self.cb_angle.currentData())
        s.setValue("pv_fill", self.ck_fill.isChecked())
        s.setValue("pv_margin", self.sp_margin.value())
        s.setValue("pv_turn", self.sp_turn.value())
        s.setValue("pv_pose", self.cb_pose.currentData())
        s.setValue("pv_tilt", self.sp_tilt.value())
        s.setValue("pv_where", "pick" if self.rb_pick.isChecked() else "next")
        s.setValue("pv_over", self.ck_over.isChecked())
        s.setValue("pv_sub", self.ck_sub.isChecked())
        s.setValue("pv_tex", self.ck_tex.isChecked())
        s.setValue("pv_look", self.cb_look.currentData())
        s.setValue("pv_shadow", self.ck_shadow.isChecked())

    def _changed(self, *_):
        bg = self.cb_bg.currentData()
        self.bt_c1.setVisible(bg in ("solid", "gradient"))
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
        jobs = [(path, self._pose_one())]
        if getattr(m, "skeleton", None) is not None and self.cb_pose.currentData() == "markers":
            mt = self.main.anim_bar.marker_times()
            if not mt:
                self.lb_status.setText("This take has no markers – Ctrl+M on the animation timeline adds one")
                return
            base = os.path.splitext(path)[0]
            jobs = []
            for sec, frame, name in mt:
                tag = re.sub(r"[^\w\- ]+", "", name).strip().replace(" ", "_") if name else ""
                jobs.append((safe_target(m, f"{base}_{tag or f'f{frame:04d}'}.png"), sec))
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        done = []
        try:
            for pth, pose in jobs:
                o = dict(self.opts(), pose=pose)
                img = render(self.main, self.cb_size.currentData(), **o)
                if img is not None and img.save(pth, "PNG"):
                    done.append(pth)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.lb_status.setText((f"Saved {done[0]}" if len(done) == 1 else f"Saved {len(done)} pictures: "
                                + ", ".join(os.path.basename(x) for x in done)) if done else f"Could not save {path}")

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
        size, opts = self.cb_size.currentData(), dict(self.opts(), pose=None)   # other models: as opened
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
