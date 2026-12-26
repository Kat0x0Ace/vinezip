"""Start screen rules (pure Python, runs everywhere) and a headless smoke test of the real window
(skipped when PySide6 isn't installed - the command line never needs it)."""
import importlib.util
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from helpers import dispose_window
from vinezip.app import start_model as sm

HAVE_QT = importlib.util.find_spec("PySide6") is not None


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.zip = self.root / "backup.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("a.txt", "a")
        self.age = self.root / "backup.tar.gz.age"
        self.age.write_bytes(b"age-encryption.org/v1\n-> X25519 stub\n")
        self.pdf = self.root / "photo.pdf"
        self.pdf.write_bytes(b"%PDF-1.4")
        self.folder = self.root / "notes"
        (self.folder / "sub").mkdir(parents=True)
        (self.folder / "sub" / "n.md").write_text("hello")
        self.key = self.root / "key.txt"
        self.key.write_text("not a real key - only its existence is checked")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)


class Inspect(Fixture):
    def test_kinds_are_judged_by_content(self):
        self.assertEqual(sm.inspect(self.zip).kind, "plain")
        self.assertEqual((sm.inspect(self.age).kind, sm.inspect(self.age).fmt), ("age", "tar.gz"))
        self.assertEqual(sm.inspect(self.pdf).kind, "unknown")
        renamed = self.root / "sneaky.zip"
        renamed.write_bytes(b"%PDF-1.4")
        self.assertEqual(sm.inspect(renamed).kind, "unknown")  # a name alone doesn't make a backup
        self.assertEqual(sm.inspect(self.folder).kind, "folder")

    def test_sidecar_and_existing_output_are_noticed(self):
        self.assertEqual(sm.inspect(self.zip).sidecar, "none")
        (self.root / "backup.zip.sha256").write_text("a" * 64 + "  backup.zip\n")
        self.assertEqual(sm.inspect(self.zip).sidecar, "found")
        self.assertFalse(sm.inspect(self.zip).output_exists)
        (self.root / "backup.zip.age").write_bytes(b"x")
        self.assertTrue(sm.inspect(self.zip).output_exists)

    def test_folder_scan_counts_files(self):
        p = sm.scan_folder(sm.inspect(self.folder))
        self.assertEqual((p.files, p.size), (1, 5))


