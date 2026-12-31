"""Compose ▸ To After Effects: a .jsx script that builds the same composition in After Effects.

Run it in After Effects with File ▸ Scripts ▸ Run Script File… It imports the base and the layer files (sequences,
videos, pictures), makes a comp of the base's size, frame rate and length, and puts the layers in the same order with
their blend mode, opacity, fades, start / end, position and scale. Timing (offset, Loop / Ping-Pong / Hold, Before the
start, Freeze) is done with Time Remap expressions, so it is frame-exact. Text and subtitles become AE text layers;
adjustment layers and the Colour tabs become AE effects (Exposure, Hue/Saturation, Brightness & Contrast).
What AE has no simple match for (temperature, tint, sepia, the text box, the Look) is listed at the end."""
import json
import os

# EXR View blend name -> After Effects BlendingMode (AE spells "SILHOUETE" with one T)
BLEND_AE = {
    "Normal": "NORMAL", "Darken": "DARKEN", "Multiply": "MULTIPLY", "Color Burn": "COLOR_BURN",
    "Linear Burn": "LINEAR_BURN", "Darker Color": "DARKER_COLOR", "Add": "ADD", "Lighten": "LIGHTEN",
    "Screen": "SCREEN", "Color Dodge": "COLOR_DODGE", "Lighter Color": "LIGHTER_COLOR", "Overlay": "OVERLAY",
    "Soft Light": "SOFT_LIGHT", "Hard Light": "HARD_LIGHT", "Linear Light": "LINEAR_LIGHT",
    "Vivid Light": "VIVID_LIGHT", "Pin Light": "PIN_LIGHT", "Hard Mix": "HARD_MIX", "Difference": "DIFFERENCE",
    "Exclusion": "EXCLUSION", "Subtract": "SUBTRACT", "Divide": "DIVIDE", "Hue": "HUE",
    "Saturation": "SATURATION", "Color": "COLOR", "Luminosity": "LUMINOSITY", "Stencil Alpha": "STENCIL_ALPHA",
    "Silhouette Alpha": "SILHOUETE_ALPHA"}


