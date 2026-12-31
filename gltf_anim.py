"""Animated glTF / GLB export: the skeleton (every node of the file), the skinned meshes (as rigged, with their
joints and weights) and the animations (takes) – so an animated FBX can be written as GLB, with the safe
changes made in EXR View (textures, materials, objects left out, face fixes that keep every vertex).

glTF is Y up, in metres: a root node turns / scales the file's space into that, so the joints keep the file's
own transforms and keys unchanged."""
import json
import os
import struct

import numpy as np

import anim3d
import model_export as mx


def _quat_ok(q):
    q = np.asarray(q, np.float64)
    n = np.linalg.norm(q)
    return (q / n) if n > 1e-12 else np.array([0.0, 0.0, 0.0, 1.0])


def write(path, model, objs, z_up, mpu, binary=True, takes=None, keep_time=False):
    """takes: None = every take whole; or [(take index, t0, t1)] (seconds) – e.g. the current take's In – Out."""
    sk = model.skeleton
    folder = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    s = float(mpu or 1.0)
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

    def add_acc(arr, typ, comp, target=None, minmax=False):
        arr = np.ascontiguousarray(arr)
        a = {"bufferView": add_view(arr.tobytes(), target), "componentType": comp, "count": int(len(arr)),
             "type": typ}
        if minmax:
            a["min"] = np.atleast_1d(arr.min(0)).astype(float).tolist()
            a["max"] = np.atleast_1d(arr.max(0)).astype(float).tolist()
        accs.append(a)
        return len(accs) - 1

    # ---- materials and textures (as the still glTF export)
    tex = None if binary else mx.Textures(os.path.join(folder, stem + "_textures"), folder, png_jpg_only=True)
    images, textures, materials, mat_index, img_index = [], [], [], {}, {}

    def texture(img, name):
        if id(img) not in img_index:
            if binary:
                data, mime = mx.image_bytes(img)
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
        maps = mx._mat_maps(mat)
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

    # ---- the node tree: node 0 = the root that turns the file's space into glTF's; then the file's nodes
    C = np.identity(4)
    C[:3, :3] *= s
    if z_up:                                        # Z up -> Y up: (x, y, z) -> (x, z, -y)
        R = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], np.float64)
        C = R @ C
    nodes = [{"name": "EXRView_root", "matrix": C.T.reshape(-1).astype(float).tolist(), "children": []}]
    N0 = 1                                          # file node i -> glTF node N0 + i
    for i, name in enumerate(sk.names):
        p, q, sc = anim3d._decompose(sk.rest[i])
        nd = {"name": name or f"node{i}"}
        if np.linalg.norm(p) > 0:
            nd["translation"] = [float(v) for v in p]
        qq = _quat_ok(q)
        if not np.allclose(qq, [0, 0, 0, 1], atol=1e-9):
            nd["rotation"] = [float(v) for v in qq]
        if not np.allclose(sc, 1.0, atol=1e-9):
            nd["scale"] = [float(v) for v in sc]
        nodes.append(nd)
    for i, par in enumerate(sk.parent):
        (nodes[0] if par < 0 else nodes[N0 + par]).setdefault("children", []).append(N0 + i)

    # ---- the meshes, skinned (a rigid part is skinned to its own node)
    meshes, skins, scene_nodes = [], [], [0]
    for obj in objs:
        for me in obj.meshes:
            try:
                mi = next(k for k, m_ in enumerate(model.meshes) if m_ is me)
            except StopIteration:
                continue
            skin = sk.skins.get(mi)
            if skin is None:                            # a still part (simple mesh, prop): a plain mesh node
                attrs = {"POSITION": add_acc(me.positions.astype(np.float32), "VEC3", 5126, 34962, True),
                         "NORMAL": add_acc(me.normals.astype(np.float32), "VEC3", 5126, 34962)}
                for k, uv in enumerate(getattr(me, "uv_list", []) or []):
                    attrs[f"TEXCOORD_{k}"] = add_acc(uv.astype(np.float32), "VEC2", 5126, 34962)
                meshes.append({"name": me.name or obj.name, "primitives": [
                    {"attributes": attrs, "indices": add_acc(me.indices.astype(np.uint32), "SCALAR", 5125, 34963),
                     "material": material(me.material)}]})
                nodes.append({"name": (me.name or obj.name) + "_mesh", "mesh": len(meshes) - 1})
                nodes[0]["children"].append(len(nodes) - 1)   # under the root: the file's space, as the joints
                continue
            if len(skin.bind_pos) != len(me.positions):
                continue
            attrs = {"POSITION": add_acc(skin.bind_pos.astype(np.float32), "VEC3", 5126, 34962, True),
                     "NORMAL": add_acc(skin.bind_nrm.astype(np.float32), "VEC3", 5126, 34962)}
            for k, uv in enumerate(getattr(me, "uv_list", []) or []):
                attrs[f"TEXCOORD_{k}"] = add_acc(uv.astype(np.float32), "VEC2", 5126, 34962)
            jw = skin.jw.astype(np.float32)
            jw = jw / np.maximum(jw.sum(1, keepdims=True), 1e-12)
            attrs["JOINTS_0"] = add_acc(np.where(jw > 0, skin.jidx, 0).astype(np.uint16), "VEC4", 5123, 34962)
            attrs["WEIGHTS_0"] = add_acc(jw, "VEC4", 5126, 34962)
            idx = me.indices.astype(np.uint32)
            meshes.append({"name": me.name or obj.name, "primitives": [
                {"attributes": attrs, "indices": add_acc(idx, "SCALAR", 5125, 34963), "material": material(me.material)}]})
            offs = np.array(skin.offsets, np.float64)
            offs[:, 3, :] = (0.0, 0.0, 0.0, 1.0)            # exactly affine (glTF validators check the last row)
            ibm = np.ascontiguousarray(np.transpose(offs, (0, 2, 1)).reshape(-1, 16).astype(np.float32))
            skins.append({"joints": [int(N0 + j) for j in skin.joints],
                          "inverseBindMatrices": add_acc(ibm, "MAT4", 5126)})
            nodes.append({"name": (me.name or obj.name) + "_mesh", "mesh": len(meshes) - 1, "skin": len(skins) - 1})
            scene_nodes.append(len(nodes) - 1)
    if not meshes:
        raise RuntimeError("nothing to write – no skinned meshes among the objects chosen")

    # ---- the animations
    anims = []
    want = takes if takes is not None else [(k, None, None) for k in range(len(sk.anims))]
    for k, t0, t1 in want:
        an = sk.anims[k]
        lo = 0.0 if t0 is None else float(t0)
        hi = an.duration if t1 is None else float(t1)
        samplers, channels = [], []
        for ni, (pt, pv, rt, rv, st, sv) in an.channels.items():
            for path_, tt, vv, typ in (("translation", pt, pv, "VEC3"), ("rotation", rt, rv, "VEC4"),
                                       ("scale", st, sv, "VEC3")):
                if tt is None or len(tt) == 0:
                    continue
                tt = np.asarray(tt, np.float64)
                vv = np.asarray(vv, np.float64)
                if t0 is not None or t1 is not None:      # In – Out: the keys inside, plus the poses at both ends
                    inside = (tt > lo + 1e-6) & (tt < hi - 1e-6)
                    ends = []
                    for te in (lo, hi):
                        if path_ == "rotation":
                            ends.append(anim3d._slerp(tt, vv, te))
                        else:
                            ends.append(anim3d._interp(tt, vv, te))
                    tt = np.concatenate([[lo], tt[inside], [hi]]) - (0.0 if keep_time else lo)
                    vv = np.concatenate([[ends[0]], vv[inside], [ends[1]]])
                if path_ == "rotation":
                    vv = vv / np.maximum(np.linalg.norm(vv, axis=1, keepdims=True), 1e-12)
                inp = add_acc(tt.astype(np.float32), "SCALAR", 5126, None, True)
                out = add_acc(vv.astype(np.float32), typ, 5126)
                samplers.append({"input": inp, "output": out, "interpolation": "LINEAR"})
                channels.append({"sampler": len(samplers) - 1, "target": {"node": int(N0 + ni), "path": path_}})
        if channels:
            anims.append({"name": an.name or f"Take {k + 1}", "samplers": samplers, "channels": channels})

    g = {"asset": {"version": "2.0", "generator": "EXR View"}, "scene": 0,
         "scenes": [{"nodes": scene_nodes}], "nodes": nodes, "meshes": meshes, "skins": skins,
         "animations": anims, "materials": materials, "accessors": accs, "bufferViews": views}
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
    return len(anims)
