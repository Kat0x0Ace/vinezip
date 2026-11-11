"""Command line: setup checks -> decrypt -> hash -> plan names -> extract -> verify -> clean up
-> report -> offer to delete the key and plaintext zip."""
from __future__ import annotations

import argparse
import os
import shutil
import stat
import sys
import tempfile
import time
import traceback
from pathlib import Path

from . import messages as m
from .archive import ArchiveError, detect_format, open_archive
from .decrypt import SHA256_RE, DecryptError, decrypt, find_age, find_reference_hash, looks_like_age_file, sha256_file
from .extract import check_free_space, extract_and_verify, os_path
from .names import plan_names
from .report import FAIL, DrillOutcome, render, verdict

TEMP_PREFIX = "vinezip-"
STALE_AFTER_SECONDS = 60 * 60
MIN_PYTHON = (3, 12)

EXIT_OK, EXIT_FAIL, EXIT_SETUP = 0, 1, 2


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="vinezip",
        description="Restore drill: decrypt an age-encrypted zip backup, test-extract it, verify every file, clean up.",
    )
    p.add_argument("backup", help="path to the .zip.age or .tar.gz.age backup")
    p.add_argument("--key", required=True, help="path to your age identity file (e.g. key.txt)")
    p.add_argument("--expect-sha256", metavar="HASH",
                   help="SHA-256 of the zip as made on the server (otherwise a .sha256 sidecar is looked for)")
    p.add_argument("--keep", metavar="FOLDER",
                   help="restore into this new/empty folder and keep the files, instead of deleting them")
    cleanup = p.add_mutually_exclusive_group()
    cleanup.add_argument("--delete-after", action="store_true",
                         help="after a pass, delete the key file and verified plaintext backup without asking")
    cleanup.add_argument("--no-delete", action="store_true", help="never offer to delete anything")
    p.add_argument("--debug", action="store_true", help="show full technical detail if something unexpected fails")
    return p.parse_args(argv)


def setup_failed(problem: m.Problem) -> int:
    print("vinezip couldn't start:\n", file=sys.stderr)
    print(m.render(problem), file=sys.stderr)
    return EXIT_SETUP


# ---- temp folder handling ----

def remove_tree(path: str) -> str | None:
    """Delete a folder, clearing read-only flags if needed. Returns an error description or None."""
    def clear_readonly_and_retry(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)

    try:
        if os.path.exists(os_path(path)):
            shutil.rmtree(os_path(path), onexc=clear_readonly_and_retry)
    except OSError as e:
        return e.strerror or str(e)
    return None


def remove_stale_tempdirs() -> int:
    """Remove leftovers from earlier runs that died before cleanup (power loss, killed process)."""
    removed = 0
    cutoff = time.time() - STALE_AFTER_SECONDS
    try:
        entries = list(os.scandir(tempfile.gettempdir()))
    except OSError:
        return 0
    for entry in entries:
        if entry.name.startswith(TEMP_PREFIX) and entry.is_dir(follow_symlinks=False):
            try:
                if entry.stat().st_mtime < cutoff and remove_tree(entry.path) is None:
                    removed += 1
            except OSError:
                pass
    return removed


# ---- setup checks ----

def nearby_backups(path: Path) -> list[str]:
    try:
        return sorted(p.name for p in path.parent.glob("*.age"))
    except OSError:
        return []


def check_setup(args: argparse.Namespace, age_file: Path, key: Path) -> m.Problem | None:
    if not age_file.is_file():
        return m.backup_not_found(str(age_file), nearby_backups(age_file))
    try:
        if not looks_like_age_file(age_file):
            if detect_format(age_file):
                return m.unencrypted_backup(str(age_file))
            return m.not_an_age_file(str(age_file))
    except OSError as e:
        return m.os_error(f"couldn't read {age_file}: {e.strerror}")
    if not key.is_file():
        return m.key_not_found(str(key))
    if args.keep and os.path.exists(args.keep) and os.listdir(args.keep):
        return m.keep_folder_not_empty(args.keep)
    if args.expect_sha256 and not SHA256_RE.match(args.expect_sha256):
        return m.bad_expected_hash()
    if not find_age():
        return m.age_missing()
    temp = tempfile.gettempdir()
    needed, free = age_file.stat().st_size, shutil.disk_usage(temp).free
    if needed > free:
        return m.not_enough_space(needed, free, temp)
    return None


# ---- the drill ----

