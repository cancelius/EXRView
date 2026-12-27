"""Drawing on the picture: rectangles, ellipses, arrows and texts that point at a problem.

Shapes live in image pixels (they stay on the spot while zooming / panning), on one frame or on all frames,
and are kept with the notes beside the sequence (<sequence>.notes.json), so colleagues see them too.
While the Draw tools window is open, the left mouse button draws and edits instead of scrubbing.
"""
import copy
import math
import uuid

from PySide6 import QtCore, QtGui, QtWidgets

TOOLS = [("select", "Select", "Select, move and resize shapes (V)"),
         ("rect", "▭ Rectangle", "Drag to draw a rectangle – Shift: a square"),
         ("ellipse", "◯ Ellipse", "Drag to draw an ellipse – Shift: a circle"),
         ("arrow", "➜ Arrow", "Drag from the tail to the point – Shift: in 15° steps"),
         ("text", "T Text", "Click where the text goes")]
HANDLE = 5          # handle half size, screen px
HIT = 7             # how near (screen px) counts as on the shape
SNAP = 8            # snap distance to guides / image edges, screen px

DEFAULT_STYLE = {"stroke": "#ff3b30", "stroke_alpha": 100, "width": 3, "outline": True, "fill": "#ff3b30", "fill_on": False,
                 "fill_alpha": 25, "text_size": 16, "heads": "end"}


def _qc(hexcol, alpha=255):
    c = QtGui.QColor(hexcol)
    c.setAlpha(int(alpha))
    return c


