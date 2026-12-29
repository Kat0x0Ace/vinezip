"""Start matches a picked .age against History by itself: "same file you checked on 12 Dec", "this exact file
failed", "different from the copy you checked", or nothing for a backup History has never seen.
Model tests always run; app tests need PySide6."""
import hashlib
import importlib.util
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from helpers import dispose_window

HAVE_QT = importlib.util.find_spec("PySide6") is not None
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
NAME = "backup-2026-12-08.zip.age"


def rec(verdict="PASS", sha="a" * 64, name=NAME, when="2026-12-12T15:00:00+00:00"):
    return {"time": when, "action": "verify", "backup": name, "verdict": verdict, "age_sha256": sha}


class Decide(unittest.TestCase):
    def decide(self, records, sha="a" * 64, days=None, name=NAME):
        from vinezip.app import start_match
        return start_match.decide(name, sha, records, days, now=NOW)

    def test_same_file_that_passed_is_green(self):
        m = self.decide([rec()])
        self.assertEqual((m.tone, m.note), ("good", ""))
        self.assertIn("same file you checked on 12 Dec", m.tag)
        self.assertTrue(m.tag.endswith("· PASS"))

    def test_the_latest_check_of_the_same_file_counts(self):
        m = self.decide([rec("PASS", when="2026-12-10T10:00:00+00:00"), rec("FAIL")])
        self.assertEqual(m.tone, "bad")
        self.assertIn("failed its check on 12 Dec", m.tag)
        self.assertIn("another copy", m.note)

    def test_a_threat_found_counts_as_failed(self):
        self.assertEqual(self.decide([rec("THREAT FOUND")]).tone, "bad")

    def test_same_name_but_different_file_is_amber(self):
        m = self.decide([rec(sha="b" * 64)])
        self.assertEqual(m.tone, "warn")
        self.assertIn("different from the copy you checked on 12 Dec", m.tag)
        self.assertIn("Run Check", m.note)

    def test_never_seen_says_nothing(self):
        self.assertIsNone(self.decide([rec(sha="b" * 64, name="other.zip.age")]))
        self.assertIsNone(self.decide([]))

    def test_log_off_or_expired_says_nothing(self):
        self.assertIsNone(self.decide([rec()], days=0))
        self.assertIsNone(self.decide([rec(when="2020-01-01T00:00:00+00:00")], days=30))

    def test_other_year_shows_the_year(self):
        from vinezip.app import start_match
        self.assertEqual(start_match.when(rec(when="2025-03-04T12:00:00+00:00"), now=NOW), "4 Mar 2025")
        self.assertEqual(start_match.when({}, now=NOW), "an earlier date")

    def test_worth_checking_only_with_something_to_compare(self):
        from vinezip.app import start_match
        self.assertFalse(start_match.worth_checking([], None))
        self.assertFalse(start_match.worth_checking([rec()], 0))
        self.assertFalse(start_match.worth_checking([rec(sha=None)], None))
        self.assertTrue(start_match.worth_checking([rec()], None))


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class OnTheStartScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_home = os.environ.get("VINEZIP_HOME")
        os.environ["VINEZIP_HOME"] = str(self.root / "home")
        from vinezip import settings
        st = settings.load()
        settings.set_value(st, "welcome", "done")
        settings.save(st)
        self.age = self.root / NAME  # not a real backup: only its first line and its fingerprint matter here
        self.age.write_bytes(b"age-encryption.org/v1\n-> X25519 abc\n--- def\n" + os.urandom(256))
        self.sha = hashlib.sha256(self.age.read_bytes()).hexdigest()
        from vinezip.app.main import build_app
        self.app, self.win = build_app(["test"])
        self.win.set_mode("backups")

    def tearDown(self):
        dispose_window(self.win)
        if self.old_home is None:
            os.environ.pop("VINEZIP_HOME", None)
        else:
            os.environ["VINEZIP_HOME"] = self.old_home
        self.tmp.cleanup()

    def tags(self):
        from vinezip.app.widgets import Tag
        return [t.text() for t in self.win.start.findChildren(Tag)]

    def pick_and_wait(self):
        start = self.win.start
        start.pick_path(self.age)
        self.assertEqual(start.state.picked.kind, "age")
        end = time.monotonic() + 10
        while start._match_jobs and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()

    def test_a_checked_backup_says_so(self):
        from vinezip import history
        history.append("verify", NAME, "PASS", self.sha, None, 3)
        self.pick_and_wait()
        self.assertTrue(any(t.startswith("✓ same file you checked on") for t in self.tags()), self.tags())

    def test_a_changed_copy_is_flagged_with_what_to_do(self):
        from vinezip import history
        from PySide6.QtWidgets import QLabel
        history.append("verify", NAME, "PASS", "0" * 64, None, 3)
        self.pick_and_wait()
        self.assertTrue(any(t.startswith("! different from the copy") for t in self.tags()), self.tags())
        notes = [w.text() for w in self.win.start.findChildren(QLabel) if w.objectName() == "MatchNote"]
        self.assertEqual(len(notes), 1)

    def test_nothing_in_history_means_no_pill_and_no_fingerprint(self):
        self.win.start.pick_path(self.age)
        self.assertEqual(self.win.start._match_jobs, [])
        self.assertFalse([t for t in self.tags() if "History" in t or "checked" in t])

    def test_zip_and_unzip_mode_does_not_match(self):
        from vinezip import history
        history.append("verify", NAME, "PASS", self.sha, None, 3)
        self.win.set_mode("files")
        self.win.start.pick_path(self.age)
        self.assertEqual(self.win.start._match_jobs, [])


if __name__ == "__main__":
    unittest.main()
