"""Keeps Explorer's right-click menu in step with the "Right-click menu" setting (Windows only).
The registry work is in vinezip.shell_menu; this adds the icon file, which needs Qt to draw."""
from __future__ import annotations

import sys
from pathlib import Path

from .. import shell_menu
from ..history import data_dir

ICON_NAME = "vinezip.ico"


def icon_file() -> Path | None:
    """The menu icon when running from source, written once next to the backup log. None = no icon (never a
    reason to leave the menu out). The packaged exe uses its own icon instead."""
    if getattr(sys, "frozen", False):
        return None
    path = data_dir() / ICON_NAME
    if path.is_file():
        return path
    try:
        from .icon_file import ico_bytes
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(ico_bytes((16, 20, 24, 32, 48)))  # menu sizes only
        return path
    except (OSError, RuntimeError):
        return None


def apply(on: bool, take_over: bool = False) -> str | None:
    """Add or remove the menu entries (`take_over`: also when another copy of vinezip made them). Returns a message
    for the user, or None when it worked."""
    if not shell_menu.supported():
        return None
    try:
        shell_menu.sync(on, icon_file() if on else None, take_over)
    except OSError as e:
        return f"Couldn't change the right-click menu ({e.strerror or e})."
    return None
