"""Channel packing for PBR texture maps (ORM and friends).

* Layouts (presets): which map lives in R, G, B and A, plus the file-name suffix (T_Rock_ORM.png).
* Extract: split a packed texture into greyscale maps (T_Rock_AO.png, T_Rock_Roughness.png ...).
* Pack: build a packed texture from greyscale maps, one set or a whole folder.

All values are handled as raw data (no colour transforms), and alpha is never
premultiplied, so every channel keeps exactly the value that was stored.
"""
import json
import os
import re

import numpy as np
import OpenImageIO as oiio
from PySide6 import QtCore, QtGui, QtWidgets

import core
from exporter import summary_label, summary_html, size_tag, TAG_CHOICES

# ---------------------------------------------------------------- map types
# name -> (file-name suffixes, value used when the map is missing, inverse type)
MAP_TYPES = {
    "AO":         (["ambientocclusion", "ambient_occlusion", "occlusion", "mixed_ao", "ao"], 1.0, None),
    "Roughness":  (["roughness", "rough", "rgh"], 0.5, "Smoothness"),
    "Metallic":   (["metallic", "metalness", "metal"], 0.0, None),
    "Smoothness": (["smoothness", "glossiness", "gloss", "smooth"], 0.5, "Roughness"),
    "Height":     (["height", "displacement", "disp"], 0.5, None),
    "Specular":   (["specular", "spec"], 0.5, None),
    "Opacity":    (["opacity", "transparency"], 1.0, None),
    "Detail":     (["detailmask", "detail_mask", "detail"], 0.0, None),
    "Emissive":   (["emissive", "emission"], 0.0, None),
    "Cavity":     (["cavity"], 1.0, None),
    "Subsurface": (["subsurface", "thickness", "sss"], 0.0, None),
    "Other":      ([], 0.0, None),
}
TYPE_NAMES = list(MAP_TYPES)
SHORT = {"AO": "AO", "Roughness": "Rough", "Metallic": "Metal", "Smoothness": "Smooth", "Height": "Height",
         "Specular": "Spec", "Opacity": "Opac", "Detail": "Detail", "Emissive": "Emis", "Cavity": "Cav",
         "Subsurface": "SSS", "Other": "Other"}

BUILTIN = [
    {"name": "ORM (Unreal / glTF)", "suffix": "ORM", "slots": ["AO", "Roughness", "Metallic", None]},
    {"name": "ARM", "suffix": "ARM", "slots": ["AO", "Roughness", "Metallic", None]},
    {"name": "RMA", "suffix": "RMA", "slots": ["Roughness", "Metallic", "AO", None]},
    {"name": "MRA", "suffix": "MRA", "slots": ["Metallic", "Roughness", "AO", None]},
    {"name": "Unity Mask Map", "suffix": "MaskMap", "slots": ["Metallic", "AO", "Detail", "Smoothness"]},
]
SLOT_NAMES = ["R", "G", "B", "A"]
SEPS = "_-. "


def _settings():
    return QtCore.QSettings("EXRView", "EXRView")


def custom_layouts():
    try:
        data = json.loads(_settings().value("pack_custom", "[]") or "[]")
        out = []
        for d in data:
            slots = [s if s in MAP_TYPES else None for s in (list(d.get("slots", [])) + [None] * 4)[:4]]
            if d.get("name") and any(slots):
                out.append({"name": str(d["name"]), "suffix": str(d.get("suffix", "")), "slots": slots, "custom": True})
        return out
    except Exception:
        return []


def save_custom_layouts(layouts):
    _settings().setValue("pack_custom", json.dumps(
        [{"name": l["name"], "suffix": l["suffix"], "slots": l["slots"]} for l in layouts]))
    _update_core_suffixes()


def all_layouts():
    return BUILTIN + custom_layouts()


def _update_core_suffixes():
    core.PACKED_SUFFIXES = sorted({l["suffix"].lower() for l in all_layouts() if l["suffix"]}, key=len, reverse=True)


_update_core_suffixes()


def _ends_with_token(stem_l, token):
    return stem_l == token or (stem_l.endswith(token) and stem_l[-len(token) - 1] in SEPS)


def layout_for_file(path):
    """The layout whose suffix the file name ends with (T_Rock_ORM.png -> ORM), else None."""
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    best = None
    for l in all_layouts():
        s = l["suffix"].lower()
        if s and _ends_with_token(stem, s) and (best is None or len(s) > len(best["suffix"])):
            best = l
    return best


def split_map_name(path):
    """'T_Rock_Roughness.png' -> ('T_Rock', 'Roughness'); (stem, None) if no known suffix."""
    stem = os.path.splitext(os.path.basename(path))[0]
    low = stem.lower()
    best = None
    for t, (sufs, _, _) in MAP_TYPES.items():
        for s in sufs:
            if _ends_with_token(low, s) and (best is None or len(s) > best[1]):
                best = (t, len(s))
    if best is None:
        return stem, None
    base = stem[:-best[1]].rstrip(SEPS)
    return (base or stem), best[0]


def packed_base(path, layout):
    stem = os.path.splitext(os.path.basename(path))[0]
    s = layout["suffix"]
    if s and _ends_with_token(stem.lower(), s.lower()):
        stem = stem[:-len(s)].rstrip(SEPS) or stem
    return stem


# ---------------------------------------------------------------- read / write
def read_raw(path):
    """Float32 HxWxC array with the stored values (no premultiplying), and the bit depth (8/16/32)."""
    cfg = oiio.ImageSpec()
    cfg.attribute("oiio:UnassociatedAlpha", 1)
    inp = oiio.ImageInput.open(path, cfg)
    if inp is None:
        raise IOError(f"{os.path.basename(path)}: {oiio.geterror() or 'cannot open'}")
    try:
        spec = inp.spec()
        px = inp.read_image(0, 0, 0, spec.nchannels, oiio.FLOAT)
        bits = {"uint8": 8, "uint16": 16}.get(str(spec.format), 16 if str(spec.format) == "half" else 32)
        names = list(spec.channelnames)
    finally:
        inp.close()
    if px is None:
        raise IOError(f"{os.path.basename(path)}: {oiio.geterror() or 'read failed'}")
    px = np.asarray(px, np.float32)
    if px.ndim == 2:
        px = px[:, :, None]
    return px, bits, names


