"""Small reusable pieces of the vinezip window. Styling lives in theme.stylesheet(); widgets only set
objectNames and properties ("kind", "state", "tone") that the stylesheet matches."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QSizePolicy, QVBoxLayout,
                               QWidget)

from . import theme as th


def round_pen(color: QColor, width: float) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def restyle(w: QWidget) -> None:
    """Re-apply the stylesheet after a dynamic property changed."""
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def set_prop(w: QWidget, name: str, value) -> None:
    if w.property(name) != value:
        w.setProperty(name, value)
        restyle(w)


ZWSP = "​"  # zero-width space: an allowed line break that takes no room


def breakable(text: str) -> str:
    r"""Let long paths and file names wrap: allow a line break after / \ - _ . (display only; anything meant
    to be copied comes from Copy details, which has the plain text)."""
    for ch in "/\\-_.":
        text = text.replace(ch, ch + ZWSP)
    return text


def label(text: str = "", name: str | None = None, wrap: bool = False, selectable: bool = False,
          path: bool = False) -> QLabel:
    """path=True: the text is a file name or path, which may be long with no spaces to wrap at."""
    lb = QLabel(breakable(text) if path else text)
    if path:
        wrap, selectable = True, False
        lb.setToolTip(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    lb.setTextFormat(Qt.TextFormat.PlainText)  # file names are data, never markup
    if selectable:
        lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lb


def section_label(text: str) -> QLabel:
    lb = label(text.upper(), "Label")
    lb.setAccessibleName(text)
    return lb


def button(text: str, kind: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def clear_layout(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if w := item.widget():
            w.hide()
            w.setParent(None)  # detach now so it can't be drawn under its replacement
            w.deleteLater()
        elif sub := item.layout():
            clear_layout(sub)


def gear_icon(color: QColor, size: int = 16) -> QIcon:
    """A drawn gear (the ⚙ character renders as a colour emoji on Windows)."""
    from math import cos, pi, sin

    from PySide6.QtGui import QPixmap
    icon = QIcon()
    for scale in (1, 2):
        px = size * scale
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(scale, scale)
        c = size / 2
        path = QPainterPath()
        teeth, r_out, r_in = 8, size * 0.47, size * 0.36
        for i in range(teeth * 2):
            a0 = (i / (teeth * 2)) * 2 * pi
            a1 = ((i + 1) / (teeth * 2)) * 2 * pi
            r = r_out if i % 2 == 0 else r_in
            pt0, pt1 = QPointF(c + r * cos(a0), c + r * sin(a0)), QPointF(c + r * cos(a1), c + r * sin(a1))
            path.moveTo(pt0) if i == 0 else path.lineTo(pt0)
            path.lineTo(pt1)
        path.closeSubpath()
        hole = QPainterPath()
        hole.addEllipse(QPointF(c, c), size * 0.15, size * 0.15)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPath(path.subtracted(hole))
        p.end()
        pm.setDevicePixelRatio(scale)
        icon.addPixmap(pm)
    return icon


def clock_icon(color: QColor, size: int = 16) -> QIcon:
    """A drawn clock for History (the ◷ character can come out as an emoji or a box on Windows)."""
    from PySide6.QtGui import QPixmap
    icon = QIcon()
    for scale in (1, 2):
        px = size * scale
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(scale, scale)
        c = size / 2
        pen = QPen(color, size * 0.12)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(c, c), size * 0.40, size * 0.40)
        p.drawLine(QPointF(c, c), QPointF(c, c - size * 0.24))  # minute hand, up
        p.drawLine(QPointF(c, c), QPointF(c + size * 0.17, c + size * 0.08))  # hour hand
        p.end()
        pm.setDevicePixelRatio(scale)
        icon.addPixmap(pm)
    return icon


class CountTab(QPushButton):
    """A header tab with an optional count drawn as a pill after its text ("History  (6)").
    The pill sits in extra right padding, so the text and icon keep their place and nothing clips."""
    GAP, PAD_X = 6, 7

    def __init__(self, text: str):
        super().__init__(text)
        self.count = 0

    def set_count(self, n: int) -> None:
        self.count = n
        extra = self.GAP + self._pill_size().width() if n else 0
        self.setStyleSheet(f"#Tab {{ padding-right: {12 + extra}px; }}" if n else "")
        self.updateGeometry()
        self.update()

    def _pill_font(self) -> QFont:
        f = QFont(self.font())
        f.setPixelSize(12)
        f.setBold(True)
        return f

    def _pill_size(self) -> QSize:
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(self._pill_font())
        h = fm.height() + 2
        return QSize(max(h, fm.horizontalAdvance(str(self.count)) + 2 * self.PAD_X), h)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if not self.count:
            return
        from PySide6.QtWidgets import QStyle, QStyleOptionButton
        t = th.current()
        s = self._pill_size()
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        text_box = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, opt, self)  # minus the
        r = QRectF(self.width() - 12 - s.width(), text_box.center().y() + 1 - s.height() / 2,  # underline's margin
                   s.width(), s.height())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(t.q("line2"), 1))
        p.setBrush(t.q("surface2"))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), s.height() / 2, s.height() / 2)
        p.setFont(self._pill_font())
        p.setPen(t.q("ink") if self.isChecked() else t.q("mute"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, str(self.count))
        p.end()


class Tag(QLabel):
    def __init__(self, text: str, tone: str | None = None):
        super().__init__(text)
        self.setObjectName("Tag")
        self.setTextFormat(Qt.TextFormat.PlainText)
        if tone:
            self.setProperty("tone", tone)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)


class FlowRow(QWidget):
    """A row of tags that wraps when it runs out of width."""

    def __init__(self, widgets: list[QWidget], spacing: int = 6):
        super().__init__()
        self._widgets, self._spacing = widgets, spacing
        for w in widgets:
            w.setParent(self)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(width, apply=False)

    def sizeHint(self) -> QSize:
        w = sum(x.sizeHint().width() for x in self._widgets) + self._spacing * max(0, len(self._widgets) - 1)
        return QSize(w, self._place(max(w, 1), apply=False))

    def minimumSizeHint(self) -> QSize:
        return QSize(max((x.sizeHint().width() for x in self._widgets), default=0), 0)

    def resizeEvent(self, _e) -> None:
        self._place(self.width(), apply=True)

    def _place(self, width: int, apply: bool) -> int:
        x = y = line_h = 0
        for w in self._widgets:
            hint = w.sizeHint()
            if x and x + hint.width() > width:
                x, y = 0, y + line_h + self._spacing
                line_h = 0
            if apply:
                w.setGeometry(x, y, hint.width(), hint.height())
            x += hint.width() + self._spacing
            line_h = max(line_h, hint.height())
        return y + line_h


class PillDot(QLabel):
    """The round badge in a step pill. A step number is text; the check and the Ready arrow are drawn with the
    same pen, so they match in size and weight (as font glyphs the arrow came out far smaller than the check)."""

    def __init__(self, mark: str):
        super().__init__("" if mark in ("check", "arrow") else mark)
        self.mark = mark

    def paintEvent(self, e) -> None:
        super().paintEvent(e)  # the stylesheet's circle (and the number, if any)
        if self.mark not in ("check", "arrow"):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(round_pen(self.palette().color(self.foregroundRole()), 2.0))
        c = QPointF(self.width() / 2, self.height() / 2)
        path = QPainterPath()
        if self.mark == "check":
            path.moveTo(c + QPointF(-4.5, 0.2))
            path.lineTo(c + QPointF(-1.4, 3.3))
            path.lineTo(c + QPointF(4.6, -3.6))
        else:  # arrow: same width as the check
            path.moveTo(c + QPointF(-4.8, 0))
            path.lineTo(c + QPointF(4.8, 0))
            path.moveTo(c + QPointF(1.0, -3.8))
            path.lineTo(c + QPointF(4.8, 0))
            path.lineTo(c + QPointF(1.0, 3.8))
        p.drawPath(path)
        p.end()


class Stepper(QWidget):
    """The progress pills: Backup / What to do / Key / Ready."""

    def __init__(self):
        super().__init__()
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(6)
        self.setAccessibleName("Progress")

    def set_pills(self, pills: list[tuple[str, str]]) -> None:
        clear_layout(self._row)
        for i, (text, state) in enumerate(pills):
            pill = QFrame()
            pill.setObjectName("Pill")
            pill.setProperty("state", state)
            h = QHBoxLayout(pill)
            h.setContentsMargins(5, 5, 11, 5)
            h.setSpacing(7)
            last = i == len(pills) - 1
            dot = PillDot("arrow" if last else "check" if state == "done" else str(i + 1))
            dot.setObjectName("PillDot")
            dot.setProperty("state", state)
            dot.setFixedSize(22, 22)
            dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
            txt = QLabel(text)
            txt.setObjectName("PillText")
            txt.setProperty("state", state)
            h.addWidget(dot)
            h.addWidget(txt)
            pill.setAccessibleName(f"{text}: {'done' if state == 'done' else 'current step' if state in ('cur', 'ready') else 'to do'}")
            self._row.addWidget(pill)
        self._row.addStretch(1)


class ActionCard(QPushButton):
    """A big checkable choice (Check / Restore on the Start screen)."""

    def __init__(self, title: str, body: str):
        super().__init__()
        self.setObjectName("Action")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 13, 34, 13)
        v.setSpacing(3)
        self.title = label(title, "ActionTitle")
        self.body = label(body, "ActionBody", wrap=True)
        self.why = label("", "ActionWhy", wrap=True)
        for w in (self.title, self.body, self.why):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            v.addWidget(w)
        v.addStretch(1)
        self.setAccessibleName(title)
        self.setAccessibleDescription(body)

    def changeEvent(self, e) -> None:
        """A greyed-out card dims its title and text too, not just its background, so it can't pass for a choice."""
        super().changeEvent(e)
        if e.type() == e.Type.EnabledChange:
            for w in (self.title, self.body):
                w.setProperty("dim", not self.isEnabled())
                restyle(w)

    def set_why(self, text: str, suggested: bool = False) -> None:
        self.why.setObjectName("Suggested" if suggested else "ActionWhy")
        self.why.setText(text.upper() if suggested else text)
        self.why.setVisible(bool(text))
        restyle(self.why)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        return self.layout().totalHeightForWidth(w)

    def sizeHint(self) -> QSize:
        return QSize(220, self.heightForWidth(220))

    def minimumSizeHint(self) -> QSize:
        return QSize(160, self.heightForWidth(160))

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self.isChecked():  # the ✓ badge in the top-right corner
            t = th.current()
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = QRectF(self.width() - 32, 10, 20, 20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.q("vine"))
            p.drawEllipse(r)
            p.setPen(round_pen(t.q("vine_ink"), 2))
            path = QPainterPath(QPointF(r.left() + 5.5, r.center().y()))
            path.lineTo(r.left() + 8.8, r.center().y() + 3.2)
            path.lineTo(r.right() - 5, r.top() + 6.5)
            p.drawPath(path)
            p.end()


