"""The "What's inside" card on the Start screen (Zip & Unzip mode): what the archive's listing shows before anything
is written. Collapsed to one line when nothing needs a look; opens by itself when something does."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ..peek import Peek
from .inside_model import NOT_PEEKED, describe
from .widgets import Disclosure, label

MARKS = {"ok": "✓", "warn": "!"}


def _mark_line(tone: str, widgets: list[QWidget]) -> QHBoxLayout:
    line = QHBoxLayout()
    line.setSpacing(8)
    mark = label(MARKS[tone], "ReasonMark")
    if tone == "warn":
        mark.setProperty("tone", "warn")
    mark.setFixedSize(16, 20)
    mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
    line.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(1)
    for w in widgets:
        col.addWidget(w)
    line.addLayout(col, 1)
    return line


class InsideCard(QFrame):
    toggled = Signal(bool)  # the user opened or closed it (the screen remembers that for this file)

    def __init__(self, peek: Peek | None, open_: bool | None = None):
        """open_: the user's last choice for this file, or None to decide from what was found."""
        super().__init__()
        self.setObjectName("Report")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        if peek is None:
            note = label(NOT_PEEKED, "Mute", wrap=True)
            note.setContentsMargins(16, 12, 16, 12)
            v.addWidget(note)
            self.toggle = None
            return
        info = describe(peek)
        self.info = info
        self.toggle = Disclosure(info.summary, info.summary)
        self.toggle.setAccessibleName(info.summary)
        v.addWidget(self.toggle)

        self.body = QWidget()
        b = QVBoxLayout(self.body)
        b.setContentsMargins(40, 0, 16, 14)
        b.setSpacing(8)
        for name, why in info.findings:
            b.addLayout(_mark_line("warn", [label(name, "FileName", path=True), label(why, "Mute", wrap=True)]))
        if info.more:
            b.addWidget(label(f"…and {info.more} more.", "Mute"))
        if info.findings:
            b.addSpacing(4)
        for tone, text in info.checks:
            b.addLayout(_mark_line(tone, [label(text, "Reason", wrap=True)]))
        if info.tree:
            b.addSpacing(4)
            b.addWidget(label(info.tree, "Mono", wrap=True))
        v.addWidget(self.body)

        start_open = info.needs_look if open_ is None else open_
        self.body.setVisible(start_open)
        self.toggle.setChecked(start_open)
        self.toggle.toggled.connect(self.body.setVisible)
        self.toggle.toggled.connect(self.toggled)
