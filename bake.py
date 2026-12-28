"""Bake step 1: the model's textures moved to another UV set of the same model (e.g. after Auto UV made UV 2).

Every texel of the new layout is traced back through its triangle (barycentric coordinates) to the old UVs and
the old texture is sampled there (bilinear, repeating), so the result is exact – no projection, no rays.
Tangent-space normal maps are turned into the new UVs' tangent frame (islands may be rotated or mirrored
compared with the old ones). Empty texels around the islands are filled outwards (padding) so mip levels and
filtering do not pull in the background."""
import os

import numpy as np

MAP_ORDER = ["Base colour", "Normal", "Roughness / Metallic", "Roughness", "Metallic", "Occlusion", "Emissive",
             "Opacity", "Glossiness", "Bump / Height", "Specular"]


def _uv(me, s):
    lst = [u for u in (getattr(me, "uv_list", None) or []) if u is not None]
    return lst[s] if 0 <= s < len(lst) else None


def _vertex_frames(P, N, UV, T):
    """Per-vertex tangent and bitangent (V up) of one UV set, orthogonalised to the normal."""
    uv = UV.astype(np.float64).copy()
    uv[:, 1] = 1.0 - uv[:, 1]                         # stored top-down -> V up
    p0, p1, p2 = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    w0, w1, w2 = uv[T[:, 0]], uv[T[:, 1]], uv[T[:, 2]]
    e1, e2 = p1 - p0, p2 - p0
    d1, d2 = w1 - w0, w2 - w0
    r = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    r = np.where(np.abs(r) < 1e-20, 1e-20, r)
    t = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / r[:, None]
    b = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / r[:, None]
    Tv = np.zeros_like(P)
    Bv = np.zeros_like(P)
    for k in range(3):
        np.add.at(Tv, T[:, k], t)
        np.add.at(Bv, T[:, k], b)
    n = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
    Tv = Tv - n * np.einsum("ij,ij->i", Tv, n)[:, None]
    Tv /= np.maximum(np.linalg.norm(Tv, axis=1, keepdims=True), 1e-12)
    sign = np.sign(np.einsum("ij,ij->i", np.cross(n, Tv), Bv))
    sign[sign == 0] = 1.0
    Bv = np.cross(n, Tv) * sign[:, None]
    return Tv, Bv, n


def _raster_ids(dst_uv_tris, R):
    """Triangle index per texel of an R × R image (-1 = none), V top-down like the textures."""
    import cv2
    ids = np.full((R, R), -1, np.int32)
    pts = np.round(dst_uv_tris * R * 16 - 8).astype(np.int32)       # texel centres, 4 bits sub-pixel
    for k in range(len(pts)):
        cv2.fillConvexPoly(ids, pts[k], int(k), lineType=cv2.LINE_8, shift=4)
    return ids


def _dilate(img, filled, px):
    """Grow the colours of the filled texels outwards by px texels. Returns (image, texels now filled)."""
    import cv2
    out = img.astype(np.float32)
    if out.ndim == 2:
        out = out[..., None]
    have = filled.astype(np.float32)
    k = np.ones((3, 3), np.float32)
    for _ in range(int(px)):
        if have.min() > 0:
            break
        s = cv2.filter2D(out * have[..., None], -1, k, borderType=cv2.BORDER_CONSTANT)
        if s.ndim == 2:
            s = s[..., None]
        c = cv2.filter2D(have, -1, k, borderType=cv2.BORDER_CONSTANT)
        grow = (have == 0) & (c > 0)
        if not grow.any():
            break
        out[grow] = s[grow] / c[grow][:, None]
        have[grow] = 1.0
    return out, have > 0