class Rules(Fixture):
    def state(self, path, check="full"):
        return sm.pick(sm.with_key(sm.StartState(), self.key), sm.inspect(path), check)

    def test_nothing_is_auto_selected_but_a_suggestion_is_made(self):
        s = self.state(self.zip)
        self.assertIsNone(s.action)
        self.assertEqual(sm.suggested(s.picked), sm.ENCRYPT)
        self.assertEqual(sm.go_button(s), ("Choose what to do", False))

    def test_actions_allowed_per_kind(self):
        zp, ag, fo = sm.inspect(self.zip), sm.inspect(self.age), sm.inspect(self.folder)
        self.assertEqual([sm.allowed(a, zp)[0] for a in sm.ACTIONS], [True, False, True])  # plain: extract ok
        self.assertIn("Encrypt + check already checks", sm.allowed(sm.VERIFY, zp)[1])
        self.assertEqual([sm.allowed(a, ag)[0] for a in sm.ACTIONS], [False, True, True])
        self.assertEqual(sm.allowed(sm.VERIFY, fo), (False, "Folders get encrypted first"))
        self.assertEqual(sm.choose_action(self.state(self.age), sm.ENCRYPT).action, None)  # refused

    def test_ready_paths(self):
        s = sm.choose_action(self.state(self.zip), sm.ENCRYPT)
        self.assertEqual(sm.go_button(s), ("Encrypt + check", True))
        s = sm.choose_action(self.state(self.folder), sm.ENCRYPT)
        self.assertEqual(sm.go_button(s), ("Encrypt folder + check", True))
        s = sm.choose_action(self.state(self.age, check="quick"), sm.VERIFY)
        self.assertEqual(sm.go_button(s), ("Quick check", True))

    def test_ask_each_time_requires_choosing_thoroughness(self):
        s = sm.choose_action(self.state(self.age, check="ask"), sm.VERIFY)
        self.assertEqual(sm.go_button(s), ("Choose how thorough", False))
        self.assertEqual(sm.go_button(sm.replace(s, quick=False)), ("Check", True))

    def test_extract_suggests_a_new_folder_and_needs_it_empty(self):
        s = sm.choose_action(self.state(self.age), sm.RESTORE)
        self.assertEqual(s.restore_to, self.root / "backup")  # backup.tar.gz.age -> backup, next to it
        self.assertEqual(sm.go_button(s), ("Extract + check", True))
        (self.root / "backup").mkdir()
        (self.root / "backup" / "x").write_text("taken")
        self.assertEqual(sm.choose_action(self.state(self.age), sm.RESTORE).restore_to, self.root / "backup (2)")
        busy = sm.choose_restore_folder(s, self.folder)
        self.assertIsNone(busy.restore_to)
        self.assertIn("isn't empty", busy.restore_problem)
        empty = self.root / "out"
        empty.mkdir()
        self.assertEqual(sm.go_button(sm.choose_restore_folder(s, empty)), ("Extract + check", True))

    def test_extracting_a_plain_archive_needs_no_key(self):
        s = sm.with_key(sm.choose_action(self.state(self.zip), sm.RESTORE), self.root / "nope.txt")
        self.assertFalse(sm.needs_key(s))
        self.assertEqual(sm.go_button(s), ("Extract + check", True))  # no key.txt, still ready
        self.assertEqual([n for n, _ in sm.stepper(s)], ["Backup", "What to do", "Folder", "Ready"])
        lead, body = sm.card_text(sm.RESTORE, s.picked)
        self.assertEqual(lead, "For this zip:")
        self.assertIn("no key needed", body)
        self.assertIn("checked against the archive", body)
        age_lead, age_body = sm.card_text(sm.RESTORE, sm.inspect(self.age))
        self.assertEqual(age_lead, "For this .age file:")
        self.assertIn("decrypt it with your key", age_body)
        # an .age file still needs the key
        s2 = sm.with_key(sm.choose_action(self.state(self.age), sm.RESTORE), self.root / "nope.txt")
        self.assertEqual(sm.go_button(s2), ("Add your key file to continue", False))

    def test_missing_key_blocks_start(self):
        s = sm.with_key(sm.choose_action(self.state(self.zip), sm.ENCRYPT), self.root / "nope.txt")
        self.assertEqual(sm.go_button(s), ("Add your key file to continue", False))
        self.assertEqual([st for _, st in sm.stepper(s)], ["done", "done", "cur", "todo"])

    def test_existing_encrypted_copy_blocks_encrypt(self):
        (self.root / "backup.zip.age").write_bytes(b"x")
        s = sm.choose_action(self.state(self.zip), sm.ENCRYPT)
        self.assertEqual(sm.file_problem(s.picked, s.action).title, "An encrypted copy already exists.")
        self.assertEqual(sm.go_button(s), ("Already encrypted", False))

    def test_unknown_file_has_a_problem_and_no_actions(self):
        s = self.state(self.pdf)
        self.assertIsNotNone(sm.file_problem(s.picked, None))
        self.assertFalse(any(sm.allowed(a, s.picked)[0] for a in sm.ACTIONS))
        self.assertEqual(sm.stepper(s)[0], ("Backup", "cur"))

    def test_all_pills_done_reads_ready(self):
        s = sm.choose_action(self.state(self.zip), sm.ENCRYPT)
        self.assertEqual(sm.stepper(s)[-1], ("Ready", "ready"))


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class WindowSmoke(Fixture):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def test_window_builds_and_walks_the_start_screen(self):
        with mock.patch.dict(os.environ, {"VINEZIP_HOME": str(self.root / "home")}):
            from vinezip import settings
            st = settings.load()
            settings.set_value(st, "key_dir", str(self.root))
            settings.save(st)
            from vinezip.app.main import build_app
            app, win = build_app(["test"])
            start = win.start
            self.assertEqual(start.go.text(), "Choose a backup")
            start.pick_path(self.zip)
            self.assertEqual(win.windowTitle(), "vinezip · backup.zip")
            start.action_cards[sm.ENCRYPT].click()
            self.assertTrue(start.go.isEnabled())
            self.assertEqual(start.go.text(), "Encrypt + check")
            start.clear()
            self.assertFalse(start.go.isEnabled())
            win.show_tab("history")
            dispose_window(win)

    def test_key_is_noticed_as_soon_as_it_appears(self):
        """Downloading key.txt while the window is in the background must update it without a click."""
        import time
        keys = self.root / "keys"
        keys.mkdir()
        with mock.patch.dict(os.environ, {"VINEZIP_HOME": str(self.root / "home")}):
            from vinezip import settings
            st = settings.load()
            settings.set_value(st, "key_dir", str(keys))
            settings.save(st)
            from vinezip.app.main import build_app
            app, win = build_app(["test"])

            def wait_for(found):
                deadline = time.monotonic() + 5
                while win.start.state.key_found != found and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.02)
                return win.start.state.key_found

            self.assertFalse(win.start.state.key_found)
            partial = keys / "key.txt.crdownload"  # how a browser downloads: a temp name, then a rename
            partial.write_text("stub")
            partial.rename(keys / "key.txt")
            self.assertTrue(wait_for(True))
            (keys / "key.txt").unlink()
            self.assertFalse(wait_for(False))
            dispose_window(win)


if __name__ == "__main__":
    unittest.main()
