"""First run: the "What do you want to do?" screen. Shown once (Settings value welcome=show, hidden from the
Settings screen), skipped when opened from the right-click menu. A job opens its mode and the matching picker,
a drop picks the mode from the file, and any way out ends it for good."""
import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import AgeTestCase, dispose_window, make_zip
from vinezip import procs, settings

HAVE_QT = importlib.util.find_spec("PySide6") is not None


class TheSetting(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self._env = mock.patch.dict(os.environ, {"VINEZIP_HOME": str(self.home)})
        self._env.start()

    def tearDown(self):
        self._env.stop()

    def test_shown_until_done_and_only_two_values(self):
        s = settings.load()
        self.assertEqual(s.welcome, "show")
        self.assertIsNotNone(settings.set_value(s, "welcome", "maybe"))
        self.assertIsNone(settings.set_value(s, "welcome", "done"))
        settings.save(s)
        self.assertEqual(settings.load().welcome, "done")


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class InTheApp(AgeTestCase, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def setUp(self):
        super().setUp()
        st = settings.load()
        settings.set_value(st, "key_dir", str(self.root))
        settings.save(st)
        self.win = None

    def tearDown(self):
        if self.win:
            dispose_window(self.win)
        procs.hide_windows = False
        super().tearDown()

    def launch(self, argv=("vinezip",)):
        """What main() does after building the window, without starting the event loop."""
        from vinezip.app import main as app_main
        if self.win:
            dispose_window(self.win)
        self.app, self.win = app_main.build_app(["test"])
        self.win.show()
        if path := app_main.opened_with(list(argv)):  # same order as main()
            self.win.open_path(path)
        elif self.win.settings.welcome == "show":
            self.win.show_welcome()
        return self.win

    def spin(self, seconds=0.1):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def on_welcome(self) -> bool:
        return self.win.stack.currentWidget() is self.win.welcome

    def test_first_launch_shows_it_once(self):
        win = self.launch()
        self.assertTrue(self.on_welcome())
        self.assertFalse(any(b.isChecked() for b in win.mode_switch.buttons.values()))  # no mode chosen yet
        self.assertTrue(win.mode_switch.property("attention"))
        self.assertEqual(set(win.welcome.jobs), {"check", "extract", "encrypt", "unzip", "zip"})
        win.mode_switch.buttons["files"].click()  # using the switch ends it too
        self.assertIs(win.stack.currentWidget(), win.start)
        self.assertEqual(win.start.state.mode, "files")
        self.assertFalse(win.mode_switch.property("attention"))
        self.assertEqual(settings.load().welcome, "done")
        self.launch()
        self.assertFalse(self.on_welcome())

    def test_each_job_opens_its_mode_and_picker(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", [("a.txt", b"a")]))
        cases = {"check": ("backups", age, "verify"), "extract": ("backups", age, "restore"),
                 "unzip": ("files", self.root / "b.zip", "restore")}
        for job, (mode, path, action) in cases.items():
            with self.subTest(job):
                settings.set_value(st := settings.load(), "welcome", "show")
                settings.save(st)
                win = self.launch()
                with mock.patch("vinezip.app.start_screen.QFileDialog.getOpenFileName", return_value=(str(path), "")):
                    win.welcome.jobs[job].click()
                    self.spin()
                self.assertEqual((win.start.state.mode, win.start.state.picked.path, win.start.state.action),
                                 (mode, path, action))
                self.assertEqual(settings.load().welcome, "done")

    def test_encrypt_job_lands_on_the_tile_with_file_and_folder_buttons(self):
        """One picker can't offer a file or a folder, so Encrypt opens none: the Encrypt tile has a button each."""
        win = self.launch()
        with mock.patch("vinezip.app.start_screen.QFileDialog.getOpenFileName") as pick:
            win.welcome.jobs["encrypt"].click()
            self.spin()
        pick.assert_not_called()
        self.assertIs(win.stack.currentWidget(), win.start)
        self.assertEqual(win.start.state.mode, "backups")
        self.assertIsNone(win.start.state.picked)
        self.assertFalse(win.start.empty_section.isHidden())

    def test_zip_job_opens_the_folder_picker(self):
        folder = self.root / "photos"
        folder.mkdir()
        (folder / "a.jpg").write_bytes(b"x")
        win = self.launch()
        with mock.patch("vinezip.app.start_screen.QFileDialog.getExistingDirectory", return_value=str(folder)):
            win.welcome.jobs["zip"].click()
            self.spin()
        self.assertEqual((win.start.state.mode, win.start.state.action), ("files", "zip"))

    def test_cancelling_the_picker_leaves_the_empty_start_screen(self):
        win = self.launch()
        with mock.patch("vinezip.app.start_screen.QFileDialog.getOpenFileName", return_value=("", "")):
            win.welcome.jobs["check"].click()
            self.spin()
        self.assertIs(win.stack.currentWidget(), win.start)
        self.assertIsNone(win.start.state.picked)
        self.assertEqual(settings.load().welcome, "done")

    def test_a_drop_picks_the_mode_from_the_file(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", [("a.txt", b"a")]))
        folder = self.root / "notes"
        folder.mkdir()
        for path, mode in ((age, "backups"), (self.root / "b.zip", "files"), (folder, "files")):
            with self.subTest(path.name):
                settings.set_value(st := settings.load(), "welcome", "show")
                settings.save(st)
                win = self.launch()
                win.welcome.dropped.emit(path)
                self.assertEqual((win.start.state.mode, win.start.state.picked.path), (mode, path))
                self.assertIs(win.stack.currentWidget(), win.start)

    def test_opened_from_the_right_click_menu_skips_it(self):
        src = make_zip(self.root / "b.zip", [("a.txt", b"a")])
        self.launch(("vinezip", str(src)))
        self.assertFalse(self.on_welcome())
        self.assertEqual(settings.load().welcome, "show")  # still waiting for a plain launch

    def test_going_to_settings_ends_it_and_back_lands_on_start(self):
        win = self.launch()
        win.tabs["settings"].click()
        self.assertEqual(settings.load().welcome, "done")
        win.back_button.click()
        self.assertIs(win.stack.currentWidget(), win.start)
        self.assertTrue(any(b.isChecked() for b in win.mode_switch.buttons.values()))


if __name__ == "__main__":
    unittest.main()
