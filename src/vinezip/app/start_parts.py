"""Pieces of the Backups Start screen: the empty screen's two tiles, the numbered step headings, the one-line
"wrong mode?" links, the "What's age?" note and the Quick check link inside the Check card.
They only draw and emit signals; start_screen decides when each one shows."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from .widgets import DropTarget, FlowRow, PillDot, button, label, set_prop

KEYGEN = "age-keygen -o key.txt"


class StepHeading(QWidget):
    """"1  Your backup": a numbered circle (a check once that step is done) and the step's name."""

    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        self.dot = PillDot("1")
        self.dot.setObjectName("StepNum")
        self.dot.setFixedSize(30, 30)
        self.dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(self.dot)
        self.title = label("", "StepTitle")
        h.addWidget(self.title, 1)

    def set_step(self, number: int, title: str, state: str) -> None:
        """state: "done" / "now" / "todo"."""
        self.dot.mark = "check" if state == "done" else str(number)
        self.dot.setText("" if state == "done" else str(number))
        set_prop(self.dot, "state", state)
        self.dot.update()
        self.title.setText(title)
        set_prop(self.title, "state", state)
        self.setAccessibleName(f"Step {number}: {title}, {'done' if state == 'done' else 'to do'}")


class SwapLine(QWidget):
    """One quiet line for a file that's in the wrong mode: "Just unzipping a download? No key needed. Zip & Unzip →"."""

    clicked = Signal()

    def __init__(self, text: str, link_text: str):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        h.addWidget(label(text, "Mute", wrap=True), 1)
        self.link = button(link_text.replace("&", "&&"), "link")  # a lone & would become a shortcut underline
        self.link.setAccessibleName(link_text)
        self.link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.link.clicked.connect(self.clicked)
        h.addWidget(self.link, 0, Qt.AlignmentFlag.AlignVCenter)


class Tile(QFrame):
    """One job on the empty screen: a title, a sentence, and the picker button(s) for it."""

    def __init__(self, title: str, body: str, buttons: list[QPushButton]):
        super().__init__()
        self.setObjectName("Job")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 16)
        v.setSpacing(4)
        v.addWidget(label(title, "JobTitle"))
        v.addWidget(label(body, "JobBody", wrap=True))
        v.addStretch(1)
        v.addSpacing(10)
        v.addWidget(FlowRow(buttons, spacing=8))  # wraps onto a second line in a narrow window


class BackupsEmpty(DropTarget):
    """The Backups screen before anything is picked: drop anywhere here, or use a tile's button."""

    browse_age = Signal()
    browse_zip = Signal()
    browse_folder = Signal()

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Drop an .age backup, a zip or a folder here")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 16, 14)
        v.setSpacing(12)
        tiles = QHBoxLayout()
        tiles.setSpacing(12)
        self.age_button = button("Choose .age file…", "primary-small")
        self.age_button.clicked.connect(self.browse_age)
        tiles.addWidget(Tile("Check or restore a backup",
                             "An encrypted .age file. Check proves it restores; Restore puts the files back.",
                             [self.age_button]), 1)
        self.zip_button, self.folder_button = button("Choose zip…"), button("Choose folder…")
        self.zip_button.clicked.connect(self.browse_zip)
        self.folder_button.clicked.connect(self.browse_folder)
        tiles.addWidget(Tile("Encrypt a zip or folder",
                             "Locks it into an .age file with your key, then checks the copy restores.",
                             [self.zip_button, self.folder_button]), 1)
        v.addLayout(tiles)
        hint = label("…or drop a file or folder anywhere here.", "Mute")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(hint)


class AgeNote(QFrame):
    """What age is, and how to make a key - plain text and one command, no links (the app stays offline)."""

    def __init__(self):
        super().__init__()
        self.setObjectName("InfoCard")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(6)
        v.addWidget(label("What's age?", "Strong"))
        v.addWidget(label("age is a small, free encryption tool. vinezip uses it to lock and unlock your backups with "
                          "a key file that only you hold. No key yet? Install age, then make one:", None, wrap=True))
        cmd = label(KEYGEN, "Command", selectable=True)
        cmd.setAccessibleName(f"Command: {KEYGEN}")
        v.addWidget(cmd)
        v.addWidget(label("Keep a copy somewhere safe, like your password manager. Without the key, nothing "
                          "encrypted with it can ever be opened.", "Mute", wrap=True))


class QuickLink(QWidget):
    """Inside the Check card: "In a hurry? Quick check - reads every file without unpacking.", or the way back."""

    clicked = Signal()

    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 6, 0, 0)
        h.setSpacing(6)
        self.lead = label("", "ActionBody")
        self.link = button("", "link")
        self.link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.link.clicked.connect(self.clicked)
        h.addWidget(self.lead)
        h.addWidget(self.link)
        h.addStretch(1)
        self.lead.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_quick(self, quick: bool) -> None:
        self.lead.setText("Want the full test-restore?" if quick else "In a hurry?")
        self.link.setText("Full test-restore instead" if quick else "Quick check")
        self.link.setAccessibleName("Switch to the full test-restore" if quick else
                                    "Switch to Quick check: reads every file without unpacking")
