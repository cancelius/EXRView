"""Pivots, moving to the origin and exporting 3D models (FBX, OBJ, glTF / GLB, USD / USDA / USDZ).

The loaded model keeps its vertices in the file's own space (axes and units). An object is a group of
meshes with the same name (one mesh per material); each object has a pivot. Writers that know nodes
(FBX, glTF, USD) write each object as a node placed at its pivot, with the vertices around it; OBJ has
no pivots, so its vertices are written where they are."""

import json
import os
import re
import shutil
import struct

import numpy as np

FORMATS = [("FBX", ".fbx"), ("OBJ (+ MTL)", ".obj"), ("GLB (one file)", ".glb"), ("glTF (+ bin + textures)", ".gltf"),
           ("USD (binary .usdc)", ".usdc"), ("USDA (text)", ".usda"), ("USDZ (one file)", ".usdz")]
PIVOTS = [("bottom", "Bottom (centre of the base)"), ("center", "Centre"), ("top", "Top"),
          ("left", "Left"), ("right", "Right"), ("front", "Front"), ("back", "Back"),
          ("origin", "World origin (0, 0, 0)"), ("original", "Original (from the file)")]


# ------------------------------------------------------------------ objects and pivots
class Obj:
    def __init__(self, name, meshes):
        self.name, self.meshes = name, meshes          # meshes: model3d.Mesh list (one per material)


def safe_name(s, fallback="object"):
    s = re.sub(r"[^\w\-. ]+", "_", s or "").strip(" ._")
    return s or fallback


def bounds(meshes):
    pts = [m.positions for m in meshes if len(m.positions)]
    if not pts:
        return np.zeros(3), np.zeros(3)
    return (np.min([p.min(0) for p in pts], axis=0).astype(np.float64),
            np.max([p.max(0) for p in pts], axis=0).astype(np.float64))


def anchor(meshes, which, z_up):
    """A point of the meshes' bounding box: bottom, centre, top, left, right, front, back."""
    lo, hi = bounds(meshes)
    c = (lo + hi) / 2
    up = 2 if z_up else 1                  # the up axis of the data
    fwd = 1 if z_up else 2                 # front: -Y in Z-up (3ds Max), +Z in Y-up (glTF)
    p = c.copy()
    if which.startswith("box:"):           # one of the 27 points: box:<x>,<up>,<front> with -1 / 0 / 1
        sx, su, sf = (int(v) for v in which[4:].split(","))
        p[0] = (lo[0], c[0], hi[0])[sx + 1]
        p[up] = (lo[up], c[up], hi[up])[su + 1]
        front, back = (lo[fwd], hi[fwd]) if z_up else (hi[fwd], lo[fwd])
        p[fwd] = (back, c[fwd], front)[sf + 1]
        return p
    if which == "bottom":
        p[up] = lo[up]
    elif which == "top":
        p[up] = hi[up]
    elif which == "left":
        p[0] = lo[0]
    elif which == "right":
        p[0] = hi[0]
    elif which == "front":
        p[fwd] = lo[fwd] if z_up else hi[fwd]
    elif which == "back":
        p[fwd] = hi[fwd] if z_up else lo[fwd]
    return p


def box_point_name(sx, su, sf):
    """'Top front left corner', 'Centre of the bottom' … for one of the 27 points of the box."""
    words = [w for w, s in ((("Bottom", "", "Top")[su + 1], su), (("Back", "", "Front")[sf + 1], sf),
                            (("Left", "", "Right")[sx + 1], sx)) if s]
    n = len(words)
    if n == 0:
        return "Centre"
    if n == 1:
        return f"Centre of the {words[0].lower()}"
    if n == 2:
        return f"Middle of the {words[0].lower()} {words[1].lower()} edge"
    return f"{words[0]} {words[1].lower()} {words[2].lower()} corner"


def pivot_name(which):
    if which.startswith("box:"):
        return box_point_name(*(int(v) for v in which[4:].split(",")))
    return dict(PIVOTS).get(which, which)


def original_pivot(meshes):
    for m in meshes:
        p = getattr(m, "node_pivot", None)
        if p is not None:
            return np.asarray(p, np.float64).copy()
    return np.zeros(3)


def move_meshes(meshes, offset):
    """Move vertices (and their X-Ray edges) by offset, in place."""
    off = np.asarray(offset, np.float32)
    for m in meshes:
        m.positions = np.ascontiguousarray(m.positions + off, np.float32)
        if m.edges is not None and len(m.edges):
            m.edges = np.ascontiguousarray(m.edges + off, np.float32)
        if getattr(m, "node_pivot", None) is not None:
            m.node_pivot = np.asarray(m.node_pivot, np.float64) + off


# ------------------------------------------------------------------ textures
MAP_KEYS = {"Base colour": "base", "Normal": "normal", "Roughness / Metallic": "orm", "Roughness": "rough",
            "Metallic": "metal", "Occlusion": "ao", "Emissive": "emissive", "Opacity": "opacity"}


FBX_BINARY = True        # FBX as binary (every program reads it; Blender reads only binary) – False: as text
BASE_OVERRIDE = None     # an image put on every material as its base colour (the UV checker / picture shown)


def _mat_maps(mat):
    maps = dict(mat.maps) if mat.maps else ({"Base colour": mat.texture} if mat.texture is not None else {})
    if BASE_OVERRIDE is not None:
        maps["Base colour"] = BASE_OVERRIDE
    return {k: v for k, v in maps.items() if v is not None and k in MAP_KEYS}


