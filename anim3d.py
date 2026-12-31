"""Animation of 3D models: skeletons (skinned characters) and moving objects, read with assimp.

Every mesh of an animated model gets skin data: its own joints (bones) with their weights, or – for a mesh
without bones – its node as the single joint, so objects that are only moved / turned animate too.
The pose is worked out on the CPU (numpy): node transforms from the keys, then each vertex from up to
four joints. The vertices go into Mesh.positions / normals and the renderer refills its buffers.
"""
import os

import numpy as np


class Skeleton:
    def __init__(self):
        self.names = []          # node names, parents first
        self.parent = []         # parent index or -1
        self.rest = []           # local 4×4 (rest)
        self.anims = []          # [Anim]
        self.skins = {}          # model mesh index -> Skin
        self.joint_nodes = set() # nodes that are joints of some skin (drawn as bones)

    def index(self, name):
        try:
            return self.names.index(name)
        except ValueError:
            return -1


class Anim:
    def __init__(self, name, duration, tps):
        self.name = name or "Take"
        self.tps = float(tps) if tps and tps > 0 else 25.0
        self.duration = float(duration) / self.tps      # seconds
        self.channels = {}       # node index -> (pt, pv(N,3), rt, rv(N,4 xyzw), st, sv(N,3)) times in seconds
        self._fps = False

    @property
    def file_fps(self):
        """The frame rate the animation was made at, or None: FBX keeps it (its ticks are frames); otherwise
        (glTF counts in seconds) it is read from the spacing of the keys, if they sit on a common rate."""
        if self._fps is not False:
            return self._fps
        common = (12, 15, 23.976, 24, 25, 29.97, 30, 48, 50, 59.94, 60, 90, 100, 120)
        fps = None
        if 5 <= self.tps <= 240 and abs(self.tps - 1000) > 1:
            fps = self.tps
        else:
            dts = []
            for ch in self.channels.values():
                for tt in (ch[0], ch[2], ch[4]):
                    if tt is not None and len(tt) > 2:
                        d = np.diff(np.asarray(tt, np.float64))
                        dts.append(d[d > 1e-6])
            if dts:
                d = np.concatenate(dts)
                if len(d):
                    f = 1.0 / float(np.median(d))
                    best = min(common, key=lambda c: abs(c - f))
                    if abs(best - f) / best < 0.03:
                        fps = float(best)
        self._fps = fps
        return fps


class Skin:
    def __init__(self, joints, offsets, jidx, jw, bind_pos, bind_nrm):
        self.joints = np.asarray(joints, np.int64)                 # (B,) node indices
        self.offsets = np.asarray(offsets, np.float64)             # (B,4,4)
        self.jidx = np.asarray(jidx, np.int64)                     # (V,4) into joints
        self.jw = np.asarray(jw, np.float32)                       # (V,4)
        self.bind_pos = np.asarray(bind_pos, np.float64)           # mesh space
        self.bind_nrm = np.asarray(bind_nrm, np.float64)
        self.flip = False                                          # mirrored node: faces were turned
        self.node = -1                                             # the mesh's node


def _mv(m, dt, n):
    if m is None:                                     # e.g. a bone without weights
        return np.zeros((0, n) if n > 1 else 0, dt)
    a = np.frombuffer(m, dt) if isinstance(m, memoryview) else np.asarray(m, dt)
    return a.reshape(-1, n) if n > 1 else a


def build(sc, mesh_map):
    """sc: the assimp scene; mesh_map: [(model mesh index, assimp mesh index, node name, flipped)].
    Returns a Skeleton, or None when the file has no animation."""
    if not getattr(sc, "animations", None):
        return None
    sk = Skeleton()

    def walk(n, p):
        i = len(sk.names)
        sk.names.append(n.name or f"node{i}")
        sk.parent.append(p)
        try:
            sk.rest.append(np.asarray(n.transformation, np.float64).reshape(4, 4))
        except Exception:                                     # noqa: BLE001
            sk.rest.append(np.identity(4))
        for c in n.children:
            walk(c, i)
    walk(sc.root_node, -1)
    sk.rest = np.array(sk.rest)

    for a in sc.animations:
        an = Anim(a.name, a.duration, a.ticks_per_second)
        for ch in a.channels:
            ni = sk.index(ch.node_name)
            if ni < 0:
                continue
            pt = _mv(ch.position_key_times, np.float64, 1) / an.tps
            pv = _mv(ch.position_key_values, np.float32, 3).astype(np.float64)
            rt = _mv(ch.rotation_key_times, np.float64, 1) / an.tps
            rv = _mv(ch.rotation_key_values, np.float32, 4).astype(np.float64)
            # assimp-py gives the rotation keys as x, y, z, w (checked against the rest pose)
            st = _mv(ch.scaling_key_times, np.float64, 1) / an.tps
            sv = _mv(ch.scaling_key_values, np.float32, 3).astype(np.float64)
            an.channels[ni] = (pt, pv, rt, rv, st, sv)
        sk.anims.append(an)
    if not sk.anims:
        return None

    for mi, ai, node_name, flipped in mesh_map:
        m = sc.meshes[ai]
        pos = np.asarray(m.vertices, np.float32).reshape(-1, 3)
        nrm = np.asarray(m.normals, np.float32).reshape(-1, 3) if m.normals else np.zeros_like(pos)
        V = len(pos)
        bones = list(m.bones or [])
        if bones:
            joints, offsets = [], []
            jidx = np.zeros((V, 4), np.int64)
            jw = np.zeros((V, 4), np.float32)
            for bi, b in enumerate(bones):
                ni = sk.index(b.node_name or b.name)
                joints.append(max(ni, 0))
                sk.joint_nodes.add(max(ni, 0))
                offsets.append(np.asarray(b.offset_matrix, np.float64).reshape(4, 4))
                ids = _mv(b.weight_vertex_ids, np.uint32, 1).astype(np.int64)
                ws = _mv(b.weights, np.float32, 1)
                for vid, w in zip(ids, ws):
                    if vid >= V or w <= 0:
                        continue
                    k = int(np.argmin(jw[vid]))                  # keep the four strongest
                    if w > jw[vid, k]:
                        jw[vid, k] = w
                        jidx[vid, k] = bi
            s = jw.sum(axis=1, keepdims=True)
            none = s[:, 0] <= 0
            jw = np.where(s > 0, jw / np.maximum(s, 1e-12), jw)
            if none.any():                                     # unweighted vertices follow the mesh's node
                ni = sk.index(node_name)
                joints.append(max(ni, 0))
                offsets.append(np.identity(4))
                jidx[none, 0] = len(joints) - 1
                jw[none, 0] = 1.0
            skin = Skin(joints, offsets, jidx, jw, pos, nrm)
        else:                                                  # a rigid object: its node is its joint
            ni = sk.index(node_name)
            skin = Skin([max(ni, 0)], [np.identity(4)], np.zeros((V, 4), np.int64),
                        np.tile(np.array([1, 0, 0, 0], np.float32), (V, 1)), pos, nrm)
        skin.flip = flipped
        skin.node = sk.index(node_name)                    # the mesh's own node (its space = bind_pos's)
        sk.skins[mi] = skin
    return sk


# ------------------------------------------------------------------ evaluation
def _interp(times, vals, t):
    if len(times) == 0:
        return None
    if len(times) == 1 or t <= times[0]:
        return vals[0]
    if t >= times[-1]:
        return vals[-1]
    k = int(np.searchsorted(times, t) - 1)
    t0, t1 = times[k], times[k + 1]
    f = 0.0 if t1 <= t0 else (t - t0) / (t1 - t0)
    return vals[k] * (1 - f) + vals[k + 1] * f


def _slerp(times, vals, t):
    if len(times) == 0:
        return None
    if len(times) == 1 or t <= times[0]:
        return vals[0]
    if t >= times[-1]:
        return vals[-1]
    k = int(np.searchsorted(times, t) - 1)
    t0, t1 = times[k], times[k + 1]
    f = 0.0 if t1 <= t0 else (t - t0) / (t1 - t0)
    a, b = vals[k], vals[k + 1]
    d = float(np.dot(a, b))
    if d < 0:
        b, d = -b, -d
    if d > 0.9995:
        q = a + (b - a) * f
    else:
        th = np.arccos(d)
        q = (np.sin((1 - f) * th) * a + np.sin(f * th) * b) / np.sin(th)
    return q / max(np.linalg.norm(q), 1e-12)


def _trs(p, q, s):
    x, y, z, w = q
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.identity(4)
    M[:3, :3] = R * s[None, :]
    M[:3, 3] = p
    return M


