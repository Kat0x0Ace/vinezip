"""One function per command: turn arguments into an api call, then print, log and offer clean-up.
The work itself (checks, encrypting, the drill) lives in api.py so the desktop app runs exactly the same code."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import api, history
from . import messages as m
from .api import EXIT_FAIL, EXIT_OK, EXIT_SETUP, RunResult
from .cleanup import offer_cleanup
from .progress import CLEANUP, Progress
from .report import render
from .settings import EXPLAIN, Settings, set_value, settings_path
from .settings import load as load_settings
from .settings import save as save_settings

__all__ = ["EXIT_OK", "EXIT_FAIL", "EXIT_SETUP", "load_settings_noisy", "cmd_verify", "cmd_restore",
           "cmd_encrypt", "cmd_zip", "cmd_settings", "cmd_history", "cmd_check"]


def setup_failed(problem: m.Problem) -> int:
    print("vinezip couldn't start:\n", file=sys.stderr)
    print(m.render(problem), file=sys.stderr)
    return EXIT_SETUP


def load_settings_noisy() -> Settings:
    """Load settings; any problem with the file is a one-line warning, never a reason to stop."""
    st = load_settings()
    for w in st.warnings:
        print(f"(settings: {w})", file=sys.stderr)
    return st


def _terminal_progress() -> Progress:
    """Print each step as it starts. (Per-file counts are for the app; a terminal would scroll forever.)"""
    def on_step(name: str, detail: str) -> None:
        if name != CLEANUP and detail:
            print(f"{detail} ...", flush=True)
    return Progress(on_step=on_step)


def _key_path(args: argparse.Namespace) -> Path:
    """--key wins; otherwise the key file from settings (or key.txt in the key folder, Downloads by default)."""
    return Path(args.key).expanduser() if args.key else args.settings.key_path()


def _cleanup_mode(args: argparse.Namespace) -> tuple[bool, bool]:
    """(delete without asking, never delete). Command-line flags override the after_pass setting."""
    if getattr(args, "delete_after", False):
        return True, False
    if getattr(args, "no_delete", False):
        return False, True
    choice = args.settings.after_pass
    return choice == "always", choice == "never"


def _resolve_quick(args: argparse.Namespace) -> bool:
    """--quick / --full win; otherwise the 'check' setting. 'ask' asks in a terminal and runs full otherwise."""
    if args.quick:
        return True
    if args.full:
        return False
    choice = args.settings.check
    if choice != "ask":
        return choice == "quick"
    if not sys.stdin.isatty():
        return False
    try:
        answer = input("Full test-restore or quick check? [F/q] ").strip().lower()
    except EOFError:
        return False
    return answer in ("q", "quick")


def _finish(args: argparse.Namespace, res: RunResult) -> int:
    if res.problem:
        return setup_failed(res.problem)
    if res.stopped:
        print(m.render(res.stopped), file=sys.stderr)
        return res.exit_code
    print()
    print(render(res.outcome))
    if not getattr(args, "no_log", False):
        if err := api.log_run(res, args.settings):
            print(f"(note: {err} - the check itself is unaffected)", file=sys.stderr)
    delete_after, no_delete = _cleanup_mode(args)
    offer_cleanup(api.cleanup_items(res, args.settings.offer_key_deletion), delete_after, no_delete, passed=res.passed)
    return res.exit_code


# ---------- verify / restore / encrypt ----------

def cmd_verify(args: argparse.Namespace) -> int:
    if args.keep:  # older spelling of "restore --to"
        args.to = args.keep
        return cmd_restore(args)
    age_file, key = Path(args.backup).expanduser(), _key_path(args)
    if problem := api.check_backup(age_file) or api.check_key(key):
        return setup_failed(problem)  # before asking "full or quick?" about a file that can't be checked
    quick = _resolve_quick(args)
    return _finish(args, api.verify(age_file, key, quick=quick, expect_sha256=args.expect_sha256,
                                    progress=_terminal_progress(), fingerprint_off=args.settings.fingerprint_off))


def cmd_restore(args: argparse.Namespace) -> int:
    """`extract` (and its older name `restore`): an .age backup is decrypted first, a plain archive isn't."""
    source, key, to = Path(args.backup).expanduser(), _key_path(args), Path(args.to).expanduser()
    unpack = not getattr(args, "no_unpack", False)  # verify --keep (old spelling) comes here too
    print(f"{'Extracting' if unpack else 'Restoring'} {source.name} into {to}"
          + ("" if unpack else " without unpacking"), flush=True)
    return _finish(args, api.extract(source, to, key, expect_sha256=args.expect_sha256,
                                     progress=_terminal_progress(), fingerprint_off=args.settings.fingerprint_off,
                                     unpack=unpack))


