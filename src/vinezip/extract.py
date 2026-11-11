"""Extract a zip according to a NamePlan, then verify everything that landed on disk."""
from __future__ import annotations

import os
import shutil
import stat
import sys
import zipfile
import zlib
from dataclasses import dataclass, field

from .names import NamePlan

WINDOWS_MAX_PATH = 260
CHUNK = 1 << 20


@dataclass
class ExtractResult:
    files_expected: int = 0
    files_written: int = 0
    files_verified: int = 0
    files_on_disk: int = 0
    dirs: int = 0
    bytes_written: int = 0
    long_paths: int = 0
    symlinks: int = 0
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


def is_symlink_entry(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def check_free_space(infos: list[zipfile.ZipInfo], dest: str) -> tuple[int, int] | None:
    """Return (needed, free) bytes if the extracted size won't fit on the destination drive."""
    needed = sum(i.file_size for i in infos)
    free = shutil.disk_usage(dest).free
    return (needed, free) if needed > free else None


def _crc_of_file(path: str) -> int:
    crc = 0
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            crc = zlib.crc32(chunk, crc)
    return crc


def _count_files(dest: str) -> int:
    return sum(len(files) for _, _, files in os.walk(os_path(dest)))


def extract_and_verify(zf: zipfile.ZipFile, plan: NamePlan, dest: str) -> ExtractResult:
    """Write every planned entry under dest, then re-read each one from disk and check its CRC.

    The final on-disk file count is compared with the number of file entries: that check is
    what catches any overwrite the name planner didn't foresee.
    """
    result = ExtractResult()
    dest_abs = os.path.abspath(dest)
    infos = zf.infolist()
    written: list[tuple[zipfile.ZipInfo, str]] = []

    for info, target in zip(infos, plan.targets):
        if target is None:
            continue
        full = os.path.join(dest_abs, *target)
        # Defense in depth: the planner already blocked escapes, but never write outside dest.
        if os.path.commonpath([dest_abs, os.path.abspath(full)]) != dest_abs:
            result.problems.append((info.filename, "resolved outside destination — skipped"))
            continue
        if len(full) >= WINDOWS_MAX_PATH:
            result.long_paths += 1
        if info.is_dir():
            os.makedirs(os_path(full), exist_ok=True)
            result.dirs += 1
            continue

        result.files_expected += 1
        if is_symlink_entry(info):
            result.symlinks += 1  # stored as a small file holding the link target; never followed
        try:
            os.makedirs(os_path(os.path.dirname(full)), exist_ok=True)
            with zf.open(info) as src, open(os_path(full), "xb") as out:
                while chunk := src.read(CHUNK):
                    out.write(chunk)
                    result.bytes_written += len(chunk)
        except FileExistsError:
            result.problems.append((info.filename, "target already exists — would have overwritten another file"))
            continue
        except (OSError, zipfile.BadZipFile, zlib.error, EOFError) as e:
            result.problems.append((info.filename, f"extract failed: {type(e).__name__}: {e}"))
            continue
        result.files_written += 1
        written.append((info, full))

    for info, full in written:
        try:
            if _crc_of_file(os_path(full)) != info.CRC:
                result.problems.append((info.filename, "checksum mismatch on disk"))
                continue
        except OSError as e:
            result.problems.append((info.filename, f"could not re-read from disk: {e}"))
            continue
        result.files_verified += 1

    result.files_on_disk = _count_files(dest_abs)
    if result.files_on_disk != result.files_written:
        result.problems.append(
            ("(whole archive)", f"{result.files_on_disk} files on disk but {result.files_written} were written")
        )
    return result
