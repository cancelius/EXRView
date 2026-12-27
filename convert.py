"""Convert a whole folder of 3D models to another format, in one go: the same pivot, units and axes for
every file, optionally the simple fixes from Check model; a report of what worked."""
import os
import time

import numpy as np

import model3d
import model_export

PIVOT_CHOICES = [("keep", "Keep them (as in each file)"),
                 ("drop", "Drop to origin – the model's base at 0, 0, 0 (like Ctrl+B)"),
                 ("bottom", "Each object: bottom (centre of its base)"),
                 ("center", "Each object: centre"),
                 ("top", "Each object: top"),
                 ("origin", "Each object: world origin (0, 0, 0)")]
UNIT_CHOICES = [("file", "From the file (centimetres when it says nothing)")] + \
               [(name, f"The files are in {name}") for name, _v in model3d.UNIT_CHOICES]


def find_models(folder, subfolders=True, exts=None):
    exts = exts or model3d.MODEL_EXTS
    out = []
    if subfolders:
        for root, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if not d.endswith("_textures") and not d.startswith("."))
            out += [os.path.join(root, f) for f in sorted(files) if os.path.splitext(f)[1].lower() in exts]
    else:
        out = [os.path.join(folder, f) for f in sorted(os.listdir(folder))
               if os.path.splitext(f)[1].lower() in exts and os.path.isfile(os.path.join(folder, f))]
    return out


