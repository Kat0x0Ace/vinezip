"""The engine's front door, used by both the command line and the desktop app.

Each run function does its own setup checks, runs, and returns a RunResult. Nothing here prints, prompts or
reads settings, so a window can call it from a worker thread with a Progress for live updates and Cancel.
Logging and clean-up are separate calls, so the caller decides when (and whether) they happen.

Security: the key file is only ever passed to age / age-keygen by path. Nothing here opens it.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import drill, history
from . import messages as m
from .archive import SUFFIXES, ArchiveError, detect_format, listing_is_cheap, open_archive
from .single import named_as_archive, restored_name
from .decrypt import SHA256_RE, find_age, looks_like_age_file, sha256_file
from .encrypt import EncryptError, KeyFileError, derive_recipients, encrypt_file, encrypt_folder, find_age_keygen
from .names import TopLevel, plan_names, top_level
from .peek import peek
from .extract import check_in_place
from .progress import COMPARE, ENCRYPT, VERIFY, ZIP, Cancelled, Progress
from .report import FAIL, FAILED, DrillOutcome, verdict
from .safety import human_size
from .settings import Settings
from .tempfiles import remove_stale_tempdirs
from .zipper import ZipError, folder_size, zip_folder, zip_name_for

EXIT_OK, EXIT_FAIL, EXIT_SETUP = 0, 1, 2


@dataclass
class RunResult:
    action: str  # "verify" / "restore" / "encrypt" / "extract" (an unencrypted archive into a folder)
    key: Path | None  # None for extracting an unencrypted archive: no key involved
    problem: m.Problem | None = None   # couldn't start: nothing was done
    stopped: m.Problem | None = None   # encryption itself failed or was cancelled, so nothing was verified
    outcome: DrillOutcome | None = None
    age_file: Path | None = None       # the backup that was (or would have been) checked
    plaintext: Path | None = None      # the original archive, proven identical to the backup
    stopped_by_cancel: bool = False

    @property
    def cancelled(self) -> bool:
        return self.stopped_by_cancel or bool(self.outcome and self.outcome.cancelled)

    @property
    def verdict(self) -> str:
        if self.problem or self.stopped or not self.outcome:
            return FAIL
        return verdict(self.outcome)

    @property
    def passed(self) -> bool:
        return self.verdict not in FAILED

    @property
    def exit_code(self) -> int:
        if self.problem:
            return EXIT_SETUP
        return EXIT_OK if self.passed else EXIT_FAIL


# ---------- setup checks (also usable on their own, e.g. to show a problem before Start is pressed) ----------

def check_key(key: Path, need_keygen: bool = False) -> m.Problem | None:
    if not key.is_file():
        return m.key_not_found(str(key))
    if not find_age() or (need_keygen and not find_age_keygen()):
        return m.age_missing()
    return None


def nearby_backups(path: Path) -> list[str]:
    try:
        return sorted(p.name for p in path.parent.glob("*.age"))
    except OSError:
        return []


def check_backup(age_file: Path) -> m.Problem | None:
    if not age_file.is_file():
        return m.backup_not_found(str(age_file), nearby_backups(age_file))
    try:
        if not looks_like_age_file(age_file):
            return m.unencrypted_backup(str(age_file)) if detect_format(age_file) else m.not_an_age_file(str(age_file))
    except OSError as e:
        return m.os_error(f"couldn't read {age_file}: {e.strerror}")
    return None


def check_expected_hash(expected: str | None) -> m.Problem | None:
    return m.bad_expected_hash() if expected and not SHA256_RE.match(expected) else None


def check_space(needed: int, where: str) -> m.Problem | None:
    free = shutil.disk_usage(where).free
    return m.not_enough_space(needed, free, where) if needed > free else None


def check_empty_folder(path: str | None) -> m.Problem | None:
    if path and os.path.exists(path) and os.listdir(path):
        return m.keep_folder_not_empty(path)
    return None


def check_target(dest: Path) -> m.Problem | None:
    if dest.exists():
        return m.target_exists(str(dest))
    if not dest.parent.is_dir():
        return m.os_error(f"the output folder doesn't exist: {dest.parent}")
    return None


def folder_output_name(folder: Path) -> str:
    return f"{folder.resolve().name or 'backup'}-{date.today().isoformat()}.tar.gz.age"


def _new_outcome(name: str, action: str, quick: bool = False) -> DrillOutcome:
    outcome = DrillOutcome(backup_name=name, action=action, quick=quick, age_bin=find_age())
    if stale := remove_stale_tempdirs():
        outcome.notes.append(f"removed {stale} leftover temp folder(s) from an earlier interrupted run")
    return outcome


def _recipients(key: Path) -> list[str] | m.Problem:
    try:
        return derive_recipients(find_age_keygen(), key)
    except KeyFileError:
        return m.key_unreadable(str(key))


# ---------- runs ----------

def verify(age_file: Path, key: Path, *, quick: bool = False, expect_sha256: str | None = None,
           progress: Progress | None = None, fingerprint_off: bool = False) -> RunResult:
    """Prove an .age backup restores: full test-restore into a private temp folder, or a quick in-place check."""
    res = RunResult("verify", key, age_file=age_file)
    res.problem = (check_backup(age_file) or check_key(key) or check_expected_hash(expect_sha256)
                   or check_space(age_file.stat().st_size, tempfile.gettempdir()))
    if res.problem:
        return res
    res.outcome = _new_outcome(age_file.name, "verify", quick=quick)
    res.outcome.reference_off = fingerprint_off
    drill.set_reference(res.outcome, age_file, expect_sha256)
    drill.run(res.outcome, age_file, key, quick=quick, progress=progress)
    res.plaintext = drill.check_plaintext(age_file, res.outcome)
    return res


def saved_name(age_file: Path, folder: Path) -> Path:
    """Where a restore without unpacking saves the archive: the .age name without ".age", in `folder`, and never
    a name that's taken - "backup (2).zip" instead (the archive suffix stays at the end)."""
    name = restored_name(age_file.name)
    suffix = next((s for s in SUFFIXES if name.lower().endswith(s)), Path(name).suffix)
    stem = name[: len(name) - len(suffix)] if suffix else name
    candidate, n = folder / name, 2
    while candidate.exists():
        candidate, n = folder / f"{stem} ({n}){suffix}", n + 1
    return candidate


