"""Plain words on the Running screen, History and Settings, and the empty Start screen's one help line.
Model tests always run; app tests need PySide6."""
import importlib.util
import os
import unittest
from dataclasses import replace
from pathlib import Path

from helpers import dispose_window
from vinezip import procs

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

    def test_empty_backups_screen_has_one_help_line_and_no_footer(self):
        """Under the tiles: "What's age?" and the Zip & Unzip hop on one line; no download link (History keeps its
        card); no offline line and no empty footer."""
        self.win.set_mode("backups")
        start = self.win.start
        self.assertIs(start.to_files.parentWidget(), start.age_note)
        self.assertFalse(hasattr(start, "to_download"))
        self.assertNotIn("Offline", self.texts(start))
        self.assertTrue(start.footer.isHidden())
        self.win.show_tab("history")
        self.assertIn("Check a downloaded backup", self.texts(self.win.history_screen))

    def test_version_sits_at_the_bottom_of_every_screen(self):
        from vinezip import __version__
        for tab in ("start", "history", "settings"):
            self.win.show_tab(tab)
            self.assertEqual(self.win.version.text(), f"vinezip {__version__}")
            self.assertTrue(self.win.version.isVisibleTo(self.win))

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
