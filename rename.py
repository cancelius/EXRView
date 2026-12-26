"""
EXR View - renaming the frames of a sequence (or one file): new name, find / replace,
prefix / suffix, separator, case and frame renumbering, with a preview, Undo, an option to
write renamed copies instead, and updating of the links EXR View keeps (attached sound,
remembered look, Open Recent, session files).
"""
import json
import os
import re
import shutil
import time

from PySide6 import QtCore, QtGui, QtWidgets

import core

SEPS = "._-"
BAD_CHARS = set('<>:"/\\|?*')
SEP_CHOICES = [("Keep", None), ("Dot   name.0001", "."), ("Underscore   name_0001", "_"),
               ("Dash   name-0001", "-"), ("None   name0001", "")]
CASES = [("Keep", "keep"), ("lower case", "lower"), ("UPPER CASE", "upper")]
NUM_MODES = [("Keep the frame numbers", "keep"),
             ("Shift: the first frame gets a new number (gaps are kept)", "shift"),
             ("Renumber in order with a step (gaps are closed)", "renumber")]


# ---------------------------------------------------------------- names
def split_name(path, numbered=True):
    """name parts: base, sep, digits (str or None), tail, ext.  shot_v2.0012_beauty.exr ->
    base 'shot_v2', sep '.', digits '0012', tail '_beauty', ext '.exr'."""
    stem, ext = os.path.splitext(os.path.basename(path))
    m = core._SEQ_RE.match(stem) if numbered else None
    if not m:
        return {"base": stem, "sep": "", "digits": None, "tail": "", "ext": ext}
    prefix, digits, tail = m.groups()
    base = prefix.rstrip(SEPS)
    return {"base": base, "sep": prefix[len(base):], "digits": digits, "tail": tail, "ext": ext}


class Options:
    def __init__(self):
        self.name = None           # new base name (None: keep)
        self.find = ""
        self.replace = ""
        self.match_case = False
        self.add_before = ""
        self.add_after = ""
        self.sep = None            # None: keep
        self.case = "keep"
        self.num_mode = "keep"     # keep / shift / renumber
        self.start = 1
        self.step = 1
        self.pad = 0               # 0: keep the width of each number


def _sub(text, o):
    if not o.find:
        return text
    flags = 0 if o.match_case else re.IGNORECASE
    return re.sub(re.escape(o.find), lambda _m: o.replace, text, flags=flags)


def _case(text, c):
    return text.lower() if c == "lower" else text.upper() if c == "upper" else text


def new_names(paths, frames, o, numbered=True):
    """New file names (no folder) for paths, in the same order."""
    parts = [split_name(p, numbered) for p in paths]
    first = frames[0] if frames else 0
    out = []
    for k, (p, f) in enumerate(zip(parts, frames)):
        base = o.name if o.name is not None else p["base"]
        base = o.add_before + _sub(base, o) + o.add_after
        tail = _sub(p["tail"], o)
        if p["digits"] is None:
            out.append(_case(base + tail, o.case) + p["ext"])
            continue
        if o.num_mode == "keep":
            n = int(p["digits"])
        elif o.num_mode == "shift":
            n = o.start + (f - first)
        else:
            n = o.start + k * o.step
        if o.num_mode == "keep" and o.pad == 0:
            digits = p["digits"]
        else:
            w = o.pad or len(p["digits"])
            digits = f"{n:0{w}d}" if n >= 0 else f"-{-n:0{w}d}"
        sep = p["sep"] if o.sep is None else o.sep
        if not base:
            sep = ""
        out.append(_case(base + sep, o.case) + digits + _case(tail, o.case) + p["ext"])
    return out


def plan(paths, frames, o, out_dir=None, numbered=True):
    """[(old path, new path, problem or '')] and a list of general problems."""
    names = new_names(paths, frames, o, numbered)
    folder_of = (lambda p: out_dir) if out_dir else os.path.dirname
    rows = []
    olds = {os.path.normcase(os.path.abspath(p)) for p in paths}
    seen = {}
    for p, n in zip(paths, names):
        q = os.path.join(folder_of(p), n)
        prob = ""
        stem = os.path.splitext(n)[0]
        if not stem.strip():
            prob = "empty name"
        elif any(c in BAD_CHARS for c in n):
            prob = "characters not allowed in file names: " + "".join(sorted({c for c in n if c in BAD_CHARS}))
        elif n.endswith((" ", ".")):
            prob = "a name cannot end with a space or a dot"
        key = os.path.normcase(os.path.abspath(q))
        if not prob:
            if key in seen:
                prob = f"same new name as {os.path.basename(seen[key])}"
            elif os.path.exists(q) and (out_dir or key not in olds):
                prob = "a file with this name already exists"
        seen.setdefault(key, p)
        rows.append((p, q, prob))
    return rows


