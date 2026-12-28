"""Start screen rules (pure Python, runs everywhere) and a headless smoke test of the real window
(skipped when PySide6 isn't installed - the command line never needs it)."""
import importlib.util
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from helpers import dispose_window
from vinezip.app import start_model as sm

HAVE_QT = importlib.util.find_spec("PySide6") is not None


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.zip = self.root / "backup.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("a.txt", "a")
        self.age = self.root / "backup.tar.gz.age"
        self.age.write_bytes(b"age-encryption.org/v1\n-> X25519 stub\n")
        self.pdf = self.root / "photo.pdf"
        self.pdf.write_bytes(b"%PDF-1.4")
        self.folder = self.root / "notes"
        (self.folder / "sub").mkdir(parents=True)
        (self.folder / "sub" / "n.md").write_text("hello")
        self.key = self.root / "key.txt"
        self.key.write_text("not a real key - only its existence is checked")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)


class Inspect(Fixture):
    def test_kinds_are_judged_by_content(self):
        self.assertEqual(sm.inspect(self.zip).kind, "plain")
        self.assertEqual((sm.inspect(self.age).kind, sm.inspect(self.age).fmt), ("age", "tar.gz"))
        self.assertEqual(sm.inspect(self.pdf).kind, "single")  # any plain file: Backups encrypts it as it is
        renamed = self.root / "sneaky.zip"
        renamed.write_bytes(b"%PDF-1.4")
        self.assertEqual(sm.inspect(renamed).kind, "unknown")  # a name alone doesn't make a backup
        self.assertEqual(sm.inspect(self.folder).kind, "folder")

    def test_sidecar_and_existing_output_are_noticed(self):
        self.assertEqual(sm.inspect(self.zip).sidecar, "none")
        (self.root / "backup.zip.sha256").write_text("a" * 64 + "  backup.zip\n")
        self.assertEqual(sm.inspect(self.zip).sidecar, "found")
        self.assertFalse(sm.inspect(self.zip).output_exists)
        (self.root / "backup.zip.age").write_bytes(b"x")
        self.assertTrue(sm.inspect(self.zip).output_exists)

    def test_folder_scan_counts_files(self):
        p = sm.scan_folder(sm.inspect(self.folder))
        self.assertEqual((p.files, p.size), (1, 5))


