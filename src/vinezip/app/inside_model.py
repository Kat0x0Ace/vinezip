"""What the "What's inside" card says about an archive before it's unzipped, as plain data (no Qt, so it's testable).
Wording rule: say what was checked and what was found - never call a file "safe"."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..peek import Peek, visible
from .start_model import fmt_bytes

MAX_FINDINGS = 5  # more than this and the rest are summed up in one line


@dataclass
class Inside:
    summary: str                    # the header line, shown open or closed
    needs_look: bool                # opens by itself when True
    findings: list[tuple[str, str]] = field(default_factory=list)  # (file name, why it needs a look)
    more: int = 0                   # findings not listed
    checks: list[tuple[str, str]] = field(default_factory=list)    # (tone "ok" / "warn", text)
    tree: str = ""


def _n(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def describe(p: Peek) -> Inside:
    found: list[tuple[str, str]] = []
    if p.bomb:
        found.append((f"Unpacks to {fmt_bytes(p.unpacked)} from {fmt_bytes(p.packed)}",
                      "that's a \"zip bomb\", built to fill your disk. vinezip won't unzip it."))
    found += [(name, "would be written outside the folder - vinezip blocks it, so the unzip will fail")
              for name in p.escapes]
    found += [(name, "a link - vinezip never creates links, so it's left out") for name in p.links]
    found += [(visible(r.name), r.why[0].upper() + r.why[1:] + ". Only open "
               f"{'it' if r.count == 1 else 'them'} if you expected {'it' if r.count == 1 else 'them'}.")
              for r in p.risky]
    can_run = sum(r.count for r in p.risky if r.runs)

    size = f"{fmt_bytes(p.packed)} packed → {fmt_bytes(p.unpacked)} unpacked"
    checks = [
        ("ok", "Every path stays inside the folder") if not p.escapes
        else ("warn", f"{_n(len(p.escapes), 'path')} would land outside the folder"),
        ("ok", "No links or device files") if not p.links else ("warn", f"{_n(len(p.links), 'link')}, left out"),
        ("ok", f"Size is normal · {size}") if not p.bomb else ("warn", f"Size isn't normal · {size}"),
        ("ok", "No programs, scripts or shortcuts by name") if not can_run
        else ("warn", f"{_n(can_run, 'file')} that can run code"),
    ]
    counts = f"{_n(p.files, 'file')} · {fmt_bytes(p.unpacked)}"
    if found:
        summary = f"What's inside · {counts} · {_n(len(found), 'thing')} to look at"
    else:
        summary = f"What's inside · {counts} · nothing odd"
    return Inside(summary, bool(found), found[:MAX_FINDINGS], max(0, len(found) - MAX_FINDINGS), checks,
                  "\n".join(p.tree))


NOT_PEEKED = "Too big to look inside quickly. Every file is still checked while it unzips."
