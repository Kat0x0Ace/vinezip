"""Encrypt a backup file or a whole folder with age.

Security notes:
- The key file is only ever handed to `age-keygen -y` by path, to derive the *public* key. vinezip never opens,
  reads, copies or logs the key, and never prints age-keygen's error output (it could echo key-file content).
- Output goes to `<name>.age.partial` and is renamed into place only after age succeeds. A failed, crashed or
  cancelled run never leaves a half-written .age behind, and an existing .age is never overwritten.
- Folders are packed and piped straight into age, so no unencrypted archive is ever written to disk.
"""
from __future__ import annotations

import os
import stat
import subprocess
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import procs, tools
from .extract import os_path
from .progress import Progress, run_watched
from .streams import HashingReader, HashingWriter

CHUNK = 1 << 20


class EncryptError(Exception):
    pass


class KeyFileError(EncryptError):
    """The public key couldn't be derived from the key file."""


def find_age_keygen() -> str | None:
    return tools.find("age-keygen")


def derive_recipients(keygen_bin: str, key_file: Path) -> list[str]:
    """Ask age-keygen for the public key(s) matching the key file (key flow A)."""
    proc = subprocess.run([keygen_bin, "-y", tools.arg(key_file)], capture_output=True, text=True, check=False,
                          **procs.extra())  # its error output is captured and never shown
    recipients = [line.strip() for line in proc.stdout.splitlines() if line.strip().startswith("age1")]
    if proc.returncode != 0 or not recipients:
        raise KeyFileError("age-keygen couldn't read a key from that file")
    return recipients


def partial_path(dest: Path) -> Path:
    return dest.with_name(dest.name + ".partial")


def _age_cmd(age_bin: str, recipients: list[str], out: Path) -> list[str]:
    cmd = [age_bin]
    for r in recipients:  # several recipients = several keys can each unlock the backup (future "two keys")
        cmd += ["--recipient", r]
    return cmd + ["--output", tools.arg(out)]


DISCARD_TRIES, DISCARD_WAIT = 20, 0.1  # up to ~2 s


def _discard(path: Path) -> None:
    """Delete a half-written .age. Right after age is stopped, Windows can still report the file "in use by another
    process" (error 32) for a moment - usually Defender scanning the new file - so a locked file is retried for up
    to ~2 seconds instead of being left behind."""
    for attempt in range(DISCARD_TRIES):
        try:
            path.unlink()
            return
        except FileNotFoundError:
            return
        except PermissionError:
            if attempt + 1 < DISCARD_TRIES:
                time.sleep(DISCARD_WAIT)
        except OSError:
            return  # reported by the caller's cleanup check if it matters


def _finalize(part: Path, dest: Path) -> None:
    if dest.exists():
        raise EncryptError(f"{dest.name} appeared while encrypting - not overwriting it")
    os.rename(part, dest)  # same folder, so this is an atomic rename


def encrypt_file(age_bin: str, recipients: list[str], src: Path, dest: Path, progress: Progress | None = None) -> None:
    part = partial_path(dest)
    _discard(part)  # a leftover from an earlier crash is ours to remove
    try:
        code = run_watched(progress or Progress(), _age_cmd(age_bin, recipients, part) + [tools.arg(src)],
                           watch=str(part), total=src.stat().st_size, stdout=subprocess.DEVNULL)
        if code != 0:
            raise EncryptError(f"age exited with code {code}")
        _finalize(part, dest)
    except BaseException:
        _discard(part)
        raise


# ---------- folders ----------

@dataclass
class PackResult:
    tar_sha256: str = ""
    tar_bytes: int = 0
    files: dict[str, str] = field(default_factory=dict)  # archive name -> SHA-256 of the original file
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (relative path, why it's not in the backup)


def encrypt_folder(age_bin: str, recipients: list[str], folder: Path, dest: Path,
                   progress: Progress | None = None) -> PackResult:
    progress = progress or Progress()
    part = partial_path(dest)
    _discard(part)
    proc = subprocess.Popen(_age_cmd(age_bin, recipients, part), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            **procs.extra(progress.age_stderr))
    try:
        with progress.track(proc):  # Cancel kills age; leaving this block always reaps it
            writer = HashingWriter(proc.stdin)
            try:
                result = pack_folder(folder, writer, progress)
            except BrokenPipeError as e:
                raise EncryptError("age stopped while receiving data") from e
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            if proc.wait() != 0:
                raise EncryptError(f"age exited with code {proc.returncode}")
        result.tar_sha256, result.tar_bytes = writer.hexdigest(), writer.bytes
        _finalize(part, dest)
        return result
    except BaseException:
        _discard(part)
        raise


def count_files(folder: Path) -> int:
    return sum(len(files) for _, _, files in os.walk(os_path(str(folder)), followlinks=False))


def pack_folder(folder: Path, out, progress: Progress | None = None) -> PackResult:
    """Write `folder` as a pax tar.gz stream to `out`. Regular files and folders only: links and special files
    are skipped and reported. Each file is opened *before* its header is written, so an unreadable file is
    skipped cleanly instead of corrupting the stream."""
    progress = progress or Progress()
    total = count_files(folder)
    done = 0
    result = PackResult()
    root = os_path(str(folder))
    top = folder.name or "backup"
    with tarfile.open(fileobj=out, mode="w|gz", format=tarfile.PAX_FORMAT) as tf:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames.sort()
            filenames.sort()
            rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
            arc_dir = top if rel_dir == "." else f"{top}/{rel_dir}"
            tf.addfile(_dir_info(arc_dir, dirpath))
            for d in list(dirnames):
                if os.path.islink(os.path.join(dirpath, d)):
                    dirnames.remove(d)
                    result.skipped.append((_rel(rel_dir, d), "link (not followed)"))
            for name in filenames:
                _add_file(tf, result, dirpath, rel_dir, arc_dir, name)
                done += 1
                progress.files(done, total)
    return result


def _rel(rel_dir: str, name: str) -> str:
    return name if rel_dir == "." else f"{rel_dir}/{name}"


def _dir_info(arc: str, path: str) -> tarfile.TarInfo:
    info = tarfile.TarInfo(arc)
    info.type, info.mode = tarfile.DIRTYPE, 0o755
    try:
        info.mtime = int(os.stat(path).st_mtime)
    except OSError:
        pass
    return info


def _add_file(tf: tarfile.TarFile, result: PackResult, dirpath: str, rel_dir: str, arc_dir: str, name: str) -> None:
    path, rel = os.path.join(dirpath, name), _rel(rel_dir, name)
    try:
        st = os.lstat(path)
    except OSError as e:
        result.skipped.append((rel, f"couldn't read ({e.strerror})"))
        return
    if stat.S_ISLNK(st.st_mode):
        result.skipped.append((rel, "link (not followed)"))
        return
    if not stat.S_ISREG(st.st_mode):
        result.skipped.append((rel, "special file"))
        return
    try:
        f = open(path, "rb")
    except OSError as e:
        result.skipped.append((rel, f"couldn't read ({e.strerror})"))
        return
    with f:
        info = tarfile.TarInfo(f"{arc_dir}/{name}")
        info.size, info.mtime, info.mode = st.st_size, int(st.st_mtime), 0o644
        reader = HashingReader(f)
        try:
            tf.addfile(info, reader)
        except OSError as e:  # the file shrank or became unreadable after its header was written
            raise EncryptError(f"'{rel}' changed while being backed up - close programs using it and retry") from e
        result.files[info.name] = reader.hexdigest()
