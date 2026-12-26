"""Command line, after a run: offer to delete the key file and a proven-identical plaintext archive.
What may be deleted is decided by api.cleanup_items(); this module only asks and reports."""
from __future__ import annotations

import sys

from .api import CleanupItem, delete_items


def offer_cleanup(items: list[CleanupItem], delete_after: bool, no_delete: bool, passed: bool) -> None:
    if not items or no_delete or (delete_after and not passed):  # deleting without asking: only after a pass
        _remind(items)
        return

    if not delete_after:
        if not sys.stdin.isatty():
            _remind(items)
            return
        print("\nDelete these now?")
        for item in items:
            print(f"  - {item.path}  ({item.why})")
        default_yes = passed
        try:
            answer = input(f"[{'Y/n' if default_yes else 'y/N'}] ").strip().lower()
        except EOFError:
            answer = "n"
        if not (answer in ("y", "yes") or (answer == "" and default_yes)):
            _remind(items)
            return

    for item, err in delete_items(items):
        if err:
            print(f"Couldn't delete {item.path} ({err}). Delete it by hand.", file=sys.stderr)
        else:
            print(f"Deleted {item.path}")


def _remind(items: list[CleanupItem]) -> None:
    for item in items:
        print(f"Reminder: {item.path} is still there - delete it when you're done.")
