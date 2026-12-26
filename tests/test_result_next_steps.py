"""Result after Encrypt + verify: the verdict says why it passed, the new .age is shown with where it is, and a
numbered "What to do now" list follows. With no server fingerprint, the fix (a copyable command) sits under the
reason, and the Start screen says so before the run. Model + command tests always run; app tests need PySide6."""
import hashlib
import importlib.util
import os
import time
import unittest
from pathlib import Path, PurePosixPath, PureWindowsPath

from helpers import AgeTestCase, dispose_window, make_zip
from vinezip import api, procs, settings

HAVE_QT = importlib.util.find_spec("PySide6") is not None
ENTRIES = [("docs/readme.md", b"# hi\n" * 50), ("a.txt", b"a")]


class FingerprintCommand(unittest.TestCase):
    def test_sidecar_name_matches_what_vinezip_looks_for(self):
        from vinezip.app.fingerprint import sidecar_for
        self.assertEqual(sidecar_for(Path("d/backup.zip")).name, "backup.zip.sha256")
        self.assertEqual(sidecar_for(Path("d/backup.zip.age")).name, "backup.zip.sha256")
        self.assertEqual(sidecar_for(Path("d/b.tar.gz")).name, "b.tar.gz.sha256")

    def test_command_uses_real_names_and_single_quotes(self):
        from vinezip.app.fingerprint import command
        # Windows and Mac/Linux paths checked explicitly, so this passes the same on every OS
        for path in (PureWindowsPath(r"C:\Users\you\Downloads\backup-2026-12-08.zip.sha256"),
                     PurePosixPath("/Users/you/Downloads/backup-2026-12-08.zip.sha256")):
            with self.subTest(str(path)):
                self.assertEqual(command(path), "ssh you@your-server 'cd <backup folder> && sha256sum "
                                                f"backup-2026-12-08.zip' > '{path}'")

    def test_names_a_shell_could_act_on_never_reach_the_command(self):
        from vinezip.app.fingerprint import command
        for evil in ("a$(touch x).zip", "a`id`.zip", "a';rm -rf ~;'.zip", 'a".zip', "a b.zip"):
            with self.subTest(evil):
                cmd = command(Path("/tmp") / (evil + ".sha256"))
                self.assertIn("sha256sum <zip name>'", cmd)
                for bad in ("$(", "`", ";rm", '"'):
                    self.assertNotIn(bad, cmd)
        cmd = command(Path("/it's here/b.zip.sha256"))  # a quote in the folder: only the file name is used
        self.assertTrue(cmd.endswith("> 'b.zip.sha256'"), cmd)


