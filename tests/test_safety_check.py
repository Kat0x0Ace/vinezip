"""Step 2: the Safety check after unzipping a plain archive, the "downloaded" mark, and zip-bomb refusal.
Synthetic files only: a fake program is just the few header bytes Windows looks for, never real code."""
import importlib.util
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import AgeTestCase, dispose_window, make_zip
from vinezip import api, mark, report
from vinezip import safety as sf
from vinezip.extract import os_path

HAVE_QT = importlib.util.find_spec("PySide6") is not None


def pe_header() -> bytes:
    h = bytearray(256)
    h[:2] = b"MZ"
    h[0x3C:0x40] = (128).to_bytes(4, "little")
    h[128:132] = b"PE\0\0"
    return bytes(h)


def png(extra: bytes = b"") -> bytes:
    def chunk(kind, data):
        return len(data).to_bytes(4, "big") + kind + data + b"\0\0\0\0"
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\0" * 13) + chunk(b"IDAT", b"x" * 50) + chunk(b"IEND", b"") + extra


def jpeg(extra: bytes = b"", thumbnail: bool = False) -> bytes:
    def seg(marker, data):
        return b"\xff" + marker + (len(data) + 2).to_bytes(2, "big") + data
    exif = b"Exif\0\0" + (b"\xff\xd8\xff\xd9" if thumbnail else b"")  # a thumbnail's own end marker, inside a segment
    scan = b"\x12\x34\xff\x00\x56\xff\xd0\x78" * 20  # stuffed FF00 and a restart marker: not the end
    return b"\xff\xd8" + seg(b"\xe1", exif) + seg(b"\xda", b"\x01\x01\x00\x00\x3f\x00") + scan + b"\xff\xd9" + extra


MIXED = [("photos/IMG_0412.jpg", pe_header() + b"rest"), ("photos/invoice.pdf.exe", pe_header()),
         ("photos/beach.png", png(b"SECRET" * 400)), ("photos/notes.txt", b"hello")]
CLEAN = [("trip/a.png", png()), ("trip/b.jpg", jpeg(thumbnail=True)), ("trip/c.txt", b"MZ is just text here")]


class Sniffing(unittest.TestCase):
    def test_programs_are_known_by_their_first_bytes_and_text_is_not(self):
        self.assertEqual(sf.program_in(pe_header()), "a Windows program")
        self.assertEqual(sf.program_in(b"\x7fELF" + b"\0" * 60), "a Linux program")
        self.assertEqual(sf.program_in(b"\xcf\xfa\xed\xfe" + b"\0" * 60), "a Mac program")
        self.assertIsNone(sf.program_in(b"MZ is how this note starts" + b" " * 64))  # no PE signature
        self.assertIsNone(sf.program_in(png()))

    def test_data_after_a_picture_is_measured_and_known_trailers_are_not(self):
        import tempfile
        d = Path(tempfile.mkdtemp())

        def extra(name, data):
            p = d / name
            p.write_bytes(data)
            return sf.extra_after_picture(str(p), name.rsplit(".", 1)[1], len(data))
        self.assertEqual(extra("a.png", png(b"Z" * 3000)), 3000)
        self.assertEqual(extra("b.jpg", jpeg(b"Z" * 3000, thumbnail=True)), 3000)  # not fooled by the thumbnail
        self.assertEqual(extra("c.png", png()), 0)
        self.assertEqual(extra("d.jpg", jpeg(b"\0\0\0\x18ftypmp42" + b"v" * 500)), 0)  # a phone's motion photo
        self.assertEqual(extra("e.jpg", jpeg(b"\0" * 5000)), 0)  # zero padding
        self.assertEqual(extra("f.jpg", jpeg(b"Z" * 10)), 0)  # a few stray bytes
        self.assertEqual(extra("g.jpg", b"not a jpeg at all" * 10), 0)  # not really a picture: no claim


