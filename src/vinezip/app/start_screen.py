"""The Start screen, in numbered steps. Backups: pick an .age (Check or Restore) or a zip / folder (Encrypt), then
your key, then the big button. Zip & Unzip: pick an archive (see what's inside, choose where it goes) or a folder.
All decisions come from start_model; this file only draws them and turns clicks into model calls."""
from __future__ import annotations

import html

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QApplication, QFileDialog, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout,
                               QWidget)

from ..settings import Settings
from ..settings import load as load_settings
from ..settings import save as save_settings
from . import a11y
from . import start_model as sm
from . import start_rows as rows
from . import theme as th
from .hint import FingerprintHint
from .inside_card import InsideCard
from .start_parts import AgeNote, BackupsEmpty, FilesEmpty, QuickLink, SmallStep, StepHeading, SwapLine, UnpackLink
from .widgets import ActionCard, MoreBelow, button, clear_layout, label, section_label

ACTION_TITLE = {sm.VERIFY: "Check", sm.RESTORE: "Restore"}
QUICK_TEXT = ("Quick check", "Reads every file inside without unpacking it. Nothing is kept.")
HEADLINE = {
    sm.BACKUPS: ("Check, restore or encrypt a backup.",
                 "vinezip unlocks an encrypted backup, checks every file inside, and cleans up after itself."),
    sm.FILES: ("Unzip or zip, and check every file.",
               "No key needed. See what's inside before you unzip; every file is checked after."),
}


ARCHIVE_TYPES = "*.zip *.tar.gz *.tgz *.tar.xz *.txz *.tar.bz2 *.tbz2 *.tbz *.tar"  # file-picker filter


class _ScanSignals(QObject):
    done = Signal(object)


class _FolderScan(QRunnable):
    def __init__(self, picked: sm.Picked):
        super().__init__()
        self.picked, self.signals = picked, _ScanSignals()

    def run(self) -> None:
        try:
            self.signals.done.emit(sm.scan_folder(self.picked))
        except OSError:
            pass  # the size line just stays blank


def _with_step(step: SmallStep, area: QWidget) -> QVBoxLayout:
    """A small "2 Choose a file" label sitting just above the empty screen's drop area."""
    lay = QVBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    lay.addWidget(step)
    lay.addWidget(area)
    return lay