class Rules(Fixture):
    def state(self, path, check="full"):
        return sm.pick(sm.with_key(sm.StartState(), self.key), sm.inspect(path), check)

    def test_the_likely_job_is_already_chosen(self):
        """An .age starts on Check (keeps nothing); a zip or folder in Backups has one job: Encrypt."""
        self.assertEqual(self.state(self.age).action, sm.VERIFY)
        self.assertEqual(self.state(self.zip).action, sm.ENCRYPT)
        self.assertEqual(self.state(self.folder).action, sm.ENCRYPT)
        self.assertEqual(self.state(self.pdf).action, sm.ENCRYPT)  # any single file gets encrypted too
        self.assertEqual(sm.go_button(self.state(self.age)), ("Check backup", True))

    def test_actions_allowed_per_kind(self):
        zp, ag, fo = sm.inspect(self.zip), sm.inspect(self.age), sm.inspect(self.folder)
        self.assertEqual([sm.allowed(a, zp)[0] for a in sm.ACTIONS], [True, False, True])  # plain: extract ok
        self.assertIn("Encrypt + check already checks", sm.allowed(sm.VERIFY, zp)[1])
        self.assertEqual([sm.allowed(a, ag)[0] for a in sm.ACTIONS], [False, True, True])
        self.assertEqual(sm.AGE_CARDS, (sm.VERIFY, sm.QUICK, sm.RESTORE))  # never Encrypt for an .age
        self.assertEqual(sm.allowed(sm.VERIFY, fo), (False, "Folders get encrypted first"))
        self.assertEqual(sm.choose_action(self.state(self.age), sm.ENCRYPT).action, sm.VERIFY)  # refused, stays

    def test_ready_paths(self):
        s = sm.choose_action(self.state(self.zip), sm.ENCRYPT)
        self.assertEqual(sm.go_button(s), ("Encrypt + check", True))
        s = sm.choose_action(self.state(self.folder), sm.ENCRYPT)
        self.assertEqual(sm.go_button(s), ("Encrypt folder + check", True))
        s = sm.choose_action(self.state(self.age, check="quick"), sm.VERIFY)
        self.assertEqual(sm.go_button(s), ("Quick check", True))

    def test_ask_each_time_means_full_with_quick_one_click_away(self):
        s = self.state(self.age, check="ask")
        self.assertFalse(s.quick)
        self.assertEqual(sm.go_button(s), ("Check backup", True))
        self.assertEqual(sm.go_button(sm.replace(s, quick=True)), ("Quick check", True))
        self.assertTrue(self.state(self.age, check="quick").quick)

    def test_extract_suggests_a_new_folder_and_needs_it_empty(self):
        s = sm.choose_action(self.state(self.age), sm.RESTORE)
        self.assertEqual(s.restore_to, self.root / "backup")  # backup.tar.gz.age -> backup, next to it
        self.assertEqual(sm.go_button(s), ("Restore backup", True))
        self.assertIn(f"Restores into {self.root.name}{os.sep}backup and checks", sm.summary(s))
        (self.root / "backup").mkdir()
        (self.root / "backup" / "x").write_text("taken")
        self.assertEqual(sm.choose_action(self.state(self.age), sm.RESTORE).restore_to, self.root / "backup (2)")
        busy = sm.choose_restore_folder(s, self.folder)
        self.assertIsNone(busy.restore_to)
        self.assertIn("isn't empty", busy.restore_problem)
        empty = self.root / "out"
        empty.mkdir()
        self.assertEqual(sm.go_button(sm.choose_restore_folder(s, empty)), ("Restore backup", True))

    def test_extracting_a_plain_archive_needs_no_key(self):
        s = sm.with_key(sm.choose_action(self.state(self.zip), sm.RESTORE), self.root / "nope.txt")
        self.assertFalse(sm.needs_key(s))
        self.assertEqual(sm.go_button(s), ("Unzip + check", True))  # no key file, still ready
        self.assertEqual([t for _, t, _ in sm.sections(s)], ["Your backup", "Restore into"])  # no key part
        # an .age file still needs the key: the big button picks it
        s2 = sm.with_key(sm.choose_action(self.state(self.age), sm.RESTORE), self.root / "nope.txt")
        self.assertEqual(sm.go_button(s2), ("Choose key file…", True))
        self.assertTrue(sm.go_adds_key(s2))

    def test_missing_key_blocks_start(self):
        s = sm.with_key(self.state(self.zip), self.root / "nope.txt")
        self.assertEqual(sm.go_button(s), ("Choose key file…", True))  # opens the key picker, never runs
        self.assertTrue(sm.go_adds_key(s))
        self.assertFalse(sm.go_adds_key(self.state(self.zip)))
        # the key comes right after the file, and it's the one part marked "needs you"
        self.assertEqual(sm.sections(s), [("file", "What to encrypt", False), ("key", "Your key", True),
                                          ("plan", "What happens", False)])
        self.assertEqual(sm.missing(s), "key")

    def test_existing_encrypted_copy_blocks_encrypt(self):
        (self.root / "backup.zip.age").write_bytes(b"x")
        s = sm.choose_action(self.state(self.zip), sm.ENCRYPT)
        self.assertEqual(sm.file_problem(s.picked, s.action).title, "An encrypted copy already exists.")
        self.assertEqual(sm.go_button(s), ("Already encrypted", False))

    def test_single_file_gets_encrypt_and_a_plan(self):
        s = self.state(self.pdf)
        self.assertIsNone(sm.file_problem(s.picked, s.action))
        self.assertEqual([sm.allowed(a, s.picked)[0] for a in sm.ACTIONS][0], True)
        self.assertEqual(sm.sections(s)[0], ("file", "What to encrypt", False))
        self.assertIn("comes back identical to", sm.plan(s)[1])
        self.assertEqual(sm.go_button(s), ("Encrypt + check", True))
        files = sm.set_mode(s, sm.FILES, "full")  # nothing to unzip: the big button takes it to Backups
        self.assertEqual(sm.file_problem(files.picked, files.action, sm.FILES).title,
                         "This isn't a zip, so there's nothing to unzip.")
        self.assertEqual(sm.go_button(files), ("Encrypt it in Backups", True))
        self.assertTrue(sm.go_switches_mode(files))
        self.assertIsNone(sm.missing(files))

    def test_saving_the_archive_itself(self):
        s = sm.choose_action(self.state(self.age), sm.RESTORE)
        self.assertTrue(s.unpack and sm.can_keep_archive(s))
        saving = sm.set_unpack(s, False)
        self.assertEqual(saving.restore_to, self.age.parent)  # next to the backup, which isn't empty: fine
        self.assertEqual(sm.saved_file(saving), self.age.parent / "backup.tar.gz")
        (self.age.parent / "backup.tar.gz").write_bytes(b"older")
        self.assertEqual(sm.saved_file(saving).name, "backup (2).tar.gz")  # never over a file
        busy = self.root / "busy"
        busy.mkdir()
        (busy / "x.txt").write_text("x")
        self.assertEqual(sm.choose_restore_folder(saving, busy).restore_to, busy)  # any folder works
        self.assertIsNotNone(sm.choose_restore_folder(s, busy).restore_problem)  # unpacking still needs empty
        self.assertEqual(sm.go_button(saving), ("Restore backup", True))
        back = sm.set_unpack(saving, True)
        self.assertTrue(back.unpack)
        self.assertNotEqual(back.restore_to, self.age.parent)  # a new folder again
        self.assertTrue(sm.pick(saving, sm.inspect(self.age), "full").unpack)  # a new pick starts unpacking
        self.assertFalse(sm.can_keep_archive(self.state(self.zip)))  # Encrypt: nothing to save

    def test_unknown_file_has_a_problem_and_no_actions(self):
        fake = self.root / "fake.tar.gz"
        fake.write_bytes(b"%PDF-1.4 not a tar")
        s = self.state(fake)
        self.assertIsNotNone(sm.file_problem(s.picked, None))
        self.assertFalse(any(sm.allowed(a, s.picked)[0] for a in sm.ACTIONS))
        self.assertEqual(sm.sections(s), [("file", "Your backup", True)])  # nothing else until it's usable
        self.assertEqual(sm.go_button(s), ("Choose a backup", False))

    def test_steps_and_summary_per_job(self):
        age = self.state(self.age)
        self.assertEqual(sm.sections(age), [("file", "Your backup", False), ("key", "Your key", False),
                                            ("action", "What to do", False)])  # ready: nothing marked
        self.assertIsNone(sm.missing(age))
        restore = sm.choose_action(age, sm.RESTORE)
        self.assertEqual(sm.sections(restore)[-1], ("where", "Restore into", False))
        self.assertEqual(sm.sections(sm.set_unpack(restore, False))[-1], ("where", "Save into", False))
        self.assertEqual(sm.card_chosen(age), sm.VERIFY)
        self.assertEqual(sm.card_chosen(sm.replace(age, quick=True)), sm.QUICK)
        self.assertIn("deletes it all", sm.summary(age))
        self.assertIn("without unpacking", sm.summary(sm.replace(age, quick=True)))
        zp = self.state(self.zip)
        self.assertEqual(sm.summary(zp), "Makes backup.zip.age, then checks it restores.")
        self.assertEqual(len(sm.plan(zp)), 3)
        self.assertIn("backup.zip.age", sm.plan(zp)[0])
        self.assertIn("identical to your folder", sm.plan(self.state(self.folder))[1])
        self.assertEqual(sm.plan(age), [])
        self.assertEqual(sm.sections(sm.StartState()), [])