class Controller(QtCore.QObject):
    changed = QtCore.Signal()          # shapes or selection changed (the palette refreshes)

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.tool = "select"
        self.sel = None                 # id of the selected shape
        self.drag = None                # (mode, shape id, handle, start image point, original shape)
        self.undo_stack = []
        s = main.settings
        self.style = dict(DEFAULT_STYLE)
        for k, v in DEFAULT_STYLE.items():
            raw = s.value("draw_" + k, None)
            if raw is None:
                continue
            if isinstance(v, bool):
                self.style[k] = raw in (True, "true")
            elif isinstance(v, int):
                try:
                    self.style[k] = int(raw)
                except (TypeError, ValueError):
                    pass
            else:
                self.style[k] = str(raw)
        self.snap_on = s.value("draw_snap", "true") in (True, "true")

    # ---- state ----
    def active(self):
        """Drawing mode: the Draw tools window is open, a sequence (not 3D, not 360) is on screen."""
        m = self.main
        w = getattr(m, "_draw_win", None)
        v = m.viewer
        return (w is not None and w.isVisible() and m.seq is not None and v.model is None and not v.pano
                and v.frame is not None)

    def shown(self):
        return self.main.settings.value("shapes_show", "true") in (True, "true")

    def shapes(self):
        return self.main.shapes

    def frame_now(self):
        m = self.main
        return m.seq.frames[min(m.cur, len(m.seq.frames) - 1)] if m.seq is not None else None

    @staticmethod
    def on_frame(s, f):
        """Is the shape shown on frame number f? One frame, all frames or a range of frames."""
        rg = s.get("range")
        if rg:
            return rg[0] <= f <= rg[1]
        return s.get("frame") is None or s.get("frame") == f

    def visible_shapes(self):
        f = self.frame_now()
        return [s for s in self.shapes() if self.on_frame(s, f)]

    def by_id(self, sid):
        return next((s for s in self.shapes() if s["id"] == sid), None)

    def selected(self):
        """The selected shape (it stays selected while its frames are changed, even if not on this frame)."""
        return self.by_id(self.sel) if self.sel else None

    def selected_here(self):
        s = self.selected()
        return s if (s is not None and self.on_frame(s, self.frame_now())) else None

    def save_style(self):
        for k, v in self.style.items():
            self.main.settings.setValue("draw_" + k, v)

    def push_undo(self):
        self.undo_stack.append(copy.deepcopy(self.shapes()))
        del self.undo_stack[:-50]

    def undo(self):
        if self.undo_stack:
            self.main.shapes[:] = self.undo_stack.pop()
            if self.sel and not self.by_id(self.sel):
                self.sel = None
            self.commit(push=False)

    def commit(self, push=False):
        """Shapes changed: saved beside the sequence, the view and the palette refresh."""
        if push:
            self.push_undo()
        self.main.shapes_changed()
        self.changed.emit()

    # ---- geometry ----
    def _rect(self):
        v = self.main.viewer
        return v.image_rects()[0], v.img_dims()

    def to_screen(self, x, y):
        r, (iw, ih) = self._rect()
        return QtCore.QPointF(r.left() + x / max(1e-6, iw) * r.width(), r.top() + y / max(1e-6, ih) * r.height())

    def to_image(self, mx, my):
        r, (iw, ih) = self._rect()
        return ((mx - r.left()) / max(1e-6, r.width()) * iw, (my - r.top()) / max(1e-6, r.height()) * ih)

    def px_per_screen(self):
        r, (iw, _ih) = self._rect()
        return iw / max(1e-6, r.width())

    def _snap_value(self, v, axis):
        """Image coordinate snapped to a guide or the image edge within SNAP screen px."""
        if not self.snap_on:
            return v, False
        v_ = self.main.viewer
        ov = v_.overlays
        iw, ih = v_.img_dims()
        cands = [0.0, float(iw if axis == "x" else ih)]
        if ov is not None and ov.s.get("guides_on") and ov.guides:
            cands += [float(p) for o, p in ov.guides if (o == "v") == (axis == "x")]
        lim = SNAP * self.px_per_screen()
        best = min(cands, key=lambda c: abs(c - v))
        return (best, True) if abs(best - v) <= lim else (v, False)

    def snap_point(self, x, y):
        return self._snap_value(x, "x")[0], self._snap_value(y, "y")[0]

    @staticmethod
    def handles(s):
        """{handle name: (x, y)} in image px."""
        x0, y0, x1, y1 = s["x0"], s["y0"], s["x1"], s["y1"]
        if s["type"] == "arrow":
            return {"p0": (x0, y0), "p1": (x1, y1)}
        if s["type"] == "text":
            return {}
        l, r_, t, b = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        cx, cy = (l + r_) / 2, (t + b) / 2
        return {"tl": (l, t), "t": (cx, t), "tr": (r_, t), "r": (r_, cy), "br": (r_, b), "b": (cx, b),
                "bl": (l, b), "l": (l, cy)}

    def text_box(self, s):
        """Screen rectangle of the shape's text (label), or None."""
        txt = (s.get("text") or "").strip()
        if not txt:
            return None
        f = self._font(s)
        fm = QtGui.QFontMetrics(f)
        lines = txt.split("\n")
        w = max(fm.horizontalAdvance(t) for t in lines) + 10
        h = fm.height() * len(lines) + 6
        if s["type"] == "text":
            p = self.to_screen(s["x0"], s["y0"])
            return QtCore.QRectF(p.x(), p.y(), w, h)
        if s["type"] == "arrow":
            p = self.to_screen(s["x0"], s["y0"])                 # at the tail, away from the point
            q = self.to_screen(s["x1"], s["y1"])
            dx, dy = p.x() - q.x(), p.y() - q.y()
            x = p.x() + (6 if dx >= 0 else -w - 6)
            y = p.y() + (4 if dy >= 0 else -h - 4)
            return QtCore.QRectF(x, y, w, h)
        a = self.to_screen(min(s["x0"], s["x1"]), min(s["y0"], s["y1"]))
        return QtCore.QRectF(a.x(), a.y() - h - 3, w, h)

    @staticmethod
    def _font(s):
        f = QtGui.QFont()
        f.setPixelSize(max(6, int(s.get("text_size", 16))))
        f.setBold(True)
        return f

    def hit(self, mx, my):
        """(shape, handle or 'body') under the mouse – the selected shape's handles first, then the top shape."""
        sel = self.selected_here()
        if sel is not None:
            for name, (x, y) in self.handles(sel).items():
                p = self.to_screen(x, y)
                if abs(p.x() - mx) <= HANDLE + 2 and abs(p.y() - my) <= HANDLE + 2:
                    return sel, name
        for s in reversed(self.visible_shapes()):
            tb = self.text_box(s)
            if tb is not None and tb.adjusted(-3, -3, 3, 3).contains(QtCore.QPointF(mx, my)):
                return s, "body"
            if self._on_shape(s, mx, my):
                return s, "body"
        return None, None

    def _on_shape(self, s, mx, my):
        if s["type"] == "text":
            return False
        a = self.to_screen(s["x0"], s["y0"])
        b = self.to_screen(s["x1"], s["y1"])
        if s["type"] == "arrow":
            return _dist_seg(mx, my, a.x(), a.y(), b.x(), b.y()) <= HIT
        l, r_, t, bt = min(a.x(), b.x()), max(a.x(), b.x()), min(a.y(), b.y()), max(a.y(), b.y())
        filled = s.get("fill_on")
        if s["type"] == "rect":
            inside = l <= mx <= r_ and t <= my <= bt
            near = (l - HIT <= mx <= r_ + HIT and t - HIT <= my <= bt + HIT) and not (
                l + HIT < mx < r_ - HIT and t + HIT < my < bt - HIT)
            return near or (filled and inside)
        cx, cy, rx, ry = (l + r_) / 2, (t + bt) / 2, max(1.0, (r_ - l) / 2), max(1.0, (bt - t) / 2)
        d = math.hypot((mx - cx) / rx, (my - cy) / ry)
        return abs(d - 1.0) * min(rx, ry) <= HIT or (filled and d <= 1.0)

    def purge_empty_texts(self, keep=None):
        """A text shape left without text is removed."""
        gone = [s for s in self.shapes() if s["type"] == "text" and not (s.get("text") or "").strip()
                and s["id"] != keep]
        for s in gone:
            self.shapes().remove(s)
        return bool(gone)

    # ---- mouse ----
    def press(self, e):
        mx, my = e.position().x(), e.position().y()
        shift = bool(e.modifiers() & QtCore.Qt.ShiftModifier)
        x, y = self.to_image(mx, my)
        if self.purge_empty_texts(keep=None if self.tool == "select" else self.sel):
            self.main.shapes_changed()
        if self.tool == "select":
            s, h = self.hit(mx, my)
            if s is None:
                self.sel = None
                self.changed.emit()
                self.main.viewer.update()
                return True
            self.sel = s["id"]
            self.push_undo()
            self.drag = ("move" if h == "body" else "handle", s["id"], h, (x, y), copy.deepcopy(s))
            self.changed.emit()
            self.main.viewer.update()
            return True
        sx, sy = self.snap_point(x, y)
        st = self.style
        s = {"id": uuid.uuid4().hex[:10], "type": self.tool, "frame": self.frame_now(),
             "x0": sx, "y0": sy, "x1": sx, "y1": sy, "stroke": st["stroke"], "stroke_alpha": st["stroke_alpha"],
             "width": st["width"],
             "outline": st["outline"], "fill": st["fill"], "fill_on": st["fill_on"], "fill_alpha": st["fill_alpha"],
             "text": "", "text_size": st["text_size"], "heads": st["heads"]}
        dw = getattr(self.main, "_draw_win", None)
        if dw is not None:
            dw.apply_frames(s)
        self.push_undo()
        self.shapes().append(s)
        self.sel = s["id"]
        if self.tool == "text":
            self.drag = None
            self.tool = "select"
            self.commit()
            self.main._draw_win.focus_text(True)
            return True
        self.drag = ("new", s["id"], "p1" if self.tool == "arrow" else "br", (x, y), copy.deepcopy(s))
        self.changed.emit()
        del shift
        return True

    def move(self, e):
        if self.drag is None:
            return False
        mode, sid, h, (x0, y0), orig = self.drag
        s = self.by_id(sid)
        if s is None:
            self.drag = None
            return False
        x, y = self.to_image(e.position().x(), e.position().y())
        shift = bool(e.modifiers() & QtCore.Qt.ShiftModifier)
        if mode == "move":
            dx, dy = x - x0, y - y0
            # snap the shape's edges / centre to guides: the nearest one wins
            xs = [orig["x0"] + dx, orig["x1"] + dx, (orig["x0"] + orig["x1"]) / 2 + dx]
            ys = [orig["y0"] + dy, orig["y1"] + dy, (orig["y0"] + orig["y1"]) / 2 + dy]
            if shift:                                     # Shift: only along x or y
                if abs(dx) > abs(dy):
                    dy, ys = 0.0, [orig["y0"], orig["y1"], (orig["y0"] + orig["y1"]) / 2]
                else:
                    dx, xs = 0.0, [orig["x0"], orig["x1"], (orig["x0"] + orig["x1"]) / 2]
            dx += self._best_snap(xs, "x")
            dy += self._best_snap(ys, "y")
            for k in ("x0", "x1"):
                s[k] = orig[k] + dx
            for k in ("y0", "y1"):
                s[k] = orig[k] + dy
        else:
            x, y = self.snap_point(x, y)
            if s["type"] == "arrow":
                key = "1" if h == "p1" else "0"
                other = "0" if key == "1" else "1"
                if shift:                                 # 15° steps
                    ox, oy = s["x" + other], s["y" + other]
                    ang = math.atan2(y - oy, x - ox)
                    ang = round(ang / (math.pi / 12)) * (math.pi / 12)
                    ln = math.hypot(x - ox, y - oy)
                    x, y = ox + ln * math.cos(ang), oy + ln * math.sin(ang)
                s["x" + key], s["y" + key] = x, y
            else:
                l, r_, t, b = (min(orig["x0"], orig["x1"]), max(orig["x0"], orig["x1"]),
                               min(orig["y0"], orig["y1"]), max(orig["y0"], orig["y1"]))
                if mode == "new":
                    l, t = orig["x0"], orig["y0"]
                    r_, b = x, y
                    if shift:
                        side = max(abs(r_ - l), abs(b - t))
                        r_ = l + math.copysign(side, (r_ - l) or 1)
                        b = t + math.copysign(side, (b - t) or 1)
                else:
                    if "l" in h:
                        l = x
                    if "r" in h:
                        r_ = x
                    if h.startswith("t"):
                        t = y
                    if h.startswith("b"):
                        b = y
                    if shift and len(h) == 2:             # corners with Shift: keep the proportions
                        ow, oh = max(1e-6, orig["x1"] - orig["x0"]), max(1e-6, orig["y1"] - orig["y0"])
                        ratio = abs(oh / ow)
                        w_ = r_ - l
                        hh = abs(w_) * ratio
                        if h.startswith("t"):
                            t = b - math.copysign(hh, b - t or 1)
                        else:
                            b = t + math.copysign(hh, b - t or 1)
                s["x0"], s["y0"], s["x1"], s["y1"] = l, t, r_, b
        self.main.viewer.update()
        return True

    def _best_snap(self, vals, axis):
        if not self.snap_on:
            return 0.0
        best = None
        for v in vals:
            sv, ok = self._snap_value(v, axis)
            if ok and (best is None or abs(sv - v) < abs(best)):
                best = sv - v
        return best or 0.0

    def release(self, e):
        if self.drag is None:
            return False
        mode, sid, _h, _p, _o = self.drag
        self.drag = None
        s = self.by_id(sid)
        if s is not None and s["type"] != "arrow":
            s["x0"], s["x1"] = min(s["x0"], s["x1"]), max(s["x0"], s["x1"])
            s["y0"], s["y1"] = min(s["y0"], s["y1"]), max(s["y0"], s["y1"])
        if mode == "new" and s is not None:
            a = self.to_screen(s["x0"], s["y0"])
            b = self.to_screen(s["x1"], s["y1"])
            if math.hypot(a.x() - b.x(), a.y() - b.y()) < 4:       # a click, not a drag: no shape
                self.shapes().remove(s)
                self.undo_stack.pop() if self.undo_stack else None
                self.sel = None
            self.tool = "select"
        self.commit()
        return True

    def cursor_at(self, mx, my):
        if self.tool != "select":
            return QtCore.Qt.IBeamCursor if self.tool == "text" else QtCore.Qt.CrossCursor
        s, h = self.hit(mx, my)
        if s is None:
            return QtCore.Qt.ArrowCursor
        if h == "body":
            return QtCore.Qt.SizeAllCursor
        return {"tl": QtCore.Qt.SizeFDiagCursor, "br": QtCore.Qt.SizeFDiagCursor, "tr": QtCore.Qt.SizeBDiagCursor,
                "bl": QtCore.Qt.SizeBDiagCursor, "t": QtCore.Qt.SizeVerCursor, "b": QtCore.Qt.SizeVerCursor,
                "l": QtCore.Qt.SizeHorCursor, "r": QtCore.Qt.SizeHorCursor}.get(h, QtCore.Qt.CrossCursor)

    def delete_selected(self):
        s = self.selected_here()
        if s is not None:
            self.push_undo()
            self.shapes().remove(s)
            self.sel = None
            self.commit()

    # ---- drawing ----
    def paint(self, p):
        if not self.shown() and not self.active():
            return
        p.save()
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        r, _dims = self._rect()
        p.setClipRect(QtCore.QRectF(0, 0, p.device().width(), p.device().height()))
        for s in self.visible_shapes():
            self._paint_shape(p, s)
        sel = self.selected_here() if self.active() else None
        if sel is not None:
            pen = QtGui.QPen(QtGui.QColor(255, 255, 255), 1)
            p.setPen(pen)
            p.setBrush(QtGui.QColor(30, 140, 255))
            for _n, (x, y) in self.handles(sel).items():
                q = self.to_screen(x, y)
                p.drawRect(QtCore.QRectF(q.x() - HANDLE, q.y() - HANDLE, 2 * HANDLE, 2 * HANDLE))
            tb = self.text_box(sel)
            if sel["type"] == "text" and tb is not None:
                p.setBrush(QtCore.Qt.NoBrush)
                p.setPen(QtGui.QPen(QtGui.QColor(30, 140, 255), 1, QtCore.Qt.DashLine))
                p.drawRect(tb.adjusted(-2, -2, 2, 2))
        del r
        p.restore()

    def _paint_shape(self, p, s):
        a = self.to_screen(s["x0"], s["y0"])
        b = self.to_screen(s["x1"], s["y1"])
        w = max(1, int(s.get("width", 3)))
        sa = 255 * int(s.get("stroke_alpha", 100)) / 100.0       # outline / arrow opacity
        pen = QtGui.QPen(_qc(s.get("stroke", "#ff3b30"), sa), w)
        pen.setJoinStyle(QtCore.Qt.MiterJoin if s["type"] == "rect" else QtCore.Qt.RoundJoin)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        brush = (_qc(s.get("fill", "#ff3b30"), 255 * int(s.get("fill_alpha", 25)) / 100.0)
                 if s.get("fill_on") else QtCore.Qt.NoBrush)
        if s["type"] in ("rect", "ellipse"):
            rr = QtCore.QRectF(a, b).normalized()
            p.setPen(pen if s.get("outline", True) else QtCore.Qt.NoPen)
            p.setBrush(brush)
            if s["type"] == "rect":
                p.drawRect(rr)
            else:
                p.drawEllipse(rr)
        elif s["type"] == "arrow":
            p.setPen(pen)
            p.setBrush(QtCore.Qt.NoBrush)
            heads = s.get("heads", "end")
            ln = math.hypot(b.x() - a.x(), b.y() - a.y())
            hl = min(ln * 0.45, 10 + 3.2 * w)
            ang = math.atan2(b.y() - a.y(), b.x() - a.x())
            # the line stops where the head starts, so a thick line does not poke through the point
            def back(pt, ang_, d):
                return QtCore.QPointF(pt.x() - d * math.cos(ang_), pt.y() - d * math.sin(ang_))
            a2 = back(a, ang + math.pi, hl * 0.8) if heads == "both" else a
            b2 = back(b, ang, hl * 0.8) if heads in ("end", "both") else b
            p.drawLine(a2, b2)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(_qc(s.get("stroke", "#ff3b30"), sa))
            for tip, an in ((b, ang), (a, ang + math.pi)):
                if (tip is b and heads in ("end", "both")) or (tip is a and heads == "both"):
                    l_ = QtCore.QPointF(tip.x() - hl * math.cos(an - 0.42), tip.y() - hl * math.sin(an - 0.42))
                    r_ = QtCore.QPointF(tip.x() - hl * math.cos(an + 0.42), tip.y() - hl * math.sin(an + 0.42))
                    p.drawPolygon(QtGui.QPolygonF([tip, l_, r_]))
        tb = self.text_box(s)
        if tb is not None:
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(0, 0, 0, 170))
            p.drawRoundedRect(tb, 3, 3)
            p.setFont(self._font(s))
            p.setPen(_qc(s.get("stroke", "#ff3b30")).lighter(130) if s["type"] != "text" else
                     _qc(s.get("stroke", "#ff3b30")))
            p.drawText(tb.adjusted(5, 3, -5, -3), QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop, s["text"])
        elif s["type"] == "text" and self.active():
            p.setPen(QtGui.QPen(QtGui.QColor(30, 140, 255), 1, QtCore.Qt.DashLine))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawRect(QtCore.QRectF(a.x(), a.y(), 60, 20))