# ---------------------------------------------------------------- doing it
def _retry(fn, *a):
    for k in range(6):
        try:
            return fn(*a)
        except PermissionError:
            if k == 5:
                raise
            time.sleep(0.15 * (k + 1))      # a loader thread may still have the file open


def rename_files(pairs, progress=None):
    """Rename [(old, new)] in place, safely also when names overlap (shift by +1 ...).
    All or nothing: on an error everything done so far is put back. Returns the pairs done."""
    pairs = [(a, b) for a, b in pairs if a != b]
    tag = f".~exrv{os.getpid()}_{int(time.time())}"
    stage1, stage2 = [], []
    try:
        for k, (a, b) in enumerate(pairs):            # 1: everything to a temporary name
            t = a + tag
            _retry(os.rename, a, t)
            stage1.append((a, t))
            if progress:
                progress(k, 2 * len(pairs))
        for k, (a, b) in enumerate(pairs):            # 2: temporary name to the new name
            t = a + tag
            if os.path.exists(b) and os.path.normcase(b) != os.path.normcase(a):
                raise FileExistsError(f"{os.path.basename(b)} already exists")
            _retry(os.rename, t, b)
            stage2.append((t, b, a))
            if progress:
                progress(len(pairs) + k, 2 * len(pairs))
    except Exception:
        for t, b, a in reversed(stage2):
            try:
                os.rename(b, t)
            except OSError:
                pass
        for a, t in reversed(stage1):
            try:
                os.rename(t, a)
            except OSError:
                pass
        raise
    return pairs


def copy_files(pairs, progress=None, cancelled=None):
    done = []
    for k, (a, b) in enumerate(pairs):
        if cancelled and cancelled():
            break
        os.makedirs(os.path.dirname(b), exist_ok=True)
        tmp = b + ".part"
        shutil.copy2(a, tmp)
        os.replace(tmp, b)
        done.append((a, b))
        if progress:
            progress(k, len(pairs))
    return done