class FileIcon(QWidget):
    """A document with a folded corner and a short label (ZIP / TGZ / TXZ / TBZ / TAR / AGE / DIR / ?)."""

    def __init__(self, text: str, accent: bool = False, scale: float = 1.0):
        super().__init__()
        self._text, self._accent, self._scale = text, accent, scale
        self.setFixedSize(round(40 * scale), round(48 * scale))

    def paintEvent(self, _e) -> None:
        t = th.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(self._scale, self._scale)  # drawn on a 40 x 48 grid
        edge = t.q("vine") if self._accent else t.q("line2")
        body = QPainterPath()
        r, fold = QRectF(0.5, 0.5, 39, 47), 12
        body.moveTo(r.left() + 6, r.top())
        body.lineTo(r.right() - fold, r.top())
        body.lineTo(r.right(), r.top() + fold)
        body.lineTo(r.right(), r.bottom() - 6)
        body.quadTo(r.right(), r.bottom(), r.right() - 6, r.bottom())
        body.lineTo(r.left() + 6, r.bottom())
        body.quadTo(r.left(), r.bottom(), r.left(), r.bottom() - 6)
        body.lineTo(r.left(), r.top() + 6)
        body.quadTo(r.left(), r.top(), r.left() + 6, r.top())
        p.setPen(QPen(edge, 1))
        p.setBrush(t.q("surface"))
        p.drawPath(body)
        corner = QPainterPath(QPointF(r.right() - fold, r.top()))
        corner.lineTo(r.right() - fold, r.top() + fold - 3)
        corner.quadTo(r.right() - fold, r.top() + fold, r.right() - fold + 3, r.top() + fold)
        corner.lineTo(r.right(), r.top() + fold)
        p.setBrush(t.q("bg2"))
        p.drawPath(corner)
        f = QFont(th.MONO)
        f.setPixelSize(20 if self._text == "?" else 9)
        f.setBold(True)
        p.setFont(f)
        p.setPen(t.q("vine") if self._accent else t.q("mute"))
        p.drawText(QRectF(0, 0, 40, 44 if self._text != "?" else 40),
                   Qt.AlignmentFlag.AlignHCenter | (Qt.AlignmentFlag.AlignBottom if self._text != "?"
                                                     else Qt.AlignmentFlag.AlignVCenter), self._text)
        p.end()


