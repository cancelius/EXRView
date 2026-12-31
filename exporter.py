"""
EXR View - export of the current frame, a frame range, the whole sequence or all
images of a folder to PNG / JPEG / TIFF / OpenEXR / TGA / DPX / BMP.
"""
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import OpenImageIO as oiio
from PySide6 import QtCore, QtGui, QtWidgets

import core
import color
import video_export as vx

def summary_label():
    """A framed label listing exactly how the file(s) will be written."""
    lbl = QtWidgets.QLabel()
    lbl.setTextFormat(QtCore.Qt.RichText)
    lbl.setWordWrap(True)
    lbl.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
    lbl.setStyleSheet("QLabel{background:#262626; border:1px solid #444; border-radius:3px; padding:6px; color:#ddd;}")
    lbl.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Maximum)
    return lbl


def summary_html(rows, title="Will be written as"):
    import html
    out = [f"<div style='color:#8ab4f8; margin-bottom:3px;'><b>{html.escape(title)}</b></div>",
           "<table cellspacing='0' cellpadding='1'>"]
    for k, v in rows:
        out.append(f"<tr><td style='color:#999; padding-right:10px;' valign='top'>{html.escape(k)}</td>"
                   f"<td>{html.escape(str(v))}</td></tr>")
    return "".join(out) + "</table>"


# name, extension, supports alpha, default "as seen"
FORMATS = [("PNG", ".png", True, True), ("JPEG", ".jpg", False, True), ("TIFF", ".tif", True, True),
           ("OpenEXR", ".exr", True, False), ("TGA", ".tga", True, True), ("DPX", ".dpx", False, True),
           ("BMP", ".bmp", False, True)]


class ExportOptions:
    def __init__(self):
        self.seq = None            # source sequence
        self.indices = []          # frames (indices into seq) to export
        self.step = ""             # the stepped playback's name for the burn-in (when baked)
        self.hold = None           # stepped playback baked: {frame written: frame whose picture it shows}
        self.paths = []            # their files (for messages)
        self.out_dir = ""
        self.fmt = "PNG"
        self.ext = ".png"
        self.bits = 8              # 8 / 16 for PNG, TIFF; 10 for DPX
        self.exr_type = "half"     # half / float
        self.exr_comp = "zip"
        self.tif_comp = "lzw"
        self.jpg_quality = 92
        self.as_seen = True        # apply view transform, exposure, gamma, channel
        self.alpha = True
        self.scale = 1             # 1, 2, 4, 8
        self.size_tag = "none"     # none / word (_half ...) / res (_1024x1024): added to the file names
        self.eye = (0.0, 0.0, 1.0, 1.0)
        self.layer = None
        self.layers = None         # list of layers: export every layer into its own file
        # view settings ("as seen")
        self.mode = 1
        self.gain = 1.0
        self.gamma = 1.0
        self.chan = 0
        self.ocio = None           # (OcioManager, src, display, view)
        self.grade = None          # colour adjust (grade.Grade) or None
        # video
        self.video_path = ""
        self.vfamily = "h264"
        self.quality = 20
        self.use_gpu = True
        self.fps = 30.0
        self.spherical = False
        self.stereo = "mono"
        self.sound = None          # (sound file, start seconds) for video export
        self.sound_gain = 1.0      # sound level in the video (1.0 = as in the file)
        self.flip_g = False        # normal map: green turned over (G -> 1 - G), OpenGL <-> DirectX
        self.swap_gldx = False     # ... and _GL / _DX swapped in the written names
        self.shapes = None         # drawn shapes (annotate) written on the frames, or None
        self.burn = None           # burn-in: {"frame", "tc", "file", "seq", "date", "text", "custom", "pos", "size", "box"}
        self.compare = None        # A|B compare written into the frames (compare_export), or None


def _safe(name):
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name).strip("._") or "layer"


SIZE_WORDS = {2: "half", 4: "quarter", 8: "eighth"}
TAG_CHOICES = [("Nothing", "none"), ("Size word  (_half, _quarter, _eighth)", "word"),
               ("Resolution  (_1024x1024)", "res")]
_DIMS = {}


def size_tag(mode, scale, w, h):
    """Text added to a file name for its size: '_half' or '_1024x1024' (w, h = the written size)."""
    if mode == "word" and scale > 1:
        return "_" + SIZE_WORDS.get(scale, f"1-{scale}")
    if mode == "res" and w and h:
        return f"_{w}x{h}"
    return ""


def out_dims(seq, i, opts):
    """Width and height of the written image of frame i (from the file header)."""
    if seq.video is not None:
        w, h = seq.video.width, seq.video.height
    else:
        path = seq.paths[i] if seq.is_folder else seq.paths[0]
        try:
            key = (path, os.path.getmtime(path))
        except OSError:
            key = (path, 0)
        if key not in _DIMS:
            info = core.file_info(path)
            _DIMS[key] = (info.get("width", 0), info.get("height", 0))
        w, h = _DIMS[key]
    s = opts.scale
    if s > 1:
        w, h = w // s, h // s
    u0, v0, u1, v1 = opts.eye
    if (u0, v0, u1, v1) != (0.0, 0.0, 1.0, 1.0):
        w = int(round(u1 * w)) - int(round(u0 * w))
        h = int(round(v1 * h)) - int(round(v0 * h))
    if getattr(opts, "compare", None) and opts.compare.get("mode") == "side":
        w *= 2
    return w, h


def _insert_tag(stem, tag):
    """Put the tag before the frame number: shot__01_0001 -> shot__01_1024x1024_0001."""
    if not tag:
        return stem
    m = core._SEQ_RE.match(stem)
    if not m:
        return stem + tag
    prefix, digits, tail = m.groups()
    base = prefix.rstrip("._-")
    if not base:                                   # the name is only a number: 0001 -> 1024x1024_0001
        return tag.lstrip("_") + (prefix or "_") + digits + tail
    return base + tag + prefix[len(base):] + digits + tail


def target_path(seq, i, opts, layer=None):
    src = seq.paths[i]
    stem = os.path.splitext(os.path.basename(src))[0]
    tag = ""
    if opts.size_tag != "none":
        tag = size_tag(opts.size_tag, opts.scale, *out_dims(seq, i, opts))
    if seq.video is not None:
        stem += tag + f"_{seq.frames[i]:05d}"     # a video: one image per frame
    elif seq.is_folder and core._SEQ_RE.match(stem) is None:
        stem += tag
    else:
        stem = _insert_tag(stem, tag)
    if layer is not None:
        stem += "_" + _safe(layer.name)
    if getattr(opts, "swap_gldx", False):
        import packing
        stem = packing.swap_gl_dx(stem) or stem
    return os.path.join(opts.out_dir, stem + opts.ext)


def jobs_for(opts):
    """(index, target, layer) for every file to write."""
    seq = opts.seq
    hold = getattr(opts, "hold", None) or {}           # stepped playback baked: the held frame's picture
    if opts.layers:
        return [(hold.get(i, i), target_path(seq, i, opts, l), l) for i in opts.indices for l in opts.layers]
    return [(hold.get(i, i), target_path(seq, i, opts), opts.layer) for i in opts.indices]


# ------------------------------------------------------------- pixel processing
def _srgb(c):
    c = np.maximum(c, 0)
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def _rec709(c):
    c = np.maximum(c, 0)
    return np.where(c < 0.018, 4.5 * c, 1.099 * np.power(c, 0.45) - 0.099)


