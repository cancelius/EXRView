"""Record the 3D view: the animation of an animated model, frame by frame, as seen in the viewport (its camera,
display mode, PBR / HDRI, ground shadow; optionally grid, axes, bones and a burn-in of time / frame / speed / fps)
-> a PNG or JPEG sequence, or a video (MP4 H.264 / H.265, MOV ProRes 422 HQ)."""
import os
import subprocess

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

FORMATS = [("PNG sequence", "png"), ("JPEG sequence", "jpg"), ("MP4 – H.264", "h264"),
           ("MP4 – H.265 (HEVC)", "hevc"), ("MOV – ProRes 422 HQ", "prores")]
EXT = {"h264": ".mp4", "hevc": ".mp4", "prores": ".mov"}
SIZES = [("Viewport size", None), ("1280 × 720 (HD)", (1280, 720)), ("1920 × 1080 (Full HD)", (1920, 1080)),
         ("3840 × 2160 (4K)", (3840, 2160)), ("1080 × 1920 (vertical)", (1080, 1920)),
         ("1024 × 1024", (1024, 1024))]


def _rgb(img):
    im = img.convertToFormat(QtGui.QImage.Format_RGB888)
    w, h = im.width(), im.height()
    a = np.frombuffer(im.constBits(), np.uint8, im.sizeInBytes()).reshape(h, im.bytesPerLine())[:, :w * 3]
    return a.reshape(h, w, 3).copy()


