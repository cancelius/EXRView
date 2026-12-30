"""Animated FBX export: the skeleton (LimbNodes), the skinned meshes (Skin + Clusters, Bind Pose) and the takes
(one Animation Stack each, keys on every frame) – with the safe changes made in EXR View (textures, materials,
objects left out, face fixes that keep every vertex).

The file's axes / units are turned into the chosen FBX ones (Z up cm for 3ds Max / Unreal, Z up m for
Blender, ...) by changing every transform the same way (C · M · C⁻¹), so no extra root node is added and the
importer has nothing to convert. Rotations are written as Euler angles (XYZ) per frame, kept continuous, so
the motion between keys matches what EXR View shows."""
import os

import numpy as np

import anim3d
import model_export as mx

KTIME = 46186158000                      # FBX time units per second
TIME_MODES = {120: 1, 100: 2, 60: 3, 50: 4, 48: 5, 30: 6, 25: 10, 24: 11, 1000: 12, 96: 15, 72: 16}


def _euler_cont(R, prev):
    """XYZ Euler degrees of R, the one of its two forms (± 360° steps) closest to prev."""
    a, b, c = mx._euler_xyz(R)
    cands = [np.array([a, b, c]), np.array([a + 180.0, 180.0 - b, c + 180.0])]
    if prev is None:
        e = cands[0]
        return e
    best, bd = None, None
    for e in cands:
        e = e + 360.0 * np.round((prev - e) / 360.0)
        d = float(np.abs(e - prev).sum())
        if bd is None or d < bd:
            best, bd = e, d
    return best


def _local_at(sk, an, i, t):
    L = sk.rest[i]
    if an is None or i not in an.channels:
        return L
    pt, pv, rt, rv, st, sv = an.channels[i]
    p0, q0, s0 = anim3d._decompose(L)
    p = anim3d._interp(pt, pv, t)
    q = anim3d._slerp(rt, rv, t)
    s = anim3d._interp(st, sv, t)
    return anim3d._trs(p0 if p is None else p, q0 if q is None else q, s0 if s is None else s)


def _trs_euler(M, prev=None):
    """(translation, Euler XYZ degrees, scale) of a 4×4."""
    p = M[:3, 3].copy()
    s = np.linalg.norm(M[:3, :3], axis=0)
    R = M[:3, :3] / np.maximum(s[None, :], 1e-12)
    if np.linalg.det(R) < 0:                 # mirrored: put the flip into the scale
        s[0], R[:, 0] = -s[0], -R[:, 0]
    return p, _euler_cont(R, prev), s


def _colmajor(M):
    return np.asarray(M, np.float64).T.reshape(-1)


