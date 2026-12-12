"""Progress reporting and cancellation, shared by the command line and the desktop app.

The engine calls `step()` / `files()` / `data()` as it works; whoever started the run decides what to show.
`cancel()` may be called from another thread (the app's Cancel button): it kills any running `age` process
at once, and the engine stops at its next checkpoint. Clean-up of temporary plaintext still runs.
"""
from __future__ import annotations

import os
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from . import procs

# Step names. The app maps these to its progress pills; `detail` is a human sentence for the same moment.
ENCRYPT = "encrypt"      # encrypting a file, or packing + encrypting a folder
ZIP = "zip"              # zipping a folder into a standard .zip (zipper.py)
DECRYPT = "decrypt"      # decrypting into the private temp folder
READ = "read"            # fingerprinting the decrypted archive and checking its structure
EXTRACT = "extract"      # writing every file
VERIFY = "verify"        # re-reading every file from disk
QUICK = "quick"          # quick verify: decrypt + check every file's contents in one stream
COMPARE = "compare"      # encrypt-a-folder: comparing the restore with the original files
SAFETY = "safety"        # unzipping a plain archive: the Safety check on the files written (safety.py)
VIRUS = "virus"          # ...then Windows Defender scans them (virus_scan.py; Windows only)
CLEANUP = "cleanup"      # deleting temporary plaintext
STEPS = (ENCRYPT, ZIP, DECRYPT, READ, EXTRACT, VERIFY, QUICK, COMPARE, SAFETY, VIRUS, CLEANUP)

POLL_SECONDS = 0.2


class Cancelled(Exception):
    """The person pressed Cancel. Raised only at checkpoints, never inside clean-up."""


class Progress:
    def __init__(self, on_step: Callable[[str, str], None] | None = None,
                 on_files: Callable[[int, int | None], None] | None = None,
                 on_data: Callable[[int, int | None], None] | None = None, age_stderr=None):
        self._on_step, self._on_files, self._on_data = on_step, on_files, on_data
        self.age_stderr = age_stderr  # a file to collect age's messages in; None = straight to the terminal
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._procs: set[subprocess.Popen] = set()

    # ----- reporting (each one is also a cancel checkpoint unless check=False) -----

    def step(self, name: str, detail: str = "", check: bool = True) -> None:
        if check:
            self.check()
        if self._on_step:
            self._on_step(name, detail)

    def files(self, done: int, total: int | None) -> None:
        self.check()
        if self._on_files:
            self._on_files(done, total)

    def data(self, done: int, total: int | None) -> None:
        self.check()
        if self._on_data:
            self._on_data(done, total)

    # ----- cancellation -----

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self) -> None:
        if self._cancel.is_set():
            raise Cancelled()

    def cancel(self) -> None:
        """Thread-safe. Stops any running age process now; the engine notices at its next checkpoint."""
        self._cancel.set()
        with self._lock:
            running = list(self._procs)
        for proc in running:
            _kill(proc)

    @contextmanager
    def track(self, proc: subprocess.Popen) -> Iterator[subprocess.Popen]:
        """Register a subprocess so Cancel can kill it. Always reaps it on the way out."""
        with self._lock:
            self._procs.add(proc)
        try:
            if self._cancel.is_set():  # cancelled between starting the process and registering it
                _kill(proc)
            yield proc
        finally:
            with self._lock:
                self._procs.discard(proc)
            if proc.poll() is None:
                _kill(proc)
            proc.wait()
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe:
                    try:
                        pipe.close()
                    except OSError:
                        pass


def _kill(proc: subprocess.Popen) -> None:
    try:
        if proc.poll() is None:
            proc.kill()
    except OSError:
        pass  # already gone


def run_watched(progress: Progress, cmd: list[str], watch: str | None = None, total: int | None = None,
                **popen_kwargs) -> int:
    """Run a command that can be cancelled, reporting the size of `watch` (its output file) as it grows."""
    proc = subprocess.Popen(cmd, **popen_kwargs, **procs.extra(progress.age_stderr))
    with progress.track(proc):
        while True:
            try:
                return proc.wait(timeout=POLL_SECONDS)
            except subprocess.TimeoutExpired:
                pass
            if watch:
                try:
                    progress.data(os.path.getsize(watch), total)
                except OSError:
                    progress.check()  # output not created yet
            else:
                progress.check()