class SafetyAfterUnzip(AgeTestCase, unittest.TestCase):
    def unzip(self, entries, name="photos", downloaded=False):
        z = make_zip(self.root / f"{name}.zip", entries)
        if downloaded and sys.platform == "win32":
            with open(os_path(str(z)) + mark.WINDOWS_STREAM, "w") as f:
                f.write("[ZoneTransfer]\nZoneId=3\n")
        elif downloaded and sys.platform == "darwin":
            mark._mac_set(str(z), b"0083;00000000;Safari;")
        return api.extract(z, self.root / name, None, into_top=True)

    def test_disguised_and_risky_files_give_pass_with_warnings(self):
        res = self.unzip(MIXED)
        self.assertEqual(res.verdict, "PASS WITH WARNINGS")
        flags = {f.path: f for f in res.outcome.safety.flags}
        self.assertEqual(flags["IMG_0412.jpg"].title, "IMG_0412.jpg is not a picture - it's a Windows program")
        self.assertEqual(flags["IMG_0412.jpg"].level, sf.BAD)
        self.assertIn("fake .pdf", flags["invoice.pdf.exe"].title)
        self.assertEqual(flags["beach.png"].level, sf.NOTICE)
        self.assertNotIn("notes.txt", flags)
        self.assertEqual([f.level for f in res.outcome.safety.flags], [sf.BAD, sf.LOOK, sf.NOTICE])  # worst first
        text = report.render(res.outcome)
        self.assertIn("SAFETY CHECK - 3 files need a look", text)
        self.assertIn("can't prove a file is harmless", text)
        text.encode("cp1252")  # a Windows console prints the report: no characters it can't show

    def test_a_clean_archive_passes_with_every_check_listed(self):
        res = self.unzip(CLEAN, "trip")
        self.assertEqual(res.verdict, "PASS")
        s = res.outcome.safety
        self.assertEqual(s.flags, [])
        self.assertEqual(len(s.lines), 6 + int(mark.supported()))
        self.assertTrue(all(ln.tone in (sf.OK, sf.NA) for ln in s.lines))

    @unittest.skipUnless(mark.supported(), "no downloaded mark on this system")
    def test_the_downloaded_mark_is_passed_on_to_every_file(self):
        res = self.unzip(CLEAN, "trip", downloaded=True)
        self.assertEqual(res.outcome.safety.lines[-1].text, "Files keep the \"downloaded from the internet\" mark")
        for name in ("a.png", "b.jpg", "c.txt"):
            self.assertIsNotNone(mark.read_mark(str(self.root / "trip" / name)), name)

    @unittest.skipUnless(mark.supported(), "no downloaded mark on this system")
    def test_no_mark_on_the_archive_is_said_plainly(self):
        res = self.unzip(CLEAN, "trip")
        self.assertEqual(res.outcome.safety.lines[-1].tone, sf.NA)
        self.assertIsNone(mark.read_mark(str(self.root / "trip" / "a.png")))

    def test_a_zip_bomb_is_refused_before_anything_is_written(self):
        z = make_zip(self.root / "big.zip", [("big/zeros.bin", b"\0" * 3_000_000)])
        with mock.patch("vinezip.peek.BOMB_MIN_BYTES", 1_000_000):
            res = api.extract(z, self.root / "big", None, into_top=True)
        self.assertEqual(res.problem.title, "Not unzipped: this is a zip bomb")
        self.assertFalse((self.root / "big").exists())

    def test_delete_flagged_stays_inside_the_folder(self):
        res = self.unzip(MIXED)
        s = res.outcome.safety
        outside = self.root / "keep-me.txt"
        outside.write_text("mine")
        sneaky = sf.Flag("../keep-me.txt", "x", "x", sf.BAD)
        results = dict((f.path, why) for f, why in sf.delete_flagged(s, sf.deletable(s) + [sneaky]))
        self.assertIsNone(results["IMG_0412.jpg"])
        self.assertIsNone(results["invoice.pdf.exe"])
        self.assertEqual(results["../keep-me.txt"], "it isn't inside the unzipped folder")
        self.assertTrue(outside.exists())
        self.assertFalse((self.root / "photos" / "IMG_0412.jpg").exists())
        self.assertTrue((self.root / "photos" / "beach.png").exists())  # a notice isn't offered for deletion

    def test_cli_extract_prints_the_safety_check(self):
        z = make_zip(self.root / "photos.zip", MIXED)
        code, text = self.run_cli("extract", str(z), "--to", str(self.root / "out"))
        self.assertEqual(code, 0)
        self.assertIn("SAFETY CHECK", text)


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class SafetyCardInTheApp(AgeTestCase, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    def setUp(self):
        super().setUp()
        from vinezip.app.main import build_app
        self.app, self.win = build_app(["test"])
        self.win.set_mode("files")

    def tearDown(self):
        dispose_window(self.win)
        super().tearDown()

    def spin(self, seconds=0.1):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def unzip(self, entries, name):
        self.win.start.clear()
        self.win.start.pick_path(make_zip(self.root / f"{name}.zip", entries))
        self.win._start_requested(self.win.start.state)
        deadline = time.monotonic() + 30
        while self.win.stack.currentWidget() is not self.win.result_screen and time.monotonic() < deadline:
            self.spin(0.05)
        self.assertIs(self.win.stack.currentWidget(), self.win.result_screen)
        return self.win.result_screen

    def test_the_run_screen_lists_the_safety_check_for_an_unzip(self):
        from vinezip import progress as pg
        from vinezip.app import run_model
        self.win.start.pick_path(make_zip(self.root / "photos.zip", MIXED))
        ids = [r.id for r in run_model.plan_rows(self.win.start.state)]
        self.assertEqual(ids[-2:], [pg.SAFETY, pg.CLEANUP])

    def test_findings_open_the_card_and_flagged_files_can_be_deleted(self):
        screen = self.unzip(MIXED, "photos")
        card = screen.safety_card
        self.assertFalse(card.body.isHidden())
        self.assertEqual(card.delete_button.text(), "Delete the 2 flagged files")
        card.delete(sf.deletable(card.rep))
        self.assertEqual(card.done_label.text(), "Deleted 2 files.")
        self.assertFalse((self.root / "photos" / "invoice.pdf.exe").exists())
        self.assertTrue((self.root / "photos" / "notes.txt").exists())

    def test_a_clean_result_is_one_line_and_remembers_being_opened(self):
        screen = self.unzip(CLEAN, "trip")
        card = screen.safety_card
        self.assertTrue(card.body.isHidden())
        self.assertIn("Nothing found", card.toggle.text())
        card.toggle.click()
        screen = self.unzip(CLEAN, "trip2")
        self.assertFalse(screen.safety_card.body.isHidden())

    def test_a_zip_bomb_offers_another_file_not_try_again(self):
        from PySide6.QtWidgets import QPushButton
        with mock.patch("vinezip.peek.BOMB_MIN_BYTES", 1_000_000):
            screen = self.unzip([("big/zeros.bin", b"\0" * 3_000_000)], "big")
        self.assertEqual(screen.view.word, "NOT EXTRACTED")
        texts = [b.text() for b in screen.findChildren(QPushButton) if not b.isHidden()]
        self.assertIn("Choose another file", texts)
        self.assertNotIn("Try again", texts)


if __name__ == "__main__":
    unittest.main()