def update_sessions(folders, extra_files, mapping, frame_map):
    """Point .exrv session files at the new names. mapping: normcased old path -> new path.
    Returns the session files changed."""
    files = set()
    for d in folders:
        try:
            for n in os.listdir(d):
                if n.lower().endswith(".exrv"):
                    files.add(os.path.join(d, n))
        except OSError:
            pass
    files.update(p for p in extra_files if p and p.lower().endswith(".exrv") and os.path.isfile(p))
    changed = []
    for sp in files:
        try:
            with open(sp, "r", encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            continue
        base = os.path.dirname(os.path.abspath(sp))
        dirty = False
        for key in ("a", "b"):
            r = d.get(key)
            if not isinstance(r, dict):
                continue
            cands = [r.get("path")]
            if r.get("rel"):
                cands.append(os.path.normpath(os.path.join(base, r["rel"])))
            hit = None
            for c in cands:
                if c and os.path.normcase(os.path.abspath(c)) in mapping:
                    hit = os.path.normcase(os.path.abspath(c))
                    break
            if hit is None:
                continue
            new = mapping[hit]
            r["path"] = new
            try:
                r["rel"] = os.path.relpath(new, base)
            except ValueError:
                r["rel"] = None
            if key == "a" and "frame" in r and r["frame"] in frame_map:
                r["frame"] = frame_map[r["frame"]]
            dirty = True
        if dirty:
            try:
                with open(sp, "w", encoding="utf-8") as f:
                    json.dump(d, f, indent=2)
                changed.append(sp)
            except OSError:
                pass
    return changed


# ---------------------------------------------------------------- dialog
class RenameDialog(QtWidgets.QDialog):
    PREVIEW_MAX = 3000

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        seq = main.seq
        self.seq = seq
        self.setWindowTitle("Rename files")
        self.setMinimumSize(760, 640)
        self.video = seq.video is not None
        self.cur_path = seq.paths[main.cur]
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)

        # what
        ww = QtWidgets.QWidget()
        wl = QtWidgets.QVBoxLayout(ww)
        wl.setContentsMargins(0, 0, 0, 0)
        can_seq = not seq.is_folder and not self.video and len(seq) > 1
        self.r_seq = QtWidgets.QRadioButton(f"All {len(seq)} frames of the sequence  ({seq.label})")
        self.r_one = QtWidgets.QRadioButton(f"Only this file  ({os.path.basename(self.cur_path)})")
        self.can_seq = can_seq
        self.r_seq.setVisible(can_seq)
        (self.r_seq if can_seq else self.r_one).setChecked(True)
        wl.addWidget(self.r_seq)
        wl.addWidget(self.r_one)
        form.addRow("Rename", ww)

        # name
        parts = split_name(self.cur_path, not self.video)
        self.ed_name = QtWidgets.QLineEdit(parts["base"])
        self.ed_name.setToolTip("The name before the frame number. Leave it as it is to keep it.")
        form.addRow("Name", self.ed_name)
        fr = QtWidgets.QHBoxLayout()
        self.ed_find = QtWidgets.QLineEdit()
        self.ed_find.setPlaceholderText("text to find")
        self.ed_repl = QtWidgets.QLineEdit()
        self.ed_repl.setPlaceholderText("replace with (empty: remove)")
        self.ck_case = QtWidgets.QCheckBox("Match case")
        fr.addWidget(self.ed_find, 1)
        fr.addWidget(QtWidgets.QLabel("→"))
        fr.addWidget(self.ed_repl, 1)
        fr.addWidget(self.ck_case)
        form.addRow("Find / replace", fr)
        ar = QtWidgets.QHBoxLayout()
        self.ed_before = QtWidgets.QLineEdit()
        self.ed_before.setPlaceholderText("e.g. proj_")
        self.ed_after = QtWidgets.QLineEdit()
        self.ed_after.setPlaceholderText("e.g. _v02")
        ar.addWidget(QtWidgets.QLabel("before"))
        ar.addWidget(self.ed_before, 1)
        ar.addWidget(QtWidgets.QLabel("  after (before the number)"))
        ar.addWidget(self.ed_after, 1)
        form.addRow("Add", ar)
        sr = QtWidgets.QHBoxLayout()
        self.cb_sep = QtWidgets.QComboBox()
        for n, v in SEP_CHOICES:
            self.cb_sep.addItem(n, v)
        if parts["digits"] is not None:
            self.cb_sep.setItemText(0, f"Keep ({parts['sep'] or 'none'})")
        self.cb_case = QtWidgets.QComboBox()
        for n, v in CASES:
            self.cb_case.addItem(n, v)
        sr.addWidget(self.cb_sep)
        sr.addWidget(QtWidgets.QLabel("   Case"))
        sr.addWidget(self.cb_case)
        sr.addStretch(1)
        self.lbl_sep = QtWidgets.QLabel("Separator")
        form.addRow(self.lbl_sep, sr)

        # numbers
        self.num_box = QtWidgets.QWidget()
        nl = QtWidgets.QGridLayout(self.num_box)
        nl.setContentsMargins(0, 0, 0, 0)
        self.cb_num = QtWidgets.QComboBox()
        for n, v in NUM_MODES:
            self.cb_num.addItem(n, v)
        self.sp_start = QtWidgets.QSpinBox()
        self.sp_start.setRange(0, 10 ** 8)
        self.sp_start.setValue(1001 if seq.frames[0] != 1001 else 1)
        self.sp_step = QtWidgets.QSpinBox()
        self.sp_step.setRange(1, 1000)
        self.cb_pad = QtWidgets.QComboBox()
        self.cb_pad.addItem(f"Keep ({len(parts['digits'])} digits)" if parts["digits"] else "Keep", 0)
        for k in range(1, 9):
            self.cb_pad.addItem(f"{k} digit{'s' if k > 1 else ''}  ({'0' * (k - 1)}1)", k)
        nl.addWidget(self.cb_num, 0, 0, 1, 6)
        self.lbl_start = QtWidgets.QLabel("First frame")
        nl.addWidget(self.lbl_start, 1, 0)
        nl.addWidget(self.sp_start, 1, 1)
        self.lbl_step = QtWidgets.QLabel("  Step")
        nl.addWidget(self.lbl_step, 1, 2)
        nl.addWidget(self.sp_step, 1, 3)
        nl.addWidget(QtWidgets.QLabel("  Digits"), 1, 4)
        nl.addWidget(self.cb_pad, 1, 5)
        nl.setColumnStretch(6, 1)
        self.lbl_num = QtWidgets.QLabel("Frame numbers")
        form.addRow(self.lbl_num, self.num_box)
        has_num = parts["digits"] is not None
        self.num_box.setVisible(has_num)
        self.lbl_num.setVisible(has_num)
        self.lbl_sep.setVisible(has_num)
        self.cb_sep.setVisible(has_num)

        # result
        rw = QtWidgets.QWidget()
        rl = QtWidgets.QGridLayout(rw)
        rl.setContentsMargins(0, 0, 0, 0)
        self.r_inplace = QtWidgets.QRadioButton("Rename the files")
        self.r_copy = QtWidgets.QRadioButton("Write renamed copies to")
        self.r_inplace.setChecked(True)
        self.ed_out = QtWidgets.QLineEdit(os.path.join(os.path.dirname(self.cur_path), "renamed"))
        b = QtWidgets.QPushButton("Browse…")
        b.clicked.connect(self._browse)
        rl.addWidget(self.r_inplace, 0, 0, 1, 3)
        rl.addWidget(self.r_copy, 1, 0)
        rl.addWidget(self.ed_out, 1, 1)
        rl.addWidget(b, 1, 2)
        rl.setColumnStretch(1, 1)
        self.ck_open_copy = QtWidgets.QCheckBox("Open the copies afterwards")
        rl.addWidget(self.ck_open_copy, 2, 1, 1, 2)
        form.addRow("Result", rw)
        self.ck_links = QtWidgets.QCheckBox("Update the attached sound, remembered look, Open Recent "
                                            "and session files (.exrv) next to the files")
        self.ck_links.setChecked(main.settings.value("ren_links", "true") in (True, "true"))
        form.addRow("", self.ck_links)

        # preview
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["Now", "New name", ""])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.Interactive)
        self.tree.setColumnWidth(0, 300)
        self.tree.setColumnWidth(1, 300)
        lay.addWidget(self.tree, 1)
        self.lbl = QtWidgets.QLabel()
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl)
        bb = QtWidgets.QDialogButtonBox()
        self.btn_ok = bb.addButton("Rename", QtWidgets.QDialogButtonBox.AcceptRole)
        bb.addButton(QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        for w in (self.ed_name, self.ed_find, self.ed_repl, self.ed_before, self.ed_after, self.ed_out):
            w.textChanged.connect(self._update)
        for w in (self.cb_sep, self.cb_case, self.cb_num, self.cb_pad):
            w.currentIndexChanged.connect(self._update)
        for w in (self.sp_start, self.sp_step):
            w.valueChanged.connect(self._update)
        for w in (self.ck_case, self.r_seq, self.r_copy):
            w.toggled.connect(self._update)
        self.rows = []
        self._update()

    # ------------------------------------------------------------
    def _browse(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Write the copies to", self.ed_out.text())
        if d:
            self.ed_out.setText(d)
            self.r_copy.setChecked(True)

    def selection(self):
        """(paths, frames) to rename."""
        seq = self.seq
        if self.r_seq.isChecked() and self.can_seq:
            return list(seq.paths), list(seq.frames)
        i = self.main.cur
        return [self.cur_path], [seq.frames[i] if not seq.is_folder else 0]

    def options(self):
        o = Options()
        parts = split_name(self.cur_path, not self.video)
        name = self.ed_name.text()
        o.name = None if name == parts["base"] else name
        o.find, o.replace, o.match_case = self.ed_find.text(), self.ed_repl.text(), self.ck_case.isChecked()
        o.add_before, o.add_after = self.ed_before.text(), self.ed_after.text()
        o.sep = self.cb_sep.currentData()
        o.case = self.cb_case.currentData()
        o.num_mode = self.cb_num.currentData()
        o.start, o.step, o.pad = self.sp_start.value(), self.sp_step.value(), self.cb_pad.currentData()
        return o

    def out_dir(self):
        return self.ed_out.text().strip() if self.r_copy.isChecked() else None

    def _update(self, *_):
        mode = self.cb_num.currentData()
        for w in (self.sp_start, self.lbl_start):
            w.setEnabled(mode != "keep")
        for w in (self.sp_step, self.lbl_step):
            w.setEnabled(mode == "renumber")
        self.ed_out.setEnabled(self.r_copy.isChecked())
        self.ck_open_copy.setEnabled(self.r_copy.isChecked())
        self.ck_links.setEnabled(not self.r_copy.isChecked())
        paths, frames = self.selection()
        if self.r_copy.isChecked() and not self.out_dir():
            self.rows = []
            self.tree.clear()
            self.lbl.setText("Choose a folder for the copies.")
            self.btn_ok.setEnabled(False)
            return
        self.rows = plan(paths, frames, self.options(), self.out_dir(), numbered=not self.video)
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        red = QtGui.QBrush(QtGui.QColor(235, 90, 80))
        grey = QtGui.QBrush(QtGui.QColor(140, 140, 140))
        items = []
        for a, b, prob in self.rows[:self.PREVIEW_MAX]:
            it = QtWidgets.QTreeWidgetItem([os.path.basename(a), os.path.basename(b), prob])
            if prob:
                for c in range(3):
                    it.setForeground(c, red)
            elif os.path.basename(a) == os.path.basename(b) and not self.r_copy.isChecked():
                it.setForeground(1, grey)
            items.append(it)
        self.tree.addTopLevelItems(items)
        self.tree.setUpdatesEnabled(True)
        bad = [r for r in self.rows if r[2]]
        changed = [r for r in self.rows if os.path.basename(r[0]) != os.path.basename(r[1])]
        n = len(self.rows)
        if self.r_copy.isChecked():
            msg = f"{n} file(s) will be copied to {self.out_dir()} with the new names; the originals stay as they are."
            ok = n > 0
        else:
            msg = f"{len(changed)} of {n} file(s) will be renamed."
            ok = bool(changed)
            if changed and len(self.rows) > 1:
                msg += f"   {self._label(self.rows[0][0], self.rows[-1][0])}  →  {self._label(self.rows[0][1], self.rows[-1][1])}"
        if len(self.rows) > self.PREVIEW_MAX:
            msg += f"\n(the list shows the first {self.PREVIEW_MAX})"
        if bad:
            msg += f"\n⚠ {len(bad)} problem(s) – shown in red. Change the settings to fix them."
            ok = False
        self.lbl.setText(msg)
        self.lbl.setStyleSheet("color:#e6aa3c;" if bad else "color:#aaa;")
        self.btn_ok.setText("Copy" if self.r_copy.isChecked() else "Rename")
        self.btn_ok.setEnabled(ok)

    @staticmethod
    def _label(first, last):
        a, b = os.path.basename(first), os.path.basename(last)
        return a if a == b else f"{a} … {b}"


def run_rename(main):
    if main.seq is None or main.viewer.model is not None:
        QtWidgets.QMessageBox.information(main, "Rename files", "Open an image sequence or a file first.")
        return
    dlg = RenameDialog(main)
    if dlg.exec() != QtWidgets.QDialog.Accepted or not dlg.rows:
        return
    main.settings.setValue("ren_links", dlg.ck_links.isChecked())
    pairs = [(a, b) for a, b, _ in dlg.rows]
    frames = dlg.selection()[1]
    new_frames = []
    for (a, b), f in zip(pairs, frames):
        p = split_name(b, not dlg.video)
        new_frames.append(int(p["digits"]) if p["digits"] is not None and not dlg.seq.is_folder else f)
    if dlg.r_copy.isChecked():
        _do_copy(main, pairs, dlg.ck_open_copy.isChecked())
        return
    main.apply_rename(pairs, dict(zip(frames, new_frames)), dlg.ck_links.isChecked(), undo=False)


def _do_copy(main, pairs, open_after):
    prog = QtWidgets.QProgressDialog("Copying…", "Cancel", 0, len(pairs), main)
    prog.setWindowModality(QtCore.Qt.WindowModal)
    prog.setMinimumDuration(300)

    def step(k, n):
        prog.setValue(k)
        QtWidgets.QApplication.processEvents()
    try:
        done = copy_files(pairs, step, prog.wasCanceled)
    except Exception as e:
        prog.close()
        QtWidgets.QMessageBox.warning(main, "Rename files", f"Copying stopped:\n{e}")
        return
    prog.setValue(len(pairs))
    main.statusBar().showMessage(f"{len(done)} renamed copies written to {os.path.dirname(pairs[0][1])}", 8000)
    if open_after and done:
        main.open_path(done[0][1])