def transfer(model, src_set, dst_set, res=None, pad_px=16, dx_of=None, progress=None):
    """{material index: {map name: new image}} – every map of every material, moved from UV set src_set to
    dst_set. res None: the size of each source texture. dx_of(mi): True when that material's normal map is
    DirectX (green down)."""
    import cv2
    by_mat = {}
    for me in model.meshes:
        if _uv(me, src_set) is not None and _uv(me, dst_set) is not None and me.material is not None:
            by_mat.setdefault(me.material, []).append(me)
    out = {}
    jobs = [(mi, name) for mi in sorted(by_mat) for name in _maps_of(model.materials[mi])]
    raster = {}                                       # (material, size) -> texel triangles (shared by its maps)

    def step(n_done, frac, label):
        if progress:
            progress(n_done + frac, len(jobs), label)
    for n_done, (mi, name) in enumerate(jobs):
        label = f"{model.materials[mi].name or mi}: {name}"
        step(n_done, 0.0, label)
        mat = model.materials[mi]
        src = _maps_of(mat)[name]
        R = int(res or max(src.shape[0], src.shape[1]))
        meshes = by_mat[mi]
        P = np.concatenate([m.positions.astype(np.float64) for m in meshes])
        N = np.concatenate([m.normals.astype(np.float64) for m in meshes])
        S = np.concatenate([_uv(m, src_set).astype(np.float64) for m in meshes])
        D = np.concatenate([_uv(m, dst_set).astype(np.float64) for m in meshes])
        Ts, base = [], 0
        for m in meshes:
            Ts.append(m.indices.reshape(-1, 3).astype(np.int64) + base)
            base += len(m.positions)
        T = np.concatenate(Ts)
        if (mi, R) not in raster:
            raster[(mi, R)] = _raster_ids(D[T], R)
        ids = raster[(mi, R)]
        step(n_done, 0.3, label)
        ys, xs = np.nonzero(ids >= 0)
        f = ids[ys, xs].astype(np.int64)
        # barycentric coordinates of each texel centre in its triangle (new UVs)
        q = np.stack([(xs + 0.5) / R, (ys + 0.5) / R], 1)
        a, b, c = D[T[f, 0]], D[T[f, 1]], D[T[f, 2]]
        v0, v1, v2 = b - a, c - a, q - a
        den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        den = np.where(np.abs(den) < 1e-30, 1e-30, den)
        l1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
        l2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
        l1, l2 = np.clip(l1, 0, 1), np.clip(l2, 0, 1)
        s12 = l1 + l2
        over = s12 > 1
        l1[over], l2[over] = l1[over] / s12[over], l2[over] / s12[over]
        l0 = 1 - l1 - l2
        src_uv = S[T[f, 0]] * l0[:, None] + S[T[f, 1]] * l1[:, None] + S[T[f, 2]] * l2[:, None]
        H, W = src.shape[:2]
        mapx = np.full((R, R), -1.0, np.float32)
        mapy = np.full((R, R), -1.0, np.float32)
        mapx[ys, xs] = (np.mod(src_uv[:, 0], 1.0) * W - 0.5).astype(np.float32)
        mapy[ys, xs] = (np.mod(src_uv[:, 1], 1.0) * H - 0.5).astype(np.float32)
        img = src if src.ndim == 3 else src[..., None]
        work = img.astype(np.float32)
        smp = cv2.remap(work, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
        if smp.ndim == 2:
            smp = smp[..., None]
        step(n_done, 0.55, label)
        if name == "Normal":                          # tangent space: from the old frame to the new one
            dx = bool(dx_of(mi)) if dx_of else False
            Ts_, Bs_, n_ = _vertex_frames(P, N, S, T)
            Td_, Bd_, _n = _vertex_frames(P, N, D, T)

            def interp(V):
                return V[T[f, 0]] * l0[:, None] + V[T[f, 1]] * l1[:, None] + V[T[f, 2]] * l2[:, None]
            scale = 255.0 if img.dtype == np.uint8 else (65535.0 if img.dtype == np.uint16 else 1.0)
            v = smp[ys, xs, :3] / scale * 2.0 - 1.0
            if dx:
                v[:, 1] = -v[:, 1]
            nn = interp(n_)
            nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-12)
            world = interp(Ts_) * v[:, 0:1] + interp(Bs_) * v[:, 1:2] + nn * v[:, 2:3]
            nt = np.stack([np.einsum("ij,ij->i", world, interp(Td_)), np.einsum("ij,ij->i", world, interp(Bd_)),
                           np.einsum("ij,ij->i", world, nn)], 1)
            nt /= np.maximum(np.linalg.norm(nt, axis=1, keepdims=True), 1e-12)
            if dx:
                nt[:, 1] = -nt[:, 1]
            smp[ys, xs, :3] = ((nt + 1.0) * 0.5 * scale).astype(np.float32)
        step(n_done, 0.75, label)
        filled = ids >= 0
        smp[~filled] = 0
        res_img, have = _dilate(smp, filled, pad_px)
        if not have.all():                            # beyond the padding: the average colour (not black)
            mean = smp[filled].mean(0) if filled.any() else np.zeros(smp.shape[2], np.float32)
            res_img[~have] = mean
        if img.dtype == np.uint8:
            res_img = np.clip(np.round(res_img), 0, 255).astype(np.uint8)
        elif img.dtype == np.uint16:
            res_img = np.clip(np.round(res_img), 0, 65535).astype(np.uint16)
        else:
            res_img = res_img.astype(img.dtype)
        if src.ndim == 2:
            res_img = res_img[..., 0]
        out.setdefault(mi, {})[name] = np.ascontiguousarray(res_img)
    if progress:
        progress(len(jobs), len(jobs), "")
    return out