_HEADERS = {}


def read_header(path):
    """(width, height, bits, channel count) from the file header only, or None. Cached by file date."""
    try:
        key = (os.path.normcase(os.path.abspath(path)), os.path.getmtime(path))
    except OSError:
        return None
    if key in _HEADERS:
        return _HEADERS[key]
    res = None
    inp = oiio.ImageInput.open(path)
    if inp is not None:
        try:
            s = inp.spec()
            bits = {"uint8": 8, "uint16": 16}.get(str(s.format), 16 if str(s.format) == "half" else 32)
            res = (s.width, s.height, bits, s.nchannels)
        finally:
            inp.close()
    _HEADERS[key] = res
    return res


SIZES = [("Full resolution", 1), ("1/2", 2), ("1/4", 4), ("1/8", 8)]


def _size_combo():
    cb = QtWidgets.QComboBox()
    for n, s in SIZES:
        cb.addItem(n, s)
    cb.setToolTip("Write smaller textures (averaged down, like a mip level)")
    return cb


def scaled(w, h, scale):
    return max(1, w // scale), max(1, h // scale)


def _tag_combo():
    cb = QtWidgets.QComboBox()
    for n, v in TAG_CHOICES:
        cb.addItem(n, v)
    cb.setToolTip("Mark the size in the file names, e.g. T_Rock_half_ORM.png or T_Rock_1024x1024_ORM.png\n"
                  "(the map name stays at the end, so EXR View still recognises the file)")
    k = cb.findData(_settings().value("pack_tag", "none"))
    cb.setCurrentIndex(max(0, k))
    cb.currentIndexChanged.connect(lambda _: _settings().setValue("pack_tag", cb.currentData()))
    return cb


def _size_row(form, dlg):
    """Size + 'Add to name' in one form row; sets dlg.cb_size and dlg.cb_tag."""
    dlg.cb_size = _size_combo()
    dlg.cb_tag = _tag_combo()
    row = QtWidgets.QHBoxLayout()
    row.addWidget(dlg.cb_size, 1)
    row.addWidget(QtWidgets.QLabel("  Add to name"))
    row.addWidget(dlg.cb_tag)
    form.addRow("Size", row)


def extract_targets(path, layout, which, scale=1, tag_mode="none"):
    """The file names extract() writes, without reading pixels."""
    tag = ""
    if tag_mode != "none":
        hd = read_header(path)
        if hd:
            tag = size_tag(tag_mode, scale, *scaled(hd[0], hd[1], scale))
    base = packed_base(path, layout) + tag
    return [os.path.join(os.path.dirname(path), f"{base}_{layout['slots'][k]}.png") for k in which
            if layout["slots"][k]]


def pack_plan(sources, bits=None, scale=1):
    """What pack() would write: (width, height, bits, channels, size note) – without reading pixels."""
    sizes, depth = [], []
    for s in sources:
        if s is None or not s.path:
            continue
        hd = read_header(s.path)
        if hd is None:
            continue
        sizes.append((hd[0], hd[1]))
        depth.append(hd[2])
    if not sizes:
        return None
    w, h = max(sizes, key=lambda t: t[0] * t[1])
    note = f"maps of different sizes – scaled to {w} × {h}" if len(set(sizes)) > 1 else ""
    if bits is None:
        bits = 16 if any(b > 8 for b in depth) else 8
    n = 4 if sources[3] is not None else 3
    if scale > 1:
        note = f"1/{scale} of {w} × {h}" + ("; maps of different sizes are matched to that first" if note else "")
        w, h = scaled(w, h, scale)
    return w, h, bits, n, note


def describe_pack(sources, slots, out_path, bits=None, scale=1):
    """Rows (label, text) for the 'Will be written as' box."""
    rows = [("File", os.path.basename(out_path) or "–"), ("Folder", os.path.dirname(out_path) or "–")]
    plan = pack_plan(sources, bits, scale)
    if plan is None:
        rows.append(("Size", "– (choose at least one map file)"))
        return rows
    w, h, b, n, note = plan
    rows.append(("Format", f"PNG · {b}-bit integer per channel · {'RGBA' if n == 4 else 'RGB (no alpha)'}"))
    rows.append(("Size", f"{w} × {h} px" + (f"  ({note})" if note else "")))
    for k in range(n):
        s = sources[k]
        t = slots[k] or "unused"
        if s is None:
            txt = f"{t} – 0"
        elif s.path:
            ch = "" if s.channel == "Auto" else f", channel {s.channel}"
            txt = f"{t} ← {os.path.basename(s.path)}{ch}{', inverted' if s.invert else ''}"
        else:
            txt = f"{t} = {s.value:g} (no file)"
        rows.append((SLOT_NAMES[k], txt))
    rows.append(("Colour", "Raw data, no sRGB curve; alpha stored as data (not premultiplied)"
                 if n == 4 else "Raw data, no sRGB curve"))
    return rows


SOURCE_CHANNELS = ["Auto", "R", "G", "B", "A", "Luminance"]


def pick_channel(px, which="Auto"):
    n = px.shape[2]
    if which in ("R", "G", "B", "A"):
        k = "RGBA".index(which)
        if k >= n:
            raise ValueError(f"the file has no {which} channel")
        return px[:, :, k]
    if n == 1:
        return px[:, :, 0]
    rgb = px[:, :, :3] if n >= 3 else px[:, :, :1]
    if which == "Auto" and n >= 3:
        # a greyscale map saved as RGB: use R; a real colour image: luminance
        if np.allclose(rgb[::7, ::7, 0], rgb[::7, ::7, 1], atol=2e-3) and \
           np.allclose(rgb[::7, ::7, 0], rgb[::7, ::7, 2], atol=2e-3):
            return rgb[:, :, 0]
    if rgb.shape[2] == 3:
        return rgb[:, :, 0] * 0.2126 + rgb[:, :, 1] * 0.7152 + rgb[:, :, 2] * 0.0722
    return rgb[:, :, 0]


def _resize(ch, w, h):
    import imgutil
    return imgutil.resize(ch, w, h)


def write_png(path, arr, bits):
    arr = np.clip(arr, 0.0, 1.0).astype(np.float32)
    if arr.ndim == 2:
        arr = arr[:, :, None]
    h, w, c = arr.shape
    spec = oiio.ImageSpec(w, h, c, oiio.UINT16 if bits == 16 else oiio.UINT8)
    if c == 4:
        spec.attribute("oiio:UnassociatedAlpha", 1)     # store alpha as data, never un-premultiply
    spec.attribute("oiio:ColorSpace", "Raw")
    tmp = path + ".~tmp.png"
    out = oiio.ImageOutput.create(tmp)
    if out is None or not out.open(tmp, spec):
        raise IOError(f"cannot write {os.path.basename(path)}: {oiio.geterror()}")
    ok = out.write_image(np.ascontiguousarray(arr))
    out.close()
    if not ok:
        raise IOError(f"cannot write {os.path.basename(path)}: {oiio.geterror()}")
    try:
        os.replace(tmp, path)
    except PermissionError:
        os.remove(tmp)
        raise PermissionError(f"{os.path.basename(path)} is open in another program")


# ---------------------------------------------------------------- operations
class Source:
    """What goes into one slot: a file (with channel and invert) or a constant value."""
    def __init__(self, path=None, channel="Auto", invert=False, value=0.0):
        self.path, self.channel, self.invert, self.value = path, channel, invert, value


def pack(sources, out_path, bits=None, scale=1):
    """sources: 4 entries (R, G, B, A); None = slot not used (A: no alpha channel).
    Returns (out_path, size, notes)."""
    chans, sizes, depth, notes = [None] * 4, [], [], []
    for k, s in enumerate(sources):
        if s is None or not s.path:
            continue
        px, b, _ = read_raw(s.path)
        c = pick_channel(px, s.channel)
        if s.invert:
            c = 1.0 - c
        chans[k] = c
        sizes.append((c.shape[1], c.shape[0]))
        depth.append(b)
    if not sizes:
        raise ValueError("choose at least one map file")
    w, h = max(sizes, key=lambda t: t[0] * t[1])
    if len(set(sizes)) > 1:
        notes.append(f"maps of different sizes were scaled to {w}×{h}")
    if scale > 1:
        w, h = scaled(w, h, scale)
        notes.append(f"written at 1/{scale}: {w}×{h}")
    if bits is None:
        bits = 16 if any(b > 8 for b in depth) else 8
    n = 4 if sources[3] is not None else 3
    out = np.empty((h, w, n), np.float32)
    for k in range(n):
        s = sources[k]
        if chans[k] is not None:
            out[:, :, k] = _resize(chans[k], w, h)
        else:
            out[:, :, k] = s.value if s is not None else 0.0
    write_png(out_path, out, bits)
    return out_path, (w, h), notes


def extract(path, layout, which=None, bits=None, out_dir=None, scale=1, tag_mode="none"):
    """Write one greyscale PNG per slot of the layout (optionally at 1/2, 1/4, 1/8). Returns the written paths."""
    px, b, _ = read_raw(path)
    if scale > 1:
        import imgutil
        w, h = scaled(px.shape[1], px.shape[0], scale)
        if px.shape[2] <= 4:
            px = imgutil.resize(px, w, h)
        else:
            px = np.stack([imgutil.resize(px[:, :, k], w, h) for k in range(px.shape[2])], axis=2)
        if px.ndim == 2:
            px = px[:, :, None]
    if bits is None:
        bits = 16 if b > 8 else 8
    base = packed_base(path, layout) + size_tag(tag_mode, scale, px.shape[1], px.shape[0])
    out_dir = out_dir or os.path.dirname(path)
    written = []
    for k, t in enumerate(layout["slots"]):
        if not t or (which is not None and k not in which):
            continue
        if k >= px.shape[2]:
            continue
        p = os.path.join(out_dir, f"{base}_{t}.png")
        write_png(p, px[:, :, k], bits)
        written.append(p)
    return written


def find_sets(folder, layout, recursive=False):
    """Group the folder's images by base name -> list of (base_path, {type: path})."""
    files = []
    if recursive:
        for root, _, names in os.walk(folder):
            files += [os.path.join(root, n) for n in names]
    else:
        files = [os.path.join(folder, n) for n in os.listdir(folder)]
    needed = set(t for t in layout["slots"] if t)
    for t in list(needed):
        inv = MAP_TYPES[t][2]
        if inv:
            needed.add(inv)
    groups = {}
    for p in files:
        if os.path.splitext(p)[1].lower() not in core.IMAGE_EXTS or os.path.basename(p).startswith(".~"):
            continue
        if layout_for_file(p) is not None:
            continue                                  # already packed textures are not inputs
        base, t = split_map_name(p)
        if t is None or t not in needed:
            continue
        key = (os.path.dirname(p), base.lower())
        g = groups.setdefault(key, [os.path.join(os.path.dirname(p), base), {}])
        # prefer PNG/TGA/TIFF over JPEG when the same map exists twice
        if t not in g[1] or os.path.splitext(g[1][t])[1].lower() in (".jpg", ".jpeg"):
            g[1][t] = p
    return [(b, m) for (b, m) in sorted(groups.values(), key=lambda g: core._natural_key(g[0]))]


def sources_for_set(layout, maps, values):
    """Map found files to the layout's slots (uses the inverse map when needed: Gloss -> Roughness)."""
    out, used = [], []
    for k, t in enumerate(layout["slots"]):
        if not t:
            out.append(None)
            continue
        if t in maps:
            out.append(Source(maps[t]))
            used.append(t)
        elif MAP_TYPES[t][2] and MAP_TYPES[t][2] in maps:
            out.append(Source(maps[MAP_TYPES[t][2]], invert=True))
            used.append(f"{MAP_TYPES[t][2]} (inverted)")
        else:
            out.append(Source(value=values.get(t, MAP_TYPES[t][1])))
    return out, used


def packed_name(base_path, layout):
    return f"{base_path}_{layout['suffix'] or 'Packed'}.png"


# ---------------------------------------------------------------- UI helpers
def _layout_combo(selected=None):
    cb = QtWidgets.QComboBox()
    for l in all_layouts():
        cb.addItem(l["name"] + "   " + " · ".join(f"{n}={t}" for n, t in zip(SLOT_NAMES, l["slots"]) if t), l)
    if selected:
        for i in range(cb.count()):
            if cb.itemData(i)["name"] == selected["name"]:
                cb.setCurrentIndex(i)
    return cb


def _bits_combo(default_auto=True):
    cb = QtWidgets.QComboBox()
    if default_auto:
        cb.addItem("Same as the source", None)
    cb.addItem("8-bit", 8)
    cb.addItem("16-bit", 16)
    return cb


_IMG_FILTER = "Images (" + " ".join("*" + x for x in sorted(core.IMAGE_EXTS)) + ");;All files (*)"

UE_TIP = ("Tip for Unreal: on the packed texture untick sRGB and set Compression to Masks "
          "(the values are data, not colour).")


def _ask_overwrite(parent, paths):
    exist = [p for p in paths if os.path.exists(p)]
    if not exist:
        return True
    names = "\n".join(os.path.basename(p) for p in exist[:8]) + ("\n…" if len(exist) > 8 else "")
    return QtWidgets.QMessageBox.question(
        parent, "Overwrite?", f"These files already exist and will be replaced:\n\n{names}",
        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No) == QtWidgets.QMessageBox.Yes


# ---------------------------------------------------------------- Extract dialog
class ExtractDialog(QtWidgets.QDialog):
    def __init__(self, parent, path, layout):
        super().__init__(parent)
        self.path = path
        self.setWindowTitle("Extract channels")
        self.setMinimumWidth(520)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(QtWidgets.QLabel(f"<b>{os.path.basename(path)}</b>"))
        form = QtWidgets.QFormLayout()
        self.cb_layout = _layout_combo(layout)
        self.cb_layout.currentIndexChanged.connect(self._refresh)
        form.addRow("Channel layout", self.cb_layout)
        self.box = QtWidgets.QWidget()
        self.box_lay = QtWidgets.QHBoxLayout(self.box)
        self.box_lay.setContentsMargins(0, 0, 0, 0)
        self.checks = []
        for n in SLOT_NAMES:
            c = QtWidgets.QCheckBox()
            c.setChecked(True)
            self.checks.append(c)
            self.box_lay.addWidget(c)
        self.box_lay.addStretch(1)
        form.addRow("Save", self.box)
        self.cb_bits = _bits_combo()
        form.addRow("Bit depth", self.cb_bits)
        _size_row(form, self)
        lay.addLayout(form)
        self.ck_folder = QtWidgets.QCheckBox()
        lay.addWidget(self.ck_folder)
        self.lbl = summary_label()
        lay.addWidget(self.lbl)
        for c in self.checks:
            c.toggled.connect(self._refresh)
        self.cb_bits.currentIndexChanged.connect(self._refresh)
        self.cb_size.currentIndexChanged.connect(self._refresh)
        self.cb_tag.currentIndexChanged.connect(self._refresh)
        self.ck_folder.toggled.connect(self._refresh)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Ok).setText("Extract")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._refresh()

    def layout_(self):
        return self.cb_layout.currentData()

    def others(self):
        l = self.layout_()
        folder = os.path.dirname(self.path)
        out = []
        for n in sorted(os.listdir(folder), key=core._natural_key):
            p = os.path.join(folder, n)
            if os.path.splitext(n)[1].lower() in core.IMAGE_EXTS and l["suffix"] and \
               _ends_with_token(os.path.splitext(n)[0].lower(), l["suffix"].lower()):
                out.append(p)
        return out

    def _refresh(self):
        l = self.layout_()
        for c, n, t in zip(self.checks, SLOT_NAMES, l["slots"]):
            c.setText(f"{n} → {t}" if t else n)
            c.setVisible(bool(t))
        others = self.others()
        self.ck_folder.setText(f"All {len(others)} files in this folder ending in _{l['suffix']}" if l["suffix"] else "")
        self.ck_folder.setVisible(len(others) > 1)
        base = packed_base(self.path, l)
        hd = read_header(self.path)
        which = [k for k, c in enumerate(self.checks) if c.isChecked() and l["slots"][k]]
        rows = []
        names = [os.path.basename(p) for p in extract_targets(self.path, l, which, self.cb_size.currentData() or 1,
                                                             self.cb_tag.currentData())]
        rows.append(("Files", ", ".join(names) if names else "– (tick at least one channel)"))
        rows.append(("Folder", os.path.dirname(self.path) + "  (next to the source)"))
        if self.ck_folder.isVisible() and self.ck_folder.isChecked():
            rows.append(("Sets", f"the same for all {len(others)} files (each next to its source)"))
        if hd:
            b = self.cb_bits.currentData() or (16 if hd[2] > 8 else 8)
            rows.append(("Format", f"PNG · {b}-bit integer · greyscale (1 channel)"))
            sc = self.cb_size.currentData() or 1
            if sc > 1:
                w, h = scaled(hd[0], hd[1], sc)
                rows.append(("Size", f"{w} × {h} px  (1/{sc} of {hd[0]} × {hd[1]})"))
            else:
                rows.append(("Size", f"{hd[0]} × {hd[1]} px  (same as the source)"))
            missing = [SLOT_NAMES[k] for k in which if k >= hd[3]]
            if missing:
                rows.append(("Note", f"the source has no {', '.join(missing)} channel – skipped"))
        rows.append(("Colour", "Raw data, no sRGB curve"))
        self.lbl.setText(summary_html(rows))
        QtCore.QTimer.singleShot(0, lambda: self.resize(self.width(), self.sizeHint().height()))

    def run(self):
        l = self.layout_()
        which = [k for k, c in enumerate(self.checks) if c.isChecked() and l["slots"][k]]
        if not which:
            return
        files = self.others() if (self.ck_folder.isVisible() and self.ck_folder.isChecked()) else [self.path]
        sc, tg = self.cb_size.currentData() or 1, self.cb_tag.currentData()
        targets = [p for f in files for p in extract_targets(f, l, which, sc, tg)]
        if not _ask_overwrite(self, targets):
            return
        prog = QtWidgets.QProgressDialog("Extracting…", "Cancel", 0, len(files), self)
        prog.setWindowModality(QtCore.Qt.WindowModal)
        prog.setMinimumDuration(300)
        done, errors = [], []
        for i, f in enumerate(files):
            if prog.wasCanceled():
                break
            prog.setValue(i)
            prog.setLabelText(os.path.basename(f))
            QtWidgets.QApplication.processEvents()
            try:
                done += extract(f, l, which, self.cb_bits.currentData(), scale=sc, tag_mode=tg)
            except Exception as e:
                errors.append(f"{os.path.basename(f)}: {e}")
        prog.setValue(len(files))
        _report(self.parent(), "Extract channels", done, errors)


