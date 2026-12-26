"""History + Settings screens and the update link: plain logic everywhere, the real window when PySide6 is there."""
import importlib.util
import json
import os
import sys
import time
import types
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from helpers import AgeTestCase, dispose_window, make_zip
from vinezip import api, history, procs, settings
from vinezip.app import history_model as hm
from vinezip.app import updates

HAVE_QT = importlib.util.find_spec("PySide6") is not None


def rec(days_ago, verdict="PASS", name="b.age"):
    t = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="seconds")
    return {"time": t, "action": "verify", "verdict": verdict, "backup": name, "files": 3}


class HistoryModel(unittest.TestCase):
    def test_retention_hides_older_entries(self):
        records = [rec(100), rec(40), rec(5)]
        self.assertEqual(len(hm.visible(records, None)), 3)
        self.assertEqual(len(hm.visible(records, 90)), 2)
        self.assertEqual(len(hm.visible(records, 30)), 1)
        self.assertEqual(hm.visible(records, 0), [])
        self.assertEqual(hm.would_remove(records, 30), 2)

    def test_last_verified_skips_failures_and_says_how_long_ago(self):
        records = [rec(10, "PASS", "good.age"), rec(1, "FAIL", "bad.age")]
        self.assertEqual(hm.last_verified(records)["backup"], "good.age")
        self.assertEqual(hm.ago(hm.last_verified(records)), "10 days ago")
        self.assertEqual(hm.ago(rec(0)), "today")
        self.assertEqual(hm.ago(None), "never")

    def test_rows_are_newest_first_with_tones(self):
        rows = hm.rows([rec(3, "PASS", "old.age"), rec(1, "PASS WITH WARNINGS", "new.age")])
        self.assertEqual([r.backup for r in rows], ["new.age", "old.age"])
        self.assertEqual([r.tone for r in rows], ["warn", "pass"])


    def test_stored_actions_show_with_the_words_the_app_uses(self):
        old = [rec(1), {**rec(2), "action": "encrypt"}, {**rec(3), "action": "restore"}, {**rec(4), "action": "zip"}]
        self.assertEqual([r.action for r in hm.rows(old)], ["zip", "extract + check", "encrypt + check", "check"])  # newest first


class UpdateLink(unittest.TestCase):
    def test_remote_forms_and_credentials_never_kept(self):
        f = updates.owner_repo_from_remote
        self.assertEqual(f("https://github.com/acme/tool.git"), "acme/tool")
        self.assertEqual(f("git@github.com:acme/tool.git"), "acme/tool")
        self.assertEqual(f("https://someone:ghp_TOKEN@github.com/acme/tool"), "acme/tool")
        self.assertIsNone(f("https://gitlab.com/acme/tool"))
        self.assertIsNone(f("https://github.com/acme/tool/../../x"))

    def test_build_stamp_wins_and_is_validated(self):
        good = types.ModuleType("vinezip.app._build_info")
        good.REPOSITORY = "acme/tool"
        with mock.patch.dict(sys.modules, {"vinezip.app._build_info": good}):
            self.assertEqual(updates.releases_url(), "https://github.com/acme/tool/releases")
        bad = types.ModuleType("vinezip.app._build_info")
        bad.REPOSITORY = "acme/tool?x=<script>"
        with mock.patch.dict(sys.modules, {"vinezip.app._build_info": bad}), \
                mock.patch.object(updates, "_from_git", return_value=None):
            self.assertIsNone(updates.releases_url())


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class Screens(AgeTestCase, unittest.TestCase):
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

    def segs(self):
        from vinezip.app.widgets import Segmented
        return [s for s in self.win.settings_screen.findChildren(Segmented) if not s.isHidden()]

    def wait_for(self, cond, seconds=15):
        deadline = time.monotonic() + seconds
        while not cond() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        return cond()

    def test_picking_a_setting_saves_it_for_the_command_line_too(self):
        self.win.show_tab("settings")
        self.segs()[1].buttons["never"].click()
        self.assertEqual(settings.load().after_pass, "never")
        self.assertEqual(self.win.settings.after_pass, "never")
        next(s for s in self.segs() if "light" in s.buttons).buttons["light"].click()  # found by option, not position
        from vinezip.app import theme as th
        self.assertFalse(th.current().dark)
        self.win.settings_screen._reset()
        self.assertEqual(settings.load().after_pass, "ask")

    def test_shorter_retention_hides_but_does_not_delete_until_next_check(self):
        history.log_path().parent.mkdir(parents=True, exist_ok=True)
        history.log_path().write_text("".join(json.dumps(r) + "\n" for r in [rec(60), rec(2)]), encoding="utf-8")
        self.win.show_tab("settings")
        self.segs()[0].buttons["30"].click()
        self.assertEqual(len(history.read_all()), 2)  # nothing deleted by the click
        self.assertEqual(self.win.tabs["history"].count, 1)  # drawn as a pill after "History"

    def test_clear_history_needs_confirmation(self):
        history.log_path().parent.mkdir(parents=True, exist_ok=True)
        history.log_path().write_text(json.dumps(rec(1)) + "\n", encoding="utf-8")
        self.win.show_tab("settings")
        from PySide6.QtWidgets import QPushButton
        buttons = {b.text(): b for b in self.win.settings_screen.findChildren(QPushButton)}
        buttons["Clear history…"].click()
        self.assertTrue(history.log_path().exists())
        buttons = {b.text(): b for b in self.win.settings_screen.findChildren(QPushButton) if not b.isHidden()}
        buttons["Delete all"].click()
        self.assertFalse(history.log_path().exists())

    def test_key_folder_setting_reaches_the_start_screen(self):
        keys = self.root / "keys"
        keys.mkdir()
        (keys / "key.txt").write_text("stub")
        self.win.show_tab("settings")
        self.win.settings_screen._apply("key_dir", str(keys))
        self.assertEqual(self.win.start.state.key, keys / "key.txt")
        self.assertTrue(self.win.start.state.key_found)

    def test_check_a_download_then_verify_it_now(self):
        age = self.age_encrypt(make_zip(self.root / "b.zip", [("a.txt", b"a")]))
        api.log_run(api.verify(age, self.key), settings.load())
        self.win.show_tab("history")
        self.win.history_screen.check_path(age)
        from vinezip.app.widgets import ZWSP
        texts = lambda: " ".join(w.text() for w in self.win.history_screen.findChildren(  # noqa: E731
            type(self.win.wordmark)) if not w.isHidden()).replace(ZWSP, "")
        self.assertTrue(self.wait_for(lambda: "MATCH" in texts()))
        changed = self.root / "other.age"
        changed.write_bytes(age.read_bytes() + b"x")
        self.win.history_screen.check_path(changed)
        self.assertTrue(self.wait_for(lambda: "NOT IN YOUR LOG" in texts()))
        self.win.history_screen.verify_file.emit(changed)
        self.assertIs(self.win.stack.currentWidget(), self.win.start)
        self.assertEqual((self.win.start.state.picked.path, self.win.start.state.action), (changed, "verify"))

    def test_log_off_shows_the_off_card(self):
        st = settings.load()
        settings.set_value(st, "log", "none")
        settings.save(st)
        self.win.settings = st
        self.win.show_tab("history")
        from vinezip.app.widgets import ZWSP
        shown = " ".join(w.text() for w in self.win.history_screen.findChildren(type(self.win.wordmark)))
        self.assertIn("The backup log is off", shown.replace(ZWSP, ""))


if __name__ == "__main__":
    unittest.main()
