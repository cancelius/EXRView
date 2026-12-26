"""EXR View - writing a frame range as a video file with ffmpeg (H.264, H.265, ProRes),
optionally with 360° (equirectangular) metadata for YouTube and VR players.

ffmpeg comes from the imageio-ffmpeg package (installed by install.bat); a system ffmpeg on
the PATH is used when that package is missing.
"""
import os
import shutil
import struct
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np

# name, extension, codec family
VIDEO_FORMATS = [("MP4 – H.264", ".mp4", "h264"), ("MP4 – H.265 (HEVC)", ".mp4", "hevc"),
                 ("MOV – ProRes 422 HQ", ".mov", "prores")]
QUALITIES = [("High", 16), ("Good", 20), ("Small file", 26)]       # x264/x265 CRF; NVENC CQ ≈ same scale
STEREO = [("Mono", "mono"), ("Stereo top / bottom", "top-bottom"), ("Stereo left / right", "left-right")]

_FFMPEG = None
_ENCODERS = {}


def is_video_format(name):
    return any(f[0] == name for f in VIDEO_FORMATS)


def ffmpeg_exe():
    global _FFMPEG
    if _FFMPEG is None:
        exe = ""
        try:
            import imageio_ffmpeg
            exe = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            exe = shutil.which("ffmpeg") or ""
        _FFMPEG = exe
    return _FFMPEG


def _no_window():
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}   # CREATE_NO_WINDOW


def encoder_works(name):
    """Try a tiny encode once (NVENC needs an NVIDIA GPU and driver)."""
    if name in _ENCODERS:
        return _ENCODERS[name]
    exe = ffmpeg_exe()
    ok = False
    if exe:
        try:
            r = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                                "color=c=gray:s=256x256:d=0.1", "-frames:v", "2", "-c:v", name, "-f", "null", "-"],
                               capture_output=True, timeout=20, **_no_window())
            ok = r.returncode == 0
        except Exception:
            ok = False
    _ENCODERS[name] = ok
    return ok


def pick_encoder(family, use_gpu, width):
    """(ffmpeg encoder, description)."""
    if family == "prores":
        return "prores_ks", "ProRes 422 HQ (CPU)"
    if family == "h264":
        # NVENC H.264 is limited to 4096 px wide; 6K / 8K go through x264
        if use_gpu and width <= 4096 and encoder_works("h264_nvenc"):
            return "h264_nvenc", "H.264 – NVIDIA NVENC"
        return "libx264", "H.264 – x264 (CPU)"
    if use_gpu and width <= 8192 and encoder_works("hevc_nvenc"):
        return "hevc_nvenc", "H.265 – NVIDIA NVENC"
    return "libx265", "H.265 – x265 (CPU)"


def ffmpeg_command(exe, enc, w, h, fps, quality, out, faststart=True, sound=None):
    """sound: (file, start seconds in that file) or None."""
    q = str(int(quality))
    src = ["-f", "rawvideo", "-pix_fmt", "rgb48le" if enc == "prores_ks" else "rgb24",
           "-s", f"{w}x{h}", "-r", f"{fps:g}", "-i", "-"]
    amap = ["-an"]
    if sound:
        path, t0 = sound
        if t0 >= 0:
            src += ["-ss", f"{t0:.6f}", "-i", path]
        else:
            src += ["-itsoffset", f"{-t0:.6f}", "-i", path]     # the sound starts later than the picture
        acodec = ["-c:a", "pcm_s16le"] if enc == "prores_ks" else ["-c:a", "aac", "-b:a", "256k"]
        amap = ["-map", "0:v:0", "-map", "1:a:0?"] + acodec + ["-shortest"]
    pad = "pad=ceil(iw/2)*2:ceil(ih/2)*2"         # 4:2:0 needs even sizes
    tags = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    if enc == "prores_ks":
        v = ["-c:v", "prores_ks", "-profile:v", "3", "-vendor", "apl0", "-pix_fmt", "yuv422p10le",
             "-vf", f"{pad},scale=out_color_matrix=bt709:out_range=tv"]
    elif enc == "libx264":
        v = ["-c:v", "libx264", "-preset", "medium", "-crf", q, "-pix_fmt", "yuv420p",
             "-vf", f"{pad},scale=out_color_matrix=bt709:out_range=tv"]
    elif enc == "h264_nvenc":
        v = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", q, "-b:v", "0", "-pix_fmt", "yuv420p",
             "-vf", f"{pad},scale=out_color_matrix=bt709:out_range=tv"]
    elif enc == "libx265":
        v = ["-c:v", "libx265", "-preset", "medium", "-crf", q, "-pix_fmt", "yuv420p", "-tag:v", "hvc1",
             "-x265-params", "log-level=error", "-vf", f"{pad},scale=out_color_matrix=bt709:out_range=tv"]
    else:   # hevc_nvenc
        v = ["-c:v", "hevc_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", q, "-b:v", "0", "-pix_fmt", "yuv420p",
             "-tag:v", "hvc1", "-vf", f"{pad},scale=out_color_matrix=bt709:out_range=tv"]
    mov = ["-movflags", "+faststart"] if faststart else []
    return [exe, "-hide_banner", "-loglevel", "error", "-y"] + src + v + tags + amap + mov + [out]