def convert_one(src, dst, opts):
    """Load src, apply the options, write dst. Returns a short note (what was done)."""
    m = model3d.load_model(src)
    z_up = m.up_axis == "Z"
    unit = opts.get("units", "file")
    mpu = dict(model3d.UNIT_CHOICES)[unit] if unit != "file" else (m.mpu or 0.01)
    by = {}
    for k, me in enumerate(m.meshes):
        by.setdefault((me.name or "").strip() or f"Mesh {k + 1}", []).append(k)
    groups = [(n, ix) for n, ix in by.items()]
    notes = []
    if opts.get("fix"):
        import meshfix
        counts = meshfix.run(m.meshes, ["degenerate", "duplicate", "unused"])
        txt = meshfix.summary(counts)
        if any(counts.values()):
            notes.append("fixed: " + txt)
    piv = opts.get("pivot", "keep")
    pivots = {}
    if piv == "drop":
        base = model_export.anchor(m.meshes, "bottom", z_up)
        model_export.move_meshes(m.meshes, -base)
        for me in m.meshes:
            me.node_pivot = np.zeros(3)
        pivots = {n: np.zeros(3) for n, _ix in groups}
        notes.append("dropped to the origin")
    elif piv == "keep":
        pivots = {n: model_export.original_pivot([m.meshes[i] for i in ix]) for n, ix in groups}
    else:
        for n, ix in groups:
            ms = [m.meshes[i] for i in ix]
            pivots[n] = np.zeros(3) if piv == "origin" else model_export.anchor(ms, piv, z_up)
    objs = [model_export.Obj(n, [m.meshes[i] for i in ix]) for n, ix in groups]
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    fa = opts.get("fbx_axes", "z_cm")
    model_export.export(dst, m, objs, z_up, mpu, at_origin=opts.get("at_origin", False), pivots=pivots,
                        fbx_z_up=fa.startswith("z"), fbx_metres=fa.endswith("_m"))
    tris = sum(len(me.indices) // 3 for me in m.meshes)
    notes.insert(0, f"{len(objs)} object(s), " + f"{tris:,} triangles".replace(",", " "))
    if unit == "file" and not m.mpu:
        notes.append("units not in the file: taken as cm")
    return ", ".join(notes)


def make_dialog(main, QtCore, QtWidgets, QtGui):
    s = main.settings

    class ConvertDialog(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(main)
            self.setWindowTitle("Convert a folder of 3D models")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            self.running = False
            self.cancel = False
            lay = QtWidgets.QVBoxLayout(self)
            form = QtWidgets.QFormLayout()
            row = QtWidgets.QHBoxLayout()
            start = s.value("conv_src", "")
            if not start and main.viewer.model is not None:
                start = os.path.dirname(main.viewer.model.path)
            self.ed_src = QtWidgets.QLineEdit(start)
            self.ed_src.textChanged.connect(self._update)
            b = QtWidgets.QPushButton("Browse…")
            b.clicked.connect(self._browse_src)
            row.addWidget(self.ed_src, 1)
            row.addWidget(b)
            form.addRow("Folder", row)
            self.ck_sub = QtWidgets.QCheckBox("With subfolders (the same folders are made in the output)")
            self.ck_sub.setChecked(s.value("conv_sub", "true") in (True, "true"))
            self.ck_sub.toggled.connect(self._update)
            form.addRow("", self.ck_sub)
            tr = QtWidgets.QHBoxLayout()
            self.ck_types = {}
            saved = str(s.value("conv_types", "obj,fbx,glb,usd")).split(",")
            for key, label, exts in (("obj", "OBJ", (".obj",)), ("fbx", "FBX", (".fbx",)),
                                     ("glb", "GLB / glTF", (".glb", ".gltf")),
                                     ("usd", "USD", (".usd", ".usda", ".usdc", ".usdz")),
                                     ("other", "Other (DAE, 3DS, PLY, STL …)", None)):
                ck = QtWidgets.QCheckBox(label)
                ck.setChecked(key in saved)
                ck.toggled.connect(self._update)
                self.ck_types[key] = (ck, exts)
                tr.addWidget(ck)
            tr.addStretch(1)
            form.addRow("Convert", tr)
            self.cb_fmt = QtWidgets.QComboBox()
            for label, ext in model_export.FORMATS:
                self.cb_fmt.addItem(f"{label}   ({ext})", ext)
            self.cb_fmt.setCurrentIndex(max(0, self.cb_fmt.findData(s.value("conv_fmt", ".glb"))))
            self.cb_fmt.currentIndexChanged.connect(self._update)
            form.addRow("To", self.cb_fmt)
            self.cb_fbx = QtWidgets.QComboBox()
            for label, data in (("Z up, centimetres – 3ds Max, Unreal", "z_cm"), ("Z up, metres – Blender", "z_m"),
                                ("Y up, centimetres – Maya", "y_cm"), ("Y up, metres – Unity", "y_m")):
                self.cb_fbx.addItem(label, data)
            self.cb_fbx.setCurrentIndex(max(0, self.cb_fbx.findData(s.value("conv_fbx", "z_cm"))))
            self.lb_fbx = QtWidgets.QLabel("FBX for")
            form.addRow(self.lb_fbx, self.cb_fbx)
            self.cb_piv = QtWidgets.QComboBox()
            for key, label in PIVOT_CHOICES:
                self.cb_piv.addItem(label, key)
            self.cb_piv.setCurrentIndex(max(0, self.cb_piv.findData(s.value("conv_piv", "keep"))))
            form.addRow("Pivots", self.cb_piv)
            self.ck_origin = QtWidgets.QCheckBox("Put each object at 0, 0, 0 (its pivot at the origin)")
            self.ck_origin.setChecked(s.value("conv_origin", "false") in (True, "true"))
            form.addRow("", self.ck_origin)
            self.cb_units = QtWidgets.QComboBox()
            for key, label in UNIT_CHOICES:
                self.cb_units.addItem(label, key)
            self.cb_units.setCurrentIndex(max(0, self.cb_units.findData(s.value("conv_units", "file"))))
            form.addRow("Units", self.cb_units)
            self.ck_fix = QtWidgets.QCheckBox("Fix simple problems: degenerate and duplicate faces, unused vertices")
            self.ck_fix.setChecked(s.value("conv_fix", "false") in (True, "true"))
            form.addRow("", self.ck_fix)
            row = QtWidgets.QHBoxLayout()
            self.ed_dst = QtWidgets.QLineEdit(s.value("conv_dst", ""))
            self.ed_dst.setPlaceholderText("(a folder next to it: <folder>_converted)")
            b = QtWidgets.QPushButton("Browse…")
            b.clicked.connect(self._browse_dst)
            row.addWidget(self.ed_dst, 1)
            row.addWidget(b)
            form.addRow("Save to", row)
            self.cb_exist = QtWidgets.QComboBox()
            self.cb_exist.addItem("Skip files that are already there", "skip")
            self.cb_exist.addItem("Replace them", "replace")
            self.cb_exist.setCurrentIndex(max(0, self.cb_exist.findData(s.value("conv_exist", "skip"))))
            form.addRow("If the file exists", self.cb_exist)
            lay.addLayout(form)
            self.lbl = QtWidgets.QLabel()
            self.lbl.setStyleSheet("color:#aaa;")
            self.lbl.setWordWrap(True)
            lay.addWidget(self.lbl)
            self.bar = QtWidgets.QProgressBar()
            self.bar.hide()
            lay.addWidget(self.bar)
            self.log = QtWidgets.QPlainTextEdit()
            self.log.setReadOnly(True)
            self.log.setMinimumHeight(140)
            self.log.hide()
            lay.addWidget(self.log, 1)
            bb = QtWidgets.QDialogButtonBox()
            self.btn_go = bb.addButton("Convert", QtWidgets.QDialogButtonBox.AcceptRole)
            self.btn_open = bb.addButton("Open the folder", QtWidgets.QDialogButtonBox.ActionRole)
            self.btn_open.hide()
            self.btn_close = bb.addButton(QtWidgets.QDialogButtonBox.Close)
            self.btn_go.clicked.connect(self._go)
            self.btn_open.clicked.connect(self._open_out)
            self.btn_close.clicked.connect(self._close)
            lay.addWidget(bb)
            self.resize(640, 10)
            self._update()

        # ---- choices
        def _exts(self):
            exts = set()
            for key, (ck, ex) in self.ck_types.items():
                if ck.isChecked():
                    if ex is None:
                        exts |= set(model3d.MODEL_EXTS) - {".obj", ".fbx", ".glb", ".gltf", ".usd", ".usda",
                                                            ".usdc", ".usdz"}
                    else:
                        exts |= set(ex)
            return exts

        def _files(self):
            src = self.ed_src.text().strip()
            if not src or not os.path.isdir(src):
                return []
            return find_models(src, self.ck_sub.isChecked(), self._exts())

        def _out_dir(self):
            d = self.ed_dst.text().strip()
            src = self.ed_src.text().strip().rstrip("/\\")
            return d or (src + "_converted")

        def _update(self, *_):
            ext = self.cb_fmt.currentData()
            self.cb_fbx.setVisible(ext == ".fbx")
            self.lb_fbx.setVisible(ext == ".fbx")
            files = self._files()
            same = sum(1 for f in files if os.path.splitext(f)[1].lower() == ext)
            src = self.ed_src.text().strip()
            if not src or not os.path.isdir(src):
                self.lbl.setText("Choose a folder with 3D models.")
            else:
                self.lbl.setText(f"{len(files)} model file(s) found" + (f" ({same} already {ext} – written again "
                                                                         "with the options)" if same else "")
                                 + f".  Output: {self._out_dir()}")
            self.btn_go.setEnabled(bool(files) and not self.running)

        def _browse_src(self):
            d = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder with 3D models", self.ed_src.text())
            if d:
                self.ed_src.setText(d)

        def _browse_dst(self):
            d = QtWidgets.QFileDialog.getExistingDirectory(self, "Save the converted models to", self._out_dir())
            if d:
                self.ed_dst.setText(d)

        def _open_out(self):
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(self._out_dir()))

        def _close(self):
            if self.running:
                self.cancel = True
                return
            self.reject()

        def closeEvent(self, e):
            if self.running:
                self.cancel = True
                e.ignore()
                return
            super().closeEvent(e)

        def _save(self):
            s.setValue("conv_src", self.ed_src.text().strip())
            s.setValue("conv_dst", self.ed_dst.text().strip())
            s.setValue("conv_sub", self.ck_sub.isChecked())
            s.setValue("conv_types", ",".join(k for k, (ck, _e) in self.ck_types.items() if ck.isChecked()))
            s.setValue("conv_fmt", self.cb_fmt.currentData())
            s.setValue("conv_fbx", self.cb_fbx.currentData())
            s.setValue("conv_piv", self.cb_piv.currentData())
            s.setValue("conv_origin", self.ck_origin.isChecked())
            s.setValue("conv_units", self.cb_units.currentData())
            s.setValue("conv_fix", self.ck_fix.isChecked())
            s.setValue("conv_exist", self.cb_exist.currentData())

        # ---- the work
        def _go(self):
            files = self._files()
            if not files:
                return
            self._save()
            src = self.ed_src.text().strip()
            out = self._out_dir()
            ext = self.cb_fmt.currentData()
            if os.path.normcase(os.path.abspath(out)) == os.path.normcase(os.path.abspath(src)) and \
                    any(os.path.splitext(f)[1].lower() == ext for f in files):
                QtWidgets.QMessageBox.warning(self, self.windowTitle(),
                                              "The output folder is the same as the source and some files are "
                                              f"already {ext} – they would be overwritten. Choose another folder.")
                return
            opts = {"pivot": self.cb_piv.currentData(), "units": self.cb_units.currentData(),
                    "fix": self.ck_fix.isChecked(), "fbx_axes": self.cb_fbx.currentData(),
                    "at_origin": self.ck_origin.isChecked()}
            skip = self.cb_exist.currentData() == "skip"
            self.running, self.cancel = True, False
            self.btn_go.setEnabled(False)
            self.btn_close.setText("Stop")
            self.bar.setRange(0, len(files))
            self.bar.setValue(0)
            self.bar.show()
            self.log.clear()
            self.log.show()
            self.btn_open.hide()
            self.resize(self.width(), max(self.height(), 560))
            old_max = model3d.MAX_TEXTURE
            model3d.MAX_TEXTURE = 1 << 15                   # full-size textures: they are copied, not shown
            ok, failed, skipped = [], [], []
            report = [f"EXR View – convert a folder of 3D models   {time.strftime('%Y-%m-%d %H:%M')}",
                      f"From: {src}", f"To:   {out}  ({ext})",
                      f"Pivots: {dict(PIVOT_CHOICES)[opts['pivot']]}; units: {dict(UNIT_CHOICES)[opts['units']]}"
                      + ("; fixes on" if opts["fix"] else ""), ""]
            t0 = time.time()
            try:
                for k, f in enumerate(files):
                    if self.cancel:
                        break
                    rel = os.path.relpath(f, src)
                    dst = os.path.join(out, os.path.splitext(rel)[0] + ext)
                    self.bar.setFormat(f"{k + 1} / {len(files)}  –  {os.path.basename(f)}")
                    QtWidgets.QApplication.processEvents()
                    if skip and os.path.exists(dst):
                        skipped.append(rel)
                        line = f"– {rel}: skipped (already there)"
                    else:
                        try:
                            note = convert_one(f, dst, opts)
                            ok.append(rel)
                            line = f"✓ {rel} → {os.path.relpath(dst, out)}   ({note})"
                        except Exception as ex:             # noqa: BLE001
                            failed.append(rel)
                            line = f"✗ {rel}: {ex}"
                    self.log.appendPlainText(line)
                    report.append(line)
                    self.bar.setValue(k + 1)
                    QtWidgets.QApplication.processEvents()
            finally:
                model3d.MAX_TEXTURE = old_max
                self.running = False
                self.btn_close.setText("Close")
            took = time.time() - t0
            summary = (f"{len(ok)} converted, {len(failed)} failed, {len(skipped)} skipped"
                       + (" – stopped" if self.cancel else "") + f"  ({took:.0f} s)")
            report += ["", summary]
            self.log.appendPlainText("")
            self.log.appendPlainText(summary)
            if ok or failed:
                try:
                    os.makedirs(out, exist_ok=True)
                    with open(os.path.join(out, "convert_report.txt"), "w", encoding="utf-8") as fh:
                        fh.write("\n".join(report) + "\n")
                    self.log.appendPlainText(f"Report: {os.path.join(out, 'convert_report.txt')}")
                except OSError:
                    pass
            self.bar.setFormat(summary)
            self.btn_open.setVisible(os.path.isdir(out))
            self.btn_go.setEnabled(True)
            main.statusBar().showMessage("Convert: " + summary, 10000)

    return ConvertDialog()
