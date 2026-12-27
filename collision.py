"""Simple collision for Unreal: box, sphere, capsule or convex hulls round the model's objects, shown in
the 3D view and written into the FBX as UBX_ / USP_ / UCP_ / UCX_<mesh>_01 … meshes next to the mesh
(or next to the LOD Group, named after LOD0), which Unreal's importer turns into simple collision."""
import math

import numpy as np

import model3d

KINDS = [("None", "none"), ("Box – one per object", "box"), ("Sphere – one per object", "sphere"),
         ("Capsule – one per object", "capsule"), ("Convex hull – one per object", "hull"),
         ("Convex hulls – one per loose part", "parts")]
PREFIX = {"box": "UBX", "sphere": "USP", "capsule": "UCP", "hull": "UCX", "parts": "UCX"}
MAX_PARTS = 64                      # more pieces than this: the smallest are joined into hulls of the rest


class Shape:
    def __init__(self, kind, P, F):
        self.kind = kind
        self.P = np.asarray(P, np.float64)
        self.F = np.asarray(F, np.int64).reshape(-1, 3)

    def edges(self):
        """Unique edges as (n, 2, 3) float32, for the view."""
        e = np.sort(np.concatenate([self.F[:, [0, 1]], self.F[:, [1, 2]], self.F[:, [2, 0]]]), axis=1)
        e = np.unique(e, axis=0)
        return self.P[e].astype(np.float32)


