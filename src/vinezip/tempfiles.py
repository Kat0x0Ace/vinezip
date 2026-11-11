"""Private temporary folders: created per run, always deleted, and leftovers from crashed runs swept up."""
from __future__ import annotations

import os
import shutil
import stat
import tempfile
import time

from .extract import os_path

TEMP_PREFIX = "vinezip-"
STALE_AFTER_SECONDS = 60 * 60


def make_private_dir() -> str:
    """mkdtemp creates the folder readable only by the current user (0700 on Mac/Linux; on Windows
    it sits in the user's own %TEMP%, which other users can't open)."""
    return tempfile.mkdtemp(prefix=TEMP_PREFIX)


def remove_tree(path: str) -> str | None:
    """Delete a folder, clearing read-only flags if needed. Returns an error description or None."""
    def clear_readonly_and_retry(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)

    try:
        if os.path.exists(os_path(path)):
            shutil.rmtree(os_path(path), onexc=clear_readonly_and_retry)
    except OSError as e:
        return e.strerror or str(e)
    return None


def remove_stale_tempdirs() -> int:
    """Remove leftovers from earlier runs that died before cleanup (power loss, killed process)."""
    removed = 0
    cutoff = time.time() - STALE_AFTER_SECONDS
    try:
        entries = list(os.scandir(tempfile.gettempdir()))
    except OSError:
        return 0
    for entry in entries:
        if entry.name.startswith(TEMP_PREFIX) and entry.is_dir(follow_symlinks=False):
            try:
                if entry.stat().st_mtime < cutoff and remove_tree(entry.path) is None:
                    removed += 1
            except OSError:
                pass
    return removed
