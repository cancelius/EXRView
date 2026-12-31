"""
EXR View - 3D model loading for the simple model viewer.

OBJ, FBX, GLB/GLTF, STL, PLY, DAE, 3DS  -> assimp-py
USD, USDA, USDC, USDZ                     -> usd-core (pxr)

Everything is flattened to world space: a list of triangle meshes with
positions, normals, optional UVs and one material (colour + optional base
colour texture). Animation, skinning and full PBR materials are not loaded.
"""
import io
import json
import os
import re
import struct
import time
import zipfile

import numpy as np

try:
    import assimp_py
except Exception:
    assimp_py = None

try:
    from pxr import Usd, UsdGeom, UsdShade, Sdf
except Exception:
    Usd = None

try:
    import OpenImageIO as oiio
except Exception:
    oiio = None

ASSIMP_EXTS = {".obj", ".fbx", ".glb", ".gltf", ".stl", ".ply", ".dae", ".3ds"}
USD_EXTS = {".usd", ".usda", ".usdc", ".usdz"}
SCENE_EXT = ".exrscene"
MODEL_EXTS = ASSIMP_EXTS | USD_EXTS | {SCENE_EXT}
MAX_TEXTURE = 4096
LOAD_ANIMATION = True       # False: animated models open still (rest pose, no animation read)


UNIT_CHOICES = [("mm", 0.001), ("cm", 0.01), ("m", 1.0), ("inch", 0.0254), ("ft", 0.3048)]


def plain_number(x):
    """A number for people: no 2.1e+04 – big ones with spaces between thousands, small ones as decimals."""
    a = abs(x)
    if a >= 1000:
        return f"{x:,.0f}".replace(",", " ")
    if a >= 1:
        return f"{x:.4g}"
    s = f"{x:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0", "-") else s


def unit_label(mpu):
    if mpu is None:
        return ""
    for name, v in UNIT_CHOICES:
        if abs(mpu - v) / v < 1e-4:
            return name
    return f"{mpu:g} m"


def format_length(metres):
    a = abs(metres)
    if a >= 1000:
        return f"{metres / 1000:.4g} km"
    if a >= 1:
        return f"{metres:.4g} m"
    if a >= 0.01:
        return f"{metres * 100:.4g} cm"
    return f"{metres * 1000:.4g} mm"


def _fbx_unit_scale(path):
    """UnitScaleFactor (centimetres per unit) from the GlobalSettings of an FBX, without loading it."""
    try:
        with open(path, "rb") as f:
            head = f.read(27)
            if head[:21] == b"Kaydara FBX Binary  \x00":
                import fbxreader
                version = struct.unpack_from("<I", head, 23)[0]
                v75 = version >= 7500
                data = head + f.read()
                off = 27
                while off < len(data) - 13:
                    if v75:
                        end = struct.unpack_from("<Q", data, off)[0]
                        nlen = data[off + 24]
                        name = data[off + 25:off + 25 + nlen]
                    else:
                        end = struct.unpack_from("<I", data, off)[0]
                        nlen = data[off + 12]
                        name = data[off + 13:off + 13 + nlen]
                    if end == 0:
                        break
                    if name == b"GlobalSettings":
                        node, _ = fbxreader._read_node(data, off, v75)
                        v = fbxreader._props70(node).get("UnitScaleFactor")
                        return float(v[0]) if v else None
                    off = end
                return None
            text = (head + f.read(200000)).decode("utf-8", "replace")
        import re
        mm = re.search(r'"UnitScaleFactor"\s*,[^,]*,[^,]*,[^,]*,\s*([0-9.eE+-]+)', text)
        return float(mm.group(1)) if mm else None
    except Exception:
        return None


def _dae_unit(path):
    try:
        import re
        with open(path, "rb") as f:
            text = f.read(20000).decode("utf-8", "replace")
        mm = re.search(r'<unit[^>]*meter\s*=\s*"([0-9.eE+-]+)"', text)
        return float(mm.group(1)) if mm else None
    except Exception:
        return None


def is_model(path):
    return os.path.splitext(path)[1].lower() in MODEL_EXTS


class Material:
    def __init__(self, name="", color=(0.8, 0.8, 0.8)):
        self.name = name
        self.color = tuple(float(c) for c in color[:3])
        self.texture = None          # uint8 (h, w, 4), first row = top of the image
        self.texture_name = ""
        self.maps = {}               # map name ("Base colour", "Normal", ...) -> uint8 (h, w, 4)
        self.missing = {}            # map name -> the file the model asks for but that was not found
        self.found_by = {}           # map name -> how it was found when not where the model said


class Mesh:
    def __init__(self, name, positions, normals, uvs, indices, material):
        self.name = name
        self.positions = np.ascontiguousarray(positions, np.float32)
        self.normals = np.ascontiguousarray(normals, np.float32)
        self.uvs = None if uvs is None else np.ascontiguousarray(uvs, np.float32)
        self.uv_list = [self.uvs] if self.uvs is not None else []     # all UV sets (first = uvs)
        self.indices = np.ascontiguousarray(indices, np.uint32)
        self.material = material     # index into Model.materials
        self.edges = None            # float32 (n*2, 3): feature edges (outline + creases), for X-Ray


