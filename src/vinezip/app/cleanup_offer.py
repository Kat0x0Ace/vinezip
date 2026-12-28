"""The clean-up offer after a run: the key and (after a pass) the plaintext archive. Each file has its own
Delete while more than one is waiting, plus one button for all of them - so you can delete the zip and keep the
key for another backup. An opt_in item (the key, unless Settings say you keep another copy) is never part of the
all-at-once button: it only goes with its own Delete, and leaving it alone keeps it. `settled` fires once every
other file is deleted or kept (or, when only opt_in files are offered, once those are)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from .. import api
from .widgets import button, clear_layout, label

DELETED, KEPT = "deleted", "kept"


def confirm_key_delete(parent: QWidget, name: str) -> bool:
    """Deleting a key can't be undone, and without it every backup made with it is lost: ask once."""
    box = QMessageBox(QMessageBox.Icon.Warning, f"Delete {name}?",
                      f"Delete {name}?\n\nOnly do this if you keep another copy, like in your password manager. "
                      "Without the key, every backup made with it can never be opened.",
                      QMessageBox.StandardButton.NoButton, parent)
    delete = box.addButton("Delete the key", QMessageBox.ButtonRole.DestructiveRole)
    keep = box.addButton("Keep it", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(keep)  # Enter keeps it; Esc too
    box.setEscapeButton(keep)
    box.exec()
    return box.clickedButton() is delete


class CleanupOffer(QWidget):
    settled = Signal()

    def __init__(self, items: list[api.CleanupItem], key: Path | None, primary: bool = True, ask_keep: bool = True):
        super().__init__()
        self.items, self.key, self.primary = items, key, primary
        self.ask_keep = ask_keep  # False: nothing has to be decided, a file left alone is simply kept
        self.state: dict[int, str | None] = {i: None for i in range(len(items))}  # None / DELETED / KEPT
        self.errors: dict[int, str] = {}
        self._settled = False
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(6)
        self._render()

    # ----- state -----

    def pending(self) -> list[int]:
        return [i for i, st in self.state.items() if st is None]

    def bulk(self) -> list[int]:
        """Undecided files the all-at-once button covers: never an opt_in one."""
        return [i for i in self.pending() if not self.items[i].opt_in]

    def is_settled(self) -> bool:
        if any(not item.opt_in for item in self.items):
            return not self.bulk()
        return not self.pending()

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

    def _delete_own(self, i: int) -> None:
        """A file's own Delete. A key nobody said has another copy (opt_in) is confirmed first."""
        item = self.items[i]
        if item.opt_in and self._is_key(i) and not confirm_key_delete(self, item.path.name):
            return
        self.delete([i])

    def keep(self, indexes: list[int]) -> None:
        for i in indexes:
            self.state[i] = KEPT
            self.errors.pop(i, None)
        self._changed()

    def _changed(self) -> None:
        self._render()
        if self.is_settled() and not self._settled:
            self._settled = True
            self.settled.emit()

    # ----- drawing -----

    def _render(self) -> None:
        clear_layout(self.box)
        pending, bulk = self.pending(), self.bulk()
        # One opt_in file waiting on its own: its Delete sits next to Keep, not out at the end of its row
        alone = (pending[0] if not bulk and len(pending) == 1 and self.ask_keep and not self.is_settled()
                 else None)
        for i, item in enumerate(self.items):
            own = i in pending and (item.opt_in or len(bulk) > 1) and i != alone
            self.box.addLayout(self._row(i, item, own_button=own))
        if bulk:
            self.box.addLayout(self._actions(bulk, pending))
        elif pending and self.ask_keep and not self.is_settled():  # only opt_in files offered: a way to say "keep it"
            self.box.addLayout(self._actions([], pending, alone=alone))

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
            b.clicked.connect(lambda _=False, i=i: self._delete_own(i))
            line.addWidget(b)
        return line

    def _actions(self, bulk: list[int], pending: list[int], alone: int | None = None) -> QHBoxLayout:
        """The all-at-once Delete (only `bulk`, never an opt_in file) and Keep (every undecided file). `alone`: a
        lone opt_in file's own Delete, which asks first when it's the key."""
        row = QHBoxLayout()
        row.setSpacing(10)
        self.delete_button = None
        if alone is not None:
            name = self.items[alone].path.name
            own = button("Delete the key…" if self._is_key(alone) else "Delete…", "small")
            own.setAccessibleName(f"Delete {name}")
            own.clicked.connect(lambda: self._delete_own(alone))
            row.addWidget(own)
        if bulk:
            one = self.items[bulk[0]].path.name
            delete = button("Delete both" if len(bulk) > 1 else f"Delete {one}",
                            "primary-small" if self.primary else None)
            delete.clicked.connect(lambda: self.delete(bulk))
            self.delete_button = delete
            row.addWidget(delete)
        keep = button("Keep them" if len(pending) > 1 else "Keep the key" if self._is_key(pending[0])
                      else "Keep it", "quiet")
        keep.clicked.connect(lambda: self.keep(pending))
        self.keep_button = keep
        row.addWidget(keep)
        row.addStretch(1)
        return row
