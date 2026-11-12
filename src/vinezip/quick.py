"""Quick verify: decrypt as a stream and check every file's contents without extracting anything.

tar.gz: fully streamed — no plaintext ever touches the disk.
zip:    the zip format must be read with random access, so the decrypted archive is spooled into the private
        temp folder (deleted afterwards) — but individual files are still never extracted.
"""
from __future__ import annotations

import gzip
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path

from . import procs
from .archive import GZIP_MAGIC, ZIP_MAGIC, ArchiveError, Entry, TarGzArchive, ZipArchive
from .decrypt import DecryptError
from .extract import CHUNK, READ_ERRORS, ExtractResult, check_in_place, copy_and_check, record_check
from .names import NamePlan, plan_names
from .progress import Progress
from .streams import HashingReader


@dataclass
class QuickOutcome:
    sha256: str
    format: str
    plan: NamePlan
    result: ExtractResult


def quick_verify(age_bin: str, age_file: Path, key: Path, work: str, progress: Progress | None = None) -> QuickOutcome:
    progress = progress or Progress()
    cmd = [age_bin, "--decrypt", "--identity", str(key), str(age_file)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, **procs.extra(progress.age_stderr))
    with progress.track(proc):  # Cancel kills age; leaving this block always reaps it
        head = proc.stdout.read(4)
        reader = HashingReader(proc.stdout, prefix=head)
        try:
            if head.startswith(GZIP_MAGIC):
                fmt, plan, result = "tar.gz", *_stream_tar(reader, progress)
            elif head.startswith(ZIP_MAGIC):
                fmt, plan, result = "zip", *_spooled_zip(reader, Path(work) / "decrypted", progress)
            else:
                reader.drain()
                raise ArchiveError("it isn't a .zip or .tar.gz archive")
            reader.drain()
        except ArchiveError:
            if _age_failed(proc):  # garbage because decryption failed, not because the archive is bad
                raise DecryptError("age failed") from None
            raise
        if _age_failed(proc):
            raise DecryptError("age failed")
        return QuickOutcome(reader.hexdigest(), fmt, plan, result)


def _age_failed(proc: subprocess.Popen) -> bool:
    """Let age finish (it can't exit while its output pipe is full) and say whether it failed. Whatever is left
    is read and thrown away in chunks: a bad archive can stop early with gigabytes still to come."""
    try:
        while proc.stdout.read(CHUNK):
            pass
    except OSError:
        pass
    return proc.wait() != 0


def _stream_tar(reader: HashingReader, progress: Progress) -> tuple[NamePlan, ExtractResult]:
    result = ExtractResult(in_place=True)
    entries: list[Entry] = []
    outcomes: list[tuple[int, tuple[str, int] | str]] = []
    gz = gzip.GzipFile(fileobj=reader, mode="rb")
    try:
        with tarfile.open(fileobj=gz, mode="r|", encoding="utf-8", errors="surrogateescape") as tf:
            for member in tf:
                entry = TarGzArchive._entry(member)
                entries.append(entry)
                if entry.kind == "file":
                    stream = tf.extractfile(member)
                    if stream is not None:
                        outcomes.append((len(entries) - 1, copy_and_check(stream, entry)))
                        progress.files(len(outcomes), None)  # a stream: the total isn't known yet
        while gz.read(CHUNK):  # read to the gzip trailer so its whole-stream checksum is verified
            pass
    except tarfile.ReadError as e:
        if not entries:
            raise ArchiveError(f"not a valid tar.gz: {e}") from e
        result.problems.append(("(whole archive)", f"reading stopped: {e}"))
    except READ_ERRORS as e:
        result.problems.append(("(whole archive)", f"gzip checksum failed - the archive is damaged: {e}"))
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