class ResultModel(AgeTestCase, unittest.TestCase):
    def test_one_file_reads_was_even_with_its_size(self):
        from vinezip.app import result_model as rv
        src = make_zip(self.root / "one.zip", [("a.txt", b"a" * 2000)])
        v = rv.build(api.extract(src, self.root / "out", self.key))
        self.assertRegex(v.reasons[0].text, r"^The 1 file \(.+\) was extracted")

    def test_encrypt_with_fingerprint_says_why_and_shows_the_saved_file(self):
        from vinezip.app import result_model as rv
        src = make_zip(self.root / "b.zip", ENTRIES)
        (self.root / "b.zip.sha256").write_text(hashlib.sha256(src.read_bytes()).hexdigest() + "  b.zip\n")
        res = api.encrypt(src, self.key)
        v = rv.build(res)
        self.assertEqual(v.kind, rv.PASS_KIND)
        self.assertEqual(v.saved, self.root / "b.zip.age")
        texts = [r.text for r in v.reasons]
        self.assertTrue(texts[0].startswith("All 2 files ("), texts)
        self.assertIn("match, byte for byte", texts[0])
        self.assertIn("server's fingerprint", texts[1])
        self.assertTrue(all(r.tone == "pass" for r in v.reasons))
        self.assertIsNone(v.fix_sidecar)
        self.assertEqual([p.name for p, _ in v.upload], ["b.zip.age", "b.zip.sha256"])

    def test_no_fingerprint_is_one_reason_with_the_fix_and_no_duplicate_card(self):
        from vinezip.app import result_model as rv
        res = api.encrypt(make_zip(self.root / "b.zip", ENTRIES), self.key)
        v = rv.build(res)
        self.assertEqual(v.kind, rv.WARN_KIND)
        self.assertEqual([r.tone for r in v.reasons], ["pass", "warn"])
        self.assertIn("No server fingerprint", v.reasons[1].text)
        self.assertEqual((v.fix_sidecar, v.fix_age), (self.root / "b.zip.sha256", self.root / "b.zip.age"))
        self.assertFalse(any("fingerprint" in c.title.lower() for c in v.cards), [c.title for c in v.cards])

    def test_adding_the_fingerprint_then_verifying_the_age_checks_the_download(self):
        src = make_zip(self.root / "b.zip", ENTRIES)
        age = api.encrypt(src, self.key).age_file
        (self.root / "b.zip.sha256").write_text(hashlib.sha256(src.read_bytes()).hexdigest() + "  b.zip\n")
        self.assertEqual(api.verify(age, self.key).outcome.reference_status, "found")
        self.assertTrue(api.verify(age, self.key).passed)


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class InTheApp(AgeTestCase, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def setUp(self):
        super().setUp()
        st = settings.load()
        settings.set_value(st, "key_dir", str(self.root))
        settings.save(st)
        from vinezip.app.main import build_app
        self.app, self.win = build_app(["test"])
        self.win.show()

    def tearDown(self):
        dispose_window(self.win)
        procs.hide_windows = False
        super().tearDown()

    def spin(self, seconds=0.2):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def encrypt_to_result(self, src):
        from vinezip.app import start_model as sm
        self.win.start.pick_path(src)
        self.win.start.choose(sm.ENCRYPT)
        self.win._start_requested(self.win.start.state)
        deadline = time.monotonic() + 30
        while self.win.stack.currentWidget() is not self.win.result_screen and time.monotonic() < deadline:
            self.spin(0.05)
        self.spin(0.3)
        return self.win.result_screen

    def test_start_page_explains_a_missing_fingerprint_and_notices_it_arriving(self):
        from vinezip.app import start_model as sm
        src = make_zip(self.root / "b.zip", ENTRIES)
        start = self.win.start
        start.pick_path(src)
        self.spin()
        self.assertTrue(start.fingerprint_hint.isVisible())
        self.assertIn("sha256sum b.zip", start.fingerprint_hint.command)
        start.choose(sm.RESTORE)  # extracting a plain zip: a fingerprint is optional, so no box
        self.assertIsNone(start.fingerprint_hint)
        start.choose(sm.ENCRYPT)
        self.spin()
        self.assertTrue(start.fingerprint_hint.isVisible())
        (self.root / "b.zip.sha256").write_text(hashlib.sha256(src.read_bytes()).hexdigest() + "  b.zip\n")
        deadline = time.monotonic() + 5  # the folder watcher picks it up on its own
        while start.state.picked.sidecar != "found" and time.monotonic() < deadline:
            self.spin(0.05)
        self.assertEqual(start.state.picked.sidecar, "found")
        self.assertIsNone(start.fingerprint_hint)

    def test_continue_without_it_folds_the_box_away_for_that_file(self):
        start = self.win.start
        start.pick_path(make_zip(self.root / "b.zip", ENTRIES))
        start.fingerprint_hint.dismiss_button.click()
        start.render()
        self.assertIsNone(start.fingerprint_hint)

    def test_result_shows_the_saved_file_and_steps_that_tick_off(self):
        self.keep_a_key_copy()
        from PySide6.QtWidgets import QLabel, QPushButton
        src = make_zip(self.root / "b.zip", ENTRIES)
        (self.root / "b.zip.sha256").write_text(hashlib.sha256(src.read_bytes()).hexdigest() + "  b.zip\n")
        rs = self.encrypt_to_result(src)
        self.assertEqual(rs.view.word, "PASS")
        texts = [lb.text() for lb in rs.findChildren(QLabel)]
        self.assertIn("YOUR ENCRYPTED BACKUP", texts)
        titles = [lb.text() for lb in rs.findChildren(QLabel) if lb.objectName() == "StepTitle"]
        self.assertEqual(titles, ["Delete the key and the unencrypted backup",
                                  "Upload the .age and its fingerprint to your cloud storage", "Then you're done"])
        self.assertEqual([n.property("state") for n in rs.steps], ["now", "todo", "todo"])
        cards = [lb.text() for lb in rs.findChildren(QLabel) if lb.objectName() == "CardTitle"]
        self.assertEqual(cards.count("What to do now"), 1)
        self.assertNotIn("Upload", cards)  # it's step 2 now, not a second card
        self.assertNotIn("Clean up", cards)
        delete = next(b for b in rs.findChildren(QPushButton) if b.text() == "Delete both")
        delete.click()
        self.assertFalse(self.key.exists())
        self.assertEqual([n.property("state") for n in rs.steps], ["done", "now", "todo"])
        self.assertEqual((rs.steps[0].mark, rs.steps[0].text()), ("check", ""))
        self.assertTrue((self.root / "b.zip.age").exists())

    def test_no_fingerprint_result_offers_the_command_and_verify_the_age(self):
        from vinezip.app import start_model as sm
        rs = self.encrypt_to_result(make_zip(self.root / "b.zip", ENTRIES))
        self.assertEqual(rs.view.word, "PASS WITH WARNINGS")
        self.assertTrue(rs.fix_box.isVisible())
        self.assertIn("b.zip.sha256", rs.fix_box.command)
        verify = next(b for b in rs.fix_box.findChildren(type(rs.fix_box.copy_button)) if b.text() == "Verify the .age")
        verify.click()
        self.spin()
        self.assertIs(self.win.stack.currentWidget(), self.win.start)
        self.assertEqual(self.win.start.state.picked.path, self.root / "b.zip.age")
        self.assertEqual(self.win.start.state.action, sm.VERIFY)


if __name__ == "__main__":
    unittest.main()