# ---------------------------------------------------------------- Pack dialog (one set)
class _SlotRow:
    def __init__(self, dlg, grid, row, slot):
        self.dlg, self.slot = dlg, slot
        self.type = None
        self.lbl = QtWidgets.QLabel()
        self.ed = QtWidgets.QLineEdit()
        self.ed.setPlaceholderText("no file – use the value")
        self.ed.setMinimumWidth(300)
        self.ed.textChanged.connect(dlg._changed)
        self.btn = QtWidgets.QPushButton("…")
        self.btn.setFixedWidth(30)
        self.btn.clicked.connect(self.browse)
        self.cb_ch = QtWidgets.QComboBox()
        self.cb_ch.addItems(SOURCE_CHANNELS)
        self.cb_ch.setToolTip("Which channel of the file to use (Auto: greyscale map → R, colour image → luminance)")
        self.ck_inv = QtWidgets.QCheckBox("Invert")
        self.ck_inv.setToolTip("1 − value, e.g. Gloss / Smoothness → Roughness")
        self.sp_val = QtWidgets.QDoubleSpinBox()
        self.sp_val.setRange(0, 1)
        self.sp_val.setSingleStep(0.05)
        self.sp_val.setDecimals(3)
        self.sp_val.setToolTip("Value used when no file is chosen")
        self.widgets = [self.lbl, self.ed, self.btn, self.cb_ch, self.ck_inv, self.sp_val]
        for c, w in enumerate(self.widgets):
            grid.addWidget(w, row, c)

    def set_type(self, t):
        self.type = t
        for w in self.widgets:
            w.setVisible(bool(t))
        if t:
            self.lbl.setText(f"<b>{SLOT_NAMES[self.slot]}</b>  {t}")
            self.sp_val.setValue(MAP_TYPES[t][1])

    def browse(self):
        start = self.ed.text() or self.dlg.last_dir()
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self.dlg, f"{self.type} map", start, _IMG_FILTER)
        if p:
            self.ed.setText(p)

    def source(self):
        if not self.type:
            return None
        p = self.ed.text().strip()
        if p:
            return Source(p, self.cb_ch.currentText(), self.ck_inv.isChecked())
        return Source(value=self.sp_val.value())


