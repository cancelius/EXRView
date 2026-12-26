"""
EXR View - minimal binary FBX reader.

Used when assimp cannot load a file (e.g. FBX files that also contain lines /
splines, or FBX versions assimp does not understand). Reads mesh geometry,
normals, UVs, per-polygon materials, diffuse colours and diffuse textures
(also textures embedded in the FBX), with the full FBX transform hierarchy.
Lines, curves, cameras, lights, bones and animation are ignored.
"""
import math
import os
import struct
import zlib

import numpy as np

MAGIC = b"Kaydara FBX Binary  \x00"


class Node:
    __slots__ = ("name", "props", "children")

    def __init__(self, name, props, children):
        self.name, self.props, self.children = name, props, children

    def find(self, name):
        for c in self.children:
            if c.name == name:
                return c
        return None

    def find_all(self, name):
        return [c for c in self.children if c.name == name]


_ARRAY_TYPES = {"f": ("<f", 4), "d": ("<d", 8), "l": ("<q", 8), "i": ("<i", 4), "b": ("<B", 1), "c": ("<B", 1)}
_NP = {"f": np.float32, "d": np.float64, "l": np.int64, "i": np.int32, "b": np.uint8, "c": np.uint8}


def _read_props(data, off, n):
    props = []
    for _ in range(n):
        t = chr(data[off])
        off += 1
        if t == "Y":
            props.append(struct.unpack_from("<h", data, off)[0]); off += 2
        elif t == "C":
            props.append(bool(data[off])); off += 1
        elif t == "I":
            props.append(struct.unpack_from("<i", data, off)[0]); off += 4
        elif t == "F":
            props.append(struct.unpack_from("<f", data, off)[0]); off += 4
        elif t == "D":
            props.append(struct.unpack_from("<d", data, off)[0]); off += 8
        elif t == "L":
            props.append(struct.unpack_from("<q", data, off)[0]); off += 8
        elif t in _ARRAY_TYPES:
            length, enc, clen = struct.unpack_from("<III", data, off)
            off += 12
            raw = data[off:off + clen]
            off += clen
            if enc == 1:
                raw = zlib.decompress(raw)
            props.append(np.frombuffer(raw, _NP[t], count=length))
        elif t in "SR":
            ln = struct.unpack_from("<I", data, off)[0]
            off += 4
            b = bytes(data[off:off + ln])
            off += ln
            props.append(b.decode("utf-8", "replace") if t == "S" else b)
        else:
            raise ValueError(f"unknown FBX property type {t!r}")
    return props, off


def _read_node(data, off, v75):
    if v75:
        end, nprops, plen = struct.unpack_from("<QQQ", data, off)
        off += 24
    else:
        end, nprops, plen = struct.unpack_from("<III", data, off)
        off += 12
    nlen = data[off]
    off += 1
    if end == 0:
        return None, off
    name = bytes(data[off:off + nlen]).decode("ascii", "replace")
    off += nlen
    props, off = _read_props(data, off, nprops)
    children = []
    while off < end:                      # nested records, terminated by a null record
        child, off = _read_node(data, off, v75)
        if child is None:
            break
        children.append(child)
    return Node(name, props, children), end


def parse(path):
    with open(path, "rb") as f:
        data = f.read()
    if not data.startswith(MAGIC):
        raise ValueError("not a binary FBX file (ASCII FBX is not supported by the fallback reader)")
    version = struct.unpack_from("<I", data, 23)[0]
    v75 = version >= 7500
    off, top = 27, []
    while off < len(data) - 13:
        node, off = _read_node(data, off, v75)
        if node is None:
            break
        top.append(node)
    return Node("", [], top), version


# ------------------------------------------------------------ properties / math
def _props70(node):
    out = {}
    p = node.find("Properties70") if node else None
    if p:
        for c in p.children:
            if c.name == "P" and c.props:
                out[c.props[0]] = c.props[4:]
    return out