def restore(age_file: Path, key: Path, to: Path, *, expect_sha256: str | None = None,
            progress: Progress | None = None, fingerprint_off: bool = False, unpack: bool = True) -> RunResult:
    """Decrypt and extract into a new or empty folder, verified. `unpack=False`: check every file inside without
    unpacking, then save the archive itself into `to` (any folder - one new file, nothing overwritten)."""
    res = RunResult("restore", key, age_file=age_file)
    folder_problem = (check_empty_folder(str(to)) if unpack else
                      m.os_error(f"{to} is a file, not a folder") if to.exists() and not to.is_dir() else None)
    res.problem = (check_backup(age_file) or check_key(key) or folder_problem
                   or check_expected_hash(expect_sha256)
                   or check_space(age_file.stat().st_size, tempfile.gettempdir()))
    if res.problem:
        return res
    res.outcome = _new_outcome(age_file.name, "restore")
    res.outcome.reference_off = fingerprint_off
    drill.set_reference(res.outcome, age_file, expect_sha256)
    save_to = None if unpack else str(saved_name(age_file, to))
    drill.run(res.outcome, age_file, key, keep=str(to), progress=progress, save_to=save_to)
    if res.outcome.fatal and unpack:
        res.outcome.notes.append(f"restore didn't finish - {to} may hold a partial restore")
    return res


def archive_top(source: Path) -> TopLevel | None:
    """What's at the top of an unencrypted .zip / tar, for choosing where to extract it. None when it
    can't be told cheaply (an .age, a large compressed tar, an unreadable file). Only reads the listing."""
    try:
        fmt = detect_format(source)
        if not listing_is_cheap(fmt, source.stat().st_size):
            return None
        archive = open_archive(source)
    except (OSError, ArchiveError):
        return None
    try:
        return top_level(archive.entries, plan_names(archive.entries))
    finally:
        archive.close()


