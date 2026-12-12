"""Extract an archive according to a NamePlan and verify everything that landed on disk — or, for
quick verify, check every file's contents without writing anything."""
from __future__ import annotations

import gzip
import hashlib
import lzma
import os
import shutil
import sys
import tarfile
import zipfile
import zlib
from dataclasses import dataclass, field

from .archive import Entry, TarArchive, ZipArchive
from .names import NamePlan
from .progress import EXTRACT, VERIFY, Progress

WINDOWS_MAX_PATH = 260
CHUNK = 1 << 20
VIRUS_ERRORS = (225, 226)  # Windows: "contains a virus" / "potentially unwanted software" - Defender blocked it
READ_ERRORS = (OSError, zipfile.BadZipFile, tarfile.TarError, gzip.BadGzipFile, lzma.LZMAError, zlib.error,
               EOFError)


@dataclass
class ExtractResult:
    files_expected: int = 0
    files_written: int = 0
    files_verified: int = 0
    files_on_disk: int = 0
    dirs: int = 0
    bytes_written: int = 0
    long_paths: int = 0
    in_place: bool = False  # True for quick verify: contents checked, nothing written
    digests: dict[str, str] = field(default_factory=dict)  # entry name -> SHA-256 of verified content
    problems: list[tuple[str, str]] = field(default_factory=list)  # (entry name, what went wrong)


def os_path(path: str) -> str:
    """On Windows, use the \\\\?\\ prefix so paths over 260 chars work even if the
    LongPathsEnabled setting is off. No-op elsewhere."""
    path = os.path.abspath(path)
    if sys.platform != "win32" or path.startswith("\\\\?\\"):
        return path
    if path.startswith("\\\\"):  # network share
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def os_problem(e: OSError, what: str) -> str:
    """Describe an OS error for the report; Windows Defender blocking a file is said plainly."""
    if getattr(e, "winerror", None) in VIRUS_ERRORS:
        return "Windows Defender blocked this file as malware"
    return f"{what}: {e.strerror or e}"


def check_free_space(entries: list[Entry], dest: str) -> tuple[int, int] | None:
    """Return (needed, free) bytes if the extracted size won't fit on the destination drive."""
    needed = sum(e.size for e in entries if e.kind == "file")
    free = shutil.disk_usage(dest).free
    return (needed, free) if needed > free else None


def _sha256_of_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _count_files(dest: str) -> int:
    return sum(len(files) for _, _, files in os.walk(os_path(dest)))


def _target_path(dest_abs: str, parts: tuple[str, ...]) -> str | None:
    full = os.path.join(dest_abs, *parts)
    # Defense in depth: the planner already blocked escapes, but never write outside dest.
    return full if os.path.commonpath([dest_abs, os.path.abspath(full)]) == dest_abs else None


def copy_and_check(stream, entry: Entry, out=None) -> tuple[str, int] | str:
    """Read one entry fully (writing to `out` if given), checking size and — for zip — CRC-32.
    Returns (sha256, size) on success or a problem description."""
    sha, crc, size = hashlib.sha256(), 0, 0
    try:
        with stream:
            while chunk := stream.read(CHUNK):
                if out is not None:
                    out.write(chunk)
                sha.update(chunk)
                crc = zlib.crc32(chunk, crc)
                size += len(chunk)
    except zipfile.BadZipFile as e:
        return f"archive checksum failed: {e}"
    except OSError as e:
        return os_problem(e, "read failed")
    if size != entry.size:
        return f"size mismatch: archive says {entry.size:,} bytes, got {size:,}"
    if entry.crc is not None and crc != entry.crc:
        return "checksum mismatch against the archive"
    return sha.hexdigest(), size


