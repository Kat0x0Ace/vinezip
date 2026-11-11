import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from helpers import COLLISION_UPPER, EMOJI_FILE, LONG_FILE, make_zip, realistic_entries
from vinezip.extract import extract_and_verify, os_path
from vinezip.names import plan_names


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

    def extract(self, entries):
        zpath = make_zip(self.root / "t.zip", entries)
        dest = str(self.root / "out")
        os.makedirs(dest)
        with zipfile.ZipFile(zpath) as zf:
            plan = plan_names(zf.infolist())
            return plan, extract_and_verify(zf, plan, dest), dest

    def test_realistic_archive_restores_every_file(self):
        entries = realistic_entries()
        plan, result, dest = self.extract(entries)
        self.assertEqual(result.problems, [])
        self.assertEqual(result.files_verified, len(entries))
        self.assertEqual(result.files_on_disk, len(entries))
        self.assertEqual(read(dest, EMOJI_FILE), "emoji ok\n".encode())
        self.assertEqual(read(dest, LONG_FILE), b"long ok\n")
        self.assertGreaterEqual(result.long_paths, 1)

    def test_collision_keeps_both_versions(self):
        plan, result, dest = self.extract(realistic_entries())
        moved = COLLISION_UPPER[0].replace("Demo-App", "Demo-App (case-collision 2)")
        self.assertEqual(read(dest, "projects/demo-app/app.py"), b"lower projects/demo-app/app.py\n")
        self.assertEqual(read(dest, moved), b"UPPER projects/Demo-App/app.py\n")
        self.assertEqual(len(plan.renamed), len(COLLISION_UPPER))

    def test_unsafe_entry_is_never_written(self):
        plan, result, dest = self.extract([("../escaped.txt", b"x"), ("ok.txt", b"ok")])
        self.assertEqual(len(plan.blocked), 1)
        self.assertFalse((self.root / "escaped.txt").exists())
        self.assertEqual(result.files_verified, 1)


if __name__ == "__main__":
    unittest.main()
