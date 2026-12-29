"""The slim "pick up where you left off" bar on the Start screens: the last result is still there (and may have a
step waiting for a decision, like the key), one click back. It never blocks anything; the window hides it once
the step is settled and you press Done, when you dismiss it, or when a new job starts."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout

from .widgets import breakable, button, label, set_prop


def steps_left(open_steps: list[str]) -> str:
    """"1 step left: tidy up the key" / "2 steps left" ("" when nothing is waiting)."""
    if not open_steps:
        return ""
    if len(open_steps) > 1:
        return f"{len(open_steps)} steps left"
    what = open_steps[0].rstrip("?")
    return f"1 step left: {what[:1].lower()}{what[1:]}"


class ResultBar(QFrame):
    back = Signal()       # "Back to the result"
    dismissed = Signal()  # the small x: the result is let go

    def __init__(self):
        super().__init__()
        self.setObjectName("ResultBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 8, 8, 8)
        h.setSpacing(10)
        self.mark = label("", "ResultBarMark")
        h.addWidget(self.mark)
        self.text = label("", "Strong", path=True)  # the file name: plain text, may be long
        h.addWidget(self.text, 1)
        self.left = label("", "ResultBarLeft")
        h.addWidget(self.left)
        self.back_button = button("Back to the result")
        self.back_button.clicked.connect(self.back)
        h.addWidget(self.back_button)
        self.close_button = button("\u2715", "quiet")
        self.close_button.setAccessibleName("Dismiss: let this result go")
        self.close_button.setToolTip("Dismiss")
        self.close_button.clicked.connect(self.dismissed)
        h.addWidget(self.close_button)

    def show_for(self, ok: bool, name: str, word: str, open_steps: list[str]) -> None:
        set_prop(self, "tone", "ok" if ok else "bad")
        self.mark.setText("\u2713" if ok else "\u2715")
        set_prop(self.mark, "tone", "ok" if ok else "bad")
        self.text.setText(breakable(f"{name} \u00b7 {word}" if name else word))
        self.text.setToolTip(name)
        left = steps_left(open_steps)
        self.left.setText(left)
        self.left.setVisible(bool(left))
        self.setAccessibleName(f"Last result: {name} {word}. {left}".strip())
