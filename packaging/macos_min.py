"""The oldest macOS the packaged app can run on: the highest minimum among the bundled Qt packages.

Read from each installed wheel's tag (e.g. "cp310-abi3-macosx_14_0_universal2" -> 14.0), so the app's declared
minimum (LSMinimumSystemVersion) always matches the Qt it ships. Then an older Mac gets macOS's own clear
"needs a newer macOS" message instead of a crash.
"""
from __future__ import annotations

import re
from importlib import metadata

QT_DISTS = ("PySide6-Essentials", "shiboken6")
_MACOS_TAG = re.compile(r"macosx_(\d+)_(\d+)_")


def min_from_wheel_text(text: str) -> tuple[int, int] | None:
    """Highest macOS version named in a dist-info WHEEL file's Tag lines, or None if there's none."""
    found = [(int(a), int(b)) for line in text.splitlines() if line.startswith("Tag:")
             for a, b in _MACOS_TAG.findall(line)]
    return max(found) if found else None


def macos_minimum(dists=QT_DISTS) -> str:
    versions = []
    for name in dists:
        v = min_from_wheel_text(metadata.distribution(name).read_text("WHEEL") or "")
        if v is None:
            raise RuntimeError(f"{name} isn't a macOS wheel - can't tell which macOS it needs")
        versions.append(v)
    major, minor = max(versions)
    return f"{major}.{minor}"
