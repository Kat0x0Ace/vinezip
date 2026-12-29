"""An .age that holds one plain file (a database dump, a PDF), not a zip / tar: checked and restored as that file.
A damaged archive must never pass as "just a file"."""
import gzip
import importlib.util
import io
import lzma
import tarfile
import unittest
from pathlib import Path

from helpers import AgeTestCase
from vinezip import api, report, single
from vinezip.archive import SNIFF_BYTES

HAVE_QT = importlib.util.find_spec("PySide6") is not None
DUMP = b"insert into notes values (1, 'hello');\n" * 3000


def tar_gz_bytes() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo("notes.txt")
        info.size = len(DUMP)
        tf.addfile(info, io.BytesIO(DUMP))
    return buf.getvalue()


class Telling(unittest.TestCase):
    def test_restored_name_drops_age(self):
        self.assertEqual(single.restored_name("db-dump.sql.age"), "db-dump.sql")
        self.assertEqual(single.restored_name("photo.JPG.AGE"), "photo.JPG")
        self.assertEqual(single.restored_name("backup.bin"), "backup.bin.decrypted")
        self.assertEqual(single.restored_name(".age"), ".age.decrypted")

    def test_an_archive_name_or_archive_bytes_are_never_a_single_file(self):
        text = b"just some text " * 40
        self.assertEqual(single.kind("notes.txt.age", text, None), "")
        self.assertIsNone(single.kind("backup.zip.age", text, None))       # the name says archive
        self.assertIsNone(single.kind("backup.tar.gz.age", text, None))
        self.assertIsNone(single.kind("backup.TGZ.age", text, None))
        self.assertIsNone(single.kind("data.age", b"PK\x03\x04" + text, None))  # zip bytes
        gz = gzip.compress(DUMP)
        self.assertEqual(single.kind("db.sql.gz.age", gz, gzip.decompress(gz)[:SNIFF_BYTES]), "gzip")
        tgz = tar_gz_bytes()
        inner = gzip.decompress(tgz)[:SNIFF_BYTES]
        self.assertIsNone(single.kind("mystery.age", tgz, inner))          # a tar inside the gzip
        self.assertEqual(single.kind("db.sql.xz.age", lzma.compress(DUMP), DUMP[:SNIFF_BYTES]), "xz")
        self.assertEqual(single.kind("db.sql.gz.age", gz[:40], None), "gzip")  # damaged start: checked in full


