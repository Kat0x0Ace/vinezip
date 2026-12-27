"""Turn a run's findings into a PASS / PASS WITH WARNINGS / FAIL (or THREAT FOUND) verdict, a summary,
and a "what to do next" section."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import messages as m
from .extract import ExtractResult
from .names import NamePlan
from .safety import SafetyReport
from .single import SingleFile

MAX_LISTED = 10
PASS, WARN, FAIL = "PASS", "PASS WITH WARNINGS", "FAIL"
THREAT = "THREAT FOUND"  # Windows Defender recognised malware in an unzipped archive: a failure, said plainly
FAILED = (FAIL, THREAT)
TITLES = {"verify": "RESTORE DRILL", "encrypt": "ENCRYPT + CHECK", "restore": "RESTORE + CHECK",
          "extract": "EXTRACT + CHECK", "zip": "ZIP + CHECK"}
KEEPS_FILES = ("restore", "extract")  # actions that leave the files in a folder the user chose


@dataclass
class DrillOutcome:
    backup_name: str
    action: str = "verify"  # "verify" / "encrypt" / "restore" (.age into a folder) / "extract" (plain archive)
    #                         / "zip" (a folder into a standard .zip; kept_at = the zip)
    quick: bool = False
    age_bin: str | None = None
    archive_format: str | None = None
    sha256: str | None = None
    reference_status: str = "none"  # "found" / "unreadable" / "none" / "flag" / "made"
    reference_sha256: str | None = None
    reference_source: str | None = None
    reference_expected: str | None = None  # the sidecar name looked for, e.g. backup.tar.gz.sha256
    reference_anchor: str | None = None    # the file it should sit next to (the .age, or what was encrypted)
    reference_optional: bool = False       # extracting a plain archive: no sidecar is normal, not a warning
    reference_off: bool = False            # the user turned the fingerprint warning off in Settings
    plan: NamePlan | None = None
    extract: ExtractResult | None = None
    plaintext_zip: str | None = None  # the original archive next to the .age, if any
    plaintext_zip_status: str = "absent"  # "matches" / "differs" / "absent"
    source_folder: str | None = None  # encrypt-a-folder: the folder that was backed up
    source_total: int = 0
    source_problems: list[tuple[str, str]] = field(default_factory=list)
    skipped_sources: list[tuple[str, str]] = field(default_factory=list)
    kept_at: str | None = None
    saved_file: str | None = None          # restore without unpacking (or a single file): the one file written
    stripped_top: str | None = None        # extract: the archive's one top folder, extracted as `kept_at`
    safety: SafetyReport | None = None     # extract (plain archive): the Safety check on what was written
    single: SingleFile | None = None       # the .age holds one plain file, not an archive
    fatal: m.Problem | None = None
    cancelled: bool = False  # stopped with Cancel (the app shows its own screen for this)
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
    if o.source_problems:
        out.append((m.zip_differs if o.action == "zip" else m.restore_differs_from_original)(len(o.source_problems)))
    if o.cleanup_problem:
        out.append(o.cleanup_problem)
    if o.safety and o.safety.threats:
        out.insert(0, m.malware_found(o.safety.threats))
    return out


def warnings(o: DrillOutcome) -> list[m.Problem]:
    out = []
    if o.reference_status == "unreadable":
        out.append(m.sidecar_unreadable(o.reference_source or "the .sha256 file"))
    elif o.reference_status == "none" and not (o.reference_optional or o.reference_off):
        out.append(m.no_server_hash(o.reference_expected, o.reference_anchor))
    if o.plaintext_zip_status == "differs":
        out.append(m.plaintext_differs_from_backup(o.plaintext_zip or "the plaintext file"))
    if o.skipped_sources:
        out.append((m.files_not_in_zip if o.action == "zip" else m.files_not_backed_up)(len(o.skipped_sources)))
    if o.safety and o.safety.flags and not o.safety.threats:
        out.append(m.safety_flags(o.safety.headline()))
    return out


def verdict(o: DrillOutcome) -> str:
    if o.safety and o.safety.threats:
        return THREAT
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
    plain = o.action == "extract"  # an unencrypted archive: nothing was decrypted, age wasn't used
    if o.age_bin and not plain:
        lines.append(f"  age used ....... {o.age_bin}")
    if o.action == "encrypt" and o.sha256:
        lines.append(f"  encrypted ...... -> {o.backup_name}")
    if o.action == "zip" and o.sha256:
        lines.append(f"  zipped ......... -> {o.kept_at} (sha256 {o.sha256})")
        lines.append("  encryption ..... none - anyone who gets this zip can open it")
    elif o.sha256:
        lines.append(f"  archive ........ not encrypted (sha256 {o.sha256})" if plain
                     else f"  decrypt ........ ok (sha256 {o.sha256})")
    if o.reference_sha256 and o.sha256:
        match = "MATCHES" if not o.hash_mismatch else "DOES NOT MATCH"
        label = "checksum ......."
        lines.append(f"  {label} {match} ({o.reference_source})")
    elif o.reference_status == "none" and o.reference_off and not o.reference_optional:
        lines.append("  checksum ....... no .sha256 next to it, download not compared (optional)")
    if o.plaintext_zip_status == "matches":
        lines.append(f"  plaintext ...... {o.plaintext_zip} is identical to the backup's contents")
    if o.single:
        lines.append(f"  contents ....... one file, not an archive: {o.single.name} ({o.single.size:,} bytes)")
        lines.append("  checked ........ decrypted in full - age refuses a file that was cut short or changed")
        if o.single.compression:
            lines.append(f"  {o.single.compression + ' ':.<16} its own checksum checked too")
        if o.plaintext_zip_status != "matches":  # an original next to it was compared byte for byte instead
            lines.append("  not checked .... what's in it - open it to be sure it's the file you expect")
    if o.archive_format:
        bare = " (no checksum of its own - files unpacked exactly as stored)" if o.archive_format == "tar" else ""
        lines.append(f"  format ......... {o.archive_format}{bare}")
    if o.extract:
        e = o.extract
        how = ("read back out of the zip" if o.action == "zip" else
               "checked inside the archive - nothing unpacked" if e.in_place and o.action == "restore" else
               "checked in place (quick check - nothing extracted)" if e.in_place else "checked")
        lines.append(f"  entries ........ {e.files_verified}/{e.files_expected} files {how} ({e.bytes_written:,} bytes)")
        if e.long_paths:
            lines.append(f"  long paths ..... {e.long_paths} over 260 chars (handled)")
    if o.source_folder and o.extract and not o.source_problems:
        lines.append(f"  original ....... {o.source_total}/{o.source_total} files identical to {o.source_folder}")
    if o.skipped_sources:
        lines += _listing(f"{len(o.skipped_sources)} items NOT {'in the zip' if o.action == 'zip' else 'backed up'}",
                          [f"{a}  [{why}]" for a, why in o.skipped_sources])
    if o.source_problems:
        lines += _listing(f"DIFFERENT FROM ORIGINAL ({len(o.source_problems)})",
                          [f"{a}: {why}" for a, why in o.source_problems])
    if o.plan:
        p = o.plan
        if p.skipped_links:
            lines += _listing(f"{len(p.skipped_links)} links not restored (links are never created, for safety)",
                              [f"{a}  [{kind}]" for a, kind in p.skipped_links])
        if p.renamed and not (o.extract and o.extract.in_place):
            lines += _listing(f"renamed {len(p.renamed)} entries so nothing was overwritten",
                              [f"{a}  ->  {b}  [{why}]" for a, b, why in p.renamed])
        elif p.renamed:
            lines += _listing(f"{len(p.renamed)} entries would be renamed on restore so nothing is overwritten",
                              [f"{a}  ->  {b}  [{why}]" for a, b, why in p.renamed])
        if p.legacy_encoding:
            lines += _listing(f"{len(p.legacy_encoding)} names not marked UTF-8 (decoded as legacy, check they look right)",
                              p.legacy_encoding)
        if p.blocked:
            lines += _listing(f"BLOCKED {len(p.blocked)} unsafe entries (not extracted)",
                              [f"{a}  [{why}]" for a, why in p.blocked])
    if o.safety:
        lines += _safety_lines(o.safety)
    if o.extract and o.extract.problems:
        lines += _listing(f"PROBLEMS ({len(o.extract.problems)})", [f"{a}: {why}" for a, why in o.extract.problems])
    for note in o.notes:
        lines.append(f"  note ........... {note}")
    if o.action == "zip":
        pass  # the zip's path is on the "zipped" line; nothing temporary was made
    elif o.saved_file:
        lines.append(f"  restored to .... {o.saved_file}" + ("" if o.single else " (not encrypted)"))
    elif o.kept_at and (o.single or (o.extract and o.extract.in_place)):
        pass  # nothing was kept: it failed before the file was saved
    elif o.kept_at:
        lines.append(f"  extracted to ... {o.kept_at}")
    elif not o.cleanup_problem:
        lines.append("  temp plaintext . cleaned up")
    return lines


def _safety_lines(s: SafetyReport) -> list[str]:
    marks = {"ok": "ok", "warn": "!!", "na": "--", "bad": "XX"}
    if s.flags:
        lines = _listing(f"SAFETY CHECK - {s.headline()}", [f"{f.title}. {f.detail}" for f in s.flags])
    else:
        lines = [f"  safety check ... nothing found ({len(s.lines)} checks)"]
    lines += [f"    [{marks[ln.tone]}] {ln.text}" + (f" ({ln.sub})" if ln.sub else "") for ln in s.lines]
    lines.append("    These checks catch known tricks. They can't prove a file is harmless.")
    return [line.replace("→", "->") for line in lines]  # a Windows console can't print the arrow


def _next_step(o: DrillOutcome) -> str:
    if o.action == "zip":
        return f"  - Your zip is ready: {o.kept_at}. It isn't encrypted - for private files, use an .age backup."
    if o.action in KEEPS_FILES and o.saved_file:
        if o.single:
            return f"  - Your file is restored and checked: {o.saved_file}."
        return (f"  - Your archive is restored and checked: {o.saved_file}. It isn't encrypted - keep it somewhere "
                "private, or delete it when you're done.")
    if o.action in KEEPS_FILES:
        done = "extracted" if o.action == "extract" else "restored"
        return f"  - Your files are {done} and checked in {o.kept_at}."
    if o.action == "encrypt":  # just made: it can't be in cloud storage yet
        return (f"  - Backup checked - safe to upload. Upload {o.backup_name}"
                + ("" if o.source_folder else " (and its .sha256, if you have one)") + " to your cloud storage.")
    if o.source_folder:
        return f"  - Backup checked - safe to upload. If {o.backup_name} isn't in your cloud storage yet, upload it."
    return (f"  - Backup checked - safe to upload. If {o.backup_name} isn't in your cloud storage yet, upload it "
            "(with its .sha256, if you have one).")


def render(o: DrillOutcome) -> str:
    v = verdict(o)
    lines = [f"{TITLES.get(o.action, 'RESTORE DRILL')} - {o.backup_name}   {v}", ""]
    lines += _summary(o)

    lines += ["", "WHAT TO DO NEXT"]
    if v in FAILED:
        lines += [m.render(p) for p in failures(o)]
    else:
        lines += [m.render(p) for p in warnings(o)]
        if o.plan and o.plan.renamed and o.action not in KEEPS_FILES + ("zip",):
            lines.append("  - Renamed entries above only affect restores; the backup itself is unchanged.")
        lines.append(_next_step(o))
    return "\n".join(lines)