class Model:
    def __init__(self, path):
        self.path = path
        self.meshes = []
        self.materials = []
        self.up_axis = "Y"
        self.units = ""          # label, e.g. "cm"
        self.mpu = None          # metres per file unit, None = the file does not say
        self.units_source = ""
        self.format = ""
        self.warnings = []
        self.skeleton = None     # anim3d.Skeleton when the file has animation
        self.anim_skipped = 0    # takes in the file that were not read (opened as Still)
        self.load_ms = 0.0
        self.bmin = np.zeros(3, np.float32)
        self.bmax = np.ones(3, np.float32)

    def finish(self):
        if self.meshes:
            allp = np.concatenate([m.positions for m in self.meshes])
            self.bmin, self.bmax = allp.min(axis=0), allp.max(axis=0)

    @property
    def n_vertices(self):
        return sum(len(m.positions) for m in self.meshes)

    @property
    def n_triangles(self):
        return sum(len(m.indices) // 3 for m in self.meshes)

    @property
    def n_textures(self):
        return len({id(t) for m in self.materials for t in list(m.maps.values()) + [m.texture] if t is not None})

    @property
    def map_names(self):
        """Texture map kinds present in the model, in the usual order."""
        have = {n for m in self.materials for n in m.maps}
        return [n for n in MAP_ORDER if n in have] + sorted(have - set(MAP_ORDER))


# ---------------------------------------------------------------- helpers
def feature_edges(pos, idx, angle_deg=25.0, ids=False):
    """Line segments of the visible 'design' edges: open borders and creases sharper than
    angle_deg. Triangle diagonals on flat or smooth areas are left out."""
    tri = idx.reshape(-1, 3)
    if len(tri) == 0:
        return np.zeros(0, np.int64) if ids else np.zeros((0, 3), np.float32)
    # weld vertices by position (files often split vertices at UV / normal seams)
    span = float(np.ptp(pos, axis=0).max()) or 1.0
    q = np.ascontiguousarray(np.round(pos / (span * 1e-6)).astype(np.int64))
    _, weld = np.unique(q.view(np.dtype((np.void, 24))).reshape(-1), return_inverse=True)
    weld = weld.reshape(-1)
    t = weld[tri]
    a, b, c = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    fn = np.cross(b - a, c - a)
    ln = np.linalg.norm(fn, axis=1, keepdims=True)
    good = ln[:, 0] > 0
    fn = fn / np.maximum(ln, 1e-30)
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    ev = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])      # original ids for positions
    face = np.tile(np.arange(len(tri)), 3)
    keep = np.tile(good, 3) & (e[:, 0] != e[:, 1])
    e, ev, face = e[keep], ev[keep], face[keep]
    e = np.sort(e, axis=1)
    key = e[:, 0].astype(np.int64) * (int(e.max()) + 1) + e[:, 1]
    order = np.argsort(key, kind="stable")
    key, ev, face = key[order], ev[order], face[order]
    same_next = key[1:] == key[:-1]
    starts = np.concatenate([[True], ~same_next])
    group = np.cumsum(starts) - 1
    count = np.bincount(group)
    first = np.nonzero(starts)[0]
    cnt = count
    sel = cnt != 2                                                   # borders and non-manifold edges
    two = np.nonzero(cnt == 2)[0]
    f1, f2 = face[first[two]], face[first[two] + 1]
    crease = np.einsum("ij,ij->i", fn[f1], fn[f2]) < np.cos(np.radians(angle_deg))
    sel[two[crease]] = True
    pick = first[sel]
    seg = ev[pick]
    if ids:                                   # the vertex ids of the segments (an animated mesh re-uses them)
        return seg.reshape(-1)
    return np.ascontiguousarray(pos[seg.reshape(-1)], np.float32)



def _smooth_normals(pos, idx):
    n = np.zeros_like(pos)
    tri = idx.reshape(-1, 3)
    a, b, c = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    fn = np.cross(b - a, c - a)                 # area weighted
    for k in range(3):
        np.add.at(n, tri[:, k], fn)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    ln[ln == 0] = 1
    return n / ln


AUTO_SMOOTH_DEG = 30.0      # files without normals: edges sharper than this stay hard (like "Auto Smooth")


def auto_smooth(pos, idx, angle_deg=AUTO_SMOOTH_DEG):
    """Normals for a mesh whose file has none: smooth across edges flatter than angle_deg, hard across sharper
    ones (hard-surface models keep their real shape). Returns (vertex map, normals, new indices): vertices are
    split where a hard edge needs two normals."""
    P = np.asarray(pos, np.float64)
    T = np.asarray(idx, np.int64).reshape(-1, 3)
    if not len(T):
        return np.arange(len(P)), _smooth_normals(pos, idx), np.asarray(idx, np.uint32)
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    cr = np.cross(b - a, c - a)
    fn = cr / np.maximum(np.linalg.norm(cr, axis=1, keepdims=True), 1e-30)
    # corner angles as weights (an even fan does not lean towards its small faces)
    def ang(u, v):
        uu = u / np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1e-30)
        vv = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-30)
        return np.arccos(np.clip((uu * vv).sum(1), -1, 1))
    w = np.stack([ang(b - a, c - a), ang(c - b, a - b), ang(a - c, b - c)], 1).reshape(-1)
    span = float(np.ptp(P, axis=0).max()) if len(P) else 1.0
    key = np.round(P / max(span * 1e-7, 1e-12)).astype(np.int64)
    _u, wid = np.unique(key, axis=0, return_inverse=True)
    wid = wid.reshape(-1)
    cv = wid[T].reshape(-1)                            # welded vertex of every corner
    cf = np.repeat(np.arange(len(T)), 3)               # its face
    order = np.argsort(cv, kind="stable")
    starts = np.flatnonzero(np.r_[True, cv[order][1:] != cv[order][:-1]])
    sizes = np.diff(np.r_[starts, len(order)])
    cos_lim = float(np.cos(np.radians(angle_deg)))
    cn = np.zeros((len(cv), 3))
    for s in np.unique(sizes):                         # groups of the same size together
        g = starts[sizes == s]
        M = order[g[:, None] + np.arange(s)[None, :]]  # (groups, s) corner indices
        N = fn[cf[M]]                                  # (groups, s, 3)
        Wt = w[M][..., None]
        d = np.einsum("gik,gjk->gij", N, N) >= cos_lim  # which neighbours a corner smooths with
        cn[M] = np.einsum("gij,gjk->gik", d.astype(np.float64), N * Wt)
    cn /= np.maximum(np.linalg.norm(cn, axis=1, keepdims=True), 1e-30)
    q = np.round(cn * 1e4).astype(np.int64)
    k2 = np.concatenate([T.reshape(-1, 1), q], 1)
    uk, first, inv = np.unique(k2, axis=0, return_index=True, return_inverse=True)
    vmap = T.reshape(-1)[first]
    return vmap, cn[first].astype(np.float32), inv.reshape(-1).astype(np.uint32)


def _decode_image_bytes(data):
    """PNG/JPG/... bytes -> uint8 RGBA (top row first)."""
    from PySide6 import QtGui
    img = QtGui.QImage.fromData(data)
    if img.isNull():
        return None
    return _qimage_to_rgba(img)


def _qimage_to_rgba(img):
    from PySide6 import QtGui
    img = img.convertToFormat(QtGui.QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    arr = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes())
    arr = arr.reshape(h, img.bytesPerLine())[:, :w * 4].reshape(h, w, 4)
    return _limit_size(arr.copy())


