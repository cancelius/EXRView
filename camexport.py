"""Camera export: the 3D view's camera (its animation and lens) as an FBX camera (Unreal, 3ds Max, Blender) or a
glTF / GLB camera – keys on every frame, in the model's own space, so it lines up with the model exported
from EXR View (or with the original file, imported with the same axes / units).

The lens is written as a full-frame camera: film 36 × 24 mm and the focal length (vertical field of view),
animated in FBX; glTF has a fixed vertical field of view (the first frame's)."""
import json
import math
import struct

import numpy as np

import fbx_anim
import model_export as mx

UE_SENSOR_W_MM = 23.76            # Unreal Cine Camera's default film back (16:9 Digital Film) width
FILM_H_MM = 24.0                  # the film is 24 mm high (full frame); its width follows the picture shape


def samples(r, cam, frames, fov_now):
    """[(eye, target, up, fov)] in the viewer's world (Y up) for each frame (camera keys; or the view as it
    is when there are none)."""
    out = []
    for f in frames:
        c = cam.at(f) if cam is not None and cam.keys else None
        if c is None:
            c = {"yaw": r.yaw, "pitch": r.pitch, "dist": r.dist, "target": list(np.asarray(r.target, float)),
                 "fov": fov_now}
        cp = math.cos(c["pitch"])
        tgt = np.asarray(c["target"], np.float64)
        eye = tgt + c["dist"] * np.array([cp * math.sin(c["yaw"]), math.sin(c["pitch"]), cp * math.cos(c["yaw"])])
        out.append((eye, tgt, np.array([0.0, 1.0, 0.0]), float(c.get("fov", fov_now))))
    return out


def _to_model(r, smp):
    """The samples in the model's (file's) space: the viewer turns Z-up files upright with model_matrix."""
    Mi = np.linalg.inv(np.asarray(r.model_matrix(), np.float64))
    R = Mi[:3, :3]
    return [((Mi @ np.append(e, 1.0))[:3], (Mi @ np.append(t, 1.0))[:3], R @ u, fv) for e, t, u, fv in smp]


def _basis(eye, tgt, up):
    d = tgt - eye
    d /= max(np.linalg.norm(d), 1e-12)
    rgt = np.cross(d, up)
    if np.linalg.norm(rgt) < 1e-9:                    # looking straight up / down
        rgt = np.cross(d, np.array([0.0, 0.0, 1.0]) if abs(up[2]) < 0.9 else np.array([1.0, 0.0, 0.0]))
    rgt /= np.linalg.norm(rgt)
    u = np.cross(rgt, d)
    return d, u, rgt


def _crop_lens(crop):
    """(lens factor, shift x, shift y) for a crop of the view (fractions x0, y0, x1, y1): the crop is a
    narrower view (a longer lens) and its middle may be off the view's middle (a lens shift, in widths)."""
    if not crop:
        return 1.0, 0.0, 0.0
    x0, y0, x1, y1 = crop
    kh = max(1e-4, y1 - y0)
    sx = ((x0 + x1) / 2 - 0.5) / max(1e-4, x1 - x0)
    sy = -((y0 + y1) / 2 - 0.5) / kh                  # in crop heights, up
    return 1.0 / kh, sx, sy