class PackDialog(QtWidgets.QDialog):
    def __init__(self, parent, start_path=None, layout=None):
        super().__init__(parent)
        self.setWindowTitle("Pack channels")
        self.setMinimumWidth(760)
        self._auto_out = True
        lay = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel("Channel layout"))
        self.cb_layout = _layout_combo(layout)
        self.cb_layout.currentIndexChanged.connect(self._layout_changed)
        top.addWidget(self.cb_layout, 1)
        b = QtWidgets.QPushButton("Find maps…")
        b.setToolTip("Pick any one map of the set (e.g. T_Rock_Roughness.png):\n"
                     "the other maps with the same name are filled in automatically")
        b.clicked.connect(self.find_maps)
        top.addWidget(b)
        lay.addLayout(top)
        grid = QtWidgets.QGridLayout()
        grid.setColumnStretch(1, 1)
        self.rows = [_SlotRow(self, grid, k, k) for k in range(4)]
        lay.addLayout(grid)
        form = QtWidgets.QFormLayout()
        orow = QtWidgets.QHBoxLayout()
        self.ed_out = QtWidgets.QLineEdit()
        self.ed_out.textEdited.connect(lambda _: setattr(self, "_auto_out", False))
        orow.addWidget(self.ed_out, 1)
        b = QtWidgets.QPushButton("…")
        b.setFixedWidth(30)
        b.clicked.connect(self.browse_out)
        orow.addWidget(b)
        form.addRow("Save as", orow)
        self.cb_bits = _bits_combo()
        self.cb_bits.setItemText(0, "Same as the maps (16-bit if any map is 16-bit)")
        form.addRow("Bit depth", self.cb_bits)
        _size_row(form, self)
        self.ck_open = QtWidgets.QCheckBox("Open the result")
        self.ck_open.setChecked(True)
        form.addRow("", self.ck_open)
        lay.addLayout(form)
        tip = QtWidgets.QLabel("Maps of different sizes are scaled to the largest one.  " + UE_TIP)
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#aaa;")
        lay.addWidget(tip)
        self.lbl_sum = summary_label()
        lay.addWidget(self.lbl_sum)
        self.ed_out.textChanged.connect(self._update_summary)
        self.cb_bits.currentIndexChanged.connect(self._update_summary)
        self.cb_size.currentIndexChanged.connect(self._changed)
        self.cb_tag.currentIndexChanged.connect(self._changed)
        for r in self.rows:
            r.cb_ch.currentIndexChanged.connect(self._update_summary)
            r.ck_inv.toggled.connect(self._update_summary)
            r.sp_val.valueChanged.connect(self._update_summary)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Ok).setText("Pack")
        bb.accepted.connect(self.run)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._layout_changed()
        if start_path and os.path.isfile(start_path):
            self.fill_from(start_path)
        self._update_summary()

    def layout_(self):
        return self.cb_layout.currentData()

    def last_dir(self):
        for r in self.rows:
            if r.ed.text():
                return os.path.dirname(r.ed.text())
        return _settings().value("last_dir", "")

    def _layout_changed(self):
        for r, t in zip(self.rows, self.layout_()["slots"]):
            r.set_type(t)
        self._changed()

    def _tag(self):
        if not hasattr(self, "cb_tag") or self.cb_tag.currentData() == "none":
            return ""
        sc = self.cb_size.currentData() or 1
        plan = pack_plan([r.source() for r in self.rows], None, sc)
        return size_tag(self.cb_tag.currentData(), sc, plan[0], plan[1]) if plan else ""

    def _changed(self, *_):
        if self._auto_out:
            for r in self.rows:
                p = r.ed.text().strip()
                if p:
                    base, _ = split_map_name(p)
                    self.ed_out.setText(os.path.join(os.path.dirname(p),
                                                     f"{base}{self._tag()}_{self.layout_()['suffix'] or 'Packed'}.png"))
                    break
        self._update_summary()

    def _update_summary(self, *_):
        if not hasattr(self, "lbl_sum"):
            return
        out = self.ed_out.text().strip()
        if out and not out.lower().endswith(".png"):
            out += ".png"
        rows = describe_pack([r.source() for r in self.rows], self.layout_()["slots"], out,
                             self.cb_bits.currentData(), self.cb_size.currentData() or 1)
        if out and os.path.exists(out):
            rows.append(("Note", "the file exists and will be replaced"))
        self.lbl_sum.setText(summary_html(rows))

    def fill_from(self, path):
        base, t = split_map_name(path)
        folder = os.path.dirname(path)
        sets = [s for s in find_sets(folder, self.layout_()) if os.path.basename(s[0]).lower() == base.lower()]
        if not sets:
            if t is None:
                return
            sets = [(os.path.join(folder, base), {t: path})]
        maps = sets[0][1]
        for r in self.rows:
            r.ed.clear()
            r.ck_inv.setChecked(False)
            r.cb_ch.setCurrentIndex(0)
        srcs, _ = sources_for_set(self.layout_(), maps, {})
        for r, s in zip(self.rows, srcs):
            if s is not None and s.path:
                r.ed.setText(s.path)
                r.ck_inv.setChecked(s.invert)

    def find_maps(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Any map of the set", self.last_dir(), _IMG_FILTER)
        if p:
            self._auto_out = True
            self.fill_from(p)

    def browse_out(self):
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save packed texture", self.ed_out.text(), "PNG (*.png)")
        if p:
            if not p.lower().endswith(".png"):
                p += ".png"
            self.ed_out.setText(p)
            self._auto_out = False

    def run(self):
        out = self.ed_out.text().strip()
        srcs = [r.source() for r in self.rows]
        if not any(s is not None and s.path for s in srcs):
            QtWidgets.QMessageBox.information(self, "Pack channels", "Choose at least one map file.")
            return
        if not out:
            QtWidgets.QMessageBox.information(self, "Pack channels", "Choose where to save the result.")
            return
        if not out.lower().endswith(".png"):
            out += ".png"
        if not _ask_overwrite(self, [out]):
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            _, (w, h), notes = pack(srcs, out, self.cb_bits.currentData(), self.cb_size.currentData() or 1)
        except Exception as e:
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, "Pack channels", f"Could not pack:\n{e}")
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        self.result_path = out
        msg = f"Saved {os.path.basename(out)}  ({w}×{h})"
        if notes:
            msg += "  –  " + "; ".join(notes)
        self.parent().statusBar().showMessage(msg, 8000)
        self.accept()