def extract(source: Path, to: Path, key: Path, *, expect_sha256: str | None = None,
            progress: Progress | None = None, fingerprint_off: bool = False, into_top: bool = False,
            unpack: bool = True) -> RunResult:
    """Extract + verify into a new or empty folder. An .age backup is decrypted with `key` first (same as
    restore()); an unencrypted .zip / .tar.gz is read as-is and `key` is ignored. Either way every file is re-read
    from disk and verified, and a server fingerprint is compared when one sits next to the file.
    `into_top` (unencrypted archives): `to` is a new folder named after the archive's one top folder, so that
    folder's contents go straight into it - the same layout as extracting the archive where `to` sits."""
    if source.is_file() and looks_like_age_file(source):
        return restore(source, key, to, expect_sha256=expect_sha256, progress=progress,
                       fingerprint_off=fingerprint_off, unpack=unpack)
    res = RunResult("extract", None)
    if not source.is_file():
        res.problem = m.nothing_to_extract(str(source))
        return res
    if not unpack:  # an unencrypted archive already is the archive: there's nothing to save
        res.problem = m.no_unpack_needs_age(str(source))
        return res
    res.problem = ((None if detect_format(source) else m.not_extractable(str(source)))
                   or check_empty_folder(str(to)) or check_expected_hash(expect_sha256))
    if res.problem:
        return res
    looked = peek(source)  # the listing only: a zip bomb is refused before anything is written
    if looked and looked.bomb:
        res.problem = m.zip_bomb(human_size(looked.packed), human_size(looked.unpacked))
        return res
    res.outcome = _new_outcome(source.name, "extract")
    res.outcome.reference_optional = True  # a plain archive often has no server fingerprint - that's fine
    drill.set_reference(res.outcome, source, expect_sha256)
    drill.run(res.outcome, source, None, keep=str(to), progress=progress, plain=True, strip_top=into_top)
    if res.outcome.fatal:
        res.outcome.notes.append(f"extract didn't finish - {to} may hold a partial extract")
    return res


def encrypt(source: Path, key: Path, *, output: Path | None = None, expect_sha256: str | None = None,
            progress: Progress | None = None, fingerprint_off: bool = False) -> RunResult:
    """Encrypt a file (a .zip / .tar.gz backup, or any single file) or a folder, then prove the result restores."""
    progress = progress or Progress()
    res = RunResult("encrypt", key)
    if not source.exists():
        res.problem = m.source_not_found(str(source))
        return res
    res.problem = check_key(key, need_keygen=True) or check_expected_hash(expect_sha256)
    if res.problem:
        return res
    if source.is_dir():
        return _encrypt_folder(res, source, key, output, progress)

    if looks_like_age_file(source):
        res.problem = m.already_encrypted(str(source))
    elif not detect_format(source) and named_as_archive(source.name):  # any other single file is fine
        res.problem = m.not_a_backup_source(str(source))
    if res.problem:
        return res
    dest = output or source.with_name(source.name + ".age")
    res.age_file = dest
    size = source.stat().st_size
    res.problem = (check_target(dest) or check_space(size, str(dest.parent.resolve()))
                   or check_space(size, tempfile.gettempdir()))
    if res.problem:
        return res
    recipients = _recipients(key)
    if isinstance(recipients, m.Problem):
        res.problem = recipients
        return res

    if not _encrypting(res, progress, lambda: encrypt_file(find_age(), recipients, source, dest, progress),
                       f"Encrypting {source.name} -> {dest.name}"):
        return res
    res.outcome = _new_outcome(dest.name, "encrypt")
    res.outcome.reference_off = fingerprint_off
    drill.set_reference(res.outcome, dest, expect_sha256, anchor=source.name)
    drill.run(res.outcome, dest, key, progress=progress)
    res.plaintext = drill.check_plaintext(dest, res.outcome)
    return res


