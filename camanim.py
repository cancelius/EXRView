"""Camera animation for the 3D view: keys (turn, tilt, distance, target, orthographic) on frames, played
smoothly in between – for still models on the camera bar's own timeline, for animated models on the
animation's timeline. Record view writes it as a video / pictures; scenes keep it.

Precision helpers live here too: the camera window (exact numbers) and the target mark."""
import math

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

SENSOR_H = 24.0                 # mm: the lens is given for a full-frame (36 × 24 mm) camera, vertically


def lens_of(fov_deg):
    """Focal length (mm) for a vertical field of view (degrees), full frame."""
    return SENSOR_H / 2 / math.tan(math.radians(max(0.5, min(170.0, fov_deg))) / 2)


def fov_of(lens_mm):
    return math.degrees(2 * math.atan(SENSOR_H / 2 / max(0.5, lens_mm)))


EASES = [("smooth", "Smooth (flows through the keys)"), ("ease", "Ease in / out (stops at each key)"),
         ("linear", "Linear (even speed, sharp turns)")]


class CamAnim:
    def __init__(self):
        self.keys = []            # [{"f": frame (1-based), "yaw", "pitch", "dist", "target": [x, y, z], "ortho"}]
        self.length = 150         # frames (still models; animated ones use the animation's length)
        self.fps = 30.0
        self.ease = "smooth"

    # ---- keys
    def key_at(self, f):
        return next((k for k in self.keys if k["f"] == f), None)

    def set_key(self, f, r):
        """Key the camera r (view3d renderer) at frame f (replaces a key there)."""
        yaw = float(r.yaw)
        prev = [k for k in self.keys if k["f"] < f]
        nxt = [k for k in self.keys if k["f"] > f]
        ref = prev[-1]["yaw"] if prev else (nxt[0]["yaw"] if nxt else None)
        if ref is not None:                               # the short way round from its neighbour
            yaw = ref + ((yaw - ref + math.pi) % (2 * math.pi) - math.pi)
        self.keys = [k for k in self.keys if k["f"] != f]
        self.keys.append({"f": int(f), "yaw": yaw, "pitch": float(r.pitch), "dist": float(r.dist),
                          "target": [float(v) for v in np.asarray(r.target, np.float64)], "ortho": bool(r.ortho),
                          "fov": float(r.FOV)})
        self.keys.sort(key=lambda k: k["f"])

    def delete_key(self, f):
        n = len(self.keys)
        self.keys = [k for k in self.keys if k["f"] != f]
        return len(self.keys) != n

    def move_key(self, f, to):
        k = self.key_at(f)
        if k is None or to == f:
            return
        self.keys = [x for x in self.keys if x["f"] != to]
        k["f"] = int(to)
        self.keys.sort(key=lambda x: x["f"])

    # ---- playing
    def at(self, f):
        """The camera at frame f (float): dict of yaw, pitch, dist, target, ortho – or None without keys."""
        ks = self.keys
        if not ks:
            return None
        if len(ks) == 1 or f <= ks[0]["f"]:
            return dict(ks[0], fov=ks[0].get("fov", 35.0))  # (keys made before 2.57 have no lens: 35°)
        if f >= ks[-1]["f"]:
            return dict(ks[-1], fov=ks[-1].get("fov", 35.0))
        i = max(j for j in range(len(ks) - 1) if ks[j]["f"] <= f)
        a, b = ks[i], ks[i + 1]
        u = (f - a["f"]) / max(1e-9, b["f"] - a["f"])
        chans = lambda k: np.array([k["yaw"], k["pitch"], math.log(max(k["dist"], 1e-9))] + list(k["target"]) +
                                   [math.log(math.tan(math.radians(k.get("fov", 35.0)) / 2))], np.float64)
        pa, pb = chans(a), chans(b)
        if self.ease == "linear":
            v = pa + (pb - pa) * u
        elif self.ease == "ease":
            s = u * u * (3 - 2 * u)
            v = pa + (pb - pa) * s
        else:                                             # Catmull-Rom with the keys' real spacing in time
            def tangent(j):
                if j <= 0 or j >= len(ks) - 1:
                    return np.zeros(7)                    # the first and last key: start / stop softly
                p0, p1 = chans(ks[j - 1]), chans(ks[j + 1])
                return (p1 - p0) / max(1e-9, ks[j + 1]["f"] - ks[j - 1]["f"])
            dt = b["f"] - a["f"]
            m0, m1 = tangent(i) * dt, tangent(i + 1) * dt
            u2, u3 = u * u, u * u * u
            v = (2 * u3 - 3 * u2 + 1) * pa + (u3 - 2 * u2 + u) * m0 + (-2 * u3 + 3 * u2) * pb + (u3 - u2) * m1
        return {"yaw": v[0], "pitch": max(-math.pi / 2 + 1e-4, min(math.pi / 2 - 1e-4, v[1])),
                "dist": math.exp(v[2]), "target": list(v[3:6]), "ortho": a["ortho"],
                "fov": math.degrees(2 * math.atan(math.exp(v[6])))}

    def apply(self, r, f):
        c = self.at(f)
        if c is None:
            return False
        r.yaw, r.pitch, r.dist = c["yaw"], c["pitch"], c["dist"]
        r.target = np.asarray(c["target"], np.float32)
        r.ortho = bool(c["ortho"])
        r.ortho_auto = False
        r.FOV = float(c.get("fov", 35.0))
        r._grid_dirty = True
        return True

    # ---- ready-made moves (they replace the keys)
    def make_move(self, kind, r, n):
        """Keys for a move over n frames, starting from the camera r as it is now."""
        yaw, pitch, dist = float(r.yaw), float(r.pitch), float(r.dist)
        tgt = np.asarray(r.target, np.float64)
        ortho = bool(r.ortho)
        fov = float(r.FOV)
        key = lambda f, y=yaw, p=pitch, d=dist, t=tgt, fv=fov: {"f": int(round(f)), "yaw": float(y),
                                                               "pitch": float(p), "dist": float(d),
                                                               "target": [float(x) for x in t], "ortho": ortho,
                                                               "fov": float(fv)}
        last = max(2, int(n))
        if kind.startswith("orbit"):
            deg = {"orbit360": 360, "orbit180": 180, "orbit90": 90, "orbit-360": -360}.get(kind, 360)
            steps = max(2, int(abs(deg) / 45))
            self.keys = [key(1 + (last - 1) * j / steps, yaw + math.radians(deg) * j / steps) for j in range(steps + 1)]
            self.ease = "linear"
        elif kind in ("dolly_in", "dolly_out"):
            d1 = dist * (0.45 if kind == "dolly_in" else 2.2)
            self.keys = [key(1), key(last, d=d1)]
            self.ease = "ease"
        elif kind in ("crane_up", "crane_down"):
            p1 = pitch + math.radians(35 if kind == "crane_up" else -35)
            self.keys = [key(1), key(last, p=max(-1.5, min(1.5, p1)))]
            self.ease = "ease"
        elif kind == "fly_past":
            right = np.array([math.cos(yaw), 0.0, -math.sin(yaw)])      # the camera's right on the floor
            span = dist * 0.8
            self.keys = [key(1, t=tgt - right * span, y=yaw + 0.35), key((1 + last) / 2, t=tgt),
                         key(last, t=tgt + right * span, y=yaw - 0.35)]
            self.ease = "smooth"
        elif kind in ("zoom_in", "zoom_out"):             # the lens, the camera stays
            f1 = fov_of(lens_of(fov) * (2.2 if kind == "zoom_in" else 0.45))
            self.keys = [key(1), key(last, fv=f1)]
            self.ease = "ease"
        elif kind == "dolly_zoom":                        # "vertigo": closer while the lens widens – same size
            d1 = dist * 0.45
            f1 = math.degrees(2 * math.atan(math.tan(math.radians(fov) / 2) * dist / d1))
            self.keys = [key(1), key(last, d=d1, fv=min(150.0, f1))]
            self.ease = "ease"
        elif kind == "reveal":                            # from close and low to the whole model
            self.keys = [key(1, d=dist * 0.35, p=pitch - 0.25, y=yaw - 0.6), key(last)]
            self.ease = "ease"
        self.keys.sort(key=lambda k: k["f"])

    # ---- scenes
    def to_dict(self):
        return {"keys": [dict(k) for k in self.keys], "length": self.length, "fps": self.fps, "ease": self.ease}

    def from_dict(self, d):
        d = d or {}
        self.keys = [dict(k) for k in d.get("keys", [])]
        self.length = int(d.get("length", 150))
        self.fps = float(d.get("fps", 30.0))
        self.ease = d.get("ease", "smooth")


