"""End-to-end: real `age` binary, throwaway key, synthetic backup.
Skipped if age isn't installed — unless VINEZIP_REQUIRE_AGE=1 (set in CI), where that's a failure."""
import contextlib
import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import make_tar_gz, make_zip, realistic_entries
from vinezip.cli import main
from vinezip.tempfiles import TEMP_PREFIX
from vinezip.extract import os_path

HAVE_AGE = bool(shutil.which("age") and shutil.which("age-keygen"))
REQUIRE_AGE = os.environ.get("VINEZIP_REQUIRE_AGE") == "1"


@unittest.skipUnless(HAVE_AGE or REQUIRE_AGE, "age / age-keygen not installed")
class RestoreDrill(unittest.TestCase):
    def keep_a_key_copy(self) -> None:
        """Opt in to being offered the key for deletion (Settings: "I keep another copy"). Off by default."""
        from vinezip import settings
        s = settings.load()
        s.delete_key = "offer"
        settings.save(s)

    def setUp(self):
        if not HAVE_AGE:
            self.fail("VINEZIP_REQUIRE_AGE=1 but age / age-keygen are not on PATH")
        self.tmp = tempfile.mkdtemp()
        self.root = Path(self.tmp)
        # Isolate vinezip's own temp folders so we can assert they get cleaned up.
        self.sandbox_temp = self.root / "systemp"
        self.sandbox_temp.mkdir()
        self._old_tempdir, tempfile.tempdir = tempfile.tempdir, str(self.sandbox_temp)
        self._env = mock.patch.dict(os.environ, {"VINEZIP_HOME": str(self.root / "vzhome")})
        self._env.start()

        self.key = self.root / "key.txt"
        subprocess.run(["age-keygen", "-o", str(self.key)], check=True, capture_output=True)
        self.recipient = subprocess.run(["age-keygen", "-y", str(self.key)], check=True,
                                        capture_output=True, text=True).stdout.strip()

    def tearDown(self):
        self._env.stop()
        tempfile.tempdir = self._old_tempdir
        shutil.rmtree(os_path(self.tmp), ignore_errors=True)

    # ---- helpers ----

    def encrypt(self, entries, name="backup.zip", keep_zip=False):
        zpath = make_zip(self.root / name, entries)
        age_path = self.root / (name + ".age")
        subprocess.run(["age", "-r", self.recipient, "-o", str(age_path), str(zpath)], check=True)
        digest = hashlib.sha256(zpath.read_bytes()).hexdigest()
        if not keep_zip:
            zpath.unlink()
        return age_path, digest

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([*map(str, args)])
        text = out.getvalue() + err.getvalue()
        self.assertNotIn("Traceback", text)  # errors must always be friendly
        return code, text

    def assert_no_plaintext_left(self):
        self.assertEqual([p.name for p in self.sandbox_temp.iterdir() if p.name.startswith(TEMP_PREFIX)], [])

    # ---- happy paths ----

    def test_clean_backup_with_matching_hash_passes(self):
        age_path, digest = self.encrypt([("a.txt", b"a"), ("📅 Daily/note.md", b"n")])
        code, out = self.run_cli(age_path, "--key", self.key, "--expect-sha256", digest, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("   PASS\n", out)
        self.assertIn("2/2 files checked (", out)
        self.assertIn("safe to upload. If backup.zip.age isn't in your cloud storage yet, upload it", out)
        self.assert_no_plaintext_left()

    def test_realistic_backup_passes_with_warnings_and_reports_renames(self):
        age_path, _ = self.encrypt(realistic_entries())
        code, out = self.run_cli(age_path, "--key", self.key, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS WITH WARNINGS", out)
        self.assertIn("case-collision", out)
        self.assertIn("download not compared (optional)", out)
        self.assert_no_plaintext_left()

    def test_keep_restores_files(self):
        age_path, _ = self.encrypt([("📚 Reading/x.md", b"x")])
        keep = self.root / "restored"
        code, out = self.run_cli(age_path, "--key", self.key, "--keep", keep, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertEqual((keep / "📚 Reading" / "x.md").read_bytes(), b"x")

    # ---- server hash sidecar ----

    def test_sidecar_utf8_is_picked_up(self):
        age_path, digest = self.encrypt([("a.txt", b"a")])
        (self.root / "backup.zip.sha256").write_text(f"{digest}  backup.zip\n", encoding="utf-8")
        code, out = self.run_cli(age_path, "--key", self.key, "--no-delete")
        self.assertIn("MATCHES (backup.zip.sha256)", out)
        self.assertEqual(code, 0, out)

    def test_sidecar_utf16_from_powershell_redirect_is_picked_up(self):
        age_path, digest = self.encrypt([("a.txt", b"a")])
        (self.root / "backup.zip.sha256").write_text(f"{digest}  backup.zip\r\n", encoding="utf-16")
        code, out = self.run_cli(age_path, "--key", self.key, "--no-delete")
        self.assertIn("MATCHES (backup.zip.sha256)", out)

    def test_unreadable_sidecar_is_a_loud_warning_not_silent(self):
        age_path, _ = self.encrypt([("a.txt", b"a")])
        (self.root / "backup.zip.sha256").write_text("not a hash\n")
        code, out = self.run_cli(age_path, "--key", self.key, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("couldn't be read", out)
        self.assertIn("NOT checked", out)

    def test_hash_mismatch_fails_with_steps(self):
        age_path, _ = self.encrypt([("a.txt", b"a")])
        code, out = self.run_cli(age_path, "--key", self.key, "--expect-sha256", "0" * 64, "--no-delete")
        self.assertEqual(code, 1)
        self.assertIn("DOES NOT MATCH", out)
        self.assertIn("Get the backup again from where it was made", out)
        self.assertNotIn("scp", out)
        self.assert_no_plaintext_left()

    # ---- deleting key + plaintext zip ----

    def test_pass_deletes_key_and_verified_zip(self):
        self.keep_a_key_copy()
        age_path, _ = self.encrypt([("a.txt", b"a")], keep_zip=True)
        code, out = self.run_cli(age_path, "--key", self.key, "--delete-after")
        self.assertEqual(code, 0, out)
        self.assertIn("identical to the backup's contents", out)
        self.assertFalse(self.key.exists())
        self.assertFalse((self.root / "backup.zip").exists())
        self.assertTrue(age_path.exists())

    def test_zip_that_differs_is_never_deleted(self):
        age_path, _ = self.encrypt([("a.txt", b"a")], keep_zip=True)
        make_zip(self.root / "backup.zip", [("other.txt", b"different")])  # replaced after encrypting
        code, out = self.run_cli(age_path, "--key", self.key, "--delete-after")
        self.assertEqual(code, 0, out)
        self.assertIn("doesn't match the backup", out)
        self.assertTrue((self.root / "backup.zip").exists())

    def test_fail_never_deletes_zip(self):
        age_path, _ = self.encrypt([("a.txt", b"a")], keep_zip=True)
        code, out = self.run_cli(age_path, "--key", self.key, "--expect-sha256", "0" * 64, "--delete-after")
        self.assertEqual(code, 1)
        self.assertTrue((self.root / "backup.zip").exists())

    def test_no_delete_prints_reminder(self):
        self.keep_a_key_copy()
        age_path, _ = self.encrypt([("a.txt", b"a")])
        code, out = self.run_cli(age_path, "--key", self.key, "--no-delete")
        self.assertIn("Reminder:", out)
        self.assertTrue(self.key.exists())

    # ---- failures are explained, never crashes ----

    def test_wrong_key(self):
        age_path, _ = self.encrypt([("a.txt", b"a")])
        other = self.root / "other.txt"
        subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
        code, out = self.run_cli(age_path, "--key", other, "--no-delete")
        self.assertEqual(code, 1)
        self.assertIn("The key can't unlock this backup", out)
        self.assert_no_plaintext_left()

    def test_unsafe_entry_fails_drill(self):
        age_path, _ = self.encrypt([("../escape.txt", b"x"), ("ok.txt", b"ok")])
        code, out = self.run_cli(age_path, "--key", self.key, "--no-delete")
        self.assertEqual(code, 1)
        self.assertIn("BLOCKED 1 unsafe", out)

    def test_backup_not_found_lists_nearby_backups(self):
        self.encrypt([("a.txt", b"a")])
        code, out = self.run_cli(self.root / "typo.zip.age", "--key", self.key)
        self.assertEqual(code, 2)
        self.assertIn("Backup file not found", out)
        self.assertIn("backup.zip.age", out)

    def test_plain_zip_instead_of_age_file(self):
        zpath = make_zip(self.root / "plain.zip", [("a.txt", b"a")])
        code, out = self.run_cli(zpath, "--key", self.key)
        self.assertEqual(code, 2)
        self.assertIn("isn't encrypted yet", out)

    def test_random_file_instead_of_age_file(self):
        junk = self.root / "junk.bin"
        junk.write_bytes(b"hello")
        code, out = self.run_cli(junk, "--key", self.key)
        self.assertEqual(code, 2)
        self.assertIn("isn't an age-encrypted file", out)

    # ---- tar.gz backups ----

    def encrypt_tar(self, entries, name="notes.tar.gz", symlinks=None):
        tpath = make_tar_gz(self.root / name, entries, symlinks=symlinks)
        age_path = self.root / (name + ".age")
        subprocess.run(["age", "-r", self.recipient, "-o", str(age_path), str(tpath)], check=True)
        return age_path, tpath, hashlib.sha256(tpath.read_bytes()).hexdigest()

    def test_tar_gz_backup_passes_and_deletes_plaintext(self):
        self.keep_a_key_copy()
        age_path, tpath, digest = self.encrypt_tar([("📚 Reading/x.md", b"x"), ("b.md", b"b")])
        (self.root / "notes.tar.gz.sha256").write_text(f"{digest}  notes.tar.gz\n")
        code, out = self.run_cli(age_path, "--key", self.key, "--delete-after")
        self.assertEqual(code, 0, out)
        self.assertIn("   PASS\n", out)
        self.assertIn("format ......... tar.gz", out)
        self.assertIn("2/2 files checked (", out)
        self.assertFalse(tpath.exists())
        self.assertFalse(self.key.exists())
        self.assert_no_plaintext_left()

    def test_tar_gz_with_realistic_names(self):
        age_path, _, _ = self.encrypt_tar(realistic_entries())
        code, out = self.run_cli(age_path, "--key", self.key, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn(f"{len(realistic_entries())}/{len(realistic_entries())} files checked (", out)
        self.assertIn("case-collision", out)

    def test_tar_gz_symlink_is_a_warning(self):
        age_path, _, digest = self.encrypt_tar([("a.md", b"a")], symlinks={"latest": "a.md"})
        code, out = self.run_cli(age_path, "--key", self.key, "--expect-sha256", digest, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS WITH WARNINGS", out)
        self.assertIn("1 links not restored", out)

    def test_missing_key(self):
        age_path, _ = self.encrypt([("a.txt", b"a")])
        code, out = self.run_cli(age_path, "--key", self.root / "nope.txt")
        self.assertEqual(code, 2)
        self.assertIn("Copy your key file there", out)

    def test_age_not_installed(self):
        age_path, _ = self.encrypt([("a.txt", b"a")])
        with mock.patch("vinezip.api.find_age", return_value=None):
            code, out = self.run_cli(age_path, "--key", self.key)
        self.assertEqual(code, 2)
        self.assertIn("age is not installed", out)

    def test_unexpected_error_is_friendly_and_cleans_up(self):
        age_path, _ = self.encrypt([("a.txt", b"a")])
        with mock.patch("vinezip.drill.extract_and_verify", side_effect=RuntimeError("boom")):
            code, out = self.run_cli(age_path, "--key", self.key, "--no-delete")
        self.assertEqual(code, 1)
        self.assertIn("Unexpected error", out)
        self.assertIn("--debug", out)
        self.assert_no_plaintext_left()


if __name__ == "__main__":
    unittest.main()
