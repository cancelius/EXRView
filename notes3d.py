"""Notes in 3D: review comments on a model – on an object, pinned to a point of the surface (with a pointer) or
on a frame of an animated model. Kept in a small file beside the model (<file>.notes3d.json), so colleagues
opening the same file see them too; a scene (.exrscene) also carries them inside."""
import datetime
import hashlib
import json
import os

import notes as notes2d          # the author helpers and the fall-back folder are the same as for frame notes

KINDS = ("object", "point", "frame")


def _side_name(path):
    stem = os.path.splitext(os.path.basename(path))[0] or "model"
    return "".join(ch if ch not in '<>:"/\\|?*' else "_" for ch in stem) + ".notes3d.json"


def file_for(path):
    """Where the notes of this model live: beside the file when its folder can be written."""
    if not path:
        return ""
    folder = os.path.dirname(os.path.abspath(path))
    side = os.path.join(folder, _side_name(path))
    if os.path.isfile(side) or os.access(folder, os.W_OK):
        return side
    h = hashlib.md5(side.lower().encode("utf-8")).hexdigest()[:12]
    return os.path.join(notes2d._fallback_dir(), h + "_" + _side_name(path))


def clean(n):
    """A note as it is kept: only known fields, sensible types."""
    k = n.get("kind", "object")
    out = {"kind": k if k in KINDS else "object", "text": str(n.get("text", "")).strip(),
           "author": str(n.get("author", "")), "time": str(n.get("time", "")), "done": bool(n.get("done", False)),
           "object": str(n.get("object", "") or "")}
    if n.get("mesh"):
        out["mesh"] = str(n["mesh"])
    if n.get("vert") is not None:
        try:
            out["vert"] = int(n["vert"])
        except (TypeError, ValueError):
            pass
    if n.get("point") is not None:
        try:
            out["point"] = [float(v) for v in list(n["point"])[:3]]
        except (TypeError, ValueError):
            pass
    if n.get("frame") is not None:
        try:
            out["frame"] = int(n["frame"])
        except (TypeError, ValueError):
            pass
    if n.get("take"):
        out["take"] = str(n["take"])
    return out


def load(path):
    p = file_for(path)
    if not p or not os.path.isfile(p):
        return None                                  # no file (a scene may still carry notes)
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        return [clean(n) for n in data.get("notes", []) if isinstance(n, dict) and n.get("text")]
    except (OSError, ValueError):
        return None


def save(path, notes):
    """Write the notes beside the model; none left: the file is removed. Returns the path or ''."""
    p = file_for(path)
    if not p:
        return ""
    try:
        if not notes:
            if os.path.isfile(p):
                os.remove(p)
            return p
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"model": os.path.basename(path), "app": "EXR View", "notes": [clean(n) for n in notes]},
                      f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
        return p
    except OSError:
        return ""


