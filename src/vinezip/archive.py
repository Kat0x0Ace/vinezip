"""Read .zip and .tar.gz archives through one small interface, so the rest of vinezip doesn't
care which format a backup uses. Nothing here ever writes to disk or follows links."""
from __future__ import annotations

import gzip
import stat
import tarfile
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")
GZIP_MAGIC = b"\x1f\x8b"
UTF8_FLAG = 0x800
CHUNK = 1 << 20


class ArchiveError(Exception):
    """The file isn't a readable zip / tar.gz, or its built-in checksum failed."""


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
    """'zip', 'tar.gz' or None, judged by the file's first bytes rather than its name."""
    with open(path, "rb") as f:
        head = f.read(4)
    if head.startswith(ZIP_MAGIC):
        return "zip"
    if head.startswith(GZIP_MAGIC):
        return "tar.gz"
    return None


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
        """Zip checks each file's CRC as it's read, so there's nothing extra to do up front."""

    def iter_files(self) -> Iterator[tuple[int, BinaryIO]]:
        for index, (info, entry) in enumerate(zip(self._infos, self.entries)):
            if entry.kind == "file":
                yield index, self._zf.open(info)

    def close(self) -> None:
        self._zf.close()


class TarGzArchive:
    format = "tar.gz"

    def __init__(self, path: Path):
        self._path = path
        try:
            self._tf = tarfile.open(path, "r:gz", encoding="utf-8", errors="surrogateescape")
            self._members = self._tf.getmembers()
        except (tarfile.TarError, gzip.BadGzipFile, EOFError, zlib.error) as e:
            raise ArchiveError(f"not a valid tar.gz: {e}") from e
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

    def verify_container(self) -> None:
        """tar has no per-file checksums, but gzip has one for the whole stream: read it end to end
        so a corrupted byte anywhere raises here, before anything is reported as verified."""
        try:
            with gzip.open(self._path, "rb") as g:
                while g.read(CHUNK):
                    pass
        except (gzip.BadGzipFile, EOFError, zlib.error) as e:
            raise ArchiveError(f"gzip checksum failed - the archive is damaged: {e}") from e

    def iter_files(self) -> Iterator[tuple[int, BinaryIO]]:
        for index, (member, entry) in enumerate(zip(self._members, self.entries)):
            if entry.kind == "file":
                stream = self._tf.extractfile(member)
                if stream is not None:
                    yield index, stream

    def close(self) -> None:
        self._tf.close()


def open_archive(path: Path) -> ZipArchive | TarGzArchive:
    fmt = detect_format(path)
    if fmt == "zip":
        return ZipArchive(path)
    if fmt == "tar.gz":
        return TarGzArchive(path)
    raise ArchiveError("it isn't a .zip or .tar.gz archive")