MOVES = [("orbit360", "Orbit 360° around the target"), ("orbit-360", "Orbit 360° the other way"),
         ("orbit180", "Orbit 180°"), ("orbit90", "Orbit 90°"), (None, None),
         ("dolly_in", "Dolly in (closer)"), ("dolly_out", "Dolly out (further)"),
         ("crane_up", "Crane up (look down more)"), ("crane_down", "Crane down"), (None, None),
         ("fly_past", "Fly past (sideways, turning)"), ("reveal", "Reveal (from close to the whole model)"), (None, None),
         ("zoom_in", "Zoom in (the lens, the camera stays)"), ("zoom_out", "Zoom out (the lens)"),
         ("dolly_zoom", "Dolly zoom (closer, the lens widens – 'Vertigo')")]


# ------------------------------------------------------------------ the camera bar
def make_bar(main):
    Timeline = type(main.timeline)

    class CameraBar(QtWidgets.QWidget):
        """Camera keys: K keys the view at the frame shown. For still models it has its own timeline and
        playback; for animated ones the animation bar is the clock (the keys show on its timeline)."""

        def __init__(self):
            super().__init__()
            self.cam = CamAnim()
            self.frame = 1
            self._last_applied = None
            h = QtWidgets.QHBoxLayout(self)
            h.setContentsMargins(6, 2, 6, 2)
            h.setSpacing(4)
            lb = QtWidgets.QLabel("Camera")
            lb.setStyleSheet("color:#8fb8ff; font-weight:bold;")
            h.addWidget(lb)

            def tb(text, tip, fn, w=None):
                b = QtWidgets.QToolButton()
                b.setText(text)
                b.setToolTip(tip)
                b.clicked.connect(lambda *_: fn())
                if w:
                    b.setFixedWidth(w)
                h.addWidget(b)
                return b
            # own clock (still models)
            self.bt_play = tb("▶", "Play the camera animation (still models; Space)", self.toggle_play, 28)
            self.sp_frame = QtWidgets.QSpinBox()
            self.sp_frame.setRange(1, 100000)
            self.sp_frame.setToolTip("Frame shown")
            self.sp_frame.valueChanged.connect(self._frame_spin)
            h.addWidget(self.sp_frame)
            self.sp_len = QtWidgets.QSpinBox()
            self.sp_len.setRange(2, 100000)
            self.sp_len.setPrefix("of ")
            self.sp_len.setToolTip("How many frames the camera animation has (still models)")
            self.sp_len.valueChanged.connect(self._len_changed)
            h.addWidget(self.sp_len)
            self.cb_fps = QtWidgets.QComboBox()
            for v in (24, 25, 30, 50, 60):
                self.cb_fps.addItem(f"{v} fps", float(v))
            self.cb_fps.setCurrentIndex(2)
            self.cb_fps.currentIndexChanged.connect(lambda _i: setattr(self.cam, "fps", self.cb_fps.currentData()))
            h.addWidget(self.cb_fps)
            self.own = [self.bt_play, self.sp_frame, self.sp_len, self.cb_fps]
            # keys
            self.bt_key = tb("◆ Key", "Key the view at this frame (Ctrl+K) – turn, tilt, distance, target, orthographic;\n"
                                      "again on a key: it takes the view shown now", self.key_here)
            self.bt_del = tb("Delete key", "Delete the key at this frame (Ctrl+Alt+K)", self.delete_here)
            tb("◀◆", "Previous camera key", lambda: self.jump(-1), 34)
            tb("◆▶", "Next key", lambda: self.jump(1), 34)
            self.bt_moves = QtWidgets.QToolButton()
            self.bt_moves.setText("Moves")
            self.bt_moves.setToolTip("Ready-made camera moves from the view shown now (they replace the keys)")
            self.bt_moves.setPopupMode(QtWidgets.QToolButton.InstantPopup)
            mm = QtWidgets.QMenu(self.bt_moves)
            for k, lab in MOVES:
                if k is None:
                    mm.addSeparator()
                else:
                    mm.addAction(lab).triggered.connect(lambda _=False, kk=k: self.make_move(kk))
            self.bt_moves.setMenu(mm)
            h.addWidget(self.bt_moves)
            self.cb_ease = QtWidgets.QComboBox()
            for k, lab in EASES:
                self.cb_ease.addItem(lab, k)
            self.cb_ease.setToolTip("How the camera goes from key to key")
            self.cb_ease.currentIndexChanged.connect(self._ease_changed)
            h.addWidget(self.cb_ease)
            tb("Clear", "Delete all camera keys", self.clear)
            self.bt_lock = QtWidgets.QToolButton()
            self.bt_lock.setText("Lock keys")
            self.bt_lock.setCheckable(True)
            self.bt_lock.setToolTip("Lock the camera keys: they cannot be added, deleted, dragged or replaced by\n"
                                    "accident (the camera still plays). Click again to unlock.")
            self.bt_lock.toggled.connect(self._lock_toggled)
            h.addWidget(self.bt_lock)
            tb("Export…", "Write the camera (with its animation and lens) as FBX for Unreal / 3ds Max / Blender,\n"
                          "or GLB – to use the same shot there", lambda: main.export_camera())
            self.tl = Timeline(self)
            self.tl.scrubbed.connect(self._scrubbed)
            self.tl.markerMenu.connect(self._tl_menu)
            self.tl.camKeyMoved.connect(self._key_dragged)
            main.anim_bar.tl.camKeyMoved.connect(self._key_dragged)
            h.addWidget(self.tl, 1)
            self.own.append(self.tl)
            self.lb_info = QtWidgets.QLabel("")
            self.lb_info.setStyleSheet("color:#999;")
            h.addWidget(self.lb_info)
            self.timer = QtCore.QTimer(self)
            self.timer.setInterval(15)
            self.timer.timeout.connect(self._tick)
            self.clock = QtCore.QElapsedTimer()
            self.hide()
            self.sync_ui()

        # ---- which clock
        def animated(self):
            ab = main.anim_bar
            return ab.sk is not None and ab.anim() is not None

        def nframes(self):
            return main.anim_bar.nframes() if self.animated() else int(self.cam.length)

        def cur_frame(self):
            if self.animated():
                ab = main.anim_bar
                return ab.idx_of(ab.t) + 1
            return self.frame

        # ---- ui
        def sync_ui(self):
            anim = self.animated()
            for w in self.own:
                w.setVisible(not anim)
            n = self.nframes()
            for w, v in ((self.sp_len, self.cam.length), (self.sp_frame, self.frame)):
                w.blockSignals(True)
                w.setValue(int(v))
                w.blockSignals(False)
            self.sp_frame.setMaximum(max(1, n))
            self.cb_ease.blockSignals(True)
            self.cb_ease.setCurrentIndex(max(0, self.cb_ease.findData(self.cam.ease)))
            self.cb_ease.blockSignals(False)
            i = self.cb_fps.findData(float(self.cam.fps))
            if i >= 0:
                self.cb_fps.blockSignals(True)
                self.cb_fps.setCurrentIndex(i)
                self.cb_fps.blockSignals(False)
            keys = [k["f"] - 1 for k in self.cam.keys]
            if not anim:
                self.tl.cam_keys = keys
                self.tl.set_state(n, min(n - 1, self.frame - 1), list(range(1, n + 1)), set(range(n)), set())
            ab = main.anim_bar
            ab.tl.cam_keys = keys if anim else []
            ab.tl.update()
            f = self.cur_frame()
            on_key = self.cam.key_at(f) is not None
            self.bt_del.setEnabled(on_key and not self.bt_lock.isChecked())
            self.bt_key.setStyleSheet("color:#ffb84d;" if on_key else "")
            self.lb_info.setText(f"{len(self.cam.keys)} key(s)" if self.cam.keys else "no keys – Ctrl+K keys the view")

        def show_bar(self, on=True):
            self.setVisible(on)
            self.sync_ui()

        # ---- clock (still models)
        def _frame_spin(self, v):
            self.set_frame(v)

        def _len_changed(self, v):
            self.cam.length = int(v)
            self.frame = min(self.frame, self.cam.length)
            self.sync_ui()

        def _scrubbed(self, i):
            self.set_frame(i + 1)

        def set_frame(self, f, apply=True):
            self.frame = max(1, min(int(f), max(1, int(self.cam.length))))
            if apply:
                self.apply_frame(self.frame)
            self.sync_ui()

        def toggle_play(self):
            if self.animated():
                main.anim_bar.toggle()
                return
            if self.timer.isActive():
                self.timer.stop()
                self.bt_play.setText("▶")
                return
            if not self.cam.keys:
                main.statusBar().showMessage("No camera keys yet – Ctrl+K keys the view at a frame", 4000)
                return
            self._t0 = (self.frame - 1) / self.cam.fps
            self.clock.start()
            self.timer.start()
            self.bt_play.setText("❚❚")

        def _tick(self):
            t = self._t0 + self.clock.elapsed() / 1000.0
            n = max(2, int(self.cam.length))
            f = 1 + (t * self.cam.fps) % n
            self.frame = int(f)
            self.apply_frame(f)
            self.sync_ui()

        # ---- applying
        def apply_frame(self, f, force=False):
            """Put the camera where the keys say for frame f (float allowed)."""
            if not self.cam.keys:
                return False
            if not force and self._last_applied is not None and abs(self._last_applied - f) < 1e-6:
                return False
            self._last_applied = f
            ok = self.cam.apply(main.viewer.r3d, f)
            if ok:
                main.viewer.update()
            return ok

        def anim_frame(self, f):
            """Called by the animation bar when its frame changes (animated models)."""
            if self.cam.keys and self.animated():
                self.apply_frame(f)
                self.sync_ui()

        # ---- keys
        # ---- lock and undo
        def locked(self, quiet=False):
            if self.bt_lock.isChecked():
                if not quiet:
                    main.statusBar().showMessage("Camera keys are locked – Lock keys on the camera bar unlocks them",
                                                 4000)
                return True
            return False

        def _lock_toggled(self, on):
            for tl in (self.tl, main.anim_bar.tl):
                tl.cam_keys_locked = bool(on)
            for b in (self.bt_key, self.bt_del, self.bt_moves):
                b.setEnabled(not on)
            self.cb_ease.setEnabled(not on)
            main.statusBar().showMessage("Camera keys locked" if on else "Camera keys unlocked", 2500)

        def _push_undo(self):
            """Ctrl+Z puts the keys back as they are now."""
            if main.viewer.model is not None:
                main.edit_undo.append(("camkeys", self.cam.to_dict()))

        def restore_keys(self, d):
            self.cam.from_dict(d)
            self.cb_ease.blockSignals(True)
            i = self.cb_ease.findData(self.cam.ease)
            if i >= 0:
                self.cb_ease.setCurrentIndex(i)
            self.cb_ease.blockSignals(False)
            self._last_applied = None
            self.sync_ui()
            self.apply_frame(self.cur_frame(), force=True)

        def key_here(self):
            if main.viewer.model is None or self.locked():
                return
            if not self.isVisible():
                self.show_bar(True)
            f = self.cur_frame()
            self._push_undo()
            self.cam.set_key(f, main.viewer.r3d)
            self._last_applied = f
            self.sync_ui()
            main.statusBar().showMessage(f"Camera key at frame {f} ({len(self.cam.keys)} key(s)) – go to another "
                                         "frame, change the view and press Ctrl+K again", 5000)

        def delete_here(self):
            if self.locked():
                return
            f = self.cur_frame()
            if self.cam.key_at(f) is not None:
                self._push_undo()
            if self.cam.delete_key(f):
                self._last_applied = None
                self.sync_ui()
                main.statusBar().showMessage(f"Camera key at frame {f} deleted", 3000)

        def jump(self, d):
            f = self.cur_frame()
            fr = [k["f"] for k in self.cam.keys if (k["f"] > f if d > 0 else k["f"] < f)]
            if not fr:
                return
            to = fr[0] if d > 0 else fr[-1]
            if self.animated():
                main.anim_bar._scrubbed(to - 1)
            else:
                self.set_frame(to)

        def clear(self):
            if self.locked():
                return
            if self.cam.keys and QtWidgets.QMessageBox.question(
                    main, "Camera", f"Delete all {len(self.cam.keys)} camera keys?") != QtWidgets.QMessageBox.Yes:
                return
            self._push_undo()
            self.cam.keys = []
            self._last_applied = None
            self.sync_ui()

        def make_move(self, kind):
            if self.locked():
                return
            if self.cam.keys and QtWidgets.QMessageBox.question(
                    main, "Camera", "Replace the camera keys with this move?") != QtWidgets.QMessageBox.Yes:
                return
            self._push_undo()
            self.cam.make_move(kind, main.viewer.r3d, self.nframes())
            self._last_applied = None
            if self.animated():
                main.anim_bar._scrubbed(0)
            else:
                self.set_frame(1)
            self.sync_ui()
            main.statusBar().showMessage("Camera move made – ▶ plays it, Record view (Ctrl+Shift+R) writes it", 5000)

        def _key_dragged(self, src, to):
            """A key dragged on a timeline to another frame."""
            if self.locked():
                self.sync_ui()
                return
            self._push_undo()
            self.cam.move_key(src + 1, to + 1)
            self._last_applied = None
            if self.animated():
                main.anim_bar._scrubbed(to)
            else:
                self.set_frame(to + 1)
            self.sync_ui()
            main.statusBar().showMessage(f"Camera key moved: frame {src + 1} → {to + 1}", 3000)

        def _ease_changed(self, _i):
            if self.cb_ease.currentData() != self.cam.ease:
                self._push_undo()
            self.cam.ease = self.cb_ease.currentData()
            self._last_applied = None
            self.apply_frame(self.cur_frame(), force=True)

        def _tl_menu(self, i, gpos):
            self.key_menu(i, gpos)

        def key_menu(self, i, gpos):
            f = i + 1
            m = QtWidgets.QMenu(self)
            m.addSection(f"Camera – frame {f}")
            if self.animated():
                go = lambda: main.anim_bar._scrubbed(i)
            else:
                go = lambda: self.set_frame(f)
            m.addAction("Key the view here\tCtrl+K").triggered.connect(lambda: (go(), self.key_here()))
            if self.cam.key_at(f) is not None:
                def delete():
                    if not self.locked():
                        self._push_undo()
                        self.cam.delete_key(f)
                        self._last_applied = None
                        self.sync_ui()
                m.addAction("Delete this key").triggered.connect(delete)

                def move():
                    to, ok = QtWidgets.QInputDialog.getInt(main, "Move camera key", "To frame:", f, 1,
                                                           max(1, self.nframes()))
                    if ok and not self.locked():
                        self._push_undo()
                        self.cam.move_key(f, to)
                        self._last_applied = None
                        self.sync_ui()
                m.addAction("Move this key to frame…").triggered.connect(move)
            m.exec(gpos)

        # ---- scenes
        def state(self):
            return {"cam": self.cam.to_dict(), "frame": self.frame, "shown": self.isVisible(),
                    "locked": self.bt_lock.isChecked()}

        def load_state(self, d):
            self.cam.from_dict((d or {}).get("cam"))
            self.frame = int((d or {}).get("frame", 1))
            self.bt_lock.setChecked(bool((d or {}).get("locked", False)))
            self._last_applied = None
            self.show_bar(bool((d or {}).get("shown")) or bool(self.cam.keys))
            self.apply_frame(self.cur_frame(), force=True)

        def reset(self):
            self.timer.stop()
            self.bt_play.setText("▶")
            self.cam = CamAnim()
            self.frame = 1
            self._last_applied = None
            self.bt_lock.setChecked(False)
            self.hide()
            self.sync_ui()

    return CameraBar()