def _dist_seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


class ColourButton(QtWidgets.QPushButton):
    picked = QtCore.Signal(str)

    def __init__(self, colour, title, parent=None):
        super().__init__(parent)
        self.title = title
        self.setFixedWidth(46)
        self.setAutoDefault(False)
        self.set_colour(colour)
        self.clicked.connect(self._pick)

    def set_colour(self, c):
        self.colour = c
        self.setStyleSheet(f"QPushButton {{ background: {c}; border: 1px solid #888; border-radius: 3px; "
                           "min-height: 18px; }")

    def _pick(self):
        menu = QtWidgets.QMenu(self)
        for name, c in (("Red", "#ff3b30"), ("Orange", "#ff9500"), ("Yellow", "#ffd60a"), ("Green", "#34c759"),
                        ("Cyan", "#32d7ff"), ("Blue", "#0a84ff"), ("Magenta", "#ff2dd4"), ("White", "#ffffff"),
                        ("Black", "#000000")):
            pm = QtGui.QPixmap(12, 12)
            pm.fill(QtGui.QColor(c))
            menu.addAction(QtGui.QIcon(pm), name).triggered.connect(lambda _=False, c=c: self._set(c))
        menu.addSeparator()
        menu.addAction("Other…").triggered.connect(self._other)
        menu.exec(self.mapToGlobal(QtCore.QPoint(0, self.height())))

    def _other(self):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.colour), self, self.title)
        if c.isValid():
            self._set(c.name())

    def _set(self, c):
        self.set_colour(c)
        self.picked.emit(c)


