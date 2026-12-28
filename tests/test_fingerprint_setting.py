"""Settings "Checksum file (.sha256)": Check it if it's there (optional, the default) or Warn if it's missing.
Optional = a backup without its .sha256 passes cleanly, but a .sha256 that is there is still checked (a mismatch
still fails), and the report and result quietly say it wasn't compared. Older settings files said "off" for
optional. Engine + command-line tests always run; app tests need PySide6."""
import importlib.util
import json
import os
import time
import unittest

from helpers import AgeTestCase, dispose_window, make_zip
from vinezip import api, procs, settings
from vinezip.report import render

HAVE_QT = importlib.util.find_spec("PySide6") is not None
ENTRIES = [("docs/readme.md", b"# hi\n" * 50), ("a.txt", b"a")]
NOT_CHECKED = "download not compared (optional)"


class TheSetting(AgeTestCase, unittest.TestCase):
    def test_defaults_to_optional_and_only_accepts_optional_or_warn(self):
        st = settings.load()
        self.assertEqual(st.fingerprint, "optional")
        self.assertTrue(st.fingerprint_off)
        self.assertIsNotNone(settings.set_value(st, "fingerprint", "maybe"))
        self.assertIsNone(settings.set_value(st, "checksum", "warn"))  # the new name works too
        self.assertFalse(st.fingerprint_off)

    def test_the_old_off_value_still_means_optional(self):
        st = settings.load()
        settings.save(st)
        path = settings.settings_path()
        data = json.loads(path.read_text(encoding="utf-8"))
        data["fingerprint"] = "off"
        path.write_text(json.dumps(data), encoding="utf-8")
        loaded = settings.load()
        self.assertEqual((loaded.fingerprint, loaded.warnings), ("optional", []))
        self.assertIsNone(settings.set_value(loaded, "fingerprint", "off"))
        self.assertEqual(loaded.fingerprint, "optional")

    def test_a_bad_value_in_the_file_falls_back_to_optional(self):
        st = settings.load()
        settings.save(st)
        path = settings.settings_path()
        data = json.loads(path.read_text(encoding="utf-8"))
        data["fingerprint"] = "nope"
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(settings.load().fingerprint, "optional")


class TheEngine(AgeTestCase, unittest.TestCase):
    def backup(self):
        return self.age_encrypt(make_zip(self.root / "b.zip", ENTRIES))

    def test_warn_is_unchanged_a_missing_fingerprint_is_a_warning(self):
        res = api.verify(self.backup(), self.key)
        self.assertEqual(res.verdict, "PASS WITH WARNINGS")
        self.assertNotIn(NOT_CHECKED, render(res.outcome))

    def test_off_a_missing_fingerprint_passes_and_the_report_says_so(self):
        res = api.verify(self.backup(), self.key, fingerprint_off=True)
        self.assertEqual(res.verdict, "PASS")
        self.assertIn(NOT_CHECKED, render(res.outcome))

    def test_off_a_wrong_fingerprint_still_fails(self):
        age = self.backup()
        (self.root / "b.zip.sha256").write_text("0" * 64 + "  b.zip\n")
        res = api.verify(age, self.key, fingerprint_off=True)
        self.assertEqual(res.verdict, "FAIL")

    def test_off_reaches_encrypt_and_extract_too(self):
        src = make_zip(self.root / "c.zip", ENTRIES)
        self.assertEqual(api.encrypt(src, self.key, fingerprint_off=True).verdict, "PASS")
        res = api.extract(self.root / "c.zip.age", self.root / "out", self.key, fingerprint_off=True)
        self.assertEqual(res.verdict, "PASS")

    def test_command_line_follows_the_setting(self):
        age = self.backup()
        code, out = self.run_cli("verify", age, "--key", self.key, "--no-delete")  # default: optional
        self.assertEqual(code, 0)
        self.assertIn(NOT_CHECKED, out)
        self.assertNotIn("PASS WITH WARNINGS", out)
        code, _ = self.run_cli("settings", "checksum=warn")
        self.assertEqual(code, 0)
        code, out = self.run_cli("verify", age, "--key", self.key, "--no-delete")
        self.assertIn("PASS WITH WARNINGS", out)
        self.assertIn("vinezip settings checksum=optional", out)  # says how to turn it off

    def test_a_clean_pass_doesnt_list_it_but_the_report_still_says_so(self):
        from vinezip.app import result_model as rv
        v = rv.build(api.verify(self.backup(), self.key, fingerprint_off=True))
        self.assertEqual(v.kind, rv.PASS_KIND)
        self.assertFalse(any("checksum" in r.text for r in v.reasons), [r.text for r in v.reasons])
        self.assertIn(NOT_CHECKED, v.report)  # never stronger than what was checked: the full report says it
        self.assertIsNone(v.fix_sidecar)


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class InTheApp(AgeTestCase, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def setUp(self):
        super().setUp()
        st = settings.load()
        settings.set_value(st, "key_dir", str(self.root))
        settings.set_value(st, "fingerprint", "warn")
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

    def test_switching_it_off_in_settings_removes_the_start_box_and_the_warning(self):
        from vinezip.app import start_model as sm
        src = make_zip(self.root / "b.zip", ENTRIES)
        start = self.win.start
        start.pick_path(src)
        start.choose(sm.ENCRYPT)
        self.assertIsNotNone(start.fingerprint_hint)
        self.win.show_tab("settings")
        self.win.settings_screen._apply("fingerprint", "optional")
        self.assertEqual(settings.load().fingerprint, "optional")  # saved, so the command line agrees
        self.win.show_tab("start")
        self.assertIsNone(start.fingerprint_hint)
        self.win._start_requested(start.state)
        deadline = time.monotonic() + 30
        while self.win.stack.currentWidget() is not self.win.result_screen and time.monotonic() < deadline:
            self.spin(0.05)
        rs = self.win.result_screen
        self.assertEqual(rs.view.word, "PASS")
        self.assertIsNone(rs.fix_box)
        self.assertNotIn("checksum", " ".join(r.text for r in rs.view.reasons))
        self.assertIn(NOT_CHECKED, rs.report_text)

    def test_the_warning_has_a_button_to_settings(self):
        from vinezip.app import start_model as sm
        start = self.win.start
        start.pick_path(make_zip(self.root / "b.zip", ENTRIES))
        start.choose(sm.ENCRYPT)
        start.fingerprint_hint.settings_button.click()
        self.spin(0.05)
        self.assertIs(self.win.stack.currentWidget(), self.win.screens["settings"])


if __name__ == "__main__":
    unittest.main()
