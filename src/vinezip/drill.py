"""The verify pipeline shared by verify, encrypt (after encrypting) and restore:
decrypt -> fingerprint -> plan names -> extract (or check in place) -> verify -> always clean up."""
from __future__ import annotations

import os
from pathlib import Path

from . import messages as m
from .archive import ArchiveError, open_archive
from .decrypt import DecryptError, decrypt, find_reference_hash, sha256_file
from .extract import check_free_space, extract_and_verify
from .names import plan_names
from .quick import quick_verify
from .report import DrillOutcome
from .tempfiles import make_private_dir, remove_tree


def set_reference(outcome: DrillOutcome, age_file: Path, expected: str | None) -> None:
    """Where the 'what it should be' fingerprint comes from: a flag, or a server-made .sha256 sidecar."""
    if expected:
        outcome.reference_status, outcome.reference_source = "flag", "--expect-sha256"
        outcome.reference_sha256 = expected.lower()
        return
    ref = find_reference_hash(age_file)
    outcome.reference_status, outcome.reference_sha256 = ref.status, ref.sha256
    outcome.reference_source = ref.path.name if ref.path else None


def run(outcome: DrillOutcome, age_file: Path, key: Path, keep: str | None = None, quick: bool = False) -> None:
    """Fill `outcome`. Never raises for expected problems; the temp folder is deleted no matter what."""
    work = make_private_dir()
    try:
        if quick:
            _run_quick(outcome, age_file, key, work)
        else:
            _run_full(outcome, age_file, key, work, keep)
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


def _run_full(outcome: DrillOutcome, age_file: Path, key: Path, work: str, keep: str | None) -> None:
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


def _run_quick(outcome: DrillOutcome, age_file: Path, key: Path, work: str) -> None:
    q = quick_verify(outcome.age_bin, age_file, key, work)
    outcome.sha256, outcome.archive_format, outcome.plan, outcome.extract = q.sha256, q.format, q.plan, q.result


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
