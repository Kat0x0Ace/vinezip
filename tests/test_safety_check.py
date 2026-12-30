"""Steps 2-3: the Safety check after unzipping a plain archive, the "downloaded" mark, zip-bomb refusal and the
Windows Defender scan. Synthetic files only: a fake program is just the few header bytes Windows looks for, never real
code. Defender's findings are simulated; the one real-Defender test (EICAR) runs only when asked for."""
import importlib.util
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import AgeTestCase, dispose_window, make_zip
from vinezip import api, mark, report, virus_scan
from vinezip import safety as sf
from vinezip.extract import os_path, os_problem

HAVE_QT = importlib.util.find_spec("PySide6") is not None


def pe_header(at: int = 128) -> bytes:
    h = bytearray(at + 128)
    h[:2] = b"MZ"
    h[0x3C:0x40] = at.to_bytes(4, "little")
    h[at:at + 4] = b"PE\0\0"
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


def mark_line(s: sf.SafetyReport) -> sf.Line:
    return next(ln for ln in s.lines if "mark" in ln.text)


def found(*threats) -> virus_scan.ScanResult:
    """What virus_scan.scan returns when Defender recognised these (name, [relative paths])."""
    return virus_scan.ScanResult(virus_scan.FOUND, [virus_scan.Threat(n, tuple(p)) for n, p in threats])


