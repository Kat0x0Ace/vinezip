"""Decrypt an age file and hash files. The key file is only ever passed to `age` by path —
this module never opens, reads, copies or logs it."""
from __future__ import annotations

import codecs
import hashlib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import tools
from .progress import Progress, run_watched

SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
AGE_MAGIC = b"age-encryption.org/v1\n"
SIDECAR_MAX = 4096


class DecryptError(Exception):
    pass


def find_age() -> str | None:
    return tools.find("age")


def looks_like_age_file(path: Path) -> bool:
    """Cheap sanity check on the backup (not the key): every age file starts with this line."""
    with open(path, "rb") as f:
        return f.read(len(AGE_MAGIC)) == AGE_MAGIC


def decrypt(age_bin: str, age_file: Path, key_file: Path, out_file: Path, progress: Progress | None = None) -> None:
    """Decrypt age_file to out_file. age's own stderr goes straight to the terminal, so its
    error messages (and a passphrase prompt, if the key file is itself encrypted) stay visible."""
    cmd = [age_bin, "--decrypt", "--identity", tools.arg(key_file), "--output", tools.arg(out_file),
           tools.arg(age_file)]
    code = run_watched(progress or Progress(), cmd, watch=str(out_file), total=age_file.stat().st_size,
                       stdout=subprocess.DEVNULL)
    if code != 0:
        raise DecryptError(f"age exited with code {code}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def decode_text(data: bytes) -> str:
    """Decode a small text file whatever program wrote it. Windows PowerShell's `>` writes
    UTF-16 with a byte-order mark; most other tools write UTF-8 (sometimes with a BOM)."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    if data.startswith(codecs.BOM_UTF8):
        return data[len(codecs.BOM_UTF8):].decode("utf-8", errors="replace")
    return data.decode("utf-8", errors="replace")


@dataclass
class ReferenceHash:
    status: str  # "found", "unreadable" (file exists but no valid hash), or "none"
    sha256: str | None = None
    path: Path | None = None


def find_reference_hash(age_file: Path) -> ReferenceHash:
    """Look for a server-made `sha256sum` sidecar next to the backup.

    For an .age file: `backup.zip.sha256` or `backup.zip.age.sha256`. For an unencrypted archive (extract):
    `backup.zip.sha256`. Either in `sha256sum` format ("<hash>  <filename>") or just the bare hash.
    """
    names = (age_file.with_suffix(".sha256"), age_file.with_name(age_file.name + ".sha256"))
    if age_file.suffix.lower() != ".age":
        names = (age_file.with_name(age_file.name + ".sha256"),)
    for sidecar in names:
        if not sidecar.is_file():
            continue
        try:
            with open(sidecar, "rb") as f:
                words = decode_text(f.read(SIDECAR_MAX)).split()  # a real one is ~100 bytes; never load more
        except (OSError, UnicodeDecodeError):
            return ReferenceHash("unreadable", path=sidecar)
        if words and SHA256_RE.match(words[0]):
            return ReferenceHash("found", words[0].lower(), sidecar)
        return ReferenceHash("unreadable", path=sidecar)
    return ReferenceHash("none")
