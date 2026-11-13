"""The zip-vine logo, drawn natively: a vine whose leaves are zipper teeth.
progress 0 = open and leafy (pull at the bottom), 1 = fully zipped (pull at the top).
Geometry is a direct port of the SVG in docs/mockups/vinezip-prototype.html (viewBox 0 0 64 66)."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPicture, QPixmap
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


def paint_logo(painter: QPainter, rect: QRectF, progress: float, colors: LogoColors, weight: float = 1.0,
               view: QRectF | None = None) -> None:
    """`weight` > 1 draws the same logo bolder (thicker stem, larger leaves and pull) so it stays legible at
    small icon sizes. 1.0 is the logo exactly as designed. `view` is the part of the drawing to fit into
    `rect` (default: the design's 64x66 box; icons pass the measured outline so nothing is clipped)."""
    view = view or QRectF(0, 0, VIEW_W, VIEW_H)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    scale = min(rect.width() / view.width(), rect.height() / view.height())
    painter.translate(rect.center().x() - view.center().x() * scale, rect.center().y() - view.center().y() * scale)
    painter.scale(scale, scale)

    grow = 1 + (weight - 1) * 0.5  # leaves and pull grow less than the stem, so they don't merge
    pen = QPen(colors.stem, 3.2 * weight)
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
        painter.scale(grow, grow)
        if closed:
            painter.scale(0.82, 0.82)
        painter.setBrush(colors.leaf_closed if closed else colors.leaf)
        painter.drawPath(LEAF)
        painter.restore()

    pp = _along(min(0.96, max(0.04, pull_at)))
    painter.translate(pp.x(), pp.y() - 1)
    painter.scale(grow, grow)
    painter.setBrush(colors.tab)
    painter.drawRoundedRect(QRectF(-3.2, -1, 6.4, 8.5), 2.4, 2.4)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(colors.tab, 1.6 * weight / grow))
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


def outline(progress: float, weight: float = 1.0) -> QRectF:
    """The drawing's real extent in design units (the pull ring hangs below the 64x66 box when open).
    Recorded with QPicture, whose bounds are slightly generous - never tighter than what's painted."""
    k = 10  # record at 10 px per unit for precision
    pic = QPicture()
    p = QPainter(pic)
    paint_logo(p, QRectF(0, 0, VIEW_W * k, VIEW_H * k), progress, LogoColors(*(["white"] * 5)), weight)
    p.end()
    r = pic.boundingRect()
    return QRectF(r.x() / k, r.y() / k, r.width() / k, r.height() / k)


def icon_weight(size: int) -> float:
    """How much bolder the logo is drawn in an icon: 1.0 from 64 px up, rising as the icon shrinks."""
    return 1 + max(0, 64 - size) / 48


def icon_pixmap(size: int, colors: LogoColors, background: str) -> QPixmap:
    """One square icon image: the same logo as in the app (open, zipper pull at the bottom) on a rounded tile,
    drawn bolder as the icon gets smaller and fitted to its real outline so the pull ring is never clipped."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(background))
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.23, size * 0.23)
    weight = icon_weight(size)
    pad = size * 0.08
    paint_logo(p, QRectF(pad, pad, size - 2 * pad, size - 2 * pad), 0.0, colors, weight, _outline_cached(weight))
    p.end()
    return pm


@lru_cache(maxsize=32)
def _outline_tuple(weight: float) -> tuple[float, float, float, float]:
    r = outline(0.0, weight)
    return r.x(), r.y(), r.width(), r.height()


def _outline_cached(weight: float) -> QRectF:
    return QRectF(*_outline_tuple(round(weight, 3)))


def app_icon(colors: LogoColors, background: str) -> QIcon:
    """Window / taskbar icon: Qt picks the closest size for each place it's shown."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(icon_pixmap(size, colors, background))
    return icon