def _limit_size(arr):
    h, w = arr.shape[:2]
    f = 1
    while max(h, w) // f > MAX_TEXTURE:
        f *= 2
    if f > 1:
        arr = np.ascontiguousarray(arr[::f, ::f])
    return arr


TEXTURE_SOURCES = {}          # id(texture array) -> (file it was read from, shape), for exporting


def texture_source(img):
    """The file a texture array was read from (None for embedded or generated textures)."""
    if img is None:
        return None
    s = TEXTURE_SOURCES.get(id(img))
    return s[0] if s and s[1] == img.shape and os.path.isfile(s[0]) else None


def _load_image_file(path):
    img = _load_image_file_raw(path)
    if img is not None:
        TEXTURE_SOURCES[id(img)] = (path, img.shape)
    return img


def _load_image_file_raw(path):
    if not path or not os.path.isfile(path):
        return None
    if oiio is not None:
        try:
            inp = oiio.ImageInput.open(path)
            if inp is not None:
                spec = inp.spec()
                nch = min(spec.nchannels, 4)
                px = inp.read_image(0, 0, 0, nch, oiio.FLOAT)
                inp.close()
                if px is not None:
                    px = np.asarray(px, np.float32)
                    if px.ndim == 2:
                        px = px[:, :, None]
                    if spec.format in (oiio.HALF, oiio.FLOAT):     # linear HDR texture -> sRGB-ish
                        px = np.clip(px, 0, 1) ** (1 / 2.2)
                    px = np.clip(px * 255 + 0.5, 0, 255).astype(np.uint8)
                    if px.shape[2] == 1:
                        px = np.repeat(px, 3, axis=2)
                    if px.shape[2] == 2:
                        px = np.concatenate([np.repeat(px[:, :, :1], 3, axis=2), px[:, :, 1:]], axis=2)
                    if px.shape[2] == 3:
                        px = np.concatenate([px, np.full(px.shape[:2] + (1,), 255, np.uint8)], axis=2)
                    return _limit_size(np.ascontiguousarray(px))
        except Exception:
            pass
    try:
        with open(path, "rb") as f:
            return _decode_image_bytes(f.read())
    except Exception:
        return None


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".exr", ".bmp", ".dds", ".webp", ".psd", ".hdr")
EXTRA_TEXTURE_DIRS = []             # folders the user pointed to (Textures ▸ Look in folder…), remembered
_DIR_INDEX = {}


def _image_index(folder, depth=3, limit=20000):
    """{lower-case file name without extension: [paths]} of the pictures in a folder and its subfolders."""
    folder = os.path.normpath(folder)
    if folder in _DIR_INDEX:
        return _DIR_INDEX[folder]
    idx, n = {}, 0
    base_depth = folder.rstrip(os.sep).count(os.sep)
    try:
        for root, dirs, files in os.walk(folder):
            if root.count(os.sep) - base_depth >= depth:
                dirs[:] = []
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in ("venv", "node_modules", "__pycache__")]
            for f in files:
                stem, ext = os.path.splitext(f)
                if ext.lower() in IMAGE_EXTS:
                    idx.setdefault(stem.lower(), []).append(os.path.join(root, f))
                    n += 1
            if n > limit:
                break
    except OSError:
        pass
    _DIR_INDEX[folder] = idx
    return idx


def _TEXSRC(img):
    s = TEXTURE_SOURCES.get(id(img))
    return s[0] if s else None


def forget_texture_index():
    _DIR_INDEX.clear()


def find_texture_file(model_dir, ref, how=None):
    """Find a texture referenced by a model file (paths are often absolute, from another PC, or the
    picture was converted to another format). how (a list) gets a word on how it was found."""
    ref = ref.replace("\\", "/").strip()
    if not ref:
        return None
    cands = [ref, os.path.join(model_dir, ref)]
    base = os.path.basename(ref)
    for sub in ("", "textures", "Textures", "tex", "maps", "images", "../textures", "../Textures"):
        cands.append(os.path.join(model_dir, sub, base))
    for c in cands:
        c = os.path.normpath(c)
        if os.path.isfile(c):
            return c
    # the same name – with any picture extension, in the model's folder tree, its parent, or folders shown
    stem = os.path.splitext(base)[0].lower()
    ext = os.path.splitext(base)[1].lower()
    where = [model_dir, os.path.dirname(model_dir)] + list(EXTRA_TEXTURE_DIRS)
    for k, folder in enumerate(where):
        if not folder or not os.path.isdir(folder):
            continue
        hits = _image_index(folder, depth=3 if k != 1 else 2).get(stem)
        if hits:
            hits = sorted(hits, key=lambda p: (os.path.splitext(p)[1].lower() != ext, len(p)))
            if how is not None:
                how.append("in a folder you chose" if k >= 2 else
                           "other extension" if os.path.splitext(hits[0])[1].lower() != ext else "in a subfolder")
            return hits[0]
    return None


_find_texture_file = find_texture_file


# words in picture names that tell which map it is (the last word(s) of the name count)
MAP_WORDS = [
    ("Roughness / Metallic", ("orm", "arm", "occlusionroughnessmetallic", "aorm", "metallicroughness")),
    ("Base colour", ("basecolor", "basecolour", "base_color", "albedo", "diffuse", "diff", "color", "colour",
                     "col", "d", "bc", "alb")),
    ("Normal", ("normal", "normalgl", "normaldx", "normalmap", "nrm", "nor", "norm", "n", "nml")),
    ("Roughness", ("roughness", "rough", "rgh", "r")),
    ("Glossiness", ("glossiness", "gloss", "smoothness", "smooth", "gls")),
    ("Metallic", ("metallic", "metalness", "metal", "mtl", "m")),
    ("Occlusion", ("ao", "ambientocclusion", "occlusion", "occ")),
    ("Emissive", ("emissive", "emission", "emit", "glow", "e")),
    ("Opacity", ("opacity", "alpha", "mask", "transparency")),
    ("Bump / Height", ("height", "displacement", "disp", "bump", "h")),
    ("Specular", ("specular", "spec", "s")),
]


def map_kind_of(filename):
    """Which map a picture is by its name (T_Rock_Normal.png -> Normal), or None."""
    import re
    stem = os.path.splitext(os.path.basename(filename))[0]
    words = [w.lower() for w in re.split(r"[^A-Za-z0-9]+|(?<=[a-z])(?=[A-Z])", stem) if w]
    if not words:
        return None
    last = words[-1]
    if last.isdigit() and len(words) > 1:          # Wood_Normal_2k, …_4096
        last = words[-2]
    if last in ("1k", "2k", "4k", "8k", "16k") and len(words) > 1:
        last = words[-2]
    joined = "".join(words[-2:]) if len(words) > 1 else last
    for name, keys in MAP_WORDS:
        if last in keys or joined in keys:
            return name
    return None