def extract_and_verify(archive: ZipArchive | TarArchive, plan: NamePlan, dest: str,
                       progress: Progress | None = None) -> ExtractResult:
    """Write every planned entry under dest, then re-read each file from disk and compare it with
    the SHA-256 taken while writing (and, for zip, the archive's own CRC-32).

    The final on-disk file count is compared with the number written: that check is what
    catches any overwrite the name planner didn't foresee.
    """
    progress = progress or Progress()
    result = ExtractResult()
    dest_abs = os.path.abspath(dest)
    entries = archive.entries

    for entry, target in zip(entries, plan.targets):
        if target is None:
            continue
        full = _target_path(dest_abs, target)
        if full is None:
            result.problems.append((entry.name, "resolved outside destination - skipped"))
        elif len(full) >= WINDOWS_MAX_PATH:
            result.long_paths += 1
        if full and entry.is_dir:
            os.makedirs(os_path(full), exist_ok=True)
            result.dirs += 1
        elif full:
            result.files_expected += 1

    written: list[tuple[Entry, str, str]] = []  # (entry, disk path, sha256 while writing)
    progress.step(EXTRACT, f"Extracting {result.files_expected:,} files")
    done = 0
    try:
        for index, stream in archive.iter_files():
            entry, target = entries[index], plan.targets[index]
            full = _target_path(dest_abs, target) if target else None
            if full is None:
                continue
            outcome = _write_one(stream, entry, full)
            done += 1
            progress.files(done, result.files_expected)
            if isinstance(outcome, str):
                result.problems.append((entry.name, outcome))
                continue
            digest, size = outcome
            result.files_written += 1
            result.bytes_written += size
            written.append((entry, full, digest))
    except READ_ERRORS as e:  # the archive itself broke mid-way (truncated / corrupted stream)
        result.problems.append(("(whole archive)", f"reading stopped: {type(e).__name__}: {e}"))

    progress.step(VERIFY, f"Re-reading {len(written):,} files from disk")
    for done, (entry, full, digest) in enumerate(written, 1):
        progress.files(done, len(written))
        try:
            if _sha256_of_file(os_path(full)) != digest:
                result.problems.append((entry.name, "file on disk differs from what was extracted"))
                continue
        except OSError as e:
            result.problems.append((entry.name, os_problem(e, "could not re-read from disk")))
            continue
        result.files_verified += 1
        result.digests[entry.name] = digest

    result.files_on_disk = _count_files(dest_abs)
    if result.files_on_disk != result.files_written:
        result.problems.append(
            ("(whole archive)", f"{result.files_on_disk} files on disk but {result.files_written} were written")
        )
    return result


def _write_one(stream, entry: Entry, full: str) -> tuple[str, int] | str:
    try:
        os.makedirs(os_path(os.path.dirname(full)), exist_ok=True)
        out = open(os_path(full), "xb")
    except FileExistsError:
        stream.close()
        return "target already exists - would have overwritten another file"
    except OSError as e:
        stream.close()
        return os_problem(e, "extract failed")
    with out:
        return copy_and_check(stream, entry, out)


def check_in_place(archive: ZipArchive | TarArchive, plan: NamePlan,
                   progress: Progress | None = None) -> ExtractResult:
    """Quick verify: read every file's contents and check size/CRC, without writing anything."""
    progress = progress or Progress()
    result = ExtractResult(in_place=True)
    entries = archive.entries
    result.files_expected = sum(1 for e, t in zip(entries, plan.targets) if t is not None and e.kind == "file")
    try:
        for index, stream in archive.iter_files():
            entry = entries[index]
            if plan.targets[index] is None:
                stream.close()
                continue
            record_check(result, entry, copy_and_check(stream, entry))
            progress.files(result.files_verified + len(result.problems), result.files_expected)
    except READ_ERRORS as e:
        result.problems.append(("(whole archive)", f"reading stopped: {type(e).__name__}: {e}"))
    return result


def record_check(result: ExtractResult, entry: Entry, outcome: tuple[str, int] | str) -> None:
    if isinstance(outcome, str):
        result.problems.append((entry.name, outcome))
        return
    digest, size = outcome
    result.files_verified += 1
    result.bytes_written += size
    result.digests[entry.name] = digest
