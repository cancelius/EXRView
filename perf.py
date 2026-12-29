"""Performance read-out over the view: RAM (EXR View, its frame cache, the computer), CPU, GPU (NVIDIA:
load, VRAM, temperature) and disk (frames read per second, MB/s, ms per frame) – with Purge memory, as in
After Effects. Toggle: the 📊 button in the status bar or Ctrl+Shift+U."""
import gc
import os
import shutil
import subprocess
import sys
import threading
import time

from PySide6 import QtCore, QtGui, QtWidgets

try:
    import psutil
except Exception:                                   # noqa: BLE001 – the read-out then shows less
    psutil = None


def _mb(b):
    return f"{b / 1024 ** 3:.1f} GB" if b >= 1024 ** 3 else f"{b / 1024 ** 2:.0f} MB"


class _GPU:
    """NVIDIA GPU numbers from nvidia-smi, read in the background every 2 s (no stutter in the view)."""

    def __init__(self):
        self.info = None          # (load %, used MB, total MB, temp °C, name)
        self.exe = shutil.which("nvidia-smi") or (
            r"C:\Windows\System32\nvidia-smi.exe" if os.path.isfile(r"C:\Windows\System32\nvidia-smi.exe") else None)
        self.running = False

    def start(self):
        if self.running or not self.exe:
            return
        self.running = True
        threading.Thread(target=self._loop, name="perf-gpu", daemon=True).start()

    def stop(self):
        self.running = False

    def _loop(self):
        flags = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        while self.running:
            try:
                r = subprocess.run([self.exe, "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,"
                                              "name", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True, timeout=5, **flags)
                line = (r.stdout or "").strip().splitlines()[0]
                a = [x.strip() for x in line.split(",")]
                self.info = (float(a[0]), float(a[1]), float(a[2]), float(a[3]), a[4])
            except Exception:                       # noqa: BLE001
                self.info = None
            time.sleep(2.0)


class PerfPanel(QtWidgets.QFrame):
    """A small panel in the top-right corner of the view."""

    def __init__(self, main):
        super().__init__(main.viewer)
        self.main = main
        self.setObjectName("perfpanel")
        self.setStyleSheet("#perfpanel { background: rgba(20,20,22,200); border: 1px solid #444; border-radius: 6px; }"
                           "QLabel { color: #e6e6e6; font-family: Consolas, 'DejaVu Sans Mono', monospace; }")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(2)
        self.lbl = QtWidgets.QLabel()
        self.lbl.setTextFormat(QtCore.Qt.RichText)
        lay.addWidget(self.lbl)
        row = QtWidgets.QHBoxLayout()
        self.bt_purge = QtWidgets.QPushButton("Purge memory")
        self.bt_purge.setToolTip("Empty the frame cache (and the full-size paused frame), then read again from the\n"
                                 "current frame – as Edit ▸ Purge ▸ All Memory in After Effects (Ctrl+Alt+/)")
        self.bt_purge.clicked.connect(main.purge_memory)
        self.bt_purge.setCursor(QtCore.Qt.PointingHandCursor)
        row.addWidget(self.bt_purge)
        row.addStretch(1)
        bt_x = QtWidgets.QToolButton()
        bt_x.setText("✕")
        bt_x.setToolTip("Hide (Ctrl+Shift+U)")
        bt_x.clicked.connect(lambda: main.toggle_perf(False))
        row.addWidget(bt_x)
        lay.addLayout(row)
        self.gpu = _GPU()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self._last = None          # (time, bytes read, frames loaded)
        self._proc = psutil.Process() if psutil else None
        if psutil:
            psutil.cpu_percent(None)
            try:
                self._proc.cpu_percent(None)
            except Exception:                       # noqa: BLE001
                pass
        main.viewer.installEventFilter(self)
        self.hide()

    def eventFilter(self, obj, ev):
        if obj is self.main.viewer and ev.type() == QtCore.QEvent.Resize and self.isVisible():
            self.place()
        return False

    def place(self):
        self.adjustSize()
        v = self.main.viewer
        self.move(max(0, v.width() - self.width() - 12), 12)

    def set_on(self, on):
        if on:
            self.gpu.start()
            self.timer.start()
            self._last = None
            self.refresh()
            self.show()
            self.raise_()
            self.place()
        else:
            self.timer.stop()
            self.gpu.stop()
            self.hide()

    @staticmethod
    def _c(text, val, warm, hot):
        """A number in white, orange (>= warm) or red (>= hot)."""
        col = "#f06060" if val >= hot else "#f0a040" if val >= warm else "#e6e6e6"
        return f"<span style='color:{col}'><b>{text}</b></span>" if val >= warm else f"<span style='color:{col}'>{text}</span>"

    def refresh(self):
        main = self.main
        c = self._c
        rows = []
        level = 0                       # 1: getting warm / RAM low – orange, 2: dangerous – red
        used, budget, n, ms = main.cache.stats()
        if psutil:
            vm = psutil.virtual_memory()
            try:
                mine = self._proc.memory_info().rss
            except Exception:                       # noqa: BLE001
                mine = 0
            rows.append(("RAM", f"EXR View {_mb(mine)} · cache {_mb(used)} / {_mb(budget)}"))
            free = vm.available / max(1, vm.total) * 100
            level = max(level, 2 if free < 5 else 1 if free < 10 else 0)
            rows.append(("", "computer " + c(f"{vm.percent:.0f} %", 100 - free, 90, 95) + " used, "
                             + c(f"{_mb(vm.available)} free", 100 - free, 90, 95)))
            cpu = psutil.cpu_percent(None)
            try:
                me = self._proc.cpu_percent(None) / max(1, psutil.cpu_count() or 1)
            except Exception:                       # noqa: BLE001
                me = 0.0
            rows.append(("CPU", c(f"{cpu:.0f} %", cpu, 85, 97) + f"  (EXR View {me:.0f} %)"))
        else:
            rows.append(("RAM", f"cache {_mb(used)} / {_mb(budget)}  (more with psutil: run install.bat)"))
        g = self.gpu.info
        if g:
            load, um, tm, temp, name = g
            vr = um / max(1, tm) * 100
            level = max(level, 2 if temp >= 85 or vr >= 97 else 1 if temp >= 78 or vr >= 90 else 0)
            rows.append(("GPU", c(f"{load:.0f} %", load, 85, 97) + " · VRAM "
                                + c(f"{um / 1024:.1f}", vr, 90, 97) + f" / {tm / 1024:.0f} GB · "
                                + c(f"{temp:.0f} °C", temp, 78, 85)))
        elif self.gpu.exe:
            rows.append(("GPU", "<span style='color:#999'>reading…</span>"))
        else:
            rows.append(("GPU", "<span style='color:#999'>no NVIDIA GPU found</span>"))
        now = time.monotonic()
        br, cnt = main.cache.bytes_read, main.cache.loaded_count
        if self._last is not None:
            dt = max(1e-3, now - self._last[0])
            mbs = (br - self._last[1]) / dt / 1024 ** 2
            fps = (cnt - self._last[2]) / dt
            rows.append(("Disk", f"{mbs:6.0f} MB/s · {fps:4.1f} frames/s read · {ms:.0f} ms/frame"))
        else:
            rows.append(("Disk", f"{ms:.0f} ms/frame"))
        self._last = (now, br, cnt)
        rows.append(("Cache", f"{n} frame(s) in RAM"))
        html = "<table cellspacing=0 cellpadding=1>" + "".join(
            f"<tr><td style='color:#8fb8ff; padding-right:8px'><b>{k}</b></td><td>{v}</td></tr>" for k, v in rows) \
            + "</table>"
        self.lbl.setText(html)
        self._set_level(level)
        self.place()

    def _set_level(self, level):
        """The whole panel (and the 📊 button) turns orange / red when the GPU gets hot or RAM / VRAM runs out."""
        if getattr(self, "_level", None) == level:
            return
        self._level = level
        bg, bd = (("rgba(20,20,22,200)", "#444"), ("rgba(70,40,10,215)", "#f0a040"),
                  ("rgba(90,15,15,225)", "#ff5050"))[level]
        self.setStyleSheet(f"#perfpanel {{ background: {bg}; border: {1 if level == 0 else 2}px solid {bd}; "
                           "border-radius: 6px; } QLabel { color: #e6e6e6; "
                           "font-family: Consolas, 'DejaVu Sans Mono', monospace; }")
        b = getattr(self.main, "btn_perf", None)
        if b is not None:
            b.setStyleSheet("" if level == 0 else f"QToolButton {{ background: {bd}; border-radius: 3px; }}")


def purge(main):
    """Free what can be read again: the frame cache, the full-size paused frame; returns bytes freed."""
    freed = main.cache.purge()
    full = getattr(main, "_full", None)
    if full is not None:
        try:
            freed += int(full[1].nbytes)
        except Exception:                           # noqa: BLE001
            pass
        main._full = None
    main._full_want = None
    gc.collect()
    return freed
