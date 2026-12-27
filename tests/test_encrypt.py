"""Built-in encryption (key flow A): files and folders, end to end with the real age binary."""
import os
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from helpers import AgeTestCase, EMOJI_FILE, LONG_FILE, make_tar_gz, make_zip, realistic_entries
from vinezip.extract import os_path


def write(root: Path, rel: str, data: bytes) -> None:
    path = os_path(str(root.joinpath(*rel.split("/"))))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


class EncryptFile(AgeTestCase, unittest.TestCase):
    def test_encrypt_zip_then_verify_passes_and_offers_plaintext(self):
        self.keep_a_key_copy()
        src = make_zip(self.root / "backup.zip", realistic_entries())
        code, out = self.run_cli("encrypt", src, "--key", self.key, "--delete-after")
        self.assertEqual(code, 0, out)
        self.assertIn("ENCRYPT + CHECK - backup.zip.age", out)
        self.assertIn("identical to the backup's contents", out)
        self.assertTrue((self.root / "backup.zip.age").is_file())
        self.assertFalse(src.exists())  # checked plaintext deleted
        self.assertFalse(self.key.exists())
        self.assertFalse((self.root / "backup.zip.age.partial").exists())
        self.assert_no_plaintext_left()

    def test_encrypt_tar_gz_with_server_sidecar(self):
        import hashlib
        src = make_tar_gz(self.root / "b.tar.gz", [("a.md", b"a")])
        (self.root / "b.tar.gz.sha256").write_text(hashlib.sha256(src.read_bytes()).hexdigest() + "  b.tar.gz\n")
        code, out = self.run_cli("encrypt", src, "--key", self.key, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("   PASS\n", out)
        self.assertIn("checksum ....... MATCHES (b.tar.gz.sha256)", out)

    def test_never_overwrites_existing_age(self):
        src = make_zip(self.root / "backup.zip", [("a", b"a")])
        existing = self.root / "backup.zip.age"
        existing.write_bytes(b"precious")
        code, out = self.run_cli("encrypt", src, "--key", self.key)
        self.assertEqual(code, 2)
        self.assertIn("never overwrites", out)
        self.assertEqual(existing.read_bytes(), b"precious")

    def test_refuses_already_encrypted_and_fake_archives(self):
        src = make_zip(self.root / "backup.zip", [("a", b"a")])
        age_file = self.age_encrypt(src)
        code, out = self.run_cli("encrypt", age_file, "--key", self.key)
        self.assertEqual(code, 2)
        self.assertIn("already encrypted", out)
        junk = self.root / "notes.zip"  # named like an archive but isn't one: encrypting it would hide the damage
        junk.write_text("hi")
        code, out = self.run_cli("encrypt", junk, "--key", self.key)
        self.assertEqual(code, 2)
        self.assertIn("can't encrypt this file", out)
        self.assertIn("named like an archive", out)
        self.assertFalse((self.root / "notes.zip.age").exists())

    def test_any_single_file_encrypts_and_comes_back_identical(self):
        dump = self.root / "db-dump.sql"
        dump.write_bytes(b"insert into notes values (1);\n" * 500)
        code, out = self.run_cli("encrypt", dump, "--key", self.key, "--no-delete", "--no-log")
        self.assertEqual(code, 0, out)
        self.assertIn("one file, not an archive: db-dump.sql", out)
        self.assertIn("db-dump.sql is identical to the backup's contents", out)
        self.assertNotIn("not checked", out)  # the original was compared byte for byte instead
        self.assertTrue((self.root / "db-dump.sql.age").is_file())
        self.assertTrue(dump.is_file())  # --no-delete: the original stays

    def test_bad_key_file(self):
        src = make_zip(self.root / "backup.zip", [("a", b"a")])
        bad = self.root / "not-a-key.txt"
        bad.write_text("hello")
        code, out = self.run_cli("encrypt", src, "--key", bad)
        self.assertEqual(code, 2)
        self.assertIn("Couldn't get your public key", out)
        self.assertFalse((self.root / "backup.zip.age").exists())

    def test_failed_encryption_leaves_no_partial_file(self):
        src = make_zip(self.root / "backup.zip", [("a", b"a")])
        with mock.patch("vinezip.api.derive_recipients", return_value=["age1notarealrecipient"]):
            code, out = self.run_cli("encrypt", src, "--key", self.key)
        self.assertEqual(code, 1)
        self.assertIn("Encryption didn't finish", out)
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if p.name.startswith("backup.zip.")), [])
        self.assertTrue(src.exists())


