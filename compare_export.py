"""A|B compare written into exported pictures / video: wipe (with its line), side by side or difference, with the
A / B names – the same as on screen."""
import math

import numpy as np

GOLD = (1.0, 214 / 255, 107 / 255)


def _tag(text, px_h):
    """The name tag: gold text on a dark rounded plate, as a float RGBA array."""
    from PySide6 import QtCore, QtGui
    f = QtGui.QFont()
    f.setPixelSize(max(8, int(px_h)))
    f.setBold(True)
    fm = QtGui.QFontMetrics(f)
    pad = max(3, int(px_h * 0.45))
    w = fm.horizontalAdvance(text) + 2 * pad
    h = fm.height() + pad
    img = QtGui.QImage(w, h, QtGui.QImage.Format_RGBA8888)
    img.fill(QtGui.QColor(0, 0, 0, 0))
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing)
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(QtGui.QColor(0, 0, 0, 160))
    p.drawRoundedRect(QtCore.QRectF(0, 0, w, h), pad * 0.8, pad * 0.8)
    p.setFont(f)
    p.setPen(QtGui.QColor(255, 214, 107))
    p.drawText(QtCore.QRectF(0, 0, w, h), QtCore.Qt.AlignCenter, text)
    p.end()
    a = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine() // 4, 4)[:, :w]
    return a.astype(np.float32) / 255.0


def _put(out, t, x, y):
    h, w = out.shape[:2]
    th, tw = t.shape[:2]
    x, y = int(max(0, min(w - tw, x))), int(max(0, min(h - th, y)))
    tw, th = min(tw, w - x), min(th, h - y)
    if tw <= 0 or th <= 0:
        return
    t = t[:th, :tw]
    reg = out[y:y + th, x:x + tw, :3]
    al = t[:, :, 3:4]
    reg[:] = reg * (1 - al) + t[:, :, :3] * al


def place_tags(W, H, m, sizes, P, N, prefer=None, avoid_rects=()):
    """Where the A / B names go with a wipe line (point P, normal N towards B): each on its own side, fully, at the
    'bottom': as low as it fits on its side; 'top': as high; else on the top or bottom edge farthest from the line.
    sizes: [(w, h) of A, (w, h) of B]. Returns [(x, y), (x, y)] (top-left corners)."""
    px, py = P
    nx, ny = N
    out = []
    for (tw, th), sgn in zip(sizes, (-1, 1)):
        def score(x, y):                           # the smallest distance of the tag's corners on its own side
            sc = min(((cx - px) * nx + (cy - py) * ny) * sgn for cx in (x, x + tw) for cy in (y, y + th))
            for ax, ay, aw, ah in avoid_rects:         # e.g. the performance panel: not under it
                if x < ax + aw and x + tw > ax and y < ay + ah and y + th > ay:
                    return min(sc, -1.0)
            return sc
        step = max(6.0, min(W, H) / 60.0)
        xs = [m + k * step for k in range(int(max(0, W - 2 * m - tw) // step) + 1)] + [W - m - tw]
        ys = [m + k * step for k in range(int(max(0, H - 2 * m - th) // step) + 1)] + [H - m - th]
        best = None
        for y in ys:
            for x in xs:
                sc = score(x, y)
                fits = sc >= 6
                if prefer == "bottom":     # as low as it fits on its side, then the farthest from the line
                    key = (fits, y, sc)
                elif prefer == "top":
                    key = (fits, -y, sc)
                else:                      # top or bottom edge, the farthest from the line
                    key = (fits, y in (m, H - m - th), sc)
                if best is None or key > best[0]:
                    best = (key, x, y)
        out.append((best[1], best[2]))
    return out


def match_size(b, h, w):
    """B at A's size (a different resolution is stretched to it, as on screen)."""
    if b.shape[:2] == (h, w):
        return b
    import cv2
    return cv2.resize(np.ascontiguousarray(b, np.float32), (w, h), interpolation=cv2.INTER_AREA
                      if b.shape[0] > h else cv2.INTER_LINEAR)


def compose(a, b, c):
    """a, b: display values (h × w × 3, 0..1); c: the compare settings. Returns the picture to write."""
    h, w = a.shape[:2]
    mode = c["mode"]
    low = c.get("bottom", False)
    avoid = c.get("avoid", "")                      # where the burn-in is: the names keep off that edge
    if avoid == "b":
        low = False
    elif avoid == "t":
        low = True
    names = c.get("names", True)
    th_px = max(12.0, h * 0.026)
    m = max(4, int(h * 0.015))
    if b is None:                                   # B has no frame here: A, with a note
        out = np.array(a, np.float32, copy=True)
        if names:
            t = _tag("B: no frame here", th_px)
            _put(out, t, (w - t.shape[1]) / 2, h - t.shape[0] - m)
        return out
    b = match_size(b, h, w)
    if mode == "diff":
        out = np.clip(np.abs(a - b) * float(c.get("gain", 1.0)), 0.0, 1.0)
        if names:
            g = c.get("gain", 1.0)
            t = _tag("Difference |A − B|" + (f"  ×{g:g}" if g != 1 else ""), th_px)
            _put(out, t, m, h - t.shape[0] - m if low else m)
        return out
    if mode == "side":
        left, right = (b, a) if c.get("swap") else (a, b)
        out = np.concatenate([left, right], axis=1)
        if names:
            la, lb = (c["lb"], c["la"]) if c.get("swap") else (c["la"], c["lb"])
            for k, txt in enumerate((la, lb)):
                t = _tag(txt, th_px)
                _put(out, t, k * w + m, h - t.shape[0] - m if low else m)
        return out
    if mode == "off":                               # one of them (Show A / Show B)
        out = np.array(b if c.get("show_b") else a, np.float32, copy=True)
        if names:
            t = _tag(c["lb"] if c.get("show_b") else c["la"], th_px)
            _put(out, t, m, h - t.shape[0] - m if low else m)
        return out
    # wipe: A on one side of the line, B on the other
    px, py = c["wx"] * w, c["wy"] * h
    ang = c["ang"]
    nx, ny = math.cos(ang), math.sin(ang)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = (xx + 0.5 - px) * nx + (yy + 0.5 - py) * ny          # > 0: the B side
    k = np.clip(d + 0.5, 0.0, 1.0)[:, :, None]                # one soft pixel along the line
    out = a * (1 - k) + b * k
    lw = max(1.0, h / 900.0)
    edge = np.clip(1.0 - np.abs(d) / (lw * 1.6), 0.0, 1.0)[:, :, None]   # the gold line with a dark rim
    rim = np.clip(1.0 - np.abs(d) / (lw * 3.0), 0.0, 1.0)[:, :, None]
    out = out * (1 - rim * 0.55)
    out = out * (1 - edge) + np.array(GOLD, np.float32) * edge
    if names:
        ta, tb = _tag(c["la"], th_px), _tag(c["lb"], th_px)
        prefer = "bottom" if low else None
        if avoid:
            prefer = "top" if avoid == "b" else "bottom"
        pos = place_tags(w, h, m, [(ta.shape[1], ta.shape[0]), (tb.shape[1], tb.shape[0])], (px, py), (nx, ny),
                         prefer)
        for t, (x, y) in zip((ta, tb), pos):
            _put(out, t, x, y)
    return np.clip(out, 0.0, 1.0)
