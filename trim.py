"""Trim to In / Out: keep only the frames between In and Out.

Image sequences: copy the In / Out frames to another folder (untouched files, optionally numbered anew), or
move the frames outside In / Out into a "_trimmed" subfolder next to them (nothing is deleted – Restore puts
them back). Videos: the In / Out part saved as a new video – fast (no re-encoding, cut at key frames) or exact.
"""
import os
import shutil
import subprocess
import threading

import core

TRIM_DIR = "_trimmed"


def new_name(path, frame, first, mode, start, pad=None):
    """The file name after renumbering: mode 'keep' | 'one' (from 1) | 'start' (from start)."""
    base = os.path.basename(path)
    stem, ext = os.path.splitext(base)
    m = core._SEQ_RE.match(stem)
    if not m or mode == "keep":
        return base
    prefix, digits, tail = m.groups()
    n = frame - first + (1 if mode == "one" else int(start))
    width = pad or len(digits)
    return f"{prefix}{n:0{width}d}{tail}{ext}"


def plan(seq, lo, hi, out_dir, mode="keep", start=1):
    """[(source, target)] for the frames lo..hi (indices)."""
    first = seq.frames[lo]
    return [(seq.paths[i], os.path.join(out_dir, new_name(seq.paths[i], seq.frames[i], first, mode, start)))
            for i in range(lo, hi + 1)]


def outside(seq, lo, hi):
    return [seq.paths[i] for i in range(len(seq.paths)) if i < lo or i > hi]


def trimmed_dir(seq):
    return os.path.join(os.path.dirname(seq.paths[0]), TRIM_DIR)


def restorable(seq):
    """Files of this sequence waiting in _trimmed (same name pattern), or []."""
    d = trimmed_dir(seq)
    if seq is None or seq.video is not None or not os.path.isdir(d):
        return []
    m = core._SEQ_RE.match(os.path.splitext(os.path.basename(seq.paths[0]))[0])
    ext = os.path.splitext(seq.paths[0])[1].lower()
    out = []
    for n in sorted(os.listdir(d)):
        s, e = os.path.splitext(n)
        if e.lower() != ext:
            continue
        mm = core._SEQ_RE.match(s)
        if m and mm and mm.group(1) == m.group(1) and mm.group(3) == m.group(3):
            out.append(os.path.join(d, n))
    return out


def video_cut(exe, src, t0, t1, out, exact):
    """The part t0..t1 (seconds) of a video as a new file."""
    if exact:
        cmd = [exe, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t0:.6f}", "-i", src,
               "-t", f"{max(0.0, t1 - t0):.6f}", "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-crf", "16",
               "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart",
               out]
    else:
        cmd = [exe, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t0:.6f}", "-i", src,
               "-t", f"{max(0.0, t1 - t0):.6f}", "-map", "0", "-c", "copy", "-avoid_negative_ts", "make_zero", out]
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    r = subprocess.run(cmd, capture_output=True, **kw)
    if r.returncode != 0:
        raise IOError((r.stderr or b"").decode("utf-8", "replace").strip()[-800:] or f"ffmpeg exit {r.returncode}")