def write_fbx(path, r, cam, frames, fps, z_up, mpu, fbx_z_up=True, fbx_metres=False, name="EXRView_Camera",
              aspect=16 / 9, binary=True, crop=None, unreal=False, keep_time=False):
    """unreal=True: Unreal reads a camera's up as its local Z (Blender / 3ds Max / Maya: the FBX local Y),
    so the camera node is turned 90° about its view direction for Unreal."""
    import fbx_bin
    smp = _to_model(r, samples(r, cam, frames, float(r.FOV)))
    cm = (mpu or 0.01) * (1.0 if fbx_metres else 100.0)
    conv = mx._axis_fn(z_up, fbx_z_up, cm)
    conv_n = mx._axis_fn(z_up, fbx_z_up, 1.0)
    T, E, FL = [], [], []
    prev = None
    import camanim
    for eye, tgt, up, fv in smp:
        d, u, rgt = _basis(conv_n(eye), conv_n(tgt), conv_n(up))
        Rm = np.stack([d, u, rgt], axis=1)            # FBX camera: looks along +X, up +Y
        if unreal:
            Rm = np.stack([d, -rgt, u], axis=1)   # Unreal: +X forward, +Z up (tested in UE)
        e = fbx_anim._euler_cont(Rm, prev)
        prev = e
        T.append(conv(eye))
        E.append(e)
        FL.append(camanim.lens_of(fv))
    kl, shx, shy = _crop_lens(crop)
    T, E, FL = np.array(T), np.array(E), np.array(FL) * kl
    fmt, ifmt = mx._fmt, mx._ifmt
    K = fbx_anim.KTIME
    f0 = (int(frames[0]) - 1) if (keep_time and len(frames)) else 0     # keep the frame numbers: frame N at (N-1)/fps
    ticks = np.round(((np.arange(len(frames)) + f0) / float(fps)) * K).astype(np.int64)
    stop = int(ticks[-1]) if len(ticks) else 0
    start = int(ticks[0]) if len(ticks) else 0
    mid, aid, sid, lid = 300001, 300002, 300003, 300004
    nid = [300010]

    def new_id():
        nid[0] += 1
        return nid[0]
    # the film has the picture's shape and is 24 mm high: then the focal length gives the same view everywhere
    # (Blender fits the film's width to the picture's width, Unreal / Maya use the film back)
    unit_f = 100.0 if fbx_metres else 1.0
    film_h = FILM_H_MM / 25.4
    film_w = FILM_H_MM * max(0.05, aspect) / 25.4
    if unreal:
        # Unreal's Cine Camera keeps its own film back on import (a spawnable camera drops the file's): write the
        # lens for its default sensor, 16:9 Digital Film, 23.76 mm wide – the same horizontal field of view
        FL = FL * (UE_SENSOR_W_MM / (FILM_H_MM * max(0.05, aspect)))
        film_w = UE_SENSOR_W_MM / 25.4
        film_h = film_w / max(0.05, aspect)
    objs = [f'\tNodeAttribute: {aid}, "NodeAttribute::{name}", "Camera" {{', "\t\tProperties70:  {",
            '\t\t\tP: "ApertureMode", "enum", "", "",3',
            f'\t\t\tP: "FilmWidth", "double", "Number", "",{film_w:.9g}',
            f'\t\t\tP: "FilmHeight", "double", "Number", "",{film_h:.9g}',
            f'\t\t\tP: "FilmAspectRatio", "double", "Number", "",{film_w / film_h:.9g}',
            '\t\t\tP: "GateFit", "enum", "", "",2',
            # the crop's middle off the view's middle: a lens shift (Blender reads it; Unreal has none)
            f'\t\t\tP: "FilmOffsetX", "double", "Number", "",{shx * film_w:.9g}',
            f'\t\t\tP: "FilmOffsetY", "double", "Number", "",{shy * film_h:.9g}',
            f'\t\t\tP: "FocalLength", "Number", "", "A+",{FL[0]:.9g}',
            f'\t\t\tP: "FieldOfView", "FieldOfView", "", "A+",{2 * math.degrees(math.atan(film_w * 25.4 / 2 / FL[0])):.9g}',
            '\t\t\tP: "AspectRatioMode", "enum", "", "",1',
            '\t\t\tP: "AspectWidth", "double", "Number", "",1920',
            f'\t\t\tP: "AspectHeight", "double", "Number", "",{1920.0 / max(0.01, aspect):.9g}',
            # near: 1 cm (it is in the file's units – 1 cm, or 0.01 m); a 1 m near plane hid what was close
            f'\t\t\tP: "NearPlane", "double", "Number", "",{1.0 / unit_f:.9g}',
            f'\t\t\tP: "FarPlane", "double", "Number", "",{1e6 / unit_f:.9g}',
            "\t\t}", '\t\tTypeFlags: "Camera"', "\t\tGeometryVersion: 124", "\t\tPosition: 0,0,0", "\t\tUp: 0,1,0",
            "\t\tLookAt: 1,0,0", "\t\tShowInfoOnMoving: 1", "\t\tShowAudio: 0", "\t\tAudioColor: 0,1,0",
            "\t\tCameraOrthoZoom: 1", "\t}",
            f'\tModel: {mid}, "Model::{name}", "Camera" {{', "\t\tVersion: 232", "\t\tProperties70:  {",
            '\t\t\tP: "RotationOrder", "enum", "", "",0',
            f'\t\t\tP: "Lcl Translation", "Lcl Translation", "", "A+",{T[0, 0]:.9g},{T[0, 1]:.9g},{T[0, 2]:.9g}',
            f'\t\t\tP: "Lcl Rotation", "Lcl Rotation", "", "A+",{E[0, 0]:.9g},{E[0, 1]:.9g},{E[0, 2]:.9g}',
            # Unreal's Sequencer takes extra curves from the node's user properties (FocalLength ▸ CurrentFocalLength)
            f'\t\t\tP: "FocalLength", "Number", "", "AU+",{FL[0]:.9g}',
            "\t\t}", "\t\tShading: Y", '\t\tCulling: "CullingOff"', "\t}"]
    conns = [f'\tC: "OO",{mid},0', f'\tC: "OO",{aid},{mid}']
    anim = [f'\tAnimationStack: {sid}, "AnimStack::Camera", "" {{', "\t\tProperties70:  {",
            f'\t\t\tP: "LocalStart", "KTime", "Time", "",{start}', f'\t\t\tP: "LocalStop", "KTime", "Time", "",{stop}',
            f'\t\t\tP: "ReferenceStart", "KTime", "Time", "",{start}', f'\t\t\tP: "ReferenceStop", "KTime", "Time", "",{stop}',
            "\t\t}", "\t}", f'\tAnimationLayer: {lid}, "AnimLayer::BaseLayer", "" {{', "\t}"]
    conns.append(f'\tC: "OO",{lid},{sid}')
    n_cn = n_cv = 0

    def curve(vals):
        nonlocal n_cv
        cv = new_id()
        anim.extend([f'\tAnimationCurve: {cv}, "AnimCurve::", "" {{', f"\t\tDefault: {vals[0]:.9g}", "\t\tKeyVer: 4009",
                     f"\t\tKeyTime: *{len(ticks)} {{\n\t\t\ta: {ifmt(ticks)}\n\t\t}}",
                     f"\t\tKeyValueFloat: *{len(vals)} {{\n\t\t\ta: {fmt(vals, 9)}\n\t\t}}",
                     "\t\tKeyAttrFlags: *1 {\n\t\t\ta: 260\n\t\t}", "\t\tKeyAttrDataFloat: *4 {\n\t\t\ta: 0,0,0,0\n\t\t}",
                     f"\t\tKeyAttrRefCount: *1 {{\n\t\t\ta: {len(ticks)}\n\t\t}}", "\t}"])
        n_cv += 1
        return cv
    for short, prop, vals in (("T", "Lcl Translation", T), ("R", "Lcl Rotation", E)):
        cn = new_id()
        anim += [f'\tAnimationCurveNode: {cn}, "AnimCurveNode::{short}", "" {{', "\t\tProperties70:  {",
                 f'\t\t\tP: "d|X", "Number", "", "A",{vals[0, 0]:.9g}', f'\t\t\tP: "d|Y", "Number", "", "A",{vals[0, 1]:.9g}',
                 f'\t\t\tP: "d|Z", "Number", "", "A",{vals[0, 2]:.9g}', "\t\t}", "\t}"]
        conns += [f'\tC: "OO",{cn},{lid}', f'\tC: "OP",{cn},{mid}, "{prop}"']
        n_cn += 1
        for ax, axn in enumerate("XYZ"):
            conns.append(f'\tC: "OP",{curve(vals[:, ax])},{cn}, "d|{axn}"')
    cn = new_id()                                     # the lens, animated
    anim += [f'\tAnimationCurveNode: {cn}, "AnimCurveNode::FocalLength", "" {{', "\t\tProperties70:  {",
             f'\t\t\tP: "d|FocalLength", "Number", "", "A",{FL[0]:.9g}', "\t\t}", "\t}"]
    conns += [f'\tC: "OO",{cn},{lid}', f'\tC: "OP",{cn},{aid}, "FocalLength"']
    n_cn += 1
    conns.append(f'\tC: "OP",{curve(FL)},{cn}, "d|FocalLength"')
    cn = new_id()                                     # … and on the node, as a user property (Unreal)
    anim += [f'\tAnimationCurveNode: {cn}, "AnimCurveNode::FocalLength", "" {{', "\t\tProperties70:  {",
             f'\t\t\tP: "d|FocalLength", "Number", "", "A",{FL[0]:.9g}', "\t\t}", "\t}"]
    conns += [f'\tC: "OO",{cn},{lid}', f'\tC: "OP",{cn},{mid}, "FocalLength"']
    n_cn += 1
    conns.append(f'\tC: "OP",{curve(FL)},{cn}, "d|FocalLength"')
    # the same lens as an animated (horizontal) field of view: Unreal's Sequencer import reads this one and turns
    # it into the Cine Camera's focal length for its own film back
    HF = np.degrees(2.0 * np.arctan(film_w * 25.4 / 2.0 / np.maximum(FL, 1e-3)))
    cn = new_id()
    anim += [f'\tAnimationCurveNode: {cn}, "AnimCurveNode::FieldOfView", "" {{', "\t\tProperties70:  {",
             f'\t\t\tP: "d|FieldOfView", "FieldOfView", "", "A",{HF[0]:.9g}', "\t\t}", "\t}"]
    conns += [f'\tC: "OO",{cn},{lid}', f'\tC: "OP",{cn},{aid}, "FieldOfView"']
    n_cn += 1
    conns.append(f'\tC: "OP",{curve(HF)},{cn}, "d|FieldOfView"')
    mode = fbx_anim.TIME_MODES.get(int(round(fps)) if abs(fps - round(fps)) < 1e-3 else -1, 14)
    unit = 100.0 if fbx_metres else 1.0
    up = 2 if fbx_z_up else 1
    head = ["; FBX 7.4.0 project file", "; Created by EXR View (camera)", "",
            "FBXHeaderExtension:  {", "\tFBXHeaderVersion: 1003", "\tFBXVersion: 7400", '\tCreator: "EXR View"', "}",
            "GlobalSettings:  {", "\tVersion: 1000", "\tProperties70:  {",
            f'\t\tP: "UpAxis", "int", "Integer", "",{up}', '\t\tP: "UpAxisSign", "int", "Integer", "",1',
            f'\t\tP: "FrontAxis", "int", "Integer", "",{1 if fbx_z_up else 2}',
            f'\t\tP: "FrontAxisSign", "int", "Integer", "",{-1 if fbx_z_up else 1}',
            '\t\tP: "CoordAxis", "int", "Integer", "",0', '\t\tP: "CoordAxisSign", "int", "Integer", "",1',
            f'\t\tP: "OriginalUpAxis", "int", "Integer", "",{up}', '\t\tP: "OriginalUpAxisSign", "int", "Integer", "",1',
            f'\t\tP: "UnitScaleFactor", "double", "Number", "",{unit:.9g}',
            f'\t\tP: "OriginalUnitScaleFactor", "double", "Number", "",{unit:.9g}',
            f'\t\tP: "TimeMode", "enum", "", "",{mode}', f'\t\tP: "TimeSpanStart", "KTime", "Time", "",{start}',
            f'\t\tP: "TimeSpanStop", "KTime", "Time", "",{stop}',
            f'\t\tP: "CustomFrameRate", "double", "Number", "",{fps:.9g}', "\t}", "}"]
    counts = [("GlobalSettings", 1), ("Model", 1), ("NodeAttribute", 1), ("AnimationStack", 1),
              ("AnimationLayer", 1), ("AnimationCurveNode", n_cn), ("AnimationCurve", n_cv)]
    defs = ["Definitions:  {", "\tVersion: 100", f"\tCount: {sum(c for _n, c in counts)}"]
    defs += [f'\tObjectType: "{n}" {{\n\t\tCount: {c}\n\t}}' for n, c in counts]
    defs.append("}")
    docs = ["Documents:  {", "\tCount: 1", '\tDocument: 1000000, "Scene", "Scene" {', "\t\tProperties70:  {",
            '\t\t\tP: "SourceObject", "object", "", ""', '\t\t\tP: "ActiveAnimStackName", "KString", "", "", "Camera"',
            "\t\t}", "\t\tRootNode: 0", "\t}", "}", "References:  {", "}"]
    out = head + docs + defs + ["Objects:  {"] + objs + anim + ["}", "Connections:  {"] + conns + ["}"] \
        + fbx_anim.takes_section([("Camera", start, stop)], "Camera")
    fbx_bin.write(path, out, binary=binary)
    return len(frames)


