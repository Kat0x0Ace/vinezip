"""Running + Result screens: the step/verdict logic with real engine runs (no Qt needed), and the window driving
real runs end to end (skipped when PySide6 isn't installed)."""
import importlib.util
import os
import sys
import time
import unittest
from dataclasses import replace
from unittest import mock

from helpers import AgeTestCase, dispose_window, make_tar_gz, make_zip, realistic_entries
from vinezip import api, procs
from vinezip import progress as pg
from vinezip.app import result_model as rv
from vinezip.app import run_model as rm
from vinezip.app import start_model as sm
from vinezip.progress import Progress

HAVE_QT = importlib.util.find_spec("PySide6") is not None
MANY = [(f"docs/f-{i:03d}.txt", b"x" * 500) for i in range(200)]


class Base(AgeTestCase, unittest.TestCase):
    def state(self, path, action, quick=False, restore_to=None, key=None):
        s = sm.pick(sm.with_key(sm.StartState(), key or self.key), sm.inspect(path), "full")
        s = sm.choose_action(s, action)
        s = replace(s, quick=quick)
        if restore_to:
            s = sm.choose_restore_folder(s, restore_to)
        return s

    def tracked_run(self, s):
        """Run the engine the way the window does, feeding a RunTracker."""
        tracker = rm.RunTracker(rm.plan_rows(s))
        prog = Progress(on_step=lambda n, d: tracker.step(n), on_files=tracker.files, on_data=tracker.data)
        if s.action == sm.ENCRYPT:
            res = api.encrypt(s.picked.path, s.key, progress=prog)
        elif s.action == sm.RESTORE:
            res = api.restore(s.picked.path, s.key, s.restore_to, progress=prog)
        else:
            res = api.verify(s.picked.path, s.key, quick=s.quick, progress=prog)
        tracker.finish(res)
        return tracker, res


