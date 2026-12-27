"""Notes on frames: review comments kept in a small file next to the sequence, so colleagues opening the same
sequence see them too.  <sequence name>.notes.json beside the frames (or in the app's own folder when the render
folder cannot be written)."""
import datetime
import getpass
import hashlib
import json
import os

YELLOW = "#ffd84a"


def _base_name(seq):
    label = getattr(seq, "label", "") or os.path.basename(seq.paths[0])
    stem = label
    for ext in (".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".dpx", ".bmp", ".mp4", ".mov"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
            break
    stem = stem.replace("#", "").replace("*", "").strip("._ -") or "sequence"
    return "".join(ch if ch not in '<>:"/\\|?' else "_" for ch in stem) + ".notes.json"


def _fallback_dir():
    from PySide6 import QtCore
    d = os.path.join(QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.AppDataLocation), "notes")
    os.makedirs(d, exist_ok=True)
    return d


def file_for(seq):
    """Where the notes of this sequence live: beside the frames when possible."""
    folder = os.path.dirname(seq.paths[0])
    side = os.path.join(folder, _base_name(seq))
    if os.path.isfile(side) or os.access(folder, os.W_OK):
        return side
    h = hashlib.md5(side.lower().encode("utf-8")).hexdigest()[:12]
    return os.path.join(_fallback_dir(), h + "_" + _base_name(seq))


def load_shapes(seq):
    """The drawn shapes (rectangles, ellipses, arrows, texts) kept in the same file."""
    if seq is None or not getattr(seq, "paths", None):
        return []
    try:
        with open(file_for(seq), encoding="utf-8") as f:
            data = json.load(f)
        return [dict(s) for s in data.get("shapes", []) if isinstance(s, dict) and "type" in s]
    except (OSError, ValueError):
        return []


def load(seq):
    if seq is None or not getattr(seq, "paths", None):
        return []
    for p in (file_for(seq),):
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            out = []
            for n in data.get("notes", []):
                if "frame" in n and "text" in n:
                    out.append({"frame": int(n["frame"]), "text": str(n["text"]), "author": str(n.get("author", "")),
                                "time": str(n.get("time", "")), "done": bool(n.get("done", False))})
            return out
        except (OSError, ValueError):
            pass
    return []


def save(seq, notes, shapes=None):
    """Write the notes (and shapes); nothing left: the file is removed. Returns the path or '' on failure."""
    if seq is None:
        return ""
    p = file_for(seq)
    if shapes is None:
        shapes = load_shapes(seq)
    try:
        if not notes and not shapes:
            if os.path.isfile(p):
                os.remove(p)
            return p
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"sequence": getattr(seq, "label", ""), "app": "EXR View",
                       "notes": sorted(notes, key=lambda n: (n["frame"], n["time"])),
                       "shapes": shapes}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
        return p
    except OSError:
        return ""


def default_author():
    try:
        return getpass.getuser()
    except Exception:                                   # noqa: BLE001
        return ""


