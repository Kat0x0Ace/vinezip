"""Step 4: zip a folder into a standard .zip next to it, never overwriting, then read every file back out of the
zip and compare it with the original. Synthetic folders only."""
import importlib.util
import os
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from helpers import AgeTestCase, dispose_window
from vinezip import api, history, report, settings
from vinezip.progress import Cancelled, Progress
from vinezip.zipper import zip_folder, zip_name_for

HAVE_QT = importlib.util.find_spec("PySide6") is not None


def make_folder(root: Path, name: str = "trip photos") -> Path:
    folder = root / name
    (folder / "sub").mkdir(parents=True)
    (folder / "empty").mkdir()
    (folder / "notes.txt").write_text("hello\n" * 500)
    (folder / "sub" / "beach.jpg").write_bytes(os.urandom(20_000))
    (folder / "sub" / "fotó ñandú.txt").write_text("unicode name")
    return folder


class ZipNames(unittest.TestCase):
    def test_next_to_the_folder_and_never_a_taken_name(self):
        import shutil
        import tempfile
        root = Path(tempfile.mkdtemp()).resolve()  # the real path, as zip_name_for gives it
        self.addCleanup(shutil.rmtree, root)
        folder = root / "trip photos"
        folder.mkdir()
        self.assertEqual(zip_name_for(folder), root / "trip photos.zip")
        (root / "trip photos.zip").write_text("mine")
        self.assertEqual(zip_name_for(folder), root / "trip photos (2).zip")
        (root / "trip photos (2).zip.partial").write_text("a crashed run")
        self.assertEqual(zip_name_for(folder), root / "trip photos (3).zip")


