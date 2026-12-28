"""Automatic UV unwrap.

Built in: smart projection (like Blender's Smart UV Project) – the faces are grown into islands whose normals
stay within an angle of the island's own, each island is projected flat along its normal (so the texel
density is the same everywhere), turned to its smallest box and packed into the UV square.
With the xatlas library (optional): its charts and packer – fewer seams, less wasted space.

The result keeps every triangle; vertices on island borders are split (each island gets its own copy), so a
vertex map (new vertex -> old vertex) comes back and everything per vertex (normals, other UV sets, skin
weights) is carried over with it."""
from collections import deque

import numpy as np

try:
    import xatlas                                     # noqa: F401
    HAVE_XATLAS = True
except Exception:                                     # noqa: BLE001
    HAVE_XATLAS = False


# ------------------------------------------------------------------ smart projection
def _weld(P):
    span = float(np.ptp(P, axis=0).max()) if len(P) else 1.0
    eps = max(span, 1e-9) * 1e-6
    key = np.round(P / eps).astype(np.int64)
    _u, inv = np.unique(key, axis=0, return_inverse=True)
    return inv.reshape(-1)


def _face_neighbours(W):
    """[[faces sharing an edge with face f]] (welded vertex ids W, (F,3))."""
    F = len(W)
    e = np.concatenate([W[:, [0, 1]], W[:, [1, 2]], W[:, [2, 0]]])
    e.sort(axis=1)
    fid = np.tile(np.arange(F), 3)
    key = e[:, 0] * (int(W.max()) + 1 if F else 1) + e[:, 1]
    order = np.argsort(key, kind="stable")
    ks, fs = key[order], fid[order]
    nb = [[] for _ in range(F)]
    same = np.nonzero(ks[1:] == ks[:-1])[0]
    for i in same:                                    # consecutive faces on one edge are neighbours
        a, b = int(fs[i]), int(fs[i + 1])
        if a != b:
            nb[a].append(b)
            nb[b].append(a)
    return nb


def _charts_smart(P, T, angle_deg):
    """Chart id per face."""
    v0, v1, v2 = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    cr = np.cross(v1 - v0, v2 - v0)
    area = np.linalg.norm(cr, axis=1)
    n = cr / np.maximum(area[:, None], 1e-30)
    n[area <= 1e-30] = (0.0, 0.0, 1.0)
    W = _weld(P)[T]
    nb = _face_neighbours(W)
    cos_lim = float(np.cos(np.radians(angle_deg)))
    chart = np.full(len(T), -1, np.int64)
    acc_list = []
    k = 0
    for seed in np.argsort(-area, kind="stable"):
        seed = int(seed)
        if chart[seed] >= 0:
            continue
        chart[seed] = k
        acc = n[seed] * max(area[seed], 1e-30)
        avg = n[seed].copy()
        q = deque([seed])
        while q:
            f = q.popleft()
            for g in nb[f]:
                if chart[g] < 0 and float(n[g] @ avg) >= cos_lim:
                    chart[g] = k
                    acc = acc + n[g] * max(area[g], 1e-30)
                    ln = float(np.linalg.norm(acc))
                    if ln > 0:
                        avg = acc / ln
                    q.append(g)
        acc_list.append(avg)
        k += 1
    return chart, np.array(acc_list).reshape(-1, 3)


def _charts_checked(P, T, angle_deg):
    """Charts where no face ends up beyond the limit of its island's final direction (the direction moves
    while an island grows): such faces are taken out and grown into islands of their own."""
    chart, normals = _charts_smart(P, T, angle_deg)
    v0, v1, v2 = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    cr = np.cross(v1 - v0, v2 - v0)
    ln = np.linalg.norm(cr, axis=1)
    n = cr / np.maximum(ln[:, None], 1e-30)
    lim = max(float(np.cos(np.radians(angle_deg))), 0.05)
    for _ in range(4):
        bad = (np.einsum("ij,ij->i", n, normals[chart]) < lim) & (ln > 1e-30)
        if not bad.any():
            break
        sub = np.nonzero(bad)[0]
        c2, n2 = _charts_smart(P, T[sub], angle_deg)
        n_old = len(normals)
        chart[sub] = c2 + n_old
        normals = np.concatenate([normals, n2])
        used, chart = np.unique(chart, return_inverse=True)
        normals = normals[used]
        first = int(np.searchsorted(used, n_old))     # only the new islands need looking at again
    return chart, normals


