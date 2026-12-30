"""The Settings screen. Same settings file as the command line, so both always behave alike. Each choice is
saved the moment it's made (atomic write, allow-listed values); an explanation sits above each picker."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from .. import __version__, history, shell_menu
from .. import settings as st
from . import history_model as hm
from . import right_click
from . import updates
from .widgets import GlyphIcon, Row, Segmented, button, clear_layout, label

LOG_OPTIONS = [("forever", "Forever"), ("365", "1 year"), ("90", "90 days"), ("30", "30 days"),
               ("none", "Don't keep a log")]
AFTER_OPTIONS = [("ask", "Ask me"), ("always", "Always delete the checked copy"), ("never", "Never delete")]
CHECK_OPTIONS = [("full", "Full test-restore"), ("quick", "Quick check"), ("ask", "Ask each time")]
FINGERPRINT_OPTIONS = [("optional", "Check it if it's there"), ("warn", "Warn if it's missing")]
FINGERPRINT_HELP = {
    "optional": "A .sha256 next to a backup proves it's exactly the file that was made. vinezip checks one "
                "whenever it's there (a mismatch fails) and says nothing when there isn't one.",
    "warn": "For backups that always come with a .sha256 (for example, made on a server). A backup without one "
            "gets PASS WITH WARNINGS, so you know the download wasn't checked.",
}
THEME_OPTIONS = [("system", "Match system"), ("light", "Light"), ("dark", "Dark")]
START_MODE_OPTIONS = [("last", "The one I used last"), ("backups", "Backups"), ("files", "Zip & Unzip")]
START_MODE_HELP = {
    "last": "vinezip opens in whichever mode you were in when you closed it.",
    "backups": "Always opens ready for your backup drill: encrypt, check, restore.",
    "files": "Always opens ready to unzip a file - no key, no server.",
}

MENU_OPTIONS = [("on", "On"), ("off", "Off")]
MENU_HELP = ("Adds \"Zip with vinezip\" to folders and \"Unzip with vinezip\" to .zip and .tar files when you "
             "right-click them in Explorer - for your Windows account only. It opens vinezip with that item picked; "
             "nothing runs until you press the button. On Windows 11 it's under \"Show more options\".")
MENU_ELSEWHERE = ("It opens another copy of vinezip (this one was moved, or you also have the other version). "
                  "Switch it Off and On to use this copy.")
MENU_MISSING = "It isn't in the menu right now. Switch it Off and On to add it again."

AFTER_HELP = {
    "ask": "After every pass, vinezip asks before deleting anything.",
    "always": "After every pass, deletes the unencrypted copy that was checked (it's proven identical to the "
              ".age) without asking. Never after a fail, and never your original folders. The key file is only "
              "included if you've said you keep another copy.",
    "never": "Never deletes anything. You'll get a reminder instead.",
}
CHECK_HELP = {
    "full": "Recommended. Also catches Windows filename problems like very long paths, or names that differ "
            "only by capital letters.",
    "quick": "Faster and nothing is extracted, but do a full test-restore at least monthly.",
    "ask": "The app starts with a full test-restore, with Quick check one click away; on the command line, "
           "vinezip asks each time. A full test-restore at least monthly is still recommended.",
}


def log_help(choice: str, hidden: int) -> str:
    if choice == "none":
        return ("Nothing new is recorded, and existing entries are deleted the next time a check finishes. History "
                "and \"Check a downloaded backup\" won't work.")
    if choice == "forever":
        return "Every check is kept. Each one is a single line (about 250 bytes), so a year of monthly backups is " \
               "about 6 KB."
    text = f"Entries older than {hm.RETENTION_LABEL[choice]} are removed each time a new check is saved."
    if hidden:
        text += f" {hidden} older entr{'ies' if hidden > 1 else 'y'} will go at the next check."
    return text


class SettingsScreen(QWidget):
    settings_changed = Signal(object)  # the saved Settings

    def __init__(self, settings: st.Settings):
        super().__init__()
        self.setObjectName("Screen")
        self.settings = settings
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
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 12, 8)
        self.body.setSpacing(14)

        sep = QWidget()
        sep.setObjectName("Sep")
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer.addSpacing(10)
        outer.addWidget(sep)
        outer.addSpacing(14)
        foot = QHBoxLayout()
        self.saved_to = label("", "Offline", path=True)
        foot.addWidget(self.saved_to, 1)
        reset = button("Reset to defaults", "quiet")
        reset.clicked.connect(self._reset)
        foot.addWidget(reset)
        outer.addLayout(foot)
        self.error = ""

    # ----- saving -----

    def _apply(self, name: str, value: str) -> None:
        candidate = st.Settings(**self.settings.to_dict())
        if err := st.set_value(candidate, name, value):
            self.error = err
        else:
            self._save(candidate)
        self.refresh()

    def _save(self, candidate: st.Settings) -> None:
        try:
            st.save(candidate)
        except OSError as e:
            self.error = f"Couldn't save settings ({e.strerror}). Nothing was changed."
            return
        self.error = ""
        self.settings = candidate
        self.settings_changed.emit(candidate)

    def _reset(self) -> None:
        self._save(st.Settings())
        self._sync_menu()
        self.refresh()

    def _set_menu(self, value: str) -> None:
        self._apply("right_click", value)
        self._sync_menu(take_over=True)  # they pressed the switch: this copy takes the menu
        self.refresh()

    def _sync_menu(self, take_over: bool = False) -> None:
        if err := right_click.apply(self.settings.right_click == "on", take_over):
            self.error = err

    # ----- drawing -----

    def refresh(self, settings: st.Settings | None = None) -> None:
        if settings:
            self.settings = settings
        s = self.settings
        clear_layout(self.body)
        self.body.addWidget(label("Settings", "H1"))
        self.body.addWidget(label("Saved on this computer only. The command line uses the same settings, so both "
                                  "always behave alike.", "Lede", wrap=True))
        if self.error:
            self.body.addWidget(label(self.error, "ProblemTitle", wrap=True))

        records = history.read_all()
        hidden = hm.would_remove(records, s.log_days)
        card, v, head = _card("Keep the backup log for")
        clear = button("Clear history…")
        clear.setEnabled(bool(hm.visible(records, s.log_days)))
        head.addWidget(clear)
        help_ = label(log_help(s.log, hidden), "Help", wrap=True)
        if s.log == "none":
            help_.setProperty("tone", "warn")
        v.addWidget(help_)
        v.addWidget(self._picker("log", LOG_OPTIONS, s.log, "Keep the backup log for"))
        confirm = QHBoxLayout()
        v.addLayout(confirm)
        clear.clicked.connect(lambda: self._confirm_clear(confirm, len(records)))
        self.body.addWidget(card)

        card, v, _ = _card("After a pass")
        help_ = label(AFTER_HELP[s.after_pass], "Help", wrap=True)
        if s.after_pass == "always":
            help_.setProperty("tone", "warn")
        v.addWidget(help_)
        v.addWidget(self._picker("after_pass", AFTER_OPTIONS, s.after_pass, "After a pass"))
        self.body.addWidget(card)

        card, v, _ = _card("Default check for .age files")
        v.addWidget(label(CHECK_HELP[s.check], "Help", wrap=True))
        v.addWidget(self._picker("check", CHECK_OPTIONS, s.check, "Default check"))
        self.body.addWidget(card)

        card, v, _ = _card("Checksum file (.sha256)")
        v.addWidget(label(FINGERPRINT_HELP[s.fingerprint], "Help", wrap=True))
        v.addWidget(self._picker("fingerprint", FINGERPRINT_OPTIONS, s.fingerprint, "Checksum file"))
        self.body.addWidget(card)

        card, v, _ = _card("Where to look for your key")
        row = Row(GlyphIcon("folder"))
        row.meta.addWidget(label(s.key_dir, "FileName", path=True))
        chosen = Path(s.key_file).name if s.key_file else ""
        row.meta.addWidget(label(f"vinezip uses {chosen}, the key you chose last. If it's gone, it looks in this "
                                 "folder for a key.txt." if chosen else
                                 "vinezip looks in this folder for a key.txt. A key with any other name: choose it "
                                 "once on the Start screen and it's remembered.", "Mute", wrap=True))
        change = button("Change…")
        change.setAccessibleName("Change the folder where vinezip looks for your key")
        change.clicked.connect(self._choose_key_dir)
        row.add_button(change)
        v.addWidget(row)
        self.body.addWidget(card)

        card, v, _ = _card("Open vinezip in")
        v.addWidget(label(START_MODE_HELP[s.start_mode], "Help", wrap=True))
        v.addWidget(self._picker("start_mode", START_MODE_OPTIONS, s.start_mode, "Open vinezip in"))
        self.body.addWidget(card)

        if shell_menu.supported():
            card, v, _ = _card("Right-click menu")
            v.addWidget(label(MENU_HELP, "Help", wrap=True))
            problem = (MENU_ELSEWHERE if shell_menu.points_elsewhere()
                       else MENU_MISSING if s.right_click == "on" and not shell_menu.is_on() else "")
            if problem:
                warn = label(problem, "Help", wrap=True)
                warn.setProperty("tone", "warn")
                v.addWidget(warn)
            menu = Segmented(MENU_OPTIONS, s.right_click, "Explorer right-click menu")
            menu.changed.connect(lambda value: self._set_menu(value) if value != self.settings.right_click else None)
            v.addWidget(menu)
            self.body.addWidget(card)

        card, v, _ = _card("Theme")
        v.addWidget(label("\"Match system\" follows your Windows or macOS light / dark mode.", "Help", wrap=True))
        v.addWidget(self._picker("theme", THEME_OPTIONS, s.theme, "Theme"))
        self.body.addWidget(card)

        card, v, _ = _card("Updates")
        v.addWidget(label(f"This is vinezip {__version__}. Updating means downloading the newer version and "
                          f"replacing this one. vinezip never goes online by itself.", "Help", wrap=True))
        url = updates.releases_url()
        check = button("Check for updates")
        check.setEnabled(bool(url))
        if url:
            check.setToolTip(url)
            check.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
        else:
            v.addWidget(label("No download page is set for this copy of vinezip.", "Mute", wrap=True))
        v.addWidget(check, 0, Qt.AlignmentFlag.AlignLeft)
        self.body.addWidget(card)
        self.body.addStretch(1)
        self.saved_to.setText(f"Saved to {st.settings_path()}")

    def _picker(self, name: str, options, value: str, accessible: str) -> Segmented:
        seg = Segmented(options, value, accessible)
        seg.changed.connect(lambda v, n=name: self._apply(n, v) if v != getattr(self.settings, n) else None)
        return seg

    def _confirm_clear(self, row: QHBoxLayout, count: int) -> None:
        clear_layout(row)
        row.addWidget(label(f"Delete all {count} entries? This can't be undone.", None, wrap=True), 1)
        yes = button("Delete all", "danger")
        no = button("Cancel", "quiet")
        row.addWidget(yes)
        row.addWidget(no)

        def do_clear() -> None:
            err = history.delete_log()
            self.error = f"{err[:1].upper()}{err[1:]}." if err else ""
            self.refresh()
            self.settings_changed.emit(self.settings)  # lets the window update the History count

        yes.clicked.connect(do_clear)
        no.clicked.connect(lambda: self.refresh())

    def _choose_key_dir(self) -> None:
        start = Path(self.settings.key_dir).expanduser()
        path = QFileDialog.getExistingDirectory(self, "Where should vinezip look for your key?",
                                                str(start if start.is_dir() else Path.home()))
        if path:
            self._apply("key_dir", str(Path(path)))


def _card(title: str) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
    """A settings card: title row (with room for a button on the right), then explanation, then picker."""
    card = QFrame()
    card.setObjectName("InfoCard")
    v = QVBoxLayout(card)
    v.setContentsMargins(16, 14, 16, 16)
    v.setSpacing(10)
    head = QHBoxLayout()
    head.addWidget(label(title, "CardTitle", wrap=True), 1)
    v.addLayout(head)
    return card, v, head
