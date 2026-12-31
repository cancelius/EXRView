"""Retopology: a new, light mesh over a heavy one (AI models, scans, sculpts) – quads (Instant Meshes) or
triangles (quadric simplification) – and baking the heavy mesh's look onto it.

Quads come from pynanoinstantmeshes (Instant Meshes, BSD licence), triangles from fast-simplification. Both
are optional: what is not installed is greyed out in the dialog. Baking traces from every texel of the new
mesh along its normal to the old one (embreex, Intel Embree) and samples the old textures there; the old
surface's normals become the new mesh's normal map, so its detail stays."""
import os

import numpy as np

try:
    import pynanoinstantmeshes as _pim
    HAVE_QUADS = True
except Exception:                                         # noqa: BLE001
    _pim = None
    HAVE_QUADS = False
try:
    import fast_simplification as _fs
    HAVE_TRIS = True
except Exception:                                         # noqa: BLE001
    _fs = None
    HAVE_TRIS = False
try:
    from embreex import rtcore_scene as _rtcs
    from embreex.mesh_construction import TriangleMesh as _ETri
    HAVE_RAYS = True
except Exception:                                         # noqa: BLE001
    _rtcs = _ETri = None
    HAVE_RAYS = False

QUADS_PER_VERTEX = 3.6        # Instant Meshes: about this many quads for each vertex asked for


def weld(P, T):
    """One vertex per position (a UV seam or hard edge splits vertices in the file): (positions, triangles)."""
    P = np.asarray(P, np.float64)
    ext = float(np.ptp(P, axis=0).max()) if len(P) else 1.0
    key = np.round(P / max(ext * 1e-7, 1e-12)).astype(np.int64)
    _u, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    W = inv.reshape(-1)[np.asarray(T, np.int64).reshape(-1, 3)]
    ok = (W[:, 0] != W[:, 1]) & (W[:, 1] != W[:, 2]) & (W[:, 0] != W[:, 2])
    return P[first], W[ok]


class _quiet:
    """Instant Meshes writes its progress to the console: kept out of the program's own output."""
    def __enter__(self):
        try:
            self.fd = os.dup(1)
            self.nul = os.open(os.devnull, os.O_WRONLY)
            os.dup2(self.nul, 1)
        except Exception:                                 # noqa: BLE001 – no console (pythonw)
            self.fd = None
        return self

    def __exit__(self, *a):
        if self.fd is not None:
            try:
                os.dup2(self.fd, 1)
                os.close(self.fd)
                os.close(self.nul)
            except Exception:                             # noqa: BLE001
                pass
        return False


def outer_faces(P, T, n_dirs=None, res=None):
    """Which triangles can be seen from outside (rays from many directions around the model). AI models
    (Trellis, Hunyuan3D …) often have a second, inner layer under the skin (a thickness) and loose bits inside;
    Instant Meshes tears holes when two layers lie that close, so only what can be seen is retopologised."""
    import math
    if n_dirs is None:                                   # finer for big meshes (more small hidden corners)
        n_dirs, res = (160, 768) if len(T) > 150000 else (96, 512)
    sc = _scene(P, T)
    c = (P.min(0) + P.max(0)) / 2
    R = float(np.linalg.norm(P.max(0) - P.min(0))) / 2 * 1.05
    seen = np.zeros(len(T), bool)
    ga = math.pi * (3 - math.sqrt(5))
    g = np.linspace(-R, R, res)
    gx, gy = np.meshgrid(g, g)
    gx, gy = gx.ravel(), gy.ravel()
    for i in range(n_dirs):                              # directions spread evenly over a sphere
        z = 1 - 2 * (i + 0.5) / n_dirs
        r = math.sqrt(max(0.0, 1 - z * z))
        d = np.array([r * math.cos(ga * i), r * math.sin(ga * i), z])
        u = np.cross(d, [0, 0, 1] if abs(d[2]) < 0.9 else [1, 0, 0])
        u /= np.linalg.norm(u)
        v = np.cross(d, u)
        org = c - d * R * 1.5 + gx[:, None] * u + gy[:, None] * v
        pid = np.asarray(sc.run(org.astype(np.float32), np.repeat(d[None], len(org), 0).astype(np.float32)),
                         np.int64)
        seen[pid[pid >= 0]] = True
    return seen


