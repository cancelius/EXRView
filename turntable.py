"""Turntable of a 3D model: the camera goes round the object (or the object turns under a studio
light) and the frames are saved as MP4, animated GIF / WebP, a PNG sequence and / or a sprite sheet.
One model, or every model in a folder (saved next to each model: Chair_turntable.mp4 …)."""
import math
import os
import subprocess
import threading

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

import model3d
import preview

SIZES = [("512 × 512", 512, 512), ("1024 × 1024", 1024, 1024), ("2048 × 2048", 2048, 2048),
         ("1280 × 720 (HD)", 1280, 720), ("1920 × 1080 (Full HD)", 1920, 1080), ("1080 × 1920 (vertical)", 1080, 1920)]
ROTATE = [("Camera goes round – the light stays on the object", "camera"),
          ("Object turns – studio light stays in place", "object")]
ANIM_SIZES = [("256 px", 256), ("512 px", 512), ("768 px", 768), ("Full size", 0)]
SHEET_MAX = 8192


def _start_angle_view(r):
    return r._view()[:3, :3].astype(np.float64)


def frame_cameras(r, n, start_deg, pitch_deg, clockwise):
    """(yaw, pitch) of each frame. Clockwise as seen from above."""
    step = 2 * math.pi / n * (1 if clockwise else -1)
    return [(math.radians(start_deg) + step * i, math.radians(pitch_deg)) for i in range(n)]


def _qimg_rgb(img):
    im = img.convertToFormat(QtGui.QImage.Format_RGB888)
    w, h = im.width(), im.height()
    a = np.frombuffer(im.constBits(), np.uint8, im.sizeInBytes()).reshape(h, im.bytesPerLine())[:, :w * 3]
    return a.reshape(h, w, 3).copy()          # own memory: the QImage buffer goes away


def _qimg_rgba(img):
    im = img.convertToFormat(QtGui.QImage.Format_RGBA8888)          # straight (not premultiplied) alpha
    w, h = im.width(), im.height()
    a = np.frombuffer(im.constBits(), np.uint8, im.sizeInBytes()).reshape(h, im.bytesPerLine())[:, :w * 4]
    return a.reshape(h, w, 4).copy()


def outputs_for(model_path, o):
    """Where each wanted output goes for this model."""
    base = os.path.splitext(model_path)[0] + "_turntable"
    out = {}
    if o["mp4"]:
        out["mp4"] = base + ".mp4"
    if o["gif"]:
        out["gif"] = base + ".gif"
    if o["webp"]:
        out["webp"] = base + ".webp"
    if o["png"]:
        out["png"] = base                       # a folder: Chair_turntable/Chair_0001.png
    if o["sheet"]:
        out["sheet"] = base + "_sheet.png"
    return out


