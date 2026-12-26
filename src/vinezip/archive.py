"""Read .zip and tar archives (.tar.gz, .tar.xz, .tar.bz2, plain .tar) through one small interface, so the rest
of vinezip doesn't care which format a backup uses. Nothing here ever writes to disk or follows links."""
from __future__ import annotations

import bz2
import gzip
import lzma
import stat
import tarfile
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

ENCRYPTED_FLAG = 0x1  # zip general-purpose flag bit 0: the entry is password-protected
ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")
GZIP_MAGIC = b"\x1f\x8b"
XZ_MAGIC = b"\xfd7zXZ\x00"
BZ2_MAGIC = b"BZh"
TAR_MAGIC_AT, TAR_MAGIC = 257, b"ustar"  # ustar, pax and GNU tar headers all carry it
SNIFF_BYTES = 262  # enough of the start of a file to tell every format apart
TAR_FORMATS = ("tar.gz", "tar.xz", "tar.bz2", "tar")
# Names, longest first, for turning "backup.tar.xz" into "backup" (the format itself is always sniffed from bytes).
SUFFIXES = (".tar.gz", ".tar.xz", ".tar.bz2", ".tgz", ".txz", ".tbz2", ".tbz", ".tar", ".zip")
DESCRIBED = ".zip, .tar.gz, .tar.xz, .tar.bz2 or .tar"
# Listing a compressed tar means decompressing all of it. Above these sizes the look-inside is skipped (it'd be
# slow); unzipping itself always reads everything anyway. A plain .tar's listing skips over the file data: no cap.
LISTING_CAP = {"tar.gz": 100 * 1024 * 1024, "tar.xz": 60 * 1024 * 1024, "tar.bz2": 8 * 1024 * 1024}  # ~0.5-1 s each
_OPEN = {"tar.gz": gzip.open, "tar.xz": lzma.open, "tar.bz2": bz2.open}
# A damaged compressed stream raises one of these (bz2 raises an OSError with no errno).
STREAM_ERRORS = (gzip.BadGzipFile, lzma.LZMAError, EOFError, zlib.error)
UTF8_FLAG = 0x800
CHUNK = 1 << 20


class ArchiveError(Exception):
    """The file isn't a readable zip / tar archive, or its built-in checksum failed."""


@dataclass(frozen=True)
class Entry:
    name: str
    kind: str  # "file", "dir", "symlink", "hardlink", "other"
    size: int
    crc: int | None  # zip stores a CRC-32 per file; tar doesn't
    utf8_flagged: bool  # zip: the UTF-8 name flag; tar: always True (pax/utf-8)

    @property
    def is_dir(self) -> bool:
        return self.kind == "dir"


def detect_format(path: Path) -> str | None:
    """'zip', 'tar.gz', 'tar.xz', 'tar.bz2', 'tar' or None, judged by the file's first bytes rather than its name."""
    with open(path, "rb") as f:
        return sniff(f.read(SNIFF_BYTES))


def sniff(head: bytes) -> str | None:
    if head.startswith(ZIP_MAGIC):
        return "zip"
    if head.startswith(GZIP_MAGIC):
        return "tar.gz"
    if head.startswith(XZ_MAGIC):
        return "tar.xz"
    if head.startswith(BZ2_MAGIC) and len(head) > 3 and head[3:4] in b"123456789":
        return "tar.bz2"
    if head[TAR_MAGIC_AT:TAR_MAGIC_AT + len(TAR_MAGIC)] == TAR_MAGIC:
        return "tar"
    return None


def listing_is_cheap(fmt: str | None, size: int) -> bool:
    """Can the archive's list of names be read quickly (for the look-inside before anything is written)?"""
    return fmt is not None and size <= LISTING_CAP.get(fmt, size)


def is_stream_error(e: BaseException) -> bool:
    return isinstance(e, STREAM_ERRORS) or (isinstance(e, OSError) and e.errno is None)


