"""Move / rotate / scale gizmo in the 3D view. Every change goes straight into the vertices
(transforms are always applied); rotation and scale turn around each object's pivot.

The gizmo is drawn with QPainter over the 3D view; the handles are hit-tested in screen space:
move – three arrows and three plane squares; rotate – three rings; scale – three axes with boxes and
a centre box for uniform scale. Axes are World (the file's X / Y / Z) or Local (each object's own,
from the file and turned along when the object is rotated)."""

import math

import numpy as np

AXIS_RGB = [(230, 70, 70), (120, 205, 60), (70, 130, 242)]
HOVER_RGB = (255, 214, 60)
SIZE_PX = 95.0
ANGLE_STEPS = [1, 5, 10, 15, 30, 45, 90]
SCALE_STEPS = [1, 5, 10, 25, 50]


def rotation(axis, angle):
    a = np.asarray(axis, np.float64)
    a = a / (np.linalg.norm(a) or 1.0)
    x, y, z = a
    c, s, C = math.cos(angle), math.sin(angle), 1 - math.cos(angle)
    return np.array([[c + x * x * C, x * y * C - z * s, x * z * C + y * s],
                     [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
                     [z * x * C - y * s, z * y * C + x * s, c + z * z * C]])


def orthonormal(m):
    """The rotation part of a 3×3 matrix (columns = axes), without scale or shear."""
    try:
        u, _s, vt = np.linalg.svd(np.asarray(m, np.float64))
        r = u @ vt
        if np.linalg.det(r) < 0:
            u[:, -1] *= -1
            r = u @ vt
        return r
    except np.linalg.LinAlgError:
        return np.identity(3)


class Gizmo:
    def __init__(self, main):
        self.main = main
        self.mode = "select"              # select / move / rotate / scale
        self.hover = None
        self.drag = None

    # ---------- where the gizmo is
    def r3d(self):
        return self.main.viewer.r3d

    def targets(self):
        """[(name, mesh indices, pivot, frame)] the gizmo works on, or [] (nothing to do)."""
        mw = self.main
        m = mw.viewer.model
        if m is None:
            return []
        grp, _note = mw._move_groups()
        if grp == []:                      # locked against moving
            return []
        if grp is None:                    # nothing selected: the whole model around its pivot
            return [(None, list(range(len(m.meshes))), np.asarray(mw.model_pivot, np.float64), np.identity(3))]
        return [(n, list(ix), np.asarray(mw._obj_pivot(n, ix), np.float64), mw._obj_frame(n, ix)) for n, ix in grp]

    def active(self):
        return self.mode not in ("select", "measure") and self.main.viewer.model is not None and bool(self.targets())

    def origin_axes(self):
        t = self.targets()
        if not t:
            return np.zeros(3), np.identity(3)
        o = np.mean([x[2] for x in t], axis=0)
        local = self.main.gizmo_local and len(t) >= 1
        A = t[0][3] if local else np.identity(3)
        return o, A

    def world_size(self, o):
        """Gizmo size in model units: SIZE_PX pixels at the gizmo's distance."""
        r = self.r3d()
        if not getattr(r, "_last", None):
            return 1.0
        _p, _v, W, H = r._last
        eye_m = np.linalg.inv(r.model_matrix())[:3, :3] @ r._eye()     # the eye in model space
        d = float(np.linalg.norm(eye_m - o)) or 1.0
        if getattr(r, "ortho", False):
            d = float(r.dist)                              # orthographic: the same size at any depth
        wpp = 2 * d * math.tan(math.radians(r.FOV) / 2) / max(1.0, H)
        return SIZE_PX * self.main.viewer.devicePixelRatioF() * wpp

    def _proj(self, p):
        r = self.r3d()
        q = r._project(p)
        if not q:
            return None
        dpr = self.main.viewer.devicePixelRatioF()
        return np.array([q[0] / dpr, q[1] / dpr])

    def ray(self, x, y):
        """Model-space ray (origin, direction) through the logical pixel (x, y)."""
        r = self.r3d()
        proj, view, W, H = r._last
        dpr = self.main.viewer.devicePixelRatioF()
        inv = np.linalg.inv(proj @ view @ r.model_matrix())
        nx, ny = x * dpr / W * 2 - 1, 1 - y * dpr / H * 2
        a = inv @ np.array([nx, ny, -1.0, 1.0])
        b = inv @ np.array([nx, ny, 1.0, 1.0])
        o = a[:3] / a[3]
        d = b[:3] / b[3] - o
        return o, d / (np.linalg.norm(d) or 1.0)

    @staticmethod
    def _plane_hit(ro, rd, po, n):
        den = float(np.dot(rd, n))
        if abs(den) < 1e-6:
            return None
        t = float(np.dot(po - ro, n)) / den
        return ro + rd * t

    # ---------- handles in screen space
    def handles(self):
        """[(key, kind, screen points)] – kind: 'line', 'poly' (filled area) or 'ring'."""
        o, A = self.origin_axes()
        S = self.world_size(o)
        out = []
        po = self._proj(o)
        if po is None:
            return []
        if self.mode in ("move", "scale"):
            for i, k in enumerate("xyz"):
                e = self._proj(o + A[:, i] * S)
                if e is not None:
                    out.append((k, "line", [po, e]))
            if self.mode == "move":
                h = 10.0                              # the centre: move freely, along the screen
                out.append(("c", "circle", [po + (h * math.cos(a_), h * math.sin(a_))
                                            for a_ in np.linspace(0, 2 * math.pi, 25)]))
                for k, (i, j) in (("xy", (0, 1)), ("yz", (1, 2)), ("xz", (0, 2))):
                    pts = [self._proj(o + (A[:, i] * a + A[:, j] * b) * S) for a, b in
                           ((0.25, 0.25), (0.5, 0.25), (0.5, 0.5), (0.25, 0.5))]
                    if all(p is not None for p in pts):
                        out.append((k, "poly", pts))
            else:
                h = 7.0
                out.append(("xyz", "poly", [po + (-h, -h), po + (h, -h), po + (h, h), po + (-h, h)]))
        elif self.mode == "rotate":
            for i, k in enumerate("xyz"):
                u, v = A[:, (i + 1) % 3], A[:, (i + 2) % 3]
                pts = [self._proj(o + (u * math.cos(t) + v * math.sin(t)) * S * 0.9)
                       for t in np.linspace(0, 2 * math.pi, 65)]
                if all(p is not None for p in pts):
                    out.append((k, "ring", pts))
        return out

    def hit(self, x, y):
        if not self.active():             # select mode, or nothing to move (e.g. locked against moving)
            return None
        p = np.array([x, y], np.float64)
        best, bd = None, 8.0
        for key, kind, pts in self.handles():
            if kind == "circle":                      # the centre wins when the cursor is on it
                if float(np.linalg.norm(p - np.mean(pts, axis=0))) <= 12.0:
                    return key
                continue
            if kind == "poly":
                if _inside(p, pts):
                    return key
                continue
            segs = zip(pts[:-1], pts[1:])
            for a, b in segs:
                d = _seg_dist(p, a, b)
                if d < bd:
                    best, bd = key, d
        return best

    # ---------- drawing (QPainter, logical pixels)
    def paint(self, painter, dpr):
        if not self.active():
            return
        from PySide6 import QtCore, QtGui
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        if self.pivot_only():                                 # say so next to the gizmo
            o, _A = self.origin_axes()
            po = self._proj(o)
            if po is not None:
                f = painter.font()
                f.setBold(True)
                painter.setFont(f)
                r = QtCore.QRectF(po[0] - 150, po[1] - 36, 110, 18)
                painter.setPen(QtCore.Qt.NoPen)
                painter.setBrush(QtGui.QColor(20, 20, 24, 200))
                painter.drawRoundedRect(r, 3, 3)
                painter.setBrush(QtCore.Qt.NoBrush)
                painter.setPen(QtGui.QColor(255, 190, 110))
                painter.drawText(r, QtCore.Qt.AlignCenter, "PIVOT ONLY")
        active = self.drag["key"] if self.drag else self.hover
        for key, kind, pts in self.handles():
            ax = "xyz".index(key) if key in ("x", "y", "z") else None
            col = HOVER_RGB if key == active else (AXIS_RGB[ax] if ax is not None else (230, 230, 230))
            qc = QtGui.QColor(*col)
            if kind == "circle":
                c_ = np.mean(pts, axis=0)
                painter.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 150), 4.0))
                painter.setBrush(QtCore.Qt.NoBrush)
                painter.drawEllipse(QtCore.QPointF(*c_), 10.0, 10.0)
                painter.setPen(QtGui.QPen(QtGui.QColor(*(HOVER_RGB if key == active else (240, 240, 240))),
                                          2.4 if key == active else 1.8))
                painter.drawEllipse(QtCore.QPointF(*c_), 10.0, 10.0)
                continue
            if kind == "line":
                a, b = pts
                painter.setPen(QtGui.QPen(qc, 3.0 if key == active else 2.2, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
                painter.drawLine(QtCore.QPointF(*a), QtCore.QPointF(*b))
                d = b - a
                ln = float(np.hypot(*d)) or 1.0
                d = d / ln
                nrm = np.array([-d[1], d[0]])
                painter.setPen(QtCore.Qt.NoPen)
                painter.setBrush(qc)
                if self.mode == "move":            # arrow head
                    tip = b + d * 12
                    painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(*tip), QtCore.QPointF(*(b + nrm * 5)),
                                                         QtCore.QPointF(*(b - nrm * 5))]))
                else:                              # scale: a box at the end
                    painter.drawRect(QtCore.QRectF(b[0] - 5, b[1] - 5, 10, 10))
                painter.setBrush(QtCore.Qt.NoBrush)
            elif kind == "poly":
                qc2 = QtGui.QColor(qc)
                qc2.setAlpha(150 if key == active else 70)
                painter.setPen(QtGui.QPen(qc, 1.2))
                painter.setBrush(qc2)
                painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(*p) for p in pts]))
                painter.setBrush(QtCore.Qt.NoBrush)
            else:
                painter.setPen(QtGui.QPen(qc, 3.0 if key == active else 2.0))
                painter.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(*p) for p in pts]))
        if self.drag is not None and self.drag.get("snap_v") is not None:     # the vertex it sticks to
            pv = self._proj(self.drag["snap_v"])
            if pv is not None:
                for pen in (QtGui.QPen(QtGui.QColor(0, 0, 0, 180), 4), QtGui.QPen(QtGui.QColor(255, 214, 60), 2)):
                    painter.setPen(pen)
                    painter.setBrush(QtCore.Qt.NoBrush)
                    painter.drawRect(QtCore.QRectF(pv[0] - 7, pv[1] - 7, 14, 14))
        if self.drag and self.drag.get("text"):
            o, _A = self.origin_axes()
            po = self._proj(o)
            if po is not None:
                painter.setPen(QtGui.QColor(255, 214, 60))
                painter.drawText(QtCore.QPointF(po[0] + 14, po[1] - 14), self.drag["text"])

    # ---------- dragging
    def press(self, x, y):
        """Start dragging a handle under (x, y); True when the gizmo took the click."""
        if not self.active():
            return False
        key = self.hit(x, y)
        if key is None:
            return False
        m = self.main.viewer.model
        o, A = self.origin_axes()
        tg = self.targets()
        idx = sorted({i for t in tg for i in t[1]})
        snap = {i: (m.meshes[i].positions.astype(np.float64).copy(), m.meshes[i].normals.astype(np.float64).copy(),
                    None if m.meshes[i].edges is None else m.meshes[i].edges.astype(np.float64).copy(),
                    None if getattr(m.meshes[i], "node_pivot", None) is None else np.array(m.meshes[i].node_pivot))
                for i in idx}
        ro, rd = self.ray(x, y)
        n = None
        if self.mode == "move" and key == "c":       # the centre: the plane facing the camera
            po = self._proj(o)
            n = -self.ray(po[0], po[1])[1] if po is not None else A[:, 2]
        elif self.mode == "move" and len(key) == 2:
            n = A[:, 3 - "xyz".index(key[0]) - "xyz".index(key[1])]
        elif self.mode == "rotate":
            n = A[:, "xyz".index(key)]
        start_hit = self._plane_hit(ro, rd, o, n) if n is not None else None
        # animated characters: their top nodes (with the keys) are placed, not the vertices
        import anim3d
        sk = getattr(m, "skeleton", None)
        place, psnap = [], None
        if sk is not None:
            roots_all = set()
            for k_, (_n, ix, _pv, _f) in enumerate(tg):
                rts = anim3d.roots_of(sk, [i for i in ix if i in sk.skins])
                if rts:
                    place.append((k_, rts))
                    roots_all |= rts
            psnap = anim3d.place_snapshot(sk, roots_all) if roots_all else None
        self.drag = {"key": key, "x": x, "y": y, "o": o, "A": A, "S": self.world_size(o), "targets": tg,
                     "snap": snap, "n": n, "hit0": start_hit, "text": "",
                     "pivots": (dict(self.main.obj_pivots), np.array(self.main.model_pivot)),
                     "frames": dict(self.main.obj_frames),
                     "model_frame": np.array(getattr(self.main, "model_frame", np.identity(3))),
                     "place": place, "psnap": psnap, "xfsnap": self.main._xf_snapshot(idx)}
        self.r3d().set_check_highlights([])
        self.r3d().set_heat([])
        return True

    def move(self, x, y):
        if not self.drag:
            h = self.hit(x, y) if self.active() else None
            if h != self.hover:
                self.hover = h
                self.main.viewer.update()
            return
        d = self.drag
        mw = self.main
        key, o, A = d["key"], d["o"], d["A"]
        hold = self._held()             # Shift / Ctrl+Shift / Ctrl held: steps while dragging (as the guides)
        M = np.identity(3)
        t = np.zeros(3)
        if self.mode == "move":
            if len(key) == 1 and key != "c":
                a = A[:, "xyz".index(key)]
                po, pe = self._proj(o), self._proj(o + a * d["S"])
                if po is None or pe is None:
                    return
                sd = pe - po
                L = float(np.hypot(*sd)) or 1.0
                amount = float(np.dot(np.array([x - d["x"], y - d["y"]]), sd / L)) / L * d["S"]
                st = self._move_step(hold)
                if st:
                    amount = round(amount / st) * st
                t = a * amount
                d["text"] = f"{key.upper()} {self._len(amount)}"
            else:
                ro, rd = self.ray(x, y)
                h = self._plane_hit(ro, rd, o, d["n"])
                if h is None or d["hit0"] is None:
                    return
                t = h - d["hit0"]
                c = A.T @ t
                st = self._move_step(hold)
                if st:
                    c = np.round(c / st) * st
                t = A @ c
                d["text"] = "  ".join(f"{k.upper()} {self._len(c['xyz'.index(k)])}" for k in
                                      ("xyz" if key == "c" else key))
            # Snap vertex: the pivot jumps onto a vertex near the cursor (any axis)
            d["snap_v"] = None
            if getattr(mw, "snap_vertex", False):
                r = self.r3d()
                dpr = mw.viewer.devicePixelRatioF()
                skip = set() if self.pivot_only() else {i for _n, ix, _p, _f in d["targets"] for i in ix}
                v = r.nearest_vertex(x * dpr, y * dpr, 14 * dpr, skip)
                if v is not None:
                    t = np.asarray(v, np.float64) - o
                    d["snap_v"] = np.asarray(v, np.float64)
                    d["text"] = "on a vertex"
        elif self.mode == "rotate":
            a = A[:, "xyz".index(key)]
            ro, rd = self.ray(x, y)
            h = self._plane_hit(ro, rd, o, a)
            if h is None or d["hit0"] is None or abs(float(np.dot(rd, a))) < 0.08:
                ang = (x - d["x"] - (y - d["y"])) * 0.01      # ring seen edge-on: drag sideways
            else:
                v0, v1 = d["hit0"] - o, h - o
                ang = math.atan2(float(np.dot(np.cross(v0, v1), a)), float(np.dot(v0, v1)))
                d["acc"] = d.get("acc", 0.0)
                prev = d.get("prev", 0.0)                     # unwrap past ±180°
                dlt = ang - prev
                if dlt > math.pi:
                    dlt -= 2 * math.pi
                elif dlt < -math.pi:
                    dlt += 2 * math.pi
                d["acc"] += dlt
                d["prev"] = ang
                ang = d["acc"]
            deg = math.degrees(ang)
            ast = {"shift": 15, "ctrlshift": 45, "ctrl": 1}.get(hold) or (mw.angle_step if mw.snap_angle else 0)
            if ast:
                deg = round(deg / ast) * ast
            M = rotation(a, math.radians(deg))
            d["text"] = f"{key.upper()} {deg:+.1f}°"
            d["R"] = M
        else:                                                 # scale
            if key == "xyz":
                f = max(0.01, 1.0 + ((x - d["x"]) - (y - d["y"])) / 120.0)
                s = np.array([f, f, f])
            else:
                i = "xyz".index(key)
                po, pe = self._proj(o), self._proj(o + A[:, i] * d["S"])
                if po is None or pe is None:
                    return
                sd = pe - po
                L = float(np.hypot(*sd)) or 1.0
                f = max(0.01, 1.0 + float(np.dot(np.array([x - d["x"], y - d["y"]]), sd / L)) / L)
                s = np.ones(3)
                s[i] = f
            sst = {"shift": 10, "ctrlshift": 50, "ctrl": 1}.get(hold) or (mw.scale_step if mw.snap_scale else 0)
            if sst:
                st = sst / 100.0
                f = max(st, round(f / st) * st)
                s = np.where(s != 1.0, f, 1.0) if key != "xyz" else np.array([f, f, f])
            M = A @ np.diag(s) @ A.T
            d["text"] = f"{key.upper()} {f * 100:.0f} %"
        self._apply(M, t)

    def _turn_names(self, d):
        """The objects whose pivot axes a pivot turn changes: the selected ones, else all of them."""
        names = [n for n, _ix, _pv, _fr in d["targets"] if n is not None]
        if not names:
            names = [g[0] for g in self.main.objects_panel.groups]
        return names

    def pivot_only(self):
        return self.mode in ("move", "rotate") and getattr(self.main, "pivot_only", False)

    def _apply(self, M, t):
        """Set the vertices to (snapshot transformed by M around each target's pivot) + t."""
        d = self.drag
        m = self.main.viewer.model
        mw = self.main
        if self.pivot_only() and self.mode == "rotate":       # turn the pivot (its axes) only
            for nm in self._turn_names(d):
                f0 = d["frames"].get(nm)
                if f0 is None:
                    f0 = mw._obj_frame(nm, [])
                mw.obj_frames[nm] = orthonormal(M @ f0)
            if d["targets"] and d["targets"][0][0] is None:   # the whole model: its own pivot axes too
                mw.model_frame = orthonormal(M @ d.get("model_frame", np.identity(3)))
            d["M"], d["t"] = M, np.zeros(3)
            mw._update_pivot_marks()
            return
        if self.pivot_only():                                 # Move pivot only: the geometry stays
            for name, ix, pv, _fr in d["targets"]:
                if name is not None:
                    mw.obj_pivots[name] = d["pivots"][0].get(name, pv) + t
                else:
                    mw.model_pivot = d["pivots"][1] + t
                    single = mw._single_object()
                    if single:
                        mw.obj_pivots[single] = np.array(mw.model_pivot, np.float64)
            if mw._single_object() and d["targets"] and d["targets"][0][0] is not None:
                mw.model_pivot = np.array(mw.obj_pivots[d["targets"][0][0]], np.float64)
            d["M"], d["t"] = M, t
            mw._update_pivot_marks()
            return
        try:
            Ninv = np.linalg.inv(M).T
        except np.linalg.LinAlgError:
            Ninv = np.identity(3)
        flip = np.linalg.det(M) < 0
        placed = {}
        Xs = {}
        for k_, (_n, _ix, pv, _f) in enumerate(d["targets"]):     # what each target gets (Restore transforms)
            X = np.identity(4)
            X[:3, :3] = M
            X[:3, 3] = pv + t - M @ pv
            Xs[k_] = X
        if d.get("psnap"):
            import anim3d
            sk = m.skeleton
            Mu = M
            if self.mode == "scale":                          # a skeleton scales the same on all axes
                ev = np.linalg.eigvalsh((M + M.T) / 2)
                f_ = float(ev[np.argmax(np.abs(ev - 1.0))])
                Mu = np.identity(3) * f_
            for k_, rts in d["place"]:
                pv = d["targets"][k_][2]
                P = np.identity(4)
                P[:3, :3] = Mu
                P[:3, 3] = pv + t - Mu @ pv
                anim3d.place_apply(sk, {i: d["psnap"][i] for i in rts}, P)
                Xs[k_] = P
                for i in d["targets"][k_][1]:
                    if i in sk.skins:
                        placed[i] = True
            mw.anim_bar.apply()
        for name, ix, pv, _fr in d["targets"]:
            for i in ix:
                if i in placed:
                    continue
                p0, n0, e0, np0 = d["snap"][i]
                me = m.meshes[i]
                me.positions = np.ascontiguousarray((p0 - pv) @ M.T + pv + t, np.float32)
                nn = n0 @ Ninv.T
                nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-30)
                me.normals = np.ascontiguousarray(nn, np.float32)
                if e0 is not None:
                    me.edges = np.ascontiguousarray((e0 - pv) @ M.T + pv + t, np.float32)
                if np0 is not None:
                    me.node_pivot = (np0 - pv) @ M.T + pv + t
                if flip != d.get("flipped", False):
                    pass
            if name is not None:
                mw.obj_pivots[name] = d["pivots"][0].get(name, pv) + t
        if d["targets"] and d["targets"][0][0] is None:       # whole model: every object's pivot goes along
            mp = d["pivots"][1]
            mw.model_pivot = mp + t
            for n, p in d["pivots"][0].items():
                mw.obj_pivots[n] = (np.asarray(p) - mp) @ M.T + mp + t
        r = self.r3d()
        r.dirty_meshes |= {i for _n, ix, _p, _f in d["targets"] for i in ix}
        d["M"], d["t"] = M, t
        d["X"] = Xs
        mw._update_pivot_marks()

    def release(self):
        if not self.drag:
            return
        d = self.drag
        self.drag = None
        changed = "M" in d and (np.any(np.abs(d["M"] - np.identity(3)) > 1e-12) or np.any(np.abs(d["t"]) > 0))
        if not changed:
            self.main.viewer.update()
            return
        mw = self.main
        if self.pivot_only() and self.mode == "rotate":       # the pivot turned: its own Undo step
            mw.edit_undo.append(("frames", d["frames"], set(mw.pivot_turned), d.get("model_frame")))
            for nm in self._turn_names(d):
                mw.pivot_turned.add(nm)
            mw._update_pivot_marks()
            mw.viewer.update()
            return
        if self.pivot_only():                                 # only the pivot moved: its own Undo step
            mw.edit_undo.append(("pivot", d["pivots"][0], d["pivots"][1], None))
            mw._update_pivot_marks()
            mw.viewer.update()
            return
        if self.mode == "rotate" and "R" in d:                # local axes turn with the object
            for name, ix, _pv, fr in d["targets"]:
                if name is not None:
                    mw.obj_frames[name] = orthonormal(d["R"] @ fr)
        mw.edit_undo.append(("xform", d["snap"], d["pivots"], d["frames"], d.get("psnap"), d.get("xfsnap")))
        for k_, X in d.get("X", {}).items():
            mw._xf_add(d["targets"][k_][1], X)
        mw._geometry_edited()

    @staticmethod
    def _held():
        from PySide6 import QtWidgets, QtCore
        k = QtWidgets.QApplication.keyboardModifiers()
        sh, ct = bool(k & QtCore.Qt.ShiftModifier), bool(k & QtCore.Qt.ControlModifier)
        return "ctrlshift" if sh and ct else "shift" if sh else "ctrl" if ct else None

    def _move_step(self, hold):
        """Move step: Shift the grid step, Ctrl+Shift 10 of them, Ctrl a tenth; else Snap grid (or none)."""
        g = self._grid_step()
        if hold:
            return g * {"shift": 1.0, "ctrlshift": 10.0, "ctrl": 0.1}[hold]
        return g if self.main.snap_grid else 0.0

    def _grid_step(self):
        return float(getattr(self.r3d(), "grid_step", 0) or 1.0)

    def _len(self, v):
        mpu = self.main._effective_units()[0]
        if mpu:
            import model3d
            return model3d.format_length(v * mpu)
        return f"{v:.4g}"


def _seg_dist(p, a, b):
    ab = b - a
    L = float(np.dot(ab, ab))
    if L < 1e-9:
        return float(np.hypot(*(p - a)))
    t = max(0.0, min(1.0, float(np.dot(p - a, ab)) / L))
    return float(np.hypot(*(p - (a + ab * t))))


def _inside(p, pts):
    inside = False
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        if (a[1] > p[1]) != (b[1] > p[1]):
            xc = a[0] + (p[1] - a[1]) * (b[0] - a[0]) / ((b[1] - a[1]) or 1e-12)
            if p[0] < xc:
                inside = not inside
    return inside
