"""Where the age and age-keygen programs come from.

A packaged app (PyInstaller) carries its own checksum-verified copies in an `age` folder next to its code. Those
are used first, so a downloaded release works without installing anything and a program called `age` placed
earlier on PATH can't stand in for the real one. Everywhere else (pip install, a dev checkout) it's PATH.
"""
from __future__ import annotations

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
    return shutil.which(name)