def messy(P, T):
    """True when a mesh looks like an AI / scan surface with layers: edges shared by more than two
    triangles (a clean closed or open model has none). Clean models with a real inside (a coat's lining)
    are better retopologised whole."""
    Pw, Tw = weld(P, T)
    E = np.sort(np.concatenate([Tw[:, [0, 1]], Tw[:, [1, 2]], Tw[:, [2, 0]]]), 1)
    _u, c = np.unique(E, axis=0, return_counts=True)
    return int((c > 2).sum()) > 0.0005 * len(c)


def _orient_outward(P, F):
    """Polygons (n, k): each connected piece turned so its faces look outwards (seen from outside, the front
    side faces the viewer) – Instant Meshes may give a piece the inside-out winding."""
    import math
    k = F.shape[1]
    # pieces: faces sharing an edge
    n = len(F)
    parent = np.arange(n)

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    E = np.sort(np.stack([F, np.roll(F, -1, 1)], 2).reshape(-1, 2), 1)
    fid = np.repeat(np.arange(n), k)
    order = np.lexsort((E[:, 1], E[:, 0]))
    Es, fs = E[order], fid[order]
    same = np.all(Es[1:] == Es[:-1], 1)
    for a, b in zip(fs[:-1][same], fs[1:][same]):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    comp = np.array([find(x) for x in range(n)])
    tri = np.concatenate([F[:, [0, 1, 2]]] + ([F[:, [0, 2, 3]]] if k == 4 else []))
    tri_face = np.concatenate([np.arange(n)] + ([np.arange(n)] if k == 4 else []))
    if not HAVE_RAYS:
        return F
    sc = _scene(P, tri)
    nrm = np.cross(P[tri[:, 1]] - P[tri[:, 0]], P[tri[:, 2]] - P[tri[:, 0]])
    c = (P.min(0) + P.max(0)) / 2
    R = float(np.linalg.norm(P.max(0) - P.min(0))) / 2 * 1.05
    score = np.zeros(n)
    ga = math.pi * (3 - math.sqrt(5))
    g = np.linspace(-R, R, 256)
    gx, gy = np.meshgrid(g, g)
    gx, gy = gx.ravel(), gy.ravel()
    for i in range(48):
        z = 1 - 2 * (i + 0.5) / 48
        r = math.sqrt(max(0.0, 1 - z * z))
        d = np.array([r * math.cos(ga * i), r * math.sin(ga * i), z])
        u = np.cross(d, [0, 0, 1] if abs(d[2]) < 0.9 else [1, 0, 0])
        u /= np.linalg.norm(u)
        v = np.cross(d, u)
        org = c - d * R * 1.5 + gx[:, None] * u + gy[:, None] * v
        pid = np.asarray(sc.run(org.astype(np.float32), np.repeat(d[None], len(org), 0).astype(np.float32)),
                         np.int64)
        pid = pid[pid >= 0]
        facing = -(nrm[pid] @ d)                         # > 0: the front side looks at the viewer
        np.add.at(score, tri_face[pid], np.sign(facing))
    out = F.copy()
    for cpt in np.unique(comp):
        sel = comp == cpt
        if score[sel].sum() < 0:
            out[sel] = out[sel][:, ::-1]
    return out


