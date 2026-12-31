"""How the program looks: theme (darkness), an accent colour for buttons that are on, frames around
buttons and the text size. Kept in the settings and applied to the whole program at once."""
from PySide6 import QtCore, QtGui, QtWidgets

THEMES = [("dark", "Dark (as before)"), ("grey", "Dark grey (lighter)"), ("black", "Black (most contrast)")]
ACCENTS = [("blue", "Blue", "#3c8cf0"), ("orange", "Orange", "#ff9a2e"), ("green", "Green", "#3fbf6a"),
           ("teal", "Teal", "#2ec4c4"), ("purple", "Purple", "#a46cf5"), ("red", "Red", "#ff5a5a"),
           ("yellow", "Yellow", "#f0c832")]
ON_STYLES = [("fill", "Filled with the accent colour"), ("frame", "Accent frame and text"),
             ("both", "Filled + bright frame")]
SIZES = [(0, "Normal"), (1, "Larger"), (2, "Largest")]

_BASE_PT = None

# window, base (fields), button, text
_THEME_COLOURS = {
    "dark": ((45, 45, 48), (30, 30, 32), (55, 55, 58), (220, 220, 220)),
    "grey": ((62, 62, 66), (44, 44, 47), (76, 76, 80), (232, 232, 232)),
    "black": ((24, 24, 26), (12, 12, 13), (40, 40, 44), (238, 238, 238)),
}


def _get(s, key, default):
    v = s.value(key, default)
    return v if v not in (None, "") else default


def accent_colour(s):
    key = _get(s, "ui_accent", "blue")
    if str(key).startswith("#"):
        return QtGui.QColor(key)
    return QtGui.QColor(dict((k, c) for k, _n, c in ACCENTS).get(key, "#3c8cf0"))


def _arrow_file(col="#d0d0d0"):
    """A small down arrow as a PNG (style sheets need a file for it)."""
    import os
    import tempfile
    path = os.path.join(tempfile.gettempdir(), f"exrview_arrow_{col.strip('#')}.png")
    if not os.path.exists(path):
        pm = QtGui.QPixmap(10, 6)
        pm.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(col))
        p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(0, 0), QtCore.QPointF(10, 0), QtCore.QPointF(5, 6)]))
        p.end()
        pm.save(path, "PNG")
    return path.replace("\\", "/")


def _tick_file(col="#ffffff"):
    """A tick mark as a PNG for ticked boxes in the accent colour."""
    import os
    import tempfile
    path = os.path.join(tempfile.gettempdir(), f"exrview_tick_{col.strip('#')}.png")
    if not os.path.exists(path):
        pm = QtGui.QPixmap(14, 14)
        pm.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setPen(QtGui.QPen(QtGui.QColor(col), 2.2, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(3, 7.5), QtCore.QPointF(6, 10.5), QtCore.QPointF(11, 4)]))
        p.end()
        pm.save(path, "PNG")
    return path.replace("\\", "/")