def make_dialog(main, QtCore, QtWidgets, QtGui):
    s = main.settings
    seq = main.seq
    lo, hi = main.play_range() or (0, len(seq) - 1)
    is_video = seq.video is not None

    class TrimDialog(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(main)
            self.setWindowTitle("Trim to In / Out")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            lay = QtWidgets.QVBoxLayout(self)
            n = hi - lo + 1
            head = QtWidgets.QLabel(f"<b>{seq.label}</b><br>Keep frames <b>{seq.frames[lo]} – {seq.frames[hi]}</b>  "
                                    f"({n} of {len(seq)})" + ("" if main.play_range() else
                                                             "<br><span style='color:#e0a040'>No In / Out set – "
                                                             "set them first (I and O)</span>"))
            lay.addWidget(head)
            form = QtWidgets.QFormLayout()
            lay.addLayout(form)
            self.r_copy = self.r_move = self.r_fast = self.r_exact = None
            if is_video:
                self.r_fast = QtWidgets.QRadioButton("Fast – no re-encoding, the same quality; the cut lands on the "
                                                     "nearest key frame (may start a little earlier)")
                self.r_exact = QtWidgets.QRadioButton("Exact frames – encoded again (H.264, high quality)")
                (self.r_exact if s.value("trim_exact", "false") in (True, "true") else self.r_fast).setChecked(True)
                w = QtWidgets.QWidget()
                v = QtWidgets.QVBoxLayout(w)
                v.setContentsMargins(0, 0, 0, 0)
                v.addWidget(self.r_fast)
                v.addWidget(self.r_exact)
                form.addRow("Cut", w)
                base, ext = os.path.splitext(seq.paths[0])
                self.ed_out = QtWidgets.QLineEdit(f"{base}_{seq.frames[lo]}-{seq.frames[hi]}{ext}")
                row = QtWidgets.QHBoxLayout()
                row.addWidget(self.ed_out, 1)
                b = QtWidgets.QPushButton("Browse…")
                b.setAutoDefault(False)
                b.clicked.connect(self._browse_file)
                row.addWidget(b)
                form.addRow("Save as", row)
            else:
                self.r_copy = QtWidgets.QRadioButton("Copy the In / Out frames to a folder  (the originals stay)")
                self.r_move = QtWidgets.QRadioButton(f"Move the other {len(seq) - n} frames into \"{TRIM_DIR}\" next "
                                                     f"to them  (nothing deleted – Restore puts them back)")
                (self.r_move if s.value("trim_how", "copy") == "move" else self.r_copy).setChecked(True)
                w = QtWidgets.QWidget()
                v = QtWidgets.QVBoxLayout(w)
                v.setContentsMargins(0, 0, 0, 0)
                v.addWidget(self.r_copy)
                v.addWidget(self.r_move)
                form.addRow("How", w)
                default_dir = os.path.join(os.path.dirname(seq.paths[0]),
                                           f"trim_{seq.frames[lo]}-{seq.frames[hi]}")
                self.ed_dir = QtWidgets.QLineEdit(default_dir)
                row = QtWidgets.QHBoxLayout()
                row.addWidget(self.ed_dir, 1)
                self.btn_dir = QtWidgets.QPushButton("Browse…")
                self.btn_dir.setAutoDefault(False)
                self.btn_dir.clicked.connect(self._browse_dir)
                row.addWidget(self.btn_dir)
                self.lbl_dir = QtWidgets.QLabel("To folder")
                form.addRow(self.lbl_dir, row)
                nr = QtWidgets.QHBoxLayout()
                self.cb_num = QtWidgets.QComboBox()
                self.cb_num.addItem("Keep the frame numbers", "keep")
                self.cb_num.addItem("Number from 1", "one")
                self.cb_num.addItem("Number from …", "start")
                self.cb_num.setCurrentIndex(max(0, self.cb_num.findData(s.value("trim_num", "keep"))))
                self.sp_start = QtWidgets.QSpinBox()
                self.sp_start.setRange(0, 9999999)
                self.sp_start.setValue(int(s.value("trim_start", 1001)))
                nr.addWidget(self.cb_num)
                nr.addWidget(self.sp_start)
                nr.addStretch(1)
                self.lbl_num = QtWidgets.QLabel("Numbers")
                form.addRow(self.lbl_num, nr)
                for w_ in (self.r_copy, self.r_move):
                    w_.toggled.connect(self._update)
                self.cb_num.currentIndexChanged.connect(self._update)
                self.sp_start.valueChanged.connect(self._update)
                self.ed_dir.textChanged.connect(self._update)
            self.lbl_sum = QtWidgets.QLabel()
            self.lbl_sum.setWordWrap(True)
            self.lbl_sum.setStyleSheet("color:#aaa;")
            lay.addWidget(self.lbl_sum)
            bb = QtWidgets.QDialogButtonBox()
            self.btn_ok = bb.addButton("Trim", QtWidgets.QDialogButtonBox.AcceptRole)
            bb.addButton(QtWidgets.QDialogButtonBox.Cancel)
            self.rest = restorable(seq)
            if self.rest:
                b = bb.addButton(f"Restore {len(self.rest)} trimmed", QtWidgets.QDialogButtonBox.ActionRole)
                b.setToolTip(f"Move the frames from \"{TRIM_DIR}\" back next to the others")
                b.clicked.connect(self.restore)
            bb.accepted.connect(self.run)
            bb.rejected.connect(self.reject)
            lay.addWidget(bb)
            self.btn_ok.setEnabled(main.play_range() is not None)
            self.resize(640, 10)
            self._update()

        def _browse_dir(self):
            d = QtWidgets.QFileDialog.getExistingDirectory(self, "Copy to folder", self.ed_dir.text())
            if d:
                self.ed_dir.setText(d)

        def _browse_file(self):
            ext = os.path.splitext(seq.paths[0])[1]
            p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save video", self.ed_out.text(), f"Video (*{ext})")
            if p:
                self.ed_out.setText(p)

        def _update(self, *_):
            if is_video:
                fps = seq.video.fps or 30.0
                self.lbl_sum.setText(f"{(hi - lo + 1) / fps:.2f} s from {lo / fps:.2f} s. The original video stays.")
                return
            move = self.r_move.isChecked()
            for w_ in (self.ed_dir, self.btn_dir, self.lbl_dir, self.cb_num, self.lbl_num):
                w_.setEnabled(not move)
            self.sp_start.setVisible(self.cb_num.currentData() == "start")
            self.sp_start.setEnabled(not move)
            if move:
                k = len(outside(seq, lo, hi))
                self.lbl_sum.setText(f"{k} frame(s) go to {trimmed_dir(seq)}. The sequence then shows only "
                                     f"{seq.frames[lo]} – {seq.frames[hi]}.")
            else:
                pl = plan(seq, lo, hi, self.ed_dir.text().strip(), self.cb_num.currentData(), self.sp_start.value())
                a, b = os.path.basename(pl[0][1]), os.path.basename(pl[-1][1])
                clash = sum(1 for src, dst in pl if os.path.normcase(os.path.abspath(src)) ==
                            os.path.normcase(os.path.abspath(dst)))
                ex = sum(1 for _s, d in pl if os.path.exists(d))
                how = "as they are" if self.cb_num.currentData() == "keep" else "unchanged inside, numbered anew"
                self.lbl_sum.setText(f"{len(pl)} file(s) copied {how}: {a} … {b}" +
                                     ("\n⚠ That is the same folder and the same names – choose another folder."
                                      if clash else (f"\n⚠ {ex} file(s) there already – they will be replaced."
                                                     if ex else "")))
                self.btn_ok.setEnabled(main.play_range() is not None and not clash and bool(self.ed_dir.text()))

        # ---- do it ----
        def _progress(self, title, n):
            p = QtWidgets.QProgressDialog(title, "Cancel", 0, n, self)
            p.setWindowModality(QtCore.Qt.WindowModal)
            p.setMinimumDuration(300)
            return p

        def run(self):
            try:
                if is_video:
                    self._run_video()
                elif self.r_move.isChecked():
                    self._run_move()
                else:
                    self._run_copy()
            except Exception as e:                                    # noqa: BLE001
                QtWidgets.QMessageBox.warning(self, "Trim", f"Trim failed:\n{e}")

        def _run_copy(self):
            out = self.ed_dir.text().strip()
            s.setValue("trim_how", "copy")
            s.setValue("trim_num", self.cb_num.currentData())
            s.setValue("trim_start", self.sp_start.value())
            os.makedirs(out, exist_ok=True)
            pl = plan(seq, lo, hi, out, self.cb_num.currentData(), self.sp_start.value())
            prog = self._progress("Copying…", len(pl))
            done = 0
            for k, (src, dst) in enumerate(pl):
                if prog.wasCanceled():
                    break
                shutil.copy2(src, dst)
                done += 1
                prog.setValue(k + 1)
                QtWidgets.QApplication.processEvents()
            prog.close()
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle("Trim")
            box.setText(f"Copied {done} frame(s) to:\n{out}")
            b_open = box.addButton("Open the copy", QtWidgets.QMessageBox.ActionRole)
            b_dir = box.addButton("Show folder", QtWidgets.QMessageBox.ActionRole)
            box.addButton(QtWidgets.QMessageBox.Ok)
            box.exec()
            self.accept()
            if box.clickedButton() is b_open and done:
                main.open_path(pl[0][1])
            elif box.clickedButton() is b_dir:
                QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(out))

        def _run_move(self):
            s.setValue("trim_how", "move")
            files = outside(seq, lo, hi)
            if not files:
                self.accept()
                return
            d = trimmed_dir(seq)
            os.makedirs(d, exist_ok=True)
            prog = self._progress("Moving…", len(files))
            moved = 0
            for k, f in enumerate(files):
                if prog.wasCanceled():
                    break
                shutil.move(f, os.path.join(d, os.path.basename(f)))
                moved += 1
                prog.setValue(k + 1)
                QtWidgets.QApplication.processEvents()
            prog.close()
            keep = seq.paths[lo]
            self.accept()
            main.clear_in_out() if hasattr(main, "clear_in_out") else None
            main.open_path(keep)
            main.statusBar().showMessage(f"Trimmed: {moved} frame(s) moved to {TRIM_DIR} – Trim ▸ Restore puts "
                                         f"them back", 6000)

        def restore(self):
            back = 0
            here = os.path.dirname(seq.paths[0])
            for f in self.rest:
                dst = os.path.join(here, os.path.basename(f))
                if not os.path.exists(dst):
                    shutil.move(f, dst)
                    back += 1
            try:
                d = trimmed_dir(seq)
                if not os.listdir(d):
                    os.rmdir(d)
            except OSError:
                pass
            self.accept()
            main.open_path(seq.paths[main.cur] if main.cur < len(seq.paths) else seq.paths[0])
            main.statusBar().showMessage(f"Restored {back} frame(s)", 4000)

        def _run_video(self):
            import video_export as vx
            exe = vx.ffmpeg_exe()
            if not exe:
                raise IOError("ffmpeg was not found – run install.bat again")
            out = self.ed_out.text().strip()
            if os.path.normcase(os.path.abspath(out)) == os.path.normcase(os.path.abspath(seq.paths[0])):
                raise IOError("That is the original video – choose another name")
            exact = self.r_exact.isChecked()
            s.setValue("trim_exact", exact)
            fps = seq.video.fps or 30.0
            t0, t1 = lo / fps, (hi + 1) / fps
            err = []
            th = threading.Thread(target=lambda: self._cut(vx, exe, t0, t1, out, exact, err), daemon=True)
            th.start()
            prog = QtWidgets.QProgressDialog("Cutting the video…", None, 0, 0, self)
            prog.setWindowModality(QtCore.Qt.WindowModal)
            prog.setMinimumDuration(200)
            while th.is_alive():
                QtWidgets.QApplication.processEvents()
                th.join(0.05)
            prog.close()
            if err:
                raise IOError(err[0])
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle("Trim")
            box.setText(f"Saved {os.path.basename(out)}\n{t1 - t0:.2f} s" + ("" if exact else
                                                                          " (cut at key frames, not re-encoded)"))
            b_open = box.addButton("Open it", QtWidgets.QMessageBox.ActionRole)
            box.addButton(QtWidgets.QMessageBox.Ok)
            box.exec()
            self.accept()
            if box.clickedButton() is b_open:
                main.open_path(out)

        @staticmethod
        def _cut(vx, exe, t0, t1, out, exact, err):
            try:
                video_cut(exe, seq.paths[0], t0, t1, out, exact)
            except Exception as e:                                    # noqa: BLE001
                err.append(str(e))

    return TrimDialog()