@unittest.skipUnless(HAVE_QT, "PySide6 not installed (pip install -e .[app])")
class WindowSmoke(Fixture):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def test_window_builds_and_walks_the_start_screen(self):
        with mock.patch.dict(os.environ, {"VINEZIP_HOME": str(self.root / "home")}):
            from vinezip import settings
            st = settings.load()
            settings.set_value(st, "key_dir", str(self.root))
            settings.save(st)
            from vinezip.app.main import build_app
            app, win = build_app(["test"])
            start = win.start
            self.assertEqual(start.go.text(), "Choose a backup")
            start.pick_path(self.zip)
            self.assertEqual(win.windowTitle(), "vinezip · backup.zip")
            self.assertTrue(start.go.isEnabled())  # a zip in Backups: Encrypt, already chosen
            self.assertEqual(start.go.text(), "Encrypt + check")
            self.assertFalse(start.plan_section.isHidden())
            self.assertTrue(start.action_section.isHidden())  # no cards for a zip
            start.pick_path(self.age)
            self.assertEqual(list(start.action_cards), [sm.VERIFY, sm.QUICK, sm.RESTORE])
            self.assertTrue(start.action_cards[sm.VERIFY].isChecked())
            self.assertEqual(start.go.text(), "Check backup")
            self.assertTrue(start.header.isHidden())  # the headline is only for the empty screen
            self.assertFalse(start.key_section.isHidden())
            start.action_cards[sm.QUICK].click()  # its own card now, not a link inside Check
            self.assertEqual(start.go.text(), "Quick check")
            self.assertTrue(start.action_cards[sm.QUICK].isChecked())
            self.assertFalse(start.action_cards[sm.VERIFY].isChecked())
            start.action_cards[sm.VERIFY].click()
            self.assertEqual(start.go.text(), "Check backup")
            self.assertFalse(start.state.quick)
            start.action_cards[sm.RESTORE].click()
            self.assertEqual(start.go.text(), "Restore backup")
            self.assertFalse(start.folder_section.isHidden())
            self.assertEqual(start.unpack_link.link.text(), "Save the .tar.gz instead")
            start.unpack_link.link.click()  # save the archive itself, next to the backup
            self.assertFalse(start.state.unpack)
            self.assertEqual(start.state.restore_to, self.age.parent)
            self.assertEqual(start.headings["where"].title.text(), "Save into")
            self.assertIn("then saves backup.tar.gz in", start.summary.text())
            self.assertEqual(start.unpack_link.link.text(), "Unpack the files instead")
            start.unpack_link.link.click()
            self.assertTrue(start.state.unpack)
            self.assertEqual(start.headings["where"].title.text(), "Restore into")
            start.clear()
            self.assertTrue(start.go.isHidden())  # the empty screen's tiles have their own buttons
            self.assertFalse(start.empty_section.isHidden())
            win.show_tab("history")
            dispose_window(win)

    def test_step_labels_and_age_note(self):
        """"1 Pick a mode" shows only on the empty Start screen; "What's age?" starts closed and opens on click."""
        with mock.patch.dict(os.environ, {"VINEZIP_HOME": str(self.root / "home")}):
            from vinezip import settings
            st = settings.load()
            settings.set_value(st, "key_dir", str(self.root))
            settings.set_value(st, "welcome", "done")
            settings.save(st)
            from vinezip.app.main import build_app
            app, win = build_app(["test"])
            start = win.start
            win.set_mode(sm.BACKUPS)
            self.assertFalse(win.mode_step.isHidden())
            self.assertEqual(win.mode_step.title.text(), "PICK A MODE")
            note = start.age_note
            self.assertTrue(note.body.isHidden())
            self.assertTrue(note.toggle.text().startswith("\u25b8"))
            note.toggle.click()
            self.assertFalse(note.body.isHidden())
            self.assertIn("Expanded", note.toggle.accessibleName())
            note.toggle.click()
            self.assertTrue(note.body.isHidden())
            start.pick_path(self.age)
            self.assertTrue(win.mode_step.isHidden())  # the screen's own "1 Your backup" takes over
            start.clear()
            self.assertFalse(win.mode_step.isHidden())
            win.set_mode(sm.FILES)
            self.assertFalse(win.mode_step.isHidden())
            labels = [w.title.text() for w in start.findChildren(type(win.mode_step))]
            self.assertIn("CHOOSE WHAT TO UNZIP OR ZIP", labels)
            win.show_tab("history")
            self.assertTrue(win.mode_step.isHidden())
            win.show_tab("start")
            self.assertFalse(win.mode_step.isHidden())
            dispose_window(win)

    def test_key_is_noticed_as_soon_as_it_appears(self):
        """Downloading key.txt while the window is in the background must update it without a click."""
        import time
        keys = self.root / "keys"
        keys.mkdir()
        with mock.patch.dict(os.environ, {"VINEZIP_HOME": str(self.root / "home")}):
            from vinezip import settings
            st = settings.load()
            settings.set_value(st, "key_dir", str(keys))
            settings.save(st)
            from vinezip.app.main import build_app
            app, win = build_app(["test"])

            def wait_for(found):
                deadline = time.monotonic() + 5
                while win.start.state.key_found != found and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.02)
                return win.start.state.key_found

            self.assertFalse(win.start.state.key_found)
            partial = keys / "key.txt.crdownload"  # how a browser downloads: a temp name, then a rename
            partial.write_text("stub")
            partial.rename(keys / "key.txt")
            self.assertTrue(wait_for(True))
            (keys / "key.txt").unlink()
            self.assertFalse(wait_for(False))
            dispose_window(win)


if __name__ == "__main__":
    unittest.main()
