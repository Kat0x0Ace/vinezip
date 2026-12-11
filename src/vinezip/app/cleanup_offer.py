"""The clean-up offer after a run: the key and (after a pass) the plaintext archive. Each file has its own
Delete while more than one is waiting, plus one button for all of them - so you can delete the zip and keep the
key for another backup. Every file ends up deleted or kept; `settled` fires once none is left undecided."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from .. import api
from .widgets import button, clear_layout, label

DELETED, KEPT = "deleted", "kept"


class CleanupOffer(QWidget):
    settled = Signal()

    def __init__(self, items: list[api.CleanupItem], key: Path | None, primary: bool = True):
        super().__init__()
        self.items, self.key, self.primary = items, key, primary
        self.state: dict[int, str | None] = {i: None for i in range(len(items))}  # None / DELETED / KEPT
        self.errors: dict[int, str] = {}
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(6)
        self._render()

    # ----- state -----

    def pending(self) -> list[int]:
        return [i for i, st in self.state.items() if st is None]

    def _is_key(self, i: int) -> bool:
        return self.key is not None and self.items[i].path == self.key

    def delete(self, indexes: list[int]) -> None:
        for (item, err), i in zip(api.delete_items([self.items[i] for i in indexes]), indexes):
            if err:
                self.errors[i] = err
            else:
                self.errors.pop(i, None)
                self.state[i] = DELETED
        self._changed()

    def keep(self, indexes: list[int]) -> None:
        for i in indexes:
            self.state[i] = KEPT
            self.errors.pop(i, None)
        self._changed()

    def _changed(self) -> None:
        self._render()
        if not self.pending():
            self.settled.emit()

    # ----- drawing -----

    def _render(self) -> None:
        clear_layout(self.box)
        pending = self.pending()
        for i, item in enumerate(self.items):
            self.box.addLayout(self._row(i, item, own_button=len(pending) > 1 and i in pending))
        if pending:
            self.box.addLayout(self._actions(pending))

    def _row(self, i: int, item: api.CleanupItem, own_button: bool) -> QHBoxLayout:
        line = QHBoxLayout()
        line.setSpacing(10)
        st, where = self.state[i], item.path.parent.name or str(item.path.parent)
        name = label(item.path.name, "Mono" if st == DELETED else "MonoInk", path=True)  # Mono: greyed
        if st == DELETED:  # via the stylesheet: a setFont() strike-out is lost when the label is re-polished
            name.setStyleSheet("text-decoration: line-through;")
        name.ensurePolished()
        name.setMinimumWidth(min(name.fontMetrics().horizontalAdvance(item.path.name) + 8, 380))
        name.setToolTip(str(item.path))
        line.addWidget(name)
        if i in self.errors:
            why = label(f"Couldn't delete it ({self.errors[i]}). Delete it by hand.", "ProblemTitle", wrap=True)
        elif st == KEPT:
            why = label("kept - delete it when you've finished your other backups" if self._is_key(i)
                        else "kept - delete it when you're done", "Mute", wrap=True)
        else:
            why = label(f"in {where}" + ("" if st == DELETED else f" · {item.why}"), "Mute", wrap=True)
        line.addWidget(why, 1)
        if st == DELETED:
            line.addWidget(label("Deleted ✓", "Done"))
        elif st == KEPT:
            line.addWidget(label("Kept", "Kept"))
        elif own_button:
            b = button("Delete", "small")
            b.setAccessibleName(f"Delete {item.path.name}")
            b.clicked.connect(lambda _=False, i=i: self.delete([i]))
            line.addWidget(b)
        return line

    def _actions(self, pending: list[int]) -> QHBoxLayout:
        both = len(pending) > 1
        one = self.items[pending[0]].path.name
        delete = button("Delete both" if both else f"Delete {one}", "primary-small" if self.primary else None)
        keep = button("Keep them" if both else "Keep the key" if self._is_key(pending[0]) else "Keep it", "quiet")
        delete.clicked.connect(lambda: self.delete(pending))
        keep.clicked.connect(lambda: self.keep(pending))
        self.delete_button, self.keep_button = delete, keep
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(delete)
        row.addWidget(keep)
        row.addStretch(1)
        return row
