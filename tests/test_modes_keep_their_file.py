"""Each mode (Backups, Zip & Unzip) keeps its own picked file and choices while vinezip is open. The header
switch never carries a file across; the links that say so still do."""
import importlib.util
import os
import unittest

from helpers import AgeTestCase, dispose_window, make_zip

HAVE_QT = importlib.util.find_spec("PySide6") is not None


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class ModesKeepTheirFile(AgeTestCase, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def setUp(self):
        super().setUp()
        from vinezip.app import start_model as sm
        from vinezip.app.main import build_app
        self.sm = sm
        self.app, self.win = build_app(["test"])
        self.start = self.win.start
        self.win.set_mode(sm.BACKUPS)
        self.zip = make_zip(self.root / "trip-photos.zip", [("a.txt", b"hello")])
        self.age = self.age_encrypt(make_zip(self.root / "backup-2026-12-08.zip", [("b.txt", b"there")]))

    def tearDown(self):
        dispose_window(self.win)
        super().tearDown()

    def switch(self, mode):
        self.win.mode_switch.buttons[mode].click()

    def picked(self):
        p = self.start.state.picked
        return p.path if p else None

    def test_the_switch_brings_back_what_each_mode_had(self):
        sm = self.sm
        self.start.pick_path(self.age)
        self.start.choose(sm.RESTORE)
        into = self.root / "put-it-here"
        self.start.state = sm.choose_restore_folder(self.start.state, into)
        self.switch(sm.FILES)
        self.assertIsNone(self.picked())  # the .age didn't follow
        self.start.pick_path(self.zip)
        self.switch(sm.BACKUPS)
        s = self.start.state
        self.assertEqual((s.mode, self.picked(), s.action, s.restore_to), (sm.BACKUPS, self.age, sm.RESTORE, into))
        self.switch(sm.FILES)
        self.assertEqual((self.start.state.mode, self.picked()), (sm.FILES, self.zip))

    def test_a_file_deleted_while_you_were_away_is_not_brought_back(self):
        sm = self.sm
        self.start.pick_path(self.age)
        self.switch(sm.FILES)
        self.age.unlink()
        self.switch(sm.BACKUPS)
        self.assertIsNone(self.picked())

    def test_unzip_it_instead_takes_the_zip_along(self):
        sm = self.sm
        self.start.pick_path(self.zip)  # in Backups a zip gets encrypted
        self.start.mode_requested.emit(sm.FILES)  # "Unzip it instead"
        s = self.start.state
        self.assertEqual((s.mode, self.picked(), s.action), (sm.FILES, self.zip, sm.RESTORE))
        self.assertTrue(self.win.mode_switch.buttons[sm.FILES].isChecked())
        self.switch(sm.BACKUPS)  # it moved: Backups is empty again
        self.assertIsNone(self.picked())

    def test_switch_to_backups_takes_the_age_along(self):
        sm = self.sm
        self.switch(sm.FILES)
        self.start.pick_path(self.age)
        self.start.go.click()  # an .age in Zip & Unzip: the big button goes to Backups, file and all
        s = self.start.state
        self.assertEqual((s.mode, self.picked(), s.action), (sm.BACKUPS, self.age, sm.VERIFY))

    def test_one_key_for_both_modes(self):
        sm = self.sm
        key = self.root / "project-x.key"
        key.write_text("not a real key")
        self.switch(sm.FILES)
        self.start.state = sm.with_key(self.start.state, key)
        self.switch(sm.BACKUPS)
        self.assertEqual((self.start.state.key, self.start.state.key_found), (key, True))

    def test_back_to_the_result_keeps_what_you_picked_meanwhile(self):
        sm = self.sm
        self.win._result_mode = sm.BACKUPS  # as after a finished Backups run, left by the switch
        self.switch(sm.FILES)
        self.start.pick_path(self.zip)
        self.win._back_to_result()
        self.assertIsNone(self.picked())  # Backups: nothing was picked there
        self.switch(sm.FILES)
        self.assertEqual(self.picked(), self.zip)


if __name__ == "__main__":
    unittest.main()
