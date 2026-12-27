"""EXR View - sound: the audio track of a video, or a sound file attached to an image sequence.

The sound is decoded once with ffmpeg (from imageio-ffmpeg) into 48 kHz stereo 16-bit PCM in
memory and played with Qt Multimedia. While playing forwards, the picture follows the sound
clock, so the two stay in sync.
"""
import os
import subprocess
import sys
import threading

import numpy as np
from PySide6 import QtCore

try:
    from PySide6 import QtMultimedia
except Exception:                     # Qt without multimedia: no sound, everything else works
    QtMultimedia = None

RATE = 48000
CHANNELS = 2
AUDIO_EXTS = {".wav", ".mp3", ".aac", ".m4a", ".flac", ".ogg", ".opus", ".aif", ".aiff", ".wma"}


def _no_window():
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def decode(path):
    """PCM int16 array (samples, 2) or None when the file has no sound. Raises on errors."""
    import video_export
    exe = video_export.ffmpeg_exe()
    if not exe:
        raise IOError("ffmpeg was not found (run install.bat)")
    r = subprocess.run([exe, "-v", "error", "-i", path, "-vn", "-ac", str(CHANNELS), "-ar", str(RATE),
                        "-f", "s16le", "-"], capture_output=True, **_no_window())
    if r.returncode != 0 and not r.stdout:
        msg = r.stderr.decode("utf-8", "replace").strip()
        if "does not contain any stream" in msg or "Output file #0 does not contain" in msg or not msg:
            return None
        raise IOError(msg.splitlines()[-1] if msg else "cannot read the sound")
    if not r.stdout:
        return None
    a = np.frombuffer(r.stdout, np.int16)
    a = a[: len(a) // CHANNELS * CHANNELS].reshape(-1, CHANNELS)
    return a if len(a) else None


class Track:
    """Decoded sound and where it sits on the timeline (frame0: the frame number at sound time 0)."""

    def __init__(self, path, frame0=0, from_video=False):
        self.path = path
        self.frame0 = frame0
        self.from_video = from_video
        self.pcm = None
        self.error = None
        self.ready = False

    @property
    def seconds(self):
        return 0.0 if self.pcm is None else len(self.pcm) / RATE

    @property
    def name(self):
        return os.path.basename(self.path)

    PEAK_BIN = 240                     # samples per peak value (5 ms at 48 kHz)

    def peaks(self):
        """Loudest sample of every 5 ms (both channels), 0..1 – for drawing the waveform; cached."""
        if self.pcm is None:
            return None
        pk = getattr(self, "_peaks", None)
        if pk is None:
            a = np.abs(self.pcm.astype(np.int32)).max(axis=1)
            n = len(a) // self.PEAK_BIN * self.PEAK_BIN
            pk = a[:n].reshape(-1, self.PEAK_BIN).max(axis=1)
            if len(a) > n:
                pk = np.append(pk, a[n:].max())
            pk = (pk / 32768.0).astype(np.float32)
            self._peaks = pk
        return pk


class _Source:
    """Samples from start on; with loop=(a, b) it jumps back to a at b (sample indices),
    so a short looping sequence plays its sound without restarting the device.
    Outside the sound (before 0 or after its end) it gives silence."""

    def __init__(self, pcm, start, loop=None):
        self.pcm = pcm
        self.pos = int(start)
        self.loop = loop if (loop and loop[1] - loop[0] >= 64) else None
        self.ended = False

    def read(self, n):
        out = np.zeros((n, CHANNELS), np.int16)
        k = 0
        L = len(self.pcm)
        while k < n:
            if self.loop and self.pos >= self.loop[1]:
                self.pos = self.loop[0]
            end = self.loop[1] if self.loop else max(L, self.pos + n)
            if not self.loop and self.pos >= L:
                self.ended = True
                break
            m = min(n - k, end - self.pos)
            s0, s1 = max(self.pos, 0), min(self.pos + m, L)
            if s1 > s0:
                out[k + s0 - self.pos:k + s1 - self.pos] = self.pcm[s0:s1]
            self.pos += m
            k += m
        return out[:k] if self.ended else out


def track_time(t0, played, loop_s):
    """Sound time heard after `played` seconds from t0 (looping between loop_s = (a, b))."""
    t = t0 + played
    if loop_s and t >= loop_s[1] and loop_s[1] > loop_s[0]:
        t = loop_s[0] + (t - loop_s[1]) % (loop_s[1] - loop_s[0])
    return t


class _PcmDevice(QtCore.QIODevice):
    """Reads PCM straight from the numpy array (no copy of the whole track)."""

    def __init__(self, pcm, start_sample, loop=None):
        super().__init__()
        self.src = _Source(pcm, start_sample, loop)

    def isSequential(self):
        return True

    def bytesAvailable(self):
        return (0 if self.src.ended else 1 << 20) + super().bytesAvailable()

    def readData(self, maxlen):
        n = maxlen // (CHANNELS * 2)
        return self.src.read(n).tobytes() if n > 0 and not self.src.ended else b""

    def writeData(self, data):
        return -1


# ---------------------------------------------------------------- Windows: WinMM (waveOut)
class _WinMMPlayer:
    """Plays PCM through the Windows waveOut API (part of every Windows, no install).
    Used when Qt has no audio backend (PySide6-Essentials ships without one)."""

    CHUNK = RATE // 20            # 50 ms per buffer
    NBUF = 6

    def __init__(self, winmm=None):
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes
        self.w = winmm if winmm is not None else ctypes.WinDLL("winmm")

        class WAVEFORMATEX(ctypes.Structure):
            _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD),
                        ("nSamplesPerSec", wintypes.DWORD), ("nAvgBytesPerSec", wintypes.DWORD),
                        ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
                        ("cbSize", wintypes.WORD)]

        class WAVEHDR(ctypes.Structure):
            pass
        WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),
                            ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_size_t),
                            ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                            ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]

        class _U(ctypes.Union):
            _fields_ = [("sample", wintypes.DWORD), ("pad", ctypes.c_ubyte * 8)]

        class MMTIME(ctypes.Structure):
            _fields_ = [("wType", wintypes.UINT), ("u", _U)]

        self.WAVEFORMATEX, self.WAVEHDR, self.MMTIME = WAVEFORMATEX, WAVEHDR, MMTIME
        w = self.w
        if winmm is None:
            HW = ctypes.c_void_p
            w.waveOutOpen.argtypes = [ctypes.POINTER(HW), wintypes.UINT, ctypes.POINTER(WAVEFORMATEX),
                                      ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
            for f in ("waveOutPrepareHeader", "waveOutUnprepareHeader", "waveOutWrite"):
                getattr(w, f).argtypes = [HW, ctypes.POINTER(WAVEHDR), wintypes.UINT]
            w.waveOutGetPosition.argtypes = [HW, ctypes.POINTER(MMTIME), wintypes.UINT]
            for f in ("waveOutPause", "waveOutRestart", "waveOutReset", "waveOutClose"):
                getattr(w, f).argtypes = [HW]
            w.waveOutGetNumDevs.restype = wintypes.UINT
        self.available = bool(w.waveOutGetNumDevs())
        self.h = None
        self.thread = None
        self.running = False
        self.paused = False
        self.t0 = 0.0
        self.volume = 1.0
        self.lock = threading.Lock()

    def playing(self):
        return self.h is not None

    def play(self, track, t_start, loop=None):
        self.stop()
        if not self.available or track is None or track.pcm is None or (t_start >= track.seconds and not loop):
            return False
        ct = self.ct
        fmt = self.WAVEFORMATEX(1, CHANNELS, RATE, RATE * CHANNELS * 2, CHANNELS * 2, 16, 0)
        h = ct.c_void_p()
        if self.w.waveOutOpen(ct.byref(h), 0xFFFFFFFF, ct.byref(fmt), 0, 0, 0) != 0:
            return False
        self.h = h
        self.t0 = t_start
        self.paused = False
        self.loop = loop
        ls = (int(round(loop[0] * RATE)), int(round(loop[1] * RATE))) if loop else None
        self.src = _Source(track.pcm, int(round(t_start * RATE)), ls)
        self.hdrs = [self.WAVEHDR() for _ in range(self.NBUF)]
        self.bufs = [ct.create_string_buffer(self.CHUNK * CHANNELS * 2) for _ in range(self.NBUF)]
        self.queued = [False] * self.NBUF
        self.running = True
        for k in range(self.NBUF):
            if not self._fill(k):
                break
        self.thread = threading.Thread(target=self._feed, daemon=True)
        self.thread.start()
        return True

    def _fill(self, k):
        """Queue buffer k with the next chunk; False at the end of the sound."""
        if self.src.ended:
            return False
        chunk = self.src.read(self.CHUNK)
        if not len(chunk):
            return False
        if self.volume != 1.0:
            chunk = np.clip(chunk.astype(np.float32) * self.volume, -32768, 32767).astype(np.int16)
        data = chunk.tobytes()
        self.ct.memmove(self.bufs[k], data, len(data))
        hd = self.hdrs[k]
        hd.lpData = self.ct.cast(self.bufs[k], self.ct.c_void_p)
        hd.dwBufferLength = len(data)
        hd.dwFlags = 0
        sz = self.ct.sizeof(self.WAVEHDR)
        self.w.waveOutPrepareHeader(self.h, self.ct.byref(hd), sz)
        self.w.waveOutWrite(self.h, self.ct.byref(hd), sz)
        self.queued[k] = True
        return True

    def _feed(self):
        import time as _t
        sz = self.ct.sizeof(self.WAVEHDR)
        while self.running:
            with self.lock:
                if self.h is None:
                    return
                for k in range(self.NBUF):
                    if self.queued[k] and (self.hdrs[k].dwFlags & 1):          # WHDR_DONE
                        self.w.waveOutUnprepareHeader(self.h, self.ct.byref(self.hdrs[k]), sz)
                        self.queued[k] = False
                        self._fill(k)
            _t.sleep(0.01)

    def position(self):
        if self.h is None:
            return None
        mt = self.MMTIME()
        mt.wType = 2                                    # TIME_SAMPLES
        if self.w.waveOutGetPosition(self.h, self.ct.byref(mt), self.ct.sizeof(self.MMTIME)) != 0:
            return None
        if mt.wType != 2:
            return None
        return track_time(self.t0, mt.u.sample / RATE, self.loop)

    def suspend(self):
        if self.h is not None and not self.paused:
            self.w.waveOutPause(self.h)
            self.paused = True

    def resume(self):
        if self.h is not None and self.paused:
            self.w.waveOutRestart(self.h)
            self.paused = False

    def suspended(self):
        return self.h is not None and self.paused

    def set_volume(self, v):
        self.volume = v

    def stop(self):
        self.running = False
        with self.lock:
            if self.h is None:
                return
            sz = self.ct.sizeof(self.WAVEHDR)
            self.w.waveOutReset(self.h)
            for k in range(self.NBUF):
                if self.queued[k]:
                    self.w.waveOutUnprepareHeader(self.h, self.ct.byref(self.hdrs[k]), sz)
                    self.queued[k] = False
            self.w.waveOutClose(self.h)
            self.h = None
            self.paused = False


class Player(QtCore.QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.sink = None
        self.dev = None
        self.t0 = 0.0
        self.volume = 1.0
        self.available = False
        self.fmt = None
        if QtMultimedia is not None:
            try:
                out = QtMultimedia.QMediaDevices.defaultAudioOutput()
                self.available = not out.isNull()
                fmt = QtMultimedia.QAudioFormat()
                fmt.setSampleRate(RATE)
                fmt.setChannelCount(CHANNELS)
                fmt.setSampleFormat(QtMultimedia.QAudioFormat.Int16)
                self.fmt = fmt
            except Exception:
                self.available = False
    def playing(self):
        return self.sink is not None

    def play(self, track, t_start, loop=None):
        """Start the sound at track time t_start (seconds; negative = silence first).
        loop=(a, b) seconds: keep going round between a and b."""
        self.stop()
        if not self.available or track is None or track.pcm is None:
            return False
        if t_start >= track.seconds and not loop:
            return False
        self.loop = loop
        try:
            out = QtMultimedia.QMediaDevices.defaultAudioOutput()
            ls = (int(round(loop[0] * RATE)), int(round(loop[1] * RATE))) if loop else None
            self.dev = _PcmDevice(track.pcm, int(round(t_start * RATE)), ls)
            self.dev.open(QtCore.QIODevice.ReadOnly)
            self.sink = QtMultimedia.QAudioSink(out, self.fmt, self)
            self.sink.setBufferSize(RATE * CHANNELS * 2 // 10)       # 100 ms: low latency
            self.sink.setVolume(self.volume)
            self.sink.start(self.dev)
            self.t0 = t_start
            return True
        except Exception:
            self.stop()
            return False

    def position(self):
        """Track time that is being heard now (seconds)."""
        if self.sink is None:
            return None
        played = self.sink.processedUSecs() / 1e6
        queued = (self.sink.bufferSize() - self.sink.bytesFree()) / (RATE * CHANNELS * 2.0)
        return track_time(self.t0, max(0.0, played - max(0.0, queued)), getattr(self, "loop", None))

    def suspend(self):
        if self.sink is not None and self.sink.state() == QtMultimedia.QAudio.ActiveState:
            self.sink.suspend()

    def resume(self):
        if self.sink is not None and self.sink.state() == QtMultimedia.QAudio.SuspendedState:
            self.sink.resume()

    def suspended(self):
        return self.sink is not None and self.sink.state() == QtMultimedia.QAudio.SuspendedState

    def set_volume(self, v):
        self.volume = v
        if self.sink is not None:
            self.sink.setVolume(v)

    def stop(self):
        if self.sink is not None:
            try:
                self.sink.stop()
            except Exception:
                pass
            self.sink.deleteLater()
        self.sink = None
        if self.dev is not None:
            self.dev.close()
        self.dev = None


def make_player(parent=None):
    """Qt Multimedia when it has a sound device, else (on Windows) the built-in WinMM."""
    p = Player(parent)
    if p.available:
        return p
    if sys.platform == "win32":
        try:
            w = _WinMMPlayer()
            if w.available:
                return w
        except Exception:
            pass
    return p


def load_async(track, done):
    """Decode in a thread, then call done(track) (from that thread)."""
    def run():
        try:
            track.pcm = decode(track.path)
        except Exception as e:
            track.error = str(e)
        track.ready = True
        done(track)
    threading.Thread(target=run, daemon=True).start()
