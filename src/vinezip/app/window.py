"""The main window: brand header, one row with the Backups | Zip & Unzip switch (left) and History / Settings
(right), and the screen area. History and Settings are pages: the switch makes way for "Back" while they're open."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QHBoxLayout, QMainWindow, QMessageBox, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import __version__, api, history
from .. import messages as m
from ..settings import Settings
from ..settings import load as load_settings
from ..settings import save as save_settings
from . import a11y
from . import theme as th
from .history_model import visible as hm_visible
from .history_screen import HistoryScreen
from .logo import LogoColors, VineLogo, app_icon
from . import result_model as rv
from .result_bar import ResultBar
from .result_screen import ResultScreen
from .run_screen import RunScreen
from .runner import RunThread
from .settings_screen import SettingsScreen
from . import start_model as sm
from .start_parts import SmallStep
from .start_screen import StartScreen
from .welcome_screen import BACKUP_JOBS, WelcomeScreen, mode_for_drop
from .widgets import Backdrop, BackLink, CountTab, HomeLink, Segmented, clock_icon, gear_icon, label, set_prop

MODES = [(sm.BACKUPS, "Backups"), (sm.FILES, "Zip & Unzip")]
MODE_SUBTITLES = {sm.BACKUPS: "encrypted .age · needs your key", sm.FILES: "everyday zips · no key"}

MIN_W, MIN_H = 720, 640
DEFAULT_W, DEFAULT_H = 980, 860
RESULT_DELAY_MS = 450  # a beat to see the last step tick off before the result appears


class MainWindow(QMainWindow):
    theme_changed = Signal()

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle("vinezip")
        self.setMinimumSize(MIN_W, MIN_H)
        self.resize(DEFAULT_W, DEFAULT_H)
        self._sized = False

        root = Backdrop()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(24, 18, 24, 8)
        outer.setSpacing(16)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        self.home = HomeLink()  # the logo and the name: "home" from any screen
        self.home.clicked.connect(self._go_home)
        self.brand_logo = VineLogo(44, LogoColors.for_theme(th.current()))
        self.home.row.addWidget(self.brand_logo)
        self.wordmark = label("", "Wordmark")
        self.wordmark.setTextFormat(Qt.TextFormat.RichText)
        self.home.row.addWidget(self.wordmark)
        for w in (self.brand_logo, self.wordmark):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)  # the click belongs to the link
        brand.addWidget(self.home)
        brand.addStretch(1)
        outer.addLayout(brand)

        card = QWidget()
        card.setObjectName("Card")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer.addWidget(card, 1)
        self.version = label(f"vinezip {__version__}", "Version")  # every screen, small and centred at the bottom
        self.version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self.version)
        cv = QVBoxLayout(card)
        cv.setContentsMargins(26, 14, 26, 26)
        cv.setSpacing(20)

        tabs = QWidget()
        tabs.setObjectName("Tabs")
        tabs.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        th_row = QHBoxLayout(tabs)
        th_row.setContentsMargins(0, 0, 0, 0)
        th_row.setSpacing(4)
        self.mode_switch = Segmented(MODES, settings.opening_mode, "Mode", MODE_SUBTITLES)
        self.mode_switch.changed.connect(self._mode_clicked)
        th_row.addWidget(self.mode_switch, 0, Qt.AlignmentFlag.AlignVCenter)
        self.back_button = BackLink()
        self.back_button.clicked.connect(self._go_back)
        th_row.addWidget(self.back_button, 0, Qt.AlignmentFlag.AlignVCenter)
        th_row.addStretch(1)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(False)  # on the Start screen neither page is shown as current
        self.tabs: dict[str, QPushButton] = {}
        for key, text in (("history", " History"), ("settings", " Settings")):  # the space: room after the icon
            b = CountTab(text) if key == "history" else QPushButton(text)
            b.setObjectName("Tab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tab_group.addButton(b)
            self.tabs[key] = b
            b.setAccessibleName(text.strip())
            th_row.addWidget(b)
        top = QVBoxLayout()  # "1 Pick a mode" just above the switch, while the Start screen is empty
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self.mode_step = SmallStep(1, "Pick a mode")
        top.addWidget(self.mode_step)
        top.addWidget(tabs)
        cv.addLayout(top)
        self.result_bar = ResultBar()  # on the Start screens while the last result is still there to go back to
        self.result_bar.back.connect(self._back_to_result)
        self.result_bar.dismissed.connect(self._forget_result)
        self.result_bar.hide()
        cv.addWidget(self.result_bar)

        self.stack = QStackedWidget()
        self.stack.setObjectName("ScreenHost")
        self.start = StartScreen(settings)
        self.start.picked_changed.connect(self._title)
        self.start.start_requested.connect(self._start_requested)
        self.history_screen = HistoryScreen(settings)
        self.history_screen.open_settings.connect(lambda: self.show_tab("settings"))
        self.history_screen.verify_file.connect(self._verify_file)
        self.settings_screen = SettingsScreen(settings)
        self.settings_screen.settings_changed.connect(self.apply_settings)
        self.start.mode_requested.connect(lambda mode: self.set_mode(mode, carry=True))
        self.start.open_settings.connect(lambda: self.show_tab("settings"))
        self._before_settings = "start"
        self._page_from = "start"  # where History's Back returns to: "start", or "result" when opened from one
        # The mode the last result belongs to, while that result can still be shown again ("Back to the result" on
        # the bar and on History / Settings). None once it's let go: Done with nothing left to decide, the bar's x,
        # or a new job.
        self._result_mode: str | None = None
        self.screens = {"start": self.start, "history": self.history_screen, "settings": self.settings_screen}
        for key, w in self.screens.items():
            self.stack.addWidget(w)
            if key in self.tabs:
                self.tabs[key].clicked.connect(lambda _=False, k=key: self.show_tab(k))
        self.welcome = WelcomeScreen()  # first run only: see show_welcome()
        self.welcome.job_chosen.connect(self._welcome_job)
        self.welcome.dropped.connect(self._welcome_drop)
        self.stack.addWidget(self.welcome)
        self.run_screen = RunScreen()
        self.result_screen = ResultScreen()
        self.stack.addWidget(self.run_screen)
        self.stack.addWidget(self.result_screen)
        self.result_screen.back_to_start.connect(self._back_to_start)
        self.result_screen.run_again.connect(lambda: self._start_requested(self._last_state))
        self.result_screen.full_check.connect(  # after a Quick check: same file and key, the full Check
            lambda: self._start_requested(sm.replace(self._last_state, quick=False)))
        self.result_screen.start_another.connect(self._done)  # "Check another backup": the same clean screen
        self.result_screen.done.connect(self._done)
        self.result_screen.choose_key.connect(self._choose_different_key)
        self.result_screen.change_backup.connect(self._change_backup)
        self.result_screen.open_history.connect(lambda: self.show_tab("history"))
        self.result_screen.open_settings.connect(lambda: self.show_tab("settings"))
        self.result_screen.verify_file.connect(self._verify_file)  # "Verify the .age" after adding a fingerprint
        self.thread: RunThread | None = None
        self._last_state = None
        self._close_when_done = False
        cv.addWidget(self.stack, 1)
        self.stack.currentChanged.connect(self._mode_step_shown)
        self.stack.currentChanged.connect(self._result_bar_shown)
        self.start.empty_changed.connect(self._mode_step_shown)
        self._mode_step_shown()  # Start was already current and drawn before these were connected
        self.show_tab("start")
        self.apply_theme()
        self._shortcuts()

    def _shortcuts(self) -> None:
        """Ctrl+O (Cmd+O on Mac) chooses a file; Ctrl+H opens History; Esc cancels a running check (clean-up still
        runs) or goes back from History / Settings."""
        def open_file() -> None:
            if self.stack.currentWidget() is self.start and not self.running:
                self.start._browse_file()

        def escape() -> None:
            if self.running and self.stack.currentWidget() is self.run_screen and self.run_screen.cancel_btn.isEnabled():
                self.run_screen.cancel_btn.click()
            elif self.back_button.isVisible():
                self._go_back()

        def history_() -> None:
            if not self.running:
                self.show_tab("history")

        QShortcut(QKeySequence.StandardKey.Open, self, open_file)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, escape)
        QShortcut(QKeySequence("Ctrl+H"), self, history_)

    # ----- first run -----

    def show_welcome(self) -> None:
        """The first-run "What do you want to do?" screen: the switch shows no mode yet and is outlined."""
        self.mode_switch.clear()
        set_prop(self.mode_switch, "attention", True)
        self.stack.setCurrentWidget(self.welcome)

    def _leave_welcome(self) -> None:
        """Any way out of the first-run screen ends it for good."""
        if self.stack.currentWidget() is not self.welcome:
            return
        set_prop(self.mode_switch, "attention", False)
        self.mode_switch.buttons[self.start.state.mode].setChecked(True)
        if self.settings.welcome != "done":
            self.settings.welcome = "done"
            fresh = load_settings()  # on top of what's on disk, so nothing else is overwritten
            fresh.welcome = "done"
            try:
                save_settings(fresh)
            except OSError:
                pass  # it just shows once more next time

    def _welcome_job(self, job: str) -> None:
        self.set_mode("backups" if job in BACKUP_JOBS else "files")
        QTimer.singleShot(0, lambda: self.start.browse_for(job))  # the Start screen is drawn before the picker opens

    def _welcome_drop(self, path: Path) -> None:
        self.set_mode(mode_for_drop(path))
        self.start.pick_path(path)

    def _mode_clicked(self, mode: str) -> None:
        """The header switch. From a result it opens a clean Start screen in that mode: the finished file doesn't
        come along, and the result stays one click away on the bar."""
        if self.stack.currentWidget() is self.result_screen:
            self._leave_result()
        self.set_mode(mode)

    def set_mode(self, mode: str, carry: bool = False) -> None:
        """Backups | Zip & Unzip. The switch brings back what that mode had picked; a link on the Start screen
        ("Switch to Backups", "Unzip it instead") takes the picked file along (`carry`). The mode is remembered for
        next time."""
        self._leave_welcome()
        self.mode_switch.buttons[mode].setChecked(True)
        self.start.set_mode(mode, carry)
        if self.stack.currentWidget() is not self.start:
            self.show_tab("start")
        if self.settings.last_mode != mode:
            self.settings.last_mode = mode
            fresh = load_settings()  # save on top of what's on disk, so nothing else is overwritten
            fresh.last_mode = mode
            try:
                save_settings(fresh)
            except OSError:
                pass  # only the "open in the last mode" memory is lost; nothing to tell the user

    def open_path(self, path: Path) -> None:
        """Opened from Explorer's right-click menu: Zip & Unzip with that folder or archive picked. Nothing runs
        until the user presses the button."""
        self._forget_result()  # something new
        self.set_mode("files")
        self.start.pick_path(path)

    def _mode_step_shown(self, *_args) -> None:
        """"1 Pick a mode" only on the empty Start screen: once a file is picked, the screen's own numbered
        steps take over (two "1"s would clash), and other screens have nothing to pick."""
        self.mode_step.setVisible(self.stack.currentWidget() is self.start and not self.start.state.picked)

    def _go_back(self) -> None:
        to = self._before_settings if self.stack.currentWidget() is self.settings_screen else self._page_from
        self.show_tab("start" if to == "result" and not self._result_mode else to)

    def show_tab(self, key: str) -> None:
        """"start" / "history" / "settings", or "result" (the last result, still on its screen)."""
        self._leave_welcome()
        here = self.stack.currentWidget()
        page = key in ("history", "settings")
        if page and here not in (self.history_screen, self.settings_screen):  # entering the pages: remember from where
            self._page_from = "result" if here is self.result_screen and self._result_mode else "start"
            self._before_settings = self._page_from
        if key != "settings":
            self._before_settings = key  # where Settings' "← Back" returns to
        for k, b in self.tabs.items():
            b.setChecked(k == key)
        self.mode_switch.setVisible(not page)  # a page has Back instead, so it's never unclear where you'll land
        self.back_button.setVisible(page)
        back = "Back to the result" if (self._before_settings if key == "settings" else self._page_from) == "result" \
            else "Back"
        self.back_button.setText(back)
        self.back_button.setAccessibleName(back)
        if key == "history":
            self.history_screen.refresh(self.settings)
        elif key == "settings":
            self.settings_screen.refresh(load_settings())  # may have been changed from the command line
        self.stack.setCurrentWidget(self.result_screen if key == "result" else self.screens[key])
        self._refresh_history_count()

    def _title(self, name: str) -> None:
        self.setWindowTitle(f"vinezip · {name}" if name else "vinezip")

    # ----- a run: Start -> Running -> Result -----

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.isRunning()

    def _lock_tabs(self, locked: bool) -> None:
        for b in (*self.tabs.values(), *self.mode_switch.buttons.values()):
            b.setEnabled(not locked)

    def _start_requested(self, state) -> None:
        if self.running or state is None:
            return
        self.settings = load_settings()  # pick up changes made from the command line meanwhile
        self._last_state = state
        self._forget_result()  # a new run: the old result is gone
        self.thread = t = RunThread(state, self, fingerprint_off=self.settings.fingerprint_off)
        t.step.connect(self.run_screen.on_step)
        t.files.connect(self.run_screen.on_files)
        t.data.connect(self.run_screen.on_data)
        t.done.connect(self._run_done)
        t.crashed.connect(self._run_crashed)
        self.run_screen.cancel_requested.connect(t.cancel)
        self.run_screen.begin(state)
        self.stack.setCurrentWidget(self.run_screen)
        self._lock_tabs(True)
        t.start()

    def _run_done(self, res: api.RunResult, age_messages: str) -> None:
        self.run_screen.finish(res)
        logged = False
        if api.is_logged(res):
            err = api.log_run(res, self.settings)
            logged = err is None and self.settings.log_days != 0
        QTimer.singleShot(0 if self._close_when_done else RESULT_DELAY_MS, self,  # self: dropped if the window goes
                          lambda: self._show_result(res, logged, age_messages))

    def _run_crashed(self, detail: str) -> None:
        s = self._last_state
        self._run_done(api.RunResult(s.action, s.key, problem=m.app_unexpected(detail)), "")

    def _show_result(self, res: api.RunResult, logged: bool, age_messages: str) -> None:
        try:
            self.run_screen.cancel_requested.disconnect()
        except (RuntimeError, TypeError):
            pass
        if self.thread is not None:
            self.thread.wait(5000)  # it has already finished its work; this just reaps the thread
        self.thread = None
        self._lock_tabs(False)
        if self._close_when_done:
            self.close()
            return
        self.result_screen.show_result(res, self.settings, logged, age_messages)
        self._result_mode = self._last_state.mode if self._last_state else None
        self.stack.setCurrentWidget(self.result_screen)
        for b in self.tabs.values():
            b.setChecked(False)
        a11y.focus_soon(self.result_screen.verdict)  # screen readers announce the verdict (no visible ring)
        self._refresh_history_count()

    def _back_to_start(self) -> None:
        self._forget_result()  # you left the result
        self.start.refresh_picked()  # keeps the file loaded, so a different action can be tried
        self.show_tab("start")

    # ----- leaving a result: never a dead end, nothing lost -----

    def _leave_result(self, done: bool = False) -> None:
        """Away from the result to a clean Start screen. The result stays reachable (the bar) - except after Done
        with nothing left to decide, which means "finished"."""
        if done and not self.result_screen.open_steps():
            self._forget_result()
        self.start.clear()

    def _done(self) -> None:
        self._leave_result(done=True)
        self.show_tab("start")

    def _go_home(self) -> None:
        """The logo: the Start screen. Nothing happens during a run or on the first-run screen."""
        here = self.stack.currentWidget()
        if self.running or here in (self.run_screen, self.welcome):
            return
        if here is self.result_screen:
            self._leave_result()
        self.show_tab("start")

    def _back_to_result(self) -> None:
        mode = self._result_mode
        if mode is None:
            return
        self.mode_switch.buttons[mode].setChecked(True)
        self.start.set_mode(mode)
        self.show_tab("result")

    def _forget_result(self) -> None:
        self._result_mode = None
        self._result_bar_shown()

    def _result_bar_shown(self, *_args) -> None:
        """The bar: only on the Start screens, while there's a result to go back to."""
        v = self.result_screen.view
        shown = self.stack.currentWidget() is self.start and self._result_mode is not None and v is not None
        if shown:
            picked = self._last_state.picked if self._last_state else None
            self.result_bar.show_for(v.kind in (rv.PASS_KIND, rv.WARN_KIND), picked.name if picked else "", v.word,
                                     self.result_screen.open_steps())
        self.result_bar.setVisible(shown)

    def _choose_different_key(self) -> None:
        """The key couldn't unlock the backup: pick another key, then the same run again with it."""
        if self._last_state is None or self.running:
            return
        if key := self.start._browse_key():  # also remembered, as when it's chosen on the Start screen
            self._start_requested(sm.with_key(self._last_state, key))

    def _change_backup(self) -> None:
        """...or another backup: back to Start (the key is kept), with the backup picker open."""
        self._back_to_start()
        QTimer.singleShot(0, self, lambda: self.start._browse_file("age"))

    def _verify_file(self, path) -> None:
        """Open an .age on the Start screen, ready to verify ('Check it now' in History, 'Check the .age' on a
        result)."""
        self._forget_result()
        self.set_mode(sm.BACKUPS)
        self.start.pick_path(path)
        self.start.choose("verify", quick=False)
        self.show_tab("start")

    def apply_settings(self, settings: Settings) -> None:
        """A setting was saved on the Settings screen: theme, key folder and counts take effect at once."""
        theme_changed = settings.theme != self.settings.theme
        settings.last_mode = self.settings.last_mode  # the window owns this one; a Settings save may be older
        self.settings = settings
        self.start.apply_settings(settings)
        if theme_changed:
            self.restyle()
        self._refresh_history_count()

    def restyle(self) -> None:
        th.set_current(th.resolve(self.settings.theme))
        app = QApplication.instance()
        if app:
            app.setStyleSheet(th.stylesheet(th.current()))
        self.apply_theme()
        current = self.stack.currentWidget()
        if current is self.settings_screen:
            self.settings_screen.refresh()
        elif current is self.history_screen:
            self.history_screen.refresh()

    def follow_system_theme(self, *_args) -> None:
        if self.settings.theme == "system":
            self.restyle()

    def _refresh_history_count(self) -> None:
        count = len(hm_visible(history.read_all(), self.settings.log_days))
        self.tabs["history"].set_count(count)  # drawn as a pill after the text
        self.tabs["history"].setAccessibleName(f"History, {count} check{'s' if count != 1 else ''}" if count
                                               else "History")

    def closeEvent(self, e) -> None:
        """Never leave temporary plaintext behind: closing mid-run cancels, waits for clean-up, then closes."""
        if self.thread is not None:
            if not self._close_when_done:
                answer = QMessageBox.question(self, "Stop the run?",
                                              "A check is still running. Stop it and close vinezip?\n"
                                              "Temporary files are deleted before the window closes.")
                if answer == QMessageBox.StandardButton.Yes:
                    self._close_when_done = True
                    self.thread.cancel()
            e.ignore()
            return
        super().closeEvent(e)

    def apply_theme(self) -> None:
        t = th.current()
        self.wordmark.setText(f'vine<span style="color:{t.vine}">zip</span>')
        colors = LogoColors.for_theme(t)
        self.brand_logo.set_colors(colors)
        self.tabs["history"].setIcon(clock_icon(t.q("mute")))
        self.tabs["settings"].setIcon(gear_icon(t.q("mute")))
        self.setWindowIcon(app_icon(LogoColors.for_theme(th.resolve("dark")), "#13261b"))
        self.start.render()  # recreates painted pieces with the new colours
        self.centralWidget().update()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self._sized:
            self._sized = True
            QTimer.singleShot(0, self, self.fit_to_screen)
            # Qt would focus the first tab on launch and show its keyboard-focus style to mouse users. Park focus
            # on the background instead; the first Tab press still lands on the mode switch.
            QTimer.singleShot(0, self, lambda: self.centralWidget().setFocus(Qt.FocusReason.OtherFocusReason))

    def fit_to_screen(self) -> None:
        """Size the window once it's on its screen. Two real problems this fixes: on a high-DPI display Qt can shrink
        the first window by the scaling factor (980x860 arrived as 613x538, below the minimum), and on a small
        laptop screen the default height doesn't fit. Never smaller than the minimum, never bigger than the screen."""
        screen = self.screen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        frame_h = max(0, self.frameGeometry().height() - self.height())
        w = max(MIN_W, min(DEFAULT_W, int(avail.width() * 0.92)))
        h = max(MIN_H, min(DEFAULT_H, avail.height() - frame_h - 16))
        if (self.width(), self.height()) != (w, h):
            self.resize(w, h)
        frame = self.frameGeometry()
        if not avail.contains(frame):  # e.g. title bar placed above the screen's top edge: centre it instead
            frame.moveCenter(avail.center())
            self.move(frame.topLeft())

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == e.Type.ActivationChange and self.isActiveWindow():
            self.start.refresh_key()
