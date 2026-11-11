import os
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import COLLISION_UPPER, EMOJI_FILE, LONG_FILE, make_archive, make_tar_gz, realistic_entries
from vinezip.archive import ArchiveError, open_archive
from vinezip.extract import extract_and_verify, os_path
from vinezip.names import plan_names

FORMATS = ("zip", "tar.gz")


def read(dest: str, rel: str) -> bytes:
    with open(os_path(os.path.join(dest, *rel.split("/"))), "rb") as f:
        return f.read()


class ExtractAndVerify(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = Path(self.tmp)

    def tearDown(self):
        # Use the \\?\ path: plain rmtree can't always delete >260-char paths on Windows.
        shutil.rmtree(os_path(self.tmp), ignore_errors=True)

    def extract(self, fmt, entries=None, path=None):
        apath = path or make_archive(fmt, self.root / f"t.{fmt}", entries)
        dest = str(self.root / "out")
        os.makedirs(dest, exist_ok=True)
        archive = open_archive(apath)
        try:
            archive.verify_container()
            plan = plan_names(archive.entries)
            return plan, extract_and_verify(archive, plan, dest), dest
        finally:
            archive.close()

    def test_realistic_archive_restores_every_file(self):
        for fmt in FORMATS:
            with self.subTest(fmt=fmt):
                shutil.rmtree(os_path(str(self.root / "out")), ignore_errors=True)
                entries = realistic_entries()
                plan, result, dest = self.extract(fmt, entries)
                self.assertEqual(result.problems, [])
                self.assertEqual(result.files_verified, len(entries))
                self.assertEqual(result.files_on_disk, len(entries))
                self.assertEqual(read(dest, EMOJI_FILE), "emoji ok\n".encode())
                self.assertEqual(read(dest, LONG_FILE), b"long ok\n")
                self.assertGreaterEqual(result.long_paths, 1)

    def test_collision_keeps_both_versions(self):
        for fmt in FORMATS:
            with self.subTest(fmt=fmt):
                shutil.rmtree(os_path(str(self.root / "out")), ignore_errors=True)
                plan, result, dest = self.extract(fmt, realistic_entries())
                moved = COLLISION_UPPER[0].replace("Demo-App", "Demo-App (case-collision 2)")
                self.assertEqual(read(dest, "projects/demo-app/app.py"), b"lower projects/demo-app/app.py\n")
                self.assertEqual(read(dest, moved), b"UPPER projects/Demo-App/app.py\n")
                self.assertEqual(len(plan.renamed), len(COLLISION_UPPER))

    def test_unsafe_entry_is_never_written(self):
        plan, result, dest = self.extract("zip", [("../escaped.txt", b"x"), ("ok.txt", b"ok")])
        self.assertEqual(len(plan.blocked), 1)
        self.assertFalse((self.root / "escaped.txt").exists())
        self.assertEqual(result.files_verified, 1)

    def test_tar_symlink_is_skipped_never_created(self):
        path = make_tar_gz(self.root / "l.tar.gz", [("a.txt", b"a")], symlinks={"evil": "/etc/passwd"})
        plan, result, dest = self.extract("tar.gz", path=path)
        self.assertEqual(result.problems, [])
        self.assertEqual(len(plan.skipped_links), 1)
        self.assertFalse(os.path.lexists(os.path.join(dest, "evil")))

    def test_corrupted_tar_gz_is_caught(self):
        path = make_tar_gz(self.root / "c.tar.gz", [("a.txt", os.urandom(200_000))])
        data = bytearray(path.read_bytes())
        data[len(data) // 2] ^= 0xFF  # flip one byte in the middle of the compressed data
        path.write_bytes(bytes(data))
        with self.assertRaises(ArchiveError):
            archive = open_archive(path)
            try:
                archive.verify_container()
            finally:
                archive.close()

    def test_unknown_format_is_rejected(self):
        path = self.root / "x.bin"
        path.write_bytes(b"not an archive")
        with self.assertRaises(ArchiveError):
            open_archive(path)


if __name__ == "__main__":
    unittest.main()
