"""Transport buttons drawn by the program (⏮ ◀| ◀ ▶ |▶ ⏭ ⏸).

The same characters as text look different on every computer: Windows draws ⏮ / ⏭ as blue emoji and
◀ / ▶ small and ragged. Drawn shapes look the same everywhere and stay sharp at any display scale."""
from PySide6 import QtCore, QtGui, QtWidgets

COLOUR = "#d4d4d8"
SIZE = 16                                   # logical pixels

_cache = {}


def _tri(p, x0, x1, cy, h):
    """A filled triangle from x0 (base) to x1 (tip), centred on cy."""
    path = QtGui.QPainterPath()
    path.moveTo(x0, cy - h)
    path.lineTo(x1, cy)
    path.lineTo(x0, cy + h)
    path.closeSubpath()
    p.drawPath(path)


def _draw(p, name):
    s = SIZE
    cy = s / 2
    if name == "play":
        _tri(p, 4.0, 13.0, cy, 5.5)
    elif name == "rev":
        _tri(p, 12.0, 3.0, cy, 5.5)
    elif name == "pause":
        p.drawRoundedRect(QtCore.QRectF(4.0, 2.5, 3.0, 11.0), 0.8, 0.8)
        p.drawRoundedRect(QtCore.QRectF(9.0, 2.5, 3.0, 11.0), 0.8, 0.8)
    elif name == "prev":                    # |◀ one frame back
        p.drawRect(QtCore.QRectF(3.0, 3.0, 2.0, 10.0))
        _tri(p, 13.0, 6.0, cy, 5.0)
    elif name == "next":                    # ▶| one frame on
        _tri(p, 3.0, 10.0, cy, 5.0)
        p.drawRect(QtCore.QRectF(11.0, 3.0, 2.0, 10.0))
    elif name == "first":                   # |◀◀ to the start
        p.drawRect(QtCore.QRectF(1.5, 3.5, 2.0, 9.0))
        _tri(p, 9.0, 4.0, cy, 4.5)
        _tri(p, 14.5, 9.5, cy, 4.5)
    elif name == "last":                    # ▶▶| to the end
        _tri(p, 1.5, 6.5, cy, 4.5)
        _tri(p, 7.0, 12.0, cy, 4.5)
        p.drawRect(QtCore.QRectF(12.5, 3.5, 2.0, 9.0))


def icon(name, colour=COLOUR):
    key = (name, colour)
    if key in _cache:
        return _cache[key]
    ic = QtGui.QIcon()
    for scale in (1, 1.25, 1.5, 2, 3):
        px = QtGui.QPixmap(int(SIZE * scale), int(SIZE * scale))
        px.setDevicePixelRatio(scale)
        px.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(px)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(colour))
        _draw(p, name)
        p.end()
        ic.addPixmap(px)
    _cache[key] = ic
    return ic


# the characters the code uses for these buttons -> drawn shape
TEXT_TO_NAME = {"▶": "play", "◀": "rev", "⏸": "pause", "❚❚": "pause", "◀|": "prev", "|▶": "next",
                "⏮": "first", "⏭": "last"}


class GlyphButton(QtWidgets.QToolButton):
    """A tool button that shows a drawn transport shape for its text (text() still returns the character)."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self.setIconSize(QtCore.QSize(SIZE, SIZE))
        self.setToolButtonStyle(QtCore.Qt.ToolButtonIconOnly)
        self.setText(text)

    def setText(self, text):                # noqa: N802 (Qt name)
        super().setText(text)
        name = TEXT_TO_NAME.get(text)
        if name:
            self.setIcon(icon(name))