def clean(P, T):
    """Faces Instant Meshes trips over: repeated corners, no area, the same face twice, edges with more than two
    faces (the extra ones go), and vertices no face uses."""
    T = np.asarray(T, np.int64)
    T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])]
    a = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    area = np.linalg.norm(a, axis=1)
    T = T[area > max(area.max(), 1e-30) * 1e-9] if len(T) else T
    _u, first = np.unique(np.sort(T, axis=1), axis=0, return_index=True)
    T = T[np.sort(first)]
    for _ in range(3):                                       # non-manifold edges: keep the first two faces
        e = np.sort(np.stack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]], 1).reshape(-1, 2), axis=1)
        key = e[:, 0] * (len(P) + 1) + e[:, 1]
        order = np.argsort(key, kind="stable")
        ks = key[order]
        start = np.r_[True, ks[1:] != ks[:-1]]
        grp = np.cumsum(start) - 1
        rank = np.arange(len(ks)) - np.flatnonzero(start)[grp]
        bad = np.zeros(len(key), bool)
        bad[order[rank >= 2]] = True
        bad_f = bad.reshape(-1, 3).any(axis=1)
        if not bad_f.any():
            break
        T = T[~bad_f]
    used = np.unique(T)
    remap = np.full(len(P), -1, np.int64)
    remap[used] = np.arange(len(used))
    return np.asarray(P)[used], remap[T]


def _quads(Pw, Tw, vc, crease_deg, smooth, info):
    """Instant Meshes, with retries when it fails ("Internal error in extraction" and the like): the mesh cleaned,
    then other settings. Returns (quad vertices, quads, the mesh used)."""
    tries = [("", Pw, Tw, vc, crease_deg, smooth, True)]
    err = None
    k = 0
    while k < len(tries):
        note, P_, T_, vc_, cr_, sm_, det_ = tries[k]
        k += 1
        try:
            with _quiet():
                qv, qf = _pim.remesh(P_.astype(np.float32), T_.astype(np.uint32), int(vc_), creaseAngle=float(cr_),
                                     smooth_iter=int(sm_), deterministic=det_)
            qv, qf = np.asarray(qv, np.float64), np.asarray(qf, np.int64)
            if len(qf):
                if note and info is not None:
                    info["retry"] = "Instant Meshes needed a second try: " + note
                return qv, qf, P_, T_
            err = RuntimeError("no faces")
        except Exception as e:                               # noqa: BLE001
            err = e
        if k == 1:                                           # the first failure: queue the retries
            Pc, Tc = clean(Pw, Tw)
            tries += [("the mesh cleaned (bad faces taken out)", Pc, Tc, vc, crease_deg, smooth, True),
                      ("cleaned, no crease angle", Pc, Tc, vc, 0.0, smooth, True),
                      ("cleaned, a few more faces", Pc, Tc, vc * 1.13, 0.0, max(1, smooth), False),
                      ("cleaned, a few fewer faces", Pc, Tc, vc * 0.87, 0.0, max(1, smooth) + 1, False)]
    raise RuntimeError(f"{err} (tried 5 ways; the Triangles method usually works on such meshes)")


