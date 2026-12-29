"""Simple meshes (box, plane, sphere, cylinder, cone, capsule) to put into a 3D scene for checks – a table
for a character to sit at, a wall, a step – without making a model elsewhere.

Each is built standing on the floor (its base at 0 on the up axis), centred on the other two, with UVs and
normals. Sizes are in the model's units."""
import math

import numpy as np

KINDS = [("box", "Box"), ("plane", "Plane"), ("sphere", "Sphere"), ("cylinder", "Cylinder"),
         ("cone", "Cone"), ("capsule", "Capsule")]
# size fields per kind: (key, label)
FIELDS = {"box": [("w", "Width (X)"), ("d", "Depth"), ("h", "Height")],
          "plane": [("w", "Width (X)"), ("d", "Depth")],
          "sphere": [("r", "Radius")],
          "cylinder": [("r", "Radius"), ("h", "Height")],
          "cone": [("r", "Radius"), ("h", "Height")],
          "capsule": [("r", "Radius"), ("h", "Height (whole)")]}
SEGMENTS = 32


def defaults(kind, unit):
    """Sizes about a metre (unit = model units per metre)."""
    u = unit
    return {"box": {"w": 1.0 * u, "d": 1.0 * u, "h": 1.0 * u}, "plane": {"w": 2.0 * u, "d": 2.0 * u},
            "sphere": {"r": 0.5 * u}, "cylinder": {"r": 0.5 * u, "h": 1.0 * u},
            "cone": {"r": 0.5 * u, "h": 1.0 * u}, "capsule": {"r": 0.3 * u, "h": 1.8 * u}}[kind]


def _box(w, d, h):
    P, N, U, I = [], [], [], []
    x, z = w / 2, d / 2
    faces = [((0, 1, 0), [(-x, h, z), (x, h, z), (x, h, -z), (-x, h, -z)]),
             ((0, -1, 0), [(-x, 0, -z), (x, 0, -z), (x, 0, z), (-x, 0, z)]),
             ((0, 0, 1), [(-x, 0, z), (x, 0, z), (x, h, z), (-x, h, z)]),
             ((0, 0, -1), [(x, 0, -z), (-x, 0, -z), (-x, h, -z), (x, h, -z)]),
             ((1, 0, 0), [(x, 0, z), (x, 0, -z), (x, h, -z), (x, h, z)]),
             ((-1, 0, 0), [(-x, 0, -z), (-x, 0, z), (-x, h, z), (-x, h, -z)])]
    for n, q in faces:
        b = len(P)
        P += q
        N += [n] * 4
        U += [(0, 0), (1, 0), (1, 1), (0, 1)]
        I += [b, b + 1, b + 2, b, b + 2, b + 3]
    return P, N, U, I


def _plane(w, d):
    x, z = w / 2, d / 2
    return ([(-x, 0, z), (x, 0, z), (x, 0, -z), (-x, 0, -z)], [(0, 1, 0)] * 4,
            [(0, 0), (1, 0), (1, 1), (0, 1)], [0, 1, 2, 0, 2, 3])


def _lathe(profile, seg=SEGMENTS):
    """profile: [(radius, y, (nr, ny), v)] from bottom to top – a surface of revolution about Y."""
    P, N, U, I = [], [], [], []
    rows = len(profile)
    for j, (r, y, (nr, ny), v) in enumerate(profile):
        for i in range(seg + 1):
            a = 2 * math.pi * i / seg
            c, s = math.cos(a), math.sin(a)
            P.append((r * c, y, -r * s))
            N.append((nr * c, ny, -nr * s))
            U.append((i / seg, v))
    for j in range(rows - 1):
        for i in range(seg):
            a = j * (seg + 1) + i
            b = a + seg + 1
            I += [a, a + 1, b + 1, a, b + 1, b]
    return P, N, U, I


def _cap(r, y, up, seg=SEGMENTS):
    """A flat round cap (disc) at height y, facing up (+1) or down (-1)."""
    P = [(0.0, y, 0.0)]
    N = [(0, up, 0)]
    U = [(0.5, 0.5)]
    for i in range(seg + 1):
        a = 2 * math.pi * i / seg
        P.append((r * math.cos(a), y, -r * math.sin(a)))
        N.append((0, up, 0))
        U.append((0.5 + 0.5 * math.cos(a), 0.5 + 0.5 * math.sin(a)))
    I = []
    for i in range(seg):
        I += ([0, i + 1, i + 2] if up > 0 else [0, i + 2, i + 1])
    return P, N, U, I


