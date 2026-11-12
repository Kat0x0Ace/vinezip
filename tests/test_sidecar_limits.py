"""A .sha256 sidecar is read only as far as needed: a huge or hostile file next to a backup can't eat memory."""
import builtins
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vinezip import decrypt

DIGEST = "ab" * 32


class SidecarLimits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.age = Path(self.tmp.name) / "backup.zip.age"
        self.age.write_bytes(b"x")
        self.sidecar = Path(self.tmp.name) / "backup.zip.sha256"

    def test_huge_sidecar_is_read_only_up_to_the_limit(self):
        with open(self.sidecar, "wb") as f:
            f.write(f"{DIGEST}  backup.zip\n".encode())
            f.write(b" " * (20 << 20))  # 20 MB of padding after the real line
        reads = []
        real_open = builtins.open

        def tracking_open(*args, **kwargs):
            fh = real_open(*args, **kwargs)
            real_read = fh.read

            def read(n=-1):
                reads.append(n)
                return real_read(n)
            fh.read = read
            return fh

        with mock.patch("builtins.open", tracking_open):
            ref = decrypt.find_reference_hash(self.age)
        self.assertEqual((ref.status, ref.sha256), ("found", DIGEST))
        self.assertTrue(reads and all(0 <= n <= decrypt.SIDECAR_MAX for n in reads), reads)

    def test_hash_beyond_the_limit_is_not_trusted(self):
        self.sidecar.write_bytes(b" " * decrypt.SIDECAR_MAX + DIGEST.encode())
        self.assertEqual(decrypt.find_reference_hash(self.age).status, "unreadable")


if __name__ == "__main__":
    unittest.main()
