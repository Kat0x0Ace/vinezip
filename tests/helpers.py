"""Builders for synthetic test archives. Tests never touch real backups or real keys."""
from __future__ import annotations

import io
import tarfile
import warnings
import os
import zipfile
from pathlib import Path

from vinezip import shell_menu

# Never touch the real right-click menu: every test that switches it on or off (or presses "Reset to defaults")
# writes under this throwaway key in the current user's registry instead.
TEST_REGISTRY_ROOT = r"Software\vinezip-tests\Classes"
shell_menu.CLASSES = TEST_REGISTRY_ROOT
os.environ["VINEZIP_NO_SHELL_NOTIFY"] = "1"

# Generic names that reproduce each real-world failure mode.
EMOJI_FILE = "notes/📚 Reading/🧑🏻‍💻 Coding/🫆 sample note.md"  # emoji + skin tone + zero-width joiner
LONG_FILE = "notes/" + "/".join(["a-fairly-long-folder-name-for-testing"] * 7) + "/deep note.md"  # > 260 chars
COLLISION_LOWER = ["projects/demo-app/app.py", "projects/demo-app/README.md"]
COLLISION_UPPER = ["projects/Demo-App/app.py", "projects/Demo-App/README.md"]  # same names, different case


def make_zip(path: Path, entries: list[tuple[str, bytes]]) -> Path:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # duplicate-name entries are deliberate in some tests
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in entries:
                zf.writestr(name, data)
    return path


def dispose_window(win) -> None:
    """Close a test's main window AND delete it. close() only hides it: every hidden window left alive is restyled
    by each later test's app-wide setStyleSheet, so a full run got slower with each test (hours, not minutes)."""
    from PySide6.QtCore import QCoreApplication, QEvent
    win.close()
    win.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


class AgeTestCase:
    """Mixin for end-to-end tests: throwaway age key, sandboxed temp + log folders, CLI runner.
    Use as:  class T(AgeTestCase, unittest.TestCase)."""

    def setUp(self):
        import os, shutil, subprocess, tempfile
        from unittest import mock
        if not (shutil.which("age") and shutil.which("age-keygen")):
            if os.environ.get("VINEZIP_REQUIRE_AGE") == "1":
                self.fail("VINEZIP_REQUIRE_AGE=1 but age / age-keygen are not on PATH")
            self.skipTest("age / age-keygen not installed")
        self.tmp = tempfile.mkdtemp()
        self.root = Path(self.tmp).resolve()  # CI temp paths are 8.3 short names (Windows) or /var -> /private/var (Mac)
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
        import shutil, tempfile
        from vinezip.extract import os_path
        self._env.stop()
        tempfile.tempdir = self._old_tempdir
        shutil.rmtree(os_path(self.tmp), ignore_errors=True)

    def keep_a_key_copy(self) -> None:
        """Opt in to being offered the key for deletion (Settings: "I keep another copy"). Off by default."""
        from vinezip import settings
        s = settings.load()
        s.delete_key = "offer"
        settings.save(s)

    def run_cli(self, *args):
        import contextlib
        from vinezip.cli import main
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([*map(str, args)])
        text = out.getvalue() + err.getvalue()
        self.assertNotIn("Traceback", text)
        return code, text

    def age_encrypt(self, src: Path) -> Path:
        import subprocess
        dest = src.with_name(src.name + ".age")
        subprocess.run(["age", "-r", self.recipient, "-o", str(dest), str(src)], check=True)
        return dest

    def assert_no_plaintext_left(self):
        from vinezip.tempfiles import TEMP_PREFIX
        self.assertEqual([p.name for p in self.sandbox_temp.iterdir() if p.name.startswith(TEMP_PREFIX)], [])


def make_tar_gz(path: Path, entries: list[tuple[str, bytes]], symlinks: dict[str, str] | None = None,
                prefix: str = "./", mode: str = "w:gz") -> Path:
    """pax-format tar.gz like a Linux server makes, with a ./ root entry and optional symlinks.
    `mode`: "w:xz" / "w:bz2" / "w" for the other tar formats."""
    with tarfile.open(path, mode, format=tarfile.PAX_FORMAT) as tf:
        root = tarfile.TarInfo(prefix or ".")
        root.type = tarfile.DIRTYPE
        tf.addfile(root)
        for name, data in entries:
            info = tarfile.TarInfo(prefix + name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        for name, target in (symlinks or {}).items():
            link = tarfile.TarInfo(prefix + name)
            link.type, link.linkname = tarfile.SYMTYPE, target
            tf.addfile(link)
    return path


def make_archive(fmt: str, path: Path, entries: list[tuple[str, bytes]]) -> Path:
    return make_zip(path, entries) if fmt == "zip" else make_tar_gz(path, entries)


def realistic_entries() -> list[tuple[str, bytes]]:
    """Emoji + ZWJ names, a >260-char path, and a case collision with different contents."""
    entries = [(EMOJI_FILE, "emoji ok\n".encode()), (LONG_FILE, b"long ok\n"), ("plain.txt", b"plain\n")]
    entries += [(n, f"lower {n}\n".encode()) for n in COLLISION_LOWER]
    entries += [(n, f"UPPER {n}\n".encode()) for n in COLLISION_UPPER]
    return entries
