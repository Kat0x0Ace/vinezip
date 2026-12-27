"""An .age that holds one plain file (a database dump, a PDF) rather than a zip / tar.

Decrypting it in full is the proof: age checks every chunk as it decrypts and refuses a file that was cut short or
changed. A compressed file (.gz / .xz / .bz2) is also read to its end, so its own checksum is checked too.

A damaged archive must never pass as "just a file", so a file only counts as single when its name doesn't say it's
an archive (x.zip.age, x.tar.gz.age) and its first bytes aren't a zip or tar either."""
from __future__ import annotations

import bz2
import gzip
import lzma
from dataclasses import dataclass
from pathlib import Path

from .archive import SNIFF_BYTES, SUFFIXES, TAR_MAGIC, TAR_MAGIC_AT, ArchiveError, is_stream_error, sniff
from .progress import Progress

CHUNK = 1 << 20
COMPRESSION = {"tar.gz": "gzip", "tar.xz": "xz", "tar.bz2": "bzip2"}  # sniff() names the stream after its tar use
_OPEN = {"tar.gz": gzip.GzipFile, "tar.xz": lzma.LZMAFile, "tar.bz2": bz2.BZ2File}


class SingleFileError(ArchiveError):
    """A single compressed file whose own checksum failed: it's damaged."""


@dataclass
class SingleFile:
    name: str               # what it's called once restored: the .age name without ".age"
    size: int = 0           # decrypted bytes
    compression: str = ""   # "", "gzip", "xz" or "bzip2"


def restored_name(age_name: str) -> str:
    """db-dump.sql.age -> db-dump.sql. A name without .age gets ".decrypted" so it never clashes with itself."""
    if age_name.lower().endswith(".age") and len(age_name) > 4:
        return age_name[:-4]
    return (age_name or "backup") + ".decrypted"


def named_as_archive(age_name: str) -> bool:
    base = age_name[:-4] if age_name.lower().endswith(".age") else age_name
    return base.lower().endswith(SUFFIXES)


def is_tar_start(data: bytes) -> bool:
    return data[TAR_MAGIC_AT:TAR_MAGIC_AT + len(TAR_MAGIC)] == TAR_MAGIC


def kind(age_name: str, head: bytes, inner_head: bytes | None) -> str | None:
    """None: read it as an archive (a failure there stays a failure). Otherwise the single file's compression.
    `inner_head`: the first bytes after decompressing, for gzip / xz / bzip2 (None if they couldn't be read)."""
    if named_as_archive(age_name):
        return None
    fmt = sniff(head)
    if fmt is None:
        return ""
    if fmt not in COMPRESSION:  # a zip or a plain tar
        return None
    if inner_head is not None and is_tar_start(inner_head):
        return None
    return COMPRESSION[fmt]  # a damaged start is caught when the whole file is read


def kind_of_file(path: Path, age_name: str) -> str | None:
    with open(path, "rb") as f:
        head = f.read(SNIFF_BYTES)
    fmt = sniff(head)
    inner = None
    if fmt in COMPRESSION:
        try:
            with _OPEN[fmt](path) as f:
                inner = f.read(SNIFF_BYTES)
        except Exception as e:  # noqa: BLE001 - only stream damage is expected; anything else re-raises
            if not is_stream_error(e):
                raise
    return kind(age_name, head, inner)


def check_compressed(stream, compression: str, progress: Progress, total: int | None = None) -> None:
    """Read a compressed stream to its end so its built-in checksum is checked. Raises SingleFileError."""
    if not compression:
        return
    fmt = next(f for f, c in COMPRESSION.items() if c == compression)
    try:
        with _OPEN[fmt](fileobj=stream) if fmt == "tar.gz" else _OPEN[fmt](stream) as f:
            while f.read(CHUNK):
                progress.check()
                if total is not None and hasattr(stream, "tell"):
                    progress.data(stream.tell(), total)
    except Exception as e:  # noqa: BLE001
        if is_stream_error(e):
            raise SingleFileError(f"its {compression} checksum failed: {e}") from e
        raise