class RecordDialog(QtWidgets.QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        s = main.settings
        self.setWindowTitle("Record the 3D view")
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        ab = main.anim_bar
        self.cb_size = QtWidgets.QComboBox()
        v = main.viewer
        dpr = v.devicePixelRatioF()
        for n, wh in SIZES:
            if wh is None:
                n = f"Viewport size ({int(v.width() * dpr)} × {int(v.height() * dpr)})"
            self.cb_size.addItem(n, wh)
        self.cb_size.setCurrentIndex(int(s.value("rec_size", 2)))
        form.addRow("Size", self.cb_size)
        self.cb_range = QtWidgets.QComboBox()
        rg = ab.range_idx() if ab.sk is not None else None
        self.cb_range.addItem(f"In – Out  (frames {rg[0] + 1} – {rg[1] + 1})" if rg else "In – Out  (not set)", "inout")
        self.cb_range.addItem("The whole take", "all")
        self.cb_range.addItem("From the time shown to the end (or Out)", "from")
        if rg is None:
            self.cb_range.model().item(0).setEnabled(False)
        want = s.value("rec_range", "inout") if rg else ("all" if s.value("rec_range", "all") == "inout"
                                                         else s.value("rec_range", "all"))
        self.cb_range.setCurrentIndex(max(0, self.cb_range.findData(want)))
        form.addRow("Animation", self.cb_range)
        self.cb_fps = QtWidgets.QComboBox()
        for f in (24, 25, 30, 50, 60):
            self.cb_fps.addItem(f"{f} fps", float(f))
        f0 = ab.fps()[0] if ab.sk is not None else 30.0
        k = self.cb_fps.findData(float(round(f0)))
        self.cb_fps.setCurrentIndex(k if k >= 0 else 2)
        self.cb_fps.setToolTip("Frames per second of the recording. The animation plays as on the bar\n"
                               "(its speed and frame rate settings included)")
        form.addRow("Frame rate", self.cb_fps)
        self.cb_fmt = QtWidgets.QComboBox()
        for n, k_ in FORMATS:
            self.cb_fmt.addItem(n, k_)
        self.cb_fmt.setCurrentIndex(max(0, self.cb_fmt.findData(s.value("rec_fmt", "h264"))))
        self.cb_fmt.currentIndexChanged.connect(self._update)
        form.addRow("Format", self.cb_fmt)
        inc = QtWidgets.QGridLayout()
        r3 = v.r3d
        self.ck_grid = QtWidgets.QCheckBox("Grid")
        self.ck_grid.setChecked(r3.show_grid)
        self.ck_axes = QtWidgets.QCheckBox("Axes and labels")
        self.ck_axes.setChecked(r3.show_axes)
        self.ck_bones = QtWidgets.QCheckBox("Bones")
        self.ck_bones.setChecked(ab.ck_bones.isChecked())
        cwh = v.crop_pixels() if getattr(v, "crop", None) else None
        self.ck_crop = QtWidgets.QCheckBox(f"Only the view crop ({cwh[0]} × {cwh[1]} at 1×) – the size above "
                                           "sets its height" if cwh else "")
        self.ck_crop.setChecked(bool(cwh) and not getattr(main.viewer, "crop_hidden", False))
        self.ck_crop.setVisible(bool(cwh))
        self.ck_burn = QtWidgets.QCheckBox("Burn-in: time, frame, speed, fps, stepped")
        self.ck_burn.setToolTip("The big read-out (as Info on the animation bar) written into every frame")
        self.ck_burn.setChecked(s.value("rec_burn", "true") in (True, "true"))
        self.ck_alpha = QtWidgets.QCheckBox("Transparent background (PNG)")
        self.ck_alpha.setChecked(s.value("rec_alpha", "false") in (True, "true"))
        self.ck_snd = QtWidgets.QCheckBox("Sound (♪ on the animation bar)")
        self.ck_snd.setChecked(s.value("rec_snd", "true") in (True, "true"))
        self.ck_snd.toggled.connect(self._update)
        self.ck_pic = QtWidgets.QCheckBox("Background picture")
        self.ck_pic.setToolTip("Your own picture behind the model (View ▸ Background picture)")
        self.ck_pic.setChecked(s.value("rec_bgpic", "true") in (True, "true"))
        boxes = [self.ck_grid, self.ck_axes, self.ck_bones, self.ck_burn, self.ck_alpha, self.ck_snd]
        if v.r3d.bg_pic is not None:
            boxes.append(self.ck_pic)
        for i, w in enumerate(boxes):
            inc.addWidget(w, i // 2, i % 2)
        form.addRow("Include", inc)
        if cwh:
            form.addRow("Crop", self.ck_crop)
        row = QtWidgets.QHBoxLayout()
        self.ed_path = QtWidgets.QLineEdit()
        b = QtWidgets.QPushButton("Browse…")
        b.clicked.connect(self._browse)
        row.addWidget(self.ed_path, 1)
        row.addWidget(b)
        form.addRow("Save to", row)
        lay.addLayout(form)
        self.lbl = QtWidgets.QLabel()
        self.lbl.setWordWrap(True)
        self.lbl.setStyleSheet("color:#aaa;")
        lay.addWidget(self.lbl)
        bb = QtWidgets.QDialogButtonBox()
        self.bt_go = bb.addButton("Record", QtWidgets.QDialogButtonBox.AcceptRole)
        bb.addButton(QtWidgets.QDialogButtonBox.Close).clicked.connect(self.close)
        bb.accepted.connect(self.record)
        lay.addWidget(bb)
        m = v.model
        self._folder = s.value("rec_dir", "") or (os.path.dirname(m.path) if m is not None else "")
        self._stem = os.path.splitext(os.path.basename(m.path))[0] + "_view" if m is not None else "view"
        for w in (self.cb_range, self.cb_fps, self.cb_size):
            w.currentIndexChanged.connect(self._update)
        self.resize(560, 10)
        self._update()

    # ---- options
    def _fmt(self):
        return self.cb_fmt.currentData()

    def _frames(self):
        ab = self.main.anim_bar
        a = ab.anim() if ab.sk is not None and not ab.bt_rest.isChecked() else None
        self._still = False
        if a is None:
            cb = getattr(self.main, "cam_bar", None)
            if cb is not None and cb.cam.keys and not cb.animated():     # a still model: the camera animation
                self._still = True
                secs = (max(2, int(cb.cam.length)) - 1) / max(1e-6, cb.cam.fps)
                return int(secs * float(self.cb_fps.currentData()) + 1e-6) + 1, 0.0, 1.0
            return 0, 0.0, 0.0
        lo, hi = ab.play_bounds()
        mode = self.cb_range.currentData()
        if mode == "inout" and ab.range_idx() is None:
            mode = "all"
        t0, t1 = {"inout": (lo, hi), "all": (0.0, a.duration), "from": (ab.t, hi if ab.t < hi else a.duration)}[mode]
        self._t1 = t1
        fps, k = ab.fps()
        rate = float(ab.cb_speed.currentData() or 1.0) * k            # animation seconds per real second
        real = max(0.0, (t1 - t0)) / max(rate, 1e-6)
        n = int(real * float(self.cb_fps.currentData()) + 1e-6) + 1
        return n, t0, rate

    def _sound(self, t0, rate):
        """(file, start in the file) for the MP4 / MOV, or None: the animation's sound at × 1 only."""
        ab = self.main.anim_bar
        s = getattr(ab, "snd", None)
        if s is None or not self.ck_snd.isChecked() or self._fmt() == "png" or not os.path.exists(s.path):
            return None
        if abs(rate - 1.0) > 1e-3:
            return None                                  # slowed / sped up: the sound would not match
        return (s.path, t0 - ab.snd_offset)

    def _size(self):
        wh = self.cb_size.currentData()
        if wh is None:
            v = self.main.viewer
            d = v.devicePixelRatioF()
            return int(v.width() * d) // 2 * 2, int(v.height() * d) // 2 * 2
        return wh

    def _update(self, *_):
        f = self._fmt()
        seq = f in ("png", "jpg")
        p = self.ed_path.text().strip()
        base = os.path.splitext(p)[0] if p else os.path.join(self._folder, self._stem)
        if seq and os.path.splitext(p)[1]:
            base = os.path.splitext(p)[0]
        self.ed_path.setText(base if seq else base + EXT[f])
        self.ck_alpha.setEnabled(f == "png")
        n, t0, rate = self._frames()
        w, h = self._size()
        notes = []
        if n == 0:
            notes.append("<b>Nothing moves yet:</b> record an animated model (not in the Rest pose), or give a "
                         "still model a camera animation (View ▸ Camera animation, Ctrl+K). Turntable also works.")
        else:
            notes.append(f"{n} frames at {w} × {h}, {self.cb_fps.currentData():g} fps "
                         f"= {(n - 1) / self.cb_fps.currentData():.2f} s")
            if abs(rate - 1.0) > 1e-3:
                notes.append(f"⚠ the animation plays at × {rate:.2f} (speed / frame rate on the bar)")
            s = getattr(self.main.anim_bar, "snd", None)
            self.ck_snd.setEnabled(s is not None and f != "png" and f != "jpg")
            if s is not None and self.ck_snd.isChecked() and not seq:
                notes.append(f"sound: {s.name}" if abs(rate - 1.0) <= 1e-3 else
                             "⚠ no sound: it is written only at × 1 and the file's frame rate")
        notes.append("the camera as in the viewport (with Follow, it goes along with the character)")
        notes.append("a folder of numbered pictures: Name_0001.png …" if seq else "written with ffmpeg")
        self.lbl.setText("• " + "<br>• ".join(notes))
        self.bt_go.setEnabled(n > 0)

    def _browse(self):
        f = self._fmt()
        if f in ("png", "jpg"):
            d = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder for the pictures", self._folder)
            if d:
                self.ed_path.setText(os.path.join(d, self._stem))
        else:
            p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save the video", self.ed_path.text(),
                                                         f"Video (*{EXT[f]})")
            if p:
                self.ed_path.setText(p)

    # ---- recording
    def record(self):
        main, s = self.main, self.main.settings
        v, ab = main.viewer, main.anim_bar
        n, t0, rate = self._frames()
        if n <= 0:
            return
        f = self._fmt()
        W, H = self._size()
        Wr, Hr = W, H                                     # the size rendered (bigger when only the crop is kept)
        crop = v.crop if (getattr(v, "crop", None) and self.ck_crop.isChecked()) else None
        if crop:
            cw, ch = v.crop_pixels()
            if self.cb_size.currentData() is None:        # viewport size: the crop as it is on screen
                H = max(2, ch // 2 * 2)
            W = max(2, int(round(H * cw / max(1, ch))) // 2 * 2)
            Wr, Hr = int(round(W / (crop[2] - crop[0]))), int(round(H / (crop[3] - crop[1])))
        out = self.ed_path.text().strip()
        if not out:
            return
        fps = float(self.cb_fps.currentData())
        seq = f in ("png", "jpg")
        if seq:
            folder = out
            if os.path.isdir(folder) and os.listdir(folder) and QtWidgets.QMessageBox.question(
                    self, "Record", f"The folder already has files:\n{folder}\n\nWrite into it anyway "
                                    "(pictures of the same name are replaced)?") != QtWidgets.QMessageBox.Yes:
                return
            os.makedirs(folder, exist_ok=True)
        elif os.path.exists(out) and QtWidgets.QMessageBox.question(
                self, "Record", f"{out}\nalready exists. Replace it?") != QtWidgets.QMessageBox.Yes:
            return
        for k, val in (("rec_size", self.cb_size.currentIndex()), ("rec_range", self.cb_range.currentData()),
                       ("rec_fmt", f), ("rec_burn", self.ck_burn.isChecked()),
                       ("rec_alpha", self.ck_alpha.isChecked()), ("rec_snd", self.ck_snd.isChecked()),
                       ("rec_bgpic", self.ck_pic.isChecked()),
                       ("rec_dir", os.path.dirname(out) if not seq else os.path.dirname(out.rstrip("/\\")))):
            s.setValue(k, val)
        proc = None
        if not seq:
            import video_export as vx
            exe = vx.ffmpeg_exe()
            if not exe:
                QtWidgets.QMessageBox.warning(self, "Record", "ffmpeg was not found – run install.bat again")
                return
            enc, _desc = vx.pick_encoder(f, True, W)
            snd = self._sound(t0, rate)
            cmd = vx.ffmpeg_command(exe, enc, W, H, fps, vx.QUALITIES[0][1], out,
                                    sound=snd, gain=self.main.audio.volume if snd else 1.0, pad_audio=True)
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, **vx._no_window())
        transparent = f == "png" and self.ck_alpha.isChecked()
        keep = (ab.t, ab.loops, ab.dir, ab.timer.isActive())
        ab.set_playing(False)
        r = v.r3d
        keep_cam = (r.yaw, r.pitch, r.dist, np.array(r.target), r.radius)
        prog = QtWidgets.QProgressDialog("Recording…", "Stop", 0, n, self)
        prog.setWindowModality(QtCore.Qt.WindowModal)
        prog.setMinimumDuration(0)
        stem = os.path.basename(out.rstrip("/\\"))
        err = ""
        done = 0
        try:
            a = ab.anim()
            for i in range(n):
                if prog.wasCanceled():
                    break
                prog.setValue(i)
                QtWidgets.QApplication.processEvents()
                if self._still:                            # the camera animation of a still model
                    cb = main.cam_bar
                    cf = 1 + i * cb.cam.fps / float(self.cb_fps.currentData())
                    cb.cam.apply(r, min(cf, float(cb.cam.length)))
                else:
                    ab.t = min(self._t1, t0 + i / fps * rate)
                    ab.apply()
                img = v.render_model_image(Wr, Hr, transparent=transparent, grid=self.ck_grid.isChecked(),
                                           axes=self.ck_axes.isChecked(), bg_picture=self.ck_pic.isChecked())
                if img is None:
                    raise RuntimeError("the view could not be rendered")
                if crop:
                    import exporter
                    img = exporter.crop_qimage(img, crop).scaled(W, H, QtCore.Qt.IgnoreAspectRatio,
                                                                 QtCore.Qt.SmoothTransformation)
                img = img.convertToFormat(QtGui.QImage.Format_ARGB32_Premultiplied)
                if (self.ck_bones.isChecked() and not self._still) or self.ck_burn.isChecked():
                    p = QtGui.QPainter(img)
                    sc = max(1.0, H / 720.0)
                    if self.ck_bones.isChecked() and not self._still:
                        ab.paint_bones(p, v, dpr=1.0, scale=sc, force=True)
                    if self.ck_burn.isChecked():
                        if self._still:
                            cb = main.cam_bar
                            ab.paint_info(p, W, H, scale=sc, force=True, lines=[
                                f"{i / float(self.cb_fps.currentData()):.2f} s",
                                f"Frame {int(round(1 + i * cb.cam.fps / float(self.cb_fps.currentData())))} / "
                                f"{cb.cam.length}", f"{float(self.cb_fps.currentData()):g} fps"])
                        else:
                            ab.paint_info(p, W, H, scale=sc, force=True)
                    p.end()
                if seq:
                    path = os.path.join(out, f"{stem}_{i + 1:04d}.{f}")
                    if f == "jpg":
                        flat = QtGui.QImage(img.size(), QtGui.QImage.Format_RGB32)
                        flat.fill(QtGui.QColor(0, 0, 0))
                        pp = QtGui.QPainter(flat)
                        pp.drawImage(0, 0, img)
                        pp.end()
                        flat.save(path, "JPG", 92)
                    else:
                        img.save(path, "PNG")
                else:
                    rgb = _rgb(img)
                    if rgb.shape[1] != W or rgb.shape[0] != H:      # the GPU limit made it smaller
                        q = img.scaled(W, H, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
                        rgb = _rgb(q)
                    if f == "prores":
                        proc.stdin.write((rgb.astype(np.uint16) * 257).astype("<u2").tobytes())
                    else:
                        proc.stdin.write(rgb.tobytes())
                done += 1
            if proc is not None:
                proc.stdin.close()
                e = proc.stderr.read().decode(errors="replace")
                if proc.wait() != 0:
                    err = "ffmpeg: " + (e.strip() or "could not write the video")
        except Exception as ex:                                       # noqa: BLE001
            err = str(ex)
            if proc is not None and proc.poll() is None:
                try:
                    proc.stdin.close()
                except Exception:                                     # noqa: BLE001
                    pass
                proc.kill()
        finally:
            prog.close()
            r.yaw, r.pitch, r.dist, r.target, r.radius = keep_cam
            ab.t, ab.loops, ab.dir = keep[:3]
            ab.last_off = None
            ab.apply()
            if keep[3]:
                ab.set_playing(True)
            v.update()
        if err:
            QtWidgets.QMessageBox.warning(self, "Record", err)
        else:
            main.statusBar().showMessage(f"Recorded {done} frame(s) → {out}", 8000)
            self.lbl.setText(self.lbl.text() + f"<br><b>Done: {done} frame(s) → {out}</b>")


def show(main):
    if main.viewer.model is None:
        return
    d = getattr(main, "_rec_dlg", None)
    if d is not None:                      # made again: In / Out and the take may have changed
        d.close()
        d.deleteLater()
    d = main._rec_dlg = RecordDialog(main)
    d.show()
    d.raise_()