class Textures:
    """Writes each texture once (the original file copied when it is known, else a PNG)."""

    def __init__(self, folder, rel_to, png_jpg_only=False):
        self.folder, self.rel_to, self.png_jpg_only = folder, rel_to, png_jpg_only
        self.done = {}

    def file(self, img, name):
        """(absolute path, path relative to the model file) of the texture, written if needed."""
        import model3d
        if id(img) in self.done:
            return self.done[id(img)]
        os.makedirs(self.folder, exist_ok=True)
        src = model3d.texture_source(img)
        ext = os.path.splitext(src)[1].lower() if src else ""
        if src and (not self.png_jpg_only or ext in (".png", ".jpg", ".jpeg")):
            dst = self._unique(os.path.join(self.folder, os.path.basename(src)))
            shutil.copyfile(src, dst)
        else:
            dst = self._unique(os.path.join(self.folder, safe_name(name, "texture") + ".png"))
            with open(dst, "wb") as f:
                f.write(png_bytes(img))
        r = (dst, os.path.relpath(dst, self.rel_to).replace("\\", "/"))
        self.done[id(img)] = r
        return r

    def _unique(self, p):
        base, ext = os.path.splitext(p)
        k, q = 1, p
        while os.path.exists(q) and q not in [v[0] for v in self.done.values()] and k < 999:
            q = f"{base}_{k}{ext}"
            k += 1
        return q


def png_bytes(img):
    import imgutil
    a = np.asarray(img)
    if a.ndim == 2:
        a = a[:, :, None]
    if a.shape[2] == 4 and (a[:, :, 3] == 255).all():
        a = a[:, :, :3]
    return imgutil.png_bytes(a)


def image_bytes(img):
    """(bytes, mime) for embedding: the original PNG / JPEG file when known, else a PNG."""
    import model3d
    src = model3d.texture_source(img)
    if src and os.path.splitext(src)[1].lower() in (".png", ".jpg", ".jpeg"):
        with open(src, "rb") as f:
            return f.read(), ("image/png" if src.lower().endswith(".png") else "image/jpeg")
    return png_bytes(img), "image/png"


# ------------------------------------------------------------------ geometry of one object
def merged(obj, offset):
    """The object's meshes joined: positions (+ offset), normals, UV sets (V up), triangles, material per
    triangle, the materials used in order."""
    P, N, T, M, mats = [], [], [], [], []
    uvsets = max((len(getattr(m, "uv_list", []) or []) for m in obj.meshes), default=0)
    U = [[] for _ in range(uvsets)]
    base = 0
    for m in obj.meshes:
        n = len(m.positions)
        P.append(m.positions.astype(np.float64) + offset)
        N.append(m.normals.astype(np.float64))
        lst = getattr(m, "uv_list", []) or []
        for s in range(uvsets):
            uv = lst[min(s, len(lst) - 1)] if lst else np.zeros((n, 2), np.float32)
            uv = uv.astype(np.float64).copy()
            uv[:, 1] = 1.0 - uv[:, 1]              # back to V up (the loader keeps the image's top-down V)
            U[s].append(uv)
        tri = m.indices.reshape(-1, 3).astype(np.int64) + base
        T.append(tri)
        if m.material not in mats:
            mats.append(m.material)
        M.append(np.full(len(tri), mats.index(m.material), np.int64))
        base += n
    cat = lambda L, shape: np.concatenate(L) if L else np.zeros(shape)
    return (cat(P, (0, 3)), cat(N, (0, 3)), [cat(u, (0, 2)) for u in U], cat(T, (0, 3)).astype(np.int64),
            cat(M, (0,)).astype(np.int64), mats)


def faces_of(obj, T, M):
    """Faces for FBX / OBJ: quads where a mesh has them (Retopo: poly_sizes), else triangles. Returns (corners: vertex index per corner, face sizes, material per face)."""
    C, S, MF = [], [], []
    t0 = 0
    for me in obj.meshes:
        n = len(me.indices) // 3
        tri = T[t0:t0 + n]
        mt = M[t0:t0 + n]
        import retopo
        sz = retopo.sizes_of(me)
        if sz is not None:
            c_, s_ = retopo.polygons(tri.reshape(-1), sz)
            C.append(c_)
            S.append(s_)
            first = np.concatenate([[0], np.cumsum(np.where(np.asarray(sz) == 4, 2, 1))[:-1]])
            MF.append(mt[first])
        else:
            C.append(tri.reshape(-1))
            S.append(np.full(n, 3, np.int64))
            MF.append(mt)
        t0 += n
    cat = lambda L: np.concatenate(L).astype(np.int64) if L else np.zeros(0, np.int64)
    return cat(C), cat(S), cat(MF)


def weld(P):
    """(unique points, index of each point among them): vertices that were split only for UV seams or hard
    normals (same position) become one again, so DCC programs get a connected mesh."""
    P = np.ascontiguousarray(P)
    if not len(P):
        return P, np.zeros(0, np.int64)
    u, first, inv = np.unique(P, axis=0, return_index=True, return_inverse=True)
    order = np.argsort(first, kind="stable")          # keep the original order of first appearance
    rank = np.empty(len(order), np.int64)
    rank[order] = np.arange(len(order))
    return u[order], rank[inv.reshape(-1)]