# ---------------------------------------------------------------- Pack folder dialog
class PackFolderDialog(QtWidgets.QDialog):
    def __init__(self, parent, folder, layout=None):
        super().__init__(parent)
        self.setWindowTitle("Pack folder")
        self.setMinimumSize(760, 520)
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        frow = QtWidgets.QHBoxLayout()
        self.ed_dir = QtWidgets.QLineEdit(folder)
        self.ed_dir.editingFinished.connect(self.scan)
        frow.addWidget(self.ed_dir, 1)
        b = QtWidgets.QPushButton("…")
        b.setFixedWidth(30)
        b.clicked.connect(self.browse)
        frow.addWidget(b)
        form.addRow("Folder", frow)
        self.cb_layout = _layout_combo(layout)
        self.cb_layout.currentIndexChanged.connect(self.scan)
        form.addRow("Channel layout", self.cb_layout)
        self.ck_sub = QtWidgets.QCheckBox("Include subfolders")
        self.ck_sub.toggled.connect(self.scan)
        form.addRow("", self.ck_sub)
        self.ck_skip = QtWidgets.QCheckBox("Skip sets that already have a packed file")
        self.ck_skip.setChecked(True)
        self.ck_skip.toggled.connect(self.scan)
        form.addRow("", self.ck_skip)
        self.cb_bits = _bits_combo()
        self.cb_bits.setItemText(0, "Same as the maps (16-bit if any map is 16-bit)")
        self.cb_bits.currentIndexChanged.connect(lambda _: self.scan())
        form.addRow("Bit depth", self.cb_bits)
        _size_row(form, self)
        self.cb_size.currentIndexChanged.connect(lambda _: self.scan())
        self.cb_tag.currentIndexChanged.connect(lambda _: self.scan())
        lay.addLayout(form)
        self.vals_box = QtWidgets.QGroupBox("Value for missing maps")
        self.vals_lay = QtWidgets.QHBoxLayout(self.vals_box)
        self.vals = {}
        lay.addWidget(self.vals_box)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["Texture set", "Found maps", "Missing → value", "Result"])
        self.tree.setRootIsDecorated(False)
        for c in range(3):
            self.tree.header().setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeToContents)
        lay.addWidget(self.tree, 1)
        self.lbl = QtWidgets.QLabel()
        self.lbl.setStyleSheet("color:#aaa;")
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.btn_ok = bb.button(QtWidgets.QDialogButtonBox.Ok)
        self.btn_ok.setText("Pack")
        bb.accepted.connect(self.run)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.sets = []
        self.scan()

    def layout_(self):
        return self.cb_layout.currentData()

    def browse(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder with texture maps", self.ed_dir.text())
        if d:
            self.ed_dir.setText(d)
            self.scan()

    def _rebuild_values(self):
        while self.vals_lay.count():
            w = self.vals_lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        old = {t: sp.value() for t, sp in self.vals.items()}
        self.vals = {}
        for t in self.layout_()["slots"]:
            if not t:
                continue
            self.vals_lay.addWidget(QtWidgets.QLabel(t))
            sp = QtWidgets.QDoubleSpinBox()
            sp.setRange(0, 1)
            sp.setDecimals(3)
            sp.setSingleStep(0.05)
            sp.setValue(old.get(t, MAP_TYPES[t][1]))
            self.vals[t] = sp
            self.vals_lay.addWidget(sp)
        self.vals_lay.addStretch(1)

    def scan(self):
        self._rebuild_values()
        self.tree.clear()
        folder = self.ed_dir.text().strip()
        l = self.layout_()
        self.sets = []
        if not os.path.isdir(folder):
            self.lbl.setText("Choose a folder.")
            self.btn_ok.setEnabled(False)
            return
        found = find_sets(folder, l, self.ck_sub.isChecked())
        skipped = 0
        sc, tg = self.cb_size.currentData() or 1, self.cb_tag.currentData()
        for base, maps in found:
            srcs, used = sources_for_set(l, maps, {})
            plan = pack_plan(srcs, self.cb_bits.currentData(), sc)
            out = packed_name(base + (size_tag(tg, sc, plan[0], plan[1]) if plan else ""), l)
            if self.ck_skip.isChecked() and os.path.exists(out):
                skipped += 1
                continue
            missing = [t for t, s in zip(l["slots"], srcs) if s is not None and not s.path]
            rel = os.path.relpath(base, folder)
            res = os.path.basename(out)
            if plan:
                w, h, b, n, note = plan
                res += f"  ·  {w}×{h}, {b}-bit {'RGBA' if n == 4 else 'RGB'}" + (" (scaled)" if note else "")
                if self.cb_size.currentData() and self.cb_size.currentData() > 1:
                    res = res.replace(" (scaled)", "") + f" (1/{self.cb_size.currentData()})"
            it = QtWidgets.QTreeWidgetItem([rel, ", ".join(used), ", ".join(missing), res])
            if plan and plan[4]:
                it.setToolTip(3, plan[4])
            if missing:
                it.setForeground(2, QtGui.QBrush(QtGui.QColor(230, 170, 60)))
            self.tree.addTopLevelItem(it)
            self.sets.append((base, maps, it, out))
        txt = f"{len(self.sets)} texture set(s) to pack"
        if skipped:
            txt += f", {skipped} skipped (a packed file with that name already exists)"
        if not found:
            names = ", ".join(sorted({t for t in l['slots'] if t}))
            txt = (f"No maps found. File names must end in the map name, e.g. T_Rock_Roughness.png "
                   f"(looking for: {names}).")
        if self.sets:
            txt += ("\nEach is written as a PNG (RGB, or RGBA when the layout uses A), raw data without an sRGB "
                    "curve, at the size of its largest map" + (f" × {self.cb_size.currentText()}" if (self.cb_size.currentData() or 1) > 1 else "")
                    + "; bit depth: " + self.cb_bits.currentText() + ".")
        self.lbl.setText(txt + "\n" + UE_TIP)
        self.btn_ok.setEnabled(bool(self.sets))

    def run(self):
        l = self.layout_()
        values = {t: sp.value() for t, sp in self.vals.items()}
        targets = [o for _, _, _, o in self.sets]
        if not _ask_overwrite(self, targets):
            return
        prog = QtWidgets.QProgressDialog("Packing…", "Cancel", 0, len(self.sets), self)
        prog.setWindowModality(QtCore.Qt.WindowModal)
        prog.setMinimumDuration(300)
        done, errors = [], []
        for i, (base, maps, it, out) in enumerate(self.sets):
            if prog.wasCanceled():
                break
            prog.setValue(i)
            prog.setLabelText(os.path.basename(base))
            QtWidgets.QApplication.processEvents()
            srcs, _ = sources_for_set(l, maps, values)
            try:
                pack(srcs, out, self.cb_bits.currentData(), self.cb_size.currentData() or 1)
                done.append(out)
            except Exception as e:
                errors.append(f"{os.path.basename(base)}: {e}")
        prog.setValue(len(self.sets))
        _report(self.parent(), "Pack folder", done, errors)
        self.accept()


MAP_SUFFIX = {"Base colour": "BaseColor", "Normal": "Normal", "Roughness / Metallic": "ORM",
              "Roughness": "Roughness", "Metallic": "Metallic", "Occlusion": "AO", "Emissive": "Emissive",
              "Specular": "Specular", "Opacity": "Opacity", "Bump / Height": "Height"}


def _safe_name(s):
    import re
    s = re.sub(r'[<>:"/\\|?*\s]+', "_", str(s)).strip("._")
    return s or "material"


def model_texture_files(model, folder):
    """[(path, uint8 image)] for every texture of a 3D model (also those packed inside a GLB / FBX)."""
    stem = _safe_name(os.path.splitext(os.path.basename(model.path))[0])
    used = {mesh.material for mesh in model.meshes}
    mats = [m for k, m in enumerate(model.materials) if k in used] or list(model.materials)
    out, seen_img, names = [], set(), set()
    for m in mats:
        maps = dict(m.maps)
        if not maps and m.texture is not None:
            maps["Base colour"] = m.texture
        mname = _safe_name(m.name) if len(mats) > 1 else ""
        for mapname, img in maps.items():
            if img is None or id(img) in seen_img:
                continue
            seen_img.add(id(img))
            suffix = MAP_SUFFIX.get(mapname, _safe_name(mapname))
            base = "_".join(x for x in (stem, mname, suffix) if x)
            name, k = base, 2
            while name.lower() in names:
                name = f"{base}_{k}"
                k += 1
            names.add(name.lower())
            out.append((os.path.join(folder, name + ".png"), img))
    return out


def save_model_textures(parent, model):
    """Save all textures of the shown 3D model as PNG files (glTF metallic-roughness as _ORM)."""
    start = os.path.join(os.path.dirname(model.path),
                         _safe_name(os.path.splitext(os.path.basename(model.path))[0]) + "_textures")
    folder = QtWidgets.QFileDialog.getExistingDirectory(parent, "Save the model's textures to",
                                                        os.path.dirname(start))
    if not folder:
        return
    files = model_texture_files(model, folder)
    if not files:
        QtWidgets.QMessageBox.information(parent, "Save model textures", "This model has no textures.")
        return
    if not _ask_overwrite(parent, [p for p, _ in files]):
        return
    done, errors = [], []
    for path, img in files:
        try:
            a = np.asarray(img)
            if a.ndim == 3 and a.shape[2] == 4 and a[:, :, 3].min() == 255:
                a = a[:, :, :3]                    # no real alpha: RGB
            write_png(path, a.astype(np.float32) / 255.0, 8)
            done.append(path)
        except Exception as e:
            errors.append(f"{os.path.basename(path)}: {e}")
    _report(parent, "Save model textures", done, errors)


def _report(parent, title, done, errors):
    msg = f"{len(done)} file(s) written."
    if done:
        msg += "\n\n" + "\n".join(os.path.basename(p) for p in done[:12]) + ("\n…" if len(done) > 12 else "")
    if errors:
        msg += f"\n\n{len(errors)} problem(s):\n" + "\n".join(errors[:10])
        QtWidgets.QMessageBox.warning(parent, title, msg)
    else:
        QtWidgets.QMessageBox.information(parent, title, msg)


# ---------------------------------------------------------------- custom layouts editor
class LayoutsDialog(QtWidgets.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Custom channel layouts")
        self.setMinimumWidth(640)
        self.items = custom_layouts()
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(QtWidgets.QLabel("Your own layouts. The suffix is the end of the file name, "
                                       "e.g. MRAO for T_Rock_MRAO.png."))
        self.table = QtWidgets.QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Name", "Suffix", "R", "G", "B", "A"])
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        lay.addWidget(self.table, 1)
        row = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Add")
        b.clicked.connect(lambda: self._add({"name": "My layout", "suffix": "", "slots": ["AO", "Roughness", "Metallic", None]}))
        row.addWidget(b)
        b = QtWidgets.QPushButton("Remove")
        b.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()) if self.table.currentRow() >= 0 else None)
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        for l in self.items:
            self._add(l)

    def _add(self, l):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QtWidgets.QTableWidgetItem(l["name"]))
        self.table.setItem(r, 1, QtWidgets.QTableWidgetItem(l["suffix"]))
        for k in range(4):
            cb = QtWidgets.QComboBox()
            cb.addItem("—", None)
            for t in TYPE_NAMES:
                cb.addItem(t, t)
            cb.setCurrentIndex(max(0, cb.findData(l["slots"][k])) if l["slots"][k] else 0)
            self.table.setCellWidget(r, 2 + k, cb)

    def save(self):
        out = []
        for r in range(self.table.rowCount()):
            name = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip()
            suf = re.sub(r"[^A-Za-z0-9]", "", self.table.item(r, 1).text() if self.table.item(r, 1) else "")
            slots = [self.table.cellWidget(r, 2 + k).currentData() for k in range(4)]
            if name and any(slots):
                out.append({"name": name, "suffix": suf, "slots": slots})
        save_custom_layouts(out)
        self.accept()