def cmd_zip(args: argparse.Namespace) -> int:
    folder = Path(args.folder).expanduser()
    output = Path(args.output).expanduser() if args.output else None
    print(f"Zipping {folder.name} (not encrypted)", flush=True)
    return _finish(args, api.zip_and_verify(folder, output=output, progress=_terminal_progress()))


def cmd_encrypt(args: argparse.Namespace) -> int:
    src, key = Path(args.source).expanduser(), _key_path(args)
    output = Path(args.output).expanduser() if args.output else None
    return _finish(args, api.encrypt(src, key, output=output, expect_sha256=args.expect_sha256,
                                     progress=_terminal_progress(), fingerprint_off=args.settings.fingerprint_off))


# ---------- settings ----------

def cmd_settings(args: argparse.Namespace) -> int:
    st = args.settings
    changes = args.changes or []
    if changes == ["reset"]:
        st = Settings()
    elif changes:
        for change in changes:  # validate everything before saving anything
            key, sep, value = change.partition("=")
            if not sep:
                print("vinezip settings: write changes as name=value, e.g.  vinezip settings log=30", file=sys.stderr)
                return EXIT_SETUP
            if err := set_value(st, key.strip(), value.strip()):
                print(f"vinezip settings: {err}", file=sys.stderr)
                return EXIT_SETUP
    if changes:
        try:
            save_settings(st)
        except OSError as e:
            print(f"vinezip settings: couldn't save ({e.strerror}). Nothing was changed.", file=sys.stderr)
            return EXIT_FAIL
        print("Saved." if changes != ["reset"] else "Settings reset to defaults.")
    print(f"Settings ({settings_path()}):")
    for key, value in st.to_dict().items():
        print(f"  {key:<11} = {value:<10}  {EXPLAIN[key]}")
    print("\nChange one with:  vinezip settings log=30      Reset all:  vinezip settings reset")
    return EXIT_OK


# ---------- history / check ----------

def cmd_history(args: argparse.Namespace) -> int:
    records = history.read_all()
    if not records:
        print(f"No backups logged on this computer yet.\n(The log lives at {history.log_path()})")
        return EXIT_OK
    shown = list(reversed(records))[: args.limit]
    print(f"{'WHEN':<17} {'ACTION':<8} {'VERDICT':<19} {'FILES':>6}  BACKUP")
    for r in shown:
        files = "" if r.get("files") is None else f"{r['files']:,}"
        print(f"{history.local_time(r):<17} {r.get('action', '?'):<8} {r.get('verdict', '?'):<19} {files:>6}  {r.get('backup', '?')}")
    if len(records) > len(shown):
        print(f"... {len(records) - len(shown)} older entries (use --limit)")
    print(f"\nLog: {history.log_path()}")
    return EXIT_OK


def cmd_check(args: argparse.Namespace) -> int:
    path = Path(args.backup).expanduser()
    if path.is_file():
        print(f"Fingerprinting {path.name} ...", flush=True)
    found = api.check_download(path)
    if isinstance(found, m.Problem):
        return setup_failed(found)
    if not found.matches:
        print(f"\nNOT IN YOUR LOG - this exact file was never checked on this computer.\n"
              f"  sha256 {found.sha256}\n"
              f"  If you expected a match, the file may have changed (e.g. in cloud storage).\n"
              f"  Run: vinezip verify \"{path}\" --key <key.txt>")
        return EXIT_FAIL
    last = found.last
    print(f"\n{'MATCH' if found.good else 'MATCH - BUT IT FAILED'} - identical to the backup you checked on "
          f"{history.local_time(last)} ({last.get('action')}: {last.get('verdict')}).\n  sha256 {found.sha256}")
    return EXIT_OK if found.good else EXIT_FAIL
