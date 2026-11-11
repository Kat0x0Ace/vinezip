"""Quick verify, the local backup log, and `check`."""
import json
import unittest

from helpers import AgeTestCase, make_tar_gz, make_zip, realistic_entries
from vinezip import history


class QuickVerify(AgeTestCase, unittest.TestCase):
    def test_quick_tar_gz_checks_everything_in_place(self):
        age_file = self.age_encrypt(make_tar_gz(self.root / "b.tar.gz", realistic_entries()))
        code, out = self.run_cli("verify", age_file, "--key", self.key, "--quick", "--no-delete")
        self.assertEqual(code, 0, out)
        n = len(realistic_entries())
        self.assertIn(f"{n}/{n} files checked in place", out)
        self.assertIn("would be renamed on restore", out)
        self.assert_no_plaintext_left()

    def test_quick_zip(self):
        age_file = self.age_encrypt(make_zip(self.root / "b.zip", [("a.txt", b"a"), ("b/c.txt", b"c")]))
        code, out = self.run_cli("verify", age_file, "--key", self.key, "--quick", "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("2/2 files checked in place", out)
        self.assert_no_plaintext_left()

    def test_quick_wrong_key(self):
        import subprocess
        age_file = self.age_encrypt(make_tar_gz(self.root / "b.tar.gz", [("a", b"a")]))
        other = self.root / "other.txt"
        subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
        code, out = self.run_cli("verify", age_file, "--key", other, "--quick", "--no-delete")
        self.assertEqual(code, 1)
        self.assertIn("The key can't unlock this backup", out)

    def test_quick_blocks_unsafe_entries(self):
        age_file = self.age_encrypt(make_zip(self.root / "b.zip", [("../x", b"x"), ("ok", b"ok")]))
        code, out = self.run_cli("verify", age_file, "--key", self.key, "--quick", "--no-delete")
        self.assertEqual(code, 1)
        self.assertIn("BLOCKED 1 unsafe", out)

    def test_quick_fingerprint_matches_full(self):
        import hashlib
        src = make_tar_gz(self.root / "b.tar.gz", [("a", b"a" * 5000)])
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        age_file = self.age_encrypt(src)
        code, out = self.run_cli("verify", age_file, "--key", self.key, "--quick", "--expect-sha256", digest, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("MATCHES", out)


class BackupLog(AgeTestCase, unittest.TestCase):
    def test_runs_are_logged_and_check_recognises_the_file(self):
        age_file = self.age_encrypt(make_zip(self.root / "b.zip", [("secret-inner-name.txt", b"a")]))
        self.run_cli("verify", age_file, "--key", self.key, "--no-delete")
        records = history.read_all()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["backup"], "b.zip.age")
        self.assertEqual(records[0]["action"], "verify")
        self.assertEqual(records[0]["files"], 1)
        # privacy: no paths, no key, no names from inside the backup
        raw = history.log_path().read_text(encoding="utf-8")
        for leak in ("secret-inner-name", "key.txt", str(self.root)):
            self.assertNotIn(leak, raw)

        code, out = self.run_cli("check", age_file)
        self.assertEqual(code, 0, out)
        self.assertIn("MATCH - identical to the backup you checked", out)

        code, out = self.run_cli("history")
        self.assertEqual(code, 0)
        self.assertIn("b.zip.age", out)

    def test_check_unknown_or_changed_file(self):
        age_file = self.age_encrypt(make_zip(self.root / "b.zip", [("a", b"a")]))
        self.run_cli("verify", age_file, "--key", self.key, "--no-delete")
        age_file.write_bytes(age_file.read_bytes() + b"x")  # e.g. altered in cloud storage
        code, out = self.run_cli("check", age_file)
        self.assertEqual(code, 1)
        self.assertIn("NOT IN YOUR LOG", out)

    def test_no_log_flag(self):
        age_file = self.age_encrypt(make_zip(self.root / "b.zip", [("a", b"a")]))
        self.run_cli("verify", age_file, "--key", self.key, "--no-delete", "--no-log")
        self.assertEqual(history.read_all(), [])

    def test_damaged_log_lines_are_skipped(self):
        path = history.log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('not json\n{"time": "2026-01-01T00:00:00+00:00", "backup": "x.age"}\n', encoding="utf-8")
        self.assertEqual([r["backup"] for r in history.read_all()], ["x.age"])
        code, out = self.run_cli("history")
        self.assertIn("x.age", out)

    def test_empty_history(self):
        code, out = self.run_cli("history")
        self.assertEqual(code, 0)
        self.assertIn("No backups logged", out)


if __name__ == "__main__":
    unittest.main()
