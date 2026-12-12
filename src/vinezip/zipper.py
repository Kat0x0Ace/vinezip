"""Zip a folder into a standard .zip next to it, then prove it: every file is read back out of the zip and
compared with the original, byte for byte (SHA-256 taken while zipping).

- Never overwrites: the zip is written as `<name>.zip.partial` and renamed into place only when complete; the
  name is "trip photos (2).zip" if "trip photos.zip" is taken. A failed or cancelled run leaves nothing behind.
- The zip holds the folder itself (like Explorer's "Compress to ZIP"): unzipping it gives back one folder.
- Links and special files are skipped and listed, never followed (they can point outside the folder).
- Files that are already compressed (photos, videos, other archives) are stored as they are: squeezing them
  again only costs time.
- Not encrypted: anyone with the zip can open it. Every screen says so.
"""
from __future__ import annotations

import os
import stat
import zipfile
from pathlib import Path

from .encrypt import EncryptError, PackResult, _discard, count_files, partial_path
from .extract import os_path
from .progress import Progress
from .streams import HashingReader

CHUNK = 1 << 20
ZIP64_FROM = 1 << 31  # files this big get ZIP64 headers up front (zipfile can't add them afterwards)
ALREADY_SMALL = {"jpg", "jpeg", "png", "gif", "webp", "heic", "mp4", "mov", "mkv", "avi", "mp3", "m4a", "aac",
                 "zip", "gz", "tgz", "xz", "txz", "bz2", "tbz2", "7z", "rar", "docx", "xlsx", "pptx", "odt", "ods", "jar", "apk"}


class ZipError(EncryptError):
    """The zip couldn't be made (a file changed while it was read, the disk filled up, ...)."""


def zip_name_for(folder: Path) -> Path:
    """`<folder>.zip` next to the folder, or `<folder> (2).zip`, (3), ... - never a name that's taken."""
    parent, name = folder.resolve().parent, folder.resolve().name or "folder"
    candidate, n = parent / f"{name}.zip", 2
    while candidate.exists() or partial_path(candidate).exists():
        candidate, n = parent / f"{name} ({n}).zip", n + 1
    return candidate


def folder_size(folder: Path) -> int:
    total = 0
    for here, _dirs, files in os.walk(os_path(str(folder)), followlinks=False):
        for name in files:
            try:
                total += os.lstat(os.path.join(here, name)).st_size
            except OSError:
                pass
    return total


def zip_folder(folder: Path, dest: Path, progress: Progress | None = None) -> PackResult:
    """Write `folder` to the new zip `dest`. Returns each file's SHA-256 (by name in the zip) and what was skipped."""
    progress = progress or Progress()
    part = partial_path(dest)
    _discard(part)  # a leftover from an earlier crash is ours to remove
    try:
        with zipfile.ZipFile(os_path(str(part)), "x", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            result = _add_folder(zf, folder, progress)
        if dest.exists():
            raise ZipError(f"{dest.name} appeared while zipping - not overwriting it")
        os.rename(part, dest)  # same folder: atomic
        result.tar_bytes = dest.stat().st_size  # (named for the .age flow: here, the zip's size)
        return result
    except BaseException:
        _discard(part)
        raise


def _add_folder(zf: zipfile.ZipFile, folder: Path, progress: Progress) -> PackResult:
    result = PackResult()
    root = os_path(str(folder))
    top = folder.resolve().name or "folder"
    total, done = count_files(folder), 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
        arc_dir = top if rel_dir == "." else f"{top}/{rel_dir}"
        zf.mkdir(arc_dir)  # every folder, so empty ones come back too
        for d in list(dirnames):
            if os.path.islink(os.path.join(dirpath, d)):
                dirnames.remove(d)
                result.skipped.append((_rel(rel_dir, d), "link (not followed)"))
        for name in filenames:
            _add_file(zf, result, dirpath, rel_dir, f"{arc_dir}/{name}")
            done += 1
            progress.files(done, total)
    return result


def _rel(rel_dir: str, name: str) -> str:
    return name if rel_dir == "." else f"{rel_dir}/{name}"


def _add_file(zf: zipfile.ZipFile, result: PackResult, dirpath: str, rel_dir: str, arc: str) -> None:
    name = arc.rsplit("/", 1)[-1]
    path, rel = os.path.join(dirpath, name), _rel(rel_dir, name)
    try:
        st = os.lstat(path)
    except OSError as e:
        result.skipped.append((rel, f"couldn't read ({e.strerror})"))
        return
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        result.skipped.append((rel, "link (not followed)" if stat.S_ISLNK(st.st_mode) else "special file"))
        return
    try:
        f = open(path, "rb")
    except OSError as e:
        result.skipped.append((rel, f"couldn't read ({e.strerror})"))
        return
    info = zipfile.ZipInfo.from_file(path, arc, strict_timestamps=False)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    info.compress_type = zipfile.ZIP_STORED if ext in ALREADY_SMALL else zipfile.ZIP_DEFLATED
    with f:
        reader = HashingReader(f)
        try:
            with zf.open(info, "w", force_zip64=st.st_size >= ZIP64_FROM) as out:
                while chunk := reader.read(CHUNK):
                    out.write(chunk)
        except OSError as e:
            raise ZipError(f"couldn't zip '{rel}': {e.strerror or e}") from e
        except RuntimeError as e:  # zipfile: the file grew past 4 GB without ZIP64 headers
            raise ZipError(f"'{rel}' changed while being zipped - close programs using it and retry") from e
    result.files[arc] = reader.hexdigest()
