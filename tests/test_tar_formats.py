"""Step 5: .tar.xz, .tar.bz2 and plain .tar unzip and verify like .zip and .tar.gz - told apart by their bytes."""
import importlib.util
import os
import unittest
from pathlib import Path

from helpers import AgeTestCase, make_tar_gz, make_zip
from vinezip import api, report
from vinezip.archive import ArchiveError, detect_format, open_archive

HAVE_QT = importlib.util.find_spec("PySide6") is not None
FILES = [("trip photos/notes.txt", b"hello\n" * 2000), ("trip photos/day 1/beach.txt", b"sunny beach " * 5000)]
MODES = {"tar.gz": "w:gz", "tar.xz": "w:xz", "tar.bz2": "w:bz2", "tar": "w"}
NAMES = {"tar.gz": "trip.tgz", "tar.xz": "trip.tar.xz", "tar.bz2": "trip.tar.bz2", "tar": "trip.tar"}


def damage(path: Path) -> None:
    """Flip some bytes in the middle, where the compressed file data is."""
    data = bytearray(path.read_bytes())
    mid = len(data) // 2
    for i in range(mid, mid + 16):
        data[i] ^= 0xFF
    path.write_bytes(bytes(data))


class Sniffing(unittest.TestCase):
    def test_each_format_is_told_by_its_bytes_not_its_name(self):
        import tempfile
        root = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, root)
        for fmt, mode in MODES.items():
            path = make_tar_gz(root / f"{fmt}.bin", FILES, prefix="", mode=mode)
            self.assertEqual(detect_format(path), fmt)
            archive = open_archive(path)
            try:
                self.assertEqual(archive.format, fmt)
                self.assertEqual(archive.has_checksum, fmt != "tar")
                self.assertEqual(sorted(e.name for e in archive.entries if e.kind == "file"),
                                 sorted(n for n, _ in FILES))
            finally:
                archive.close()
        self.assertEqual(detect_format(make_zip(root / "really-a-zip.tar", FILES)), "zip")
        (root / "notes.tar").write_bytes(b"just text, not an archive " * 20)
        self.assertIsNone(detect_format(root / "notes.tar"))
        with self.assertRaises(ArchiveError):
            open_archive(root / "notes.tar")


class UnzipEveryFormat(AgeTestCase, unittest.TestCase):
    def test_each_format_unzips_and_every_file_matches(self):
        for fmt, mode in MODES.items():
            with self.subTest(fmt):
                src = make_tar_gz(self.root / NAMES[fmt], FILES, prefix="", mode=mode)
                res = api.extract(src, self.root / f"out-{fmt}", self.key, into_top=True)
                self.assertEqual(res.verdict, "PASS", report.render(res.outcome))
                self.assertEqual(res.outcome.archive_format, fmt)
                for name, data in FILES:
                    self.assertEqual((self.root / f"out-{fmt}" / name.split("/", 1)[1]).read_bytes(), data)

    def test_damaged_xz_and_bz2_fail(self):
        for fmt in ("tar.xz", "tar.bz2"):
            with self.subTest(fmt):
                src = make_tar_gz(self.root / NAMES[fmt], [("a.bin", os.urandom(50_000))], prefix="",
                                  mode=MODES[fmt])
                damage(src)
                res = api.extract(src, self.root / f"bad-{fmt}", self.key)
                self.assertEqual(res.verdict, "FAIL")
                self.assertEqual(res.outcome.fatal.title, "This archive can't be read")
                self.assertNotIn("scp", report.render(res.outcome))  # not a backup: no server to download from

    def test_a_damaged_archive_inside_a_backup_keeps_the_backup_advice(self):
        src = make_tar_gz(self.root / "trip.tar.xz", [("a.bin", os.urandom(50_000))], prefix="", mode="w:xz")
        damage(src)
        res = api.verify(self.age_encrypt(src), self.key, fingerprint_off=True)
        self.assertEqual(res.verdict, "FAIL")
        self.assertEqual(res.outcome.fatal.title, "The decrypted backup isn't a readable archive")
        self.assert_no_plaintext_left()

    def test_a_plain_tar_says_it_has_no_checksum_of_its_own(self):
        src = make_tar_gz(self.root / "trip.tar", FILES, prefix="", mode="w")
        res = api.extract(src, self.root / "out", self.key, into_top=True)
        self.assertEqual(res.verdict, "PASS")
        self.assertIn("tar (no checksum of its own", report.render(res.outcome))
        if HAVE_QT:
            from vinezip.app.result_model import build
            texts = [r.text for r in build(res).reasons]
            self.assertTrue(any("plain .tar has no checksum" in t for t in texts), texts)

    def test_encrypted_xz_bz2_and_tar_backups_pass_both_checks(self):
        for fmt in ("tar.xz", "tar.bz2", "tar"):
            for quick in (True, False):
                with self.subTest(fmt=fmt, quick=quick):
                    src = make_tar_gz(self.root / f"q{quick}-{NAMES[fmt]}", FILES, prefix="", mode=MODES[fmt])
                    res = api.verify(self.age_encrypt(src), self.key, quick=quick, fingerprint_off=True)
                    self.assertEqual(res.verdict, "PASS", report.render(res.outcome))
                    self.assertEqual(res.outcome.archive_format, fmt)
        self.assert_no_plaintext_left()


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class InTheApp(AgeTestCase, unittest.TestCase):
    def test_picked_tar_xz_is_ready_to_unzip_with_a_look_inside(self):
        from vinezip.app import start_model as sm
        src = make_tar_gz(self.root / "trip.tar.xz", FILES, prefix="", mode="w:xz")
        p = sm.inspect(src)
        self.assertEqual((p.kind, p.fmt), ("plain", "tar.xz"))
        self.assertIsNotNone(p.peek)
        self.assertEqual(p.peek.files, 2)
        s = sm.pick(sm.set_mode(sm.StartState(), sm.FILES, "full"), p, "full")
        self.assertEqual(s.action, sm.RESTORE)

    def test_names_and_icons(self):
        from vinezip.app import start_model as sm
        from vinezip.app.start_screen import FORMAT_LABELS
        self.assertEqual(sm._age_inner_format("b.tar.xz.age"), "tar.xz")
        self.assertEqual(sm._age_inner_format("b.tbz2.age"), "tar.bz2")
        self.assertEqual(sm._age_inner_format("b.tar.age"), "tar")
        self.assertEqual(sm._age_inner_format("b.zip.age"), "zip")
        self.assertIsNone(sm._age_inner_format("b.txt.age"))
        self.assertEqual({FORMAT_LABELS[f] for f in MODES}, {"TGZ", "TXZ", "TBZ", "TAR"})
        bare = sm.Picked(self.root / "photos.tar.bz2", "plain", "tar.bz2")
        self.assertEqual(sm.suggested_folder(bare)[0].name, "photos")

    def test_unknown_file_message_lists_the_formats(self):
        from vinezip.app import start_model as sm
        junk = self.root / "notes.txt"
        junk.write_text("hi")
        problem = sm.file_problem(sm.inspect(junk), None, sm.FILES)
        self.assertIn(".tar.xz", problem.body)
