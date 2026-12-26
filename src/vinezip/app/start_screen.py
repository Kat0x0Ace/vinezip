"""The Start screen, in numbered steps. Backups: pick an .age (Check or Restore) or a zip / folder (Encrypt), then
your key, then the big button. Zip & Unzip: pick an archive (see what's inside, choose where it goes) or a folder.
All decisions come from start_model; this file only draws them and turns clicks into model calls."""
from __future__ import annotations

import html
import os

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout,
                               QWidget)

from .. import virus_scan
from ..settings import Settings
from ..settings import load as load_settings
from ..settings import save as save_settings
from . import a11y, fingerprint
from . import start_model as sm
from . import theme as th
from .hint import FingerprintHint
from .inside_card import InsideCard
from .start_parts import AgeNote, BackupsEmpty, FilesEmpty, QuickLink, StepHeading, SwapLine
from .widgets import (ActionCard, FileIcon, FlowRow, GlyphIcon, MoreBelow, Row, Tag, button, clear_layout, label,
                      section_label)

ACTION_TITLE = {sm.VERIFY: "Check", sm.RESTORE: "Restore"}
QUICK_TEXT = ("Quick check", "Reads every file inside without unpacking it. Nothing is kept.")
HEADLINE = {
    sm.BACKUPS: ("Check, restore or encrypt a backup.",
                 "vinezip unlocks an encrypted backup, checks every file inside, and cleans up after itself."),
    sm.FILES: ("Unzip or zip, and check every file.",
               "No key needed. See what's inside before you unzip; every file is checked after."),
}


FORMAT_LABELS = {"zip": "ZIP", "tar.gz": "TGZ", "tar.xz": "TXZ", "tar.bz2": "TBZ", "tar": "TAR"}  # the file icon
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


