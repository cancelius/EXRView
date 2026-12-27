"""Find NaN / Inf, negative values and fireflies (single far-too-bright pixels) in the frames of a
sequence: a list of the frames that have them, marks on the timeline and dots where they are."""
import concurrent.futures as cf
import time

import numpy as np

try:
    import cv2
except Exception:                                  # noqa: BLE001
    cv2 = None

MAX_POINTS = 3000


def _median3(L):
    """3 × 3 median without OpenCV (numpy)."""
    p = np.pad(L, 1, mode="edge")
    h, w = L.shape
    st = np.stack([p[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)], 0)
    return np.median(st, axis=0)


def analyze(pix, opts):
    """Counts and a few positions of the problems in one frame (float array h × w × c)."""
    a = np.asarray(pix)
    if a.ndim == 2:
        a = a[:, :, None]
    h, w = a.shape[:2]
    out = {"nan": 0, "inf": 0, "neg": 0, "fire": 0, "pts": np.zeros((0, 2), np.int32),
           "kinds": np.zeros(0, np.int8), "max": 0.0}
    if not np.issubdtype(a.dtype, np.floating):
        a = a.astype(np.float32) / (255.0 if a.dtype == np.uint8 else 65535.0 if a.dtype == np.uint16 else 1.0)
    col = a[:, :, :min(3, a.shape[2])].astype(np.float32, copy=False)
    masks = []
    if opts.get("nan", True):
        m_nan = np.isnan(col).any(2)
        m_inf = np.isinf(col).any(2)
        out["nan"], out["inf"] = int(m_nan.sum()), int(m_inf.sum())
        masks += [(m_nan, 0), (m_inf, 1)]
    finite = np.where(np.isfinite(col), col, 0.0)
    if opts.get("neg", False):
        m_neg = (finite < -float(opts.get("neg_tol", 1e-4))).any(2)
        out["neg"] = int(m_neg.sum())
        masks.append((m_neg, 2))
    if opts.get("fire", True):
        L = (0.2126 * finite[:, :, 0] + 0.7152 * finite[:, :, min(1, finite.shape[2] - 1)]
             + 0.0722 * finite[:, :, min(2, finite.shape[2] - 1)]).astype(np.float32)
        out["max"] = float(L.max()) if L.size else 0.0
        bright = float(opts.get("min_bright", 1.5))
        if out["max"] > bright:
            med = cv2.medianBlur(np.ascontiguousarray(L), 5) if cv2 is not None else _median3(L)
            ratio = float(opts.get("ratio", 8.0))
            m_fire = (L > bright) & (L > ratio * np.maximum(med, 1e-3))
            out["fire"] = int(m_fire.sum())
            masks.append((m_fire, 3))
    pts, kinds = [], []
    for m, k in masks:
        if m.any():
            ys, xs = np.nonzero(m)
            if len(xs) > MAX_POINTS:
                sel = np.linspace(0, len(xs) - 1, MAX_POINTS).astype(np.int64)
                xs, ys = xs[sel], ys[sel]
            pts.append(np.stack([xs, ys], 1).astype(np.int32))
            kinds.append(np.full(len(xs), k, np.int8))
    if pts:
        out["pts"], out["kinds"] = np.concatenate(pts), np.concatenate(kinds)
    out["size"] = (w, h)
    return out


def has_problem(r):
    return bool(r and (r["nan"] or r["inf"] or r["neg"] or r["fire"]))


KIND_COLOURS = [(255, 40, 220), (255, 40, 220), (80, 170, 255), (255, 210, 40)]   # NaN, Inf, negative, firefly