class Steps(Base):
    def test_rows_per_kind_of_run(self):
        zp = make_zip(self.root / "b.zip", MANY)
        age = self.age_encrypt(zp)
        ids = lambda s: [r.id for r in rm.plan_rows(s)]  # noqa: E731
        self.assertEqual(ids(self.state(zp, sm.ENCRYPT)),
                         [pg.ENCRYPT, pg.DECRYPT, pg.READ, pg.EXTRACT, pg.VERIFY, pg.CLEANUP])
        self.assertEqual(ids(self.state(age, sm.VERIFY, quick=True)), [pg.QUICK, pg.CLEANUP])
        folder = self.root / "f"
        folder.mkdir()
        (folder / "a.txt").write_text("a")
        self.assertIn(pg.COMPARE, ids(self.state(folder, sm.ENCRYPT)))

    def test_every_step_ends_done_on_a_pass(self):
        zp = make_zip(self.root / "b.zip", MANY)
        (self.root / "b.zip.sha256").write_text(__import__("hashlib").sha256(zp.read_bytes()).hexdigest())
        tracker, res = self.tracked_run(self.state(zp, sm.ENCRYPT))
        self.assertEqual(res.verdict, "PASS")
        self.assertEqual({r.state for r in tracker.rows}, {rm.DONE})
        self.assertEqual(tracker.fraction, 1.0)

    def test_wrong_key_fails_the_decrypt_step_and_skips_the_rest(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        other = self.root / "other.txt"
        __import__("subprocess").run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
        tracker, res = self.tracked_run(self.state(age, sm.VERIFY, key=other))
        states = {r.id: r.state for r in tracker.rows}
        self.assertEqual(states[pg.DECRYPT], rm.FAILED)
        self.assertEqual((states[pg.EXTRACT], states[pg.CLEANUP]), (rm.SKIPPED, rm.DONE))

    def test_missing_fingerprint_marks_the_read_step_as_a_warning(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        tracker, res = self.tracked_run(self.state(age, sm.VERIFY))
        self.assertEqual(res.verdict, "PASS WITH WARNINGS")
        self.assertEqual({r.id: r.state for r in tracker.rows}[pg.READ], rm.WARNED)


class ResultViews(Base):
    def test_pass_with_renames_lists_them_and_offers_upload(self):
        zp = make_zip(self.root / "b.zip", realistic_entries())
        (self.root / "b.zip.sha256").write_text(__import__("hashlib").sha256(zp.read_bytes()).hexdigest())
        _, res = self.tracked_run(self.state(zp, sm.ENCRYPT))
        v = rv.build(res)
        self.assertEqual(v.kind, rv.WARN_KIND)
        self.assertTrue(any("renamed" in c.title and c.items for c in v.cards))
        self.assertEqual([p.name for p, _ in v.upload], ["b.zip.age", "b.zip.sha256"])
        self.assertIn("matches its checksum file", " ".join(r.text for r in v.reasons))

    def test_wrong_key_is_a_problem_card_pointing_at_the_report(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        other = self.root / "other.txt"
        __import__("subprocess").run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
        _, res = self.tracked_run(self.state(age, sm.VERIFY, key=other))
        v = rv.build(res)
        self.assertEqual((v.kind, v.cards[0].tone), (rv.FAIL_KIND, "problem"))
        self.assertIn("full report", v.cards[0].body[0])
        self.assertTrue(v.cards[0].body[0].startswith("age "))  # the program name stays lower-case
        self.assertEqual(v.upload, [])

    def test_restore_shows_where(self):
        age = self.age_encrypt(make_tar_gz(self.root / "b.tar.gz", MANY))
        out = self.root / "out"
        _, res = self.tracked_run(self.state(age, sm.RESTORE, restore_to=out))
        v = rv.build(res)
        self.assertEqual(v.restored_to, out)
        self.assertEqual(v.upload, [])

    def test_cancel_and_setup_problem(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        prog = Progress(on_step=lambda n, d: prog.cancel() if n == pg.DECRYPT else None)
        v = rv.build(api.verify(age, self.key, progress=prog))
        self.assertEqual((v.kind, v.word), (rv.CANCEL_KIND, "STOPPED"))
        v = rv.build(api.verify(self.root / "nope.age", self.key))
        self.assertEqual(v.kind, rv.FAIL_KIND)
        self.assertIn("couldn't start", v.message)


class HiddenConsoleWindows(unittest.TestCase):
    def test_flag_only_affects_windows_and_only_when_switched_on(self):
        self.assertEqual(procs.extra(), {})
        with mock.patch.object(procs, "hide_windows", True):
            kw = procs.extra(stderr="X")
            self.assertEqual(kw["stderr"], "X")
            self.assertEqual("creationflags" in kw, sys.platform == "win32")


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class WindowRuns(Base):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def setUp(self):
        super().setUp()
        from vinezip import settings
        st = settings.load()
        settings.set_value(st, "key_dir", str(self.root))
        settings.save(st)
        from vinezip.app.main import build_app
        self.app, self.win = build_app(["test"])

    def tearDown(self):
        dispose_window(self.win)
        procs.hide_windows = False  # build_app switches it on; keep the CLI tests unaffected
        super().tearDown()

    def wait_for(self, cond, seconds=30):
        deadline = time.monotonic() + seconds
        while not cond() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        return cond()

    def on_result(self):
        return self.win.stack.currentWidget() is self.win.result_screen

    def cancel_mid_run(self, press_cancel):
        """Start a verify, then cancel it while it is provably still running: the worker is held at its first file
        until press_cancel() (run on the window's thread) has gone through. Without the hold, a fast machine
        finishes all 200 files before the click arrives (CI on Linux did) - a test race, not an app bug."""
        import threading
        from vinezip.app.runner import RunThread
        gate, original = threading.Event(), RunThread._on_files

        def held(thread, done, total):
            original(thread, done, total)
            gate.wait(10)

        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        with mock.patch.object(RunThread, "_on_files", held):
            self.win._start_requested(self.state(age, sm.VERIFY))

            def press():
                press_cancel()
                gate.set()
            self.win.thread.files.connect(lambda *_: None if gate.is_set() else press())
            self.assertTrue(self.wait_for(self.on_result))
        gate.set()

    def test_verify_runs_to_a_result_and_is_logged(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        self.win._start_requested(self.state(age, sm.VERIFY))
        self.assertTrue(self.win.running)
        self.assertFalse(self.win.tabs["history"].isEnabled())  # tabs locked during a run
        self.assertTrue(self.wait_for(self.on_result))
        self.assertEqual(self.win.result_screen.view.word, "PASS")  # no .sha256: fine by default
        self.assertTrue(self.win.tabs["history"].isEnabled())
        self.assertEqual(self.win.tabs["history"].count, 1)
        self.assert_no_plaintext_left()

    def test_wrong_key_captures_age_messages_for_copy_details(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        other = self.root / "other.txt"
        __import__("subprocess").run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
        self.win._start_requested(self.state(age, sm.VERIFY, key=other))
        self.assertTrue(self.wait_for(self.on_result))
        self.assertEqual(self.win.result_screen.view.kind, rv.FAIL_KIND)
        self.assertIn("Messages from age:", self.win.result_screen.report_text)

    def test_cancel_button_stops_and_cleans_up(self):
        self.cancel_mid_run(self.win.run_screen.cancel_btn.click)
        self.assertEqual(self.win.result_screen.view.kind, rv.CANCEL_KIND)
        self.assert_no_plaintext_left()

    def test_escape_cancels_and_the_verdict_takes_focus(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self.win.show()
        self.win.activateWindow()
        self.cancel_mid_run(lambda: QTest.keyClick(self.win, Qt.Key.Key_Escape))
        self.assertEqual(self.win.result_screen.view.kind, rv.CANCEL_KIND)
        self.assert_no_plaintext_left()
        # a screen reader hears the verdict first: focus lands on it once the result is shown
        self.assertTrue(self.wait_for(lambda: self.app.focusWidget() is self.win.result_screen.verdict, 5))
        self.assertIn("CANCELLED", self.win.result_screen.verdict.accessibleName().upper())

    def test_closing_mid_run_cancels_and_waits_for_cleanup(self):
        from PySide6.QtWidgets import QMessageBox
        age = self.age_encrypt(make_zip(self.root / "b.zip", MANY))
        self.win.show()
        self.win._start_requested(self.state(age, sm.VERIFY))
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.win.close()
        self.assertTrue(self.wait_for(lambda: not self.win.isVisible()))
        self.assertIsNone(self.win.thread)
        self.assert_no_plaintext_left()

    def test_after_pass_always_deletes_the_key(self):
        self.keep_a_key_copy()
        from vinezip import settings
        st = settings.load()
        settings.set_value(st, "after_pass", "always")
        settings.save(st)
        zp = make_zip(self.root / "b.zip", MANY)
        (self.root / "b.zip.sha256").write_text(__import__("hashlib").sha256(zp.read_bytes()).hexdigest())
        self.win._start_requested(self.state(zp, sm.ENCRYPT))
        self.assertTrue(self.wait_for(self.on_result))
        self.assertEqual(self.win.result_screen.view.word, "PASS")
        self.assertFalse(self.key.exists())
        self.assertFalse(zp.exists())  # the proven-identical plaintext goes too
        self.assertTrue((self.root / "b.zip.age").exists())
        from PySide6.QtWidgets import QPushButton
        another = [b for b in self.win.result_screen.findChildren(QPushButton) if b.text() == "Encrypt another"]
        self.assertEqual(len(another), 1)  # says which job; unzips say "Unzip another"
        self.assertIsNone(another[0].property("kind"))  # quiet: leaving isn't the main thing to do


if __name__ == "__main__":
    unittest.main()
