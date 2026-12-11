"""The amber "No server fingerprint" box: why it matters, the command that makes the .sha256, and its buttons.
Shown on the Start screen (before a run) and inside the Result card (after one)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication, QTextOption
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QSizePolicy, QTextEdit, QVBoxLayout

from . import fingerprint
from .widgets import button, label


class CommandText(QTextEdit):
    """Read-only, selectable command that wraps anywhere - a QLabel only wraps at spaces, so a long path
    would push the card wider than the window. A selection copies the exact text (no hidden break characters)."""

    def __init__(self, text: str):
        super().__init__()
        self.setObjectName("Command")
        self.setReadOnly(True)
        self.setPlainText(text)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(0)  # padding comes from the #Command stylesheet rule
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def _fit(self, size) -> None:
        m = self.contentsMargins()
        self.setFixedHeight(int(size.height()) + m.top() + m.bottom() + 2)

    def minimumSizeHint(self) -> QSize:
        return QSize(80, super().minimumSizeHint().height())


class FingerprintHint(QFrame):
    dismissed = Signal()

    def __init__(self, sidecar: Path, title: str, body: str, after: str = "", dismiss_text: str = "Not now",
                 extra: list[QPushButton] | None = None):
        super().__init__()
        self.setObjectName("FixBox")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(6)
        v.addWidget(label(title, "Strong", wrap=True))
        v.addWidget(label(body, None, wrap=True))
        self.command = fingerprint.command(sidecar)
        cmd = CommandText(self.command)
        cmd.setAccessibleName("Command to save the server's fingerprint")
        v.addWidget(cmd)
        if after:
            v.addWidget(label(after, "Mute", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.copy_button = button("Copy command")
        self.copy_button.clicked.connect(self._copy)
        row.addWidget(self.copy_button)
        for b in extra or []:
            row.addWidget(b)
        self.dismiss_button = button(dismiss_text, "quiet")
        self.dismiss_button.clicked.connect(self._dismiss)
        row.addWidget(self.dismiss_button)
        row.addStretch(1)
        v.addLayout(row)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.command)
        self.copy_button.setText("Copied ✓")

    def _dismiss(self) -> None:
        self.hide()
        self.dismissed.emit()
