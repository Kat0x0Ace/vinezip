"""After a run: offer to delete the key file and a proven-identical plaintext archive."""
from __future__ import annotations

import sys
from pathlib import Path


def offer_cleanup(key: Path, plaintext: Path | None, delete_after: bool, no_delete: bool, passed: bool) -> None:
    items: list[tuple[Path, str]] = []
    if key.exists():
        items.append((key, "your password manager keeps the master copy"))
    if passed and plaintext and plaintext.exists():
        items.append((plaintext, "plaintext - the verified .age backup contains it"))
    if not items or no_delete:
        _remind(items)
        return

    if not delete_after:
        if not sys.stdin.isatty():
            _remind(items)
            return
        print("\nDelete these now?")
        for path, why in items:
            print(f"  - {path}  ({why})")
        default_yes = passed
        try:
            answer = input(f"[{'Y/n' if default_yes else 'y/N'}] ").strip().lower()
        except EOFError:
            answer = "n"
        if not (answer in ("y", "yes") or (answer == "" and default_yes)):
            _remind(items)
            return

    for path, _ in items:
        try:
            path.unlink()
            print(f"Deleted {path}")
        except OSError as e:
            print(f"Couldn't delete {path} ({e.strerror}). Delete it by hand.", file=sys.stderr)


def _remind(items: list[tuple[Path, str]]) -> None:
    for path, _ in items:
        print(f"Reminder: {path} is still there - delete it when you're done.")
