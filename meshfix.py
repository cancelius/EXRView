"""Simple model fixes offered by Check model: remove degenerate / duplicate faces and tiny loose parts,
turn flipped faces round, drop vertices no face uses. Every fix works on Mesh objects in place and
keeps UVs, normals and the other UV sets of the faces that stay."""
from collections import deque

import numpy as np

from meshcheck import _weld, _components

FIXES = [
    ("degenerate", "Remove degenerate faces"),
    ("duplicate", "Remove duplicate faces"),
    ("smallparts", "Remove tiny loose parts"),
    ("flipped", "Turn flipped faces round"),
    ("unused", "Remove unused vertices"),
]


def _diag(meshes):
    P = [m.positions for m in meshes if len(m.positions)]
    if not P:
        return 1.0
    allp = np.concatenate(P)
    return float(np.linalg.norm(allp.max(0) - allp.min(0))) or 1.0


def snapshot(me):
    """What Undo needs to put a mesh back."""
    return {"positions": me.positions.copy(), "normals": me.normals.copy(),
            "uvs": None if me.uvs is None else me.uvs.copy(),
            "uv_list": [u.copy() for u in getattr(me, "uv_list", [])],
            "indices": me.indices.copy(), "edges": None if me.edges is None else me.edges.copy()}


def restore(me, s):
    me.positions, me.normals, me.uvs = s["positions"], s["normals"], s["uvs"]
    me.uv_list, me.indices, me.edges = s["uv_list"], s["indices"], s["edges"]


def _keep_tris(me, keep):
    """Keep only the triangles where keep is True."""
    tri = me.indices.reshape(-1, 3)
    me.indices = np.ascontiguousarray(tri[keep].reshape(-1), np.uint32)


def _compact(me):
    """Drop the vertices no triangle uses. Returns how many went."""
    n = len(me.positions)
    used = np.zeros(n, bool)
    used[me.indices] = True
    k = int(n - used.sum())
    if k == 0:
        return 0
    remap = np.cumsum(used) - 1
    me.positions = np.ascontiguousarray(me.positions[used])
    if me.normals is not None and len(me.normals) == n:
        me.normals = np.ascontiguousarray(me.normals[used])
    lst = []
    for u in getattr(me, "uv_list", []) or []:
        lst.append(np.ascontiguousarray(u[used]) if u is not None and len(u) == n else u)
    first = me.uvs
    me.uv_list = lst
    if first is not None and len(first) == n:
        me.uvs = lst[0] if lst else np.ascontiguousarray(first[used])
    me.indices = np.ascontiguousarray(remap[me.indices].astype(np.uint32))
    return k


def _welded(me, tol):
    pos = me.positions.astype(np.float64)
    tri = me.indices.reshape(-1, 3).astype(np.int64)
    w = _weld(pos, tol) if len(pos) else np.zeros(0, np.int64)
    return pos, tri, w


def degenerate(me, tol):
    pos, tri, w = _welded(me, tol)
    if not len(tri):
        return 0
    T = w[tri]
    e1, e2 = pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]]
    area2 = np.linalg.norm(np.cross(e1, e2), axis=1)
    bad = (T[:, 0] == T[:, 1]) | (T[:, 1] == T[:, 2]) | (T[:, 0] == T[:, 2]) | (area2 <= tol * tol)
    if bad.any():
        _keep_tris(me, ~bad)
    return int(bad.sum())


def duplicate(me, tol):
    _pos, tri, w = _welded(me, tol)
    if not len(tri):
        return 0
    st = np.sort(w[tri], axis=1)
    _, first = np.unique(st, axis=0, return_index=True)
    keep = np.zeros(len(tri), bool)
    keep[first] = True                              # the first copy of each face stays
    n = int((~keep).sum())
    if n:
        _keep_tris(me, keep)
    return n


def small_parts(me, tol, diag):
    pos, tri, w = _welded(me, tol)
    if not len(tri):
        return 0
    nv = int(w.max()) + 1
    T = w[tri]
    a = np.concatenate([T[:, 0], T[:, 1], T[:, 2]])
    b = np.concatenate([T[:, 1], T[:, 2], T[:, 0]])
    lab = _components(nv, a, b)
    tl = lab[T[:, 0]]
    roots = np.unique(tl)
    if len(roots) < 2:
        return 0
    rep = np.zeros((nv, 3))
    rep[w] = pos
    keep = np.ones(len(tri), bool)
    order = np.argsort(tl)
    _sl, starts = np.unique(tl[order], return_index=True)
    ends = np.append(starts[1:], len(order))
    for s, e in zip(starts, ends):
        ids = order[s:e]
        pts = rep[T[ids]].reshape(-1, 3)
        size = float(np.linalg.norm(pts.max(0) - pts.min(0)))
        if size < diag * 0.01 or (e - s) <= 2:
            keep[ids] = False
    if keep.all() or not keep.any():                 # never remove everything
        return 0
    n = int((~keep).sum())
    _keep_tris(me, keep)
    return n


