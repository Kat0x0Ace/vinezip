"""Plain words on the Running screen, History and Settings, and "Check a download →" on the empty Start screen.
Model tests always run; app tests need PySide6."""
import importlib.util
import os
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from helpers import dispose_window
from vinezip import procs, settings

HAVE_QT = importlib.util.find_spec("PySide6") is not None
JARGON = ("plaintext", "case collision", "extract", "decrypt", "test-restor")


def state(action, kind="age", **kw):
    from vinezip.app import start_model as sm
    picked = sm.Picked(Path("C:/Users/you/Downloads/backup-2026-12-08.zip.age"), kind=kind, size=1)
    return replace(sm.StartState(), picked=picked, action=action, key=Path("C:/Users/you/Downloads/project-x.key"),
                   **kw)


class RunningScreenWords(unittest.TestCase):
    def test_no_jargon_in_any_step_or_title(self):
        from vinezip.app import run_model as rm
        from vinezip.app import start_model as sm
        for s in (state(sm.VERIFY), state(sm.VERIFY, quick=True),
                  state(sm.RESTORE, restore_to=Path("C:/Users/you/Downloads/restored"))):
            texts = [rm.run_title(s)] + [t for r in rm.plan_rows(s) for t in (r.title, r.detail)]
            for t in texts:
                self.assertFalse([w for w in JARGON if w in t.lower()], t)

    def test_the_file_is_named(self):
        from vinezip.app import run_model as rm
        from vinezip.app import start_model as sm
        self.assertEqual(rm.run_file(state(sm.VERIFY)), "backup-2026-12-08.zip.age · Downloads")
        self.assertEqual(rm.run_file(replace(sm.StartState(), picked=None)), "")


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class InTheApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("VINEZIP_HOME")
        os.environ["VINEZIP_HOME"] = self.tmp.name
        from vinezip.app.main import build_app
        self.app, self.win = build_app(["test"])
        self.win.show()

    def tearDown(self):
        dispose_window(self.win)
        procs.hide_windows = False
        if self.old_home is None:
            os.environ.pop("VINEZIP_HOME", None)
        else:
            os.environ["VINEZIP_HOME"] = self.old_home
        self.tmp.cleanup()

    def spin(self, n=20):
        for _ in range(n):
            self.app.processEvents()

    def texts(self, w):
        from PySide6.QtWidgets import QLabel
        return " ".join(lb.text() for lb in w.findChildren(QLabel))

    def test_check_a_download_opens_history_with_its_picker(self):
        self.win.set_mode("backups")
        self.assertTrue(self.win.start.to_download.isVisibleTo(self.win.start))
        with mock.patch("vinezip.app.history_screen.QFileDialog.getOpenFileName", return_value=("", "")) as pick:
            self.win.start.to_download.clicked.emit()
            self.spin()
        self.assertIs(self.win.stack.currentWidget(), self.win.history_screen)
        pick.assert_called_once()

    def test_with_the_log_off_it_says_why_instead_of_opening_a_picker(self):
        st = settings.load()
        settings.set_value(st, "log", "none")
        settings.save(st)
        self.win.settings = settings.load()
        with mock.patch("vinezip.app.history_screen.QFileDialog.getOpenFileName") as pick:
            self.win.start.check_download.emit()
            self.spin()
        pick.assert_not_called()
        self.assertIn("The backup log is off", self.texts(self.win.history_screen))

    def test_history_says_what_is_logged(self):
        self.win.show_tab("history")
        self.assertIn("unzipping and zipping aren't logged", self.texts(self.win.history_screen))

    def test_settings_dont_say_plaintext_or_key_txt_as_the_only_name(self):
        self.win.show_tab("settings")
        said = self.texts(self.win.settings_screen)
        self.assertNotIn("plaintext", said.lower())
        self.assertIn("Where to look for your key", said)
        self.assertNotIn("Where to look for key.txt", said)


if __name__ == "__main__":
    unittest.main()
