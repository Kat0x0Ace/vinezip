"""Pieces of the Start screen: the empty screens' two tiles, the section titles, the one-line "wrong mode?"
links, the "What's age?" note and the "Save the .zip instead" link. Also the small "1 Pick a mode" /
"2 Choose a file" labels shown while nothing is picked (the first one sits in the window).
They only draw and emit signals; start_screen decides when each one shows."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from .widgets import DropTarget, FlowRow, button, label

KEYGEN = "age-keygen -o key.txt"


class SmallStep(QWidget):
    """"(1) PICK A MODE": a small filled number and a short uppercase label, pointing at what to do first."""

    def __init__(self, number: int, text: str = ""):
        super().__init__()
        self.setObjectName("SmallStep")
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        self.dot = label(str(number), "SmallStepNum")
        self.dot.setFixedSize(20, 20)
        self.dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(self.dot)
        self.title = label("", "SmallStepTitle")
        h.addWidget(self.title, 1)
        self.number = number
        self.set_text(text)

    def set_text(self, text: str) -> None:
        self.title.setText(text.upper())
        self.setAccessibleName(f"Step {self.number}: {text}")


class SectionTitle(QWidget):
    """"Your key  NEEDS YOU": a part of the Start screen's title, marked when it's the one thing still missing.
    No numbers or ticks - a part the person never touched isn't "done" (see start_model.sections)."""

    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        self.title = label("", "SectionTitle")
        h.addWidget(self.title)
        self.needs = label("NEEDS YOU", "Needs")
        h.addWidget(self.needs, 0, Qt.AlignmentFlag.AlignVCenter)
        h.addStretch(1)

    def set_section(self, title: str, needs: bool) -> None:
        self.title.setText(title)
        self.needs.setVisible(needs)
        self.setAccessibleName(f"{title}, needs you" if needs else title)


class SwapLine(QWidget):
    """One quiet line for a file that's in the wrong mode: "Just unzipping a download? No key needed. Zip & Unzip →"."""

    clicked = Signal()

    def __init__(self, text: str, link_text: str, wide: bool = True):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        h.addWidget(label(text, "Mute", wrap=wide), 1 if wide else 0)  # narrow: sits at the end of another line
        self.link = button(link_text.replace("&", "&&"), "link")  # a lone & would become a shortcut underline
        self.link.setAccessibleName(link_text)
        self.link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.link.clicked.connect(self.clicked)
        h.addWidget(self.link, 0, Qt.AlignmentFlag.AlignVCenter)


class Tile(QFrame):
    """One job on the empty screen: a title, a sentence, and the picker button(s) for it."""

    def __init__(self, title: str, body: str, buttons: list[QPushButton], note: str = ""):
        super().__init__()
        self.setObjectName("Job")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 16)
        v.setSpacing(4)
        v.addWidget(label(title, "JobTitle"))
        v.addWidget(label(body, "JobBody", wrap=True))
        if note:  # e.g. the formats it takes
            v.addSpacing(4)
            v.addWidget(label(note, "Mute", wrap=True))
        v.addStretch(1)
        v.addSpacing(10)
        v.addWidget(FlowRow(buttons, spacing=8))  # wraps onto a second line in a narrow window


class TileArea(DropTarget):
    """An empty screen: two tiles side by side in one drop area (drop anywhere here, or use a tile's button)."""

    def __init__(self, accessible_name: str, tiles: list[Tile]):
        super().__init__()
        self.setAccessibleName(accessible_name)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 16, 14)
        v.setSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(12)
        for tile in tiles:
            row.addWidget(tile, 1)
        v.addLayout(row)
        hint = label("…or drop a file or folder anywhere here.", "Mute")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(hint)


