"""The verify pipeline shared by verify, encrypt (after encrypting) and restore:
decrypt -> fingerprint -> plan names -> extract (or check in place) -> verify -> always clean up."""
from __future__ import annotations

import os
from pathlib import Path

from . import mark
from . import messages as m
from . import safety
from . import single
from .archive import ArchiveError, open_archive
from .decrypt import DecryptError, decrypt, find_reference_hash, sha256_file
from .archive import Entry
from .extract import check_free_space, check_in_place, extract_and_verify, os_path
from .names import plan_names, strip_top_folder
from .peek import is_bomb
from .safety import human_size
from .progress import CLEANUP, DECRYPT, EXTRACT, QUICK, READ, SAFETY, VERIFY, Cancelled, Progress
from .quick import quick_verify
from .report import DrillOutcome
from .tempfiles import make_private_dir, remove_tree


def set_reference(outcome: DrillOutcome, age_file: Path, expected: str | None, anchor: str | None = None) -> None:
    """Where the 'what it should be' fingerprint comes from: a flag, or a server-made .sha256 sidecar.
    `anchor` is the file the user picked, for messages (default: the .age file itself)."""
    is_age = age_file.suffix.lower() == ".age"  # an unencrypted archive (extract) is named in full: x.zip.sha256
    outcome.reference_expected = (age_file.with_suffix(".sha256") if is_age else
                                  age_file.with_name(age_file.name + ".sha256")).name
    outcome.reference_anchor = anchor or age_file.name
    if expected:
        outcome.reference_status, outcome.reference_source = "flag", "--expect-sha256"
        outcome.reference_sha256 = expected.lower()
        return
    ref = find_reference_hash(age_file)
    outcome.reference_status, outcome.reference_sha256 = ref.status, ref.sha256
    outcome.reference_source = ref.path.name if ref.path else None


def mark_cancelled(outcome: DrillOutcome, encrypting: bool = False) -> None:
    outcome.fatal, outcome.cancelled = m.cancelled(encrypting), True


def run(outcome: DrillOutcome, age_file: Path, key: Path | None, keep: str | None = None, quick: bool = False,
        progress: Progress | None = None, plain: bool = False, strip_top: bool = False,
        save_to: str | None = None) -> None:
    """Fill `outcome`. Never raises for expected problems; the temp folder is deleted no matter what.
    `plain`: `age_file` is an unencrypted .zip / .tar.gz (extract) - read as-is, nothing is decrypted.
    `strip_top`: when everything is inside one top folder, extract its contents straight into `keep`.
    `save_to`: restore without unpacking - check every file inside, then save the decrypted archive as this file
    (in `keep`, never on top of anything).

    Cancel wins over whatever error it caused: killing age mid-way makes the archive look truncated or the
    decryption look failed, and that must be reported as "Cancelled", not as a broken backup."""
    progress = progress or Progress()
    work = make_private_dir()
    try:
        if quick:
            _run_quick(outcome, age_file, key, work, progress)
        else:
            _run_full(outcome, age_file, key, work, keep, progress, plain, strip_top, save_to)
        progress.check()
    except BaseException as e:
        if progress.cancelled or isinstance(e, Cancelled):
            mark_cancelled(outcome)
        elif isinstance(e, DecryptError):
            outcome.fatal = m.decrypt_failed(age_file.name, key.name)
        elif isinstance(e, single.SingleFileError):
            outcome.fatal = m.single_file_damaged(single.restored_name(age_file.name), str(e))
        elif isinstance(e, ArchiveError):
            outcome.fatal = (m.unreadable_archive(age_file.name, str(e)) if plain
                             else m.not_an_archive(str(e)))
        elif isinstance(e, OSError):
            outcome.fatal = m.os_error(f"{e.strerror or e} ({e.filename or 'unknown file'})")
        elif isinstance(e, KeyboardInterrupt):
            outcome.fatal = m.interrupted()
        else:
            raise  # a bug: the caller's last-resort handler reports it (clean-up below still runs)
    finally:
        progress.step(CLEANUP, "Deleting temporary files", check=False)
        if err := remove_tree(work):
            outcome.cleanup_problem = m.cleanup_failed(work, err)


