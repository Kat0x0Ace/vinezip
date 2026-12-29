"""Start's automatic "have I checked this exact file before?" for a picked .age (what the History card's
"Check a downloaded backup" does, without having to go there). Pure: the fingerprint is taken on a background
thread by start_screen, this only decides what the small pill under the file name says.

Four answers, and nothing for a backup History has never seen (a brand-new backup is the normal case):
  same file, its check passed       -> green  "✓ same file you checked on 12 Dec · PASS"
  same file, its check failed       -> red    "! this exact file failed its check on 12 Dec" + what to do
  same name, different fingerprint  -> amber  "! different from the copy you checked on 12 Dec" + what to do
  still fingerprinting              -> plain  "comparing with History…"
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..report import FAILED  # FAIL or THREAT FOUND
from . import history_model as hm


@dataclass(frozen=True)
class Match:
    tag: str
    tone: str | None = None  # Tag tone: "good" / "bad" / "warn", None = plain
    note: str = ""           # one line under the file name: what to do (only when something is wrong)


BUSY = Match("comparing with History…")


def worth_checking(records: list[dict], days: int | None) -> bool:
    """Only fingerprint when History holds something to compare with (the log is on and has a backup in it)."""
    return days != 0 and any(r.get("age_sha256") for r in hm.visible(records, days))


def when(rec: dict, now: datetime | None = None) -> str:
    """"12 Dec" (or "12 Dec 2025" for another year), in local time."""
    try:
        t = datetime.fromisoformat(rec["time"]).astimezone()
    except (KeyError, ValueError, TypeError):
        return "an earlier date"
    year = "" if t.year == (now or datetime.now().astimezone()).year else f" {t.year}"
    return f"{t.day} {t:%b}{year}"


def decide(name: str, sha256: str, records: list[dict], days: int | None,
           now: datetime | None = None) -> Match | None:
    """What to say about the .age called `name` with this fingerprint, given the log. None = say nothing."""
    kept = hm.visible(records, days)
    same = [r for r in kept if r.get("age_sha256") == sha256]
    if same:
        last = same[-1]
        if last.get("verdict") in FAILED:
            return Match(f"! this exact file failed its check on {when(last, now)}", "bad",
                         "Don't rely on this copy: use another copy of the backup, or check it again to see why.")
        return Match(f"✓ same file you checked on {when(last, now)} · {last.get('verdict')}", "good")
    renamed = [r for r in kept if r.get("backup") == name and r.get("age_sha256")]
    if renamed:
        return Match(f"! different from the copy you checked on {when(renamed[-1], now)}", "warn",
                     "It changed since you checked it. Run Check on it before trusting it.")
    return None
