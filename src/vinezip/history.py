"""Local backup log: one JSON line per run, kept on this computer only.

Recorded: time, action, backup *file name* (not its path or anything inside it), fingerprints, verdict and file
count. Never recorded: key paths, names of files inside backups, or anything that could decrypt a backup.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__

LOG_NAME = "history.jsonl"


def data_dir() -> Path:
    if override := os.environ.get("VINEZIP_HOME"):
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "vinezip"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "vinezip"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "vinezip"


def log_path() -> Path:
    return data_dir() / LOG_NAME


def append(action: str, backup_name: str, verdict: str, age_sha256: str | None,
           content_sha256: str | None, files: int | None) -> str | None:
    """Add one record. Returns an error message instead of raising: a logging problem must never
    turn a good backup check into a failure."""
    record = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "action": action, "backup": backup_name, "verdict": verdict,
        "age_sha256": age_sha256, "content_sha256": content_sha256, "files": files, "vinezip": __version__,
    }
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as e:
        return f"couldn't write the backup log ({e.strerror})"
    return None


def read_all() -> list[dict]:
    """All readable records, oldest first. Damaged lines are skipped rather than failing."""
    try:
        lines = log_path().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    except OSError:
        return []
    records = []
    for line in lines:
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(rec, dict) and "time" in rec:
            records.append(rec)
    return records


def find_by_age_sha256(sha: str) -> list[dict]:
    return [r for r in read_all() if r.get("age_sha256") == sha]


def local_time(rec: dict) -> str:
    try:
        return datetime.fromisoformat(rec["time"]).astimezone().strftime("%Y-%m-%d %H:%M")
    except (KeyError, ValueError):
        return "?"