def write(path, model, objs, z_up, mpu, fbx_z_up=True, fbx_metres=False, takes=None, binary=True, keep_time=False):
    """takes: None = every take whole; or [(take index, t0, t1)] (seconds). Returns the number of takes.
    keep_time: an In – Out part keeps its times (its frame numbers), instead of starting at 0."""
    import fbx_bin
    sk = model.skeleton
    fmt, ifmt = mx._fmt, mx._ifmt
    cm = (mpu or 0.01) * (1.0 if fbx_metres else 100.0)
    conv = mx._axis_fn(z_up, fbx_z_up, cm)
    conv_n = mx._axis_fn(z_up, fbx_z_up, 1.0)
    C = np.identity(4)
    C[:3, :3] = conv(np.identity(3)).T                # column vectors: v' = A v
    Ci = np.linalg.inv(C)
    folder = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    tex = mx.Textures(os.path.join(folder, stem + "_textures"), folder)
    uid = [200000]

    def new_id():
        uid[0] += 1
        return uid[0]

    def q(s):
        return str(s).replace('"', "'")

    G_rest = anim3d.globals_at(sk, None, 0.0)

    # ---- which meshes: skinned ones of the objects chosen, with every vertex still there
    parts = []                                          # (mesh, skin, Gm)
    statics = []                                        # (mesh, obj): still parts (simple meshes, props)
    for obj in objs:
        for me in obj.meshes:
            try:
                mi = next(k for k, m_ in enumerate(model.meshes) if m_ is me)
            except StopIteration:
                continue
            skin = sk.skins.get(mi)
            if skin is None:
                statics.append((me, obj))
                continue
            if len(skin.bind_pos) != len(me.positions):
                continue
            nd = getattr(skin, "node", -1)
            Gm = G_rest[nd] if nd is not None and 0 <= nd < len(G_rest) else np.identity(4)
            parts.append((me, skin, obj, Gm))
    if not parts:
        raise RuntimeError("nothing to write – no skinned meshes among the objects chosen")

    # ---- which nodes: the joints used and everything above them
    used = set()
    for _me, skin, _o, _g in parts:
        used.update(int(j) for j in skin.joints)
    need = set()
    for j in used:
        p = j
        while p >= 0 and p not in need:
            need.add(p)
            p = sk.parent[p]
    if 0 in need and 0 not in used and np.allclose(sk.rest[0], np.identity(4), atol=1e-9):
        need.discard(0)                                 # assimp's own scene root: FBX has its root already
    limb = set(used)
    for j in used:                                      # nodes between two joints are bones too
        p = sk.parent[j]
        chain = []
        while p >= 0 and p in need:
            if p in used:
                limb.update(chain)
                break
            chain.append(p)
            p = sk.parent[p]
    # the node holding the skeleton (the Null above its top bone): nodes above it are folded into it unless
    # they move – some programs (Blender) misplace skinned meshes under a chain of turned Nulls
    def _wp(i):
        p = sk.parent[i]
        while p >= 0 and p not in need:
            p = sk.parent[p]
        return p
    def _root(i):
        while sk.parent[i] >= 0:
            i = sk.parent[i]
        return i

    def _arm_of(joints):
        """The node holding the skeleton these joints belong to, and the nodes above it."""
        top = min(joints)
        while _wp(top) in limb:
            top = _wp(top)
        if _wp(top) < 0:
            return None, []
        a_ = _wp(top)
        above, p = [], _wp(a_)
        while p >= 0:
            above.append(p)
            p = _wp(p)
        return a_, above
    # one armature per skeleton tree (a merged model can hold two characters)
    part_arm = {}
    trees = {}
    for k, (_me, skin, _o, _g) in enumerate(parts):
        trees.setdefault(_root(int(min(skin.joints))), []).append(k)
    drop = set()
    for _r, ks in trees.items():
        js = {int(j) for k in ks for j in parts[k][1].joints}
        a_, above = _arm_of(js)
        for k in ks:
            part_arm[k] = a_
        if a_ is not None and not any(x in an.channels for an in sk.anims for x in above):
            drop.update(above)
    keep_nodes = {a_ for a_ in part_arm.values() if a_ is not None}
    need.difference_update(drop - keep_nodes)
    order = [i for i in range(len(sk.names)) if i in need]
    node_names = set()
    model_id, attr_id = {}, {}
    for i in order:
        model_id[i], attr_id[i] = new_id(), new_id()

    def nname(i):
        return q(sk.names[i] or f"node{i}")

    for i in order:
        node_names.add(nname(i))

    def conj(M):
        return C @ M @ Ci

    def written_parent(i):
        p = sk.parent[i]
        while p >= 0 and p not in need:
            p = sk.parent[p]
        return p

    def local_written(i, G):
        """Local transform of node i under its written parent, from globals G (file space)."""
        p = written_parent(i)
        return np.linalg.inv(G[p]) @ G[i] if p >= 0 else G[i]

    conns, attrs = [], []
    mods, geos, defs_, poses = [], [], [], []
    mat_s, tex_s, vid_s = [], [], []
    mat_ids, tex_ids = {}, {}

    # ---- skeleton models
    for i in order:
        L = conj(local_written(i, G_rest))
        p, e, s = _trs_euler(L)
        kind = "LimbNode" if i in limb else "Null"
        mods += [f'\tModel: {model_id[i]}, "Model::{nname(i)}", "{kind}" {{', "\t\tVersion: 232",
                 "\t\tProperties70:  {",
                 '\t\t\tP: "RotationActive", "bool", "", "",1',
                 '\t\t\tP: "InheritType", "enum", "", "",1',
                 '\t\t\tP: "Lcl Translation", "Lcl Translation", "", "A",' + fmt(p, 9),
                 '\t\t\tP: "Lcl Rotation", "Lcl Rotation", "", "A",' + fmt(e, 9),
                 '\t\t\tP: "Lcl Scaling", "Lcl Scaling", "", "A",' + fmt(s, 9),
                 "\t\t}", "\t\tShading: T", '\t\tCulling: "CullingOff"', "\t}"]
        if kind == "LimbNode":
            attrs += [f'\tNodeAttribute: {attr_id[i]}, "NodeAttribute::{nname(i)}", "LimbNode" {{',
                      "\t\tProperties70:  {", '\t\t\tP: "Size", "double", "Number", "",1', "\t\t}",
                      '\t\tTypeFlags: "Skeleton"', "\t}"]
        else:
            attrs += [f'\tNodeAttribute: {attr_id[i]}, "NodeAttribute::{nname(i)}", "Null" {{',
                      '\t\tTypeFlags: "Null"', "\t}"]
        conns.append(f'\tC: "OO",{attr_id[i]},{model_id[i]}')
        wp = written_parent(i)
        conns.append(f'\tC: "OO",{model_id[i]},{model_id[wp] if wp >= 0 else 0}')

    # ---- materials (as the still FBX export)
    def material(mi):
        if mi in mat_ids:
            return mat_ids[mi]
        mat = model.materials[mi]
        mid = mat_ids[mi] = new_id()
        mname = q(mat.name or f"material_{mi}")
        mat_s.extend([f'\tMaterial: {mid}, "Material::{mname}", "" {{', "\t\tVersion: 102",
                      '\t\tShadingModel: "phong"', "\t\tMultiLayer: 0", "\t\tProperties70:  {",
                      '\t\t\tP: "DiffuseColor", "Color", "", "A",%s' % fmt(mat.color),
                      '\t\t\tP: "Diffuse", "Vector3D", "Vector", "",%s' % fmt(mat.color), "\t\t}", "\t}"])
        for k, img in mx._mat_maps(mat).items():
            slot = {"base": "DiffuseColor", "normal": "NormalMap", "rough": "ShininessExponent",
                    "metal": "ReflectionFactor", "ao": "AmbientColor", "emissive": "EmissiveColor",
                    "opacity": "TransparentColor", "orm": None}.get(mx.MAP_KEYS[k])
            if not slot:
                continue
            if id(img) not in tex_ids:
                absp, rel = tex.file(img, f"{mat.name}_{mx.MAP_KEYS[k]}")
                tid, vid = new_id(), new_id()
                tex_ids[id(img)] = tid
                tn = q(os.path.basename(absp))
                ap = absp.replace("\\", "/")
                vid_s.extend([f'\tVideo: {vid}, "Video::{tn}", "Clip" {{', '\t\tType: "Clip"',
                              "\t\tProperties70:  {", f'\t\t\tP: "Path", "KString", "XRefUrl", "", "{ap}"', "\t\t}",
                              f'\t\tFileName: "{ap}"', f'\t\tRelativeFilename: "{rel}"', "\t}"])
                tex_s.extend([f'\tTexture: {tid}, "Texture::{tn}", "" {{', '\t\tType: "TextureVideoClip"',
                              "\t\tVersion: 202", f'\t\tTextureName: "Texture::{tn}"', f'\t\tMedia: "Video::{tn}"',
                              f'\t\tFileName: "{ap}"', f'\t\tRelativeFilename: "{rel}"', "\t}"])
                conns.append(f'\tC: "OO",{vid},{tid}')
            conns.append(f'\tC: "OP",{tex_ids[id(img)]},{mid}, "{slot}"')
        return mid

    # ---- meshes, skins, clusters
    # the meshes sit beside the skeleton, under the node that holds it (as rigged files have them); their
    # points stay in world space, so their own transform undoes that node's
    pose_nodes = []                                     # (model id, global matrix)
    bone_link = {}                                      # node -> TransformLink (converted)
    used_mesh_names = set()
    for k_part, (me, skin, obj, Gm) in enumerate(parts):
        arm = part_arm.get(k_part)
        mesh_trs = _trs_euler(np.linalg.inv(conj(G_rest[arm]))) if arm is not None else \
            (np.zeros(3), np.zeros(3), np.ones(3))
        g, mo, skd = new_id(), new_id(), new_id()
        P = (Gm[:3, :3] @ skin.bind_pos.T).T + Gm[:3, 3]
        Nn = (np.linalg.inv(Gm[:3, :3]).T @ skin.bind_nrm.T).T
        P = conv(P)
        Nn = conv_n(Nn)
        Nn /= np.maximum(np.linalg.norm(Nn, axis=1, keepdims=True), 1e-12)
        T = me.indices.reshape(-1, 3).astype(np.int64)
        # one control point per position (and the same weights): the mesh comes in connected, not cut at
        # every UV seam / hard edge; normals and UVs stay per corner
        jw = skin.jw.astype(np.float64)
        jw = jw / np.maximum(jw.sum(1, keepdims=True), 1e-12)
        jj = np.where(jw > 0, skin.jidx, -1)
        order4 = np.argsort(jj, axis=1)
        key = np.concatenate([P, np.take_along_axis(jj, order4, 1).astype(np.float64),
                              np.round(np.take_along_axis(jw, order4, 1), 6)], 1)
        _kw, pidx = mx.weld(key)
        first = np.zeros(int(pidx.max()) + 1 if len(pidx) else 0, np.int64)
        first[pidx[::-1]] = np.arange(len(pidx))[::-1]     # the first vertex of each control point
        P = P[first]
        Nn = Nn[T].reshape(-1, 3)
        pvi = pidx[T].copy()
        pvi[:, 2] = -pvi[:, 2] - 1
        nm = q(me.name or obj.name or "mesh")
        while nm in node_names or nm in used_mesh_names:
            nm += "_mesh"
        used_mesh_names.add(nm)
        U = []
        for uv in (getattr(me, "uv_list", []) or []):
            uv = uv.astype(np.float64).copy()
            uv[:, 1] = 1.0 - uv[:, 1]
            U.append(uv)
        s = [f'\tGeometry: {g}, "Geometry::{nm}", "Mesh" {{',
             f"\t\tVertices: *{P.size} {{\n\t\t\ta: {fmt(P)}\n\t\t}}",
             f"\t\tPolygonVertexIndex: *{pvi.size} {{\n\t\t\ta: {ifmt(pvi)}\n\t\t}}",
             "\t\tGeometryVersion: 124",
             "\t\tLayerElementNormal: 0 {", "\t\t\tVersion: 101", '\t\t\tName: ""',
             '\t\t\tMappingInformationType: "ByPolygonVertex"', '\t\t\tReferenceInformationType: "Direct"',
             f"\t\t\tNormals: *{Nn.size} {{\n\t\t\t\ta: {fmt(Nn, 6)}\n\t\t\t}}", "\t\t}"]
        for k, uv in enumerate(U):
            s += [f"\t\tLayerElementUV: {k} {{", "\t\t\tVersion: 101",
                  f'\t\t\tName: "UVMap{"" if k == 0 else k + 1}"',
                  '\t\t\tMappingInformationType: "ByPolygonVertex"', '\t\t\tReferenceInformationType: "IndexToDirect"',
                  f"\t\t\tUV: *{uv.size} {{\n\t\t\t\ta: {fmt(uv)}\n\t\t\t}}",
                  f"\t\t\tUVIndex: *{T.size} {{\n\t\t\t\ta: {ifmt(T)}\n\t\t\t}}", "\t\t}"]
        s += ["\t\tLayerElementMaterial: 0 {", "\t\t\tVersion: 101", '\t\t\tName: ""',
              '\t\t\tMappingInformationType: "AllSame"', '\t\t\tReferenceInformationType: "IndexToDirect"',
              "\t\t\tMaterials: *1 {\n\t\t\t\ta: 0\n\t\t\t}", "\t\t}"]
        for k in range(max(1, len(U))):
            s += [f"\t\tLayer: {k} {{", "\t\t\tVersion: 100"]
            if k == 0:
                s += ['\t\t\tLayerElement:  {\n\t\t\t\tType: "LayerElementNormal"\n\t\t\t\tTypedIndex: 0\n\t\t\t}',
                      '\t\t\tLayerElement:  {\n\t\t\t\tType: "LayerElementMaterial"\n\t\t\t\tTypedIndex: 0\n\t\t\t}']
            if U:
                s += [f'\t\t\tLayerElement:  {{\n\t\t\t\tType: "LayerElementUV"\n\t\t\t\tTypedIndex: {k}\n\t\t\t}}']
            s += ["\t\t}"]
        s += ["\t}"]
        geos += s
        mods += [f'\tModel: {mo}, "Model::{nm}", "Mesh" {{', "\t\tVersion: 232", "\t\tProperties70:  {",
                 '\t\t\tP: "Lcl Translation", "Lcl Translation", "", "A",' + fmt(mesh_trs[0], 9),
                 '\t\t\tP: "Lcl Rotation", "Lcl Rotation", "", "A",' + fmt(mesh_trs[1], 9),
                 '\t\t\tP: "Lcl Scaling", "Lcl Scaling", "", "A",' + fmt(mesh_trs[2], 9),
                 '\t\t\tP: "DefaultAttributeIndex", "int", "Integer", "",0', "\t\t}",
                 "\t\tShading: T", '\t\tCulling: "CullingOff"', "\t}"]
        conns += [f'\tC: "OO",{mo},{model_id[arm] if arm is not None else 0}', f'\tC: "OO",{g},{mo}']
        if me.material is not None and me.material < len(model.materials):
            conns.append(f'\tC: "OO",{material(me.material)},{mo}')
        pose_nodes.append((mo, np.identity(4)))
        defs_ += [f'\tDeformer: {skd}, "Deformer::{nm}", "Skin" {{', "\t\tVersion: 101",
                  "\t\tLink_DeformAcuracy: 50", "\t}"]
        conns.append(f'\tC: "OO",{skd},{g}')
        jw_c, ji_c = jw[first], skin.jidx[first]         # per control point
        Gm_inv = np.linalg.inv(Gm)
        for b, node in enumerate(skin.joints):
            node = int(node)
            sel = (ji_c == b) & (jw_c > 0)
            vids, ks = np.nonzero(sel)
            if node not in model_id:
                continue
            O = conj(np.asarray(skin.offsets[b], np.float64) @ Gm_inv)    # mesh (= world here) -> bone
            O[3] = (0, 0, 0, 1)
            link = np.linalg.inv(O)
            bone_link.setdefault(node, link)
            cl = new_id()
            ws = jw_c[vids, ks]
            defs_ += [f'\tDeformer: {cl}, "SubDeformer::{nname(node)}", "Cluster" {{', "\t\tVersion: 100",
                      '\t\tUserData: "", ""',
                      f"\t\tIndexes: *{len(vids)} {{\n\t\t\ta: {ifmt(vids)}\n\t\t}}",
                      f"\t\tWeights: *{len(ws)} {{\n\t\t\ta: {fmt(ws, 8)}\n\t\t}}",
                      f"\t\tTransform: *16 {{\n\t\t\ta: {fmt(_colmajor(O), 12)}\n\t\t}}",
                      f"\t\tTransformLink: *16 {{\n\t\t\ta: {fmt(_colmajor(link), 12)}\n\t\t}}", "\t}"]
            conns += [f'\tC: "OO",{cl},{skd}', f'\tC: "OO",{model_id[node]},{cl}']

    # ---- still parts (simple meshes, props): plain meshes in world space under the scene root
    for me, obj in statics:
        g, mo = new_id(), new_id()
        P = conv(me.positions.astype(np.float64))
        Nn = conv_n(me.normals.astype(np.float64))
        Nn /= np.maximum(np.linalg.norm(Nn, axis=1, keepdims=True), 1e-12)
        T = me.indices.reshape(-1, 3).astype(np.int64)
        _kw, pidx = mx.weld(P)
        first = np.zeros(int(pidx.max()) + 1 if len(pidx) else 0, np.int64)
        first[pidx[::-1]] = np.arange(len(pidx))[::-1]
        P = P[first]
        Nn = Nn[T].reshape(-1, 3)
        pvi = pidx[T].copy()
        pvi[:, 2] = -pvi[:, 2] - 1
        nm = q(me.name or obj.name or "mesh")
        while nm in node_names or nm in used_mesh_names:
            nm += "_mesh"
        used_mesh_names.add(nm)
        U = []
        for uv in (getattr(me, "uv_list", []) or []):
            uv = uv.astype(np.float64).copy()
            uv[:, 1] = 1.0 - uv[:, 1]
            U.append(uv)
        s = [f'\tGeometry: {g}, "Geometry::{nm}", "Mesh" {{',
             f"\t\tVertices: *{P.size} {{\n\t\t\ta: {fmt(P)}\n\t\t}}",
             f"\t\tPolygonVertexIndex: *{pvi.size} {{\n\t\t\ta: {ifmt(pvi)}\n\t\t}}",
             "\t\tGeometryVersion: 124",
             "\t\tLayerElementNormal: 0 {", "\t\t\tVersion: 101", '\t\t\tName: ""',
             '\t\t\tMappingInformationType: "ByPolygonVertex"', '\t\t\tReferenceInformationType: "Direct"',
             f"\t\t\tNormals: *{Nn.size} {{\n\t\t\t\ta: {fmt(Nn, 6)}\n\t\t\t}}", "\t\t}"]
        for k, uv in enumerate(U):
            s += [f"\t\tLayerElementUV: {k} {{", "\t\t\tVersion: 101",
                  f'\t\t\tName: "UVMap{"" if k == 0 else k + 1}"',
                  '\t\t\tMappingInformationType: "ByPolygonVertex"', '\t\t\tReferenceInformationType: "IndexToDirect"',
                  f"\t\t\tUV: *{uv.size} {{\n\t\t\t\ta: {fmt(uv)}\n\t\t\t}}",
                  f"\t\t\tUVIndex: *{T.size} {{\n\t\t\t\ta: {ifmt(T)}\n\t\t\t}}", "\t\t}"]
        s += ["\t\tLayerElementMaterial: 0 {", "\t\t\tVersion: 101", '\t\t\tName: ""',
              '\t\t\tMappingInformationType: "AllSame"', '\t\t\tReferenceInformationType: "IndexToDirect"',
              "\t\t\tMaterials: *1 {\n\t\t\t\ta: 0\n\t\t\t}", "\t\t}"]
        for k in range(max(1, len(U))):
            s += [f"\t\tLayer: {k} {{", "\t\t\tVersion: 100"]
            if k == 0:
                s += ['\t\t\tLayerElement:  {\n\t\t\t\tType: "LayerElementNormal"\n\t\t\t\tTypedIndex: 0\n\t\t\t}',
                      '\t\t\tLayerElement:  {\n\t\t\t\tType: "LayerElementMaterial"\n\t\t\t\tTypedIndex: 0\n\t\t\t}']
            if U:
                s += [f'\t\t\tLayerElement:  {{\n\t\t\t\tType: "LayerElementUV"\n\t\t\t\tTypedIndex: {k}\n\t\t\t}}']
            s += ["\t\t}"]
        s += ["\t}"]
        geos += s
        mods += [f'\tModel: {mo}, "Model::{nm}", "Mesh" {{', "\t\tVersion: 232", "\t\tProperties70:  {",
                 '\t\t\tP: "DefaultAttributeIndex", "int", "Integer", "",0', "\t\t}",
                 "\t\tShading: T", '\t\tCulling: "CullingOff"', "\t}"]
        conns += [f'\tC: "OO",{mo},0', f'\tC: "OO",{g},{mo}']
        if me.material is not None and me.material < len(model.materials):
            conns.append(f'\tC: "OO",{material(me.material)},{mo}')

    for i in order:                                     # the bind pose: bones as skinned, the rest at rest
        pose_nodes.append((model_id[i], bone_link.get(i, conj(G_rest[i]))))
    pid = new_id()
    poses += [f'\tPose: {pid}, "Pose::BIND_POSES", "BindPose" {{', '\t\tType: "BindPose"', "\t\tVersion: 100",
              f"\t\tNbPoseNodes: {len(pose_nodes)}"]
    for mid_, M in pose_nodes:
        poses += ["\t\tPoseNode:  {", f"\t\t\tNode: {mid_}",
                  f"\t\t\tMatrix: *16 {{\n\t\t\t\ta: {fmt(_colmajor(M), 12)}\n\t\t\t}}", "\t\t}"]
    poses += ["\t}"]

    # ---- the takes: every frame keyed
    anim_s = []
    n_stack = n_layer = n_cnode = n_curve = 0
    want = takes if takes is not None else [(k, None, None) for k in range(len(sk.anims))]
    fps_all = []
    span = 0.0
    span_start = None
    takes_ = []                                        # (name, start, stop) for the Takes list (3ds Max reads it)
    first_name = ""
    for k, t0, t1 in want:
        an = sk.anims[k]
        fps = float(an.file_fps or 30.0)
        fps_all.append(fps)
        lo = 0.0 if t0 is None else float(t0)
        hi = an.duration if t1 is None else float(t1)
        nf = max(1, int(round((hi - lo) * fps)))
        times = np.array([lo + f / fps for f in range(nf)] + [hi])
        rel = times if keep_time else times - lo
        span = max(span, hi if keep_time else hi - lo)
        start = int(round(lo * KTIME)) if keep_time else 0
        span_start = start if span_start is None else min(span_start, start)
        ticks = np.round(rel * KTIME).astype(np.int64)
        animated = [i for i in order if i in an.channels]
        if not animated:
            continue
        sid, lid = new_id(), new_id()
        tname = q(an.name or f"Take {k + 1}")
        first_name = first_name or tname
        stop = int(ticks[-1])
        anim_s += [f'\tAnimationStack: {sid}, "AnimStack::{tname}", "" {{', "\t\tProperties70:  {",
                   f'\t\t\tP: "LocalStart", "KTime", "Time", "",{start}', f'\t\t\tP: "LocalStop", "KTime", "Time", "",{stop}',
                   f'\t\t\tP: "ReferenceStart", "KTime", "Time", "",{start}',
                   f'\t\t\tP: "ReferenceStop", "KTime", "Time", "",{stop}', "\t\t}", "\t}",
                   f'\tAnimationLayer: {lid}, "AnimLayer::BaseLayer", "" {{', "\t}"]
        conns.append(f'\tC: "OO",{lid},{sid}')
        takes_.append((tname, start, stop))
        n_stack += 1
        n_layer += 1
        for i in animated:
            T_, R_, S_ = [], [], []
            prev = None
            p_ = written_parent(i)
            for t in times:
                L = _local_at(sk, an, i, t)
                # skipped nodes between i and its written parent keep their rest transforms
                c = sk.parent[i]
                while c >= 0 and c != p_:
                    L = sk.rest[c] @ L
                    c = sk.parent[c]
                p, e, s = _trs_euler(conj(L), prev)
                prev = e
                T_.append(p)
                R_.append(e)
                S_.append(s)
            chans = [("T", "Lcl Translation", np.array(T_)), ("R", "Lcl Rotation", np.array(R_))]
            S_ = np.array(S_)
            if np.abs(S_ - S_[0]).max() > 1e-6 or np.abs(S_[0] - 1).max() > 1e-6:
                chans.append(("S", "Lcl Scaling", S_))
            for short, prop, vals in chans:
                cn = new_id()
                anim_s += [f'\tAnimationCurveNode: {cn}, "AnimCurveNode::{short}", "" {{', "\t\tProperties70:  {",
                           f'\t\t\tP: "d|X", "Number", "", "A",{vals[0, 0]:.9g}',
                           f'\t\t\tP: "d|Y", "Number", "", "A",{vals[0, 1]:.9g}',
                           f'\t\t\tP: "d|Z", "Number", "", "A",{vals[0, 2]:.9g}', "\t\t}", "\t}"]
                conns += [f'\tC: "OO",{cn},{lid}', f'\tC: "OP",{cn},{model_id[i]}, "{prop}"']
                n_cnode += 1
                for ax, axn in enumerate("XYZ"):
                    cv = new_id()
                    v = vals[:, ax]
                    anim_s += [f'\tAnimationCurve: {cv}, "AnimCurve::", "" {{', f"\t\tDefault: {v[0]:.9g}",
                               "\t\tKeyVer: 4009",
                               f"\t\tKeyTime: *{len(ticks)} {{\n\t\t\ta: {ifmt(ticks)}\n\t\t}}",
                               f"\t\tKeyValueFloat: *{len(v)} {{\n\t\t\ta: {fmt(v, 9)}\n\t\t}}",
                               "\t\tKeyAttrFlags: *1 {\n\t\t\ta: 260\n\t\t}",
                               "\t\tKeyAttrDataFloat: *4 {\n\t\t\ta: 0,0,0,0\n\t\t}",
                               f"\t\tKeyAttrRefCount: *1 {{\n\t\t\ta: {len(ticks)}\n\t\t}}", "\t}"]
                    conns.append(f'\tC: "OP",{cv},{cn}, "d|{axn}"')
                    n_curve += 1

    # ---- header, definitions, the file
    fps = fps_all[0] if fps_all else 30.0
    mode = TIME_MODES.get(int(round(fps)) if abs(fps - round(fps)) < 1e-3 else -1, 14)
    unit = 100.0 if fbx_metres else 1.0
    up = 2 if fbx_z_up else 1
    head = ["; FBX 7.4.0 project file", "; Created by EXR View", "",
            "FBXHeaderExtension:  {", "\tFBXHeaderVersion: 1003", "\tFBXVersion: 7400", '\tCreator: "EXR View"', "}",
            "GlobalSettings:  {", "\tVersion: 1000", "\tProperties70:  {",
            f'\t\tP: "UpAxis", "int", "Integer", "",{up}', '\t\tP: "UpAxisSign", "int", "Integer", "",1',
            f'\t\tP: "FrontAxis", "int", "Integer", "",{1 if fbx_z_up else 2}',
            f'\t\tP: "FrontAxisSign", "int", "Integer", "",{-1 if fbx_z_up else 1}',
            '\t\tP: "CoordAxis", "int", "Integer", "",0', '\t\tP: "CoordAxisSign", "int", "Integer", "",1',
            f'\t\tP: "OriginalUpAxis", "int", "Integer", "",{up}', '\t\tP: "OriginalUpAxisSign", "int", "Integer", "",1',
            f'\t\tP: "UnitScaleFactor", "double", "Number", "",{unit:.9g}',
            f'\t\tP: "OriginalUnitScaleFactor", "double", "Number", "",{unit:.9g}',
            f'\t\tP: "TimeMode", "enum", "", "",{mode}',
            f'\t\tP: "TimeSpanStart", "KTime", "Time", "",{span_start or 0}',
            f'\t\tP: "TimeSpanStop", "KTime", "Time", "",{int(round(span * KTIME))}',
            f'\t\tP: "CustomFrameRate", "double", "Number", "",{fps:.9g}', "\t}", "}"]
    n_model = len(order) + len(parts)
    n_geo = len(parts)
    n_def = sum(1 for x in defs_ if x.startswith("\tDeformer:"))
    counts = [("GlobalSettings", 1), ("Model", n_model), ("NodeAttribute", len(order)), ("Geometry", n_geo),
              ("Material", len(mat_ids)), ("Texture", len(tex_ids)), ("Video", len(tex_ids)), ("Deformer", n_def),
              ("Pose", 1), ("AnimationStack", n_stack), ("AnimationLayer", n_layer),
              ("AnimationCurveNode", n_cnode), ("AnimationCurve", n_curve)]
    defs = ["Definitions:  {", "\tVersion: 100", f"\tCount: {sum(c for _n, c in counts)}"]
    defs += [f'\tObjectType: "{n}" {{\n\t\tCount: {c}\n\t}}' for n, c in counts if c]
    defs.append("}")
    docs = ["Documents:  {", "\tCount: 1", '\tDocument: 1000000, "Scene", "Scene" {', "\t\tProperties70:  {",
            '\t\t\tP: "SourceObject", "object", "", ""',
            f'\t\t\tP: "ActiveAnimStackName", "KString", "", "", "{first_name}"',
            "\t\t}", "\t\tRootNode: 0", "\t}", "}", "References:  {", "}"]
    out = (head + docs + defs + ["Objects:  {"] + attrs + geos + mods + mat_s + vid_s + tex_s + defs_ + poses + anim_s
           + ["}", "Connections:  {"] + conns + ["}"] + takes_section(takes_, first_name))
    fbx_bin.write(path, out, binary=binary)
    return n_stack


def takes_section(takes, current):
    """The Takes list at the end of the file – 3ds Max (and the FBX SDK's take list) read the animation from it."""
    if not takes:
        return []
    out = ["Takes:  {", f'\tCurrent: "{current}"']
    for name, a, b in takes:
        out += [f'\tTake: "{name}" {{', f'\t\tFileName: "{name}.tak"', f"\t\tLocalTime: {a},{b}",
                f"\t\tReferenceTime: {a},{b}", "\t}"]
    return out + ["}"]