def _encrypt_folder(res: RunResult, folder: Path, key: Path, output: Path | None, progress: Progress) -> RunResult:
    if not any(files for _, _, files in os.walk(folder)):
        res.problem = m.empty_folder(str(folder))
        return res
    dest = output or folder.resolve().parent / folder_output_name(folder)
    res.age_file = dest
    if problem := check_target(dest):
        res.problem = problem
        return res
    recipients = _recipients(key)
    if isinstance(recipients, m.Problem):
        res.problem = recipients
        return res

    packed = []
    if not _encrypting(res, progress, lambda: packed.append(encrypt_folder(find_age(), recipients, folder, dest,
                                                                          progress)),
                       f"Packing and encrypting {folder.name} -> {dest.name}"):
        return res
    res.outcome = o = _new_outcome(dest.name, "encrypt")
    o.source_folder, o.skipped_sources = str(folder), packed[0].skipped
    o.reference_status, o.reference_source = "made", "taken while encrypting"
    o.reference_sha256 = packed[0].tar_sha256
    drill.run(o, dest, key, progress=progress)
    if o.extract and not o.cancelled:
        progress.step(COMPARE, f"Comparing with {folder.name}, byte for byte", check=False)
        drill.compare_with_original(o, packed[0].files)
    return res  # an original *folder* is never offered for deletion


def zip_and_verify(folder: Path, *, output: Path | None = None, progress: Progress | None = None) -> RunResult:
    """Zip a folder into a standard .zip (not encrypted), then read every file back out of the zip and compare it
    with the original, byte for byte. A zip that doesn't match - or a run that's cancelled - is deleted again."""
    progress = progress or Progress()
    res = RunResult("zip", None)
    if not folder.is_dir():
        res.problem = m.source_not_found(str(folder))
        return res
    if not any(files for _, _, files in os.walk(folder)):
        res.problem = m.empty_folder(str(folder), "zip")
        return res
    dest = output or zip_name_for(folder)
    res.age_file = dest  # the file this run made (the result screen shows it)
    res.problem = (m.zip_exists(str(dest)) if dest.exists() else check_target(dest)
                   or check_space(folder_size(folder), str(dest.parent.resolve())))
    if res.problem:
        return res
    try:
        progress.step(ZIP, f"Zipping {folder.name} -> {dest.name}")
        packed = zip_folder(folder, dest, progress)
    except BaseException as e:
        if progress.cancelled or isinstance(e, Cancelled):
            res.stopped, res.stopped_by_cancel = m.zip_cancelled(), True
        elif isinstance(e, (ZipError, OSError)):
            res.stopped = m.zip_failed(str(e) if isinstance(e, ZipError) else f"{e.strerror or e}")
        else:
            raise
        return res
    res.outcome = o = _new_outcome(dest.name, "zip")
    o.age_bin, o.reference_optional = None, True  # no age, and no server fingerprint to expect
    o.source_folder, o.skipped_sources, o.kept_at = str(folder), packed.skipped, str(dest)
    try:
        _verify_zip(o, dest, packed.files, progress)
    except BaseException as e:
        if not (progress.cancelled or isinstance(e, Cancelled)):
            raise
        drill.mark_cancelled(o)
    if o.cancelled or o.source_problems or (o.extract and o.extract.problems) or o.fatal:
        try:
            dest.unlink()  # ours, just made, and not proven: don't leave it next to the folder
            o.notes.append(f"{dest.name} was deleted again - it didn't pass")
        except OSError as e:
            o.notes.append(f"couldn't delete {dest.name} ({e.strerror}) - delete it by hand")
    return res


def _verify_zip(o: DrillOutcome, dest: Path, original: dict[str, str], progress: Progress) -> None:
    progress.step(VERIFY, f"Reading every file back out of {dest.name}")
    o.sha256 = sha256_file(dest)
    try:
        archive = open_archive(dest)
    except ArchiveError as e:
        o.fatal = m.zip_unreadable(dest.name, str(e))
        return
    try:
        o.archive_format = archive.format
        o.plan = plan_names(archive.entries)
        o.extract = check_in_place(archive, o.plan, progress)
    finally:
        archive.close()
    progress.check()
    progress.step(COMPARE, f"Comparing with {Path(o.source_folder).name}, byte for byte")
    drill.compare_with_original(o, original)


