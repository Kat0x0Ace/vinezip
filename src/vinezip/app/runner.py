"""Runs one engine call on a background thread so the window stays responsive, and relays progress as Qt
signals. Cancel is forwarded to the engine's Progress (which kills age at once; clean-up still runs)."""
from __future__ import annotations

import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .. import api
from ..progress import Progress
from . import start_model as sm

THROTTLE_SECONDS = 0.05   # at most ~20 progress updates a second reach the window
MAX_AGE_MESSAGES = 8192   # bytes of age's own messages kept for "Copy details"


def call_for(s: sm.StartState, progress: Progress, fingerprint_off: bool = False) -> api.RunResult:
    """The engine call a ready Start screen asks for. fingerprint_off = the Settings choice "I don't use one"."""
    path = s.picked.path
    if s.action == sm.ZIP:
        return api.zip_and_verify(path, output=s.zip_to, progress=progress)
    if s.action == sm.ENCRYPT:
        return api.encrypt(path, s.key, progress=progress, fingerprint_off=fingerprint_off)
    if s.action == sm.RESTORE:  # "Extract + check": an .age file is decrypted first, a plain archive isn't
        return api.extract(path, s.restore_to, s.key or Path("key.txt"), progress=progress,
                           fingerprint_off=fingerprint_off, into_top=s.into_top, unpack=s.unpack)
    return api.verify(path, s.key, quick=bool(s.quick), progress=progress, fingerprint_off=fingerprint_off)


class RunThread(QThread):
    step = Signal(str, str)        # engine step name, human detail
    files = Signal(int, object)    # done, total (None when unknown)
    data = Signal(int, object)     # bytes done, total
    done = Signal(object, str)     # RunResult, age's own messages
    crashed = Signal(str)          # a bug: short description (never a traceback in the window)

    def __init__(self, state: sm.StartState, parent=None, fingerprint_off: bool = False):
        super().__init__(parent)
        self.state = state
        self.fingerprint_off = fingerprint_off
        self._last = 0.0
        self._stderr = tempfile.TemporaryFile()  # anonymous: deleted automatically when closed
        self.progress = Progress(on_step=self._on_step, on_files=self._on_files, on_data=self._on_data,
                                 age_stderr=self._stderr)

    def cancel(self) -> None:
        self.progress.cancel()

    def _on_step(self, name: str, detail: str) -> None:
        self._last = 0.0
        self.step.emit(name, detail)

    def _throttled(self, done: int, total) -> bool:
        now = time.monotonic()
        if done == total or now - self._last >= THROTTLE_SECONDS:
            self._last = now
            return True
        return False

    def _on_files(self, done: int, total) -> None:
        if self._throttled(done, total):
            self.files.emit(done, total)

    def _on_data(self, done: int, total) -> None:
        if self._throttled(done, total):
            self.data.emit(done, total)

    def _age_messages(self) -> str:
        try:
            self._stderr.seek(0)
            return self._stderr.read(MAX_AGE_MESSAGES).decode("utf-8", errors="replace").strip()
        except (OSError, ValueError):
            return ""
        finally:
            try:
                self._stderr.close()
            except OSError:
                pass

    def run(self) -> None:
        try:
            res = call_for(self.state, self.progress, self.fingerprint_off)
        except Exception as e:  # noqa: BLE001 - last resort, same as the command line's
            self._age_messages()
            self.crashed.emit(f"{type(e).__name__}: {e}")
            return
        self.done.emit(res, self._age_messages())
