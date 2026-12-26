"""The Start screen: pick a backup, choose what to do, confirm the key, press the big button. In Zip & Unzip mode
it's one job: pick an archive, see what's inside, choose where it goes.
All decisions come from start_model; this file only draws them and turns clicks into model calls."""
from __future__ import annotations

import html
import os

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout,
                               QWidget)

from ..settings import Settings
from ..settings import load as load_settings
from ..settings import save as save_settings
from . import a11y, fingerprint
from . import start_model as sm
from . import theme as th
from .hint import FingerprintHint
from .inside_card import InsideCard
from .logo import LogoColors, VineLogo
from .widgets import (ActionCard, DropZone, FileIcon, FlowRow, GlyphIcon, Row, Stepper, Tag, button, clear_layout,
                      label, section_label)

ACTION_TITLE = {sm.ENCRYPT: "Encrypt + check", sm.VERIFY: "Check", sm.RESTORE: "Extract + check"}
MODE_TEXT = {
    False: ("Full test-restore", "Extracts every file into a private temp folder and re-reads it. Catches Windows "
                                 "filename problems. Do this at least monthly."),
    True: ("Quick check", "Checks every file's contents without extracting anything. For .tar.gz, nothing "
                          "unencrypted ever touches the disk."),
}
HEADLINE = {
    sm.BACKUPS: ("Prove your backup restores.",
                 "Pick a backup, choose what to do, and vinezip checks every single file, offline."),
    sm.FILES: ("Zip and unzip - and know it worked.",
               "Drop a zip to check it and unpack it safely, or a folder to zip it. No key, no server, offline."),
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
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 12, 8)
        v.setSpacing(0)
        self.h1 = label("", "H1")
        v.addWidget(self.h1)
        v.addSpacing(4)
        self.lede = label("", "Lede", wrap=True)
        v.addWidget(self.lede)
        v.addSpacing(18)
        self.stepper = Stepper()
        v.addWidget(self.stepper)
        v.addSpacing(22)

        self.file_label = section_label("Backup")
        v.addWidget(self.file_label)
        v.addSpacing(8)
        self.file_slot = QVBoxLayout()
        v.addLayout(self.file_slot)
        v.addSpacing(20)

        self.action_section = QWidget()
        a = QVBoxLayout(self.action_section)
        a.setContentsMargins(0, 0, 0, 20)
        a.setSpacing(8)
        a.addWidget(section_label("What do you want to do?"))
        grid = QGridLayout()
        grid.setSpacing(10)
        self.action_cards: dict[str, ActionCard] = {}
        for i, act in enumerate(sm.ACTIONS):
            card = ActionCard(ACTION_TITLE[act], "")
            card.body.setTextFormat(Qt.TextFormat.RichText)  # bold "For ...:" lead-in; the text is escaped
            card.clicked.connect(lambda _=False, act=act: self._choose(act))
            grid.addWidget(card, 0, i)
            self.action_cards[act] = card
        a.addLayout(grid)
        v.addWidget(self.action_section)

        self.mode_section = QWidget()
        mv = QVBoxLayout(self.mode_section)
        mv.setContentsMargins(0, 0, 0, 20)
        mv.setSpacing(8)
        mv.addWidget(section_label("How thorough?"))
        mg = QGridLayout()
        mg.setSpacing(10)
        self.mode_cards: dict[bool, ActionCard] = {}
        for i, quick in enumerate((False, True)):
            card = ActionCard(*MODE_TEXT[quick])
            card.clicked.connect(lambda _=False, q=quick: self._set_quick(q))
            mg.addWidget(card, 0, i)
            self.mode_cards[quick] = card
        mv.addLayout(mg)
        v.addWidget(self.mode_section)

        self.folder_section = QWidget()
        fv = QVBoxLayout(self.folder_section)
        fv.setContentsMargins(0, 0, 0, 20)
        fv.setSpacing(8)
        self.folder_label = section_label("Extract into")
        fv.addWidget(self.folder_label)
        self.folder_slot = QVBoxLayout()
        fv.addLayout(self.folder_slot)
        v.addWidget(self.folder_section)

        self.key_section = QWidget()
        kv = QVBoxLayout(self.key_section)
        kv.setContentsMargins(0, 0, 0, 0)
        kv.setSpacing(8)
        kv.addWidget(section_label("Key"))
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
        self.offline = label("", "Offline")
        self.offline.setTextFormat(Qt.TextFormat.RichText)  # fixed text only, never file names
        foot.addWidget(self.offline)
        foot.addStretch(1)
        self.go = button("Choose a backup", "primary")
        self.go.clicked.connect(lambda: self.start_requested.emit(self.state))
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
        if keyboard and self.state.usable:  # the button that had focus is gone: continue at the first choice
            first = (self.go if self.go.isEnabled() else None) if self.state.mode == sm.FILES else next(
                (c for c in self.action_cards.values() if c.isEnabled()), None)
            a11y.focus_soon(first)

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

    def _browse_file(self) -> None:
        if self.state.mode == sm.FILES:
            title, types = "Choose a file to unzip", f"Archives ({ARCHIVE_TYPES});;All files (*)"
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
            "extract": ("Choose an .age backup to extract", "Backups (*.age)", sm.RESTORE),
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

    def _set_quick(self, quick: bool) -> None:
        self.state = replace(self.state, quick=quick)
        self.render()

    def _browse_restore_folder(self) -> None:
        title = "Unzip into" if self.state.mode == sm.FILES else "Extract into (a new or empty folder)"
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
        file_title = ("Unzip" if s.action == sm.RESTORE else "Zip" if s.action == sm.ZIP
                      else "What to zip or unzip") if files else "Backup"
        self.file_label.setText(file_title.upper())
        self.file_label.setAccessibleName(file_title)
        where = "Save as" if s.action == sm.ZIP else "Unzip into" if files else "Extract into"
        self.folder_label.setText(where.upper())
        self.folder_label.setAccessibleName(where)
        self.stepper.set_pills(sm.stepper(s))
        self._render_file()
        self._watch_backup_folder()
        usable = s.usable and not (files and sm.file_problem(s.picked, s.action, s.mode))
        self.action_section.setVisible(usable and not files)
        suggestion = sm.suggested(s.picked)
        for act, card in self.action_cards.items():
            ok, reason = sm.allowed(act, s.picked)
            card.setEnabled(ok)
            card.setChecked(s.action == act)
            if ok:
                card.set_why("Suggested" if act == suggestion and s.action != act else "",
                             suggested=act == suggestion and s.action != act)
            else:
                card.set_why(reason)
        for act, card in self.action_cards.items():
            lead, body = sm.card_text(act, s.picked)
            card.body.setText(f"<b>{html.escape(lead)}</b> {html.escape(body)}")
            card.setAccessibleDescription(f"{lead} {body}")
        self.mode_section.setVisible(usable and not files and s.action == sm.VERIFY)
        for quick, card in self.mode_cards.items():
            card.setChecked(s.quick is not None and s.quick == quick)
        self.folder_section.setVisible(usable and s.action in (sm.RESTORE, sm.ZIP))
        self._render_folder()
        self.key_section.setVisible(usable and not files)
        self._render_key()
        self.offline.setText(f'<span style="color:{th.current().pass_}">●</span>&nbsp; Offline · nothing leaves '
                             f'this computer')
        text, ok = sm.go_button(s)
        self.go.setText(text)
        self.go.setEnabled(ok)
        self.picked_changed.emit(s.picked.name if s.picked else "")

    def _render_file(self) -> None:
        clear_layout(self.file_slot)
        self.fingerprint_hint: FingerprintHint | None = None
        p = self.state.picked
        files = self.state.mode == sm.FILES
        if not p:
            logo = VineLogo(64, LogoColors.for_theme(th.current()))
            drop = (DropZone(logo, "Drop a zip to unzip it, or a folder to zip it",
                             "Unzips .zip, .tar.gz, .tgz, .tar.xz, .tar.bz2, .tar · "
                             "zips any folder into a standard .zip",
                             buttons=("Unzip a file…", "Zip a folder…")) if files else DropZone(logo))
            drop.dropped.connect(self.pick_path)
            drop.browse_file.connect(self._browse_file)
            drop.browse_folder.connect(self._browse_folder)
            self.file_slot.addWidget(drop)
            return
        problem = sm.file_problem(p, self.state.action, self.state.mode)
        ext = {"age": "AGE", "folder": "DIR"}.get(p.kind) or FORMAT_LABELS.get(p.fmt or "", "?")
        hop = files and p.kind == "age"  # not an error: a one-click hop to Backups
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
        else:
            row.meta.addSpacing(8)
            row.meta.addWidget(label(problem.title, "Strong" if hop else "ProblemTitle", wrap=True))
            row.meta.addWidget(label(problem.body, None, wrap=True))
        if hop:  # one click takes it to Backups, still picked
            switch = button("Switch to Backups", "primary")
            switch.clicked.connect(lambda: self.mode_requested.emit(sm.BACKUPS))
            self.switch_button = switch
            row.add_button(switch)
        back = button("Change…" if files or not problem else "← Back")
        back.setAccessibleName("Choose a different file" if files else
                               "Back to choose another backup" if problem else "Choose a different backup")
        back.clicked.connect(self.clear)
        row.add_button(back)
        self.file_slot.addWidget(row)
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
        self.folder_slot.addSpacing(10)
        notice = QFrame()
        notice.setObjectName("FixBox")
        nv = QVBoxLayout(notice)
        nv.setContentsMargins(14, 10, 14, 10)
        text = label("<b>Not encrypted.</b> Anyone who gets this zip can open it. For private files use Backups - "
                     "it encrypts with your key.", None, wrap=True)
        text.setTextFormat(Qt.TextFormat.RichText)  # fixed text only, never file names
        nv.addWidget(text)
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
            self.key_slot.addWidget(label("No key needed - this archive isn't encrypted.", "Mute", wrap=True))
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
            row = Row(GlyphIcon("key"), bad=True)
            row.meta.addWidget(label(f"{key.name} not found", "ProblemTitle"))
            row.meta.addWidget(label(f"1. Download {key.name} from your password manager into "
                                     f"{key.parent.name or key.parent}.\n"
                                     f"2. vinezip picks it up automatically, or choose it here.", None, wrap=True))
            b = button("Choose key file…")
        b.clicked.connect(self._browse_key)
        row.add_button(b)
        self.key_slot.addWidget(row)
