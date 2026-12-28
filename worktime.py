"""Work time: how long you have worked in EXR View on each sequence and model. The time goes on only while
EXR View is in front and you use it (mouse, keys – or playback); after a few idle minutes it stops. It is kept
per file / sequence, so opening it again – a day or a month later – carries on from there. Items can be put
into projects; the list can be saved as CSV (e.g. for an invoice)."""
import csv
import json
import os
import re
import time

from PySide6 import QtCore, QtGui, QtWidgets


def _fmt(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _store_path():
    base = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.GenericDataLocation) or os.path.expanduser("~")
    d = os.path.join(base, "ExrView")                  # Windows: %LOCALAPPDATA%\ExrView
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "worktime.json")


class Tracker(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        s = main.settings
        self.path = _store_path()
        self.items = {}
        self._load()
        self.enabled = s.value("wt_on", "true") in (True, "true")
        self.idle_min = int(s.value("wt_idle", 5))
        self.last_act = time.monotonic()
        self.session = 0
        self.key = None
        self._dirty = 0
        QtWidgets.QApplication.instance().installEventFilter(self)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    # ---- storage
    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self.items = json.load(f).get("items", {})
        except Exception:                           # noqa: BLE001 – none yet / unreadable: start empty
            self.items = {}

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "items": self.items}, f, indent=1, ensure_ascii=False)
            os.replace(tmp, self.path)
            self._dirty = 0
        except Exception:                           # noqa: BLE001
            pass

    # ---- what is open
    def current(self):
        """(key, name, path, kind) of what is open, or None."""
        m = self.main
        model = m.viewer.model
        if model is not None and getattr(model, "path", None):
            p = os.path.abspath(model.path)
            return os.path.normcase(p), os.path.basename(p), p, "3D model"
        seq = getattr(m, "seq", None)
        if seq is not None and getattr(seq, "paths", None):
            p0 = os.path.abspath(seq.paths[0])
            d, b = os.path.split(p0)
            if len(seq.paths) > 1:
                b = re.sub(r"(\d+)(?=\.[^.]+$)", lambda mm: "#" * len(mm.group(1)), b)
            kind = "sequence" if len(seq.paths) > 1 else ("video" if getattr(seq, "video", None) else "picture")
            full = os.path.join(d, b)
            return os.path.normcase(full), b, full, kind
        return None

    # ---- counting
    def eventFilter(self, obj, ev):
        if ev.type() in (QtCore.QEvent.MouseMove, QtCore.QEvent.MouseButtonPress, QtCore.QEvent.KeyPress,
                         QtCore.QEvent.Wheel):
            self.last_act = time.monotonic()
        return False

    def _busy(self):
        """Playback counts as work (reviewing), even without touching the mouse."""
        m = self.main
        ab = getattr(m, "anim_bar", None)
        return bool(getattr(m, "playing", 0)) or bool(ab is not None and ab.timer.isActive())

    def counting(self):
        if not self.enabled:
            return False
        app = QtWidgets.QApplication.instance()
        front = app.applicationState() == QtCore.Qt.ApplicationActive
        recent = time.monotonic() - self.last_act < self.idle_min * 60
        return front and (recent or self._busy())

    def _tick(self):
        cur = self.current()
        if cur is None:
            self.key = None
            self.changed.emit()
            return
        key, name, path, kind = cur
        if key != self.key:
            self.key = key
            self.session = 0
            it = self.items.setdefault(key, {"name": name, "path": path, "kind": kind, "seconds": 0,
                                             "first": time.strftime("%Y-%m-%d %H:%M"), "project": ""})
            it["last"] = time.strftime("%Y-%m-%d %H:%M")
            self._dirty += 1
        if self.counting():
            it = self.items[key]
            it["seconds"] = int(it.get("seconds", 0)) + 1
            it["last"] = time.strftime("%Y-%m-%d %H:%M")
            self.session += 1
            self._dirty += 1
        if self._dirty >= 30:
            self.save()
        self.changed.emit()

    def seconds(self, key=None):
        it = self.items.get(key or self.key or "")
        return int(it.get("seconds", 0)) if it else 0

    def project_total(self, project):
        return sum(int(i.get("seconds", 0)) for i in self.items.values() if (i.get("project") or "") == project)


