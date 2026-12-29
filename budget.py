"""Budget (in the Check model panel): what the open model costs in Unreal – triangles and GPU vertices per
LOD, draw calls, texture memory as Unreal stores it (block compression + mips), collision, UVs – with
warnings for the chosen target (desktop / console, mobile, VR)."""
import html
import math
import os

import numpy as np

import model3d

TARGETS = [("Desktop / console", "desktop"), ("Mobile (Android)", "mobile"), ("VR", "vr")]
LIMITS = {   # triangles per asset, largest texture side, draw calls per asset, texture memory MB
    "desktop": dict(tris=300000, tex=4096, calls=12, vram=256),
    "mobile": dict(tris=30000, tex=2048, calls=4, vram=48),
    "vr": dict(tris=80000, tex=2048, calls=8, vram=96),
}
GREY = {"Roughness", "Metallic", "Occlusion", "Opacity", "Bump / Height", "Specular"}


def _pow2(n):
    return n > 0 and (n & (n - 1)) == 0


def _file_size(img):
    """(width, height) of the picture as stored in its file (the view may show a smaller copy)."""
    src = model3d.TEXTURE_SOURCES.get(id(img))
    path = src[0] if src else None
    if path and os.path.isfile(path):
        try:
            import OpenImageIO as oiio
            inp = oiio.ImageInput.open(path)
            if inp is not None:
                s = inp.spec()
                inp.close()
                return s.width, s.height, path
        except Exception:                    # noqa: BLE001
            pass
    return int(img.shape[1]), int(img.shape[0]), path


def _format(map_name, img, target):
    """(Unreal format name, bytes per pixel)."""
    has_alpha = img.ndim == 3 and img.shape[2] == 4 and int(img[..., 3].min()) < 250
    if target == "mobile":
        if map_name == "Normal":
            return "ASTC 4×4", 1.0
        return "ASTC 6×6", 16 / 36.0
    if map_name == "Normal":
        return "BC5", 1.0
    if map_name in GREY:
        return "BC4", 0.5
    if map_name == "Base colour" and has_alpha:
        return "BC3 / BC7 (alpha)", 1.0
    return "BC1", 0.5


