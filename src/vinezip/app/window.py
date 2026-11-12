"""The main window: brand header, the Backup / History / Settings tabs, and the screen area."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QMainWindow, QMessageBox, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import history
from ..settings import Settings
from . import theme as th
from .logo import LogoColors, VineLogo, app_icon
from .start_screen import StartScreen
from .widgets import Backdrop, gear_icon, label

MIN_W, MIN_H = 720, 640


def _placeholder(text: str) -> QWidget:
    w = QWidget()
    w.setObjectName("Screen")
    v = QVBoxLayout(w)
    v.addStretch(1)
    lb = label(text, "Placeholder", wrap=True)
    lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
    v.addWidget(lb)
    v.addStretch(2)
    return w


class MainWindow(QMainWindow):
    theme_changed = Signal()

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle("vinezip")
        self.setMinimumSize(MIN_W, MIN_H)
        self.resize(980, 860)

        root = Backdrop()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(24, 18, 24, 24)
        outer.setSpacing(16)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        self.brand_logo = VineLogo(44, LogoColors.for_theme(th.current()))
        brand.addWidget(self.brand_logo)
        self.wordmark = label("", "Wordmark")
        self.wordmark.setTextFormat(Qt.TextFormat.RichText)
        brand.addWidget(self.wordmark)
        brand.addStretch(1)
        outer.addLayout(brand)

        card = QWidget()
        card.setObjectName("Card")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer.addWidget(card, 1)
        cv = QVBoxLayout(card)
        cv.setContentsMargins(26, 14, 26, 26)
        cv.setSpacing(20)

        tabs = QWidget()
        tabs.setObjectName("Tabs")
        tabs.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        th_row = QHBoxLayout(tabs)
        th_row.setContentsMargins(0, 0, 0, 0)
        th_row.setSpacing(4)
        self.tab_group = QButtonGroup(self)
        self.tabs: dict[str, QPushButton] = {}
        for key, text in (("start", "Backup"), ("history", "History"), ("settings", " Settings")):
            b = QPushButton(text)
            b.setObjectName("Tab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tab_group.addButton(b)
            self.tabs[key] = b
            if key == "settings":
                th_row.addStretch(1)
            th_row.addWidget(b)
        cv.addWidget(tabs)

        self.stack = QStackedWidget()
        self.stack.setObjectName("ScreenHost")
        self.start = StartScreen(settings)
        self.start.picked_changed.connect(self._title)
        self.start.start_requested.connect(self._start_requested)
        self.screens = {
            "start": self.start,
            "history": _placeholder("History arrives in milestone 4: every backup you checked, and "
                                    "\"is this download the one I verified?\""),
            "settings": _placeholder("Settings arrive in milestone 4. For now:  vinezip settings"),
        }
        for key, w in self.screens.items():
            self.stack.addWidget(w)
            self.tabs[key].clicked.connect(lambda _=False, k=key: self.show_tab(k))
        cv.addWidget(self.stack, 1)
        self.show_tab("start")
        self.apply_theme()

    def show_tab(self, key: str) -> None:
        self.tabs[key].setChecked(True)
        self.stack.setCurrentWidget(self.screens[key])
        count = len(history.read_all())
        self.tabs["history"].setText(f"History  {count}" if count else "History")

    def _title(self, name: str) -> None:
        self.setWindowTitle(f"vinezip · {name}" if name else "vinezip")

    def _start_requested(self, _state) -> None:
        QMessageBox.information(self, "vinezip", "The Running and Result screens arrive in milestone 3.\n"
                                                 "Until then, use the command line for real runs.")

    def apply_theme(self) -> None:
        t = th.current()
        self.wordmark.setText(f'vine<span style="color:{t.vine}">zip</span>')
        colors = LogoColors.for_theme(t)
        self.brand_logo.set_colors(colors)
        self.tabs["settings"].setIcon(gear_icon(t.q("mute")))
        self.setWindowIcon(app_icon(LogoColors.for_theme(th.resolve("dark")), "#13261b"))
        self.start.render()  # recreates painted pieces with the new colours
        self.centralWidget().update()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == e.Type.ActivationChange and self.isActiveWindow():
            self.start.refresh_key()
