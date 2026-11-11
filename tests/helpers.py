"""Builders for synthetic test archives. Tests never touch real backups or real keys."""
from __future__ import annotations

import warnings
import zipfile
from pathlib import Path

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


def realistic_entries() -> list[tuple[str, bytes]]:
    """Emoji + ZWJ names, a >260-char path, and a case collision with different contents."""
    entries = [(EMOJI_FILE, "emoji ok\n".encode()), (LONG_FILE, b"long ok\n"), ("plain.txt", b"plain\n")]
    entries += [(n, f"lower {n}\n".encode()) for n in COLLISION_LOWER]
    entries += [(n, f"UPPER {n}\n".encode()) for n in COLLISION_UPPER]
    return entries
