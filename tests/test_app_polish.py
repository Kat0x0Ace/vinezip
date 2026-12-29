"""Desktop app polish: the small icon, keyboard / screen-reader behaviour, window sizing and the minimum size.
Skipped when PySide6 isn't installed (the command line never needs it)."""
import importlib.util
import os
import time
import unittest
import zipfile
from unittest import mock

from helpers import AgeTestCase, dispose_window
from vinezip import procs, settings

HAVE_QT = importlib.util.find_spec("PySide6") is not None


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class Polish(AgeTestCase, unittest.TestCase):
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

    def backup(self):
        zp = self.root / "b.zip"
        with zipfile.ZipFile(zp, "w") as z:
            z.writestr("a.txt", "a")
        return self.age_encrypt(zp)

    # ----- icon -----

    def test_every_icon_size_is_the_app_logo_with_its_zipper_pull_unclipped(self):
        from PySide6.QtGui import QColor

        from vinezip.app import logo as lg
        from vinezip.app import theme as th
        colors, bg = lg.LogoColors.for_theme(th.resolve("dark")), "#13261b"
        back = QColor(bg)

        def is_logo(c: QColor) -> bool:  # neither the tile nor the transparent corners
            return c.alpha() > 200 and abs(c.red() - back.red()) + abs(c.green() - back.green()) > 60

        for size in (16, 24, 32, 48, 64, 128, 256):
            img = lg.icon_pixmap(size, colors, bg).toImage()
            px = [[img.pixelColor(x, y) for x in range(size)] for y in range(size)]
            vine = colors.leaf.lightness()  # the pull (ink colour) is the only thing brighter than the vine
            pull = sum(1 for row in px for c in row if c.lightness() > vine + 15)
            self.assertGreater(pull, 0, f"{size}px: zipper pull missing")
            edge = [px[0], px[-1], [r[0] for r in px], [r[-1] for r in px]]
            self.assertFalse(any(is_logo(c) for line in edge for c in line), f"{size}px: logo touches the edge")
        # small sizes are drawn bolder than the design weight, so they still read
        self.assertGreater(lg.icon_weight(16), 1.5)
        self.assertEqual(lg.icon_weight(64), 1.0)
        sizes = {s.width() for s in lg.app_icon(colors, bg).availableSizes()}
        self.assertTrue({16, 24, 32, 48, 256} <= sizes)

    # ----- keyboard + screen reader -----

    def test_buttons_take_focus_from_tab_only_and_scroll_areas_are_not_stops(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QAbstractButton, QScrollArea
        self.win.show()
        self.spin()
        buttons = [b for b in self.win.findChildren(QAbstractButton) if b.isVisible()]
        self.assertTrue(buttons)
        for b in buttons:
            self.assertFalse(b.focusPolicy() & Qt.FocusPolicy.ClickFocus, b.text())
        for sa in self.win.findChildren(QScrollArea):
            if type(sa) is QScrollArea:
                self.assertEqual(sa.focusPolicy(), Qt.FocusPolicy.NoFocus)

    def test_tab_key_walks_from_the_tabs_into_the_screen(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self.win.show()
        self.win.activateWindow()
        self.spin()
        self.win.mode_switch.buttons["backups"].setFocus(Qt.FocusReason.TabFocusReason)
        seen = []
        for _ in range(6):
            w = self.app.focusWidget()
            seen.append(w.text() if hasattr(w, "text") else type(w).__name__)
            QTest.keyClick(w, Qt.Key.Key_Tab)
        self.assertIn("Choose .age file…", seen)
        self.assertIn("or a folder", seen)  # Encrypt's folder picker: a link beside "Choose file…"
        self.assertNotIn("QScrollArea", seen)

    def test_tabs_have_clean_spoken_names(self):
        self.assertEqual(self.win.tabs["settings"].accessibleName(), "Settings")
        from vinezip import api
        api.log_run(api.verify(self.backup(), self.key), settings.load())
        self.win.show_tab("start")
        self.assertEqual(self.win.tabs["history"].accessibleName(), "History, 1 check")

    def test_keyboard_pick_moves_focus_to_the_big_button_but_a_mouse_pick_does_not(self):
        from PySide6.QtCore import Qt
        from vinezip.app.widgets import ActionCard
        age = self.backup()
        self.win.show()
        self.win.activateWindow()
        self.spin()
        self.win.start.pick_path(age)  # mouse: nothing inside the screen had focus
        self.spin()
        self.assertNotIsInstance(self.app.focusWidget(), ActionCard)
        self.assertIsNot(self.app.focusWidget(), self.win.start.go)
        self.win.start.clear()
        self.spin()
        from PySide6.QtWidgets import QPushButton
        choose = next(b for b in self.win.start.findChildren(QPushButton) if b.text() == "Choose .age file…")
        choose.setFocus(Qt.FocusReason.TabFocusReason)
        self.win.start.pick_path(age)  # Check is already chosen, so the next stop is the big button
        self.spin()
        self.assertIs(self.app.focusWidget(), self.win.start.go)
        self.assertTrue(self.app.focusWidget().isEnabled())

    def test_a_found_key_is_shown_in_green_and_a_missing_one_as_a_step_to_do(self):
        from vinezip.app.widgets import Row, Tag
        self.win.start.pick_path(self.backup())
        self.win.start.choose("verify", quick=False)

        def key_row():
            return next(r for r in self.win.start.key_section.findChildren(Row) if r.isVisibleTo(self.win.start))
        self.assertEqual(key_row().property("state"), "good")
        self.assertIn("✓ ready", [t.text() for t in key_row().findChildren(Tag)])
        self.key.unlink()
        self.win.start.refresh_key()
        self.assertNotIn(key_row().property("state"), ("good", "bad"))  # not done yet, but not an error either
        self.assertEqual(key_row().findChildren(Tag), [])
        from PySide6.QtWidgets import QLabel
        texts = " ".join(t.text() for t in key_row().findChildren(QLabel))
        self.assertIn("AGE-SECRET-KEY-1", texts)
        self.assertIn("Any file name works", texts)
        self.assertEqual(self.win.start.go.text(), "Choose key file…")

    # ----- window size -----

    def test_window_fits_a_small_screen_and_undoes_a_dpi_shrink(self):
        from PySide6.QtCore import QRect

        from vinezip.app.window import DEFAULT_H, DEFAULT_W, MIN_H, MIN_W
        screen = mock.Mock()
        screen.availableGeometry.return_value = QRect(0, 0, 1366, 728)  # 1366x768 laptop minus the taskbar
        with mock.patch.object(self.win, "screen", return_value=screen):
            self.win.fit_to_screen()
            self.assertLessEqual(self.win.height(), 728)
            self.assertGreaterEqual(self.win.height(), MIN_H)
            self.assertEqual(self.win.width(), DEFAULT_W)
            screen.availableGeometry.return_value = QRect(0, 0, 2560, 1400)
            self.win.resize(613, 538)  # what a high-DPI first show did to 980x860
            self.win.fit_to_screen()
            self.assertEqual((self.win.width(), self.win.height()), (DEFAULT_W, DEFAULT_H))
        self.assertGreaterEqual(self.win.minimumWidth(), MIN_W)

    def test_nothing_overflows_sideways_at_the_minimum_size(self):
        from PySide6.QtWidgets import QScrollArea

        from vinezip import api
        from vinezip.app.window import MIN_H, MIN_W
        age = self.backup()
        api.log_run(api.verify(age, self.key), settings.load())
        self.win.show()
        self.spin()
        self.win.resize(MIN_W, MIN_H)

        def check(where):
            self.spin(0.15)
            for sa in self.win.findChildren(QScrollArea):
                if sa.isVisible() and sa.widget() is not None:
                    need, have = sa.widget().minimumSizeHint().width(), sa.viewport().width()
                    self.assertLessEqual(need, have, f"{where}: needs {need}px, has {have}px")

        check("start")
        self.win.start.pick_path(age)
        self.win.start.choose("verify", quick=False)
        check("start, file picked")
        self.win.show_tab("history")
        self.win.history_screen.check_path(age)
        self.spin(1.0)
        check("history")
        self.win.show_tab("settings")
        check("settings")
        self.win.show_tab("start")
        self.win._start_requested(self.win.start.state)
        deadline = time.monotonic() + 30
        while self.win.stack.currentWidget() is not self.win.result_screen and time.monotonic() < deadline:
            self.spin(0.05)
        check("result")


if __name__ == "__main__":
    unittest.main()
