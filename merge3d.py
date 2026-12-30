"""Merge: another model file put into the open model (still or animated, e.g. two characters talking).

The merged model is a new Model: the open model's parts first, then the other file's. When either has an
animation the result has one skeleton: the other file's nodes hang under a new root node that holds its
placement (units, up axis, turn, move), so its skins and moving objects follow without being changed."""
import copy
import math
import os

import numpy as np

import anim3d


def _axis_fix(src_z_up, dst_z_up):
    """4×4 that turns a model from its up axis into the open model's."""
    M = np.identity(4)
    if src_z_up and not dst_z_up:                # Z-up -> Y-up: (x, y, z) -> (x, z, -y)
        M[:3, :3] = [[1, 0, 0], [0, 0, 1], [0, -1, 0]]
    elif dst_z_up and not src_z_up:              # Y-up -> Z-up: (x, y, z) -> (x, -z, y)
        M[:3, :3] = [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
    return M


def posed_points(model, take=0, t=0.0):
    """All vertices of a model as its animation has them at time t of a take (its rest pose when still)."""
    sk = getattr(model, "skeleton", None)
    if sk is None or not sk.anims:
        return np.concatenate([me.positions for me in model.meshes]).astype(np.float64)
    an = sk.anims[max(0, min(take, len(sk.anims) - 1))]
    G = anim3d.globals_at(sk, an, t)
    pts = []
    for mi, me in enumerate(model.meshes):
        skin = sk.skins.get(mi)
        pts.append(anim3d.skin_mesh(skin, G)[0] if skin is not None else me.positions)
    return np.concatenate(pts).astype(np.float64)


_SIDES = (("left", "right"), ("_l", "_r"), (".l", ".r"), ("l_", "r_"), (" l ", " r "))
_BODY = ("upleg", "thigh", "hip", "shoulder", "clavicle", "arm", "leg", "foot", "hand")


def facing(model, take=0, t=0.0, up=1):
    """Which way a character looks (unit vector on the floor), from its left / right joints at time t of a
    take – or None (a still model, or no left / right joints)."""
    sk = getattr(model, "skeleton", None)
    if sk is None:
        return None
    an = sk.anims[max(0, min(take, len(sk.anims) - 1))] if sk.anims else None
    G = anim3d.globals_at(sk, an, t)
    low = [n.lower() for n in sk.names]
    best = None
    for i, n in enumerate(low):
        for lw, rw in _SIDES:
            if lw not in n:
                continue
            j = low.index(n.replace(lw, rw)) if n.replace(lw, rw) in low else -1
            if j < 0 or j == i:
                continue
            body = any(b in n for b in _BODY)
            d = G[i][:3, 3] - G[j][:3, 3]                 # right -> left
            d[up] = 0.0
            ln = float(np.linalg.norm(d))
            if ln <= 0:
                continue
            key = (body, ln)
            if best is None or key > best[0]:
                best = (key, d / ln)
    if best is None:
        return None
    upv = np.zeros(3)
    upv[up] = 1.0
    f = np.cross(best[1], upv)                            # facing +Z with its left at +X (Y up)
    return f / max(float(np.linalg.norm(f)), 1e-12)


def _turn(up, ang):
    c, si = math.cos(ang), math.sin(ang)
    R = np.identity(4)
    if up == 2:
        R[:3, :3] = [[c, -si, 0], [si, c, 0], [0, 0, 1]]
    else:
        R[:3, :3] = [[c, 0, si], [0, 1, 0], [-si, 0, c]]
    return R


def placement(a, b, turn_deg=0.0, where="front", gap=None, b_take=0, a_pose=None, align="towards"):
    """4×4 that puts model b into model a's space: units, up axis, a turn about the up axis and a place
    beside a (where: front / behind / right / left of a – as a character looks – or same).
    align: "towards" – b first turns to look at a (face to face); "same" – to look the way a looks; "" – as
    in its file. turn_deg turns it further.
    gap: the distance between them (model units of a); None: about 30 cm (front / behind 80 cm)."""
    a_z = a.up_axis == "Z"
    b_z = b.up_axis == "Z"
    up = 2 if a_z else 1
    s = 1.0
    if a.mpu and b.mpu:
        s = float(b.mpu) / float(a.mpu)
    S = np.diag([s, s, s, 1.0])
    A = _axis_fix(b_z, a_z)
    M0 = A @ S
    fa = facing(a, *(a_pose or (0, 0.0)), up=up)
    fb = facing(b, b_take, 0.0, up=2 if b_z else 1)
    if fb is not None:
        fb = M0[:3, :3] @ fb
        fb[up] = 0.0
        fb /= max(float(np.linalg.norm(fb)), 1e-12)
    dflt = np.array([0.0, -1.0, 0.0]) if a_z else np.array([0.0, 0.0, 1.0])
    fa_ = fa if fa is not None else dflt
    if where in ("front", "behind"):
        d = fa_ if where == "front" else -fa_
    elif where in ("right", "left"):
        right = np.cross(fa_, np.eye(3)[up])              # a's own right hand side
        d = right if where == "right" else -right
    else:
        d = None
    want = (-d if d is not None else -fa_) if align == "towards" else (fa_ if align == "same" else None)
    ang = 0.0
    if want is not None and fb is not None:               # turn b to look that way first
        th = math.acos(max(-1.0, min(1.0, float(np.dot(fb, want)))))
        ang = max([th, -th], key=lambda x: float(np.dot(_turn(up, x)[:3, :3] @ fb, want)))
    M = _turn(up, ang + math.radians(turn_deg)) @ M0
    P = posed_points(b, b_take, 0.0)                     # where its animation starts (it may walk in from afar)
    Pb = P @ M[:3, :3].T
    Pa = np.concatenate([me.positions for me in a.meshes]).astype(np.float64)   # as shown now
    upa = 1.0 / float(a.mpu) if a.mpu else max(float(np.ptp(Pa[:, up])) / 1.75, 1e-6)   # units per metre
    if gap is not None:
        g = gap
    else:
        g = (0.8 if where in ("front", "behind") else 0.3) * upa
    off = np.zeros(3)
    if d is not None:
        # along d: b's near side g beyond a's far side; across: centred; up: on the same floor
        off += d * (float((Pa @ d).max()) + g - float((Pb @ d).min()))
        across = np.cross(np.eye(3)[up], d)
        ca, cb = (Pa.min(0) + Pa.max(0)) / 2, (Pb.min(0) + Pb.max(0)) / 2
        off += across * float(np.dot(ca - cb, across))
        off[up] = float(Pa[:, up].min() - Pb[:, up].min())
    if where == "origin":                                 # its first frame's bottom centre on 0, 0, 0
        off = -(Pb.min(0) + Pb.max(0)) / 2
        off[up] = -float(Pb[:, up].min())
    T = np.identity(4)
    T[:3, 3] = off
    return T @ M


def _shift_anim(an, node_off, t0):
    """A copy of an Anim with node indices moved by node_off and every key t0 seconds later."""
    out = copy.copy(an)
    out.channels = {}
    for ni, (pt, pv, rt, rv, st, sv) in an.channels.items():
        out.channels[ni + node_off] = (None if pt is None else np.asarray(pt) + t0, pv,
                                       None if rt is None else np.asarray(rt) + t0, rv,
                                       None if st is None else np.asarray(st) + t0, sv)
    out.duration = an.duration + t0
    return out


def _repeat_track(times, vals, t0, dur, total, mode):
    """One key track (times already t0 later) repeated until total: 'loop' starts again, 'pingpong' goes back
    and forth; 'hold' leaves it (the last pose stays)."""
    if times is None or mode == "hold" or dur <= 1e-6 or len(times) < 2:
        return times, vals
    times = np.asarray(times, np.float64)
    vals = np.asarray(vals)
    ts, vs = [times], [vals]
    k = 1
    while t0 + k * dur < total - 1e-6 and k < 10000:
        start = t0 + k * dur
        if mode == "pingpong" and k % 2 == 1:
            tt = start + (t0 + dur - times[::-1])
            vv = vals[::-1]
        else:
            tt = times - t0 + start
            vv = vals
        ts.append(tt[1:])                                 # its first key is the last one of the copy before
        vs.append(vv[1:])
        k += 1
    return np.concatenate(ts), np.concatenate(vs)


def fit_part(an, part, total, mode):
    """Rebuild the merged model's keys in a take: 'hold' / 'loop' / 'pingpong' up to total seconds."""
    for ni, (pt, pv, rt, rv, st, sv) in part["orig"].items():
        npt, npv = _repeat_track(pt, pv, part["t0"], part["dur"], total, mode)
        nrt, nrv = _repeat_track(rt, rv, part["t0"], part["dur"], total, mode)
        nst, nsv = _repeat_track(st, sv, part["t0"], part["dur"], total, mode)
        an.channels[ni] = (npt, npv, nrt, nrv, nst, nsv)
    part["mode"] = mode
    an.__dict__.pop("_root", None)


def set_part_mode(model, merge_id, mode):
    """After merging: the merged character's animation holds / loops / ping-pongs to the end of each take."""
    sk = getattr(model, "skeleton", None)
    old = None
    for an in (sk.anims if sk is not None else []):
        part = getattr(an, "merge_parts", {}).get(merge_id)
        if part is None:
            continue
        old = part.get("mode", "hold")
        fit_part(an, part, an.duration, mode)
    return old


def part_mode(model, merge_id):
    sk = getattr(model, "skeleton", None)
    for an in (sk.anims if sk is not None else []):
        part = getattr(an, "merge_parts", {}).get(merge_id)
        if part is not None:
            return part.get("mode", "hold")
    return None


_MERGES = 0


def merge(a, b, M, b_take=0, t0=0.0, after="hold"):
    """A new Model: a, then b placed by the 4×4 M. b_take: which of b's takes plays with each of a's
    takes (b's takes all, when a has no animation); t0: b's animation starts t0 seconds later."""
    out = copy.copy(a)
    out.meshes = [copy.copy(me) for me in a.meshes]
    out.materials = list(a.materials)
    out.warnings = list(a.warnings)
    stem = os.path.splitext(os.path.basename(b.path))[0]
    global _MERGES
    _MERGES += 1
    merge_id = f"{stem}#{_MERGES}"
    names = {me.name for me in out.meshes}
    m_off = len(out.meshes)
    mat_off = len(out.materials)
    out.materials += list(b.materials)
    R = M[:3, :3]
    Rn = np.linalg.inv(R).T
    for me in b.meshes:
        n = copy.copy(me)
        if n.name in names:                      # two of the same character: tell them apart
            n.name = f"{stem}: {me.name}"
        names.add(n.name)
        n.material = me.material + mat_off
        n.merged_from = b.path                    # deletable later (Delete), as one model when animated
        n.merge_id = merge_id
        n.positions = np.ascontiguousarray(me.positions.astype(np.float64) @ R.T + M[:3, 3], np.float32)
        nn = me.normals.astype(np.float64) @ Rn.T
        ln = np.linalg.norm(nn, axis=1, keepdims=True)
        n.normals = np.ascontiguousarray(nn / np.maximum(ln, 1e-12), np.float32)
        if getattr(me, "edges", None) is not None and len(me.edges):
            n.edges = np.ascontiguousarray(me.edges.astype(np.float64) @ R.T + M[:3, 3], np.float32)
        if np.linalg.det(R) < 0:
            n.indices = np.ascontiguousarray(me.indices.reshape(-1, 3)[:, ::-1].ravel(), np.uint32)
        out.meshes.append(n)
    ska = getattr(a, "skeleton", None)
    skb = getattr(b, "skeleton", None)
    if ska is None and skb is None:
        out.skeleton = None
    else:
        sk = anim3d.Skeleton()
        if ska is not None:
            sk.names = list(ska.names)
            sk.parent = list(ska.parent)
            sk.rest = [np.asarray(x) for x in ska.rest]
            sk.joint_nodes = set(ska.joint_nodes)
            for mi, skin in ska.skins.items():
                sk.skins[mi] = skin
        n_off = len(sk.names)
        if skb is not None:
            sk.names.append(f"{stem} (merged)")
            sk.parent.append(-1)
            sk.rest.append(np.asarray(M, np.float64))
            base = n_off + 1
            for i, nm in enumerate(skb.names):
                sk.names.append(nm if nm not in ska_names(ska) else f"{stem}: {nm}")
                p = skb.parent[i]
                sk.parent.append(n_off if p < 0 else p + base)
                sk.rest.append(np.asarray(skb.rest[i], np.float64))
            sk.joint_nodes |= {j + base for j in skb.joint_nodes}
            for mi, skin in skb.skins.items():
                s2 = copy.copy(skin)
                s2.joints = np.asarray(skin.joints) + base
                s2.node = skin.node + base if skin.node >= 0 else -1
                sk.skins[mi + m_off] = s2
        sk.rest = np.array(sk.rest)
        if ska is not None and ska.anims:
            for an in ska.anims:
                na = copy.copy(an)
                na.channels = dict(an.channels)
                na.merge_parts = {k: dict(v) for k, v in getattr(an, "merge_parts", {}).items()}
                if skb is not None and skb.anims:
                    src = skb.anims[max(0, min(b_take, len(skb.anims) - 1))]
                    bb = _shift_anim(src, base, t0)
                    na.channels.update(bb.channels)
                    na.duration = max(an.duration, bb.duration)
                    # kept as it came, so it can hold / loop / ping-pong later (shorter than the take)
                    part = {"orig": dict(bb.channels), "t0": float(t0), "dur": float(src.duration), "mode": "hold"}
                    na.merge_parts[merge_id] = part
                    if after != "hold":
                        fit_part(na, part, na.duration, after)
                sk.anims.append(na)
        elif skb is not None:
            sk.anims = [_shift_anim(an, base, t0) for an in skb.anims]
        out.skeleton = sk
    out.warnings.append(f"Merged: {os.path.basename(b.path)}")
    out.merged = list(getattr(a, "merged", []) or []) + [b.path]
    out.edited = True
    out.finish()
    return out


def ska_names(ska):
    return set(ska.names) if ska is not None else set()
