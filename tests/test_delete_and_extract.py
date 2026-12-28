"""Extract straight into a busy folder like Downloads (an archive with one top folder adds exactly one new folder
there, nothing else touched) and deleting the clean-up files one at a time (delete the zip, keep the key for
another backup). Engine + model tests always run; app tests need PySide6."""
import importlib.util
import os
import time
import unittest
from unittest import mock

from helpers import AgeTestCase, dispose_window, make_tar_gz, make_zip
from vinezip import api, procs, settings
from vinezip.archive import Entry
from vinezip.names import plan_names, top_level

HAVE_QT = importlib.util.find_spec("PySide6") is not None
IN_FOLDER = [("test folder/a.txt", b"a" * 100), ("test folder/sub/b.txt", b"b" * 50)]
LOOSE = [("a.txt", b"a"), ("b.txt", b"b"), ("docs/c.txt", b"c")]


def _entries(names):
    return [Entry(n, "dir" if n.endswith("/") else "file", 0 if n.endswith("/") else 1, None, True) for n in names]


class TopLevel(unittest.TestCase):
    def top(self, names):
        e = _entries(names)
        return top_level(e, plan_names(e))

    def test_one_folder_with_or_without_its_own_entry(self):
        self.assertEqual(self.top(["f/", "f/a", "f/b/c"]).folder, "f")
        self.assertEqual(self.top(["f/a", "f/b/c"]).folder, "f")
        self.assertEqual(self.top(["./f/a"]).folder, "f")  # tar's leading ./ isn't a folder

    def test_loose_items_or_a_lone_file_are_not_one_folder(self):
        self.assertEqual((self.top(["a", "b", "d/c"]).folder, self.top(["a", "b", "d/c"]).items), (None, 3))
        self.assertIsNone(self.top(["only.txt"]).folder)
        self.assertIsNone(self.top(["f/a", "F/b"]).folder)  # case-collision renamed: two folders on disk