def make_dialog(main, QtCore, QtWidgets, QtGui):
    import core
    s = main.settings

    class PixelCheckDialog(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(main)
            self.setWindowTitle("Find NaN / fireflies")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            self.running, self.cancel = False, False
            lay = QtWidgets.QVBoxLayout(self)
            form = QtWidgets.QFormLayout()
            self.cb_range = QtWidgets.QComboBox()
            self.cb_range.addItem("The whole sequence", "all")
            self.cb_range.addItem("In / Out", "inout")
            self.cb_range.addItem("This frame only", "this")
            form.addRow("Frames", self.cb_range)
            row = QtWidgets.QHBoxLayout()
            b = lambda k, d: s.value(k, d) in (True, "true")
            self.ck_nan = QtWidgets.QCheckBox("NaN / Inf")
            self.ck_nan.setChecked(b("pxc_nan", "true"))
            self.ck_neg = QtWidgets.QCheckBox("Negative values")
            self.ck_neg.setChecked(b("pxc_neg", "false"))
            self.ck_fire = QtWidgets.QCheckBox("Fireflies")
            self.ck_fire.setChecked(b("pxc_fire", "true"))
            for w in (self.ck_nan, self.ck_neg, self.ck_fire):
                row.addWidget(w)
            row.addStretch(1)
            form.addRow("Find", row)
            row = QtWidgets.QHBoxLayout()
            self.sp_ratio = QtWidgets.QDoubleSpinBox()
            self.sp_ratio.setRange(2, 100)
            self.sp_ratio.setDecimals(1)
            self.sp_ratio.setValue(float(s.value("pxc_ratio", 8.0)))
            self.sp_ratio.setSuffix(" × its neighbours")
            self.sp_ratio.setToolTip("A firefly is a pixel this many times brighter than the pixels around it")
            self.sp_bright = QtWidgets.QDoubleSpinBox()
            self.sp_bright.setRange(0.05, 10000)
            self.sp_bright.setDecimals(2)
            self.sp_bright.setValue(float(s.value("pxc_bright", 1.5)))
            self.sp_bright.setToolTip("… and at least this bright (linear; 1.0 = white). Lower it for 8-bit pictures")
            row.addWidget(self.sp_ratio)
            row.addWidget(QtWidgets.QLabel("and brighter than"))
            row.addWidget(self.sp_bright)
            row.addStretch(1)
            form.addRow("Firefly", row)
            lay.addLayout(form)
            self.ck_show = QtWidgets.QCheckBox("Show them in the picture (magenta: NaN / Inf, blue: negative, "
                                               "yellow: fireflies)")
            self.ck_show.setChecked(b("pxc_show", "true"))
            self.ck_show.toggled.connect(lambda on: (s.setValue("pxc_show", on), main.viewer.update()))
            lay.addWidget(self.ck_show)
            self.bar = QtWidgets.QProgressBar()
            self.bar.hide()
            lay.addWidget(self.bar)
            self.tree = QtWidgets.QTreeWidget()
            self.tree.setHeaderLabels(["Frame", "NaN", "Inf", "Negative", "Fireflies", "Brightest"])
            self.tree.setRootIsDecorated(False)
            self.tree.setSortingEnabled(True)
            self.tree.itemClicked.connect(self._go)
            self.tree.currentItemChanged.connect(lambda cur, _p: self._go(cur))
            lay.addWidget(self.tree, 1)
            self.lbl = QtWidgets.QLabel("Click Find to look through the frames.")
            self.lbl.setWordWrap(True)
            self.lbl.setStyleSheet("color:#aaa;")
            lay.addWidget(self.lbl)
            bb = QtWidgets.QDialogButtonBox()
            self.btn_go = bb.addButton("Find", QtWidgets.QDialogButtonBox.AcceptRole)
            self.btn_copy = bb.addButton("Copy list", QtWidgets.QDialogButtonBox.ActionRole)
            self.btn_clear = bb.addButton("Clear marks", QtWidgets.QDialogButtonBox.ActionRole)
            self.btn_help = bb.addButton("Why and how to fix…", QtWidgets.QDialogButtonBox.HelpRole)
            self.btn_help.clicked.connect(lambda: setattr(self, "_help", __import__("helptext").show(
                self, "NaN / fireflies – why and how to fix", __import__("helptext").NAN_FIREFLIES, QtCore, QtWidgets)))
            self.btn_close = bb.addButton(QtWidgets.QDialogButtonBox.Close)
            self.btn_go.clicked.connect(self._find)
            self.btn_copy.clicked.connect(self._copy)
            self.btn_clear.clicked.connect(self._clear)
            self.btn_close.clicked.connect(self._close)
            lay.addWidget(bb)
            self.resize(620, 520)
            self._fill()

        def _opts(self):
            return {"nan": self.ck_nan.isChecked(), "neg": self.ck_neg.isChecked(), "fire": self.ck_fire.isChecked(),
                    "ratio": self.sp_ratio.value(), "min_bright": self.sp_bright.value()}

        def _indices(self):
            seq = main.seq
            if seq is None:
                return []
            k = self.cb_range.currentData()
            if k == "this":
                return [main.cur]
            if k == "inout":
                rg = main.play_range()
                if rg:
                    return list(range(rg[0], rg[1] + 1))
            return list(range(len(seq)))

        def _find(self):
            if main.seq is None or main.viewer.model is not None:
                self.lbl.setText("Open an image sequence first.")
                return
            s.setValue("pxc_nan", self.ck_nan.isChecked())
            s.setValue("pxc_neg", self.ck_neg.isChecked())
            s.setValue("pxc_fire", self.ck_fire.isChecked())
            s.setValue("pxc_ratio", self.sp_ratio.value())
            s.setValue("pxc_bright", self.sp_bright.value())
            idx = self._indices()
            seq, layer, opts = main.seq, main.cache.layer, self._opts()
            if main.pixel_seq is not seq:
                main.pixel_issues = {}
            main.pixel_seq = seq
            for i in idx:
                main.pixel_issues.pop(i, None)
            self.running, self.cancel = True, False
            self.btn_go.setEnabled(False)
            self.btn_close.setText("Stop")
            self.bar.setRange(0, len(idx))
            self.bar.setValue(0)
            self.bar.show()
            t0 = time.time()
            workers = max(1, min(8, int(main.sp_workers.value())))

            def work(i):
                fd = core.load_index(seq, i, 1, layer)
                if fd.error or fd.pixels is None:
                    return i, None, fd.error or "could not read"
                return i, analyze(fd.pixels, opts), None
            errors = 0
            with cf.ThreadPoolExecutor(workers) as ex:
                futs = []
                it = iter(idx)
                for _ in range(workers * 2):
                    try:
                        futs.append(ex.submit(work, next(it)))
                    except StopIteration:
                        break
                done = 0
                while futs:
                    if self.cancel:
                        for f in futs:
                            f.cancel()
                        break
                    fin, pending = cf.wait(futs, timeout=0.05, return_when=cf.FIRST_COMPLETED)
                    futs = list(pending)
                    for f in fin:
                        try:
                            i, r, err = f.result()
                        except Exception:              # noqa: BLE001
                            errors += 1
                            continue
                        if err:
                            errors += 1
                        elif r is not None:
                            main.pixel_issues[i] = r
                        done += 1
                        try:
                            futs.append(ex.submit(work, next(it)))
                        except StopIteration:
                            pass
                    self.bar.setValue(done)
                    self.bar.setFormat(f"{done} / {len(idx)}")
                    QtWidgets.QApplication.processEvents()
            self.running = False
            self.btn_go.setEnabled(True)
            self.btn_close.setText("Close")
            self.bar.hide()
            main.pixel_marks_changed()
            bad = [i for i in idx if has_problem(main.pixel_issues.get(i))]
            took = time.time() - t0
            self.lbl.setText((f"{len(bad)} of {len(idx)} frame(s) have problems" if bad else
                              f"No problems found in {len(idx)} frame(s)")
                             + (f", {errors} could not be read" if errors else "")
                             + (" – stopped" if self.cancel else "") + f"  ({took:.1f} s).  "
                             "Magenta marks on the timeline; click a frame to go there.")
            self._fill()

        def _fill(self):
            self.tree.clear()
            res = main.pixel_issues if main.pixel_seq is main.seq else {}
            seq = main.seq
            items = []
            for i in sorted(res):
                r = res[i]
                if not has_problem(r):
                    continue
                fr = seq.frames[i] if seq is not None and i < len(seq.frames) else i
                it = QtWidgets.QTreeWidgetItem()
                vals = [fr, r["nan"], r["inf"], r["neg"], r["fire"]]
                for c, v in enumerate(vals):
                    it.setData(c, QtCore.Qt.DisplayRole, int(v))
                it.setData(5, QtCore.Qt.DisplayRole, round(r.get("max", 0.0), 2))
                it.setData(0, QtCore.Qt.UserRole, i)
                if r["nan"] or r["inf"]:
                    for c in (1, 2):
                        it.setForeground(c, QtGui.QColor(255, 90, 220))
                if r["fire"]:
                    it.setForeground(4, QtGui.QColor(255, 210, 40))
                items.append(it)
            self.tree.addTopLevelItems(items)
            self.tree.sortByColumn(0, QtCore.Qt.AscendingOrder)
            for c in range(6):
                self.tree.resizeColumnToContents(c)

        def _go(self, item, _col=0):
            if item is None:
                return
            i = item.data(0, QtCore.Qt.UserRole)
            if i is not None and main.seq is not None:
                main.goto(int(i))

        def _copy(self):
            res = main.pixel_issues if main.pixel_seq is main.seq else {}
            seq = main.seq
            lines = [f"{seq.label if seq else ''} – NaN / fireflies"]
            for i in sorted(res):
                r = res[i]
                if has_problem(r):
                    fr = seq.frames[i] if seq else i
                    parts = [f"{n} {r[k]}" for k, n in (("nan", "NaN"), ("inf", "Inf"), ("neg", "negative"),
                                                        ("fire", "fireflies")) if r[k]]
                    lines.append(f"frame {fr}: " + ", ".join(parts))
            if len(lines) == 1:
                lines.append("no problems found")
            QtGui.QGuiApplication.clipboard().setText("\n".join(lines))
            self.lbl.setText(f"{len(lines) - 1} line(s) copied")

        def _clear(self):
            main.pixel_issues = {}
            main.pixel_marks_changed()
            self._fill()
            self.lbl.setText("Marks cleared.")

        def _close(self):
            if self.running:
                self.cancel = True
                return
            self.close()

        def closeEvent(self, e):
            if self.running:
                self.cancel = True
                e.ignore()
                return
            super().closeEvent(e)
            main.viewer.update()

    return PixelCheckDialog()
