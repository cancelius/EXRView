"""LODs for Unreal (and other engines): fewer triangles per level, made with MeshLab's quadric edge
collapse (PyMeshLab), keeping UV seams, borders and the shape; shown in the 3D view one level at a time
and exported as an FBX with a LOD Group (Unreal puts LOD0 … LODn into one Static Mesh), as one file per
level, or for every model in a folder."""
import copy
import math
import os
import threading

import numpy as np
from PySide6 import QtCore, QtWidgets

import model3d
import model_export

DEFAULT_PCT = [100, 50, 25, 12, 6, 3, 1.5, 0.8]
CREASE_DEG = 60.0                      # sharper than this between faces: a hard edge (split normals)


def available():
    try:
        import pymeshlab  # noqa: F401
        return True
    except Exception:                  # noqa: BLE001
        return False


def screen_sizes(n):
    """Unreal's LOD screen sizes: 1.0 for LOD0, then halving – a reasonable start."""
    return [1.0] + [round(0.5 ** k, 3) for k in range(1, n)]


# ------------------------------------------------------------------ decimation
def _face_normals(P, F):
    n = np.cross(P[F[:, 1]] - P[F[:, 0]], P[F[:, 2]] - P[F[:, 0]])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    return n / np.maximum(ln, 1e-20), ln[:, 0]


def _corner_normals(P, F, crease=CREASE_DEG):
    """A normal for each corner of each triangle: the faces round its point that meet it at less than the
    crease angle, weighted by area – smooth surfaces stay smooth, sharp edges stay sharp."""
    fn, area = _face_normals(P, F)
    cos_t = math.cos(math.radians(crease))
    nf = len(F)
    corner_v = F.ravel()
    corner_f = np.repeat(np.arange(nf), 3)
    order = np.argsort(corner_v, kind="stable")
    cv, cf = corner_v[order], corner_f[order]
    starts = np.flatnonzero(np.r_[True, cv[1:] != cv[:-1]])
    ends = np.r_[starts[1:], len(cv)]
    out = np.zeros((nf * 3, 3), np.float64)
    wn = fn * np.maximum(area, 1e-30)[:, None]
    for s, e in zip(starts, ends):                 # one point at a time (few faces each)
        faces = cf[s:e]
        if len(faces) == 1:
            out[order[s]] = fn[faces[0]]
            continue
        nn = fn[faces]
        close = (nn @ nn.T) >= cos_t               # which faces round this point belong together
        acc = close.astype(np.float64) @ wn[faces]
        acc /= np.maximum(np.linalg.norm(acc, axis=1, keepdims=True), 1e-20)
        out[order[s:e]] = acc
    return out


def _tiny_png():
    import struct
    import zlib

    def chunk(kind, data):
        c = kind + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\x80")) + chunk(b"IEND", b""))