def _fmt(a, prec=7):
    return ",".join(f"{v:.{prec}g}" for v in np.asarray(a, np.float64).ravel())


def _ifmt(a):
    return ",".join(str(int(v)) for v in np.asarray(a).ravel())


# ------------------------------------------------------------------ OBJ
def write_obj(path, model, objs, offsets):
    """OBJ + MTL; vertices where they are (OBJ has no pivots); textures in a folder next to it."""
    folder = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    tex = Textures(os.path.join(folder, stem + "_textures"), folder)
    used = []
    lines = [f"# EXR View export", f"mtllib {stem}.mtl"]
    vbase = pbase = 1
    for obj, off in zip(objs, offsets):
        P, N, U, T, M, mats = merged(obj, off)
        FC, FS, MF = faces_of(obj, T, M)
        lines.append(f"o {obj.name}")
        Pw, pidx = weld(P)                                # one "v" per position: a connected mesh
        lines.extend(f"v {x:.7g} {y:.7g} {z:.7g}" for x, y, z in Pw)
        uv = U[0] if U else None
        if uv is not None:
            lines.extend(f"vt {a:.7g} {b:.7g}" for a, b in uv)
        lines.extend(f"vn {x:.5g} {y:.5g} {z:.5g}" for x, y, z in N)
        for k, mi in enumerate(mats):
            mat = model.materials[mi]
            mname = safe_name(mat.name, f"material_{mi}")
            if mi not in used:
                used.append(mi)
            lines.append(f"usemtl {mname}")
            starts = np.concatenate([[0], np.cumsum(FS)[:-1]]) if len(FS) else np.zeros(0, np.int64)
            for fi in np.nonzero(MF == k)[0]:
                cs = FC[starts[fi]:starts[fi] + FS[fi]]
                if uv is not None:
                    lines.append("f " + " ".join(f"{pidx[c] + pbase}/{c + vbase}/{c + vbase}" for c in cs))
                else:
                    lines.append("f " + " ".join(f"{pidx[c] + pbase}//{c + vbase}" for c in cs))
        vbase += len(P)
        pbase += len(Pw)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    mtl = ["# EXR View export"]
    for mi in used:
        mat = model.materials[mi]
        mtl += ["", f"newmtl {safe_name(mat.name, f'material_{mi}')}", "Kd %.4f %.4f %.4f" % tuple(mat.color),
                "Ks 0 0 0", "d 1", "illum 2"]
        for k, img in _mat_maps(mat).items():
            _abs, rel = tex.file(img, f"{mat.name}_{MAP_KEYS[k]}")
            key = {"base": "map_Kd", "normal": "norm", "rough": "map_Pr", "metal": "map_Pm", "ao": "map_Ka",
                   "emissive": "map_Ke", "opacity": "map_d"}.get(MAP_KEYS[k])
            if key:
                mtl.append(f"{key} {rel}")
                if key == "norm":
                    mtl.append(f"map_Bump -bm 1 {rel}")
    with open(os.path.join(folder, stem + ".mtl"), "w", encoding="utf-8") as f:
        f.write("\n".join(mtl) + "\n")


# ------------------------------------------------------------------ FBX (ASCII 7.4)
def _axis_fn(src_z_up, dst_z_up, scale):
    """Points from the file's axes / units to the target's: Y-up <-> Z-up (right-handed), times scale."""
    if src_z_up == dst_z_up:
        return lambda p: np.asarray(p, np.float64) * scale
    if dst_z_up:                                    # Y-up -> Z-up: (x, y, z) -> (x, -z, y)
        return lambda p: np.stack([p[..., 0], -p[..., 2], p[..., 1]], -1) * scale
    return lambda p: np.stack([p[..., 0], p[..., 2], -p[..., 1]], -1) * scale    # Z-up -> Y-up


def _file_rotation(conv_n, F):
    """The object's axes F (columns, model space) as a rotation matrix in the file's axes."""
    C = conv_n(np.identity(3)).T                     # model -> file axes
    return C @ F @ C.T


def _euler_xyz(R):
    """FBX "Lcl Rotation" (degrees, order XYZ: R = Rz · Ry · Rx)."""
    import math
    sy = -R[2, 0]
    sy = max(-1.0, min(1.0, sy))
    b = math.asin(sy)
    if abs(sy) < 0.999999:
        a = math.atan2(R[2, 1], R[2, 2])
        c = math.atan2(R[1, 0], R[0, 0])
    else:                                            # gimbal lock
        a = math.atan2(-R[1, 2], R[1, 1])
        c = 0.0
    return np.degrees([a, b, c])