def _join(*parts):
    P, N, U, I = [], [], [], []
    for p, n, u, ix in parts:
        b = len(P)
        P += p
        N += n
        U += u
        I += [b + k for k in ix]
    return P, N, U, I


def _sphere(r, cy=None, lo=-math.pi / 2, hi=math.pi / 2, rows=16, v0=0.0, v1=1.0):
    cy = r if cy is None else cy
    prof = []
    for j in range(rows + 1):
        t = lo + (hi - lo) * j / rows
        prof.append((r * math.cos(t), cy + r * math.sin(t), (math.cos(t), math.sin(t)), v0 + (v1 - v0) * j / rows))
    return _lathe(prof)


def build(kind, p):
    """(positions, normals, uvs, indices) of a simple mesh with the sizes p, Y up, base at y = 0."""
    if kind == "box":
        P, N, U, I = _box(p["w"], p["d"], p["h"])
    elif kind == "plane":
        P, N, U, I = _plane(p["w"], p["d"])
    elif kind == "sphere":
        P, N, U, I = _sphere(p["r"])
    elif kind == "cylinder":
        r, h = p["r"], p["h"]
        side = _lathe([(r, 0.0, (1, 0), 0.0), (r, h, (1, 0), 1.0)])
        P, N, U, I = _join(side, _cap(r, 0.0, -1), _cap(r, h, 1))
    elif kind == "cone":
        r, h = p["r"], p["h"]
        ln = math.hypot(r, h)
        nr, ny = h / ln, r / ln
        side = _lathe([(r, 0.0, (nr, ny), 0.0), (1e-6 * r, h, (nr, ny), 1.0)])
        P, N, U, I = _join(side, _cap(r, 0.0, -1))
    elif kind == "capsule":
        r = p["r"]
        h = max(p["h"], 2 * r)
        mid = h - 2 * r
        lowh = _sphere(r, cy=r, lo=-math.pi / 2, hi=0.0, rows=8, v0=0.0, v1=0.25)
        side = _lathe([(r, r, (1, 0), 0.25), (r, r + mid, (1, 0), 0.75)])
        top = _sphere(r, cy=r + mid, lo=0.0, hi=math.pi / 2, rows=8, v0=0.75, v1=1.0)
        P, N, U, I = _join(lowh, side, top)
    else:
        raise ValueError(kind)
    return (np.asarray(P, np.float64), np.asarray(N, np.float64), np.asarray(U, np.float32),
            np.asarray(I, np.uint32))


def to_up(P, N, z_up):
    """From the built Y-up shape to the model's axes (Z up: (x, y, z) -> (x, -z, y))."""
    if not z_up:
        return P, N
    R = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], np.float64)
    return P @ R.T, N @ R.T


def fit_transform(local, world):
    """The 4×4 that takes a simple mesh's own points (as built) to where they are now (moved, turned, scaled
    with the gizmo) – least squares, so it holds for any rigid move plus scale."""
    A = np.hstack([local, np.ones((len(local), 1))])
    X, *_ = np.linalg.lstsq(A, world, rcond=None)      # (4, 3)
    M = np.identity(4)
    M[:3, :3] = X[:3].T
    M[:3, 3] = X[3]
    return M


def split_scale(M):
    """(rotation 3×3, scale per own axis (3,)) of the linear part of M (no shear)."""
    L = M[:3, :3]
    s = np.linalg.norm(L, axis=0)
    R = L / np.maximum(s, 1e-12)
    flat = [k for k in range(3) if s[k] < 1e-9]        # a plane has no size along its normal: that axis is
    for k in flat:                                     # the other two crossed (and its scale 1)
        a_, b_ = [(1, 2), (2, 0), (0, 1)][k]
        c = np.cross(R[:, a_], R[:, b_])
        R[:, k] = c / max(float(np.linalg.norm(c)), 1e-12)
        s[k] = 1.0
    return R, s