class BackupsEmpty(TileArea):
    """Backups before anything is picked: an .age to check or restore, or a file / folder to encrypt."""

    browse_age = Signal()
    browse_zip = Signal()
    browse_folder = Signal()

    def __init__(self):
        # One picker can't offer files and folders both, so a folder is a link beside the file button.
        age, zp, folder = button("Choose .age file…", "primary-small"), button("Choose file…"), button("or a folder", "link")
        folder.setAccessibleName("Choose a folder to encrypt")
        folder.setCursor(Qt.CursorShape.PointingHandCursor)
        super().__init__("Drop an .age backup, a file or a folder here", [
            Tile("Check or restore a backup",
                 "An encrypted .age file. Check proves it restores; Restore puts the files back.", [age]),
            Tile("Encrypt a file or folder", "A zip, a database dump, any file. Locks it into an .age file with "
                 "your key, then checks the copy restores.",
                 [zp, folder])])
        self.age_button, self.zip_button, self.folder_button = age, zp, folder
        self.age_button.clicked.connect(self.browse_age)
        self.zip_button.clicked.connect(self.browse_zip)
        self.folder_button.clicked.connect(self.browse_folder)


class FilesEmpty(TileArea):
    """Zip & Unzip before anything is picked: an archive to unzip, or a folder to zip."""

    browse_file = Signal()
    browse_folder = Signal()

    def __init__(self):
        file_button, folder_button = button("Choose a file to unzip…", "primary-small"), button("Choose a folder…")
        super().__init__("Drop a file to unzip or a folder to zip here", [
            Tile("Unzip", "See what's inside first. After unzipping, every file is checked against the archive and a "
                          "safety check looks for known tricks.", [file_button],
                 note=".zip · .tar.gz · .tgz · .tar.xz · .tar.bz2 · .tar"),
            Tile("Zip", "Zips a folder, then reads the zip back and checks every file byte for byte, so you know "
                        "it's complete.", [folder_button], note="makes a .zip · not encrypted")])
        self.file_button, self.folder_button = file_button, folder_button
        self.file_button.clicked.connect(self.browse_file)
        self.folder_button.clicked.connect(self.browse_folder)


class AgeNote(QWidget):
    """What age is, and how to make a key - plain text and one command, no links (the app stays offline).
    One quiet line by default (the toggle on the left, `side` on the right for another link); the note opens in a
    card below it. Never remembered as open."""

    TITLE = "What's age? How to make a key"

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        self.toggle = button("")
        self.toggle.setObjectName("AgeToggle")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._show_body)
        line.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        line.addStretch(1)
        self.side = QHBoxLayout()
        line.addLayout(self.side)
        v.addLayout(line)
        self.body = QFrame()
        self.body.setObjectName("InfoCard")
        b = QVBoxLayout(self.body)
        b.setContentsMargins(16, 12, 16, 14)
        b.setSpacing(6)
        b.addWidget(label("age is a small, free encryption tool. vinezip uses it to lock and unlock your backups with "
                          "a key file that only you hold. No key yet? Install age, then make one:", None, wrap=True))
        cmd = label(KEYGEN, "Command", selectable=True)
        cmd.setAccessibleName(f"Command: {KEYGEN}")
        b.addWidget(cmd)
        b.addWidget(label("Keep a copy somewhere safe, like your password manager. Without the key, nothing "
                          "encrypted with it can ever be opened.", "Mute", wrap=True))
        v.addWidget(self.body)
        self._show_body(False)

    def _show_body(self, shown: bool) -> None:
        self.body.setVisible(shown)
        self.toggle.setText(("\u25be  " if shown else "\u25b8  ") + self.TITLE)
        self.toggle.setAccessibleName(f"{self.TITLE} {'Expanded' if shown else 'Collapsed'}")


class QuickLink(QWidget):
    """A lead and a link on one line: "Just want the .zip back?  Save the .zip instead"."""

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


class UnpackLink(QuickLink):
    """Under the Restore folder: "Just want the .zip back? Save the .zip instead", or the way back."""

    def set_unpack(self, unpack: bool, what: str) -> None:
        self.lead.setText(f"Just want the {what} back?" if unpack else "Rather have the files?")
        self.link.setText(f"Save the {what} instead" if unpack else "Unpack the files instead")
        self.link.setAccessibleName(f"Switch to saving the {what} itself, without unpacking it" if unpack else
                                    "Switch to unpacking the files into a folder")