class GlyphIcon(QFrame):
    """The small square icon at the start of the key row and folder row."""

    def __init__(self, glyph: str, tone: str | None = None):
        super().__init__()
        self.setObjectName("KeyIcon")
        self._glyph, self._tone = glyph, tone
        if tone:
            self.setProperty("tone", tone)
        self.setFixedSize(30, 30)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        t = th.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(7, 7)
        p.setPen(round_pen(t.q("pass_" if self._tone == "good" else "ink"), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self._glyph == "key":
            p.drawEllipse(QPointF(5, 8), 3, 3)
            path = QPainterPath(QPointF(8, 8))
            path.lineTo(14.5, 8)
            path.moveTo(12, 8)
            path.lineTo(12, 10.5)
            path.moveTo(14.5, 8)
            path.lineTo(14.5, 10)
            p.drawPath(path)
        else:  # folder
            path = QPainterPath(QPointF(1.5, 4.5))
            for x, y in ((5.5, 4.5), (7, 6), (14.5, 6), (14.5, 13.5), (1.5, 13.5)):
                path.lineTo(x, y)
            path.closeSubpath()
            p.drawPath(path)
        p.end()


class Row(QFrame):
    """A rounded panel row: [icon] [text column] [button]."""

    def __init__(self, icon: QWidget, bad: bool = False, dashed: bool = False, good: bool = False):
        super().__init__()
        self.setObjectName("Row")
        if bad or good:
            self.setProperty("state", "bad" if bad else "good")
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 12, 14, 12)
        h.setSpacing(14)
        h.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        self.meta = QVBoxLayout()
        self.meta.setSpacing(3)
        h.addLayout(self.meta, 1)
        self._h = h

    def add_button(self, b: QPushButton) -> None:
        self._h.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)


