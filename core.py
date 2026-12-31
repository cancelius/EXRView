"""
EXR View - core: sequence detection, threaded frame loading and a RAM cache
that always loads frames around the playhead first.
"""
import os
import re
import sys
import threading
import time

import numpy as np
import OpenImageIO as oiio

IMAGE_EXTS = {".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".dpx", ".hdr", ".bmp",
              ".webp", ".psd", ".gif", ".jp2", ".j2k", ".jxl", ".dds", ".ppm", ".pgm", ".pnm", ".pfm",
              ".cin", ".sgi", ".rgb", ".ico", ".dib", ".jpe", ".jfif", ".sxr", ".mxr"}

# Video files are read frame by frame with OpenCV (its own FFmpeg) – no extra install.
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mxf", ".wmv", ".mpg", ".mpeg", ".ts", ".mts",
              ".m2ts", ".flv", ".3gp"}


def is_video(path):
    return os.path.splitext(path)[1].lower() in VIDEO_EXTS


# Last group of digits in the file name = frame number.
_SEQ_RE = re.compile(r"^(.*?)(\d+)(\D*)$")


def total_ram_bytes():
    try:
        if sys.platform == "win32":
            import ctypes

            class MEMSTAT(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = MEMSTAT()
            st.dwLength = ctypes.sizeof(MEMSTAT)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return int(st.ullTotalPhys)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except Exception:
        return 16 * 1024 ** 3


class Sequence:
    """An ordered list of frame files."""

    def __init__(self, paths, frames, label, is_folder=False):
        self.paths = paths          # list of full paths
        self.frames = frames        # list of frame numbers (ints)
        self.label = label          # e.g. "render.####.exr"
        self.is_folder = is_folder  # True: all images of a folder (like Windows Photos)
        self.video = None           # VideoSource when this is a video file

    def __len__(self):
        return len(self.paths)


def _natural_key(name):
    """'a2.png' before 'a10.png'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def folder_images(path):
    """All images in the folder of `path` (or in `path` if it is a folder), naturally sorted."""
    folder = path if os.path.isdir(path) else os.path.dirname(os.path.abspath(path))
    try:
        names = [f for f in os.listdir(folder)
                 if os.path.splitext(f)[1].lower() in IMAGE_EXTS and os.path.isfile(os.path.join(folder, f))]
    except OSError:
        return None
    if not names:
        return None
    names.sort(key=_natural_key)
    paths = [os.path.join(folder, f) for f in names]
    return Sequence(paths, list(range(1, len(paths) + 1)), os.path.basename(folder) or folder, is_folder=True)


def find_sequence(path):
    """Given one file (or a folder), find all frames of its sequence."""
    path = os.path.abspath(path)
    if os.path.isfile(path) and is_video(path):
        return video_sequence(path)
    if os.path.isdir(path):
        files = sorted(f for f in os.listdir(path)
                       if os.path.splitext(f)[1].lower() in IMAGE_EXTS)
        if not files:
            return None
        path = os.path.join(path, files[0])

    folder, name = os.path.split(path)
    stem, ext = os.path.splitext(name)
    m = _SEQ_RE.match(stem)
    if not m:
        return Sequence([path], [0], name)
    prefix, digits, suffix = m.groups()
    items = []
    try:
        entries = os.listdir(folder)
    except OSError:
        entries = [name]
    for f in entries:
        s, e = os.path.splitext(f)
        if e.lower() != ext.lower():
            continue
        mm = _SEQ_RE.match(s)
        if not mm or mm.group(1) != prefix or mm.group(3) != suffix:
            continue
        items.append((int(mm.group(2)), os.path.join(folder, f)))
    if not items:
        items = [(int(digits), path)]
    items.sort()
    # one file only (e.g. Axe_00001_view.png): a picture, shown by its own name, not as a ##### sequence
    label = os.path.basename(items[0][1]) if len(items) == 1 else f"{prefix}{'#' * len(digits)}{suffix}{ext}"
    return Sequence([p for _, p in items], [n for n, _ in items], label)


# ------------------------------------------------------------- sequence health
def missing_ranges(seq):
    """[(first, last), ...] of frame numbers missing between existing frames."""
    if seq is None or seq.is_folder or len(seq) < 2:
        return []
    out = []
    for a, b in zip(seq.frames, seq.frames[1:]):
        if b - a > 1:
            out.append((a + 1, b - 1))
    return out


def format_ranges(ranges, limit=12):
    parts = [str(a) if a == b else f"{a}–{b}" for a, b in ranges[:limit]]
    if len(ranges) > limit:
        parts.append(f"… (+{len(ranges) - limit} more)")
    return ", ".join(parts)


def suspicious_sizes(seq):
    """(empty indices, much-smaller indices). Much smaller = under 25% of the median size of the
    sequence (e.g. a render that stopped while writing). Folder mode: only empty files."""
    sizes = []
    for p in seq.paths:
        try:
            sizes.append(os.path.getsize(p))
        except OSError:
            sizes.append(0)
    empty = [i for i, s in enumerate(sizes) if s == 0]
    small = []
    if not seq.is_folder and len(sizes) >= 5:
        med = float(np.median([s for s in sizes if s > 0] or [0]))
        if med > 0:
            small = [i for i, s in enumerate(sizes) if 0 < s < med * 0.25]
    return empty, small


def verify_frame(path):
    """Read the whole image (all pixels) to see that the file is complete. Returns an error or None."""
    try:
        inp = oiio.ImageInput.open(path)
        if inp is None:
            return oiio.geterror() or "cannot open"
        try:
            spec = inp.spec()
            px = inp.read_image(0, 0, 0, min(spec.nchannels, 1) or 1, oiio.HALF)
            err = inp.geterror() if hasattr(inp, "geterror") else ""
        finally:
            inp.close()
        if px is None:
            return err or oiio.geterror() or "read failed"
        return None
    except Exception as e:
        return str(e) or "read failed"


class FrameData:
    __slots__ = ("pixels", "nch", "width", "height", "full_width", "full_height",
                 "channel_names", "error", "nbytes", "load_ms", "compression")

    def __init__(self):
        self.pixels = None
        self.nch = 0
        self.width = self.height = 0
        self.full_width = self.full_height = 0
        self.channel_names = []
        self.error = None
        self.nbytes = 0
        self.load_ms = 0.0
        self.compression = ""


def _pick_channels(names):
    """Return (chbegin, chend) to read: RGB(A) when present, else the first up to 4."""
    upper = [n.upper().split(".")[-1] for n in names]
    if "R" in upper and "G" in upper and "B" in upper:
        idx = [upper.index("R"), upper.index("G"), upper.index("B")]
        if "A" in upper:
            idx.append(upper.index("A"))
        lo, hi = min(idx), max(idx) + 1
        if hi - lo == len(idx):           # contiguous (normal case)
            return lo, hi
    return 0, min(len(names), 4)


try:
    import cv2
    cv2.setNumThreads(1)        # frames are already loaded in parallel threads
except Exception:               # OpenCV not installed -> slower numpy fallback
    cv2 = None

_BAND_ROWS = 64


def _downsample(a, f):
    """Box-filter downsample by factor 2 or 4 (keeps float16)."""
    if f < 2:
        return a
    h, w, c = (a.shape[0] // f) * f, (a.shape[1] // f) * f, a.shape[2]
    if cv2 is not None and c <= 4:
        # convert to float32 in small row bands (cache friendly) and let OpenCV
        # average each f x f block (INTER_AREA). ~2x faster than numpy.
        out = np.empty((h // f, w // f, c), np.float16)
        rows = max(f, (_BAND_ROWS // f) * f)
        tmp = np.empty((rows, w, c), np.float32)
        for y in range(0, h, rows):
            r = min(rows, h - y)
            band = tmp[:r]
            band[...] = a[y:y + r, :w]
            res = cv2.resize(band, (w // f, r // f), interpolation=cv2.INTER_AREA)
            if res.ndim == 2:
                res = res[:, :, None]
            out[y // f:(y + r) // f] = res
        return out
    while f >= 2:
        h, w = (a.shape[0] // 2) * 2, (a.shape[1] // 2) * 2
        a = a[:h, :w]
        s = a[0::2, 0::2].astype(np.float32)
        s += a[1::2, 0::2]
        s += a[0::2, 1::2]
        s += a[1::2, 1::2]
        s *= 0.25
        a = s.astype(np.float16)
        f //= 2
    return np.ascontiguousarray(a)


class Layer:
    """One viewable layer (AOV) of an EXR: a part (subimage) plus up to 4 channel names."""
    __slots__ = ("name", "subimage", "channels", "pad")

    def __init__(self, name, subimage, channels, pad=False):
        self.name = name            # label shown in the UI
        self.subimage = subimage    # EXR part index (0 for single-part files)
        self.channels = channels    # full channel names to read, in display order
        self.pad = pad              # 2 colour channels (e.g. UV/motion) -> add a 3rd zero channel

    def key(self):
        return (self.name, self.subimage, tuple(self.channels))


def _suffix(n):
    return n.rpartition(".")[2]


def _order_channels(chans):
    """Choose up to 4 channels of one layer in display order. Returns (channels, pad)."""
    by = {}
    for c in chans:
        by.setdefault(_suffix(c).upper(), c)
    for want in (("R", "G", "B"), ("X", "Y", "Z")):
        if all(w in by for w in want):
            out = [by[w] for w in want]
            if "A" in by:
                out.append(by["A"])
            return out, False
    if "Y" in by and "A" in by and len(chans) == 2:
        return [by["Y"], by["A"]], False          # luminance + alpha
    if len(chans) == 2:
        return list(chans), True                  # e.g. U,V or motion X,Y -> shown as R,G
    return list(chans[:4]), False


def probe_layers(path):
    """List all layers (AOVs) of an image: EXR parts and/or channel-name prefixes."""
    layers = []
    if is_video(path):
        return layers
    inp = oiio.ImageInput.open(path)
    if inp is None:
        return layers
    try:
        si = 0
        while True:
            spec = inp.spec()
            part = spec.get_string_attribute("name", "")
            groups = {}
            for n in spec.channelnames:
                groups.setdefault(n.rpartition(".")[0], []).append(n)
            for prefix, chans in groups.items():
                chosen, pad = _order_channels(chans)
                if prefix and part and (prefix == part or prefix.startswith(part + ".")):
                    label = prefix
                else:
                    label = ".".join(x for x in (part, prefix) if x)
                if not label:
                    label = "RGBA" if len(groups) > 1 or si > 0 else "Default"
                layers.append(Layer(label, si, chosen, pad))
            si += 1
            if not inp.seek_subimage(si, 0):
                break
    finally:
        inp.close()
    # unique labels
    seen = {}
    for l in layers:
        if l.name in seen:
            seen[l.name] += 1
            l.name = f"{l.name} ({seen[l.name]})"
        else:
            seen[l.name] = 1
    return layers


def default_layer_index(layers, prefer_name=None):
    if not layers:
        return -1
    names = [l.name for l in layers]
    if prefer_name and prefer_name in names:
        return names.index(prefer_name)
    for want in ("RGBA", "Default", "rgba", "FinalImage", "beauty", "Beauty", "default", "main"):
        if want in names:
            return names.index(want)
    for i, l in enumerate(layers):
        if len(l.channels) >= 3 and _suffix(l.channels[0]).upper() == "R":
            return i
    return 0


# ---------------------------------------------------------------- video
class VideoSource:
    """Frames of a video file. A few decoders run side by side; each one keeps reading forward,
    so playback decodes every frame only once and seeking happens only on jumps."""

    MAX_DECODERS = 3

    def __init__(self, path):
        if cv2 is None:
            raise IOError("Video files need the optional part “Video files” – run install.bat in the EXR View folder and choose it")
        self.path = path
        cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG)
        if not cap.isOpened():
            raise IOError("cannot open the video (unknown codec or damaged file)")
        self.n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        self.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        self.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fcc = int(cap.get(cv2.CAP_PROP_FOURCC) or 0)
        self.codec = "".join(chr((fcc >> (8 * k)) & 0xFF) for k in range(4)).strip("\x00 ") if fcc else ""
        if self.n <= 0:                      # some containers do not store the count: count by reading
            n = 0
            while cap.grab():
                n += 1
            self.n = n
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        self.cond = threading.Condition()
        self.free = [[cap, 0]]               # [capture, next frame index]
        self.count = 1
        self.fix = None                      # 3x3 colour-matrix fix for OpenCV's YUV -> RGB
        try:
            self._calibrate()
        except Exception:
            self.fix = None

    def _calibrate(self):
        """OpenCV converts some videos (e.g. ProRes, 10-bit) from YUV with the BT.601 matrix.
        Decode one frame with ffmpeg using the file's own matrix and keep the fix that matches."""
        import subprocess
        try:
            import video_export
            exe = video_export.ffmpeg_exe()
        except Exception:
            exe = ""
        if not exe or not self.width or not self.height:
            return
        kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        info = subprocess.run([exe, "-hide_banner", "-i", self.path], capture_output=True, timeout=20, **kw)
        txt = info.stderr.decode("utf-8", "replace")
        line = next((l for l in txt.splitlines() if "Video:" in l), "")
        if "bt709" in line:
            matrix = "bt709"
        elif "bt470bg" in line or "smpte170m" in line or "bt601" in line:
            matrix = "bt601"
        elif "bt2020" in line:
            return                                   # leave wide-gamut / HDR video as decoded
        else:
            matrix = "bt709" if self.height >= 720 else "bt601"
        # a small, centred frame is enough to compare
        w = min(self.width, 512)
        h = max(2, int(round(self.height * w / self.width / 2)) * 2)
        r = subprocess.run([exe, "-v", "error", "-i", self.path, "-frames:v", "1", "-vf",
                            f"scale={w}:{h}:in_color_matrix={matrix}:flags=area", "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60, **kw)
        if r.returncode != 0 or len(r.stdout) < w * h * 3:
            return
        ref = np.frombuffer(r.stdout[:w * h * 3], np.uint8).reshape(h, w, 3).astype(np.float32)
        cap = self.free[0][0]
        ok, img = cap.read()
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        self.free[0][1] = 0
        if not ok or img is None or img.ndim != 3:
            return
        img = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)

        def ycc(kr, kb):
            kg = 1 - kr - kb
            return np.array([[kr, kg, kb], [-kr / (2 * (1 - kb)), -kg / (2 * (1 - kb)), 0.5],
                             [0.5, -kg / (2 * (1 - kr)), -kb / (2 * (1 - kr))]])
        m601, m709 = ycc(0.299, 0.114), ycc(0.2126, 0.0722)
        cands = {"none": np.eye(3), "601->709": np.linalg.inv(m709) @ m601, "709->601": np.linalg.inv(m601) @ m709}
        errs = {k: float(np.abs(np.clip(img @ M.T, 0, 255) - ref).mean()) for k, M in cands.items()}
        best = min(errs, key=errs.get)
        if best != "none" and errs[best] < errs["none"] * 0.7:
            self.fix = cands[best].astype(np.float32)

    def close(self):
        """Release the decoders (so the file can be renamed or deleted). Waits up to 2 s for busy ones."""
        with self.cond:
            self.closed = True
            t_end = time.time() + 2.0
            while True:
                for d in self.free:
                    try:
                        d[0].release()
                    except Exception:
                        pass
                self.count -= len(self.free)
                self.free = []
                if self.count <= 0 or time.time() > t_end:
                    break
                self.cond.wait(0.1)

    def _take(self, i):
        with self.cond:
            if getattr(self, "closed", False):
                raise IOError("the video was closed")
            while True:
                for k, d in enumerate(self.free):
                    if d[1] == i:
                        return self.free.pop(k)
                if self.count < self.MAX_DECODERS:
                    self.count += 1
                    return [cv2.VideoCapture(self.path, cv2.CAP_FFMPEG), 0]
                if self.free:
                    # the decoder that is closest behind i needs the least work
                    k = min(range(len(self.free)),
                            key=lambda k: (i - self.free[k][1]) if self.free[k][1] <= i else 10 ** 9)
                    return self.free.pop(k)
                self.cond.wait(0.5)

    def _give(self, d):
        with self.cond:
            if getattr(self, "closed", False):
                try:
                    d[0].release()
                except Exception:
                    pass
                self.count -= 1
                self.cond.notify_all()
                return
            self.free.append(d)
            self.cond.notify_all()

    def read(self, i, proxy=1):
        fd = FrameData()
        t0 = time.perf_counter()
        try:
            d = self._take(i)
        except IOError as e:
            fd.error = str(e)
            return fd
        try:
            cap = d[0]
            if d[1] != i:
                if d[1] < i <= d[1] + 12:          # a few frames ahead: decoding on is quicker than seeking
                    for _ in range(i - d[1]):
                        cap.grab()
                else:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            ok, img = cap.read()
            d[1] = i + 1
        except Exception as e:
            ok, img = False, None
            fd.error = str(e)
        finally:
            self._give(d)
        if not ok or img is None:
            fd.error = fd.error or f"frame {i} cannot be decoded"
            return fd
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
        else:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        px = img.astype(np.float32) * (1.0 / 255.0)
        if self.fix is not None:
            px = np.clip(px @ self.fix.T, 0.0, 1.0)
        px = px.astype(np.float16)
        fd.full_width, fd.full_height = px.shape[1], px.shape[0]
        if proxy > 1:
            px = _downsample(px, proxy)
        fd.pixels = np.ascontiguousarray(px)
        fd.height, fd.width = px.shape[:2]
        fd.nch = 3
        fd.channel_names = ["R", "G", "B"]
        fd.nbytes = fd.pixels.nbytes
        fd.compression = self.codec
        fd.load_ms = (time.perf_counter() - t0) * 1000
        return fd


def video_sequence(path):
    v = VideoSource(path)
    if v.n <= 0:
        raise IOError("the video has no frames")
    seq = Sequence([path] * v.n, list(range(v.n)), os.path.basename(path))
    seq.video = v
    return seq


def load_index(seq, i, proxy=1, layer=None):
    """Frame i of a sequence (image file or video frame) – composed with its layers when it has them."""
    comp = getattr(seq, "compose", None)
    if comp is not None and comp.active and comp.has_work() and not comp.gpu:
        return comp.render(i, proxy, layer)
    return load_plain(seq, i, proxy, layer)


def load_composed(seq, i, proxy=1, layer=None):
    """Frame i with its layers (Export): composed here, also when the viewer composes on the GPU."""
    comp = getattr(seq, "compose", None)
    if comp is not None and comp.active and comp.has_work():
        return comp.render(i, proxy, layer)
    return load_plain(seq, i, proxy, layer)


def load_plain(seq, i, proxy=1, layer=None):
    """Frame i as stored (no layers)."""
    if seq.video is not None:
        return seq.video.read(i, proxy)
    return load_frame(seq.paths[i], proxy, layer)


def video_info(path):
    info = {}
    try:
        v = VideoSource(path)
    except Exception as e:
        info["error"] = str(e)
        return info
    info["format"] = f"Video ({os.path.splitext(path)[1][1:].upper()}{', ' + v.codec if v.codec else ''})"
    info["width"], info["height"] = v.width, v.height
    info["channels"] = ["R", "G", "B"]
    info["bit_depth"] = "8-bit per channel (as decoded)"
    info["alpha"] = False
    info["compression"] = v.codec
    info["fps"] = v.fps
    info["parts"] = 1
    info["metadata"] = {}
    return info


# file-name suffixes of channel-packed textures (T_Rock_ORM.png); set by packing.py.
# Their alpha is data (e.g. Smoothness), so it is read as stored, never premultiplied.
PACKED_SUFFIXES = []


def _is_packed_name(path):
    if not PACKED_SUFFIXES:
        return False
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    return any(stem == s or (stem.endswith(s) and stem[-len(s) - 1] in "_-. ") for s in PACKED_SUFFIXES)


def _raw_alpha_config():
    cfg = oiio.ImageSpec()
    cfg.attribute("oiio:UnassociatedAlpha", 1)
    return cfg


def load_frame(path, proxy=1, layer=None):
    fd = FrameData()
    t0 = time.perf_counter()
    try:
        inp = oiio.ImageInput.open(path, _raw_alpha_config()) if _is_packed_name(path) else oiio.ImageInput.open(path)
        if inp is None:
            raise IOError(oiio.geterror() or "cannot open")
        try:
            sub = 0
            if layer is not None and layer.subimage:
                if not inp.seek_subimage(layer.subimage, 0):
                    raise IOError(f"part {layer.subimage} not found")
                sub = layer.subimage
            spec = inp.spec()
            names = list(spec.channelnames)
            pad = False
            if layer is None:
                cb, ce = _pick_channels(names)
                pick = None
                chan_names = names[cb:ce]
            else:
                try:
                    idx = [names.index(c) for c in layer.channels]
                except ValueError:
                    raise IOError(f"layer '{layer.name}' is missing in this frame")
                cb, ce = min(idx), max(idx) + 1
                pick = [k - cb for k in idx]
                if pick == list(range(ce - cb)):
                    pick = None
                chan_names = list(layer.channels)
                pad = layer.pad
            px = inp.read_image(sub, 0, cb, ce, oiio.HALF)
            comp = spec.get_string_attribute("compression", "")
        finally:
            inp.close()
        if px is None:
            raise IOError(oiio.geterror() or "read failed")
        px = np.asarray(px)
        if px.ndim == 2:
            px = px[:, :, None]
        if pick is not None:
            px = px[:, :, pick]
        if pad:
            px = np.concatenate([px, np.zeros(px.shape[:2] + (1,), px.dtype)], axis=2)
        fd.full_width, fd.full_height = spec.width, spec.height
        if proxy > 1:
            px = _downsample(px, proxy)
        px = np.ascontiguousarray(px)
        fd.pixels = px
        fd.height, fd.width, fd.nch = px.shape
        fd.channel_names = chan_names + (["(0)"] if pad else [])
        fd.nbytes = px.nbytes
        fd.compression = comp
    except Exception as e:  # noqa
        fd.error = str(e) or "error"
        fd.nbytes = 1024
    fd.load_ms = (time.perf_counter() - t0) * 1000
    return fd


_FMT_NAMES = {"openexr": "OpenEXR", "png": "PNG", "jpeg": "JPEG", "tiff": "TIFF", "targa": "TGA",
              "dpx": "DPX", "hdr": "Radiance HDR", "bmp": "BMP"}


def _type_desc(t):
    s = str(t)
    return {"half": "16-bit half float", "float": "32-bit float", "uint8": "8-bit",
            "uint16": "16-bit", "uint32": "32-bit int", "double": "64-bit float"}.get(s, s)


def file_info(path):
    """Header information of one image file (no pixel reading)."""
    if is_video(path):
        return video_info(path)
    info = {}
    inp = oiio.ImageInput.open(path)
    if inp is None:
        info["error"] = oiio.geterror() or "cannot open"
        return info
    try:
        spec = inp.spec()
        fmt = inp.format_name()
        info["format"] = _FMT_NAMES.get(fmt, fmt)
        info["width"], info["height"] = spec.width, spec.height
        if (spec.full_width, spec.full_height, spec.x, spec.y) != (spec.width, spec.height, 0, 0) and spec.full_width:
            info["display_window"] = f"{spec.full_width}×{spec.full_height}"
            info["data_window"] = f"{spec.width}×{spec.height} at ({spec.x}, {spec.y})"
        names = list(spec.channelnames)
        info["channels"] = names
        fmts = [str(f) for f in spec.channelformats] if len(spec.channelformats) else []
        if fmts and len(set(fmts)) > 1:
            info["bit_depth"] = "mixed: " + ", ".join(f"{n} {_type_desc(f)}" for n, f in zip(names, fmts))
        else:
            bits = {"half": 16, "float": 32, "uint8": 8, "uint16": 16, "uint32": 32, "double": 64}.get(str(spec.format))
            info["bit_depth"] = _type_desc(spec.format) + " per channel"
            if bits:
                info["bit_depth"] += f"  ({bits * len(names)}-bit per pixel)"
        info["alpha"] = any(n.rpartition(".")[2].upper() == "A" for n in names)
        info["compression"] = spec.get_string_attribute("compression", "")
        par = spec.get_float_attribute("PixelAspectRatio", 1.0)
        if abs(par - 1.0) > 1e-4:
            info["pixel_aspect"] = f"{par:.4g}"
        cs = spec.get_string_attribute("oiio:ColorSpace", "")
        if cs:
            info["colorspace"] = cs
        parts = 1
        while inp.seek_subimage(parts, 0):
            parts += 1
        info["parts"] = parts
        meta = {}
        for a in spec.extra_attribs:
            n = a.name
            if n.startswith(("oiio:", "openexr:")) or n in ("name", "type", "version", "compression", "PixelAspectRatio", "screenWindowCenter",
                                              "screenWindowWidth", "lineOrder", "chromaticities"):
                continue
            v = str(a.value)
            if len(v) > 80:
                v = v[:77] + "…"
            meta[n] = v
        info["metadata"] = meta
    finally:
        inp.close()
    return info


class FrameCache:
    """
    RAM cache with N worker threads. Workers always pick the most important
    missing frame: the playhead first, then forward (read-ahead), then a few
    frames behind. Frames outside the window that fits in the RAM budget are
    evicted. Nothing here ever blocks the caller (the UI thread).
    """

    def __init__(self, on_frame_loaded=None, workers=4, budget_bytes=8 * 1024 ** 3, proxy=1):
        self.on_frame_loaded = on_frame_loaded
        self.n_workers = max(1, int(workers))
        self.budget = int(budget_bytes)
        self.proxy = proxy
        self.layer = None
        self.seq = None
        self.cache = {}            # index -> FrameData
        self.in_progress = set()
        self.used = 0
        self.playhead = 0
        self.direction = 1
        self.loop = True
        self.range = None          # (first, last) index of the In / Out range, or None = all
        self.frame_bytes_est = 0
        self.behind_fraction = 0.15
        self.epoch = 0             # bumps when the sequence/proxy changes
        self.cond = threading.Condition()
        self.stopping = False
        self.threads = []
        self.loaded_count = 0
        self.load_ms_avg = 0.0
        self.bytes_read = 0        # file bytes read from the disk so far (the Performance panel's MB/s)
        self._start_workers()

    # ---------- public API (called from UI thread) ----------
    def set_sequence(self, seq):
        with self.cond:
            self.seq = seq
            self._clear_locked()
            self.playhead = 0
            self.cond.notify_all()

    def set_playhead(self, idx, direction=None):
        with self.cond:
            self.playhead = idx
            if direction:
                self.direction = 1 if direction > 0 else -1
            self._evict_locked()
            self.cond.notify_all()

    def set_budget(self, budget_bytes):
        with self.cond:
            self.budget = int(budget_bytes)
            self._evict_locked()
            self.cond.notify_all()

    def set_proxy(self, proxy):
        with self.cond:
            if proxy != self.proxy:
                self.proxy = proxy
                self._clear_locked()
                self.cond.notify_all()

    def set_layer(self, layer):
        with self.cond:
            if (layer.key() if layer else None) != (self.layer.key() if self.layer else None):
                self.layer = layer
                self._clear_locked()
                self.cond.notify_all()

    def set_range(self, rng):
        """Play range (first, last index): loading goes round inside it."""
        with self.cond:
            self.range = tuple(rng) if rng else None
            self._evict_locked()
            self.cond.notify_all()

    def set_loop(self, loop):
        with self.cond:
            self.loop = loop
            self.cond.notify_all()

    def set_workers(self, n):
        n = max(1, int(n))
        if n == self.n_workers:
            return
        self.shutdown()
        self.n_workers = n
        self.stopping = False
        self._start_workers()
        with self.cond:
            self.cond.notify_all()

    def get(self, idx):
        with self.cond:
            return self.cache.get(idx)

    def cached_indices(self):
        with self.cond:
            return set(self.cache.keys()), set(self.in_progress)

    def purge(self):
        """Empty the RAM cache (Purge memory); the frames are read again from the playhead on."""
        with self.cond:
            freed = self.used
            self._clear_locked()
            self.cond.notify_all()
        return freed

    def stats(self):
        with self.cond:
            return self.used, self.budget, len(self.cache), self.load_ms_avg

    def shutdown(self):
        with self.cond:
            self.stopping = True
            self.cond.notify_all()
        for t in self.threads:
            t.join(timeout=10)
        self.threads = []

    # ---------- internals ----------
    def _start_workers(self):
        for i in range(self.n_workers):
            t = threading.Thread(target=self._worker, name=f"exr-loader-{i}", daemon=True)
            t.start()
            self.threads.append(t)

    def _clear_locked(self):
        self.epoch += 1
        self.cache.clear()
        self.in_progress.clear()
        self.used = 0
        self.frame_bytes_est = 0

    def _window(self):
        """Ordered list of frame indices that should be in RAM (most important first)."""
        if not self.seq:
            return []
        n = len(self.seq)
        lo, hi = (0, n - 1)
        if self.range:
            lo, hi = max(0, min(self.range[0], n - 1)), max(0, min(self.range[1], n - 1))
        m = hi - lo + 1
        est = self.frame_bytes_est or 1
        capacity = max(1, int(self.budget // est)) if self.frame_bytes_est else max(1, self.n_workers * 2)
        capacity = min(capacity, m)
        behind = int(capacity * self.behind_fraction) if capacity > 4 else 0
        ahead = capacity - behind
        ph, d = self.playhead, self.direction
        order = []
        seen = set()
        if not (lo <= ph <= hi):           # outside the In / Out range: this frame, then the range
            order.append(ph)
            seen.add(ph)
            ph = lo if d > 0 else hi
        for k in range(ahead):
            i = ph + k * d
            if self.loop:
                i = lo + (i - lo) % m
            elif i < lo or i > hi:
                break
            if i not in seen:
                seen.add(i)
                order.append(i)
        # behind the playhead: the reserved share, plus anything the forward part
        # could not use (e.g. Once / Ping-Pong mode near the end of the sequence)
        for k in range(1, capacity - len(order) + 1):
            i = ph - k * d
            if self.loop:
                i = lo + (i - lo) % m
            elif i < lo or i > hi:
                break
            if i not in seen:
                seen.add(i)
                order.append(i)
        return order

    def _distance(self, i):
        """How far frame i is from the playhead (smaller = more useful to keep)."""
        n = len(self.seq) if self.seq else 1
        d = abs(i - self.playhead)
        if self.loop:
            d = min(d, n - d)
        return d

    def _make_room_locked(self, need, keep):
        """Free RAM until `need` more bytes fit in the budget. Only frames outside `keep`
        (the wanted window) are removed, the farthest from the playhead first.
        Returns True if there is room."""
        if self.used + need <= self.budget:
            return True
        for i in sorted((i for i in self.cache if i not in keep), key=self._distance, reverse=True):
            self.used -= self.cache.pop(i).nbytes
            if self.used + need <= self.budget:
                return True
        return False

    def _evict_locked(self):
        """Called when the budget or the playhead changes. Frames are only removed when
        the cache is over budget, so cached frames survive direction changes, ping-pong
        turns and jumps as long as there is RAM for them."""
        if not self.cache:
            return
        order = self._window()
        if self._make_room_locked(0, set(order)):
            return
        # still over budget (budget lowered): drop the least important wanted frames
        for i in reversed(order):
            if self.used <= self.budget:
                break
            if i in self.cache and i != self.playhead:
                self.used -= self.cache.pop(i).nbytes

    def _next_job_locked(self):
        if not self.seq:
            return None
        order = self._window()
        keep = None
        for i in order:
            if i not in self.cache and i not in self.in_progress:
                # make room for it (unless it's the playhead, which always loads);
                # only frames that are not wanted right now are given up
                if self.frame_bytes_est and i != self.playhead:
                    if keep is None:
                        keep = set(order)
                    need = (len(self.in_progress) + 1) * self.frame_bytes_est
                    if not self._make_room_locked(need, keep):
                        return None
                return i
        return None

    def _worker(self):
        while True:
            with self.cond:
                while True:
                    if self.stopping:
                        return
                    job = self._next_job_locked()
                    if job is not None:
                        break
                    self.cond.wait(0.5)
                self.in_progress.add(job)
                seq = self.seq
                epoch = self.epoch
                proxy = self.proxy
                layer = self.layer
            fd = load_index(seq, job, proxy, layer)
            try:
                nb = os.path.getsize(seq.paths[job]) if getattr(seq, "video", None) is None else 0
            except (OSError, IndexError, TypeError):
                nb = 0
            notify = False
            with self.cond:
                if epoch == self.epoch:
                    self.in_progress.discard(job)
                    if fd.error is None and fd.nbytes > self.frame_bytes_est:
                        self.frame_bytes_est = fd.nbytes
                    self.cache[job] = fd
                    self.used += fd.nbytes
                    self.loaded_count += 1
                    self.bytes_read += nb
                    a = 0.2
                    self.load_ms_avg = fd.load_ms if self.loaded_count == 1 else \
                        (1 - a) * self.load_ms_avg + a * fd.load_ms
                    self._evict_locked()
                    notify = job in self.cache
                    self.cond.notify_all()
            if notify and self.on_frame_loaded:
                try:
                    self.on_frame_loaded(job)
                except Exception:
                    pass