def guess_maps(folder, names, depth=2, any_set=True):
    """Pictures in a folder that belong to a material, by name: {map name: path}. names: words the files
    may start with (the material's or the model's name); with none matching, a folder of one set counts
    (any_set=False: only pictures named after the material / model)."""
    idx = _image_index(folder, depth=depth)
    files = [p for paths in idx.values() for p in paths]
    want = [n.lower().replace(" ", "").replace("_", "").replace("-", "") for n in names if n]
    out_named, out_any = {}, {}
    for p in sorted(files, key=len):
        kind = map_kind_of(p)
        if not kind:
            continue
        flat = os.path.basename(p).lower().replace(" ", "").replace("_", "").replace("-", "")
        if any(w and flat.startswith(w) for w in want):
            out_named.setdefault(kind, p)
        out_any.setdefault(kind, p)
    if out_named or not any_set:
        return out_named
    # one set of maps in the folder (one picture per kind): it is this material's
    kinds = {}
    for p in files:
        k = map_kind_of(p)
        if k:
            kinds.setdefault(k, []).append(p)
    if kinds and all(len(v) == 1 for v in kinds.values()):
        return out_any
    return {}


MAP_ORDER = ["Base colour", "Normal", "Roughness / Metallic", "Roughness", "Glossiness", "Metallic", "Occlusion",
             "Emissive", "Specular", "Opacity", "Bump / Height"]
# assimp texture types -> map names (for FBX, OBJ, DAE ...)
_ASSIMP_MAPS = [((12, 1), "Base colour"), ((6,), "Normal"), ((16,), "Roughness"), ((15,), "Metallic"),
                ((17, 10), "Occlusion"), ((4, 14), "Emissive"), ((2,), "Specular"), ((8,), "Opacity"),
                ((5,), "Bump / Height")]


def _gltf_material_maps(path, images):
    """For each glTF material (in file order): (name, {map name: image index or file path})."""
    try:
        js = _gltf_json(path)
    except Exception:
        return []
    textures = js.get("textures", [])
    imgs_js = js.get("images", [])

    def src(info):
        if not isinstance(info, dict) or "index" not in info:
            return None
        try:
            t = textures[info["index"]]
        except (IndexError, TypeError):
            return None
        s = t.get("source")
        for ext in (t.get("extensions") or {}).values():      # EXT_texture_webp, KHR_texture_basisu ...
            if isinstance(ext, dict) and "source" in ext:
                s = ext["source"] if s is None else s
        if s is None or s >= len(imgs_js):
            return None
        uri = imgs_js[s].get("uri", "")
        if uri and not uri.startswith("data:"):
            from urllib.parse import unquote
            return ("file", os.path.join(os.path.dirname(path), unquote(uri)))
        return s

    out = []
    for mat in js.get("materials", []):
        pbr = mat.get("pbrMetallicRoughness", {}) or {}
        ext = mat.get("extensions", {}) or {}
        sg = ext.get("KHR_materials_pbrSpecularGlossiness", {}) or {}
        maps = {}
        for name, info in (("Base colour", pbr.get("baseColorTexture") or sg.get("diffuseTexture")),
                           ("Normal", mat.get("normalTexture")),
                           ("Roughness / Metallic", pbr.get("metallicRoughnessTexture")),
                           ("Occlusion", mat.get("occlusionTexture")),
                           ("Emissive", mat.get("emissiveTexture")),
                           ("Specular", sg.get("specularGlossinessTexture"))):
            s = src(info)
            if s is not None:
                maps[name] = s
        out.append((mat.get("name", ""), maps))
    return out


def _gltf_json(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] == b"glTF":
        ln, typ = struct.unpack_from("<II", data, 12)
        return json.loads(data[20:20 + ln].decode("utf-8"))
    return json.loads(data.decode("utf-8"))


