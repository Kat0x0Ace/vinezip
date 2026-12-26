"""Which age program gets used: the packaged app's own copy first, otherwise the one on PATH."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vinezip import tools


class FindTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def frozen(self):
        return mock.patch.multiple(sys, frozen=True, _MEIPASS=str(self.root), create=True)

    def exe(self, name):
        return self.root / "age" / (name + ".exe" if sys.platform == "win32" else name)

    def test_not_packaged_uses_path(self):
        with mock.patch("vinezip.tools.on_path", return_value="/on/path/age") as which:
            self.assertEqual(tools.find("age"), "/on/path/age")
            which.assert_called_once_with("age")
        self.assertIsNone(tools.bundled_dir())

    def test_packaged_copy_wins_over_path(self):
        for name in ("age", "age-keygen"):
            self.exe(name).parent.mkdir(exist_ok=True)
            self.exe(name).write_bytes(b"x")
        with self.frozen(), mock.patch("vinezip.tools.on_path", return_value="/on/path/age"):
            self.assertEqual(tools.find("age"), str(self.exe("age")))
            self.assertEqual(tools.find("age-keygen"), str(self.exe("age-keygen")))

    def test_packaged_but_missing_falls_back_to_path(self):
        with self.frozen(), mock.patch("vinezip.tools.on_path", return_value="/on/path/age"):
            self.assertEqual(tools.find("age"), "/on/path/age")

    def test_decrypt_and_encrypt_use_it(self):
        from vinezip import decrypt, encrypt
        with mock.patch("vinezip.tools.find", side_effect=lambda n: f"<{n}>"):
            self.assertEqual(decrypt.find_age(), "<age>")
            self.assertEqual(encrypt.find_age_keygen(), "<age-keygen>")


if __name__ == "__main__":
    unittest.main()