def remesh(P, T, method="quads", target=5000, crease_deg=0.0, smooth=2, outer_only=True, info=None):
    """New surface over P, T. method "quads": about target quads (Instant Meshes); "tris": target triangles.
    Returns (positions (V,3), triangles (F,3), polygon sizes or None) – sizes: 4 for a quad (two triangles,
    split along its first diagonal), 3 for a triangle, in the order of the triangles; for the wireframe and
    for FBX / OBJ export. None: all triangles."""
    Pw, Tw = weld(P, T)
    if outer_only and HAVE_RAYS and len(Tw) > 200:
        seen = outer_faces(Pw, Tw)
        if seen.sum() > 0.05 * len(Tw):
            if info is not None:
                info["inner_removed"] = int(len(Tw) - seen.sum())
            Tw = Tw[seen]
    if method == "quads":
        if not HAVE_QUADS:
            raise RuntimeError("Instant Meshes (pynanoinstantmeshes) is not installed – run install.bat")
        vc = max(8, int(round(target / QUADS_PER_VERTEX)))
        qv, qf, Pw, Tw = _quads(Pw, Tw, vc, crease_deg, smooth, info)
        if len(qf) and abs(len(qf) - target) > 0.15 * target:   # one correction: the ratio varies by shape
            vc = max(8, int(round(vc * target / len(qf))))
            try:
                qv2, qf2, Pw, Tw = _quads(Pw, Tw, vc, crease_deg, smooth, info)
                if len(qf2):
                    qv, qf = qv2, qf2
            except RuntimeError:
                pass                                         # keep the first result
        if not len(qf):
            raise RuntimeError("Instant Meshes made no faces – try more faces or the Triangles method")
        if info is not None:                                 # open edges: holes in the new surface
            E = np.sort(np.concatenate([qf[:, [j, (j + 1) % 4]] for j in range(4)]), 1)
            _u, c = np.unique(E, axis=0, return_counts=True)
            info["open_edges"], info["edges"] = int((c == 1).sum()), int(len(c))
        qf = _orient_outward(qv, qf)
        fq, ft = fill_holes(qf)
        qf = np.concatenate([qf, fq]) if len(fq) else qf
        tri = np.empty((len(qf) * 2, 3), np.int64)
        tri[0::2] = qf[:, [0, 1, 2]]
        tri[1::2] = qf[:, [0, 2, 3]]
        sizes = np.full(len(qf), 4, np.int8)
        if len(ft):
            tri = np.concatenate([tri, ft])
            sizes = np.concatenate([sizes, np.full(len(ft), 3, np.int8)])
        return qv, tri, sizes
    if not HAVE_TRIS:
        raise RuntimeError("fast-simplification is not installed – run install.bat")
    red = 1.0 - min(1.0, float(target) / max(1, len(Tw)))
    if red <= 0:
        return Pw, Tw, None
    p2, f2 = _fs.simplify(Pw.astype(np.float32), Tw.astype(np.int32), target_reduction=red)
    p2, f2 = np.asarray(p2, np.float64), np.asarray(f2, np.int64).reshape(-1, 3)
    return p2, _orient_outward(p2, f2), None


def fill_holes(Q, max_edges=40):
    """Small holes Instant Meshes left open, closed: quads fanned from one corner (and a triangle for an odd
    count). Returns (quads (n,4), triangles (m,3)) to add; the windings match the faces around."""
    k = Q.shape[1]
    a = Q.reshape(-1)
    b = np.roll(Q, -1, 1).reshape(-1)
    ok = a != b
    fw = set(zip(a[ok].tolist(), b[ok].tolist()))
    nxt = {}
    for u, v in fw:
        if (v, u) not in fw:                              # a border edge u -> v: the hole goes v -> u
            nxt.setdefault(v, []).append(u)
    used = set()
    quads, tris = [], []
    for v0 in list(nxt):
        for u0 in list(nxt[v0]):
            if (v0, u0) in used:
                continue
            loop, cur, w = [v0], v0, u0
            used.add((cur, w))
            good = True
            while w != v0:
                loop.append(w)
                cur = w
                c = [x for x in nxt.get(cur, []) if (cur, x) not in used]
                if not c or len(loop) > max_edges:
                    good = False
                    break
                w = c[0]
                used.add((cur, w))
            if not good or len(loop) < 3 or len(set(loop)) != len(loop):
                continue
            L = loop
            i = 1
            while i + 2 < len(L):
                quads.append([L[0], L[i], L[i + 1], L[i + 2]])
                i += 2
            if i + 1 < len(L):
                tris.append([L[0], L[i], L[i + 1]])
    del k
    return np.asarray(quads, np.int64).reshape(-1, 4), np.asarray(tris, np.int64).reshape(-1, 3)


