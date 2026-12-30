"""Zip & Unzip mode (step 1): the Backups | Zip & Unzip switch, "What's inside" read from the archive's listing before
anything is written, and the "Open vinezip in" setting. Engine + model tests always run; app tests need PySide6."""
import importlib.util
import os
import time
import unittest
import zipfile

from helpers import AgeTestCase, dispose_window, make_tar_gz, make_zip
from vinezip import peek as pk
from vinezip import settings

HAVE_QT = importlib.util.find_spec("PySide6") is not None
PHOTOS = [("photos/beach/1.jpg", b"j" * 300), ("photos/beach/2.jpg", b"j" * 300), ("photos/notes.txt", b"n")]


class RiskByName(unittest.TestCase):
    def test_programs_scripts_shortcuts_and_macros(self):
        self.assertIn("program", pk.risk_of("setup.exe"))
        self.assertIn("script", pk.risk_of("run.PS1"))
        self.assertIn("script", pk.risk_of("logo.svg"))  # SVGs can carry code
        self.assertIn("shortcut", pk.risk_of("photo.lnk"))
        self.assertIn("macros", pk.risk_of("budget.xlsm"))

    def test_disk_images_installers_add_ins_and_libraries(self):
        for name, word in (("a.iso", "disk image"), ("a.vhdx", "disk image"), ("a.msix", "program"),
                           ("a.xll", "program"), ("a.chm", "script"), ("a.py", "script"), ("a.xlsb", "macros"),
                           ("a.library-ms", "shortcut"), ("a.dll", "program library"), ("libz.so.1", "program library")):
            self.assertIn(word, pk.risk_of(name) or "", name)
        self.assertEqual(pk.risk_of("scan.pdf.iso"), "a disk image with a fake .pdf in its name")

    def test_fake_document_names(self):
        self.assertEqual(pk.risk_of("invoice.pdf.exe"), "a program with a fake .pdf in its name")
        self.assertEqual(pk.risk_of("IMG_1.jpg  .scr"), "a program with a fake .jpg in its name")
        self.assertEqual(pk.risk_of("song.mp3.exe. "), "a program with a fake .mp3 in its name")  # trailing dot/space

    def test_ordinary_files_are_not_flagged(self):
        for name in ("photo.jpg", "report.pdf", "notes.txt", "data.csv", "README", "archive.tar.gz", "my.exe.txt"):
            self.assertIsNone(pk.risk_of(name), name)


class PeekArchive(AgeTestCase, unittest.TestCase):
    def test_counts_tree_and_top_folder(self):
        for make, ext in ((make_zip, "zip"), (make_tar_gz, "tar.gz")):
            with self.subTest(ext):
                p = pk.peek(make(self.root / f"photos.{ext}", PHOTOS))
                self.assertEqual((p.files, p.unpacked, p.findings), (3, 601, 0))
                self.assertEqual(p.top.folder, "photos")
                self.assertEqual(p.tree, ["photos/", "  beach/  (2 files)", "  notes.txt"])

    def test_flags_programs_escapes_and_a_mac_app_once(self):
        src = make_zip(self.root / "mixed.zip", [("docs/invoice.pdf.exe", b"MZ"), ("../evil.txt", b"x"),
                                                 ("Tool.app/Contents/MacOS/tool", b"x"),
                                                 ("Tool.app/Contents/Info.plist", b"x"), ("ok.txt", b"x")])
        p = pk.peek(src)
        self.assertEqual(p.escapes, ["../evil.txt"])
        self.assertEqual([(r.name, r.why) for r in p.risky],
                         [("docs/invoice.pdf.exe", "a program with a fake .pdf in its name"),
                          ("Tool.app", "a Mac program - it runs when opened")])
        self.assertEqual(p.findings, 3)

    def test_ordinary_code_files_are_one_finding_and_a_reversed_name_is_one(self):
        p = pk.peek(make_zip(self.root / "app.zip", [("app/a.dll", b"x"), ("app/b.dll", b"x"), ("app/one.py", b"x"),
                                                     ("app/photo\u202eexe.jpg", b"x")]))
        self.assertEqual([(r.name, r.count, r.runs) for r in p.risky],
                         [("app/photo\u202eexe.jpg", 1, False), ("2 program libraries", 2, True), ("app/one.py", 1, True)])
        from vinezip.app.inside_model import describe
        d = describe(p)
        self.assertIn("app/photo[U+202E]exe.jpg", [name for name, _ in d.findings])
        self.assertIn(("warn", "3 files that can run code"), d.checks)

    def test_zip_bomb_pattern_from_declared_sizes(self):
        src = self.root / "bomb.zip"
        with zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("zeros.bin", b"\0" * (pk.BOMB_MIN_BYTES + 1))  # ~1 MB packed: ratio ~1000x
        p = pk.peek(src)
        self.assertTrue(p.bomb)
        self.assertEqual(p.findings, 1)

    def test_not_an_archive_or_a_big_tar_gz_gives_none(self):
        junk = self.root / "x.zip"
        junk.write_bytes(b"not a zip")
        self.assertIsNone(pk.peek(junk))
        tgz = make_tar_gz(self.root / "t.tar.gz", PHOTOS)
        from unittest import mock
        with mock.patch.dict("vinezip.archive.LISTING_CAP", {"tar.gz": 10}):
            self.assertIsNone(pk.peek(tgz))