class DropTarget(QFrame):
    """A frame that takes one dropped local file or folder (emits `dropped`) and lights up while one hovers."""

    dropped = Signal(Path)

    def __init__(self):
        super().__init__()
        self.setObjectName("Drop")
        self.setAcceptDrops(True)

    def _local_path(self, e) -> Path | None:
        urls = e.mimeData().urls() if e.mimeData().hasUrls() else []
        if len(urls) == 1 and urls[0].isLocalFile():
            return Path(urls[0].toLocalFile())
        return None

    def dragEnterEvent(self, e) -> None:
        if self._local_path(e):
            e.acceptProposedAction()
            set_prop(self, "over", True)

    def dragLeaveEvent(self, _e) -> None:
        set_prop(self, "over", False)

    def dropEvent(self, e) -> None:
        set_prop(self, "over", False)
        if path := self._local_path(e):
            e.acceptProposedAction()
            self.dropped.emit(path)


class DropZone(DropTarget):
    """Drop a file or folder here, or use the two buttons (a native picker can't choose 'a file or a folder')."""

    browse_file = Signal()
    browse_folder = Signal()

    def __init__(self, logo: QWidget, big_text: str = "Drop a backup or a folder here",
                 sub_text: str = ".zip, .tar.gz, their .age versions, or any folder", folders: bool = True,
                 buttons: tuple[str, str] = ("Choose file…", "Choose folder…")):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(big_text)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 28, 18, 24)
        v.setSpacing(4)
        v.addWidget(logo, 0, Qt.AlignmentFlag.AlignHCenter)
        big = label(big_text, "DropBig")
        big.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = label(sub_text, "Mute")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addSpacing(6)
        v.addWidget(big)
        v.addWidget(sub)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        self.file_btn, self.folder_btn = button(buttons[0]), button(buttons[1])
        self.file_btn.clicked.connect(self.browse_file)
        self.folder_btn.clicked.connect(self.browse_folder)
        row.addWidget(self.file_btn)
        row.addWidget(self.folder_btn)
        row.addStretch(1)
        v.addSpacing(12)
        v.addLayout(row)
        # Only once the row is in this widget: setVisible(True) on a parentless button opens it as its own window.
        self.folder_btn.setVisible(folders)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.browse_file.emit()


