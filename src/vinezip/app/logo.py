"""The zip-vine logo, drawn natively: a vine whose leaves are zipper teeth.
progress 0 = open and leafy (pull at the bottom), 1 = fully zipped (pull at the top).
Geometry is a direct port of the SVG in docs/mockups/vinezip-prototype.html (viewBox 0 0 64 66)."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

TEETH = 8
VIEW_W, VIEW_H = 64.0, 66.0


def _stem() -> QPainterPath:
    p = QPainterPath(QPointF(32, 6))
    p.cubicTo(24, 16, 40, 24, 32, 34)
    p.cubicTo(24, 44, 26, 50, 32, 60)  # SVG "S" = control point mirrored from (40,24) around (32,34)
    return p


def _leaf() -> QPainterPath:
    p = QPainterPath(QPointF(0, 0))
    p.cubicTo(3.2, -3.6, 8.6, -3.8, 12, 0)
    p.cubicTo(8.6, 3.8, 3.2, 3.6, 0, 0)
    p.closeSubpath()
    return p


STEM, LEAF = _stem(), _leaf()


def _along(f: float) -> QPointF:
    """Point at fraction f of the stem's *length* (like SVG getPointAtLength). Qt's pointAtPercent alone
    follows the curve parameter, which bunches the teeth up on the curvy parts."""
    return STEM.pointAtPercent(STEM.percentAtLength(f * STEM.length()))


class LogoColors:
    def __init__(self, stem: str, leaf: str, leaf_closed: str, tab: str, seed: str):
        self.stem, self.leaf, self.leaf_closed = QColor(stem), QColor(leaf), QColor(leaf_closed)
        self.tab, self.seed = QColor(tab), QColor(seed)

    @classmethod
    def for_theme(cls, t) -> "LogoColors":
        return cls(t.vine, t.vine, t.vine_deep, t.ink, t.seed)


def paint_logo(painter: QPainter, rect: QRectF, progress: float, colors: LogoColors) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    scale = min(rect.width() / VIEW_W, rect.height() / VIEW_H)
    painter.translate(rect.center().x() - VIEW_W * scale / 2, rect.center().y() - VIEW_H * scale / 2)
    painter.scale(scale, scale)

    pen = QPen(colors.stem, 3.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(STEM)

    pull_at = 1 - progress
    painter.setPen(Qt.PenStyle.NoPen)
    for i in range(TEETH):
        f = 0.12 + (i / (TEETH - 1)) * 0.80  # position along the stem, 0 = top
        pt = _along(f)
        right = i % 2 == 0
        closed = f > pull_at - 0.001
        angle = (-78 if right else 258) if closed else (-38 if right else 218)
        painter.save()
        painter.translate(pt)
        painter.rotate(angle)
        if closed:
            painter.scale(0.82, 0.82)
        painter.setBrush(colors.leaf_closed if closed else colors.leaf)
        painter.drawPath(LEAF)
        painter.restore()

    pp = _along(min(0.96, max(0.04, pull_at)))
    painter.translate(pp.x(), pp.y() - 1)
    painter.setBrush(colors.tab)
    painter.drawRoundedRect(QRectF(-3.2, -1, 6.4, 8.5), 2.4, 2.4)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(colors.tab, 1.6))
    painter.drawEllipse(QPointF(0, 10.6), 3.3, 3.3)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colors.seed)
    painter.drawEllipse(QPointF(0, 2.6), 1.25, 1.25)
    painter.restore()


class VineLogo(QWidget):
    """The logo as a widget. set_progress() snaps; animate_to() eases like the prototype (700 ms, cubic out)."""

    def __init__(self, size: int, colors: LogoColors, progress: float = 0.0, parent: QWidget | None = None):
        super().__init__(parent)
        self._size, self._colors, self._progress = size, colors, progress
        self.setFixedSize(QSize(size, round(size * VIEW_H / VIEW_W)))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAccessibleName("vinezip logo")
        self._anim = QVariantAnimation(self, duration=700, easingCurve=QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self.set_progress)

    def set_colors(self, colors: LogoColors) -> None:
        self._colors = colors
        self.update()

    def set_progress(self, p: float) -> None:
        self._progress = max(0.0, min(1.0, float(p)))
        self.update()

    def animate_to(self, p: float, ms: int = 700) -> None:
        self._anim.stop()
        self._anim.setDuration(ms)
        self._anim.setStartValue(self._progress)
        self._anim.setEndValue(float(p))
        self._anim.start()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        paint_logo(painter, QRectF(self.rect()), self._progress, self._colors)
        painter.end()


SMALL_MAX = 48  # icon sizes at or below this use the simplified mark


def _small_stem() -> QPainterPath:
    p = QPainterPath(QPointF(32, 8))
    p.cubicTo(22, 20, 42, 30, 32, 40)
    p.cubicTo(26, 46, 28, 52, 32, 58)
    return p


SMALL_STEM = _small_stem()


def paint_small_logo(painter: QPainter, rect: QRectF, colors: LogoColors) -> None:
    """The simplified mark for 16-48 px (taskbar, title bar, file icons): a thick stem, three big leaves angled
    outward with gaps between them, and a solid pull tab on top. The full logo turns into a thin sliver there."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    scale = min(rect.width() / VIEW_W, rect.height() / VIEW_H)
    painter.translate(rect.center().x() - VIEW_W * scale / 2, rect.center().y() - VIEW_H * scale / 2)
    painter.scale(scale, scale)
    pen = QPen(colors.stem, 6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(SMALL_STEM)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colors.leaf)
    for i in range(3):
        f = 0.30 + i * 0.275
        pt = SMALL_STEM.pointAtPercent(SMALL_STEM.percentAtLength(f * SMALL_STEM.length()))
        painter.save()
        painter.translate(pt)
        painter.rotate(-30 if i % 2 == 0 else 210)
        painter.scale(1.5, 1.5)
        painter.drawPath(LEAF)
        painter.restore()
    top = SMALL_STEM.pointAtPercent(0)
    painter.setBrush(colors.tab)
    painter.drawRoundedRect(QRectF(top.x() - 6, top.y() - 4, 12, 14), 4, 4)
    painter.restore()


def icon_pixmap(size: int, colors: LogoColors, background: str) -> QPixmap:
    """One square icon image: the logo on a rounded tile (simplified mark at small sizes)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(background))
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.23, size * 0.23)
    if size <= SMALL_MAX:
        pad = size * 0.10
        paint_small_logo(p, QRectF(pad, pad, size - 2 * pad, size - 2 * pad), colors)
    else:
        pad = size * 0.12
        # half zipped: leafy on top, zipped below - fully zipped folds the leaves into a thin line
        paint_logo(p, QRectF(pad, pad, size - 2 * pad, size - 2 * pad), 0.5, colors)
    p.end()
    return pm


def app_icon(colors: LogoColors, background: str) -> QIcon:
    """Window / taskbar icon: Qt picks the closest size for each place it's shown."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(icon_pixmap(size, colors, background))
    return icon