def _vec(p, key, default):
    v = p.get(key)
    if not v or len(v) < 3:
        return np.array(default, np.float64)
    return np.array(v[:3], np.float64)


def _T(t):
    m = np.identity(4)
    m[:3, 3] = t
    return m


def _S(s):
    return np.diag([s[0], s[1], s[2], 1.0])


def _R(deg, order=0):
    x, y, z = (math.radians(a) for a in deg)
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    Rx = np.array([[1, 0, 0, 0], [0, cx, -sx, 0], [0, sx, cx, 0], [0, 0, 0, 1]])
    Ry = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]])
    Rz = np.array([[cz, -sz, 0, 0], [sz, cz, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
    seq = {0: (Rx, Ry, Rz), 1: (Rx, Rz, Ry), 2: (Ry, Rz, Rx), 3: (Ry, Rx, Rz), 4: (Rz, Rx, Ry), 5: (Rz, Ry, Rx)}
    a, b, c = seq.get(int(order), seq[0])
    return c @ b @ a                     # first rotation is applied first (column vectors)


def _local_matrix(model):
    p = _props70(model)
    T = _vec(p, "Lcl Translation", (0, 0, 0))
    R = _vec(p, "Lcl Rotation", (0, 0, 0))
    S = _vec(p, "Lcl Scaling", (1, 1, 1))
    Roff = _vec(p, "RotationOffset", (0, 0, 0))
    Rp = _vec(p, "RotationPivot", (0, 0, 0))
    Soff = _vec(p, "ScalingOffset", (0, 0, 0))
    Sp = _vec(p, "ScalingPivot", (0, 0, 0))
    pre = _vec(p, "PreRotation", (0, 0, 0))
    post = _vec(p, "PostRotation", (0, 0, 0))
    order = (p.get("RotationOrder") or [0])[0] if p.get("RotationOrder") else 0
    return (_T(T) @ _T(Roff) @ _T(Rp) @ _R(pre) @ _R(R, order) @ np.linalg.inv(_R(post)) @
            _T(-Rp) @ _T(Soff) @ _T(Sp) @ _S(S) @ _T(-Sp))


def _geometric_matrix(model):
    p = _props70(model)
    return (_T(_vec(p, "GeometricTranslation", (0, 0, 0))) @ _R(_vec(p, "GeometricRotation", (0, 0, 0))) @
            _S(_vec(p, "GeometricScaling", (1, 1, 1))))


def _layer(geom, layer_name, data_name, index_name):
    """Return (values (n, k), per-corner index array or None, mapping) for a layer element."""
    le = geom.find(layer_name)
    if le is None:
        return None
    d = le.find(data_name)
    if d is None or not d.props:
        return None
    vals = np.asarray(d.props[0], np.float64)
    mapping = (le.find("MappingInformationType").props[0] if le.find("MappingInformationType") else "ByPolygonVertex")
    ref = (le.find("ReferenceInformationType").props[0] if le.find("ReferenceInformationType") else "Direct")
    idx = None
    if ref in ("IndexToDirect", "Index"):
        n = le.find(index_name)
        if n is not None and n.props:
            idx = np.asarray(n.props[0], np.int64)
    return vals, idx, mapping


def load(path, model_obj, Material, Mesh, decode_image, load_image_file, find_texture_file):
    """Fill an EXR View Model with the meshes of a binary FBX file."""
    root, version = parse(path)
    objects = root.find("Objects")
    if objects is None:
        raise ValueError("FBX file has no objects")
    gs = _props70(root.find("GlobalSettings"))
    up = (gs.get("UpAxis") or [1])[0]
    model_obj.up_axis = "Z" if up == 2 else "Y"
    usf = (gs.get("UnitScaleFactor") or [1.0])[0]
    model_obj.mpu = float(usf) * 0.01
    model_obj.units_source = "from file"

    by_id = {}
    for n in objects.children:
        if n.props and isinstance(n.props[0], int):
            by_id[n.props[0]] = n
    parent_of, children_of, prop_links, models_of_geom = {}, {}, {}, {}
    conns = root.find("Connections")
    for c in (conns.children if conns else []):
        if c.name != "C" or len(c.props) < 3:
            continue
        kind, child, parent = c.props[0], c.props[1], c.props[2]
        children_of.setdefault(parent, []).append(child)
        if kind == "OO":
            parent_of.setdefault(child, parent)
            models_of_geom.setdefault(child, []).append(parent)
        elif kind == "OP" and len(c.props) > 3:
            prop_links.setdefault(parent, []).append((child, c.props[3]))

    world_cache = {}

    def world(mid):
        if mid in world_cache:
            return world_cache[mid]
        node = by_id.get(mid)
        if node is None or node.name != "Model":
            return np.identity(4)
        par = parent_of.get(mid, 0)
        m = world(par) @ _local_matrix(node) if par in by_id and by_id[par].name == "Model" else _local_matrix(node)
        world_cache[mid] = m
        return m

    model_dir = os.path.dirname(path)
    mat_index = {}

    def material_for(mid):
        if mid in mat_index:
            return mat_index[mid]
        node = by_id[mid]
        p = _props70(node)
        col = p.get("DiffuseColor") or p.get("Diffuse") or p.get("base_color") or [0.8, 0.8, 0.8]
        name = (node.props[1].split("\x00")[0] if len(node.props) > 1 else "material")
        m = Material(name, [float(c) for c in col[:3]])
        tex = None
        for child, pname in prop_links.get(mid, []):
            if pname in ("DiffuseColor", "Diffuse", "base_color_map", "3dsMax|Parameters|base_color_map") and \
                    by_id.get(child) is not None and by_id[child].name == "Texture":
                tex = by_id[child]
                break
        if tex is not None:
            vid = next((c for c in children_of.get(tex.props[0], []) if by_id.get(c) is not None
                        and by_id[c].name == "Video"), None)
            img = None
            if vid is not None:
                content = by_id[vid].find("Content")
                if content is not None and content.props and isinstance(content.props[0], bytes) \
                        and len(content.props[0]) > 16:
                    img = decode_image(content.props[0])
            ref = ""
            for key in ("RelativeFilename", "FileName"):
                n = tex.find(key)
                if n is not None and n.props and n.props[0]:
                    ref = n.props[0]
                    break
            if img is None and ref:
                f = find_texture_file(model_dir, ref)
                img = load_image_file(f) if f else None
                if img is None:
                    model_obj.warnings.append(f"Texture not found: {ref}")
            if img is not None:
                m.texture = img
                m.texture_name = os.path.basename(ref.replace("\\", "/")) or "embedded texture"
                if max(m.color) < 0.05:
                    m.color = (1.0, 1.0, 1.0)
        model_obj.materials.append(m)
        mat_index[mid] = len(model_obj.materials) - 1
        return mat_index[mid]

    skipped = 0
    for gid, geom in by_id.items():
        if geom.name != "Geometry":
            continue
        gtype = geom.props[2] if len(geom.props) > 2 else ""
        if gtype != "Mesh":
            skipped += 1                 # Line, Shape, NurbsCurve ...
            continue
        vnode, pnode = geom.find("Vertices"), geom.find("PolygonVertexIndex")
        if vnode is None or pnode is None:
            continue
        V = np.asarray(vnode.props[0], np.float64).reshape(-1, 3)
        pvi = np.asarray(pnode.props[0], np.int64)
        if len(pvi) == 0:
            continue
        ends = pvi < 0
        corner_v = np.where(ends, -pvi - 1, pvi)
        poly_end = np.nonzero(ends)[0]
        poly_start = np.concatenate([[0], poly_end[:-1] + 1])
        counts = poly_end - poly_start + 1
        npoly = len(counts)
        poly_of_corner = np.repeat(np.arange(npoly), counts)

        ntri = np.where(counts >= 3, counts - 2, 0)
        tri_poly = np.repeat(np.arange(npoly), ntri)
        k = np.arange(ntri.sum()) - np.repeat(np.cumsum(ntri) - ntri, ntri)
        s = poly_start[tri_poly]
        tri_corners = np.stack([s, s + k + 1, s + k + 2], axis=1)

        def per_corner(layer, ncomp):
            if layer is None:
                return None
            vals, idx, mapping = layer
            vals = vals.reshape(-1, ncomp)
            if mapping in ("ByPolygonVertex",):
                src = np.arange(len(corner_v))
            elif mapping in ("ByVertice", "ByVertex", "ByControlPoint"):
                src = corner_v
            elif mapping == "ByPolygon":
                src = poly_of_corner
            elif mapping == "AllSame":
                src = np.zeros(len(corner_v), np.int64)
            else:
                return None
            if idx is not None:
                if src.max(initial=0) >= len(idx):
                    return None
                src = idx[src]
            if src.max(initial=0) >= len(vals) or src.min(initial=0) < 0:
                return None
            return vals[src]

        nrm = per_corner(_layer(geom, "LayerElementNormal", "Normals", "NormalsIndex"), 3)
        uv = per_corner(_layer(geom, "LayerElementUV", "UV", "UVIndex"), 2)

        # materials per polygon
        poly_mat = np.zeros(npoly, np.int64)
        lm = geom.find("LayerElementMaterial")
        if lm is not None and lm.find("Materials") is not None:
            mats_arr = np.asarray(lm.find("Materials").props[0], np.int64)
            mapping = lm.find("MappingInformationType").props[0] if lm.find("MappingInformationType") else "AllSame"
            if mapping == "ByPolygon" and len(mats_arr) == npoly:
                poly_mat = mats_arr
            elif len(mats_arr):
                poly_mat[:] = mats_arr[0]

        models = [p for p in models_of_geom.get(gid, []) if p in by_id and by_id[p].name == "Model"]
        models = list(dict.fromkeys(models)) or [None]
        for mid in models:
            mat_ids = [c for c in children_of.get(mid, []) if by_id.get(c) is not None
                       and by_id[c].name == "Material"] if mid is not None else []
            M = (world(mid) @ _geometric_matrix(by_id[mid])) if mid is not None else np.identity(4)
            P = (V @ M[:3, :3].T + M[:3, 3])
            corner_pos = P[corner_v].astype(np.float32)
            if nrm is not None:
                N = nrm @ np.linalg.inv(M[:3, :3]).T
                N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
                corner_nrm = N.astype(np.float32)
            else:
                corner_nrm = None
            corner_uv = None
            if uv is not None:
                corner_uv = uv.astype(np.float32).copy()
                corner_uv[:, 1] = 1.0 - corner_uv[:, 1]           # FBX: origin bottom-left
            tri_mat = poly_mat[tri_poly]
            for local_m in np.unique(tri_mat):
                sel = tri_corners[tri_mat == local_m].reshape(-1)
                if mat_ids and 0 <= local_m < len(mat_ids):
                    mi = material_for(mat_ids[local_m])
                else:
                    if not model_obj.materials or "default" not in mat_index:
                        model_obj.materials.append(Material("default"))
                        mat_index["default"] = len(model_obj.materials) - 1
                    mi = mat_index["default"]
                idx = sel.astype(np.uint32)
                n_out = corner_nrm
                if n_out is None:
                    from model3d import _smooth_normals
                    n_out = _smooth_normals(corner_pos, idx)
                name = by_id[mid].props[1].split("\x00")[0] if mid is not None else "mesh"
                model_obj.meshes.append(Mesh(name, corner_pos, n_out, corner_uv, idx, mi))
    if skipped:
        model_obj.warnings.append(f"{skipped} non-mesh object(s) (lines / splines / curves) were skipped")