class InsideText(AgeTestCase, unittest.TestCase):
    def test_clean_archive_is_one_closed_line(self):
        from vinezip.app.inside_model import describe
        d = describe(pk.peek(make_zip(self.root / "photos.zip", PHOTOS)))
        self.assertEqual(d.summary, "What's inside · 3 files · 601 bytes · nothing odd")
        self.assertFalse(d.needs_look)
        self.assertEqual([t for t, _ in d.checks], ["ok"] * 4)
        self.assertNotIn("safe", " ".join(text for _, text in d.checks).lower())  # never promises "safe"

    def test_findings_open_it_and_are_listed(self):
        from vinezip.app.inside_model import describe
        d = describe(pk.peek(make_zip(self.root / "d.zip", [("invoice.pdf.exe", b"MZ"), ("a.txt", b"a")])))
        self.assertTrue(d.needs_look)
        self.assertIn("1 thing to look at", d.summary)
        self.assertEqual(d.findings[0][0], "invoice.pdf.exe")
        self.assertIn("fake .pdf", d.findings[0][1])
        self.assertIn(("warn", "1 file that can run code"), d.checks)


class ModeModel(AgeTestCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from vinezip.app import start_model as sm
        self.sm = sm

    def files_state(self, path):
        sm = self.sm
        return sm.pick(sm.StartState(mode=sm.FILES), sm.inspect(path), "full")

    def test_a_zip_is_ready_to_unzip_with_no_key(self):
        sm = self.sm
        s = self.files_state(make_zip(self.root / "photos.zip", PHOTOS))
        self.assertEqual(s.action, sm.RESTORE)
        self.assertEqual(s.restore_to, self.root / "photos")
        self.assertFalse(sm.needs_key(s))
        self.assertEqual(sm.go_button(s), ("Unzip + check", True))
        self.assertEqual(sm.sections(s), [("file", "What to unzip", False), ("where", "Where to", False)])
        self.assertEqual(sm.summary(s), f"Unzips into {self.root.name}{os.sep}photos, then checks every file.")
        self.assertIsNotNone(s.picked.peek)

    def test_an_age_file_is_not_unzipped_here(self):
        sm = self.sm
        age = self.root / "b.zip.age"
        age.write_bytes(b"age-encryption.org/v1\n-> X25519 x\n")
        s = self.files_state(age)
        self.assertIn("it belongs in Backups", sm.file_problem(s.picked, s.action, s.mode).title)
        self.assertEqual(sm.go_button(s), ("Switch to Backups", True))  # the big button takes it there
        self.assertTrue(sm.go_switches_mode(s))
        self.assertEqual(sm.sections(s), [("file", "What you picked", False)])
        self.assertIsNone(s.action)

    def test_switching_mode_keeps_the_file_and_starts_its_choices_over(self):
        sm = self.sm
        s = self.files_state(make_zip(self.root / "photos.zip", PHOTOS))
        b = sm.set_mode(s, sm.BACKUPS, "full")
        self.assertEqual((b.picked, b.action, b.restore_to), (s.picked, sm.ENCRYPT, None))  # a zip in Backups
        self.assertEqual(sm.set_mode(b, sm.FILES, "full").action, sm.RESTORE)

    def test_a_zip_in_backups_mode_gets_encrypted(self):
        sm = self.sm
        s = sm.pick(sm.StartState(), sm.inspect(make_zip(self.root / "b.zip", PHOTOS)), "full")
        self.assertEqual(s.action, sm.ENCRYPT)


class OpeningModeSetting(AgeTestCase, unittest.TestCase):
    def test_last_used_by_default_and_fixed_choices(self):
        st = settings.load()
        self.assertEqual((st.start_mode, st.last_mode, st.opening_mode), ("last", "backups", "backups"))
        st.last_mode = "files"
        self.assertEqual(st.opening_mode, "files")
        self.assertIsNone(settings.set_value(st, "start_mode", "backups"))
        self.assertEqual(st.opening_mode, "backups")
        self.assertIsNotNone(settings.set_value(st, "start_mode", "unzip"))  # not on the allow-list

    def test_cli_settings_list_explains_the_new_keys(self):
        code, out = self.run_cli("settings")
        self.assertEqual(code, 0)
        self.assertIn("start_mode", out)
        self.assertIn("last_mode", out)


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
        self.open_app()

    def open_app(self):
        from vinezip.app.main import build_app
        self.app, self.win = build_app(["test"])
        self.win.show()

    def tearDown(self):
        dispose_window(self.win)
        super().tearDown()

    def spin(self, seconds=0.2):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def texts(self, widget):
        from PySide6.QtWidgets import QLabel
        return [lb.text().replace("​", "") for lb in widget.findChildren(QLabel) if lb.isVisible()]

    def test_header_has_the_switch_and_pages_get_back_instead(self):
        w = self.win
        self.assertEqual(list(w.tabs), ["history", "settings"])
        self.assertTrue(w.mode_switch.isVisible())
        self.assertFalse(w.back_button.isVisible())
        w.show_tab("history")
        self.assertFalse(w.mode_switch.isVisible())
        self.assertTrue(w.back_button.isVisible())
        w.back_button.click()
        self.assertIs(w.stack.currentWidget(), w.start)
        self.assertTrue(w.mode_switch.isVisible())

    def test_each_mode_has_its_own_tiles_and_a_link_to_the_other(self):
        start = self.win.start
        self.assertFalse(start.empty_section.isHidden())
        self.assertTrue(start.files_empty_section.isHidden())
        self.win.mode_switch.buttons["files"].click()
        self.assertTrue(start.empty_section.isHidden())
        self.assertFalse(start.files_empty_section.isHidden())
        self.assertEqual((start.files_empty.file_button.text(), start.files_empty.folder_button.text()),
                         ("Choose a file to unzip…", "Choose a folder…"))
        self.assertTrue(start.go.isHidden())
        start.to_backups.link.click()
        self.assertEqual(start.state.mode, "backups")
        start.to_files.link.click()
        self.assertEqual(start.state.mode, "files")

    def test_unzip_mode_shows_whats_inside_and_no_key(self):
        w = self.win
        w.mode_switch.buttons["files"].click()
        self.spin()
        start = w.start
        self.assertIn("Unzip or zip, and check every file.", self.texts(start))
        start.pick_path(make_zip(self.root / "photos.zip", PHOTOS))
        self.spin()
        self.assertFalse(start.key_section.isVisible())
        self.assertFalse(start.action_section.isVisible())
        self.assertTrue(start.folder_section.isVisible())
        self.assertEqual((start.go.text(), start.go.isEnabled()), ("Unzip + check", True))
        card = start.inside_card
        self.assertFalse(card.body.isVisible())  # nothing odd: collapsed to one line
        self.assertIn("nothing odd", card.toggle.text())
        card.toggle.click()
        self.spin(0.05)
        self.assertTrue(card.body.isVisible())
        start.render()  # e.g. the folder was changed: the user's choice stays
        self.assertFalse(start.inside_card.body.isHidden())

    def test_findings_open_the_card_by_themselves(self):
        self.win.set_mode("files")
        self.win.start.pick_path(make_zip(self.root / "d.zip", [("invoice.pdf.exe", b"MZ")]))
        self.spin()
        card = self.win.start.inside_card
        self.assertTrue(card.body.isVisible())
        self.assertIn("invoice.pdf.exe", self.texts(card))

    def test_age_in_unzip_mode_offers_switch_to_backups(self):
        age = self.root / "b.zip.age"
        age.write_bytes(b"age-encryption.org/v1\n-> X25519 x\n")
        self.win.set_mode("files")
        self.win.start.pick_path(age)
        self.spin()
        self.assertIn("This is an encrypted backup - it belongs in Backups.", self.texts(self.win.start))
        self.assertEqual(self.win.start.go.text(), "Switch to Backups")
        self.win.start.go.click()
        self.spin()
        self.assertEqual(self.win.start.state.mode, "backups")
        self.assertEqual(self.win.start.state.picked.path, age)
        self.assertTrue(self.win.mode_switch.buttons["backups"].isChecked())

    def test_unzip_runs_and_passes(self):
        self.win.set_mode("files")
        self.win.start.pick_path(make_zip(self.root / "photos.zip", PHOTOS))
        self.win._start_requested(self.win.start.state)
        deadline = time.monotonic() + 30
        while self.win.stack.currentWidget() is not self.win.result_screen and time.monotonic() < deadline:
            self.spin(0.05)
        self.assertIs(self.win.stack.currentWidget(), self.win.result_screen)
        self.assertEqual((self.root / "photos" / "notes.txt").read_bytes(), b"n")
        self.assertIn("PASS", self.texts(self.win.result_screen))
        from PySide6.QtWidgets import QPushButton
        texts = [b.text() for b in self.win.result_screen.findChildren(QPushButton)]
        self.assertIn("Unzip another", texts)
        self.assertNotIn("Start another backup", texts)

    def test_history_tab_has_a_clock_and_its_count_in_a_pill(self):
        from vinezip import api
        tab = self.win.tabs["history"]
        self.assertFalse(tab.icon().isNull())
        self.assertEqual((tab.count, tab.text().strip()), (0, "History"))
        narrow = tab.sizeHint().width()
        api.log_run(api.verify(self.age_encrypt(make_zip(self.root / "b.zip", PHOTOS)), self.key), settings.load())
        self.win.show_tab("history")
        self.assertEqual((tab.count, tab.text().strip()), (1, "History"))  # the number is drawn, not in the text
        self.assertGreater(tab.sizeHint().width(), narrow)  # room made for the pill: nothing clips
        self.assertEqual(tab.accessibleName(), "History, 1 check")

    def test_mode_is_remembered_unless_a_fixed_one_is_chosen(self):
        self.win.set_mode("files")
        self.assertEqual(settings.load().last_mode, "files")
        dispose_window(self.win)
        self.open_app()
        self.assertEqual(self.win.start.state.mode, "files")
        self.assertTrue(self.win.mode_switch.buttons["files"].isChecked())
        st = settings.load()
        settings.set_value(st, "start_mode", "backups")
        settings.save(st)
        dispose_window(self.win)
        self.open_app()
        self.assertEqual(self.win.start.state.mode, "backups")
