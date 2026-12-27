"""Tiny file-like wrappers that hash data as it flows, so nothing has to be read twice."""
from __future__ import annotations

import hashlib


class HashingReader:
    """Wraps a readable stream; every byte read is added to a SHA-256. `prefix` replays bytes that
    were already peeked from the stream (used to sniff the archive format)."""

    def __init__(self, raw, prefix: bytes = b""):
        self._raw, self._prefix = raw, prefix
        self.sha = hashlib.sha256()
        self.bytes = 0

    def read(self, n: int = -1) -> bytes:
        if self._prefix:
            if n is None or n < 0:
                data, self._prefix = self._prefix + self._raw.read(), b""
            else:
                data, self._prefix = self._prefix[:n], self._prefix[n:]
                if len(data) < n:
                    data += self._raw.read(n - len(data))
        else:
            data = self._raw.read(n)
        self.sha.update(data)
        self.bytes += len(data)
        return data

    def drain(self, chunk: int = 1 << 20) -> None:
        while self.read(chunk):
            pass

    def hexdigest(self) -> str:
        return self.sha.hexdigest()


class PrefixReader:
    """Replays bytes already read from a stream, then carries on reading it (no hashing)."""

    def __init__(self, raw, prefix: bytes):
        self._raw, self._prefix = raw, prefix

    def read(self, n: int = -1) -> bytes:
        if not self._prefix:
            return self._raw.read(n)
        if n is None or n < 0:
            data, self._prefix = self._prefix + self._raw.read(), b""
            return data
        data, self._prefix = self._prefix[:n], self._prefix[n:]
        return data + (self._raw.read(n - len(data)) if len(data) < n else b"")


class HashingWriter:
    """Wraps a writable stream; every byte written is added to a SHA-256."""

    def __init__(self, raw):
        self._raw = raw
        self.sha = hashlib.sha256()
        self.bytes = 0

    def write(self, data: bytes) -> int:
        self.sha.update(data)
        self.bytes += len(data)
        self._raw.write(data)
        return len(data)

    def flush(self) -> None:
        self._raw.flush()

    def hexdigest(self) -> str:
        return self.sha.hexdigest()