# ------------------------------------------------------------------ shapes
def _box(P):
    lo, hi = P.min(0), P.max(0)
    c = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    F = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6),
         (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    return Shape("box", c, F)


def _sphere(P, rings=8, segs=16):
    c = (P.min(0) + P.max(0)) / 2
    r = float(np.linalg.norm(P - c, axis=1).max()) or 1e-6
    pts = [c + [0, r, 0]]
    for i in range(1, rings):
        th = math.pi * i / rings
        for j in range(segs):
            ph = 2 * math.pi * j / segs
            pts.append(c + r * np.array([math.sin(th) * math.cos(ph), math.cos(th), math.sin(th) * math.sin(ph)]))
    pts.append(c - [0, r, 0])
    F = []
    for j in range(segs):
        F.append((0, 1 + (j + 1) % segs, 1 + j))
    for i in range(rings - 2):
        a, b = 1 + i * segs, 1 + (i + 1) * segs
        for j in range(segs):
            j2 = (j + 1) % segs
            F += [(a + j, a + j2, b + j2), (a + j, b + j2, b + j)]
    last = len(pts) - 1
    a = 1 + (rings - 2) * segs
    for j in range(segs):
        F.append((last, a + j, a + (j + 1) % segs))
    return Shape("sphere", pts, F)


def _capsule(P, segs=16, half_rings=4):
    """Along the longest side of the bounds; the radius holds every point."""
    lo, hi = P.min(0), P.max(0)
    c = (lo + hi) / 2
    ext = hi - lo
    ax = int(np.argmax(ext))
    u = np.zeros(3)
    u[ax] = 1.0
    o1, o2 = [k for k in range(3) if k != ax]
    d = P - c
    r = float(np.sqrt(d[:, o1] ** 2 + d[:, o2] ** 2).max()) or 1e-6
    h = max(0.0, float(ext[ax]) / 2 - r)
    e1, e2 = np.zeros(3), np.zeros(3)
    e1[o1], e2[o2] = 1.0, 1.0
    rings = []                                       # from the top pole to the bottom pole
    for i in range(half_rings + 1):
        th = (math.pi / 2) * i / half_rings
        rings.append((c + u * (h + r * math.cos(th)), r * math.sin(th)))
    for i in range(half_rings + 1):
        th = (math.pi / 2) * i / half_rings
        rings.append((c - u * (h + r * math.sin(th)), r * math.cos(th)))
    pts, idx = [], []
    for centre, rad in rings:
        row = []
        for j in range(segs):
            ph = 2 * math.pi * j / segs
            pts.append(centre + rad * (math.cos(ph) * e1 + math.sin(ph) * e2))
            row.append(len(pts) - 1)
        idx.append(row)
    F = []
    for a, b in zip(idx[:-1], idx[1:]):
        for j in range(segs):
            j2 = (j + 1) % segs
            F += [(a[j], a[j2], b[j2]), (a[j], b[j2], b[j])]
    return Shape("capsule", pts, F)


def _hull(P, max_verts):
    """Convex hull (MeshLab), cut down to at most max_verts points (Unreal recomputes the hull of them)."""
    import pymeshlab
    P = np.unique(np.round(np.asarray(P, np.float64), 9), axis=0)
    if len(P) < 4:
        return _box(P if len(P) else np.zeros((1, 3)))
    ms = pymeshlab.MeshSet()
    ms.add_mesh(pymeshlab.Mesh(vertex_matrix=P))
    try:
        ms.generate_convex_hull()
    except Exception:                                # noqa: BLE001  (flat or degenerate: a box will do)
        return _box(P)
    m = ms.current_mesh()
    if m.vertex_number() > max_verts:
        ms.meshing_decimation_quadric_edge_collapse(targetfacenum=max(4, 2 * max_verts - 4), preserveboundary=False,
                                                    preservenormal=False, optimalplacement=False,
                                                    planarquadric=True, autoclean=True)
        V = ms.current_mesh().vertex_matrix()
        ms2 = pymeshlab.MeshSet()
        ms2.add_mesh(pymeshlab.Mesh(vertex_matrix=V))
        try:
            ms2.generate_convex_hull()
            m = ms2.current_mesh()
        except Exception:                            # noqa: BLE001
            m = ms.current_mesh()
    return Shape("hull", m.vertex_matrix(), m.face_matrix())


def _loose_parts(meshes, min_size=0.05):
    """Point sets of the connected pieces (welded at seams) of these meshes, biggest first; pieces smaller than
    min_size × the whole object's size (bolts, small details) are left out – they add little as collision."""
    pts, tris, base = [], [], 0
    for me in meshes:
        pts.append(np.asarray(me.positions, np.float64))
        tris.append(np.asarray(me.indices, np.int64).reshape(-1, 3) + base)
        base += len(me.positions)
    if not pts:
        return []
    P = np.concatenate(pts)
    T = np.concatenate(tris) if tris else np.zeros((0, 3), np.int64)
    lo, hi = P.min(0), P.max(0)
    eps = max(float(np.linalg.norm(hi - lo)) * 1e-6, 1e-12)
    _u, first, inv = np.unique(np.round((P - lo) / eps).astype(np.int64), axis=0, return_index=True,
                               return_inverse=True)
    inv = inv.ravel()
    n = len(first)
    parent = np.arange(n)

    def find(a):
        root = a
        while parent[root] != root:
            root = parent[root]
        while parent[a] != root:
            parent[a], a = root, parent[a]
        return root
    W = inv[T]
    for a, b in np.concatenate([W[:, [0, 1]], W[:, [1, 2]]]):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    roots = np.array([find(i) for i in range(n)])
    Pw = P[first]
    parts = [Pw[roots == r] for r in np.unique(roots)]
    parts.sort(key=lambda q: -float(np.prod(np.maximum(q.max(0) - q.min(0), 1e-9))))
    whole = float(np.linalg.norm(hi - lo)) or 1.0
    big = [q for q in parts if float(np.linalg.norm(q.max(0) - q.min(0))) >= min_size * whole]
    parts = big or parts[:1]
    if len(parts) > MAX_PARTS:                       # the small rest goes into the last hull
        rest = np.concatenate(parts[MAX_PARTS - 1:])
        parts = parts[:MAX_PARTS - 1] + [rest]
    return parts


def build(model, groups, kind, max_verts=32, hidden=(), min_size=0.05):
    """Collision shapes for the objects: groups = [(name, [mesh indices])]. Hidden meshes are left out."""
    if kind == "none":
        return []
    out = []
    for _name, ix in groups:
        ms = [model.meshes[i] for i in ix if i not in hidden and i < len(model.meshes) and len(model.meshes[i].positions)]
        if not ms:
            continue
        P = np.concatenate([np.asarray(me.positions, np.float64) for me in ms])
        if kind == "box":
            out.append(_box(P))
        elif kind == "sphere":
            out.append(_sphere(P))
        elif kind == "capsule":
            out.append(_capsule(P))
        elif kind == "hull":
            out.append(_hull(P, max_verts))
        else:
            out += [_hull(q, max_verts) for q in _loose_parts(ms, min_size)]
    return out


def needs_meshlab(kind):
    return kind in ("hull", "parts")


def as_objects(shapes, target_name):
    """model_export.Obj list named for Unreal: UCX_<target>_01, _02 … (UBX_ / USP_ / UCP_ alike)."""
    import model_export
    objs = []
    count = {}
    for s in shapes:
        pre = PREFIX.get(s.kind, "UCX")
        count[pre] = count.get(pre, 0) + 1
        P = s.P.astype(np.float32)
        F = s.F
        # flat normals are enough: Unreal reads only the shape
        N = np.zeros_like(P)
        fn = np.cross(P[F[:, 1]] - P[F[:, 0]], P[F[:, 2]] - P[F[:, 0]])
        for k in range(3):
            np.add.at(N, F[:, k], fn)
        N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-20)
        me = model3d.Mesh(f"{pre}_{target_name}_{count[pre]:02d}", P, N.astype(np.float32), None,
                          F.astype(np.uint32).ravel(), None)
        objs.append(model_export.Obj(me.name, [me]))
    return objs


def lines(shapes):
    if not shapes:
        return None
    return np.concatenate([s.edges() for s in shapes])