class _Processor:
    def __init__(self, opts):
        self.o = opts
        self.cpu = None
        if opts.as_seen and opts.mode == 4 and opts.ocio:
            mgr, src, disp, view = opts.ocio
            t = color.OCIO.DisplayViewTransform(src=src, display=disp, view=view)
            self.cpu = mgr.config.getProcessor(t).getDefaultCPUProcessor()

    def view(self, rgb, mode=None, grade=True):
        o = self.o
        rgb = rgb * o.gain
        g = o.grade if grade else None
        mode = o.mode if mode is None else mode
        if g is not None:
            rgb = g.apply_np(rgb)
        if mode == 0:
            pass
        elif mode == 1:
            rgb = _srgb(rgb)
        elif mode == 2:
            rgb = _rec709(rgb)
        elif mode == 3:
            rgb = np.power(np.maximum(rgb, 0), 1 / 2.2)
        elif mode == 4 and self.cpu is not None:
            rgb = np.ascontiguousarray(rgb, np.float32)
            self.cpu.applyRGB(rgb)
        if o.gamma != 1.0:
            rgb = np.power(np.maximum(rgb, 0), 1 / o.gamma)
        if g is not None and g.cube_in is not None:
            rgb = g.apply_cube_np(rgb)        # opened .cube: on the display values, like on screen
        return rgb

    def _b_display(self, i):
        """B's frame for A's frame i, as shown (its own view mode when set), or None when B has none."""
        o, c = self.o, self.o.compare
        bi = c["bmap"].get(i, -1)
        if bi < 0:
            return None
        fd = core.load_index(c["seq"], bi, o.scale)
        if fd.error or fd.pixels is None:
            return None
        px = fd.pixels.astype(np.float32)
        h, w, ch = px.shape
        u0, v0, u1, v1 = o.eye
        if (u0, v0, u1, v1) != (0.0, 0.0, 1.0, 1.0):
            px = px[int(round(v0 * h)):int(round(v1 * h)), int(round(u0 * w)):int(round(u1 * w))]
        rgb = np.repeat(px[:, :, :1], 3, axis=2) if ch < 3 else px[:, :, :3]
        if o.chan in (1, 2, 3):
            rgb = np.repeat(rgb[:, :, o.chan - 1:o.chan], 3, axis=2)
        elif o.chan == 5:
            rgb = np.repeat((rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32))[:, :, None], 3, axis=2)
        return np.clip(self.view(rgb, mode=c.get("mode_b"), grade=c.get("grade_b", False)), 0.0, 1.0)

    def run(self, i, dst, layer=None):
        out, names = self.process(i, layer)
        if names is not None:
            self._write(dst, out, names or None)
        else:
            self._write(dst, out)

    def process(self, i, layer=None, for_video=False):
        """Frame i -> (float array, channel names or None). For video: RGB only, 0..1."""
        o = self.o
        fd = core.load_composed(o.seq, i, o.scale, layer)
        if fd.error:
            raise IOError(fd.error)
        px = fd.pixels.astype(np.float32)
        h, w, c = px.shape
        # stereo eye crop
        u0, v0, u1, v1 = o.eye
        if (u0, v0, u1, v1) != (0.0, 0.0, 1.0, 1.0):
            px = px[int(round(v0 * h)):int(round(v1 * h)), int(round(u0 * w)):int(round(u1 * w))]
        if o.flip_g and px.shape[2] >= 3:              # normal map OpenGL <-> DirectX
            px = np.array(px, np.float32, copy=True)
            px[:, :, 1] = 1.0 - px[:, :, 1]
        if o.fmt == "OpenEXR" and not o.as_seen:
            names = [n.split(".")[-1] for n in (fd.channel_names or [])]
            if names and names[-1] == "(0)":            # padding added only for display
                names = names[:-1]
                px = px[:, :, :-1]
            if len(names) != px.shape[2]:
                names = ["R", "G", "B", "A"][:px.shape[2]] if px.shape[2] <= 4 else None
            keep = px.shape[2] if (o.alpha or px.shape[2] < 4) else 3
            return np.ascontiguousarray(px[:, :, :keep]), (names[:keep] if names else [])
        if c == 1:
            rgb, a = np.repeat(px, 3, axis=2), None
        elif c == 2:
            rgb, a = np.repeat(px[:, :, :1], 3, axis=2), px[:, :, 1]
        else:
            rgb, a = px[:, :, :3], (px[:, :, 3] if c >= 4 else None)
        fmt_alpha = next((f[2] for f in FORMATS if f[0] == o.fmt), False)
        keep_alpha = o.alpha and fmt_alpha and a is not None and not for_video

        if o.as_seen:
            if o.chan == 4:                                     # alpha view
                rgb = np.repeat((a if a is not None else np.ones(rgb.shape[:2], np.float32))[:, :, None], 3, axis=2)
                keep_alpha = False
            else:
                if o.chan in (1, 2, 3):
                    rgb = np.repeat(rgb[:, :, o.chan - 1:o.chan], 3, axis=2)
                elif o.chan == 5:
                    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
                    rgb = np.repeat(lum[:, :, None], 3, axis=2)
                if keep_alpha:
                    # renders are premultiplied; image files with alpha expect straight colour
                    safe = np.where(a > 1e-6, a, 1.0)[:, :, None]
                    rgb = np.where(a[:, :, None] > 1e-6, rgb / safe, 0.0)
                rgb = self.view(rgb)
                if o.shapes:                                    # drawn rectangles / arrows / texts
                    import annotate
                    rgb = annotate.apply(np.clip(rgb, 0.0, 1.0), o, i, fd.full_width, fd.full_height)
                if o.compare:                                   # A|B: wipe / side by side / difference
                    import compare_export
                    rgb = compare_export.compose(np.clip(rgb, 0.0, 1.0), self._b_display(i), o.compare)
                    keep_alpha = False
                if o.burn:                                      # burn-in text on the display values
                    import burnin
                    rgb = burnin.apply(np.clip(rgb, 0.0, 1.0), o, i)
        # video has no alpha: premultiplied renders end up over black, like in most players
        out = np.concatenate([rgb, a[:, :, None]], axis=2) if keep_alpha else rgb
        if o.fmt != "OpenEXR" or for_video:
            out = np.clip(out, 0.0, 1.0)
        return np.ascontiguousarray(out, np.float32), None

    def _write(self, dst, arr, names=None):
        o = self.o
        h, w, n = arr.shape
        if o.fmt == "OpenEXR":
            td = oiio.HALF if o.exr_type == "half" else oiio.FLOAT
        elif o.fmt in ("PNG", "TIFF") and o.bits == 16:
            td = oiio.UINT16
        elif o.fmt == "DPX":
            td = oiio.UINT16
        else:
            td = oiio.UINT8
        spec = oiio.ImageSpec(w, h, n, td)
        spec.channelnames = tuple(names) if names and len(names) == n else ("R", "G", "B", "A")[:n] if n <= 4 \
            else tuple(f"C{i}" for i in range(n))
        if "A" in spec.channelnames:
            spec.alpha_channel = list(spec.channelnames).index("A")
        if o.fmt == "JPEG":
            spec.attribute("compression", f"jpeg:{int(o.jpg_quality)}")
        elif o.fmt == "OpenEXR":
            spec.attribute("compression", o.exr_comp)
        elif o.fmt == "TIFF":
            spec.attribute("compression", o.tif_comp)
        elif o.fmt == "DPX":
            spec.attribute("oiio:BitsPerSample", 10)
        if o.fmt != "OpenEXR" and not o.as_seen:
            spec.attribute("oiio:ColorSpace", "Linear")
        tmp = dst + ".part"
        out = oiio.ImageOutput.create(dst)
        if out is None:
            raise IOError(oiio.geterror() or f"cannot write {o.fmt}")
        # write to a temporary name first, so a cancelled export leaves no broken files
        if not out.open(tmp, spec):
            raise IOError(out.geterror() or "cannot open the output file")
        ok = out.write_image(arr)
        out.close()
        if not ok:
            raise IOError(out.geterror() or "write failed")
        os.replace(tmp, dst)


# ------------------------------------------------------------- background job
class ExportJob(QtCore.QObject):
    progress = QtCore.Signal(int, int)          # done, total
    finished = QtCore.Signal(int, list, bool)   # written, errors, cancelled

    def __init__(self, opts, workers):
        super().__init__()
        self.opts = opts
        self.workers = workers
        self.cancel = False

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        o = self.opts
        os.makedirs(o.out_dir, exist_ok=True)
        proc = _Processor(o)
        jobs = jobs_for(o)
        total, done, errors = len(jobs), 0, []
        lock = threading.Lock()

        def one(job):
            nonlocal done
            src, dst, layer = job          # src: frame index
            if self.cancel:
                return
            try:
                proc.run(src, dst, layer)
            except Exception as e:
                with lock:
                    errors.append(f"{os.path.basename(dst)}: {e}")
            with lock:
                done += 1
                self.progress.emit(done, total)

        with ThreadPoolExecutor(max_workers=self.workers) as ex:
            list(ex.map(one, jobs))
        written = done - len(errors) if not self.cancel else max(0, done - len(errors))
        self.finished.emit(written, errors, self.cancel)


