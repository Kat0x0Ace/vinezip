"""The "downloaded from the internet" mark, passed on from an archive to the files unzipped from it.

Windows calls it the Mark of the Web: a small `Zone.Identifier` stream on the file. SmartScreen and Office read it
to warn before running a program or to open documents in Protected View. macOS uses the `com.apple.quarantine`
attribute, which Gatekeeper reads. Explorer and Archive Utility pass the mark on when they unzip; a tool that
doesn't silently removes those warnings - so vinezip passes it on too, unchanged.

Other systems have no such mark: supported() is False there and nothing is done.
"""
from __future__ import annotations

import os
import sys

from .extract import os_path

MAX_MARK = 4096  # a real mark is a few hundred bytes; anything bigger isn't one and isn't copied
WINDOWS_STREAM = ":Zone.Identifier"
MAC_ATTR = b"com.apple.quarantine"


def supported() -> bool:
    return sys.platform in ("win32", "darwin")


def read_mark(path: str) -> bytes | None:
    """The archive's mark, or None when it has none (made or copied locally) or it can't be read."""
    try:
        if sys.platform == "win32":
            with open(os_path(path) + WINDOWS_STREAM, "rb") as f:
                data = f.read(MAX_MARK + 1)
        elif sys.platform == "darwin":
            data = _mac_get(path)
        else:
            return None
    except OSError:
        return None
    return data if data and len(data) <= MAX_MARK else None


def mark_tree(folder: str, source: str) -> int:
    """Put `source`'s mark on every file in `folder`; returns how many couldn't get it. Never raises and never
    stops early, not even for Cancel: it runs after every unzip, even one that failed or was cancelled half-way,
    because a program that lands on disk without the mark runs without Windows' or macOS's warning."""
    if not supported():
        return 0
    the_mark = read_mark(source)
    if the_mark is None:
        return 0
    failed = 0
    for here, _dirs, files in os.walk(os_path(folder)):  # unreadable folders are skipped (os.walk's default)
        for name in files:
            if write_mark(os.path.join(here, name), the_mark):
                failed += 1
    return failed


def write_mark(path: str, mark: bytes) -> str | None:
    """Put `mark` on one unzipped file. Returns why it failed, or None."""
    try:
        if sys.platform == "win32":
            with open(os_path(path) + WINDOWS_STREAM, "wb") as f:
                f.write(mark)
        elif sys.platform == "darwin":
            _mac_set(path, mark)
    except OSError as e:
        return e.strerror or str(e)
    return None


# ---- macOS: getxattr / setxattr from the C library (Python's os.getxattr is Linux-only) ----

_libc = None


def _mac_libc():
    global _libc
    if _libc is None:
        import ctypes
        import ctypes.util
        lib = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        lib.getxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t,
                                 ctypes.c_uint32, ctypes.c_int]
        lib.getxattr.restype = ctypes.c_ssize_t
        lib.setxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t,
                                 ctypes.c_uint32, ctypes.c_int]
        lib.setxattr.restype = ctypes.c_int
        _libc = lib
    return _libc


def _mac_get(path: str) -> bytes | None:
    import ctypes
    import os
    lib = _mac_libc()
    buf = ctypes.create_string_buffer(MAX_MARK + 1)
    n = lib.getxattr(os.fsencode(path), MAC_ATTR, buf, len(buf), 0, 0)
    if n < 0:
        err = ctypes.get_errno()
        if err == 93:  # ENOATTR: no mark
            return None
        raise OSError(err, os.strerror(err), path)
    return buf.raw[:n]


def _mac_set(path: str, mark: bytes) -> None:
    import ctypes
    import os
    lib = _mac_libc()
    if lib.setxattr(os.fsencode(path), MAC_ATTR, mark, len(mark), 0, 0) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), path)