def run_drill(age_file: Path, key: Path, outcome: DrillOutcome, keep: str | None) -> None:
    work = tempfile.mkdtemp(prefix=TEMP_PREFIX)
    try:
        decrypted = Path(work) / "decrypted"
        decrypt(outcome.age_bin, age_file, key, decrypted)
        outcome.sha256 = sha256_file(decrypted)
        archive = open_archive(decrypted)
        try:
            outcome.archive_format = archive.format
            archive.verify_container()
            outcome.plan = plan_names(archive.entries)
            dest = keep or os.path.join(work, "restore")
            os.makedirs(dest, exist_ok=True)
            if short := check_free_space(archive.entries, dest):
                outcome.fatal = m.not_enough_space(*short, dest)
                return
            outcome.extract = extract_and_verify(archive, outcome.plan, dest)
            if keep:
                outcome.kept_at = os.path.abspath(keep)
        finally:
            archive.close()  # must close before the temp folder can be deleted on Windows
    except DecryptError:
        outcome.fatal = m.decrypt_failed(age_file.name, key.name)
    except ArchiveError as e:
        outcome.fatal = m.not_an_archive(str(e))
    except OSError as e:
        outcome.fatal = m.os_error(f"{e.strerror or e} ({e.filename or 'unknown file'})")
    except KeyboardInterrupt:
        outcome.fatal = m.interrupted()
    finally:
        if err := remove_tree(work):
            outcome.cleanup_problem = m.cleanup_failed(work, err)


def check_plaintext(age_file: Path, outcome: DrillOutcome) -> Path | None:
    """If the original archive (.zip / .tar.gz) sits next to the .age, confirm it's identical to what
    the backup holds. Only a proven-identical file is ever offered for deletion."""
    candidate = age_file.with_suffix("")
    if age_file.suffix != ".age" or not candidate.is_file() or not outcome.sha256:
        return None
    outcome.plaintext_zip = candidate.name
    try:
        same = sha256_file(candidate) == outcome.sha256
    except OSError:
        same = False
    outcome.plaintext_zip_status = "matches" if same else "differs"
    return candidate if same else None


# ---- deleting the key and plaintext ----

def offer_cleanup(key: Path, plaintext: Path | None, args: argparse.Namespace, passed: bool) -> None:
    items: list[tuple[Path, str]] = []
    if key.exists():
        items.append((key, "your password manager keeps the master copy"))
    if passed and plaintext and plaintext.exists():
        items.append((plaintext, "plaintext - the verified .age backup contains it"))
    if not items or args.no_delete:
        _remind(items)
        return

    if not args.delete_after:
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


# ---- entry point ----

def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")  # emoji names must never crash the report
    if sys.version_info < MIN_PYTHON:
        return setup_failed(m.python_too_old(sys.version.split()[0]))
    args = parse_args(argv)
    try:
        return _run(args)
    except Exception as e:  # last resort: never show a raw crash unless asked to
        if args.debug:
            traceback.print_exc()
        print(m.render(m.unexpected(f"{type(e).__name__}: {e}")), file=sys.stderr)
        return EXIT_FAIL


def _run(args: argparse.Namespace) -> int:
    age_file, key = Path(args.backup).expanduser(), Path(args.key).expanduser()
    if problem := check_setup(args, age_file, key):
        return setup_failed(problem)

    outcome = DrillOutcome(backup_name=age_file.name, age_bin=find_age())
    if stale := remove_stale_tempdirs():
        outcome.notes.append(f"removed {stale} leftover temp folder(s) from an earlier interrupted run")
    if args.expect_sha256:
        outcome.reference_status, outcome.reference_source = "flag", "--expect-sha256"
        outcome.reference_sha256 = args.expect_sha256.lower()
    else:
        ref = find_reference_hash(age_file)
        outcome.reference_status, outcome.reference_sha256 = ref.status, ref.sha256
        outcome.reference_source = ref.path.name if ref.path else None

    print(f"Running restore drill on {age_file.name} ...", flush=True)
    run_drill(age_file, key, outcome, args.keep)
    if args.keep and outcome.fatal:
        outcome.notes.append(f"drill failed - {args.keep} may hold a partial restore")
    plaintext = check_plaintext(age_file, outcome)

    print()
    print(render(outcome))
    v = verdict(outcome)
    offer_cleanup(key, plaintext, args, passed=v != FAIL)
    return EXIT_FAIL if v == FAIL else EXIT_OK