def _load_obj_with_uv(ms, P, F, W):
    import tempfile
    import shutil
    d = tempfile.mkdtemp(prefix="exrview_lod_")
    try:
        with open(os.path.join(d, "m.mtl"), "w") as f:
            f.write("newmtl m\nmap_Kd m.png\n")
        with open(os.path.join(d, "m.png"), "wb") as f:      # a 1 × 1 grey PNG as the stand-in texture
            f.write(_tiny_png())
        n = len(F)
        corners = np.arange(n * 3, dtype=np.int64).reshape(-1, 3) + 1
        fv = np.empty((n, 6), np.int64)
        fv[:, 0::2] = F + 1
        fv[:, 1::2] = corners
        with open(os.path.join(d, "m.obj"), "w") as f:
            f.write("mtllib m.mtl\n")
            np.savetxt(f, P, fmt="v %.9g %.9g %.9g")
            np.savetxt(f, W, fmt="vt %.9g %.9g")
            f.write("usemtl m\n")
            np.savetxt(f, fv, fmt="f %d/%d %d/%d %d/%d")
        ms.load_new_mesh(os.path.join(d, "m.obj"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def decimate(me, ratio, keep_border=True, quality=0.3):
    """A copy of the mesh with about ratio × its triangles."""
    import pymeshlab
    P = np.asarray(me.positions, np.float64)
    I = np.asarray(me.indices, np.int64).reshape(-1, 3)
    nf = len(I)
    target = max(4, int(round(nf * ratio)))
    if ratio >= 0.999 or nf <= target:
        return me
    # weld the points split at UV seams / hard edges, so the surface is one piece for the collapse
    lo, hi = P.min(0), P.max(0)
    eps = max(float(np.linalg.norm(hi - lo)) * 1e-7, 1e-12)
    key = np.round((P - lo) / eps).astype(np.int64)
    _u, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    Pw = P[first]
    Fw = inv[I]
    ok = (Fw[:, 0] != Fw[:, 1]) & (Fw[:, 1] != Fw[:, 2]) & (Fw[:, 0] != Fw[:, 2])
    Fw, Isrc = Fw[ok], I[ok]
    uv0 = me.uv_list[0] if getattr(me, "uv_list", None) else None
    relaxed = False
    ms = pymeshlab.MeshSet()
    if uv0 is not None:
        # MeshLab's texture-aware collapse wants faces that belong to a texture: the simplest sure way is
        # a small OBJ (+ .mtl with a stand-in picture) read back by MeshLab itself
        W = np.asarray(uv0, np.float64)[Isrc.ravel()]
        _load_obj_with_uv(ms, Pw, Fw, W)
        ms.meshing_decimation_quadric_edge_collapse_with_texture(
            targetfacenum=target, qualitythr=quality, preserveboundary=keep_border, boundaryweight=1.0,
            optimalplacement=True, preservenormal=True, planarquadric=True)
        if keep_border and ms.current_mesh().face_number() > target * 1.15:
            # the open borders stopped it: go on, still holding them (a high border weight), not frozen
            relaxed = True
            ms.meshing_decimation_quadric_edge_collapse_with_texture(
                targetfacenum=target, qualitythr=quality, preserveboundary=False, boundaryweight=4.0,
                optimalplacement=True, preservenormal=True, planarquadric=True)
    else:
        ms.add_mesh(pymeshlab.Mesh(vertex_matrix=Pw, face_matrix=Fw.astype(np.int32)))
        ms.meshing_decimation_quadric_edge_collapse(
            targetfacenum=target, qualitythr=quality, preserveboundary=keep_border, boundaryweight=1.0,
            preservenormal=True, preservetopology=True, optimalplacement=True, planarquadric=True,
            autoclean=True)
        if keep_border and ms.current_mesh().face_number() > target * 1.15:
            relaxed = True
            ms.meshing_decimation_quadric_edge_collapse(
                targetfacenum=target, qualitythr=quality, preserveboundary=False, boundaryweight=4.0,
                preservenormal=True, preservetopology=True, optimalplacement=True, planarquadric=True,
                autoclean=True)
    m = ms.current_mesh()
    V = m.vertex_matrix()
    F = m.face_matrix().astype(np.int64)
    if len(F) == 0:
        return me
    N = _corner_normals(V, F)
    cols = [V[F.ravel()], N]
    if uv0 is not None:
        cols.append(m.wedge_tex_coord_matrix())
    # one vertex per distinct (point, normal, UV) – the corners that can share it
    allc = np.concatenate([F.ravel()[:, None].astype(np.float64), np.round(N, 5)]
                          + ([np.round(cols[2], 6)] if uv0 is not None else []), axis=1)
    _u, first, inv = np.unique(allc, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    pos = cols[0][first].astype(np.float32)
    nrm = N[first].astype(np.float32)
    uvs = cols[2][first].astype(np.float32) if uv0 is not None else None
    out = model3d.Mesh(me.name, pos, nrm, uvs, inv.astype(np.uint32), me.material)
    out.lod_relaxed = relaxed                    # borders had to give way to reach the share
    for a in ("node_pivot", "node_rot"):
        if hasattr(me, a):
            setattr(out, a, copy.deepcopy(getattr(me, a)))
    return out


def make_lods(model, pcts, keep_border=True, progress=None):
    """levels[k] = list of meshes (same order as model.meshes) with pcts[k] % of the triangles."""
    levels = []
    total = len(pcts) * max(1, len(model.meshes))
    step = 0
    for p in pcts:
        lv = []
        for me in model.meshes:
            if progress is not None and progress(step, total) is False:
                raise InterruptedError
            step += 1
            lv.append(me if p >= 99.999 else decimate(me, p / 100.0, keep_border))
        levels.append(lv)
    return levels


def level_model(model, meshes):
    """A shallow copy of the model showing other meshes (for the view)."""
    m = copy.copy(model)
    m.meshes = meshes
    m.finish()
    return m


# ------------------------------------------------------------------ the window
class LodDialog(QtWidgets.QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        s = main.settings
        self.setWindowTitle("LODs and collision")
        self._init = True
        self.coll = []
        st = main.lod_state
        made = st is not None and st["mode"] == "made"
        self.base = st["base"] if made else main.viewer.model      # the model as opened (LOD0)
        self.levels = st["levels"] if made else None
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)

        self.sp_n = QtWidgets.QSpinBox()
        self.sp_n.setRange(2, 8)
        self.sp_n.setValue(int(s.value("lod_n", 4)))
        self.sp_n.setToolTip("How many levels, LOD0 (the model as it is) included")
        form.addRow("LODs", self.sp_n)

        self.grid = QtWidgets.QGridLayout()
        self.pct = []
        saved = str(s.value("lod_pct", "")).split(",")
        for k in range(8):
            sp = QtWidgets.QDoubleSpinBox()
            sp.setRange(0.1, 100.0)
            sp.setDecimals(1)
            sp.setSuffix(" %")
            try:
                sp.setValue(float(saved[k]))
            except Exception:                 # noqa: BLE001
                sp.setValue(DEFAULT_PCT[k])
            if k == 0:
                sp.setValue(100.0)
                sp.setEnabled(False)
            lab = QtWidgets.QLabel(f"LOD{k}")
            tri = QtWidgets.QLabel("")
            tri.setStyleSheet("color:#999;")
            self.grid.addWidget(lab, k, 0)
            self.grid.addWidget(sp, k, 1)
            self.grid.addWidget(tri, k, 2)
            self.pct.append((lab, sp, tri))
        form.addRow("Triangles", self.grid)

        self.ck_border = QtWidgets.QCheckBox("Keep open borders")
        self.ck_border.setToolTip("Edges that are not closed (e.g. a plane's outline, holes) keep their shape")
        self.ck_border.setChecked(s.value("lod_border", "true") in (True, "true"))
        form.addRow("", self.ck_border)
        note = QtWidgets.QLabel("UV seams and sharp edges are kept; only the first UV set is kept in LOD1+.")
        note.setStyleSheet("color:#999;")
        form.addRow("", note)
        self.animated = getattr(main.viewer.model, "skeleton", None) is not None
        if self.animated:                                 # a skinned mesh: LODs here would lose the weights
            an = QtWidgets.QLabel("<b>Animated model: collision only.</b> LODs and their export are off – the "
                                  "simplified meshes would lose the skin weights; Unreal makes skeletal-mesh LODs "
                                  "itself. The collision is made for the pose shown – <b>Refresh</b> makes it again "
                                  "for another frame.")
            an.setWordWrap(True)
            an.setStyleSheet("color:#e6aa3c;")
            form.addRow("", an)
            for r_ in range(form.rowCount() - 1):         # the LOD rows go; the note stays
                form.setRowVisible(r_, False)
            for w_ in [x for trio in self.pct for x in trio] + [self.sp_n, self.ck_border]:
                w_.hide()
            self.setWindowTitle("Collision")

        row = QtWidgets.QHBoxLayout()
        self.bt_make = QtWidgets.QPushButton("Make LODs")
        self.bt_make.clicked.connect(self.make)
        if self.animated:
            self.bt_make.setEnabled(False)
            self.sp_n.setEnabled(False)
            self.ck_border.setEnabled(False)
            for _lab, sp, _tri in self.pct:
                sp.setEnabled(False)
        row.addWidget(self.bt_make)
        row.addSpacing(12)
        row.addStretch(1)
        lay.addLayout(row)
        sbox = QtWidgets.QGroupBox("Show in the view  (also in the Outliner, O)")
        self.show_row = QtWidgets.QHBoxLayout(sbox)
        self.show_row.setSpacing(3)
        self.show_grp = QtWidgets.QButtonGroup(self)
        self.show_grp.setExclusive(True)
        self.show_grp.idClicked.connect(lambda k: self.main.show_lod_level(k))
        self.lb_none = QtWidgets.QLabel("Press Make LODs – then each level can be looked at here.")
        self.lb_none.setStyleSheet("color:#999;")
        self.show_row.addWidget(self.lb_none)
        lay.addWidget(sbox)

        cbox = QtWidgets.QGroupBox("Collision for Unreal")
        cl = QtWidgets.QGridLayout(cbox)
        import collision
        self.cb_coll = QtWidgets.QComboBox()
        for n, k in collision.KINDS:
            self.cb_coll.addItem(n, k)
        self.cb_coll.setCurrentIndex(max(0, self.cb_coll.findData(s.value("coll_kind", "none"))))
        self.cb_coll.setToolTip("Simple collision written into the FBX (UBX_ / USP_ / UCP_ / UCX_ meshes): Unreal\n"
                                "makes it the mesh's collision when importing. Convex hulls fit best;\n"
                                "one per loose part follows the shape more closely.")
        self.sp_hull = QtWidgets.QSpinBox()
        self.sp_hull.setRange(8, 255)
        self.sp_hull.setValue(int(s.value("coll_pts", 32)))
        self.sp_hull.setToolTip("At most this many points per convex hull (Unreal: fewer is faster; 8 – 32 is usual)")
        self.ck_coll_show = QtWidgets.QCheckBox("Show in the view")
        self.ck_coll_show.setChecked(s.value("coll_show", "true") in (True, "true"))
        self.lb_coll = QtWidgets.QLabel()
        self.lb_coll.setStyleSheet("color:#999;")
        self.lb_coll.setWordWrap(True)
        cl.addWidget(self.cb_coll, 0, 0, 1, 2)
        cl.addWidget(QtWidgets.QLabel("Points per hull"), 1, 0)
        cl.addWidget(self.sp_hull, 1, 1)
        self.sp_min = QtWidgets.QSpinBox()
        self.sp_min.setRange(0, 50)
        self.sp_min.setSuffix(" %")
        self.sp_min.setValue(int(s.value("coll_min", 5)))
        self.sp_min.setToolTip("One per loose part: parts smaller than this share of the object's size\n"
                               "(bolts, small details) get no hull of their own")
        cl.addWidget(QtWidgets.QLabel("Skip parts smaller than"), 2, 0)
        cl.addWidget(self.sp_min, 2, 1)
        self.bt_coll_refresh = QtWidgets.QPushButton("Refresh collision")
        self.bt_coll_refresh.setToolTip("Make the collision again from the model as it is shown now\n"
                                        "(an animated model: the frame you stand on)")
        self.bt_coll_refresh.clicked.connect(lambda: self._coll_changed())
        cl.addWidget(self.ck_coll_show, 3, 0)
        cl.addWidget(self.bt_coll_refresh, 3, 1)
        cl.addWidget(self.lb_coll, 4, 0, 1, 2)
        lay.addWidget(cbox)
        box = QtWidgets.QGroupBox("Export")
        bl = QtWidgets.QVBoxLayout(box)
        self.cb_fmt = QtWidgets.QComboBox()
        self.cb_fmt.addItem("FBX with a LOD Group – Unreal reads all levels into one Static Mesh", "group")
        self.cb_fmt.addItem("One FBX per level (Name_LOD0.fbx, Name_LOD1.fbx …)", "files")
        self.cb_fmt.setCurrentIndex(max(0, self.cb_fmt.findData(s.value("lod_fmt", "group"))))
        bl.addWidget(self.cb_fmt)
        self.cb_for = QtWidgets.QComboBox()
        for n, k in (("Unreal / 3ds Max (Z up, cm)", "z_cm"), ("Blender (Z up, m)", "z_m"), ("Maya (Y up, cm)", "y_cm"),
                     ("Unity (Y up, m)", "y_m")):
            self.cb_for.addItem(n, k)
        self.cb_for.setCurrentIndex(max(0, self.cb_for.findData(s.value("lod_for", "z_cm"))))
        r2 = QtWidgets.QHBoxLayout()
        r2.addWidget(QtWidgets.QLabel("FBX for"))
        r2.addWidget(self.cb_for, 1)
        bl.addLayout(r2)
        hint = QtWidgets.QLabel("In Unreal, tick Import Mesh LODs when importing. Suggested LOD screen sizes: ")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#999;")
        self.lb_hint = hint
        bl.addWidget(hint)
        r3 = QtWidgets.QHBoxLayout()
        self.bt_save = QtWidgets.QPushButton("Export…")
        self.bt_save.setToolTip("Write the FBX: the LODs (if made – otherwise the model as it is) and the collision")
        self.bt_save.clicked.connect(self.export_one)
        self.bt_batch = QtWidgets.QPushButton("Folder…")
        self.bt_batch.setToolTip("Make and export LODs for every model in a folder (and its subfolders),\n"
                                 "saved next to each model as Name_LODs.fbx (or Name_LOD0.fbx …)")
        self.bt_batch.clicked.connect(self.run_batch)
        self.ck_sub = QtWidgets.QCheckBox("with subfolders")
        self.ck_sub.setChecked(s.value("lod_sub", "true") in (True, "true"))
        r3.addWidget(self.bt_save)
        r3.addWidget(self.bt_batch)
        r3.addWidget(self.ck_sub)
        r3.addStretch(1)
        bl.addLayout(r3)
        lay.addWidget(box)
        if getattr(self, "animated", False):              # no LOD export for animated models
            box.hide()
            sbox.hide()
            self.bt_make.hide()

        self.lb_status = QtWidgets.QLabel()
        self.lb_status.setWordWrap(True)
        self.lb_status.setStyleSheet("color:#999;")
        self.lb_status.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        lay.addWidget(self.lb_status)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        cr = QtWidgets.QHBoxLayout()
        cr.addStretch(1)
        cr.addWidget(close)
        lay.addLayout(cr)

        self.sp_n.valueChanged.connect(self._opts_changed)
        for _l, sp, _t in self.pct:
            sp.valueChanged.connect(self._opts_changed)
        self.ck_border.toggled.connect(self._opts_changed)
        self.cb_fmt.currentIndexChanged.connect(self._remember)
        self.cb_for.currentIndexChanged.connect(self._remember)
        self.ck_sub.toggled.connect(self._remember)
        self.cb_coll.currentIndexChanged.connect(self._coll_changed)
        self.sp_hull.valueChanged.connect(self._coll_changed)
        self.sp_min.valueChanged.connect(self._coll_changed)
        self.ck_coll_show.toggled.connect(self._coll_show)
        self._opts_changed()
        self._coll_changed()
        if not available():
            self.bt_make.setEnabled(False)
            self.bt_make.setToolTip("Needs the optional part “LODs for 3D models” (PyMeshLab) – run install.bat")
            self.lb_status.setText("LODs and convex hulls need the optional part “LODs for 3D models” (PyMeshLab, "
                                   "about 55 MB): close EXR View, run install.bat and choose it. Box, sphere and "
                                   "capsule collision work without it.")
        self._init = False
        if self.levels is not None:                       # made earlier for this model: still here
            self._fill_show()
            self.lb_status.setText("LODs made earlier for this model – look at them, export them or make them again.")

    # ---- options
    def pcts(self):
        return [self.pct[k][1].value() for k in range(self.sp_n.value())]

    def _remember(self, *_):
        s = self.main.settings
        s.setValue("lod_n", self.sp_n.value())
        s.setValue("lod_pct", ",".join(f"{self.pct[k][1].value():g}" for k in range(8)))
        s.setValue("lod_border", self.ck_border.isChecked())
        s.setValue("lod_fmt", self.cb_fmt.currentData())
        s.setValue("lod_for", self.cb_for.currentData())
        s.setValue("lod_sub", self.ck_sub.isChecked())

    def _opts_changed(self, *_):
        n = self.sp_n.value()
        tris = self.base.n_triangles if self.base is not None else 0
        for k, (lab, sp, tri) in enumerate(self.pct):
            vis = k < n and not getattr(self, "animated", False)
            for w in (lab, sp, tri):
                w.setVisible(vis)
            if vis:
                tri.setText(f"≈ {int(tris * sp.value() / 100):,} triangles".replace(",", " "))
        self.lb_hint.setText("In Unreal, tick Import Mesh LODs when importing (or open the mesh: LOD Settings). "
                             "Suggested screen sizes: " + " / ".join(f"LOD{k} {v:g}" for k, v in
                                                                      enumerate(screen_sizes(n))))
        if self.levels is not None and not getattr(self, "_init", False):   # made for other settings
            self._drop_levels()
            self.lb_status.setText("Settings changed – press Make LODs again.")
        self._remember()

    def _drop_levels(self):
        if self.main.lod_state and self.main.lod_state["mode"] == "made":
            self.main.show_lod_level(0)
            self.main.lod_state = None
            self.main.outliner.refresh_lods()
        self.levels = None
        self._fill_show()

    def _fill_show(self):
        while self.show_row.count():
            w = self.show_row.takeAt(0).widget()
            if w is not None and w is not self.lb_none:
                self.show_grp.removeButton(w)
                w.deleteLater()
        st = self.main.lod_state
        if self.levels is None or not st or st["mode"] != "made":
            self.lb_none.show()
            self.show_row.addWidget(self.lb_none)
            return
        self.lb_none.hide()
        for k, tris in enumerate(st["tris"]):
            b = QtWidgets.QToolButton()
            b.setText(f"LOD{k}\n{tris:,}".replace(",", " "))
            b.setToolTip(f"Show LOD{k}: {tris:,} triangles".replace(",", " "))
            b.setCheckable(True)
            b.setChecked(k == st["shown"])
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            self.show_grp.addButton(b, k)
            self.show_row.addWidget(b)

    def sync_from_main(self):
        st = self.main.lod_state
        if st and st["mode"] == "made":
            b = self.show_grp.button(st["shown"])
            if b is not None:
                b.setChecked(True)

    # ---- making and showing
    def _progress(self, title, total):
        prog = QtWidgets.QProgressDialog(title, "Stop", 0, total, self)
        prog.setWindowTitle("LODs")
        prog.setWindowModality(QtCore.Qt.WindowModal)
        prog.setMinimumDuration(300)
        return prog

    def _run_bg(self, fn):
        """Run fn in a thread while the window stays alive; returns its result or raises its error."""
        res = {}

        def work():
            try:
                res["r"] = fn()
            except BaseException as ex:          # noqa: BLE001
                res["e"] = ex
        th = threading.Thread(target=work, daemon=True)
        th.start()
        while th.is_alive():
            QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 50)
            th.join(0.02)
        if "e" in res:
            raise res["e"]
        return res.get("r")

    def make(self):
        if self.base is None or getattr(self, "animated", False):
            return
        pcts = self.pcts()
        total = len(pcts) * max(1, len(self.base.meshes))
        prog = self._progress("Making LODs…", total)
        state = {"i": 0, "stop": False}

        def progress(i, n):
            state["i"] = i
            return not state["stop"]
        timer = QtCore.QTimer(self)
        timer.timeout.connect(lambda: (prog.setValue(state["i"]),
                                       state.__setitem__("stop", prog.wasCanceled())))
        timer.start(100)
        try:
            levels = self._run_bg(lambda: make_lods(self.base, pcts, self.ck_border.isChecked(), progress))
        except InterruptedError:
            self.lb_status.setText("Stopped.")
            return
        except Exception as ex:                  # noqa: BLE001
            self.lb_status.setText(f"Could not make the LODs: {ex}")
            return
        finally:
            timer.stop()
            prog.close()
        self.main.show_lod_level(0)
        self.levels = levels
        self.main.set_made_lods(self.base, levels, pcts)
        lines = []
        for k, lv in enumerate(levels):
            t = sum(len(me.indices) // 3 for me in lv)
            self.pct[k][2].setText(f"{t:,} triangles".replace(",", " "))
            lines.append(f"LOD{k} {t:,}".replace(",", " "))
        self._fill_show()
        relaxed = [k for k, lv in enumerate(levels) if any(getattr(me, "lod_relaxed", False) for me in lv)]
        self.lb_status.setText("Made: " + " · ".join(lines) + ". Click a level above to look at it; "
                               "they stay while this model is open (Outliner: O)."
                               + (" With open borders kept, " + ", ".join(f"LOD{k}" for k in relaxed)
                                  + " could not get that low – there the borders were held but allowed to move."
                                  if relaxed else ""))
        self.main.show_lod_level(min(1, len(levels) - 1))

    # ---- export
    def _fbx_opts(self):
        k = self.cb_for.currentData()
        return dict(fbx_z_up=k.startswith("z"), fbx_metres=k.endswith("_m"))

    def _write(self, model, levels, base_path, shapes=None):
        """Write the LODs (and collision) of one model; returns the written files."""
        import collision
        r = self.main.viewer.r3d
        mpu = getattr(self.main, "_effective_units", lambda: (model.mpu,))()[0] or model.mpu
        stem = os.path.splitext(base_path)[0]
        name = os.path.basename(stem)
        node = np.zeros(3)
        out = []
        if not levels or len(levels) == 1:               # no LODs: the model as it is, plus its collision
            path = stem + ("_collision.fbx" if shapes else "_export.fbx")
            objs = [model_export.Obj(name, levels[0] if levels else model.meshes)]
            objs += collision.as_objects(shapes or [], name)
            model_export.write_fbx(path, model, objs, [np.zeros(3)] * len(objs), [node] * len(objs), r.z_up, mpu,
                                   **self._fbx_opts())
            return [path]
        objs_per_level = [[model_export.Obj(f"{name}_LOD{k}", lv)] for k, lv in enumerate(levels)]
        coll = collision.as_objects(shapes or [], f"{name}_LOD0")      # Unreal: named after LOD0
        if self.cb_fmt.currentData() == "group":
            path = stem + "_LODs.fbx"
            objs = [o[0] for o in objs_per_level]
            n = len(objs)
            objs += coll                                 # beside the LOD Group, not in it
            model_export.write_fbx(path, model, objs, [np.zeros(3)] * len(objs), [node] * len(objs), r.z_up, mpu,
                                   lod_group=name, group_count=n, **self._fbx_opts())
            out.append(path)
        else:
            for k, objs in enumerate(objs_per_level):
                path = f"{stem}_LOD{k}.fbx"
                if k == 0:
                    objs = objs + coll                   # the collision goes with LOD0
                model_export.write_fbx(path, model, objs, [np.zeros(3)] * len(objs), [node] * len(objs), r.z_up,
                                       mpu, tex_dir=stem + "_textures", **self._fbx_opts())   # one textures folder
                out.append(path)
        return out

    # ---- collision
    def _coll_groups(self, model):
        if model is self.base and self.main.objects_panel.groups:
            return [(n, ix) for n, ix, _t in self.main.objects_panel.groups]
        by = {}
        for k, me in enumerate(model.meshes):
            by.setdefault((me.name or "").strip() or f"Mesh {k + 1}", []).append(k)
        return list(by.items())

    def _make_coll(self, model):
        import collision

        kind = self.cb_coll.currentData()
        if collision.needs_meshlab(kind) and not available():
            raise RuntimeError("convex hulls need the LODs part (PyMeshLab) – run install.bat")
        hidden = self.main.viewer.r3d.hidden if model is self.base else ()
        return collision.build(model, self._coll_groups(model), kind, self.sp_hull.value(), hidden,
                               self.sp_min.value() / 100.0)

    def _coll_changed(self, *_):
        import collision
        s = self.main.settings
        s.setValue("coll_kind", self.cb_coll.currentData())
        s.setValue("coll_pts", self.sp_hull.value())
        s.setValue("coll_min", self.sp_min.value())
        kind = self.cb_coll.currentData()
        self.sp_hull.setEnabled(collision.needs_meshlab(kind))
        self.sp_min.setEnabled(kind == "parts")
        self.coll = []
        if kind != "none" and self.base is not None:
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
            try:
                self.coll = self._make_coll(self.base)
                pts = sum(len(c.P) for c in self.coll)
                self.lb_coll.setText(f"{len(self.coll)} shape(s), {pts} points – written as "
                                     f"{collision.PREFIX[kind]}_<mesh>_01 … next to the mesh.")
            except Exception as ex:                  # noqa: BLE001
                self.lb_coll.setText(f"Could not make the collision: {ex}")
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
        else:
            self.lb_coll.setText("No collision in the FBX (Unreal can make its own when importing).")
        label = self.cb_coll.currentText().split(" – ")[0]
        self.main.set_collision(self.coll, label, (self.cb_coll.currentData(), self.sp_hull.value(),
                                                   self.sp_min.value() / 100.0))   # Outliner + view
        self._coll_show()
        QtCore.QTimer.singleShot(0, self._fit_height)

    def _fit_height(self):
        h = self.sizeHint().height()
        if self.height() < h:
            self.resize(self.width(), h)

    def _coll_show(self, *_):
        self.main.settings.setValue("coll_show", self.ck_coll_show.isChecked())
        self.main.show_collision(self.ck_coll_show.isChecked())
        self.main.objects_panel.refresh()

    def export_one(self):
        st = self.main.lod_state
        if self.levels is not None and not (st and st["mode"] == "made"):
            self._drop_levels()                          # the model was moved or changed since
            self.lb_status.setText("The model changed since the LODs were made – press Make LODs again.")
            return
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Export the LODs to", self.main.settings.value("lod_dir", "") or os.path.dirname(self.base.path))
        if not folder:
            return
        self.main.settings.setValue("lod_dir", folder)
        base = os.path.join(folder, os.path.basename(self.base.path))
        try:
            files = self._write(self.base, self.levels, base, self.main.collision_enabled())
            self.lb_status.setText("Saved:\n" + "\n".join(files))
            self.main.mark_exported()
        except Exception as ex:                  # noqa: BLE001
            self.lb_status.setText(f"Could not export: {ex}")

    def run_batch(self):
        start = os.path.dirname(self.base.path) if self.base is not None else ""
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Make LODs for the models in", start)
        if not folder:
            return
        files = []
        if self.ck_sub.isChecked():
            for root, _d, names in os.walk(folder):
                files += [os.path.join(root, n) for n in names if model3d.is_model(n)]
        else:
            files = [os.path.join(folder, n) for n in os.listdir(folder)
                     if model3d.is_model(n) and os.path.isfile(os.path.join(folder, n))]
        # leave out our own results
        files = sorted(f for f in files if "_LOD" not in os.path.basename(f))
        if not files:
            QtWidgets.QMessageBox.information(self, "LODs", "No 3D models in this folder.")
            return
        pcts = self.pcts()
        prog = QtWidgets.QProgressDialog("Making LODs…", "Stop", 0, len(files), self)
        prog.setWindowTitle("LODs")
        prog.setWindowModality(QtCore.Qt.WindowModal)
        prog.setMinimumDuration(0)
        made, failed = 0, []
        for k, f in enumerate(files):
            if prog.wasCanceled():
                break
            prog.setValue(k)
            prog.setLabelText(f"{k + 1} / {len(files)}   {os.path.relpath(f, folder)}")
            try:
                mdl = self._run_bg(lambda f=f: model3d.load_model(f))
                levels = self._run_bg(lambda: make_lods(mdl, pcts, self.ck_border.isChecked()))
                shapes = self._run_bg(lambda: self._make_coll(mdl))
                self._write(mdl, levels, f, shapes)
                made += 1
            except Exception:                    # noqa: BLE001
                failed.append(os.path.basename(f))
        prog.close()
        msg = f"Made LODs for {made} model(s)"
        if failed:
            msg += f"; could not for {len(failed)}: " + ", ".join(failed[:8]) + (" …" if len(failed) > 8 else "")
        self.lb_status.setText(msg + ".")


def show(main):
    if main.viewer.model is None:
        QtWidgets.QMessageBox.information(main, "LODs", "Open a 3D model first.")
        return
    dlg = getattr(main, "_lod_dlg", None)
    if dlg is not None:
        dlg.close()
    main._lod_dlg = LodDialog(main)
    main._place_tool_window(main._lod_dlg, "lods")     # top-left of the 3D view (right of the Outliner)
    main._lod_dlg.show()
