"""User settings, shared by the command line and (later) the desktop app.

Stored as settings.json next to the backup log, on this computer only. Security rules:
- Settings never hold secrets: the key *folder* is stored, never a key or its contents.
- Every value is checked against an allow-list; anything unknown or invalid is ignored (with a warning) and the
  default is used instead. A broken file never blocks a backup check.
- Writes are atomic (temp file + rename), so a crash can't leave a half-written file behind.
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .history import data_dir

FILE_NAME = "settings.json"

CHOICES = {
    "log": ("forever", "365", "90", "30", "none"),
    "after_pass": ("ask", "always", "never"),
    "check": ("full", "quick", "ask"),
    "theme": ("system", "light", "dark"),
    "fingerprint": ("warn", "off"),
    "start_mode": ("last", "backups", "files"),
    "last_mode": ("backups", "files"),
    "right_click": ("on", "off"),
}
LOG_DAYS = {"forever": None, "365": 365, "90": 90, "30": 30, "none": 0}
EXPLAIN = {
    "log": "how long to keep the backup log (forever, 365, 90, 30 days, or none = don't keep a log)",
    "after_pass": "after a pass: ask before deleting the key + verified plaintext, always delete, or never delete",
    "check": "default check for .age files: full test-restore, quick check, or ask each time",
    "key_dir": "folder where vinezip looks for key.txt when --key isn't given",
    "theme": "desktop app theme: system, light or dark",
    "fingerprint": "a backup without its server fingerprint (.sha256): warn, or off = I don't use one "
                   "(a .sha256 that is there is still checked)",
    "start_mode": "desktop app opens in: last = the mode you used last, backups, or files = Zip & Unzip",
    "last_mode": "desktop app: the mode used last (set by the app)",
    "right_click": "Windows: \"Zip with vinezip\" / \"Unzip with vinezip\" in Explorer's right-click menu, on or off "
                   "(applied the next time the desktop app opens)",
}
ALIASES = {"after-pass": "after_pass", "key-dir": "key_dir"}
MAX_PATH_LEN = 1024


def default_key_dir() -> str:
    return str(Path.home() / "Downloads")


@dataclass
class Settings:
    log: str = "forever"
    after_pass: str = "ask"
    check: str = "full"
    key_dir: str = field(default_factory=default_key_dir)
    theme: str = "system"
    fingerprint: str = "warn"
    start_mode: str = "last"
    last_mode: str = "backups"
    right_click: str = "on"
    warnings: list[str] = field(default_factory=list, compare=False, repr=False)

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("warnings")
        return d

    @property
    def log_days(self) -> int | None:
        """None = keep forever, 0 = don't keep a log, otherwise the number of days."""
        return LOG_DAYS[self.log]

    @property
    def fingerprint_off(self) -> bool:
        """True when the user doesn't use server fingerprints: a missing .sha256 is no longer a warning."""
        return self.fingerprint == "off"

    @property
    def opening_mode(self) -> str:
        """The desktop app's mode at launch: "backups" or "files" (Zip & Unzip)."""
        return self.last_mode if self.start_mode == "last" else self.start_mode

    def key_file(self) -> Path:
        return Path(self.key_dir).expanduser() / "key.txt"


def settings_path() -> Path:
    return data_dir() / FILE_NAME


def _valid(key: str, value) -> bool:
    if key in CHOICES:
        return isinstance(value, str) and value in CHOICES[key]
    if key == "key_dir":
        return isinstance(value, str) and 0 < len(value) <= MAX_PATH_LEN and "\x00" not in value
    return False


def load() -> Settings:
    s = Settings()
    path = settings_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return s
    except OSError as e:
        s.warnings.append(f"couldn't read {path.name} ({e.strerror}) - using defaults")
        return s
    except UnicodeError:  # not text at all: as damaged as bad JSON, and must not stop vinezip from starting
        s.warnings.append(f"{path.name} is damaged - using defaults (fix it with: vinezip settings reset)")
        return s
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        s.warnings.append(f"{path.name} is damaged - using defaults (fix it with: vinezip settings reset)")
        return s
    if not isinstance(data, dict):
        s.warnings.append(f"{path.name} is damaged - using defaults (fix it with: vinezip settings reset)")
        return s
    for key in Settings().to_dict():
        if key not in data:
            continue
        if _valid(key, data[key]):
            setattr(s, key, data[key])
        else:
            s.warnings.append(f"ignored an invalid value for '{key}' in {path.name} - using the default")
    return s


def save(s: Settings) -> None:
    """Atomic write: a temp file in the same folder, flushed to disk, then renamed over the old one."""
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(s.to_dict(), f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def set_value(s: Settings, key: str, value: str) -> str | None:
    """Change one setting in memory. Returns an error message, or None if it was accepted."""
    key = ALIASES.get(key, key)
    if key not in Settings().to_dict():
        return f"unknown setting '{key}'. Settings: {', '.join(Settings().to_dict())}"
    if key == "key_dir":
        value = str(Path(value).expanduser())
    if not _valid(key, value):
        allowed = ", ".join(CHOICES[key]) if key in CHOICES else "a folder path"
        return f"'{value}' isn't allowed for {key}. Use: {allowed}"
    setattr(s, key, value)
    return None
