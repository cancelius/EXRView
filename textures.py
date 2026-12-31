"""The Textures window (3D): every material with its maps – found, embedded, or missing – and ways to
fix them: look for the missing ones in a folder, find a model's pictures by their names, or set a
picture for a map by hand (Choose… or drag it onto the row). The result shows at once and goes into
exports (FBX / glTF / USD copy or embed the maps that are shown)."""
import os

from PySide6 import QtCore, QtGui, QtWidgets

import model3d

ROLE = QtCore.Qt.UserRole


def _src(img):
    s = model3d.texture_source(img)
    return s


class TexTree(QtWidgets.QTreeWidget):
    fileDropped = QtCore.Signal(object, str)        # item, path

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            it = self.itemAt(e.position().toPoint())
            if it is not None:
                self.setCurrentItem(it)
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        it = self.itemAt(e.position().toPoint())
        if urls and it is not None:
            self.fileDropped.emit(it, urls[0])
            e.acceptProposedAction()


class TexturesDialog(QtWidgets.QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.model = main.viewer.model
        self.setWindowTitle("Textures")
        self.resize(760, 520)
        lay = QtWidgets.QVBoxLayout(self)
        self.lb_top = QtWidgets.QLabel()
        self.lb_top.setWordWrap(True)
        lay.addWidget(self.lb_top)
        self.tree = TexTree()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Material / map", "State", "File"])
        self.tree.setColumnWidth(0, 210)
        self.tree.setColumnWidth(1, 170)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.tree.fileDropped.connect(self._dropped)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self.choose(it))
        self.tree.currentItemChanged.connect(lambda *_: self._buttons())
        lay.addWidget(self.tree, 1)
        hint = QtWidgets.QLabel("Drag a picture from Explorer onto a row to use it for that map. Double-click a row "
                                "(or Choose…) to pick a file.")
        hint.setStyleSheet("color:#999;")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        row = QtWidgets.QHBoxLayout()
        self.bt_look = QtWidgets.QPushButton("Look in folder…")
        self.bt_look.setToolTip("Look for the missing pictures in a folder and its subfolders (by file name, any\n"
                                "picture format); the folder is remembered for the next models")
        self.bt_look.clicked.connect(self.look_in_folder)
        self.bt_guess = QtWidgets.QPushButton("Find by name…")
        self.bt_guess.setToolTip("Give each material the pictures of a folder by their names: …_BaseColor, _Albedo,\n"
                                 "_Normal, _Roughness, _Metallic, _AO, _ORM, _Emissive, _Height … – for models whose\n"
                                 "file does not name its textures (OBJ without .mtl, downloads, AI models)")
        self.bt_guess.clicked.connect(self.find_by_name)
        self.bt_choose = QtWidgets.QPushButton("Choose…")
        self.bt_choose.clicked.connect(lambda: self.choose(self.tree.currentItem()))
        self.bt_add = QtWidgets.QToolButton()
        self.bt_add.setText("Add map ▾")
        self.bt_add.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        m = QtWidgets.QMenu(self.bt_add)
        for n in model3d.MAP_ORDER:
            m.addAction(n).triggered.connect(lambda _=False, n=n: self.add_map(n))
        self.bt_add.setMenu(m)
        self.bt_add.setToolTip("Give the selected material a map it does not have yet")
        self.bt_remove = QtWidgets.QPushButton("Remove")
        self.bt_remove.setToolTip("Take this map off the material (the file stays where it is)")
        self.bt_remove.clicked.connect(self.remove)
        self.bt_adjust = QtWidgets.QPushButton("Adjust…")
        self.bt_adjust.setToolTip("Brightness, contrast, levels, saturation, hue, tint … of the selected map – also\n"
                                  "baked ones; the original is kept (Reset), exports write the adjusted one")
        self.bt_adjust.clicked.connect(self.adjust)
        self.bt_make = QtWidgets.QPushButton("Make PBR maps…")
        self.bt_make.setToolTip("Normal, Height, Occlusion and Roughness guessed from the Base colour (no AI) –\n"
                                "for models that come with a colour texture only (AI models, scans …)")
        self.bt_make.clicked.connect(lambda: (self.close(), self.main.show_pbrgen()))
        for w in (self.bt_look, self.bt_guess, self.bt_choose, self.bt_add, self.bt_remove, self.bt_adjust, self.bt_make):
            row.addWidget(w)
        row.addStretch(1)
        lay.addLayout(row)
        self.lb_status = QtWidgets.QLabel()
        self.lb_status.setWordWrap(True)
        self.lb_status.setStyleSheet("color:#999;")
        self.lb_status.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        lay.addWidget(self.lb_status)
        br = QtWidgets.QHBoxLayout()
        br.addStretch(1)
        b = QtWidgets.QPushButton("Close")
        b.clicked.connect(self.close)
        br.addWidget(b)
        lay.addLayout(br)
        self.fill()

    # ---- list
    def fill(self):
        self.tree.clear()
        n_missing = 0
        for mi, mat in enumerate(self.model.materials):
            top = QtWidgets.QTreeWidgetItem([mat.name or f"material {mi}", "", ""])
            top.setData(0, ROLE, (mi, None))
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            self.tree.addTopLevelItem(top)
            names = [n for n in model3d.MAP_ORDER if n in mat.maps or n in mat.missing]
            names += sorted(set(mat.maps) - set(model3d.MAP_ORDER))
            if not names:
                top.setText(1, "no textures")
                top.setForeground(1, QtGui.QColor(150, 150, 155))
            for n in names:
                ch = QtWidgets.QTreeWidgetItem([n, "", ""])
                ch.setData(0, ROLE, (mi, n))
                img = mat.maps.get(n)
                if img is not None:
                    src = _src(img)
                    how = mat.found_by.get(n)
                    st = "✓ " + (how if how else ("file" if src else "embedded in the model"))
                    ch.setText(1, st)
                    ch.setForeground(1, QtGui.QColor(120, 210, 130) if not how else QtGui.QColor(230, 200, 110))
                    if (mi, n) in (getattr(self.model, "tex_adjust", None) or {}):
                        ch.setText(1, st + "  · adjusted")
                    ch.setText(2, src or f"{img.shape[1]} × {img.shape[0]}")
                    ch.setToolTip(2, src or "")
                else:
                    n_missing += 1
                    ch.setText(1, "✗ missing")
                    ch.setForeground(1, QtGui.QColor(235, 110, 100))
                    ch.setText(2, mat.missing.get(n, ""))
                    ch.setToolTip(2, "The model asks for: " + mat.missing.get(n, ""))
                top.addChild(ch)
            top.setExpanded(True)
        nm = len(self.model.materials)
        self.lb_top.setText(f"{nm} material(s), {self.model.n_textures} picture(s) in use"
                            + (f" – <span style='color:#eb6e64'>{n_missing} missing</span>" if n_missing else ""))
        self._buttons()

    def _buttons(self):
        it = self.tree.currentItem()
        d = it.data(0, ROLE) if it is not None else None
        self.bt_choose.setEnabled(bool(d and d[1]))
        self.bt_remove.setEnabled(bool(d and d[1] and d[1] in self.model.materials[d[0]].maps))
        self.bt_adjust.setEnabled(bool(d and d[1] and self.model.materials[d[0]].maps.get(d[1]) is not None))
        self.bt_add.setEnabled(d is not None)

    # ---- changing maps
    def _set(self, mi, name, path, how=None):
        img = model3d._load_image_file(path)
        if img is None:
            self.lb_status.setText(f"Could not read {path}")
            return False
        mat = self.model.materials[mi]
        mat.maps[name] = img
        mat.missing.pop(name, None)
        (getattr(self.model, "tex_adjust", None) or {}).pop((mi, name), None)
        mat.found_by[name] = how or "set by you"
        if name == "Base colour":
            mat.texture = img
            mat.texture_name = os.path.basename(path)
            if max(mat.color) < 0.05:
                mat.color = (1.0, 1.0, 1.0)
        return True

    def _changed(self, msg):
        self.model.edited = True
        self.main.textures_changed()
        self.fill()
        self.lb_status.setText(msg)

    def choose(self, it):
        d = it.data(0, ROLE) if it is not None else None
        if not d or not d[1]:
            return
        mi, name = d
        start = self.main.settings.value("tex_dir", "") or os.path.dirname(self.model.path)
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, f"{name} for {self.model.materials[mi].name}", start,
            "Pictures (" + " ".join("*" + e for e in model3d.IMAGE_EXTS) + ");;All files (*)")
        if path and self._set(mi, name, path):
            self.main.settings.setValue("tex_dir", os.path.dirname(path))
            self._changed(f"{name} of {self.model.materials[mi].name}: {os.path.basename(path)}")

    def _dropped(self, it, path):
        d = it.data(0, ROLE)
        if not d:
            return
        mi, name = d
        if name is None:                               # dropped on a material: the map by the file's name
            name = model3d.map_kind_of(path) or "Base colour"
        if self._set(mi, name, path):
            self._changed(f"{name} of {self.model.materials[mi].name}: {os.path.basename(path)}")

    def add_map(self, name):
        it = self.tree.currentItem()
        d = it.data(0, ROLE) if it is not None else None
        if not d:
            return
        mi = d[0]
        start = self.main.settings.value("tex_dir", "") or os.path.dirname(self.model.path)
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, f"{name} for {self.model.materials[mi].name}", start,
            "Pictures (" + " ".join("*" + e for e in model3d.IMAGE_EXTS) + ");;All files (*)")
        if path and self._set(mi, name, path):
            self.main.settings.setValue("tex_dir", os.path.dirname(path))
            self._changed(f"{name} of {self.model.materials[mi].name}: {os.path.basename(path)}")

    def adjust(self):
        it = self.tree.currentItem()
        d = it.data(0, ROLE) if it is not None else None
        if not d or not d[1]:
            return
        import texadjust
        texadjust.show(self.main, d[0], d[1])

    def remove(self):
        it = self.tree.currentItem()
        d = it.data(0, ROLE) if it is not None else None
        if not d or not d[1]:
            return
        mi, name = d
        mat = self.model.materials[mi]
        mat.maps.pop(name, None)
        mat.found_by.pop(name, None)
        (getattr(self.model, "tex_adjust", None) or {}).pop((mi, name), None)
        if name == "Base colour":
            mat.texture = None
        self._changed(f"{name} taken off {mat.name}")

    def look_in_folder(self):
        start = self.main.settings.value("tex_dir", "") or os.path.dirname(self.model.path)
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Look for the missing pictures in", start)
        if not folder:
            return
        self.main.settings.setValue("tex_dir", folder)
        remember(self.main.settings, folder)
        model3d.forget_texture_index()
        found, still = [], []
        for mi, mat in enumerate(self.model.materials):
            for name, ref in list(mat.missing.items()):
                stem = os.path.splitext(os.path.basename(ref.replace("\\", "/")))[0].lower()
                hits = model3d._image_index(folder, depth=6).get(stem)
                if hits and self._set(mi, name, sorted(hits, key=len)[0], "in a folder you chose"):
                    found.append(f"{mat.name}: {name}")
                else:
                    still.append(f"{mat.name}: {name}")
        if found:
            self._changed(f"Found {len(found)}: " + ", ".join(found[:6]) + (" …" if len(found) > 6 else "")
                          + (f".  Still missing {len(still)}." if still else "."))
        else:
            self.lb_status.setText("None of the missing pictures are in that folder." if still else
                                   "Nothing is missing.")

    def find_by_name(self):
        start = os.path.dirname(self.model.path)
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Find the textures by name in", start)
        if not folder:
            return
        model3d.forget_texture_index()
        stem = os.path.splitext(os.path.basename(self.model.path))[0]
        plan = []
        for mi, mat in enumerate(self.model.materials):
            names = [mat.name, stem] if len(self.model.materials) > 1 else [mat.name, stem, ""]
            got = model3d.guess_maps(folder, [n for n in names if n is not None], depth=3)
            for kind, path in got.items():
                if kind not in mat.maps:
                    plan.append((mi, kind, path))
        if not plan:
            self.lb_status.setText("No pictures with map names (…_BaseColor, _Normal, _Roughness …) for these "
                                   "materials in that folder – set them by hand (Choose… or drag a file).")
            return
        text = "\n".join(f"{self.model.materials[mi].name}:  {kind}  ←  {os.path.basename(p)}" for mi, kind, p in plan)
        b = QtWidgets.QMessageBox.question(self, "Find by name", "Use these pictures?\n\n" + text)
        if b != QtWidgets.QMessageBox.Yes:
            return
        done = sum(1 for mi, kind, p in plan if self._set(mi, kind, p, "by its name"))
        self._changed(f"Set {done} map(s) by name.")


def remember(settings, folder):
    """Folders the user showed are searched for missing textures of later models too (at most 8)."""
    dirs = [d for d in str(settings.value("tex_search_dirs", "")).split("|") if d]
    if folder in dirs:
        dirs.remove(folder)
    dirs.insert(0, folder)
    dirs = dirs[:8]
    settings.setValue("tex_search_dirs", "|".join(dirs))
    model3d.EXTRA_TEXTURE_DIRS[:] = dirs


def load_search_dirs(settings):
    model3d.EXTRA_TEXTURE_DIRS[:] = [d for d in str(settings.value("tex_search_dirs", "")).split("|")
                                     if d and os.path.isdir(d)]


def show(main):
    if main.viewer.model is None:
        QtWidgets.QMessageBox.information(main, "Textures", "Open a 3D model first.")
        return
    main.lod_back_to_base()
    dlg = getattr(main, "_tex_dlg", None)
    if dlg is not None:
        dlg.close()
    main._tex_dlg = TexturesDialog(main)
    main._tex_dlg.show()
