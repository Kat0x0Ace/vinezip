"""Fixes from the security review before going public: each test pins one hole shut."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

from helpers import AgeTestCase
from vinezip import api, cleanup, decrypt, history, mark, settings, shell_menu, tools
from vinezip.extract import os_path
from vinezip.progress import Cancelled

PROGRAM = b"MZ" + b"\0" * 62 + b"PE\0\0" + b"\0" * 200  # starts like a Windows program


def downloaded(path: Path) -> None:
    """Give a file the "downloaded from the internet" mark, as a browser would."""
    if sys.platform == "win32":
        with open(os_path(str(path)) + mark.WINDOWS_STREAM, "w") as f:
            f.write("[ZoneTransfer]\nZoneId=3\n")
    elif sys.platform == "darwin":
        mark._mac_set(str(path), b"0083;00000000;Safari;")


class SafetyCheckEvenWhenTheUnzipFails(AgeTestCase, unittest.TestCase):
    """S1: one bad entry used to switch off the whole Safety check, the mark and the Defender scan."""

    def zip_with_one_damaged_entry(self) -> Path:
        z = self.root / "setup.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_STORED) as zf:  # stored: the bytes can be damaged in place
            zf.writestr("setup.exe", PROGRAM)
            zf.writestr("readme.txt", b"hello world, this file gets damaged")
        data = z.read_bytes().replace(b"hello world", b"HELLO WORLD")  # same length, wrong checksum
        z.write_bytes(data)
        downloaded(z)
        return z

    def test_a_damaged_entry_still_gets_the_safety_check_and_the_mark(self):
        res = api.extract(self.zip_with_one_damaged_entry(), self.root / "out", None, into_top=True)
        self.assertEqual(res.verdict, "FAIL")
        self.assertIsNotNone(res.outcome.safety, "the Safety check must run even when an entry failed")
        self.assertIn("setup.exe", {f.path for f in res.outcome.safety.flags})
        if mark.supported():
            self.assertIsNotNone(mark.read_mark(str(self.root / "out" / "setup.exe")))

    @unittest.skipUnless(mark.supported(), "no downloaded mark on this system")
    def test_files_written_before_a_cancel_keep_the_mark(self):
        z = self.root / "photos.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("setup.exe", PROGRAM)
        downloaded(z)

        def write_then_cancel(archive, plan, dest, progress):
            Path(dest, "setup.exe").write_bytes(PROGRAM)
            raise Cancelled()

        with mock.patch("vinezip.drill.extract_and_verify", side_effect=write_then_cancel):
            res = api.extract(z, self.root / "out", None, into_top=True)
        self.assertTrue(res.outcome.cancelled)
        self.assertIsNotNone(mark.read_mark(str(self.root / "out" / "setup.exe")))

    def test_a_password_protected_zip_is_refused_before_anything_is_written(self):
        z = self.root / "locked.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("secret.txt", b"data")
        # Python can't write a password-protected zip, so set the flag bit by hand (reading it would raise half-way)
        data = bytearray(z.read_bytes())
        for sig, flag_at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):  # local header, central directory
            i = data.find(sig)
            data[i + flag_at] |= 0x1
        z.write_bytes(bytes(data))
        res = api.extract(z, self.root / "out", None, into_top=True)
        self.assertEqual(res.verdict, "FAIL")
        self.assertIn("password-protected", res.outcome.fatal.what)
        self.assertFalse((self.root / "out" / "secret.txt").exists())


class ProgramsNeverComeFromTheCurrentFolder(unittest.TestCase):
    """S2: Windows looks in the current folder first, so an age.exe in Downloads would have been run."""

    def setUp(self):
        self.cwd, self.elsewhere = tempfile.mkdtemp(), tempfile.mkdtemp()
        self._old = os.getcwd()
        os.chdir(self.cwd)

    def tearDown(self):
        os.chdir(self._old)

    def fake_tool(self, folder: str) -> str:
        path = os.path.join(folder, "vz-fake-tool" + (".exe" if sys.platform == "win32" else ""))
        Path(path).write_bytes(b"")
        os.chmod(path, 0o755)
        return path

    def test_a_program_in_the_current_folder_is_ignored(self):
        self.fake_tool(self.cwd)
        with mock.patch.dict(os.environ, {"PATH": self.elsewhere}):
            self.assertIsNone(tools.on_path("vz-fake-tool"))
        real = self.fake_tool(self.elsewhere)
        with mock.patch.dict(os.environ, {"PATH": self.elsewhere}):
            self.assertEqual(os.path.normcase(tools.on_path("vz-fake-tool")), os.path.normcase(real))

    def test_a_relative_or_dot_path_entry_counts_as_the_current_folder(self):
        self.fake_tool(self.cwd)
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([".", "sub", ""])}):
            self.assertIsNone(tools.on_path("vz-fake-tool"))


class RightClickLaunchIgnoresTheClickedFolder(unittest.TestCase):
    """S3: `python -m` also loads code from the current folder unless -P is given."""

    def test_the_source_launcher_uses_minus_p(self):
        with mock.patch.object(sys, "frozen", False, create=True):
            _program, args = shell_menu.launcher()
        self.assertEqual(args, ["-P", "-m", "vinezip.app"])


class KeyIsNeverDeletedWithoutAskingAfterAFail(unittest.TestCase):
    """S4: --delete-after / after_pass=always used to delete the key even after a FAIL."""

    def test_delete_after_only_acts_on_a_pass(self):
        folder = Path(tempfile.mkdtemp())
        key = folder / "project.key"
        key.write_text("not a real key")
        items = [api.CleanupItem(key, "test")]
        with mock.patch("builtins.print"):
            cleanup.offer_cleanup(items, delete_after=True, no_delete=False, passed=False)
        self.assertTrue(key.exists(), "a failed check must never delete the key without asking")
        with mock.patch("builtins.print"):
            cleanup.offer_cleanup(items, delete_after=True, no_delete=False, passed=True)
        self.assertFalse(key.exists())


class DamagedFilesNeverStopVinezip(unittest.TestCase):
    """S5: a settings or history file that isn't text crashed vinezip instead of being treated as damaged."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self._env = mock.patch.dict(os.environ, {"VINEZIP_HOME": str(self.home)})
        self._env.start()

    def tearDown(self):
        self._env.stop()

    def test_a_settings_file_that_is_not_text_falls_back_to_defaults(self):
        path = settings.settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\xff\xfe\x00 not text")
        s = settings.load()
        self.assertEqual(s.check, settings.Settings().check)
        self.assertTrue(any("damaged" in w for w in s.warnings))

    def test_one_bad_byte_in_the_log_loses_only_its_own_line(self):
        path = history.log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'{"time": "2026-12-01T10:00:00", "verdict": "PASS"}\n\xff\xfe broken line\n')
        self.assertEqual([r["verdict"] for r in history.read_all()], ["PASS"])


