"""Command line, after a run: offer to delete the key file and a proven-identical plaintext archive.
What may be deleted is decided by api.cleanup_items(); this module only asks and reports.
An opt_in item (the key, unless delete_key=offer) is never deleted without its own explicit yes: not by
--delete-after, not by the "always" setting, and not by answering Enter."""
from __future__ import annotations

import sys

from .api import CleanupItem, delete_items


def offer_cleanup(items: list[CleanupItem], delete_after: bool, no_delete: bool, passed: bool) -> None:
    if not items or no_delete or (delete_after and not passed):  # deleting without asking: only after a pass
        _remind(items)
        return

    usual = [i for i in items if not i.opt_in]
    opt_in = [i for i in items if i.opt_in]
    if delete_after:
        _delete(usual)
        _remind(opt_in)
        return
    if not sys.stdin.isatty():
        _remind(items)
        return

    if usual:
        print("\nDelete these now?")
        for item in usual:
            print(f"  - {item.path}  ({item.why})")
        if _yes(default_yes=passed):
            _delete(usual)
        else:
            _remind(usual)
    for item in opt_in:
        print(f"\nAlso delete {item.path}? Only if you keep another copy - without it, every backup made with "
              "this key can't be opened.")
        if _yes(default_yes=False):
            _delete([item])
        else:
            _remind([item])


def _yes(default_yes: bool) -> bool:
    try:
        answer = input(f"[{'Y/n' if default_yes else 'y/N'}] ").strip().lower()
    except EOFError:
        answer = "n"
    return answer in ("y", "yes") or (answer == "" and default_yes)


def _delete(items: list[CleanupItem]) -> None:
    for item, err in delete_items(items):
        if err:
            print(f"Couldn't delete {item.path} ({err}). Delete it by hand.", file=sys.stderr)
        else:
            print(f"Deleted {item.path}")


def _remind(items: list[CleanupItem]) -> None:
    for item in items:
        if item.opt_in:
            print(f"Reminder: {item.path} is still there - delete it only if you keep another copy.")
        else:
            print(f"Reminder: {item.path} is still there - delete it when you're done.")
