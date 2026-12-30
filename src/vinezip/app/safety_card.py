"""The Safety check card on the Result screen after unzipping a plain archive (safety.py does the checking).

One line when nothing was found; opens by itself when something was. Each flagged file is named with what's wrong
and what to do; "Delete the N flagged files" asks first, and only ever deletes inside the unzipped folder.
When Windows Defender found malware, ThreatActions (in the problem card above) offers to delete the whole folder and
the archive instead - after asking, naming both.
Wording rule: never call a file "safe" - the card always ends with what these checks can't do.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from .. import safety as sf
from ..peek import visible
from .widgets import Disclosure, button, clear_layout, label

MARKS = {sf.OK: ("✓", None), sf.WARN: ("!", "warn"), sf.NA: ("–", "quiet"), sf.THREAT: ("✕", "bad"),
         sf.BAD: ("✕", "bad"), sf.LOOK: ("!", "warn"), sf.NOTICE: ("!", "warn")}
HONEST = "These checks catch known tricks. They can't prove a file is harmless - only open what you expected to get, " \
         "from someone you trust."
MAX_FLAGS = 8  # more than this and the rest are summed up (the full report lists every one)


def _line(tone: str, widgets: list[QWidget]) -> QHBoxLayout:
    glyph, mark_tone = MARKS[tone]
    line = QHBoxLayout()
    line.setSpacing(8)
    mark = label(glyph, "ReasonMark")
    if mark_tone:
        mark.setProperty("tone", mark_tone)
    mark.setFixedSize(16, 20)
    mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
    line.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(1)
    for w in widgets:
        col.addWidget(w)
    line.addLayout(col, 1)
    return line


def summary(rep: sf.SafetyReport) -> str:
    if not rep.flags:
        return f"Safety check · Nothing found · {len(rep.lines)} checks"
    if rep.threats:
        return "Safety check · Windows Defender found malware"
    if rep.only_notices:
        n = len(rep.flags)
        return f"Safety check · {n} {'notice' if n == 1 else 'notices'}"
    n = rep.count
    return f"Safety check · {n:,} {'file needs' if n == 1 else 'files need'} a look"


class SafetyCard(QFrame):
    toggled = Signal(bool)  # the user opened or closed it (remembered for the next clean result)

    def __init__(self, rep: sf.SafetyReport, open_when_clean: bool = False):
        super().__init__()
        self.setObjectName("Report")
        self.rep = rep
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        text = summary(rep)
        self.toggle = Disclosure(text, text)
        self.toggle.setAccessibleName(text)
        v.addWidget(self.toggle)

        self.body = QWidget()
        b = QVBoxLayout(self.body)
        b.setContentsMargins(40, 0, 16, 14)
        b.setSpacing(8)
        for f in rep.flags[:MAX_FLAGS]:
            b.addLayout(_line(f.level, [label(f.title, "FileName", wrap=True), label(f.detail, "Mute", wrap=True)]))
        if len(rep.flags) > MAX_FLAGS:
            b.addWidget(label(f"…and {len(rep.flags) - MAX_FLAGS} more (see the full report).", "Mute"))
        if rep.flags:
            b.addSpacing(6)
        for ln in rep.lines:
            widgets = [label(ln.text, "Reason", wrap=True)]
            if ln.sub:
                widgets.append(label(ln.sub, "Mute", wrap=True))
            b.addLayout(_line(ln.tone, widgets))
        b.addSpacing(4)
        b.addWidget(label(HONEST, "Mute", wrap=True))

        self.delete_button = None
        self.done_label = None
        self.actions = QHBoxLayout()
        b.addLayout(self.actions)
        targets = sf.deletable(rep)
        if targets:
            n = len(targets)
            self.delete_button = button(f"Delete the {n} flagged {'file' if n == 1 else 'files'}", "danger")
            self.delete_button.clicked.connect(self._ask_delete)
            self.actions.addWidget(self.delete_button)
            self.actions.addStretch(1)
        v.addWidget(self.body)

        start_open = bool(rep.flags) or open_when_clean
        self.body.setVisible(start_open)
        self.toggle.setChecked(start_open)
        self.toggle.toggled.connect(self.body.setVisible)
        self.toggle.toggled.connect(self.toggled)

    def _ask_delete(self) -> None:
        targets = sf.deletable(self.rep)
        names = "\n".join(f"  {visible(f.path)}" for f in targets[:12]) + (f"\n  …and {len(targets) - 12} more"
                                                                   if len(targets) > 12 else "")
        answer = QMessageBox.question(self, "Delete the flagged files?",
                                      f"These will be deleted from the unzipped folder:\n\n{names}\n\n"
                                      "Nothing else is touched. This can't be undone.")
        if answer == QMessageBox.StandardButton.Yes:
            self.delete(targets)

    def delete(self, targets: list[sf.Flag]) -> None:
        results = sf.delete_flagged(self.rep, targets)
        failed = [(f, why) for f, why in results if why]
        done = len(results) - len(failed)
        clear_layout(self.actions)
        text = f"Deleted {done} {'file' if done == 1 else 'files'}." if done else ""
        if failed:
            text += " Couldn't delete: " + "; ".join(f"{f.path} ({why})" for f, why in failed)
        self.done_label = label(text.strip(), "Mute", wrap=True)
        self.actions.addWidget(self.done_label, 1)


class ThreatActions(QWidget):
    """"Delete the folder and the archive" (asks first, names both) and "Open Windows Security"."""

    def __init__(self, rep: sf.SafetyReport):
        super().__init__()
        self.rep = rep
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(10)
        self.delete_button = button("Delete the folder and the archive", "danger")
        self.delete_button.clicked.connect(self._ask)
        self.row.addWidget(self.delete_button)
        if sys.platform == "win32":
            security = button("Open Windows Security", "quiet")
            security.setToolTip("Run a full scan of this computer from there.")
            security.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("windowsdefender://threat")))
            self.row.addWidget(security)
        self.row.addStretch(1)
        self.done_label = None

    def _ask(self) -> None:
        answer = QMessageBox.question(self, "Delete the folder and the archive?",
                                      f"These will be deleted:\n\n  {self.rep.folder}  (the whole folder)\n"
                                      f"  {self.rep.source}\n\nThis can't be undone.")
        if answer == QMessageBox.StandardButton.Yes:
            self.delete()

    def delete(self) -> None:
        results = sf.delete_folder_and_archive(self.rep)
        failed = [(p, why) for p, why in results if why]
        clear_layout(self.row)
        text = ("Deleted the folder and the archive." if not failed
                else "Couldn't delete: " + "; ".join(f"{p} ({why})" for p, why in failed))
        self.done_label = label(text, "Mute", wrap=True)
        self.row.addWidget(self.done_label, 1)