class FileNamesAreNeverOptions(unittest.TestCase):
    """S6: a file named like an option ("-o") must reach age as a file, so paths are passed in full."""

    def test_age_gets_absolute_paths(self):
        folder = tempfile.mkdtemp()
        old = os.getcwd()
        os.chdir(folder)
        try:
            Path("-o.age").write_bytes(b"x")
            seen = {}

            def fake_run(progress, cmd, **kw):
                seen["cmd"] = cmd
                return 0

            with mock.patch.object(decrypt, "run_watched", side_effect=fake_run):
                decrypt.decrypt("age", Path("-o.age"), Path("-k.txt"), Path("--out"))
        finally:
            os.chdir(old)
        cmd = seen["cmd"]
        for value in (cmd[3], cmd[5], cmd[6]):  # identity, output, input
            self.assertTrue(os.path.isabs(value), value)
            self.assertFalse(value.startswith("-"), value)


class RunTitleSaysWhatIsHappening(unittest.TestCase):
    def test_a_full_check_and_a_quick_check_are_told_apart(self):
        from vinezip.app import run_model
        from vinezip.app import start_model as sm
        state = replace(sm.StartState(), action=sm.VERIFY, quick=False)
        self.assertEqual(run_model.run_title(state), "Checking your backup…")
        self.assertEqual(run_model.run_title(replace(state, quick=True)), "Quick-checking your backup…")


if __name__ == "__main__":
    unittest.main()