def _maps_of(mat):
    maps = dict(mat.maps) if mat.maps else ({"Base colour": mat.texture} if mat.texture is not None else {})
    maps = {k: v for k, v in maps.items() if v is not None}
    return {k: maps[k] for k in sorted(maps, key=lambda k: MAP_ORDER.index(k) if k in MAP_ORDER else 99)}


def save_maps(model, baked, folder):
    """Write the baked maps as PNG (16-bit stays 16-bit) and register them as the textures' files."""
    import model3d
    import model_export as mx
    import imgutil
    os.makedirs(folder, exist_ok=True)
    stem = os.path.splitext(os.path.basename(model.path))[0]
    written = []
    for mi, maps in baked.items():
        mname = mx.safe_name(model.materials[mi].name or f"material_{mi}")
        for name, img in maps.items():
            suffix = {"Base colour": "BaseColor", "Roughness / Metallic": "ORM"}.get(
                name, name.replace(" / ", "_").replace(" ", ""))
            p = os.path.join(folder, f"{stem}_{mname}_{suffix}.png")
            a = img if img.ndim == 3 else img[..., None]
            if a.shape[2] == 4 and img.dtype == np.uint8 and (a[:, :, 3] == 255).all():
                a = a[:, :, :3]
            with open(p, "wb") as fh:
                fh.write(imgutil.png_bytes(np.ascontiguousarray(a)))
            model3d.TEXTURE_SOURCES[id(img)] = (p, img.shape)
            written.append(p)
    return written


def apply(model, baked, dst_set, make_first=True):
    """Put the baked maps on the materials; make_first: the target UV set becomes UV 1 (textures use UV 1 in
    every engine) and the old UV 1 moves to its place."""
    for mi, maps in baked.items():
        mat = model.materials[mi]
        if mat.maps:
            mat.maps = dict(mat.maps)
            mat.maps.update(maps)
        else:
            mat.maps = dict(maps)
        if "Base colour" in maps:
            mat.texture = maps["Base colour"]
    if make_first and dst_set > 0:
        for me in model.meshes:
            lst = list(getattr(me, "uv_list", None) or [])
            if dst_set < len(lst):
                lst[0], lst[dst_set] = lst[dst_set], lst[0]
                me.uv_list = lst
                me.uvs = lst[0]


def snapshot(model):
    return ([(dict(m.maps) if m.maps else m.maps, m.texture) for m in model.materials],
            [(list(getattr(me, "uv_list", None) or []), me.uvs) for me in model.meshes])


def restore(model, snap):
    mats, uvs = snap
    for m, (maps, tex) in zip(model.materials, mats):
        m.maps, m.texture = maps, tex
    for me, (lst, u) in zip(model.meshes, uvs):
        me.uv_list, me.uvs = lst, u


