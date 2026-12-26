"""The History screen as plain data: which log entries to show (honouring the retention setting), and the
"last verified backup" headline. No Qt here."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .. import history
from ..report import FAIL, PASS, WARN

RETENTION_LABEL = {"forever": "forever", "365": "1 year", "90": "90 days", "30": "30 days", "none": ""}


@dataclass(frozen=True)
class Row:
    when: str
    action: str
    verdict: str
    tone: str           # "pass" / "warn" / "fail"
    files: str
    backup: str


def _timestamp(rec: dict) -> float:
    try:
        return datetime.fromisoformat(rec["time"]).timestamp()
    except (KeyError, ValueError, TypeError):
        return 0.0


def visible(records: list[dict], days: int | None, now: float | None = None) -> list[dict]:
    """Entries the retention setting still keeps. Shortening retention hides older entries at once; they are
    actually removed the next time a check is saved (the same rule as the command line)."""
    if days == 0:
        return []
    if days is None:
        return list(records)
    cutoff = (now or datetime.now(timezone.utc).timestamp()) - days * 86400
    return [r for r in records if _timestamp(r) >= cutoff]


def tone(verdict: str) -> str:
    return {PASS: "pass", WARN: "warn"}.get(verdict, "fail")


ACTION_LABEL = {"verify": "check", "encrypt": "encrypt + check", "restore": "restore + check"}  # stored ids stay


def rows(records: list[dict]) -> list[Row]:
    out = []
    for r in reversed(records):  # newest first
        files = r.get("files")
        action = str(r.get("action", "?"))
        out.append(Row(history.local_time(r), ACTION_LABEL.get(action, action), str(r.get("verdict", "?")),
                       tone(str(r.get("verdict", FAIL))), "—" if files is None else f"{files:,}",
                       str(r.get("backup", "?"))))
    return out


def ago(rec: dict | None, now: float | None = None) -> str:
    if rec is None:
        return "never"
    days = int(((now or datetime.now(timezone.utc).timestamp()) - _timestamp(rec)) // 86400)
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"


def last_verified(records: list[dict]) -> dict | None:
    """The newest check that didn't fail."""
    for r in reversed(records):
        if r.get("verdict") in (PASS, WARN):
            return r
    return None


def would_remove(records: list[dict], days: int | None) -> int:
    """How many entries a retention choice hides now (and removes at the next saved check)."""
    return len(records) - len(visible(records, days))