class StartScreen(QWidget):
    start_requested = Signal(object)  # a ready StartState
    picked_changed = Signal(str)      # file name for the window title ("" when cleared)
    mode_requested = Signal(str)      # "Switch to Backups" on an .age picked in Zip & Unzip mode
    open_settings = Signal()          # "Turn off in Settings" on the missing-checksum hint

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
        self.empty.dropped.connect(self.pick_path)
        self.empty.browse_age.connect(lambda: self._browse_file("age"))
        self.empty.browse_zip.connect(lambda: self._browse_file("zip"))
        self.empty.browse_folder.connect(self._browse_folder)
        ev.addWidget(self.empty)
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
        self.files_empty.dropped.connect(self.pick_path)
        self.files_empty.browse_file.connect(self._browse_file)
        self.files_empty.browse_folder.connect(self._browse_folder)
        zv.addWidget(self.files_empty)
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
            title, types = "Choose a zip to encrypt", f"Archives ({ARCHIVE_TYPES});;All files (*)"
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
        title, types, action = {
            "check": ("Choose an .age backup to check", "Backups (*.age)", sm.VERIFY),
            "extract": ("Choose an .age backup to restore", "Backups (*.age)", sm.RESTORE),
            "encrypt": ("Choose a zip to encrypt", f"Archives ({ARCHIVE_TYPES})", sm.ENCRYPT),
        }[job]
        path, _ = QFileDialog.getOpenFileName(self, title, str(self._start_dir()), f"{types};;All files (*)")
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

    def _browse_restore_folder(self) -> None:
        title = "Unzip into" if self.state.mode == sm.FILES else "Restore into (a new or empty folder)"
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
        folder = str(p.path.parent) if p and p.kind in ("age", "plain") and p.path.parent.is_dir() else None
        if self._file_watcher.directories() != ([folder] if folder else []):
            if old := self._file_watcher.directories():
                self._file_watcher.removePaths(old)
            if folder:
                self._file_watcher.addPath(folder)

    def recheck_fingerprint(self) -> None:
        """Something changed in the backup's folder: look for its .sha256 again (only the small sidecar is read)."""
        p = self.state.picked
        if not p or p.kind not in ("age", "plain") or not p.path.is_file():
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
        plan = sm.plan(s)
        self.plan_section.setVisible(usable and not files and bool(plan))  # a zip's plan sits in its own step
        self.plan_text.setText("\n".join(f"{i}.  {line}" for i, line in enumerate(plan, 1)))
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
        p = self.state.picked
        files = self.state.mode == sm.FILES
        if not p:
            return  # the empty screens are their own sections (two tiles and a link to the other mode)
        problem = sm.file_problem(p, self.state.action, self.state.mode)
        ext = {"age": "AGE", "folder": "DIR"}.get(p.kind) or FORMAT_LABELS.get(p.fmt or "", "?")
        hop = files and p.kind == "age"  # not an error: it belongs in Backups, and the big button goes there
        row = Row(FileIcon(ext, accent=p.kind == "age"), bad=bool(problem) and not hop)
        name_line = QHBoxLayout()
        name_line.setSpacing(8)
        name = label(("📁 " if p.kind == "folder" else "") + p.name, "FileName", path=True)
        name_line.addWidget(name)
        if p.kind == "unknown":  # the type pill sits right after the name
            name_line.addWidget(Tag("unknown type"), 0, Qt.AlignmentFlag.AlignVCenter)
        name_line.addStretch(1)
        row.meta.addLayout(name_line)
        details = [p.where]
        if p.kind == "folder":
            details.append("counting files…" if p.files is None else f"{p.files:,} files")
        if p.size is not None:
            details.append(sm.fmt_bytes(p.size))
        row.meta.addWidget(label(" · ".join(details), "Mute", wrap=True))
        if not problem:
            row.meta.addSpacing(2)
            tags = ([Tag("folder" if p.kind == "folder" else p.fmt or "archive")] if files else
                    self._tags(p, extracting=self.state.action == sm.RESTORE,
                               fingerprint_off=self.settings.fingerprint_off))
            row.meta.addWidget(FlowRow(tags))
        elif hop:
            row.meta.addSpacing(2)
            row.meta.addWidget(FlowRow([Tag(f"encrypted · {p.fmt}" if p.fmt else "encrypted", "lock")]))
        else:
            row.meta.addSpacing(8)
            row.meta.addWidget(label(problem.title, "ProblemTitle", wrap=True))
            row.meta.addWidget(label(problem.body, None, wrap=True))
        change = files or not problem  # Change… opens the picker again; ← Back (a file vinezip can't use) clears
        back = button("Change…" if change else "← Back")
        back.setAccessibleName("Choose a different file" if files else
                               "Choose a different backup" if change else "Back to choose another backup")
        back.clicked.connect(self._change if change else self.clear)
        row.add_button(back)
        self.file_slot.addWidget(row)
        if hop:  # a calm explanation, not an error; the big button says "Switch to Backups"
            card = QFrame()
            card.setObjectName("InfoCard")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(16, 12, 16, 14)
            cv.setSpacing(4)
            cv.addWidget(label(problem.title, "Strong", wrap=True))
            cv.addWidget(label(problem.body, None, wrap=True))
            self.belongs_in_backups = card
            self.file_slot.addSpacing(12)
            self.file_slot.addWidget(card)
        if not files and not problem and p.kind == "plain":  # in Backups a zip gets encrypted: unzipping is a hop
            swap = SwapLine("Only want to unzip it? No key needed.", "Unzip it instead →")
            swap.clicked.connect(lambda: self.mode_requested.emit(sm.FILES))
            self.to_files_from_zip = swap
            self.file_slot.addSpacing(8)
            self.file_slot.addWidget(swap)
        self.inside_card: InsideCard | None = None
        if files and not problem and p.kind == "plain":
            card = InsideCard(p.peek, self._inside_open.get(p.path))
            if card.toggle:
                card.toggled.connect(lambda on, path=p.path: self._inside_open.__setitem__(path, on))
            self.inside_card = card
            self.file_slot.addSpacing(10)
            self.file_slot.addWidget(card)
            return
        if not problem and not files and self._wants_hint(p):
            self.file_slot.addSpacing(10)
            self.file_slot.addWidget(self._fingerprint_hint(p))

    def _change(self) -> None:
        """Change… on the file row: the picker for the same kind of thing (a folder or a file)."""
        p = self.state.picked
        if p and p.kind == "folder":
            self._browse_folder()
        else:
            self._browse_file("age" if p and p.kind == "age" and self.state.mode == sm.BACKUPS else "")

    def _wants_hint(self, p: sm.Picked) -> bool:
        if p.kind not in ("age", "plain") or p.sidecar != "none" or p.path in self._hint_dismissed:
            return False
        if self.settings.fingerprint_off:  # Settings: "I don't use one"
            return False
        return not (p.kind == "plain" and self.state.action == sm.RESTORE)  # extracting a plain zip: optional

    def _fingerprint_hint(self, p: sm.Picked) -> FingerprintHint:
        sidecar = fingerprint.sidecar_for(p.path)
        what = "zip" if p.fmt == "zip" and p.kind == "plain" else "backup"
        hint = FingerprintHint(
            f"No checksum file (.sha256) next to this {what}.",
            f"Without it, vinezip proves the {what} restores, but can't prove it's exactly the file that was made. "
            f"If yours came with a .sha256, save it next to this file as {sidecar.name}.",
            "vinezip notices it right away and checks it in this run.",
            dismiss_text="Continue without it")
        hint.dismissed.connect(lambda: self._hint_dismissed.add(p.path))
        hint.open_settings.connect(self.open_settings.emit)
        self.fingerprint_hint = hint
        return hint

    @staticmethod
    def _tags(p: sm.Picked, extracting: bool = False, fingerprint_off: bool = False) -> list[Tag]:
        if p.kind == "folder":
            return [Tag(f"folder · becomes {p.output.name if p.output else 'an .age file'}"),
                    Tag("checksum taken while encrypting", "good")]
        tags = [Tag(f"encrypted · {p.fmt}" if p.fmt else "encrypted", "lock") if p.kind == "age"
                else Tag(f"not encrypted · {p.fmt}")]
        if extracting and p.kind == "plain" and p.sidecar == "none":  # optional here: nothing worth saying
            return tags
        if p.sidecar == "none" and fingerprint_off:  # optional (the default): a missing one isn't worth a tag
            return tags
        tags.append({"found": Tag("checksum file found", "good"),
                     "unreadable": Tag("checksum file unreadable", "warn")}.get(p.sidecar)
                    or Tag("no checksum file", "warn"))
        return tags

    def _render_folder(self) -> None:
        clear_layout(self.folder_slot)
        s = self.state
        if s.action == sm.ZIP:
            self._render_zip_target()
            return
        row = Row(GlyphIcon("folder"), bad=bool(s.restore_problem))
        shown, note, tree = self._folder_text(s)
        row.meta.addWidget(label(shown, "FileName", path=True))
        row.meta.addWidget(label(note, "ProblemTitle" if s.restore_problem else "Mute", wrap=True,
                                 path=bool(s.restore_problem)))
        if tree:
            row.meta.addWidget(label(tree, "Mono", wrap=True))
        b = button("Choose folder…")
        b.clicked.connect(self._browse_restore_folder)
        row.add_button(b)
        self.folder_slot.addWidget(row)
        if s.mode == sm.FILES:  # what happens after, so the checks aren't a surprise
            defender = ", and Windows Defender scans the files" if virus_scan.defender_path() else ""
            after = label(f"<b>After unzipping:</b> every file is re-read and compared with the archive, then the "
                          f"Safety check looks for known tricks - disguised programs, fake double extensions, data "
                          f"hidden in pictures{defender}.", "Mute", wrap=True)
            after.setTextFormat(Qt.TextFormat.RichText)  # fixed text only, never file names
            self.after_unzip = after
            self.folder_slot.addSpacing(8)
            self.folder_slot.addWidget(after)

    def _render_zip_target(self) -> None:
        s = self.state
        row = Row(FileIcon("ZIP"), bad=bool(s.zip_problem))
        row.meta.addWidget(label(str(s.zip_to) if s.zip_to else "No name chosen", "FileName", path=True))
        note = s.zip_problem or ("A new file next to the folder. " if s.picked and s.zip_to and
                                 s.zip_to.parent == s.picked.path.resolve().parent else "A new file. ")
        if not s.zip_problem:
            note += "A standard .zip - opens on any computer, no vinezip needed."
        row.meta.addWidget(label(note, "ProblemTitle" if s.zip_problem else "Mute", wrap=True))
        b = button("Save somewhere else…")
        b.clicked.connect(self._browse_zip_target)
        row.add_button(b)
        self.folder_slot.addWidget(row)
        if plan := sm.plan(s):
            self.folder_slot.addSpacing(10)
            self.folder_slot.addWidget(label("What will happen", "Strong"))
            self.folder_slot.addWidget(label("\n".join(f"{i}.  {line}" for i, line in enumerate(plan, 1)), None,
                                             wrap=True))
        self.folder_slot.addSpacing(10)
        notice = QFrame()
        notice.setObjectName("FixBox")
        nv = QVBoxLayout(notice)
        nv.setContentsMargins(14, 10, 14, 10)
        nv.setSpacing(4)
        text = label("<b>Not encrypted.</b> Anyone who gets this zip can open it.", None, wrap=True)
        text.setTextFormat(Qt.TextFormat.RichText)  # fixed text only, never file names
        nv.addWidget(text)
        lock = SwapLine("To lock it with your key instead:", "Encrypt it in Backups →")
        lock.clicked.connect(lambda: self.mode_requested.emit(sm.BACKUPS))  # the folder comes along
        self.encrypt_instead = lock
        nv.addWidget(lock)
        self.not_encrypted = notice
        self.folder_slot.addWidget(notice)

    @staticmethod
    def _folder_text(s: sm.StartState) -> tuple[str, str, str]:
        """(folder shown, what will happen there, a small picture of the new folder or "")."""
        if s.restore_problem or not s.restore_to:
            return (str(s.restore_to) if s.restore_to else "No folder chosen",
                    s.restore_problem or "A new or empty folder: vinezip never extracts on top of other files.", "")
        to, top = s.restore_to, s.picked.top if s.picked else None
        parent = to.parent.name or str(to.parent)
        if s.into_top and top and to.name == top.folder:
            return (str(to.parent), f"Creates one new folder here: {to.name}. Nothing else in {parent} is touched.",
                    f"{parent}{os.sep}\n  └ {to.name}{os.sep}   ← new")
        if s.into_top and top:
            return (str(to), f'"{top.folder}" already exists in {parent}, so vinezip uses a new folder instead - '
                             "it never extracts on top of other files.", "")
        if top and top.items > 1:
            what = s.picked.fmt or "archive"
            return (str(to), f"This {what} has {top.items} loose items at the top, so they go into their own new "
                             f"folder instead of scattering across {parent}.", "")
        return str(to), "A new or empty folder: vinezip never extracts on top of other files.", ""

    def _render_key(self) -> None:
        clear_layout(self.key_slot)
        s = self.state
        if not sm.needs_key(s):
            return
        use = ("your public key is worked out from it, then it unlocks the test" if s.action == sm.ENCRYPT
               else "only handed to age, never read by vinezip")
        if s.key_found and s.key:
            how = "chosen by you" if self._key_is_custom else "found automatically"
            row = Row(GlyphIcon("key", tone="good"), good=True)  # found: the green mirror of the red "not found"
            name = QHBoxLayout()
            name.setSpacing(8)
            name.addWidget(label(s.key.name, "FileName"))
            ready = Tag("✓ ready", "good")
            ready.setAccessibleName("Key ready")
            name.addWidget(ready)
            name.addStretch(1)
            row.meta.addLayout(name)
            row.meta.addWidget(label(f"{s.key.parent.name or s.key.parent} · {how} · {use}", "Mute", wrap=True))
            b = button("Change…")
            b.setAccessibleName("Choose a different key file")
        else:
            key = s.key or self.settings.key_path()
            row = Row(GlyphIcon("key"), dashed=True)  # a step still to do, not an error
            row.meta.addWidget(label("Choose your key file", "Strong"))
            row.meta.addWidget(label("The age key file you made when you set up encryption. It contains a line "
                                     "starting AGE-SECRET-KEY-1… Any file name works.", None, wrap=True))
            row.meta.addWidget(label(f"Not found where vinezip looked: {key.parent.name or key.parent}"
                                     f"{os.sep}{key.name}. Put it there and it's picked up automatically.",
                                     "Mute", wrap=True, path=True))
            b = button("Choose key file…")
        b.clicked.connect(self._browse_key)
        row.add_button(b)
        self.key_slot.addWidget(row)
