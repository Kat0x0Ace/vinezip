"""One function per command: setup checks, run, report, log, clean-up offer."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

from . import drill, history
from . import messages as m
from .archive import detect_format
from .cleanup import offer_cleanup
from .decrypt import SHA256_RE, find_age, looks_like_age_file, sha256_file
from .encrypt import EncryptError, KeyFileError, derive_recipients, encrypt_file, encrypt_folder, find_age_keygen
from .report import FAIL, DrillOutcome, render, verdict
from .settings import EXPLAIN, Settings, set_value, settings_path
from .settings import load as load_settings
from .settings import save as save_settings
from .tempfiles import remove_stale_tempdirs

EXIT_OK, EXIT_FAIL, EXIT_SETUP = 0, 1, 2


def setup_failed(problem: m.Problem) -> int:
    print("vinezip couldn't start:\n", file=sys.stderr)
    print(m.render(problem), file=sys.stderr)
    return EXIT_SETUP


def stopped(problem: m.Problem) -> int:
    print(m.render(problem), file=sys.stderr)
    return EXIT_FAIL


# ---------- shared checks ----------

def _check_tools_and_key(key: Path, need_keygen: bool = False) -> m.Problem | None:
    if not key.is_file():
        return m.key_not_found(str(key))
    if not find_age() or (need_keygen and not find_age_keygen()):
        return m.age_missing()
    return None


def _nearby_backups(path: Path) -> list[str]:
    try:
        return sorted(p.name for p in path.parent.glob("*.age"))
    except OSError:
        return []


def _check_age_backup(age_file: Path) -> m.Problem | None:
    if not age_file.is_file():
        return m.backup_not_found(str(age_file), _nearby_backups(age_file))
    try:
        if not looks_like_age_file(age_file):
            return m.unencrypted_backup(str(age_file)) if detect_format(age_file) else m.not_an_age_file(str(age_file))
    except OSError as e:
        return m.os_error(f"couldn't read {age_file}: {e.strerror}")
    return None


def _check_space(needed: int, where: str) -> m.Problem | None:
    free = shutil.disk_usage(where).free
    return m.not_enough_space(needed, free, where) if needed > free else None


def _check_empty_folder(path: str | None) -> m.Problem | None:
    if path and os.path.exists(path) and os.listdir(path):
        return m.keep_folder_not_empty(path)
    return None


def _new_outcome(name: str, action: str, quick: bool = False) -> DrillOutcome:
    outcome = DrillOutcome(backup_name=name, action=action, quick=quick, age_bin=find_age())
    if stale := remove_stale_tempdirs():
        outcome.notes.append(f"removed {stale} leftover temp folder(s) from an earlier interrupted run")
    return outcome


def load_settings_noisy() -> Settings:
    """Load settings; any problem with the file is a one-line warning, never a reason to stop."""
    st = load_settings()
    for w in st.warnings:
        print(f"(settings: {w})", file=sys.stderr)
    return st


def _key_path(args: argparse.Namespace) -> Path:
    """--key wins; otherwise key.txt in the key folder from settings (Downloads by default)."""
    return Path(args.key).expanduser() if args.key else args.settings.key_file()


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


def _finish(args: argparse.Namespace, outcome: DrillOutcome, key: Path, age_file: Path,
            plaintext: Path | None) -> int:
    print()
    print(render(outcome))
    v = verdict(outcome)
    if not getattr(args, "no_log", False):
        _log(outcome, age_file, v, args.settings)
    delete_after, no_delete = _cleanup_mode(args)
    offer_cleanup(key, plaintext, delete_after, no_delete, passed=v != FAIL)
    return EXIT_FAIL if v == FAIL else EXIT_OK


def _log(outcome: DrillOutcome, age_file: Path, v: str, st: Settings) -> None:
    days = st.log_days
    if days == 0:  # "don't keep a log": record nothing and remove what's there
        err = history.delete_log()
    else:
        try:
            age_sha = sha256_file(age_file) if age_file.is_file() else None
        except OSError:
            age_sha = None
        files = outcome.extract.files_verified if outcome.extract else None
        err = history.append(outcome.action, age_file.name, v, age_sha, outcome.sha256, files)
        if not err and days:
            err = history.prune(days)
    if err:
        print(f"(note: {err} - the check itself is unaffected)", file=sys.stderr)


# ---------- verify ----------

def cmd_verify(args: argparse.Namespace) -> int:
    if args.keep:  # older spelling of "restore --to"
        args.to = args.keep
        return cmd_restore(args)
    age_file, key = Path(args.backup).expanduser(), _key_path(args)
    problem = (_check_age_backup(age_file) or _check_tools_and_key(key)
               or (m.bad_expected_hash() if args.expect_sha256 and not SHA256_RE.match(args.expect_sha256) else None)
               or _check_space(age_file.stat().st_size, tempfile.gettempdir()))
    if problem:
        return setup_failed(problem)

    quick = _resolve_quick(args)
    outcome = _new_outcome(age_file.name, "verify", quick=quick)
    drill.set_reference(outcome, age_file, args.expect_sha256)
    mode = "Quick-verifying" if quick else "Running restore drill on"
    print(f"{mode} {age_file.name} ...", flush=True)
    drill.run(outcome, age_file, key, quick=quick)
    plaintext = drill.check_plaintext(age_file, outcome)
    return _finish(args, outcome, key, age_file, plaintext)


# ---------- restore ----------

def cmd_restore(args: argparse.Namespace) -> int:
    age_file, key = Path(args.backup).expanduser(), _key_path(args)
    to = str(Path(args.to).expanduser())
    problem = (_check_age_backup(age_file) or _check_tools_and_key(key) or _check_empty_folder(to)
               or (m.bad_expected_hash() if args.expect_sha256 and not SHA256_RE.match(args.expect_sha256) else None)
               or _check_space(age_file.stat().st_size, tempfile.gettempdir()))
    if problem:
        return setup_failed(problem)

    outcome = _new_outcome(age_file.name, "restore")
    drill.set_reference(outcome, age_file, args.expect_sha256)
    print(f"Restoring {age_file.name} into {to} ...", flush=True)
    drill.run(outcome, age_file, key, keep=to)
    if outcome.fatal:
        outcome.notes.append(f"restore failed - {to} may hold a partial restore")
    return _finish(args, outcome, key, age_file, None)


# ---------- encrypt ----------

def cmd_encrypt(args: argparse.Namespace) -> int:
    src, key = Path(args.source).expanduser(), _key_path(args)
    if not src.exists():
        return setup_failed(m.source_not_found(str(src)))
    if problem := _check_tools_and_key(key, need_keygen=True):
        return setup_failed(problem)
    if args.expect_sha256 and not SHA256_RE.match(args.expect_sha256):
        return setup_failed(m.bad_expected_hash())
    if src.is_dir():
        return _encrypt_folder(args, src, key)

    if looks_like_age_file(src):
        return setup_failed(m.already_encrypted(str(src)))
    if not detect_format(src):
        return setup_failed(m.not_a_backup_source(str(src)))
    dest = Path(args.output).expanduser() if args.output else src.with_name(src.name + ".age")
    size = src.stat().st_size
    if problem := (_check_target(dest) or _check_space(size, str(dest.parent.resolve()))
                   or _check_space(size, tempfile.gettempdir())):
        return setup_failed(problem)
    recipients = _recipients(key)
    if isinstance(recipients, m.Problem):
        return setup_failed(recipients)

    print(f"Encrypting {src.name} -> {dest.name} ...", flush=True)
    try:
        encrypt_file(find_age(), recipients, src, dest)
    except EncryptError as e:
        return stopped(m.encrypt_failed(str(e)))
    except KeyboardInterrupt:
        return stopped(m.interrupted())

    outcome = _new_outcome(dest.name, "encrypt")
    drill.set_reference(outcome, dest, args.expect_sha256)
    print(f"Encrypted. Verifying {dest.name} restores ...", flush=True)
    drill.run(outcome, dest, key)
    plaintext = drill.check_plaintext(dest, outcome)
    return _finish(args, outcome, key, dest, plaintext)


def _encrypt_folder(args: argparse.Namespace, folder: Path, key: Path) -> int:
    if not any(files for _, _, files in os.walk(folder)):
        return setup_failed(m.empty_folder(str(folder)))
    name = f"{folder.resolve().name or 'backup'}-{date.today().isoformat()}.tar.gz.age"
    dest = Path(args.output).expanduser() if args.output else folder.resolve().parent / name
    if problem := _check_target(dest):
        return setup_failed(problem)
    recipients = _recipients(key)
    if isinstance(recipients, m.Problem):
        return setup_failed(recipients)

    print(f"Packing and encrypting {folder.name} -> {dest.name} ...", flush=True)
    try:
        packed = encrypt_folder(find_age(), recipients, folder, dest)
    except EncryptError as e:
        return stopped(m.encrypt_failed(str(e)))
    except KeyboardInterrupt:
        return stopped(m.interrupted())

    outcome = _new_outcome(dest.name, "encrypt")
    outcome.source_folder = str(folder)
    outcome.skipped_sources = packed.skipped
    outcome.reference_status, outcome.reference_source = "made", "taken while encrypting"
    outcome.reference_sha256 = packed.tar_sha256
    print(f"Encrypted. Verifying {dest.name} restores to match your folder ...", flush=True)
    drill.run(outcome, dest, key)
    if outcome.extract:
        drill.compare_with_original(outcome, packed.files)
    return _finish(args, outcome, key, dest, None)  # never offer to delete the original folder


def _check_target(dest: Path) -> m.Problem | None:
    if dest.exists():
        return m.target_exists(str(dest))
    if not dest.parent.is_dir():
        return m.os_error(f"the output folder doesn't exist: {dest.parent}")
    return None


def _recipients(key: Path) -> list[str] | m.Problem:
    try:
        return derive_recipients(find_age_keygen(), key)
    except KeyFileError:
        return m.key_unreadable(str(key))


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
                print(f"vinezip settings: write changes as name=value, e.g.  vinezip settings log=30", file=sys.stderr)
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
    if not path.is_file():
        return setup_failed(m.backup_not_found(str(path), _nearby_backups(path)))
    print(f"Fingerprinting {path.name} ...", flush=True)
    sha = sha256_file(path)
    matches = history.find_by_age_sha256(sha)
    if not matches:
        print(f"\nNOT IN YOUR LOG - this exact file was never checked on this computer.\n"
              f"  sha256 {sha}\n"
              f"  If you expected a match, the file may have changed (e.g. in cloud storage).\n"
              f"  Run: vinezip verify \"{path}\" --key <key.txt>")
        return EXIT_FAIL
    last = matches[-1]
    good = last.get("verdict") != FAIL
    print(f"\n{'MATCH' if good else 'MATCH - BUT IT FAILED'} - identical to the backup you checked on "
          f"{history.local_time(last)} ({last.get('action')}: {last.get('verdict')}).\n  sha256 {sha}")
    return EXIT_OK if good else EXIT_FAIL
