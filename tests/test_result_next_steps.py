"""Result after Encrypt + verify: the verdict says why it passed, the new .age is shown with where it is, and a
numbered "What to do now" list follows. When Settings say to warn about a missing checksum file, the fix (which
file to add, Verify the .age, Turn off in Settings) sits under the reason, and the Start screen says so before the
run. Model tests always run; app tests need PySide6."""
import hashlib
import importlib.util
import os
import time
import unittest
from pathlib import Path

from helpers import AgeTestCase, dispose_window, make_zip
from vinezip import api, procs, settings

HAVE_QT = importlib.util.find_spec("PySide6") is not None
ENTRIES = [("docs/readme.md", b"# hi\n" * 50), ("a.txt", b"a")]


class SidecarName(unittest.TestCase):
    def test_sidecar_name_matches_what_vinezip_looks_for(self):
        from vinezip.app.fingerprint import sidecar_for
        self.assertEqual(sidecar_for(Path("d/backup.zip")).name, "backup.zip.sha256")
        self.assertEqual(sidecar_for(Path("d/backup.zip.age")).name, "backup.zip.sha256")
        self.assertEqual(sidecar_for(Path("d/b.tar.gz")).name, "b.tar.gz.sha256")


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
        self.assertIn("its checksum file", texts[1])
        self.assertEqual(texts[-1], "Safe to upload")
        self.assertTrue(all(r.tone == "pass" for r in v.reasons))
        self.assertIsNone(v.fix_sidecar)
        self.assertEqual([p.name for p, _ in v.upload], ["b.zip.age", "b.zip.sha256"])

    def test_a_fail_card_lists_the_files_its_message_talks_about(self):
        from vinezip.app import result_model as rv
        age = self.age_encrypt(make_zip(self.root / "evil.zip", [("../escaped.txt", b"x"), ("ok.txt", b"ok")]))
        v = rv.build(api.verify(age, self.key))
        self.assertEqual(v.kind, rv.FAIL_KIND)
        card = next(c for c in v.cards if "unsafe" in c.title)
        self.assertTrue(any("listed with this result" in s for s in card.steps), card.steps)
        self.assertTrue(any("escaped.txt" in row for row in card.items), card.items)

    def test_encrypting_says_upload_it_and_a_check_says_if_it_isnt_there_yet(self):
        from vinezip.report import render
        src = make_zip(self.root / "b.zip", ENTRIES)
        self.assertIn("safe to upload. Upload b.zip.age", render(api.encrypt(src, self.key).outcome))
        self.assertIn("isn't in your cloud storage yet", render(api.verify(self.root / "b.zip.age", self.key).outcome))

    def test_no_fingerprint_is_one_reason_with_the_fix_and_no_duplicate_card(self):
        from vinezip.app import result_model as rv
        res = api.encrypt(make_zip(self.root / "b.zip", ENTRIES), self.key)
        v = rv.build(res)
        self.assertEqual(v.kind, rv.WARN_KIND)
        self.assertEqual([r.tone for r in v.reasons], ["pass", "warn", "pass"])
        self.assertIn("No checksum file", v.reasons[1].text)
        self.assertTrue(v.reasons[2].text.startswith("Safe to upload"))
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
        settings.set_value(st, "fingerprint", "warn")  # the box and the fix only show when Settings ask for them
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
        from PySide6.QtWidgets import QLabel
        from vinezip.app import start_model as sm
        src = make_zip(self.root / "b.zip", ENTRIES)
        start = self.win.start
        start.pick_path(src)
        self.spin()
        self.assertTrue(start.fingerprint_hint.isVisible())
        said = " ".join(lb.text() for lb in start.fingerprint_hint.findChildren(QLabel))
        self.assertIn("save it next to this file as b.zip.sha256", said)
        self.assertNotIn("ssh", said)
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
                                  "Upload the .age and its checksum file to your cloud storage", "Then you're done"])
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

    def test_no_fingerprint_result_offers_the_fix_and_verify_the_age(self):
        from PySide6.QtWidgets import QLabel, QPushButton
        from vinezip.app import start_model as sm
        rs = self.encrypt_to_result(make_zip(self.root / "b.zip", ENTRIES))
        self.assertEqual(rs.view.word, "PASS WITH WARNINGS")
        self.assertTrue(rs.fix_box.isVisible())
        said = " ".join(lb.text() for lb in rs.fix_box.findChildren(QLabel))
        self.assertIn("as b.zip.sha256", said)
        self.assertEqual(rs.fix_box.settings_button.text(), "Turn off in Settings")
        verify = next(b for b in rs.fix_box.findChildren(QPushButton) if b.text() == "Verify the .age")
        verify.click()
        self.spin()
        self.assertIs(self.win.stack.currentWidget(), self.win.start)
        self.assertEqual(self.win.start.state.picked.path, self.root / "b.zip.age")
        self.assertEqual(self.win.start.state.action, sm.VERIFY)


if __name__ == "__main__":
    unittest.main()
