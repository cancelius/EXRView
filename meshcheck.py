"""
EXR View - model check: open / non-manifold edges, degenerate and duplicate faces, flipped
neighbours, loose parts, UV problems (overlaps, flipped, outside 0-1, missing), n-gons and loose
vertices (from the file itself, where the format keeps them). Only reads the model.
"""
import os
import re

import numpy as np

OK, WARN, INFO = "ok", "warn", "info"
MAX_HL = 400_000          # most highlight elements kept per check (drawing stays fast)
UV_RES = 2048             # UV map / overlap raster


def _weld(pos, tol):
    """Welded vertex id per vertex (vertices at the same place, e.g. split by UV seams, become one)."""
    q = np.round(pos / tol).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    return inv.reshape(-1)


def _components(n, a, b):
    """Connected component label per vertex (edges a-b), with min-label propagation + pointer jumping."""
    lab = np.arange(n, dtype=np.int64)
    if len(a) == 0:
        return lab
    for _ in range(200):
        m = np.minimum(lab[a], lab[b])
        new = lab.copy()
        np.minimum.at(new, a, m)
        np.minimum.at(new, b, m)
        for _j in range(30):
            nn = new[new]
            if np.array_equal(nn, new):
                break
            new = nn
        if np.array_equal(new, lab):
            break
        lab = new
    return lab


def _cap(arr):
    return arr if len(arr) <= MAX_HL else arr[:MAX_HL]


class Check:
    def __init__(self, key, title, count, level, desc, unit="", lines=None, tris=None, points=None):
        self.key, self.title, self.count, self.level, self.desc, self.unit = key, title, count, level, desc, unit
        self.lines = lines        # float32 (2n, 3) line segments to highlight
        self.tris = tris          # float32 (3n, 3) triangles to highlight
        self.points = points      # float32 (n, 3)

    def has_highlight(self):
        return any(x is not None and len(x) for x in (self.lines, self.tris, self.points))

    def value_text(self):
        if isinstance(self.count, str):
            return self.count
        return f"{self.count:,}{self.unit}".replace(",", " ")


def _set_of(m, s):
    """UV set s of a mesh (a mesh with fewer sets uses its last one, as the 3D view does), or None."""
    lst = [u for u in (getattr(m, "uv_list", None) or ([m.uvs] if m.uvs is not None else [])) if u is not None]
    return lst[min(max(0, int(s)), len(lst) - 1)] if lst else None