def sizes_of(me):
    """The polygon sizes of a mesh (see remesh), or None (all triangles) – checked against its triangles."""
    s = getattr(me, "poly_sizes", None)
    if s is None:
        return None
    s = np.asarray(s)
    n_tri = len(me.indices) // 3
    if int(np.where(s == 4, 2, 1).sum()) != n_tri:
        return None                                       # the triangles were changed since (a Fix …)
    return s


def counts(me):
    """(quads, triangles) of a mesh."""
    s = sizes_of(me)
    if s is None:
        return 0, len(me.indices) // 3
    return int((s == 4).sum()), int((s == 3).sum())


def polygons(indices, sizes):
    """(corner vertex indices, polygon sizes) – quads put back together from their two triangles."""
    T = np.asarray(indices, np.int64).reshape(-1, 3)
    if sizes is None:
        return T.reshape(-1), np.full(len(T), 3, np.int64)
    sizes = np.asarray(sizes, np.int64)
    first = np.concatenate([[0], np.cumsum(np.where(sizes == 4, 2, 1))[:-1]])
    out = []
    q = sizes == 4
    corners = np.zeros((len(sizes), 4), np.int64)
    a = T[first[q]]
    b = T[first[q] + 1]
    corners[q] = np.stack([a[:, 0], a[:, 1], a[:, 2], b[:, 2]], 1)
    corners[~q, :3] = T[first[~q]]
    for c, s in zip(corners, sizes):
        out.append(c[:s])
    return (np.concatenate(out) if out else np.zeros(0, np.int64)), sizes


def wire(indices, sizes):
    """Line pairs (uint32) of the polygons' edges – quads without their diagonals."""
    C, S = polygons(indices, sizes)
    starts = np.concatenate([[0], np.cumsum(S)[:-1]])
    lines = []
    for k in (3, 4):
        sel = S == k
        if not sel.any():
            continue
        idx = starts[sel][:, None] + np.arange(k)[None]
        P = C[idx]
        lines.append(np.stack([P, np.roll(P, -1, 1)], 2).reshape(-1, 2))
    if not lines:
        return None
    return np.ascontiguousarray(np.concatenate(lines).reshape(-1), np.uint32)


# ------------------------------------------------------------------ baking the old surface onto the new mesh
def _scene(P, T):
    sc = _rtcs.EmbreeScene()
    _ETri(sc, np.ascontiguousarray(P[T], np.float32))
    return sc


def trace(src_P, src_T, pts, nrm, reach):
    """For each point: the triangle of the old surface hit along +/- its normal within reach, and the hit's
    barycentric (u, v). Returns (tri (-1 = miss), u, v)."""
    if not HAVE_RAYS:
        raise RuntimeError("Embree (embreex) is not installed – run install.bat")
    sc = _scene(src_P, src_T)
    n = len(pts)
    best_t = np.full(n, np.inf)
    tri = np.full(n, -1, np.int64)
    uu = np.zeros(n)
    vv = np.zeros(n)
    for sgn in (1.0, -1.0):
        # start a little behind the surface and look through it both ways: the nearer hit wins
        org = pts - sgn * nrm * reach
        d = sgn * nrm
        res = sc.run(np.ascontiguousarray(org, np.float32), np.ascontiguousarray(d, np.float32), output=1)
        pid = np.asarray(res["primID"], np.int64)
        tf = np.asarray(res["tfar"], np.float64)
        hit = (pid >= 0) & (tf <= 2 * reach)
        dist = np.abs(tf - reach)
        better = hit & (dist < best_t)
        best_t[better] = dist[better]
        tri[better] = pid[better]
        uu[better] = np.asarray(res["u"], np.float64)[better]
        vv[better] = np.asarray(res["v"], np.float64)[better]
    return tri, uu, vv