class StartScreen(QWidget):
    start_requested = Signal(object)  # a ready StartState
    picked_changed = Signal(str)      # file name for the window title ("" when cleared)
    mode_requested = Signal(str)      # "Switch to Backups" on an .age picked in Zip & Unzip mode
    open_settings = Signal()          # "Turn off in Settings" on the missing-checksum hint
    empty_changed = Signal(bool)      # nothing picked: the window shows "1 Pick a mode" above its switch

    def __init__(self, settings: Settings):
        super().__init__()
        self.setObjectName("Screen")
        self.settings = settings
        self.state = sm.with_key(sm.StartState(mode=settings.opening_mode), settings.key_path())
        self._inside_open: dict[Path, bool] = {}  # "What's inside" opened / closed by the user, per file
        self._key_is_custom = bool(settings.key_file)  # a key you chose before is remembered in Settings
        self._scans: list[_FolderScan] = []
        # Watch the key's folder so key.txt is noticed the moment it's downloaded (or deleted), even while
        # this window is in the background. Only the folder listing is watched; the key is never opened.
        self._key_watcher = QFileSystemWatcher(self)
        self._key_watcher.directoryChanged.connect(lambda _path: self.refresh_key())
        self._watch_key_folder()
        # Same for the picked backup's folder: the server's .sha256 is noticed as soon as it's saved there.
        self._file_watcher = QFileSystemWatcher(self)
        self._file_watcher.directoryChanged.connect(lambda _path: self.recheck_fingerprint())
        self._hint_dismissed: set[Path] = set()

        # Scrolling body above a pinned footer, so the big button is always visible.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        body.setObjectName("Screen")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self.more_below = MoreBelow(scroll)  # e.g. "What's inside" opened pushes the rest under the edge
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 12, 8)
        v.setSpacing(0)
        self.h1 = label("", "H1")
        v.addWidget(self.h1)
        v.addSpacing(4)
        self.lede = label("", "Lede", wrap=True)
        v.addWidget(self.lede)
        v.addSpacing(18)

        self.empty_section = QWidget()  # Backups, nothing picked yet
        ev = QVBoxLayout(self.empty_section)
        ev.setContentsMargins(0, 0, 0, 0)
        ev.setSpacing(14)
        self.empty = BackupsEmpty()
        ev.addLayout(_with_step(SmallStep(2, "Choose a file, or drop one"), self.empty))
        self.empty.dropped.connect(self.pick_path)
        self.empty.browse_age.connect(lambda: self._browse_file("age"))
        self.empty.browse_zip.connect(lambda: self._browse_file("zip"))
        self.empty.browse_folder.connect(self._browse_folder)
        to_files = SwapLine("Just unzipping a download? No key needed - that's Zip & Unzip.", "Zip & Unzip →")
        to_files.clicked.connect(lambda: self.mode_requested.emit(sm.FILES))
        self.to_files = to_files
        ev.addWidget(to_files)
        self.age_note = AgeNote()
        ev.addWidget(self.age_note)
        v.addWidget(self.empty_section)

        self.files_empty_section = QWidget()  # Zip & Unzip, nothing picked yet
        zv = QVBoxLayout(self.files_empty_section)
        zv.setContentsMargins(0, 0, 0, 0)
        zv.setSpacing(14)
        self.files_empty = FilesEmpty()
        zv.addLayout(_with_step(SmallStep(2, "Choose what to unzip or zip"), self.files_empty))
        self.files_empty.dropped.connect(self.pick_path)
        self.files_empty.browse_file.connect(self._browse_file)
        self.files_empty.browse_folder.connect(self._browse_folder)
        to_backups = SwapLine("Have an encrypted .age backup? It needs your key - that's Backups.", "Backups →")
        to_backups.clicked.connect(lambda: self.mode_requested.emit(sm.BACKUPS))
        self.to_backups = to_backups
        zv.addWidget(to_backups)
        v.addWidget(self.files_empty_section)

        self.file_heading = StepHeading()
        v.addWidget(self.file_heading)
        v.addSpacing(8)
        self.file_slot = QVBoxLayout()
        v.addLayout(self.file_slot)
        v.addSpacing(20)

        self.action_section = QWidget()  # an .age: Check or Restore
        a = QVBoxLayout(self.action_section)
        a.setContentsMargins(0, 0, 0, 20)
        a.setSpacing(8)
        self.action_heading = StepHeading()
        a.addWidget(self.action_heading)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.action_cards: dict[str, ActionCard] = {}
        for i, act in enumerate(sm.AGE_CARDS):
            card = ActionCard(ACTION_TITLE[act], "")
            card.body.setTextFormat(Qt.TextFormat.RichText)  # bold promise first; the text is escaped
            card.clicked.connect(lambda _=False, act=act: self._choose(act))
            grid.addWidget(card, 0, i)
            self.action_cards[act] = card
        self.quick_link = QuickLink()
        self.quick_link.clicked.connect(self._toggle_quick)
        check = self.action_cards[sm.VERIFY].layout()
        check.insertWidget(check.count() - 1, self.quick_link)  # above the card's closing stretch
        self.unpack_link = UnpackLink()
        self.unpack_link.clicked.connect(self._toggle_unpack)
        restore = self.action_cards[sm.RESTORE].layout()
        restore.insertWidget(restore.count() - 1, self.unpack_link)
        a.addLayout(grid)
        v.addWidget(self.action_section)

        self.plan_section = QWidget()  # a zip or folder in Backups: Encrypt, spelled out
        pv = QVBoxLayout(self.plan_section)
        pv.setContentsMargins(0, 0, 0, 20)
        pv.setSpacing(8)
        self.plan_heading = StepHeading()
        pv.addWidget(self.plan_heading)
        self.plan_text = label("", None, wrap=True)
        self.plan_text.setContentsMargins(40, 0, 0, 0)
        pv.addWidget(self.plan_text)
        v.addWidget(self.plan_section)

        self.folder_section = QWidget()
        fv = QVBoxLayout(self.folder_section)
        fv.setContentsMargins(0, 0, 0, 20)
        fv.setSpacing(8)
        self.folder_heading = StepHeading()  # Zip & Unzip: step 2
        fv.addWidget(self.folder_heading)
        self.folder_label = section_label("Restore into")  # Backups: part of step 2, under the cards
        fv.addWidget(self.folder_label)
        self.folder_slot = QVBoxLayout()
        fv.addLayout(self.folder_slot)
        v.addWidget(self.folder_section)

        self.key_section = QWidget()
        kv = QVBoxLayout(self.key_section)
        kv.setContentsMargins(0, 0, 0, 0)
        kv.setSpacing(8)
        self.key_heading = StepHeading()
        kv.addWidget(self.key_heading)
        self.key_slot = QVBoxLayout()
        kv.addLayout(self.key_slot)
        v.addWidget(self.key_section)
        v.addStretch(1)

        sep = QWidget()
        sep.setObjectName("Sep")
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer.addSpacing(10)
        outer.addWidget(sep)
        outer.addSpacing(18)
        foot = QHBoxLayout()
        foot.setSpacing(16)
        self.offline = label("", "Offline")
        self.offline.setTextFormat(Qt.TextFormat.RichText)  # fixed text only, never file names
        foot.addWidget(self.offline)
        self.summary = label("", "Mute", wrap=True)  # plain text: it holds file names
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        foot.addWidget(self.summary, 1)
        foot.addStretch(0)
        self.go = button("Choose a backup", "primary")
        self.go.clicked.connect(self._go)
        foot.addWidget(self.go)
        outer.addLayout(foot)
        self.render()

    # ----- events -----

    def pick_path(self, path: Path) -> None:
        keyboard = self.isAncestorOf(QApplication.focusWidget())  # buttons only take focus from the keyboard
        picked = sm.inspect(path)
        self.state = sm.pick(self.state, picked, self.settings.check)
        if picked.kind == "folder":
            scan = _FolderScan(picked)
            scan.signals.done.connect(self._scan_done)
            self._scans.append(scan)
            QThreadPool.globalInstance().start(scan)
        self.render()
        if keyboard and self.state.usable:  # the button that had focus is gone: continue at the big button
            a11y.focus_soon(self.go if self.go.isEnabled() else None)

    def _scan_done(self, picked: sm.Picked) -> None:
        self._scans = [s for s in self._scans if s.picked.path != picked.path]
        if self.state.picked and self.state.picked.path == picked.path:  # still the same pick
            self.state = replace(self.state, picked=picked)
            self.render()

    def refresh_picked(self) -> None:
        """After a run, look at the file again (it may now be encrypted, or deleted by clean-up)."""
        p = self.state.picked
        if p and p.path.exists():
            fresh = sm.inspect(p.path)
            self.state = replace(self.state, picked=replace(fresh, files=p.files, size=fresh.size or p.size))
        elif p:
            self.state = sm.pick(self.state, None, self.settings.check)
        self.state = sm.with_key(self.state, self.state.key)
        self.render()

    def clear(self) -> None:
        self.state = sm.pick(self.state, None, self.settings.check)
        self.render()

    def set_mode(self, mode: str) -> None:
        """Backups <-> Zip & Unzip (from the switch in the window header). The picked file stays."""
        self.state = sm.set_mode(self.state, mode, self.settings.check)
        self.render()

    def _go(self) -> None:
        if sm.go_switches_mode(self.state):  # an .age in Zip & Unzip: open it in Backups, file and all
            self.mode_requested.emit(sm.BACKUPS)
        elif sm.go_adds_key(self.state):  # only the key is missing: the big button picks it
            self._browse_key()
        else:
            self.start_requested.emit(self.state)

    def _browse_file(self, kind: str = "") -> None:
        if self.state.mode == sm.FILES:
            title, types = "Choose a file to unzip", f"Archives ({ARCHIVE_TYPES});;All files (*)"
        elif kind == "age":
            title, types = "Choose an .age backup", "Backups (*.age);;All files (*)"
        elif kind == "zip":
            title, types = "Choose a file to encrypt", f"All files (*);;Archives ({ARCHIVE_TYPES})"
        else:
            title, types = "Choose a backup", f"Backups (*.age {ARCHIVE_TYPES});;All files (*)"
        path, _ = QFileDialog.getOpenFileName(self, title, str(self._start_dir()), types)
        if path:
            self.pick_path(Path(path))

    def _browse_folder(self) -> None:
        title = "Choose a folder to zip" if self.state.mode == sm.FILES else "Choose a folder to back up"
        path = QFileDialog.getExistingDirectory(self, title, str(self._start_dir()))
        if path:
            self.pick_path(Path(path))

    def browse_for(self, job: str) -> None:
        """A first-run job: the matching picker, then that job chosen for what was picked (if it fits it)."""
        if job == "zip":
            self._browse_folder()
            return
        if job == "unzip":
            self._browse_file()
            return
        if job == "encrypt":  # a file OR a folder: one picker can't offer both, the Encrypt tile has a button each
            self.empty.zip_button.setFocus()
            return
        title, types, action = {
            "check": ("Choose an .age backup to check", "Backups (*.age)", sm.VERIFY),
            "extract": ("Choose an .age backup to restore", "Backups (*.age)", sm.RESTORE),
        }[job]
        types = f"{types};;All files (*)"
        path, _ = QFileDialog.getOpenFileName(self, title, str(self._start_dir()), types)
        if path:
            self.pick_path(Path(path))
            self.choose(action)

    def _start_dir(self) -> Path:
        downloads = Path.home() / "Downloads"
        return downloads if downloads.is_dir() else Path.home()

    def _choose(self, action: str) -> None:
        self.state = sm.choose_action(self.state, action)
        self.render()

    def choose(self, action: str, quick: bool | None = None) -> None:
        """Pre-select an action (used by History's "Check it now")."""
        self.state = sm.choose_action(self.state, action)
        if quick is not None:
            self.state = replace(self.state, quick=quick)
        self.render()

    def _toggle_quick(self) -> None:
        """The link inside the Check card: Quick check <-> full test-restore (choosing Check if it wasn't)."""
        quick = not self.state.quick if self.state.action == sm.VERIFY else True
        self.state = replace(sm.choose_action(self.state, sm.VERIFY), quick=quick)
        self.render()
        a11y.focus_soon(self.quick_link.link)  # the link is still there, with its new text

    def _toggle_unpack(self) -> None:
        """The link inside the Restore card: unpack the files <-> save the archive itself (choosing Restore)."""
        unpack = not self.state.unpack if self.state.action == sm.RESTORE else False
        self.state = sm.set_unpack(sm.choose_action(self.state, sm.RESTORE), unpack)
        self.render()
        a11y.focus_soon(self.unpack_link.link)  # the link is still there, with its new text

    def _browse_restore_folder(self) -> None:
        title = ("Unzip into" if self.state.mode == sm.FILES else
                 "Save into" if not self.state.unpack else "Restore into (a new or empty folder)")
        path = QFileDialog.getExistingDirectory(self, title, str(self._start_dir()))
        if path:
            self.state = sm.choose_restore_folder(self.state, Path(path))
            self.render()

    def _browse_zip_target(self) -> None:
        start = self.state.zip_to or (self.state.picked.path.parent / f"{self.state.picked.name}.zip")
        # No overwrite prompt from the dialog: vinezip refuses a taken name itself, with its own message.
        path, _ = QFileDialog.getSaveFileName(self, "Save the zip as", str(start), "Zip files (*.zip)",
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            self.state = sm.choose_zip_target(self.state, Path(path))
            self.render()

    def _browse_key(self) -> None:
        start = self.state.key.parent if self.state.key else self._start_dir()
        path, _ = QFileDialog.getOpenFileName(self, "Choose your age key file", str(start),
                                              "Key files (*.txt *.key);;All files (*)")
        if path:  # only the path is kept: vinezip never opens the key itself
            self._key_is_custom = True
            self.state = sm.with_key(self.state, Path(path))
            self._remember_key(Path(path))
            self._watch_key_folder()
            self.render()

    def _remember_key(self, key: Path) -> None:
        """Save where the chosen key is (any name), so it's there next time. Only the location, never the key."""
        self.settings.key_file = str(key)
        fresh = load_settings()  # save on top of what's on disk, so nothing else is overwritten
        fresh.key_file = str(key)
        try:
            save_settings(fresh)
        except OSError:
            pass  # only the memory is lost: the key still works for this run

    def _watch_key_folder(self) -> None:
        if old := self._key_watcher.directories():
            self._key_watcher.removePaths(old)
        folder = self.state.key.parent if self.state.key else None
        if folder and folder.is_dir():
            self._key_watcher.addPath(str(folder))

    def refresh_key(self) -> None:
        """key.txt may have just been downloaded or deleted (folder watcher, or the window regaining focus)."""
        before = self.state.key_found
        self.state = sm.with_key(self.state, self.state.key)
        if self.state.key_found != before:
            self.render()

    def _watch_backup_folder(self) -> None:
        p = self.state.picked
        folder = str(p.path.parent) if p and p.kind in ("age", "plain", "single") and p.path.parent.is_dir() else None
        if self._file_watcher.directories() != ([folder] if folder else []):
            if old := self._file_watcher.directories():
                self._file_watcher.removePaths(old)
            if folder:
                self._file_watcher.addPath(folder)

    def recheck_fingerprint(self) -> None:
        """Something changed in the backup's folder: look for its .sha256 again (only the small sidecar is read)."""
        p = self.state.picked
        if not p or p.kind not in ("age", "plain", "single") or not p.path.is_file():
            return
        fresh = sm.inspect(p.path)
        if (fresh.sidecar, fresh.output_exists) != (p.sidecar, p.output_exists):
            self.state = replace(self.state, picked=replace(p, sidecar=fresh.sidecar,
                                                            output_exists=fresh.output_exists))
            self.render()

    def apply_settings(self, settings: Settings) -> None:
        self.settings = settings
        if not self._key_is_custom:
            self.state = sm.with_key(self.state, settings.key_path())
            self._watch_key_folder()
        self.render()

    # ----- drawing -----

    def render(self) -> None:
        s = self.state
        files = s.mode == sm.FILES
        self.h1.setText(HEADLINE[s.mode][0])
        self.lede.setText(HEADLINE[s.mode][1])
        empty = not s.picked
        self.empty_changed.emit(empty)
        self.empty_section.setVisible(empty and not files)
        self.files_empty_section.setVisible(empty and files)
        self.file_heading.setVisible(bool(s.picked))
        self.folder_label.setVisible(not files)
        self.folder_heading.setVisible(files)
        steps = sm.steps(s)
        for i, heading in enumerate((self.file_heading, self.action_heading, self.key_heading)):
            if i < len(steps):
                heading.set_step(i + 1, *steps[i])
        if len(steps) > 1:
            self.plan_heading.set_step(2, *steps[1])
            self.folder_heading.set_step(2, *steps[1])
        self._render_file()
        self._watch_backup_folder()
        usable = s.usable and not sm.file_problem(s.picked, s.action, s.mode)
        age = bool(s.picked) and s.picked.kind == "age"
        self.action_section.setVisible(usable and not files and age)
        for act, card in self.action_cards.items():
            card.setChecked(s.action == act)
            quick = act == sm.VERIFY and s.action == sm.VERIFY and s.quick
            title, (lead, body) = (QUICK_TEXT[0], ("", QUICK_TEXT[1])) if quick else (ACTION_TITLE[act],
                                                                                       sm.card_text(act))
            card.title.setText(title)
            card.setAccessibleName(title)
            card.body.setText(f"<b>{html.escape(lead)}</b> {html.escape(body)}" if lead else html.escape(body))
            card.setAccessibleDescription(f"{lead} {body}".strip())
        self.quick_link.set_quick(s.action == sm.VERIFY and s.quick)
        saving = s.action == sm.RESTORE and not s.unpack
        self.folder_label.setText("Save into" if saving else "Restore into")
        self.unpack_link.set_unpack(not saving, sm.archive_word(s.picked))
        if saving:  # the Restore card says what it does now, like Quick check does for Check
            what = sm.archive_word(s.picked)
            lead, body = f"Saves the {what} itself in a folder you choose.", "Checks every file inside first."
            card = self.action_cards[sm.RESTORE]
            card.body.setText(f"<b>{html.escape(lead)}</b> {html.escape(body)}")
            card.setAccessibleDescription(f"{lead} {body}")
        plan = sm.plan(s)
        self.plan_section.setVisible(usable and not files and bool(plan))  # a zip's plan sits in its own step
        self.plan_text.setText(rows.numbered(plan))
        self.folder_section.setVisible(usable and s.action in (sm.RESTORE, sm.ZIP))
        self._render_folder()
        self.key_section.setVisible(usable and not files and sm.needs_key(s))
        self._render_key()
        summary = sm.summary(s) if usable or sm.go_switches_mode(s) else ""
        self.summary.setText(summary)
        self.summary.setVisible(bool(summary))
        self.offline.setVisible(not summary)
        self.offline.setText(f'<span style="color:{th.current().pass_}">●</span>&nbsp; Offline · nothing leaves '
                             f'this computer')
        text, ok = sm.go_button(s)
        self.go.setText(text)
        self.go.setEnabled(ok)
        self.go.setVisible(not empty)  # the tiles have their own buttons
        self.picked_changed.emit(s.picked.name if s.picked else "")

    def _render_file(self) -> None:
        clear_layout(self.file_slot)
        self.fingerprint_hint: FingerprintHint | None = None
        self.inside_card: InsideCard | None = None
        s, p = self.state, self.state.picked
        files = s.mode == sm.FILES
        if not p:
            return  # the empty screens are their own sections (two tiles and a link to the other mode)
        problem = sm.file_problem(p, s.action, s.mode)
        hop = files and p.kind == "age"  # not an error: it belongs in Backups, and the big button goes there
        tags = rows.file_tags(p, files, extracting=s.action == sm.RESTORE,
                              fingerprint_off=self.settings.fingerprint_off)
        row, back = rows.file_row(p, problem, hop, files, tags)
        back.clicked.connect(self._change if files or not problem else self.clear)
        self.file_slot.addWidget(row)
        if hop:
            self.belongs_in_backups = rows.belongs_card(problem)
            self._add(self.file_slot, self.belongs_in_backups, 12)
        if not files and not problem and p.kind == "plain":  # in Backups a zip gets encrypted: unzipping is a hop
            swap = SwapLine("Only want to unzip it? No key needed.", "Unzip it instead →")
            swap.clicked.connect(lambda: self.mode_requested.emit(sm.FILES))
            self.to_files_from_zip = swap
            self._add(self.file_slot, swap, 8)
        if files and p.kind == "single":  # not a zip: encrypting it is a hop to Backups
            swap = SwapLine("Want to lock it with your key?", "Encrypt it in Backups →")
            swap.clicked.connect(lambda: self.mode_requested.emit(sm.BACKUPS))
            self.to_backups_from_file = swap
            self._add(self.file_slot, swap, 8)
        if files and not problem and p.kind == "plain":
            card = InsideCard(p.peek, self._inside_open.get(p.path))
            if card.toggle:
                card.toggled.connect(lambda on, path=p.path: self._inside_open.__setitem__(path, on))
            self.inside_card = card
            self._add(self.file_slot, card, 10)
        elif not problem and not files and self._wants_hint(p):
            hint = rows.checksum_hint(p)
            hint.dismissed.connect(lambda: self._hint_dismissed.add(p.path))
            hint.open_settings.connect(self.open_settings.emit)
            self.fingerprint_hint = hint
            self._add(self.file_slot, hint, 10)

    @staticmethod
    def _add(slot: QVBoxLayout, widget: QWidget, gap: int) -> None:
        slot.addSpacing(gap)
        slot.addWidget(widget)

    def _change(self) -> None:
        """Change… on the file row: the picker for the same kind of thing (a folder or a file)."""
        p = self.state.picked
        if p and p.kind == "folder":
            self._browse_folder()
        else:
            self._browse_file("age" if p and p.kind == "age" and self.state.mode == sm.BACKUPS else "")

    def _wants_hint(self, p: sm.Picked) -> bool:
        if p.kind not in ("age", "plain", "single") or p.sidecar != "none" or p.path in self._hint_dismissed:
            return False
        if self.settings.fingerprint_off:  # Settings: "I don't use one"
            return False
        return not (p.kind == "plain" and self.state.action == sm.RESTORE)  # extracting a plain zip: optional

    def _render_folder(self) -> None:
        clear_layout(self.folder_slot)
        s = self.state
        if s.action == sm.ZIP:
            row, b = rows.zip_target_row(s)
            b.clicked.connect(self._browse_zip_target)
            self.folder_slot.addWidget(row)
            if plan := sm.plan(s):
                self._add(self.folder_slot, label("What will happen", "Strong"), 10)
                self.folder_slot.addWidget(label(rows.numbered(plan), None, wrap=True))
            self.not_encrypted, self.encrypt_instead = rows.not_encrypted_box()
            self.encrypt_instead.clicked.connect(lambda: self.mode_requested.emit(sm.BACKUPS))  # folder comes along
            self._add(self.folder_slot, self.not_encrypted, 10)
            return
        row, b = rows.restore_row(s)
        b.clicked.connect(self._browse_restore_folder)
        self.folder_slot.addWidget(row)
        if s.mode == sm.FILES:
            self.after_unzip = rows.after_unzip_note()
            self._add(self.folder_slot, self.after_unzip, 8)

    def _render_key(self) -> None:
        clear_layout(self.key_slot)
        s = self.state
        if not sm.needs_key(s):
            return
        row, b = rows.key_row(s, s.key or self.settings.key_path(), self._key_is_custom)
        b.clicked.connect(self._browse_key)
        self.key_slot.addWidget(row)