def new(kind, text, author=None, **where):
    who = notes2d.default_author() if author is None else author.strip()
    n = {"kind": kind, "text": text.strip(), "author": who,
         "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "done": False}
    n.update({k: v for k, v in where.items() if v is not None})
    return clean(n)


def where_text(n):
    if n["kind"] == "frame":
        return f"Frame {n.get('frame', '?')}" + (f" ({n['take']})" if n.get("take") else "")
    if n["kind"] == "point":
        return f"Point on {n.get('object') or 'the model'}"
    return f"Object: {n.get('object') or 'the model'}"


def as_text(model_name, notes, csv=False):
    if csv:
        import io
        import csv as _csv
        b = io.StringIO()
        w = _csv.writer(b)
        w.writerow(["Where", "Note", "Author", "Time", "Done"])
        for n in notes:
            w.writerow([where_text(n), n["text"], n["author"], n["time"], "yes" if n["done"] else ""])
        return b.getvalue()
    lines = [f"Notes – {model_name}", ""]
    for n in notes:
        mark = "[x]" if n["done"] else "[ ]"
        who = f"  ({n['author']}, {n['time']})" if n["author"] or n["time"] else ""
        text = n["text"].replace("\n", "\n" + " " * 8)
        lines.append(f"{mark} {where_text(n)}:  {text}{who}")
    return "\n".join(lines) + "\n"


def make_window(main, QtCore, QtWidgets, QtGui):
    class Notes3DWindow(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(main)
            self.setWindowTitle("Notes – 3D")
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            self.setModal(False)
            lay = QtWidgets.QVBoxLayout(self)
            head = QtWidgets.QHBoxLayout()
            self.lbl_new = QtWidgets.QLabel()
            head.addWidget(self.lbl_new)
            head.addStretch(1)
            head.addWidget(QtWidgets.QLabel("Author"))
            saved = main.settings.value("notes_author", None)
            self.ed_author = QtWidgets.QLineEdit(notes2d.default_author() if saved in (None, "") else str(saved).strip())
            self.ed_author.setPlaceholderText("your name")
            self.ed_author.setFixedWidth(160)
            self.ed_author.setToolTip("Written with each new note (remembered; empty: no author).\n"
                                      "With a note selected in the list: that note's author – changed as you type.")
            self.ed_author.textChanged.connect(self._author_edited)
            head.addWidget(self.ed_author)
            lay.addLayout(head)
            self.ed = QtWidgets.QPlainTextEdit()
            self.ed.setPlaceholderText("Write a note, e.g. 'hole under the arm' – then choose where it goes below "
                                       "(Ctrl+Enter: on a point). Select a note in the list to change its text here.")
            self.ed.setFixedHeight(64)
            self.ed.textChanged.connect(self._text_edited)
            lay.addWidget(self.ed)
            self._editing = None                           # the note being edited (its index), or None: a new one
            self._save_timer = QtCore.QTimer(self)
            self._save_timer.setSingleShot(True)
            self._save_timer.setInterval(400)
            self._save_timer.timeout.connect(self._save_edit)
            row = QtWidgets.QHBoxLayout()
            self.btn_point = QtWidgets.QPushButton("On a point…")
            self.btn_point.setToolTip("Then click the model where the note goes: it gets a pointer there and follows\n"
                                      "the object when it moves or is animated (Ctrl+Enter; Esc cancels)")
            self.btn_point.clicked.connect(lambda: self.add("point"))
            self.btn_obj = QtWidgets.QPushButton("On the selected object")
            self.btn_obj.setToolTip("A note on the whole object (select it first – in the view or the Outliner)")
            self.btn_obj.clicked.connect(lambda: self.add("object"))
            self.btn_frame = QtWidgets.QPushButton("On this frame")
            self.btn_frame.setToolTip("A note on the frame shown of the animation – a yellow mark on the timeline\n"
                                      "and the note in the corner while that frame is shown")
            self.btn_frame.clicked.connect(lambda: self.add("frame"))
            for b in (self.btn_point, self.btn_obj, self.btn_frame):
                b.setAutoDefault(False)
                row.addWidget(b)
            row.addStretch(1)
            self.lbl_edit = QtWidgets.QLabel("")
            self.lbl_edit.setStyleSheet("color:#e6c34a;")
            row.addWidget(self.lbl_edit)
            self.btn_new = QtWidgets.QPushButton("New note")
            self.btn_new.setToolTip("Stop editing the selected note and write a new one")
            self.btn_new.setAutoDefault(False)
            self.btn_new.clicked.connect(self.new_note)
            row.addWidget(self.btn_new)
            lay.addLayout(row)
            QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Return"), self.ed, lambda: self.add("point", True))
            QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Enter"), self.ed, lambda: self.add("point", True))

            top = QtWidgets.QHBoxLayout()
            self.ck_done = QtWidgets.QCheckBox("Show done")
            self.ck_done.setChecked(main.settings.value("notes3d_show_done", "true") in (True, "true"))
            self.ck_done.toggled.connect(lambda on: (main.settings.setValue("notes3d_show_done", on), self.fill(),
                                                     main.viewer.update()))
            self.ck_view = QtWidgets.QCheckBox("Show notes in the view (Alt+N)")
            self.ck_view.setChecked(main.notes3d_shown())
            self.ck_view.toggled.connect(main.set_notes3d_shown)
            top.addWidget(self.ck_done)
            top.addWidget(self.ck_view)
            top.addStretch(1)
            self.lbl_count = QtWidgets.QLabel()
            self.lbl_count.setStyleSheet("color:#999;")
            top.addWidget(self.lbl_count)
            lay.addLayout(top)

            self.table = QtWidgets.QTableWidget(0, 5)
            self.table.setHorizontalHeaderLabels(["Done", "Where", "Note", "Author", "Time"])
            self.table.verticalHeader().hide()
            self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
            self.table.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked |
                                       QtWidgets.QAbstractItemView.EditKeyPressed)
            self.table.setWordWrap(True)
            h = self.table.horizontalHeader()
            for c, mode in ((0, "fit"), (1, "fit"), (2, "stretch"), (3, "fit"), (4, "fit")):
                h.setSectionResizeMode(c, QtWidgets.QHeaderView.Stretch if mode == "stretch"
                                       else QtWidgets.QHeaderView.ResizeToContents)
            self.table.setToolTip("Click a note: its object is selected (a frame note: that frame is shown).\n"
                                  "Double-click Where: the view turns to it. Double-click the text or the author: "
                                  "edit it. Tick Done when it is fixed.")
            self.table.cellClicked.connect(self._clicked)
            self.table.cellDoubleClicked.connect(self._double_clicked)
            self.table.itemChanged.connect(self._item_changed)
            self.table.itemSelectionChanged.connect(self._selection_changed)
            lay.addWidget(self.table, 1)

            bb = QtWidgets.QHBoxLayout()
            for text, fn, tip in (("Delete", self.delete, "Delete the selected notes"),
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
            self.resize(760, 460)
            self._filling = False
            self.fill()

        def fill(self):
            self._filling = True
            notes = main.notes3d
            show_done = self.ck_done.isChecked()
            order = {"frame": 0, "object": 1, "point": 2}
            self._rows = [k for k, n in sorted(enumerate(notes), key=lambda kn: (
                order[kn[1]["kind"]], kn[1].get("frame", 0), kn[1].get("object", ""), kn[1]["time"]))
                if show_done or not n["done"]]
            self.table.setRowCount(len(self._rows))
            for r, k in enumerate(self._rows):
                n = notes[k]
                it = QtWidgets.QTableWidgetItem()
                it.setFlags(QtCore.Qt.ItemIsUserCheckable | QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
                it.setCheckState(QtCore.Qt.Checked if n["done"] else QtCore.Qt.Unchecked)
                self.table.setItem(r, 0, it)
                it = QtWidgets.QTableWidgetItem(where_text(n))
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
            if self._editing is not None:                  # the note being edited stays selected
                if self._editing in self._rows:
                    self.table.blockSignals(True)
                    self.table.selectRow(self._rows.index(self._editing))
                    self.table.blockSignals(False)
                else:
                    self._editing = None
                    self.ed.blockSignals(True)
                    self.ed.clear()
                    self.ed.blockSignals(False)
            open_n = sum(1 for n in notes if not n["done"])
            self.lbl_count.setText(f"{len(notes)} note(s), {open_n} open" if notes else "No notes yet")
            m = main.viewer.model
            self.lbl_file.setText(("Kept in: " + file_for(m.path)) if m is not None else "")
            self._filling = False
            self.state_changed()

        def state_changed(self):
            """The buttons follow the model, the selection and the frame shown."""
            m = main.viewer.model
            sel = main._selected_object_name() if m is not None else ""
            fr = main.notes3d_frame()
            editing = self._editing is not None
            pre = "Move to" if editing else "On"
            if not hasattr(self, "_tips"):
                self._tips = {b: b.toolTip() for b in (self.btn_point, self.btn_obj, self.btn_frame)}
            self.btn_point.setEnabled(m is not None)
            self.btn_obj.setEnabled(bool(sel))
            self.btn_obj.setText(f"{pre} “{sel}”" if sel else f"{pre} the selected object")
            self.btn_frame.setEnabled(fr is not None)
            self.btn_frame.setText(f"{pre} frame {fr}" if fr is not None else f"{pre} this frame")
            for b, what in ((self.btn_point, "a point you click next"), (self.btn_obj, "the selected object"),
                            (self.btn_frame, "the frame shown")):
                b.setToolTip(f"Move the selected note to {what}" if editing else self._tips[b])
            self.btn_new.setVisible(editing)
            self.lbl_edit.setText("Editing the selected note – saved as you type" if editing else "")
            self.lbl_new.setText("<b>Notes on the model</b>" if m is not None else "Open a model to write notes")
            self.btn_point.setText("Click the model… (Esc)" if main._note_pick_pending() else
                                   ("Move to a point…" if editing else "On a point…"))

        def _selection_changed(self):
            rows = sorted({i.row() for i in self.table.selectedIndexes()})
            if len(rows) == 1 and 0 <= rows[0] < len(self._rows):
                k = self._rows[rows[0]]
                if k != self._editing:
                    self._flush()
                    self._editing = k
                    self.ed.blockSignals(True)
                    self.ed.setPlainText(main.notes3d[k]["text"])
                    self.ed.blockSignals(False)
                    self._show_author(main.notes3d[k]["author"])
            elif self._editing is not None:
                self._flush()
                self._editing = None
                self.ed.blockSignals(True)
                self.ed.clear()
                self.ed.blockSignals(False)
                self._show_author(self._default_author())
            self.state_changed()

        def new_note(self):
            self._flush()
            self._editing = None
            self.table.clearSelection()
            self._show_author(self._default_author())
            self.ed.blockSignals(True)
            self.ed.clear()
            self.ed.blockSignals(False)
            self.ed.setFocus()
            self.state_changed()

        def _default_author(self):
            saved = main.settings.value("notes_author", None)
            return notes2d.default_author() if saved in (None, "") else str(saved).strip()

        def _show_author(self, text):
            self.ed_author.blockSignals(True)
            self.ed_author.setText(text)
            self.ed_author.blockSignals(False)

        def _author_edited(self, text):
            """Editing a note: its author changes; else: the author of new notes (remembered)."""
            if self._editing is not None:
                self._save_timer.start()
            else:
                main.settings.setValue("notes_author", text.strip() or " ")

        def _text_edited(self):
            if self._editing is not None:
                self._save_timer.start()

        def _flush(self):
            if self._save_timer.isActive():
                self._save_timer.stop()
                self._save_edit()

        def _save_edit(self):
            k = self._editing
            t = self.ed.toPlainText().strip()
            au = self.ed_author.text().strip()
            if k is None or not 0 <= k < len(main.notes3d):
                return
            n = main.notes3d[k]
            if (not t or n["text"] == t) and n["author"] == au:
                return
            if t:
                n["text"] = t
            n["author"] = au
            if k in self._rows:                            # the list row follows, without refilling the list
                self._filling = True
                r_ = self._rows.index(k)
                for c, v in ((2, n["text"]), (3, au)):
                    it = self.table.item(r_, c)
                    if it is not None:
                        it.setText(v)
                self.table.resizeRowsToContents()
                self._filling = False
            main.notes3d_changed(refill=False)

        def _clicked(self, r, c):
            if 0 <= r < len(self._rows) and c != 0:
                main.notes3d_goto(main.notes3d[self._rows[r]], turn=False)

        def _double_clicked(self, r, c):
            if 0 <= r < len(self._rows) and c == 1:
                main.notes3d_goto(main.notes3d[self._rows[r]], turn=True)

        def _item_changed(self, it):
            if self._filling:
                return
            r = it.row()
            if not 0 <= r < len(self._rows):
                return
            n = main.notes3d[self._rows[r]]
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
            main.notes3d_changed()

        def add(self, kind, from_key=False):
            if self._editing is not None:                  # editing a note: the buttons move it
                self._flush()
                if not from_key:
                    main.notes3d_move(self._editing, kind)
                return
            t = self.ed.toPlainText().strip()
            if not t:
                self.ed.setFocus()
                main.statusBar().showMessage("Write the note first, then choose where it goes", 3000)
                return
            if main.notes3d_add(kind, t, self.ed_author.text()):
                if kind != "point":
                    self.ed.clear()

        def note_placed(self):
            if self._editing is None:
                self.ed.clear()
            self.state_changed()

        def delete(self):
            rows = sorted({i.row() for i in self.table.selectedIndexes()})
            if not rows:
                return
            if QtWidgets.QMessageBox.question(self, "Notes", f"Delete {len(rows)} note(s)?") != \
                    QtWidgets.QMessageBox.Yes:
                return
            gone = {self._rows[r] for r in rows}
            self._flush()
            self._editing = None
            self.ed.blockSignals(True)
            self.ed.clear()
            self.ed.blockSignals(False)
            self._show_author(self._default_author())
            main.notes3d[:] = [n for k, n in enumerate(main.notes3d) if k not in gone]
            main.notes3d_changed()

        def _name(self):
            m = main.viewer.model
            return os.path.basename(m.path) if m is not None else ""

        def copy(self):
            if main.notes3d:
                QtGui.QGuiApplication.clipboard().setText(as_text(self._name(), main.notes3d))
                main.statusBar().showMessage(f"{len(main.notes3d)} note(s) copied", 3000)

        def save_as(self):
            m = main.viewer.model
            if not main.notes3d or m is None:
                return
            start = os.path.splitext(m.path)[0] + "_notes.txt"
            p, flt = QtWidgets.QFileDialog.getSaveFileName(self, "Save notes", start, "Text (*.txt);;Table (*.csv)")
            if not p:
                return
            csv = p.lower().endswith(".csv") or "csv" in flt
            try:
                with open(p, "w", encoding="utf-8-sig" if csv else "utf-8", newline="") as f:
                    f.write(as_text(self._name(), main.notes3d, csv=csv))
                main.statusBar().showMessage("Notes saved: " + p, 4000)
            except OSError as e:
                QtWidgets.QMessageBox.warning(self, "Notes", f"Could not save:\n{e}")

        def closeEvent(self, e):
            self._flush()
            main._note_pick_cancel()
            super().closeEvent(e)
            main._sync_notes3d_button()

    return Notes3DWindow()