class Renderer:
    """Renders the turntable frames of the open model and writes the outputs."""

    def __init__(self, main, o):
        self.main, self.o = main, o

    def _framing(self, cams):
        """One crop rectangle (0..1 of the rendered frame) that holds the object in every frame."""
        v, r, o = self.main.viewer, self.main.viewer.r3d, self.o
        W, H = o["w"], o["h"]
        k = 384.0 / max(W, H)
        sw, sh = max(16, int(W * k)), max(16, int(H * k))
        lo, hi = [1.0, 1.0], [0.0, 0.0]
        found = False
        for i in np.linspace(0, len(cams), 16, endpoint=False).astype(int):
            self._pose(i, len(cams))
            self._camera(cams[i], cams[0])
            img = v.render_model_image(sw, sh, transparent=True, grid=False, axes=False)
            box = preview._qimage_alpha_box(img) if img is not None else None
            if box is None:
                continue
            found = True
            lo = [min(lo[0], box[0] / sw), min(lo[1], box[1] / sh)]
            hi = [max(hi[0], box[2] / sw), max(hi[1], box[3] / sh)]
        if not found or not o["fill"]:
            return (0.0, 0.0, 1.0, 1.0)
        pad = 1.0 / sw                           # sampling at low size: a pixel of safety
        lo, hi = [lo[0] - pad, lo[1] - pad], [hi[0] + pad, hi[1] + pad]
        cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
        bw, bh = (hi[0] - lo[0]) * W, (hi[1] - lo[1]) * H           # in output pixels at full frame
        m = 1.0 - 2.0 * o["margin"]
        s = max(bw / (W * m), bh / (H * m), 1e-3)                    # part of the frame the crop takes
        return (cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2)

    def _pose(self, i, n):
        """Animated models: the pose of turntable frame i of n (Animation choice)."""
        ab = getattr(self.main, "anim_bar", None)
        mo = self.o.get("motion")
        if ab is None or ab.sk is None or mo not in ("once", "loop") or ab.anim() is None:
            return
        lo, hi = ab.play_bounds()
        span = max(hi - lo, 1e-6)
        if mo == "once":
            ab.set_time(lo + span * (i / max(1, n - 1)))
        else:
            rate = float(ab.cb_speed.currentData() or 1.0) * ab.fps()[1]
            ab.set_time(lo + (i / float(self.o["fps"]) * rate) % span)

    def _camera(self, cam, first=None):
        r = self.main.viewer.r3d
        r.yaw, r.pitch = cam
        lw = getattr(r, "light_world", None)
        if self.o["rotate"] == "camera" and lw is not None:
            # the light stays where it was on the object in the first frame: it turns with the world
            r.light_view = tuple(_start_angle_view(r) @ np.array(lw))
        else:
            r.light_view = None                  # studio light, fixed to the view

    def run(self, outs, progress=None):
        """Render and write; returns a list of written paths. progress(i, n) -> False to stop."""
        v, r, o = self.main.viewer, self.main.viewer.r3d, self.o
        n, W, H = o["frames"], o["w"], o["h"]
        keep = (r.yaw, r.pitch, r.dist, np.array(r.target), r.radius, set(r.selected),
                getattr(r, "pivot_marks", []), r.use_textures, r.map_name, r.tex_chan, r.light_view)
        written, procs = [], []
        look = o.get("look") or ("base" if o["textured"] else "view")
        hdri = o["bg"] == "hdri" and look == "pbr"
        if o["bg"] == "hdri" and not hdri:
            o = dict(o, bg="gradient")
        keep_look = preview.apply_look(r, v.model, look, o.get("shadow", False))
        ab = getattr(self.main, "anim_bar", None)
        keep_pose = None
        if ab is not None and ab.sk is not None and o.get("motion"):
            keep_pose = ab.push_pose("rest" if o["motion"] == "rest" else "shown")
        try:
            r.selected, r.pivot_marks = set(), []
            r.fit()
            cams = frame_cameras(r, n, o["start"], o["pitch"], o["clockwise"])
            # the light of the first frame, in world space (camera mode keeps it on the object)
            r.yaw, r.pitch = cams[0]
            r.light_world = tuple(_start_angle_view(r).T @ np.array(_light_default()))
            x0, y0, x1, y1 = self._framing(cams)             # (without the HDRI: the model's own outline)
            if hdri:
                r.pbr.show_bg = True                          # then the frames with the HDRI behind
            cw, ch = x1 - x0, y1 - y0
            # render so big that the cropped part has at least the output size
            k = min(1.0 / max(cw, 1e-3), 4096.0 / max(W, H))
            k = max(k, 1.0)
            RW, RH = int(W * k), int(H * k)
            solid = o["bg"] if o["bg"] not in ("none", "hdri") else "solid"   # MP4 / GIF cannot be transparent
            mp4 = None
            if "mp4" in outs:
                import video_export as vx
                exe = vx.ffmpeg_exe()
                if not exe:
                    raise RuntimeError("ffmpeg was not found – run install.bat again")
                cmd = [exe, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                       "-r", str(o["fps"]), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                       "-preset", "medium", "-movflags", "+faststart", outs["mp4"]]
                flags = 0x08000000 if os.name == "nt" else 0               # CREATE_NO_WINDOW
                mp4 = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
                procs.append(mp4)
            if "png" in outs:
                os.makedirs(outs["png"], exist_ok=True)
            anim_side = o["anim"] or max(W, H)
            ak = min(1.0, anim_side / float(max(W, H)))
            AW, AH = max(2, int(round(W * ak))), max(2, int(round(H * ak)))
            cols = int(math.ceil(math.sqrt(n)))
            rows = int(math.ceil(n / cols))
            sk = min(1.0, SHEET_MAX / float(cols * W), SHEET_MAX / float(rows * H))
            SW, SH = max(1, int(W * sk)), max(1, int(H * sk))
            sheet = None
            if "sheet" in outs:
                sheet = QtGui.QImage(cols * SW, rows * SH, QtGui.QImage.Format_ARGB32_Premultiplied)
                sheet.fill(QtCore.Qt.transparent)
            anim = []
            stem = os.path.basename(os.path.splitext(outs.get("png", "frame"))[0]).replace("_turntable", "")
            for i, cam in enumerate(cams):
                if progress is not None and progress(i, n) is False:
                    raise InterruptedError
                self._pose(i, n)
                self._camera(cam, cams[0])
                shot = v.render_model_image(RW, RH, transparent=True, grid=False, axes=False)
                src = QtCore.QRectF(x0 * RW, y0 * RH, cw * RW, ch * RH)
                fg = QtGui.QImage(W, H, QtGui.QImage.Format_ARGB32_Premultiplied)
                fg.fill(QtCore.Qt.transparent)
                p = QtGui.QPainter(fg)
                p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
                p.drawImage(QtCore.QRectF(0, 0, W, H), shot, src)
                p.end()
                frame = (preview.background(W, o["bg"], o["c1"], o["c2"], H)
                         if o["bg"] not in ("none", "hdri") else None)
                if frame is not None:
                    p = QtGui.QPainter(frame)
                    p.drawImage(0, 0, fg)
                    p.end()
                full = frame if frame is not None else fg                    # with alpha when transparent
                if hdri:
                    flat = fg                                 # the HDRI is already behind: no colour needed
                elif mp4 is not None or "gif" in outs:
                    flat = preview.background(W, solid, o["c1"], o["c2"], H)
                    p = QtGui.QPainter(flat)
                    p.drawImage(0, 0, fg)
                    p.end()
                else:
                    flat = None
                if mp4 is not None:
                    mp4.stdin.write(_qimg_rgb(flat).tobytes())
                if "png" in outs:
                    full.save(os.path.join(outs["png"], f"{stem}_{i + 1:04d}.png"), "PNG")
                if "gif" in outs or "webp" in outs:
                    anim.append((flat.scaled(AW, AH, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
                                 if flat is not None else None,
                                 full.scaled(AW, AH, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)))
                if sheet is not None:
                    cell = full.scaled(SW, SH, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
                    p = QtGui.QPainter(sheet)
                    p.drawImage((i % cols) * SW, (i // cols) * SH, cell)
                    p.end()
            if mp4 is not None:
                mp4.stdin.close()
                err = mp4.stderr.read().decode(errors="replace")
                if mp4.wait() != 0:
                    raise RuntimeError("ffmpeg: " + (err.strip() or "could not write the MP4"))
                written.append(outs["mp4"])
            if "png" in outs:
                written.append(outs["png"] + os.sep)
            if anim:
                self._write_anim(outs, anim, o)
                written += [outs[k] for k in ("gif", "webp") if k in outs]
            if sheet is not None:
                sheet.save(outs["sheet"], "PNG")
                with open(os.path.splitext(outs["sheet"])[0] + ".txt", "w", encoding="utf-8") as f:
                    f.write(f"frames {n}\ncolumns {cols}\nrows {rows}\ncell {SW} x {SH}\nfps {o['fps']}\n"
                            "order: left to right, top to bottom\n")
                written.append(outs["sheet"])
        finally:
            for pr in procs:
                if pr.poll() is None:
                    try:
                        pr.stdin.close()
                    except Exception:            # noqa: BLE001
                        pass
                    pr.kill()
            (r.yaw, r.pitch, r.dist, r.target, r.radius, r.selected, r.pivot_marks, r.use_textures, r.map_name,
             r.tex_chan, r.light_view) = keep
            preview.restore_look(r, keep_look)
            if keep_pose is not None:
                ab.pop_pose(keep_pose)
            r.light_world = None
            v.update()
        return written

    def _write_anim(self, outs, anim, o):
        if not _has_pil():
            return self._write_anim_ffmpeg(outs, anim, o)
        from PIL import Image
        ms = int(round(1000.0 / o["fps"]))
        if "gif" in outs:
            frames = [Image.fromarray(_qimg_rgb(a[0])) for a in anim]
            pal = [f.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for f in frames]
            pal[0].save(outs["gif"], save_all=True, append_images=pal[1:], duration=max(20, ms), loop=0,
                        disposal=1, optimize=False)
        if "webp" in outs:
            frames = [Image.fromarray(_qimg_rgba(a[1]), "RGBA") for a in anim]
            frames[0].save(outs["webp"], save_all=True, append_images=frames[1:], duration=ms, loop=0,
                           quality=85, method=4, lossless=False)


    def _write_anim_ffmpeg(self, outs, anim, o):
        """Without Pillow: GIF / WebP through ffmpeg from temporary PNG frames."""
        import shutil
        import tempfile
        import video_export as vx
        exe = vx.ffmpeg_exe()
        tmp = tempfile.mkdtemp(prefix="exrview_tt_")
        flags = 0x08000000 if os.name == "nt" else 0
        try:
            for i, (flat, full) in enumerate(anim):
                if "gif" in outs:
                    flat.save(os.path.join(tmp, f"g{i:05d}.png"), "PNG")
                if "webp" in outs:
                    full.save(os.path.join(tmp, f"w{i:05d}.png"), "PNG")
            if "gif" in outs:
                cmd = [exe, "-y", "-loglevel", "error", "-framerate", str(o["fps"]), "-i",
                       os.path.join(tmp, "g%05d.png"), "-vf",
                       "split[a][b];[a]palettegen=stats_mode=full[p];[b][p]paletteuse=dither=none",
                       "-loop", "0", outs["gif"]]
                r = subprocess.run(cmd, capture_output=True, creationflags=flags)
                if r.returncode != 0:
                    raise RuntimeError("GIF: " + r.stderr.decode(errors="replace").strip())
            if "webp" in outs:
                cmd = [exe, "-y", "-loglevel", "error", "-framerate", str(o["fps"]), "-i",
                       os.path.join(tmp, "w%05d.png"), "-c:v", "libwebp_anim", "-lossless", "0", "-q:v", "85",
                       "-pix_fmt", "yuva420p", "-loop", "0", outs["webp"]]
                r = subprocess.run(cmd, capture_output=True, creationflags=flags)
                if r.returncode != 0:
                    raise RuntimeError("WebP: " + r.stderr.decode(errors="replace").strip())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def _has_pil():
    try:
        import PIL.Image  # noqa: F401
        return True
    except Exception:                            # noqa: BLE001
        return False


_ENC = None


def _ffmpeg_encoders():
    global _ENC
    if _ENC is None:
        _ENC = ""
        try:
            import video_export as vx
            exe = vx.ffmpeg_exe()
            if exe:
                flags = 0x08000000 if os.name == "nt" else 0
                _ENC = subprocess.run([exe, "-hide_banner", "-encoders"], capture_output=True, text=True,
                                      creationflags=flags).stdout
        except Exception:                        # noqa: BLE001
            _ENC = ""
    return _ENC


def missing_for(o):
    """Formats that cannot be written on this computer, with the reason."""
    out = []
    if o["mp4"] and " libx264 " not in _ffmpeg_encoders():
        out.append("MP4 (ffmpeg not found – run install.bat again)")
    if not _has_pil():
        enc = _ffmpeg_encoders()
        if o["gif"] and " gif " not in enc:
            out.append("GIF (needs Pillow – run install.bat again)")
        if o["webp"] and " libwebp_anim " not in enc:
            out.append("WebP (needs Pillow – run install.bat again)")
    return out


def _light_default():
    import view3d
    v = np.array(view3d.LIGHT_VIEW, np.float64)
    return v / np.linalg.norm(v)


class TurntableDialog(QtWidgets.QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        s = main.settings
        self.setWindowTitle("Turntable")
        lay = QtWidgets.QHBoxLayout(self)
        left = QtWidgets.QVBoxLayout()
        lay.addLayout(left)
        form = QtWidgets.QFormLayout()
        left.addLayout(form)

        self.cb_rot = QtWidgets.QComboBox()
        for n, k in ROTATE:
            self.cb_rot.addItem(n, k)
        self.cb_rot.setCurrentIndex(max(0, self.cb_rot.findData(s.value("tt_rot", "object"))))
        form.addRow("Rotate", self.cb_rot)

        row = QtWidgets.QHBoxLayout()
        self.sp_frames = QtWidgets.QSpinBox()
        self.sp_frames.setRange(8, 1440)
        self.sp_frames.setValue(int(s.value("tt_frames", 120)))
        self.cb_fps = QtWidgets.QComboBox()
        for f in (12, 15, 24, 25, 30, 50, 60):
            self.cb_fps.addItem(f"{f} fps", f)
        self.cb_fps.setCurrentIndex(max(0, self.cb_fps.findData(int(s.value("tt_fps", 30)))))
        self.lb_len = QtWidgets.QLabel()
        self.lb_len.setStyleSheet("color:#999;")
        row.addWidget(self.sp_frames)
        row.addWidget(QtWidgets.QLabel("frames"))
        row.addWidget(self.cb_fps)
        row.addWidget(self.lb_len)
        row.addStretch(1)
        form.addRow("Length", row)

        row = QtWidgets.QHBoxLayout()
        self.cb_dir = QtWidgets.QComboBox()
        self.cb_dir.addItem("Clockwise (seen from above)", True)
        self.cb_dir.addItem("Counter-clockwise", False)
        self.cb_dir.setCurrentIndex(0 if s.value("tt_cw", "false") in (True, "true") else 1)
        row.addWidget(self.cb_dir)
        row.addStretch(1)
        form.addRow("Direction", row)

        row = QtWidgets.QHBoxLayout()
        self.sp_pitch = QtWidgets.QSpinBox()
        self.sp_pitch.setRange(-60, 80)
        self.sp_pitch.setSuffix("°")
        self.sp_pitch.setValue(int(s.value("tt_pitch", 20)))
        self.sp_pitch.setToolTip("How far from above the camera looks (0° = level with the object's centre)")
        self.sp_start = QtWidgets.QSpinBox()
        self.sp_start.setRange(0, 359)
        self.sp_start.setSuffix("°")
        self.sp_start.setWrapping(True)
        self.sp_start.setValue(int(s.value("tt_start", 35)))
        self.sp_start.setToolTip("Where the turn starts: 0° = front, 90° = right side")
        row.addWidget(QtWidgets.QLabel("Camera height"))
        row.addWidget(self.sp_pitch)
        row.addWidget(QtWidgets.QLabel("   Start"))
        row.addWidget(self.sp_start)
        row.addStretch(1)
        form.addRow("Angle", row)

        self.cb_size = QtWidgets.QComboBox()
        for n, w, h in SIZES:
            self.cb_size.addItem(n, (w, h))
        self.cb_size.setCurrentIndex(int(s.value("tt_size", 1)))
        form.addRow("Size", self.cb_size)

        self.cb_bg = QtWidgets.QComboBox()
        for n, k in preview.BACKGROUNDS + [preview.HDRI_BG]:
            self.cb_bg.addItem(n, k)
        self.cb_bg.setCurrentIndex(max(0, self.cb_bg.findData(s.value("tt_bg", "gradient"))))
        self.bt_c1 = preview.ColourButton(s.value("tt_c1", "#3a3a3e"), "Background colour (top)")
        self.bt_c2 = preview.ColourButton(s.value("tt_c2", "#1e1e22"), "Gradient bottom colour")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.cb_bg, 1)
        row.addWidget(self.bt_c1)
        row.addWidget(self.bt_c2)
        form.addRow("Background", row)

        row = QtWidgets.QHBoxLayout()
        self.ck_fill = QtWidgets.QCheckBox("Object fills the frame")
        self.ck_fill.setToolTip("Crop so the object – in every frame of the turn – fills the picture,\n"
                                "leaving the margin. Off: the whole Fit view")
        self.ck_fill.setChecked(s.value("tt_fill", "true") in (True, "true"))
        self.sp_margin = QtWidgets.QSpinBox()
        self.sp_margin.setRange(0, 30)
        self.sp_margin.setSuffix(" %")
        self.sp_margin.setValue(int(s.value("tt_margin", 6)))
        row.addWidget(self.ck_fill)
        row.addWidget(QtWidgets.QLabel("  Margin"))
        row.addWidget(self.sp_margin)
        row.addStretch(1)
        form.addRow("", row)
        self.cb_look, self.ck_shadow = preview.look_controls(form, s, "tt")
        self.cb_motion = QtWidgets.QComboBox()
        for n, k in (("Pose shown now", "shown"), ("Rest pose (T-pose)", "rest"),
                     ("Plays In – Out once during the turn", "once"),
                     ("Plays at its own speed (In – Out over and over)", "loop")):
            self.cb_motion.addItem(n, k)
        self.cb_motion.setCurrentIndex(max(0, self.cb_motion.findData(s.value("tt_motion", "shown"))))
        self.cb_motion.setToolTip("Animated models: what the character does while the camera goes round")
        self.lb_motion = QtWidgets.QLabel("Animation")
        form.addRow(self.lb_motion, self.cb_motion)
        anim = getattr(main.viewer.model, "skeleton", None) is not None
        self.cb_motion.setVisible(anim)
        self.lb_motion.setVisible(anim)
        self.cb_motion.currentIndexChanged.connect(lambda *_: self._changed())
        self.cb_look.currentIndexChanged.connect(self._sync_hdri)
        self._sync_hdri()
        self.ck_tex = QtWidgets.QCheckBox("Model's base colour textures")
        self.ck_tex.setChecked(s.value("tt_tex", "true") in (True, "true"))
        self.ck_tex.setVisible(False)

        box = QtWidgets.QGroupBox("Save as")
        g = QtWidgets.QGridLayout(box)
        self.ck_mp4 = QtWidgets.QCheckBox("MP4 video")
        self.ck_gif = QtWidgets.QCheckBox("Animated GIF")
        self.ck_webp = QtWidgets.QCheckBox("Animated WebP")
        self.ck_png = QtWidgets.QCheckBox("PNG sequence")
        self.ck_sheet = QtWidgets.QCheckBox("Sprite sheet")
        tips = {self.ck_mp4: "H.264, for viewing and sharing (no transparency: a transparent background\n"
                             "becomes the background colour)",
                self.ck_gif: "For forums and README files (no soft transparency: as for MP4)",
                self.ck_webp: "Like GIF but smaller and with real transparency",
                self.ck_png: "One PNG per frame in a folder – with transparency, for After Effects",
                self.ck_sheet: "All frames in one picture, left to right and top to bottom (at most 8192 px;\n"
                               "a .txt next to it lists columns, rows and fps)"}
        for w, tip in tips.items():
            w.setToolTip(tip)
        for k, w in (("mp4", self.ck_mp4), ("gif", self.ck_gif), ("webp", self.ck_webp), ("png", self.ck_png),
                     ("sheet", self.ck_sheet)):
            w.setChecked(s.value("tt_" + k, "true" if k == "mp4" else "false") in (True, "true"))
        self.cb_anim = QtWidgets.QComboBox()
        for n, k in ANIM_SIZES:
            self.cb_anim.addItem(n, k)
        self.cb_anim.setCurrentIndex(max(0, self.cb_anim.findData(int(s.value("tt_anim", 512)))))
        self.cb_anim.setToolTip("Size of the GIF / WebP (long side) – full-size GIFs get very big")
        g.addWidget(self.ck_mp4, 0, 0)
        g.addWidget(self.ck_png, 0, 1)
        g.addWidget(self.ck_sheet, 0, 2)
        g.addWidget(self.ck_gif, 1, 0)
        g.addWidget(self.ck_webp, 1, 1)
        hb = QtWidgets.QHBoxLayout()
        hb.addWidget(QtWidgets.QLabel("GIF / WebP size"))
        hb.addWidget(self.cb_anim)
        g.addLayout(hb, 1, 2)
        left.addWidget(box)

        box2 = QtWidgets.QGroupBox("Save to")
        b2 = QtWidgets.QVBoxLayout(box2)
        self.rb_next = QtWidgets.QRadioButton("Next to the model  (Chair.fbx → Chair_turntable.mp4 …)")
        self.rb_pick = QtWidgets.QRadioButton("Choose a folder…")
        (self.rb_pick if s.value("tt_where", "next") == "pick" else self.rb_next).setChecked(True)
        self.ck_over = QtWidgets.QCheckBox("Replace existing turntables")
        self.ck_over.setChecked(s.value("tt_over", "false") in (True, "true"))
        b2.addWidget(self.rb_next)
        b2.addWidget(self.rb_pick)
        b2.addWidget(self.ck_over)
        left.addWidget(box2)

        bb = QtWidgets.QHBoxLayout()
        self.bt_go = QtWidgets.QPushButton("Render")
        self.bt_go.setDefault(True)
        self.bt_go.setToolTip("Render the turntable of the open model")
        self.bt_go.clicked.connect(self.render_one)
        self.bt_batch = QtWidgets.QPushButton("Folder…")
        self.bt_batch.setToolTip("A turntable for every model in a folder, saved next to each model")
        self.bt_batch.clicked.connect(self.run_batch)
        self.ck_sub = QtWidgets.QCheckBox("with subfolders")
        self.ck_sub.setChecked(s.value("tt_sub", "true") in (True, "true"))
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        bb.addWidget(self.bt_go)
        bb.addWidget(self.bt_batch)
        bb.addWidget(self.ck_sub)
        bb.addStretch(1)
        bb.addWidget(close)
        left.addLayout(bb)
        self.lb_status = QtWidgets.QLabel()
        self.lb_status.setWordWrap(True)
        self.lb_status.setStyleSheet("color:#999;")
        self.lb_status.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        left.addWidget(self.lb_status)
        left.addStretch(1)

        right = QtWidgets.QVBoxLayout()
        self.lb_prev = QtWidgets.QLabel()
        self.lb_prev.setFixedSize(280, 280)
        self.lb_prev.setAlignment(QtCore.Qt.AlignCenter)
        right.addWidget(self.lb_prev)
        self.sl_prev = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl_prev.setRange(0, 359)
        self.sl_prev.setToolTip("Look at the turn: drag through it")
        right.addWidget(self.sl_prev)
        hint = QtWidgets.QLabel("Drag the slider to look through the turn")
        hint.setStyleSheet("color:#999;")
        right.addWidget(hint)
        right.addStretch(1)
        lay.addLayout(right)

        for w in (self.cb_rot, self.cb_fps, self.cb_dir, self.cb_size, self.cb_bg, self.cb_anim):
            w.currentIndexChanged.connect(self._changed)
        for w in (self.sp_frames, self.sp_pitch, self.sp_start, self.sp_margin):
            w.valueChanged.connect(self._changed)
        for w in (self.ck_fill, self.ck_tex, self.ck_mp4, self.ck_gif, self.ck_webp, self.ck_png, self.ck_sheet,
                  self.ck_over, self.ck_sub, self.rb_next, self.ck_shadow):
            w.toggled.connect(self._changed)
        self.cb_look.currentIndexChanged.connect(self._changed)
        self.bt_c1.changed.connect(self._changed)
        self.bt_c2.changed.connect(self._changed)
        self.sl_prev.valueChanged.connect(lambda *_: self._timer.start())
        self._timer = QtCore.QTimer(self, singleShot=True, interval=120)
        self._timer.timeout.connect(self._update_preview)
        self._changed()

    def opts(self):
        w, h = self.cb_size.currentData()
        return dict(rotate=self.cb_rot.currentData(), frames=self.sp_frames.value(), fps=self.cb_fps.currentData(),
                    clockwise=self.cb_dir.currentData(), pitch=self.sp_pitch.value(), start=self.sp_start.value(),
                    w=w, h=h, bg=self.cb_bg.currentData(), c1=self.bt_c1.colour, c2=self.bt_c2.colour,
                    fill=self.ck_fill.isChecked(), margin=self.sp_margin.value() / 100.0,
                    textured=self.ck_tex.isChecked(), mp4=self.ck_mp4.isChecked(), gif=self.ck_gif.isChecked(),
                    webp=self.ck_webp.isChecked(), png=self.ck_png.isChecked(), sheet=self.ck_sheet.isChecked(),
                    anim=self.cb_anim.currentData(), look=self.cb_look.currentData(),
                    shadow=self.ck_shadow.isChecked(),
                    motion=self.cb_motion.currentData() if not self.cb_motion.isHidden() else None)

    def _sync_hdri(self, *_):
        """The HDRI background only with the PBR look (as in Asset preview)."""
        it = self.cb_bg.model().item(len(preview.BACKGROUNDS))
        pbr_look = self.cb_look.currentData() == "pbr"
        if it is not None:
            it.setEnabled(pbr_look)
        if not pbr_look and self.cb_bg.currentData() == "hdri":
            self.cb_bg.setCurrentIndex(len(preview.BACKGROUNDS) - 1)

    def _changed(self, *_):
        s = self.main.settings
        o = self.opts()
        for k in ("frames", "fps", "pitch", "start", "bg", "c1", "c2", "fill", "textured", "mp4", "gif", "webp",
                  "png", "sheet", "anim", "look", "shadow"):
            s.setValue("tt_" + {"textured": "tex"}.get(k, k), o[k])
        s.setValue("tt_margin", self.sp_margin.value())
        if o.get("motion"):
            s.setValue("tt_motion", o["motion"])
        s.setValue("tt_rot", o["rotate"])
        s.setValue("tt_cw", o["clockwise"])
        s.setValue("tt_size", self.cb_size.currentIndex())
        s.setValue("tt_where", "pick" if self.rb_pick.isChecked() else "next")
        s.setValue("tt_over", self.ck_over.isChecked())
        s.setValue("tt_sub", self.ck_sub.isChecked())
        self.bt_c1.setVisible(o["bg"] in ("solid", "gradient"))
        self.bt_c2.setVisible(o["bg"] == "gradient")
        self.sp_margin.setEnabled(o["fill"])
        self.cb_anim.setEnabled(o["gif"] or o["webp"])
        self.lb_len.setText(f"= {o['frames'] / float(o['fps']):.2f} s")
        any_out = any(o[k] for k in ("mp4", "gif", "webp", "png", "sheet"))
        self.bt_go.setEnabled(any_out)
        self.bt_batch.setEnabled(any_out)
        self._timer.start()

    def _update_preview(self):
        v = self.main.viewer
        if v.model is None:
            self.lb_prev.setText("No model open")
            return
        o = self.opts()
        r = v.r3d
        keep = (r.yaw, r.pitch, r.dist, np.array(r.target), r.radius, r.light_view)
        ab = getattr(self.main, "anim_bar", None)
        # the pose first, then the framing: the Rest pose can be metres from the animated one (mocap)
        kp = ab.push_pose("rest" if o.get("motion") == "rest" else "shown") \
            if ab is not None and ab.sk is not None and o.get("motion") else None
        try:
            r.fit()
            cams = frame_cameras(r, 360, o["start"], o["pitch"], o["clockwise"])
            r.yaw, r.pitch = cams[0]
            r.light_world = tuple(_start_angle_view(r).T @ np.array(_light_default()))
            rd = Renderer(self.main, o)
            rd._pose(self.sl_prev.value(), 360)
            rd._camera(cams[self.sl_prev.value()], cams[0])
            img = preview.render(self.main, 280, bg=o["bg"], c1=o["c1"], c2=o["c2"], angle="current",
                                 margin=o["margin"], fill=o["fill"], textured=o["textured"], look=o["look"],
                                 shadow=o["shadow"])
        finally:
            if kp is not None:
                ab.pop_pose(kp)
            r.yaw, r.pitch, r.dist, r.target, r.radius, r.light_view = keep
            r.light_world = None
            v.update()
        if img is None:
            return
        w, h = o["w"], o["h"]
        shown = QtGui.QImage(280, 280, QtGui.QImage.Format_ARGB32_Premultiplied)
        shown.fill(QtGui.QColor(60, 60, 64))
        p = QtGui.QPainter(shown)
        if o["bg"] in ("none", "hdri"):
            for y in range(0, 280, 14):
                for x in range(0, 280, 14):
                    if (x // 14 + y // 14) % 2:
                        p.fillRect(x, y, 14, 14, QtGui.QColor(80, 80, 85))
        p.drawImage(0, 0, img)
        if w != h:                               # show the frame shape
            k = 280.0 / max(w, h)
            fw, fh = w * k, h * k
            pen = QtGui.QPen(QtGui.QColor(255, 214, 107, 200), 1, QtCore.Qt.DashLine)
            p.setPen(pen)
            p.drawRect(QtCore.QRectF((280 - fw) / 2, (280 - fh) / 2, fw - 1, fh - 1))
        p.end()
        self.lb_prev.setPixmap(QtGui.QPixmap.fromImage(shown))

    # ---- rendering
    def _outs(self, model_path, folder=None):
        o = self.opts()
        outs = outputs_for(model_path, o)
        if folder:
            outs = {k: os.path.join(folder, os.path.basename(p)) for k, p in outs.items()}
        return outs

    def _check_formats(self):
        miss = missing_for(self.opts())
        if miss:
            QtWidgets.QMessageBox.warning(self, "Turntable", "These cannot be made on this computer yet:\n\n"
                                          + "\n".join(miss) + "\n\nUntick them, or close EXR View, run install.bat "
                                          "in the EXR View folder again and start it again.")
            return False
        return True

    def _exists(self, outs):
        return [p for p in outs.values() if os.path.exists(p)]

    def render_one(self):
        m = self.main.viewer.model
        if m is None:
            return
        folder = None
        if self.rb_pick.isChecked():
            folder = QtWidgets.QFileDialog.getExistingDirectory(
                self, "Save the turntable in", self.main.settings.value("tt_dir", "") or os.path.dirname(m.path))
            if not folder:
                return
            self.main.settings.setValue("tt_dir", folder)
        if not self._check_formats():
            return
        outs = self._outs(m.path, folder)
        there = self._exists(outs)
        if there and not self.ck_over.isChecked():
            b = QtWidgets.QMessageBox.question(self, "Turntable", "Already there:\n" + "\n".join(
                os.path.basename(p) for p in there) + "\n\nReplace?")
            if b != QtWidgets.QMessageBox.Yes:
                return
        prog = QtWidgets.QProgressDialog("Rendering the turntable…", "Stop", 0, self.sp_frames.value(), self)
        prog.setWindowTitle("Turntable")
        prog.setWindowModality(QtCore.Qt.WindowModal)
        prog.setMinimumDuration(0)

        def step(i, n):
            prog.setValue(i)
            prog.setLabelText(f"Frame {i + 1} / {n}")
            QtWidgets.QApplication.processEvents()
            return not prog.wasCanceled()
        try:
            done = Renderer(self.main, self.opts()).run(outs, step)
            self.lb_status.setText("Saved:\n" + "\n".join(done))
        except InterruptedError:
            self.lb_status.setText("Stopped.")
        except Exception as ex:                  # noqa: BLE001
            self.lb_status.setText(f"Could not render: {ex}")
        finally:
            prog.close()
            self._update_preview()

    def run_batch(self):
        if not self._check_formats():
            return
        start = os.path.dirname(self.main.viewer.model.path) if self.main.viewer.model is not None else ""
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Turntables for the models in", start)
        if not folder:
            return
        files = []
        if self.ck_sub.isChecked():
            for root, _d, names in os.walk(folder):
                files += [os.path.join(root, n) for n in names if model3d.is_model(n)]
        else:
            files = [os.path.join(folder, n) for n in os.listdir(folder)
                     if model3d.is_model(n) and os.path.isfile(os.path.join(folder, n))]
        files.sort()
        if not files:
            QtWidgets.QMessageBox.information(self, "Turntable", "No 3D models in this folder.")
            return
        over = self.ck_over.isChecked()
        todo = [f for f in files if over or not self._exists(self._outs(f))]
        skipped = len(files) - len(todo)
        if not todo:
            QtWidgets.QMessageBox.information(self, "Turntable", f"All {len(files)} models already have a "
                                              "turntable. Tick “Replace existing turntables” to make them again.")
            return
        back = self.main.viewer.model.path if self.main.viewer.model is not None else None
        n_fr = self.sp_frames.value()
        prog = QtWidgets.QProgressDialog("Rendering turntables…", "Stop", 0, len(todo) * n_fr, self)
        prog.setWindowTitle("Turntable")
        prog.setWindowModality(QtCore.Qt.WindowModal)
        prog.setMinimumDuration(0)
        made, failed, stopped = 0, [], False
        for k, f in enumerate(todo):
            if prog.wasCanceled():
                stopped = True
                break
            name = os.path.relpath(f, folder)
            prog.setLabelText(f"Model {k + 1} / {len(todo)}   {name}   – loading")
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

            def step(i, n, k=k, name=name):
                prog.setValue(k * n_fr + i)
                prog.setLabelText(f"Model {k + 1} / {len(todo)}   {name}   – frame {i + 1} / {n}")
                QtWidgets.QApplication.processEvents()
                return not prog.wasCanceled()
            try:
                self.main.show_model_now(res["m"])
                QtWidgets.QApplication.processEvents()
                Renderer(self.main, self.opts()).run(self._outs(f), step)
                made += 1
            except InterruptedError:
                stopped = True
                break
            except Exception:                    # noqa: BLE001
                failed.append(os.path.basename(f))
        prog.close()
        if back and os.path.isfile(back):
            self.main.open_path(back)
        msg = f"Made {made} turntable(s)"
        if skipped:
            msg += f", skipped {skipped} that already had one"
        if failed:
            msg += f"; could not make {len(failed)}: " + ", ".join(failed[:8]) + (" …" if len(failed) > 8 else "")
        if stopped:
            msg += " – stopped"
        self.lb_status.setText(msg + ".")


def show(main):
    if main.viewer.model is None:
        QtWidgets.QMessageBox.information(main, "Turntable", "Open a 3D model first.")
        return
    dlg = getattr(main, "_turntable_dlg", None)
    if dlg is not None:
        dlg.close()
    main._turntable_dlg = TurntableDialog(main)
    main._turntable_dlg.show()
