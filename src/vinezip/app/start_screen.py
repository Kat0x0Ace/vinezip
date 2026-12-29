"""The Start screen. Empty: a headline and two tiles. Once something is picked, titled parts in the order you need
them - Backups: the file, your key, what to do (Check / Quick check / Restore), where it goes; Zip & Unzip: the
archive (see what's inside) or folder, and where it goes. The one thing still missing is marked "needs you".
All decisions come from start_model; this file only draws them and turns clicks into model calls."""
from __future__ import annotations

import html

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QApplication, QFileDialog, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout,
                               QWidget)

from .. import history
from ..decrypt import sha256_file
from ..settings import Settings
from ..settings import load as load_settings
from ..settings import save as save_settings
from . import a11y
from . import start_match
from . import start_model as sm
from . import start_rows as rows
from .hint import FingerprintHint
from .inside_card import InsideCard
from .start_parts import AgeNote, BackupsEmpty, FilesEmpty, SectionTitle, SmallStep, SwapLine, UnpackLink
from .widgets import ActionCard, MoreBelow, Tag, button, clear_layout, label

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


class _MatchSignals(QObject):
    done = Signal(object, object)  # (path, size, mtime), start_match.Match | None


class _MatchJob(QRunnable):
    """Fingerprints a picked .age and compares it with History (a few seconds for a big backup)."""

    def __init__(self, key: tuple, records: list[dict], days: int | None):
        super().__init__()
        self.key, self.records, self.days, self.signals = key, records, days, _MatchSignals()

    def run(self) -> None:
        path = self.key[0]
        try:
            found = start_match.decide(path.name, sha256_file(path), self.records, self.days)
        except OSError:
            found = None  # unreadable: the run itself will say so; the pill just doesn't appear
        self.signals.done.emit(self.key, found)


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
        # What each mode had picked and chosen when you last left it. While vinezip is open only - never saved.
        self._left: dict[str, sm.StartState] = {}
        self._inside_open: dict[Path, bool] = {}  # "What's inside" opened / closed by the user, per file
        self._key_is_custom = bool(settings.key_file)  # a key you chose before is remembered in Settings
        self._scans: list[_FolderScan] = []
        # picked .age (path, size, modified time - a re-download under the same name is asked again) -> History's say
        self._matches: dict[tuple, start_match.Match | None] = {}
        self._match_jobs: list[_MatchJob] = []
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
        self.header = QWidget()  # the headline: only on the empty screens (a picked file is its own context)
        hv = QVBoxLayout(self.header)
        hv.setContentsMargins(0, 0, 0, 36)  # room between the headline and "2 Choose a file"
        hv.setSpacing(4)
        self.h1 = label("", "H1")
        hv.addWidget(self.h1)
        self.lede = label("", "Lede", wrap=True)
        hv.addWidget(self.lede)
        v.addWidget(self.header)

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
        self.age_note = AgeNote()  # one quiet line: "What's age?" on the left, the Zip & Unzip hop on the right
        to_files = SwapLine("Just unzipping?", "Zip & Unzip →", wide=False)
        to_files.clicked.connect(lambda: self.mode_requested.emit(sm.FILES))
        self.to_files = to_files
        self.age_note.side.addWidget(to_files)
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

        self.headings: dict[str, SectionTitle] = {}  # part -> its title (see start_model.sections)

        self.file_slot = QVBoxLayout()
        self.file_section = self._section("file", self.file_slot)
        v.addWidget(self.file_section)

        self.key_slot = QVBoxLayout()  # Backups: right under the file - every Backups job needs it
        self.key_section = self._section("key", self.key_slot)
        v.addWidget(self.key_section)

        grid = QGridLayout()  # an .age: Check, Quick check or Restore
        grid.setSpacing(10)
        self.action_cards: dict[str, ActionCard] = {}
        for i, card_id in enumerate(sm.AGE_CARDS):
            card = ActionCard(sm.CARD_TITLE[card_id], "")
            card.body.setTextFormat(Qt.TextFormat.RichText)  # bold promise first; the text is escaped
            card.clicked.connect(lambda _=False, c=card_id: self._choose_card(c))
            grid.addWidget(card, 0, i)
            self.action_cards[card_id] = card
        self.action_section = self._section("action", grid)
        v.addWidget(self.action_section)

        self.plan_text = label("", None, wrap=True)  # a zip, file or folder in Backups: what Encrypt will do
        plan = QVBoxLayout()
        plan.addWidget(self.plan_text)
        self.plan_section = self._section("plan", plan)
        v.addWidget(self.plan_section)

        self.folder_slot = QVBoxLayout()  # Restore / Unzip: the folder; Zip: the new .zip
        folder = QVBoxLayout()
        folder.setSpacing(8)
        folder.addLayout(self.folder_slot)
        self.unpack_link = UnpackLink()  # Restore of an .age: save the archive itself instead
        self.unpack_link.clicked.connect(self._toggle_unpack)
        folder.addWidget(self.unpack_link)
        self.folder_section = self._section("where", folder)
        v.addWidget(self.folder_section)
        v.addStretch(1)

        self.footer = QWidget()  # the line and the big button: hidden on the empty screens (tiles have buttons)
        fv = QVBoxLayout(self.footer)
        fv.setContentsMargins(0, 10, 0, 0)
        fv.setSpacing(18)
        sep = QWidget()
        sep.setObjectName("Sep")
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        fv.addWidget(sep)
        foot = QHBoxLayout()
        foot.setSpacing(16)
        self.summary = label("", "Mute", wrap=True)  # plain text: it holds file names
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        foot.addWidget(self.summary, 1)
        foot.addStretch(0)
        self.go = button("Choose a backup", "primary")
        self.go.clicked.connect(self._go)
        foot.addWidget(self.go)
        fv.addLayout(foot)
        outer.addWidget(self.footer)
        self.render()

    def _section(self, part: str, content) -> QWidget:
        """A titled part of the Start screen: its title (see start_model.sections), then its rows."""
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 14)
        lay.setSpacing(6)
        self.headings[part] = SectionTitle()
        lay.addWidget(self.headings[part])
        lay.addLayout(content)
        return w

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
        for mode, left in self._left.items():  # the other mode's folder, counted while you were away
            if left.picked and left.picked.path == picked.path:
                self._left[mode] = replace(left, picked=picked)
        if self.state.picked and self.state.picked.path == picked.path:  # still the same pick
            self.state = replace(self.state, picked=picked)
            self.render()

    def _match(self, path: Path) -> start_match.Match | None:
        """What History says about this .age: cached, or BUSY while a background fingerprint is taken. None when
        the log is off or empty (nothing to compare with) - then nothing is hashed at all."""
        try:
            st = path.stat()
        except OSError:
            return None
        key = (path, st.st_size, st.st_mtime_ns)
        if key in self._matches:
            return self._matches[key]
        if any(j.key == key for j in self._match_jobs):
            return start_match.BUSY
        days = self.settings.log_days
        records = history.read_all() if days != 0 else []
        if not start_match.worth_checking(records, days):
            return None
        job = _MatchJob(key, records, days)
        job.signals.done.connect(self._match_done)
        self._match_jobs.append(job)
        QThreadPool.globalInstance().start(job)
        return start_match.BUSY

    def _match_done(self, key: tuple, found) -> None:
        self._match_jobs = [j for j in self._match_jobs if j.key != key]
        self._matches[key] = found
        if self.state.picked and self.state.picked.path == key[0]:  # still the same pick
            self.render()

    def refresh_picked(self) -> None:
        """After a run, look at the file again (it may now be encrypted, or deleted by clean-up)."""
        p = self.state.picked
        if p:  # the run may have added it to History: ask again
            self._matches = {k: v for k, v in self._matches.items() if k[0] != p.path}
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

    def set_mode(self, mode: str, carry: bool = False) -> None:
        """Backups <-> Zip & Unzip. Each mode keeps its own picked file and choices, so the header switch brings
        back what you left there. `carry` is for the links that say so ("Switch to Backups", "Unzip it instead"):
        the picked file moves to the other mode, and what was waiting there is replaced."""
        here = self.state.mode
        if mode == here:
            return
        if carry:
            self._left[here] = sm.pick(self.state, None, self.settings.check)  # it moved: nothing stays behind
            self.state = sm.set_mode(self.state, mode, self.settings.check)
        else:
            self._left[here] = self.state
            back = self._left.pop(mode, None) or sm.StartState(mode=mode)
            self.state = replace(back, key=self.state.key)  # one key for both modes
            self.refresh_picked()  # the file may have changed or gone while you were away
            return
        self.render()

    def _go(self) -> None:
        if sm.go_switches_mode(self.state):  # an .age (or a non-zip) in Zip & Unzip: Backups, file and all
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

    def _choose_card(self, card: str) -> None:
        """A card for an .age: Quick check is the Check action with quick=True."""
        action = sm.VERIFY if card == sm.QUICK else card
        self.state = sm.choose_action(self.state, action)
        if action == sm.VERIFY:
            self.state = replace(self.state, quick=card == sm.QUICK)
        self.render()

    def choose(self, action: str, quick: bool | None = None) -> None:
        """Pre-select an action (used by History's "Check it now")."""
        self.state = sm.choose_action(self.state, action)
        if quick is not None:
            self.state = replace(self.state, quick=quick)
        self.render()

    def _toggle_unpack(self) -> None:
        """The link under the Restore folder: unpack the files <-> save the archive itself."""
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

    def _browse_key(self) -> Path | None:
        """Returns the key chosen (None if the picker was closed)."""
        start = self.state.key.parent if self.state.key else self._start_dir()
        path, _ = QFileDialog.getOpenFileName(self, "Choose your age key file", str(start),
                                              "Key files (*.txt *.key);;All files (*)")
        if not path:
            return None
        # only the path is kept: vinezip never opens the key itself
        self._key_is_custom = True
        self.state = sm.with_key(self.state, Path(path))
        self._remember_key(Path(path))
        self._watch_key_folder()
        self.render()
        return Path(path)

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
        self.header.setVisible(empty)
        self.empty_section.setVisible(empty and not files)
        self.files_empty_section.setVisible(empty and files)
        parts = {part: (title, needs) for part, title, needs in sm.sections(s)}
        for part, heading in self.headings.items():
            if part in parts:
                heading.set_section(*parts[part])
        self.file_section.setVisible(not empty)
        self._render_file()
        self._watch_backup_folder()
        usable = s.usable and not sm.file_problem(s.picked, s.action, s.mode)
        self.key_section.setVisible("key" in parts)
        self._render_key()
        self.action_section.setVisible("action" in parts)
        chosen = sm.card_chosen(s)
        saving = s.action == sm.RESTORE and not s.unpack
        for card_id, card in self.action_cards.items():
            card.setChecked(chosen == card_id)
            lead, body = sm.card_text(card_id)
            if card_id == sm.RESTORE and saving:  # the card says what it does now
                lead, body = f"Saves the {sm.archive_word(s.picked)} itself", "in a folder you choose."
            card.body.setText(f"<b>{html.escape(lead)}</b> {html.escape(body)}")
            card.setAccessibleDescription(f"{lead} {body}")
        plan = sm.plan(s)
        self.plan_section.setVisible("plan" in parts and bool(plan))
        self.plan_text.setText(" ".join(plan))
        self.folder_section.setVisible(usable and s.action in (sm.RESTORE, sm.ZIP))
        self.unpack_link.setVisible(sm.can_keep_archive(s))
        self.unpack_link.set_unpack(not saving, sm.archive_word(s.picked))
        self._render_folder()
        summary = sm.summary(s) if usable or sm.go_switches_mode(s) else ""
        self.summary.setText(summary)
        self.summary.setVisible(bool(summary))
        text, ok = sm.go_button(s)
        self.go.setText(text)
        self.go.setEnabled(ok)
        self.go.setVisible(not empty)  # the tiles have their own buttons
        self.footer.setVisible(not empty)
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
        hop = files and p.kind in ("age", "single")  # not an error: the big button takes it to Backups
        tags = rows.file_tags(p, files, extracting=s.action == sm.RESTORE,
                              fingerprint_off=self.settings.fingerprint_off)
        found = self._match(p.path) if p.kind == "age" and not files and not problem else None
        if found:  # Backups: "same file you checked on 12 Dec", or that it changed / failed
            tags.append(Tag(found.tag, found.tone))
        row, back = rows.file_row(p, problem, hop, files, tags, note=found.note if found else "",
                                  note_tone=found.tone if found else None)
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
                self._add(self.folder_slot, label(" ".join(plan), "Mute", wrap=True), 8)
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