# ------------------------------------------------------------- dialog
class ExportDialog(QtWidgets.QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Export images or video")
        self.setMinimumWidth(560)
        seq = main.seq
        s = main.settings
        self.as_seen_touched = False
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)

        # range
        rng = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(rng)
        rl.setContentsMargins(0, 0, 0, 0)
        what = "files in the folder" if seq.is_folder else "frames"
        cur_name = f"frame {seq.frames[main.cur]}" if seq.video is not None else os.path.basename(seq.paths[main.cur])
        self.r_cur = QtWidgets.QRadioButton(f"Current {'file' if seq.is_folder else 'frame'}  ({cur_name})")
        self.r_all = QtWidgets.QRadioButton(f"All {len(seq)} {what}")
        rr = QtWidgets.QHBoxLayout()
        self.r_rng = QtWidgets.QRadioButton("From")
        self.sp_from = QtWidgets.QSpinBox()
        self.sp_to = QtWidgets.QSpinBox()
        for sp in (self.sp_from, self.sp_to):
            sp.setRange(seq.frames[0], seq.frames[-1])
        self.sp_from.setValue(seq.frames[0])
        self.sp_to.setValue(seq.frames[-1])
        rr.addWidget(self.r_rng)
        rr.addWidget(self.sp_from)
        rr.addWidget(QtWidgets.QLabel("to"))
        rr.addWidget(self.sp_to)
        rr.addStretch(1)
        rl.addWidget(self.r_cur)
        rl.addWidget(self.r_all)
        rl.addLayout(rr)
        (self.r_all if len(seq) > 1 and not seq.is_folder else self.r_cur).setChecked(True)
        rg = main.play_range() if hasattr(main, "play_range") else None
        if rg and not seq.is_folder:
            self.sp_from.setValue(seq.frames[rg[0]])
            self.sp_to.setValue(seq.frames[rg[1]])
            self.r_rng.setChecked(True)
            self.r_rng.setText("In / Out:  from")
        form.addRow("Export", rng)
        self.ck_step = None
        if int(getattr(main, "cb_step", None) and main.cb_step.currentData() or 0):
            self.ck_step = QtWidgets.QCheckBox(f"Bake the stepped playback ({main.cb_step.currentText()}) into the "
                                               "files")
            self.ck_step.setToolTip("Every frame keeps its place (same length, same frame numbers), but shows the\n"
                                    "frame held as on screen – counted from the first frame exported")
            self.ck_step.setChecked(s.value("exp_step", "true") in (True, "true"))
            form.addRow("", self.ck_step)

        # format
        self.cb_fmt = QtWidgets.QComboBox()
        self.cb_fmt.addItems([f[0] for f in FORMATS])
        self.cb_fmt.insertSeparator(self.cb_fmt.count())
        self.cb_fmt.addItems([f[0] for f in vx.VIDEO_FORMATS])
        self.cb_fmt.setCurrentText(s.value("exp_fmt", "PNG"))
        form.addRow("Format", self.cb_fmt)

        # format options
        self.opt_box = QtWidgets.QWidget()
        ol = QtWidgets.QHBoxLayout(self.opt_box)
        ol.setContentsMargins(0, 0, 0, 0)
        self.lbl_q = QtWidgets.QLabel("Quality")
        self.sp_q = QtWidgets.QSpinBox()
        self.sp_q.setRange(1, 100)
        self.sp_q.setValue(int(s.value("exp_q", 92)))
        self.lbl_bits = QtWidgets.QLabel("Bit depth")
        self.cb_bits = QtWidgets.QComboBox()
        self.cb_bits.addItems(["8-bit", "16-bit"])
        self.cb_bits.setCurrentText(s.value("exp_bits", "8-bit"))
        self.lbl_exr = QtWidgets.QLabel("Data")
        self.cb_exrt = QtWidgets.QComboBox()
        self.cb_exrt.addItems(["half (16-bit float)", "float (32-bit)"])
        self.lbl_comp = QtWidgets.QLabel("Compression")
        self.cb_comp = QtWidgets.QComboBox()
        for w in (self.lbl_q, self.sp_q, self.lbl_bits, self.cb_bits, self.lbl_exr, self.cb_exrt,
                  self.lbl_comp, self.cb_comp):
            ol.addWidget(w)
        ol.addStretch(1)
        self.opt_label = QtWidgets.QLabel("Options")
        form.addRow(self.opt_label, self.opt_box)

        # video options
        self.vid_box = QtWidgets.QWidget()
        vl = QtWidgets.QGridLayout(self.vid_box)
        vl.setContentsMargins(0, 0, 0, 0)
        self.cb_vq = QtWidgets.QComboBox()
        for name, q in vx.QUALITIES:
            self.cb_vq.addItem(name, q)
        self.cb_vq.setCurrentIndex(int(s.value("exp_vq", 1)))
        self.sp_fps = QtWidgets.QDoubleSpinBox()
        self.sp_fps.setRange(1, 240)
        self.sp_fps.setDecimals(3)
        self.sp_fps.setValue(main.sp_fps.value())
        self.ck_gpu = QtWidgets.QCheckBox("Use the NVIDIA GPU (NVENC) when possible")
        self.ck_gpu.setToolTip("Much faster. H.264 on the GPU goes up to 4096 px wide; wider videos use the CPU\n"
                               "(or choose H.265, which the GPU can do up to 8K).")
        self.ck_gpu.setChecked(s.value("exp_gpu", "true") in (True, "true"))
        vl.addWidget(QtWidgets.QLabel("Quality"), 0, 0)
        vl.addWidget(self.cb_vq, 0, 1)
        vl.addWidget(QtWidgets.QLabel("  Frame rate"), 0, 2)
        vl.addWidget(self.sp_fps, 0, 3)
        vl.addWidget(self.ck_gpu, 1, 0, 1, 4)
        self.ck_360 = QtWidgets.QCheckBox("360° video (equirectangular) – adds the metadata for YouTube and VR players")
        self.ck_360.setChecked(bool(main.viewer.pano))
        self.cb_stereo = QtWidgets.QComboBox()
        for name, key in vx.STEREO:
            self.cb_stereo.addItem(name, key)
        vl.addWidget(self.ck_360, 2, 0, 1, 3)
        vl.addWidget(self.cb_stereo, 2, 3)
        t = getattr(main, "track", None)
        self.ck_sound = QtWidgets.QCheckBox()
        has_sound = t is not None and t.ready and t.pcm is not None
        self.ck_sound.setText(f"Include sound ({t.name})" if has_sound else "Include sound (this sequence has none – ♪ attaches a file)")
        self.ck_sound.setEnabled(has_sound)
        self.ck_sound.setChecked(has_sound and s.value("exp_sound", "true") in (True, "true"))
        vl.addWidget(self.ck_sound, 3, 0, 1, 2)
        gl = QtWidgets.QHBoxLayout()
        gl.addWidget(QtWidgets.QLabel("Sound level"))
        self.sp_gain = QtWidgets.QSpinBox()
        self.sp_gain.setRange(0, 400)
        self.sp_gain.setSuffix(" %")
        self.sp_gain.setSingleStep(5)
        self.sp_gain.setValue(int(s.value("exp_gain", 100)))
        self.sp_gain.setToolTip("How loud the sound is in the video: 100 % = as in the sound file\n"
                                "(the playback volume of EXR View does not change the video by itself)")
        gl.addWidget(self.sp_gain)
        self.bt_heard = QtWidgets.QPushButton("as heard")
        vol = int(round(getattr(getattr(main, "audio", None), "volume", 1.0) * 100))
        self.bt_heard.setToolTip(f"Use the playback volume ({vol} %)")
        self.bt_heard.clicked.connect(lambda: self.sp_gain.setValue(vol))
        gl.addWidget(self.bt_heard)
        gl.addStretch(1)
        vl.addLayout(gl, 3, 2, 1, 3)
        self.ck_sound.toggled.connect(self.sp_gain.setEnabled)
        self.ck_sound.toggled.connect(self.bt_heard.setEnabled)
        self.sp_gain.setEnabled(self.ck_sound.isChecked())
        self.bt_heard.setEnabled(self.ck_sound.isChecked())
        self.ck_360.toggled.connect(self.cb_stereo.setEnabled)
        self.cb_stereo.setEnabled(self.ck_360.isChecked())
        # GIF / WebP: width, every n-th frame, loop, WebP quality, GIF dither
        self.anim_box = QtWidgets.QWidget()
        al = QtWidgets.QHBoxLayout(self.anim_box)
        al.setContentsMargins(0, 0, 0, 0)
        self.cb_aw = QtWidgets.QComboBox()
        for name_, v_ in vx.ANIM_WIDTHS:
            self.cb_aw.addItem(name_, v_)
        self.cb_aw.setCurrentIndex(max(0, self.cb_aw.findData(int(s.value("exp_anim_w", 800)))))
        self.cb_aw.setToolTip("Width of the animation (height follows). GIF / WebP files grow fast with size.")
        self.cb_step = QtWidgets.QComboBox()
        for name_, v_ in vx.ANIM_STEPS:
            self.cb_step.addItem(name_, v_)
        self.cb_step.setCurrentIndex(max(0, self.cb_step.findData(int(s.value("exp_anim_step", 1)))))
        self.cb_step.setToolTip("Fewer frames: a smaller file; the animation keeps its length (each frame shows longer)")
        self.ck_loop = QtWidgets.QCheckBox("Loop")
        self.ck_loop.setChecked(s.value("exp_anim_loop", "true") in (True, "true"))
        self.lbl_wq = QtWidgets.QLabel("Quality")
        self.cb_wq = QtWidgets.QComboBox()
        for name_, v_ in vx.WEBP_QUALITIES:
            self.cb_wq.addItem(name_, v_)
        self.cb_wq.setCurrentIndex(max(0, self.cb_wq.findData(int(s.value("exp_webp_q", 80)))))
        self.ck_dither = QtWidgets.QCheckBox("Dither")
        self.ck_dither.setToolTip("GIF has only 256 colours: dithering hides banding in gradients (skies, glows)\n"
                                  "but makes the file bigger and adds fine noise")
        self.ck_dither.setChecked(s.value("exp_gif_dither", "true") in (True, "true"))
        for w_ in (QtWidgets.QLabel("Width"), self.cb_aw, self.cb_step, self.ck_loop, self.lbl_wq, self.cb_wq,
                   self.ck_dither):
            al.addWidget(w_)
        al.addStretch(1)
        vl.addWidget(self.anim_box, 4, 0, 1, 5)
        for w_ in (self.cb_aw, self.cb_step, self.cb_wq):
            w_.currentIndexChanged.connect(lambda _=None: hasattr(self, "ed_dir") and self._update())
        for w_ in (self.ck_loop, self.ck_dither):
            w_.toggled.connect(lambda _=None: hasattr(self, "ed_dir") and self._update())
        self._vid_only = [self.cb_vq, self.ck_gpu, self.ck_360, self.cb_stereo, self.ck_sound, self.sp_gain,
                          self.bt_heard] + [vl.itemAtPosition(0, 0).widget()] + \
            [gl.itemAt(0).widget()]
        vl.setColumnStretch(4, 1)
        self.vid_row_label = QtWidgets.QLabel("Video")
        form.addRow(self.vid_row_label, self.vid_box)

        # colour
        cw = QtWidgets.QWidget()
        cl = QtWidgets.QVBoxLayout(cw)
        cl.setContentsMargins(0, 0, 0, 0)
        mode_name = main.cb_mode.currentText()
        if main.cb_mode.currentIndex() == 4:
            mode_name = f"OCIO {main.cb_view.currentText()}"
        exp = main.sl_exp.value() / 10.0
        self.r_seen = QtWidgets.QRadioButton(f"As seen on screen  ({mode_name}, exposure {exp:+.1f}, "
                                             f"gamma {main.sp_gamma.value():.2f}, channel {main.CHANNEL_NAME()})")
        self.r_raw = QtWidgets.QRadioButton("Raw values (no colour change; linear EXR data stays linear)")
        cl.addWidget(self.r_seen)
        cl.addWidget(self.r_raw)
        for r in (self.r_seen, self.r_raw):
            r.toggled.connect(lambda _=None: setattr(self, "as_seen_touched", True))
        form.addRow("Colour", cw)

        # burn-in: the same setting as the Burn-in button (shown over the picture while on)
        import burnin
        bw = QtWidgets.QWidget()
        bv = QtWidgets.QVBoxLayout(bw)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(2)
        bl = QtWidgets.QHBoxLayout()
        self.ck_burn = QtWidgets.QCheckBox("Write on the frames (the same as the Burn-in button)")
        self.ck_burn.setChecked(burnin.is_on(s))
        self.ck_burn.setToolTip("The same as the Burn-in button: shown over the picture while on, and burnt into\n"
                                "the exported pictures / video (only 'As seen on screen')")
        self.lbl_burn = QtWidgets.QLabel()
        self.lbl_burn.setStyleSheet("color:#aaa;")
        self.btn_burn = QtWidgets.QPushButton("Settings…")
        self.btn_burn.setAutoDefault(False)
        self.lbl_burn.setWordWrap(True)
        bl.addWidget(self.ck_burn)
        bl.addStretch(1)
        bl.addWidget(self.btn_burn)
        bv.addLayout(bl)
        bv.addWidget(self.lbl_burn)

        def burn_update(*_):
            self.ck_burn.setEnabled(self.r_seen.isChecked())
            self.ck_burn.blockSignals(True)
            self.ck_burn.setChecked(burnin.is_on(s))
            self.ck_burn.blockSignals(False)
            txt = burnin.describe(s)
            if not self.r_seen.isChecked():
                txt = "only with 'As seen on screen'"
            self.lbl_burn.setText(txt)
            self.lbl_burn.setEnabled(self.ck_burn.isChecked() and self.r_seen.isChecked())
        self._burn_update = burn_update
        self.ck_burn.toggled.connect(lambda on: (main.set_burn(on), burn_update()))
        self.btn_burn.clicked.connect(lambda: (main.show_burn_panel(self), burn_update()))
        self.r_seen.toggled.connect(burn_update)
        self.r_raw.toggled.connect(burn_update)
        burn_update()
        form.addRow("Burn-in", bw)

        # A|B compare (wipe / side by side / difference) written into the frames, as on screen
        self.ck_cmp = None
        v_ = main.viewer
        if getattr(main, "seq_b", None) is not None and main.viewer.model is None:
            names_ = {"wipe": "Wipe", "side": "Side by side (twice as wide)", "diff": "Difference",
                      "off": "Show B" if v_.show_b else "Show A"}
            self.ck_cmp = QtWidgets.QCheckBox(f"The A|B compare as shown – {names_.get(v_.cmp_mode, v_.cmp_mode)}, "
                                              f"B: {main.seq_b.label}")
            self.ck_cmp.setToolTip("Writes what the view shows: A and B with the wipe line where it is now, side by\n"
                                   "side, or the difference (with its strength), and the A / B names when they are\n"
                                   "shown (Shift+N; Compare ▸ names at the bottom). Only 'As seen on screen'.")
            self.ck_cmp.setChecked(s.value("exp_compare", "true") in (True, "true"))

            def cmp_enable(*_):
                self.ck_cmp.setEnabled(self.r_seen.isChecked())
                if hasattr(self, "ed_dir"):
                    self._update()
            self.r_seen.toggled.connect(cmp_enable)
            self.r_raw.toggled.connect(cmp_enable)
            self.ck_cmp.toggled.connect(lambda *_: hasattr(self, "ed_dir") and self._update())
            cmp_enable()
            form.addRow("Compare", self.ck_cmp)

        # drawn shapes (the Draw button) written on the frames
        n_sh = len(getattr(main, "shapes", []) or [])
        self.ck_shapes = QtWidgets.QCheckBox(f"Draw the shapes on the frames  ({n_sh} shape(s) – the Draw button)"
                                             if n_sh else "Draw the shapes on the frames  (none drawn – the Draw button)")
        self.ck_shapes.setToolTip("Rectangles, ellipses, arrows and texts from Draw, each on its own frames, written\n"
                                  "into the exported pictures / video (only 'As seen on screen'). Line and text sizes\n"
                                  "grow with the picture: as on a 1920 px wide screen.")
        self.ck_shapes.setChecked(n_sh > 0 and s.value("exp_shapes", "true") in (True, "true"))

        def shapes_enable(*_):
            self.ck_shapes.setEnabled(n_sh > 0 and self.r_seen.isChecked())
        self.r_seen.toggled.connect(shapes_enable)
        self.r_raw.toggled.connect(shapes_enable)
        shapes_enable()
        form.addRow("Shapes", self.ck_shapes)

        # normal map: green flipped in the view -> written so, and _GL / _DX swapped in the names
        self.ck_swap = None
        if main.viewer.flip_g:
            nw = QtWidgets.QWidget()
            nl = QtWidgets.QHBoxLayout(nw)
            nl.setContentsMargins(0, 0, 0, 0)
            lb = QtWidgets.QLabel("Green flipped (as on screen) – OpenGL ↔ DirectX")
            lb.setStyleSheet("color:#6ec8ff;")
            self.ck_swap = QtWidgets.QCheckBox("Swap _GL / _DX in the names")
            self.ck_swap.setToolTip("Rock_Normal_GL.png → Rock_Normal_DX.png (and back); names without GL / DX stay")
            self.ck_swap.setChecked(s.value("exp_swap_gldx", "true") in (True, "true"))
            self.ck_swap.toggled.connect(lambda _=None: hasattr(self, "ed_dir") and self._update())
            nl.addWidget(lb)
            nl.addWidget(self.ck_swap)
            nl.addStretch(1)
            form.addRow("Normal map", nw)

        # alpha, size, eye
        self.ck_alpha = QtWidgets.QCheckBox("Include alpha (straight / un-premultiplied when 'as seen')")
        self.ck_alpha.setChecked(s.value("exp_alpha", "true") in (True, "true"))
        form.addRow("Alpha", self.ck_alpha)
        self.cb_layers = None
        if len(main.layers) > 1 and main.cache.layer is not None:
            self.cb_layers = QtWidgets.QComboBox()
            self.cb_layers.addItems([f"Current layer ({main.cache.layer.name})",
                                     f"All {len(main.layers)} layers – one file per layer"])
            self.cb_layers.currentIndexChanged.connect(self._update)
            form.addRow("Layer (AOV)", self.cb_layers)
        self.cb_size = QtWidgets.QComboBox()
        self.cb_size.addItems(["Full resolution", "1/2", "1/4", "1/8"])
        szr = QtWidgets.QHBoxLayout()
        szr.addWidget(self.cb_size, 1)
        szr.addWidget(QtWidgets.QLabel("  Add to name"))
        self.cb_tag = QtWidgets.QComboBox()
        for n, v in TAG_CHOICES:
            self.cb_tag.addItem(n, v)
        self.cb_tag.setToolTip("Mark the size in the file names, e.g. shot_half.0001.png or shot_1024x1024.0001.png")
        k = self.cb_tag.findData(s.value("exp_tag", "none"))
        self.cb_tag.setCurrentIndex(max(0, k))
        szr.addWidget(self.cb_tag)
        self.lbl_tag = szr.itemAt(1).widget()
        form.addRow("Size", szr)
        self.ck_eye = QtWidgets.QCheckBox(f"Only the current stereo eye ({main.cb_eye.currentText()})")
        self.ck_eye.setVisible(main.cb_eye.currentIndex() != 0)
        self.ck_eye.setChecked(main.cb_eye.currentIndex() != 0)
        if main.cb_eye.currentIndex() != 0:
            form.addRow("Stereo", self.ck_eye)
        cwh = main.viewer.crop_pixels() if getattr(main.viewer, "crop", None) else None
        self.ck_crop = QtWidgets.QCheckBox(f"Only the view crop ({cwh[0]} × {cwh[1]} px)" if cwh else "")
        self.ck_crop.setVisible(bool(cwh))
        self.ck_crop.setChecked(bool(cwh) and not getattr(main.viewer, "crop_hidden", False))
        self.ck_crop.setToolTip("Write only the part inside the crop drawn on the view (Crop button)")
        if cwh:
            form.addRow("Crop", self.ck_crop)

        # output folder
        of = QtWidgets.QHBoxLayout()
        src_dir = os.path.dirname(seq.paths[0])
        self.ed_dir = QtWidgets.QLineEdit(os.path.join(src_dir, "exported"))
        b = QtWidgets.QPushButton("Browse…")
        b.clicked.connect(self._browse)
        of.addWidget(self.ed_dir, 1)
        of.addWidget(b)
        self.lbl_saveto = QtWidgets.QLabel("Save to")
        form.addRow(self.lbl_saveto, of)
        vf = QtWidgets.QHBoxLayout()
        base = os.path.splitext(seq.label)[0].replace("#", "").rstrip("._- ") or "video"
        if seq.video is not None:
            base = os.path.splitext(seq.label)[0] + "_export"
        self.ed_file = QtWidgets.QLineEdit(os.path.join(src_dir, base + ".mp4"))
        bf = QtWidgets.QPushButton("Browse…")
        bf.clicked.connect(self._browse_file)
        vf.addWidget(self.ed_file, 1)
        vf.addWidget(bf)
        self.lbl_savefile = QtWidgets.QLabel("Save as")
        self.file_row = QtWidgets.QWidget()
        self.file_row.setLayout(vf)
        form.addRow(self.lbl_savefile, self.file_row)
        self.dir_row = of
        lay.addStretch(1)
        self.lbl_sum = summary_label()
        lay.addWidget(self.lbl_sum)
        self._hdr = {}
        self.lbl_info = QtWidgets.QLabel("")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setStyleSheet("color:#e6aa3c;")
        lay.addWidget(self.lbl_info)

        bb = QtWidgets.QDialogButtonBox()
        self.btn_ok = bb.addButton("Export", QtWidgets.QDialogButtonBox.AcceptRole)
        bb.addButton(QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        for w in (self.r_cur, self.r_all, self.r_rng):
            w.toggled.connect(self._update)
        for w in (self.sp_from, self.sp_to):
            w.valueChanged.connect(self._update)
        self.ed_dir.textChanged.connect(self._update)
        self.ed_file.textChanged.connect(self._update)
        for w in (self.cb_bits, self.cb_exrt, self.cb_comp, self.cb_size, self.cb_tag, self.cb_vq, self.cb_stereo):
            w.currentIndexChanged.connect(self._update)
        for w in (self.sp_q, self.sp_fps, self.sp_gain):
            w.valueChanged.connect(self._update)
        for w in (self.r_seen, self.ck_alpha, self.ck_eye, self.ck_crop, self.ck_gpu, self.ck_360, self.ck_sound):
            w.toggled.connect(self._update)
        self.cb_fmt.currentIndexChanged.connect(self._fmt_changed)
        self._fmt_changed()
        self.as_seen_touched = False
        # find out in the background whether the NVIDIA encoders work, for the summary
        if vx.ffmpeg_exe():
            threading.Thread(target=lambda: [vx.encoder_works(e) for e in ("h264_nvenc", "hevc_nvenc")],
                             daemon=True).start()
            QtCore.QTimer.singleShot(2500, self._update)
            QtCore.QTimer.singleShot(8000, self._update)

    # ------------------------------------------------------------ summary
    def _source(self, i):
        """(width, height, channel names as read) of frame i, from the file header."""
        seq = self.main.seq
        if seq.video is not None:
            return seq.video.width, seq.video.height, ["R", "G", "B"], False
        path = seq.paths[i]
        if path not in self._hdr:
            try:
                info = core.file_info(path)
            except Exception:
                info = {"error": "?"}
            self._hdr[path] = info
        info = self._hdr[path]
        if "error" in info:
            return None
        names = list(info.get("channels", []))
        layer = self.main.cache.layer
        pad = False
        if layer is not None:
            if all(c in names for c in layer.channels):
                names, pad = list(layer.channels), layer.pad
            else:
                names = list(layer.channels)
                pad = layer.pad
        else:
            cb, ce = core._pick_channels(names)
            names = names[cb:ce]
        return info["width"], info["height"], names, pad

    def _out_size(self, w, h):
        s = [1, 2, 4, 8][self.cb_size.currentIndex()]
        if s > 1:
            w, h = w // s, h // s
        m = self.main
        if self.ck_eye.isVisible() and self.ck_eye.isChecked():
            u0, v0, u1, v1 = m.viewer.eye
            w = int(round(u1 * w)) - int(round(u0 * w))
            h = int(round(v1 * h)) - int(round(v0 * h))
        return w, h, s

    def _summary(self, idx, targets=None):
        m = self.main
        name = self.cb_fmt.currentText()
        rows = []
        src = self._source(idx[0]) if idx else None
        size_txt = "–"
        if src:
            sw, sh, names, pad = src
            w, h, s = self._out_size(sw, sh)
            size_txt = f"{w} × {h} px"
            if s > 1:
                size_txt += f"  (1/{s} of {sw} × {sh})"
            elif (w, h) != (sw, sh):
                size_txt += f"  (one eye of {sw} × {sh})"
            if m.seq.is_folder and len(idx) > 1:
                size_txt += "  – size of the first file; each file keeps its own proportions"
        as_seen = self.r_seen.isChecked()
        if as_seen:
            mode_name = m.cb_mode.currentText()
            if m.cb_mode.currentIndex() == 4:
                mode_name = f"OCIO {m.cb_in.currentText()} → {m.cb_disp.currentText()} / {m.cb_view.currentText()}"
            colour = (f"As seen: {mode_name}, exposure {m.sl_exp.value() / 10.0:+.1f}, "
                      f"gamma {m.sp_gamma.value():.2f}, channel {m.CHANNEL_NAME()}")
            if m.grade.active() and m.packing is None:
                colour += ", Look on"
        else:
            colour = "Raw values – no view transform, exposure or grade"
        if vx.is_video_format(name):
            vf = next(v for v in vx.VIDEO_FORMATS if v[0] == name)
            out = self.ed_file.text().strip()
            rows.append(("File", os.path.basename(out) or "–"))
            rows.append(("Folder", os.path.dirname(out) or "–"))
            if vx.is_anim(vf[2]):
                step = self.cb_step.currentData()
                n = len(idx[::step])
                fps = self.sp_fps.value()
                tw = self.cb_aw.currentData()
                if vf[2] == "gif":
                    rows.append(("Format", "Animated GIF · 256 colours, one palette for all frames"
                                 + (" · dithered" if self.ck_dither.isChecked() else "")))
                else:
                    q = self.cb_wq.currentData()
                    rows.append(("Format", "Animated WebP · " + ("lossless" if q > 100 else f"quality {q}")))
                if src:
                    ow, oh = (w, h) if (not tw or w <= tw) else (tw, max(1, round(h * tw / w)))
                    rows.append(("Size", f"{ow} × {oh} px" + ("" if (ow, oh) == (w, h) else f"  (from {w} × {h})")))
                eff = fps / step if fps else 0
                rows.append(("Length", f"{n} frames at {eff:g} fps = {n / eff:.2f} s" if eff else f"{n} frames"))
                rows.append(("Plays", "in a loop" if self.ck_loop.isChecked() else "once"))
                rows.append(("Colour", colour))
                if n > 600:
                    rows.append(("⚠", f"{n} frames – a big file; try every 2nd frame or a smaller width"))
                return rows
            if vf[2] == "prores":
                rows.append(("Format", "MOV · Apple ProRes 422 HQ · 10-bit 4:2:2 · Rec.709"))
            else:
                codec = "H.264 (AVC)" if vf[2] == "h264" else "H.265 (HEVC)"
                rows.append(("Format", f"MP4 · {codec} · 8-bit 4:2:0 · Rec.709"))
            if src:
                ew, eh = w + (w & 1), h + (h & 1)
                vs = f"{ew} × {eh} px"
                if (ew, eh) != (w, h):
                    vs += f"  (padded to even from {w} × {h})"
                elif s > 1:
                    vs += f"  (1/{s} of {sw} × {sh})"
                rows.append(("Size", vs))
                width = ew
            else:
                width = 0
            # encoder: only from what is already known – never wait for a test encode here
            if vf[2] == "prores":
                enc = "ProRes (CPU)"
            else:
                nv = "h264_nvenc" if vf[2] == "h264" else "hevc_nvenc"
                lim = 4096 if vf[2] == "h264" else 8192
                cpu = "x264 (CPU)" if vf[2] == "h264" else "x265 (CPU)"
                if not self.ck_gpu.isChecked():
                    enc = cpu
                elif width > lim:
                    enc = f"{cpu} – wider than {lim} px for NVENC"
                elif nv in vx._ENCODERS:
                    enc = "NVIDIA NVENC (GPU)" if vx._ENCODERS[nv] else f"{cpu} – NVENC not available"
                else:
                    enc = "NVIDIA NVENC (GPU) if available, else CPU – checking…"
            rows.append(("Encoder", enc))
            n = len(idx)
            fps = self.sp_fps.value()
            rows.append(("Length", f"{n} frames at {fps:g} fps = {n / fps:.2f} s" if fps else f"{n} frames"))
            if vf[2] == "prores":
                rows.append(("Quality", "ProRes 422 HQ (fixed, about 700 Mbit/s at 4K 30 fps)"))
            else:
                rows.append(("Quality", f"{self.cb_vq.currentText()} (CRF / CQ {self.cb_vq.currentData()})"))
            rows.append(("Colour", colour))
            rows.append(("Alpha", "none (video has no alpha; transparent parts end up over black)"))
            if self.ck_360.isChecked():
                rows.append(("360°", f"equirectangular metadata, {self.cb_stereo.currentText().lower()}"))
            t = getattr(m, "track", None)
            if self.ck_sound.isChecked() and self.ck_sound.isEnabled() and t is not None:
                a = "PCM 16-bit" if vf[2] == "prores" else "AAC 256 kbit/s"
                lvl = self.sp_gain.value()
                rows.append(("Sound", f"{t.name} → {a}, stereo 48 kHz, cut to the exported frames"
                             + ("" if lvl == 100 else f", level {lvl} %")))
            else:
                rows.append(("Sound", "none"))
            return rows

        f = next(x for x in FORMATS if x[0] == name)
        fmt_alpha = f[2]
        if targets:
            first = os.path.basename(targets[0])
            rows.append(("File" if len(targets) == 1 else "Files",
                         first if len(targets) == 1 else
                         f"{len(targets)} files: {first} … {os.path.basename(targets[-1])}"))
        rows.append(("Folder", self.ed_dir.text().strip() or "–"))
        # channels
        chan_txt = "–"
        if src:
            if name == "OpenEXR" and not as_seen:
                n = [c.split(".")[-1] for c in names]
                if len(n) == 4 and not self.ck_alpha.isChecked():
                    n = n[:3]
                chan_txt = ", ".join(n) + "  (as stored"
                chan_txt += "; alpha premultiplied, like the render)" if "A" in [c.upper() for c in n] else ")"
            else:
                c = len(names) + (1 if pad else 0)
                has_a = c == 2 or c >= 4
                keep = self.ck_alpha.isChecked() and fmt_alpha and has_a and not (as_seen and m.viewer.chan == 4)
                if keep:
                    chan_txt = "RGBA – straight (un-premultiplied) alpha" if as_seen else "RGBA – alpha as stored"
                else:
                    why = ""
                    if has_a and not fmt_alpha:
                        why = f" – {name} cannot store alpha"
                    elif has_a and not self.ck_alpha.isChecked():
                        why = " – alpha not included"
                    elif has_a and as_seen and m.viewer.chan == 4:
                        why = " – the alpha view is written as grey RGB"
                    elif not has_a:
                        why = " – the source has no alpha"
                    chan_txt = "RGB" + why
                if c == 1 or (as_seen and m.viewer.chan in (1, 2, 3, 4, 5)):
                    chan_txt += "  (grey: same value in R, G, B)"
        # bit depth and compression
        if name in ("PNG", "TIFF"):
            depth = f"{self.cb_bits.currentText()} integer per channel"
        elif name == "OpenEXR":
            depth = "16-bit half float per channel" if self.cb_exrt.currentIndex() == 0 else "32-bit float per channel"
        elif name == "DPX":
            depth = "10-bit integer per channel"
        else:
            depth = "8-bit integer per channel"
        fmt_line = f"{name} · {depth}"
        rows.append(("Format", fmt_line))
        rows.append(("Channels", chan_txt))
        rows.append(("Size", size_txt))
        if name == "PNG":
            rows.append(("Compression", "lossless (zip)"))
        elif name == "JPEG":
            rows.append(("Compression", f"lossy, quality {self.sp_q.value()}"))
        elif name in ("TIFF", "OpenEXR"):
            rows.append(("Compression", self.cb_comp.currentText() + ("" if name == "TIFF" or
                         self.cb_comp.currentText() not in ("dwaa",) else " (lossy)")))
        rows.append(("Colour", colour + ("" if as_seen else
                     ("; linear data stays linear" if name == "OpenEXR" else "; tagged as Linear"))))
        if self.cb_layers is not None:
            rows.append(("Layer", self.cb_layers.currentText()))
        return rows

    def _browse_file(self):
        name = self.cb_fmt.currentText()
        ext = next((f[1] for f in vx.VIDEO_FORMATS if f[0] == name), ".mp4")
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save video", self.ed_file.text(), f"Video (*{ext})")
        if p:
            if not p.lower().endswith(ext):
                p = os.path.splitext(p)[0] + ext
            self.ed_file.setText(p)

    def is_video(self):
        return vx.is_video_format(self.cb_fmt.currentText())

    def _browse(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Export to folder", self.ed_dir.text())
        if d:
            self.ed_dir.setText(d)

    def _fmt_changed(self):
        name = self.cb_fmt.currentText()
        video = vx.is_video_format(name)
        self.opt_box.setVisible(not video)
        self.opt_label.setVisible(not video)
        self.vid_box.setVisible(video)
        self.vid_row_label.setVisible(video)
        self.cb_tag.setVisible(not video)
        self.lbl_tag.setVisible(not video)
        for w in (self.lbl_saveto, self.ed_dir):
            w.setVisible(not video)
        for i in range(self.dir_row.count()):
            it = self.dir_row.itemAt(i).widget()
            if it:
                it.setVisible(not video)
        self.lbl_savefile.setVisible(video)
        self.file_row.setVisible(video)
        if video:
            fam = next(v[2] for v in vx.VIDEO_FORMATS if v[0] == name)
            anim = vx.is_anim(fam)
            for w_ in self._vid_only:
                if w_ is not None:
                    w_.setVisible(not anim)
            self.anim_box.setVisible(anim)
            self.lbl_wq.setVisible(fam == "webp")
            self.cb_wq.setVisible(fam == "webp")
            self.ck_dither.setVisible(fam == "gif")
            self.vid_row_label.setText("Animation" if anim else "Video")
            ext = next(v[1] for v in vx.VIDEO_FORMATS if v[0] == name)
            self.ed_file.setText(os.path.splitext(self.ed_file.text())[0] + ext)
            self.ck_alpha.setEnabled(False)
            if not self.as_seen_touched:
                self.r_seen.setChecked(True)
                self.as_seen_touched = False
            if self.r_cur.isChecked() and len(self.main.seq) > 1:
                self.r_all.setChecked(True)
            self._update()
            QtCore.QTimer.singleShot(0, self._fit_height)
            return
        f = next(x for x in FORMATS if x[0] == name)
        is_jpg, is_exr, is_tif = name == "JPEG", name == "OpenEXR", name == "TIFF"
        self.lbl_q.setVisible(is_jpg)
        self.sp_q.setVisible(is_jpg)
        self.lbl_bits.setVisible(name in ("PNG", "TIFF"))
        self.cb_bits.setVisible(name in ("PNG", "TIFF"))
        self.lbl_exr.setVisible(is_exr)
        self.cb_exrt.setVisible(is_exr)
        self.lbl_comp.setVisible(is_exr or is_tif)
        self.cb_comp.setVisible(is_exr or is_tif)
        self.cb_comp.clear()
        if is_exr:
            self.cb_comp.addItems(["zip", "piz", "dwaa", "zips", "rle", "none"])
        elif is_tif:
            self.cb_comp.addItems(["lzw", "zip", "none"])
        self.ck_alpha.setEnabled(f[2])
        if not self.as_seen_touched:
            (self.r_seen if f[3] else self.r_raw).setChecked(True)
            self.as_seen_touched = False
        self._update()
        QtCore.QTimer.singleShot(0, self._fit_height)

    def _fit_height(self):
        self.layout().activate()
        self.resize(self.width(), self.sizeHint().height())

    def selected_indices(self):
        seq = self.main.seq
        if self.r_cur.isChecked():
            return [self.main.cur]
        if self.r_all.isChecked():
            return list(range(len(seq)))
        lo, hi = sorted((self.sp_from.value(), self.sp_to.value()))
        return [i for i, n in enumerate(seq.frames) if lo <= n <= hi]

    def _update(self):
        name = self.cb_fmt.currentText()
        idx = self.selected_indices()
        if vx.is_video_format(name):
            out = self.ed_file.text().strip()
            srcs = {os.path.normcase(os.path.abspath(p)) for p in self.main.seq.paths}
            n = len(idx)
            fps = self.sp_fps.value()
            self.lbl_sum.setText(summary_html(self._summary(idx)))
            msg = ""
            if not vx.ffmpeg_exe():
                msg += "\n⚠ ffmpeg was not found – run install.bat again (it installs imageio-ffmpeg)."
            if out and os.path.normcase(os.path.abspath(out)) in srcs:
                msg += "\n⚠ This would overwrite the source video. Choose another name."
                self.btn_ok.setEnabled(False)
            else:
                if out and os.path.exists(out):
                    msg += "\n⚠ The file already exists and will be replaced."
                self.btn_ok.setEnabled(n > 0 and bool(out) and bool(vx.ffmpeg_exe()))
            self.lbl_info.setText(msg.strip())
            self.lbl_info.setVisible(bool(msg.strip()))
            return
        ext = next(x[1] for x in FORMATS if x[0] == name)
        paths = [self.main.seq.paths[i] for i in idx]
        out_dir = self.ed_dir.text().strip()
        o = ExportOptions()
        o.out_dir, o.ext = out_dir, ext
        o.seq, o.indices = self.main.seq, idx
        o.paths = paths
        o.layer = self.main.cache.layer
        if self.cb_layers is not None and self.cb_layers.currentIndex() == 1:
            o.layers = list(self.main.layers)
        o.scale = [1, 2, 4, 8][self.cb_size.currentIndex()]
        o.size_tag = self.cb_tag.currentData()
        if self.ck_eye.isVisible() and self.ck_eye.isChecked():
            o.eye = self.main.viewer.eye
        if self.ck_crop.isVisible() and self.ck_crop.isChecked():
            o.eye = crop_eye(self.main)
        ck_swap = getattr(self, "ck_swap", None)
        o.swap_gldx = bool(self.main.viewer.flip_g and ck_swap is not None and ck_swap.isChecked())
        targets = [t for _, t, _ in jobs_for(o)]
        srcs = {os.path.normcase(os.path.abspath(p)) for p in self.main.seq.paths}
        clash = [t for t in targets if os.path.normcase(os.path.abspath(t)) in srcs]
        exist = sum(1 for t in targets if os.path.exists(t))
        self.lbl_sum.setText(summary_html(self._summary(idx, targets)))
        msg = ""
        if clash:
            msg = "⚠ This would overwrite the source images. Choose another folder or format."
        elif exist:
            msg = f"⚠ {exist} file(s) already exist in that folder and will be replaced."
        self.lbl_info.setText(msg)
        self.lbl_info.setVisible(bool(msg))
        self.btn_ok.setEnabled(bool(paths) and bool(out_dir) and not clash)

    def options(self):
        m = self.main
        o = ExportOptions()
        o.seq = m.seq
        o.indices = self.selected_indices()
        o.paths = [m.seq.paths[i] for i in o.indices]
        o.hold = None
        if self.ck_step is not None:
            self.main.settings.setValue("exp_step", self.ck_step.isChecked())
            if self.ck_step.isChecked() and o.indices:
                i0 = o.indices[0]
                o.hold = {i: m.held_index(i, i0) for i in o.indices}     # frame written -> frame shown
                if m.cb_step.currentData():
                    o.step = m.cb_step.currentText()                     # for the burn-in
        o.out_dir = self.ed_dir.text().strip()
        o.fmt = self.cb_fmt.currentText()
        o.flip_g = bool(m.viewer.flip_g)
        ck_swap = getattr(self, "ck_swap", None)
        o.swap_gldx = bool(o.flip_g and ck_swap is not None and ck_swap.isChecked())
        if ck_swap is not None:
            m.settings.setValue("exp_swap_gldx", ck_swap.isChecked())
        if vx.is_video_format(o.fmt):
            vf = next(v for v in vx.VIDEO_FORMATS if v[0] == o.fmt)
            o.ext, o.vfamily = vf[1], vf[2]
            o.video_path = self.ed_file.text().strip()
            o.quality = self.cb_vq.currentData()
            o.use_gpu = self.ck_gpu.isChecked()
            o.fps = self.sp_fps.value()
            o.spherical = self.ck_360.isChecked()
            o.stereo = self.cb_stereo.currentData()
            o.alpha = False
            if vx.is_anim(o.vfamily):
                o.spherical = False
                o.anim_width = self.cb_aw.currentData()
                o.anim_step = self.cb_step.currentData()
                o.anim_loop = self.ck_loop.isChecked()
                o.webp_q = self.cb_wq.currentData()
                o.gif_dither = self.ck_dither.isChecked()
                for k_, v_ in (("exp_anim_w", o.anim_width), ("exp_anim_step", o.anim_step),
                               ("exp_anim_loop", o.anim_loop), ("exp_webp_q", o.webp_q),
                               ("exp_gif_dither", o.gif_dither)):
                    m.settings.setValue(k_, v_)
            t = getattr(m, "track", None)
            if self.ck_sound.isChecked() and t is not None and t.pcm is not None and o.indices:
                # the sound time of the first exported frame, at the export frame rate
                o.sound = (t.path, (m.seq.frames[o.indices[0]] - t.frame0) / o.fps)
            o.sound_gain = self.sp_gain.value() / 100.0
            m.settings.setValue("exp_sound", self.ck_sound.isChecked())
            m.settings.setValue("exp_gain", self.sp_gain.value())
            m.settings.setValue("exp_vq", self.cb_vq.currentIndex())
            m.settings.setValue("exp_gpu", o.use_gpu)
        else:
            o.ext = next(x[1] for x in FORMATS if x[0] == o.fmt)
        o.bits = 16 if self.cb_bits.currentText().startswith("16") else 8
        o.exr_type = "half" if self.cb_exrt.currentIndex() == 0 else "float"
        if o.fmt == "OpenEXR":
            o.exr_comp = self.cb_comp.currentText()
        if o.fmt == "TIFF":
            o.tif_comp = self.cb_comp.currentText()
        o.jpg_quality = self.sp_q.value()
        o.as_seen = self.r_seen.isChecked()
        o.grade = m.grade.copy() if (o.as_seen and m.grade.active() and m.packing is None) else None
        o.alpha = self.ck_alpha.isChecked() and not vx.is_video_format(o.fmt)
        o.scale = [1, 2, 4, 8][self.cb_size.currentIndex()]
        o.size_tag = self.cb_tag.currentData()
        s0 = m.settings
        s0.setValue("exp_tag", o.size_tag)
        o.eye = m.viewer.eye if (self.ck_eye.isVisible() and self.ck_eye.isChecked()) else (0.0, 0.0, 1.0, 1.0)
        if self.ck_crop.isVisible() and self.ck_crop.isChecked():
            o.eye = crop_eye(m)
        o.layer = m.cache.layer
        if self.cb_layers is not None and self.cb_layers.currentIndex() == 1:
            o.layers = list(m.layers)
        o.mode = m.cb_mode.currentIndex()
        o.gain = m.viewer.gain
        o.gamma = m.viewer.gamma
        o.chan = m.viewer.chan
        if o.mode == 4 and m.ocio.available:
            o.ocio = (m.ocio, m.cb_in.currentText(), m.cb_disp.currentText(), m.cb_view.currentText())
        s = m.settings
        s.setValue("exp_fmt", o.fmt)
        s.setValue("exp_q", o.jpg_quality)
        s.setValue("exp_bits", self.cb_bits.currentText())
        s.setValue("exp_alpha", o.alpha)
        ck_sh = getattr(self, "ck_shapes", None)
        if ck_sh is not None and ck_sh.isEnabled():
            s.setValue("exp_shapes", ck_sh.isChecked())
            if ck_sh.isChecked() and o.as_seen:
                import copy
                o.shapes = copy.deepcopy(m.shapes)
        ck_c = getattr(self, "ck_cmp", None)
        if ck_c is not None:
            s.setValue("exp_compare", ck_c.isChecked())
            if ck_c.isChecked() and o.as_seen and m.seq_b is not None:
                o.compare = compare_options(m, o.indices)
        import burnin
        if burnin.is_on(s) and o.as_seen:
            o.burn = burnin.load(s)
            if o.compare:
                o.compare["avoid"] = str(o.burn.get("pos", "bl"))[:1]
            if not vx.is_video_format(o.fmt):
                o.fps = float(m.sp_fps.value())               # timecode at the playback rate
        return o


def compare_options(main, indices):
    """The A|B compare as the view shows it, for compare_export."""
    v = main.viewer
    fb = getattr(main, "freeze_b", None)
    bmap = {i: (fb[0] if fb is not None else main.b_idx(i)) for i in indices}
    mode_b = getattr(v, "mode_b", None)
    if mode_b == 4:
        mode_b = None                           # B's own OCIO space: written like A
    la = "A  " + v.label_a if v.label_a else "A"
    lb = "B  " + v.label_b if v.label_b else "B"
    if getattr(v, "b_colour_tag", ""):
        lb += "  · " + v.b_colour_tag
    return {"seq": main.seq_b, "bmap": bmap, "mode": v.cmp_mode, "show_b": bool(v.show_b),
            "wx": float(v.wipe), "wy": float(v.wipe_y), "ang": float(v.wipe_ang), "swap": bool(v.side_swap),
            "gain": float(v.diff_gain), "names": bool(v.show_labels), "bottom": bool(getattr(v, "labels_bottom", False)),
            "la": la, "lb": lb, "mode_b": mode_b,
            "grade_b": bool(getattr(main.grade, "apply_b", False))}


def run_export(main):
    """Show the dialog and run the export with a progress window."""
    if not main.seq:
        QtWidgets.QMessageBox.information(main, "Export", "Open an image or a sequence first.")
        return
    dlg = ExportDialog(main)
    if dlg.exec() != QtWidgets.QDialog.Accepted:
        return
    opts = dlg.options()
    if opts.mode == 4 and opts.as_seen and opts.ocio is None:
        opts.mode = 1
    # big frames use a lot of RAM per thread
    try:
        if opts.seq.video is not None:
            pixels = opts.seq.video.width * opts.seq.video.height / (opts.scale ** 2)
        else:
            spec = oiio.ImageInput.open(opts.paths[0]).spec()
            pixels = spec.width * spec.height / (opts.scale ** 2)
    except Exception:
        pixels = 8e6
    workers = max(1, min(main.cache.n_workers, 2 if pixels > 30e6 else 4 if pixels > 9e6 else 8))
    if vx.is_video_format(opts.fmt):
        _run_video_export(main, opts, workers)
        return
    job = ExportJob(opts, workers)
    n_jobs = len(jobs_for(opts))
    prog = QtWidgets.QProgressDialog(f"Exporting {n_jobs} file(s)…", "Cancel", 0, n_jobs, main)
    prog.setWindowTitle("Export")
    prog.setWindowModality(QtCore.Qt.WindowModal)
    prog.setMinimumDuration(0)
    prog.setValue(0)
    t0 = time.time()

    def on_progress(done, total):
        prog.setValue(done)
        prog.setLabelText(f"Exporting {done} / {total}…")

    def on_finished(written, errors, cancelled):
        prog.close()
        dt = time.time() - t0
        box = QtWidgets.QMessageBox(main)
        box.setWindowTitle("Export")
        if cancelled:
            text = f"Export cancelled. {written} file(s) were written."
        else:
            text = f"Exported {written} file(s) in {dt:.1f} s to:\n{opts.out_dir}"
        if errors:
            text += f"\n\n{len(errors)} error(s):\n" + "\n".join(errors[:8])
            box.setIcon(QtWidgets.QMessageBox.Warning)
        box.setText(text)
        open_btn = box.addButton("Open folder", QtWidgets.QMessageBox.ActionRole)
        box.addButton(QtWidgets.QMessageBox.Ok)
        box.exec()
        if box.clickedButton() is open_btn:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(opts.out_dir))
        main._export_job = None

    job.progress.connect(on_progress)
    job.finished.connect(on_finished)
    prog.canceled.connect(lambda: setattr(job, "cancel", True))
    main._export_job = job
    job.start()


class _VideoBridge(QtCore.QObject):
    progress = QtCore.Signal(int, int)
    finished = QtCore.Signal(bool, str, bool)


def _run_video_export(main, opts, workers):
    bridge = _VideoBridge()
    proc = _Processor(opts)
    hold = getattr(opts, "hold", None)
    if hold:                                           # stepped playback baked: held frames repeat
        opts.indices = [hold.get(i, i) for i in opts.indices]
    job = vx.VideoJob(opts, proc, workers, bridge.progress.emit, bridge.finished.emit)
    total = len(opts.indices)
    prog = QtWidgets.QProgressDialog(f"Writing {os.path.basename(opts.video_path)}…", "Cancel", 0, total, main)
    prog.setWindowTitle("Export video")
    prog.setWindowModality(QtCore.Qt.WindowModal)
    prog.setMinimumDuration(0)
    prog.setValue(0)
    t0 = time.time()

    def on_progress(done, tot):
        if prog.maximum() != tot:
            prog.setMaximum(tot)
        prog.setValue(done)
        el = time.time() - t0
        fps = done / el if el > 0 else 0
        prog.setLabelText(f"Writing {os.path.basename(opts.video_path)}:  {done} / {tot}  ({fps:.1f} frames/s)")

    def on_finished(ok, message, cancelled):
        prog.close()
        box = QtWidgets.QMessageBox(main)
        box.setWindowTitle("Export video")
        box.setIcon(QtWidgets.QMessageBox.Information if ok or cancelled else QtWidgets.QMessageBox.Warning)
        box.setText(message + (f"\nTime: {time.time() - t0:.1f} s" if ok else ""))
        open_btn = box.addButton("Open folder", QtWidgets.QMessageBox.ActionRole) if ok else None
        box.addButton(QtWidgets.QMessageBox.Ok)
        box.exec()
        if open_btn is not None and box.clickedButton() is open_btn:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(os.path.dirname(opts.video_path)))
        main._export_job = None

    bridge.progress.connect(on_progress)
    bridge.finished.connect(on_finished)
    prog.canceled.connect(lambda: setattr(job, "cancel", True))
    main._export_job = (job, bridge)
    job.start()


