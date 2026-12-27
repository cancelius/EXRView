"""Brightness graph: the average brightness of every frame, to see flicker and sudden jumps between
frames (light popping, exposure changes, a frame from another render)."""
import concurrent.futures as cf
import time

import numpy as np


def frame_stats(pix, region="all"):
    """Average R, G, B and luminance of a frame (finite values only)."""
    a = np.asarray(pix)
    if a.ndim == 2:
        a = a[:, :, None]
    if not np.issubdtype(a.dtype, np.floating):
        a = a.astype(np.float32) / (255.0 if a.dtype == np.uint8 else 65535.0 if a.dtype == np.uint16 else 1.0)
    h, w = a.shape[:2]
    if region == "centre":
        a = a[h // 4: h - h // 4, w // 4: w - w // 4]
    c = a[:, :, :min(3, a.shape[2])].astype(np.float64)
    if c.shape[2] == 1:
        c = np.repeat(c, 3, axis=2)
    c = np.where(np.isfinite(c), c, 0.0)
    rgb = c.reshape(-1, 3).mean(0)
    lum = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]
    return np.array([lum, rgb[0], rgb[1], rgb[2]])


def jumps(lum, threshold):
    """{frame index: (kind, amount)}: "flicker" – one frame brighter / darker than both neighbours while
    they agree with each other; "jump" – a lasting change from the frame before."""
    lum = np.asarray(lum, np.float64)
    n = len(lum)
    out = {}
    if n < 2:
        return out
    eps = max(1e-6, float(np.nanmedian(np.abs(lum))) * 1e-3)
    rel = lambda a, b: abs(a - b) / max(abs(b), eps)
    spikes = set()
    for i in range(1, n - 1):
        a, b, c = lum[i - 1], lum[i], lum[i + 1]
        if rel(b, a) > threshold and rel(b, c) > threshold and np.sign(b - a) == np.sign(b - c) \
                and rel(c, a) <= threshold:
            spikes.add(i)
            out[i] = ("flicker", rel(b, (a + c) / 2))
    for i in range(1, n):
        if i in spikes or (i - 1) in spikes:
            continue
        d = rel(lum[i], lum[i - 1])
        if d > threshold:
            out[i] = ("jump", d)
    return out


