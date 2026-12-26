"""The amber "No checksum file" box: why a .sha256 matters, which file name vinezip looks for, and buttons -
including one to Settings, where the warning is turned off for people who don't use checksum files.
Only shown when Settings say to warn about a missing checksum file. Shown on the Start screen (before a run)
and inside the Result card (after one). No terminal commands: whatever makes the backup makes its .sha256."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from .widgets import button, label


class FingerprintHint(QFrame):
    dismissed = Signal()
    open_settings = Signal()

    def __init__(self, title: str, body: str, after: str = "", dismiss_text: str = "Not now",
                 extra: list[QPushButton] | None = None):
        super().__init__()
        self.setObjectName("FixBox")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(6)
        v.addWidget(label(title, "Strong", wrap=True))
        v.addWidget(label(body, None, wrap=True))
        if after:
            v.addWidget(label(after, "Mute", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(10)
        for b in extra or []:
            row.addWidget(b)
        self.settings_button = button("Turn off in Settings")
        self.settings_button.setToolTip("Settings > Checksum file: choose \"Check it if it's there\"")
        self.settings_button.clicked.connect(self.open_settings.emit)
        row.addWidget(self.settings_button)
        self.dismiss_button = button(dismiss_text, "quiet")
        self.dismiss_button.clicked.connect(self._dismiss)
        row.addWidget(self.dismiss_button)
        row.addStretch(1)
        v.addLayout(row)

    def _dismiss(self) -> None:
        self.hide()
        self.dismissed.emit()