def apply(app, s):
    """Palette + one style sheet for the whole program."""
    global _BASE_PT
    app.setStyle("Fusion")
    theme = _get(s, "ui_theme", "dark")
    win, base, btn, txt = _THEME_COLOURS.get(theme, _THEME_COLOURS["dark"])
    acc = accent_colour(s)
    c = QtGui.QColor
    p = QtGui.QPalette()
    p.setColor(QtGui.QPalette.Window, c(*win))
    p.setColor(QtGui.QPalette.WindowText, c(*txt))
    p.setColor(QtGui.QPalette.Base, c(*base))
    p.setColor(QtGui.QPalette.AlternateBase, c(*win))
    p.setColor(QtGui.QPalette.ToolTipBase, c(*base))
    p.setColor(QtGui.QPalette.ToolTipText, c(230, 230, 230))
    p.setColor(QtGui.QPalette.Text, c(*txt))
    p.setColor(QtGui.QPalette.Button, c(*btn))
    p.setColor(QtGui.QPalette.ButtonText, c(*txt))
    p.setColor(QtGui.QPalette.Highlight, acc.darker(115) if acc.lightness() > 150 else acc)
    p.setColor(QtGui.QPalette.HighlightedText, c(255, 255, 255))
    p.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.Text, c(120, 120, 120))
    p.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.ButtonText, c(120, 120, 120))
    app.setPalette(p)
    # text size
    f = app.font()
    if _BASE_PT is None:
        _BASE_PT = f.pointSizeF() if f.pointSizeF() > 0 else 9.0
    size = int(_get(s, "ui_size", 0))
    f.setPointSizeF(_BASE_PT * (1.0, 1.12, 1.25)[max(0, min(2, size))])
    app.setFont(f)
    # buttons that are on
    on = _get(s, "ui_on_style", "fill")
    a = acc.name()
    fill = QtGui.QColor(acc)
    fill.setAlphaF(1.0)
    fill_dark = acc.darker(165).name()
    on_txt = "#ffffff" if acc.lightness() < 170 else "#111111"
    if on == "frame":
        checked = f"background: rgba({acc.red()},{acc.green()},{acc.blue()},40); color: {a}; border: 2px solid {a};"
    elif on == "both":
        checked = f"background: {fill_dark}; color: #ffffff; border: 2px solid {acc.lighter(130).name()};"
    else:
        checked = f"background: {a}; color: {on_txt}; border: 1px solid {acc.lighter(125).name()};"
    frames = s.value("ui_frames", "true") in (True, "true")
    bline = c(*btn).lighter(150).name()
    css = [
        f"QToolButton:checked, QPushButton:checked {{ {checked} border-radius: 3px; }}",
        f"QToolButton:checked:hover, QPushButton:checked:hover {{ border-color: {acc.lighter(150).name()}; }}",
        # ticked boxes: in the toolbars always (Grade on B, Names, Colour …), everywhere else if chosen
        (("QToolBar QCheckBox::indicator:checked, QCheckBox::indicator:checked" if _get(s, "ui_tint_boxes", "false")
          in (True, "true") else "QToolBar QCheckBox::indicator:checked")
         + f" {{ background: {a}; border: 1px solid {acc.lighter(130).name()}; border-radius: 2px; "
           f"image: url({_tick_file(on_txt)}); width: 13px; height: 13px; }}"),
    ]
    # tabs: every tab styled (styling only the chosen one made the others look like raised buttons, so the wrong
    # tab looked active). Chosen: accent fill, bright text, thick accent line. Others: flat and dim. (No bold: Qt sizes tabs with the normal font, bold text got cut.)
    tdim = c(*txt).darker(150).name()
    tbg = c(*btn).darker(125).name()
    css += [f"QTabBar::tab {{ background: {tbg}; color: {tdim}; border: 1px solid {bline}; border-bottom: 3px solid "
            f"transparent; border-top-left-radius: 3px; border-top-right-radius: 3px; padding: 4px 14px; "
            f"margin-right: 2px; }}",
            f"QTabBar::tab:selected {{ background: {a}; color: {on_txt}; border-color: {acc.lighter(125).name()}; "
            f"border-bottom: 3px solid {acc.lighter(140).name()}; }}",
            f"QTabBar::tab:hover:!selected {{ color: {c(*txt).name()}; border-color: {acc.lighter(110).name()}; }}",
            "QTabBar::tab:disabled { color: #666666; }"]
    arrow = _arrow_file("#%02x%02x%02x" % tuple(txt))
    css += [f"QToolButton::menu-indicator {{ image: url({arrow}); subcontrol-origin: padding; "
            "subcontrol-position: bottom right; width: 8px; height: 5px; }",
            f"QToolButton::menu-arrow {{ image: url({arrow}); width: 8px; height: 5px; }}",
            f"QToolButton::menu-button {{ border-left: 1px solid {bline}; width: 14px; }}"]
    if frames:
        css += [f"QToolBar QToolButton {{ border: 1px solid {bline}; border-radius: 3px; padding: 1px 4px; }}",
                f"QToolBar QToolButton[popupMode=\"1\"] {{ padding-right: 16px; }}",
                f"QToolBar QToolButton:hover {{ border-color: {acc.name()}; }}",
                f"QComboBox {{ border: 1px solid {bline}; border-radius: 3px; padding: 1px 18px 1px 6px; "
                f"background: {c(*btn).name()}; }}",
                f"QComboBox:hover {{ border-color: {acc.name()}; }}",
                "QComboBox::drop-down { border: none; width: 16px; }",
                f"QComboBox::down-arrow {{ image: url({arrow}); width: 8px; height: 5px; }}",
                f"QComboBox QAbstractItemView {{ background: {c(*base).name()}; "
                f"selection-background-color: {acc.name()}; }}"]
        # the frame must not hide the checked look
        css += [f"QToolBar QToolButton:checked {{ {checked} border-radius: 3px; }}"]
    # a choice box that is not on its normal setting (Stereo: one eye) looks like a button that is on
    css += [f"QComboBox[on=\"true\"] {{ {checked} border-radius: 3px; padding: 1px 18px 1px 6px; }}"]
    app.setStyleSheet("\n".join(x for x in css if x))