def _quat(R):
    """glTF rotation [x, y, z, w] from a rotation matrix."""
    import math
    tr = R[0, 0] + R[1, 1] + R[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        w, x, y, z = 0.25 * s, (R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
        w, x, y, z = (R[2, 1] - R[1, 2]) / s, 0.25 * s, (R[0, 1] + R[1, 0]) / s, (R[0, 2] + R[2, 0]) / s
    elif R[1, 1] > R[2, 2]:
        s = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
        w, x, y, z = (R[0, 2] - R[2, 0]) / s, (R[0, 1] + R[1, 0]) / s, 0.25 * s, (R[1, 2] + R[2, 1]) / s
    else:
        s = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
        w, x, y, z = (R[1, 0] - R[0, 1]) / s, (R[0, 2] + R[2, 0]) / s, (R[1, 2] + R[2, 1]) / s, 0.25 * s
    return [float(x), float(y), float(z), float(w)]


def write_fbx(path, model, objs, offsets, nodes, z_up, mpu, fbx_z_up=True, fbx_metres=False, lod_group=None,
              tex_dir=None, group_count=None, rots=None):
    """FBX 7.4 text, in centimetres with Z up (3ds Max, Unreal) or Y up (Maya, Blender, Unity): the points
    are converted here, so the importer has nothing to convert and every object comes in with no rotation
    and 100 % scale."""
    cm = (mpu or 0.01) * (1.0 if fbx_metres else 100.0)       # file units -> metres or centimetres
    conv = _axis_fn(z_up, fbx_z_up, cm)
    conv_n = _axis_fn(z_up, fbx_z_up, 1.0)
    folder = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    tex = Textures(tex_dir or os.path.join(folder, stem + "_textures"), folder)
    uid = [100000]

    def new_id():
        uid[0] += 1
        return uid[0]

    out, conns = [], []
    geo_s, mod_s, mat_s, tex_s, vid_s = [], [], [], [], []
    mat_ids = {}
    tex_ids = {}
    grp_id = grp_attr = None
    if lod_group:                                   # the objects are the levels of one LOD Group
        grp_id, grp_attr = new_id(), new_id()
    n_in_group = len(objs) if group_count is None else int(group_count)
    rots = rots or [None] * len(objs)
    for oi, (obj, off, node) in enumerate(zip(objs, offsets, nodes)):
        P, N, U, T, M, mats = merged(obj, off - node)     # vertices around the node (the pivot)
        F = rots[oi] if oi < len(rots) else None
        if F is not None:                                  # a turned pivot: vertices in the object's own axes
            P, N = P @ F, N @ F
        P, N = conv(P), conv_n(N)
        g, mo = new_id(), new_id()
        P, pidx = weld(P)                                  # one control point per position (connected)
        FC, FS, MF = faces_of(obj, T, M)                   # quads stay quads (Retopo), the rest triangles
        pvi = pidx[FC].copy()
        ends = np.cumsum(FS) - 1
        pvi[ends] = -pvi[ends] - 1
        N = N[FC].reshape(-1, 3)                           # normals per corner: hard edges stay hard
        nm = obj.name.replace('"', "'")
        s = [f'\tGeometry: {g}, "Geometry::{nm}", "Mesh" {{',
             f"\t\tVertices: *{P.size} {{\n\t\t\ta: {_fmt(P)}\n\t\t}}",
             f"\t\tPolygonVertexIndex: *{pvi.size} {{\n\t\t\ta: {_ifmt(pvi)}\n\t\t}}",
             "\t\tGeometryVersion: 124",
             "\t\tLayerElementNormal: 0 {", "\t\t\tVersion: 101", '\t\t\tName: ""',
             '\t\t\tMappingInformationType: "ByPolygonVertex"', '\t\t\tReferenceInformationType: "Direct"',
             f"\t\t\tNormals: *{N.size} {{\n\t\t\t\ta: {_fmt(N, 6)}\n\t\t\t}}", "\t\t}"]
        for k, uv in enumerate(U):
            s += [f"\t\tLayerElementUV: {k} {{", "\t\t\tVersion: 101", f'\t\t\tName: "UVMap{"" if k == 0 else k + 1}"',
                  '\t\t\tMappingInformationType: "ByPolygonVertex"', '\t\t\tReferenceInformationType: "IndexToDirect"',
                  f"\t\t\tUV: *{uv.size} {{\n\t\t\t\ta: {_fmt(uv)}\n\t\t\t}}",
                  f"\t\t\tUVIndex: *{FC.size} {{\n\t\t\t\ta: {_ifmt(FC)}\n\t\t\t}}", "\t\t}"]
        s += ["\t\tLayerElementMaterial: 0 {", "\t\t\tVersion: 101", '\t\t\tName: ""',
              '\t\t\tMappingInformationType: "ByPolygon"', '\t\t\tReferenceInformationType: "IndexToDirect"',
              f"\t\t\tMaterials: *{MF.size} {{\n\t\t\t\ta: {_ifmt(MF)}\n\t\t\t}}", "\t\t}"]
        for k in range(max(1, len(U))):
            s += [f"\t\tLayer: {k} {{", "\t\t\tVersion: 100"]
            if k == 0:
                s += ['\t\t\tLayerElement:  {\n\t\t\t\tType: "LayerElementNormal"\n\t\t\t\tTypedIndex: 0\n\t\t\t}',
                      '\t\t\tLayerElement:  {\n\t\t\t\tType: "LayerElementMaterial"\n\t\t\t\tTypedIndex: 0\n\t\t\t}']
            if U:
                s += [f'\t\t\tLayerElement:  {{\n\t\t\t\tType: "LayerElementUV"\n\t\t\t\tTypedIndex: {k}\n\t\t\t}}']
            s += ["\t\t}"]
        s += ["\t}"]
        geo_s += s
        mod_s += [f'\tModel: {mo}, "Model::{nm}", "Mesh" {{', "\t\tVersion: 232", "\t\tProperties70:  {",
                  '\t\t\tP: "Lcl Translation", "Lcl Translation", "", "A",%s' % _fmt(conv(np.asarray(node))),
                  ] + (['\t\t\tP: "Lcl Rotation", "Lcl Rotation", "", "A",%s'
                        % _fmt(_euler_xyz(_file_rotation(conv_n, F)))] if F is not None else []) + [
                  '\t\t\tP: "DefaultAttributeIndex", "int", "Integer", "",0', "\t\t}",
                  "\t\tShading: T", '\t\tCulling: "CullingOff"', "\t}"]
        parent = grp_id if (grp_id and oi < n_in_group) else 0     # collision meshes sit beside the group
        conns += [f'\tC: "OO",{mo},{parent}', f'\tC: "OO",{g},{mo}']
        for mi in mats:
            if mi is None:                          # no material (collision shapes)
                continue
            if mi not in mat_ids:
                mat = model.materials[mi]
                mid = mat_ids[mi] = new_id()
                mname = (mat.name or f"material_{mi}").replace('"', "'")
                mat_s += [f'\tMaterial: {mid}, "Material::{mname}", "" {{', "\t\tVersion: 102",
                          '\t\tShadingModel: "phong"', "\t\tMultiLayer: 0", "\t\tProperties70:  {",
                          '\t\t\tP: "DiffuseColor", "Color", "", "A",%s' % _fmt(mat.color),
                          '\t\t\tP: "Diffuse", "Vector3D", "Vector", "",%s' % _fmt(mat.color), "\t\t}", "\t}"]
                for k, img in _mat_maps(mat).items():
                    slot = {"base": "DiffuseColor", "normal": "NormalMap", "rough": "ShininessExponent",
                            "metal": "ReflectionFactor", "ao": "AmbientColor", "emissive": "EmissiveColor",
                            "opacity": "TransparentColor", "orm": None}.get(MAP_KEYS[k])
                    if not slot:
                        continue
                    if id(img) not in tex_ids:
                        absp, rel = tex.file(img, f"{mat.name}_{MAP_KEYS[k]}")
                        tid, vid = new_id(), new_id()
                        tex_ids[id(img)] = tid
                        tn = os.path.basename(absp).replace('"', "'")
                        ap = absp.replace("\\", "/")
                        vid_s += [f'\tVideo: {vid}, "Video::{tn}", "Clip" {{', '\t\tType: "Clip"',
                                  "\t\tProperties70:  {", f'\t\t\tP: "Path", "KString", "XRefUrl", "", "{ap}"', "\t\t}",
                                  f'\t\tFileName: "{ap}"', f'\t\tRelativeFilename: "{rel}"', "\t}"]
                        tex_s += [f'\tTexture: {tid}, "Texture::{tn}", "" {{', '\t\tType: "TextureVideoClip"',
                                  "\t\tVersion: 202", f'\t\tTextureName: "Texture::{tn}"', f'\t\tMedia: "Video::{tn}"',
                                  f'\t\tFileName: "{ap}"', f'\t\tRelativeFilename: "{rel}"', "\t}"]
                        conns.append(f'\tC: "OO",{vid},{tid}')
                    conns.append(f'\tC: "OP",{tex_ids[id(img)]},{mid}, "{slot}"')
            conns.append(f'\tC: "OO",{mat_ids[mi]},{mo}')
    attr_s = []
    if lod_group:
        gname = str(lod_group).replace('"', "'")
        attr_s = [f'\tNodeAttribute: {grp_attr}, "NodeAttribute::{gname}", "LodGroup" {{', "\t\tProperties70:  {",
                  '\t\t\tP: "ThresholdsUsedAsPercentage", "bool", "", "",1', "\t\t}", '\t\tTypeFlags: "LodGroup"', "\t}"]
        mod_s = [f'\tModel: {grp_id}, "Model::{gname}", "LodGroup" {{', "\t\tVersion: 232", "\t\tProperties70:  {",
                 '\t\t\tP: "Lcl Translation", "Lcl Translation", "", "A",0,0,0', "\t\t}",
                 "\t\tShading: T", '\t\tCulling: "CullingOff"', "\t}"] + mod_s
        conns = [f'\tC: "OO",{grp_id},0', f'\tC: "OO",{grp_attr},{grp_id}'] + conns
    unit_cm = 100.0 if fbx_metres else 1.0          # the points are written in metres or centimetres
    up = 2 if fbx_z_up else 1
    z_up = fbx_z_up
    head = ["; FBX 7.4.0 project file", "; Created by EXR View", "",
            "FBXHeaderExtension:  {", "\tFBXHeaderVersion: 1003", "\tFBXVersion: 7400", '\tCreator: "EXR View"', "}",
            "GlobalSettings:  {", "\tVersion: 1000", "\tProperties70:  {",
            f'\t\tP: "UpAxis", "int", "Integer", "",{up}', '\t\tP: "UpAxisSign", "int", "Integer", "",1',
            f'\t\tP: "FrontAxis", "int", "Integer", "",{1 if z_up else 2}',
            f'\t\tP: "FrontAxisSign", "int", "Integer", "",{-1 if z_up else 1}',
            '\t\tP: "CoordAxis", "int", "Integer", "",0', '\t\tP: "CoordAxisSign", "int", "Integer", "",1',
            f'\t\tP: "OriginalUpAxis", "int", "Integer", "",{up}', '\t\tP: "OriginalUpAxisSign", "int", "Integer", "",1',
            f'\t\tP: "UnitScaleFactor", "double", "Number", "",{unit_cm:.9g}',
            f'\t\tP: "OriginalUnitScaleFactor", "double", "Number", "",{unit_cm:.9g}', "\t}", "}"]
    n_m, n_g, n_mat, n_t = len(objs) + (1 if lod_group else 0), len(objs), len(mat_ids), len(tex_ids)
    n_a = 1 if lod_group else 0
    defs = ["Definitions:  {", "\tVersion: 100", f"\tCount: {1 + n_m + n_g + n_mat + 2 * n_t + n_a}",
            '\tObjectType: "GlobalSettings" {\n\t\tCount: 1\n\t}',
            f'\tObjectType: "Model" {{\n\t\tCount: {n_m}\n\t}}', f'\tObjectType: "Geometry" {{\n\t\tCount: {n_g}\n\t}}',
            f'\tObjectType: "Material" {{\n\t\tCount: {n_mat}\n\t}}', f'\tObjectType: "Texture" {{\n\t\tCount: {n_t}\n\t}}',
            f'\tObjectType: "Video" {{\n\t\tCount: {n_t}\n\t}}']
    if n_a:
        defs.append(f'\tObjectType: "NodeAttribute" {{\n\t\tCount: {n_a}\n\t}}')
    defs.append("}")
    docs = ["Documents:  {", "\tCount: 1", '\tDocument: 1000000, "Scene", "Scene" {', "\t\tProperties70:  {",
            '\t\t\tP: "SourceObject", "object", "", ""', '\t\t\tP: "ActiveAnimStackName", "KString", "", "", ""',
            "\t\t}", "\t\tRootNode: 0", "\t}", "}", "References:  {", "}"]
    out = head + docs + defs + ["Objects:  {"] + attr_s + geo_s + mod_s + mat_s + vid_s + tex_s + ["}", "Connections:  {"] + conns + ["}"]
    import fbx_bin
    fbx_bin.write(path, out, binary=FBX_BINARY)


# ------------------------------------------------------------------ glTF / GLB
def write_gltf(path, model, objs, offsets, nodes, z_up, mpu, binary, rots=None):
    """glTF 2.0 (Y up, metres). GLB embeds everything; .gltf writes a .bin and the textures next to it."""
    folder = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    s = float(mpu or 1.0)

    def conv(p):                                   # file space -> glTF (Y up, metres)
        p = np.asarray(p, np.float64) * s
        return np.stack([p[..., 0], p[..., 2], -p[..., 1]], -1) if z_up else p

    def conv_n(n):
        n = np.asarray(n, np.float64)
        return np.stack([n[..., 0], n[..., 2], -n[..., 1]], -1) if z_up else n

    blob = bytearray()
    views, accs = [], []

    def add_view(data, target=None):
        while len(blob) % 4:
            blob.append(0)
        v = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)}
        if target:
            v["target"] = target
        blob.extend(data)
        views.append(v)
        return len(views) - 1

    def add_acc(arr, typ, comp, target, minmax=False):
        arr = np.ascontiguousarray(arr)
        a = {"bufferView": add_view(arr.tobytes(), target), "componentType": comp, "count": int(len(arr)), "type": typ}
        if minmax:
            a["min"] = arr.min(0).astype(float).tolist()
            a["max"] = arr.max(0).astype(float).tolist()
        accs.append(a)
        return len(accs) - 1

    tex = None if binary else Textures(os.path.join(folder, stem + "_textures"), folder, png_jpg_only=True)
    images, textures, materials, mat_index, img_index = [], [], [], {}, {}

    def texture(img, name):
        if id(img) not in img_index:
            if binary:
                data, mime = image_bytes(img)
                images.append({"bufferView": add_view(data), "mimeType": mime, "name": name})
            else:
                _abs, rel = tex.file(img, name)
                images.append({"uri": rel, "name": name})
            textures.append({"source": len(images) - 1, "sampler": 0})
            img_index[id(img)] = len(textures) - 1
        return {"index": img_index[id(img)]}

    def material(mi):
        if mi in mat_index:
            return mat_index[mi]
        mat = model.materials[mi]
        maps = _mat_maps(mat)
        pbr = {"baseColorFactor": [float(c) for c in mat.color] + [1.0], "metallicFactor": 0.0, "roughnessFactor": 0.8}
        m = {"name": mat.name or f"material_{mi}", "pbrMetallicRoughness": pbr, "doubleSided": True}
        if "Base colour" in maps:
            pbr["baseColorTexture"] = texture(maps["Base colour"], f"{mat.name}_base")
            pbr["baseColorFactor"] = [1.0, 1.0, 1.0, 1.0]
        if "Roughness / Metallic" in maps:
            pbr["metallicRoughnessTexture"] = texture(maps["Roughness / Metallic"], f"{mat.name}_orm")
            pbr["metallicFactor"], pbr["roughnessFactor"] = 1.0, 1.0
        if "Normal" in maps:
            m["normalTexture"] = texture(maps["Normal"], f"{mat.name}_normal")
        if "Occlusion" in maps:
            m["occlusionTexture"] = texture(maps["Occlusion"], f"{mat.name}_ao")
        if "Emissive" in maps:
            m["emissiveTexture"] = texture(maps["Emissive"], f"{mat.name}_emissive")
            m["emissiveFactor"] = [1.0, 1.0, 1.0]
        materials.append(m)
        mat_index[mi] = len(materials) - 1
        return mat_index[mi]

    meshes, gnodes = [], []
    rots = rots or [None] * len(objs)
    for oi, (obj, off, node) in enumerate(zip(objs, offsets, nodes)):
        prims = []
        F = rots[oi] if oi < len(rots) else None
        for me in obj.meshes:
            lp = me.positions.astype(np.float64) + off - node
            ln = me.normals.astype(np.float64)
            if F is not None:                              # a turned pivot: vertices in the object's own axes
                lp, ln = lp @ F, ln @ F
            pos = conv(lp).astype(np.float32)
            nrm = conv_n(ln).astype(np.float32)
            attrs = {"POSITION": add_acc(pos, "VEC3", 5126, 34962, True),
                     "NORMAL": add_acc(nrm, "VEC3", 5126, 34962)}
            for k, uv in enumerate(getattr(me, "uv_list", []) or []):
                attrs[f"TEXCOORD_{k}"] = add_acc(uv.astype(np.float32), "VEC2", 5126, 34962)   # glTF V is top-down
            prims.append({"attributes": attrs, "indices": add_acc(me.indices.astype(np.uint32), "SCALAR", 5125, 34963),
                          "material": material(me.material)})
        meshes.append({"name": obj.name, "primitives": prims})
        gn = {"name": obj.name, "mesh": len(meshes) - 1, "translation": conv(node).astype(float).tolist()}
        if F is not None:
            gn["rotation"] = _quat(_file_rotation(conv_n, F))
        gnodes.append(gn)
    g = {"asset": {"version": "2.0", "generator": "EXR View"}, "scene": 0,
         "scenes": [{"nodes": list(range(len(gnodes)))}], "nodes": gnodes, "meshes": meshes,
         "materials": materials, "accessors": accs, "bufferViews": views}
    if textures:
        g.update(textures=textures, images=images, samplers=[{"magFilter": 9729, "minFilter": 9987}])
    while len(blob) % 4:
        blob.append(0)
    if binary:
        g["buffers"] = [{"byteLength": len(blob)}]
        js = json.dumps(g, separators=(",", ":")).encode("utf-8")
        js += b" " * ((4 - len(js) % 4) % 4)
        total = 12 + 8 + len(js) + 8 + len(blob)
        with open(path, "wb") as f:
            f.write(struct.pack("<III", 0x46546C67, 2, total))
            f.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
            f.write(struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    else:
        bin_name = stem + ".bin"
        with open(os.path.join(folder, bin_name), "wb") as f:
            f.write(bytes(blob))
        g["buffers"] = [{"byteLength": len(blob), "uri": bin_name}]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(g, f, indent=1)


# ------------------------------------------------------------------ USD / USDA / USDZ
def write_usd(path, model, objs, offsets, nodes, z_up, mpu):
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, Vt
    ext = os.path.splitext(path)[1].lower()
    folder = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    zipped = ext == ".usdz"
    if zipped:
        import tempfile
        work = tempfile.mkdtemp(prefix="exrview_usdz_")
        layer_path = os.path.join(work, stem + ".usdc")
        tex = Textures(os.path.join(work, "textures"), work, png_jpg_only=True)
    else:
        layer_path = path
        tex = Textures(os.path.join(folder, stem + "_textures"), folder)
    stage = Usd.Stage.CreateNew(layer_path)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z if z_up else UsdGeom.Tokens.y)
    UsdGeom.SetStageMetersPerUnit(stage, float(mpu or 1.0))
    root = UsdGeom.Xform.Define(stage, "/Root")
    stage.SetDefaultPrim(root.GetPrim())
    UsdGeom.Scope.Define(stage, "/Root/Materials")
    mats = {}
    used_names = set()

    def prim_name(s, used):
        n = re.sub(r"[^A-Za-z0-9_]", "_", s or "obj")
        if not n or n[0].isdigit():
            n = "_" + n
        b, k = n, 1
        while n in used:
            n = f"{b}_{k}"
            k += 1
        used.add(n)
        return n

    mat_names = set()

    def material(mi):
        if mi in mats:
            return mats[mi]
        m = model.materials[mi]
        mp = f"/Root/Materials/{prim_name(m.name or f'material_{mi}', mat_names)}"
        mat = UsdShade.Material.Define(stage, mp)
        sh = UsdShade.Shader.Define(stage, mp + "/Surface")
        sh.CreateIdAttr("UsdPreviewSurface")
        sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*[float(c) for c in m.color]))
        sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(0.8)
        mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")
        maps = _mat_maps(m)
        if maps:
            st = UsdShade.Shader.Define(stage, mp + "/st")
            st.CreateIdAttr("UsdPrimvarReader_float2")
            st.CreateInput("varname", Sdf.ValueTypeNames.Token).Set("st")
            for k, img in maps.items():
                key = MAP_KEYS[k]
                if key not in ("base", "normal", "rough", "metal", "orm", "ao", "emissive"):
                    continue
                _abs, rel = tex.file(img, f"{m.name}_{key}")
                t = UsdShade.Shader.Define(stage, f"{mp}/tex_{key}")
                t.CreateIdAttr("UsdUVTexture")
                t.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(rel)
                t.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(st.ConnectableAPI(), "result")
                if key == "base":
                    t.CreateInput("sourceColorSpace", Sdf.ValueTypeNames.Token).Set("sRGB")
                    sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(
                        t.ConnectableAPI(), "rgb")
                else:
                    t.CreateInput("sourceColorSpace", Sdf.ValueTypeNames.Token).Set("raw")
                if key == "normal":
                    t.CreateInput("scale", Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(2, 2, 2, 1))
                    t.CreateInput("bias", Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(-1, -1, -1, 0))
                    sh.CreateInput("normal", Sdf.ValueTypeNames.Normal3f).ConnectToSource(t.ConnectableAPI(), "rgb")
                elif key == "orm":                 # glTF: G = roughness, B = metallic
                    sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).ConnectToSource(t.ConnectableAPI(), "g")
                    sh.CreateInput("metallic", Sdf.ValueTypeNames.Float).ConnectToSource(t.ConnectableAPI(), "b")
                elif key == "rough":
                    sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).ConnectToSource(t.ConnectableAPI(), "r")
                elif key == "metal":
                    sh.CreateInput("metallic", Sdf.ValueTypeNames.Float).ConnectToSource(t.ConnectableAPI(), "r")
                elif key == "ao":
                    sh.CreateInput("occlusion", Sdf.ValueTypeNames.Float).ConnectToSource(t.ConnectableAPI(), "r")
                elif key == "emissive":
                    sh.CreateInput("emissiveColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(
                        t.ConnectableAPI(), "rgb")
        mats[mi] = mat
        return mat

    for obj, off, node in zip(objs, offsets, nodes):
        xp = f"/Root/{prim_name(obj.name, used_names)}"
        x = UsdGeom.Xform.Define(stage, xp)
        x.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in node]))
        sub = set()
        for me in obj.meshes:                      # the mesh carries the object's name (+ material if several)
            nm = obj.name if len(obj.meshes) == 1 else f"{obj.name}_{model.materials[me.material].name or 'mat'}"
            mpth = f"{xp}/{prim_name(nm, sub)}"
            g = UsdGeom.Mesh.Define(stage, mpth)
            pos = (me.positions.astype(np.float64) + off - node).astype(np.float32)
            pos_w, pidx = weld(pos)                        # one point per position: a connected mesh
            g.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(pos_w, np.float32)))
            tri = me.indices.reshape(-1, 3)
            g.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.full(len(tri), 3, np.int32)))
            g.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(pidx[me.indices].astype(np.int32)))
            g.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(
                np.ascontiguousarray(me.normals[me.indices], np.float32)))        # per corner
            g.SetNormalsInterpolation(UsdGeom.Tokens.faceVarying)
            g.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
            g.CreateDoubleSidedAttr(True)
            pv = UsdGeom.PrimvarsAPI(g)
            for k, uv in enumerate(getattr(me, "uv_list", []) or []):
                a = uv.astype(np.float32).copy()
                a[:, 1] = 1.0 - a[:, 1]
                p = pv.CreatePrimvar("st" if k == 0 else f"st{k}", Sdf.ValueTypeNames.TexCoord2fArray,
                                     UsdGeom.Tokens.faceVarying)
                p.Set(Vt.Vec2fArray.FromNumpy(a))
                p.SetIndices(Vt.IntArray.FromNumpy(me.indices.astype(np.int32)))    # UVs per corner
            UsdShade.MaterialBindingAPI.Apply(g.GetPrim()).Bind(material(me.material))
    stage.GetRootLayer().Save()
    if zipped:                                     # the layer first, then the textures, at the same paths
        try:
            if os.path.exists(path):
                os.remove(path)
            zw = Sdf.ZipFileWriter.CreateNew(path)
            zw.AddFile(layer_path, os.path.basename(layer_path))
            for absp, rel in tex.done.values():
                zw.AddFile(absp, rel)
            zw.Save()
        finally:
            shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ one call for all formats