# ---------------------------------------------------------------- 360° metadata (Spherical Video V1)
_SPHERICAL_UUID = bytes.fromhex("ffcc8263f8554a938814587a02521fdd")


def _spherical_xml(stereo):
    x = ('<?xml version="1.0"?><rdf:SphericalVideo xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
         'xmlns:GSpherical="http://ns.google.com/videos/1.0/spherical/">'
         '<GSpherical:Spherical>true</GSpherical:Spherical><GSpherical:Stitched>true</GSpherical:Stitched>'
         '<GSpherical:StitchingSoftware>EXR View</GSpherical:StitchingSoftware>'
         '<GSpherical:ProjectionType>equirectangular</GSpherical:ProjectionType>')
    if stereo in ("top-bottom", "left-right"):
        x += f"<GSpherical:StereoMode>{stereo}</GSpherical:StereoMode>"
    return (x + "</rdf:SphericalVideo>").encode("utf-8")


def _boxes(data, start, end):
    """(type, start, header size, total size) of the boxes in data[start:end]."""
    out, p = [], start
    while p + 8 <= end:
        size, typ = struct.unpack(">I4s", data[p:p + 8])
        hdr = 8
        if size == 1:
            size = struct.unpack(">Q", data[p + 8:p + 16])[0]
            hdr = 16
        elif size == 0:
            size = end - p
        if size < hdr or p + size > end:
            break
        out.append((typ, p, hdr, size))
        p += size
    return out


_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts", b"dinf", b"udta", b"mvex"}


def _shift_chunk_offsets(data, start, end, delta):
    """Add delta to every stco / co64 entry inside data[start:end] (recursively)."""
    for typ, s, h, sz in _boxes(data, start, end):
        if typ in _CONTAINERS:
            _shift_chunk_offsets(data, s + h, s + sz, delta)
        elif typ == b"stco":
            n = struct.unpack_from(">I", data, s + h + 4)[0]
            for k in range(n):
                p = s + h + 8 + 4 * k
                struct.pack_into(">I", data, p, struct.unpack_from(">I", data, p)[0] + delta)
        elif typ == b"co64":
            n = struct.unpack_from(">I", data, s + h + 4)[0]
            for k in range(n):
                p = s + h + 8 + 8 * k
                struct.pack_into(">Q", data, p, struct.unpack_from(">Q", data, p)[0] + delta)


def inject_spherical(path, stereo="mono"):
    """Add the 360° (equirectangular, Spherical Video V1) box to the video track."""
    with open(path, "rb") as f:
        data = bytearray(f.read())
    top = _boxes(data, 0, len(data))
    moov = next((b for b in top if b[0] == b"moov"), None)
    mdat = next((b for b in top if b[0] == b"mdat"), None)
    if moov is None:
        raise IOError("no movie header (moov) found")
    _, ms, mh, msz = moov
    if mh != 8:
        raise IOError("64-bit box sizes are not supported for 360° metadata")
    xml = _spherical_xml(stereo)
    box = struct.pack(">I4s", 8 + 16 + len(xml), b"uuid") + _SPHERICAL_UUID + xml
    for typ, ts, th, tsz in _boxes(data, ms + mh, ms + msz):
        if typ != b"trak":
            continue
        inner = data[ts + th:ts + tsz]
        hd = inner.find(b"hdlr")
        if hd < 0 or inner[hd + 12:hd + 16] != b"vide":
            continue
        if th != 8:
            raise IOError("64-bit box sizes are not supported for 360° metadata")
        if mdat is not None and mdat[1] > ms:
            # the media data comes after the header and moves by the inserted bytes
            _shift_chunk_offsets(data, ms + mh, ms + msz, len(box))
        ins = ts + tsz                                     # append to the end of the video trak
        data[ins:ins] = box
        struct.pack_into(">I", data, ts, tsz + len(box))
        struct.pack_into(">I", data, ms, msz + len(box))
        tmp = path + ".360.part"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        return True
    raise IOError("no video track found")


