"""Keyboard behaviour shared by every screen.

- Buttons take focus from Tab, not from mouse clicks, so the focus ring only appears for keyboard users (Qt
  stylesheets have no :focus-visible). Exclusive groups (the tabs, the settings pickers) keep Qt's radio
  behaviour: Tab reaches the chosen one and the arrow keys move between choices.
- The screens' scroll areas aren't Tab stops: they'd be a stop that announces nothing. Focusing a control inside
  still scrolls it into view, and the mouse wheel / scroll bar work as before.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractButton, QScrollArea, QWidget


class KeyboardFocus(QObject):
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Polish and isinstance(obj, QWidget):
            apply(obj)
        return False


def apply(w: QWidget) -> None:
    if isinstance(w, QAbstractButton):
        w.setFocusPolicy(Qt.FocusPolicy.TabFocus if w.focusPolicy() & Qt.FocusPolicy.TabFocus
                         else Qt.FocusPolicy.NoFocus)
    elif type(w) is QScrollArea:  # exactly: tables and text boxes are scroll areas too, and stay focusable
        w.setFocusPolicy(Qt.FocusPolicy.NoFocus)


def install(app) -> KeyboardFocus:
    f = KeyboardFocus(app)
    app.installEventFilter(f)
    return f


def focus_soon(w: QWidget | None) -> None:
    """Move keyboard focus (and the screen reader) to w once the current layout pass is done."""
    from PySide6.QtCore import QTimer

    def go() -> None:
        try:
            if w.isVisible() and w.isEnabled():
                w.setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:  # the widget was replaced (screen re-rendered) before the timer fired
            pass

    if w is not None:
        QTimer.singleShot(0, go)
