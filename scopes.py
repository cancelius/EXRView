"""Scopes for the frame on screen: histogram, waveform, RGB parade and vectorscope – worked out from the
picture as it is shown (view transform, exposure, gamma, grade), on a small copy so they stay quick."""
import numpy as np

MAX_W = 512
LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)
KINDS = [("hist", "Histogram"), ("wave", "Waveform"), ("parade", "RGB parade"), ("vector", "Vectorscope"),
         ("all", "All four")]


def display_rgb(main):
    """The frame on screen as display values 0..1 (h × w × 3, small), or None."""
    import exporter
    v = main.viewer
    fd = v.frame
    if fd is None or fd.pixels is None or main.seq is None:
        return None
    px = np.asarray(fd.pixels)
    h, w = px.shape[:2]
    step = max(1, int(np.ceil(w / MAX_W)))
    px = px[::step, ::step].astype(np.float32)
    u0, v0, u1, v1 = v.eye
    if (u0, v0, u1, v1) != (0.0, 0.0, 1.0, 1.0):
        hh, ww = px.shape[:2]
        px = px[int(round(v0 * hh)):int(round(v1 * hh)), int(round(u0 * ww)):int(round(u1 * ww))]
    c = px.shape[2] if px.ndim == 3 else 1
    if px.ndim == 2:
        px = px[:, :, None]
    if c == 1:
        rgb, a = np.repeat(px, 3, axis=2), None
    elif c == 2:
        rgb, a = np.repeat(px[:, :, :1], 3, axis=2), px[:, :, 1]
    else:
        rgb, a = px[:, :, :3], (px[:, :, 3] if c >= 4 else None)
    o = exporter.ExportOptions()
    o.as_seen, o.alpha, o.fmt = True, False, "PNG"
    o.mode = main.cb_mode.currentIndex()
    o.gain, o.gamma, o.chan = v.gain, v.gamma, v.chan
    o.grade = main.grade.copy() if (main.grade.active() and main.packing is None) else None
    if o.mode == 4:
        if main.ocio.available:
            o.ocio = (main.ocio, main.cb_in.currentText(), main.cb_disp.currentText(), main.cb_view.currentText())
        else:
            o.mode = 1
    if o.chan == 4:
        rgb = np.repeat((a if a is not None else np.ones(rgb.shape[:2], np.float32))[:, :, None], 3, axis=2)
    else:
        if o.chan in (1, 2, 3):
            rgb = np.repeat(rgb[:, :, o.chan - 1:o.chan], 3, axis=2)
        elif o.chan == 5:
            rgb = np.repeat((rgb @ LUMA)[:, :, None], 3, axis=2)
        rgb = exporter._Processor(o).view(np.where(np.isfinite(rgb), rgb, 0.0))
    raw_over = float((np.nan_to_num(px[:, :, :min(3, c)]) > 1.0).any(2).mean()) if c else 0.0
    return np.clip(np.nan_to_num(rgb), 0.0, 1.0).astype(np.float32), raw_over


def _norm(counts, log=True):
    m = counts.max()
    if m <= 0:
        return np.zeros_like(counts, np.float32)
    if log:
        return (np.log1p(counts) / np.log1p(m)).astype(np.float32)
    return (counts / m).astype(np.float32)


def histogram(rgb):
    q = np.clip((rgb * 255 + 0.5).astype(np.int32), 0, 255)
    out = [np.bincount(q[:, :, k].ravel(), minlength=256)[:256] for k in range(3)]
    y = np.clip((rgb @ LUMA * 255 + 0.5).astype(np.int32), 0, 255)
    out.append(np.bincount(y.ravel(), minlength=256)[:256])
    return np.array(out, np.float64)


def waveform(chan):
    """(256, w) counts: per column, how many pixels have each level (level 255 at the top)."""
    h, w = chan.shape
    q = np.clip((chan * 255 + 0.5).astype(np.int64), 0, 255)
    idx = (255 - q) * w + np.arange(w)[None, :]
    return np.bincount(idx.ravel(), minlength=256 * w)[:256 * w].reshape(256, w).astype(np.float64)


def chroma(rgb):
    y = rgb @ LUMA
    cb = (rgb[:, :, 2] - y) / 1.8556
    cr = (rgb[:, :, 0] - y) / 1.5748
    return cb, cr


