"""A FAIL you can act on, and results that stay put.

- A key that can't unlock the backup offers "Choose a different key…" (pick one, the same run again) and "Change
  backup" - not "Try again" with the same key.
- In the window, a problem's steps never say "run the command again" or name a command-line flag; the command
  line's own wording is unchanged.
- History or Settings opened from a result go back to it, and switching modes keeps it until something new starts.
Model tests always run; app tests need PySide6."""
import importlib.util
import inspect
import os
import subprocess
import time
import unittest
from unittest import mock

from helpers import AgeTestCase, dispose_window, make_zip
from vinezip import api, messages, procs, settings

HAVE_QT = importlib.util.find_spec("PySide6") is not None
ENTRIES = [("docs/readme.md", b"# hi\n" * 50), ("a.txt", b"a")]
CLI_WORDS = ("command", "terminal", "--", "run vinezip", "vinezip verify", "vinezip encrypt", "vinezip settings")
CLI_ONLY = {messages.bad_expected_hash().title}  # the window never passes --expect-sha256, so never shows this


def every_problem() -> list[messages.Problem]:
    """Each message function called once with placeholder arguments."""
    fill = {"str": "x", "int": 1, "bool": False, "list": []}
    out = []
    for _, fn in inspect.getmembers(messages, inspect.isfunction):
        sig = inspect.signature(fn)
        if fn.__module__ != messages.__name__ or sig.return_annotation != "Problem":
            continue
        args = [fill[str(p.annotation).split("[")[0].split(" ")[0]] for p in sig.parameters.values()
                if p.default is inspect.Parameter.empty]
        out.append(fn(*args))
    return out


class AppWording(unittest.TestCase):
    def test_every_app_rewrite_matches_a_real_step(self):
        from vinezip.app.result_model import APP_STEPS, APP_TITLES
        steps = {s for p in every_problem() for s in p.steps}
        titles = {p.title for p in every_problem()}
        self.assertEqual([s for s in APP_STEPS if s not in steps], [])  # a message reworded: update APP_STEPS
        self.assertEqual([t for t in APP_TITLES if t not in titles], [])

    def test_no_step_in_the_window_talks_about_the_command_line(self):
        from vinezip.app.result_model import app_wording
        for p in every_problem():
            if p.title in CLI_ONLY:
                continue
            shown = app_wording(p)
            for text in (shown.title, *shown.steps):
                if "winget install" in text or "brew install" in text:
                    continue  # installing age / Python really is a command
                self.assertFalse([w for w in CLI_WORDS if w in text.lower()], f"{p.title}: {text}")

    def test_the_command_line_keeps_its_own_words(self):
        self.assertIn("Run vinezip again.", messages.decrypt_failed("a", "b").steps)
        from vinezip.app.result_model import app_wording
        self.assertNotIn("Run vinezip again.", app_wording(messages.decrypt_failed("a", "b")).steps)