def summary(model, lod_state=None, coll_state=None, target="desktop"):
    """The numbers compared in "Since opening"."""
    st = lod_state
    base = st["base"] if (st and st["mode"] == "made") else model
    tex = 0.0
    seen = set()
    maps = set()
    for mat in base.materials:
        for name, img in mat.maps.items():
            if img is None:
                continue
            maps.add((mat.name, name))
            if id(img) in seen:
                continue
            seen.add(id(img))
            w, h, _p = _file_size(img)
            tex += w * h * _format(name, img, target)[1] * (4 / 3) / (1024 * 1024)
    lo = np.min([me.positions.min(0) for me in base.meshes if len(me.positions)], axis=0) if base.meshes else np.zeros(3)
    hi = np.max([me.positions.max(0) for me in base.meshes if len(me.positions)], axis=0) if base.meshes else np.zeros(3)
    n_lods = len(st["tris"]) if st else 1
    coll = 0
    if coll_state and coll_state.get("shapes"):
        coll = sum(1 for o in coll_state["on"] if o)
    return dict(tris=sum(len(me.indices) // 3 for me in base.meshes), verts=sum(len(me.positions) for me in base.meshes),
                calls=len([me for me in base.meshes if len(me.indices)]), tex=tex, maps=maps, lods=n_lods,
                coll=coll, lo=np.asarray(lo, np.float64), hi=np.asarray(hi, np.float64),
                uvsets=max((len(getattr(me, "uv_list", []) or []) for me in base.meshes), default=0),
                missing=sum(len(getattr(mt, "missing", {})) for mt in base.materials))


# ---------------------------------------------------------------- moved / rotated / scaled, per object
XF_SAMPLES = 96


def xform_snapshot(model, groups, pivots, frames=None):
    """At open: for every object a few of its vertices (spread out) and its pivot, so that later the
    move / turn / scale done to it can be worked out from where those vertices are now."""
    rng = np.random.default_rng(7)
    snap = {"counts": [len(me.positions) for me in model.meshes], "objs": {},
            "frames": {n: np.array(f, np.float64) for n, f in (frames or {}).items()}}
    for name, ix, _t in groups:
        pairs = []
        for i in ix:
            n = len(model.meshes[i].positions)
            if n:
                pairs += [(i, int(j)) for j in range(n)] if n * len(ix) <= XF_SAMPLES else \
                    [(i, int(j)) for j in rng.choice(n, max(4, XF_SAMPLES // max(1, len(ix))), replace=False)]
        if len(pairs) > XF_SAMPLES * 2:
            pairs = [pairs[k] for k in rng.choice(len(pairs), XF_SAMPLES * 2, replace=False)]
        if not pairs:
            continue
        P = np.array([model.meshes[i].positions[j] for i, j in pairs], np.float64)
        # the extreme vertices too, so that the shape is well spread
        lo_hi = []
        for i in ix:
            Q = model.meshes[i].positions
            if len(Q):
                lo_hi += [(i, int(np.argmin(Q[:, a]))) for a in range(3)] + [(i, int(np.argmax(Q[:, a]))) for a in range(3)]
        pairs += lo_hi
        P = np.array([model.meshes[i].positions[j] for i, j in pairs], np.float64)
        piv = pivots.get(name)
        snap["objs"][name] = (pairs, P, None if piv is None else np.array(piv, np.float64))
    return snap


def _affine(A, B):
    """The affine map (M, t) with B ≈ A @ M.T + t; a similarity (turn + even scale) for flat shapes."""
    ca, cb = A.mean(0), B.mean(0)
    A0, B0 = A - ca, B - cb
    sv = np.linalg.svd(A0, compute_uv=False)
    if len(A) >= 4 and sv[-1] > 1e-6 * max(sv[0], 1e-30):
        X, *_ = np.linalg.lstsq(A0, B0, rcond=None)
        M = X.T
    else:                                          # flat or a line: rotation + uniform scale (Umeyama)
        H = A0.T @ B0
        U, S, Vt = np.linalg.svd(H)
        d = np.sign(np.linalg.det(Vt.T @ U.T)) or 1.0
        D = np.diag([1.0, 1.0, d])
        R = Vt.T @ D @ U.T
        var = float((A0 ** 2).sum())
        s = float((S * np.diag(D)).sum()) / var if var > 0 else 1.0
        M = s * R
    return M, cb - ca @ M.T


def _describe(M, t, pivot, fmt, size):
    """Short words for what (M, t) does: moved by … / turned … / scaled …"""
    out = []
    U, S, Vt = np.linalg.svd(M)
    R = U @ Vt
    if np.linalg.det(R) < 0:                        # mirrored
        out.append("mirrored")
        U[:, -1] *= -1
        S[-1] *= -1
        R = U @ Vt
    Sm = Vt.T @ np.diag(S) @ Vt                     # M = R @ Sm (stretch in the object's own axes)
    ang = float(np.degrees(np.arccos(np.clip((np.trace(R) - 1) / 2, -1, 1))))
    if ang > 0.05:
        w = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
        ax = ""
        if np.linalg.norm(w) > 1e-9:
            w = w / np.linalg.norm(w)
            k = int(np.argmax(np.abs(w)))
            if abs(w[k]) > 0.999:
                ax = f" around {'XYZ'[k]}"
        out.append(f"rotated {ang:.3g}°{ax}" if ax or ang < 179.9 else f"rotated {ang:.3g}°")
    sc = np.abs(S)
    if np.abs(sc - 1).max() > 1e-4:
        if np.ptp(sc) <= 1e-4 * sc.mean():
            out.append(f"scaled × {sc.mean():.4g}")
        else:
            dg = np.diag(Sm)
            if np.abs(Sm - np.diag(dg)).max() <= 1e-3 * np.abs(dg).max():
                out.append("scaled × " + " / ".join(f"{a}{v:.4g}" for a, v in zip(("X ", "Y ", "Z "), dg)))
            else:
                out.append("scaled unevenly (× " + " / ".join(f"{v:.3g}" for v in sorted(sc)) + ")")
    p = pivot
    mv = (p @ M.T + t) - p                          # where the pivot went
    parts = [f"{ax} {fmt(float(d))}" for ax, d in zip("XYZ", mv) if abs(d) > 1e-4 * max(size, 1e-12)]
    if parts:
        out.insert(0, "moved by " + ", ".join(parts))
    return out


def object_changes(main, model):
    """Moved / rotated / scaled per object since opening, and pivots moved on their own; None when it
    cannot be told (the vertices themselves were changed, e.g. by Fix)."""
    snap = getattr(main, "xform_open", None)
    if not snap or [len(me.positions) for me in model.meshes] != snap["counts"]:
        return None
    fmt = getattr(main, "_length_text", lambda v: f"{v:.4g}")
    pivots = getattr(main, "obj_pivots", {}) or {}
    lines = []
    any_geom = False
    for name, (pairs, A, piv) in snap["objs"].items():
        B = np.array([model.meshes[i].positions[j] for i, j in pairs], np.float64)
        size = float(np.linalg.norm(A.max(0) - A.min(0)))
        tol = 1e-4 * max(size, 1e-12)
        words = []
        M, t = np.identity(3), np.zeros(3)
        if np.abs(B - A).max() > 1e-6 * max(size, float(np.abs(A).max()), 1e-12):
            M, t = _affine(A, B)
            words = _describe(M, t, piv if piv is not None else (A.min(0) + A.max(0)) / 2, fmt, size)
            any_geom = any_geom or bool(words)
        now = pivots.get(name)
        f_open = snap.get("frames", {}).get(name)
        if name in getattr(main, "pivot_turned", set()) and f_open is not None and name in main.obj_frames:
            U, _S, Vt = np.linalg.svd(M)
            R = U @ Vt                                   # how the object itself turned
            rel = np.asarray(main.obj_frames[name], np.float64) @ (R @ f_open).T
            ang = float(np.degrees(np.arccos(np.clip((np.trace(rel) - 1) / 2, -1, 1))))
            if ang > 0.05:
                w = np.array([rel[2, 1] - rel[1, 2], rel[0, 2] - rel[2, 0], rel[1, 0] - rel[0, 1]])
                ax = ""
                if np.linalg.norm(w) > 1e-9:
                    w = w / np.linalg.norm(w)
                    k = int(np.argmax(np.abs(w)))
                    ax = f" around {'XYZ'[k]}" if abs(w[k]) > 0.999 else ""
                words.append(f"pivot turned {ang:.3g}°{ax}")
        if piv is not None and now is not None:          # the pivot moved apart from the object
            off = np.asarray(now, np.float64) - (piv @ M.T + t)
            parts = [f"{ax} {fmt(float(d))}" for ax, d in zip("XYZ", off) if abs(d) > tol]
            if parts:
                words.append("pivot moved by " + ", ".join(parts))
        if words:
            lines.append((name, words))
    po = getattr(main, "pivot_open", None)
    if po is not None and len(snap["objs"]) > 1 and not any_geom:    # the whole model's own pivot
        off = np.asarray(main.model_pivot, np.float64) - po[0]
        parts = [f"{ax} {fmt(float(d))}" for ax, d in zip("XYZ", off) if abs(d) > 1e-7]
        if parts:
            lines.append(("Model", ["pivot moved by " + ", ".join(parts)]))
    if not lines:
        return []
    if len(snap["objs"]) == 1:
        return [w[0].upper() + w[1:] for w in lines[0][1]]
    return [f"{name}: " + ", ".join(words) for name, words in lines]


def since_opening(main, target="desktop"):
    """What changed in the model since it was opened (a list of short lines), or None."""
    snap = getattr(main, "budget_open", None)
    m = main.viewer.model
    if snap is None or m is None:
        return None
    st = getattr(main, "lod_state", None)
    cs = getattr(main, "coll_state", None)
    now = summary(m, st, cs, target)
    was = snap.get(target) or snap.get("desktop")
    ch = []
    fmtn = lambda v: f"{v:,}".replace(",", " ")
    if now["tris"] != was["tris"]:
        ch.append(f"Triangles {fmtn(was['tris'])} → {fmtn(now['tris'])}")
    if now["lods"] != was["lods"]:
        ch.append(f"LODs: {was['lods'] if was['lods'] > 1 else 'none'} → {now['lods']} levels")
    if now["calls"] != was["calls"]:
        ch.append(f"Draw calls {was['calls']} → {now['calls']}")
    if abs(now["tex"] - was["tex"]) > 0.05:
        d = now["tex"] - was["tex"]
        ch.append(f"Texture memory {was['tex']:.1f} → {now['tex']:.1f} MB ({'+' if d > 0 else ''}{d:.1f})")
    added = sorted(now["maps"] - was["maps"])
    gone = sorted(was["maps"] - now["maps"])
    if added:
        ch.append("Maps added: " + ", ".join(f"{a[1]} ({a[0]})" for a in added))
    if gone:
        ch.append("Maps taken off: " + ", ".join(f"{a[1]} ({a[0]})" for a in gone))
    if now["missing"] != was["missing"]:
        ch.append(f"Missing textures {was['missing']} → {now['missing']}")
    if now["coll"] != was["coll"]:
        ch.append(f"Collision shapes {was['coll'] or 'none'} → {now['coll'] or 'none'}")
    if "uvsets" in was and now["uvsets"] != was["uvsets"]:
        ch.append(f"UV sets {was['uvsets']} → {now['uvsets']}")
    ch += list(getattr(m, "uv_changes", []) or [])    # Auto UV runs (each one undone with its Undo)
    if now["verts"] != was["verts"] and now["tris"] == was["tris"]:
        ch.append(f"Vertices {fmtn(was['verts'])} → {fmtn(now['verts'])} (split on UV seams / hard edges)")
    if getattr(m, "skeleton", None) is not None:
        # an animated model: its points are the pose on the animation bar, and it cannot be moved, turned or
        # scaled here – comparing them would only report the animation as "moved" / "size changed"
        return ch
    base = st["base"] if (st and st["mode"] == "made") else m
    per_obj = object_changes(main, base)
    if per_obj is not None:
        return ch + per_obj
    size_was, size_now = was["hi"] - was["lo"], now["hi"] - now["lo"]
    fmt = getattr(main, "_length_text", lambda v: f"{v:.4g}")
    diag = max(float(np.linalg.norm(size_was)), 1e-12)
    reach = float(max(np.abs(was["lo"]).max(), np.abs(was["hi"]).max(), np.abs(now["lo"]).max(),
                      np.abs(now["hi"]).max()))
    tol = max(1e-4 * diag, 2e-6 * reach)              # below this it is float rounding, not a change
    if np.abs(size_now - size_was).max() > tol:
        nz = size_was > tol
        ratio = size_now[nz] / size_was[nz] if nz.any() else np.array([1.0])
        if np.abs(np.sort(size_now) - np.sort(size_was)).max() <= tol:
            ch.append("Rotated")
        elif np.ptp(ratio) <= 1e-3 * max(float(ratio.mean()), 1e-12):
            ch.append(f"Scaled × {float(ratio.mean()):.4g}")
        else:
            ch.append("Size changed: " + " × ".join(fmt(float(v)) for v in size_was) + " → "
                      + " × ".join(fmt(float(v)) for v in size_now))
    mv = (now["lo"] + now["hi"]) / 2 - (was["lo"] + was["hi"]) / 2
    parts = [f"{ax} {fmt(float(d))}" for ax, d in zip("XYZ", mv) if abs(d) > tol]
    if parts:
        ch.append("Moved by " + ", ".join(parts))
    return ch


def report(main, target="desktop"):
    """(html, plain text) of the budget."""
    m = main.viewer.model
    if m is None:
        return "", ""
    st = getattr(main, "lod_state", None)
    base = st["base"] if (st and st["mode"] == "made") else m
    lim = LIMITS[target]
    warn, plain = [], []
    H = []

    def row(cells, head=False, cls=""):
        tag = "th" if head else "td"
        H.append("<tr>" + "".join(f"<{tag} style='padding:1px 8px 1px 0;{cls}'>{c}</{tag}>" for c in cells) + "</tr>")
        import re
        plain.append(html.unescape(re.sub(r"<[^>]+>", "", "   ".join(str(c) for c in cells))).strip())

    def title(t):
        H.append(f"<tr><td colspan=6 style='padding-top:8px;color:#9ad0ff'><b>{t}</b></td></tr>")
        plain.append("")
        plain.append(t)

    H.append("<table cellspacing=0>")
    # ---- geometry per LOD
    title("GEOMETRY")
    levels = [("Model", base.meshes)]
    if st and st["mode"] == "made":
        levels = [(f"LOD{k}", lv) for k, lv in enumerate(st["levels"])]
    elif st and st["mode"] == "file":
        levels = [(f"LOD{k}", [m.meshes[i] for i in g]) for k, g in enumerate(st["groups"])]
    row([""] + [n for n, _ in levels], head=True)
    tris = [sum(len(me.indices) // 3 for me in lv) for _n, lv in levels]
    verts = [sum(len(me.positions) for me in lv) for _n, lv in levels]
    row(["Triangles"] + [f"{t:,}".replace(",", "&nbsp;") for t in tris])
    row(["GPU vertices"] + [f"{v:,}".replace(",", "&nbsp;") for v in verts])
    lod0 = levels[0][1]
    calls = len([me for me in lod0 if len(me.indices)])
    mats = len({me.material for me in lod0})
    objs = len(getattr(main.objects_panel, "groups", []) or []) if st is None or st["mode"] != "file" else 1
    H.append(f"<tr><td colspan=6>Draw calls: <b>{calls}</b>  ({max(1, objs)} object(s), {mats} material(s))</td></tr>")
    plain.append(f"Draw calls   {calls}  ({max(1, objs)} object(s), {mats} material(s))")
    if tris[0] > lim["tris"]:
        warn.append(f"{tris[0]:,} triangles is a lot for {dict(TARGETS_R)[target]} – make LODs or reduce it".replace(",", " "))
    if calls > lim["calls"]:
        warn.append(f"{calls} draw calls – merging objects / materials makes it cheaper")
    if len(levels) == 1 and tris[0] > 5000 and getattr(main.viewer.model, "skeleton", None) is None:
        warn.append("No LODs – Model ▸ LODs and collision… makes them (or let Unreal make them)")

    # ---- textures
    title("TEXTURES  (memory in Unreal, with mips)")
    H.append("</table><table cellspacing=0 width='100%'>")
    seen, total = {}, 0.0
    for mat in base.materials:
        for name, img in mat.maps.items():
            if img is None or id(img) in seen:
                continue
            w, h, path = _file_size(img)
            fmt, bpp = _format(name, img, target)
            mb = w * h * bpp * (4 / 3) / (1024 * 1024)
            seen[id(img)] = mb
            total += mb
            flag = ""
            if not (_pow2(w) and _pow2(h)):
                flag = " ⚠"
                warn.append(f"{os.path.basename(path or name)} is {w} × {h} – not a power of two: Unreal "
                            "gives it no mips and no streaming (use 512, 1024, 2048 …)")
            if max(w, h) > lim["tex"]:
                flag = " ⚠"
                warn.append(f"{os.path.basename(path or name)} is {w} × {h} – larger than {lim['tex']} for this target")
            fname = html.escape(os.path.basename(path) if path else "embedded")
            H.append(f"<tr><td style='padding-top:3px'><b>{html.escape(name)}</b> <span style='color:#999'>"
                     f"{html.escape(mat.name)}</span><br><span style='color:#aaa'>{fname}</span><br>"
                     f"{w} × {h}{flag} · {fmt}</td><td align=right valign=top style='padding-top:3px'>"
                     f"<b>{mb:.1f} MB</b></td></tr>")
            plain.append(f"{name} ({mat.name})   {os.path.basename(path) if path else 'embedded'}   "
                         f"{w} x {h}   {fmt}   {mb:.1f} MB")
    if not seen:
        H.append("<tr><td>(no textures)</td></tr>")
    H.append(f"<tr><td style='padding-top:4px'><b>Total</b></td><td align=right style='padding-top:4px'>"
             f"<b>{total:.1f} MB</b></td></tr></table><table cellspacing=0>")
    plain.append(f"Total   {total:.1f} MB")
    if total > lim["vram"]:
        warn.append(f"{total:.0f} MB of textures – a lot for this target; smaller sizes save the most")
    for mat in base.materials:
        grey = [n for n in ("Occlusion", "Roughness", "Metallic") if n in mat.maps]
        if len(grey) >= 2 and "Roughness / Metallic" not in mat.maps:
            w, h, _p = _file_size(mat.maps[grey[0]])
            save = (len(grey) - 1) * w * h * 0.5 * (4 / 3) / (1024 * 1024)
            warn.append(f"{mat.name}: {', '.join(grey)} are separate – packed into one ORM picture they save "
                        f"about {save:.1f} MB and samplers (Maps ▸ Pack, in the picture view)")

    # ---- collision, UVs
    title("COLLISION AND UV")
    cs = getattr(main, "coll_state", None)
    def line(label, text):
        H.append(f"<tr><td colspan=6><b>{label}:</b> {text}</td></tr>")
        plain.append(f"{label}: {html.unescape(text)}")
    if cs and cs["shapes"]:
        on = [s for s, o in zip(cs["shapes"], cs["on"]) if o]
        line("Collision", f"{len(on)} × {html.escape(cs['label'])}, {sum(len(s.P) for s in on)} points ✓")
    else:
        line("Collision", "none – Unreal can make simple collision on import, or Model ▸ LODs and collision…")
    try:
        import meshcheck
        n_sets = meshcheck.uv_set_count(base)
    except Exception:                        # noqa: BLE001
        n_sets = 1 if any(getattr(me, "uv_list", None) for me in base.meshes) else 0
    if n_sets == 0:
        line("UV", "none ⚠")
        warn.append("No UVs – textures and lightmaps cannot be used")
    elif n_sets == 1:
        line("UV", "UV 1 · no lightmap UV (UV 2) – Unreal makes one (Generate Lightmap UVs)")
    else:
        line("UV", f"{n_sets} UV sets – UV 2 can be the lightmap UV")
    H.append("</table>")
    # ---- since opening
    ch = since_opening(main, target)
    if ch is not None:
        H.append("<p style='margin-top:8px;color:#9ad0ff'><b>SINCE OPENING</b></p>")
        plain.append("")
        plain.append("SINCE OPENING")
        if ch:
            H.append("<ul style='margin-left:-24px'>" + "".join(f"<li>{html.escape(c)}</li>" for c in ch) + "</ul>")
            plain += ["- " + c for c in ch]
        else:
            H.append("<p style='color:#999'>No changes.</p>")
            plain.append("No changes.")
    if warn:
        H.append("<p style='margin-top:8px;color:#e6aa3c'><b>Worth a look</b></p><ul style='margin-left:-24px'>")
        H += [f"<li style='color:#e6c08a'>{html.escape(w)}</li>" for w in warn]
        H.append("</ul>")
        plain.append("")
        plain.append("WORTH A LOOK")
        plain += ["- " + w for w in warn]
    else:
        H.append("<p style='margin-top:8px;color:#8fd19e'>Nothing stands out for this target.</p>")
    head = f"Budget – {os.path.basename(m.path)}   ({dict(TARGETS_R)[target]})"
    return "".join(H), head + "\n" + "\n".join(plain)


TARGETS_R = [(k, n) for n, k in TARGETS]


def make_page(main, QtCore, QtWidgets):
    """The Budget tab of the Check model panel."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(w)
    lay.setContentsMargins(0, 4, 0, 0)
    row = QtWidgets.QHBoxLayout()
    row.addWidget(QtWidgets.QLabel("Target"))
    cb = QtWidgets.QComboBox()
    for n, k in TARGETS:
        cb.addItem(n, k)
    cb.setCurrentIndex(max(0, cb.findData(main.settings.value("budget_target", "desktop"))))
    row.addWidget(cb, 1)
    lay.addLayout(row)
    view = QtWidgets.QTextBrowser()
    view.setOpenLinks(False)
    lay.addWidget(view, 1)
    br = QtWidgets.QHBoxLayout()
    b_ref = QtWidgets.QPushButton("Refresh")
    b_copy = QtWidgets.QPushButton("Copy as text")
    br.addWidget(b_ref)
    br.addWidget(b_copy)
    lay.addLayout(br)
    note = QtWidgets.QLabel("Memory as Unreal stores the textures (BC / ASTC compression, mips), not the file size.")
    note.setWordWrap(True)
    note.setStyleSheet("color:#999;")
    lay.addWidget(note)
    w._text = ""

    def refresh(*_):
        main.settings.setValue("budget_target", cb.currentData())
        try:
            h, t = report(main, cb.currentData())
        except Exception as ex:              # noqa: BLE001
            h, t = f"<p>Could not work it out: {html.escape(str(ex))}</p>", str(ex)
        view.setHtml(h)
        w._text = t

    def copy():
        QtWidgets.QApplication.clipboard().setText(w._text)
    cb.currentIndexChanged.connect(refresh)
    b_ref.clicked.connect(refresh)
    b_copy.clicked.connect(copy)
    w.refresh = refresh
    return w