# ============================================================= 3D "Save view", Print, PDF
def _qimage_from_float(arr):
    """float RGB(A) 0..1 -> QImage (owns its data)."""
    a8 = np.clip(arr * 255 + 0.5, 0, 255).astype(np.uint8)
    h, w, n = a8.shape
    fmt = QtGui.QImage.Format_RGBA8888 if n == 4 else QtGui.QImage.Format_RGB888
    a8 = np.ascontiguousarray(a8)
    return QtGui.QImage(a8.data, w, h, w * n, fmt).copy()


def crop_eye(main):
    """The view crop as an 'eye' rectangle (fractions of the whole picture) – the crop is drawn on the picture
    as shown (inside the stereo eye), and its sides are put on whole pixels with an even width and height
    (videos need that)."""
    v = main.viewer
    e0, e1, e2, e3 = v.eye
    c = v.crop
    fw = getattr(v.frame, "full_width", 0) or 0
    fh = getattr(v.frame, "full_height", 0) or 0
    u0, v0 = e0 + c[0] * (e2 - e0), e1 + c[1] * (e3 - e1)
    u1, v1 = e0 + c[2] * (e2 - e0), e1 + c[3] * (e3 - e1)
    if fw and fh:
        x0, y0 = int(round(u0 * fw)), int(round(v0 * fh))
        w = max(2, int(round((u1 - u0) * fw)) // 2 * 2)
        h = max(2, int(round((v1 - v0) * fh)) // 2 * 2)
        x0, y0 = min(x0, fw - w), min(y0, fh - h)
        return (x0 / fw, y0 / fh, (x0 + w) / fw, (y0 + h) / fh)
    return (u0, v0, u1, v1)


def crop_qimage(img, crop):
    """A QImage cut to the crop fractions (x0, y0, x1, y1)."""
    if not crop or img is None:
        return img
    W, H = img.width(), img.height()
    x0, y0 = int(round(crop[0] * W)), int(round(crop[1] * H))
    w, h = max(1, int(round((crop[2] - crop[0]) * W))), max(1, int(round((crop[3] - crop[1]) * H)))
    return img.copy(x0, y0, min(w, W - x0), min(h, H - y0))


def current_frame_as_seen(main, max_size=None):
    """The current frame as it looks on screen (view transform, exposure, gamma, channel, eye),
    at full resolution (or downscaled to max_size on the long edge)."""
    o = ExportOptions()
    o.as_seen, o.alpha, o.fmt = True, False, "PNG"
    o.layer = main.cache.layer
    o.mode = main.cb_mode.currentIndex()
    o.gain, o.gamma, o.chan = main.viewer.gain, main.viewer.gamma, main.viewer.chan
    o.eye = main.viewer.eye
    o.grade = main.grade.copy() if (main.grade.active() and main.packing is None) else None
    if o.mode == 4:
        if main.ocio.available:
            o.ocio = (main.ocio, main.cb_in.currentText(), main.cb_disp.currentText(), main.cb_view.currentText())
        else:
            o.mode = 1
    src = main.seq.paths[main.cur]
    o.seq = main.seq
    if max_size:
        try:
            if main.seq.video is not None:
                sw, sh = main.seq.video.width, main.seq.video.height
            else:
                spec = oiio.ImageInput.open(src).spec()
                sw, sh = spec.width, spec.height
            long_edge = max(sw * (o.eye[2] - o.eye[0]), sh * (o.eye[3] - o.eye[1]))
            while long_edge / o.scale > max_size * 1.5 and o.scale < 4:
                o.scale *= 2
        except Exception:
            pass
    proc = _Processor(o)
    captured = {}
    proc._write = lambda dst, arr, names=None: captured.setdefault("img", arr)
    proc.run(main.cur, "")
    return _qimage_from_float(captured["img"])


class SaveViewDialog(QtWidgets.QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Save 3D view as image")
        self.setMinimumWidth(500)
        s = main.settings
        v = main.viewer
        W, H = int(v.width() * v._dpr()), int(v.height() * v._dpr())
        self.base = (W, H)
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.cb_size = QtWidgets.QComboBox()
        self.cb_size.addItems([f"Window size ({W} × {H})", f"2× ({W * 2} × {H * 2})", f"4× ({W * 4} × {H * 4})"])
        self.cb_size.setCurrentIndex(int(s.value("sv_size", 1)))
        form.addRow("Size", self.cb_size)
        self.cb_bg = QtWidgets.QComboBox()
        self.cb_bg.addItems(["As on screen (dark grey)", "Transparent (PNG with alpha)"])
        self.cb_bg.setCurrentIndex(int(s.value("sv_bg2", 1)))     # PNG: transparent by default
        form.addRow("Background", self.cb_bg)
        self.ck_grid = QtWidgets.QCheckBox("Grid")
        self.ck_grid.setChecked(main.act_grid3d.isChecked())
        self.ck_axes = QtWidgets.QCheckBox("Axes")
        self.ck_axes.setChecked(main.act_axes3d.isChecked())
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.ck_grid)
        row.addWidget(self.ck_axes)
        row.addStretch(1)
        form.addRow("Show", row)
        self.ck_pic = QtWidgets.QCheckBox("Background picture (View ▸ Background picture)")
        self.ck_pic.setChecked(main.settings.value("sv_bgpic", "true") in (True, "true"))
        self.ck_pic.setToolTip("Your own picture behind the model – left out with a transparent background")
        if v.r3d.bg_pic is not None:
            row.addWidget(self.ck_pic)
        cwh = v.crop_pixels() if getattr(v, "crop", None) else None
        self.ck_crop = QtWidgets.QCheckBox(f"Only the view crop ({cwh[0]} × {cwh[1]} px at 1×)" if cwh else "")
        self.ck_crop.setChecked(bool(cwh) and not getattr(main.viewer, "crop_hidden", False))
        if cwh:
            form.addRow("Crop", self.ck_crop)
        self.cb_fmt = QtWidgets.QComboBox()
        self.cb_fmt.addItems(["PNG", "JPEG"])
        self.cb_fmt.setCurrentText(s.value("sv_fmt", "PNG"))
        form.addRow("Format", self.cb_fmt)
        of = QtWidgets.QHBoxLayout()
        mp = main.viewer.model.path
        self.ed_path = QtWidgets.QLineEdit(os.path.join(os.path.dirname(mp),
                                                        os.path.splitext(os.path.basename(mp))[0] + "_view.png"))
        b = QtWidgets.QPushButton("Browse…")
        b.clicked.connect(self._browse)
        of.addWidget(self.ed_path, 1)
        of.addWidget(b)
        form.addRow("Save to", of)
        self.lbl = QtWidgets.QLabel("")
        self.lbl.setStyleSheet("color:#aaa;")
        lay.addWidget(self.lbl)
        bb = QtWidgets.QDialogButtonBox()
        bb.addButton("Save", QtWidgets.QDialogButtonBox.AcceptRole)
        bb.addButton(QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.cb_fmt.currentIndexChanged.connect(self._update)
        self.cb_bg.currentIndexChanged.connect(self._update)
        self.ed_path.textChanged.connect(self._update)
        self._update()

    def _browse(self):
        ext = ".png" if self.cb_fmt.currentText() == "PNG" else ".jpg"
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save view", self.ed_path.text(),
                                                     "PNG (*.png);;JPEG (*.jpg)")
        if p:
            if not os.path.splitext(p)[1]:
                p += ext
            self.ed_path.setText(p)

    def _update(self):
        jpg = self.cb_fmt.currentText() == "JPEG"
        if jpg and self.cb_bg.currentIndex() == 1:
            self.cb_bg.setCurrentIndex(0)
        self.cb_bg.model().item(1).setEnabled(not jpg)
        p = self.ed_path.text()
        stem, _ = os.path.splitext(p)
        want = ".jpg" if jpg else ".png"
        if p and not p.lower().endswith(want):
            self.ed_path.blockSignals(True)
            self.ed_path.setText(stem + want)
            self.ed_path.blockSignals(False)
        self.lbl.setText("⚠ The file exists and will be replaced." if os.path.exists(self.ed_path.text()) else "")


def save_3d_view(main):
    if main.viewer.model is None:
        return
    dlg = SaveViewDialog(main)
    if dlg.exec() != QtWidgets.QDialog.Accepted:
        return
    s = main.settings
    s.setValue("sv_size", dlg.cb_size.currentIndex())
    s.setValue("sv_bg2", dlg.cb_bg.currentIndex())
    s.setValue("sv_fmt", dlg.cb_fmt.currentText())
    k = [1, 2, 4][dlg.cb_size.currentIndex()]
    W, H = dlg.base
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        img = main.viewer.render_model_image(W * k, H * k, transparent=dlg.cb_bg.currentIndex() == 1,
                                             grid=dlg.ck_grid.isChecked(), axes=dlg.ck_axes.isChecked(),
                                             bg_picture=dlg.ck_pic.isChecked())
        s.setValue("sv_bgpic", dlg.ck_pic.isChecked())
        if dlg.ck_crop.isChecked() and getattr(main.viewer, "crop", None):
            img = crop_qimage(img, main.viewer.crop)
        path = dlg.ed_path.text()
        if dlg.cb_fmt.currentText() == "JPEG":
            ok = img.convertToFormat(QtGui.QImage.Format_RGB888).save(path, "JPG", 95)
        else:
            ok = img.save(path, "PNG")
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()
    if ok:
        main.statusBar().showMessage(f"Saved {img.width()} × {img.height()}: {path}", 6000)
    else:
        QtWidgets.QMessageBox.warning(main, "Save view", f"Could not save:\n{path}")


def _page_image(main):
    """(QImage, caption) of what is shown: current frame as seen, or the 3D view."""
    v = main.viewer
    if v.model is not None:
        W, H = int(v.width() * v._dpr()), int(v.height() * v._dpr())
        k = max(1.0, 3000.0 / max(W, H))                       # ~300 dpi on A4
        img = v.render_model_image(int(W * k), int(H * k), transparent=True,
                                   grid=main.act_grid3d.isChecked(), axes=main.act_axes3d.isChecked())
        white = QtGui.QImage(img.size(), QtGui.QImage.Format_RGB32)
        white.fill(QtGui.QColor(255, 255, 255))
        p = QtGui.QPainter(white)
        p.drawImage(0, 0, img)
        p.end()
        return white, os.path.basename(v.model.path)
    if not main.seq:
        return None, ""
    img = current_frame_as_seen(main, max_size=4000)
    seq = main.seq
    cap = os.path.basename(seq.paths[main.cur])
    if not seq.is_folder and len(seq) > 1:
        cap += f"   (frame {seq.frames[main.cur]} of {seq.frames[0]}–{seq.frames[-1]})"
    return img, cap


def _paint_page(printer, img, caption):
    from PySide6 import QtPrintSupport  # noqa
    layout = printer.pageLayout()
    layout.setOrientation(QtGui.QPageLayout.Landscape if img.width() > img.height() else QtGui.QPageLayout.Portrait)
    layout.setMargins(QtCore.QMarginsF(12, 12, 12, 12))
    layout.setUnits(QtGui.QPageLayout.Millimeter)
    printer.setPageLayout(layout)
    p = QtGui.QPainter()
    if not p.begin(printer):
        raise IOError("could not start printing")
    try:
        r = printer.pageLayout().paintRectPixels(printer.resolution())
        page = QtCore.QRectF(0, 0, r.width(), r.height())
        f = p.font()
        f.setPointSizeF(8.5)
        p.setFont(f)
        cap_h = p.fontMetrics().height() * 2.2
        area = QtCore.QRectF(page.left(), page.top(), page.width(), page.height() - cap_h)
        s = min(area.width() / img.width(), area.height() / img.height())
        tw, th = img.width() * s, img.height() * s
        target = QtCore.QRectF(area.left() + (area.width() - tw) / 2, area.top(), tw, th)
        p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        p.drawImage(target, img)
        p.setPen(QtGui.QColor(60, 60, 60))
        txt = f"{caption}      {time.strftime('%Y-%m-%d %H:%M')}      EXR View"
        p.drawText(QtCore.QRectF(target.left(), target.bottom() + cap_h * 0.25, max(tw, page.width()), cap_h),
                   QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop, txt)
    finally:
        p.end()


def _can_overwrite(path):
    """False when Windows keeps the file locked (open in a PDF viewer)."""
    try:
        with open(path, "r+b"):
            pass
        return True
    except OSError:
        return False


def print_view(main, to_pdf=False):
    from PySide6 import QtPrintSupport
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        img, caption = _page_image(main)
    except Exception as e:
        QtWidgets.QApplication.restoreOverrideCursor()
        QtWidgets.QMessageBox.warning(main, "Print", f"Could not prepare the image:\n{e}")
        return
    QtWidgets.QApplication.restoreOverrideCursor()
    if img is None:
        QtWidgets.QMessageBox.information(main, "Print", "Open an image, a sequence or a 3D model first.")
        return
    printer = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.HighResolution)
    printer.setPageSize(QtGui.QPageSize(QtGui.QPageSize.A4))
    printer.setDocName(caption.split("   ")[0])
    if to_pdf:
        src = main.viewer.model.path if main.viewer.model is not None else main.seq.paths[main.cur]
        default = os.path.join(os.path.dirname(src), os.path.splitext(os.path.basename(src))[0] + ".pdf")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(main, "Save as PDF", default, "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        if os.path.exists(path) and not _can_overwrite(path):
            QtWidgets.QMessageBox.warning(
                main, "Save as PDF",
                f"Cannot overwrite\n{path}\n\nThe file is probably open in another program "
                "(Acrobat, a browser, Photos...). Close it there and try again, or choose another name.")
            return
        final_path = path
        path = os.path.join(os.path.dirname(final_path), f".~exrview_{os.getpid()}.pdf")   # write a temp file first
        printer.setOutputFormat(QtPrintSupport.QPrinter.PdfFormat)
        printer.setOutputFileName(path)
    else:
        dlg = QtPrintSupport.QPrintDialog(printer, main)
        dlg.setWindowTitle("Print")
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        _paint_page(printer, img, caption)
        if to_pdf:
            os.replace(path, final_path)
    except Exception as e:
        QtWidgets.QApplication.restoreOverrideCursor()
        if to_pdf:
            try:
                os.remove(path)
            except OSError:
                pass
            msg = (f"Could not save\n{final_path}\n\n"
                   + ("The file is probably open in another program. Close it there and try again, "
                      "or choose another name." if isinstance(e, PermissionError)
                      else f"Check that the folder is writable.\n({e})"))
            QtWidgets.QMessageBox.warning(main, "Save as PDF", msg)
        else:
            QtWidgets.QMessageBox.warning(main, "Print", f"Could not start printing.\n({e})")
        return
    QtWidgets.QApplication.restoreOverrideCursor()
    if to_pdf:
        main.statusBar().showMessage(f"Saved PDF: {final_path}", 6000)
