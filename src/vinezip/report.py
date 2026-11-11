"""Turn the drill's findings into a PASS / PASS WITH WARNINGS / FAIL verdict, a summary,
and a "what to do next" section."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import messages as m
from .extract import ExtractResult
from .names import NamePlan

MAX_LISTED = 10
PASS, WARN, FAIL = "PASS", "PASS WITH WARNINGS", "FAIL"


@dataclass
class DrillOutcome:
    backup_name: str
    age_bin: str | None = None
    archive_format: str | None = None
    sha256: str | None = None
    reference_status: str = "none"  # "found" / "unreadable" / "none" / "flag"
    reference_sha256: str | None = None
    reference_source: str | None = None
    plan: NamePlan | None = None
    extract: ExtractResult | None = None
    plaintext_zip: str | None = None
    plaintext_zip_status: str = "absent"  # "matches" / "differs" / "absent"
    kept_at: str | None = None
    fatal: m.Problem | None = None  # set when the drill couldn't finish
    cleanup_problem: m.Problem | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def hash_mismatch(self) -> bool:
        return bool(self.reference_sha256 and self.sha256 and self.sha256 != self.reference_sha256)


def failures(o: DrillOutcome) -> list[m.Problem]:
    out = []
    if o.fatal:
        out.append(o.fatal)
    if o.hash_mismatch:
        out.append(m.hash_mismatch(o.reference_source or "the server hash"))
    if o.plan and o.plan.blocked:
        out.append(m.unsafe_entries(len(o.plan.blocked)))
    if o.extract and o.extract.problems:
        out.append(m.extraction_problems(len(o.extract.problems)))
    if o.cleanup_problem:
        out.append(o.cleanup_problem)
    return out


def warnings(o: DrillOutcome) -> list[m.Problem]:
    out = []
    if o.reference_status == "unreadable":
        out.append(m.sidecar_unreadable(o.reference_source or "the .sha256 file"))
    elif o.reference_status == "none":
        out.append(m.no_server_hash())
    if o.plaintext_zip_status == "differs":
        out.append(m.plaintext_differs_from_backup(o.plaintext_zip or "the plaintext file"))
    return out


def verdict(o: DrillOutcome) -> str:
    if failures(o):
        return FAIL
    if warnings(o) or (o.plan and (o.plan.renamed or o.plan.legacy_encoding or o.plan.skipped_links)):
        return WARN
    return PASS


def _listing(title: str, rows: list[str]) -> list[str]:
    lines = [f"  {title}:"]
    lines += [f"    - {r}" for r in rows[:MAX_LISTED]]
    if len(rows) > MAX_LISTED:
        lines.append(f"    ... and {len(rows) - MAX_LISTED} more")
    return lines


def _summary(o: DrillOutcome) -> list[str]:
    lines = []
    if o.age_bin:
        lines.append(f"  age used ....... {o.age_bin}")
    if o.sha256:
        lines.append(f"  decrypt ........ ok (sha256 {o.sha256})")
    if o.reference_sha256 and o.sha256:
        match = "MATCHES" if not o.hash_mismatch else "DOES NOT MATCH"
        lines.append(f"  server hash .... {match} ({o.reference_source})")
    if o.plaintext_zip_status == "matches":
        lines.append(f"  plaintext ...... {o.plaintext_zip} is identical to the backup's contents")
    if o.archive_format:
        lines.append(f"  format ......... {o.archive_format}")
    if o.extract:
        e = o.extract
        lines.append(f"  entries ........ {e.files_verified}/{e.files_expected} files verified ({e.bytes_written:,} bytes)")
        if e.long_paths:
            lines.append(f"  long paths ..... {e.long_paths} over 260 chars (handled)")
    if o.plan:
        p = o.plan
        if p.skipped_links:
            lines += _listing(f"{len(p.skipped_links)} links not restored (links are never created, for safety)",
                              [f"{a}  [{kind}]" for a, kind in p.skipped_links])
        if p.renamed:
            lines += _listing(f"renamed {len(p.renamed)} entries so nothing was overwritten",
                              [f"{a}  ->  {b}  [{why}]" for a, b, why in p.renamed])
        if p.legacy_encoding:
            lines += _listing(f"{len(p.legacy_encoding)} names not marked UTF-8 (decoded as legacy, check they look right)",
                              p.legacy_encoding)
        if p.blocked:
            lines += _listing(f"BLOCKED {len(p.blocked)} unsafe entries (not extracted)",
                              [f"{a}  [{why}]" for a, why in p.blocked])
    if o.extract and o.extract.problems:
        lines += _listing(f"PROBLEMS ({len(o.extract.problems)})", [f"{a}: {why}" for a, why in o.extract.problems])
    for note in o.notes:
        lines.append(f"  note ........... {note}")
    if o.kept_at:
        lines.append(f"  restored to .... {o.kept_at}")
    elif not o.cleanup_problem:
        lines.append("  temp plaintext . cleaned up")
    return lines


def render(o: DrillOutcome) -> str:
    v = verdict(o)
    lines = [f"RESTORE DRILL - {o.backup_name}   {v}", ""]
    lines += _summary(o)

    lines += ["", "WHAT TO DO NEXT"]
    if v == FAIL:
        lines += [m.render(p) for p in failures(o)]
    else:
        lines += [m.render(p) for p in warnings(o)]
        if o.plan and o.plan.renamed:
            lines.append("  - Renamed entries above are only for this restore; the backup itself is unchanged.")
        lines.append(f"  - Backup verified. Upload {o.backup_name} (and its .sha256, if you have one) to your cloud storage.")
    return "\n".join(lines)