def export(path, model, objs, z_up, mpu, keep_place=True, at_origin=False, pivots=None, fbx_z_up=True,
           fbx_metres=False, rotations=None):
    """Write objs to path (the format comes from the extension).
    pivots: {object name: pivot}; at_origin: every object moved so its pivot is at 0, 0, 0;
    keep_place=False with nodes: vertices stay where they are (all nodes at 0)."""
    ext = os.path.splitext(path)[1].lower()
    pivots = pivots or {}
    offsets, nodes = [], []
    for o in objs:
        pv = np.asarray(pivots.get(o.name, original_pivot(o.meshes)), np.float64)
        off = -pv if at_origin else np.zeros(3)
        node = np.zeros(3) if at_origin else pv
        offsets.append(off)
        nodes.append(node)
    if ext == ".obj":
        write_obj(path, model, objs, offsets)
    rots = [None if not rotations or o.name not in rotations else np.asarray(rotations[o.name], np.float64)
            for o in objs]
    rots = [None if r is None or np.allclose(r, np.identity(3), atol=1e-9) else r for r in rots]
    if ext == ".obj":
        pass
    elif ext == ".fbx":
        write_fbx(path, model, objs, offsets, nodes, z_up, mpu, fbx_z_up, fbx_metres, rots=rots)
    elif ext in (".glb", ".gltf"):
        write_gltf(path, model, objs, offsets, nodes, z_up, mpu, binary=(ext == ".glb"), rots=rots)
    elif ext in (".usd", ".usdc", ".usda", ".usdz"):
        write_usd(path, model, objs, offsets, nodes, z_up, mpu)
    else:
        raise ValueError(f"Unknown format: {ext}")