class EngineInto(AgeTestCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.dl = self.root / "Downloads"
        self.dl.mkdir()
        (self.dl / "other.pdf").write_bytes(b"x")

    def test_into_top_gives_the_layout_of_extracting_in_place(self):
        for fmt, make in (("zip", make_zip), ("tar.gz", make_tar_gz)):
            with self.subTest(fmt):
                src = make(self.root / f"test folder.{fmt}", IN_FOLDER)
                to = self.dl / f"test folder {fmt}"
                res = api.extract(src, to, self.key, into_top=True)
                self.assertTrue(res.passed, res.outcome.fatal if res.outcome else res.problem)
                self.assertEqual(res.outcome.stripped_top, "test folder")
                self.assertEqual((to / "a.txt").read_bytes(), b"a" * 100)
                self.assertTrue((to / "sub" / "b.txt").is_file())
                self.assertFalse((to / "test folder").exists())
                self.assertEqual(res.outcome.extract.files_verified, 2)

    def test_into_top_leaves_loose_files_as_they_are(self):
        res = api.extract(make_zip(self.root / "l.zip", LOOSE), self.dl / "l", self.key, into_top=True)
        self.assertTrue(res.passed)
        self.assertIsNone(res.outcome.stripped_top)
        self.assertTrue((self.dl / "l" / "docs" / "c.txt").is_file())

    def test_still_refuses_a_folder_with_things_in_it(self):
        res = api.extract(make_zip(self.root / "t.zip", IN_FOLDER), self.dl, self.key, into_top=True)
        self.assertIsNotNone(res.problem)
        self.assertEqual(sorted(p.name for p in self.dl.iterdir()), ["other.pdf"])

    def test_an_escaping_name_still_fails_and_writes_nothing_outside(self):
        src = make_zip(self.root / "t.zip", [*IN_FOLDER, ("../evil.txt", b"x")])
        res = api.extract(src, self.dl / "test folder", self.key, into_top=True)
        self.assertEqual(res.verdict, "FAIL")
        self.assertFalse((self.dl / "evil.txt").exists())
        self.assertFalse((self.root / "evil.txt").exists())

    def test_archive_top_reads_only_unencrypted_archives(self):
        self.assertEqual(api.archive_top(make_zip(self.root / "t.zip", IN_FOLDER)).folder, "test folder")
        self.assertEqual(api.archive_top(make_zip(self.root / "l.zip", LOOSE)).items, 3)
        age = api.encrypt(make_zip(self.root / "e.zip", IN_FOLDER), self.key).age_file
        self.assertIsNone(api.archive_top(age))


class StartModelInto(AgeTestCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from vinezip.app import start_model as sm
        self.sm = sm
        self.dl = self.root / "Downloads"
        self.dl.mkdir()
        (self.dl / "other.pdf").write_bytes(b"x")

    def extract_state(self, path):
        sm = self.sm
        return sm.choose_action(sm.pick(sm.StartState(), sm.inspect(path), "full"), sm.RESTORE)

    def test_one_folder_goes_next_to_the_zip_as_one_new_folder(self):
        s = self.extract_state(make_zip(self.dl / "test folder.zip", IN_FOLDER))
        self.assertEqual((s.restore_to, s.into_top), (self.dl / "test folder", True))
        self.assertEqual(self.sm.go_button(s), ("Unzip + check", True))

    def test_a_taken_name_falls_back_to_a_numbered_folder(self):
        (self.dl / "test folder").mkdir()  # even empty: "into" always makes a new folder
        s = self.extract_state(make_zip(self.dl / "t.zip", IN_FOLDER))
        self.assertEqual((s.restore_to, s.into_top), (self.dl / "test folder (2)", True))

    def test_loose_files_get_their_own_folder_as_before(self):
        s = self.extract_state(make_zip(self.dl / "loose.zip", LOOSE))
        self.assertEqual((s.restore_to, s.into_top), (self.dl / "loose", False))

    def test_choosing_a_busy_folder_works_only_for_one_top_folder(self):
        sm = self.sm
        s = sm.choose_restore_folder(self.extract_state(make_zip(self.root / "t.zip", IN_FOLDER)), self.dl)
        self.assertEqual((s.restore_to, s.into_top, s.restore_problem), (self.dl / "test folder", True, None))
        s = sm.choose_restore_folder(self.extract_state(make_zip(self.root / "l.zip", LOOSE)), self.dl)
        self.assertIsNone(s.restore_to)
        self.assertIn("isn't empty", s.restore_problem)
        empty = self.root / "empty"
        empty.mkdir()
        s = sm.choose_restore_folder(self.extract_state(make_zip(self.root / "t2.zip", IN_FOLDER)), empty)
        self.assertEqual((s.restore_to, s.into_top), (empty, False))  # a new/empty folder is used as it is

    def test_result_says_nothing_else_was_touched(self):
        from vinezip.app import result_model as rv
        res = api.extract(make_zip(self.root / "t.zip", IN_FOLDER), self.dl / "test folder", self.key,
                          into_top=True)
        v = rv.build(res)
        self.assertEqual(v.restored_to, self.dl / "test folder")
        self.assertEqual(v.restored_note, "One new folder in Downloads - nothing else there was touched.")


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

    def texts(self, widget):
        from PySide6.QtWidgets import QLabel
        return [lb.text().replace("​", "") for lb in widget.findChildren(QLabel)]

    def test_start_shows_downloads_and_the_one_new_folder_without_a_fingerprint_tag(self):
        from vinezip.app import start_model as sm
        start = self.win.start
        start.pick_path(make_zip(self.root / "test folder.zip", IN_FOLDER))
        start.choose(sm.RESTORE)
        self.spin()
        texts = self.texts(start)
        self.assertIn(str(self.root), texts)
        self.assertTrue(any(t.startswith("Creates one new folder here: test folder.") for t in texts), texts)
        self.assertNotIn("no fingerprint file", texts)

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

    def test_the_zip_and_the_key_are_separate_steps_that_tick_on_their_own(self):
        self.keep_a_key_copy()
        src = make_zip(self.root / "b.zip", IN_FOLDER)
        rs = self.encrypt_to_result(src)
        zip_offer, key_offer = rs.offers["original"], rs.offers["key"]
        self.assertEqual((zip_offer.delete_button.text(), zip_offer.keep_button.text()), ("Delete b.zip", "Keep it"))
        self.assertEqual((key_offer.delete_button.text(), key_offer.keep_button.text()),
                         ("Delete key.txt", "Keep the key"))
        self.assertEqual([n.property("state") for n in rs.steps], ["now", "todo", "todo"])  # upload is first
        zip_offer.delete_button.click()
        self.spin(0.05)
        self.assertFalse(src.exists())
        self.assertTrue(self.key.exists())  # the key is its own decision
        self.assertIn("Deleted ✓", self.texts(zip_offer))
        self.assertEqual([n.property("state") for n in rs.steps], ["now", "done", "todo"])
        key_offer.keep_button.click()
        self.spin(0.05)
        self.assertTrue(self.key.exists())
        self.assertEqual([n.property("state") for n in rs.steps], ["now", "done", "done"])
        self.assertIn("kept - delete it when you've finished your other backups", self.texts(key_offer))

    def test_by_default_the_key_is_shown_but_only_goes_with_its_own_button(self):
        from PySide6.QtWidgets import QPushButton
        src = make_zip(self.root / "b.zip", IN_FOLDER)
        rs = self.encrypt_to_result(src)
        key_offer = rs.offers["key"]
        self.assertTrue(any("only if you keep another copy" in t for t in self.texts(key_offer)),
                        self.texts(key_offer))
        self.assertIsNone(key_offer.delete_button)  # no all-at-once button for the key
        self.assertEqual(rs.offers["original"].delete_button.text(), "Delete b.zip")
        rs.offers["original"].delete_button.click()
        self.spin(0.05)
        self.assertFalse(src.exists())
        self.assertTrue(self.key.exists())
        self.assertEqual(rs.steps[1].property("state"), "done")
        self.assertNotEqual(rs.steps[2].property("state"), "done")  # the key still needs a decision
        own = [b for b in key_offer.findChildren(QPushButton) if b.accessibleName() == "Delete key.txt"]
        self.assertEqual([b.text() for b in own], ["Delete the key…"])  # next to Keep, and it asks first
        with mock.patch("vinezip.app.cleanup_offer.confirm_key_delete", return_value=False) as ask:
            own[0].click()  # "Keep it" in the confirmation: nothing happens
            self.spin(0.05)
        ask.assert_called_once()
        self.assertTrue(self.key.exists())
        with mock.patch("vinezip.app.cleanup_offer.confirm_key_delete", return_value=True):
            own[0].click()
            self.spin(0.05)
        self.assertFalse(self.key.exists())
        self.assertEqual(rs.steps[2].property("state"), "done")

    def test_always_delete_skips_the_key_unless_you_keep_another_copy(self):
        from vinezip import settings
        s = settings.load()
        s.after_pass = "always"
        settings.save(s)
        src = make_zip(self.root / "b.zip", IN_FOLDER)
        rs = self.encrypt_to_result(src)
        self.assertFalse(src.exists())
        self.assertTrue(self.key.exists())
        self.assertEqual([n.property("state") for n in rs.steps[1:]], ["done", "done"])
        self.assertIn("key", rs.offers)  # still offered, with its own button

    def test_keep_also_settles_each_step(self):
        rs = self.encrypt_to_result(make_zip(self.root / "b.zip", IN_FOLDER))
        rs.offers["original"].keep_button.click()
        rs.offers["key"].keep_button.click()
        self.spin(0.05)
        self.assertTrue(self.key.exists() and (self.root / "b.zip").exists())
        self.assertEqual([n.property("state") for n in rs.steps[1:]], ["done", "done"])


if __name__ == "__main__":
    unittest.main()