def _hex(c):
    c = str(c or "#ffffff").lstrip("#")
    try:
        return [int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    except ValueError:
        return [1.0, 1.0, 1.0]


def _colour(adjust, on=True):
    """The parts of a Colour / Adjustment setting AE gets as effects; (dict or None, [names left out])."""
    import compose
    if compose.colour_of(adjust, on) is None:
        return None, []
    a = adjust
    out = {"exposure": float(a.get("exposure", 0.0)), "gamma": float(a.get("gamma", 1.0)),
           "offset": float(a.get("offset", 0.0)), "hue": float(a.get("hue", 0.0)),
           "saturation": float(a.get("saturation", 0.0)), "contrast": float(a.get("contrast", 0.0))}
    left = [n for k, n in (("temperature", "temperature"), ("tint_amt", "tint"), ("sepia", "sepia"))
            if float(a.get(k, 0.0))]
    return out, left


def _fade_keys(a, b, fin, fout, op):
    """Opacity keys (frame, %) like EXR View's fades; [] = a constant opacity."""
    keys = []
    if fin:
        keys += [(a - 1, 0.0), (a + int(fin), op)]
    if fout:
        keys += [(b - int(fout), op), (b + 1, 0.0)]
    return sorted(keys)


def build(comp, base_size, fps, name="EXR View Compose"):
    """The data for the script and the notes (what was left out)."""
    import compose
    base = comp.base
    n_base = len(base)
    bfw, bfh = base_size
    notes = []
    d = {"name": name, "w": int(bfw), "h": int(bfh), "fps": float(fps), "n": n_base,
         "base": {"path": base.paths[0], "seq": n_base > 1 and getattr(base, "video", None) is None,
                  "solo": bool(comp.base_solo)},
         "layers": []}
    col, left = _colour(comp.base_adjust, comp.base_adjust_on)
    d["base"]["colour"] = col
    if left:
        notes.append(f"Base colour: {', '.join(left)} not exported")
    for ly in comp.layers:
        a, b = ly.span(n_base)
        e = {"name": ly.name, "kind": ly.kind, "visible": bool(ly.visible), "solo": bool(ly.solo),
             "blend": BLEND_AE.get(ly.blend, "NORMAL"), "opacity": float(ly.opacity) * 100.0,
             "in": a, "out": b + 1, "fades": _fade_keys(a, b, ly.fade_in, ly.fade_out, float(ly.opacity) * 100.0)}
        if ly.kind == "adjust":
            col, left = _colour(ly.adjust, True)
            e["colour"] = col or {}
            if left:
                notes.append(f"{ly.name}: {', '.join(left)} not exported")
        elif ly.kind in ("text", "srt"):
            st = ly.style
            e["style"] = {"font": st.get("font", "Arial"), "size": float(st.get("size", 72)),
                          "bold": bool(st.get("bold")), "italic": bool(st.get("italic")),
                          "color": _hex(st.get("color")), "align": st.get("align", "center"),
                          "spacing": float(st.get("spacing", 1.15)), "tracking": float(st.get("tracking", 0.0)),
                          "outline": float(st.get("outline", 0.0)), "outline_color": _hex(st.get("outline_color")),
                          "shadow": float(st.get("shadow", 0.0)), "shadow_blur": float(st.get("shadow_blur", 0.0)),
                          "shadow_color": _hex(st.get("shadow_color")),
                          "shadow_opacity": float(st.get("shadow_opacity", 0.0))}
            e["scale"] = float(ly.scale) * 100.0
            if float(st.get("box", 0.0)) > 0:
                notes.append(f"{ly.name}: the box behind the text not exported")
            if ly.kind == "text":
                e["text"] = ly.text
                p0 = ly.pos_at(a, n_base, bfw, bfh)
                p1 = ly.pos_at(b, n_base, bfw, bfh)
                e["pos"] = [[a, bfw / 2 + p0[0], bfh / 2 + p0[1]]]
                if tuple(p0) != tuple(p1):
                    e["pos"].append([b, bfw / 2 + p1[0], bfh / 2 + p1[1]])
            else:
                fr = float(comp.fps or fps)
                cues = []
                for t0, t1, txt in ly.cues:
                    ca = int(ly.offset) + int(round(t0 * fr))
                    cb = int(ly.offset) + int(round(t1 * fr)) - 1
                    if cb < 0 or ca >= n_base:
                        continue
                    cues.append({"text": txt, "in": max(0, ca), "out": min(n_base, cb + 1),
                                 "fades": _fade_keys(ca, cb, ly.fade_in, ly.fade_out, float(ly.opacity) * 100.0)})
                e["cues"] = cues
                e["pos"] = [[0, bfw / 2 + ly.pos[0], bfh / 2 + ly.pos[1]]]
            col, left = _colour(ly.adjust, ly.adjust_on)
            e["colour"] = col
        else:
            lfw, lfh = ly.full_size()
            x0, y0, x1, y1 = compose.layer_rect(ly.size, ly.scale, ly.pos, bfw, bfh, lfw, lfh)
            e.update(path=ly.seq.paths[0], seq=len(ly.seq) > 1 and getattr(ly.seq, "video", None) is None,
                     video=getattr(ly.seq, "video", None) is not None, nfr=len(ly.seq),
                     alpha=ly.alpha, offset=int(ly.offset), length=int(ly.length or 0),
                     freeze=-1 if ly.freeze is None else int(ly.freeze), time=ly.time, before=ly.before,
                     pos=[(x0 + x1) / 2 * bfw, (y0 + y1) / 2 * bfh],
                     scale=[(x1 - x0) * bfw / max(1, lfw) * 100.0, (y1 - y0) * bfh / max(1, lfh) * 100.0])
            col, left = _colour(ly.adjust, ly.adjust_on)
            e["colour"] = col
        if left and ly.kind != "adjust":
            notes.append(f"{ly.name}: colour {', '.join(left)} not exported")
        d["layers"].append(e)
    return d, notes


_JS = r"""// EXR View – Compose for After Effects. Run it: File > Scripts > Run Script File...
// It imports the files below and builds the comp. Nothing in your project is changed apart from what it adds.
(function () {
var D = __DATA__;
var NOTES = __NOTES__;
function fr(f) { return f / D.fps; }
function imp(path, seq) {
    var f = new File(path);
    if (!f.exists) { missing.push(path); return null; }
    var io = new ImportOptions(f);
    if (seq && io.canImportAs(ImportAsType.FOOTAGE)) { io.sequence = true; io.forceAlphabetical = false; }
    var it = app.project.importFile(io);
    try { if (seq) it.mainSource.conformFrameRate = D.fps; } catch (e) {}
    it.parentFolder = folder;
    return it;
}
function setp(eff, names, v) {
    for (var i = 0; i < names.length; i++) {
        try { eff.property(names[i]).setValue(v); return; } catch (e) {}
    }
}
function colour(layer, c) {
    if (!c) return;
    var fx = layer.property("ADBE Effect Parade");
    if (c.exposure || c.gamma != 1 || c.offset) {
        var ex = fx.addProperty("ADBE Exposure2");
        setp(ex, ["Exposure", "ADBE Exposure2-0003"], c.exposure);
        setp(ex, ["Offset", "ADBE Exposure2-0004"], c.offset);
        setp(ex, ["Gamma Correction", "ADBE Exposure2-0005"], c.gamma);
    }
    if (c.hue || c.saturation) {
        var hs = fx.addProperty("ADBE HUE SATURATION");
        setp(hs, ["Master Hue", "ADBE HUE SATURATION-0004"], c.hue);
        setp(hs, ["Master Saturation", "ADBE HUE SATURATION-0005"], c.saturation);
    }
    if (c.contrast) {
        var bc = fx.addProperty("ADBE Brightness & Contrast 2");
        setp(bc, ["Contrast", "ADBE Brightness & Contrast 2-0002"], c.contrast);
    }
}
function fades(layer, keys, op) {
    var o = layer.property("ADBE Transform Group").property("ADBE Opacity");
    if (!keys || !keys.length) { o.setValue(op); return; }
    for (var i = 0; i < keys.length; i++) o.setValueAtTime(fr(keys[i][0]), keys[i][1]);
}
function common(layer, e) {
    layer.inPoint = fr(e["in"]);
    layer.outPoint = fr(e.out);
    try { layer.blendingMode = BlendingMode[e.blend]; } catch (x) {}
    if (!e.visible) layer.enabled = false;
    if (e.solo) layer.solo = true;
}
function textLayer(e, txt) {
    var s = e.style;
    var t = comp.layers.addText(txt);
    var src = t.property("ADBE Text Properties").property("ADBE Text Document");
    var td = src.value;
    td.resetCharStyle();
    td.resetParagraphStyle();
    td.text = txt;
    try { td.font = s.font; } catch (x) {}
    td.fontSize = s.size;
    td.fillColor = s.color;
    td.applyFill = true;
    try { td.fauxBold = s.bold; td.fauxItalic = s.italic; } catch (x) {}
    td.justification = s.align == "left" ? ParagraphJustification.LEFT_JUSTIFY :
        (s.align == "right" ? ParagraphJustification.RIGHT_JUSTIFY : ParagraphJustification.CENTER_JUSTIFY);
    td.tracking = s.tracking / Math.max(1, s.size) * 1000;
    try { td.autoLeading = false; td.leading = s.size * s.spacing * 1.17; } catch (x) {}
    if (s.outline > 0) {
        td.applyStroke = true; td.strokeColor = s.outline_color; td.strokeWidth = s.outline * 2;
        td.strokeOverFill = false;
    }
    src.setValue(td);
    if (s.shadow_opacity > 0 && (s.shadow > 0 || s.shadow_blur > 0)) {
        var ds = t.property("ADBE Effect Parade").addProperty("ADBE Drop Shadow");
        setp(ds, ["Shadow Color", "ADBE Drop Shadow-0001"], s.shadow_color);
        setp(ds, ["Opacity", "ADBE Drop Shadow-0002"], s.shadow_opacity * 255);
        setp(ds, ["Direction", "ADBE Drop Shadow-0003"], 135);
        setp(ds, ["Distance", "ADBE Drop Shadow-0004"], s.shadow * 1.414);
        setp(ds, ["Softness", "ADBE Drop Shadow-0005"], s.shadow_blur * 2);
    }
    var r = t.sourceRectAtTime(0, false);
    var tr = t.property("ADBE Transform Group");
    tr.property("ADBE Anchor Point").setValue([r.left + r.width / 2, r.top + r.height / 2]);
    tr.property("ADBE Scale").setValue([e.scale, e.scale]);
    return t;
}
function setPos(layer, pos) {
    var p = layer.property("ADBE Transform Group").property("ADBE Position");
    if (pos.length == 1) { p.setValue([pos[0][1], pos[0][2]]); return; }
    for (var i = 0; i < pos.length; i++) p.setValueAtTime(fr(pos[i][0]), [pos[i][1], pos[i][2]]);
    for (var k = 1; k <= p.numKeys; k++) {
        p.setInterpolationTypeAtKey(k, KeyframeInterpolationType.LINEAR, KeyframeInterpolationType.LINEAR);
    }
}
var missing = [];
app.beginUndoGroup("EXR View Compose");
// linear blending like EXR View (Blend Colors Using 1.0 Gamma, 32 bit)
try { app.project.bitsPerChannel = 32; app.project.linearBlending = true; } catch (x) {}
var folder = app.project.items.addFolder(D.name + " – files");
var comp = app.project.items.addComp(D.name, D.w, D.h, 1.0, fr(D.n), D.fps);
var bi = imp(D.base.path, D.base.seq);
if (bi) {
    var bl = comp.layers.add(bi);
    bl.startTime = 0;
    colour(bl, D.base.colour);
    if (D.base.solo) bl.solo = true;
}
for (var i = 0; i < D.layers.length; i++) {
    var e = D.layers[i];
    var L = null;
    if (e.kind == "adjust") {
        L = comp.layers.addSolid([1, 1, 1], e.name, D.w, D.h, 1.0, fr(D.n));
        L.adjustmentLayer = true;
        colour(L, e.colour);
        common(L, e);
        fades(L, e.fades, e.opacity);
    } else if (e.kind == "text") {
        L = textLayer(e, e.text);
        L.name = e.name;
        setPos(L, e.pos);
        colour(L, e.colour);
        common(L, e);
        fades(L, e.fades, e.opacity);
    } else if (e.kind == "srt") {
        for (var c = 0; c < e.cues.length; c++) {
            var q = e.cues[c];
            L = textLayer(e, q.text);
            L.name = e.name + " " + (c + 1);
            setPos(L, e.pos);
            colour(L, e.colour);
            common(L, {"in": q["in"], out: q.out, blend: e.blend, visible: e.visible, solo: e.solo});
            fades(L, q.fades, e.opacity);
        }
        continue;
    } else {
        var it = imp(e.path, e.seq);
        if (!it) continue;
        try {
            if (e.alpha == "straight") it.mainSource.alphaMode = AlphaMode.STRAIGHT;
            else if (e.alpha == "ignore") it.mainSource.alphaMode = AlphaMode.IGNORE;
        } catch (x) {}
        L = comp.layers.add(it);
        L.startTime = 0;
        var moving = (e.seq || e.video) && e.nfr > 1;
        if (moving) {
            // the layer's own frame for each comp frame – the same rules as EXR View (offset, Before the start,
            // Freeze, Loop / Ping-Pong / Hold)
            L.timeRemapEnabled = true;
            L.property("ADBE Time Remapping").expression =
                "var fps=" + D.fps + ", n=" + e.nfr + ", off=" + e.offset + ", fz=" + e.freeze +
                ", mode='" + e.time + "';\n" +
                "var j=Math.round(time*fps)-off; if(j<0) j=0; var k;\n" +
                "if(fz>=0) k=fz; else if(j<n) k=j; else if(mode=='loop') k=j%n;\n" +
                "else if(mode=='pingpong'){var q=j%(2*n-2); k=q<n?q:2*n-2-q;} else k=n-1;\n" +
                "k/fps;";
        }
        var tr = L.property("ADBE Transform Group");
        tr.property("ADBE Position").setValue(e.pos);
        tr.property("ADBE Scale").setValue(e.scale);
        colour(L, e.colour);
        common(L, e);
        fades(L, e.fades, e.opacity);
    }
}
comp.openInViewer();
app.endUndoGroup();
var msg = "EXR View Compose: \"" + D.name + "\" is built (" + D.layers.length + " layers over the base).";
if (missing.length) msg += "\n\nFiles not found:\n" + missing.join("\n");
if (NOTES.length) msg += "\n\nNot exported (no simple match in After Effects):\n" + NOTES.join("\n");
alert(msg);
})();
"""


def write(path, comp, base_size, fps, name=None):
    """Writes the .jsx; returns the notes (what was left out)."""
    name = name or os.path.splitext(os.path.basename(path))[0]
    d, notes = build(comp, base_size, fps, name)
    js = _JS.replace("__DATA__", json.dumps(d, ensure_ascii=False, indent=1)) \
            .replace("__NOTES__", json.dumps(notes, ensure_ascii=False))
    with open(path, "w", encoding="utf-8-sig") as f:      # BOM: AE reads the file as UTF-8 (Lithuanian letters)
        f.write(js)
    return notes
