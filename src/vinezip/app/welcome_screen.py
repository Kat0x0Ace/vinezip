"""First run: "What do you want to do?" - the five jobs as plain verbs, in two boxes laid out like the mode switch
above them (Backups left, Zip & Unzip right). Shown once, before any mode is chosen; the window decides when.
Picking a job, dropping a file or folder, or using the switch ends it for good (Settings value welcome=done)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QScrollArea, QVBoxLayout, QWidget

from .widgets import FileIcon, GlyphIcon, label

BACKUPS_JOBS = (("check", "Check", "Prove a backup restores. Keeps nothing.", "AGE"),
                ("extract", "Restore", "Put a backup's files back in a folder.", "AGE"),
                ("encrypt", "Encrypt", "Lock a file or folder with your key, then check it.", "key"))
FILES_JOBS = (("unzip", "Unzip", "See what's inside, unzip, check every file.", "ZIP"),
              ("zip", "Zip", "Zip a folder, then check every file.", "folder"))
BACKUP_JOBS = {job for job, *_ in BACKUPS_JOBS}  # these open Backups mode; the rest open Zip & Unzip


class JobButton(QPushButton):
    """One job: [icon] title / one line / ›. The whole row is the button."""

    def __init__(self, title: str, body: str, icon: str):
        super().__init__()
        self.setObjectName("Job")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(title)
        self.setAccessibleDescription(body)
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 10, 14, 10)
        h.setSpacing(12)
        glyph = GlyphIcon(icon) if icon in ("key", "folder") else FileIcon(icon, accent=icon == "AGE", scale=0.8)
        col = QVBoxLayout()
        col.setSpacing(1)
        title_label, body_label = label(title, "JobTitle"), label(body, "JobBody", wrap=True)
        col.addWidget(title_label)
        col.addWidget(body_label)
        go = label("›", "JobGo")
        for w in (glyph, title_label, body_label, go):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        h.addWidget(glyph, 0, Qt.AlignmentFlag.AlignVCenter)
        h.addLayout(col, 1)
        h.addWidget(go, 0, Qt.AlignmentFlag.AlignVCenter)

    def sizeHint(self):
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize()


class WelcomeScreen(QWidget):
    job_chosen = Signal(str)  # "check" / "extract" / "encrypt" / "unzip" / "zip"
    dropped = Signal(Path)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)  # anywhere on the screen
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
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
        v.addWidget(label("What do you want to do?", "H1"))
        v.addSpacing(4)
        v.addWidget(label("Pick a job. vinezip opens the right mode for it.", "Lede", wrap=True))
        v.addSpacing(16)
        callout = label("<b>↑</b>&nbsp; These two modes live in the switch at the top. You can change mode there "
                        "any time.", "Callout")  # one line: a wrapping label squeezed by AlignLeft gets clipped
        callout.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(callout, 0, Qt.AlignmentFlag.AlignLeft)
        v.addSpacing(16)

        self.jobs: dict[str, JobButton] = {}
        boxes = QHBoxLayout()
        boxes.setSpacing(14)
        boxes.addWidget(self._group("Backups", "encrypted .age files · needs your key", BACKUPS_JOBS), 1)
        boxes.addWidget(self._group("Zip & Unzip", "everyday zips · no key", FILES_JOBS), 1)
        v.addLayout(boxes)
        v.addSpacing(16)
        hint = label("or drop a file or folder anywhere - vinezip picks the mode from it", "Mute")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(hint)
        v.addStretch(1)

    def _group(self, title: str, sub: str, jobs) -> QFrame:
        box = QFrame()
        box.setObjectName("JobGroup")
        col = QVBoxLayout(box)
        col.setContentsMargins(14, 12, 14, 12)
        col.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(label(title, "JobGroupTitle"))
        head.addWidget(label(sub, "Mute", wrap=True), 1)
        col.addLayout(head)
        for job, name, text, icon in jobs:
            b = JobButton(name, text, icon)
            b.clicked.connect(lambda _=False, j=job: self.job_chosen.emit(j))
            self.jobs[job] = b
            col.addWidget(b)
        col.addStretch(1)
        return box

    # ----- drop anywhere -----

    @staticmethod
    def _local_path(e) -> Path | None:
        urls = e.mimeData().urls() if e.mimeData().hasUrls() else []
        return Path(urls[0].toLocalFile()) if len(urls) == 1 and urls[0].isLocalFile() else None

    def dragEnterEvent(self, e) -> None:
        if self._local_path(e):
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        if path := self._local_path(e):
            e.acceptProposedAction()
            self.dropped.emit(path)


def mode_for_drop(path: Path) -> str:
    """An .age goes to Backups. Everything else - an archive, a folder, anything - goes to Zip & Unzip: no key
    needed and nothing gets encrypted by surprise (the switch turns a folder into Encrypt in one click)."""
    return "backups" if path.is_file() and path.suffix.lower() == ".age" else "files"

