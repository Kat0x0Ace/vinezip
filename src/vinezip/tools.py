"""Where the age and age-keygen programs come from.

A packaged app (PyInstaller) carries its own checksum-verified copies in an `age` folder next to its code. Those
are used first, so a downloaded release works without installing anything and a program called `age` placed
earlier on PATH can't stand in for the real one. Everywhere else (pip install, a dev checkout) it's PATH - but never
the current folder: Windows normally looks there first, so an `age.exe` sitting in Downloads would be run and handed
the key file's location.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def bundled_dir() -> Path | None:
    """The folder holding the bundled age programs, or None when not running as a packaged app."""
    if not getattr(sys, "frozen", False):
        return None
    base = getattr(sys, "_MEIPASS", None)
    return Path(base if base else Path(sys.executable).parent) / "age"


def find(name: str) -> str | None:
    """Full path of `name` ("age" / "age-keygen"): the bundled copy when packaged, else the one on PATH."""
    folder = bundled_dir()
    if folder is not None:
        exe = folder / (name + ".exe" if sys.platform == "win32" else name)
        if exe.is_file():
            return str(exe)
    return on_path(name)


def arg(path) -> str:
    """A file path as a command-line argument for age / age-keygen: always absolute, so a file named like an
    option ("-o", "--help") can't be taken as one."""
    return os.path.abspath(path)


def on_path(name: str) -> str | None:
    """Full path of program `name` from the folders listed in PATH, never from the current folder.
    shutil.which can't be told to skip it on Windows (it adds the current folder itself), so search by hand there.
    A relative or "." entry in PATH would also mean the current folder, so those are skipped too."""
    if sys.platform != "win32":
        return shutil.which(name, path=os.pathsep.join(
            d for d in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(d)))
    exts = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep) if e] or [".EXE"]
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        folder = folder.strip().strip('"')
        if not folder or not os.path.isabs(folder):
            continue
        for ext in exts:
            exe = os.path.join(folder, name + ext.lower())
            if os.path.isfile(exe):
                return exe
    return None