class SingleFileBackups(AgeTestCase, unittest.TestCase):
    def encrypted(self, name: str, data: bytes) -> Path:
        src = self.root / "made" / name
        src.parent.mkdir(exist_ok=True)
        src.write_bytes(data)
        age = self.age_encrypt(src)
        src.unlink()
        moved = self.root / age.name
        age.replace(moved)
        return moved

    def test_check_passes_full_and_quick_and_says_what_was_checked(self):
        for name, data, compression in (("db-dump.sql", DUMP, ""), ("db-dump.sql.gz", gzip.compress(DUMP), "gzip"),
                                        ("db-dump.sql.xz", lzma.compress(DUMP), "xz")):
            age = self.encrypted(name, data)
            for quick in (False, True):
                with self.subTest(name, quick=quick):
                    res = api.verify(age, self.key, quick=quick, fingerprint_off=True)
                    text = report.render(res.outcome)
                    self.assertEqual(res.verdict, "PASS", text)
                    self.assertEqual(res.outcome.single.name, name)
                    self.assertEqual(res.outcome.single.size, len(data))
                    self.assertEqual(res.outcome.single.compression, compression)
                    self.assertIn("one file, not an archive", text)
                    self.assertIn("not checked .... what's in it", text)
                    self.assertNotIn("isn't a readable archive", text)
        self.assert_no_plaintext_left()

    def test_restore_writes_the_file_byte_for_byte(self):
        gz = gzip.compress(DUMP)  # once: gzip stamps the time, so a second call a second later differs
        age = self.encrypted("db-dump.sql.gz", gz)
        res = api.extract(age, self.root / "restored", self.key, fingerprint_off=True)
        self.assertEqual(res.verdict, "PASS", report.render(res.outcome))
        self.assertEqual((self.root / "restored" / "db-dump.sql.gz").read_bytes(), gz)
        self.assertEqual(sorted(p.name for p in (self.root / "restored").iterdir()), ["db-dump.sql.gz"])
        self.assertIn("Your file is restored and checked", report.render(res.outcome))
        self.assert_no_plaintext_left()

    def test_a_damaged_compressed_file_fails(self):
        good = gzip.compress(DUMP)
        flipped = bytearray(good)
        flipped[len(good) // 2] ^= 0xFF
        for label, data in (("cut", good[: len(good) // 2]), ("flipped", bytes(flipped))):
            age = self.encrypted(f"{label}.sql.gz", data)
            for quick in (False, True):
                with self.subTest(label, quick=quick):
                    res = api.verify(age, self.key, quick=quick, fingerprint_off=True)
                    self.assertEqual(res.verdict, "FAIL")
                    self.assertEqual(res.outcome.fatal.title, "The file inside the backup is damaged")
                    self.assertIn(f"{label}.sql.gz is damaged", res.outcome.fatal.what)
        self.assert_no_plaintext_left()

    def test_garbage_named_as_an_archive_still_fails(self):
        age = self.encrypted("backup.zip", b"not really a zip " * 100)
        for quick in (False, True):
            with self.subTest(quick=quick):
                res = api.verify(age, self.key, quick=quick, fingerprint_off=True)
                self.assertEqual(res.verdict, "FAIL")
                self.assertEqual(res.outcome.fatal.title, "The decrypted backup isn't a readable archive")

    def test_a_tar_gz_with_a_plain_name_is_still_read_as_an_archive(self):
        age = self.encrypted("mystery", tar_gz_bytes())
        for quick in (False, True):
            with self.subTest(quick=quick):
                res = api.verify(age, self.key, quick=quick, fingerprint_off=True)
                self.assertEqual(res.verdict, "PASS", report.render(res.outcome))
                self.assertIsNone(res.outcome.single)
                self.assertEqual(res.outcome.extract.files_verified, 1)

    def test_cli_check_and_restore(self):
        age = self.encrypted("notes.pdf", b"%PDF-1.7 pretend " * 500)
        code, text = self.run_cli("verify", age, "--key", self.key, "--no-delete", "--no-log")
        self.assertEqual(code, 0, text)
        self.assertIn("one file, not an archive: notes.pdf", text)
        code, text = self.run_cli("extract", age, "--key", self.key, "--to", self.root / "out", "--no-delete",
                                  "--no-log")
        self.assertEqual(code, 0, text)
        self.assertEqual((self.root / "out" / "notes.pdf").read_bytes(), b"%PDF-1.7 pretend " * 500)

    @unittest.skipUnless(HAVE_QT, "PySide6 not installed")
    def test_app_result_says_what_was_and_wasnt_checked(self):
        from vinezip.app import result_model
        age = self.encrypted("db-dump.sql", DUMP)
        view = result_model.build(api.verify(age, self.key, fingerprint_off=True))
        self.assertEqual(view.word, "PASS")
        self.assertEqual(view.message, "This backup decrypts in full. Safe to upload.")
        texts = [r.text for r in view.reasons]
        self.assertTrue(any("decrypts in full" in t for t in texts), texts)
        self.assertTrue(any("one file, not an archive" in t for t in texts), texts)
        view = result_model.build(api.extract(age, self.root / "out", self.key, fingerprint_off=True))
        self.assertEqual(view.message, "Your file is restored and checked.")
        self.assertEqual(view.restored_file, (self.root / "out" / "db-dump.sql").resolve())


if __name__ == "__main__":
    unittest.main()