EICAR_NAME = "Virus:DOS/EICAR_Test_File"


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

    def flags(self, entries, name="odd") -> list:
        with mock.patch("vinezip.virus_scan.scan", return_value=virus_scan.ScanResult(virus_scan.CLEAN)):
            res = self.unzip(entries, name)
        self.assertEqual(res.verdict, "PASS WITH WARNINGS" if res.outcome.safety.flags else "PASS")
        self.safety, self.text = res.outcome.safety, report.render(res.outcome)
        self.text.encode("cp1252")
        return res.outcome.safety.flags

    def line(self, words: str) -> sf.Line:
        return next(ln for ln in self.safety.lines if words in ln.text)

    def test_a_program_is_found_whatever_its_file_is_called(self):
        flags = {f.path: f for f in self.flags([("data.dat", pe_header()), ("readme", pe_header()),
                                                ("late.jpg", pe_header(at=9000)), ("clip.webm", pe_header()),
                                                ("inner.zip", pe_header()), ("ok.dat", b"MZ just data" * 20)])}
        self.assertEqual(flags["data.dat"].title, "data.dat is a Windows program, though its name doesn't say so")
        self.assertEqual(flags["readme"].level, sf.LOOK)
        for name, kind in (("late.jpg", "a picture"), ("clip.webm", "a video or sound file"),
                           ("inner.zip", "an archive")):
            self.assertEqual(flags[name].title, f"{name} is not {kind} - it's a Windows program")
            self.assertEqual(flags[name].level, sf.BAD)
        self.assertNotIn("ok.dat", flags)
        self.assertEqual(self.line("found").text, "2 programs, scripts or shortcuts found")

    def test_a_name_that_reverses_itself_is_flagged_and_shown_written_out(self):
        flags = self.flags([("photo\u202egpj.exe", b"x"), ("photo\u202eexe.jpg", jpeg())])
        self.assertEqual(len(flags), 2)
        for f in flags:
            self.assertIn("photo[U+202E]", f.title)
            self.assertIn("\u202e", f.path)  # the real name, so Delete finds it
        self.assertNotIn("\u202e", self.text)
        self.assertEqual([why for _, why in sf.delete_flagged(self.safety, sf.deletable(self.safety))], [None, None])

    def test_an_archive_inside_is_said_to_be_unchecked(self):
        flags = self.flags([("inner.zip", b"PK\3\4"), ("ok.txt", b"hi")])
        self.assertEqual([(f.title, f.level) for f in flags],
                         [("inner.zip is another archive - its contents weren't checked", sf.NOTICE)])
        self.assertIn("1 file to know about", self.safety.headline())
        flags = self.flags([("a.zip", b"PK\3\4"), ("b.rar", b"Rar!")], "two")
        self.assertEqual(flags[0].title, "2 archives inside this one - their contents weren't checked")
        self.assertNotIn("vinezip", flags[0].detail)  # it can't open a .rar
        self.assertEqual(sf.deletable(self.safety), [])

    def test_ordinary_code_files_are_one_line_and_never_offered_for_deletion(self):
        entries = [(f"app/lib{i}.dll", pe_header()) for i in range(30)] + [("app/a.py", b"1"), ("app/b.py", b"2"),
                                                                          ("app/app.exe", pe_header())]
        flags = self.flags(entries)
        self.assertEqual(sorted(f.title for f in flags), ["2 Python scripts", "30 program libraries",
                                                          "app.exe is a program - it runs when opened"])
        self.assertEqual([f.path for f in sf.deletable(self.safety)], ["app.exe"])
        self.assertEqual(self.safety.headline(), "33 files need a look before you open anything")
        self.assertEqual(self.line("found").text, "33 programs, scripts or shortcuts found")

    def test_java_classes_and_the_insides_of_a_mac_program_are_not_flagged(self):
        java, mac = b"\xca\xfe\xba\xbe\0\0\0\x41" + b"\0" * 60, b"\xcf\xfa\xed\xfe" + b"\0" * 60
        self.assertEqual(sf.program_in(java), "a Java program")
        self.assertEqual(sf.program_in(b"\xca\xfe\xba\xbe\0\0\0\2" + b"\0" * 60), "a Mac program")
        flags = self.flags([("x/Main.class", java), ("x/Tool.app/Contents/MacOS/tool", mac)])
        self.assertEqual([f.title for f in flags], ["Tool.app is a Mac program"])

    def test_a_file_that_cannot_be_read_is_not_passed_over_in_silence(self):
        with mock.patch("vinezip.safety.program_file", side_effect=PermissionError):
            flags = self.flags([("a.txt", b"hi"), ("b.jpg", jpeg())])
        self.assertEqual(flags[0].title, "2 files couldn't be read, so they weren't checked")

    def test_a_clean_archive_passes_with_every_check_listed(self):
        res = self.unzip(CLEAN, "trip")
        self.assertEqual(res.verdict, "PASS")
        s = res.outcome.safety
        self.assertEqual(s.flags, [])
        self.assertEqual(len(s.lines), 7 + int(mark.supported()))  # 6 checks, the mark, the virus scan
        self.assertTrue(all(ln.tone in (sf.OK, sf.NA) for ln in s.lines))

    @unittest.skipUnless(mark.supported(), "no downloaded mark on this system")
    def test_the_downloaded_mark_is_passed_on_to_every_file(self):
        res = self.unzip(CLEAN, "trip", downloaded=True)
        self.assertEqual(mark_line(res.outcome.safety).text, "Files keep the \"downloaded from the internet\" mark")
        for name in ("a.png", "b.jpg", "c.txt"):
            self.assertIsNotNone(mark.read_mark(str(self.root / "trip" / name)), name)

    @unittest.skipUnless(mark.supported(), "no downloaded mark on this system")
    def test_no_mark_on_the_archive_is_said_plainly(self):
        res = self.unzip(CLEAN, "trip")
        self.assertEqual(mark_line(res.outcome.safety).tone, sf.NA)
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

    def test_a_bomb_the_look_inside_skipped_is_still_refused(self):
        # A .tar.gz over 100 MB isn't looked inside before Unzip: the run itself checks the sizes before writing.
        z = make_zip(self.root / "big.zip", [("big/zeros.bin", b"\0" * 3_000_000)])
        with mock.patch("vinezip.api.peek", return_value=None), mock.patch("vinezip.peek.BOMB_MIN_BYTES", 1_000_000):
            res = api.extract(z, self.root / "big", None, into_top=True)
        self.assertEqual(res.outcome.fatal.title, "Not unzipped: this is a zip bomb")
        self.assertFalse(any((self.root / "big").rglob("*.bin")))

    def test_defender_findings_are_a_threat_not_a_warning(self):
        with mock.patch("vinezip.virus_scan.scan", return_value=found((EICAR_NAME, ["IMG_0412.jpg"]))):
            res = self.unzip(MIXED)
        s = res.outcome.safety
        self.assertEqual(res.verdict, "THREAT FOUND")
        self.assertEqual(res.exit_code, 1)
        self.assertEqual(s.flags[0].level, sf.THREAT)
        self.assertEqual(s.flags[0].title, f"IMG_0412.jpg: Windows Defender found {EICAR_NAME}")
        self.assertEqual([f.path for f in s.flags].count("IMG_0412.jpg"), 1)  # the threat replaces the other flag
        self.assertEqual(sf.deletable(s), [])  # the whole folder should go, not single files
        self.assertEqual(s.lines[-1].text, "Windows Defender: 1 threat")
        text = report.render(res.outcome)
        self.assertIn("THREAT FOUND", text)
        self.assertIn("Windows Defender found malware in this archive", text)
        text.encode("cp1252")

    def test_the_scan_line_says_what_happened(self):
        for result, tone, start in [(virus_scan.ScanResult(virus_scan.CLEAN), sf.OK, "Windows Defender scanned"),
                                    (virus_scan.ScanResult(virus_scan.UNAVAILABLE), sf.NA, "Windows Defender didn't"),
                                    (virus_scan.ScanResult(virus_scan.UNSUPPORTED), sf.NA, "No virus scan")]:
            with mock.patch("vinezip.virus_scan.scan", return_value=result):
                res = self.unzip(CLEAN, f"trip-{result.status}")
            self.assertEqual(res.verdict, "PASS", result.status)
            self.assertEqual(res.outcome.safety.lines[-1].tone, tone)
            self.assertTrue(res.outcome.safety.lines[-1].text.startswith(start), result.status)

    def test_delete_folder_and_archive_removes_both_and_refuses_the_home_folder(self):
        with mock.patch("vinezip.virus_scan.scan", return_value=found((EICAR_NAME, ["notes.txt"]))):
            res = self.unzip(MIXED)
        s = res.outcome.safety
        results = dict(sf.delete_folder_and_archive(s))
        self.assertEqual(set(results.values()), {None})
        self.assertFalse((self.root / "photos").exists())
        self.assertFalse((self.root / "photos.zip").exists())
        home = sf.SafetyReport(folder=str(Path.home()))
        self.assertIn("won't delete", sf.delete_folder_and_archive(home)[0][1])
        self.assertTrue(Path.home().is_dir())

    def test_defender_blocking_a_file_mid_unzip_is_said_plainly(self):
        blocked = OSError(22, "Operation did not complete successfully because the file contains a virus")
        blocked.winerror = 225
        self.assertEqual(os_problem(blocked, "read failed"), "Windows Defender blocked this file as malware")
        self.assertEqual(os_problem(OSError(13, "Permission denied"), "read failed"), "read failed: Permission denied")

    def test_cli_extract_prints_the_safety_check(self):
        z = make_zip(self.root / "photos.zip", MIXED)
        code, text = self.run_cli("extract", str(z), "--to", str(self.root / "out"))
        self.assertEqual(code, 0)
        self.assertIn("SAFETY CHECK", text)


