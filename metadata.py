"""Metadata: everything written in the header of an image file (EXR attributes: Unreal camera, sequence, render
time …), searchable, compared across the frames of the sequence, and chosen fields shown over the picture."""
import os
import threading

import OpenImageIO as oiio

HIDDEN = ("oiio:RowsPerChunk", "oiio:subimages")
STANDARD = ("compression", "PixelAspectRatio", "screenWindowCenter", "screenWindowWidth", "openexr:lineOrder",
            "chromaticities", "oiio:ColorSpace", "DateTime", "dataWindow", "displayWindow", "oiio:BitsPerSample",
            "Orientation", "XResolution", "YResolution", "ResolutionUnit", "Software", "Copyright",
            "ImageDescription", "Artist", "capDate", "utcOffset", "owner", "comments")

_cache = {}
_lock = threading.Lock()


def _fmt_num(x):
    if isinstance(x, float):
        if x == int(x) and abs(x) < 1e15:
            return str(int(x)) if abs(x) >= 1 or x == 0 else f"{x:g}"
        return f"{x:.6g}"
    return str(x)


def fmt_value(v, tname=""):
    if isinstance(v, (tuple, list)):
        vals = [_fmt_num(x) for x in v]
        if len(vals) == 16 and "matrix" in tname:
            return "\n".join("  ".join(vals[r * 4:r * 4 + 4]) for r in range(4))
        if len(vals) == 9 and "matrix" in tname:
            return "\n".join("  ".join(vals[r * 3:r * 3 + 3]) for r in range(3))
        return ", ".join(vals)
    if isinstance(v, bytes):
        try:
            return v.decode("utf-8")
        except UnicodeDecodeError:
            return v.hex()
    return _fmt_num(v)


def read(path):
    """[(name, value text, type name)] of all header attributes of the file (cached by modification time)."""
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return []
    with _lock:
        if key in _cache:
            return _cache[key]
    out = []
    inp = oiio.ImageInput.open(path)
    if inp is not None:
        try:
            spec = inp.spec()
            out.append(("Resolution", f"{spec.width} × {spec.height}", "image"))
            out.append(("Channels", ", ".join(spec.channelnames), "image"))
            out.append(("Pixel type", str(spec.format), "image"))
            for a in spec.extra_attribs:
                if a.name in HIDDEN:
                    continue
                try:
                    v = a.value
                except Exception:                       # noqa: BLE001
                    v = "?"
                out.append((a.name, fmt_value(v, str(a.type)), str(a.type)))
        finally:
            inp.close()
    with _lock:
        if len(_cache) > 4000:
            _cache.clear()
        _cache[key] = out
    return out


def value_of(path, name):
    for n, v, _t in read(path):
        if n == name:
            return v
    return None


def group_of(name):
    if name in ("Resolution", "Channels", "Pixel type") or name in STANDARD:
        return "File"
    if "/" in name:
        return name.split("/")[0]
    if ":" in name:
        return name.split(":")[0]
    return "Other"