# ------------------------------------------------------------------ the camera window (exact numbers)
class CameraWindow(QtWidgets.QDialog):
    """View ▸ Camera…: the camera as numbers – turn, tilt, distance, the target point – typed or nudged
    with the arrows (Shift: ×10); follows the view while open."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Camera")
        self.setWindowFlag(QtCore.Qt.Tool, True)
        form = QtWidgets.QFormLayout(self)
        r = main.viewer.r3d

        def spin(lo, hi, dec, step, suffix=""):
            s = QtWidgets.QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setSingleStep(step)
            s.setSuffix(suffix)
            s.setKeyboardTracking(False)
            s.valueChanged.connect(self._edited)
            return s
        self.sp_yaw = spin(-100000, 100000, 1, 1.0, " °")
        self.sp_pitch = spin(-89.9, 89.9, 1, 1.0, " °")
        self.sp_dist = spin(1e-6, 1e9, 3, 1.0)
        self.sp_t = [spin(-1e9, 1e9, 3, 1.0) for _ in range(3)]
        form.addRow("Turn (around)", self.sp_yaw)
        form.addRow("Tilt (up / down)", self.sp_pitch)
        form.addRow("Distance to the target", self.sp_dist)
        self.sp_lens = spin(4, 1200, 1, 1.0, " mm")
        self.sp_fov = spin(1, 150, 1, 1.0, " °")
        self.sp_lens.setToolTip("Focal length for a full-frame (36 × 24 mm) camera – Shift + wheel in the view changes it")
        self.sp_fov.setToolTip("The vertical field of view")
        lr = QtWidgets.QHBoxLayout()
        lr.addWidget(self.sp_lens)
        lr.addWidget(QtWidgets.QLabel("  FOV"))
        lr.addWidget(self.sp_fov)
        lp = QtWidgets.QHBoxLayout()
        for mm in (18, 24, 35, 50, 85, 135):
            b_ = QtWidgets.QToolButton()
            b_.setText(str(mm))
            b_.setToolTip(f"{mm} mm lens")
            b_.clicked.connect(lambda _=False, v=mm: self.sp_lens.setValue(v))
            lp.addWidget(b_)
        lp.addStretch(1)
        form.addRow("Lens", lr)
        form.addRow("", lp)
        row = QtWidgets.QHBoxLayout()
        for lab, s in zip("XYZ", self.sp_t):
            row.addWidget(QtWidgets.QLabel(lab))
            row.addWidget(s)
        form.addRow("Target (looks at)", row)
        self.ck_target = QtWidgets.QCheckBox("Show the target point in the view")
        self.ck_target.setChecked(bool(getattr(r, "show_target", False)))
        self.ck_target.toggled.connect(lambda v: (setattr(main.viewer.r3d, "show_target", v), main.viewer.update()))
        form.addRow("", self.ck_target)
        b = QtWidgets.QHBoxLayout()
        for text, fn in (("◆ Key this view (Ctrl+K)", lambda: main.cam_bar.key_here()),
                         ("Target to the selection", main.target_to_selection)):
            bt = QtWidgets.QPushButton(text)
            bt.clicked.connect(fn)
            b.addWidget(bt)
        form.addRow(b)
        tip = QtWidgets.QLabel("Type a value or use the arrows (wheel over a field works too). In the view: hold "
                               "Ctrl while dragging or turning the wheel for fine moves; Alt+click on the model "
                               "makes that point the target.")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#999;")
        form.addRow(tip)
        self._busy = False
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self.pull)
        self.timer.start()
        self.pull()

    def pull(self):
        """The fields follow the view (not the one being typed in)."""
        r = self.main.viewer.r3d
        vals = [math.degrees(r.yaw), math.degrees(r.pitch), r.dist] + list(np.asarray(r.target, np.float64)) + \
            [lens_of(r.FOV), r.FOV]
        self._busy = True
        try:
            for s, v in zip([self.sp_yaw, self.sp_pitch, self.sp_dist] + self.sp_t + [self.sp_lens, self.sp_fov], vals):
                if not s.hasFocus() and abs(s.value() - v) > 10 ** (-s.decimals()) / 2:
                    s.blockSignals(True)
                    s.setValue(float(v))
                    s.blockSignals(False)
        finally:
            self._busy = False

    def _edited(self, *_):
        if self._busy:
            return
        v = self.main.viewer
        if v._cam_locked():
            self.pull()
            return
        r = v.r3d
        r.yaw = math.radians(self.sp_yaw.value())
        r.pitch = math.radians(self.sp_pitch.value())
        r.dist = self.sp_dist.value()
        r.target = np.array([s.value() for s in self.sp_t], np.float32)
        snd = self.sender()
        if snd is self.sp_lens:
            r.FOV = fov_of(self.sp_lens.value())
        elif snd is self.sp_fov:
            r.FOV = self.sp_fov.value()
        r._grid_dirty = True
        v.update()


def paint_target(p, r, w, h):
    """A small cross where the camera looks (the point it turns around)."""
    if not getattr(r, "_last", None):
        return
    proj, view, W, H = r._last
    c = proj @ view @ np.append(np.asarray(r.target, np.float64), 1.0)
    if abs(c[3]) < 1e-9:
        return
    x = (c[0] / c[3] * 0.5 + 0.5) * w
    y = (1 - (c[1] / c[3] * 0.5 + 0.5)) * h
    for col, wd in ((QtGui.QColor(0, 0, 0, 180), 3.0), (QtGui.QColor(255, 220, 90), 1.4)):
        pen = QtGui.QPen(col, wd)
        p.setPen(pen)
        p.drawLine(QtCore.QPointF(x - 9, y), QtCore.QPointF(x - 3, y))
        p.drawLine(QtCore.QPointF(x + 3, y), QtCore.QPointF(x + 9, y))
        p.drawLine(QtCore.QPointF(x, y - 9), QtCore.QPointF(x, y - 3))
        p.drawLine(QtCore.QPointF(x, y + 3), QtCore.QPointF(x, y + 9))
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawEllipse(QtCore.QPointF(x, y), 2.0, 2.0)
