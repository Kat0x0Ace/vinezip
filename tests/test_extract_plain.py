"""Extract + check: an unencrypted .zip / .tar.gz is unpacked into a folder (no key, nothing decrypted) and every
file is re-read and verified; an .age file goes through the same path as restore. Command line and app."""
import hashlib
import importlib.util
import os
import time
import unittest
from pathlib import Path

from helpers import AgeTestCase, dispose_window, make_tar_gz, make_zip
from vinezip import api, history, procs, settings
from vinezip.report import render, warnings

HAVE_QT = importlib.util.find_spec("PySide6") is not None
ENTRIES = [("docs/readme.md", b"# hi\n" * 50), ("photos/café ☕.txt", b"x"), ("Dup/a.txt", b"1"), ("dup/b.txt", b"2")]


class ExtractPlain(AgeTestCase, unittest.TestCase):
    def files_in(self, folder: Path) -> dict[str, bytes]:
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    def test_zip_and_tar_gz_extract_with_every_file_verified(self):
        for name, make in (("b.zip", make_zip), ("b.tar.gz", make_tar_gz)):
            with self.subTest(name):
                src = make(self.root / name, ENTRIES)
                before = src.read_bytes()
                out = self.root / f"out-{name}"
                res = api.extract(src, out, self.root / "no-such-key.txt")
                self.assertIsNone(res.problem)
                self.assertTrue(res.passed, render(res.outcome))
                self.assertEqual(res.action, "extract")
                self.assertEqual(res.outcome.extract.files_verified, 4)
                got = self.files_in(out)
                self.assertEqual(got["docs/readme.md"], b"# hi\n" * 50)
                self.assertEqual(got["photos/café ☕.txt"], b"x")
                self.assertEqual(len(got), 4, "case collision kept both files")  # Dup/ and dup/ never merged
                self.assertEqual(src.read_bytes(), before, "the archive itself is never changed")
                self.assert_no_plaintext_left()

    def test_no_fingerprint_is_fine_and_nothing_is_logged_or_offered_for_deletion(self):
        src = make_zip(self.root / "b.zip", [("a.txt", b"a")])
        res = api.extract(src, self.root / "out", self.key)
        self.assertEqual(res.verdict, "PASS")
        self.assertEqual(warnings(res.outcome), [])
        self.assertIsNone(api.log_run(res, settings.load()))
        self.assertEqual(history.read_all(), [])
        self.assertEqual(api.cleanup_items(res), [])  # the key wasn't used: never offered for deletion
        self.assertTrue(self.key.exists())
        text = render(res.outcome)
        self.assertNotIn("age used", text)
        self.assertNotIn("decrypt", text)
        self.assertIn("not encrypted", text)

    def test_a_server_fingerprint_is_compared_when_present(self):
        src = make_zip(self.root / "b.zip", [("a.txt", b"a")])
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        (self.root / "b.zip.sha256").write_text(f"{digest}  b.zip\n")
        self.assertEqual(api.extract(src, self.root / "ok", self.key).outcome.reference_status, "found")
        (self.root / "b.zip.sha256").write_text(f"{'0' * 64}  b.zip\n")
        self.assertFalse(api.extract(src, self.root / "bad", self.key).passed)

    def test_unsafe_entries_fail_and_are_never_written(self):
        src = make_zip(self.root / "evil.zip", [("../escaped.txt", b"x"), ("ok.txt", b"ok")])
        res = api.extract(src, self.root / "out", self.key)
        self.assertFalse(res.passed)
        self.assertFalse((self.root / "escaped.txt").exists())

    def test_refuses_a_folder_that_isnt_empty_and_files_it_cant_read(self):
        src = make_zip(self.root / "b.zip", [("a.txt", b"a")])
        busy = self.root / "busy"
        busy.mkdir()
        (busy / "keep.txt").write_text("mine")
        self.assertIsNotNone(api.extract(src, busy, self.key).problem)
        self.assertEqual((busy / "keep.txt").read_text(), "mine")
        pdf = self.root / "photo.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        self.assertEqual(api.extract(pdf, self.root / "x", self.key).problem.title, "vinezip can't extract this")
        self.assertEqual(api.extract(self.root / "gone.zip", self.root / "y", self.key).problem.title,
                         "Nothing to extract there")

    def test_an_age_file_is_decrypted_first_exactly_like_restore(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", ENTRIES))
        res = api.extract(age, self.root / "out", self.key)
        self.assertEqual(res.action, "restore")
        self.assertTrue(res.passed, render(res.outcome))
        self.assertEqual(self.files_in(self.root / "out")["docs/readme.md"], b"# hi\n" * 50)
        self.assert_no_plaintext_left()

    def test_command_line_extract_and_its_older_name_restore(self):
        src = make_zip(self.root / "b.zip", [("a.txt", b"a")])
        code, out = self.run_cli("extract", src, "--to", self.root / "one", "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("EXTRACT + CHECK", out)
        self.assertEqual((self.root / "one" / "a.txt").read_bytes(), b"a")
        code, out = self.run_cli("restore", src, "--to", self.root / "two", "--no-delete")
        self.assertEqual(code, 0, out)
        age = self.age_encrypt(src)
        code, out = self.run_cli("extract", age, "--to", self.root / "three", "--key", self.key, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.root / "three" / "a.txt").read_bytes(), b"a")


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class ExtractInTheApp(AgeTestCase, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def setUp(self):
        super().setUp()
        st = settings.load()
        settings.set_value(st, "key_dir", str(self.root / "nokeyhere"))  # no key at all: extract mustn't need one
        settings.save(st)
        from vinezip.app.main import build_app
        self.app, self.win = build_app(["test"])

    def tearDown(self):
        dispose_window(self.win)
        procs.hide_windows = False
        super().tearDown()

    def spin(self, seconds=0.2):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def test_extract_a_plain_archive_from_the_start_screen_without_a_key(self):
        from vinezip.app import start_model as sm
        src = make_tar_gz(self.root / "b.tar.gz", ENTRIES)
        self.win.show()
        self.spin()
        self.win.start.pick_path(src)  # Backups offers to encrypt it; unzipping is one click away
        self.assertEqual(self.win.start.state.action, sm.ENCRYPT)
        self.win.start.to_files_from_zip.link.click()
        self.spin()
        self.assertEqual(self.win.start.state.mode, sm.FILES)
        self.assertEqual(self.win.start.state.action, sm.RESTORE)
        self.assertTrue(self.win.start.go.isEnabled(), self.win.start.go.text())
        self.assertEqual(self.win.start.go.text(), "Unzip + check")
        self.win._start_requested(self.win.start.state)
        deadline = time.monotonic() + 30
        while self.win.stack.currentWidget() is not self.win.result_screen and time.monotonic() < deadline:
            self.spin(0.05)
        self.spin(0.3)
        v = self.win.result_screen.view
        self.assertEqual(v.word, "PASS WITH WARNINGS")  # Dup/ vs dup/ renamed: reported, nothing lost
        self.assertEqual(v.restored_to, self.root / "b")
        self.assertEqual(len([p for p in (self.root / "b").rglob("*") if p.is_file()]), 4)
        self.assertEqual(v.upload, [])
        from PySide6.QtWidgets import QPushButton
        footer = [b.text() for b in self.win.result_screen.findChildren(QPushButton) if b.isVisible()]
        self.assertNotIn("Saved to History", footer)  # plain extracts aren't logged, so it mustn't claim so
        self.assertEqual(history.read_all(), [])


if __name__ == "__main__":
    unittest.main()
