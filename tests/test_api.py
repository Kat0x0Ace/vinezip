"""The engine interface the desktop app uses: progress reporting and Cancel, at every stage of every run."""
import threading
import unittest
from pathlib import Path

from helpers import AgeTestCase, make_tar_gz, make_zip
from vinezip import api, history, progress
from vinezip.progress import Progress
from vinezip.settings import Settings

MANY = [(f"docs/file-{i:04d}.txt", f"content {i}\n".encode() * 50) for i in range(300)]


class Recorder:
    """A Progress whose callbacks remember everything, and can press Cancel at a chosen moment."""

    def __init__(self, cancel_on_step=None, cancel_after_files=None):
        self.steps, self.files = [], []
        self._cancel_on_step, self._cancel_after_files = cancel_on_step, cancel_after_files
        self.progress = Progress(on_step=self._step, on_files=self._files)

    def _step(self, name, detail):
        self.steps.append(name)
        if name == self._cancel_on_step:
            self.progress.cancel()

    def _files(self, done, total):
        self.files.append((done, total))
        if self._cancel_after_files is not None and done >= self._cancel_after_files:
            self.progress.cancel()


class ProgressReporting(AgeTestCase, unittest.TestCase):
    def test_full_verify_reports_steps_in_order_and_counts_files(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        rec = Recorder()
        res = api.verify(age, self.key, progress=rec.progress)
        self.assertTrue(res.passed, res.outcome.fatal)
        self.assertEqual(rec.steps, [progress.DECRYPT, progress.READ, progress.EXTRACT, progress.VERIFY,
                                     progress.CLEANUP])
        self.assertIn((300, 300), rec.files)
        self.assert_no_plaintext_left()

    def test_quick_verify_reports_quick_step(self):
        age = self.age_encrypt(make_tar_gz(self.root / "b.tar.gz", MANY))
        rec = Recorder()
        res = api.verify(age, self.key, quick=True, progress=rec.progress)
        self.assertTrue(res.passed)
        self.assertEqual(rec.steps, [progress.QUICK, progress.CLEANUP])
        self.assertEqual(rec.files[-1], (300, None))  # a stream: total unknown

    def test_folder_encrypt_reports_packing_against_a_known_total(self):
        folder = self.root / "stuff"
        for name, data in MANY[:20]:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)
        rec = Recorder()
        res = api.encrypt(folder, self.key, output=self.root / "stuff.tar.gz.age", progress=rec.progress)
        self.assertTrue(res.passed, res.outcome and res.outcome.fatal)
        self.assertEqual(rec.steps[0], progress.ENCRYPT)
        self.assertIn((20, 20), rec.files)

    def test_setup_problem_comes_back_without_running(self):
        rec = Recorder()
        res = api.verify(self.root / "missing.age", self.key, progress=rec.progress)
        self.assertEqual(res.exit_code, api.EXIT_SETUP)
        self.assertIsNone(res.outcome)
        self.assertEqual(rec.steps, [])


class Cancelling(AgeTestCase, unittest.TestCase):
    def assert_cancelled(self, res):
        self.assertTrue(res.cancelled)
        self.assertEqual(res.exit_code, api.EXIT_FAIL)
        self.assertFalse(res.passed)
        self.assert_no_plaintext_left()
        self.assertIsNone(api.log_run(res, Settings()))
        self.assertEqual(history.read_all(), [])  # a cancelled run says nothing about the backup

    def test_cancel_while_decrypting_kills_age(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        res = api.verify(age, self.key, progress=Recorder(cancel_on_step=progress.DECRYPT).progress)
        self.assert_cancelled(res)
        self.assertEqual(res.outcome.fatal.title, "Cancelled")

    def test_cancel_while_extracting(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        res = api.verify(age, self.key, progress=Recorder(cancel_after_files=5).progress)
        self.assert_cancelled(res)

    def test_cancel_during_quick_stream_is_not_reported_as_damage(self):
        age = self.age_encrypt(make_tar_gz(self.root / "b.tar.gz", MANY))
        res = api.verify(age, self.key, quick=True, progress=Recorder(cancel_after_files=5).progress)
        self.assert_cancelled(res)
        self.assertEqual(res.outcome.fatal.title, "Cancelled")

    def test_cancel_never_offers_the_plaintext_for_deletion(self):
        src = make_zip(self.root / "b.zip", MANY)
        age = self.age_encrypt(src)
        res = api.verify(age, self.key, progress=Recorder(cancel_after_files=5).progress)
        # only the key - and unless you keep another copy, only as something you have to pick yourself
        self.assertEqual([(i.path, i.opt_in) for i in api.cleanup_items(res)], [(self.key, True)])
        self.assertEqual([(i.path, i.opt_in) for i in api.cleanup_items(res, offer_key=True)], [(self.key, False)])
        self.assertTrue(src.exists())

    def test_cancel_while_encrypting_a_file_leaves_no_age_file(self):
        src = make_zip(self.root / "b.zip", MANY)
        res = api.encrypt(src, self.key, progress=Recorder(cancel_on_step=progress.ENCRYPT).progress)
        self.assert_cancelled(res)
        self.assertTrue(res.stopped_by_cancel)
        self.assertEqual(sorted(p.name for p in self.root.glob("b.zip*")), ["b.zip"])  # no .age, no .partial

    def test_cancel_while_packing_a_folder_leaves_no_age_file(self):
        folder = self.root / "stuff"
        for name, data in MANY:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)
        dest = self.root / "stuff.tar.gz.age"
        res = api.encrypt(folder, self.key, output=dest, progress=Recorder(cancel_after_files=10).progress)
        self.assert_cancelled(res)
        self.assertEqual(list(self.root.glob("stuff.tar.gz.age*")), [])

    def test_cancel_from_another_thread(self):
        """What the app does: the run is on a worker thread, Cancel is pressed on the window's thread."""
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        started, release = threading.Event(), threading.Event()

        def on_files(done, total):
            if done == 1:
                started.set()
                release.wait(5)  # hold the worker here until Cancel has been pressed

        prog = Progress(on_files=on_files)
        box = {}
        worker = threading.Thread(target=lambda: box.update(res=api.verify(age, self.key, progress=prog)))
        worker.start()
        self.assertTrue(started.wait(10))
        prog.cancel()
        release.set()
        worker.join(30)
        self.assertFalse(worker.is_alive())
        self.assert_cancelled(box["res"])

    def test_restore_cancel_says_folder_may_be_partial(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        to = self.root / "out"
        res = api.restore(age, self.key, to, progress=Recorder(cancel_after_files=5).progress)
        self.assertTrue(res.cancelled)
        self.assertTrue(any("partial restore" in n for n in res.outcome.notes))


class AfterARun(AgeTestCase, unittest.TestCase):
    def test_delete_items_reports_each_result(self):
        a, b = self.root / "a.txt", self.root / "gone.txt"
        a.write_text("x")
        results = api.delete_items([api.CleanupItem(a, ""), api.CleanupItem(b, "")])
        self.assertEqual([err for _, err in results], [None, None])
        self.assertFalse(a.exists())

    def test_check_download_matches_a_verified_backup(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", [("a.txt", b"a")]))
        res = api.verify(age, self.key)
        self.assertIsNone(api.log_run(res, Settings()))
        found = api.check_download(age)
        self.assertTrue(found.good)
        self.assertEqual(found.last["backup"], "b.zip.age")

    def test_check_download_of_missing_file_is_a_problem(self):
        self.assertIsInstance(api.check_download(Path(self.root / "nope.age")), api.m.Problem)


if __name__ == "__main__":
    unittest.main()