# ---- normal maps: OpenGL (+Y, green up) or DirectX (-Y, green down) -----------------------------------------------
import re as _re

_NORMAL_WORDS = ("normal", "normals", "nrm", "nor", "nrml", "normalmap", "nm")
_GL_WORDS = ("gl", "opengl", "ogl", "yup")
_DX_WORDS = ("dx", "directx", "d3d", "ydown")


def normal_kind(path):
    """('gl' | 'dx' | '', is_normal_map) from the file name: Rock_Normal_DX.png -> ('dx', True)."""
    s = os.path.splitext(os.path.basename(path or ""))[0].lower()
    tokens = [t for t in _re.split(r"[_\-. ]+", s) if t and not t.isdigit()]
    is_n = any(t in _NORMAL_WORDS for t in tokens) or "normal" in s or (len(tokens) > 1 and tokens[-1] == "n")
    kind = ""
    for t in tokens:
        if t in _GL_WORDS or _re.fullmatch(r"(normal|nrm|nor)(gl|opengl)", t):
            kind = "gl"
        elif t in _DX_WORDS or _re.fullmatch(r"(normal|nrm|nor)(dx|directx)", t):
            kind = "dx"
    return kind, is_n


def swap_gl_dx(name):
    """Rock_Normal_GL_0001 -> Rock_Normal_DX_0001 (and back); no tag: '' (nothing to swap)."""
    pairs = {"gl": "dx", "dx": "gl", "opengl": "directx", "directx": "opengl", "ogl": "dx"}
    out, n = _re.subn(r"(?i)([_\-. ]|normal|nrm|nor)(opengl|directx|ogl|gl|dx)(?=[_\-. ]|$)",
                      lambda m: m.group(1) + _case_like(m.group(2), pairs[m.group(2).lower()]), name)
    return out if n else ""


def _case_like(src, word):
    return word.upper() if src.isupper() else (word.capitalize() if src[:1].isupper() else word)