def _quat(R):
    """xyzw quaternion of a rotation matrix."""
    t = R[0, 0] + R[1, 1] + R[2, 2]
    if t > 0:
        s = math.sqrt(t + 1.0) * 2
        q = [(R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s, 0.25 * s]
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
        q = [0.25 * s, (R[0, 1] + R[1, 0]) / s, (R[0, 2] + R[2, 0]) / s, (R[2, 1] - R[1, 2]) / s]
    elif R[1, 1] > R[2, 2]:
        s = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
        q = [(R[0, 1] + R[1, 0]) / s, 0.25 * s, (R[1, 2] + R[2, 1]) / s, (R[0, 2] - R[2, 0]) / s]
    else:
        s = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
        q = [(R[0, 2] + R[2, 0]) / s, (R[1, 2] + R[2, 1]) / s, 0.25 * s, (R[1, 0] - R[0, 1]) / s]
    q = np.array(q)
    return q / np.linalg.norm(q)


def write_maxscript(path, r, cam, frames, fps, z_up, mpu, name="EXRView_Camera", aspect=16 / 9, crop=None,
                    keep_time=False, size=None):
    """A 3ds Max script (.ms) that makes the camera itself – a Free camera keyed on every frame (place and
    horizontal field of view), the frame rate, the time range and the render size. Scripting ▸ Run Script…
    in 3ds Max; the scene's units are taken care of."""
    import camanim
    smp = _to_model(r, samples(r, cam, frames, float(r.FOV)))
    conv = mx._axis_fn(z_up, True, (mpu or 0.01) * 100.0)          # Z up, centimetres
    conv_n = mx._axis_fn(z_up, True, 1.0)
    kl, _shx, _shy = _crop_lens(crop)
    film_w = FILM_H_MM * max(0.05, aspect)
    rows = []
    for eye, tgt, up, fv in smp:
        d, u, rgt = _basis(conv_n(eye), conv_n(tgt), conv_n(up))
        p = conv(eye)
        fl = camanim.lens_of(fv) * kl
        hf = math.degrees(2.0 * math.atan(film_w / 2.0 / max(fl, 1e-3)))
        back = -d                                         # a Max camera looks along its -Z, up its +Y
        vals = list(rgt) + list(u) + list(back) + list(p) + [hf]
        rows.append("#(" + ",".join(f"{v:.7g}" for v in vals) + ")")
    f0 = (int(frames[0]) - 1) if (keep_time and len(frames)) else 0
    times = [f0 + i for i in range(len(frames))]
    a, b = times[0], max(times[-1], times[0] + 1)
    w, h = size if size else (1920, int(round(1920 / max(0.05, aspect))))
    lines = ["-- EXR View camera for 3ds Max: Scripting > Run Script... (or drag this file into a viewport)",
             f"-- {len(frames)} frame(s) at {fps:g} fps, picture {w} x {h}",
             "(",
             '\tlocal k = units.decodeValue "1cm"\t-- the units of the scene',
             "\tlocal t = #(" + ",".join(str(t) for t in times) + ")",
             "\tlocal m = #(" + ",\n\t\t".join(rows) + ")",
             f"\tframeRate = {int(round(fps))}",
             f"\tanimationRange = interval {a} {b}",
             f'\tlocal c = Freecamera name:(uniqueName "{name}")',
             "\tc.fovType = 1\t-- horizontal",
             "\twith animate on",
             "\t(",
             "\t\tfor i = 1 to m.count do at time t[i]",
             "\t\t(",
             "\t\t\tlocal d = m[i]",
             "\t\t\tc.transform = matrix3 [d[1],d[2],d[3]] [d[4],d[5],d[6]] [d[7],d[8],d[9]] ([d[10],d[11],d[12]] * k)",
             "\t\t\tc.fov = d[13]",
             "\t\t)",
             "\t)",
             f"\trenderWidth = {w}",
             f"\trenderHeight = {h}",
             "\tslidertime = t[1]",
             "\tselect c",
             "\tviewport.setCamera c",
             '\tformat "EXR View camera: % keys\\n" m.count',
             ")", ""]
    with open(path, "w", encoding="utf-8") as f_:
        f_.write("\n".join(lines))
    return len(frames)


def write_glb(path, r, cam, frames, fps, z_up, mpu, name="EXRView_Camera", aspect=16 / 9, crop=None, keep_time=False):
    """glTF 2.0 binary: a camera node (Y up, metres) with translation / rotation keys on every frame."""
    smp = _to_model(r, samples(r, cam, frames, float(r.FOV)))
    conv = mx._axis_fn(z_up, False, (mpu or 1.0))     # glTF: Y up, metres
    conv_n = mx._axis_fn(z_up, False, 1.0)
    T, Q = [], []
    prev = None
    for eye, tgt, up, _fv in smp:
        d, u, rgt = _basis(conv_n(eye), conv_n(tgt), conv_n(up))
        q = _quat(np.stack([rgt, u, -d], axis=1))     # glTF camera: looks along -Z, up +Y
        if prev is not None and float(np.dot(q, prev)) < 0:
            q = -q                                    # the short way between frames
        prev = q
        T.append(conv(eye))
        Q.append(q)
    T = np.asarray(T, np.float32)
    Q = np.asarray(Q, np.float32)
    f0 = (int(frames[0]) - 1) if (keep_time and len(frames)) else 0
    times = ((np.arange(len(frames)) + f0) / float(fps)).astype(np.float32)
    blobs = [times.tobytes(), T.tobytes(), Q.tobytes()]
    offs, buf = [], b""
    for b in blobs:
        offs.append(len(buf))
        buf += b + b"\0" * ((4 - len(b) % 4) % 4)
    n = len(frames)
    doc = {
        "asset": {"version": "2.0", "generator": "EXR View"},
        "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"name": name, "camera": 0, "translation": T[0].tolist(), "rotation": Q[0].tolist()}],
        "cameras": [{"type": "perspective", "name": name,
                     "perspective": {"yfov": 2 * math.atan(math.tan(math.radians(smp[0][3]) / 2) / _crop_lens(crop)[0]),
                                     "aspectRatio": float(aspect), "znear": 0.01}}],
        "buffers": [{"byteLength": len(buf)}],
        "bufferViews": [{"buffer": 0, "byteOffset": offs[0], "byteLength": len(blobs[0])},
                        {"buffer": 0, "byteOffset": offs[1], "byteLength": len(blobs[1])},
                        {"buffer": 0, "byteOffset": offs[2], "byteLength": len(blobs[2])}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": n, "type": "SCALAR",
                       "min": [float(times.min())], "max": [float(times.max())]},
                      {"bufferView": 1, "componentType": 5126, "count": n, "type": "VEC3"},
                      {"bufferView": 2, "componentType": 5126, "count": n, "type": "VEC4"}],
        "animations": [{"name": "Camera", "samplers": [{"input": 0, "output": 1, "interpolation": "LINEAR"},
                                                       {"input": 0, "output": 2, "interpolation": "LINEAR"}],
                        "channels": [{"sampler": 0, "target": {"node": 0, "path": "translation"}},
                                     {"sampler": 1, "target": {"node": 0, "path": "rotation"}}]}],
    }
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    with open(path, "wb") as f:
        total = 12 + 8 + len(js) + 8 + len(buf)
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(js), 0x4E4F534A))
        f.write(js)
        f.write(struct.pack("<II", len(buf), 0x004E4942))
        f.write(buf)
    return n