class TimeLabel(QtWidgets.QToolButton):
    """⏱ in the status bar: the time of what is open; click: the list."""

    def __init__(self, main, tr):
        super().__init__(main)
        self.main, self.tr = main, tr
        self.setAutoRaise(True)
        self.clicked.connect(lambda: show(main))
        tr.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        tr = self.tr
        if tr.key is None:
            self.setText("⏱ –")
            self.setToolTip("Work time: open a sequence or a model (click: the list)")
            return
        on = tr.counting()
        it = tr.items.get(tr.key, {})
        proj = it.get("project") or ""
        self.setText(f"⏱ {_fmt(tr.seconds())}" + ("" if on else "  ❚❚"))
        self.setStyleSheet("" if on else "color:#999;")
        self.setToolTip(f"Work time on {it.get('name', '')}: {_fmt(tr.seconds())} in all, {_fmt(tr.session)} now"
                        + (f"\nProject {proj}: {_fmt(tr.project_total(proj))}" if proj else "")
                        + ("\nPaused – " + ("counting is off" if not tr.enabled else
                                           f"no mouse / keys for {tr.idle_min} min, or EXR View is not in front")
                           if not on else "")
                        + "\nClick: all items, projects, CSV")


class WorkTimeDialog(QtWidgets.QDialog):
    COLS = ["Project", "Name", "Time", "Last", "Kind", "Folder"]

    def __init__(self, main, tr):
        super().__init__(main)
        self.main, self.tr = main, tr
        self.setWindowTitle("Work time")
        lay = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        self.ck_on = QtWidgets.QCheckBox("Count work time")
        self.ck_on.setChecked(tr.enabled)
        self.ck_on.toggled.connect(self._on)
        top.addWidget(self.ck_on)
        top.addSpacing(16)
        top.addWidget(QtWidgets.QLabel("Stop after"))
        self.sp_idle = QtWidgets.QSpinBox()
        self.sp_idle.setRange(1, 60)
        self.sp_idle.setSuffix(" min")
        self.sp_idle.setValue(tr.idle_min)
        self.sp_idle.setToolTip("No mouse or keys for this long (and nothing playing): the time stops")
        self.sp_idle.valueChanged.connect(self._idle)
        top.addWidget(self.sp_idle)
        top.addWidget(QtWidgets.QLabel("without mouse / keys"))
        top.addStretch(1)
        self.ed_find = QtWidgets.QLineEdit()
        self.ed_find.setPlaceholderText("Filter…")
        self.ed_find.textChanged.connect(self.fill)
        top.addWidget(self.ed_find)
        lay.addLayout(top)
        self.tab = QtWidgets.QTableWidget(0, len(self.COLS))
        self.tab.setHorizontalHeaderLabels(self.COLS)
        self.tab.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tab.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tab.setSortingEnabled(True)
        self.tab.verticalHeader().hide()
        self.tab.horizontalHeader().setStretchLastSection(True)
        self.tab.itemDoubleClicked.connect(lambda *_: self.set_project())
        lay.addWidget(self.tab, 1)
        self.lb_tot = QtWidgets.QLabel()
        self.lb_tot.setWordWrap(True)
        self.lb_tot.setStyleSheet("color:#bbb;")
        lay.addWidget(self.lb_tot)
        bb = QtWidgets.QHBoxLayout()
        for txt, fn, tip in (("Project…", self.set_project, "Put the selected items into a project (double-click too)"),
                             ("Reset time", self.reset, "Set the time of the selected items back to 0"),
                             ("Remove", self.remove, "Take the selected items off the list"),
                             ("Save CSV…", self.export_csv, "The list (or the selected items) as a CSV for a spreadsheet")):
            b = QtWidgets.QPushButton(txt)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            bb.addWidget(b)
        bb.addStretch(1)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        bb.addWidget(close)
        lay.addLayout(bb)
        self.resize(860, 460)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.fill)
        self.timer.start()
        self.fill()

    def _on(self, on):
        self.tr.enabled = bool(on)
        self.main.settings.setValue("wt_on", bool(on))
        self.tr.changed.emit()

    def _idle(self, v):
        self.tr.idle_min = int(v)
        self.main.settings.setValue("wt_idle", int(v))

    def _keys(self):
        return [self.tab.item(r.row(), 1).data(QtCore.Qt.UserRole) for r in self.tab.selectionModel().selectedRows()]

    def fill(self):
        tr = self.tr
        keep = set(self._keys()) if self.tab.rowCount() else set()
        flt = self.ed_find.text().strip().lower()
        rows = [(k, i) for k, i in tr.items.items()
                if not flt or flt in (i.get("name", "") + " " + i.get("project", "") + " " + i.get("path", "")).lower()]
        self.tab.setSortingEnabled(False)
        self.tab.setRowCount(len(rows))
        for r, (k, i) in enumerate(rows):
            sec = int(i.get("seconds", 0))
            vals = [i.get("project", ""), i.get("name", ""), _fmt(sec), i.get("last", ""), i.get("kind", ""),
                    os.path.dirname(i.get("path", ""))]
            for c, v in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(v)
                if c == 1:
                    it.setData(QtCore.Qt.UserRole, k)
                    it.setToolTip(i.get("path", ""))
                if c == 2:
                    it.setData(QtCore.Qt.UserRole + 1, sec)
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                if k == tr.key:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.tab.setItem(r, c, it)
            if k in keep:
                self.tab.selectRow(r)
        self.tab.setSortingEnabled(True)
        self.tab.resizeColumnsToContents()
        projects = {}
        for i in tr.items.values():
            projects.setdefault(i.get("project") or "", 0)
            projects[i.get("project") or ""] += int(i.get("seconds", 0))
        total = sum(projects.values())
        parts = [f"<b>{p}</b> {_fmt(s)}" for p, s in sorted(projects.items()) if p]
        self.lb_tot.setText(f"All: <b>{_fmt(total)}</b>" + ("  ·  " + "  ·  ".join(parts) if parts else "")
                            + ("  ·  without a project " + _fmt(projects.get("", 0)) if parts and projects.get("") else "")
                            + f"<br>Kept in {tr.path}")

    def set_project(self):
        keys = self._keys()
        if not keys:
            return
        names = sorted({i.get("project") for i in self.tr.items.values() if i.get("project")})
        cur = self.tr.items[keys[0]].get("project", "")
        name, ok = QtWidgets.QInputDialog.getItem(self, "Project", f"Project for {len(keys)} item(s) "
                                                  "(type a new name, or leave empty for none):",
                                                  [cur] + [n for n in names if n != cur], 0, True)
        if not ok:
            return
        for k in keys:
            self.tr.items[k]["project"] = name.strip()
        self.tr.save()
        self.fill()

    def reset(self):
        keys = self._keys()
        if not keys or QtWidgets.QMessageBox.question(self, "Work time", f"Set the time of {len(keys)} item(s) "
                                                      "back to 0?") != QtWidgets.QMessageBox.Yes:
            return
        for k in keys:
            self.tr.items[k]["seconds"] = 0
        self.tr.save()
        self.fill()

    def remove(self):
        keys = self._keys()
        if not keys or QtWidgets.QMessageBox.question(self, "Work time", f"Take {len(keys)} item(s) off the list "
                                                      "(their time is lost)?") != QtWidgets.QMessageBox.Yes:
            return
        for k in keys:
            if k != self.tr.key:
                self.tr.items.pop(k, None)
            else:
                self.tr.items[k]["seconds"] = 0
        self.tr.save()
        self.fill()

    def export_csv(self):
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save work time", os.path.join(
            os.path.expanduser("~"), "EXRView_work_time.csv"), "CSV (*.csv)")
        if not p:
            return
        keys = self._keys() or list(self.tr.items.keys())
        with open(p, "w", newline="", encoding="utf-8-sig") as f:      # BOM: Excel opens the letters right
            w = csv.writer(f, delimiter=";")
            w.writerow(["Project", "Name", "Hours", "Time", "First", "Last", "Kind", "Path"])
            for k in keys:
                i = self.tr.items[k]
                sec = int(i.get("seconds", 0))
                w.writerow([i.get("project", ""), i.get("name", ""), f"{sec / 3600:.2f}".replace(".", ","), _fmt(sec),
                            i.get("first", ""), i.get("last", ""), i.get("kind", ""), i.get("path", "")])
        self.main.statusBar().showMessage(f"Saved {p}", 5000)


def show(main):
    d = getattr(main, "_wt_dlg", None)
    if d is None:
        d = main._wt_dlg = WorkTimeDialog(main, main.worktime)
    d.fill()
    d.show()
    d.raise_()