class ZipArchive:
    format = "zip"

    def __init__(self, path: Path):
        try:
            self._zf = zipfile.ZipFile(path)
        except zipfile.BadZipFile as e:
            raise ArchiveError(f"not a valid zip: {e}") from e
        self._infos = self._zf.infolist()
        self.entries = [self._entry(i) for i in self._infos]

    @staticmethod
    def _entry(info: zipfile.ZipInfo) -> Entry:
        if info.is_dir():
            kind = "dir"
        elif stat.S_ISLNK(info.external_attr >> 16):
            kind = "symlink"
        else:
            kind = "file"
        return Entry(info.filename, kind, info.file_size, info.CRC, bool(info.flag_bits & UTF8_FLAG))

    def verify_container(self) -> None:
        """Zip checks each file's CRC as it's read, so the only thing to check up front is password protection:
        it isn't supported, and stopping here means nothing is written (reading one would raise half-way)."""
        if locked := sum(1 for i in self._infos if i.flag_bits & ENCRYPTED_FLAG):
            raise ArchiveError(f"{locked:,} of its files are password-protected, which vinezip can't open")

    def iter_files(self) -> Iterator[tuple[int, BinaryIO]]:
        for index, (info, entry) in enumerate(zip(self._infos, self.entries)):
            if entry.kind == "file":
                yield index, self._zf.open(info)

    def close(self) -> None:
        self._zf.close()


class TarArchive:
    """A tar, compressed with gzip, xz or bzip2, or not compressed at all (format "tar")."""

    def __init__(self, path: Path, fmt: str = "tar.gz"):
        self._path, self.format = path, fmt
        mode = "r:" + (fmt.split(".")[1] if "." in fmt else "")
        try:
            self._tf = tarfile.open(path, mode, encoding="utf-8", errors="surrogateescape")
            self._members = self._tf.getmembers()
        except (tarfile.TarError, *STREAM_ERRORS, OSError) as e:
            if isinstance(e, OSError) and not is_stream_error(e):
                raise  # a real disk / permission problem, not a damaged archive
            raise ArchiveError(f"not a valid {fmt}: {e}") from e
        self.entries = [self._entry(m) for m in self._members]

    @staticmethod
    def _entry(m: tarfile.TarInfo) -> Entry:
        if m.isfile():
            kind = "file"
        elif m.isdir():
            kind = "dir"
        elif m.issym():
            kind = "symlink"
        elif m.islnk():
            kind = "hardlink"
        else:
            kind = "other"  # devices, fifos — never extracted
        return Entry(m.name, kind, m.size if m.isfile() else 0, None, True)

    @property
    def has_checksum(self) -> bool:
        """gzip, xz and bzip2 each check their whole stream; a plain .tar has no checksum on file contents."""
        return self.format in _OPEN

    def verify_container(self) -> None:
        """tar has no per-file checksums, but gzip, xz and bzip2 each check the whole stream: read it end to end
        so a corrupted byte anywhere raises here, before anything is reported as verified."""
        if not self.has_checksum:
            return
        try:
            with _OPEN[self.format](self._path, "rb") as g:
                while g.read(CHUNK):
                    pass
        except (*STREAM_ERRORS, OSError) as e:
            if isinstance(e, OSError) and not is_stream_error(e):
                raise
            raise ArchiveError(f"{self.format.split('.')[1]} checksum failed - the archive is damaged: {e}") from e

    def iter_files(self) -> Iterator[tuple[int, BinaryIO]]:
        for index, (member, entry) in enumerate(zip(self._members, self.entries)):
            if entry.kind == "file":
                stream = self._tf.extractfile(member)
                if stream is not None:
                    yield index, stream

    def close(self) -> None:
        self._tf.close()


def open_archive(path: Path) -> ZipArchive | TarArchive:
    fmt = detect_format(path)
    if fmt == "zip":
        return ZipArchive(path)
    if fmt in TAR_FORMATS:
        return TarArchive(path, fmt)
    raise ArchiveError(f"it isn't a {DESCRIBED} archive")