def _run_full(outcome: DrillOutcome, age_file: Path, key: Path | None, work: str, keep: str | None,
              progress: Progress, plain: bool = False, strip_top: bool = False, save_to: str | None = None) -> None:
    if plain:  # extract an unencrypted archive: read the user's file directly (never written to)
        decrypted = age_file
    else:
        decrypted = Path(work) / "decrypted"
        progress.step(DECRYPT, f"Decrypting {age_file.name}")
        decrypt(outcome.age_bin, age_file, key, decrypted, progress)
    progress.step(READ, "Hashing and checking the archive")
    outcome.sha256 = sha256_file(decrypted)
    if not plain and (compression := single.kind_of_file(decrypted, age_file.name)) is not None:
        _single_full(outcome, age_file, decrypted, compression, keep, progress, save_to)
        return
    archive = open_archive(decrypted)
    try:
        outcome.archive_format = archive.format
        archive.verify_container()
        outcome.plan = plan_names(archive.entries)
        if save_to and keep:  # keep the archive itself: check every file inside it, nothing unpacked
            progress.step(VERIFY, "Checking every file inside the archive")
            outcome.extract = check_in_place(archive, outcome.plan, progress)
            outcome.kept_at = os.path.abspath(keep)
            if not outcome.extract.problems and not outcome.plan.blocked:
                _save_copy(outcome, decrypted, save_to, progress)
            return
        if strip_top and keep:
            outcome.stripped_top = strip_top_folder(archive.entries, outcome.plan)
        if plain:  # the look-inside before Unzip skips big .tar.gz files; this one runs on every plain archive
            packed = age_file.stat().st_size
            unpacked = sum(e.size for e, t in zip(archive.entries, outcome.plan.targets) if t and e.kind == "file")
            if is_bomb(packed, unpacked):
                outcome.fatal = m.zip_bomb(human_size(packed), human_size(unpacked))
                return
        dest = keep or os.path.join(work, "restore")
        os.makedirs(dest, exist_ok=True)
        if short := check_free_space(archive.entries, dest):
            outcome.fatal = m.not_enough_space(*short, dest)
            return
        unmarked = 0
        try:
            outcome.extract = extract_and_verify(archive, outcome.plan, dest, progress)
        finally:  # whatever got written keeps the "downloaded" mark - even after an error or Cancel
            if plain and keep:
                unmarked = mark.mark_tree(dest, str(age_file))
        if keep:
            outcome.kept_at = os.path.abspath(keep)
        if plain and keep:  # someone else's archive: look at what came out, even if some entries failed
            progress.step(SAFETY, "Safety check")
            outcome.safety = safety.check(outcome.kept_at, age_file, outcome.plan, outcome.extract.bytes_written,
                                          progress, unmarked)
    finally:
        archive.close()  # must close before the temp folder can be deleted on Windows


def _single_full(outcome: DrillOutcome, age_file: Path, decrypted: Path, compression: str, keep: str | None,
                 progress: Progress, save_to: str | None = None) -> None:
    """One plain file, not an archive: it decrypted in full (age's proof), a compressed one is read to its end,
    and a restore saves it into `keep` (as `save_to` when given) and re-reads it from disk."""
    outcome.single = single.SingleFile(single.restored_name(age_file.name), decrypted.stat().st_size, compression)
    with open(decrypted, "rb") as f:
        single.check_compressed(f, compression, progress, outcome.single.size)
    if not keep:
        return
    outcome.kept_at = os.path.abspath(keep)
    _save_copy(outcome, decrypted, save_to or os.path.join(outcome.kept_at, outcome.single.name), progress)


def _save_copy(outcome: DrillOutcome, source: Path, target: str, progress: Progress) -> None:
    """Copy the decrypted file to `target` (never over anything), then read it back and compare. A copy that
    fails, differs or is cancelled is deleted again: vinezip made it, and it isn't proven."""
    folder, name = os.path.dirname(os.path.abspath(target)), os.path.basename(target)
    os.makedirs(folder, exist_ok=True)
    size = source.stat().st_size
    if short := check_free_space([Entry(name, "file", size, None, True)], folder):
        outcome.fatal = m.not_enough_space(*short, folder)
        return
    progress.step(EXTRACT, f"Saving {name}")
    out = open(os_path(target), "xb")  # "x": never on top of a file (a name taken meanwhile raises, untouched)
    done = False
    try:
        with open(source, "rb") as src, out:
            copied = 0
            while chunk := src.read(1 << 20):
                out.write(chunk)
                copied += len(chunk)
                progress.data(copied, size)
        progress.step(VERIFY, f"Re-reading {name} from disk")
        if sha256_file(Path(os_path(target))) != outcome.sha256:
            outcome.fatal = m.single_restore_differs(target)
            return
        outcome.saved_file = os.path.abspath(target)
        done = True
    finally:
        if not done:
            try:
                os.remove(os_path(target))
            except FileNotFoundError:
                pass
            except OSError as e:
                outcome.notes.append(f"couldn't delete the unfinished {name}: {e.strerror or e}")


def _run_quick(outcome: DrillOutcome, age_file: Path, key: Path, work: str, progress: Progress) -> None:
    progress.step(QUICK, f"Decrypting {age_file.name} and checking every file in place")
    q = quick_verify(outcome.age_bin, age_file, key, work, progress)
    outcome.sha256, outcome.archive_format, outcome.plan, outcome.extract = q.sha256, q.format, q.plan, q.result
    outcome.single = q.single


def check_plaintext(age_file: Path, outcome: DrillOutcome) -> Path | None:
    """If the original archive (.zip / .tar.gz) sits next to the .age, confirm it's identical to what
    the backup holds. Only a proven-identical file is ever offered for deletion."""
    candidate = age_file.with_suffix("")
    if age_file.suffix != ".age" or not candidate.is_file() or not outcome.sha256 or outcome.cancelled:
        return None
    outcome.plaintext_zip = candidate.name
    try:
        same = sha256_file(candidate) == outcome.sha256
    except OSError:
        same = False
    outcome.plaintext_zip_status = "matches" if same else "differs"
    return candidate if same else None


def compare_with_original(outcome: DrillOutcome, original: dict[str, str]) -> None:
    """Encrypt-a-folder: every restored file must be byte-identical to the file that was packed."""
    restored = outcome.extract.digests if outcome.extract else {}
    outcome.source_total = len(original)
    for name, sha in original.items():
        got = restored.get(name)
        if got is None:
            outcome.source_problems.append((name, "missing from the restore"))
        elif got != sha:
            outcome.source_problems.append((name, "content differs"))