class EncryptFolder(AgeTestCase, unittest.TestCase):
    def make_folder(self) -> Path:
        folder = self.root / "My Notes"
        for name, data in realistic_entries():
            if "Demo-App" not in name:  # a real Windows/Mac folder can't hold case collisions
                write(folder, name, data)
        return folder

    def test_folder_encrypts_and_matches_original_byte_for_byte(self):
        folder = self.make_folder()
        code, out = self.run_cli("encrypt", folder, "--key", self.key, "--delete-after")
        self.assertEqual(code, 0, out)
        dest = self.root / f"My Notes-{date.today().isoformat()}.tar.gz.age"
        self.assertTrue(dest.is_file(), out)
        self.assertIn("   PASS\n", out)
        self.assertIn("checksum ....... MATCHES (taken while encrypting)", out)
        self.assertIn("5/5 files identical to", out)
        self.assertTrue(folder.is_dir())  # the original folder is never offered for deletion
        self.assertTrue(os.path.exists(os_path(str(folder / LONG_FILE))))
        self.assert_no_plaintext_left()

    def test_folder_restore_gives_back_the_same_files(self):
        folder = self.make_folder()
        self.run_cli("encrypt", folder, "--key", self.key, "--no-delete")
        dest = next(self.root.glob("My Notes-*.tar.gz.age"))
        out_dir = self.root / "restored"
        code, out = self.run_cli("restore", dest, "--key", self.key, "--to", out_dir, "--no-delete")
        self.assertEqual(code, 0, out)
        with open(os_path(str(out_dir / "My Notes" / EMOJI_FILE)), "rb") as f:
            self.assertEqual(f.read(), "emoji ok\n".encode())

    def test_symlinks_are_reported_not_followed(self):
        folder = self.make_folder()
        try:
            os.symlink(self.root, folder / "escape-link", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("can't create symlinks here (Windows without developer mode)")
        code, out = self.run_cli("encrypt", folder, "--key", self.key, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS WITH WARNINGS", out)
        self.assertIn("NOT backed up", out)
        self.assertIn("escape-link", out)

    def test_empty_folder(self):
        empty = self.root / "empty"
        empty.mkdir()
        code, out = self.run_cli("encrypt", empty, "--key", self.key)
        self.assertEqual(code, 2)
        self.assertIn("That folder is empty", out)

    def test_missing_source(self):
        code, out = self.run_cli("encrypt", self.root / "nope", "--key", self.key)
        self.assertEqual(code, 2)
        self.assertIn("Nothing to encrypt there", out)


class DiscardLockedPartial(unittest.TestCase):
    """Right after age is stopped, Windows can still say the .partial is in use (error 32): retry, don't leave it."""

    def test_a_briefly_locked_partial_is_still_deleted(self):
        import tempfile
        from vinezip import encrypt
        part = Path(tempfile.mkdtemp()) / "x.age.partial"
        part.write_bytes(b"half")
        real_unlink, calls = Path.unlink, []

        def locked_twice(self, *a, **kw):
            calls.append(1)
            if len(calls) <= 2:
                raise PermissionError(13, "The process cannot access the file because it is being used")
            return real_unlink(self, *a, **kw)

        with mock.patch.object(Path, "unlink", locked_twice), mock.patch.object(encrypt, "DISCARD_WAIT", 0):
            encrypt._discard(part)
        self.assertFalse(part.exists())
        self.assertEqual(len(calls), 3)

    def test_a_file_that_stays_locked_gives_up_without_raising(self):
        from vinezip import encrypt
        with mock.patch.object(Path, "unlink", side_effect=PermissionError(13, "locked")) as unlink, \
                mock.patch.object(encrypt, "DISCARD_WAIT", 0):
            encrypt._discard(Path("never-deleted.partial"))
        self.assertEqual(unlink.call_count, encrypt.DISCARD_TRIES)


if __name__ == "__main__":
    unittest.main()
