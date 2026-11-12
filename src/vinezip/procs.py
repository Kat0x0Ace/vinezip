"""Extra arguments for starting age / age-keygen.

`hide_windows` is switched on by the desktop app: on Windows, a windowed program that starts a console program
(age.exe) would otherwise flash a black console window for every run. The command line leaves it off so age keeps
writing its messages to your terminal.
"""
from __future__ import annotations

import subprocess
import sys

hide_windows = False


def extra(stderr=None) -> dict:
    """Keyword arguments for subprocess calls. `stderr`: a file to collect age's messages in (the app shows
    them under Copy details); None keeps the default (age writes straight to the terminal)."""
    kw: dict = {}
    if hide_windows and sys.platform == "win32":
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW
    if stderr is not None:
        kw["stderr"] = stderr
    return kw