class Backdrop(QWidget):
    """The window background: base colour plus two soft vine-coloured glows (as in the prototype)."""

    def paintEvent(self, _e) -> None:
        from PySide6.QtGui import QRadialGradient
        t = th.current()
        p = QPainter(self)
        p.fillRect(self.rect(), t.q("bg"))
        w, h = self.width(), self.height()
        for cx, cy, rad, col in ((w * 0.85, -h * 0.1, max(w, h) * 0.75, "vine"),
                                 (-w * 0.1, h * 1.1, max(w, h) * 0.6, "vine_deep")):
            g = QRadialGradient(QPointF(cx, cy), rad)
            c = QColor(t.c[col])
            c.setAlphaF(0.14)
            g.setColorAt(0, c)
            c.setAlphaF(0)
            g.setColorAt(0.6, c)
            p.fillRect(self.rect(), g)
        p.end()


class Segmented(QFrame):
    """A row of mutually exclusive choices (the settings pickers). Emits the chosen value."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str, accessible_name: str = "",
                 subtitles: dict[str, str] | None = None):
        super().__init__()
        self.setObjectName("Seg")
        from PySide6.QtWidgets import QButtonGroup
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for i, (val, text) in enumerate(options):
            sub = (subtitles or {}).get(val)
            b = QPushButton("" if sub else text.replace("&", "&&"))  # a lone & would underline the next letter
            b.setObjectName("SegButton")
            if sub:  # two lines: the name, and a small line saying what it's for
                self._two_lines(b, text, sub)
            b.setCheckable(True)
            b.setChecked(val == value)
            b.setProperty("first", i == 0)
            b.setProperty("last", i == len(options) - 1)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setAccessibleName(f"{accessible_name}: {text}" if accessible_name else text)
            if sub:
                b.setAccessibleDescription(sub)
            b.clicked.connect(lambda _=False, v=val: self.changed.emit(v))
            self._group.addButton(b)
            self.buttons[val] = b
            h.addWidget(b, 1)

    @staticmethod
    def _two_lines(b: QPushButton, title: str, sub: str) -> None:
        v = QVBoxLayout(b)
        v.setContentsMargins(14, 5, 14, 6)
        v.setSpacing(1)
        labels = [label(title, "SegTitle"), label(sub, "SegSub")]
        for w in labels:
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v.addWidget(w)
        b.toggled.connect(lambda on: [set_prop(w, "on", on) for w in labels])
        for w in labels:
            w.setProperty("on", b.isChecked())

    def clear(self) -> None:
        """No choice shown at all (the first-run screen, before a mode is picked)."""
        self._group.setExclusive(False)
        for b in self.buttons.values():
            b.setChecked(False)
        self._group.setExclusive(True)

    def showEvent(self, e) -> None:
        """The chosen button's text turns bold, which is wider: reserve that width so it's never clipped."""
        super().showEvent(e)
        from PySide6.QtGui import QFont, QFontMetrics
        for b in self.buttons.values():
            b.ensurePolished()
            text = b.text().replace("&&", "&")
            regular, bold = QFont(b.font()), QFont(b.font())
            regular.setWeight(QFont.Weight.Normal)
            bold.setWeight(QFont.Weight.Bold)
            extra = QFontMetrics(bold).horizontalAdvance(text) - QFontMetrics(regular).horizontalAdvance(text)
            lines = b.layout().sizeHint().width() if b.layout() else 0  # a two-line button: its labels' width
            b.setMinimumWidth(max(b.sizeHint().width() + max(0, extra), lines))
            if b.layout():
                b.setMinimumHeight(b.layout().sizeHint().height())


def draw_chevron(p: QPainter, center: QPointF, direction: str, color: QColor, half: float = 4.0,
                 width: float = 2.0) -> None:
    """A drawn chevron ("right" / "down"): font arrows vary too much in size between glyphs."""
    p.setPen(round_pen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    if direction == "down":
        path.moveTo(center + QPointF(-half, -half / 2))
        path.lineTo(center + QPointF(0, half / 2))
        path.lineTo(center + QPointF(half, -half / 2))
    else:
        path.moveTo(center + QPointF(-half / 2, -half))
        path.lineTo(center + QPointF(half / 2, 0))
        path.lineTo(center + QPointF(-half / 2, half))
    p.drawPath(path)


class Disclosure(QPushButton):
    """A full-width header that opens and closes the section below it, with a chevron (right = closed,
    down = open). The whole header is the click target, not just its text."""

    def __init__(self, closed_text: str, open_text: str):
        super().__init__(closed_text)
        self._texts = (closed_text, open_text)
        self.setObjectName("Disclosure")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.toggled.connect(self._sync)
        self._sync(False)

    def _sync(self, on: bool) -> None:
        self.setText(self._texts[1] if on else self._texts[0])
        self.setAccessibleDescription("expanded" if on else "collapsed")
        self.update()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_chevron(p, QPointF(22, self.height() / 2), "down" if self.isChecked() else "right",
                     self.palette().color(self.foregroundRole()))
        p.end()


class MoreBelow(QPushButton):
    """A "More below" hint pinned to the bottom of a scroll area while content continues past the visible part.
    Hidden at the end. Clicking it scrolls down one page."""

    HEIGHT = 46

    def __init__(self, scroll):
        super().__init__("More below", scroll)
        self.setObjectName("MoreBelow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # a mouse shortcut; keyboard users scroll as usual
        self._scroll = scroll
        bar = scroll.verticalScrollBar()
        bar.valueChanged.connect(self.refresh)
        bar.rangeChanged.connect(self.refresh)
        scroll.installEventFilter(self)
        self.clicked.connect(lambda: bar.setValue(bar.value() + bar.pageStep()))
        self.refresh()

    def eventFilter(self, obj, event) -> bool:
        if event.type() == event.Type.Resize:
            self.refresh()
        return False

    def refresh(self, *_args) -> None:
        bar = self._scroll.verticalScrollBar()
        vp = self._scroll.viewport()
        self.setGeometry(vp.x(), vp.y() + vp.height() - self.HEIGHT, vp.width(), self.HEIGHT)
        self.setVisible(bar.maximum() > 0 and bar.value() < bar.maximum() - 4)
        self.raise_()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fm = self.fontMetrics()
        x = (self.width() + fm.horizontalAdvance(self.text())) / 2 + 12
        draw_chevron(p, QPointF(x, (self.height() - 12) / 2 + 1), "down",  # centred on the text line
                     self.palette().color(self.foregroundRole()), half=4.0)
        p.end()


class BackLink(QPushButton):
    """"Back" with a drawn left arrow, same weight as the step-pill arrow (a typed ← came out thin and small)."""

    def __init__(self, text: str = "Back"):
        super().__init__(text)
        self.setObjectName("BackLink")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(round_pen(self.palette().color(self.foregroundRole()), 2.0))
        c = QPointF(10, self.height() / 2)
        path = QPainterPath(c + QPointF(5.5, 0))
        path.lineTo(c + QPointF(-5.5, 0))
        path.moveTo(c + QPointF(-1.5, -4.2))
        path.lineTo(c + QPointF(-5.5, 0))
        path.lineTo(c + QPointF(-1.5, 4.2))
        p.drawPath(path)
        p.end()