def analyze(model, progress=None, whole=True, uv_set=0):
    """A list of Check objects plus a dict of stats and UV images per material (UV checks on uv_set)."""
    meshes = model.meshes
    allpos = np.concatenate([m.positions for m in meshes]) if meshes else np.zeros((0, 3), np.float32)
    lo, hi = allpos.min(0), allpos.max(0)
    diag = float(np.linalg.norm(hi - lo)) or 1.0
    tol = diag * 1e-6

    totals = dict(tris=0, verts=0, vol=0.0, area=0.0, edges=0)
    open_e, nonman_e, flip_e = [], [], []
    degen_t, dup_t = [], []
    parts_total, small_parts_t, small_parts_n = 0, [], 0
    uv_missing, uv_flip_t, uv_out_t, uv_zero_t = [], [], [], []
    uv_by_mat, tile_by_mat = {}, {}
    uv_islands, seam_e, uv_sets = 0, [], []
    for k, m in enumerate(meshes):
        if progress:
            progress(k, len(meshes))
        pos = m.positions.astype(np.float64)
        tri = m.indices.reshape(-1, 3).astype(np.int64)
        totals["tris"] += len(tri)
        w = _weld(pos, tol)
        nv = int(w.max()) + 1 if len(w) else 0
        totals["verts"] += nv
        # representative position per welded vertex
        rep = np.zeros((nv, 3))
        rep[w] = pos
        T = w[tri]
        # degenerate faces: two corners at the same place, or (almost) no area
        e1, e2 = pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]]
        area2 = np.linalg.norm(np.cross(e1, e2), axis=1)
        degen = (T[:, 0] == T[:, 1]) | (T[:, 1] == T[:, 2]) | (T[:, 0] == T[:, 2]) | (area2 <= (tol * tol))
        totals["area"] += float(area2.sum()) / 2.0
        if len(tri):                                 # signed volume (closed meshes): sum of tetrahedra to 0, 0, 0
            c0 = pos.mean(0)
            a0, b0, d0 = pos[tri[:, 0]] - c0, pos[tri[:, 1]] - c0, pos[tri[:, 2]] - c0
            totals["vol"] += float(np.einsum("ij,ij->i", a0, np.cross(b0, d0)).sum()) / 6.0
        if degen.any():
            degen_t.append(pos[tri[degen]].reshape(-1, 3))
        good = ~degen
        Tg, trig = T[good], tri[good]
        # duplicate faces (same three corners)
        if len(Tg):
            st = np.sort(Tg, axis=1)
            _, first, cnt = np.unique(st, axis=0, return_index=True, return_counts=True)
            if (cnt > 1).any():
                dupkeys = st[first[cnt > 1]]
                mask = np.isin(st.view([("", st.dtype)] * 3).reshape(-1),
                               dupkeys.view([("", st.dtype)] * 3).reshape(-1))
                dup_t.append(rep[Tg[mask]].reshape(-1, 3))
        # edges
        if len(Tg):
            a = np.concatenate([Tg[:, 0], Tg[:, 1], Tg[:, 2]])
            b = np.concatenate([Tg[:, 1], Tg[:, 2], Tg[:, 0]])
            lo_e, hi_e = np.minimum(a, b), np.maximum(a, b)
            key = lo_e * nv + hi_e
            sign = np.where(a < b, 1, -1)
            uk, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
            totals["edges"] += len(uk)
            ssum = np.bincount(inv, weights=sign, minlength=len(uk))
            ek_lo, ek_hi = uk // nv, uk % nv
            seg = lambda sel: np.stack([rep[ek_lo[sel]], rep[ek_hi[sel]]], 1).reshape(-1, 3)
            bnd = cnt == 1
            if bnd.any():
                open_e.append(seg(bnd))
            nm = cnt > 2
            if nm.any():
                nonman_e.append(seg(nm))
            fl = (cnt == 2) & (ssum != 0)      # both faces walk the edge the same way: one is flipped
            if fl.any():
                flip_e.append(seg(fl))
            # loose parts
            lab = _components(nv, lo_e, hi_e)
            used = np.unique(Tg)
            roots = np.unique(lab[used])
            parts_total += len(roots)
            if len(roots) > 1:
                tri_lab = lab[Tg[:, 0]]
                order = np.argsort(tri_lab)
                sl, starts = np.unique(tri_lab[order], return_index=True)
                ends = np.append(starts[1:], len(order))
                for s, e in zip(starts, ends):
                    ids = order[s:e]
                    pts = rep[Tg[ids]].reshape(-1, 3)
                    size = float(np.linalg.norm(pts.max(0) - pts.min(0)))
                    if size < diag * 0.01 or (e - s) <= 2:
                        small_parts_n += 1
                        small_parts_t.append(pts)
        # UVs
        uvs_k = _set_of(m, uv_set)
        if uvs_k is None:
            uv_missing.append(m.name or f"mesh {k}")
        else:
            r = _uv_mesh(uvs_k, pos, trig, Tg, w, rep, nv)
            if r["zero"] is not None:
                uv_zero_t.append(r["zero"])
            if r["flip"] is not None:
                uv_flip_t.append(r["flip"])
            if r["out"] is not None:
                uv_out_t.append(r["out"])
            if r["seam"] is not None:
                seam_e.append(r["seam"])
            uv_islands += r["islands"]
            uv_by_mat.setdefault(m.material, []).append((r["U"], pos[trig], r["isl"]))
            tile_by_mat.setdefault(m.material, []).append((r["U"], r["isl"], r["mir"], r["seam_tiles"]))
        uv_sets.append(int(getattr(m, "uv_sets", 1 if m.uvs is not None else 0)))

    cat = lambda L: np.concatenate(L).astype(np.float32) if L else np.zeros((0, 3), np.float32)
    checks = []
    n_open = sum(len(x) // 2 for x in open_e)
    checks.append(Check("open", "Open edges", n_open, WARN if n_open else OK,
                        "Edges with a face on one side only: holes and open borders. Fine on planes, "
                        "leaves and cloth; a problem on closed objects (3D printing, booleans, shadows).",
                        lines=_cap(cat(open_e))))
    n_nm = sum(len(x) // 2 for x in nonman_e)
    checks.append(Check("nonmanifold", "Non-manifold edges", n_nm, WARN if n_nm else OK,
                        "Edges shared by more than two faces (fins, internal faces, T-junctions of surfaces).",
                        lines=_cap(cat(nonman_e))))
    n_fl = sum(len(x) // 2 for x in flip_e)
    checks.append(Check("flipped", "Flipped neighbours (normals)", n_fl, WARN if n_fl else OK,
                        "Edges between two faces that face opposite ways – one of them has its normal flipped.",
                        lines=_cap(cat(flip_e))))
    n_dg = sum(len(x) // 3 for x in degen_t)
    checks.append(Check("degenerate", "Degenerate faces", n_dg, WARN if n_dg else OK,
                        "Faces with (almost) no area: two corners in the same place or all three in a line.",
                        tris=_cap(cat(degen_t))))
    n_dp = sum(len(x) // 3 for x in dup_t)
    checks.append(Check("duplicate", "Duplicate faces", n_dp, WARN if n_dp else OK,
                        "Faces lying exactly on top of each other (z-fighting, doubled geometry).",
                        tris=_cap(cat(dup_t))))
    checks.append(Check("parts", "Separate parts", parts_total, INFO,
                        "Pieces of geometry that are not connected to each other (counted per mesh)."))
    checks.append(Check("smallparts", "Tiny loose parts", small_parts_n, WARN if small_parts_n else OK,
                        "Very small separate pieces (under 1 % of the model size, or 1–2 faces) – often "
                        "leftovers or stray faces.", tris=_cap(cat(small_parts_t))))
    # UV
    nuv = len(meshes) - len(uv_missing)
    checks.append(Check("uvmissing", "Meshes without UVs", len(uv_missing), WARN if uv_missing else OK,
                        "Meshes that have no texture coordinates" + (": " + ", ".join(uv_missing[:6]) +
                                                                      (" …" if len(uv_missing) > 6 else "")
                                                                      if uv_missing else ".")))
    ov_pct, ov_t, uv_imgs, uv_stats = _uv_overlaps(uv_by_mat, model)
    _attach_tile_stats(uv_imgs, tile_by_mat, model)
    checks.append(Check("uvoverlap", "Overlapping UVs", f"{ov_pct:.1f} %" if nuv else "–",
                        (WARN if ov_pct >= 0.5 else OK) if nuv else INFO,
                        "Share of the used UV area covered more than once (per material). Can be on purpose: "
                        "mirrored halves or repeated parts sharing texture space; a problem for lightmaps "
                        "and texture baking.", tris=_cap(ov_t)))
    n_uf = sum(len(x) // 3 for x in uv_flip_t)
    checks.append(Check("uvflipped", "Flipped (mirrored) UVs", n_uf, INFO if n_uf else OK,
                        "Faces whose UVs are mirrored compared with the rest of the mesh. Often on purpose "
                        "(mirrored halves); can break normal maps.", tris=_cap(cat(uv_flip_t))))
    n_uo = sum(len(x) // 3 for x in uv_out_t)
    checks.append(Check("uvout", "UVs outside 0–1", n_uo, INFO if n_uo else OK,
                        "Faces with UVs outside the 0–1 square: fine for tiling textures and UDIMs, wrong for "
                        "a single texture atlas.", tris=_cap(cat(uv_out_t))))
    n_uz = sum(len(x) // 3 for x in uv_zero_t)
    checks.append(Check("uvzero", "Zero-area UVs", n_uz, WARN if n_uz else OK,
                        "Faces whose UVs collapse to a line or a point (the texture is smeared there).",
                        tris=_cap(cat(uv_zero_t))))
    n_seam = sum(len(x) // 2 for x in seam_e)
    checks.append(Check("uvseams", "UV seams", n_seam, INFO,
                        "Edges where the surface is cut apart in UV (one 3D edge, two UV edges).",
                        lines=_cap(cat(seam_e))))
    # from the file itself: polygons and loose vertices
    if whole:
        checks.extend(polygon_info(model))
        if getattr(model, "loose_removed", False):     # Check model ▸ Fix removed them in the loaded model
            checks = [Check("loosev", "Loose vertices", 0, OK, "Removed by Fix – the file still has them; "
                            "Model ▸ Export… writes the model without them.") if c.key == "loosev" else c
                      for c in checks]
    else:                              # one object: n-gons and loose vertices come from the whole file
        checks.append(Check("ngons", "N-gons / loose vertices", "–", INFO,
                            "Read from the file for the whole model – select nothing to see them."))
    stats = {"tris": totals["tris"], "verts": totals["verts"], "meshes": len(meshes),
             "volume": abs(totals["vol"]), "area": totals["area"], "open_edges": n_open,
             "edges": totals["edges"],
             "materials": len(model.materials) if whole else len({m.material for m in meshes}),
             "size": (hi - lo).tolist(), "diag": diag}
    sets = sorted(set(uv_sets))
    stats["uv"] = {"islands": uv_islands, "seams": n_seam, "space": uv_stats.get("space", 0.0),
                   "overlap": ov_pct, "mirrored": n_uf, "outside": n_uo,
                   "sets": ("–" if not sets else str(sets[0]) if len(sets) == 1 else f"{sets[0]}–{sets[-1]}"),
                   "per_mat": uv_stats.get("per_mat", {})}
    return checks, stats, uv_imgs


def _uv_mesh(uvs, pos, trig, Tg, w, rep, nv):
    """UV facts of one mesh for one UV set: per-face UVs, islands, seams, mirrored / outside / zero faces."""
    uv = uvs.astype(np.float64).copy()
    uv[:, 1] = 1.0 - uv[:, 1]                   # back to the file's orientation (V up)
    U = uv[trig]
    res = {"U": U, "zero": None, "flip": None, "out": None, "seam": None, "islands": 0, "isl": None,
           "mir": np.zeros(len(U), bool), "seam_tiles": {}}
    d1, d2 = U[:, 1] - U[:, 0], U[:, 2] - U[:, 0]
    uarea = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    zero = np.abs(uarea) < 1e-12
    if zero.any():
        res["zero"] = pos[trig[zero]].reshape(-1, 3)
    # "flipped": the UV winding is opposite to most of the mesh (mirrored islands show up here)
    sgn = np.sign(uarea[~zero])
    if len(sgn):
        major = 1.0 if (sgn > 0).sum() >= (sgn < 0).sum() else -1.0
        fl = (~zero) & (np.sign(uarea) == -major)
        res["mir"] = fl
        if fl.any():
            res["flip"] = pos[trig[fl]].reshape(-1, 3)
    out = ((U < -1e-4) | (U > 1 + 1e-4)).any(axis=(1, 2))
    if out.any():
        res["out"] = pos[trig[out]].reshape(-1, 3)
    # UV islands: faces connected through shared corners that are shared in UV too
    uq = np.round(uv / 1e-6).astype(np.int64)
    key = np.column_stack([w, uq])
    _, uw = np.unique(key, axis=0, return_inverse=True)
    uw = uw.reshape(-1)
    UW = uw[trig]
    if len(UW):
        ua = np.concatenate([UW[:, 0], UW[:, 1], UW[:, 2]])
        ub = np.concatenate([UW[:, 1], UW[:, 2], UW[:, 0]])
        nuw = int(uw.max()) + 1
        lab = _components(nuw, ua, ub)
        res["isl"] = lab[UW[:, 0]]
        res["islands"] = len(np.unique(res["isl"]))
        # seams: edges that join two faces in 3D but are cut apart in UV
        a3 = np.concatenate([Tg[:, 0], Tg[:, 1], Tg[:, 2]])
        b3 = np.concatenate([Tg[:, 1], Tg[:, 2], Tg[:, 0]])
        k3 = np.minimum(a3, b3) * nv + np.maximum(a3, b3)
        kuv = np.minimum(ua, ub) * nuw + np.maximum(ua, ub)
        u3, inv3, c3 = np.unique(k3, return_inverse=True, return_counts=True)
        pairs = np.unique(np.column_stack([inv3, kuv]), axis=0)
        nuvk = np.bincount(pairs[:, 0], minlength=len(u3))
        seam = (c3 == 2) & (nuvk > 1)
        if seam.any():
            sl, sh = u3[seam] // nv, u3[seam] % nv
            res["seam"] = np.stack([rep[sl], rep[sh]], 1).reshape(-1, 3)
            # which UV tile each seam lies in (by the middle of its UV edges), for the per-tile numbers
            rows = pairs[seam[pairs[:, 0]]]
            uvpos = np.zeros((nuw, 2))
            uvpos[uw] = uv
            mid = (uvpos[rows[:, 1] // nuw] + uvpos[rows[:, 1] % nuw]) / 2
            tl = np.floor(mid + 1e-9).astype(np.int64)
            uniq = np.unique(np.column_stack([rows[:, 0], tl]), axis=0)
            tk, tc = np.unique(uniq[:, 1:], axis=0, return_counts=True)
            res["seam_tiles"] = {(int(a), int(b)): int(c) for (a, b), c in zip(tk, tc)}
    return res


def _attach_tile_stats(imgs, tile_by_mat, model):
    """Islands, seams, mirrored faces and face count for every UV tile of every material."""
    for mi, parts in tile_by_mat.items():
        name = model.materials[mi].name if mi < len(model.materials) else f"material {mi}"
        d = imgs.get(name)
        if not d or not d.get("tiles"):
            continue
        acc, off = {}, 0
        for U, isl, mir, seam_tiles in parts:
            if len(U) == 0:
                continue
            I = (isl if isl is not None else np.zeros(len(U), np.int64)) + off
            off = int(I.max()) + 1
            tl = np.floor(U.mean(axis=1) + 1e-9).astype(np.int64)
            for (a, b) in {tuple(x) for x in np.unique(tl, axis=0).tolist()}:
                sel = (tl[:, 0] == a) & (tl[:, 1] == b)
                e = acc.setdefault((a, b), {"isl": set(), "mirrored": 0, "faces": 0, "seams": 0})
                e["isl"].update(np.unique(I[sel]).tolist())
                e["mirrored"] += int(mir[sel].sum()) if mir is not None else 0
                e["faces"] += int(sel.sum())
            for k, c in (seam_tiles or {}).items():
                acc.setdefault(k, {"isl": set(), "mirrored": 0, "faces": 0, "seams": 0})["seams"] += c
        for tile in d["tiles"]:
            e = acc.get((int(round(tile["uv"][0])), int(round(tile["uv"][1]))))
            if e:
                tile.update(islands=len(e["isl"]), mirrored=e["mirrored"], faces=e["faces"], seams=e["seams"])


TD_COLOURS = [(0.15, 0.25, 0.95), (0.2, 0.65, 1.0), (0.25, 0.85, 0.35), (1.0, 0.85, 0.2), (1.0, 0.25, 0.15)]
TD_ZERO = (0.9, 0.2, 0.9)           # faces with no UV area


def texel_density(d, res, mpu):
    """Per-face texel density (pixels per metre, or per unit when mpu is None) and the face areas."""
    a3, a2 = d.get("A3"), d.get("A2")
    if a3 is None or a2 is None:
        return None, None
    a3 = a3.astype(np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        dens = float(res) * np.sqrt(a2.astype(np.float64) / a3) / (mpu or 1.0)
    dens[~np.isfinite(dens) | (a3 <= 0)] = np.nan
    return dens, a3


def td_summary(dens, area):
    """(area-weighted average, low (5 %), high (95 %)) of the densities, or None."""
    ok = np.isfinite(dens) & (dens > 0) & (area > 0)
    if not ok.any():
        return None
    v, w = dens[ok], area[ok]
    avg = float((v * w).sum() / w.sum())
    order = np.argsort(v)
    cw = np.cumsum(w[order]) / w.sum()
    lo = float(v[order][min(len(v) - 1, np.searchsorted(cw, 0.05))])
    hi = float(v[order][min(len(v) - 1, np.searchsorted(cw, 0.95))])
    return avg, lo, hi


def td_heat_items(d, dens, ref):
    """Triangles to colour in 3D: blue = under half the reference density … red = over twice it."""
    P = d.get("P")
    if P is None or dens is None or not ref:
        return []
    items = []
    zero = ~np.isfinite(dens) | (dens <= 0)
    if zero.any():
        items.append(("tris", P[zero].reshape(-1, 3), TD_ZERO))
    r = np.log2(np.where(zero, 1.0, dens) / ref)
    edges = [-np.inf, -0.75, -0.25, 0.25, 0.75, np.inf]
    for k in range(5):
        sel = ~zero & (r >= edges[k]) & (r < edges[k + 1])
        if sel.any():
            items.append(("tris", P[sel].reshape(-1, 3), TD_COLOURS[k]))
    return items


def uv_set_label(model, k):
    """'UV 2' – with what it is when EXR View made or swapped it, e.g. 'UV 1 (new · baked)'."""
    lab = (getattr(model, "uv_labels", None) or {}).get(k)
    return f"UV {k + 1}" + (f"  ({lab})" if lab else "")


def uv_set_count(model):
    return max((len(getattr(m, "uv_list", [])) for m in model.meshes), default=0)


def _analyze_uv_set(model, s):
    """({material: UV images}, uv stats) for UV set s (0, 1 …) or -1 = all sets overlaid."""
    meshes = model.meshes
    allpos = np.concatenate([m.positions for m in meshes]) if meshes else np.zeros((0, 3), np.float32)
    diag = float(np.linalg.norm(allpos.max(0) - allpos.min(0))) if len(allpos) else 1.0
    tol = (diag or 1.0) * 1e-6
    by_mat, tile_by_mat, isl, seams, flips, outs = {}, {}, 0, 0, 0, 0
    for m in meshes:
        sets = list(enumerate(getattr(m, "uv_list", []) or []))
        sets = sets if s < 0 else [x for x in sets if x[0] == s]
        if not sets:
            continue
        pos = m.positions.astype(np.float64)
        tri = m.indices.reshape(-1, 3).astype(np.int64)
        w = _weld(pos, tol)
        nv = int(w.max()) + 1 if len(w) else 0
        rep = np.zeros((nv, 3))
        rep[w] = pos
        T = w[tri]
        e1, e2 = pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]]
        area2 = np.linalg.norm(np.cross(e1, e2), axis=1)
        good = ~((T[:, 0] == T[:, 1]) | (T[:, 1] == T[:, 2]) | (T[:, 0] == T[:, 2]) | (area2 <= tol * tol))
        Tg, trig = T[good], tri[good]
        for k, uvs in sets:
            r = _uv_mesh(uvs, pos, trig, Tg, w, rep, nv)
            isl += r["islands"]
            seams += 0 if r["seam"] is None else len(r["seam"]) // 2
            flips += 0 if r["flip"] is None else len(r["flip"]) // 3
            outs += 0 if r["out"] is None else len(r["out"]) // 3
            by_mat.setdefault(m.material, []).append((r["U"], pos[trig], r["isl"], k))
            tile_by_mat.setdefault(m.material, []).append((r["U"], r["isl"], r["mir"], r["seam_tiles"]))
    pct, _hl, imgs, st = _uv_overlaps(by_mat, model, overlay=(s < 0))
    _attach_tile_stats(imgs, tile_by_mat, model)
    return imgs, {"islands": isl, "seams": seams, "space": st.get("space", 0.0),
                  "overlap": None if s < 0 else pct, "mirrored": flips, "outside": outs,
                  "per_mat": st.get("per_mat", {})}


def uv_view(model, s):
    """UV images and stats of UV set s (cached); set 0 comes from the model check."""
    _c, stats, imgs = report_for(model)
    if s == 0:
        return imgs, stats["uv"]
    cache = _CACHE.setdefault("sets", {})
    if s not in cache:
        cache[s] = _analyze_uv_set(model, s)
        _disk_save()                                  # remember this UV set too
    im, st = cache[s]
    st = dict(st, sets=stats["uv"].get("sets", "–"))
    return im, st


# ------------------------------------------------------------------ UV overlaps
SET_TINTS = [(70, 120, 200), (215, 130, 50), (80, 170, 100), (185, 80, 185), (200, 190, 70), (70, 180, 190)]


def udim_of(u, v):
    """UDIM number of the tile starting at (u, v), or None outside the UDIM range."""
    u, v = int(round(u)), int(round(v))
    return 1001 + u + 10 * v if 0 <= u < 10 and v >= 0 else None


ALL_MATS = object()                    # key of the picture with every material's UVs
ALL_MATS_NAME = "All materials"


def _uv_overlaps(by_mat, model, overlay=False):
    """(% of used UV area covered twice or more, triangles to highlight, {material: RGB image}, stats)."""
    import cv2
    R = UV_RES
    total_px = over_px = 0
    hl, imgs, per_mat = [], {}, {}
    rng = np.random.default_rng(7)
    items = list(by_mat.items())
    if len(items) > 1:                 # several materials: also all of them in one picture
        items.append((ALL_MATS, [p for _mi, ps in items for p in ps]))
    for mi, parts in items:
        is_all = mi is ALL_MATS
        U = np.concatenate([p[0] for p in parts])
        P = np.concatenate([p[1] for p in parts])
        isl, off = [], 0
        for p in parts:
            if p[2] is not None:
                isl.append(p[2] + off)
                off += int(p[2].max()) + 1 if len(p[2]) else 0
            else:
                isl.append(np.zeros(len(p[0]), np.int64))
        I = np.concatenate(isl) if isl else np.zeros(len(U), np.int64)
        S = np.concatenate([np.full(len(p[0]), p[3] if len(p) > 3 else 0, np.int64) for p in parts])
        if len(U) == 0:
            continue
        if len(U) > 400_000:           # very dense meshes: check a sample of faces
            sel = np.random.default_rng(0).choice(len(U), 400_000, replace=False)
            U, P, I, S = U[sel], P[sel], I[sel], S[sel]
        # the real UV range in whole tiles (UVs that repeat in other tiles do not overlap)
        lo = np.floor(U.reshape(-1, 2).min(0) + 1e-6)
        hi = np.ceil(U.reshape(-1, 2).max(0) - 1e-6)
        hi = np.maximum(hi, lo + 1)
        span = float((hi - lo).max())
        wrapped = span > 8
        if wrapped:                    # very far apart: fold everything into one tile
            lo, span = np.zeros(2), 1.0
            Ut = U - np.floor(U.mean(axis=1, keepdims=True))
        else:
            Ut = U - lo
        px = Ut / span * (R - 1)
        px[:, :, 1] = (R - 1) - px[:, :, 1]
        # shrink each triangle a little towards its centre so neighbours sharing an edge do not count
        # each edge moved 0.75 px inwards (the triangle shrunk about its incentre); triangles thinner than
        # that cannot be told apart on the raster and are left out of the overlap count
        la = np.linalg.norm(px[:, 1] - px[:, 2], axis=1)
        lb = np.linalg.norm(px[:, 2] - px[:, 0], axis=1)
        lc = np.linalg.norm(px[:, 0] - px[:, 1], axis=1)
        per = la + lb + lc
        e1p, e2p = px[:, 1] - px[:, 0], px[:, 2] - px[:, 0]
        area_px = 0.5 * np.abs(e1p[:, 0] * e2p[:, 1] - e1p[:, 1] * e2p[:, 0])
        inr = 2.0 * area_px / np.maximum(per, 1e-12)
        inc = (px[:, 0] * la[:, None] + px[:, 1] * lb[:, None] + px[:, 2] * lc[:, None]) / np.maximum(per, 1e-12)[:, None]
        fac = np.clip((inr - 0.75) / np.maximum(inr, 1e-12), 0.0, 1.0)
        countable = inr > 0.75
        pxs = inc[:, None, :] + (px - inc[:, None, :]) * fac[:, None, None]
        tris = np.round(pxs * 16).astype(np.int32)          # 4 bits of sub-pixel precision
        full = np.round(px * 16).astype(np.int32)
        count = np.zeros((R, R), np.uint16)
        one = np.zeros((R, R), np.uint8)
        cover = np.zeros((R, R), np.uint8)
        img = np.full((R, R, 3), 28, np.uint8)
        uniq = np.unique(I)
        pal = {int(k): tuple(int(x) for x in (rng.integers(70, 150, 3))) for k in uniq}
        if overlay:                    # several UV sets on top of each other: one colour family per set
            first_set = {}
            for k_, s_ in zip(I.tolist(), S.tolist()):
                first_set.setdefault(k_, s_)
            for k_ in pal:
                base = np.array(SET_TINTS[first_set.get(k_, 0) % len(SET_TINTS)], float)
                pal[k_] = tuple(int(x) for x in np.clip(base + rng.integers(-25, 26, 3), 0, 255))
        bx0 = np.clip((tris[:, :, 0].min(1) >> 4) - 1, 0, R - 1)
        bx1 = np.clip((tris[:, :, 0].max(1) >> 4) + 2, 0, R)
        by0 = np.clip((tris[:, :, 1].min(1) >> 4) - 1, 0, R - 1)
        by1 = np.clip((tris[:, :, 1].max(1) >> 4) + 2, 0, R)
        for k in range(len(tris)):
            x0, x1, y0, y1 = bx0[k], bx1[k], by0[k], by1[k]
            if countable[k]:
                cv2.fillConvexPoly(one, tris[k], 1, lineType=cv2.LINE_8, shift=4)
                count[y0:y1, x0:x1] += one[y0:y1, x0:x1]   # only the triangle's box: fast on dense meshes
                one[y0:y1, x0:x1] = 0
            cv2.fillConvexPoly(img, full[k], pal[int(I[k])], lineType=cv2.LINE_8, shift=4)
            cv2.fillConvexPoly(cover, full[k], 1, lineType=cv2.LINE_8, shift=4)
        used = (count > 0) | (cover > 0)                  # space used: the whole triangles
        over = count > 1
        if overlay:                    # sets overlaid: covering each other is not an overlap
            over = np.zeros_like(used)
        nu, no = int(used.sum()), int(over.sum())
        # "space used": how much of the most-used UV tile is covered (normally the 0–1 square)
        best = (-1.0, 0, 0, 0, 0, (0, 0))
        tiles = []
        nt = int(round(span))
        for tu in range(nt):
            for tv in range(nt):
                q0 = (np.array([tu, tv], float)) / span * (R - 1)
                q1 = (np.array([tu + 1, tv + 1], float)) / span * (R - 1)
                x0, x1 = int(round(q0[0])), int(round(q1[0]))
                y0, y1 = int(round((R - 1) - q1[1])), int(round((R - 1) - q0[1]))
                sq = used[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
                cov = 100.0 * float(sq.sum()) / max(1, sq.size) if sq.size else 0.0
                if cov > 0 and not wrapped:
                    oq = over[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
                    nus = float(sq.sum())
                    uu, vv = float(lo[0] + tu), float(lo[1] + tv)
                    tiles.append({"uv": (uu, vv), "px": (max(0, x0), max(0, y0), max(0, x1), max(0, y1)),
                                  "space": cov, "overlap": 100.0 * float(oq.sum()) / nus if nus else 0.0,
                                  "udim": udim_of(uu, vv)})
                if cov > best[0]:
                    best = (cov, x0, y0, x1, y1, (lo[0] + tu, lo[1] + tv))
        space, sx0, sy0, sx1, sy1, tile = best
        space = max(0.0, space)
        if not is_all:
            total_px += nu
            over_px += no
        wire = np.zeros((R, R), np.uint8)
        cv2.polylines(wire, [x for x in full], True, 255, 1, lineType=cv2.LINE_AA, shift=4)
        if no and not is_all:
            ctr = px.mean(axis=1)
            samples = [ctr] + [ctr + (px[:, j] - ctr) * 0.6 for j in range(3)]
            hit = np.zeros(len(px), bool)
            for s in samples:
                xi = np.clip(np.round(s[:, 0]).astype(int), 0, R - 1)
                yi = np.clip(np.round(s[:, 1]).astype(int), 0, R - 1)
                hit |= over[yi, xi]
            if hit.any():
                hl.append(P[hit].reshape(-1, 3))
        name = ALL_MATS_NAME if is_all else \
            (model.materials[mi].name if mi < len(model.materials) else f"material {mi}")
        e1, e2 = P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]
        a3 = 0.5 * np.linalg.norm(np.cross(e1, e2), axis=1)                    # face area in model units²
        f1, f2 = U[:, 1] - U[:, 0], U[:, 2] - U[:, 0]
        a2 = 0.5 * np.abs(f1[:, 0] * f2[:, 1] - f1[:, 1] * f2[:, 0])             # face area in UV space
        imgs[name] = {"A3": a3.astype(np.float32), "A2": a2.astype(np.float32),
                      "P": P.astype(np.float32), "solid": img, "used": used, "over": over, "wire": wire, "lo": lo.copy(), "span": span,
                      "tile_px": (sx0, sy0, sx1, sy1), "wrapped": wrapped, "tile": tuple(tile),
                      "U": Ut + (0 if wrapped else lo), "I": I, "pal": pal,
                      "tiles": sorted(tiles, key=lambda x: (x["uv"][1], x["uv"][0]))}
        per_mat[name] = {"islands": len(uniq), "space": space,
                         "overlap": 100.0 * no / nu if nu else 0.0, "faces": len(px),
                         "tile": "0–1" if tuple(tile) == (0, 0) else f"u {tile[0]:g}–{tile[0] + 1:g}, v {tile[1]:g}–{tile[1] + 1:g}",
                         "range": f"{lo[0]:g}–{lo[0] + span:g} × {lo[1]:g}–{lo[1] + span:g}" if not wrapped
                         else "folded into 0–1"}
    pct = 100.0 * over_px / total_px if total_px else 0.0
    if ALL_MATS_NAME in imgs:          # the picture of all materials first in the list
        imgs = {ALL_MATS_NAME: imgs[ALL_MATS_NAME], **{k: v for k, v in imgs.items() if k != ALL_MATS_NAME}}
    pm = {k: v for k, v in per_mat.items() if k != ALL_MATS_NAME}
    space = max((v["space"] for v in pm.values()), default=0.0) if len(pm) == 1 else \
        (sum(v["space"] for v in pm.values()) / len(pm) if pm else 0.0)
    hlarr = np.concatenate(hl).astype(np.float32) if hl else np.zeros((0, 3), np.float32)
    return pct, hlarr, imgs, {"space": space, "per_mat": per_mat}


def render_uv(d, size, area="tile", wire=True, solid=True, overlap=True, frame=False, bg=None,
              wire_rgb=(210, 215, 222), wire_px=1, alpha=True, bg_opacity=1.0):
    """The UV map as an RGBA uint8 image of size × size (straight alpha).
    area "tile": the measured UV tile (normally 0–1) fills the image; "all": every tile in use."""
    import cv2
    S = int(size)
    U = d["U"].astype(np.float64)
    if area == "tile":
        lo, span = np.asarray(d["tile"], float), 1.0
    else:
        lo, span = np.asarray(d["lo"], float), float(d["span"])
    px = (U - lo) / span * S
    px[:, :, 1] = S - px[:, :, 1]
    keep = ~(((px[:, :, 0] < 0).all(1)) | ((px[:, :, 0] > S).all(1)) | ((px[:, :, 1] < 0).all(1)) |
             ((px[:, :, 1] > S).all(1)))
    px, I = px[keep], d["I"][keep]
    rgb = np.zeros((S, S, 3), np.float32)
    a = np.zeros((S, S), np.float32)
    if bg is not None:
        tile = max(1, int(round(S / span)))
        ck = cv2.resize(bg, (tile, tile), interpolation=cv2.INTER_AREA if bg.shape[0] > tile else cv2.INTER_LINEAR)
        reps = int(np.ceil(span)) + 2
        big = np.tile(ck, (reps, reps, 1)).astype(np.float32)
        ox = int(round((np.ceil(lo[0]) - lo[0]) / span * S)) % tile
        oy = int(round(((lo[1] + span) - np.floor(lo[1] + span)) / span * S)) % tile
        sx = (tile - ox) % tile
        rgb[:] = big[oy:oy + S, sx:sx + S][:S, :S]
        a[:] = float(bg_opacity)
    full = np.round(px * 16).astype(np.int32)
    if solid or overlap:
        c = px.mean(axis=1, keepdims=True)
        dd = px - c
        ln = np.linalg.norm(dd, axis=2, keepdims=True)
        sh = np.minimum(0.75, ln * 0.5)
        tris = np.round((c + dd * np.where(ln > 1e-9, (ln - sh) / np.maximum(ln, 1e-9), 0.0)) * 16).astype(np.int32)
        count = np.zeros((S, S), np.uint16)
        one = np.zeros((S, S), np.uint8)
        fill = np.zeros((S, S, 3), np.uint8)
        pal = d.get("pal") or {}
        bx0 = np.clip((tris[:, :, 0].min(1) >> 4) - 1, 0, S - 1)
        bx1 = np.clip((tris[:, :, 0].max(1) >> 4) + 2, 0, S)
        by0 = np.clip((tris[:, :, 1].min(1) >> 4) - 1, 0, S - 1)
        by1 = np.clip((tris[:, :, 1].max(1) >> 4) + 2, 0, S)
        for k in range(len(tris)):
            x0, x1, y0, y1 = bx0[k], bx1[k], by0[k], by1[k]
            if x1 <= x0 or y1 <= y0:
                continue
            cv2.fillConvexPoly(one, tris[k], 1, lineType=cv2.LINE_8, shift=4)
            count[y0:y1, x0:x1] += one[y0:y1, x0:x1]
            one[y0:y1, x0:x1] = 0
            if solid:
                cv2.fillConvexPoly(fill, full[k], pal.get(int(I[k]), (110, 115, 125)), lineType=cv2.LINE_8, shift=4)
        used = count > 0
        if solid:
            k_ = 0.55 if bg is not None else 1.0
            rgb[used] = rgb[used] * (1 - k_) + fill[used].astype(np.float32) * k_
            a[used] = np.maximum(a[used], 1.0)
        if overlap:
            ov = count > 1
            ka = 0.55
            rgb[ov] = rgb[ov] * (1 - ka) + np.array([235, 60, 50], np.float32) * ka if (solid or bg is not None) \
                else np.array([235, 60, 50], np.float32)
            a[ov] = np.maximum(a[ov], ka if not (solid or bg is not None) else 1.0)
    if wire:
        wm = np.zeros((S, S), np.uint8)
        cv2.polylines(wm, [x for x in full], True, 255, int(max(1, wire_px)), lineType=cv2.LINE_AA, shift=4)
        wa = wm.astype(np.float32) / 255.0
        col = np.asarray(wire_rgb, np.float32)
        # "over" compositing with straight alpha
        out_a = wa + a * (1 - wa)
        rgb = (col * wa[..., None] + rgb * (a * (1 - wa))[..., None]) / np.maximum(out_a, 1e-6)[..., None]
        a = out_a
    if frame:
        fr = np.zeros((S, S), np.uint8)
        q0 = (np.asarray(d["tile"], float) - lo) / span * S
        q1 = q0 + S / span
        cv2.rectangle(fr, (int(q0[0]), int(S - q1[1])), (int(q1[0]) - 1, int(S - q0[1]) - 1), 255,
                      max(1, S // 1024))
        fa = fr.astype(np.float32) / 255.0
        out_a = fa + a * (1 - fa)
        rgb = (np.array([255, 214, 107], np.float32) * fa[..., None] + rgb * (a * (1 - fa))[..., None]) / \
            np.maximum(out_a, 1e-6)[..., None]
        a = out_a
    if not alpha:
        base = np.full_like(rgb, 28.0)
        rgb = rgb * a[..., None] + base * (1 - a[..., None])
        a = np.ones_like(a)
    out = np.dstack([np.clip(rgb, 0, 255), np.clip(a * 255, 0, 255)]).astype(np.uint8)
    return out


# ------------------------------------------------------------------ polygons from the file
def _align(src_pts, model):
    """A function mapping file positions onto the shown model (bounding boxes matched), or None."""
    shown = np.concatenate([m.positions for m in model.meshes]).astype(np.float64)
    a_lo, a_hi = src_pts.min(0), src_pts.max(0)
    b_lo, b_hi = shown.min(0), shown.max(0)
    sa, sb = a_hi - a_lo, b_hi - b_lo
    ok = sa > 1e-12
    if not ok.any():
        return None
    ratios = sb[ok] / sa[ok]
    s = float(np.median(ratios))
    if s <= 0 or np.max(np.abs(ratios - s)) > 0.01 * s:
        return None                    # axes differ (e.g. converted up axis): counts only
    return lambda p: (p - a_lo) * s + b_lo


def _ngon_check(counts, outlines, loose_pts, lines_n, model, src_pts, fmt):
    checks = []
    counts = np.asarray(counts, np.int64)
    n_tri = int((counts == 3).sum())
    n_quad = int((counts == 4).sum())
    n_ngon = int((counts > 4).sum())
    n_bad = int((counts < 3).sum())
    f = _align(src_pts, model) if len(src_pts) else None
    seg = None
    if outlines and f is not None:
        segs = []
        for o in outlines[:MAX_HL // 4]:
            o = f(np.asarray(o, np.float64))
            segs.append(np.stack([o, np.roll(o, -1, axis=0)], 1).reshape(-1, 3))
        seg = np.concatenate(segs).astype(np.float32) if segs else None
    note = "" if f is not None or not n_ngon else "  (shown as numbers only: the file's axes differ from the view)"
    checks.append(Check("ngons", "N-gons (5+ sides)", n_ngon, WARN if n_ngon else OK,
                        f"Faces with more than four corners in the {fmt} file ({n_tri:,} triangles, "
                        f"{n_quad:,} quads). Game engines triangulate them, often badly; subdivision "
                        "and deformation suffer.".replace(",", " ") + note, lines=seg))
    if n_bad:
        checks.append(Check("badfaces", "Faces with 1–2 corners", n_bad, WARN,
                            "Broken faces in the file (fewer than three corners)."))
    lp = None
    if loose_pts is not None and len(loose_pts) and f is not None:
        lp = f(np.asarray(loose_pts, np.float64)).astype(np.float32)
    n_loose = int(len(loose_pts)) if loose_pts is not None else 0
    checks.append(Check("loosev", "Loose vertices", n_loose, WARN if n_loose else OK,
                        "Vertices in the file that no face uses.", points=_cap(lp) if lp is not None else None))
    if lines_n:
        checks.append(Check("lines", "Lines / curves / points", lines_n, INFO,
                            "Line, curve or point objects in the file (not shown in the 3D view)."))
    return checks


def polygon_info(model):
    path = model.path
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".obj":
            return _obj_info(path, model)
        if ext == ".fbx":
            with open(path, "rb") as fh:
                binary = fh.read(21) == b"Kaydara FBX Binary  \x00"
            if binary:
                return _fbx_info(path, model)
            return [Check("ngons", "N-gons (5+ sides)", "–", INFO, "Not checked: ASCII FBX file.")]
        if ext in (".usd", ".usda", ".usdc", ".usdz"):
            return _usd_info(path, model)
        if ext in (".glb", ".gltf"):
            return [Check("ngons", "N-gons (5+ sides)", "–", INFO,
                          "glTF / GLB keeps only triangles, so there are no n-gons to find.")]
    except Exception as e:
        return [Check("ngons", "N-gons (5+ sides)", "–", INFO, f"Could not read the faces from the file: {e}")]
    return [Check("ngons", "N-gons (5+ sides)", "–", INFO,
                  f"Not checked for {ext} files (the faces arrive as triangles).")]


def _obj_info(path, model):
    verts, faces, used = [], [], set()
    lines_n = 0
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("v "):
                p = line.split()
                if len(p) >= 4:
                    verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                ids = []
                for tok in line.split()[1:]:
                    s = tok.split("/")[0]
                    if s:
                        i = int(s)
                        ids.append(i - 1 if i > 0 else len(verts) + i)
                faces.append(ids)
                used.update(ids)
            elif line.startswith(("l ", "p ")):
                lines_n += 1
                for tok in line.split()[1:]:
                    s = tok.split("/")[0]
                    if s:
                        i = int(s)
                        used.add(i - 1 if i > 0 else len(verts) + i)
    V = np.asarray(verts, np.float64) if verts else np.zeros((0, 3))
    counts = [len(f) for f in faces]
    outlines = [V[f] for f in faces if len(f) > 4 and max(f) < len(V)]
    loose = [i for i in range(len(V)) if i not in used]
    return _ngon_check(counts, outlines, V[loose] if loose else None, lines_n, model, V, "OBJ")


def _fbx_info(path, model):
    import fbxreader
    root, _version = fbxreader.parse(path)
    objects = root.find("Objects")
    counts, outlines, loose, allp = [], [], [], []
    lines_n = 0
    for n in objects.children:
        if n.name != "Geometry":
            continue
        gtype = n.props[2] if len(n.props) > 2 else ""
        if gtype != "Mesh":
            lines_n += 1
            continue
        vnode, pnode = n.find("Vertices"), n.find("PolygonVertexIndex")
        if vnode is None or pnode is None:
            continue
        V = np.asarray(vnode.props[0], np.float64).reshape(-1, 3)
        pvi = np.asarray(pnode.props[0], np.int64)
        if len(pvi) == 0:
            continue
        ends = pvi < 0
        cv = np.where(ends, -pvi - 1, pvi)
        pe = np.nonzero(ends)[0]
        ps = np.concatenate([[0], pe[:-1] + 1])
        cnt = pe - ps + 1
        counts.extend(cnt.tolist())
        for s, c in zip(ps[cnt > 4], cnt[cnt > 4]):
            outlines.append(V[cv[s:s + c]])
        un = np.setdiff1d(np.arange(len(V)), cv)
        if len(un):
            loose.append(V[un])
        allp.append(V)
    # FBX objects have their own transforms: outlines are only drawn when one transform fits all
    P = np.concatenate(allp) if allp else np.zeros((0, 3))
    L = np.concatenate(loose) if loose else None
    return _ngon_check(counts, outlines, L, lines_n, model, P if len(allp) == 1 else np.zeros((0, 3)), "FBX")


def _usd_info(path, model):
    from pxr import Usd, UsdGeom
    stage = Usd.Stage.Open(path)
    xc = UsdGeom.XformCache(Usd.TimeCode.Default())
    counts, outlines, loose, allp = [], [], [], []
    lines_n = 0
    for prim in stage.Traverse():
        if prim.IsA(UsdGeom.BasisCurves) or prim.IsA(UsdGeom.Points):
            lines_n += 1
            continue
        if not prim.IsA(UsdGeom.Mesh):
            continue
        mesh = UsdGeom.Mesh(prim)
        pts = mesh.GetPointsAttr().Get()
        fvc = mesh.GetFaceVertexCountsAttr().Get()
        fvi = mesh.GetFaceVertexIndicesAttr().Get()
        if pts is None or fvc is None or fvi is None:
            continue
        M = np.asarray(xc.GetLocalToWorldTransform(prim), np.float64)
        V = np.asarray(pts, np.float64).reshape(-1, 3)
        V = V @ M[:3, :3] + M[3, :3]
        cnt = np.asarray(fvc, np.int64)
        idx = np.asarray(fvi, np.int64)
        counts.extend(cnt.tolist())
        starts = np.concatenate([[0], np.cumsum(cnt)[:-1]])
        for s, c in zip(starts[cnt > 4], cnt[cnt > 4]):
            outlines.append(V[idx[s:s + c]])
        un = np.setdiff1d(np.arange(len(V)), idx)
        if len(un):
            loose.append(V[un])
        allp.append(V)
    P = np.concatenate(allp) if allp else np.zeros((0, 3))
    return _ngon_check(counts, outlines, np.concatenate(loose) if loose else None, lines_n, model, P, "USD")


def report_text(model, checks, stats):
    lines = [f"Model check: {os.path.basename(model.path)}",
             f"{stats['meshes']} mesh(es), {stats['materials']} material(s), "
             f"{stats['tris']:,} triangles, {stats['verts']:,} vertices".replace(",", " ")]
    sx, sy, sz = stats["size"]
    lines.append(f"Size: {sx:.4g} × {sy:.4g} × {sz:.4g} {getattr(model, 'units', '') or 'units'}")
    lines.append("")
    mark = {OK: "OK  ", WARN: "!!  ", INFO: "i   "}
    for c in checks:
        lines.append(f"{mark[c.level]}{c.title}: {c.value_text()}")
    if model.warnings:
        lines.append("")
        lines += ["Note: " + w for w in model.warnings]
    return "\n".join(lines)


# ------------------------------------------------------------------ window
HL_COLOURS = {"open": (1.0, 0.15, 0.15), "nonmanifold": (1.0, 0.10, 0.95), "flipped": (1.0, 0.55, 0.0),
              "degenerate": (1.0, 0.95, 0.0), "duplicate": (0.70, 0.35, 1.0), "smallparts": (0.0, 0.90, 1.0),
              "uvoverlap": (1.0, 0.30, 0.25), "uvflipped": (0.40, 0.60, 1.0), "uvout": (1.0, 0.70, 0.30),
              "uvzero": (1.0, 0.95, 0.35), "uvseams": (0.30, 1.0, 0.55), "ngons": (1.0, 0.55, 0.0),
              "loosev": (1.0, 1.0, 1.0)}


def _qt():
    from PySide6 import QtCore, QtGui, QtWidgets
    return QtCore, QtGui, QtWidgets




# ------------------------------------------------------------------ side panels (inside the main window)
_CACHE = {}


CACHE_VERSION = 7                 # raise when the check changes, so old saved results are not used
CACHE_LIMIT = 1024 ** 3           # saved results kept on disk (oldest removed first)


def cache_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "EXRView", "check")


def _disk_key(model):
    """File name of the saved check of this model file (changes when the file changes), or None."""
    import hashlib
    p = getattr(model, "path", "") or ""
    if getattr(model, "edited", False):             # moved in EXR View: not what the file holds
        return None
    try:
        st = os.stat(p)
    except OSError:
        return None
    s = f"{CACHE_VERSION}|{os.path.normcase(os.path.abspath(p))}|{st.st_size}|{st.st_mtime_ns}"
    return hashlib.sha1(s.encode("utf-8")).hexdigest() + ".chk"


def _disk_load(model):
    import pickle, zlib
    k = _disk_key(model)
    if not k:
        return None
    f = os.path.join(cache_dir(), k)
    try:
        with open(f, "rb") as fh:
            d = pickle.loads(zlib.decompress(fh.read()))
        os.utime(f)                                   # recently used: kept longer
        return d if d.get("version") == CACHE_VERSION else None
    except Exception:
        return None


def _disk_save():
    """Write the current model's check (and any other UV sets worked out) to the cache folder."""
    import pickle, zlib, time
    k = _CACHE.get("disk_key")
    if not k or "result" not in _CACHE:
        return
    d = {"version": CACHE_VERSION, "path": _CACHE.get("path", ""), "time": _CACHE.get("time") or time.time(),
         "result": _CACHE["result"], "sets": _CACHE.get("sets", {})}
    try:
        folder = cache_dir()
        os.makedirs(folder, exist_ok=True)
        tmp = os.path.join(folder, k + ".tmp")
        with open(tmp, "wb") as fh:
            fh.write(zlib.compress(pickle.dumps(d, protocol=pickle.HIGHEST_PROTOCOL), 1))
        os.replace(tmp, os.path.join(folder, k))
        _prune(folder)
    except Exception:
        pass


def _prune(folder):
    files = []
    for n in os.listdir(folder):
        if n.endswith(".chk"):
            f = os.path.join(folder, n)
            try:
                st = os.stat(f)
                files.append((st.st_mtime, st.st_size, f))
            except OSError:
                pass
    total = sum(x[1] for x in files)
    for _mt, size, f in sorted(files):
        if total <= CACHE_LIMIT:
            break
        try:
            os.remove(f)
            total -= size
        except OSError:
            pass


def clear_disk_cache():
    """Remove every saved check; returns the number of files removed."""
    n = 0
    folder = cache_dir()
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            if name.endswith((".chk", ".tmp")):
                try:
                    os.remove(os.path.join(folder, name))
                    n += 1
                except OSError:
                    pass
    return n


def report_for(model, fresh=False):
    """The check of this model: computed once per loaded model, and saved on disk so that opening
    the same, unchanged file again shows it at once. fresh=True always works it out again."""
    import time
    key = id(model)
    if _CACHE.get("key") != key or fresh:
        _CACHE.clear()
        _CACHE["key"] = key
        _CACHE["disk_key"] = _disk_key(model)
        _CACHE["path"] = getattr(model, "path", "")
        saved = None if fresh else _disk_load(model)
        if saved is not None:
            _CACHE["result"] = saved["result"]
            _CACHE["sets"] = dict(saved.get("sets") or {})
            _CACHE["time"] = saved.get("time")
            _CACHE["from_disk"] = True
        else:
            _CACHE["result"] = analyze(model)
            _CACHE["time"] = time.time()
            _disk_save()
    return _CACHE["result"]


def _sub_model(model, sel):
    """The model with only the meshes in sel (for checking one object)."""
    import types
    return types.SimpleNamespace(meshes=[model.meshes[i] for i in sorted(sel) if i < len(model.meshes)],
                                 materials=model.materials, path=getattr(model, "path", ""),
                                 units=getattr(model, "units", ""), format=getattr(model, "format", ""))


UV_CHECKS = ("uvmissing", "uvoverlap", "uvflipped", "uvout", "uvzero", "uvseams")


def report_on_set(model, sel, uv_set):
    """The check (of the selection, or the whole model) with the UV checks done on UV set uv_set."""
    base = report_for_selection(model, sel) if sel else report_for(model)
    if not uv_set:
        return base
    key = (tuple(sorted(sel)) if sel else None, int(uv_set))
    c = _CACHE.setdefault("uvset", {})
    if key not in c:
        sub = _sub_model(model, sel) if sel else model
        checks2, stats2, imgs2 = analyze(sub, whole=not sel, uv_set=uv_set)
        by_key = {x.key: x for x in checks2 if x.key in UV_CHECKS}
        for x in by_key.values():
            x.title = f"{x.title}  (UV {int(uv_set) + 1})"
        checks = [by_key.get(x.key, x) for x in base[0]]
        stats = dict(base[1])
        stats["uv"] = stats2["uv"]
        c[key] = (checks, stats, imgs2)
    return c[key]


def report_for_selection(model, sel):
    """The check of the selected object only (kept while the model is open)."""
    report_for(model)
    key = tuple(sorted(sel))
    c = _CACHE.setdefault("sel", {})
    if key not in c:
        c[key] = analyze(_sub_model(model, sel), whole=False)
    return c[key]


def uv_view_selection(model, s, sel):
    _c, stats, imgs = report_for_selection(model, sel)
    if s == 0:
        return imgs, stats["uv"]
    key = (tuple(sorted(sel)), s)
    c = _CACHE.setdefault("selsets", {})
    if key not in c:
        c[key] = _analyze_uv_set(_sub_model(model, sel), s)
    im, st = c[key]
    return im, dict(st, sets=stats["uv"].get("sets", "–"))


def cached_info():
    """(True if the current result came from the saved checks, time it was worked out)."""
    return bool(_CACHE.get("from_disk")), _CACHE.get("time")


def forget():
    _CACHE.clear()


def make_widgets(main):
    QtCore, QtGui, QtWidgets = _qt()

    def header(title, on_close):
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        lb = QtWidgets.QLabel(f"<b>{title}</b>")
        row.addWidget(lb)
        row.addStretch(1)
        b = QtWidgets.QToolButton()
        b.setText("✕")
        b.setAutoRaise(True)
        b.setToolTip("Close")
        b.clicked.connect(on_close)
        row.addWidget(b)
        return row

    def selection_row():
        """'Object: name   [Whole model]' – shown while an object is selected."""
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        lb = QtWidgets.QLabel()
        lb.setStyleSheet("color:#ff9f40;")
        row.addWidget(lb, 1)
        b = QtWidgets.QToolButton()
        b.setText("Whole model")
        b.setToolTip("Clear the selection (or click an empty place in the 3D view)")
        b.clicked.connect(lambda: main.select_objects(set()))
        row.addWidget(b)
        w.label = lb
        w.setVisible(False)
        return w

    def sync_selection_row(w):
        sel = getattr(main, "sel_meshes", set())
        w.setVisible(bool(sel))
        if sel:
            w.label.setText(f"Object: <b>{getattr(main, 'sel_name', '')}</b>")

    # ---------------- check bar ----------------
    class CheckBar(QtWidgets.QWidget):
        def __init__(self):
            super().__init__()
            self.checks, self.stats = [], {}
            self.setMinimumWidth(220)
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(6, 4, 6, 6)
            lay.addLayout(header("Check model", lambda: main.toggle_check_panel(False)))
            self.sel_row = selection_row()
            lay.addWidget(self.sel_row)
            # two tabs: the problems found, and what the model costs in Unreal
            self.tabs = QtWidgets.QTabWidget()
            outer = lay
            page = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(page)
            lay.setContentsMargins(0, 4, 0, 0)
            self.tabs.addTab(page, "Problems")
            import budget
            self.budget = budget.make_page(main, QtCore, QtWidgets)
            self.tabs.addTab(self.budget, "Budget")
            self.tabs.setTabToolTip(1, "What the model costs in Unreal: triangles and vertices per LOD, draw calls,\n"
                                       "texture memory, collision, UVs – with hints for the chosen target")
            self.tabs.currentChanged.connect(lambda k: self.budget.refresh() if k == 1 else None)
            outer.addWidget(self.tabs, 1)
            self.lbl_stats = QtWidgets.QLabel()
            self.lbl_stats.setWordWrap(True)
            lay.addWidget(self.lbl_stats)
            self.ck_all = QtWidgets.QCheckBox("Show all in 3D")
            self.ck_all.setTristate(True)
            self.ck_all.setToolTip("Tick / untick every problem that can be shown in the 3D view")
            self.ck_all.clicked.connect(self._all_clicked)
            lay.addWidget(self.ck_all)
            self.tree = QtWidgets.QTreeWidget()
            self.tree.setHeaderHidden(True)
            self.tree.setColumnCount(2)
            self.tree.setRootIsDecorated(False)
            self.tree.header().setStretchLastSection(False)
            self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
            self.tree.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
            self.tree.itemChanged.connect(lambda *_: (self._remember(), self.apply_hl()))
            self._choice, self._choice_model = {}, None    # the boxes ticked / unticked by hand (this model)
            self.tree.currentItemChanged.connect(self._show_desc)
            lay.addWidget(self.tree, 1)
            self.lbl_since = QtWidgets.QLabel()
            self.lbl_since.setWordWrap(True)
            self.lbl_since.setTextFormat(QtCore.Qt.RichText)
            self.lbl_since.setStyleSheet("QLabel { border-top: 1px solid #555; padding-top: 4px; }")
            self.lbl_since.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            lay.addWidget(self.lbl_since)
            self.lbl_desc = QtWidgets.QLabel("Click a line for an explanation; tick it to see where it is.")
            self.lbl_desc.setWordWrap(True)
            self.lbl_desc.setStyleSheet("color:#aaa;")
            self.lbl_desc.setMinimumHeight(60)
            self.lbl_desc.setAlignment(QtCore.Qt.AlignTop)
            lay.addWidget(self.lbl_desc)
            self.ck_xray = QtWidgets.QCheckBox("Show through the model")
            self.ck_xray.setChecked(True)
            self.ck_xray.toggled.connect(lambda *_: self.apply_hl())
            lay.addWidget(self.ck_xray)
            row = QtWidgets.QHBoxLayout()
            row.addWidget(QtWidgets.QLabel("Lines:"))
            self.cb_size = QtWidgets.QComboBox()
            self.cb_size.addItems(["Normal", "Thick", "Extra thick"])
            self.cb_size.setToolTip("How thick the problem lines and dots are drawn in the 3D view;\n"
                                    "Thick and Extra thick also outline marked faces")
            try:
                self.cb_size.setCurrentIndex(int(main.settings.value("hl_size", 1)))
            except (TypeError, ValueError):
                self.cb_size.setCurrentIndex(1)
            self.cb_size.currentIndexChanged.connect(self._size_changed)
            row.addWidget(self.cb_size, 1)
            self.ck_halo = QtWidgets.QCheckBox("Dark edge")
            self.ck_halo.setToolTip("Draw a dark edge around the lines and dots so they stand out on any colour")
            self.ck_halo.setChecked(main.settings.value("hl_halo", "true") in (True, "true"))
            self.ck_halo.toggled.connect(self._size_changed)
            row.addWidget(self.ck_halo)
            lay.addLayout(row)
            tip = QtWidgets.QLabel("Double-click a line to change its colour (right-click: reset).")
            tip.setWordWrap(True)
            tip.setStyleSheet("color:#999;")
            lay.addWidget(tip)
            self.tree.itemDoubleClicked.connect(self._pick_colour)
            self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            self.tree.customContextMenuRequested.connect(self._colour_menu)
            self._size_changed()
            g = QtWidgets.QGridLayout()
            for k, (txt, fn, tip) in enumerate((
                    ("Check again", lambda *_: self.run(fresh=True), "Work the check out again (not from the saved results)"),
                    ("Copy report", self._copy, "Copy the report as text"),
                    ("Save report…", self._save_report, "Save the report as a text file next to the model"),
                    ("Why and how to fix…", lambda *_: main.show_model_guide(),
                     "Why 3D models (AI, scans, other programs) come with problems, the order to prepare one and\n"
                     "what to do when a result is not good enough"))):
                b = QtWidgets.QPushButton(txt)
                b.setToolTip(tip)
                b.clicked.connect(fn)
                g.addWidget(b, k // 2, k % 2)
            self.btn_fix = QtWidgets.QPushButton("Fix")
            self.btn_fix.setToolTip("Simple repairs: remove degenerate / duplicate faces and tiny loose parts, turn\n"
                                    "flipped faces round, remove unused vertices – on the selected objects, else\n"
                                    "the whole model. Ctrl+Z undoes; Model ▸ Export… saves the result.")
            self.fix_menu = QtWidgets.QMenu(self.btn_fix)
            self.fix_menu.aboutToShow.connect(self._fill_fix_menu)
            self.btn_fix.setMenu(self.fix_menu)
            g.addWidget(self.btn_fix, 2, 0)
            lay.addLayout(g)

        def _fill_fix_menu(self):
            import meshfix
            m = self.fix_menu
            m.clear()
            cnt = {c.key: c.count for c in self.checks}
            sel = bool(getattr(main, "sel_meshes", set()))
            hd = m.addAction("On the selected object(s)" if sel else "On the whole model")
            hd.setEnabled(False)
            todo = []
            animated = getattr(main.viewer.model, "skeleton", None) is not None
            for key, label in meshfix.FIXES:
                n = cnt.get(key)
                if animated and key in ("smallparts", "unused"):
                    a = m.addAction(f"{label}  – off for animated models")
                    a.setEnabled(False)
                    a.setToolTip("It removes vertices – the skin weights are kept per vertex,\n"
                                 "so the animation would tear the mesh")
                    continue
                if key == "unused":
                    n = cnt.get("loosev")
                    ok = isinstance(n, int) and n > 0
                    a = m.addAction(f"{label}  ({n})" if ok else f"{label}  – none")
                    a.setEnabled(ok)
                    a.setToolTip("Vertices that no face uses (they also go with the other fixes)")
                    a.triggered.connect(lambda *_: main.fix_model(["unused"]))
                    if ok:
                        todo.append("unused")
                    continue
                ok = isinstance(n, int) and n > 0
                a = m.addAction(f"{label}  ({n})" if ok else f"{label}  – none")
                a.setEnabled(ok)
                if key == "flipped" and ok:
                    a.setToolTip("Neighbouring faces are made to agree; in each piece the way most faces\n"
                                 "already face wins. The count above is edges, not faces.")
                a.triggered.connect(lambda *_, k=key: main.fix_model([k]))
                if ok:
                    todo.append(key)
            m.addSeparator()
            a = m.addAction("Fix all of these")
            a.setEnabled(bool(todo))
            a.triggered.connect(lambda *_: main.fix_model(list(dict.fromkeys(todo + ([] if animated else ["unused"])))))
            m.addSeparator()
            nm = m.addMenu("Normals (shading)")
            nm.setToolTip("Work the normals out again from the faces – e.g. for a hard-surface model that\n"
                          "looks soft all over. Vertices are split where an edge stays hard.")
            for label, ang in (("Auto smooth 30° – edges sharper than that stay hard", 30.0),
                               ("Auto smooth 45°", 45.0), ("Auto smooth 60°", 60.0),
                               ("Flat – every face on its own", 0.0), ("Smooth – all edges soft", 180.0)):
                a = nm.addAction(label)
                a.setEnabled(not animated)
                a.triggered.connect(lambda *_, g=ang: main.renormal_model(g))
            if animated:
                nm.setTitle("Normals (shading) – off for animated models")
            m.addSeparator()
            n_open = cnt.get("open")
            info = m.addAction("Open edges, non-manifold edges and UV problems need a 3D program")
            info.setEnabled(False)

        def run(self, fresh=True):
            model = main.viewer.model
            if model is None:
                return
            if getattr(model, "skeleton", None) is not None:
                main.anim_bar.go_rest("Check model")     # checked as rigged, not in a pose of the animation
            if self.tabs.currentIndex() == 1:
                self.budget.refresh()            # the Budget tab follows the model too
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
            try:
                sel = getattr(main, "sel_meshes", set())
                if fresh:
                    report_for(model, fresh=True)
                uvs = int(getattr(main.viewer.r3d, "uv_set", 0) or 0) if main.viewer.r3d else 0
                self.checks, self.stats, _imgs = report_on_set(model, sel, uvs)
                sync_selection_row(self.sel_row)
            except Exception as e:
                QtWidgets.QApplication.restoreOverrideCursor()
                self.lbl_stats.setText(f"The check failed: {e}")
                return
            QtWidgets.QApplication.restoreOverrideCursor()
            s = self.stats
            sx, sy, sz = s["size"]
            n_warn = sum(1 for c in self.checks if c.level == WARN)
            self.lbl_stats.setText(
                f"{s['meshes']} mesh(es), {s['materials']} material(s)<br>"
                f"{s['tris']:,} triangles, {s['verts']:,} vertices<br>".replace(",", " ")
                + self._size_line(model, s) + "<br>"
                + (f"<span style='color:#e6aa3c'>{n_warn} thing(s) to look at</span>" if n_warn
                   else "<span style='color:#7bd88f'>No problems found</span>")
                + self._saved_note())
            if self._choice_model is not model:            # another model: the default boxes again
                self._choice, self._choice_model = {}, model
            self.tree.blockSignals(True)
            self.tree.clear()
            colour = {OK: QtGui.QColor("#7bd88f"), WARN: QtGui.QColor("#e6aa3c"), INFO: QtGui.QColor("#9aa4b2")}
            mark = {OK: "✓", WARN: "⚠", INFO: "i"}
            for c in self.checks:
                it = QtWidgets.QTreeWidgetItem([f"{mark[c.level]} {c.title}", c.value_text()])
                for col in (0, 1):
                    it.setForeground(col, colour[c.level])
                    it.setToolTip(col, c.desc)
                it.setData(0, QtCore.Qt.UserRole, c.key)
                it.setData(0, QtCore.Qt.UserRole + 1, bool(c.has_highlight()))
                it.setFlags(it.flags() & ~QtCore.Qt.ItemIsUserCheckable)    # only lines that can be shown get a box
                if c.has_highlight():
                    it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable)
                    on = self._choice.get(c.key)          # a box set by hand stays so (UV / fix / new check)
                    if on is None:
                        on = c.level == WARN and c.key in ("open", "nonmanifold", "flipped", "degenerate",
                                                           "duplicate", "smallparts", "ngons", "loosev", "uvzero")
                    it.setCheckState(0, QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)
                    self._set_icon(it)
                self.tree.addTopLevelItem(it)
            self.tree.blockSignals(False)
            self._show_since(model, sel)
            self.apply_hl()

        def _size_line(self, model, s):
            lt = getattr(main, "_length_text", None)
            sx, sy, sz = s["size"]
            if lt:
                size = " × ".join(lt(float(v)) for v in (sx, sy, sz))
            else:
                size = f"{sx:.4g} × {sy:.4g} × {sz:.4g} {getattr(model, 'units', '') or 'units'}"
            if "volume" not in s:                        # saved by an older version
                return size
            at = getattr(main, "_area_text", lambda a: f"{a:.4g} units²")
            vt = getattr(main, "_volume_text", lambda v: f"{v:.4g} units³")
            surf = "surface " + at(s["area"])
            n_open, n_e = s.get("open_edges", 0), max(1, s.get("edges", 1))
            if n_open == 0:
                more = f"volume {vt(s['volume'])} · {surf}"
            elif n_open <= 0.02 * n_e and s["volume"] > 0:
                more = f"volume ≈ {vt(s['volume'])} (not quite closed) · {surf}"
            else:
                more = f"{surf} (open – no volume)"
            return f"{size}<br>{more}"

        def _show_since(self, model, sel):
            """Under the list: what changed since the model was opened – the model itself, and how many
            problems there are now compared with the first check."""
            import budget
            import html as _h
            base = getattr(main, "check_open", None)
            if not sel and (base is None or base[0] is not model):
                base = (model, {c.key: c.count for c in self.checks}, bool(getattr(model, "edited", False)))
                main.check_open = base
            lines = list(budget.since_opening(main) or [])
            if not sel and base is not None and base[0] is model:
                titles = {c.key: c.title for c in self.checks}
                for c in self.checks:
                    was = base[1].get(c.key)
                    if was is None or was == c.count or not isinstance(c.count, (int, float)) \
                            or not isinstance(was, (int, float)):
                        continue
                    lines.append(f"{titles[c.key]}: {was:g} → {c.count:g}")
            head = "Since the first check" if base is not None and base[2] else "Since opening"
            if getattr(main, "budget_open", None) is None and base is None:
                self.lbl_since.hide()
                return
            self.lbl_since.show()
            body = ("".join(f"• {_h.escape(x)}<br>" for x in lines[:12])
                    + (f"<span style='color:#999'>… and {len(lines) - 12} more</span>" if len(lines) > 12 else "")
                    if lines else "<span style='color:#999'>No changes.</span>")
            note = "<br><span style='color:#999'>(problem counts: select nothing to compare)</span>" if sel else ""
            self.lbl_since.setText(f"<b style='color:#9ad0ff'>{head}</b><br>{body}{note}")
            self.since_lines = lines

        def _remember(self):
            for it in self._hl_items():
                k = it.data(0, QtCore.Qt.UserRole)
                if k:
                    self._choice[k] = it.checkState(0) == QtCore.Qt.Checked

        def _hl_items(self):
            return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())
                    if self.tree.topLevelItem(i).data(0, QtCore.Qt.UserRole + 1)]

        def _sync_all_box(self):
            its = self._hl_items()
            n = sum(1 for it in its if it.checkState(0) == QtCore.Qt.Checked)
            self.ck_all.blockSignals(True)
            self.ck_all.setEnabled(bool(its))
            self.ck_all.setCheckState(QtCore.Qt.Unchecked if n == 0 else
                                      QtCore.Qt.Checked if n == len(its) else QtCore.Qt.PartiallyChecked)
            self.ck_all.blockSignals(False)

        def _all_clicked(self, *_):
            its = self._hl_items()
            all_on = its and all(it.checkState(0) == QtCore.Qt.Checked for it in its)
            self._set_all(not all_on)

        def _saved_note(self):
            import time
            disk, when = cached_info()
            if not disk or not when or getattr(main, "sel_meshes", None):
                return ""
            return ("<br><span style='color:#999'>Saved check from "
                    f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(when))} – the file has not changed since. "
                    "Check again works it out anew.</span>")

        def _save_report(self):
            m = main.viewer.model
            if m is None or not self.checks:
                return
            base = os.path.splitext(m.path)[0] + "_check.txt"
            p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save check report", base, "Text (*.txt);;All files (*)")
            if not p:
                return
            try:
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(report_text(m, self.checks, self.stats) + uv_text(self.stats))
                main.statusBar().showMessage(f"Report saved: {p}", 6000)
            except OSError as e:
                QtWidgets.QMessageBox.warning(self, "Save check report", f"Could not save the report:\n{e}")

        def _copy(self):
            m = main.viewer.model
            if m is None or not self.checks:
                return
            since = getattr(self, "since_lines", None)
            extra = ("\n\nSince opening:\n" + ("\n".join("- " + x for x in since) if since else "No changes.")
                     if since is not None and self.lbl_since.isVisible() else "")
            txt = report_text(m, self.checks, self.stats)
            import re
            size = self._size_line(m, self.stats).split("<br>")
            txt = re.sub(r"^Size: .*$", lambda _m: "Size: " + size[0] + ("\n" + size[1][:1].upper() + size[1][1:]
                                                                        if len(size) > 1 else ""),
                         txt, count=1, flags=re.M)
            QtGui.QGuiApplication.clipboard().setText(txt + uv_text(self.stats) + extra)

        def _show_desc(self, cur, _prev=None):
            if cur is None:
                return
            c = next((x for x in self.checks if x.key == cur.data(0, QtCore.Qt.UserRole)), None)
            if c:
                self.lbl_desc.setText(c.desc + ("  Tick it to see where." if c.has_highlight() else ""))

        def _set_all(self, on):
            self.tree.blockSignals(True)
            for it in self._hl_items():
                it.setCheckState(0, QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)
            self.tree.blockSignals(False)
            self._remember()
            self.apply_hl()

        def colour(self, key):
            v = main.settings.value("hl_col_" + key, "")
            if v:
                c = QtGui.QColor(str(v))
                if c.isValid():
                    return (c.redF(), c.greenF(), c.blueF())
            return HL_COLOURS.get(key, (1, 0.3, 0.3))

        def _size_changed(self, *_):
            main.settings.setValue("hl_size", self.cb_size.currentIndex())
            main.settings.setValue("hl_halo", self.ck_halo.isChecked())
            r = main.viewer.r3d
            r.check_size = (1.0, 1.8, 2.8)[self.cb_size.currentIndex()]
            r.check_halo = self.ck_halo.isChecked()
            main.viewer.update()

        def _set_icon(self, it):
            pm = QtGui.QPixmap(12, 12)
            pm.fill(QtGui.QColor.fromRgbF(*self.colour(it.data(0, QtCore.Qt.UserRole))))
            it.setIcon(1, QtGui.QIcon(pm))

        def _pick_colour(self, it, _col=0):
            if not it.data(0, QtCore.Qt.UserRole + 1):
                return
            key = it.data(0, QtCore.Qt.UserRole)
            c = QtWidgets.QColorDialog.getColor(QtGui.QColor.fromRgbF(*self.colour(key)), self,
                                                f"Colour for {it.text(0)[2:]}")
            if not c.isValid():
                return
            main.settings.setValue("hl_col_" + key, c.name())
            self._set_icon(it)
            if it.checkState(0) != QtCore.Qt.Checked:
                it.setCheckState(0, QtCore.Qt.Checked)        # show it in the new colour
            self.apply_hl()

        def _colour_menu(self, pos):
            it = self.tree.itemAt(pos)
            m = QtWidgets.QMenu(self)
            if it is not None and it.data(0, QtCore.Qt.UserRole + 1):
                key = it.data(0, QtCore.Qt.UserRole)
                m.addAction("Change colour…", lambda: self._pick_colour(it))
                a = m.addAction("Reset colour", lambda: (main.settings.remove("hl_col_" + key), self._set_icon(it),
                                                         self.apply_hl()))
                a.setEnabled(bool(main.settings.value("hl_col_" + key, "")))
            m.addAction("Reset all colours", self._reset_colours)
            m.exec(self.tree.viewport().mapToGlobal(pos))

        def _reset_colours(self):
            for k in list(HL_COLOURS):
                main.settings.remove("hl_col_" + k)
            for it in self._hl_items():
                self._set_icon(it)
            self.apply_hl()

        def apply_hl(self):
            items = []
            self._sync_all_box()
            if self.isVisible():
                for it in self._hl_items():
                    if it.checkState(0) != QtCore.Qt.Checked:
                        continue
                    c = next((x for x in self.checks if x.key == it.data(0, QtCore.Qt.UserRole)), None)
                    if c is None:
                        continue
                    rgb = self.colour(c.key)
                    for kind, arr in (("tris", c.tris), ("lines", c.lines), ("points", c.points)):
                        if arr is not None and len(arr):
                            items.append((kind, arr, rgb))
            r = main.viewer.r3d
            r.check_xray = self.ck_xray.isChecked()
            r.set_check_highlights(items)
            main.viewer.update()

    # ---------------- UV map ----------------
    class UVCanvas(QtWidgets.QWidget):
        def __init__(self, panel):
            super().__init__()
            self.panel = panel
            self.setMinimumSize(200, 200)
            self.setMouseTracking(True)
            self.scale, self.off = 1.0, QtCore.QPointF(0, 0)
            self.pix = None
            self._drag = None

        def set_pixmap(self, pix, keep_view=False):
            self.pix = pix
            if not keep_view:
                self.fit()
            self.update()

        def fit(self):
            if self.pix is None:
                return
            s = min(self.width(), self.height()) - 16
            self.scale = max(0.01, s / max(1, self.pix.width()))
            self.off = QtCore.QPointF((self.width() - self.pix.width() * self.scale) / 2,
                                      (self.height() - self.pix.height() * self.scale) / 2)
            self.update()

        def resizeEvent(self, e):
            super().resizeEvent(e)
            if getattr(self, "_fitted_once", False) is False and self.pix is not None:
                self._fitted_once = True
            self.fit()

        def paintEvent(self, e):
            p = QtGui.QPainter(self)
            p.fillRect(self.rect(), QtGui.QColor(24, 24, 26))
            if self.pix is None:
                p.setPen(QtGui.QColor(150, 150, 150))
                p.drawText(self.rect(), QtCore.Qt.AlignCenter, self.panel.empty_text)
                return
            p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, self.scale < 1.0)
            p.translate(self.off)
            p.scale(self.scale, self.scale)
            p.drawPixmap(0, 0, self.pix)
            self.panel.paint_face_sel(p, self.scale)        # the picked faces, cyan
            p.resetTransform()
            b = getattr(self, "_box", None)
            if b is not None:                               # the selection box being dragged
                r = QtCore.QRectF(b[0], b[1]).normalized()
                p.setPen(QtGui.QPen(QtGui.QColor(40, 220, 255), 1, QtCore.Qt.DashLine))
                p.setBrush(QtGui.QColor(40, 220, 255, 35))
                p.drawRect(r)

        def wheelEvent(self, e):
            f = 1.25 if e.angleDelta().y() > 0 else 0.8
            pos = e.position()
            new = min(64.0, max(0.02, self.scale * f))
            k = new / self.scale
            self.off = pos - (pos - self.off) * k
            self.scale = new
            self.update()

        def mousePressEvent(self, e):
            faces = self.panel.face_mode()
            if e.button() == QtCore.Qt.MiddleButton or (e.button() == QtCore.Qt.LeftButton and not faces):
                self._drag = (e.position(), QtCore.QPointF(self.off))
            elif e.button() == QtCore.Qt.LeftButton:           # faces: a click picks, a drag draws a box
                self._box = [e.position(), e.position()]

        def mouseMoveEvent(self, e):
            if self._drag is not None:
                self.off = self._drag[1] + (e.position() - self._drag[0])
                self.update()
            elif getattr(self, "_box", None) is not None:
                self._box[1] = e.position()
                self.update()

        def mouseReleaseEvent(self, e):
            d = self._drag
            self._drag = None
            ctrl = bool(e.modifiers() & QtCore.Qt.ControlModifier)
            b = getattr(self, "_box", None)
            self._box = None
            if b is not None and e.button() == QtCore.Qt.LeftButton and self.pix is not None:
                mv = b[1] - b[0]
                if abs(mv.x()) + abs(mv.y()) < 4:
                    ip = (e.position() - self.off) / self.scale
                    self.panel.uv_clicked(ip.x(), ip.y(), ctrl)
                else:
                    a_ = (b[0] - self.off) / self.scale
                    c_ = (b[1] - self.off) / self.scale
                    self.panel.uv_box(a_.x(), a_.y(), c_.x(), c_.y(), ctrl)
                self.update()
                return
            if d is not None and e.button() == QtCore.Qt.LeftButton and self.pix is not None:
                mv = e.position() - d[0]
                if abs(mv.x()) + abs(mv.y()) < 4:            # a click: select the object of that UV island
                    ip = (e.position() - self.off) / self.scale
                    self.panel.uv_clicked(ip.x(), ip.y(), ctrl)

        def mouseDoubleClickEvent(self, e):
            if self.panel.face_mode() and e.button() == QtCore.Qt.LeftButton and self.pix is not None:
                ip = (e.position() - self.off) / self.scale
                if self.panel.uv_island_at(ip.x(), ip.y(), bool(e.modifiers() & QtCore.Qt.ControlModifier)):
                    return
            self.fit()

    class UVPanel(QtWidgets.QWidget):
        empty_text = "No UVs"

        def __init__(self):
            super().__init__()
            self.imgs, self.stats = {}, {}
            self.wire_colour = QtGui.QColor(main.settings.value("uv_wire_colour", "#d2d7de"))
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(6, 4, 6, 6)
            lay.addLayout(header("UV map", lambda: main.toggle_uv_panel(False)))
            self.sel_row = selection_row()
            lay.addWidget(self.sel_row)
            self._ghost = {}
            row = QtWidgets.QHBoxLayout()
            self.cb_mat = QtWidgets.QComboBox()
            self.cb_mat.setToolTip("Material whose UVs are shown – or All materials: every UV of the model in one\n"
                                   "picture (overlaps there include islands of different materials)")
            self.cb_mat.currentIndexChanged.connect(lambda *_: (self._fill_bg(), self._fill_tiles(), self.compose(False)))
            row.addWidget(self.cb_mat, 1)
            self.cb_set = QtWidgets.QComboBox()
            self.cb_set.setToolTip("Which UV set is shown – one at a time, or all of them on top of each other\n"
                                   "(each set in its own colours). The model in 3D uses the same set.")
            self.cb_set.activated.connect(self._set_chosen)
            row.addWidget(self.cb_set)
            self.cb_tile = QtWidgets.QComboBox()
            self.cb_tile.setToolTip("UV tiles (UDIMs): all of them together, or one tile on its own")
            self.cb_tile.activated.connect(lambda *_: self.compose(False))
            row.addWidget(self.cb_tile)
            self.row_top = row
            lay.addLayout(row)
            self.uv_set = 0
            row = QtWidgets.QHBoxLayout()
            self.btns = {}
            row.addWidget(QtWidgets.QLabel("Background"))
            self.cb_bg = QtWidgets.QComboBox()
            self.cb_bg.setToolTip("What is shown behind the UVs: nothing, the UV checker, one of the model's\n"
                                  "texture maps (base colour, normal, roughness …) or any picture")
            self.cb_bg.activated.connect(self._bg_chosen)
            row.addWidget(self.cb_bg)
            self.cb_chan = QtWidgets.QComboBox()
            self.cb_chan.setToolTip("Show one channel of the background as grey – e.g. Roughness (G) or Metallic (B)\n"
                                    "of a packed map")
            self.cb_chan.activated.connect(self._chan_chosen)
            row.addWidget(self.cb_chan)
            self.btn_ck = QtWidgets.QToolButton()
            self.btn_ck.setText("Settings…")
            self.btn_ck.setToolTip("Colours, cells, labels, arrows and lines of the UV checker (also on the model)")
            self.btn_ck.clicked.connect(lambda: main.show_checker_settings())
            row.addWidget(self.btn_ck)
            self.sl_op = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            self.sl_op.setRange(0, 100)
            self.sl_op.setFixedWidth(90)
            self.sl_op.setValue(int(main.settings.value("uv_bg_opacity", 100)))
            self.sl_op.setToolTip("How strongly the background (checker, map or picture) is shown –\n"
                                  "lower it so the UVs stand out. Double-click the number for 100 %.")
            self.lb_op = QtWidgets.QLabel()
            self.lb_op.setMinimumWidth(34)
            self.lb_op.mouseDoubleClickEvent = lambda e: self.sl_op.setValue(100)
            self.sl_op.valueChanged.connect(self._opacity_changed)
            row.addWidget(self.sl_op)
            row.addWidget(self.lb_op)
            self.lb_op.setText(f"{self.sl_op.value()} %")
            lay.addLayout(row)
            row = QtWidgets.QHBoxLayout()
            for key, txt, tip, on in (("wire", "Wire", "UV edges", True),
                                      ("solid", "Solid", "Fill the faces – every island in its own colour", True),
                                      ("overlap", "Overlaps", "Tint overlapping UVs red", True),
                                      ("tile", "0–1 frame", "Frame the measured UV tile (normally 0–1)", True),
                                      ("alpha", "Alpha", "Show what is transparent as a checkerboard: the empty areas, and the\n"
                                       "background picture's own alpha – like a saved PNG with alpha", False)):
                b = QtWidgets.QToolButton()
                b.setText(txt)
                b.setToolTip(tip)
                b.setCheckable(True)
                b.setChecked(main.settings.value(f"uv_{key}", "true" if on else "false") in (True, "true"))
                b.toggled.connect(lambda on_, key=key: (main.settings.setValue(f"uv_{key}", on_), self.compose(True)))
                row.addWidget(b)
                self.btns[key] = b
                if key == "wire":                       # the wire colour right next to Wire
                    self.btn_col = QtWidgets.QToolButton()
                    self.btn_col.setToolTip("Wire colour")
                    self.btn_col.clicked.connect(self._pick_colour)
                    row.addWidget(self.btn_col)
            self.btn_faces = QtWidgets.QToolButton()
            self.btn_faces.setText("Faces")
            self.btn_faces.setCheckable(True)
            self.btn_faces.setChecked(main.settings.value("uv_face_mode", "true") in (True, "true"))
            self.btn_faces.setToolTip("Pick faces: a click picks one face, Ctrl+click adds / takes it away, a drag draws\n"
                                      "a box, a double-click picks the whole island – shown cyan here and on the model\n"
                                      "(clicking the model picks faces too while this panel is open). Middle-drag pans.\n"
                                      "Off: a click selects the object, a drag pans. Esc clears the picked faces.")
            self.btn_faces.toggled.connect(self._faces_toggled)
            row.addWidget(self.btn_faces)
            row.addStretch(1)
            b = QtWidgets.QToolButton()
            b.setText("Save…")
            b.setToolTip("Save the UV map as an image (PNG / TGA / TIFF / EXR with alpha, or JPEG)")
            b.clicked.connect(self.save_image)
            row.addWidget(b)
            b = QtWidgets.QToolButton()
            b.setText("Fit")
            b.setToolTip("Fit the UV map (or double-click it). Wheel: zoom · drag: pan")
            b.clicked.connect(lambda: self.canvas.fit())
            row.addWidget(b)
            lay.addLayout(row)
            # texel density: texture size, target, heatmap in 3D
            row = QtWidgets.QHBoxLayout()
            row.addWidget(QtWidgets.QLabel("Texel density"))
            self.cb_res = QtWidgets.QComboBox()
            self.cb_res.setToolTip("Texture size the density is worked out for – 'From texture' uses the size of the\n"
                                   "material's base colour map (maps bigger than the largest texture size in Settings are read smaller)")
            self.cb_res.addItem("From texture", 0)
            for r_ in (256, 512, 1024, 2048, 4096, 8192):
                self.cb_res.addItem(f"{r_} px", r_)
            self.cb_res.setCurrentIndex(max(0, self.cb_res.findData(int(main.settings.value("uv_td_res", 0)))))
            self.cb_res.activated.connect(lambda *_: (main.settings.setValue("uv_td_res", self.cb_res.currentData()),
                                                      self.compose(True)))
            row.addWidget(self.cb_res)
            self.sp_target = QtWidgets.QSpinBox()
            self.sp_target.setRange(0, 100000)
            self.sp_target.setSingleStep(64)
            self.sp_target.setSpecialValueText("target: average")
            self.sp_target.setPrefix("target: ")
            self.sp_target.setSuffix(" px/m")
            self.sp_target.setToolTip("The density the heatmap compares with (e.g. 1024 px/m for a game asset);\n"
                                      "0 = the model's own average")
            self.sp_target.setValue(int(main.settings.value("uv_td_target", 0)))
            self.sp_target.valueChanged.connect(lambda v: (main.settings.setValue("uv_td_target", v), self.compose(True)))
            row.addWidget(self.sp_target)
            self.ck_heat = QtWidgets.QCheckBox("Heatmap in 3D")
            self.ck_heat.setToolTip("Colour the model by texel density: dark blue under 0.6×, light blue 0.6–0.85×,\n"
                                    "green about right, yellow 1.2–1.7×, red over 1.7× the target (magenta: no UV area)")
            self.ck_heat.toggled.connect(lambda *_: self.compose(True))
            row.addWidget(self.ck_heat)
            self.lb_legend = QtWidgets.QLabel()
            sw = lambda c: "<span style='background:#%02x%02x%02x'>&nbsp;&nbsp;&nbsp;</span>" % tuple(int(x * 255) for x in c)
            self.lb_legend.setText(" ".join(sw(c) for c in TD_COLOURS) + "&nbsp;" + sw(TD_ZERO))
            self.lb_legend.setToolTip(self.ck_heat.toolTip())
            row.addWidget(self.lb_legend)
            row.addStretch(1)
            lay.addLayout(row)
            self._update_colour_button()
            self.canvas = UVCanvas(self)
            lay.addWidget(self.canvas, 1)
            self.lbl = QtWidgets.QLabel()
            self.lbl.setWordWrap(True)
            self.lbl.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            lay.addWidget(self.lbl)
            self._checker = None
            self._bg_cache = {}
            self.bg_image_path = main.settings.value("uv_bg_image", "")

        # ---- background behind the UVs
        def _material(self):
            m = main.viewer.model
            if m is None:
                return None
            name = self.cb_mat.currentText()
            return next((x for x in m.materials if x.name == name), None)

        def _fill_bg(self):
            want = main.settings.value("uv_bg", "none")
            self.cb_bg.blockSignals(True)
            self.cb_bg.clear()
            self.cb_bg.addItem("None", "none")
            self.cb_bg.addItem("UV checker", "checker")
            mat = self._material()
            if mat is not None:
                for n, img in (mat.maps or {}).items():
                    if img is not None:
                        self.cb_bg.addItem(n, "map:" + n)
                if not mat.maps and mat.texture is not None:
                    self.cb_bg.addItem("Base colour", "map:Base colour")
            self.cb_bg.addItem("Picture…", "file")
            if self.bg_image_path and os.path.isfile(self.bg_image_path):
                self.cb_bg.insertItem(self.cb_bg.count() - 1, os.path.basename(self.bg_image_path), "file:" +
                                      self.bg_image_path)
            k = self.cb_bg.findData(want)
            if k < 0 and want.startswith("map:"):
                k = self.cb_bg.findData("map:Base colour")
            self.cb_bg.setCurrentIndex(max(0, k))
            self.cb_bg.blockSignals(False)
            self._fill_chan()

        def _chan_names(self):
            """Names of R, G, B, A for the chosen background (packed maps get their meaning)."""
            data = self.cb_bg.currentData() or "none"
            names = ["R", "G", "B", "A"]
            if data == "map:Roughness / Metallic":            # glTF metallic-roughness
                names = ["R (occlusion, if packed)", "G – Roughness", "B – Metallic", "A"]
            elif data.startswith(("map:", "file:")):
                try:
                    import packing
                    src = data[5:] if data.startswith("file:") else ""
                    lay = packing.layout_for_file(src) if src else None
                    if lay:
                        names = [f"{c} – {s}" if s else c for c, s in zip("RGBA", lay["slots"])]
                except Exception:
                    pass
            return names

        def _fill_chan(self):
            data = self.cb_bg.currentData() or "none"
            want = int(main.settings.value("uv_bg_chan", -1))
            self.cb_chan.blockSignals(True)
            self.cb_chan.clear()
            self.cb_chan.addItem("All channels", -1)
            for k, n in enumerate(self._chan_names()):
                self.cb_chan.addItem(n, k)
            self.cb_chan.setCurrentIndex(max(0, self.cb_chan.findData(want)))
            self.cb_chan.blockSignals(False)
            self.cb_chan.setVisible(data not in ("none", "checker"))
            self.sl_op.setVisible(data != "none")
            self.btn_ck.setVisible(data == "checker")
            self.lb_op.setVisible(data != "none")

        def bg_opacity(self):
            return self.sl_op.value() / 100.0

        def _opacity_changed(self, v):
            self.lb_op.setText(f"{v} %")
            main.settings.setValue("uv_bg_opacity", v)
            self.compose(True)

        def _chan_chosen(self, *_):
            main.settings.setValue("uv_bg_chan", self.cb_chan.currentData())
            self.compose(True)

        def _bg_chosen(self, *_):
            data = self.cb_bg.currentData()
            if data == "file":
                p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Picture behind the UVs",
                                                             os.path.dirname(self.bg_image_path or ""),
                                                             "Images (*.png *.jpg *.jpeg *.tif *.tiff *.tga *.bmp "
                                                             "*.exr *.webp);;All (*)")
                if not p:
                    self._fill_bg()
                    return
                self.bg_image_path = p
                main.settings.setValue("uv_bg_image", p)
                data = "file:" + p
            main.settings.setValue("uv_bg", data)
            main.settings.setValue("uv_bg_chan", -1)             # a new background starts with all channels
            self._fill_bg()
            self.compose(True)

        def _bg_source(self):
            """RGB uint8 image of the chosen background (first row = top of the texture), or None –
            one channel shown as grey when a channel is chosen."""
            src = self._bg_raw()
            if src is None:
                return None
            c = self.cb_chan.currentData() if self.cb_chan.isVisible() else -1
            if c is None or c < 0:
                return np.ascontiguousarray(src[:, :, :3])
            if c >= src.shape[2]:
                c = src.shape[2] - 1 if c < 3 else None
                if c is None:
                    return np.full(src.shape[:2] + (3,), 255, np.uint8)     # no alpha: fully opaque
            g = src[:, :, c]
            return np.ascontiguousarray(np.repeat(g[:, :, None], 3, 2))

        def _tex_res(self, name):
            r = self.cb_res.currentData() or 0
            if r:
                return r
            model = main.viewer.model
            for m in (model.materials if model is not None else []):
                if m.name == name:
                    img = (m.maps or {}).get("Base colour") if m.maps else m.texture
                    if img is None and m.maps:
                        img = next(iter(m.maps.values()))
                    if img is not None:
                        return int(max(img.shape[:2]))
            return 2048

        def _texel_density(self, name, d, tl):
            """'avg px/m (low–high)' for the faces shown, and the 3D heatmap when it is on."""
            mpu = main._effective_units()[0]
            unit = "px/m" if mpu else "px/unit"
            dens, area = texel_density(d, self._tex_res(name), mpu)
            heat_on = self.ck_heat.isChecked() and self.isVisible()
            if dens is None:
                main.viewer.r3d.set_heat([])
                return ""
            sel = np.ones(len(dens), bool)
            if tl is not None:                       # one UDIM tile: only its faces
                U = d["U"]
                c = np.floor(U.mean(axis=1) + 1e-9)
                sel = (c[:, 0] == round(tl["uv"][0])) & (c[:, 1] == round(tl["uv"][1]))
            s = td_summary(dens[sel], area[sel])
            items = []
            if heat_on:                              # every material shown, each with its own texture size
                allv, alla, per = [], [], []
                for nm, dd in self.imgs.items():
                    dv, av = texel_density(dd, self._tex_res(nm), mpu)
                    if dv is not None:
                        per.append((dd, dv))
                        allv.append(dv)
                        alla.append(av)
                ref = self.sp_target.value()
                if not ref and allv:
                    sm = td_summary(np.concatenate(allv), np.concatenate(alla))
                    ref = sm[0] if sm else 0
                for dd, dv in per:
                    items += td_heat_items(dd, dv, ref)
            main.viewer.r3d.set_heat(items)
            main.viewer.update()
            if not s:
                return "–"
            f = lambda x: f"{x:,.0f}".replace(",", " ")
            return f"{f(s[0])} {unit} ({f(s[1])}–{f(s[2])})" + ("" if mpu else " – set the units")

        # ---- picking faces
        def face_mode(self):
            return self.btn_faces.isChecked()

        def _faces_toggled(self, on):
            main.settings.setValue("uv_face_mode", "true" if on else "false")
            if not on:
                main.set_uv_faces({})
            main.statusBar().showMessage("UV panel: click picks faces, drag a box, double-click an island" if on else
                                         "UV panel: click selects the object, drag pans", 4000)

        def _uv_of(self, ix, iy):
            """UV (u, v with v down, as drawn) of a point of the picture, or None."""
            vm = getattr(self, "_view_map", None)
            if vm is None:
                return None
            R, crop, W, H, d = vm
            if crop is not None:
                x0, y0, x1, y1 = crop
                rx, ry = x0 + ix * (x1 - x0) / W, y0 + iy * (y1 - y0) / H
            else:
                rx, ry = ix, iy
            lo, span = np.asarray(d["lo"], float), float(d["span"])
            return lo[0] + rx / (R - 1) * span, lo[1] + ((R - 1) - ry) / (R - 1) * span

        def _img_of(self, U):
            """Picture points of UV points U (…, 2) (v down)."""
            R, crop, W, H, d = self._view_map
            lo, span = np.asarray(d["lo"], float), float(d["span"])
            rx = (U[..., 0] - lo[0]) / span * (R - 1)
            ry = (R - 1) - (U[..., 1] - lo[1]) / span * (R - 1)
            if crop is not None:
                x0, y0, x1, y1 = crop
                rx = (rx - x0) * W / (x1 - x0)
                ry = (ry - y0) * H / (y1 - y0)
            return np.stack([rx, ry], -1)

        def _mats(self, model):
            name = self.cb_mat.currentText()
            return set(range(len(model.materials))) if name == ALL_MATS_NAME else \
                set([i for i, m in enumerate(model.materials) if m.name == name] or
                    [i for i in range(len(model.materials)) if f"material {i}" == name])

        def _tri_uvs(self, me, wrapped):
            """(uv set used, UV of every triangle (n, 3, 2), v down) of a mesh, or None."""
            lst = getattr(me, "uv_list", []) or []
            s_ = self.uv_set if 0 <= self.uv_set < len(lst) else (0 if lst else -1)
            if s_ < 0:
                return None
            uv = lst[s_].astype(np.float64)
            U = np.column_stack([uv[:, 0], 1.0 - uv[:, 1]])[me.indices.reshape(-1, 3)]
            if wrapped:
                U = U - np.floor(U.mean(axis=1, keepdims=True))
            return U

        def _candidates(self):
            model = main.viewer.model
            vm = getattr(self, "_view_map", None)
            if model is None or vm is None:
                return []
            mats = self._mats(model)
            sel = set(main.sel_meshes) if main.sel_meshes else None    # the UV view shows the selected object only
            out = []
            for k, me in enumerate(model.meshes):
                if me.material not in mats or k in main.viewer.r3d.hidden or (sel is not None and k not in sel):
                    continue
                U = self._tri_uvs(me, vm[4].get("wrapped", False))
                if U is not None:
                    out.append((k, U))
            return out

        def _tri_at_uv(self, u, v):
            wrapped = self._view_map[4].get("wrapped", False)
            pu, pv = (u % 1.0, v % 1.0) if wrapped else (u, v)
            for k, U in self._candidates():
                a, b, c = U[:, 0], U[:, 1], U[:, 2]
                v0, v1 = c - a, b - a
                v2 = np.array([pu, pv]) - a
                d00 = (v0 * v0).sum(1); d01 = (v0 * v1).sum(1); d11 = (v1 * v1).sum(1)
                d02 = (v0 * v2).sum(1); d12 = (v1 * v2).sum(1)
                den = d00 * d11 - d01 * d01
                ok = np.abs(den) > 1e-18
                den = np.where(ok, den, 1.0)
                s1 = (d11 * d02 - d01 * d12) / den
                s2 = (d00 * d12 - d01 * d02) / den
                hit = np.flatnonzero(ok & (s1 >= 0) & (s2 >= 0) & (s1 + s2 <= 1))
                if len(hit):
                    return k, int(hit[0])
            return None

        def _pick(self, k, tris, ctrl, add_only=False):
            cur = {kk: set(map(int, v)) for kk, v in (getattr(main, "uv_face_sel", {}) or {}).items()}
            if not ctrl:
                cur = {}
            have = cur.setdefault(k, set())
            tris = set(int(t) for t in tris)
            if ctrl and not add_only and tris <= have:
                have -= tris                               # Ctrl on picked faces: take them away
            else:
                have |= tris
            main.set_uv_faces({kk: np.array(sorted(v), np.int64) for kk, v in cur.items() if v})

        def uv_box(self, ax, ay, bx, by, ctrl):
            """A box dragged on the UV map: the faces whose middle is inside it."""
            p0, p1 = self._uv_of(min(ax, bx), max(ay, by)), self._uv_of(max(ax, bx), min(ay, by))
            if p0 is None:
                return
            u0, v0, u1, v1 = p0[0], p0[1], p1[0], p1[1]
            wrapped = self._view_map[4].get("wrapped", False)
            cur = {kk: set(map(int, v)) for kk, v in (getattr(main, "uv_face_sel", {}) or {}).items()} if ctrl else {}
            n = 0
            for k, U in self._candidates():
                c = U.mean(axis=1)
                if wrapped:
                    c = c % 1.0
                inside = np.flatnonzero((c[:, 0] >= u0) & (c[:, 0] <= u1) & (c[:, 1] >= v0) & (c[:, 1] <= v1))
                if len(inside):
                    cur.setdefault(k, set()).update(int(t) for t in inside)
                    n += len(inside)
            main.set_uv_faces({kk: np.array(sorted(v), np.int64) for kk, v in cur.items() if v})

        def uv_island_at(self, ix, iy, ctrl):
            uv = self._uv_of(ix, iy)
            hit = self._tri_at_uv(*uv) if uv is not None else None
            if hit is None:
                return False
            k, t = hit
            self._pick(k, island_of(main.viewer.model.meshes[k], t, self.uv_set), ctrl, add_only=True)
            return True

        def paint_face_sel(self, p, scale):
            fs = getattr(main, "uv_face_sel", None)
            vm = getattr(self, "_view_map", None)
            model = main.viewer.model
            if not fs or vm is None or model is None:
                return
            wrapped = vm[4].get("wrapped", False)
            path = QtGui.QPainterPath()
            for k, tris in fs.items():
                if k >= len(model.meshes):
                    continue
                U = self._tri_uvs(model.meshes[k], wrapped)
                if U is None:
                    continue
                tris = tris[tris < len(U)]
                P = self._img_of(U[tris])
                for t in P[:200000]:
                    path.moveTo(t[0, 0], t[0, 1])
                    path.lineTo(t[1, 0], t[1, 1])
                    path.lineTo(t[2, 0], t[2, 1])
                    path.closeSubpath()
            p.setRenderHint(QtGui.QPainter.Antialiasing, True)
            p.setPen(QtGui.QPen(QtGui.QColor(40, 220, 255), 1.5 / max(scale, 1e-3)))
            p.setBrush(QtGui.QColor(40, 220, 255, 90))
            p.drawPath(path)

        def uv_clicked(self, ix, iy, ctrl):
            """A click on the UV map: pick the face there (Faces on), or select the object whose UVs are there."""
            vm = getattr(self, "_view_map", None)
            model = main.viewer.model
            if vm is None or model is None:
                return
            if self.face_mode():
                uv = self._uv_of(ix, iy)
                hit = self._tri_at_uv(*uv) if uv is not None else None
                if hit is None:
                    if not ctrl:
                        main.set_uv_faces({})
                    return
                self._pick(hit[0], [hit[1]], ctrl)
                return
            R, crop, W, H, d = vm
            if not (0 <= ix < W and 0 <= iy < H):
                return
            if crop is not None:
                x0, y0, x1, y1 = crop
                rx, ry = x0 + ix * (x1 - x0) / W, y0 + iy * (y1 - y0) / H
            else:
                rx, ry = ix, iy
            lo, span = np.asarray(d["lo"], float), float(d["span"])
            u = lo[0] + rx / (R - 1) * span
            v = lo[1] + ((R - 1) - ry) / (R - 1) * span
            name = self.cb_mat.currentText()
            mats = list(range(len(model.materials))) if name == ALL_MATS_NAME else \
                ([i for i, m in enumerate(model.materials) if m.name == name] or
                 [i for i in range(len(model.materials)) if f"material {i}" == name])
            hits = self._mesh_at(model, set(mats), u, v, d.get("wrapped", False))
            if not hits:
                if not ctrl:
                    main.select_objects(set())
                return
            # objects sharing the same UV space: each click on the same place picks the next one
            groups = []
            for k in hits:
                g = main.objects_panel.group_of(k)
                if g and g[0] not in [x[0] for x in groups]:
                    groups.append(g)
            cur = [i for i, g in enumerate(groups) if set(g[1]) == main.sel_meshes]
            g = groups[(cur[0] + 1) % len(groups)] if cur and not ctrl else groups[0]
            main._select_mesh(g[1][0], ctrl)
            if len(groups) > 1:
                main.statusBar().showMessage(f"{len(groups)} objects use this UV place – click again for the next "
                                             f"({', '.join(x[0] for x in groups[:6])}{' …' if len(groups) > 6 else ''})",
                                             6000)

        def _mesh_at(self, model, mats, u, v, wrapped):
            """Indices of the meshes with one of these materials that have a UV triangle over (u, v)."""
            sets = [self.uv_set] if self.uv_set >= 0 else None
            hits = []
            for k, me in enumerate(model.meshes):
                if me.material not in mats or k in main.viewer.r3d.hidden:
                    continue
                lst = getattr(me, "uv_list", []) or []
                for s, uvs in enumerate(lst):
                    if sets is not None and s not in sets:
                        continue
                    uv = uvs.astype(np.float64)
                    U = np.column_stack([uv[:, 0], 1.0 - uv[:, 1]])[me.indices.reshape(-1, 3)]
                    pu, pv = u, v
                    if wrapped:
                        U = U - np.floor(U.mean(axis=1, keepdims=True))
                        pu, pv = u % 1.0, v % 1.0
                    a, b, c = U[:, 0], U[:, 1], U[:, 2]
                    v0, v1 = c - a, b - a
                    v2 = np.array([pu, pv]) - a
                    d00 = (v0 * v0).sum(1); d01 = (v0 * v1).sum(1); d11 = (v1 * v1).sum(1)
                    d02 = (v0 * v2).sum(1); d12 = (v1 * v2).sum(1)
                    den = d00 * d11 - d01 * d01
                    ok = np.abs(den) > 1e-18
                    den = np.where(ok, den, 1.0)
                    s1 = (d11 * d02 - d01 * d12) / den
                    s2 = (d00 * d12 - d01 * d02) / den
                    if (ok & (s1 >= 0) & (s2 >= 0) & (s1 + s2 <= 1)).any():
                        hits.append(k)
                        break
            return hits

        def _ghost_layer(self, name, d, R):
            """Wire of the whole material, drawn faintly behind the selected object's UVs."""
            full = (getattr(self, "full_imgs", None) or {}).get(name)
            if full is None:
                return None
            key = (name, R)
            if key not in self._ghost:
                self._ghost[key] = render_uv(dict(full, lo=d["lo"], span=d["span"]), R, "all", wire=True,
                                             solid=False, overlap=False, wire_rgb=(150, 155, 165), alpha=True)
            return self._ghost[key]

        def _bg_alpha(self, R, d):
            """The background picture's own alpha over the UV raster (1 where it has none)."""
            raw = self._bg_raw()
            c = self.cb_chan.currentData() if self.cb_chan.isVisible() else -1
            if raw is None or raw.ndim < 3 or raw.shape[2] < 4 or (c is not None and c >= 0):
                return np.ones((R, R), np.float32)
            a3 = np.ascontiguousarray(np.repeat(raw[:, :, 3:4], 3, 2))
            t = self._tiled_rgb(R, d, a3)
            if t.shape[:2] != (R, R):
                return np.ones((R, R), np.float32)
            return t[:, :, 0].astype(np.float32) / 255.0

        def _bg_raw(self):
            """The chosen background with all its channels (uint8), or None."""
            data = self.cb_bg.currentData() or "none"
            if data == "none":
                return None
            if data == "checker":
                if self._checker is None:
                    import checker
                    self._checker = checker.image(None, min(2048, checker.options()["size"]))[:, :, :3]
                return self._checker
            if data.startswith("map:"):
                mat = self._material()
                if mat is None:
                    return None
                img = (mat.maps or {}).get(data[4:])
                if img is None and data[4:] == "Base colour":
                    img = mat.texture
                return None if img is None else np.asarray(img)
            if data.startswith("file:"):
                p = data[5:]
                if p not in self._bg_cache:
                    img = None
                    try:
                        import OpenImageIO as oiio
                        buf = oiio.ImageBuf(p)
                        a = buf.get_pixels(oiio.FLOAT)
                        if a is not None and a.size:
                            if a.ndim == 2:
                                a = a[:, :, None]
                            if a.shape[2] == 1:
                                a = np.repeat(a, 3, 2)
                            a = a[:, :, :4]
                            if p.lower().endswith((".exr", ".hdr")):
                                c3 = a[:, :, :3]
                                a[:, :, :3] = np.where(c3 <= 0.0031308, c3 * 12.92,
                                                       1.055 * np.power(np.maximum(c3, 0), 1 / 2.4) - 0.055)
                            img = (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)
                    except Exception:
                        img = None
                    self._bg_cache = {p: img}
                return self._bg_cache.get(p)
            return None

        def save_image(self):
            name = self.cb_mat.currentText()
            d = self.imgs.get(name)
            model = main.viewer.model
            if d is None or model is None:
                QtWidgets.QMessageBox.information(self, "Save UV map", "This model has no UVs.")
                return
            tl = self.chosen_tile()
            if tl is not None:
                d = dict(d, tile=tl["uv"])           # "0–1 tile" in the dialog = the tile shown
            dlg = UVSaveDialog(self, d, model, name)
            dlg.exec()

        def _update_colour_button(self):
            pm = QtGui.QPixmap(14, 14)
            pm.fill(self.wire_colour)
            self.btn_col.setIcon(QtGui.QIcon(pm))

        def _pick_colour(self):
            c = QtWidgets.QColorDialog.getColor(self.wire_colour, self, "Wire colour")
            if c.isValid():
                self.wire_colour = c
                main.settings.setValue("uv_wire_colour", c.name())
                self._update_colour_button()
                self.compose(True)

        def run(self):
            model = main.viewer.model
            if model is None:
                return
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
            try:
                n = uv_set_count(model)
                if self.uv_set >= n:
                    self.uv_set = 0
                sel = getattr(main, "sel_meshes", set())
                if sel:
                    self.imgs, uvst = uv_view_selection(model, self.uv_set, sel)
                    self.full_imgs = uv_view(model, self.uv_set)[0]
                else:
                    self.imgs, uvst = uv_view(model, self.uv_set)
                    self.full_imgs = None
                self._ghost = {}
                sync_selection_row(self.sel_row)
                self.stats = {"uv": uvst}
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
            self.cb_set.blockSignals(True)
            self.cb_set.clear()
            for k in range(n):
                self.cb_set.addItem(uv_set_label(model, k), k)
            if n > 1:
                self.cb_set.addItem("All UV sets (overlaid)", -1)
            self.cb_set.setCurrentIndex(max(0, self.cb_set.findData(self.uv_set)))
            self.cb_set.blockSignals(False)
            self.cb_set.setVisible(n > 1)
            self.cb_mat.blockSignals(True)
            cur = self.cb_mat.currentText()
            self.cb_mat.clear()
            self.cb_mat.addItems(list(self.imgs.keys()))
            if cur in self.imgs:
                self.cb_mat.setCurrentText(cur)
            self.cb_mat.blockSignals(False)
            self.cb_mat.setVisible(len(self.imgs) > 1)
            self._fill_bg()
            self._fill_tiles()
            self.compose(False)

        def select_set(self, k):
            """Show UV set k (0, 1 …) or -1 = all sets overlaid."""
            if k == self.uv_set and self.imgs:
                return
            self.uv_set = k
            self.run()

        def _set_chosen(self, *_):
            k = self.cb_set.currentData()
            k = 0 if k is None else int(k)
            self.select_set(k)
            if k >= 0:
                main.set_uv_set(k, from_panel=True)

        def _tiles(self):
            d = self.imgs.get(self.cb_mat.currentText())
            return (d or {}).get("tiles", [])

        def _fill_tiles(self):
            tiles = self._tiles()
            cur = self.cb_tile.currentData()
            self.cb_tile.blockSignals(True)
            self.cb_tile.clear()
            self.cb_tile.addItem(f"All tiles ({len(tiles)})", None)
            for k, tl in enumerate(tiles):
                u, v = tl["uv"]
                name = (f"{tl['udim']}  " if tl["udim"] else "") + f"(u {u:g}–{u + 1:g}, v {v:g}–{v + 1:g})"
                self.cb_tile.addItem(name, k)
            i = self.cb_tile.findData(cur) if cur is not None and cur < len(tiles) else 0
            self.cb_tile.setCurrentIndex(max(0, i))
            self.cb_tile.blockSignals(False)
            self.cb_tile.setVisible(len(tiles) > 1)

        def chosen_tile(self):
            """The tile shown on its own, or None for all tiles."""
            k = self.cb_tile.currentData() if self.cb_tile.isVisible() else None
            tiles = self._tiles()
            return tiles[k] if k is not None and k < len(tiles) else None

        def _tiled_rgb(self, R, d, src):
            """src repeated over the UV tiles of this raster (each UV tile = the whole picture)."""
            import cv2
            span = d["span"]
            tile = max(1, int(round(R / span)))
            ck = cv2.resize(src, (tile, tile), interpolation=cv2.INTER_AREA if src.shape[0] > tile else cv2.INTER_LINEAR)
            reps = int(np.ceil(span)) + 1
            big = np.tile(ck, (reps, reps, 1))
            # align the checker's tiles with the UV tiles of this raster
            lo = d["lo"]
            ox = int(round((np.ceil(lo[0]) - lo[0]) / span * R)) % tile
            oy_full = int(round(((lo[1] + span) - np.floor(lo[1] + span)) / span * R)) % tile
            return big[oy_full:oy_full + R, (tile - ox) % tile:(tile - ox) % tile + R][:R, :R]

        def compose(self, keep_view):
            name = self.cb_mat.currentText()
            d = self.imgs.get(name)
            uv = self.stats.get("uv", {})
            if d is None:
                self.canvas.set_pixmap(None)
                self.lbl.setText("This model has no UVs." if main.viewer.model is not None else "")
                return
            R = d["solid"].shape[0]
            b = {k: w.isChecked() for k, w in self.btns.items()}
            src = self._bg_source()
            has_bg = False
            out = np.zeros((R, R, 3), np.float32)          # straight colour …
            A = np.zeros((R, R), np.float32)               # … and how opaque it is
            if src is not None:
                bg = self._tiled_rgb(R, d, src)
                if bg.shape[:2] == (R, R):
                    out = bg.astype(np.float32)
                    A[:] = 1.0
                    has_bg = True
                    if b["alpha"]:
                        A = self._bg_alpha(R, d)
                    A = A * self.bg_opacity()            # the opacity slider
            g = self._ghost_layer(name, d, R)          # the other objects, faint
            if g is not None:
                ga = g[..., 3].astype(np.float32) / 255.0 * 0.35
                na = ga + A * (1 - ga)
                out = (g[..., :3].astype(np.float32) * ga[..., None] + out * (A * (1 - ga))[..., None]) / \
                    np.maximum(na, 1e-6)[..., None]
                A = na
            used = d["used"]
            if b["solid"]:
                k = 0.55 if has_bg else 1.0
                out[used] = out[used] * (1 - k) * A[used][:, None] + d["solid"][used].astype(np.float32) * \
                    (1 - (1 - k) * A[used][:, None])
                A[used] = 1.0
            if b["overlap"]:
                ov = d["over"]
                red = np.array([235, 60, 50], np.float32)
                k = np.where(A[ov] > 0, 0.55, 1.0)[:, None]
                out[ov] = out[ov] * (1 - k) + red * k
                A[ov] = np.maximum(A[ov], 0.55)
            if b["wire"]:
                wa = d["wire"].astype(np.float32) / 255.0
                col = np.array([self.wire_colour.red(), self.wire_colour.green(), self.wire_colour.blue()], np.float32)
                na = wa + A * (1 - wa)
                out = (col * wa[..., None] + out * (A * (1 - wa))[..., None]) / np.maximum(na, 1e-6)[..., None]
                A = na
            if b["alpha"]:                                 # transparent parts over a checkerboard
                cell = max(8, R // 64)
                yy, xx = np.indices((R, R))
                under = np.where(((yy // cell + xx // cell) & 1)[..., None] == 1, 96.0, 64.0)
            else:
                under = 28.0
            out = out * A[..., None] + under * (1 - A[..., None])
            out = np.clip(out, 0, 255).astype(np.uint8)
            import cv2
            tl = self.chosen_tile()
            tiles = d.get("tiles", [])
            if tl is not None:                       # one UDIM tile on its own
                x0, y0, x1, y1 = tl["px"]
                out = np.ascontiguousarray(out[y0:y1, x0:x1])
                if out.shape[0] < 1024:
                    out = cv2.resize(out, (1024, 1024), interpolation=cv2.INTER_LINEAR)
            else:
                if b["tile"]:
                    x0, y0, x1, y1 = d["tile_px"]
                    cv2.rectangle(out, (x0, y0), (x1, y1), (255, 214, 107), 2)
                if len(tiles) > 1:                   # tile borders and UDIM numbers
                    for t_ in tiles:
                        x0, y0, x1, y1 = t_["px"]
                        cv2.rectangle(out, (x0, y0), (x1 - 1, y1 - 1), (120, 125, 135), 1)
                        lab = str(t_["udim"]) if t_["udim"] else f"{t_['uv'][0]:g},{t_['uv'][1]:g}"
                        fs = max(0.5, (x1 - x0) / 700)
                        (tw, th), _ = cv2.getTextSize(lab, cv2.FONT_HERSHEY_SIMPLEX, fs, 2)
                        cv2.rectangle(out, (x0 + 4, y0 + 4), (x0 + 12 + tw, y0 + 12 + th), (20, 20, 22), -1)
                        cv2.putText(out, lab, (x0 + 8, y0 + 8 + th), cv2.FONT_HERSHEY_SIMPLEX, fs,
                                    (255, 214, 107), 2, cv2.LINE_AA)
            H, W = out.shape[:2]
            self._view_map = (R, tl["px"] if tl is not None else None, W, H, d)
            qimg = QtGui.QImage(np.ascontiguousarray(out).data, W, H, 3 * W, QtGui.QImage.Format_RGB888).copy()
            self.canvas.set_pixmap(QtGui.QPixmap.fromImage(qimg), keep_view)
            pm = (uv.get("per_mat") or {}).get(name, {})
            other = pm.get("tile", "0–1") != "0–1"
            space = f"{pm.get('space', 0):.1f} %" + (" (other tile)" if other else "")
            ovl = f"{pm.get('overlap', 0):.1f} %"
            if tl is not None:
                space = f"{tl['space']:.1f} % (this tile)"
                ovl = f"{tl['overlap']:.1f} % (this tile)"
            elif len(tiles) > 1:
                space = f"{pm.get('space', 0):.1f} % (fullest of {len(tiles)} tiles)"
            if uv.get("overlap", 0) is None:
                ovl = "– (sets overlaid)"
            num = lambda x: f"{x:,}".replace(",", " ")
            rows = [("Islands", num(pm.get('islands', uv.get('islands', 0)))),
                    ("Seams", num(uv.get('seams', 0))),
                    ("Space used", space),
                    ("Overlap", ovl),
                    ("Mirrored faces", num(uv.get('mirrored', 0))),
                    ("Outside 0–1", num(uv.get('outside', 0))),
                    ("UV sets", str(uv.get("sets", "–")))]
            td = self._texel_density(name, d, tl)
            if td:
                rows.insert(len(rows) - 1, ("Texel density", td))
            if tl is not None and "islands" in tl:   # one tile shown: its own numbers
                rows = [("Islands", num(tl["islands"])), ("Seams", num(tl["seams"])),
                        ("Space used", space), ("Overlap", ovl),
                        ("Mirrored faces", num(tl["mirrored"])), ("Faces", num(tl["faces"])),
                        ("UV sets", str(uv.get("sets", "–")))] + ([("Texel density", td)] if td else [])
            self.lbl.setText("<table cellspacing='0' cellpadding='1'><tr>" + "".join(
                f"<td style='color:#999; padding-right:6px'>{k}</td><td style='padding-right:16px'>{v}</td>"
                + ("</tr><tr>" if i % 2 == 1 else "") for i, (k, v) in enumerate(rows)) + "</tr></table>"
                + ("<span style='color:#999'>" + ("Numbers for this tile only" if tl is not None else
                   ("Numbers for UV " + str(self.uv_set + 1) if self.uv_set >= 0 else "Numbers for all UV sets together")
                   + (" (all its tiles)" if len(tiles) > 1 else ""))
                   + ("; seams, mirrored faces and outside 0–1 for the whole model, not one material."
                      if len(self.imgs) > 1 and tl is None else ".") + "</span>")
                + ("<br><span style='color:#999'>All UV sets on top of each other – every set in its own "
                   "colours (UV 1 blue, UV 2 orange, UV 3 green …).</span>" if self.uv_set < 0 else ""))

    class UVSaveDialog(QtWidgets.QDialog):
        FORMATS = [("PNG (with alpha)", ".png", True), ("TGA (with alpha)", ".tga", True),
                   ("TIFF (with alpha)", ".tif", True), ("OpenEXR (with alpha)", ".exr", True),
                   ("JPEG (no alpha)", ".jpg", False)]

        def __init__(self, panel, d, model, mat_name):
            super().__init__(panel)
            self.panel, self.d, self.model = panel, d, model
            s = main.settings
            self.setWindowTitle("Save UV map")
            lay = QtWidgets.QVBoxLayout(self)
            form = QtWidgets.QFormLayout()
            lay.addLayout(form)
            self.cb_fmt = QtWidgets.QComboBox()
            for n, ext, _a in self.FORMATS:
                self.cb_fmt.addItem(n, ext)
            self.cb_fmt.setCurrentIndex(max(0, self.cb_fmt.findData(s.value("uvsave_fmt", ".png"))))
            form.addRow("Format", self.cb_fmt)
            self.cb_size = QtWidgets.QComboBox()
            for v in (512, 1024, 2048, 4096, 8192):
                self.cb_size.addItem(f"{v} × {v}", v)
            self.cb_size.setCurrentIndex(max(0, self.cb_size.findData(int(s.value("uvsave_size", 2048)))))
            form.addRow("Size", self.cb_size)
            aw = QtWidgets.QWidget()
            al = QtWidgets.QVBoxLayout(aw)
            al.setContentsMargins(0, 0, 0, 0)
            other = d.get("tile", (0, 0)) != (0, 0)
            self.r_tile = QtWidgets.QRadioButton("The UV tile – for painting textures" +
                                                 (f"  (u {d['tile'][0]:g}–{d['tile'][0] + 1:g}, "
                                                  f"v {d['tile'][1]:g}–{d['tile'][1] + 1:g})" if other else "  (0–1)"))
            self.r_all = QtWidgets.QRadioButton("All UV tiles in use" + (f"  ({d['span']:g} × {d['span']:g} tiles)"
                                                                          if d["span"] > 1 else ""))
            (self.r_all if s.value("uvsave_area", "tile") == "all" else self.r_tile).setChecked(True)
            self.r_all.setEnabled(d["span"] > 1)
            if d["span"] <= 1:
                self.r_tile.setChecked(True)
            al.addWidget(self.r_tile)
            al.addWidget(self.r_all)
            form.addRow("Area", aw)
            iw = QtWidgets.QWidget()
            il = QtWidgets.QGridLayout(iw)
            il.setContentsMargins(0, 0, 0, 0)
            b = panel.btns
            self.ck = {}
            for k, (key, txt, default) in enumerate((("wire", "Wire", b["wire"].isChecked()),
                                                     ("solid", "Solid (island colours)", b["solid"].isChecked()),
                                                     ("overlap", "Overlaps (red)", b["overlap"].isChecked()),
                                                     ("bg", "Background: " + panel.cb_bg.currentText() + (
                                                         f" ({panel.cb_chan.currentText()})" if panel.cb_chan.isVisible()
                                                         and (panel.cb_chan.currentData() or -1) >= 0 else ""),
                                                      panel.cb_bg.currentData() not in (None, "none")),
                                                     ("frame", "Tile frame", False))):
                c = QtWidgets.QCheckBox(txt)
                c.setChecked(bool(default))
                c.toggled.connect(self._update)
                il.addWidget(c, k // 2, k % 2)
                self.ck[key] = c
            self.ck["bg"].setEnabled(panel.cb_bg.currentData() not in (None, "none"))
            form.addRow("Include", iw)
            self.sp_w = QtWidgets.QSpinBox()
            self.sp_w.setRange(1, 8)
            self.sp_w.setSuffix(" px")
            self.sp_w.setValue(int(s.value("uvsave_wpx", 1)))
            form.addRow("Wire width", self.sp_w)
            self.ck_alpha = QtWidgets.QCheckBox("Transparent background (alpha channel)")
            self.ck_alpha.setChecked(s.value("uvsave_alpha", "true") in (True, "true"))
            self.ck_alpha.toggled.connect(self._update)
            form.addRow("", self.ck_alpha)
            stem = os.path.splitext(os.path.basename(model.path))[0]
            safe = re.sub(r'[<>:"/\\|?*\s]+', "_", mat_name).strip("._") or "material"
            name = f"{stem}_{safe}_UV" if len(panel.imgs) > 1 else f"{stem}_UV"
            fr = QtWidgets.QHBoxLayout()
            self.ed = QtWidgets.QLineEdit(os.path.join(s.value("uvsave_dir", "") or os.path.dirname(model.path),
                                                       name + self.cb_fmt.currentData()))
            bb_ = QtWidgets.QPushButton("Browse…")
            bb_.clicked.connect(self._browse)
            fr.addWidget(self.ed, 1)
            fr.addWidget(bb_)
            form.addRow("Save to", fr)
            self.lbl = QtWidgets.QLabel()
            self.lbl.setWordWrap(True)
            self.lbl.setStyleSheet("color:#aaa;")
            lay.addWidget(self.lbl)
            bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel)
            bb.accepted.connect(self._save)
            bb.rejected.connect(self.reject)
            lay.addWidget(bb)
            self.cb_fmt.currentIndexChanged.connect(self._fmt_changed)
            self.cb_size.currentIndexChanged.connect(self._update)
            self.r_tile.toggled.connect(self._update)
            self._fmt_changed()

        def _fmt_changed(self, *_):
            ext = self.cb_fmt.currentData()
            p = self.ed.text().strip()
            if p:
                self.ed.setText(os.path.splitext(p)[0] + ext)
            has_alpha = next(a for _n, e, a in self.FORMATS if e == ext)
            self.ck_alpha.setEnabled(has_alpha)
            self._update()

        def _browse(self):
            ext = self.cb_fmt.currentData()
            p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save UV map", self.ed.text(), f"Image (*{ext})")
            if p:
                if not p.lower().endswith(ext):
                    p += ext
                self.ed.setText(p)

        def _alpha(self):
            return self.ck_alpha.isEnabled() and self.ck_alpha.isChecked()

        def _update(self, *_):
            S = self.cb_size.currentData()
            parts = [k for k in ("wire", "solid", "overlap", "bg", "frame") if self.ck[k].isChecked()]
            names = {"wire": "wire", "solid": "solid", "overlap": "overlaps", "bg": "background", "frame": "frame"}
            a = self._alpha()
            if self.ck["bg"].isChecked() and a:
                note = "  (the background fills the image, so the alpha stays opaque)"
            else:
                note = ""
            self.lbl.setText(f"{os.path.basename(self.ed.text())}: {S} × {S} px, "
                             f"{'RGBA – transparent where there is nothing' if a else 'RGB, dark background'}; "
                             f"{', '.join(names[k] for k in parts) or 'nothing ticked'}" + note)

        def _save(self):
            path = self.ed.text().strip()
            if not path:
                return
            ext = self.cb_fmt.currentData()
            if not path.lower().endswith(ext):
                path += ext
            if os.path.exists(path) and QtWidgets.QMessageBox.question(
                    self, "Save UV map", f"{os.path.basename(path)} already exists. Replace it?") \
                    != QtWidgets.QMessageBox.Yes:
                return
            p = self.panel
            wc = p.wire_colour
            bg = p._bg_source() if self.ck["bg"].isChecked() else None
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
            try:
                img = render_uv(self.d, self.cb_size.currentData(), "all" if self.r_all.isChecked() else "tile",
                                wire=self.ck["wire"].isChecked(), solid=self.ck["solid"].isChecked(),
                                overlap=self.ck["overlap"].isChecked(), frame=self.ck["frame"].isChecked(),
                                bg=bg, wire_rgb=(wc.red(), wc.green(), wc.blue()), wire_px=self.sp_w.value(),
                                alpha=self._alpha(), bg_opacity=p.bg_opacity())
                write_rgba(path, img, keep_alpha=self._alpha())
            except Exception as e:
                QtWidgets.QApplication.restoreOverrideCursor()
                QtWidgets.QMessageBox.warning(self, "Save UV map", f"Could not save:\n{e}")
                return
            QtWidgets.QApplication.restoreOverrideCursor()
            s = main.settings
            s.setValue("uvsave_fmt", ext)
            s.setValue("uvsave_size", self.cb_size.currentData())
            s.setValue("uvsave_area", "all" if self.r_all.isChecked() else "tile")
            s.setValue("uvsave_alpha", self.ck_alpha.isChecked())
            s.setValue("uvsave_wpx", self.sp_w.value())
            s.setValue("uvsave_dir", os.path.dirname(path))
            main.statusBar().showMessage(f"UV map saved: {path}", 8000)
            self.accept()

    return CheckBar(), UVPanel()


def write_rgba(path, img, keep_alpha=True):
    """Write an RGBA uint8 image (straight alpha) with OpenImageIO; EXR as half float (linear from sRGB)."""
    import OpenImageIO as oiio
    a = img if keep_alpha else img[:, :, :3]
    ext = os.path.splitext(path)[1].lower()
    h, w, c = a.shape
    tmp = path + ".part" + ext
    if ext == ".exr":
        f = a.astype(np.float32) / 255.0
        rgb = f[:, :, :3]
        f[:, :, :3] = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
        if c == 4:
            f[:, :, :3] *= f[:, :, 3:4]           # EXR keeps premultiplied colour
        spec = oiio.ImageSpec(w, h, c, oiio.HALF)
        data = f
    else:
        spec = oiio.ImageSpec(w, h, c, oiio.UINT8)
        data = np.ascontiguousarray(a)
        if c == 4:
            spec.attribute("oiio:UnassociatedAlpha", 1)
        if ext in (".jpg", ".jpeg"):
            spec.attribute("Compression", "jpeg:95")
    spec.channelnames = ("R", "G", "B", "A")[:c]
    if c == 4:
        spec.alpha_channel = 3
    out = oiio.ImageOutput.create(tmp)
    if out is None or not out.open(tmp, spec):
        raise IOError(oiio.geterror() or "cannot open the file for writing")
    out.write_image(data)
    out.close()
    os.replace(tmp, path)


def island_of(me, t, uv_set=0):
    """The triangles of the UV island that triangle t of a mesh belongs to: faces joined through corners with
    the same place and the same UV."""
    T = me.indices.reshape(-1, 3)
    lst = getattr(me, "uv_list", []) or []
    s_ = uv_set if 0 <= uv_set < len(lst) else 0
    if not lst:
        return [t]
    uv = np.asarray(lst[s_], np.float64)
    P = np.asarray(me.positions, np.float64)
    key = np.round(np.column_stack([P * 1e4, uv * 1e6])).astype(np.int64)
    _u, weld = np.unique(key, axis=0, return_inverse=True)     # corners welded by place and UV
    weld = weld.reshape(-1)
    W = weld[T]                                                 # (n, 3)
    n = len(T)
    flat = W.reshape(-1)
    order = np.argsort(flat, kind="stable")                     # corner -> the triangles that use it
    starts = np.searchsorted(flat[order], np.arange(int(flat.max()) + 2))
    seen_t = np.zeros(n, bool)
    seen_c = np.zeros(int(flat.max()) + 1, bool)
    seen_t[t] = True
    front = np.array([t])
    while len(front):                                           # grow over shared corners
        cs = np.unique(W[front].reshape(-1))
        cs = cs[~seen_c[cs]]
        seen_c[cs] = True
        if not len(cs):
            break
        tris = np.concatenate([order[starts[c]:starts[c + 1]] for c in cs]) // 3
        tris = np.unique(tris)
        front = tris[~seen_t[tris]]
        seen_t[front] = True
    return np.flatnonzero(seen_t)


def uv_text(stats):
    uv = stats.get("uv", {})
    if not uv:
        return ""
    lines = ["", "UV map:",
             f"Islands: {uv.get('islands', 0)}", f"Seams: {uv.get('seams', 0)} edges",
             f"Space used: {uv.get('space', 0):.1f} %", f"Overlap: {uv.get('overlap', 0):.1f} %",
             f"Mirrored faces: {uv.get('mirrored', 0)}", f"Outside 0-1: {uv.get('outside', 0)} faces",
             f"UV sets: {uv.get('sets', '-')}"]
    for n, v in (uv.get("per_mat") or {}).items():
        lines.append(f"  {n}: {v['islands']} islands, space used {v['space']:.1f} %, overlap {v['overlap']:.1f} %")
    return "\n".join(lines)
