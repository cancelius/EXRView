"""Contact sheet: one picture with small copies of the frames of a sequence in a grid, each with its frame
number – to see a whole shot at a glance, or send it for review."""
import concurrent.futures as cf
import datetime
import os

import numpy as np

import imgutil


def pick_frames(n, how, count, step, rng=None):
    a, b = (rng if rng else (0, n - 1))
    idx = list(range(a, b + 1))
    if how == "every":
        return idx[::max(1, int(step))]
    if how == "count":
        k = max(1, min(int(count), len(idx)))
        if k == 1:
            return [idx[len(idx) // 2]]
        return [idx[int(round(j * (len(idx) - 1) / (k - 1)))] for j in range(k)]
    return idx


def make_dialog(main, QtCore, QtWidgets, QtGui):
    import exporter
    s = main.settings

    class ContactSheetDialog(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(main)
            self.setWindowTitle("Contact sheet")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            self.image = None
            lay = QtWidgets.QHBoxLayout(self)
            left = QtWidgets.QVBoxLayout()
            form = QtWidgets.QFormLayout()
            self.cb_range = QtWidgets.QComboBox()
            self.cb_range.addItem("Whole sequence", "all")
            self.cb_range.addItem("In / Out", "inout")
            if main.play_range() is None:
                self.cb_range.model().item(1).setEnabled(False)
                self.cb_range.setItemText(1, "In / Out (not set)")
            else:
                self.cb_range.setCurrentIndex(1)
            form.addRow("From", self.cb_range)
            row = QtWidgets.QHBoxLayout()
            self.cb_how = QtWidgets.QComboBox()
            self.cb_how.addItem("A number of frames, evenly spread", "count")
            self.cb_how.addItem("Every n-th frame", "every")
            self.cb_how.addItem("Every frame", "all")
            self.cb_how.setCurrentIndex(max(0, self.cb_how.findData(s.value("cs_how", "count"))))
            self.sp_count = QtWidgets.QSpinBox()
            self.sp_count.setRange(1, 400)
            self.sp_count.setValue(int(s.value("cs_count", 24)))
            self.sp_count.setPrefix("")
            row.addWidget(self.cb_how, 1)
            row.addWidget(self.sp_count)
            form.addRow("Frames", row)
            self.sp_cols = QtWidgets.QSpinBox()
            self.sp_cols.setRange(1, 20)
            self.sp_cols.setValue(int(s.value("cs_cols", 6)))
            form.addRow("Columns", self.sp_cols)
            self.sp_w = QtWidgets.QSpinBox()
            self.sp_w.setRange(64, 1920)
            self.sp_w.setSingleStep(32)
            self.sp_w.setSuffix(" px")
            self.sp_w.setValue(int(s.value("cs_w", 320)))
            form.addRow("Picture width", self.sp_w)
            self.ck_num = QtWidgets.QCheckBox("Frame number")
            self.ck_num.setChecked(s.value("cs_num", "true") in (True, "true"))
            self.ck_file = QtWidgets.QCheckBox("File name")
            self.ck_file.setChecked(s.value("cs_file", "false") in (True, "true"))
            self.ck_tc = QtWidgets.QCheckBox("Timecode")
            self.ck_tc.setChecked(s.value("cs_tc", "false") in (True, "true"))
            self.ck_notes = QtWidgets.QCheckBox("Notes")
            self.ck_notes.setToolTip("The frame's notes (from the Notes window) in yellow under the picture")
            self.ck_notes.setChecked(s.value("cs_notes", "true") in (True, "true"))
            self.ck_shapes = QtWidgets.QCheckBox("Shapes")
            self.ck_shapes.setToolTip("The drawn rectangles, arrows and texts (the Draw button) on the pictures")
            self.ck_shapes.setChecked(s.value("cs_shapes", "true") in (True, "true"))
            self.ck_shapes.setEnabled(bool(getattr(main, "shapes", None)))
            r2 = QtWidgets.QHBoxLayout()
            for w in (self.ck_num, self.ck_tc, self.ck_file, self.ck_notes, self.ck_shapes):
                r2.addWidget(w)
            form.addRow("Under each", r2)
            self.ed_title = QtWidgets.QLineEdit()            # empty: the sequence name
            self.ed_title.setPlaceholderText(main.seq.label if main.seq is not None else "")
            form.addRow("Title", self.ed_title)
            self.ck_head = QtWidgets.QCheckBox("Header: title, frames, date, view settings")
            self.ck_head.setChecked(s.value("cs_head", "true") in (True, "true"))
            form.addRow("", self.ck_head)
            self.cb_bg = QtWidgets.QComboBox()
            for name, col in (("Dark", "#1c1c1e"), ("Black", "#000000"), ("Grey", "#505055"), ("White", "#ffffff")):
                self.cb_bg.addItem(name, col)
            self.cb_bg.setCurrentIndex(max(0, self.cb_bg.findData(s.value("cs_bg", "#1c1c1e"))))
            form.addRow("Background", self.cb_bg)
            left.addLayout(form)
            note = QtWidgets.QLabel("The frames as seen on screen: view, exposure, gamma, grade and channel.")
            note.setWordWrap(True)
            note.setStyleSheet("color:#999;")
            left.addWidget(note)
            self.bar = QtWidgets.QProgressBar()
            self.bar.hide()
            left.addWidget(self.bar)
            self.lbl = QtWidgets.QLabel()
            self.lbl.setStyleSheet("color:#aaa;")
            self.lbl.setWordWrap(True)
            left.addWidget(self.lbl)
            left.addStretch(1)
            bb = QtWidgets.QDialogButtonBox()
            self.btn_make = bb.addButton("Make", QtWidgets.QDialogButtonBox.ActionRole)
            self.btn_save = bb.addButton("Save…", QtWidgets.QDialogButtonBox.AcceptRole)
            self.btn_copy = bb.addButton("Copy", QtWidgets.QDialogButtonBox.ActionRole)
            bb.addButton(QtWidgets.QDialogButtonBox.Close).clicked.connect(self.close)
            self.btn_make.clicked.connect(self.make)
            self.btn_save.clicked.connect(self.save)
            self.btn_copy.clicked.connect(self.copy)
            left.addWidget(bb)
            lay.addLayout(left, 0)
            self.view = QtWidgets.QLabel("Making…")
            self.view.setAlignment(QtCore.Qt.AlignCenter)
            self.view.setMinimumSize(420, 360)
            self.view.setStyleSheet("background:#111; color:#888;")
            lay.addWidget(self.view, 1)
            self.cb_how.currentIndexChanged.connect(self._how_changed)
            self._how_changed()
            self.resize(1100, 640)
            # every change makes the sheet again (a moment later, so typing does not start it each letter)
            self._timer = QtCore.QTimer(self)
            self._timer.setSingleShot(True)
            self._timer.setInterval(500)
            self._timer.timeout.connect(self.make)
            for w in (self.cb_range, self.cb_how, self.cb_bg):
                w.currentIndexChanged.connect(self._timer.start)
            for w in (self.sp_count, self.sp_cols, self.sp_w):
                w.valueChanged.connect(self._timer.start)
            for w in (self.ck_num, self.ck_file, self.ck_tc, self.ck_head, self.ck_notes, self.ck_shapes):
                w.toggled.connect(self._timer.start)
            self.ed_title.textChanged.connect(self._timer.start)
            self.btn_make.setText("Make again")
            self.btn_make.setToolTip("The sheet is made again by itself after every change; this re-reads the frames")
            QtCore.QTimer.singleShot(50, self.make)

        def _how_changed(self, *_):
            how = self.cb_how.currentData()
            self.sp_count.setVisible(how != "all")
            self.sp_count.setToolTip("How many frames" if how == "count" else "Take every n-th frame")
            self.sp_count.setPrefix("" if how == "count" else "every ")

        def _indices(self):
            seq = main.seq
            rng = main.play_range() if self.cb_range.currentData() == "inout" else None
            return pick_frames(len(seq), self.cb_how.currentData(), self.sp_count.value(), self.sp_count.value(), rng)

        def _opts(self):
            o = exporter.ExportOptions()
            o.as_seen, o.alpha, o.fmt = True, False, "PNG"
            o.seq = main.seq
            o.layer = main.cache.layer
            o.mode = main.cb_mode.currentIndex()
            o.gain, o.gamma, o.chan = main.viewer.gain, main.viewer.gamma, main.viewer.chan
            o.eye = main.viewer.eye
            o.flip_g = bool(main.viewer.flip_g)
            if self.ck_shapes.isChecked() and getattr(main, "shapes", None):
                import copy
                o.shapes = copy.deepcopy(main.shapes)
            o.grade = main.grade.copy() if (main.grade.active() and main.packing is None) else None
            if o.mode == 4:
                if main.ocio.available:
                    o.ocio = (main.ocio, main.cb_in.currentText(), main.cb_disp.currentText(),
                              main.cb_view.currentText())
                else:
                    o.mode = 1
            fd = main.viewer.frame
            fw = fd.full_width if fd is not None else 2048
            tw = self.sp_w.value()
            o.scale = 1
            while fw / (o.scale * 2) >= tw and o.scale < 8:      # read small: quicker
                o.scale *= 2
            return o

        def _save_settings(self):
            for k, v in (("cs_how", self.cb_how.currentData()), ("cs_count", self.sp_count.value()),
                         ("cs_cols", self.sp_cols.value()), ("cs_w", self.sp_w.value()),
                         ("cs_num", self.ck_num.isChecked()), ("cs_file", self.ck_file.isChecked()),
                         ("cs_tc", self.ck_tc.isChecked()), ("cs_notes", self.ck_notes.isChecked()), ("cs_shapes", self.ck_shapes.isChecked()),
                         ("cs_head", self.ck_head.isChecked()), ("cs_bg", self.cb_bg.currentData())):
                s.setValue(k, v)

        def make(self):
            seq = main.seq
            if seq is None or main.viewer.model is not None:
                self.lbl.setText("Open a sequence first.")
                return
            self._save_settings()
            idx = self._indices()
            if len(idx) > 400:
                idx = pick_frames(len(idx), "count", 400, 1, (idx[0], idx[-1]))
            o = self._opts()
            proc = exporter._Processor(o)
            tw = self.sp_w.value()
            thumbs = {}
            self.bar.setRange(0, len(idx))
            self.bar.show()
            self.btn_make.setEnabled(False)
            workers = max(1, min(8, int(main.sp_workers.value())))

            def work(i):
                out, _n = proc.process(i, o.layer)
                a = np.clip(out[:, :, :3], 0, 1)
                h, w = a.shape[:2]
                th = max(1, int(round(h * tw / w)))
                return i, (imgutil.resize(a, tw, th) * 255 + 0.5).astype(np.uint8)
            done = 0
            with cf.ThreadPoolExecutor(workers) as ex:
                for fut in [ex.submit(work, i) for i in idx]:
                    try:
                        i, img = fut.result()
                        thumbs[i] = img
                    except Exception:                       # noqa: BLE001
                        pass
                    done += 1
                    self.bar.setValue(done)
                    QtWidgets.QApplication.processEvents()
            self.bar.hide()
            self.btn_make.setEnabled(True)
            if not thumbs:
                self.lbl.setText("No frames could be read.")
                return
            self.image = self._compose(idx, thumbs)
            self._show()
            self.lbl.setText(f"{len(thumbs)} frame(s), {self.image.width()} × {self.image.height()} px")

        def _compose(self, idx, thumbs):
            seq = main.seq
            cols = self.sp_cols.value()
            tw = self.sp_w.value()
            th = max(t.shape[0] for t in thumbs.values())
            gap = max(6, tw // 30)
            fpx = max(10, tw // 18)
            notes_by = {}
            if self.ck_notes.isChecked():
                for n in getattr(main, "notes", []):
                    notes_by.setdefault(n["frame"], []).append(n)
            note_lines = max((len(notes_by.get(seq.frames[i], [])) for i in idx), default=0)
            note_lines = min(note_lines, 3)
            lab_lines = sum(1 for c in (self.ck_num.isChecked() or self.ck_tc.isChecked(), self.ck_file.isChecked()) if c)
            lab_lines += note_lines
            lab_h = int(lab_lines * fpx * 1.5) + (4 if lab_lines else 0)
            rows = (len(idx) + cols - 1) // cols
            head_h = int(fpx * 4.2) if self.ck_head.isChecked() else 0
            W = cols * tw + (cols + 1) * gap
            H = head_h + rows * (th + lab_h) + (rows + 1) * gap
            bg = QtGui.QColor(self.cb_bg.currentData())
            light = bg.lightness() > 140
            fg = QtGui.QColor(30, 30, 30) if light else QtGui.QColor(225, 225, 225)
            sub = QtGui.QColor(90, 90, 90) if light else QtGui.QColor(150, 150, 150)
            img = QtGui.QImage(W, H, QtGui.QImage.Format_RGB888)
            img.fill(bg)
            p = QtGui.QPainter(img)
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            p.setRenderHint(QtGui.QPainter.TextAntialiasing)
            f = QtGui.QFont(main.font().family())
            if head_h:
                title = self.ed_title.text().strip() or seq.label
                f.setPixelSize(int(fpx * 1.6))
                f.setBold(True)
                p.setFont(f)
                p.setPen(fg)
                p.drawText(QtCore.QRectF(gap, gap * 0.6, W - 2 * gap, fpx * 2), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
                           title)
                f.setPixelSize(int(fpx * 0.95))
                f.setBold(False)
                p.setFont(f)
                p.setPen(sub)
                fr = [seq.frames[i] for i in idx]
                info = (f"{len(idx)} of {len(seq)} frames ({fr[0]}–{fr[-1]})   ·   "
                        f"{main.cb_mode.currentText()}, exposure {main.sl_exp.value() / 10:+.1f}, gamma "
                        f"{main.sp_gamma.value():.2f}" + (", grade on" if main.grade.active() else "")
                        + f"   ·   {datetime.date.today().isoformat()}   ·   EXR View")
                p.drawText(QtCore.QRectF(gap, gap * 0.6 + fpx * 2, W - 2 * gap, fpx * 1.6),
                           QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, info)
            f.setPixelSize(fpx)
            p.setFont(f)
            import burnin
            for k, i in enumerate(idx):
                t = thumbs.get(i)
                r, c = divmod(k, cols)
                x = gap + c * (tw + gap)
                y = head_h + gap + r * (th + lab_h + gap)
                if t is not None:
                    a = np.ascontiguousarray(t)
                    qi = QtGui.QImage(a.data, a.shape[1], a.shape[0], a.shape[1] * 3, QtGui.QImage.Format_RGB888)
                    p.drawImage(QtCore.QPointF(x, y + (th - a.shape[0]) / 2), qi)
                if not lab_lines:
                    continue
                ly = y + th + 2
                p.setPen(fg)
                parts = []
                if self.ck_num.isChecked():
                    parts.append(str(seq.frames[i]))
                if self.ck_tc.isChecked():
                    parts.append(burnin.timecode(i, main.sp_fps.value()))
                if parts:
                    p.drawText(QtCore.QRectF(x, ly, tw, fpx * 1.5), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
                               "   ".join(parts))
                    ly += fpx * 1.5
                if self.ck_file.isChecked():
                    p.setPen(sub)
                    name = os.path.basename(seq.paths[i])
                    name = p.fontMetrics().elidedText(name, QtCore.Qt.ElideMiddle, tw)
                    p.drawText(QtCore.QRectF(x, ly, tw, fpx * 1.5), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, name)
                    ly += fpx * 1.5
                for n in notes_by.get(seq.frames[i], [])[:3]:
                    p.setPen(QtGui.QColor(150, 120, 0) if light else QtGui.QColor(255, 216, 74))
                    txt = ("✓ " if n["done"] else "• ") + n["text"].replace("\n", " ")
                    txt = p.fontMetrics().elidedText(txt, QtCore.Qt.ElideRight, tw)
                    p.drawText(QtCore.QRectF(x, ly, tw, fpx * 1.5), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, txt)
                    ly += fpx * 1.5
            p.end()
            return img

        def _show(self):
            if self.image is None:
                return
            pm = QtGui.QPixmap.fromImage(self.image)
            self.view.setPixmap(pm.scaled(self.view.size(), QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))

        def resizeEvent(self, e):
            super().resizeEvent(e)
            self._show()

        def save(self):
            if self.image is None:
                self.make()
                if self.image is None:
                    return
            seq = main.seq
            start = os.path.join(s.value("cs_dir", "") or os.path.dirname(seq.paths[0]),
                                 (seq.label.replace("#", "").strip("._ ") or "sheet") + "_contact_sheet.png")
            p, _f = QtWidgets.QFileDialog.getSaveFileName(self, "Save contact sheet", start,
                                                          "PNG (*.png);;JPEG (*.jpg)")
            if not p:
                return
            s.setValue("cs_dir", os.path.dirname(p))
            ok = self.image.save(p, quality=92)
            self.lbl.setText(("Saved: " if ok else "Could not save: ") + p)

        def copy(self):
            if self.image is None:
                self.make()
            if self.image is not None:
                QtGui.QGuiApplication.clipboard().setImage(self.image)
                self.lbl.setText("Copied – paste it into a mail, chat or document")

    return ContactSheetDialog()