# ---------------------------------------------------------------- glTF images
def _gltf_images(path):
    """Embedded images of a .glb/.gltf, in glTF image order (assimp names them *0, *1, ...)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
        if data[:4] == b"glTF":
            off, js, binc = 12, None, b""
            while off + 8 <= len(data):
                ln, typ = struct.unpack_from("<II", data, off)
                chunk = data[off + 8:off + 8 + ln]
                if typ == 0x4E4F534A:
                    js = json.loads(chunk.decode("utf-8"))
                elif typ == 0x004E4942:
                    binc = chunk
                off += 8 + ln
        else:
            js, binc = json.loads(data.decode("utf-8")), b""
        out = []
        for im in js.get("images", []):
            raw = None
            if "bufferView" in im:
                bv = js["bufferViews"][im["bufferView"]]
                buf = js["buffers"][bv.get("buffer", 0)]
                if "uri" in buf:
                    uri = buf["uri"]
                    if uri.startswith("data:"):
                        import base64
                        bdata = base64.b64decode(uri.split(",", 1)[1])
                    else:
                        with open(os.path.join(os.path.dirname(path), uri), "rb") as f:
                            bdata = f.read()
                else:
                    bdata = binc
                o = bv.get("byteOffset", 0)
                raw = bdata[o:o + bv["byteLength"]]
            elif im.get("uri", "").startswith("data:"):
                import base64
                raw = base64.b64decode(im["uri"].split(",", 1)[1])
            out.append(raw)
        return out
    except Exception:
        return []


# ---------------------------------------------------------------- assimp
def _load_assimp(path, model):
    if assimp_py is None:
        raise RuntimeError("assimp-py is not installed (run install.bat again)")
    ap = assimp_py
    # no PreTransformVertices: it merges every object with the same material into one mesh and loses
    # the object names – the node transforms are applied below instead
    # no GenSmoothNormals: a file without normals gets them here, smooth by angle (hard edges stay hard)
    flags = (ap.Process_Triangulate |
             ap.Process_JoinIdenticalVertices | ap.Process_SortByPType | ap.Process_FlipUVs)
    try:
        sc = ap.import_file(path, flags)
    except Exception as first_error:
        # assimp-py refuses files that also contain lines or points (splines, helpers),
        # and some FBX versions. Fall back to our own readers where we have one.
        ext = os.path.splitext(path)[1].lower()
        if ext == ".fbx":
            with open(path, "rb") as f:
                binary = f.read(21) == b"Kaydara FBX Binary  \x00"
            if binary:
                import fbxreader
                fbxreader.load(path, model, Material, Mesh, _decode_image_bytes, _load_image_file,
                               _find_texture_file)
                model.warnings.insert(0, "Loaded with the built-in FBX reader (assimp could not read this file)")
                return
        if ext == ".obj":
            sc = _import_obj_without_lines(path, flags)
            model.warnings.insert(0, "Lines and points in the OBJ were skipped")
        elif ext == ".gltf":
            # assimp does not decode %20 / %28 ... in file references (Blender writes them for
            # names with spaces or brackets): give it the geometry as a temporary GLB instead
            sc = _import_gltf_as_glb(path, flags, first_error)
        else:
            raise first_error
    model_dir = os.path.dirname(path)
    is_gltf = path.lower().endswith((".glb", ".gltf"))
    gltf_imgs = _gltf_images(path) if is_gltf else []
    gltf_mats = _gltf_material_maps(path, gltf_imgs) if is_gltf else []
    tex_cache = {}

    how_found = {}

    def load_ref(ref, mat_name):
        """A texture reference -> RGBA array (cached). glTF: image index or ("file", path)."""
        key = ref if not isinstance(ref, tuple) else ref[1]
        if key in tex_cache:
            return tex_cache[key]
        how = []
        img = None
        if isinstance(ref, int):
            if 0 <= ref < len(gltf_imgs) and gltf_imgs[ref]:
                img = _decode_image_bytes(gltf_imgs[ref])
            if img is None:
                model.warnings.append(f"Embedded texture {ref} of '{mat_name}' could not be read")
        elif isinstance(ref, tuple):
            f = ref[1] if os.path.isfile(ref[1]) else _find_texture_file(model_dir, ref[1], how)
            img = _load_image_file(f) if f else None
            if img is None:
                model.warnings.append(f"Texture not found: {os.path.basename(ref[1])}")
        elif ref.startswith("*"):
            model.warnings.append(f"Embedded texture {ref} of '{mat_name}' could not be read")
        else:
            f = _find_texture_file(model_dir, ref, how)
            img = _load_image_file(f) if f else None
            if img is None:
                model.warnings.append(f"Texture not found: {ref}")
        if how and img is not None:
            how_found[key] = how[0]
        tex_cache[key] = img
        return img

    def ref_name(ref):
        if isinstance(ref, int):
            return f"embedded image {ref}"
        if isinstance(ref, tuple):
            return os.path.basename(ref[1])
        return os.path.basename(ref.replace("\\", "/"))

    gl_by_name = {}
    for k, (n, mp) in enumerate(gltf_mats):
        gl_by_name.setdefault(n, mp)
    for mi, md in enumerate(sc.materials):
        col = md.get("COLOR_BASE") or md.get("COLOR_DIFFUSE") or [0.8, 0.8, 0.8]
        mat = Material(md.get("NAME", f"material {mi}"), col)
        refs = {}
        if is_gltf:
            # assimp numbers embedded glTF textures in its own order, not the file's image order,
            # so the maps are read from the glTF material itself
            if mat.name in gl_by_name:
                refs = dict(gl_by_name[mat.name])
            elif mi < len(gltf_mats):
                refs = dict(gltf_mats[mi][1])
        else:
            texs = md.get("TEXTURES") or {}
            for types, name in _ASSIMP_MAPS:
                for t in types:
                    if texs.get(t):
                        refs.setdefault(name, texs[t][0])
                        break
            if "Base colour" not in refs and md.get("TEXTURE_BASE"):
                refs["Base colour"] = md["TEXTURE_BASE"]
        for name in MAP_ORDER:
            if name in refs:
                img = load_ref(refs[name], mat.name)
                if img is not None:
                    mat.maps[name] = img
                    key = refs[name] if not isinstance(refs[name], tuple) else refs[name][1]
                    if key in how_found:
                        mat.found_by[name] = how_found[key]
                elif not isinstance(refs[name], int) and not str(refs[name]).startswith("*"):
                    mat.missing[name] = ref_name(refs[name]) if not isinstance(refs[name], tuple) else refs[name][1]
        if "Base colour" in refs:
            mat.texture = mat.maps.get("Base colour")
            mat.texture_name = ref_name(refs["Base colour"])
            if mat.texture is not None and len(col) >= 3 and max(col[:3]) < 0.05:
                mat.color = (1.0, 1.0, 1.0)      # black diffuse + texture: show the texture
        model.materials.append(mat)
    if not model.materials:
        model.materials.append(Material("default"))
    # materials that name no textures at all (OBJ without .mtl, downloads, AI models): pictures beside the
    # model whose names say which map they are (Model_BaseColor.png, Model_Normal.png …)
    if not any(m.maps or m.missing for m in model.materials):
        stem = os.path.splitext(os.path.basename(path))[0]
        # a set of maps named after nothing here counts only when this model is alone in its folder:
        # beside other models (or in their texture folders) it is someone else's
        try:
            others = [f for f in os.listdir(model_dir) if os.path.splitext(f)[1].lower() in MODEL_EXTS
                      and os.path.normcase(f) != os.path.normcase(os.path.basename(path))]
        except OSError:
            others = []
        for mat in model.materials:
            try:
                got = guess_maps(model_dir, [mat.name, stem] + ([""] if len(model.materials) == 1 else []), depth=2,
                                 any_set=not others)
            except Exception:                    # noqa: BLE001
                got = {}
            for kind, f in got.items():
                img = _load_image_file(f)
                if img is not None:
                    mat.maps[kind] = img
                    mat.found_by[kind] = "by its name"
            if "Base colour" in mat.maps:
                mat.texture = mat.maps["Base colour"]
                mat.texture_name = os.path.basename(_TEXSRC(mat.texture) or "")
                if max(mat.color) < 0.05:
                    mat.color = (1.0, 1.0, 1.0)
        if any(m.maps for m in model.materials):
            model.warnings.append("Textures found by their names beside the model (see Model ▸ Textures…)")

    anim_map = []                                # (model mesh, assimp mesh, node name, mirrored) for animation
    animated_file = bool(LOAD_ANIMATION and getattr(sc, "animations", None))
    for obj_name, M, mi, node_name in _node_meshes(sc):
        m = sc.meshes[mi]
        if m.num_indices != m.num_faces * 3 or m.num_vertices == 0:
            continue                             # points / lines
        pos = np.asarray(m.vertices, np.float32).reshape(-1, 3)
        idx = np.asarray(m.indices, np.uint32)
        vsplit = None
        if m.normals:
            nrm = np.asarray(m.normals, np.float32).reshape(-1, 3)
        elif animated_file:                      # the skin works on the file's vertices: no splitting
            nrm = _smooth_normals(pos, idx)
        else:
            vsplit, nrm, idx = auto_smooth(pos, idx)
            pos = np.ascontiguousarray(pos[vsplit])
            model.auto_smoothed = True
        if not np.allclose(M, np.identity(4), atol=1e-9):
            A = M[:3, :3]
            pos = (pos.astype(np.float64) @ A.T + M[:3, 3]).astype(np.float32)
            try:
                N = np.linalg.inv(A).T
            except np.linalg.LinAlgError:
                N = A
            nrm = nrm.astype(np.float64) @ N.T
            ln = np.linalg.norm(nrm, axis=1, keepdims=True)
            nrm = (nrm / np.maximum(ln, 1e-30)).astype(np.float32)
            if np.linalg.det(A) < 0:             # mirrored object: keep the faces turned outwards
                idx = idx.reshape(-1, 3)[:, ::-1].reshape(-1).copy()
        uv = None
        if m.texcoords:
            ncomp = m.num_uv_components[0] if m.num_uv_components else 2
            t = np.asarray(m.texcoords[0], np.float32).reshape(-1, max(1, ncomp))
            uv = t[:, :2] if t.shape[1] >= 2 else None
            if uv is not None and vsplit is not None:
                uv = np.ascontiguousarray(uv[vsplit])
        anim_map.append((len(model.meshes), mi, node_name, bool(np.linalg.det(M[:3, :3]) < 0)))
        me = Mesh(obj_name or m.name, pos, nrm, uv, idx, min(m.material_index, len(model.materials) - 1))
        me.node_pivot = M[:3, 3].astype(np.float64).copy()       # the object's pivot in the file
        me.node_rot = M[:3, :3].astype(np.float64).copy()        # and its axes (with any scale)
        me.uv_sets = len(m.texcoords) if m.texcoords else 0
        if uv is not None and len(m.texcoords) > 1:
            for j in range(1, len(m.texcoords)):
                try:
                    nc = m.num_uv_components[j] if m.num_uv_components and len(m.num_uv_components) > j else 2
                    tj = np.asarray(m.texcoords[j], np.float32).reshape(-1, max(1, nc))
                    if vsplit is not None:
                        tj = tj[vsplit]
                    if tj.shape[1] >= 2 and len(tj) == len(pos):
                        me.uv_list.append(np.ascontiguousarray(tj[:, :2]))
                except Exception:
                    pass
        model.meshes.append(me)
    if not LOAD_ANIMATION:
        model.anim_skipped = len(getattr(sc, "animations", None) or [])
        return
    try:
        import anim3d
        model.skeleton = anim3d.build(sc, anim_map)
        if model.skeleton is not None:
            anim3d.settle_rest(model)
    except Exception as ex:                      # noqa: BLE001 – animation is a bonus; the model still shows
        model.skeleton = None
        model.warnings.append(f"The animation could not be read: {ex}")


def _node_meshes(sc):
    """(object name, 4×4 world matrix, mesh index) for every mesh placed in the scene's node tree.
    The name is the node's (the object name in the 3D program), else the mesh's."""
    out = []
    root = getattr(sc, "root_node", None)
    if root is None:
        return [("", np.identity(4), i, "") for i in range(len(sc.meshes))]
    generic = re.compile(r"^(nodes\[\d+\]|RootNode|Scene|root|)$", re.I)

    def walk(n, parent):
        try:
            M = parent @ np.asarray(n.transformation, np.float64).reshape(4, 4)
        except Exception:
            M = parent
        name = (n.name or "").strip()
        for mi in n.mesh_indices:
            if 0 <= mi < len(sc.meshes):
                nm = name if not generic.match(name) else (sc.meshes[mi].name or "")
                out.append((nm, M, mi, n.name or ""))
        for c in n.children:
            walk(c, M)

    walk(root, np.identity(4))
    if not out:                                  # no nodes point at meshes: show them all as they are
        out = [("", np.identity(4), i, "") for i in range(len(sc.meshes))]
    return out


def _import_gltf_as_glb(path, flags, first_error):
    """Pack a .gltf and its .bin buffers into a temporary .glb (geometry only) and import that.
    Textures are read by our own code from the original file, so they are left out here."""
    import tempfile
    from urllib.parse import unquote
    import base64
    with open(path, "rb") as f:
        js = json.loads(f.read().decode("utf-8"))
    d = os.path.dirname(os.path.abspath(path))
    blob, starts = b"", []
    for buf in js.get("buffers", []):
        uri = buf.get("uri", "")
        if uri.startswith("data:"):
            data = base64.b64decode(uri.split(",", 1)[1])
        else:
            p = os.path.join(d, unquote(uri))
            if not os.path.isfile(p):
                raise RuntimeError(f"the geometry file '{unquote(uri)}' is missing next to the .gltf") from None
            with open(p, "rb") as f:
                data = f.read()
        while len(blob) % 4:
            blob += b"\0"
        starts.append(len(blob))
        blob += data[:buf.get("byteLength", len(data))]
    for bv in js.get("bufferViews", []):
        bv["byteOffset"] = bv.get("byteOffset", 0) + starts[bv.get("buffer", 0)]
        bv["buffer"] = 0
    js["buffers"] = [{"byteLength": len(blob)}]
    for k in ("images", "textures", "samplers"):
        js.pop(k, None)
    for mat in js.get("materials", []):
        for key in ("normalTexture", "occlusionTexture", "emissiveTexture"):
            mat.pop(key, None)
        pbr = mat.get("pbrMetallicRoughness") or {}
        pbr.pop("baseColorTexture", None)
        pbr.pop("metallicRoughnessTexture", None)
        mat.pop("extensions", None)
    for k in ("extensionsUsed", "extensionsRequired"):
        if k in js:
            js[k] = [e for e in js[k] if not e.startswith(("KHR_texture", "EXT_texture", "KHR_materials"))]
    jb = json.dumps(js).encode("utf-8")
    jb += b" " * ((4 - len(jb) % 4) % 4)
    while len(blob) % 4:
        blob += b"\0"
    glb = (b"glTF" + struct.pack("<II", 2, 12 + 8 + len(jb) + 8 + len(blob))
           + struct.pack("<II", len(jb), 0x4E4F534A) + jb + struct.pack("<II", len(blob), 0x004E4942) + blob)
    fd, tmp = tempfile.mkstemp(suffix=".glb")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(glb)
        return assimp_py.import_file(tmp, flags)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _import_obj_without_lines(path, flags):
    """assimp-py cannot return line/point elements: load a temporary copy of the OBJ without them."""
    import tempfile
    d = os.path.dirname(os.path.abspath(path))
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    out = []
    for ln in lines:
        s = ln.lstrip()
        if s.startswith(("l ", "p ")):
            continue
        if s.startswith("mtllib "):
            name = s[7:].strip()
            ln = "mtllib " + os.path.join(d, name).replace("\\", "/") + "\n"
        out.append(ln)
    fd, tmp = tempfile.mkstemp(suffix=".obj")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(out)
        return assimp_py.import_file(tmp, flags)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# ---------------------------------------------------------------- USD
def _usd_texture(asset_path):
    """Resolved USD asset path (may point inside a .usdz) -> RGBA uint8."""
    p = str(asset_path)
    if ".usdz[" in p:
        pkg, inner = p.split("[", 1)
        inner = inner.rstrip("]")
        with zipfile.ZipFile(pkg) as z:
            return _decode_image_bytes(z.read(inner))
    return _load_image_file(p)


def _usd_material(prim, mats, cache, model):
    try:
        mat, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
    except Exception:
        mat = None
    key = str(mat.GetPath()) if mat else None
    if key in cache:
        return cache[key]
    m = Material(mat.GetPrim().GetName() if mat else "displayColor")
    if not mat:
        try:
            dc = UsdGeom.PrimvarsAPI(prim).GetPrimvar("displayColor").Get()
            if dc is not None and len(dc):
                m.color = tuple(float(c) for c in dc[0])
        except Exception:
            pass
    else:
        try:
            shader = mat.ComputeSurfaceSource()[0]
            if shader:
                inp = shader.GetInput("diffuseColor")
                if inp:
                    if inp.HasConnectedSource():
                        src = inp.GetConnectedSource()[0]
                        tshader = UsdShade.Shader(src.GetPrim())
                        f = tshader.GetInput("file")
                        if f and f.Get() is not None:
                            ap = f.Get()
                            res = ap.resolvedPath or ap.path
                            m.texture = _usd_texture(res)
                            m.texture_name = os.path.basename(ap.path)
                            if m.texture is None:
                                model.warnings.append(f"Texture not found: {ap.path}")
                        m.color = (1.0, 1.0, 1.0)
                    else:
                        v = inp.Get()
                        if v is not None:
                            m.color = tuple(float(c) for c in v)
        except Exception as e:
            model.warnings.append(f"Material {key}: {e}")
    mats.append(m)
    cache[key] = len(mats) - 1
    return cache[key]


def _load_usd(path, model):
    if Usd is None:
        raise RuntimeError("usd-core is not installed. USD files need it: run install.bat again "
                           "(usd-core is available for Python 3.10-3.14).")
    stage = Usd.Stage.Open(path)
    if stage is None:
        raise RuntimeError("could not open the USD stage")
    up = UsdGeom.GetStageUpAxis(stage)
    model.up_axis = "Z" if up == UsdGeom.Tokens.z else "Y"
    mpu = UsdGeom.GetStageMetersPerUnit(stage)
    model.mpu = float(mpu)
    model.units_source = "from file"
    xc = UsdGeom.XformCache(Usd.TimeCode.Default())
    mat_cache = {}
    for prim in stage.Traverse():
        if not prim.IsA(UsdGeom.Mesh):
            continue
        img = UsdGeom.Imageable(prim)
        try:
            if img.ComputeVisibility() == UsdGeom.Tokens.invisible:
                continue
            if img.ComputePurpose() in (UsdGeom.Tokens.guide, UsdGeom.Tokens.proxy):
                continue
        except Exception:
            pass
        mesh = UsdGeom.Mesh(prim)
        pts = mesh.GetPointsAttr().Get()
        fvc = mesh.GetFaceVertexCountsAttr().Get()
        fvi = mesh.GetFaceVertexIndicesAttr().Get()
        if not pts or not fvc or not fvi:
            continue
        pts = np.asarray(pts, np.float32)
        fvc = np.asarray(fvc, np.int64)
        fvi = np.asarray(fvi, np.int64)
        if fvc.sum() != len(fvi) or fvi.max() >= len(pts):
            model.warnings.append(f"Bad topology in {prim.GetPath()}")
            continue
        M = np.asarray(xc.GetLocalToWorldTransform(prim), np.float64)
        wp = (pts.astype(np.float64) @ M[:3, :3] + M[3, :3]).astype(np.float32)

        # fan-triangulate every polygon, working on face-vertex "corners"
        good = fvc >= 3
        starts = np.concatenate([[0], np.cumsum(fvc)[:-1]])
        ntri = np.where(good, fvc - 2, 0)
        face_of_tri = np.repeat(np.arange(len(fvc)), ntri)
        k = np.arange(ntri.sum()) - np.repeat(np.cumsum(ntri) - ntri, ntri)
        s = starts[face_of_tri]
        corners = np.stack([s, s + k + 1, s + k + 2], axis=1).reshape(-1)

        # smooth normals on the shared points, then expanded to corners
        tri_pts = fvi[corners].astype(np.uint32)
        vn = _smooth_normals(wp, tri_pts)

        uv = None
        try:
            pv = UsdGeom.PrimvarsAPI(prim)
            for name in ("st", "UVMap", "st0", "uv", "map1"):
                p = pv.GetPrimvar(name)
                if p and p.HasValue():
                    vals = np.asarray(p.ComputeFlattened(), np.float32)
                    interp = p.GetInterpolation()
                    if interp == UsdGeom.Tokens.faceVarying and len(vals) == len(fvi):
                        uv = vals
                    elif interp in (UsdGeom.Tokens.vertex, UsdGeom.Tokens.varying) and len(vals) == len(pts):
                        uv = vals[fvi]
                    if uv is not None:
                        uv = uv[:, :2].copy()
                        uv[:, 1] = 1.0 - uv[:, 1]          # USD: origin bottom-left
                    break
        except Exception:
            uv = None

        if uv is not None:
            # one vertex per (point, UV) pair: split only where the UVs are (seams), not at every corner
            key = np.concatenate([fvi[:, None].astype(np.float64), uv.astype(np.float64)], 1)
            _uk, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
            inv = inv.reshape(-1)
            mesh_pos, mesh_nrm, mesh_uv = wp[fvi[first]], vn[fvi[first]], uv[first]
            idx = inv[corners].astype(np.uint32)
        else:
            mesh_pos, mesh_nrm, mesh_uv, idx = wp, vn, None, tri_pts
        mat_i = _usd_material(prim, model.materials, mat_cache, model)
        model.meshes.append(Mesh(prim.GetName(), mesh_pos, mesh_nrm, mesh_uv, idx, mat_i))
    if not model.materials:
        model.materials.append(Material("default"))


# ---------------------------------------------------------------- entry point
_FORMAT_NAMES = {".obj": "Wavefront OBJ", ".fbx": "Autodesk FBX", ".glb": "glTF binary (GLB)",
                 ".gltf": "glTF", ".stl": "STL", ".ply": "PLY", ".dae": "Collada", ".3ds": "3DS",
                 ".usd": "USD", ".usda": "USD (ASCII)", ".usdc": "USD (binary)", ".usdz": "USDZ"}


# texture map names by file-name ending (used when the model file does not link its textures)
_NAME_MAPS = [
    ("Base colour", ["basecolor", "base_color", "albedo", "diffuse", "diff", "color", "colour", "col"]),
    ("Normal", ["normal", "nrm", "nor", "norm"]),
    ("Roughness", ["roughness", "rough"]),
    ("Glossiness", ["glossiness", "gloss", "smoothness"]),
    ("Metallic", ["metallic", "metalness", "metal"]),
    ("Occlusion", ["ambientocclusion", "occlusion", "ao"]),
    ("Opacity", ["opacity", "alpha"]),
    ("Bump / Height", ["displacement", "height", "disp", "bump"]),
]
_IMG_EXTS = (".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".exr", ".bmp", ".webp")


def _textures_by_name(path):
    """{map name: file} for images next to the model (or in textures/) named like the model:
    Rock_Low.fbx -> Rock_Low_4K_BaseColor.jpg, Rock_Normal.png ..."""
    import re
    d = os.path.dirname(os.path.abspath(path))
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    bases = {stem, re.sub(r"[_\-. ]?(low|high|mid|lod\d+)$", "", stem)}
    bases = {b for b in bases if len(b) >= 3}
    files = []
    for sub in ("", "textures", "Textures", "tex", "maps"):
        dd = os.path.join(d, sub)
        if os.path.isdir(dd):
            files += [os.path.join(dd, n) for n in os.listdir(dd) if n.lower().endswith(_IMG_EXTS)]
    found = {}
    for f in files:
        s = os.path.splitext(os.path.basename(f))[0].lower()
        if not any(s.startswith(b) for b in bases):
            continue
        tokens = [t for t in re.split(r"[_\-. ]+", s) if t]
        while tokens and tokens[-1] in ("gl", "dx", "opengl", "directx"):
            tokens.pop()
        if not tokens:
            continue
        last = tokens[-1]
        res = 0
        for t in tokens:
            mres = re.fullmatch(r"(\d+)k", t)
            if mres:
                res = int(mres.group(1))
        for name, words in _NAME_MAPS:
            if last in words or (len(tokens) >= 2 and tokens[-2] + last in words):
                # prefer the highest resolution (8K > 4K > 1K) and PNG over JPEG on a tie
                score = (res, 0 if f.lower().endswith((".jpg", ".jpeg")) else 1)
                if name not in found or score > found[name][0]:
                    found[name] = (score, f)
                break
    return {n: v[1] for n, v in found.items()}


def _link_textures_by_name(path, model):
    if any(mat.maps or mat.texture is not None for mat in model.materials):
        return
    if not any(me.uvs is not None for me in model.meshes):
        return
    files = _textures_by_name(path)
    maps = {}
    for name in MAP_ORDER:
        if name in files:
            img = _load_image_file(files[name])
            if img is not None:
                maps[name] = img
    if not maps:
        return
    for mat in model.materials:
        mat.maps = dict(maps)
        mat.texture = maps.get("Base colour")
        if mat.texture is not None:
            mat.color = (1.0, 1.0, 1.0)
            mat.texture_name = os.path.basename(files["Base colour"])
    model.warnings.append("The file does not link its textures – found by file name: "
                          + ", ".join(os.path.basename(files[n]) for n in maps))


def load_model(path):
    if os.path.splitext(path)[1].lower() == SCENE_EXT:
        import scene3d
        return scene3d.load(path)
    t0 = time.perf_counter()
    model = Model(path)
    ext = os.path.splitext(path)[1].lower()
    model.format = _FORMAT_NAMES.get(ext, ext)
    if ext in USD_EXTS:
        _load_usd(path, model)
    else:
        _load_assimp(path, model)
    if not model.meshes:
        raise RuntimeError("no triangle meshes found in this file")
    if model.mpu is None:
        if ext in (".glb", ".gltf"):
            model.mpu, model.units_source = 1.0, "glTF standard: metres"
        elif ext == ".fbx":
            usf = _fbx_unit_scale(path)
            if usf:
                model.mpu, model.units_source = usf * 0.01, "from file"
        elif ext == ".dae":
            u = _dae_unit(path)
            if u:
                model.mpu, model.units_source = u, "from file"
    model.units = unit_label(model.mpu)
    _link_textures_by_name(path, model)
    # drop materials no mesh uses (e.g. the default material assimp adds to glTF files)
    used = sorted({me.material for me in model.meshes})
    if used and len(used) < len(model.materials):
        remap = {old: new for new, old in enumerate(used)}
        model.materials = [model.materials[i] for i in used]
        for me in model.meshes:
            me.material = remap[me.material]
    for mat in model.materials:
        if mat.texture is not None and "Base colour" not in mat.maps:
            mat.maps = {"Base colour": mat.texture, **mat.maps}
    for mesh in model.meshes:
        try:
            mesh.edges = feature_edges(mesh.positions, mesh.indices)
        except Exception:
            mesh.edges = None
    model.finish()
    model.load_ms = (time.perf_counter() - t0) * 1000
    return model