class WrongKeyModel(AgeTestCase, unittest.TestCase):
    def other_key(self):
        other = self.root / "other.key"
        subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
        return other

    def test_a_wrong_key_says_so_and_names_the_file(self):
        from vinezip.app import result_model as rv
        age = self.age_encrypt(make_zip(self.root / "b.zip", ENTRIES))
        v = rv.build(api.verify(age, self.other_key()))
        self.assertEqual(v.kind, rv.FAIL_KIND)
        self.assertTrue(v.wrong_key)
        self.assertEqual(v.title, "b.zip.age couldn't be unlocked")
        self.assertFalse(any("Run vinezip again" in s for c in v.cards for s in c.steps))

    def test_other_failures_arent_called_a_wrong_key(self):
        from vinezip.app import result_model as rv
        age = self.age_encrypt(make_zip(self.root / "evil.zip", [("../escaped.txt", b"x"), ("ok.txt", b"ok")]))
        v = rv.build(api.verify(age, self.key))
        self.assertEqual(v.kind, rv.FAIL_KIND)
        self.assertFalse(v.wrong_key)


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

    def wait_result(self, before=None):
        deadline = time.monotonic() + 30
        while (self.win.stack.currentWidget() is not self.win.result_screen
               or self.win.result_screen.view is before) and time.monotonic() < deadline:
            self.spin(0.05)
        self.spin(0.2)
        return self.win.result_screen

    def check(self, path, key):
        from vinezip.app import start_model as sm
        self.win.set_mode(sm.BACKUPS)
        self.win.start.pick_path(path)
        self.win.start.state = sm.with_key(self.win.start.state, key)
        self.win.start.choose(sm.VERIFY, quick=False)
        self.win._start_requested(self.win.start.state)
        return self.wait_result()

    def wrong_key_result(self):
        other = self.root / "other.key"
        subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
        age = self.age_encrypt(make_zip(self.root / "b.zip", ENTRIES))
        return self.check(age, other), age

    def buttons(self, w):
        from PySide6.QtWidgets import QPushButton
        return [b.text() for b in w.findChildren(QPushButton) if b.isVisibleTo(w)]

    def test_wrong_key_choose_another_and_it_runs_again(self):
        rs, age = self.wrong_key_result()
        self.assertEqual(rs.view.word, "FAIL")
        self.assertEqual(rs.main_button.text(), "Choose a different key…")
        self.assertIn("Change backup", self.buttons(rs.verdict))
        self.assertNotIn("Try again", self.buttons(rs))  # the same key again can't help
        failed = rs.view
        with mock.patch("vinezip.app.start_screen.QFileDialog.getOpenFileName", return_value=(str(self.key), "")):
            rs.main_button.click()
        rs = self.wait_result(before=failed)
        self.assertIn(rs.view.word, ("PASS", "PASS WITH WARNINGS"))
        self.assertEqual(self.win._last_state.key, self.key)
        self.assertEqual(settings.load().key_file, str(self.key))  # remembered, as on the Start screen

    def test_closing_the_key_picker_changes_nothing(self):
        rs, _ = self.wrong_key_result()
        failed = rs.view
        with mock.patch("vinezip.app.start_screen.QFileDialog.getOpenFileName", return_value=("", "")):
            rs.main_button.click()
        self.spin(0.3)
        self.assertIs(self.win.stack.currentWidget(), rs)
        self.assertIs(rs.view, failed)

    def test_change_backup_opens_the_picker_on_start(self):
        rs, _ = self.wrong_key_result()
        change = next(b for b in rs.verdict.findChildren(type(rs.main_button)) if b.text() == "Change backup")
        with mock.patch("vinezip.app.start_screen.QFileDialog.getOpenFileName", return_value=("", "")) as picker:
            change.click()
            self.spin(0.2)
        picker.assert_called_once()
        self.assertIs(self.win.stack.currentWidget(), self.win.start)
        self.assertIsNone(self.win._result_mode)  # you left the result

    def test_other_failures_still_offer_try_again(self):
        age = self.age_encrypt(make_zip(self.root / "evil.zip", [("../escaped.txt", b"x"), ("ok.txt", b"ok")]))
        rs = self.check(age, self.key)
        self.assertEqual(rs.view.word, "FAIL")
        self.assertIn("Try again", self.buttons(rs))
        self.assertIsNone(rs.main_button)

    def test_history_and_settings_go_back_to_the_result(self):
        rs = self.check(self.age_encrypt(make_zip(self.root / "b.zip", ENTRIES)), self.key)
        view = rs.view
        self.win.show_tab("history")
        self.assertEqual(self.win.back_button.text(), "Back to the result")
        self.win.show_tab("settings")
        self.assertEqual(self.win.back_button.text(), "Back")  # Settings returns to History first
        self.win.back_button.click()
        self.assertIs(self.win.stack.currentWidget(), self.win.history_screen)
        self.win.back_button.click()
        self.assertIs(self.win.stack.currentWidget(), rs)
        self.assertIs(rs.view, view)  # the same result, steps and all - not rebuilt
        self.assertTrue(self.win.mode_switch.isVisible())
        self.win.show_tab("settings")
        self.assertEqual(self.win.back_button.text(), "Back to the result")
        self.win.back_button.click()
        self.assertIs(self.win.stack.currentWidget(), rs)

    # ----- leaving a result: no dead end, nothing lost -----

    def passed(self, offer_key=False):
        if offer_key:  # "I keep another copy": the key step then waits for Delete or Keep
            st = settings.load()
            settings.set_value(st, "delete_key", "offer")
            settings.save(st)
        plain = make_zip(self.root / "b.zip", ENTRIES)
        age = self.age_encrypt(plain)
        plain.unlink()  # only the .age is left: no "delete the unencrypted zip?" step
        return self.check(age, self.key)

    def bar_shown(self):
        return self.win.result_bar.isVisibleTo(self.win)

    def test_the_mode_switch_opens_a_clean_screen_and_the_bar_leads_back(self):
        from vinezip.app import start_model as sm
        rs = self.passed()
        self.assertFalse(self.bar_shown())  # not on the result itself
        self.win.mode_switch.buttons[sm.FILES].click()
        self.assertIs(self.win.stack.currentWidget(), self.win.start)
        self.assertIsNone(self.win.start.state.picked)  # the finished backup didn't come along
        self.assertTrue(self.bar_shown())
        self.assertIn("b.zip.age", self.win.result_bar.text.toolTip())
        self.assertTrue(self.win.result_bar.left.isHidden())  # nothing waiting for a decision
        self.win.mode_switch.buttons[sm.BACKUPS].click()
        self.assertIs(self.win.stack.currentWidget(), self.win.start)  # a clean Backups screen, not the old result
        self.assertTrue(self.bar_shown())
        self.win.result_bar.back_button.click()
        self.assertIs(self.win.stack.currentWidget(), rs)
        self.assertTrue(self.win.mode_switch.buttons[sm.BACKUPS].isChecked())
        self.assertFalse(self.bar_shown())

    def test_done_with_nothing_left_lets_the_result_go(self):
        rs = self.passed()
        self.assertEqual(rs.open_steps(), [])
        rs.done_button.click()
        self.assertIs(self.win.stack.currentWidget(), self.win.start)
        self.assertIsNone(self.win.start.state.picked)
        self.assertFalse(self.bar_shown())
        self.win.show_tab("history")
        self.assertEqual(self.win.back_button.text(), "Back")

    def test_done_with_the_key_undecided_keeps_a_reminder(self):
        rs = self.passed(offer_key=True)
        self.assertEqual(rs.open_steps(), ["Tidy up the key"])
        rs.done_button.click()
        self.assertTrue(self.bar_shown())
        self.assertEqual(self.win.result_bar.left.text(), "1 step left: tidy up the key")
        self.win.result_bar.back_button.click()
        self.assertIs(self.win.stack.currentWidget(), rs)
        rs.offers["key"].keep(rs.offers["key"].pending())
        self.assertEqual(rs.open_steps(), [])
        rs.done_button.click()
        self.assertFalse(self.bar_shown())
        self.assertTrue(self.key.exists())  # kept, as chosen

    def test_dismissing_the_bar_or_a_new_job_lets_the_result_go(self):
        from vinezip.app import start_model as sm
        self.passed()
        self.win.mode_switch.buttons[sm.FILES].click()
        self.win.result_bar.close_button.click()
        self.assertFalse(self.bar_shown())
        self.win.mode_switch.buttons[sm.BACKUPS].click()
        self.assertFalse(self.bar_shown())
        self.passed()  # a new job...
        self.win.mode_switch.buttons[sm.FILES].click()
        self.assertTrue(self.bar_shown())
        zipped = make_zip(self.root / "photos.zip", ENTRIES)
        self.win.open_path(zipped)  # ...and another new one, from the right-click menu
        self.assertFalse(self.bar_shown())

    def test_the_logo_goes_home_and_keeps_a_picked_file(self):
        rs = self.passed()
        self.win.home.clicked.emit()
        self.assertIs(self.win.stack.currentWidget(), self.win.start)
        self.assertTrue(self.bar_shown())
        age = self.age_encrypt(make_zip(self.root / "c.zip", ENTRIES))
        self.win.start.pick_path(age)
        self.win.show_tab("history")
        self.win.home.clicked.emit()
        self.assertIs(self.win.stack.currentWidget(), self.win.start)
        self.assertEqual(self.win.start.state.picked.path, age)  # home never throws away what you picked
        self.assertIsNotNone(rs)

    def test_a_failed_result_left_by_the_switch_is_still_reachable(self):
        from vinezip.app import start_model as sm
        rs, _age = self.wrong_key_result()
        self.assertFalse(hasattr(rs, "done_button") and rs.done_button.isVisibleTo(rs))  # no Done on a failure
        self.win.mode_switch.buttons[sm.FILES].click()
        self.assertTrue(self.bar_shown())
        self.assertEqual(self.win.result_bar.property("tone"), "bad")
        self.win.result_bar.back_button.click()
        self.assertIs(self.win.stack.currentWidget(), rs)

    def test_back_to_start_from_a_failure_lets_it_go(self):
        self.wrong_key_result()
        self.win._back_to_start()
        self.assertFalse(self.bar_shown())
        self.win.show_tab("history")
        self.assertEqual(self.win.back_button.text(), "Back")


if __name__ == "__main__":
    unittest.main()
