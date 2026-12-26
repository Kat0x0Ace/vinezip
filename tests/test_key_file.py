"""The key file: any name, remembered (only its location), and never deleted unless you pick it yourself (or say
you keep another copy)."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import AgeTestCase, dispose_window, make_zip
from vinezip import api, cleanup, settings

HAVE_QT = importlib.util.find_spec("PySide6") is not None


class KeySetting(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self._env = mock.patch.dict(os.environ, {"VINEZIP_HOME": str(self.home)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        shutil.rmtree(self.home, ignore_errors=True)

    def test_a_chosen_key_file_wins_over_the_key_txt_fallback(self):
        s = settings.Settings()
        self.assertEqual(s.key_path(), Path.home() / "Downloads" / "key.txt")
        s.key_file = str(self.home / "project-x.key")
        self.assertEqual(s.key_path(), self.home / "project-x.key")

    def test_set_from_the_command_line_stores_a_full_path_and_empty_clears_it(self):
        s = settings.Settings()
        old = os.getcwd()
        os.chdir(self.home)
        try:
            self.assertIsNone(settings.set_value(s, "key_file", "project-x.key"))
        finally:
            os.chdir(old)
        self.assertTrue(os.path.isabs(s.key_file))
        self.assertTrue(s.key_file.endswith("project-x.key"))
        self.assertIsNone(settings.set_value(s, "key_file", ""))
        self.assertEqual(s.key_file, "")

    def test_key_deletion_is_off_by_default_and_only_two_values_are_allowed(self):
        s = settings.Settings()
        self.assertEqual(s.delete_key, "never")
        self.assertFalse(s.offer_key_deletion)
        self.assertIsNotNone(settings.set_value(s, "delete_key", "always"))
        self.assertIsNone(settings.set_value(s, "delete_key", "offer"))
        self.assertTrue(s.offer_key_deletion)

    def test_both_survive_a_save_and_load(self):
        s = settings.load()
        s.key_file, s.delete_key = str(self.home / "k.age-key"), "offer"
        settings.save(s)
        back = settings.load()
        self.assertEqual((back.key_file, back.delete_key), (str(self.home / "k.age-key"), "offer"))


class KeyInARun(AgeTestCase, unittest.TestCase):
    def backup(self) -> Path:
        age = self.root / "b.zip.age"
        src = make_zip(self.root / "b.zip", [("a.txt", b"a")])
        import subprocess
        subprocess.run(["age", "-r", self.recipient, "-o", str(age), str(src)], check=True)
        return age

    def test_a_key_with_any_name_is_used_from_settings_without_key(self):
        named = self.root / "project-x.key"
        self.key.rename(named)
        self.run_cli("settings", f"key_file={named}")
        code, out = self.run_cli("verify", self.backup(), "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS", out)

    def test_the_key_is_never_deleted_unless_you_keep_another_copy(self):
        age = self.backup()
        code, out = self.run_cli("verify", age, "--key", self.key, "--delete-after")
        self.assertEqual(code, 0, out)
        self.assertTrue(self.key.exists(), "default: --delete-after never includes the key")
        self.assertIn("delete it only if you keep another copy", out)
        self.assertFalse((self.root / "b.zip").exists(), "the verified plaintext is still deleted")
        self.keep_a_key_copy()
        self.run_cli("verify", age, "--key", self.key, "--delete-after")
        self.assertFalse(self.key.exists())


class KeyAskedSeparatelyInTheTerminal(unittest.TestCase):
    """Interactive clean-up: Enter deletes the verified plaintext, but the key needs its own typed yes."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.key, self.zip = self.dir / "project-x.key", self.dir / "b.zip"
        self.key.write_text("not a real key")
        self.zip.write_bytes(b"zip")
        self.items = [api.CleanupItem(self.zip, "plaintext"), api.CleanupItem(self.key, api.KEY_OPT_IN_WHY, True)]

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def answer(self, *answers):
        with mock.patch("sys.stdin.isatty", return_value=True), \
                mock.patch("builtins.input", side_effect=list(answers)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            cleanup.offer_cleanup(self.items, delete_after=False, no_delete=False, passed=True)
        return out.getvalue()

    def test_enter_twice_deletes_the_zip_and_keeps_the_key(self):
        out = self.answer("", "")
        self.assertFalse(self.zip.exists())
        self.assertTrue(self.key.exists())
        self.assertIn("Only if you keep another copy", out)

    def test_a_typed_yes_deletes_the_key(self):
        self.answer("n", "y")
        self.assertTrue(self.zip.exists())
        self.assertFalse(self.key.exists())


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class KeyRememberedInTheApp(AgeTestCase, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def test_a_key_chosen_once_is_there_next_time(self):
        from vinezip.app.main import build_app
        named = self.root / "project-x.key"
        self.key.rename(named)
        app, win = build_app(["test"])
        with mock.patch("vinezip.app.start_screen.QFileDialog.getOpenFileName", return_value=(str(named), "")):
            win.start._browse_key()
        dispose_window(win)
        self.assertEqual(settings.load().key_file, str(named))
        app, win = build_app(["test"])  # "next time": a fresh window reads it back
        self.assertEqual(win.start.state.key, named)
        self.assertTrue(win.start.state.key_found)
        dispose_window(win)


if __name__ == "__main__":
    unittest.main()