def flipped(me, tol):
    """Turn faces round so that neighbours agree (per connected piece, the way most faces already
    face wins). Vertex normals that now point against their faces are turned round too."""
    pos, tri, w = _welded(me, tol)
    nt = len(tri)
    if not nt:
        return 0
    nv = int(w.max()) + 1
    T = w[tri]
    a = np.concatenate([T[:, 0], T[:, 1], T[:, 2]])
    b = np.concatenate([T[:, 1], T[:, 2], T[:, 0]])
    f = np.tile(np.arange(nt), 3)
    ok = a != b
    a, b, f = a[ok], b[ok], f[ok]
    key = np.minimum(a, b) * nv + np.maximum(a, b)
    fwd = a < b
    order = np.argsort(key, kind="stable")
    key, fwd, f = key[order], fwd[order], f[order]
    uk, start, cnt = np.unique(key, return_index=True, return_counts=True)
    two = start[cnt == 2]
    f1, f2 = f[two], f[two + 1]
    same = fwd[two] == fwd[two + 1]                  # both walk the edge the same way: they disagree
    keep = f1 != f2
    f1, f2, same = f1[keep], f2[keep], same[keep]
    if not same.any():
        return 0
    # neighbours per face
    src = np.concatenate([f1, f2])
    dst = np.concatenate([f2, f1])
    par = np.concatenate([same, same]).astype(np.int8)
    o = np.argsort(src, kind="stable")
    src, dst, par = src[o], dst[o], par[o]
    first = np.searchsorted(src, np.arange(nt + 1))
    flip = np.full(nt, -1, np.int8)
    comp = np.full(nt, -1, np.int64)
    dst_l, par_l, first_l = dst.tolist(), par.tolist(), first.tolist()
    flip_l, comp_l = flip.tolist(), comp.tolist()
    c = 0
    for s in range(nt):
        if flip_l[s] != -1:
            continue
        flip_l[s] = 0
        comp_l[s] = c
        q = deque([s])
        while q:
            x = q.popleft()
            fx = flip_l[x]
            for j in range(first_l[x], first_l[x + 1]):
                y = dst_l[j]
                if flip_l[y] == -1:
                    flip_l[y] = fx ^ par_l[j]
                    comp_l[y] = c
                    q.append(y)
        c += 1
    flip = np.array(flip_l, np.int8)
    comp = np.array(comp_l, np.int64)
    n_comp = c
    # which way each piece should face: the way that agrees with more of the surface – a face "agrees"
    # when it faces the way its vertex normals point (with normals made from the faces themselves this
    # is simply the way most of the surface already faces)
    P = me.positions.astype(np.float64)
    t0 = me.indices.reshape(-1, 3)
    fn = np.cross(P[t0[:, 1]] - P[t0[:, 0]], P[t0[:, 2]] - P[t0[:, 0]])
    area = np.linalg.norm(fn, axis=1)
    if me.normals is not None and len(me.normals) == len(P):
        vn = me.normals[t0].astype(np.float64).sum(1)
        agree = np.einsum("ij,ij->i", fn, vn) >= 0
    else:
        agree = np.ones(nt, bool)
    fl = flip.astype(bool)
    good_keep = np.bincount(comp, weights=area * (agree != fl), minlength=n_comp)   # faces right as BFS says
    good_inv = np.bincount(comp, weights=area * (agree == fl), minlength=n_comp)
    invert = good_inv > good_keep
    flip = np.where(invert[comp], 1 - flip, flip).astype(bool)
    n = int(flip.sum())
    if not n:
        return 0
    t = me.indices.reshape(-1, 3).copy()
    t[flip] = t[flip][:, [0, 2, 1]]
    me.indices = np.ascontiguousarray(t.reshape(-1), np.uint32)
    # vertex normals of the turned faces: turn round the ones that now point the other way
    if me.normals is not None and len(me.normals) == len(me.positions):
        fn = np.cross(P[t[:, 1]] - P[t[:, 0]], P[t[:, 2]] - P[t[:, 0]])
        acc = np.zeros((len(P), 3))
        for k in range(3):
            np.add.at(acc, t[:, k], fn)
        touched = np.unique(t[flip].reshape(-1))
        Nn = me.normals.astype(np.float64)
        d = np.einsum("ij,ij->i", Nn[touched], acc[touched])
        turn = touched[d < 0]
        if len(turn):
            nn = me.normals.copy()
            nn[turn] = -nn[turn]
            me.normals = np.ascontiguousarray(nn)
    return n


def run(meshes, which):
    """Run the fixes named in which (a list of keys) on the meshes. Returns {key: count}."""
    diag = _diag(meshes)
    tol = diag * 1e-6
    out = {k: 0 for k in which}
    for me in meshes:
        if "degenerate" in which:
            out["degenerate"] += degenerate(me, tol)
        if "duplicate" in which:
            out["duplicate"] += duplicate(me, tol)
        if "smallparts" in which:
            out["smallparts"] += small_parts(me, tol, diag)
        if "flipped" in which:
            out["flipped"] += flipped(me, tol)
        if "unused" in which or any(out.values()):
            k = _compact(me)
            if "unused" in which:
                out["unused"] += k
    return out


def summary(counts):
    words = {"degenerate": "degenerate face(s) removed", "duplicate": "duplicate face(s) removed",
             "smallparts": "face(s) of tiny loose parts removed", "flipped": "flipped face(s) turned round",
             "unused": "unused vertices removed"}
    parts = [f"{n:,} {words[k]}".replace(",", " ") for k, n in counts.items() if n]
    return ", ".join(parts) if parts else "Nothing to fix"
