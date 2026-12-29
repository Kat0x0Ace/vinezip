"""The Running screen: the logo zips up as the run progresses, each step ticks off, and Cancel is always there."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QProgressBar, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from . import run_model as rm
from . import start_model as sm
from . import theme as th
from .logo import LogoColors, VineLogo
from .widgets import button, clear_layout, label, round_pen, section_label, set_prop


class StatusDot(QWidget):
    """The circle at the start of each step: empty, spinning, ✓, !, ✕ or skipped."""

    def __init__(self, state: str):
        super().__init__()
        self.state, self._angle = state, 0
        self.setFixedSize(22, 22)
        if state == rm.NOW:
            self._timer = QTimer(self, interval=30)
            self._timer.timeout.connect(self._spin)
            self._timer.start()

    def _spin(self) -> None:
        self._angle = (self._angle + 12) % 360
        self.update()

    def paintEvent(self, _e) -> None:
        t = th.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1.5, 1.5, 19, 19)
        fills = {rm.DONE: ("pass_", "vine_ink", "✓"), rm.WARNED: ("warn", "bg", "!"), rm.FAILED: ("fail", None, "✕")}
        if self.state in fills:
            bg, fg, glyph = fills[self.state]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.q(bg))
            p.drawEllipse(r)
            f = QFont(th.BODY)
            f.setPixelSize(12)
            f.setBold(True)
            p.setFont(f)
            p.setPen(t.q(fg) if fg else Qt.GlobalColor.white)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, glyph)
        elif self.state == rm.NOW:
            p.setPen(round_pen(t.q("line2"), 1.5))
            p.drawEllipse(r)
            p.setPen(round_pen(t.q("vine"), 2))
            p.drawArc(r, -self._angle * 16, 270 * 16)
        else:
            p.setPen(round_pen(t.q("line" if self.state == rm.SKIPPED else "line2"), 1.5))
            p.drawEllipse(r)
        p.end()


class RunScreen(QWidget):
    cancel_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Screen")
        self.tracker: rm.RunTracker | None = None
        # Scrolling body above the pinned Cancel footer (Cancel must always be reachable).
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        body.setObjectName("Screen")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 12, 8)
        v.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(22)
        self.logo = VineLogo(108, LogoColors.for_theme(th.current()))
        head.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(4)
        self.action_label = section_label("")
        self.title = label("", "H1", wrap=True)
        self.file_line = label("", "Lede", path=True)  # which file: the run is never anonymous
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(12)
        self.bar.setAccessibleName("Progress")
        numbers = QHBoxLayout()
        self.pct = label("0%", "Mono")
        self.count = label("", "Mono")
        self.count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.count.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        numbers.addWidget(self.pct)
        numbers.addWidget(self.count, 1)
        col.addWidget(self.action_label)
        col.addWidget(self.title)
        col.addWidget(self.file_line)
        col.addSpacing(8)
        col.addWidget(self.bar)
        col.addLayout(numbers)
        head.addLayout(col, 1)
        v.addLayout(head)
        v.addSpacing(22)

        self.steps_box = QFrame()
        self.steps_box.setObjectName("Steps")
        self.steps_layout = QVBoxLayout(self.steps_box)
        self.steps_layout.setContentsMargins(0, 0, 0, 0)
        self.steps_layout.setSpacing(0)
        v.addWidget(self.steps_box)
        v.addStretch(1)

        sep = QWidget()
        sep.setObjectName("Sep")
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer.addSpacing(10)
        outer.addWidget(sep)
        outer.addSpacing(18)
        foot = QHBoxLayout()
        foot.addWidget(label("Temporary files live in a private folder and are always deleted", "Offline"))
        foot.addStretch(1)
        self.cancel_btn = button("Cancel")
        self.cancel_btn.clicked.connect(self._cancel)
        foot.addWidget(self.cancel_btn)
        outer.addLayout(foot)

    def begin(self, s: sm.StartState) -> None:
        self.tracker = rm.RunTracker(rm.plan_rows(s))
        self.action_label.setText(sm.action_label(s).upper())
        self.title.setText(rm.run_title(s))
        self.file_line.setText(rm.run_file(s))
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText("Cancel")
        self.logo.set_colors(LogoColors.for_theme(th.current()))
        self.logo.set_progress(0)
        self._redraw()

    def _cancel(self) -> None:
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText("Cancelling…")
        self.title.setText("Stopping and cleaning up…")
        self.cancel_requested.emit()

    # ----- engine events -----

    def on_step(self, name: str, _detail: str) -> None:
        self.tracker.step(name)
        self._redraw()

    def on_files(self, done: int, total) -> None:
        self.tracker.files(done, total)
        self._update_numbers()
        self._update_current_detail()

    def on_data(self, done: int, total) -> None:
        self.tracker.data(done, total)
        self._update_numbers()

    def finish(self, res) -> None:
        self.tracker.finish(res)
        self.cancel_btn.setEnabled(False)
        self._redraw()

    # ----- drawing -----

    def _update_numbers(self) -> None:
        f = self.tracker.fraction
        self.bar.setValue(round(f * 1000))
        self.pct.setText(f"{round(f * 100)}%")
        self.count.setText(self.tracker.count_text)
        self.logo.animate_to(f, 250)

    def _update_current_detail(self) -> None:
        i = self.tracker.index
        if 0 <= i < self.steps_layout.count():
            row = self.steps_layout.itemAt(i).widget()
            if row and (detail := row.findChild(QWidget, "StepDetail")):
                detail.setText(self.tracker.rows[i].detail)

    def _redraw(self) -> None:
        clear_layout(self.steps_layout)
        for i, r in enumerate(self.tracker.rows):
            row = QFrame()
            row.setObjectName("StepRow")
            row.setProperty("state", r.state)
            row.setProperty("first", i == 0)
            h = QHBoxLayout(row)
            h.setContentsMargins(14, 11, 14, 11)
            h.setSpacing(12)
            h.addWidget(StatusDot(r.state), 0, Qt.AlignmentFlag.AlignVCenter)
            txt = QVBoxLayout()
            txt.setSpacing(1)
            title = label(r.title, "StepTitle", path=True)
            set_prop(title, "state", r.state)
            detail = label(r.detail, "StepDetail", wrap=True)
            txt.addWidget(title)
            txt.addWidget(detail)
            h.addLayout(txt, 1)
            row.setAccessibleName(f"{r.title}: {r.state}")
            self.steps_layout.addWidget(row)
        self._update_numbers()
