"""Quick verify: decrypt as a stream and check every file's contents without extracting anything.

tar (.gz / .xz / .bz2 / plain): fully streamed — no plaintext ever touches the disk.
zip:    the zip format must be read with random access, so the decrypted archive is spooled into the private
        temp folder (deleted afterwards) — but individual files are still never extracted.
"""
from __future__ import annotations

import bz2
import gzip
import lzma
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path

from . import procs, single, tools
from .archive import (DESCRIBED, SNIFF_BYTES, TAR_FORMATS, ArchiveError, Entry, TarArchive, ZipArchive,
                      is_stream_error, sniff)
from .decrypt import DecryptError
from .extract import CHUNK, READ_ERRORS, ExtractResult, check_in_place, copy_and_check, record_check
from .names import NamePlan, plan_names
from .progress import Progress
from .streams import HashingReader, PrefixReader


@dataclass
class QuickOutcome:
    sha256: str
    format: str | None
    plan: NamePlan | None
    result: ExtractResult | None
    single: single.SingleFile | None = None


def quick_verify(age_bin: str, age_file: Path, key: Path, work: str, progress: Progress | None = None) -> QuickOutcome:
    progress = progress or Progress()
    cmd = [age_bin, "--decrypt", "--identity", tools.arg(key), tools.arg(age_file)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, **procs.extra(progress.age_stderr))
    with progress.track(proc):  # Cancel kills age; leaving this block always reaps it
        head = proc.stdout.read(SNIFF_BYTES)
        reader = HashingReader(proc.stdout, prefix=head)
        fmt = sniff(head)
        one = None
        try:
            unpacked, inner = _peek_inside(reader, fmt, age_file.name)
            compression = single.kind(age_file.name, head, inner)
            if compression is not None:
                one = single.SingleFile(single.restored_name(age_file.name), compression=compression)
                if compression and inner is None:
                    raise single.SingleFileError(f"its {compression} checksum failed: the start is damaged")
                _read_single(unpacked or reader, compression, progress)
                plan = result = fmt = None
            elif fmt in TAR_FORMATS:
                plan, result = _stream_tar(reader, fmt, progress, unpacked)
            elif fmt == "zip":
                plan, result = _spooled_zip(reader, Path(work) / "decrypted", progress)
            else:
                reader.drain()
                raise ArchiveError(f"it isn't a {DESCRIBED} archive")
            reader.drain()
        except ArchiveError:
            if _age_failed(proc):  # garbage because decryption failed, not because the archive is bad
                raise DecryptError("age failed") from None
            raise
        if _age_failed(proc):
            raise DecryptError("age failed")
        if one:
            one.size = reader.bytes
        return QuickOutcome(reader.hexdigest(), fmt, plan, result, one)


def _peek_inside(reader: HashingReader, fmt: str | None, age_name: str):
    """For a gzip / xz / bzip2 stream not named as an archive: open it and read its first bytes, to tell a
    compressed tar from one compressed file. Returns (decompressing stream replaying those bytes, the bytes) -
    the bytes are None when the start couldn't be decompressed. (None, None) when there's nothing to peek."""
    if fmt not in single.COMPRESSION or single.named_as_archive(age_name):
        return None, None
    unpacked = _DECOMPRESS[fmt](reader)
    try:
        inner = unpacked.read(SNIFF_BYTES)
    except Exception as e:  # noqa: BLE001 - only stream damage is expected
        if not is_stream_error(e):
            raise
        return unpacked, None
    return PrefixReader(unpacked, inner), inner


def _read_single(stream, compression: str, progress: Progress) -> None:
    """Read one file to its end: age checks each chunk, a compressed stream checks its own checksum."""
    try:
        while stream.read(CHUNK):
            progress.check()
    except Exception as e:  # noqa: BLE001
        if compression and is_stream_error(e):
            raise single.SingleFileError(f"its {compression} checksum failed: {e}") from e
        raise


def _age_failed(proc: subprocess.Popen) -> bool:
    """Let age finish (it can't exit while its output pipe is full) and say whether it failed. Whatever is left
    is read and thrown away in chunks: a bad archive can stop early with gigabytes still to come."""
    try:
        while proc.stdout.read(CHUNK):
            pass
    except OSError:
        pass
    return proc.wait() != 0


_DECOMPRESS = {"tar.gz": lambda r: gzip.GzipFile(fileobj=r, mode="rb"), "tar.xz": lzma.LZMAFile,
               "tar.bz2": bz2.BZ2File, "tar": lambda r: r}


def _stream_tar(reader: HashingReader, fmt: str, progress: Progress,
                unpacked=None) -> tuple[NamePlan, ExtractResult]:
    result = ExtractResult(in_place=True)
    entries: list[Entry] = []
    outcomes: list[tuple[int, tuple[str, int] | str]] = []
    unpacked = unpacked or _DECOMPRESS[fmt](reader)  # (not `stream`: that's each file's own stream below)
    try:
        with tarfile.open(fileobj=unpacked, mode="r|", encoding="utf-8", errors="surrogateescape") as tf:
            for member in tf:
                entry = TarArchive._entry(member)
                entries.append(entry)
                if entry.kind == "file":
                    stream = tf.extractfile(member)
                    if stream is not None:
                        outcomes.append((len(entries) - 1, copy_and_check(stream, entry)))
                        progress.files(len(outcomes), None)  # a stream: the total isn't known yet
        while unpacked.read(CHUNK):  # read to the end so a compressed stream's whole-stream checksum is verified
            pass
    except tarfile.ReadError as e:
        if not entries:
            raise ArchiveError(f"not a valid {fmt}: {e}") from e
        result.problems.append(("(whole archive)", f"reading stopped: {e}"))
    except READ_ERRORS as e:
        what = f"{fmt.split('.')[1]} checksum failed" if "." in fmt else "reading failed"
        result.problems.append(("(whole archive)", f"{what} - the archive is damaged: {e}"))
    plan = plan_names(entries)
    result.files_expected = sum(1 for e, t in zip(entries, plan.targets) if t is not None and e.kind == "file")
    for index, outcome in outcomes:
        if plan.targets[index] is not None:
            record_check(result, entries[index], outcome)
    return plan, result


def _spooled_zip(reader: HashingReader, path: Path, progress: Progress) -> tuple[NamePlan, ExtractResult]:
    with open(path, "wb") as f:
        while chunk := reader.read(CHUNK):
            f.write(chunk)
            progress.data(reader.bytes, None)
    archive = ZipArchive(path)
    try:
        plan = plan_names(archive.entries)
        return plan, check_in_place(archive, plan, progress)
    finally:
        archive.close()
