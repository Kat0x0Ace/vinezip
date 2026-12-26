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
        # errors="replace": a damaged byte spoils only its own line (skipped below), never the whole log
        lines = log_path().read_text(encoding="utf-8", errors="replace").splitlines()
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


def delete_log() -> str | None:
    """Used by the 'don't keep a log' setting. Returns an error message or None."""
    try:
        log_path().unlink()
    except FileNotFoundError:
        pass
    except OSError as e:
        return f"couldn't delete the backup log ({e.strerror})"
    return None


def prune(days: int) -> str | None:
    """Drop records older than `days`. Rewrites the log atomically. Returns an error message or None."""
    cutoff = datetime.now(timezone.utc).timestamp() - days * 86400
    kept, dropped = [], 0
    for rec in read_all():
        try:
            when = datetime.fromisoformat(rec["time"]).timestamp()
        except (KeyError, ValueError, TypeError):
            when = 0  # unreadable time: treat as old
        if when >= cutoff:
            kept.append(rec)
        else:
            dropped += 1
    if not dropped:
        return None
    path = log_path()
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            for rec in kept:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    except OSError as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        return f"couldn't trim the backup log ({e.strerror})"
    return None


def find_by_age_sha256(sha: str) -> list[dict]:
    return [r for r in read_all() if r.get("age_sha256") == sha]


def local_time(rec: dict) -> str:
    try:
        return datetime.fromisoformat(rec["time"]).astimezone().strftime("%Y-%m-%d %H:%M")
    except (KeyError, ValueError):
        return "?"