class DrawWindow(QtWidgets.QDialog):
    """Draw tools: the tools, the look of the selected shape (and of the next ones), its text, delete / undo."""

    def __init__(self, main, ctl):
        super().__init__(main)
        self.main, self.ctl = main, ctl
        self.setWindowTitle("Draw")
        self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
        self.setModal(False)
        lay = QtWidgets.QVBoxLayout(self)
        tr = QtWidgets.QHBoxLayout()
        self.tool_btns = {}
        grp = QtWidgets.QButtonGroup(self)
        for key, text, tip in TOOLS:
            b = QtWidgets.QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            grp.addButton(b)
            tr.addWidget(b)
            self.tool_btns[key] = b
        tr.addStretch(1)
        lay.addLayout(tr)

        g = QtWidgets.QGridLayout()
        st = ctl.style
        self.ck_outline = QtWidgets.QCheckBox("Outline")
        self.ck_outline.setChecked(st["outline"])
        self.bt_stroke = ColourButton(st["stroke"], "Outline / arrow / text colour")
        self.sp_width = QtWidgets.QSpinBox()
        self.sp_width.setRange(1, 30)
        self.sp_width.setSuffix(" px")
        self.sp_width.setValue(st["width"])
        self.sp_salpha = QtWidgets.QSpinBox()
        self.sp_salpha.setRange(5, 100)
        self.sp_salpha.setSingleStep(5)
        self.sp_salpha.setSuffix(" %")
        self.sp_salpha.setToolTip("How solid the outline / the arrow is (100 % = fully solid)")
        self.sp_salpha.setValue(st["stroke_alpha"])
        self.ck_fill = QtWidgets.QCheckBox("Fill")
        self.ck_fill.setChecked(st["fill_on"])
        self.bt_fill = ColourButton(st["fill"], "Fill colour")
        self.sp_alpha = QtWidgets.QSpinBox()
        self.sp_alpha.setRange(5, 100)
        self.sp_alpha.setSingleStep(5)
        self.sp_alpha.setSuffix(" %")
        self.sp_alpha.setToolTip("How solid the fill is (100 % = covers the picture)")
        self.sp_alpha.setValue(st["fill_alpha"])
        self.cb_heads = QtWidgets.QComboBox()
        for name, k in (("Point at the end", "end"), ("Points at both ends", "both"), ("No point (a line)", "none")):
            self.cb_heads.addItem(name, k)
        self.cb_heads.setCurrentIndex(max(0, self.cb_heads.findData(st["heads"])))
        self.cb_heads.setToolTip("Arrow points. Swap ends: drag the point or the tail where you want them.")
        g.addWidget(self.ck_outline, 0, 0)
        g.addWidget(self.bt_stroke, 0, 1)
        g.addWidget(self.sp_width, 0, 2)
        g.addWidget(self.sp_salpha, 0, 3)
        g.addWidget(QtWidgets.QLabel("  Arrow"), 0, 4)
        g.addWidget(self.cb_heads, 0, 5)
        g.addWidget(self.ck_fill, 1, 0)
        g.addWidget(self.bt_fill, 1, 1)
        g.addWidget(self.sp_alpha, 1, 3)
        g.setColumnStretch(6, 1)
        lay.addLayout(g)

        txt = QtWidgets.QHBoxLayout()
        txt.addWidget(QtWidgets.QLabel("Text"))
        self.ed_text = QtWidgets.QLineEdit()
        self.ed_text.setPlaceholderText("a few words next to the shape, e.g. 'seam', 'flicker here'")
        self.sp_size = QtWidgets.QSpinBox()
        self.sp_size.setRange(8, 96)
        self.sp_size.setSuffix(" px")
        self.sp_size.setValue(st["text_size"])
        self.sp_size.setToolTip("Text size on screen")
        txt.addWidget(self.ed_text, 1)
        txt.addWidget(self.sp_size)
        lay.addLayout(txt)

        fr = QtWidgets.QHBoxLayout()
        fr.addWidget(QtWidgets.QLabel("Shown on"))
        self.cb_on = QtWidgets.QComboBox()
        self.cb_on.addItem("This frame only", "one")
        self.cb_on.addItem("All frames", "all")
        self.cb_on.addItem("Frames from … to …", "range")
        self.cb_on.setToolTip("Where the selected shape (and the next ones) is shown – each shape has its own")
        self.cb_on.setCurrentIndex(max(0, self.cb_on.findData(main.settings.value("draw_on", "one"))))
        self.sp_from = QtWidgets.QSpinBox()
        self.sp_to = QtWidgets.QSpinBox()
        for sp in (self.sp_from, self.sp_to):
            sp.setRange(-9999999, 9999999)
        self.lbl_to = QtWidgets.QLabel("to")
        self.bt_inout = QtWidgets.QPushButton("= In / Out")
        self.bt_inout.setAutoDefault(False)
        self.bt_inout.setToolTip("Take the frames from the In / Out range")
        self.bt_inout.clicked.connect(self._from_inout)
        for w in (self.cb_on, self.sp_from, self.lbl_to, self.sp_to, self.bt_inout):
            fr.addWidget(w)
        fr.addStretch(1)
        lay.addLayout(fr)
        opt = QtWidgets.QHBoxLayout()
        self.ck_snap = QtWidgets.QCheckBox("Snap to guides and image edges")
        self.ck_snap.setChecked(ctl.snap_on)
        opt.addWidget(self.ck_snap)
        opt.addStretch(1)
        lay.addLayout(opt)

        bb = QtWidgets.QHBoxLayout()
        for text, fn, tip in (("Delete", ctl.delete_selected, "Delete the selected shape (Delete)"),
                              ("Undo", ctl.undo, "Undo the last change (Ctrl+Z)"),
                              ("Clear this frame", self.clear_frame, "Delete all shapes on this frame")):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            bb.addWidget(b)
        bb.addStretch(1)
        lay.addLayout(bb)
        self.lbl = QtWidgets.QLabel("Drag in the picture to draw. Select: click a shape to change it, drag it to move, "
                                    "drag the blue handles to resize or to move an arrow's ends. Shift: square / "
                                    "circle / 15° / straight moves. While this window is open the left button "
                                    "draws (Alt+drag or the middle button still pans).")
        self.lbl.setWordWrap(True)
        self.lbl.setStyleSheet("color:#999;")
        lay.addWidget(self.lbl)

        for w in (self.ck_outline, self.ck_fill):
            w.toggled.connect(self._style_changed)
        self.cb_on.currentIndexChanged.connect(self._frames_changed)
        self.sp_from.valueChanged.connect(self._frames_changed)
        self.sp_to.valueChanged.connect(self._frames_changed)
        for w in (self.sp_width, self.sp_salpha, self.sp_alpha, self.sp_size):
            w.valueChanged.connect(self._style_changed)
        self.cb_heads.currentIndexChanged.connect(self._style_changed)
        self.bt_stroke.picked.connect(self._style_changed)
        self.bt_fill.picked.connect(self._style_changed)
        self.ed_text.textEdited.connect(self._text_changed)
        self.ed_text.editingFinished.connect(lambda: self.ctl.commit())
        self.ck_snap.toggled.connect(self._snap_changed)
        QtGui.QShortcut(QtGui.QKeySequence.Undo, self, ctl.undo)
        QtGui.QShortcut(QtGui.QKeySequence("Delete"), self, ctl.delete_selected)
        QtGui.QShortcut(QtGui.QKeySequence("Escape"), self, self._escape)
        ctl.changed.connect(self.refresh)
        self._loading = False
        self.set_tool(ctl.tool)
        self._range_defaults()
        self.refresh()
        self.adjustSize()
        self.resize(max(600, self.width()), self.height())

    # ---- which frames ----
    def _range_defaults(self):
        m = self.main
        if m.seq is None:
            return
        rg = m.play_range() or (0, len(m.seq) - 1)
        for sp, v in ((self.sp_from, m.seq.frames[rg[0]]), (self.sp_to, m.seq.frames[rg[1]])):
            sp.blockSignals(True)
            sp.setValue(v)
            sp.blockSignals(False)

    def _from_inout(self):
        self._range_defaults()
        self.cb_on.setCurrentIndex(self.cb_on.findData("range"))
        self._frames_changed()

    def _show_range_controls(self):
        rng = self.cb_on.currentData() == "range"
        for w in (self.sp_from, self.lbl_to, self.sp_to, self.bt_inout):
            w.setVisible(rng)

    def apply_frames(self, s):
        """Set where shape s is shown from the 'Shown on' choice."""
        how = self.cb_on.currentData()
        s.pop("range", None)
        if how == "all":
            s["frame"] = None
        elif how == "range":
            a, b = sorted((self.sp_from.value(), self.sp_to.value()))
            s["frame"] = None
            s["range"] = [a, b]
        else:
            s["frame"] = self.ctl.frame_now() if s.get("frame") is None else s["frame"]

    def _frames_changed(self, *_):
        self._show_range_controls()
        if self._loading:
            return
        self.main.settings.setValue("draw_on", self.cb_on.currentData())
        s = self.ctl.selected()
        if s is not None:
            self.ctl.push_undo()
            if self.cb_on.currentData() == "one":
                s["frame"] = self.ctl.frame_now()
            self.apply_frames(s)
            self.ctl.commit()
        self.main.viewer.update()

    def set_tool(self, k):
        self.ctl.tool = k
        for key, b in self.tool_btns.items():
            b.setChecked(key == k)
        self.main.viewer.update()

    def _escape(self):
        if self.ctl.sel:
            self.ctl.sel = None
            self.refresh()
            self.main.viewer.update()
        else:
            self.close()

    def focus_text(self, select_all=False):
        self.ed_text.setFocus()
        if select_all:
            self.ed_text.selectAll()

    def refresh(self):
        """Show the selected shape's look (or the look for the next ones)."""
        self._loading = True
        ctl = self.ctl
        s = ctl.selected()
        src = s if s is not None else ctl.style
        self.tool_btns[ctl.tool].setChecked(True)
        self.ck_outline.setChecked(bool(src.get("outline", True)))
        self.bt_stroke.set_colour(src.get("stroke", "#ff3b30"))
        self.sp_width.setValue(int(src.get("width", 3)))
        self.sp_salpha.setValue(int(src.get("stroke_alpha", 100)))
        self.ck_fill.setChecked(bool(src.get("fill_on", False)))
        self.bt_fill.set_colour(src.get("fill", "#ff3b30"))
        self.sp_alpha.setValue(int(src.get("fill_alpha", 25)))
        self.cb_heads.setCurrentIndex(max(0, self.cb_heads.findData(src.get("heads", "end"))))
        self.sp_size.setValue(int(src.get("text_size", 16)))
        if s is not None:
            if self.ed_text.text() != (s.get("text") or ""):
                self.ed_text.setText(s.get("text") or "")
            if s.get("range"):
                self.cb_on.setCurrentIndex(self.cb_on.findData("range"))
                self.sp_from.setValue(int(s["range"][0]))
                self.sp_to.setValue(int(s["range"][1]))
            else:
                self.cb_on.setCurrentIndex(self.cb_on.findData("all" if s.get("frame") is None else "one"))
        else:
            self.ed_text.clear()
        self._show_range_controls()
        self.ed_text.setEnabled(s is not None)
        self.ed_text.setPlaceholderText("a few words next to the shape, e.g. 'seam', 'flicker here'" if s is not None
                                        else "select or draw a shape to give it a text")
        heads_used = (s is None) or s["type"] == "arrow"
        self.cb_heads.setEnabled(heads_used)
        n = len(ctl.visible_shapes())
        self.setWindowTitle(f"Draw – {n} shape(s) here" if n else "Draw")
        self._loading = False

    def _style_changed(self, *_):
        if self._loading:
            return
        ctl = self.ctl
        st = {"outline": self.ck_outline.isChecked(), "stroke": self.bt_stroke.colour, "width": self.sp_width.value(),
              "stroke_alpha": self.sp_salpha.value(),
              "fill_on": self.ck_fill.isChecked(), "fill": self.bt_fill.colour, "fill_alpha": self.sp_alpha.value(),
              "heads": self.cb_heads.currentData(), "text_size": self.sp_size.value()}
        if not st["outline"] and not st["fill_on"]:
            st["outline"] = True                          # never invisible
            self.ck_outline.blockSignals(True)
            self.ck_outline.setChecked(True)
            self.ck_outline.blockSignals(False)
        ctl.style.update(st)
        ctl.save_style()
        s = ctl.selected()
        if s is not None:
            ctl.push_undo()
            for k, v in st.items():
                if k == "heads" and s["type"] != "arrow":
                    continue
                s[k] = v
            ctl.commit()
        self.main.viewer.update()

    def _text_changed(self, t):
        s = self.ctl.selected()
        if s is not None:
            s["text"] = t
            self.main.viewer.update()

    def _snap_changed(self, on):
        self.ctl.snap_on = bool(on)
        self.main.settings.setValue("draw_snap", bool(on))

    def clear_frame(self):
        ctl = self.ctl
        here = ctl.visible_shapes()
        if not here:
            return
        if QtWidgets.QMessageBox.question(self, "Draw", f"Delete the {len(here)} shape(s) on this frame "
                                                        "(including the ones on all frames)?") != \
                QtWidgets.QMessageBox.Yes:
            return
        ctl.push_undo()
        ids = {s["id"] for s in here}
        self.main.shapes[:] = [s for s in self.main.shapes if s["id"] not in ids]
        ctl.sel = None
        ctl.commit()

    def closeEvent(self, e):
        self.ctl.drag = None
        if self.ctl.purge_empty_texts():
            self.ctl.commit()
        super().closeEvent(e)
        self.main._sync_window_buttons()
        self.main.viewer.unsetCursor()
        self.main.viewer.update()