def _decompose(M):
    p = M[:3, 3].copy()
    s = np.linalg.norm(M[:3, :3], axis=0)
    R = M[:3, :3] / np.maximum(s[None, :], 1e-12)
    tr = R[0, 0] + R[1, 1] + R[2, 2]
    if tr > 0:
        S = np.sqrt(tr + 1.0) * 2
        q = [(R[2, 1] - R[1, 2]) / S, (R[0, 2] - R[2, 0]) / S, (R[1, 0] - R[0, 1]) / S, 0.25 * S]
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        S = np.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
        q = [0.25 * S, (R[0, 1] + R[1, 0]) / S, (R[0, 2] + R[2, 0]) / S, (R[2, 1] - R[1, 2]) / S]
    elif R[1, 1] > R[2, 2]:
        S = np.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
        q = [(R[0, 1] + R[1, 0]) / S, 0.25 * S, (R[1, 2] + R[2, 1]) / S, (R[0, 2] - R[2, 0]) / S]
    else:
        S = np.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
        q = [(R[0, 2] + R[2, 0]) / S, (R[1, 2] + R[2, 1]) / S, 0.25 * S, (R[1, 0] - R[0, 1]) / S]
    return p, np.array(q), s


def globals_at(sk, anim, t):
    """World (scene root) 4×4 of every node at time t (seconds); anim None: the rest pose."""
    n = len(sk.names)
    G = np.empty((n, 4, 4))
    for i in range(n):
        L = sk.rest[i]
        if anim is not None and i in anim.channels:
            pt, pv, rt, rv, st, sv = anim.channels[i]
            p0, q0, s0 = _decompose(L)
            p = _interp(pt, pv, t)
            q = _slerp(rt, rv, t)
            s = _interp(st, sv, t)
            L = _trs(p0 if p is None else p, q0 if q is None else q, s0 if s is None else s)
        G[i] = L if sk.parent[i] < 0 else G[sk.parent[i]] @ L
    return G


# ---------- placing a whole animated character (move / turn / uniform scale, the animation kept)
def top_of(sk, i):
    while i >= 0 and sk.parent[i] >= 0:
        i = sk.parent[i]
    return i


def roots_of(sk, meshes):
    """The top nodes (parent -1) the skins of these meshes hang under."""
    out = set()
    for mi in meshes:
        s = sk.skins.get(mi)
        if s is None:
            continue
        out |= {top_of(sk, int(j)) for j in s.joints}
        if s.node >= 0:
            out.add(top_of(sk, s.node))
    return out


def characters(sk):
    """[(roots, meshes)]: skinned meshes that move together (they share top nodes) – one per character."""
    groups = []
    for mi in sorted(sk.skins):
        r = roots_of(sk, [mi])
        hit = [g for g in groups if g[0] & r]
        for g in hit:
            groups.remove(g)
            r |= g[0]
        groups.append((r, {mi}.union(*[g[1] for g in hit]) if hit else {mi}))
    return groups


def place_snapshot(sk, roots):
    return {i: (np.array(sk.rest[i], np.float64),
                {k: an.channels[i] for k, an in enumerate(sk.anims) if i in an.channels}) for i in roots}


def place_restore(sk, snap):
    for i, (L, chans) in snap.items():
        sk.rest[i] = L
        for k, ch in chans.items():
            sk.anims[k].channels[i] = ch
    _forget(sk)


def _forget(sk):
    for an in sk.anims:
        an.__dict__.pop("_root", None)