def make_dialog(main, QtCore, QtWidgets, QtGui):
    import core
    s = main.settings

    class Graph(QtWidgets.QWidget):
        def __init__(self, dlg):
            super().__init__()
            self.dlg = dlg
            self.setMinimumHeight(220)
            self.setMouseTracking(True)
            self.hover = None

        def _geom(self):
            r = self.rect().adjusted(54, 12, -12, -26)
            return r

        def _data(self):
            return self.dlg.values()

        def paintEvent(self, _e):
            p = QtGui.QPainter(self)
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            p.fillRect(self.rect(), QtGui.QColor(24, 24, 26))
            r = self._geom()
            idx, vals = self._data()
            p.setPen(QtGui.QColor(70, 70, 75))
            p.drawRect(r)
            if not len(idx):
                p.setPen(QtGui.QColor(150, 150, 150))
                p.drawText(self.rect(), QtCore.Qt.AlignCenter, "Click Measure to read the frames")
                p.end()
                return
            n = main.seq.__len__() if main.seq is not None else max(idx) + 1
            lo_i, hi_i = (min(idx), max(idx)) if len(idx) > 1 else (idx[0] - 1, idx[0] + 1)
            show = [k for k, ck in enumerate(self.dlg.cks) if ck.isChecked()]
            ys = vals[:, show] if show else vals[:, :1]
            vmin, vmax = float(np.nanmin(ys)), float(np.nanmax(ys))
            if vmax - vmin < 1e-9:
                vmin, vmax = vmin - 0.5 * max(abs(vmin), 1e-3), vmax + 0.5 * max(abs(vmax), 1e-3)
            pad = (vmax - vmin) * 0.08
            vmin, vmax = vmin - pad, vmax + pad
            X = lambda i: r.left() + (i - lo_i) / max(1e-9, hi_i - lo_i) * r.width()
            Y = lambda v: r.bottom() - (v - vmin) / (vmax - vmin) * r.height()
            # grid and labels
            f = p.font()
            f.setPointSizeF(8)
            p.setFont(f)
            for k in range(5):
                v = vmin + (vmax - vmin) * k / 4
                y = Y(v)
                p.setPen(QtGui.QColor(50, 50, 55))
                p.drawLine(QtCore.QPointF(r.left(), y), QtCore.QPointF(r.right(), y))
                p.setPen(QtGui.QColor(150, 150, 155))
                p.drawText(QtCore.QRectF(0, y - 8, 50, 16), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter,
                           f"{v:.4g}")
            frames = main.seq.frames if main.seq is not None else list(range(n))
            for k in range(6):
                i = int(round(lo_i + (hi_i - lo_i) * k / 5))
                x = X(i)
                p.setPen(QtGui.QColor(150, 150, 155))
                lab = str(frames[i]) if 0 <= i < len(frames) else str(i)
                p.drawText(QtCore.QRectF(x - 30, r.bottom() + 4, 60, 16), QtCore.Qt.AlignCenter, lab)
            # In / Out and the current frame
            cur = main.cur
            if lo_i <= cur <= hi_i:
                p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 120), 1))
                p.drawLine(QtCore.QPointF(X(cur), r.top()), QtCore.QPointF(X(cur), r.bottom()))
            cols = [QtGui.QColor(235, 235, 235), QtGui.QColor(255, 90, 90), QtGui.QColor(90, 210, 110),
                    QtGui.QColor(90, 150, 255)]
            for k in (show or [0]):
                path = QtGui.QPainterPath()
                for j, i in enumerate(idx):
                    pt = QtCore.QPointF(X(i), Y(vals[j, k]))
                    path.moveTo(pt) if j == 0 else path.lineTo(pt)
                p.setPen(QtGui.QPen(cols[k], 1.6 if k == 0 else 1.2))
                p.setBrush(QtCore.Qt.NoBrush)
                p.drawPath(path)
            # the jumps / flicker found
            pos = {i: j for j, i in enumerate(idx)}
            k0 = show[0] if show else 0
            for i, (kind, amt) in self.dlg.found().items():
                if i in pos:
                    pt = QtCore.QPointF(X(i), Y(vals[pos[i], 0 if 0 in show or not show else k0]))
                    p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0), 3))
                    p.setBrush(QtGui.QColor(255, 70, 70) if kind == "jump" else QtGui.QColor(255, 180, 40))
                    p.drawEllipse(pt, 5, 5)
            if self.hover is not None and self.hover in pos:
                j = pos[self.hover]
                fr = frames[self.hover] if self.hover < len(frames) else self.hover
                txt = f"frame {fr}:  L {vals[j, 0]:.5g}   R {vals[j, 1]:.4g}  G {vals[j, 2]:.4g}  B {vals[j, 3]:.4g}"
                fd = self.dlg.found().get(self.hover)
                if fd:
                    txt += f"   ({'jump' if fd[0] == 'jump' else 'flicker'} {fd[1] * 100:.1f} %)"
                fm = p.fontMetrics()
                box = QtCore.QRectF(r.left() + 6, r.top() + 4, fm.horizontalAdvance(txt) + 12, fm.height() + 6)
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(QtGui.QColor(0, 0, 0, 200))
                p.drawRoundedRect(box, 3, 3)
                p.setPen(QtGui.QColor(235, 235, 235))
                p.drawText(box, QtCore.Qt.AlignCenter, txt)
                p.setPen(QtGui.QPen(QtGui.QColor(255, 214, 60, 160), 1, QtCore.Qt.DashLine))
                p.drawLine(QtCore.QPointF(X(self.hover), r.top()), QtCore.QPointF(X(self.hover), r.bottom()))
            p.end()

        def _index_at(self, x):
            idx, _v = self._data()
            if not len(idx):
                return None
            r = self._geom()
            lo_i, hi_i = (min(idx), max(idx)) if len(idx) > 1 else (idx[0] - 1, idx[0] + 1)
            i = int(round(lo_i + (x - r.left()) / max(1, r.width()) * (hi_i - lo_i)))
            return min(idx, key=lambda k: abs(k - i))

        def mouseMoveEvent(self, e):
            self.hover = self._index_at(e.position().x())
            if e.buttons() & QtCore.Qt.LeftButton and self.hover is not None:
                main.goto(self.hover)
            self.update()

        def mousePressEvent(self, e):
            i = self._index_at(e.position().x())
            if i is not None:
                main.goto(i)
                self.update()

        def leaveEvent(self, _e):
            self.hover = None
            self.update()

    class FlickerDialog(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(main)
            self.setWindowTitle("Brightness graph (flicker)")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            self.running, self.cancel = False, False
            self.seq, self.idx, self.vals = None, [], np.zeros((0, 4))
            lay = QtWidgets.QVBoxLayout(self)
            row = QtWidgets.QHBoxLayout()
            self.cb_range = QtWidgets.QComboBox()
            self.cb_range.addItem("Whole sequence", "all")
            self.cb_range.addItem("In / Out", "inout")
            row.addWidget(QtWidgets.QLabel("Frames"))
            row.addWidget(self.cb_range)
            self.cb_region = QtWidgets.QComboBox()
            self.cb_region.addItem("Whole frame", "all")
            self.cb_region.addItem("Centre (half the size)", "centre")
            row.addWidget(QtWidgets.QLabel("Area"))
            row.addWidget(self.cb_region)
            row.addWidget(QtWidgets.QLabel("Mark changes over"))
            self.sp_thr = QtWidgets.QDoubleSpinBox()
            self.sp_thr.setRange(0.1, 100)
            self.sp_thr.setDecimals(1)
            self.sp_thr.setSuffix(" %")
            self.sp_thr.setValue(float(s.value("flk_thr", 3.0)))
            self.sp_thr.setToolTip("A frame is marked when its brightness differs this much from the frame before\n"
                                   "(red: a jump) or from both its neighbours (orange: flicker)")
            self.sp_thr.valueChanged.connect(self._thr_changed)
            row.addWidget(self.sp_thr)
            row.addStretch(1)
            lay.addLayout(row)
            row = QtWidgets.QHBoxLayout()
            self.cks = []
            for k, (txt, on) in enumerate((("Brightness", True), ("Red", False), ("Green", False), ("Blue", False))):
                ck = QtWidgets.QCheckBox(txt)
                ck.setChecked(on)
                ck.toggled.connect(lambda *_: self.graph.update())
                self.cks.append(ck)
                row.addWidget(ck)
            row.addStretch(1)
            lay.addLayout(row)
            self.graph = Graph(self)
            lay.addWidget(self.graph, 1)
            self.bar = QtWidgets.QProgressBar()
            self.bar.hide()
            lay.addWidget(self.bar)
            self.lbl = QtWidgets.QLabel("Reads every frame (at ¼ size, it is quick) and draws its average brightness. "
                                        "Click or drag in the graph to go to a frame.")
            self.lbl.setWordWrap(True)
            self.lbl.setStyleSheet("color:#aaa;")
            lay.addWidget(self.lbl)
            bb = QtWidgets.QDialogButtonBox()
            self.btn_go = bb.addButton("Measure", QtWidgets.QDialogButtonBox.AcceptRole)
            self.btn_prev = bb.addButton("◀ Previous mark", QtWidgets.QDialogButtonBox.ActionRole)
            self.btn_next = bb.addButton("Next mark ▶", QtWidgets.QDialogButtonBox.ActionRole)
            self.btn_csv = bb.addButton("Copy as table", QtWidgets.QDialogButtonBox.ActionRole)
            self.btn_help = bb.addButton("Why and how to fix…", QtWidgets.QDialogButtonBox.HelpRole)
            self.btn_help.clicked.connect(lambda: setattr(self, "_help", __import__("helptext").show(
                self, "Flicker – why and how to fix", __import__("helptext").FLICKER, QtCore, QtWidgets)))
            self.btn_close = bb.addButton(QtWidgets.QDialogButtonBox.Close)
            self.btn_go.clicked.connect(self._measure)
            self.btn_prev.clicked.connect(lambda: self._step(-1))
            self.btn_next.clicked.connect(lambda: self._step(1))
            self.btn_csv.clicked.connect(self._copy)
            self.btn_close.clicked.connect(self._close)
            lay.addWidget(bb)
            self.resize(820, 440)
            self._found = {}

        def values(self):
            if self.seq is not main.seq:
                return [], np.zeros((0, 4))
            return self.idx, self.vals

        def found(self):
            return self._found if self.seq is main.seq else {}

        def _thr_changed(self, v):
            s.setValue("flk_thr", v)
            self._update_found()

        def _update_found(self):
            idx, vals = self.values()
            self._found = {}
            if len(idx) > 1:
                f = jumps(vals[:, 0], self.sp_thr.value() / 100.0)
                self._found = {idx[j]: v for j, v in f.items()}
            n_j = sum(1 for v in self._found.values() if v[0] == "jump")
            n_f = len(self._found) - n_j
            if len(idx):
                self.lbl.setText(f"{len(idx)} frame(s) measured – {n_j} jump(s) (red), {n_f} flicker frame(s) "
                                 f"(orange) over {self.sp_thr.value():g} %. Click or drag in the graph to go to a "
                                 "frame; ◀ / ▶ go from mark to mark.")
            self.graph.update()

        def _measure(self):
            seq = main.seq
            if seq is None or main.viewer.model is not None:
                self.lbl.setText("Open an image sequence first.")
                return
            if self.cb_range.currentData() == "inout" and main.play_range():
                a, b = main.play_range()
                idx = list(range(a, b + 1))
            else:
                idx = list(range(len(seq)))
            layer, region = main.cache.layer, self.cb_region.currentData()
            self.running, self.cancel = True, False
            self.btn_go.setEnabled(False)
            self.btn_close.setText("Stop")
            self.bar.setRange(0, len(idx))
            self.bar.show()
            res = {}
            t0 = time.time()
            workers = max(1, min(8, int(main.sp_workers.value())))

            def work(i):
                fd = core.load_index(seq, i, 4, layer)
                if fd.error or fd.pixels is None:
                    return i, None
                return i, frame_stats(fd.pixels, region)
            with cf.ThreadPoolExecutor(workers) as ex:
                it = iter(idx)
                futs = []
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
                            i, v = f.result()
                        except Exception:          # noqa: BLE001
                            continue
                        if v is not None:
                            res[i] = v
                        done += 1
                        try:
                            futs.append(ex.submit(work, next(it)))
                        except StopIteration:
                            pass
                    self.bar.setValue(done)
                    if done % 20 == 0:
                        self._set(seq, res)
                    QtWidgets.QApplication.processEvents()
            self.running = False
            self.btn_go.setEnabled(True)
            self.btn_close.setText("Close")
            self.bar.hide()
            self._set(seq, res)
            self.lbl.setText(self.lbl.text() + f"  ({time.time() - t0:.1f} s)")

        def _set(self, seq, res):
            self.seq = seq
            self.idx = sorted(res)
            self.vals = np.array([res[i] for i in self.idx]) if res else np.zeros((0, 4))
            self._update_found()

        def _step(self, d):
            marks = sorted(self.found())
            if not marks:
                return
            cur = main.cur
            nxt = [i for i in marks if (i > cur if d > 0 else i < cur)]
            i = (nxt[0] if d > 0 else nxt[-1]) if nxt else (marks[0] if d > 0 else marks[-1])
            main.goto(i)
            self.graph.update()

        def _copy(self):
            idx, vals = self.values()
            if not len(idx):
                return
            fr = main.seq.frames
            found = self.found()
            lines = ["frame\tbrightness\tred\tgreen\tblue\tmark"]
            for j, i in enumerate(idx):
                m = found.get(i)
                lines.append(f"{fr[i]}\t{vals[j, 0]:.6g}\t{vals[j, 1]:.6g}\t{vals[j, 2]:.6g}\t{vals[j, 3]:.6g}\t"
                             + (f"{m[0]} {m[1] * 100:.1f}%" if m else ""))
            QtGui.QGuiApplication.clipboard().setText("\n".join(lines))
            self.lbl.setText(f"{len(idx)} rows copied – paste into a spreadsheet")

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

    return FlickerDialog()