def add_controls(form, main, first=()):
    """The Appearance rows for a settings dialog (form layout); changes apply at once.
    first: (label, widget) rows of that dialog that belong here too (e.g. the 3D background), shown first."""
    s = main.settings
    app = QtWidgets.QApplication.instance()

    def combo(items, key, default):
        cb = QtWidgets.QComboBox()
        for k, label in items:
            cb.addItem(label, k)
        i = cb.findData(_get(s, key, default))
        cb.setCurrentIndex(max(0, i))
        cb.currentIndexChanged.connect(lambda _i: (s.setValue(key, cb.currentData()), apply(app, s)))
        return cb

    hdr = QtWidgets.QLabel("<b>Appearance</b>")
    form.addRow(hdr)
    for label, w in first:
        form.addRow(label, w)
    cb_theme = combo(THEMES, "ui_theme", "dark")
    form.addRow("Theme", cb_theme)
    cb_acc = QtWidgets.QComboBox()

    def swatch(col):
        pm = QtGui.QPixmap(14, 14)
        pm.fill(QtGui.QColor(col))
        return QtGui.QIcon(pm)
    for k, label, col in ACCENTS:
        cb_acc.addItem(swatch(col), label, k)
    cb_acc.addItem("Your own colour…", "custom")
    cur = _get(s, "ui_accent", "blue")
    if str(cur).startswith("#"):
        cb_acc.insertItem(cb_acc.count() - 1, swatch(cur), f"Own: {cur}", cur)
    cb_acc.setCurrentIndex(max(0, cb_acc.findData(cur)))

    def acc_changed(_i):
        k = cb_acc.currentData()
        if k == "custom":
            col = QtWidgets.QColorDialog.getColor(accent_colour(s), main, "Accent colour")
            if not col.isValid():
                cb_acc.blockSignals(True)
                cb_acc.setCurrentIndex(max(0, cb_acc.findData(_get(s, "ui_accent", "blue"))))
                cb_acc.blockSignals(False)
                return
            k = col.name()
            j = cb_acc.findData(k)
            if j < 0:
                cb_acc.blockSignals(True)
                cb_acc.insertItem(cb_acc.count() - 1, swatch(k), f"Own: {k}", k)
                cb_acc.setCurrentIndex(cb_acc.findData(k))
                cb_acc.blockSignals(False)
        s.setValue("ui_accent", k)
        apply(app, s)
    cb_acc.currentIndexChanged.connect(acc_changed)
    form.addRow("Accent colour", cb_acc)
    cb_on = combo(ON_STYLES, "ui_on_style", "fill")
    form.addRow("Buttons that are on", cb_on)
    ck = QtWidgets.QCheckBox("Frames around the toolbar buttons and lists")
    ck.setChecked(s.value("ui_frames", "true") in (True, "true"))
    ck.toggled.connect(lambda on: (s.setValue("ui_frames", on), apply(app, s)))
    form.addRow("", ck)
    ck2 = QtWidgets.QCheckBox("Ticked boxes in the accent colour")
    ck2.setChecked(s.value("ui_tint_boxes", "false") in (True, "true"))
    ck2.toggled.connect(lambda on: (s.setValue("ui_tint_boxes", on), apply(app, s)))
    form.addRow("", ck2)
    cb_size = combo(SIZES, "ui_size", 0)
    form.addRow("Text size", cb_size)
    b = QtWidgets.QPushButton("Back to the default look")

    def reset():
        for k in ("ui_theme", "ui_accent", "ui_on_style", "ui_frames", "ui_tint_boxes", "ui_size"):
            s.remove(k)
        apply(app, s)
        for w, val in ((cb_theme, "dark"), (cb_acc, "blue"), (cb_on, "fill"), (cb_size, 0)):
            w.blockSignals(True)                         # the choices show the default again
            w.setCurrentIndex(max(0, w.findData(val)))
            w.blockSignals(False)
        for w, val in ((ck, True), (ck2, False)):
            w.blockSignals(True)
            w.setChecked(val)
            w.blockSignals(False)
        main.statusBar().showMessage("Appearance: back to the default look", 4000)
    b.clicked.connect(reset)
    form.addRow("", b)