def place_apply(sk, snap, P):
    """Put P (4×4: a turn, a uniform scale, a move – model space) in front of the top nodes in snap, keys
    included: P·T(p)·R(q)·S(s) = T(P·p)·R(Rp·q)·S(k·s) when P's scale k is the same on all axes."""
    P = np.asarray(P, np.float64)
    k = float(np.cbrt(abs(np.linalg.det(P[:3, :3])))) or 1.0
    Rp = P[:3, :3] / k
    qp = _decompose(np.block([[Rp, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))[1]

    def qmul(a, b):                                     # xyzw quaternions, a·b
        ax, ay, az, aw = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
        bx, by, bz, bw = b[..., 0], b[..., 1], b[..., 2], b[..., 3]
        return np.stack([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                         aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz], -1)
    for i, (L, chans) in snap.items():
        sk.rest[i] = P @ L
        for ak, (pt, pv, rt, rv, st, sv) in chans.items():
            npv = None if pv is None else np.asarray(pv, np.float64) @ (k * Rp).T + P[:3, 3]
            nrv = None if rv is None else qmul(np.broadcast_to(qp, np.shape(rv)), np.asarray(rv, np.float64))
            nsv = None if sv is None else np.asarray(sv, np.float64) * k
            sk.anims[ak].channels[i] = (pt, npv, rt, nrv, st, nsv)
    _forget(sk)


def first_frame_points(sk, model, meshes, anim):
    """The posed vertices of some skinned meshes at the start of a take (the rest pose without one)."""
    G = globals_at(sk, anim, 0.0)
    pts = [skin_mesh(sk.skins[mi], G)[0] for mi in meshes if mi in sk.skins]
    return np.concatenate(pts).astype(np.float64) if pts else np.zeros((0, 3))


def skin_mesh(skin, G):
    """Posed (positions, normals) float32 of one mesh."""
    mats = G[skin.joints] @ skin.offsets                    # (B,4,4)
    P = skin.bind_pos
    N = skin.bind_nrm
    outp = np.zeros_like(P)
    outn = np.zeros_like(N)
    for k in range(4):
        w = skin.jw[:, k]
        use = w > 0
        if not use.any():
            continue
        Mk = mats[skin.jidx[use, k]]                         # (v,4,4)
        wk = w[use][:, None]
        outp[use] += wk * (np.einsum("vij,vj->vi", Mk[:, :3, :3], P[use]) + Mk[:, :3, 3])
        outn[use] += wk * np.einsum("vij,vj->vi", Mk[:, :3, :3], N[use])
    ln = np.linalg.norm(outn, axis=1, keepdims=True)
    outn = outn / np.maximum(ln, 1e-12)
    return outp.astype(np.float32), outn.astype(np.float32)


def bone_lines(sk, G):
    """(a, b) world points: lines from each joint to its parent joint (the skeleton to draw)."""
    out = []
    for i in sk.joint_nodes:
        p = sk.parent[i]
        while p >= 0 and p not in sk.joint_nodes:
            p = sk.parent[p]
        if p >= 0:
            out.append((G[p][:3, 3], G[i][:3, 3]))
    return out


def _depth(sk, i):
    d = 0
    while sk.parent[i] >= 0:
        i = sk.parent[i]
        d += 1
    return d


def root_motion(sk, anim, up=1):
    """(node, start, travel): the node that carries the walk (Mixamo: Hips, else often 'root'), its world position
    at the start and its horizontal travel over the take (vector, up component 0). None if nothing travels."""
    if anim is None:
        return None
    cache = anim.__dict__.setdefault("_root", {})
    if up in cache:
        return cache[up]
    G0, G1 = globals_at(sk, anim, 0.0), globals_at(sk, anim, anim.duration)
    allp = np.array([G0[i][:3, 3] for i in range(len(sk.names))])
    size = float(np.ptp(allp, axis=0).max()) if len(allp) else 1.0
    joints = sk.joint_nodes or set(range(len(sk.names)))

    def carries_body(i):                               # most of the skeleton hangs under it (not an arm or a leg)
        n = 0
        for j in joints:
            k = j
            while k >= 0 and k != i:
                k = sk.parent[k]
            n += k == i
        return n >= 0.5 * len(joints)

    best = None
    for i in anim.channels:
        if anim.channels[i][0] is None or len(anim.channels[i][0]) < 2:
            continue
        d = G1[i][:3, 3] - G0[i][:3, 3]
        d[up] = 0.0
        travel = float(np.linalg.norm(d))
        if travel < max(size, 1e-6) * 0.05 or not carries_body(i):
            continue
        key = (_depth(sk, i), -travel)                 # the topmost moving node, then the one moving most
        if best is None or key < best[0]:
            best = (key, i, G0[i][:3, 3].copy(), d)
    cache[up] = None if best is None else (best[1], best[2], best[3])
    return cache[up]


def place_offset(sk, anim, t, G, mode, loops, up=1):
    """Horizontal offset (model space) to add to the pose. mode 'root': the real walk, plus the travel of the
    finished loops; 'place': the walk along its direction taken away (side sway kept), like Mixamo In Place."""
    rm = root_motion(sk, anim, up)
    if rm is None:
        return np.zeros(3)
    i, start, travel = rm
    if mode == "place":
        d = G[i][:3, 3] - start
        d[up] = 0.0
        u = travel / np.linalg.norm(travel)
        return -u * float(d @ u)
    return travel * loops


# ------------------------------------------------------------------ the bar under the 3D view
def make_bar(main):
    from PySide6 import QtCore, QtGui, QtWidgets
    s = main.settings

    class JumpSlider(QtWidgets.QSlider):
        """A click on the bar jumps straight there (as on the sequence timeline), then drags from there."""

        def mousePressEvent(self, e):
            if e.button() == QtCore.Qt.LeftButton:
                opt = QtWidgets.QStyleOptionSlider()
                self.initStyleOption(opt)
                handle = self.style().subControlRect(QtWidgets.QStyle.CC_Slider, opt,
                                                     QtWidgets.QStyle.SC_SliderHandle, self)
                if not handle.contains(e.position().toPoint()):
                    groove = self.style().subControlRect(QtWidgets.QStyle.CC_Slider, opt,
                                                         QtWidgets.QStyle.SC_SliderGroove, self)
                    x = e.position().x() - groove.x() - handle.width() / 2
                    span = max(1, groove.width() - handle.width())
                    self.setValue(QtWidgets.QStyle.sliderValueFromPosition(self.minimum(), self.maximum(),
                                                                          int(round(x)), span))
            super().mousePressEvent(e)

    class AnimBar(QtWidgets.QWidget):
        """Play / pause, take, time slider, speed, loop, bones, rest pose – for animated models."""

        def __init__(self):
            super().__init__(main)
            self.setObjectName("animbar")
            self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
            self.setStyleSheet("#animbar { background:#222224; }")
            vb = QtWidgets.QVBoxLayout(self)
            vb.setContentsMargins(6, 3, 6, 3)
            vb.setSpacing(2)
            h = QtWidgets.QHBoxLayout()                     # row 1: as the sequence bar (transport … timeline)
            h.setSpacing(4)
            vb.addLayout(h)
            h2 = QtWidgets.QHBoxLayout()                    # row 2: what only animations have
            vb.addLayout(h2)
            # the same timeline as for sequences: In / Out, markers, click and drag to scrub
            self.tl = type(main.timeline)(self)
            self.tl.scrubbed.connect(self._scrubbed)
            self.tl.markerMenu.connect(self._tl_menu)
            self.tl.markerEdit.connect(self.edit_marker)
            self.play_dir = 1                               # 1 forward, -1 backward (◀)
            self.marks = {}                                 # take index -> {"in", "out", "markers"}
            self.bt_in = QtWidgets.QToolButton()
            self.bt_in.setText("In")
            self.bt_in.setCheckable(True)
            self.bt_in.setAutoRaise(True)
            self.bt_in.setToolTip("In: the animation starts here (Alt+I, or I) – exports and playback use In – Out.\n"
                                  "Click again to clear it; Alt+X clears In and Out")
            self.bt_in.clicked.connect(lambda: self.set_in() if self.bt_in.isChecked() else self.clear_in_out(out=False))
            self.bt_out = QtWidgets.QToolButton()
            self.bt_out.setText("Out")
            self.bt_out.setCheckable(True)
            self.bt_out.setAutoRaise(True)
            self.bt_out.setToolTip("Out: the animation ends here (Alt+O; O is the Outliner in 3D).\n"
                                   "Click again to clear it")
            self.bt_out.clicked.connect(lambda: self.set_out() if self.bt_out.isChecked() else self.clear_in_out(in_=False))
            import glyphs

            def tbtn(text, tip, fn):                        # the same buttons as the sequence transport
                b = glyphs.GlyphButton(text)
                b.setToolTip(tip)
                b.setAutoRaise(True)
                b.setMinimumWidth(30)
                b.clicked.connect(fn)
                return b
            self.bt_first = tbtn("⏮", "Go to start (Home) – to In when set; press again for the first frame",
                                 lambda: self.go_edge(False))
            self.bt_prev = tbtn("◀|", "Previous frame (← or ,)", lambda: self.step(-1))
            self.bt_rev = tbtn("◀", "Play backwards (Shift+Space)", lambda: self.toggle(-1))
            self.bt_play = tbtn("▶", "Play / pause the animation (Space)", lambda: self.toggle(1))
            self.bt_next = tbtn("|▶", "Next frame (→ or .)", lambda: self.step(1))
            self.bt_last = tbtn("⏭", "Go to end (End) – to Out when set; press again for the last frame",
                                lambda: self.go_edge(True))
            self.sp_frame = QtWidgets.QSpinBox()
            self.sp_frame.setRange(1, 1)
            self.sp_frame.setToolTip("Frame number")
            self.sp_frame.setKeyboardTracking(False)
            self.sp_frame.valueChanged.connect(self._frame_spin)
            self.cb_loop = QtWidgets.QComboBox()            # as the sequence bar: Loop / Ping-Pong / Once
            for lab in ("Loop", "Ping-Pong", "Once"):
                self.cb_loop.addItem(lab)
            self.cb_loop.setToolTip("Loop, Ping-Pong (forward, then backward) or play Once")
            self.cb_take = QtWidgets.QComboBox()
            self.cb_take.setToolTip("The animations (takes) in the file")
            self.cb_take.currentIndexChanged.connect(self._take_changed)
            self.slider = JumpSlider(QtCore.Qt.Horizontal)
            self.slider.setRange(0, 1000)
            self.slider.setMinimumHeight(22)
            self.slider.setStyleSheet(                      # a bigger handle, easier to catch
                "QSlider::groove:horizontal { height: 6px; background: #3a3a3e; border-radius: 3px; }"
                "QSlider::sub-page:horizontal { background: #4a90d9; border-radius: 3px; }"
                "QSlider::handle:horizontal { width: 16px; height: 18px; margin: -6px 0; border-radius: 4px;"
                " background: #d8d8dc; border: 1px solid #222; }"
                "QSlider::handle:horizontal:hover { background: #ffffff; }")
            self.slider.valueChanged.connect(self._slider_moved)
            self.lbl = QtWidgets.QLabel()
            self.lbl.setMinimumWidth(170)
            self.lbl.setStyleSheet("color:#bbb;")
            self.cb_speed = QtWidgets.QComboBox()
            for v in (0.1, 0.25, 0.5, 1.0, 2.0):
                self.cb_speed.addItem(f"× {v:g}", v)
            self.cb_speed.setCurrentIndex(3)
            self.cb_speed.setToolTip("Playback speed (orange: not × 1)")
            self.cb_speed.view().setMinimumWidth(90)
            self.cb_speed.currentIndexChanged.connect(self._mark_speed)
            self.cb_fps = QtWidgets.QComboBox()
            self.cb_fps.setToolTip("Frame rate of the animation. 'File' plays it as it was made.\n"
                                   "Another rate plays its keys as frames at that rate – faster or slower,\n"
                                   "as when a file is imported with the wrong frame rate")
            self.cb_fps.currentIndexChanged.connect(self._fps_changed)
            self.cb_fps.view().setMinimumWidth(130)
            self.cb_step = QtWidgets.QComboBox()
            for label, v in (("Every frame", 0), ("On 2s", 2), ("On 3s", 3), ("12 fps look", -12),
                             ("8 fps look", -8)):
                self.cb_step.addItem(label, v)
            self.cb_step.setToolTip("Stepped playback, like hand-drawn animation: On 2s holds every pose for two\n"
                                    "frames (24 fps → 12 drawings a second), On 3s for three; '12 / 8 fps look' "
                                    "shows\n12 / 8 poses a second whatever the frame rate. The speed stays natural.")
            self.cb_step.view().setMinimumWidth(120)
            self.cb_step.setCurrentIndex(max(0, self.cb_step.findData(int(s.value("anim_step", 0)))))
            self.cb_step.currentIndexChanged.connect(self._step_changed)
            self.lb_fps = QtWidgets.QLabel()
            self.lb_fps.setStyleSheet("color:#f0a040;")
            self.ck_loop = QtWidgets.QCheckBox("Loop")
            self.ck_loop.setChecked(True)
            self.ck_loop.toggled.connect(lambda _=None: self._reset_walk())
            self.ck_pp = QtWidgets.QCheckBox("Ping-Pong")
            self.ck_pp.setToolTip("Play forward, then backward, and again (needs Loop)")
            self.ck_pp.setChecked(s.value("anim_pingpong", "false") in (True, "true"))
            self.ck_pp.toggled.connect(lambda on: (s.setValue("anim_pingpong", on), self._reset_walk()))
            self.ck_loop.toggled.connect(self.ck_pp.setEnabled)
            self.cb_loop.setCurrentIndex(2 if not self.ck_loop.isChecked() else (1 if self.ck_pp.isChecked() else 0))
            self.cb_loop.currentIndexChanged.connect(self._loop_mode)
            self.dir = 1
            self.cb_place = QtWidgets.QComboBox()
            self.cb_place.addItem("Root motion", "root")
            self.cb_place.addItem("In place", "place")
            self.cb_place.setToolTip("Root motion: the character really walks (each loop goes on from where the last "
                                     "one ended).\nIn place: it walks on the spot (like Mixamo In Place)")
            self.cb_place.setCurrentIndex(1 if s.value("anim_place", "root") == "place" else 0)
            self.cb_place.currentIndexChanged.connect(self._place_changed)
            self.ck_follow = QtWidgets.QCheckBox("Follow")
            self.ck_follow.setToolTip("The camera goes along with a walking character (the grid stays put)")
            self.ck_follow.setChecked(s.value("anim_follow", "true") in (True, "true"))
            self.ck_follow.toggled.connect(lambda on: s.setValue("anim_follow", on))
            self.ck_bones = QtWidgets.QCheckBox("Bones")
            self.ck_bones.setToolTip("Show the skeleton over the model")
            self.ck_bones.setChecked(s.value("anim_bones", "false") in (True, "true"))
            self.ck_bones.toggled.connect(lambda on: (s.setValue("anim_bones", on), main.viewer.update()))
            self.ck_info = QtWidgets.QCheckBox("Info")
            self.ck_info.setToolTip("Big time, frame, speed and frame rate in the corner of the 3D view")
            self.ck_info.setChecked(s.value("anim_info", "false") in (True, "true"))
            self.ck_info.toggled.connect(lambda on: (s.setValue("anim_info", on), main.viewer.update()))
            self.bt_rec = QtWidgets.QToolButton()
            self.bt_rec.setText("● Record…")
            self.bt_rec.setToolTip("Record the 3D view of the animation as a video or a picture sequence (Ctrl+Shift+R)")
            self.bt_rec.clicked.connect(main.show_record)
            self.bt_snd = QtWidgets.QToolButton()          # a sound to the animation (for review)
            self.bt_snd.setText("♪")
            self.bt_snd.setAutoRaise(True)
            self.bt_snd.setPopupMode(QtWidgets.QToolButton.InstantPopup)
            self.snd_menu = QtWidgets.QMenu(self)
            self.snd_menu.aboutToShow.connect(self._fill_snd_menu)
            self.bt_snd.setMenu(self.snd_menu)
            self.bt_snd.installEventFilter(main)            # the mouse wheel over ♪ sets the volume
            self.snd = None                                 # audio.Track of this model
            self.snd_offset = 0.0                           # the sound starts at this animation time (s)
            self.bt_freeze = QtWidgets.QToolButton()
            self.bt_freeze.setText("Freeze pose")
            self.bt_freeze.setToolTip("Make the model a still mesh in the pose shown now – no bones, no animation\n"
                                      "(like Unreal's Make Static Mesh). Export then saves that pose; Ctrl+Z undoes.")
            self.bt_freeze.clicked.connect(lambda: main.freeze_pose())
            self.bt_rest = QtWidgets.QToolButton()
            self.bt_rest.setText("Rest pose")
            self.bt_rest.setCheckable(True)
            self.bt_rest.setToolTip("The model as it is without animation (bind pose)")
            self.bt_rest.toggled.connect(lambda _=None: (setattr(self, "_recentre", True), self._reset_walk()))
            self.slider.hide()                              # (kept for older code; the timeline is below)
            self.bt_snd.setStyleSheet("")
            for w in (self.bt_first, self.bt_prev, self.bt_rev, self.bt_play, self.bt_next, self.bt_last,
                      self.sp_frame, self.cb_fps, self.cb_step, self.cb_speed, self.bt_snd, self.bt_in, self.bt_out, self.cb_loop):
                h.addWidget(w)
            h.addWidget(self.tl, 1)
            self.ck_loop.hide()                             # (kept: the Loop / Ping-Pong list sets them)
            self.ck_pp.hide()
            for w in (self.cb_take, self.lbl, self.lb_fps, self.cb_place,
                      self.ck_follow, self.ck_bones, self.ck_info, self.bt_rest, self.bt_freeze, self.bt_rec):
                h2.addWidget(w, 1 if w is self.lbl else 0)
            self.timer = QtCore.QTimer(self)
            self.timer.setInterval(15)
            self.timer.timeout.connect(self._tick)
            self.clock = QtCore.QElapsedTimer()
            self.sk = None
            self.t = 0.0
            self.loops = 0
            self.last_off = None
            self.hide()

        # ---- model ----
        def set_model(self, model):
            self.set_playing(False)
            main.viewer.r3d.anim_bounds = None
            main.viewer.r3d.pose_bounds = None
            self.dir = 1
            self.sk = getattr(model, "skeleton", None) if model is not None else None
            if self.sk is None:
                self.hide()
                return
            self.cb_take.blockSignals(True)
            self.cb_take.clear()
            for a in self.sk.anims:
                self.cb_take.addItem(f"{a.name}  ({a.duration:.2f} s)")
            self.cb_take.blockSignals(False)
            self.cb_take.setCurrentIndex(0)
            self.t = 0.0
            self.loops = 0
            self.last_off = None
            self.bt_rest.setChecked(False)
            self._sync_place()
            self._fill_fps()
            self._load_marks()
            self._sync_tl()
            import model3d
            for mi in self.sk.skins:                    # outlines / X-Ray lines follow the pose
                me = model.meshes[mi] if mi < len(model.meshes) else None
                if me is not None and getattr(me, "edges", None) is not None and len(me.edges):
                    try:
                        self.sk.skins[mi].edge_ids = model3d.feature_edges(me.positions, me.indices, ids=True)
                    except Exception:                  # noqa: BLE001
                        pass
            self._load_sound(model)
            self.show()
            self.apply()
            r = main.viewer.r3d
            pb = getattr(r, "pose_bounds", None)
            if pb is not None:                          # the animation places the character away from the
                c = (pb[0] + pb[1]) / 2                 # rest pose (e.g. mocap far from 0, 0, 0): look at it
                if (np.any(c < np.asarray(model.bmin)) or np.any(c > np.asarray(model.bmax))) and \
                        not getattr(r, "cam_locked", False):
                    r.fit()

        def go_rest(self, why=""):
            """Tools that work on the model as it is rigged (Check model, collision): switch to the Rest pose."""
            if self.sk is None or self.bt_rest.isChecked():
                return False
            self.set_playing(False)
            self.bt_rest.setChecked(True)
            if why:
                main.statusBar().showMessage(f"{why}: the animated model is shown in its Rest pose", 6000)
            return True

        def anim(self):
            if self.sk is None or not self.sk.anims:
                return None
            return self.sk.anims[max(0, min(self.cb_take.currentIndex(), len(self.sk.anims) - 1))]

        def _fill_fps(self):
            a = self.anim()
            f = a.file_fps if a is not None else None
            keep = self.cb_fps.currentData()
            self.cb_fps.blockSignals(True)
            self.cb_fps.clear()
            self.cb_fps.addItem(f"File {f:g} fps" if f else "File (fps ?)", 0.0)
            for v in (12, 24, 25, 30, 50, 60):
                self.cb_fps.addItem(f"{v} fps", float(v))
            k = self.cb_fps.findData(keep) if keep else 0
            self.cb_fps.setCurrentIndex(max(0, k))
            self.cb_fps.blockSignals(False)
            self._fps_changed()

        def fps(self):
            """(frames per second to count and play in, speed factor against the file)."""
            a = self.anim()
            ff = a.file_fps if a is not None else None
            ch = float(self.cb_fps.currentData() or 0.0)
            if not ch:
                return (ff or float(main.sp_fps.value() or 30)), 1.0
            return ch, (ch / ff if ff else 1.0)

        # light text on a darker orange: the open list takes its text colour from the box, so dark text there
        # made the list unreadable
        ORANGE = "QComboBox { color: #ffffff; background: #c46f12; border: 1px solid #f0a040; }"

        LIST = ("QAbstractItemView { color: #e6e6e6; background: #2a2a2d; outline: 0; }"
                "QAbstractItemView::item { color: #e6e6e6; background: #2a2a2d; min-height: 20px; }"
                "QAbstractItemView::item:hover, QAbstractItemView::item:selected { color: #ffffff;"
                " background: #4a90d9; }")

        def _mark_speed(self, *_):
            """Speed or frame rate other than the file's: the box turns orange (its open list stays dark)."""
            k = self.fps()[1] if self.sk is not None else 1.0
            for cb, odd in ((self.cb_speed, float(self.cb_speed.currentData() or 1) != 1.0),
                            (self.cb_fps, abs(k - 1.0) > 1e-3),
                            (self.cb_step, bool(self.cb_step.currentData()))):
                cb.setStyleSheet(self.ORANGE if odd else "")
                cb.view().setStyleSheet(self.LIST if odd else "")
                w = cb.view().window()                      # the popup frame around the list
                if w is not None and w is not cb.window():
                    w.setStyleSheet("background: #2a2a2d;" if odd else "")

        def _step_changed(self, *_):
            main.settings.setValue("anim_step", int(self.cb_step.currentData() or 0))
            self._mark_speed()
            if self.sk is not None:
                self.apply()

        def pose_time(self, t):
            """The time whose pose is shown at t: stepped playback holds each pose for a few frames."""
            v = int(self.cb_step.currentData() or 0) if hasattr(self, "cb_step") else 0
            if not v:
                return t
            if v > 0:
                a = self.anim()
                ff = (a.file_fps if a is not None else None) or self.fps()[0]
                step = v / max(ff, 1e-6)
            else:
                step = 1.0 / float(-v)
            return np.floor(t / step + 1e-6) * step

        def _fps_changed(self, *_):
            self._mark_speed()
            a = self.anim()
            ff = a.file_fps if a is not None else None
            ch = float(self.cb_fps.currentData() or 0.0)
            if ch and ff and abs(ch - ff) > 0.01:
                self.lb_fps.setText(f"⚠ ×{ch / ff:.2f} – not the natural speed")
                self.lb_fps.setToolTip(f"The animation was made at {ff:g} fps; played at {ch:g} fps it runs "
                                       f"{'faster' if ch > ff else 'slower'} than meant")
                self.lb_fps.show()
            elif ch and not ff:
                self.lb_fps.setText("(the file's rate is not known – only the frame count changes)")
                self.lb_fps.setToolTip("")
                self.lb_fps.show()
            else:
                self.lb_fps.hide()
            if self.sk is not None:
                self.apply()

        def _take_changed(self, *_):
            self.t = 0.0
            self._recentre = True
            self._fill_fps()
            self._sync_tl()
            self._reset_walk()
            self._sync_place()

        def _sync_place(self):
            """Root motion / In place / Follow only for a take that travels."""
            rm = root_motion(self.sk, self.anim(), self._up()) if self.sk is not None else None
            for w in (self.cb_place, self.ck_follow):
                w.setEnabled(rm is not None)
                w.setToolTip(w.toolTip().split("\n\n")[0] + ("" if rm is not None else
                             "\n\nThis take does not move the character from its place."))

        def _place_changed(self, *_):
            s.setValue("anim_place", self.cb_place.currentData())
            self._reset_walk()

        def _reset_walk(self):
            """Back to where the walk started (new take, slider, rest pose, mode)."""
            self.loops = 0
            main.viewer.r3d.anim_bounds = None
            main.viewer.r3d._grid_dirty = True
            self.apply()

        def _up(self):
            return 2 if getattr(main.viewer.r3d, "z_up", False) else 1

        # ---- time ----
        def set_playing(self, on, d=None):
            on = bool(on) and self.sk is not None
            if d is not None:
                self.play_dir = -1 if d < 0 else 1
            back = on and self.play_dir < 0
            self.bt_play.setText("⏸" if on and not back else "▶")
            self.bt_rev.setText("⏸" if back else "◀")
            if on:
                self.bt_rest.setChecked(False)
                lo, hi = self.play_bounds()
                if back:
                    if self.t <= lo + 1e-6 or self.t > hi + 1e-6:  # at the start (or outside): from Out
                        self.t = hi
                        self.loops = 0
                elif self.t < lo - 1e-6 or self.t >= hi - 1e-6:      # outside In – Out (or at the end): from In
                    self.t = lo
                    self.loops = 0
                self.clock.start()
                self.timer.start()
            else:
                self.timer.stop()
                self._snd_stop()

        def toggle(self, d=1):
            """▶ / ◀ (Space / Shift+Space): pause when playing that way, otherwise play that way."""
            d = -1 if d < 0 else 1
            if self.timer.isActive() and self.play_dir == d:
                self.set_playing(False)
            else:
                self.set_playing(True, d)

        def go_edge(self, end):
            """Home / End: to In / Out when set (and not there yet), otherwise to the first / last frame."""
            a = self.anim()
            if a is None:
                return
            self.set_playing(False)
            self.bt_rest.setChecked(False)
            lo, hi = self.play_bounds()
            edge, full = (hi, a.duration) if end else (lo, 0.0)
            self.t = edge if self.range_idx() is not None and abs(self.t - edge) > 1e-6 else full
            self.loops = 0
            self.apply()

        def _frame_spin(self, v):
            if getattr(self, "_setting", False) or self.anim() is None:
                return
            self.set_playing(False)
            self.bt_rest.setChecked(False)
            self.t = self.t_of(v - 1)
            self.loops = 0
            self.apply()

        def _loop_mode(self, i):
            self.ck_loop.setChecked(i != 2)
            self.ck_pp.setChecked(i == 1)

        def _tick(self):
            a = self.anim()
            if a is None:
                return
            dt = self.clock.restart() / 1000.0
            lo, hi = self.play_bounds()                     # In – Out (or the whole take)
            span = max(hi - lo, 1e-6)
            pp = self.ck_loop.isChecked() and self.ck_pp.isChecked()
            if not pp:
                self.dir = self.play_dir
            self.t += dt * float(self.cb_speed.currentData()) * self.fps()[1] * self.dir
            if pp:                                         # forward, back, forward … (the walk goes back too)
                while self.t > hi or self.t < lo:
                    if self.t > hi:
                        self.t, self.dir = 2 * hi - self.t, -1
                    else:
                        self.t, self.dir = 2 * lo - self.t, 1
            elif self.t > hi:
                if self.ck_loop.isChecked():
                    self.loops += int((self.t - lo) // span)
                    self.t = lo + (self.t - lo) % span
                else:
                    self.t = hi
                    self.set_playing(False)
            elif self.t < lo:                              # backwards past the start
                if self.ck_loop.isChecked():
                    self.loops -= int((hi - self.t) // span)
                    self.t = hi - (hi - self.t) % span
                else:
                    self.t = lo
                    self.set_playing(False)
            self._snd_sync()
            self.apply()

        # ---- In / Out and markers (per take, remembered per model) ----
        def kf(self):
            a = self.anim()
            return (a.file_fps if a is not None and a.file_fps else self.fps()[0]) or 30.0

        def nframes(self):
            a = self.anim()
            return int(a.duration * self.kf() + 1e-6) + 1 if a is not None else 0

        def idx_of(self, t):
            return max(0, min(self.nframes() - 1, int(round(t * self.kf()))))

        def t_of(self, i):
            a = self.anim()
            return min(a.duration, max(0.0, i / self.kf())) if a is not None else 0.0

        def _st(self):
            k = self.cb_take.currentIndex()
            if k not in self.marks:
                self.marks[k] = {"in": None, "out": None, "markers": []}
            return self.marks[k]

        def range_idx(self):
            """(In, Out) frame indices, or None when neither is set."""
            st = self._st()
            if st["in"] is None and st["out"] is None:
                return None
            n = self.nframes()
            return (st["in"] or 0, n - 1 if st["out"] is None else st["out"])

        def play_bounds(self):
            a = self.anim()
            if a is None:
                return 0.0, 0.0
            rg = self.range_idx()
            return (self.t_of(rg[0]), self.t_of(rg[1])) if rg else (0.0, a.duration)

        def set_in(self):
            if self.anim() is None:
                return
            st = self._st()
            i = self.idx_of(self.t)
            st["in"] = i
            if st["out"] is not None and st["out"] < i:
                st["out"] = None
            self._marks_changed()

        def set_out(self):
            if self.anim() is None:
                return
            st = self._st()
            i = self.idx_of(self.t)
            st["out"] = i
            if st["in"] is not None and st["in"] > i:
                st["in"] = None
            self._marks_changed()

        def clear_in_out(self, in_=True, out=True):
            st = self._st()
            if in_:
                st["in"] = None
            if out:
                st["out"] = None
            self._marks_changed()

        def goto_in_out(self, end):
            rg = self.range_idx() or (0, self.nframes() - 1)
            self._scrubbed(rg[1] if end else rg[0])

        def _marker_k(self, frame):
            return next((k for k, mk in enumerate(self._st()["markers"]) if mk["frame"] == frame), None)

        def edit_marker(self, i=None):
            """Add a marker at frame index i (default: the frame shown), or edit the one there."""
            if self.anim() is None:
                return
            i = self.idx_of(self.t) if i is None or i is False else i
            frame = i + 1
            st = self._st()
            k = self._marker_k(frame)
            last = s.value("marker_colour", "#ff9f40")
            cur = st["markers"][k] if k is not None else {"name": "", "colour": last}
            import sys as _sys
            MD = getattr(_sys.modules[type(main).__module__], "MarkerDialog")
            dlg = MD(main, frame, cur.get("name", ""), cur.get("colour", last), list(range(1, self.nframes() + 1)),
                     existing=k is not None, length=cur.get("length", 1))
            if dlg.exec() != QtWidgets.QDialog.Accepted:
                return
            if dlg.deleted and k is not None:
                del st["markers"][k]
            else:
                v = dlg.value()
                if k is not None:
                    del st["markers"][k]
                j = self._marker_k(v["frame"])
                if j is not None:
                    del st["markers"][j]
                st["markers"].append(v)
                st["markers"].sort(key=lambda mk: mk["frame"])
                s.setValue("marker_colour", v["colour"])
            self._marks_changed()

        def add_marker(self, i, name="", colour="#ff9f40"):
            """Without the dialog (scripts, tests)."""
            st = self._st()
            k = self._marker_k(i + 1)
            if k is not None:
                del st["markers"][k]
            st["markers"].append({"frame": i + 1, "name": name, "colour": colour})
            st["markers"].sort(key=lambda mk: mk["frame"])
            self._marks_changed()

        def delete_marker(self, i):
            k = self._marker_k(i + 1)
            if k is not None:
                del self._st()["markers"][k]
                self._marks_changed()

        def jump_marker(self, d):
            fr = sorted(mk["frame"] for mk in self._st()["markers"])
            cf = self.idx_of(self.t) + 1
            cand = [f for f in fr if (f > cf if d > 0 else f < cf)]
            if cand:
                self._scrubbed((cand[0] if d > 0 else cand[-1]) - 1)

        def marker_times(self):
            """[(seconds, frame, name)] of the markers of this take."""
            return [(self.t_of(mk["frame"] - 1), mk["frame"], mk.get("name", "")) for mk in self._st()["markers"]]

        def _tl_menu(self, i, gpos):
            m = QtWidgets.QMenu(self)
            main._timeline_units_action(m)
            m.addSection("Markers")
            k = self._marker_k(i + 1)
            if k is None:
                m.addAction(f"Add marker at frame {i + 1}…\tCtrl+M").triggered.connect(lambda: self.edit_marker(i))
            else:
                mk = self._st()["markers"][k]
                m.addAction(f"Edit marker  {i + 1}" + (f" – {mk['name']}" if mk.get("name") else "") + "…"
                            ).triggered.connect(lambda: self.edit_marker(i))
                m.addAction("Delete marker").triggered.connect(lambda: self.delete_marker(i))
                ln = int(mk.get("length", 1) or 1)
                if ln > 1:
                    def inout(i=i, ln=ln):
                        st_ = self._st()
                        st_["in"], st_["out"] = i, min(self.nframes() - 1, i + ln - 1)
                        self._marks_changed()
                        self._scrubbed(i)
                    m.addAction(f"In / Out to this range  ({i + 1} – {i + ln})").triggered.connect(inout)
            n_mk = len(self._st()["markers"])
            a = m.addAction("Previous marker\tAlt+←")
            a.setEnabled(bool(n_mk))
            a.triggered.connect(lambda: self.jump_marker(-1))
            a = m.addAction("Next marker\tAlt+→")
            a.setEnabled(bool(n_mk))
            a.triggered.connect(lambda: self.jump_marker(1))
            a = m.addAction(f"Delete all markers  ({n_mk})")
            a.setEnabled(bool(n_mk))
            a.triggered.connect(lambda: (self._st().__setitem__("markers", []), self._marks_changed()))
            cb = getattr(main, "cam_bar", None)
            if cb is not None and cb.cam.key_at(i + 1) is not None:
                m.addSection("Camera key")
                m.addAction("Delete this camera key").triggered.connect(
                    lambda: (cb.cam.delete_key(i + 1), setattr(cb, "_last_applied", None), cb.sync_ui()))

                def mv(i=i):
                    to, ok = QtWidgets.QInputDialog.getInt(main, "Move camera key", "To frame:", i + 1, 1,
                                                           self.nframes())
                    if ok:
                        cb._key_dragged(i, to - 1)
                m.addAction("Move this camera key to frame…  (or drag it)").triggered.connect(mv)
            m.addSection("In / Out")
            m.addAction(f"In at frame {i + 1}\tAlt+I").triggered.connect(lambda: (self._scrubbed(i), self.set_in()))
            m.addAction(f"Out at frame {i + 1}\tAlt+O").triggered.connect(lambda: (self._scrubbed(i), self.set_out()))
            a = m.addAction("Clear In / Out\tAlt+X")
            a.setEnabled(self.range_idx() is not None)
            a.triggered.connect(lambda: self.clear_in_out())
            m.exec(gpos)

        def _store_key(self):
            mdl = main.viewer.model
            a = self.anim()
            if mdl is None or a is None or not getattr(mdl, "path", None):
                return None
            return f"{os.path.normcase(os.path.abspath(mdl.path))}|{a.name}"

        def _marks_changed(self):
            """Timeline, buttons and the remembered In / Out / markers (per model and take)."""
            st = self._st()
            key = self._store_key()
            if key:
                import json
                try:
                    allm = json.loads(s.value("anim_marks", "{}") or "{}")
                except ValueError:
                    allm = {}
                allm.pop(key, None)
                if st["in"] is not None or st["out"] is not None or st["markers"]:
                    allm[key] = st                          # newest last
                    for old in list(allm)[:max(0, len(allm) - 300)]:
                        allm.pop(old, None)
                s.setValue("anim_marks", json.dumps(allm))
            self._sync_tl()

        def _load_marks(self):
            import json
            try:
                allm = json.loads(s.value("anim_marks", "{}") or "{}")
            except ValueError:
                allm = {}
            mdl = main.viewer.model
            self.marks = {}
            if mdl is None or self.sk is None or not getattr(mdl, "path", None):
                return
            base = os.path.normcase(os.path.abspath(mdl.path))
            for k, a in enumerate(self.sk.anims):
                v = allm.get(f"{base}|{a.name}")
                if v:
                    self.marks[k] = {"in": v.get("in"), "out": v.get("out"), "markers": list(v.get("markers", []))}

        def _sync_tl(self):
            n = self.nframes()
            if n <= 0:
                self.tl.set_state(0, 0, [], set(), set())
                return
            st = self._st()
            self.tl.rng = self.range_idx()
            self.tl.markers = [(mk["frame"] - 1, mk["frame"], mk.get("name", ""), mk.get("colour", "#ff9f40"),
                                min(n - 1, mk["frame"] - 2 + max(1, int(mk.get("length", 1) or 1))),
                                max(1, int(mk.get("length", 1) or 1)))
                               for mk in st["markers"] if 0 < mk["frame"] <= n]
            try:
                self.tl.fps = float(self.kf())                # the animation's own frame rate for the seconds
            except Exception:                                 # noqa: BLE001
                pass
            self.tl.set_state(n, self.idx_of(self.t), list(range(1, n + 1)), set(range(n)), set())
            for b, on in ((self.bt_in, st["in"] is not None), (self.bt_out, st["out"] is not None)):
                b.blockSignals(True)
                b.setChecked(on)
                b.blockSignals(False)

        # ---- poses for exports (previews, turntables, recordings) ----
        def push_pose(self, kind="shown", t=None):
            """Put the model in a pose for a picture: 'shown' (as now), 'rest', 'in', 'out' or 'time' (t seconds).
            Returns what pop_pose needs to put things back."""
            keep = (self.t, self.bt_rest.isChecked(), self.timer.isActive(), self.loops, self.last_off)
            if self.sk is None:
                return keep
            self.set_playing(False)
            self.bt_rest.blockSignals(True)
            self.bt_rest.setChecked(kind == "rest")
            self.bt_rest.blockSignals(False)
            lo, hi = self.play_bounds()
            if kind == "in":
                self.t = lo
            elif kind == "out":
                self.t = hi
            elif kind == "time" and t is not None:
                self.t = float(t)
            self.apply()
            return keep

        # ---- sound (for review): one file per model, played along at the natural speed ----
        def _snd_key(self):
            m = main.viewer.model
            return os.path.normcase(os.path.abspath(m.path)) if m is not None and getattr(m, "path", "") else ""

        def _snd_map(self):
            import json
            try:
                return json.loads(main.settings.value("anim_sound", "{}") or "{}")
            except Exception:                              # noqa: BLE001
                return {}

        def _snd_save(self, entry):
            import json
            mp = self._snd_map()
            if entry is None:
                mp.pop(self._snd_key(), None)
            else:
                mp[self._snd_key()] = entry
            main.settings.setValue("anim_sound", json.dumps(mp))

        def _load_sound(self, model):
            import audio
            self._snd_stop()
            self.snd, self.snd_offset = None, 0.0
            e = self._snd_map().get(self._snd_key())
            if e and os.path.exists(e.get("path", "")):
                self.snd = audio.Track(e["path"], 0)
                self.snd_offset = float(e.get("offset", 0.0))
                audio.load_async(self.snd, lambda tr: None)
            self._snd_button()

        def _snd_button(self):
            on = self.snd is not None
            muted = on and not main.sound_on
            self.bt_snd.setStyleSheet("QToolButton { color: #777; text-decoration: line-through; }" if muted else
                                      "QToolButton { color: #6fd36f; font-weight: bold; }" if on else "")
            self.bt_snd.setToolTip((f"Sound: {self.snd.name} – starts at {self.snd_offset:g} s of the animation.\n"
                                    "It plays along at × 1 and the file's frame rate (silent at other speeds or "
                                    "backwards).\nM: sound on / off · mouse wheel: volume "
                                    f"({int(round(main.audio.volume * 100))} %)" + ("\nSound is OFF (M)" if muted else "")
                                    if on else
                                    "Attach a sound file to this animation (for review) – kept for this model"))

        def _fill_snd_menu(self):
            m = self.snd_menu
            m.clear()
            a = m.addAction("Sound on\tM")
            a.setCheckable(True)
            a.setChecked(main.sound_on)
            a.triggered.connect(main.toggle_sound)
            main.add_volume_row(m)
            m.addSeparator()
            m.addAction("Attach sound…").triggered.connect(self._attach_sound)
            a = m.addAction("Sound starts at…")
            a.setEnabled(self.snd is not None)
            a.triggered.connect(self._snd_set_offset)
            a = m.addAction("Remove sound")
            a.setEnabled(self.snd is not None)
            a.triggered.connect(self._snd_remove)
            if self.snd is not None:
                m.addSeparator()
                st = ("loading …" if not self.snd.ready else (f"error: {self.snd.error}" if self.snd.pcm is None else
                      f"{self.snd.name}  ({self.snd.seconds:.1f} s)"))
                i = m.addAction(st)
                i.setEnabled(False)
                if not main.audio.available:
                    i = m.addAction("(no sound device found)")
                    i.setEnabled(False)

        def _attach_sound(self):
            import audio
            import core
            if self.sk is None:
                return
            pats = " ".join("*" + x for x in sorted(audio.AUDIO_EXTS | core.VIDEO_EXTS))
            m = main.viewer.model
            p, _ = QtWidgets.QFileDialog.getOpenFileName(main, "Sound for this animation",
                                                         os.path.dirname(m.path) if m is not None else "",
                                                         f"Sound or video ({pats});;All (*)")
            if not p:
                return
            self._snd_save({"path": p, "offset": 0.0})
            self._load_sound(m)
            main.statusBar().showMessage(f"Sound attached: {os.path.basename(p)} – it starts with the animation "
                                         "(♪ ▸ Sound starts at… to move it)", 7000)

        def _snd_set_offset(self):
            if self.snd is None:
                return
            v, ok = QtWidgets.QInputDialog.getDouble(main, "Sound start", "The sound starts at (seconds of the "
                                                     "animation):", self.snd_offset, -36000, 36000, 3)
            if ok:
                self.snd_offset = float(v)
                self._snd_save({"path": self.snd.path, "offset": self.snd_offset})
                self._snd_stop()
                self._snd_button()

        def _snd_remove(self):
            self._snd_stop()
            self.snd = None
            self._snd_save(None)
            self._snd_button()

        def _snd_usable(self):
            s = self.snd
            if s is None or not s.ready or s.pcm is None or not main.sound_on or not main.audio.available:
                return False
            if self.bt_rest.isChecked() or self.dir < 0:
                return False
            k = self.fps()[1]
            return abs(float(self.cb_speed.currentData() or 1.0) - 1.0) < 1e-6 and abs(k - 1.0) < 1e-3

        def _snd_stop(self):
            if getattr(self, "_snd_playing", False):
                main.audio.stop()
                self._snd_playing = False

        def _snd_sync(self):
            """While playing: the sound runs with the animation; restarted after a jump or when it drifts."""
            if not self.timer.isActive() or not self._snd_usable():
                self._snd_stop()
                return
            lo, hi = self.play_bounds()
            want = self.t - self.snd_offset                # sound time for the frame shown
            loop = None
            if self.ck_loop.isChecked() and not self.ck_pp.isChecked():
                loop = (max(0.0, lo - self.snd_offset), max(0.0, hi - self.snd_offset))
            if want < 0 or want >= self.snd.seconds and loop is None:
                self._snd_stop()                           # before the sound starts / after it ended
                return
            if getattr(self, "_snd_playing", False) and main.audio.playing():
                pos = main.audio.position()
                if pos is None:
                    return
                d = pos - want
                if loop is not None and hi > lo:           # around the loop's end the two can be a lap apart
                    span = hi - lo
                    d = (d + span / 2) % span - span / 2
                if abs(d) < 0.12:
                    return
            main.audio.stop()
            self._snd_playing = bool(main.audio.play(self.snd, want, loop))

        def set_time(self, t):
            """For exports: the pose at t seconds (no camera jumps, no playback)."""
            self.t = float(t)
            self.apply()

        def pop_pose(self, keep):
            if self.sk is None:
                return
            self.t, rest, playing, self.loops, self.last_off = keep
            self.bt_rest.blockSignals(True)
            self.bt_rest.setChecked(rest)
            self.bt_rest.blockSignals(False)
            self.apply()
            if playing:
                self.set_playing(True)

        def _scrubbed(self, i):
            if self.anim() is None:
                return
            self.set_playing(False)
            self.bt_rest.setChecked(False)
            self.t = self.t_of(i)
            self.loops = 0
            self.apply()

        def _slider_moved(self, v):
            if getattr(self, "_setting", False):
                return
            a = self.anim()
            if a is None:
                return
            self.set_playing(False)
            self.bt_rest.setChecked(False)
            self.t = v / 1000.0 * a.duration
            self.loops = 0
            self.apply()

        def step(self, frames):
            a = self.anim()
            if a is None:
                return
            self.set_playing(False)
            fps = a.file_fps or self.fps()[0]                  # one key frame of the file
            self.t = min(max(0.0, self.t + frames / fps), a.duration)
            self.apply()

        # ---- pose ----
        def apply(self):
            if self.sk is None:
                return
            m = main.viewer.model
            r = main.viewer.r3d
            if m is None or getattr(m, "skeleton", None) is not self.sk:
                return
            a = None if self.bt_rest.isChecked() else self.anim()
            tp = self.pose_time(self.t)                    # stepped playback: the held pose
            G = globals_at(self.sk, a, tp)
            off = np.zeros(3)
            if a is not None and self.cb_place.isEnabled():
                off = place_offset(self.sk, a, tp, G, self.cb_place.currentData(), self.loops, self._up())
                if off.any():
                    G = G.copy()
                    G[:, :3, 3] += off
            self._follow(G, a)
            self.G = G
            cb = getattr(main, "cam_bar", None)
            if cb is not None and cb.cam.keys and a is not None:
                cb.anim_frame(self.idx_of(tp) + 1)          # camera keys: the animation is their clock
            for mi, skin in self.sk.skins.items():
                if mi < len(m.meshes):
                    p, n = skin_mesh(skin, G)
                    me = m.meshes[mi]
                    me.positions, me.normals = p, n
                    ei = getattr(skin, "edge_ids", None)
                    if ei is not None and len(ei) and ei.max() < len(p):
                        me.edges = np.ascontiguousarray(p[ei])
                    r.dirty_meshes.add(mi)
            # the posed model's size: Fit, clip planes and grid use it (a pose or a walk can be far from the rest)
            try:
                pts = [me.positions for me in m.meshes if len(me.positions)]
                r.pose_bounds = (np.min([q.min(0) for q in pts], axis=0), np.max([q.max(0) for q in pts], axis=0))
            except ValueError:
                r.pose_bounds = None
            self._grid_reach(off if a is not None else None, G, a)
            self._recentre_camera(r)
            dur = a.duration if a is not None else 0.0
            self._setting = True
            self.slider.setValue(int(round(self.t / dur * 1000)) if dur > 0 else 0)
            self._setting = False
            if a is not None:
                if self.tl.n != self.nframes():
                    self._sync_tl()
                else:
                    self.tl.cur = self.idx_of(self.t)
                    self.tl.update()
            fps, k = self.fps()
            kf = (a.file_fps or fps) if a is not None else fps     # frames are the file's keys
            if a is not None:
                n = int(dur * kf + 1e-6) + 1
                self._setting = True
                self.sp_frame.setRange(1, max(1, n))
                self.sp_frame.setValue(min(n, int(self.t * kf + 1e-6) + 1))
                self._setting = False
            self.lbl.setText("rest pose" if a is None else
                             f"{self.t / k:5.2f} / {dur / k:.2f} s   ·   frame {int(self.t * kf + 1e-6) + 1} / "
                             f"{int(dur * kf + 1e-6) + 1}")
            main.viewer.update()

        def _recentre_camera(self, r):
            """Rest pose on / off or another take: if the model jumped somewhere else (mocap is often metres
            from 0, 0, 0), the camera goes along – same angle and zoom."""
            pb = getattr(r, "pose_bounds", None)
            c = None if pb is None else (np.asarray(pb[0], np.float64) + np.asarray(pb[1], np.float64)) / 2
            prev, self._pose_c = getattr(self, "_pose_c", None), c
            if not getattr(self, "_recentre", False):
                return
            self._recentre = False
            if c is None or prev is None or getattr(r, "cam_locked", False):
                return
            size = float(np.linalg.norm(np.asarray(pb[1]) - np.asarray(pb[0]))) or 1.0
            d = c - prev
            if float(np.linalg.norm(d)) < size * 0.5:      # still around the same place: leave the camera
                return
            w = (np.asarray(r.model_matrix(), np.float64) @ np.append(d, 0.0))[:3]
            r.target = np.asarray(r.target, np.float64) + w
            self.last_off = None

        def _grid_reach(self, off, G, a):
            """Let the grid grow with the posed model (it is made from the rest size otherwise)."""
            r = main.viewer.r3d
            pb = getattr(r, "pose_bounds", None)
            if pb is None:
                if getattr(r, "anim_bounds", None) is not None:
                    r.anim_bounds = None
                    r._grid_dirty = True
                return
            lo, hi = np.asarray(pb[0], np.float64), np.asarray(pb[1], np.float64)
            ob = getattr(r, "anim_bounds", None)
            if ob is None:
                r.anim_bounds = (lo, hi)
                r._grid_dirty = True
                return
            nlo, nhi = np.minimum(ob[0], lo), np.maximum(ob[1], hi)
            step = float(getattr(r, "grid_step", 0) or 0)
            if step <= 0 or np.abs(nlo - ob[0]).max() > step or np.abs(nhi - ob[1]).max() > step:
                r.anim_bounds = (nlo, nhi)
                r._grid_dirty = True

        def _follow(self, G, a):
            """Follow: move the camera target by as much as the walking node moved since the last frame."""
            rm = root_motion(self.sk, a, self._up()) if a is not None else None
            pos = None if rm is None else G[rm[0]][:3, 3].copy()
            if pos is not None:
                pos[self._up()] = 0.0
            last, self.last_off = self.last_off, pos
            if pos is None or last is None or not self.ck_follow.isChecked() or not self.ck_follow.isEnabled():
                return
            r = main.viewer.r3d
            if getattr(r, "cam_locked", False):         # Lock camera: Follow waits
                return
            d = np.append(pos - last, 0.0)
            w = (np.asarray(r.model_matrix(), np.float64) @ d)[:3]
            r.target = np.asarray(r.target, np.float64) + w

        def info_lines(self):
            """Time, frame, speed and frame rate – for the big read-out and the burn-in."""
            a = None if self.bt_rest.isChecked() else self.anim()
            if a is None:
                return ["Rest pose"]
            fps, k = self.fps()
            kf = a.file_fps or fps
            sp = float(self.cb_speed.currentData() or 1.0)
            return [f"{self.t / k:6.2f} s", f"Frame {int(self.t * kf + 1e-6) + 1} / {int(a.duration * kf + 1e-6) + 1}",
                    f"Speed × {sp:g}" + ("  ⚠" if sp != 1.0 else ""),
                    f"{fps:g} fps" + (f"  ⚠ × {k:.2f}" if abs(k - 1.0) > 1e-3 else "")
                    + (f"  · {self.cb_step.currentText()}" if self.cb_step.currentData() else "")]

        def paint_info(self, p, w, h, scale=1.0, force=False, lines=None):
            """The big read-out in the top-left corner (Info on the bar; burn-in for recordings)."""
            if not force and (self.sk is None or not self.ck_info.isChecked()):
                return
            lines = lines or self.info_lines()
            f = QtGui.QFont(p.font())
            f.setPixelSize(max(10, int(round(20 * scale))))
            f.setBold(True)
            p.setFont(f)
            fm = QtGui.QFontMetrics(f)
            pad = int(8 * scale)
            lh = fm.height()
            bw = max(fm.horizontalAdvance(s) for s in lines) + 2 * pad
            bh = lh * len(lines) + 2 * pad
            x0, y0 = int(14 * scale), int(14 * scale)
            if not force:                                  # below the notes at the top (picture, LOD …)
                y0 = max(y0, int(getattr(main.viewer.r3d, "notes_bottom", 0) or 0) + 4)
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(0, 0, 0, 150))
            p.drawRoundedRect(QtCore.QRectF(x0, y0, bw, bh), 6 * scale, 6 * scale)
            if not force:
                self.info_bottom = y0 + bh
            for i, s in enumerate(lines):
                p.setPen(QtGui.QColor(240, 160, 64) if "⚠" in s else QtGui.QColor(235, 235, 235))
                p.drawText(QtCore.QPointF(x0 + pad, y0 + pad + fm.ascent() + i * lh), s)

        def paint_bones(self, p, viewer, dpr=None, scale=1.0, force=False):
            """The skeleton as lines and joint dots (QPainter over the 3D view, or a recorded frame: dpr=1)."""
            if self.sk is None or getattr(self, "G", None) is None or not (force or self.ck_bones.isChecked()):
                return
            r = viewer.r3d
            dpr = viewer.devicePixelRatioF() if dpr is None else dpr
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            pen = QtGui.QPen(QtGui.QColor(255, 190, 60, 230), 2 * scale)
            p.setPen(pen)
            pts = []
            for a, b in bone_lines(self.sk, self.G):
                qa, qb = r._project(a), r._project(b)
                if qa and qb:
                    A = QtCore.QPointF(qa[0] / dpr, qa[1] / dpr)
                    B = QtCore.QPointF(qb[0] / dpr, qb[1] / dpr)
                    p.drawLine(A, B)
                    pts += [A, B]
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(255, 230, 150))
            for q in pts:
                p.drawEllipse(q, 2.5 * scale, 2.5 * scale)

    return AnimBar()


class at_rest:
    """with at_rest(model): ... – the meshes in their rest pose while inside (comparisons, export, checks)."""

    def __init__(self, model):
        self.model = model
        self.saved = None

    def __enter__(self):
        sk = getattr(self.model, "skeleton", None) if self.model is not None else None
        if sk is None:
            return self
        G = globals_at(sk, None, 0.0)
        self.saved = {}
        for mi, skin in sk.skins.items():
            if mi < len(self.model.meshes):
                me = self.model.meshes[mi]
                self.saved[mi] = (me.positions, me.normals)
                me.positions, me.normals = skin_mesh(skin, G)
        return self

    def __exit__(self, *exc):
        if self.saved:
            for mi, (p, n) in self.saved.items():
                me = self.model.meshes[mi]
                me.positions, me.normals = p, n
        return False


def settle_rest(model):
    """Skinned meshes: show them in the skeleton's rest pose from the start. Skinned vertices follow only their
    bones; some files (often FBX, e.g. Mixamo) also put a transform on the mesh's own node (a 100× or 0.01×
    scale, a turn) that the skeleton does not use. Without this the still model, its bounds (Fit, clip planes,
    grid) and the playing animation would differ in size or place – parts vanished or got cut while orbiting."""
    sk = model.skeleton
    G = globals_at(sk, None, 0.0)
    for mi, skin in sk.skins.items():
        if mi >= len(model.meshes):
            continue
        me = model.meshes[mi]
        p, n = skin_mesh(skin, G)
        if len(p) != len(me.positions):
            continue
        size = float(np.ptp(p, axis=0).max()) if len(p) else 0.0
        if size > 0 and float(np.abs(p - me.positions).max()) > size * 1e-4:
            me.positions, me.normals = p.astype(np.float32), n.astype(np.float32)
