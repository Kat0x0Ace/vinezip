"""Restore without unpacking: every file inside the .age is checked in place, then the archive itself is saved
(backup.zip, backup.tar.gz) - one new file, never over anything, deleted again if it isn't proven."""
import unittest
import zipfile
from pathlib import Path

from helpers import AgeTestCase, make_tar_gz, make_zip
from vinezip import api, report
from vinezip.progress import EXTRACT, Progress

FILES = [("trip photos/notes.txt", b"hello\n" * 2000), ("trip photos/day 1/beach.txt", b"sunny beach " * 5000)]


class SavedName(unittest.TestCase):
    def test_name_drops_age_and_never_takes_a_used_one(self):
        import shutil
        import tempfile
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        self.assertEqual(api.saved_name(Path("backup-2026-12-08.zip.age"), root).name, "backup-2026-12-08.zip")
        (root / "backup.tar.gz").write_bytes(b"x")
        (root / "backup (2).tar.gz").write_bytes(b"x")
        self.assertEqual(api.saved_name(Path("backup.tar.gz.age"), root).name, "backup (3).tar.gz")
        (root / "db-dump.sql").write_bytes(b"x")
        self.assertEqual(api.saved_name(Path("db-dump.sql.age"), root).name, "db-dump (2).sql")


class NoUnpack(AgeTestCase, unittest.TestCase):
    def backup(self, name: str, make=make_zip) -> tuple[Path, bytes]:
        made = self.root / "made"
        made.mkdir(exist_ok=True)
        src = make(made / name, FILES)
        data = src.read_bytes()
        age = self.age_encrypt(src)
        moved = self.root / age.name
        age.replace(moved)
        src.unlink()
        return moved, data

    def test_zip_and_tar_gz_are_saved_byte_for_byte_next_to_other_files(self):
        out = self.root / "Downloads"
        out.mkdir()
        (out / "unrelated.txt").write_text("leave me")
        for name, make in (("trip-photos.zip", make_zip), ("trip-photos.tar.gz", make_tar_gz)):
            with self.subTest(name):
                age, data = self.backup(name, make)
                res = api.extract(age, out, self.key, fingerprint_off=True, unpack=False)
                text = report.render(res.outcome)
                self.assertEqual(res.verdict, "PASS", text)
                self.assertEqual((out / name).read_bytes(), data)
                self.assertEqual(res.outcome.saved_file, str((out / name).resolve()))
                self.assertEqual(res.outcome.extract.files_verified, 2)
                self.assertIn("checked inside the archive - nothing unpacked", text)
                self.assertIn("It isn't encrypted", text)
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["trip-photos.tar.gz", "trip-photos.zip", "unrelated.txt"])  # nothing unpacked
        self.assertEqual((out / "unrelated.txt").read_text(), "leave me")
        self.assert_no_plaintext_left()

    def test_a_taken_name_gets_a_number_and_nothing_is_overwritten(self):
        age, data = self.backup("trip-photos.zip")
        out = self.root / "out"
        out.mkdir()
        (out / "trip-photos.zip").write_bytes(b"someone else's file")
        res = api.extract(age, out, self.key, fingerprint_off=True, unpack=False)
        self.assertEqual(res.verdict, "PASS", report.render(res.outcome))
        self.assertEqual((out / "trip-photos.zip").read_bytes(), b"someone else's file")
        self.assertEqual((out / "trip-photos (2).zip").read_bytes(), data)

    def test_a_damaged_archive_fails_and_nothing_is_left_behind(self):
        made = self.root / "made"
        made.mkdir()
        src = made / "broken.zip"
        with zipfile.ZipFile(src, "w", zipfile.ZIP_STORED) as zf:
            zf.writestr("notes.txt", b"A" * 5000)
        raw = bytearray(src.read_bytes())
        at = raw.index(b"A" * 5000) + 2500
        raw[at:at + 10] = b"B" * 10  # the CRC no longer matches
        src.write_bytes(bytes(raw))
        age = self.age_encrypt(src)
        out = self.root / "out"
        res = api.extract(age, out, self.key, fingerprint_off=True, unpack=False)
        self.assertEqual(res.verdict, "FAIL")
        self.assertEqual(list(out.iterdir()) if out.exists() else [], [])
        self.assertIsNone(res.outcome.saved_file)
        self.assert_no_plaintext_left()

    def test_cancel_while_saving_deletes_the_unfinished_file(self):
        age, _ = self.backup("trip-photos.zip")
        out = self.root / "out"
        progress = Progress(on_step=lambda name, detail: progress.cancel() if name == EXTRACT else None)
        res = api.extract(age, out, self.key, fingerprint_off=True, unpack=False, progress=progress)
        self.assertTrue(res.outcome.cancelled)
        self.assertEqual(list(out.iterdir()), [])
        self.assert_no_plaintext_left()

    def test_a_single_file_backup_saves_that_file(self):
        src = self.root / "made" / "db-dump.sql"
        src.parent.mkdir()
        src.write_bytes(b"insert into t values (1);\n" * 500)
        age = self.age_encrypt(src)
        out = self.root / "out"
        out.mkdir()
        (out / "db-dump.sql").write_bytes(b"older dump")
        res = api.extract(age, out, self.key, fingerprint_off=True, unpack=False)
        self.assertEqual(res.verdict, "PASS", report.render(res.outcome))
        self.assertEqual((out / "db-dump (2).sql").read_bytes(), src.read_bytes())
        self.assertEqual((out / "db-dump.sql").read_bytes(), b"older dump")

    def test_cli_flag_and_refusals(self):
        age, data = self.backup("trip-photos.zip")
        code, text = self.run_cli("extract", age, "--key", self.key, "--to", self.root / "out", "--no-unpack",
                                  "--no-log", "--no-delete")
        self.assertEqual(code, 0, text)
        self.assertEqual((self.root / "out" / "trip-photos.zip").read_bytes(), data)
        plain = make_zip(self.root / "plain.zip", FILES)
        code, text = self.run_cli("extract", plain, "--to", self.root / "out2", "--no-unpack")
        self.assertEqual(code, 2, text)
        self.assertIn("--no-unpack is for encrypted backups", text)
        res = api.extract(age, plain, self.key, unpack=False)  # --to is a file
        self.assertIn("is a file, not a folder", res.problem.what)


if __name__ == "__main__":
    unittest.main()
