"""Feedback round after v0.2.0: drawn pill marks, square tab underline, Settings "Back", the expandable report,
clean-up before upload, the "More below" hint, and fingerprint warnings that name the real files.
App tests skip when PySide6 isn't installed; the message tests always run."""
import importlib.util
import os
import time
import unittest
import zipfile

from helpers import AgeTestCase, dispose_window, make_tar_gz
from vinezip import api, procs, settings

HAVE_QT = importlib.util.find_spec("PySide6") is not None


class FingerprintWording(AgeTestCase, unittest.TestCase):
    """The "no checksum file" warning names the sidecar it looked for and the file the user picked."""

    def no_reference(self, res):
        from vinezip import report
        return next(p for p in report.warnings(res.outcome) if p.title.startswith("No checksum file"))

    def test_encrypting_a_tar_gz_names_the_tar_gz(self):
        src = make_tar_gz(self.root / "backup.tar.gz", [("a.txt", b"a")])
        p = self.no_reference(api.encrypt(src, self.key))
        self.assertIn("backup.tar.gz.sha256", p.what)
        self.assertIn("next to backup.tar.gz,", p.what)
        self.assertNotIn(".age", p.what)

    def test_encrypting_a_zip_names_the_zip(self):
        src = self.root / "backup.zip"
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("a.txt", "a")
        p = self.no_reference(api.encrypt(src, self.key))
        self.assertIn("no backup.zip.sha256 was found next to backup.zip,", p.what)

    def test_verifying_an_age_file_names_the_age_file(self):
        src = self.root / "backup.zip"
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("a.txt", "a")
        age = self.age_encrypt(src)
        src.unlink()
        p = self.no_reference(api.verify(age, self.key))
        self.assertIn("no backup.zip.sha256 was found next to backup.zip.age,", p.what)
        self.assertIn("backup.zip.sha256", p.steps[0])


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class AppFeedback(AgeTestCase, unittest.TestCase):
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

    def tearDown(self):
        dispose_window(self.win)
        procs.hide_windows = False
        super().tearDown()

    def spin(self, seconds=0.2):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def backup(self, files=1):
        zp = self.root / "b.zip"
        with zipfile.ZipFile(zp, "w") as z:
            for i in range(files):
                z.writestr(f"f{i}.txt", "a")
        return self.age_encrypt(zp)

    def run_to_result(self):
        self.win.show()
        self.spin()
        self.win.start.pick_path(self.backup())
        self.win.start.choose("verify", quick=False)
        self.win._start_requested(self.win.start.state)
        deadline = time.monotonic() + 30
        while self.win.stack.currentWidget() is not self.win.result_screen and time.monotonic() < deadline:
            self.spin(0.05)
        self.spin(0.3)
        return self.win.result_screen

    def test_only_the_missing_part_is_marked_and_nothing_is_numbered(self):
        """No step numbers or ticks (a part you never touched isn't "done"): only what's missing says so."""
        from vinezip.app.start_parts import SectionTitle
        self.win.start.pick_path(self.backup())
        self.win.start.choose("verify", quick=False)
        heads = [h for h in self.win.start.findChildren(SectionTitle) if h.isVisibleTo(self.win.start)]
        self.assertEqual([h.title.text() for h in heads], ["Your backup", "Your key", "What to do"])
        self.assertFalse(any(h.needs.isVisibleTo(h) for h in heads))
        self.key.unlink()
        self.win.start.refresh_key()
        self.assertEqual([h.needs.isVisibleTo(h) for h in heads], [False, True, False])
        self.assertEqual(heads[1].accessibleName(), "Your key, needs you")

    def test_tab_underline_has_square_ends_and_sits_above_the_divider(self):
        from vinezip.app import theme as th
        css = th.stylesheet(th.current())
        tab_rule = css[css.index("#Tab {"):]
        tab_rule = tab_rule[:tab_rule.index("}")]
        self.assertIn("border-radius: 0", tab_rule)
        self.assertIn("margin-bottom", tab_rule)

    def test_no_tab_has_keyboard_focus_at_launch_but_tab_key_reaches_backup(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self.win.show()
        self.win.activateWindow()
        self.spin(0.3)
        self.assertIs(self.app.focusWidget(), self.win.centralWidget())
        QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Tab)
        self.assertIs(self.app.focusWidget(), self.win.mode_switch.buttons["backups"])

    def test_settings_back_returns_to_where_you_came_from(self):
        self.win.show_tab("history")
        self.win.show_tab("settings")
        self.win.back_button.click()
        self.assertIs(self.win.stack.currentWidget(), self.win.history_screen)
        self.win.show_tab("start")
        self.win.show_tab("settings")
        self.win.back_button.click()
        self.assertIs(self.win.stack.currentWidget(), self.win.start)

    def test_result_upload_comes_before_tidying_up_and_report_expands_as_a_whole(self):
        from PySide6.QtWidgets import QLabel
        rs = self.run_to_result()
        titles = []  # card titles in on-screen order
        for i in range(rs.body.count()):
            w = rs.body.itemAt(i).widget()
            if w is not None:
                titles += [t.text() for t in w.findChildren(QLabel) if t.objectName() == "CardTitle"]
        self.assertEqual(titles.count("What to do now"), 1)  # one list, not separate Clean up / Upload cards
        self.assertNotIn("Clean up", titles)
        steps = [t.text() for t in rs.findChildren(QLabel) if t.objectName() == "StepTitle"]
        self.assertEqual(steps, ["Upload it - it's proven", "Delete the unencrypted zip?",
                                 "Tidy up the key"])  # upload first, the key last
        toggle, text = rs.report_toggle, rs.report_text_box
        self.assertFalse(text.isVisibleTo(rs))
        self.assertGreater(toggle.width(), 0.8 * toggle.parentWidget().width())  # full-width click target
        toggle.click()
        self.assertTrue(text.isVisibleTo(rs))
        self.assertEqual(toggle.accessibleDescription(), "expanded")
        toggle.click()
        self.assertFalse(text.isVisibleTo(rs))

    def test_opening_the_report_scrolls_it_into_view_without_the_hint_covering_it(self):
        rs = self.run_to_result()
        self.win.resize(self.win.minimumWidth(), self.win.minimumHeight())
        self.spin(0.3)
        rs.scroll.verticalScrollBar().setValue(0)
        self.spin(0.1)
        rs.report_toggle.click()
        self.spin(0.3)
        vp = rs.scroll.viewport()
        header_top = rs.report_toggle.mapTo(vp, rs.report_toggle.rect().topLeft()).y()
        header_bottom = header_top + rs.report_toggle.height()
        self.assertGreaterEqual(header_top, 0, "report header scrolled into view")
        self.assertLessEqual(header_bottom, vp.height())
        if rs.more_below.isVisible():  # only allowed if it doesn't sit on the header
            self.assertGreaterEqual(rs.more_below.y(), header_bottom)

    def test_more_below_shows_while_content_continues_and_hides_at_the_end(self):
        rs = self.run_to_result()
        self.win.resize(self.win.minimumWidth(), self.win.minimumHeight())
        self.spin(0.3)
        bar = rs.scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0, "result should be taller than the window at minimum size")
        bar.setValue(0)
        self.spin(0.1)
        self.assertTrue(rs.more_below.isVisible())
        bar.setValue(bar.maximum())
        self.spin(0.1)
        self.assertFalse(rs.more_below.isVisible())


if __name__ == "__main__":
    unittest.main()