def make_window(main, QtCore, QtWidgets, QtGui):
    s = main.settings

    class MetadataWindow(QtWidgets.QDialog):
        scanDone = QtCore.Signal(object)
        scanStep = QtCore.Signal(int)

        def __init__(self):
            super().__init__(main)
            self.setWindowTitle("Metadata")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            self.setModal(False)
            lay = QtWidgets.QVBoxLayout(self)
            top = QtWidgets.QHBoxLayout()
            self.lbl = QtWidgets.QLabel()
            top.addWidget(self.lbl, 1)
            self.ed_find = QtWidgets.QLineEdit()
            self.ed_find.setPlaceholderText("Search names and values…")
            self.ed_find.setClearButtonEnabled(True)
            self.ed_find.setFixedWidth(240)
            self.ed_find.textChanged.connect(self.fill)
            top.addWidget(self.ed_find)
            lay.addLayout(top)
            row = QtWidgets.QHBoxLayout()
            self.ck_changing = QtWidgets.QCheckBox("Only fields that change from frame to frame")
            self.ck_changing.setEnabled(False)
            self.ck_changing.toggled.connect(self.fill)
            self.btn_scan = QtWidgets.QPushButton("Compare all frames")
            self.btn_scan.setToolTip("Read the headers of every frame and mark the fields that change\n"
                                     "(camera position, focal length, frame time …) with their range")
            self.btn_scan.setAutoDefault(False)
            self.btn_scan.clicked.connect(self.scan)
            self.bar = QtWidgets.QProgressBar()
            self.bar.setMaximumWidth(160)
            self.bar.hide()
            row.addWidget(self.btn_scan)
            row.addWidget(self.bar)
            row.addWidget(self.ck_changing)
            row.addStretch(1)
            lay.addLayout(row)

            self.tree = QtWidgets.QTreeWidget()
            self.tree.setColumnCount(3)
            self.tree.setHeaderLabels(["Field", "Value (this frame)", "Over the sequence"])
            self.tree.setRootIsDecorated(True)
            self.tree.setAlternatingRowColors(True)
            self.tree.setUniformRowHeights(False)
            self.tree.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
            h = self.tree.header()
            h.setSectionResizeMode(0, QtWidgets.QHeaderView.Interactive)
            h.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
            h.setSectionResizeMode(2, QtWidgets.QHeaderView.Interactive)
            self.tree.setColumnWidth(0, 300)
            self.tree.setColumnWidth(2, 200)
            self.tree.setToolTip("Tick a field to show it over the picture (it follows the frame).\n"
                                 "Ctrl+C copies the selected rows.")
            self.tree.itemChanged.connect(self._item_changed)
            lay.addWidget(self.tree, 1)
            QtGui.QShortcut(QtGui.QKeySequence.Copy, self.tree, self.copy_selected)

            bb = QtWidgets.QHBoxLayout()
            self.ck_show = QtWidgets.QCheckBox("Show the ticked fields over the picture")
            self.ck_show.setChecked(main.meta_overlay_on())
            self.ck_show.toggled.connect(main.set_meta_overlay)
            bb.addWidget(self.ck_show)
            bb.addStretch(1)
            for text, fn, tip in (("Copy all", self.copy_all, "All fields of this frame as text"),
                                  ("Save…", self.save_as, "Save as a text file (.txt) or table (.csv); with Compare "
                                                         "all frames done, the .csv has every frame")):
                b = QtWidgets.QPushButton(text)
                b.setToolTip(tip)
                b.setAutoDefault(False)
                b.clicked.connect(fn)
                bb.addWidget(b)
            lay.addLayout(bb)
            self.resize(860, 600)
            self.scan_res = None          # {name: [values per frame index]} for the sequence scanned
            self.scan_seq = None
            self._filling = False
            self._path = None
            self.scanDone.connect(self._scan_done)
            self.scanStep.connect(self.bar.setValue)
            self.fill()

        # ---- the list ----
        def _current_path(self):
            seq = main.seq
            if seq is None:
                return None
            return seq.paths[min(main.cur, len(seq.paths) - 1)]

        def frame_changed(self):
            if self._current_path() != self._path:
                self.fill()

        def fill(self, *_):
            self._filling = True
            seq = main.seq
            path = self._path = self._current_path()
            if self.scan_seq is not seq:
                self.scan_res, self.scan_seq = None, None
                self.ck_changing.setEnabled(False)
                self.ck_changing.setChecked(False)
            expanded = {self.tree.topLevelItem(k).text(0): self.tree.topLevelItem(k).isExpanded()
                        for k in range(self.tree.topLevelItemCount())}
            self.tree.clear()
            if path is None:
                self.lbl.setText("Open a sequence or an image")
                self._filling = False
                return
            fields = read(path)
            self.lbl.setText(f"<b>{os.path.basename(path)}</b>   –   {len(fields)} fields")
            q = self.ed_find.text().strip().lower()
            shown = set(main.meta_fields)
            changing = self._changing()
            groups = {}
            for name, val, tname in fields:
                if q and q not in name.lower() and q not in val.lower():
                    continue
                if self.ck_changing.isChecked() and name not in changing:
                    continue
                g = group_of(name)
                if g not in groups:
                    gi = QtWidgets.QTreeWidgetItem([g])
                    f = gi.font(0)
                    f.setBold(True)
                    gi.setFont(0, f)
                    gi.setFlags(QtCore.Qt.ItemIsEnabled)
                    self.tree.addTopLevelItem(gi)
                    groups[g] = gi
                short = name[len(g) + 1:] if name.startswith(g + "/") else name
                it = QtWidgets.QTreeWidgetItem([short, val, changing.get(name, "")])
                it.setData(0, QtCore.Qt.UserRole, name)
                it.setToolTip(0, f"{name}   ({tname})")
                it.setToolTip(1, val)
                it.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable | QtCore.Qt.ItemIsUserCheckable)
                it.setCheckState(0, QtCore.Qt.Checked if name in shown else QtCore.Qt.Unchecked)
                if name in changing:
                    for c in (0, 1, 2):
                        it.setForeground(c, QtGui.QColor(110, 200, 255))
                groups[g].addChild(it)
            for g, gi in groups.items():
                gi.setText(2, f"{gi.childCount()} fields")
                gi.setExpanded(expanded.get(g, True))
            self._filling = False

        def _changing(self):
            if not self.scan_res:
                return {}
            out = {}
            for name, vals in self.scan_res.items():
                distinct = [v for v in dict.fromkeys(vals) if v is not None]
                missing = sum(1 for v in vals if v is None)
                if len(distinct) <= 1 and not missing:
                    continue
                nums = []
                for v in vals:
                    try:
                        nums.append(float(v))
                    except (TypeError, ValueError):
                        nums = None
                        break
                if nums:
                    out[name] = f"changes: {_fmt_num(min(nums))} … {_fmt_num(max(nums))}"
                else:
                    out[name] = f"changes: {len(distinct)} different" + (f", missing in {missing}" if missing else "")
            return out

        def _item_changed(self, it, col):
            if self._filling or col != 0:
                return
            name = it.data(0, QtCore.Qt.UserRole)
            if not name:
                return
            fields = [f for f in main.meta_fields if f != name]
            if it.checkState(0) == QtCore.Qt.Checked:
                fields.append(name)
            main.set_meta_fields(fields)

        # ---- compare all frames ----
        def scan(self):
            seq = main.seq
            if seq is None:
                return
            paths = list(seq.paths)
            self.bar.setRange(0, len(paths))
            self.bar.setValue(0)
            self.bar.show()
            self.btn_scan.setEnabled(False)

            def work():
                res = {}
                for k, p in enumerate(paths):
                    for name, val, _t in read(p):
                        res.setdefault(name, [None] * len(paths))[k] = val
                    if k % 10 == 0:
                        self.scanStep.emit(k)
                self.scanDone.emit((seq, res))
            threading.Thread(target=work, daemon=True).start()

        def _scan_done(self, r):
            seq, res = r
            self.bar.hide()
            self.btn_scan.setEnabled(True)
            if seq is not main.seq:
                return
            self.scan_seq, self.scan_res = seq, res
            n = len(self._changing())
            self.ck_changing.setEnabled(True)
            self.btn_scan.setText(f"Compare all frames  ({n} change)")
            self.fill()

        # ---- copy / save ----
        def _rows(self):
            return read(self._path) if self._path else []

        def copy_all(self):
            rows = self._rows()
            if rows:
                QtGui.QGuiApplication.clipboard().setText(
                    os.path.basename(self._path) + "\n" + "\n".join(f"{n}: {v.replace(chr(10), ' | ')}"
                                                                    for n, v, _t in rows))
                main.statusBar().showMessage(f"{len(rows)} fields copied", 3000)

        def copy_selected(self):
            its = [i for i in self.tree.selectedItems() if i.data(0, QtCore.Qt.UserRole)]
            if its:
                QtGui.QGuiApplication.clipboard().setText(
                    "\n".join(f"{i.data(0, QtCore.Qt.UserRole)}: {i.text(1).replace(chr(10), ' | ')}" for i in its))

        def save_as(self):
            seq = main.seq
            if seq is None or not self._path:
                return
            stem = (seq.label.replace("#", "").strip("._ ") or "image")
            start = os.path.join(os.path.dirname(self._path), stem + "_metadata.csv")
            p, flt = QtWidgets.QFileDialog.getSaveFileName(self, "Save metadata", start, "Table (*.csv);;Text (*.txt)")
            if not p:
                return
            import csv
            try:
                if p.lower().endswith(".csv"):
                    with open(p, "w", encoding="utf-8-sig", newline="") as f:
                        w = csv.writer(f)
                        if self.scan_res and self.scan_seq is seq:          # every frame: one row each
                            names = list(self.scan_res)
                            w.writerow(["Frame", "File"] + names)
                            for k, path in enumerate(seq.paths):
                                w.writerow([seq.frames[k], os.path.basename(path)] +
                                           [(self.scan_res[n][k] or "").replace("\n", " | ") for n in names])
                        else:
                            w.writerow(["Field", "Value"])
                            for n, v, _t in self._rows():
                                w.writerow([n, v.replace("\n", " | ")])
                else:
                    with open(p, "w", encoding="utf-8") as f:
                        f.write(os.path.basename(self._path) + "\n\n")
                        for n, v, _t in self._rows():
                            f.write(f"{n}: {v.replace(chr(10), ' | ')}\n")
                main.statusBar().showMessage("Metadata saved: " + p, 4000)
            except OSError as e:
                QtWidgets.QMessageBox.warning(self, "Metadata", f"Could not save:\n{e}")

    return MetadataWindow()