def new(frame, text, author=None):
    who = default_author() if author is None else author.strip()
    return {"frame": int(frame), "text": text.strip(), "author": who,
            "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "done": False}


def as_text(seq, notes, csv=False):
    rows = sorted(notes, key=lambda n: (n["frame"], n["time"]))
    if csv:
        import io
        import csv as _csv
        b = io.StringIO()
        w = _csv.writer(b)
        w.writerow(["Frame", "Note", "Author", "Time", "Done"])
        for n in rows:
            w.writerow([n["frame"], n["text"], n["author"], n["time"], "yes" if n["done"] else ""])
        return b.getvalue()
    lines = [f"Notes – {getattr(seq, 'label', '')}", ""]
    for n in rows:
        mark = "[x]" if n["done"] else "[ ]"
        who = f"  ({n['author']}, {n['time']})" if n["author"] or n["time"] else ""
        text = n["text"].replace("\n", "\n" + " " * 12)
        lines.append(f"{mark} {n['frame']:>6}  {text}{who}")
    return "\n".join(lines) + "\n"


def make_window(main, QtCore, QtWidgets, QtGui):
    class NotesWindow(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(main)
            self.setWindowTitle("Notes")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            self.setModal(False)
            lay = QtWidgets.QVBoxLayout(self)
            head = QtWidgets.QHBoxLayout()
            self.lbl_new = QtWidgets.QLabel()
            head.addWidget(self.lbl_new)
            head.addStretch(1)
            head.addWidget(QtWidgets.QLabel("Author"))
            saved = main.settings.value("notes_author", None)
            self.ed_author = QtWidgets.QLineEdit(default_author() if saved in (None, "") else str(saved).strip())
            self.ed_author.setPlaceholderText("your name")
            self.ed_author.setFixedWidth(160)
            self.ed_author.setToolTip("Written with each new note – your name, initials or anything you like\n"
                                      "(remembered; empty: no author). Old notes: double-click their Author to change it.")
            self.ed_author.textChanged.connect(lambda s_: main.settings.setValue("notes_author", s_.strip() or " "))
            head.addWidget(self.ed_author)
            lay.addLayout(head)
            row = QtWidgets.QHBoxLayout()
            self.ed = QtWidgets.QPlainTextEdit()
            self.ed.setPlaceholderText("Write a note for this frame, e.g. 'shadow flickers on the left wall' – "
                                       "Ctrl+Enter adds it")
            self.ed.setFixedHeight(64)
            row.addWidget(self.ed, 1)
            self.btn_add = QtWidgets.QPushButton("Add note")
            self.btn_add.setToolTip("Add the note to the frame on screen (Ctrl+Enter)")
            self.btn_add.clicked.connect(self.add)
            row.addWidget(self.btn_add)
            lay.addLayout(row)
            QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Return"), self.ed, self.add)
            QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Enter"), self.ed, self.add)

            top = QtWidgets.QHBoxLayout()
            self.ck_done = QtWidgets.QCheckBox("Show done")
            self.ck_done.setChecked(main.settings.value("notes_show_done", "true") in (True, "true"))
            self.ck_done.toggled.connect(lambda on: (main.settings.setValue("notes_show_done", on), self.fill()))
            self.ck_pic = QtWidgets.QCheckBox("Show notes (timeline and picture – the Notes button, Alt+N)")
            self.ck_pic.setChecked(main.notes_shown())
            self.ck_pic.toggled.connect(main.set_notes_shown)
            top.addWidget(self.ck_done)
            top.addWidget(self.ck_pic)
            top.addStretch(1)
            self.lbl_count = QtWidgets.QLabel()
            self.lbl_count.setStyleSheet("color:#999;")
            top.addWidget(self.lbl_count)
            lay.addLayout(top)

            self.table = QtWidgets.QTableWidget(0, 5)
            self.table.setHorizontalHeaderLabels(["Done", "Frame", "Note", "Author", "Time"])
            self.table.verticalHeader().hide()
            self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
            self.table.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked |
                                       QtWidgets.QAbstractItemView.EditKeyPressed)
            self.table.setWordWrap(True)
            h = self.table.horizontalHeader()
            h.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
            h.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
            h.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
            h.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
            h.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
            self.table.setToolTip("Click a note: go to its frame. Double-click the text or the author: edit it.\n"
                                  "Tick Done when it is fixed.")
            self.table.cellClicked.connect(self._clicked)
            self.table.itemChanged.connect(self._item_changed)
            lay.addWidget(self.table, 1)

            bb = QtWidgets.QHBoxLayout()
            for text, fn, tip in (("◀ Previous", lambda: main.jump_note(-1), "Previous note (Alt+Shift+←)"),
                                  ("Next ▶", lambda: main.jump_note(1), "Next note (Alt+Shift+→)"),
                                  ("Delete", self.delete, "Delete the selected notes"),
                                  ("Copy all", self.copy, "Copy all notes as text – paste into a mail or chat"),
                                  ("Save…", self.save_as, "Save the notes as a text file (.txt) or a table (.csv)")):
                b = QtWidgets.QPushButton(text)
                b.setToolTip(tip)
                b.setAutoDefault(False)
                b.clicked.connect(fn)
                bb.addWidget(b)
            bb.addStretch(1)
            self.lbl_file = QtWidgets.QLabel()
            self.lbl_file.setStyleSheet("color:#888;")
            self.lbl_file.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            lay.addLayout(bb)
            lay.addWidget(self.lbl_file)
            self.resize(720, 460)
            self._filling = False
            self.fill()

        # ---- list ----
        def fill(self):
            self._filling = True
            seq = main.seq
            notes = main.notes
            show_done = self.ck_done.isChecked()
            self._rows = [k for k, n in sorted(enumerate(notes), key=lambda kn: (kn[1]["frame"], kn[1]["time"]))
                          if show_done or not n["done"]]
            self.table.setRowCount(len(self._rows))
            for r, k in enumerate(self._rows):
                n = notes[k]
                it = QtWidgets.QTableWidgetItem()
                it.setFlags(QtCore.Qt.ItemIsUserCheckable | QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
                it.setCheckState(QtCore.Qt.Checked if n["done"] else QtCore.Qt.Unchecked)
                self.table.setItem(r, 0, it)
                it = QtWidgets.QTableWidgetItem(str(n["frame"]))
                it.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
                self.table.setItem(r, 1, it)
                it = QtWidgets.QTableWidgetItem(n["text"])
                if n["done"]:
                    f = it.font()
                    f.setStrikeOut(True)
                    it.setFont(f)
                    it.setForeground(QtGui.QColor(140, 140, 140))
                self.table.setItem(r, 2, it)
                for c, key in ((3, "author"), (4, "time")):
                    it = QtWidgets.QTableWidgetItem(n[key])
                    if c == 4:
                        it.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
                    it.setForeground(QtGui.QColor(150, 150, 150))
                    self.table.setItem(r, c, it)
            self.table.resizeRowsToContents()
            open_n = sum(1 for n in notes if not n["done"])
            self.lbl_count.setText(f"{len(notes)} note(s), {open_n} open" if notes else "No notes yet")
            self.lbl_file.setText(("Kept in: " + file_for(seq)) if seq is not None else "")
            self._filling = False
            self.frame_changed()

        def frame_changed(self):
            seq = main.seq
            if seq is None:
                self.lbl_new.setText("Open a sequence to write notes")
                self.btn_add.setEnabled(False)
                return
            fr = seq.frames[main.cur]
            k = sum(1 for n in main.notes if n["frame"] == fr)
            self.lbl_new.setText(f"<b>Frame {fr}</b>" + (f"  –  {k} note(s) here" if k else ""))
            self.btn_add.setEnabled(True)
            if not self._filling:                         # the notes of this frame selected in the list
                self.table.blockSignals(True)
                self.table.clearSelection()
                for r, kk in enumerate(self._rows):
                    if main.notes[kk]["frame"] == fr:
                        self.table.selectionModel().select(
                            self.table.model().index(r, 0),
                            QtCore.QItemSelectionModel.Select | QtCore.QItemSelectionModel.Rows)
                self.table.blockSignals(False)

        def _clicked(self, r, c):
            if 0 <= r < len(self._rows) and c != 0:
                main.goto_frame_number(main.notes[self._rows[r]]["frame"])

        def _item_changed(self, it):
            if self._filling:
                return
            r = it.row()
            if not 0 <= r < len(self._rows):
                return
            n = main.notes[self._rows[r]]
            if it.column() == 0:
                n["done"] = it.checkState() == QtCore.Qt.Checked
            elif it.column() == 2:
                t = it.text().strip()
                if not t:
                    return
                n["text"] = t
            elif it.column() == 3:
                n["author"] = it.text().strip()
            else:
                return
            main.notes_changed()

        # ---- actions ----
        def add(self):
            t = self.ed.toPlainText().strip()
            if not t or main.seq is None:
                return
            main.notes.append(new(main.seq.frames[main.cur], t, self.ed_author.text()))
            self.ed.clear()
            main.notes_changed()

        def delete(self):
            rows = sorted({i.row() for i in self.table.selectedIndexes()})
            if not rows:
                return
            if QtWidgets.QMessageBox.question(self, "Notes", f"Delete {len(rows)} note(s)?") != \
                    QtWidgets.QMessageBox.Yes:
                return
            gone = {self._rows[r] for r in rows}
            main.notes[:] = [n for k, n in enumerate(main.notes) if k not in gone]
            main.notes_changed()

        def copy(self):
            if main.notes:
                QtGui.QGuiApplication.clipboard().setText(as_text(main.seq, main.notes))
                main.statusBar().showMessage(f"{len(main.notes)} note(s) copied", 3000)

        def save_as(self):
            if not main.notes:
                return
            seq = main.seq
            start = os.path.join(os.path.dirname(seq.paths[0]), _base_name(seq).replace(".notes.json", "_notes.txt"))
            p, flt = QtWidgets.QFileDialog.getSaveFileName(self, "Save notes", start, "Text (*.txt);;Table (*.csv)")
            if not p:
                return
            csv = p.lower().endswith(".csv") or "csv" in flt
            try:
                with open(p, "w", encoding="utf-8-sig" if csv else "utf-8", newline="") as f:
                    f.write(as_text(seq, main.notes, csv=csv))
                main.statusBar().showMessage("Notes saved: " + p, 4000)
            except OSError as e:
                QtWidgets.QMessageBox.warning(self, "Notes", f"Could not save:\n{e}")

    return NotesWindow()