class DefenderReport(unittest.TestCase):
    """Reading MpCmdRun's report: paths in the "ANSI" code page, "?" for characters it couldn't print."""

    def test_threats_and_their_files_are_matched_back_to_real_names(self):
        import shutil
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        os.makedirs(os.path.join(d, "sub"))
        for name in ("plain.txt", "日本 файл.txt", os.path.join("sub", "fotó.txt"), "ok.txt"):
            Path(d, name).write_bytes(b"x")
        text = "\n".join([
            "Scan starting...", "<===========================LIST OF DETECTED THREATS==========================>",
            "----------------------------- Threat information ------------------------------",
            f"Threat                  : {EICAR_NAME}", "Resources               : 3 total",
            f"    file                : {os.path.join(d, '?? ????.txt')}",
            f"    file                : {os.path.join(d, 'PLAIN.txt')}",
            f"    file                : {os.path.join(d, 'sub', 'fotó.txt')}",
            "-------------------------------------------------------------------------------",
            "----------------------------- Threat information ------------------------------",
            "Threat                  : Trojan:Win32/Example", "Resources               : 1 total",
            f"    file                : {os.path.join(d, 'gone.exe')}",
            "-------------------------------------------------------------------------------"])
        threats = virus_scan.match_files(virus_scan.parse_threats(text, d), d)
        self.assertEqual([t.name for t in threats], [EICAR_NAME, "Trojan:Win32/Example"])
        self.assertEqual(sorted(threats[0].paths), ["plain.txt", "sub/fotó.txt", "日本 файл.txt"])
        self.assertEqual(threats[1].paths, ())  # reported but not found: still counted, never guessed

    @unittest.skipUnless(os.environ.get("VINEZIP_EICAR_TEST") == "1" and virus_scan.defender_path(),
                         "set VINEZIP_EICAR_TEST=1 on Windows to scan the harmless EICAR test file with Defender")
    def test_real_defender_finds_the_eicar_test_file(self):
        import base64
        import shutil
        import tempfile
        from vinezip.progress import Progress
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        Path(d, "clean.txt").write_text("hello")
        Path(d, "eicar.com.txt").write_bytes(base64.b64decode(  # the standard antivirus test string, not malware
            "WDVPIVAlQEFQWzRcUFpYNTQoUF4pN0NDKTd9JEVJQ0FSLVNUQU5EQVJELUFOVElWSVJVUy1URVNULUZJTEUhJEgrSCo="))
        result = virus_scan.scan(d, Progress())
        self.assertEqual(result.status, virus_scan.FOUND)
        self.assertEqual(result.threats[0].paths, ("eicar.com.txt",))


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
        scan = [pg.VIRUS] if virus_scan.defender_path() else []
        self.assertEqual(ids[-2 - len(scan):], [pg.SAFETY, *scan, pg.CLEANUP])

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

    def test_a_threat_offers_to_delete_the_folder_and_the_archive(self):
        from PySide6.QtWidgets import QPushButton
        with mock.patch("vinezip.virus_scan.scan", return_value=found((EICAR_NAME, ["IMG_0412.jpg"]))):
            screen = self.unzip(MIXED, "photos")
        self.assertEqual(screen.view.word, "THREAT FOUND")
        self.assertIsNone(screen.safety_card.delete_button)  # not single files: everything goes
        self.assertIn("Windows Defender found malware", screen.safety_card.toggle.text())
        texts = [b.text() for b in screen.findChildren(QPushButton) if not b.isHidden()]
        self.assertIn("Choose another file", texts)
        self.assertNotIn("Try again", texts)
        screen.threat_actions.delete()
        self.assertEqual(screen.threat_actions.done_label.text(), "Deleted the folder and the archive.")
        self.assertFalse((self.root / "photos").exists())
        self.assertFalse((self.root / "photos.zip").exists())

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