def bake_from(src_meshes, src_model, dst, size=2048, reach=None, pad_px=16, dx=False, progress=None):
    """The look of the old meshes (their textures and their surface detail as a normal map) baked into the
    new mesh dst's UV 1. Returns {map name: image} (uint8 RGBA)."""
    import cv2
    import bake
    if dst.uvs is None:
        raise RuntimeError("the new mesh has no UVs – make them first (Auto UV)")

    def step(f, label):
        if progress:
            progress(f, label)
    R = int(size)
    # the old surface: all its meshes in one (each triangle knows its mesh, for its UVs and material)
    Ps, Ns, Us, Ts, mesh_of, base = [], [], [], [], [], 0
    for k, me in enumerate(src_meshes):
        Ps.append(me.positions.astype(np.float64))
        Ns.append(me.normals.astype(np.float64))
        uv = me.uvs if me.uvs is not None else np.zeros((len(me.positions), 2), np.float32)
        Us.append(uv.astype(np.float64))
        t = me.indices.reshape(-1, 3).astype(np.int64)
        Ts.append(t + base)
        mesh_of.append(np.full(len(t), k, np.int64))
        base += len(me.positions)
    SP, SN, SU, ST = np.concatenate(Ps), np.concatenate(Ns), np.concatenate(Us), np.concatenate(Ts)
    smesh = np.concatenate(mesh_of)
    # the new mesh's texels: triangle and barycentrics in its UVs
    DP = dst.positions.astype(np.float64)
    DN = dst.normals.astype(np.float64)
    DU = dst.uvs.astype(np.float64)
    DT = dst.indices.reshape(-1, 3).astype(np.int64)
    step(0.05, "texels")
    ids = bake._raster_ids(DU[DT], R)
    ys, xs = np.nonzero(ids >= 0)
    f = ids[ys, xs].astype(np.int64)
    q = np.stack([(xs + 0.5) / R, (ys + 0.5) / R], 1)
    a, b, c = DU[DT[f, 0]], DU[DT[f, 1]], DU[DT[f, 2]]
    v0, v1, v2 = b - a, c - a, q - a
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    den = np.where(np.abs(den) < 1e-30, 1e-30, den)
    l1 = np.clip((v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den, 0, 1)
    l2 = np.clip((v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den, 0, 1)
    s12 = l1 + l2
    over = s12 > 1
    l1[over], l2[over] = l1[over] / s12[over], l2[over] / s12[over]
    l0 = 1 - l1 - l2

    def interp(V):
        return V[DT[f, 0]] * l0[:, None] + V[DT[f, 1]] * l1[:, None] + V[DT[f, 2]] * l2[:, None]
    pts = interp(DP)
    nn = interp(DN)
    nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-12)
    if reach is None:
        reach = 0.02 * float(np.linalg.norm(np.ptp(SP, axis=0)))
    step(0.15, "tracing")
    hit, hu, hv = trace(SP, ST, pts, nn, reach)
    got = hit >= 0
    w0 = 1 - hu - hv
    st = ST[np.maximum(hit, 0)]

    def sinterp(V):
        return V[st[:, 0]] * w0[:, None] + V[st[:, 1]] * hu[:, None] + V[st[:, 2]] * hv[:, None]
    suv = sinterp(SU)
    snrm = sinterp(SN)
    snrm /= np.maximum(np.linalg.norm(snrm, axis=1, keepdims=True), 1e-12)
    out = {}
    # textures of the old meshes, sampled where the rays hit (each old mesh's own material)
    names = []
    for me in src_meshes:
        mat = src_model.materials[me.material] if me.material is not None else None
        if mat is not None:
            for nm in bake._maps_of(mat):
                if nm not in names:
                    names.append(nm)
    filled = np.zeros((R, R), bool)
    filled[ys[got], xs[got]] = True
    for k_n, name in enumerate(names):
        step(0.3 + 0.5 * k_n / max(1, len(names)), name)
        img = np.zeros((R, R, 4), np.float32)
        for k, me in enumerate(src_meshes):
            mat = src_model.materials[me.material] if me.material is not None else None
            src = bake._maps_of(mat).get(name) if mat is not None else None
            sel = got & (smesh[np.maximum(hit, 0)] == k)
            if src is None or not sel.any():
                continue
            H, W = src.shape[:2]
            mx = np.full((R, R), -1.0, np.float32)
            my = np.full((R, R), -1.0, np.float32)
            mx[ys[sel], xs[sel]] = (np.mod(suv[sel, 0], 1.0) * W - 0.5).astype(np.float32)
            my[ys[sel], xs[sel]] = (np.mod(suv[sel, 1], 1.0) * H - 0.5).astype(np.float32)
            s4 = src if src.ndim == 3 else np.repeat(src[..., None], 4, 2)
            if s4.shape[2] == 3:
                s4 = np.concatenate([s4, np.full(s4.shape[:2] + (1,), 255, s4.dtype)], 2)
            smp = cv2.remap(s4.astype(np.float32), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
            if name == "Normal":                         # the old map's detail, into the new tangent frame
                Ts_, Bs_, n_ = bake._vertex_frames(SP, SN, SU, ST)
                v = smp[ys[sel], xs[sel], :3] / 255.0 * 2.0 - 1.0
                if dx:
                    v[:, 1] = -v[:, 1]
                stt = st[sel]
                ww = np.stack([w0[sel], hu[sel], hv[sel]], 1)

                def si(V):
                    return (V[stt[:, 0]] * ww[:, 0:1] + V[stt[:, 1]] * ww[:, 1:2] + V[stt[:, 2]] * ww[:, 2:3])
                nb = si(n_)
                nb /= np.maximum(np.linalg.norm(nb, axis=1, keepdims=True), 1e-12)
                world = si(Ts_) * v[:, 0:1] + si(Bs_) * v[:, 1:2] + nb * v[:, 2:3]
                img[ys[sel], xs[sel], :3] = world               # world normals for now
                img[ys[sel], xs[sel], 3] = 1.0
                continue
            img[ys[sel], xs[sel]] = smp[ys[sel], xs[sel]]
        out[name] = img
    # the normal map: the old surface's normal (with its own normal map, when it has one) seen from the new
    step(0.85, "normal map")
    Td, Bd, Nd = bake._vertex_frames(DP, DN, DU, DT)
    world = snrm.copy()
    if "Normal" in out:
        wn = out["Normal"][ys, xs, :3]
        has = out["Normal"][ys, xs, 3] > 0
        world[has] = wn[has]
    world /= np.maximum(np.linalg.norm(world, axis=1, keepdims=True), 1e-12)
    t_ = interp(Td)
    b_ = interp(Bd)
    nt = np.stack([np.einsum("ij,ij->i", world, t_), np.einsum("ij,ij->i", world, b_),
                   np.einsum("ij,ij->i", world, nn)], 1)
    nt[~got] = (0.0, 0.0, 1.0)
    nt /= np.maximum(np.linalg.norm(nt, axis=1, keepdims=True), 1e-12)
    if dx:
        nt[:, 1] = -nt[:, 1]
    nimg = np.zeros((R, R, 4), np.float32)
    nimg[ys, xs, :3] = (nt + 1.0) * 0.5 * 255.0
    nimg[ys, xs, 3] = 255.0
    out["Normal"] = nimg
    filled_all = ids >= 0
    result = {}
    for name, img in out.items():
        fl = filled_all if name == "Normal" else filled
        img[~fl] = 0
        res_img, have = bake._dilate(img, fl, pad_px)
        if not have.all():
            mean = img[fl].mean(0) if fl.any() else np.zeros(4, np.float32)
            if name == "Normal":
                mean = np.array([127.5, 127.5, 255.0, 255.0], np.float32)
            res_img[~have] = mean
        res_img[..., 3] = 255.0 if name != "Opacity" else res_img[..., 3]
        result[name] = np.ascontiguousarray(np.clip(np.round(res_img), 0, 255).astype(np.uint8))
    step(1.0, "")
    return result, float(got.mean()) if len(got) else 0.0