def _encrypting(res: RunResult, progress: Progress, work, detail: str) -> bool:
    """Run the encryption step. On failure or Cancel, record why and return False (no .age was written)."""
    try:
        progress.step(ENCRYPT, detail)
        work()
        return True
    except BaseException as e:
        if progress.cancelled or isinstance(e, Cancelled):
            res.stopped, res.stopped_by_cancel = m.cancelled(encrypting=True), True
        elif isinstance(e, EncryptError):
            res.stopped = m.encrypt_failed(str(e))
        elif isinstance(e, KeyboardInterrupt):
            res.stopped = m.interrupted()
        else:
            raise
        return False


# ---------- after a run ----------

def is_logged(res: RunResult) -> bool:
    """Only backup checks go in the log. Unzipping or zipping isn't one; a cancelled or never-started run says
    nothing about the backup."""
    return bool(res.outcome) and not res.cancelled and res.action not in ("extract", "zip")


def log_run(res: RunResult, st: Settings) -> str | None:
    """Record the run in the local backup log, honouring the retention setting. Returns a problem or None.
    Runs that never got going, or were cancelled, aren't logged: they say nothing about the backup."""
    if not is_logged(res):
        return None
    if st.log_days == 0:  # "don't keep a log": record nothing and remove what's there
        return history.delete_log()
    age_file = res.age_file
    try:
        age_sha = sha256_file(age_file) if age_file and age_file.is_file() else None
    except OSError:
        age_sha = None
    o = res.outcome
    files = o.extract.files_verified if o.extract else None
    err = history.append(o.action, age_file.name if age_file else o.backup_name, res.verdict, age_sha, o.sha256,
                         files)
    if not err and st.log_days:
        err = history.prune(st.log_days)
    return err


@dataclass
class CleanupItem:
    path: Path
    why: str
    opt_in: bool = False  # the key, when you haven't said you keep another copy: shown, never ticked or bulk-deleted


KEY_OPT_IN_WHY = "only if you keep another copy - without it, every backup made with this key can't be opened"


def cleanup_items(res: RunResult, offer_key: bool = False) -> list[CleanupItem]:
    """What can be deleted now: after a pass, the original archive - but only when it's proven identical to what the
    backup holds - and the key file (after a failed run, only when `offer_key`). The key is always listed, but unless `offer_key` (the delete_key setting says
    you keep another copy) it's opt_in: never ticked, never part of a bulk or automatic delete, because deleting the
    only key loses every backup made with it."""
    items = []
    if res.action in ("extract", "zip"):  # no key was used and nothing was decrypted: nothing to clean up
        return items
    # After a failed or cancelled run the key is only offered when you said you keep another copy: you may need
    # this one to retry, and a wrong-key failure must never end with the only key deleted.
    if res.key and res.key.exists() and (res.passed or offer_key):
        items.append(CleanupItem(res.key, "you said you keep another copy of this key") if offer_key
                     else CleanupItem(res.key, KEY_OPT_IN_WHY, opt_in=True))
    if res.passed and res.plaintext and res.plaintext.exists():
        items.append(CleanupItem(res.plaintext, "plaintext - the checked .age backup contains it"))
    return sorted(items, key=lambda i: i.opt_in)  # an opt_in key comes last, below what the main button deletes


def delete_items(items: list[CleanupItem]) -> list[tuple[CleanupItem, str | None]]:
    """Delete each item; returns (item, error or None) so every outcome can be shown."""
    out = []
    for item in items:
        try:
            item.path.unlink()
            out.append((item, None))
        except FileNotFoundError:
            out.append((item, None))  # already gone is what we wanted
        except OSError as e:
            out.append((item, e.strerror or str(e)))
    return out


# ---------- checking a download against the log ----------

@dataclass
class DownloadCheck:
    sha256: str
    matches: list[dict] = field(default_factory=list)  # log entries for this exact file, oldest first

    @property
    def last(self) -> dict | None:
        return self.matches[-1] if self.matches else None

    @property
    def good(self) -> bool:
        return bool(self.last) and self.last.get("verdict") != FAIL


def check_download(path: Path) -> DownloadCheck | m.Problem:
    """Is this exact .age file one you already verified on this computer?"""
    if not path.is_file():
        return m.backup_not_found(str(path), nearby_backups(path))
    try:
        sha = sha256_file(path)
    except OSError as e:
        return m.os_error(f"couldn't read {path}: {e.strerror}")
    return DownloadCheck(sha, history.find_by_age_sha256(sha))