# ---- shapes written into exported pictures / videos / contact sheets -------------------------------------------------
class _Renderer:
    """Draws shapes into an image of the exported size (same look as on screen, sizes scaled to the picture)."""

    def __init__(self, full_w, full_h, crop_x, crop_y, scale, out_w, out_h):
        self.fw, self.fh = full_w, full_h
        self.cx, self.cy, self.s = crop_x, crop_y, max(1e-6, scale)
        self.out_w, self.out_h = out_w, out_h
        # line / text sizes: as on a 1920 px wide screen; small pictures (contact sheets) get smaller ones
        self.k = max(out_w / 1920.0, min(1.0, out_w / 800.0))

    def to_screen(self, x, y):
        return QtCore.QPointF((x - self.cx) / self.s, (y - self.cy) / self.s)

    def active(self):
        return False

    _font = staticmethod(Controller._font)
    text_box = Controller.text_box
    _paint_shape = Controller._paint_shape


def apply(rgb, o, i, full_w, full_h):
    """rgb: float h × w × 3 display values – the shapes of frame i drawn over it (a new array)."""
    import numpy as np
    shapes = getattr(o, "shapes", None)
    if not shapes or o.seq is None:
        return rgb
    f = o.seq.frames[i]
    here = [s for s in shapes if Controller.on_frame(s, f)]
    if not here:
        return rgb
    h, w = rgb.shape[:2]
    u0, v0, _u1, _v1 = getattr(o, "eye", (0.0, 0.0, 1.0, 1.0))
    sc = full_w / max(1.0, w / max(1e-6, (_u1 - u0))) if full_w else 1.0
    r = _Renderer(full_w, full_h, u0 * full_w, v0 * full_h, sc, w, h)
    img = QtGui.QImage(w, h, QtGui.QImage.Format_RGBA8888_Premultiplied)
    img.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing)
    for s in here:
        s2 = dict(s)
        s2["width"] = max(1, int(round(float(s.get("width", 3)) * r.k)))
        s2["text_size"] = max(6, int(round(float(s.get("text_size", 16)) * r.k)))
        r._paint_shape(p, s2)
    p.end()
    a = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine() // 4, 4)[:, :w]
    a = a.astype(np.float32) / 255.0
    al = a[:, :, 3:4]
    out = np.array(rgb, np.float32, copy=True)
    out[:] = out * (1.0 - al) + a[:, :, :3]              # premultiplied: colour already times alpha
    return out