class ZipAndVerify(AgeTestCase, unittest.TestCase):
    def test_a_folder_becomes_a_standard_zip_that_matches_byte_for_byte(self):
        folder = make_folder(self.root)
        res = api.zip_and_verify(folder)
        self.assertIsNone(res.problem)
        self.assertEqual(res.verdict, "PASS")
        self.assertEqual(res.exit_code, 0)
        dest = self.root / "trip photos.zip"
        self.assertEqual(res.outcome.kept_at, str(dest))
        self.assertEqual(res.outcome.extract.files_verified, 3)
        with zipfile.ZipFile(dest) as zf:  # any zip tool can read it: the folder itself is inside
            infos = {i.filename: i for i in zf.infolist()}
            self.assertIn("trip photos/empty/", infos)  # empty folders come back too
            self.assertEqual(zf.read("trip photos/notes.txt"), (folder / "notes.txt").read_bytes())
            self.assertEqual(infos["trip photos/sub/beach.jpg"].compress_type, zipfile.ZIP_STORED)
            self.assertEqual(infos["trip photos/notes.txt"].compress_type, zipfile.ZIP_DEFLATED)
            self.assertTrue(infos["trip photos/sub/fotó ñandú.txt"].flag_bits & 0x800)  # UTF-8 name flag
        self.assertFalse(list(self.root.glob("*.partial")))
        text = report.render(res.outcome)
        self.assertIn("ZIP + CHECK", text)
        self.assertIn("anyone who gets this zip can open it", text)
        text.encode("cp1252")

    def test_zips_are_not_logged_and_offer_no_clean_up(self):
        res = api.zip_and_verify(make_folder(self.root))
        self.assertIsNone(api.log_run(res, settings.load()))
        self.assertEqual(history.read_all(), [])
        self.assertEqual(api.cleanup_items(res), [])

    def test_never_overwrites(self):
        folder = make_folder(self.root)
        taken = self.root / "mine.zip"
        taken.write_text("keep me")
        res = api.zip_and_verify(folder, output=taken)
        self.assertEqual(res.problem.title, "That zip already exists")
        self.assertEqual(taken.read_text(), "keep me")
        (self.root / "trip photos.zip").write_text("also mine")
        res = api.zip_and_verify(folder)
        self.assertEqual(res.outcome.kept_at, str(self.root / "trip photos (2).zip"))
        self.assertEqual((self.root / "trip photos.zip").read_text(), "also mine")

    def test_an_empty_folder_is_refused(self):
        (self.root / "nothing").mkdir()
        self.assertEqual(api.zip_and_verify(self.root / "nothing").problem.title, "That folder is empty")

    def test_a_zip_that_does_not_match_fails_and_is_deleted(self):
        folder = make_folder(self.root)

        def tampered(src, dest, progress):
            packed = zip_folder(src, dest, progress)
            packed.files["trip photos/notes.txt"] = "0" * 64  # as if the file changed between zipping and reading
            return packed
        with mock.patch("vinezip.api.zip_folder", tampered):
            res = api.zip_and_verify(folder)
        self.assertEqual(res.verdict, "FAIL")
        self.assertEqual(res.exit_code, 1)
        self.assertFalse((self.root / "trip photos.zip").exists())
        self.assertIn("1 file in the zip don't match your folder", report.render(res.outcome))

    def test_a_zip_that_cannot_be_read_back_fails_and_is_deleted(self):
        folder = make_folder(self.root)
        with mock.patch("vinezip.api.open_archive", side_effect=api.ArchiveError("not a valid zip: test")):
            res = api.zip_and_verify(folder)
        self.assertEqual(res.verdict, "FAIL")
        self.assertEqual(res.outcome.fatal.title, "The new zip couldn't be read back")
        self.assertNotIn("scp", report.render(res.outcome))
        self.assertFalse((self.root / "trip photos.zip").exists())

    def test_cancel_while_zipping_leaves_nothing_behind(self):
        folder = make_folder(self.root)
        progress = Progress(on_files=lambda done, total: progress.cancel())
        res = api.zip_and_verify(folder, progress=progress)
        self.assertTrue(res.cancelled)
        self.assertEqual(res.stopped.title, "Cancelled")
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith("trip")], ["trip photos"])

    def test_cancel_while_checking_deletes_the_unproven_zip(self):
        folder = make_folder(self.root)
        progress = Progress()
        with mock.patch("vinezip.api.check_in_place", side_effect=Cancelled()):
            res = api.zip_and_verify(folder, progress=progress)
        self.assertTrue(res.cancelled)
        self.assertFalse((self.root / "trip photos.zip").exists())

    def test_links_are_skipped_and_listed(self):
        folder = make_folder(self.root)
        try:
            os.symlink(self.root / "elsewhere.txt", folder / "link.txt")
        except (OSError, NotImplementedError):
            self.skipTest("can't make links here (Windows needs Developer Mode)")
        res = api.zip_and_verify(folder)
        self.assertEqual(res.verdict, "PASS WITH WARNINGS")
        self.assertEqual(res.outcome.skipped_sources, [("link.txt", "link (not followed)")])
        self.assertIn("1 item is NOT in this zip", report.render(res.outcome))

    def test_cli_zip(self):
        folder = make_folder(self.root)
        code, text = self.run_cli("zip", str(folder))
        self.assertEqual(code, 0)
        self.assertIn("ZIP + CHECK - trip photos.zip   PASS", text)
        self.assertTrue((self.root / "trip photos.zip").is_file())


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class ZipInTheApp(AgeTestCase, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def setUp(self):
        super().setUp()
        from vinezip.app.main import build_app
        from vinezip.app import start_model as sm
        self.sm = sm
        self.app, self.win = build_app(["test"])
        self.win.set_mode("files")

    def tearDown(self):
        dispose_window(self.win)
        super().tearDown()

    def spin(self, seconds=0.1):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def test_a_folder_picked_in_zip_mode_is_ready_to_zip(self):
        sm = self.sm
        folder = make_folder(self.root)
        start = self.win.start
        start.pick_path(folder)
        s = start.state
        self.assertEqual((s.action, s.zip_to), (sm.ZIP, self.root / "trip photos.zip"))
        self.assertEqual(sm.go_button(s), ("Zip + check", True))
        self.assertEqual(sm.sections(s), [("file", "What to zip", False), ("where", "Save the zip as", False)])
        self.assertEqual(sm.summary(s), "Makes trip photos.zip, then checks every file.")
        self.assertIn("byte for byte", sm.plan(s)[1])
        self.assertFalse(start.not_encrypted.isHidden())
        start.encrypt_instead.link.click()  # the folder comes along to Backups, ready to encrypt
        self.assertEqual((start.state.mode, start.state.action, start.state.picked.path),
                         (sm.BACKUPS, sm.ENCRYPT, folder))
        self.win.set_mode(sm.FILES)  # the folder moved to Backups: Zip & Unzip is empty until it's picked again
        self.assertIsNone(start.state.picked)
        start.pick_path(folder)
        s = start.state
        self.assertFalse(start.key_section.isVisible())
        (self.root / "taken.zip").write_text("mine")
        s = sm.choose_zip_target(s, self.root / "taken")  # ".zip" is added, and a taken name is refused
        self.assertIsNone(s.zip_to)
        self.assertIn("taken.zip already exists", s.zip_problem)
        self.assertEqual(sm.go_button(s), ("Choose where to save", False))

    def test_the_result_says_zip_another_and_where_the_zip_is(self):
        folder = make_folder(self.root)
        self.win.start.pick_path(folder)
        self.win._start_requested(self.win.start.state)
        deadline = time.monotonic() + 30
        while self.win.stack.currentWidget() is not self.win.result_screen and time.monotonic() < deadline:
            self.spin(0.05)
        screen = self.win.result_screen
        self.assertIs(self.win.stack.currentWidget(), screen)
        self.assertEqual(screen.view.word, "PASS")
        self.assertEqual(screen.view.zipped, self.root / "trip photos.zip")
        self.assertIn("come back out identical to your folder", screen.view.reasons[0].text)
        from PySide6.QtWidgets import QPushButton
        texts = [b.text() for b in screen.findChildren(QPushButton) if not b.isHidden()]
        self.assertIn("Zip another", texts)
        self.assertIn("Show in folder", texts)
        self.assertNotIn("Start another backup", texts)
        self.assertNotIn("Saved to History", texts)
        self.assertEqual(self.win.tabs["history"].count, 0)  # not a backup run: not logged


if __name__ == "__main__":
    unittest.main()