def _basis(nrm):
    a = np.array([0.0, 0.0, 1.0]) if abs(nrm[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(a, nrm)
    u /= max(np.linalg.norm(u), 1e-30)
    v = np.cross(nrm, u)
    return u, v                                       # u × v = n: seen from outside, not mirrored


def _min_box_angle(pts):
    """Angle (radians) that turns pts to their smallest bounding box (16 steps over 90°, then finer)."""
    if len(pts) < 3:
        return 0.0
    c = pts - pts.mean(0)
    best_a, best = 0.0, None
    for lo, hi, steps in ((0.0, np.pi / 2, 18),):
        angs = np.linspace(lo, hi, steps, endpoint=False)
        for a in angs:
            ca, sa = np.cos(a), np.sin(a)
            x = c[:, 0] * ca - c[:, 1] * sa
            y = c[:, 0] * sa + c[:, 1] * ca
            ar = np.ptp(x) * np.ptp(y)
            if best is None or ar < best:
                best, best_a = ar, a
    step = np.pi / 2 / 18
    for a in np.linspace(best_a - step, best_a + step, 9):
        ca, sa = np.cos(a), np.sin(a)
        x = c[:, 0] * ca - c[:, 1] * sa
        y = c[:, 0] * sa + c[:, 1] * ca
        ar = np.ptp(x) * np.ptp(y)
        if ar < best:
            best, best_a = ar, a
    return best_a


def _shelf(sizes, scale, pad, width=1.0):
    """Shelf packing of (w, h) * scale + pad into a strip of the width; (positions, used height)."""
    order = np.argsort(-(sizes[:, 1]), kind="stable")
    pos = np.zeros((len(sizes), 2))
    x = y = shelf_h = 0.0
    for i in order:
        w = sizes[i, 0] * scale + pad
        h = sizes[i, 1] * scale + pad
        if x + w > width and x > 0:
            y += shelf_h
            x, shelf_h = 0.0, 0.0
        pos[i] = (x, y)
        x += w
        shelf_h = max(shelf_h, h)
    return pos, y + shelf_h


def _shelf_pack(islands, pad):
    """Simple shelf packing of the islands' boxes (fallback without OpenCV)."""
    boxes = [pts - pts.min(0) for pts in islands]
    sizes = np.array([b.max(0) if len(b) else (0.0, 0.0) for b in boxes], np.float64)
    hi = 1.0 / max(float(sizes.max()), 1e-30)
    lo = 0.0
    for _ in range(40):
        mid = (lo + hi) / 2
        _p, used = _shelf(sizes, mid, pad, 1.0 - pad)
        if used <= 1.0 - pad:
            lo = mid
        else:
            hi = mid
    pos, _used = _shelf(sizes, lo, pad, 1.0 - pad)
    return [b * lo + pos[i] + pad for i, b in enumerate(boxes)]


def _rot90(pts, k):
    for _ in range(k % 4):
        pts = np.stack([-pts[:, 1], pts[:, 0]], 1)
    return pts


def _shape_pack_once(islands, tris, areas, scale, R, r, rows):
    """Place every island (its real shape, grown by r cells) at the lowest free spot of a grid R cells wide and
    rows high, trying up to four turns. Returns ([(turn, offset)], used width, used height) or None when one
    does not fit."""
    import cv2
    occ = np.zeros((rows, R), np.float32)
    kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)) if r > 0 else None
    order = np.argsort(-areas, kind="stable")
    place = [None] * len(islands)
    top = 0                                           # rows used so far (to keep the layout low)
    right = 0
    for n_done, i in enumerate(order):
        best = None
        pts0 = islands[i] * scale * R
        big = areas[i] * scale * scale * R * R
        turns = (0, 1, 2, 3) if big > 400 else ((0, 1) if big > 30 else (0,))
        for k in turns:
            q = _rot90(pts0, k)
            mn = q.min(0)
            q = q - mn + r
            w = int(np.ceil(q[:, 0].max() + r)) + 1
            h = int(np.ceil(q[:, 1].max() + r)) + 1
            if w > R or h > rows:
                continue
            m = np.zeros((h, w), np.uint8)
            if tris[i] is not None and len(tris[i]):
                polys = list(np.round(q[tris[i]] * 16).astype(np.int32))
                cv2.fillPoly(m, polys, 1, lineType=cv2.LINE_8, shift=4)
                cv2.polylines(m, polys, True, 1, 1, lineType=cv2.LINE_8, shift=4)   # slivers too
            else:
                hull = cv2.convexHull(np.round(q * 16).astype(np.int32))
                cv2.fillConvexPoly(m, hull, 1, lineType=cv2.LINE_8, shift=4)
            if kern is not None:
                m = cv2.dilate(m, kern)
            m[0, 0] = m[0, 0]
            mf = m.astype(np.float32)
            if mf.sum() == 0:
                mf[h // 2, w // 2] = 1.0
            # above the rows used so far everything is free: search only up to there
            lim = min(rows, top + h)
            res = cv2.matchTemplate(occ[:lim], mf, cv2.TM_CCORR)
            free = res < 0.5
            if free.any():
                frows = np.nonzero(free.any(1))[0]
                y = int(frows[0])
                x = int(np.argmax(free[y]))
            else:
                continue
            key = (max(top, y + h), y + h, x)
            if best is None or key < best[0]:
                best = (key, k, x, y, mf, mn)
        if best is None:
            return None
        _key, k, x, y, mf, mn = best
        hh, ww = mf.shape
        occ[y:y + hh, x:x + ww] += mf
        top = max(top, y + hh)
        right = max(right, x + ww)
        place[i] = (k, mn, x, y)
    return place, right, top


def pack(islands, pad, tris=None):
    """islands: [(N,2) points, world units]; tris: [(M,3) triangles of each island's points] for the real
    shapes (islands nest into each other's gaps), or None; pad: gap in UV units.
    Returns [(N,2) UVs in 0..1 (V up)] – same size for all islands, never overlapping, never mirrored."""
    if not islands:
        return []
    try:
        import cv2                                    # noqa: F401
    except Exception:                                 # noqa: BLE001
        return _shelf_pack(islands, pad)
    tris = tris or [None] * len(islands)
    areas = []
    for pts, tr in zip(islands, tris):
        if tr is not None and len(tr):
            a = pts[tr[:, 1]] - pts[tr[:, 0]]
            b = pts[tr[:, 2]] - pts[tr[:, 0]]
            areas.append(0.5 * float(np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum()))
        else:
            ext = np.ptp(pts, axis=0) if len(pts) else np.zeros(2)
            areas.append(float(ext[0] * ext[1]))
    areas = np.maximum(np.array(areas), 1e-30)
    total = float(areas.sum())
    R = 512
    r = max(1, int(round(pad * R / 2)))               # each island grows by half the gap
    biggest = max(float(np.ptp(p, axis=0).max()) for p in islands)
    rows = int(R * 1.5)
    scale = min(np.sqrt(0.55 / total), (1.0 - 2 * pad) / max(biggest, 1e-30))
    place, s_ok, s_bad = None, None, None
    for _try in range(9):                             # the largest scale that still fits the square
        res = _shape_pack_once(islands, tris, areas, scale, R, r, rows)
        ext = None if res is None else res[2]          # rows used (the width is always used)
        if ext is not None and ext <= R:
            place, s_ok = res[0], scale
            nxt = scale * min(np.sqrt(R / max(ext, 1)) * 0.995, 1.3) if s_bad is None else (scale + s_bad) / 2
        else:
            s_bad = scale
            nxt = scale * (0.8 if ext is None else np.sqrt(R / ext) * 0.99) if s_ok is None else (scale + s_ok) / 2
        if s_ok is not None and s_bad is not None and s_bad / s_ok < 1.015:
            break
        if s_ok is not None and s_bad is None and ext > 0.985 * R:
            break
        scale = nxt
    if place is None:
        return _shelf_pack(islands, pad)
    out = []
    for i, pts in enumerate(islands):
        k, mn, x, y = place[i]
        q = _rot90(pts * s_ok * R, k) - mn + r + np.array([x, y], np.float64)
        out.append(q / R)
    allp = np.concatenate(out)                        # fill the square: grow the layout to its edges
    lo, hi = allp.min(0), allp.max(0)
    span = float((hi - lo).max())
    if span > 0:
        f = (1.0 - 2 * pad) / span
        out = [(q - lo) * f + pad for q in out]
    return out


SHRINK = 1.2                                          # cells each face is shrunk by in the fold test


def _overlapping_faces(P, T, chart, normals, first=0):
    """Faces that lie on top of other faces of their own island once it is projected flat (the surface folds
    back under itself). The faces are drawn on a small grid, shrunk a little, those facing most along the
    island's direction first; a face landing on ground already covered is a folded one. Islands from first on."""
    import cv2
    bad = np.zeros(len(T), bool)
    order = np.argsort(chart, kind="stable")
    bounds = np.searchsorted(chart[order], np.arange(len(normals) + 1))
    v0, v1, v2 = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    cr = np.cross(v1 - v0, v2 - v0)
    fn = cr / np.maximum(np.linalg.norm(cr, axis=1, keepdims=True), 1e-30)
    for c in range(first, len(normals)):
        fs = order[bounds[c]:bounds[c + 1]]
        if len(fs) < 2:
            continue
        fs = fs[np.argsort(-(fn[fs] @ normals[c]), kind="stable")]     # the main surface first
        u, v = _basis(normals[c])
        Q = P[T[fs]]                                   # (F,3,3)
        q = np.stack([Q @ u, Q @ v], -1)               # (F,3,2)
        lo = q.reshape(-1, 2).min(0)
        span = float(np.ptp(q.reshape(-1, 2), axis=0).max())
        if span <= 0:
            continue
        G = int(min(2048, max(128, 16 * np.sqrt(len(fs)))))
        px = (q - lo) / span * (G - 2) + 1
        e1, e2 = px[:, 1] - px[:, 0], px[:, 2] - px[:, 0]
        area = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
        # each face shrunk SHRINK cells about its incentre: faces that only touch do not count
        la = np.linalg.norm(px[:, 1] - px[:, 2], axis=1)
        lb = np.linalg.norm(px[:, 2] - px[:, 0], axis=1)
        lc = np.linalg.norm(px[:, 0] - px[:, 1], axis=1)
        per = np.maximum(la + lb + lc, 1e-12)
        inr = 2 * area / per
        inc = (px[:, 0] * la[:, None] + px[:, 1] * lb[:, None] + px[:, 2] * lc[:, None]) / per[:, None]
        fac = np.clip((inr - SHRINK) / np.maximum(inr, 1e-12), 0, 1)
        sh = inc[:, None] + (px - inc[:, None]) * fac[:, None, None]
        covered = np.zeros((G, G), np.uint8)
        one = np.zeros((G, G), np.uint8)
        for k in np.nonzero(inr > SHRINK)[0]:
            poly = np.round(sh[k] * 16).astype(np.int32)
            x0, y0 = np.maximum(poly.min(0) >> 4, 0)
            x1, y1 = np.minimum((poly.max(0) >> 4) + 2, G)
            cv2.fillConvexPoly(one, poly, 1, lineType=cv2.LINE_8, shift=4)
            win = one[y0:y1, x0:x1]
            if (covered[y0:y1, x0:x1] & win).any():
                bad[fs[k]] = True                      # lands on the island again: folded
            else:
                covered[y0:y1, x0:x1] |= win
            win[:] = 0
        small = np.nonzero(inr <= SHRINK)[0]          # too small to draw: their middle must be free ground
        if len(small):
            ctr = np.clip(np.round(px[small].mean(axis=1)).astype(int), 0, G - 1)
            hit = covered[ctr[:, 1], ctr[:, 0]] > 0
            bad[fs[small[hit]]] = True
    return bad


def _charts_unfolded(P, T, angle_deg):
    """Charts as _charts_checked, then islands that fold over themselves are split: the faces involved are
    grown into islands of their own with a smaller angle, at last one island per face."""
    chart, normals = _charts_checked(P, T, angle_deg)
    first = 0
    for it in range(4):
        bad = _overlapping_faces(P, T, chart, normals, first)
        if not bad.any():
            break
        sub = np.nonzero(bad)[0]
        if it == 3:                                   # last resort: each such face is an island
            c2 = np.arange(len(sub))
            v0, v1, v2 = P[T[sub, 0]], P[T[sub, 1]], P[T[sub, 2]]
            cr = np.cross(v1 - v0, v2 - v0)
            n2 = cr / np.maximum(np.linalg.norm(cr, axis=1, keepdims=True), 1e-30)
        else:
            c2, n2 = _charts_smart(P, T[sub], max(5.0, angle_deg * 0.6 ** (it + 1)))
        chart[sub] = c2 + len(normals)
        normals = np.concatenate([normals, n2])
        used, chart = np.unique(chart, return_inverse=True)
        normals = normals[used]
    return chart, normals


def smart_project(P, T, angle_deg=66.0, pad=0.004):
    """(vertex map, new triangles (F,3), UVs (V',2) V up) for one mesh / one combined set."""
    P = np.asarray(P, np.float64)
    T = np.asarray(T, np.int64).reshape(-1, 3)
    chart, normals = _charts_unfolded(P, T, angle_deg)
    nc = len(normals)
    key = T * nc + chart[:, None]                     # one vertex per (old vertex, island)
    uk, inv = np.unique(key.reshape(-1), return_inverse=True)
    vmap = uk // nc
    vchart = uk % nc
    newT = inv.reshape(-1, 3)
    uv = np.zeros((len(uk), 2))
    islands, idxs, tris = [], [], []
    order = np.argsort(vchart, kind="stable")
    bounds = np.searchsorted(vchart[order], np.arange(nc + 1))
    forder = np.argsort(chart, kind="stable")
    fb = np.searchsorted(chart[forder], np.arange(nc + 1))
    local = np.zeros(len(uk), np.int64)
    for c in range(nc):
        ids = order[bounds[c]:bounds[c + 1]]
        if not len(ids):
            continue
        local[ids] = np.arange(len(ids))
        tris.append(local[newT[forder[fb[c]:fb[c + 1]]]])
        u, v = _basis(normals[c])
        pts = np.stack([P[vmap[ids]] @ u, P[vmap[ids]] @ v], 1)
        a = _min_box_angle(pts)
        ca, sa = np.cos(a), np.sin(a)
        pts = np.stack([pts[:, 0] * ca - pts[:, 1] * sa, pts[:, 0] * sa + pts[:, 1] * ca], 1)
        islands.append(pts)
        idxs.append(ids)
    for ids, q in zip(idxs, pack(islands, pad, tris)):
        uv[ids] = q
    return vmap, newT, uv, nc


def _signed(T, uv):
    a = uv[T[:, 1]] - uv[T[:, 0]]
    c = uv[T[:, 2]] - uv[T[:, 0]]
    return a[:, 0] * c[:, 1] - a[:, 1] * c[:, 0]


def xatlas_unwrap(P, T, N, pad_px, res, quality=1):
    """xatlas charts and layout; when it laid charts out mirrored, they are flipped back and all charts are
    packed again here, so no island is mirrored and none overlaps."""
    import xatlas
    co = xatlas.ChartOptions()
    co.max_iterations = (1, 2, 4)[max(0, min(2, quality))]

    def pack_opts(rotate):
        po = xatlas.PackOptions()
        po.padding = int(pad_px)
        po.resolution = int(res)
        po.bilinear = True
        po.rotate_charts = rotate
        po.bruteForce = quality >= 2
        return po

    atlas = xatlas.Atlas()
    atlas.add_mesh(np.ascontiguousarray(P, np.float32), np.ascontiguousarray(T, np.uint32).reshape(-1, 3),
                   np.ascontiguousarray(N, np.float32) if N is not None else None)
    atlas.generate(co, pack_opts(False))
    vmap, idx, uv = atlas[0]
    vmap = np.asarray(vmap, np.int64)
    idx = np.asarray(idx, np.int64).reshape(-1, 3)
    uv = np.asarray(uv, np.float64).copy()            # V up
    n_charts = int(atlas.chart_count)
    s = _signed(idx, uv)
    if not (s < 0).any():
        return vmap, idx, uv, n_charts
    chart = np.full(len(idx), -1, np.int64)
    for ci in range(int(atlas.get_mesh_chart_count(0))):
        chart[np.asarray(atlas.get_mesh_chart(0, ci).faces, np.int64)] = ci
    flip = set()
    for ci in np.unique(chart[s < 0]):
        if ci >= 0 and s[chart == ci].sum() < 0:
            flip.add(int(ci))
    # mirrored charts flipped back; then all charts packed again by the packer here (xatlas's own packer can
    # mirror charts when it turns them)
    islands, ids, tris = [], [], []
    local = np.zeros(len(uv), np.int64)
    for ci in range(n_charts):
        f = chart == ci
        if not f.any():
            continue
        vs = np.unique(idx[f].reshape(-1))
        local[vs] = np.arange(len(vs))
        pts = uv[vs].copy()
        if ci in flip:
            pts[:, 0] = -pts[:, 0]
        islands.append(pts)
        ids.append(vs)
        tris.append(local[idx[f]])
    pad = float(pad_px) / float(res)
    for vs, q in zip(ids, pack(islands, pad, tris)):
        uv[vs] = q
    return vmap, idx, uv, n_charts


def _islands(T, nv):
    """Island id per face: faces sharing a (split) vertex are one island."""
    parent = np.arange(nv)

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for a, b, c in T.tolist():
        ra, rb, rc = find(a), find(b), find(c)
        if rb != ra:
            parent[rb] = ra
        if rc != ra and rc != rb:
            parent[rc] = ra
    roots = np.array([find(v) for v in range(nv)])
    return roots[T[:, 0]]


def _unmirror(T, uv, chart=None):
    """Charts that came out mirrored (the packer's turns can flip them) are flipped back in their own box."""
    a = uv[T[:, 1]] - uv[T[:, 0]]
    c = uv[T[:, 2]] - uv[T[:, 0]]
    s = a[:, 0] * c[:, 1] - a[:, 1] * c[:, 0]
    isl = chart if chart is not None else _islands(T, len(uv))
    for r in np.unique(isl[s < 0]):
        if r < 0:                                     # degenerate faces: in no chart
            continue
        f = isl == r
        if s[f].sum() >= 0:
            continue
        vs = np.unique(T[f].reshape(-1))
        lo, hi = uv[vs, 0].min(), uv[vs, 0].max()
        uv[vs, 0] = lo + hi - uv[vs, 0]


# ------------------------------------------------------------------ applied to the model's meshes
def unwrap_groups(model, groups, method="smart", angle=66.0, pad_px=8, res=2048, quality=1, target="replace",
                  defer=False):
    """groups: [[mesh index]] – each group gets one UV layout. Changes the meshes (and the skin of an animated
    model) in place. Returns (islands, seams added as vertices)."""
    pad = float(pad_px) / float(res)
    sk = getattr(model, "skeleton", None)
    n_islands = 0
    added = 0
    changes = []
    for grp in groups:
        meshes = [model.meshes[i] for i in grp]
        if not meshes:
            continue
        Ps, Ts, Ns, vbase, tbase = [], [], [], [0], [0]
        for me in meshes:
            Ps.append(me.positions.astype(np.float64))
            Ns.append(me.normals.astype(np.float64))
            Ts.append(me.indices.reshape(-1, 3).astype(np.int64) + vbase[-1])
            vbase.append(vbase[-1] + len(me.positions))
            tbase.append(tbase[-1] + len(me.indices) // 3)
        P, T, N = np.concatenate(Ps), np.concatenate(Ts), np.concatenate(Ns)
        if sk is not None:                             # animated: unwrap the rest shape, not the pose
            P = np.concatenate([sk.skins[i].bind_pos if i in sk.skins and len(sk.skins[i].bind_pos) ==
                                len(model.meshes[i].positions) else model.meshes[i].positions.astype(np.float64)
                                for i in grp])
        if method == "xatlas" and HAVE_XATLAS:
            vmap, newT, uv, nc = xatlas_unwrap(P, T, N, pad_px, res, quality)
        else:
            vmap, newT, uv, nc = smart_project(P, T, angle, pad)
        n_islands += nc
        added += len(vmap) - len(P)
        uv_store = uv.copy()
        uv_store[:, 1] = 1.0 - uv_store[:, 1]          # the meshes keep V top-down (as images)
        # split back into the meshes: triangles stay in their order, so the ranges are kept
        for k, (mi, me) in enumerate(zip(grp, meshes)):
            tri = newT[tbase[k]:tbase[k + 1]]
            used = np.unique(tri.reshape(-1))
            local = np.full(len(vmap), -1, np.int64)
            local[used] = np.arange(len(used))
            old = vmap[used] - vbase[k]                # this mesh's old vertex of each new one
            new_uv = np.ascontiguousarray(uv_store[used], np.float32)
            n_old = len(me.positions)
            lst = [np.ascontiguousarray(u[old], np.float32) for u in (getattr(me, "uv_list", []) or [])
                   if u is not None and len(u) == n_old]
            if target == "add" or not lst:
                lst.append(new_uv)
            else:
                lst[0] = new_uv
            ch = {"positions": np.ascontiguousarray(me.positions[old], np.float32),
                  "normals": np.ascontiguousarray(me.normals[old], np.float32),
                  "uv_list": lst, "uvs": lst[0],
                  "indices": np.ascontiguousarray(local[tri].reshape(-1), np.uint32)}
            skin_ch = None
            if sk is not None and mi in sk.skins:
                s = sk.skins[mi]
                if len(s.bind_pos) == n_old:
                    skin_ch = (s, {"bind_pos": s.bind_pos[old], "bind_nrm": s.bind_nrm[old],
                                   "jidx": s.jidx[old], "jw": s.jw[old]})
            changes.append((me, ch, skin_ch))
    if not defer:
        apply_changes(changes)
        return n_islands, added
    return n_islands, added, changes


def apply_changes(changes):
    """Put worked-out UVs on the meshes (in the main thread: the 3D view reads them)."""
    for me, ch, skin_ch in changes:
        for k, v in ch.items():
            setattr(me, k, v)
        if skin_ch is not None:
            s, sc = skin_ch
            for k, v in sc.items():
                setattr(s, k, v)


def snapshot(model, idx):
    """What Undo needs: the meshes and (animated) their skins."""
    import meshfix
    sk = getattr(model, "skeleton", None)
    snap = {i: meshfix.snapshot(model.meshes[i]) for i in idx}
    skins = {}
    if sk is not None:
        for i in idx:
            s = sk.skins.get(i)
            if s is not None:
                skins[i] = (s.bind_pos.copy(), s.bind_nrm.copy(), s.jidx.copy(), s.jw.copy())
    return snap, skins


def restore(model, snap, skins):
    import meshfix
    for i, s in snap.items():
        meshfix.restore(model.meshes[i], s)
    sk = getattr(model, "skeleton", None)
    if sk is not None:
        for i, (bp, bn, ji, jw) in skins.items():
            s = sk.skins.get(i)
            if s is not None:
                s.bind_pos, s.bind_nrm, s.jidx, s.jw = bp, bn, ji, jw


# ------------------------------------------------------------------ the dialog
def make_dialog(main):
    from PySide6 import QtWidgets

    m = main.viewer.model
    s = main.settings
    n_sel = len(main._edit_groups() or []) if main.sel_meshes else 0

    d = QtWidgets.QDialog(main)
    d.setWindowTitle("Auto UV – unwrap")
    lay = QtWidgets.QVBoxLayout(d)
    form = QtWidgets.QFormLayout()
    cb_what = QtWidgets.QComboBox()
    if n_sel:
        cb_what.addItem(f"Selected objects ({n_sel})", "selected")
    cb_what.addItem("Whole model", "all")
    form.addRow("Unwrap", cb_what)
    cb_method = QtWidgets.QComboBox()
    cb_method.addItem("Smart projection – built in (like Blender's Smart UV Project)", "smart")
    cb_method.addItem("xatlas – fewer seams, tighter packing" + ("" if HAVE_XATLAS else "  (not installed)"),
                      "xatlas")
    if not HAVE_XATLAS:
        it = cb_method.model().item(1)
        it.setEnabled(False)
        it.setToolTip("Needs the xatlas library: run install.bat with 3D models ticked (Python 3.10 – 3.13)")
    cb_method.setCurrentIndex(max(0, cb_method.findData(s.value("uv_method", "smart"))))
    if not HAVE_XATLAS:
        cb_method.setCurrentIndex(0)
    form.addRow("Method", cb_method)
    sp_angle = QtWidgets.QSpinBox()
    sp_angle.setRange(10, 89)
    sp_angle.setSuffix(" °")
    sp_angle.setValue(int(s.value("uv_angle", 66)))
    sp_angle.setToolTip("Faces whose direction differs by less than this stay on one island.\n"
                        "Smaller: more, flatter islands (less stretching); larger: fewer seams")
    lb_angle = QtWidgets.QLabel("Angle limit")
    form.addRow(lb_angle, sp_angle)
    cb_q = QtWidgets.QComboBox()
    for label, v in (("Fast", 0), ("Normal", 1), ("Best (slow)", 2)):
        cb_q.addItem(label, v)
    cb_q.setCurrentIndex(int(s.value("uv_quality", 1)))
    lb_q = QtWidgets.QLabel("Quality")
    form.addRow(lb_q, cb_q)
    cb_layout = QtWidgets.QComboBox()
    cb_layout.addItem("All of them in one UV square", "together")
    cb_layout.addItem("Each object its own UV square", "each")
    cb_layout.setCurrentIndex(max(0, cb_layout.findData(s.value("uv_layout", "together"))))
    cb_layout.setToolTip("One square: the objects share one texture (one texture set).\n"
                         "Each its own: every object fills the whole square – one texture per object")
    form.addRow("Layout", cb_layout)
    cb_target = QtWidgets.QComboBox()
    cb_target.addItem("Replace UV 1 (the texture UVs)", "replace")
    cb_target.addItem("Add as a new UV set (e.g. lightmap UVs for Unreal)", "add")
    cb_target.setCurrentIndex(max(0, cb_target.findData(s.value("uv_target", "replace"))))
    form.addRow("Write to", cb_target)
    cb_res = QtWidgets.QComboBox()
    for r in (512, 1024, 2048, 4096, 8192):
        cb_res.addItem(f"{r} × {r}", r)
    cb_res.setCurrentIndex(max(0, cb_res.findData(int(s.value("uv_res", 2048)))))
    cb_res.setToolTip("The texture size the islands are spaced for")
    form.addRow("Texture size", cb_res)
    sp_pad = QtWidgets.QSpinBox()
    sp_pad.setRange(0, 64)
    sp_pad.setSuffix(" px")
    sp_pad.setValue(int(s.value("uv_pad", 8)))
    sp_pad.setToolTip("Gap between islands at that texture size – keeps colours from bleeding\n"
                      "into the next island in smaller mip levels")
    form.addRow("Padding", sp_pad)
    lay.addLayout(form)
    lbl = QtWidgets.QLabel()
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color:#aaa;")
    lay.addWidget(lbl)
    bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
    bb.button(QtWidgets.QDialogButtonBox.Ok).setText("Unwrap")
    bb.accepted.connect(d.accept)
    bb.rejected.connect(d.reject)
    lay.addWidget(bb)

    has_tex = any((mt.maps or mt.texture is not None) for mt in m.materials)

    def update(*_):
        smart = cb_method.currentData() == "smart"
        sp_angle.setVisible(smart)
        lb_angle.setVisible(smart)
        cb_q.setVisible(not smart)
        lb_q.setVisible(not smart)
        notes = ["every triangle stays; vertices on island borders are split (each island gets its own copy)",
                 "islands keep the real size of the surface – the same texel density everywhere"]
        if cb_target.currentData() == "replace" and has_tex:
            notes.insert(0, "<b style='color:#e6aa3c'>The model's textures were painted for its old UVs – they "
                            "will not fit the new ones</b> (use <i>Add as a new UV set</i> to keep them)")
        if getattr(m, "skeleton", None) is not None:
            notes.append("animated: unwrapped in the rest pose; the skin weights go along")
        notes.append("Ctrl+Z undoes · Export writes the new UVs (OBJ: UV 1 only)")
        lbl.setText("• " + "<br>• ".join(notes))

    for w in (cb_method, cb_target):
        w.currentIndexChanged.connect(update)
    update()
    d.resize(560, 10)

    def options():
        o = {"what": cb_what.currentData(), "method": cb_method.currentData(), "angle": sp_angle.value(),
             "quality": cb_q.currentData(), "layout": cb_layout.currentData(), "target": cb_target.currentData(),
             "res": cb_res.currentData(), "pad": sp_pad.value()}
        for k, key in (("method", "uv_method"), ("angle", "uv_angle"), ("quality", "uv_quality"),
                       ("layout", "uv_layout"), ("target", "uv_target"), ("res", "uv_res"), ("pad", "uv_pad")):
            s.setValue(key, o[k])
        return o

    d.options = options
    return d