# ---------------------------------------------------------------- the job
class VideoJob:
    """Process frames in parallel, write them in order to ffmpeg."""

    def __init__(self, opts, processor, workers, progress, finished):
        self.o = opts
        self.proc = processor
        self.workers = workers
        self.progress = progress          # callable(done, total)
        self.finished = finished          # callable(ok, message, cancelled)
        self.cancel = False

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        o = self.o
        exe = ffmpeg_exe()
        if not exe:
            self.finished(False, "ffmpeg was not found. Run install.bat again (it installs imageio-ffmpeg).", False)
            return
        idx = list(o.indices)
        total = len(idx)
        out = o.video_path
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        tmp = os.path.splitext(out)[0] + ".part" + os.path.splitext(out)[1]
        proc = None
        err_buf = []
        try:
            first, _ = self.proc.process(idx[0], o.layer, for_video=True)
            h, w = first.shape[:2]
            enc, desc = pick_encoder(o.vfamily, o.use_gpu, w)
            self.encoder = desc
            cmd = ffmpeg_command(exe, enc, w, h, o.fps, o.quality, tmp, sound=o.sound)
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, **_no_window())
            threading.Thread(target=lambda: err_buf.append(proc.stderr.read()), daemon=True).start()
            hi = enc == "prores_ks"

            def to_bytes(arr):
                arr = arr[:, :, :3]
                if arr.shape[0] != h or arr.shape[1] != w:
                    raise IOError("frame size changed inside the range")
                if hi:
                    return (np.clip(arr, 0, 1) * 65535.0 + 0.5).astype("<u2").tobytes()
                return (np.clip(arr, 0, 1) * 255.0 + 0.5).astype(np.uint8).tobytes()

            proc.stdin.write(to_bytes(first))
            self.progress(1, total)
            with ThreadPoolExecutor(max_workers=self.workers) as ex:
                k = 1
                window = max(2, self.workers * 2)
                futs = {}
                while k < total:
                    while len(futs) < window and k + len(futs) < total:
                        j = k + len(futs)
                        futs[j] = ex.submit(self.proc.process, idx[j], o.layer, True)
                    if self.cancel:
                        break
                    arr, _ = futs.pop(k).result()
                    proc.stdin.write(to_bytes(arr))
                    k += 1
                    self.progress(k, total)
                for f in futs.values():
                    f.cancel()
            proc.stdin.close()
            proc.wait()
            if self.cancel:
                self._remove(tmp)
                self.finished(False, "Export cancelled.", True)
                return
            if proc.returncode != 0:
                msg = (err_buf[0].decode("utf-8", "replace") if err_buf and err_buf[0] else "").strip()
                self._remove(tmp)
                self.finished(False, "ffmpeg failed:\n" + (msg[-1200:] or f"exit code {proc.returncode}"), False)
                return
            note = ""
            if o.spherical:
                try:
                    inject_spherical(tmp, o.stereo)
                    note = "\n360° metadata added (" + dict((v, k) for k, v in STEREO)[o.stereo].lower() + ")."
                except Exception as e:
                    note = f"\n⚠ 360° metadata could not be added: {e}"
            os.replace(tmp, out)
            snd = f"\nSound: {os.path.basename(o.sound[0])}" if o.sound else ""
            self.finished(True, f"Saved {os.path.basename(out)}\n{total} frames at {o.fps:g} fps, {w}×{h}, "
                                f"{desc}.{snd}{note}", False)
        except (BrokenPipeError, OSError) as e:
            msg = ""
            try:
                proc.wait(timeout=5)
                import time
                time.sleep(0.2)
                msg = err_buf[0].decode("utf-8", "replace") if err_buf and err_buf[0] else str(e)
            except Exception:
                msg = str(e)
            self._remove(tmp)
            self.finished(False, "ffmpeg stopped:\n" + (msg.strip()[-1200:] or "broken pipe"), False)
        except Exception as e:
            try:
                if proc:
                    proc.kill()
            except Exception:
                pass
            self._remove(tmp)
            self.finished(False, str(e), False)

    @staticmethod
    def _remove(p):
        try:
            os.remove(p)
        except OSError:
            pass