# ------------------------------------------------------------------ the dialog
def make_dialog(main):
    from PySide6 import QtWidgets
    import meshcheck

    m = main.viewer.model
    s = main.settings
    n_sets = meshcheck.uv_set_count(m)
    d = QtWidgets.QDialog(main)
    d.setWindowTitle("Bake – textures to another UV set")
    lay = QtWidgets.QVBoxLayout(d)
    form = QtWidgets.QFormLayout()
    cb_src, cb_dst = QtWidgets.QComboBox(), QtWidgets.QComboBox()
    for k in range(n_sets):
        cb_src.addItem(f"UV {k + 1}", k)
        cb_dst.addItem(f"UV {k + 1}", k)
    cb_src.setCurrentIndex(0)
    cb_dst.setCurrentIndex(n_sets - 1)
    form.addRow("From (the textures' UVs)", cb_src)
    form.addRow("To (the new UVs)", cb_dst)
    cb_res = QtWidgets.QComboBox()
    cb_res.addItem("Same as each texture", 0)
    for r in (512, 1024, 2048, 4096, 8192):
        cb_res.addItem(f"{r} × {r}", r)
    cb_res.setCurrentIndex(max(0, cb_res.findData(int(s.value("bake_res", 0)))))
    form.addRow("Size", cb_res)
    sp_pad = QtWidgets.QSpinBox()
    sp_pad.setRange(0, 256)
    sp_pad.setSuffix(" px")
    sp_pad.setValue(int(s.value("bake_pad", 16)))
    sp_pad.setToolTip("The colours of each island are grown outwards this far, so filtering and smaller mip\n"
                      "levels do not pull in the background")
    form.addRow("Padding", sp_pad)
    ck_first = QtWidgets.QCheckBox("Then make the new UVs UV 1 (the old UV 1 takes its place)")
    ck_first.setToolTip("Engines and most programs put textures on UV 1 – with this the model, the new textures and\n"
                        "exports fit together at once")
    ck_first.setChecked(s.value("bake_first", "true") in (True, "true"))
    form.addRow("", ck_first)
    row = QtWidgets.QHBoxLayout()
    folder = os.path.join(os.path.dirname(m.path), os.path.splitext(os.path.basename(m.path))[0] + "_baked")
    ed = QtWidgets.QLineEdit(folder)
    b = QtWidgets.QPushButton("Browse…")

    def browse():
        p = QtWidgets.QFileDialog.getExistingDirectory(d, "Save the baked textures in", ed.text())
        if p:
            ed.setText(p)
    b.clicked.connect(browse)
    row.addWidget(ed, 1)
    row.addWidget(b)
    form.addRow("Save to", row)
    lay.addLayout(form)
    lbl = QtWidgets.QLabel()
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color:#aaa;")
    lay.addWidget(lbl)
    bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
    ok = bb.button(QtWidgets.QDialogButtonBox.Ok)
    ok.setText("Bake")
    bb.accepted.connect(d.accept)
    bb.rejected.connect(d.reject)
    lay.addWidget(bb)

    maps = {}
    for mt in m.materials:
        for k in _maps_of(mt):
            maps[k] = maps.get(k, 0) + 1

    def update(*_):
        notes = []
        same = cb_src.currentData() == cb_dst.currentData()
        if not maps:
            notes.append("<b style='color:#e6aa3c'>The model has no textures to move</b>")
        elif same:
            notes.append("<b style='color:#e6aa3c'>Choose two different UV sets</b> – e.g. from UV 1 to the UV 2 "
                         "Auto UV made")
        else:
            notes.append("maps: " + ", ".join(f"{k}" + (f" ({n} materials)" if n > 1 else "")
                                              for k, n in maps.items()))
            notes.append("every texel is traced back to the old UVs – exact; normal maps are turned into the new "
                         "UVs' tangent frame")
            notes.append("the new textures replace the old ones on the model (saved as PNG in the folder); "
                         "Ctrl+Z undoes; Export takes them along")
        ok.setEnabled(bool(maps) and not same)
        lbl.setText("• " + "<br>• ".join(notes))

    cb_src.currentIndexChanged.connect(update)
    cb_dst.currentIndexChanged.connect(update)
    update()
    d.resize(600, 10)

    def options():
        o = {"src": cb_src.currentData(), "dst": cb_dst.currentData(), "res": cb_res.currentData() or None,
             "pad": sp_pad.value(), "first": ck_first.isChecked(), "folder": ed.text().strip()}
        s.setValue("bake_res", cb_res.currentData())
        s.setValue("bake_pad", sp_pad.value())
        s.setValue("bake_first", ck_first.isChecked())
        return o
    d.options = options
    return d