def vectorscope(rgb, size=256):
    cb, cr = chroma(rgb)
    u = np.clip(((cb + 0.5) * (size - 1) + 0.5).astype(np.int64), 0, size - 1)
    v = np.clip(((0.5 - cr) * (size - 1) + 0.5).astype(np.int64), 0, size - 1)
    cnt = np.bincount((v * size + u).ravel(), minlength=size * size)[:size * size].reshape(size, size)
    col = np.zeros((size * size, 3))
    for k in range(3):
        col[:, k] = np.bincount((v * size + u).ravel(), weights=rgb[:, :, k].ravel(), minlength=size * size)[:size * size]
    col = col.reshape(size, size, 3) / np.maximum(cnt[:, :, None], 1)
    return cnt.astype(np.float64), col


def make_window(main, QtCore, QtWidgets, QtGui):
    s = main.settings

    def qimg(arr8):
        a = np.ascontiguousarray(arr8)
        h, w = a.shape[:2]
        return QtGui.QImage(a.data, w, h, w * 3, QtGui.QImage.Format_RGB888).copy()

    class ScopeView(QtWidgets.QWidget):
        def __init__(self, win, kind):
            super().__init__()
            self.win, self.kind = win, kind
            self.setMinimumSize(220, 160)

        def paintEvent(self, _e):
            p = QtGui.QPainter(self)
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            p.fillRect(self.rect(), QtGui.QColor(16, 16, 18))
            d = self.win.data
            r = QtCore.QRectF(self.rect()).adjusted(30, 8, -8, -8)
            f = p.font()
            f.setPointSizeF(7.5)
            p.setFont(f)
            title = dict(KINDS)[self.kind]
            if d is None:
                p.setPen(QtGui.QColor(130, 130, 130))
                p.drawText(self.rect(), QtCore.Qt.AlignCenter, "No picture")
                p.end()
                return
            log = self.win.ck_log.isChecked()
            if self.kind == "hist":
                self._hist(p, r, d["hist"], log)
            elif self.kind == "wave":
                self._wave(p, r, d["wave"], log)
            elif self.kind == "parade":
                self._parade(p, r, d["parade"], log)
            else:
                self._vector(p, d["vector"], log)
            p.setPen(QtGui.QColor(150, 150, 155))
            p.drawText(QtCore.QRectF(self.rect()).adjusted(4, 2, -4, -2), QtCore.Qt.AlignTop | QtCore.Qt.AlignRight,
                       title)
            p.end()

        def _levels(self, p, r):
            for lv in (0, 25, 50, 75, 100):
                y = r.bottom() - lv / 100 * r.height()
                p.setPen(QtGui.QPen(QtGui.QColor(70, 70, 75), 1, QtCore.Qt.DotLine))
                p.drawLine(QtCore.QPointF(r.left(), y), QtCore.QPointF(r.right(), y))
                p.setPen(QtGui.QColor(140, 140, 145))
                p.drawText(QtCore.QRectF(0, y - 7, 27, 14), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, str(lv))

        def _hist(self, p, r, H, log):
            cols = [QtGui.QColor(255, 70, 70, 150), QtGui.QColor(70, 230, 90, 150), QtGui.QColor(80, 140, 255, 150),
                    QtGui.QColor(230, 230, 230, 200)]
            m = H[:3].max() if H[:3].max() > 0 else 1
            for k in range(4):
                h = H[k]
                hv = (np.log1p(h) / np.log1p(m)) if log else (h / m)
                path = QtGui.QPainterPath(QtCore.QPointF(r.left(), r.bottom()))
                for i in range(256):
                    path.lineTo(QtCore.QPointF(r.left() + i / 255 * r.width(), r.bottom() - min(1, hv[i]) * r.height()))
                path.lineTo(QtCore.QPointF(r.right(), r.bottom()))
                if k < 3:
                    p.setPen(QtCore.Qt.NoPen)
                    p.setBrush(cols[k])
                    p.setCompositionMode(QtGui.QPainter.CompositionMode_Plus)
                    p.drawPath(path)
                    p.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
                else:
                    p.setPen(QtGui.QPen(cols[k], 1.2))
                    p.setBrush(QtCore.Qt.NoBrush)
                    p.drawPath(path)
            p.setPen(QtGui.QColor(70, 70, 75))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawRect(r)
            for q in (0.25, 0.5, 0.75):
                x = r.left() + q * r.width()
                p.setPen(QtGui.QPen(QtGui.QColor(60, 60, 65), 1, QtCore.Qt.DotLine))
                p.drawLine(QtCore.QPointF(x, r.top()), QtCore.QPointF(x, r.bottom()))

        def _wave(self, p, r, W, log):
            g = _norm(W, log)
            img = np.zeros(g.shape + (3,), np.uint8)
            img[:, :, 0] = np.clip(g * 120, 0, 255)
            img[:, :, 1] = np.clip(g * 255, 0, 255)
            img[:, :, 2] = np.clip(g * 120, 0, 255)
            p.drawImage(r, qimg(img))
            self._levels(p, r)

        def _parade(self, p, r, P, log):
            m = max(x.max() for x in P) or 1
            w3 = r.width() / 3
            for k, Wk in enumerate(P):
                g = (np.log1p(Wk) / np.log1p(m)) if log else (Wk / m)
                img = np.zeros(Wk.shape + (3,), np.uint8)
                img[:, :, k] = np.clip(g * 255, 0, 255)
                other = np.clip(g * 60, 0, 255).astype(np.uint8)
                for j in range(3):
                    if j != k:
                        img[:, :, j] = other
                p.drawImage(QtCore.QRectF(r.left() + k * w3 + 1, r.top(), w3 - 2, r.height()), qimg(img))
            self._levels(p, r)

        def _vector(self, p, V, log):
            cnt, col = V
            side = min(self.width(), self.height()) - 16
            r = QtCore.QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
            g = _norm(cnt, log)[:, :, None]
            tint = 0.35 + 0.65 * col if self.win.ck_colour.isChecked() else np.array([0.4, 1.0, 0.45])
            img = np.clip(g * tint * 255 * 1.4, 0, 255).astype(np.uint8)
            p.drawImage(r, qimg(img))
            c = r.center()
            rad = side / 2
            p.setPen(QtGui.QPen(QtGui.QColor(90, 90, 95), 1))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawEllipse(c, rad * 0.98, rad * 0.98)
            p.drawLine(QtCore.QPointF(r.left(), c.y()), QtCore.QPointF(r.right(), c.y()))
            p.drawLine(QtCore.QPointF(c.x(), r.top()), QtCore.QPointF(c.x(), r.bottom()))
            # 75 % colour targets
            for name, rgb in (("R", (1, 0, 0)), ("Yl", (1, 1, 0)), ("G", (0, 1, 0)), ("Cy", (0, 1, 1)),
                              ("B", (0, 0, 1)), ("Mg", (1, 0, 1))):
                a = np.array([[rgb]], np.float32) * 0.75
                cb, cr = chroma(a)
                x = c.x() + float(cb[0, 0]) * 2 * rad
                y = c.y() - float(cr[0, 0]) * 2 * rad
                q = QtGui.QColor(int(rgb[0] * 230), int(rgb[1] * 230), int(rgb[2] * 230))
                p.setPen(QtGui.QPen(q, 1.4))
                p.drawRect(QtCore.QRectF(x - 5, y - 5, 10, 10))
                p.drawText(QtCore.QPointF(x + 7, y - 6), name)
            # skin tone line
            sk = np.array([[[0.85, 0.62, 0.52]]], np.float32)
            cb, cr = chroma(sk)
            vx, vy = float(cb[0, 0]), -float(cr[0, 0])
            ln = (vx * vx + vy * vy) ** 0.5 or 1
            p.setPen(QtGui.QPen(QtGui.QColor(230, 180, 140, 170), 1, QtCore.Qt.DashLine))
            p.drawLine(c, QtCore.QPointF(c.x() + vx / ln * rad, c.y() + vy / ln * rad))

    class ScopesWindow(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(main)
            self.setWindowTitle("Scopes")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            self.data, self._sig = None, None
            lay = QtWidgets.QVBoxLayout(self)
            row = QtWidgets.QHBoxLayout()
            self.cb_kind = QtWidgets.QComboBox()
            for k, n in KINDS:
                self.cb_kind.addItem(n, k)
            self.cb_kind.setCurrentIndex(max(0, self.cb_kind.findData(s.value("scope_kind", "all"))))
            self.cb_kind.currentIndexChanged.connect(self._layout)
            row.addWidget(self.cb_kind)
            self.ck_log = QtWidgets.QCheckBox("Log (see faint levels)")
            self.ck_log.setChecked(s.value("scope_log", "true") in (True, "true"))
            self.ck_log.toggled.connect(lambda on: (s.setValue("scope_log", on), self._repaint()))
            row.addWidget(self.ck_log)
            self.ck_colour = QtWidgets.QCheckBox("Vectorscope in colour")
            self.ck_colour.setChecked(s.value("scope_colour", "true") in (True, "true"))
            self.ck_colour.toggled.connect(lambda on: (s.setValue("scope_colour", on), self._repaint()))
            row.addWidget(self.ck_colour)
            row.addStretch(1)
            bt_reset = QtWidgets.QPushButton("Reset window")
            bt_reset.setToolTip("Back to the default size (760 × 520), keeping the window's top-left corner")
            bt_reset.setAutoDefault(False)
            bt_reset.clicked.connect(lambda: (self.showNormal(), self.resize(760, 520)))
            row.addWidget(bt_reset)
            lay.addLayout(row)
            self.area = QtWidgets.QWidget()
            self.grid = QtWidgets.QGridLayout(self.area)
            self.grid.setContentsMargins(0, 0, 0, 0)
            self.grid.setSpacing(4)
            lay.addWidget(self.area, 1)
            self.lbl = QtWidgets.QLabel()
            self.lbl.setStyleSheet("color:#aaa;")
            self.lbl.setWordWrap(True)
            lay.addWidget(self.lbl)
            self.views = []
            self._layout()
            self.timer = QtCore.QTimer(self)
            self.timer.timeout.connect(self._tick)
            self.timer.start(200)
            self.resize(int(s.value("scope_w", 760)), int(s.value("scope_h", 520)))

        def _layout(self, *_):
            s.setValue("scope_kind", self.cb_kind.currentData())
            for v in self.views:
                v.setParent(None)
                v.deleteLater()
            k = self.cb_kind.currentData()
            kinds = ["hist", "wave", "parade", "vector"] if k == "all" else [k]
            self.views = [ScopeView(self, kk) for kk in kinds]
            for n, v in enumerate(self.views):
                self.grid.addWidget(v, n // 2 if k == "all" else 0, n % 2 if k == "all" else 0)
            self._sig = None
            self._tick()

        def _repaint(self):
            for v in self.views:
                v.update()

        def _tick(self):
            if not self.isVisible():
                return
            v = main.viewer
            if main.viewer.model is not None:
                self.data = None
                self.lbl.setText("Scopes are for pictures and sequences.")
                self._repaint()
                return
            g = main.grade
            sig = (id(v.frame), v.gain, v.gamma, v.chan, tuple(v.eye), main.cb_mode.currentIndex(),
                   g.to_json() if g.active() else "", main.cb_disp.currentText() if hasattr(main, "cb_disp") else "",
                   main.cb_view.currentText() if hasattr(main, "cb_view") else "")
            if sig == self._sig:
                return
            if getattr(main, "playing", False) and self._sig is not None and \
                    getattr(self, "_last_t", 0) and (QtCore.QTime.currentTime().msecsSinceStartOfDay()
                                                     - self._last_t) < 400:
                return                                      # while playing: a few times a second is enough
            self._sig = sig
            self._last_t = QtCore.QTime.currentTime().msecsSinceStartOfDay()
            try:
                res = display_rgb(main)
            except Exception as ex:                         # noqa: BLE001
                self.data = None
                self.lbl.setText(f"Could not read the picture: {ex}")
                self._repaint()
                return
            if res is None:
                self.data = None
                self._repaint()
                return
            rgb, raw_over = res
            kinds = {vv.kind for vv in self.views}
            d = {}
            if "hist" in kinds:
                d["hist"] = histogram(rgb)
            if "wave" in kinds:
                d["wave"] = waveform(rgb @ LUMA)
            if "parade" in kinds:
                d["parade"] = [waveform(rgb[:, :, k]) for k in range(3)]
            if "vector" in kinds:
                d["vector"] = vectorscope(rgb)
            self.data = d
            white = float((rgb >= 0.999).any(2).mean()) * 100
            black = float((rgb <= 0.001).all(2).mean()) * 100
            self.lbl.setText(f"As shown on screen (view, exposure, gamma, grade).  Clipped white: {white:.2f} %   "
                             f"pure black: {black:.2f} %   file values above 1.0: {raw_over * 100:.2f} %")
            self._repaint()

        def resizeEvent(self, e):
            super().resizeEvent(e)
            s.setValue("scope_w", self.width())
            s.setValue("scope_h", self.height())

    return ScopesWindow()
