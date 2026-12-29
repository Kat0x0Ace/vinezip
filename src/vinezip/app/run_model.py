"""The Running screen as plain data: which steps a run has, which one is active, how far along it is, and how
each step ended. Engine step events (progress.py) are mapped onto these rows. No Qt here."""
from __future__ import annotations

from dataclasses import dataclass

from .. import progress as pg
from ..api import RunResult
from ..report import FAIL, THREAT, WARN
from ..virus_scan import defender_path
from . import start_model as sm

TODO, NOW, DONE, WARNED, FAILED, SKIPPED = "todo", "now", "done", "warn", "failed", "skipped"


@dataclass
class Row:
    id: str            # an engine step name (progress.STEPS)
    title: str
    detail: str = ""
    state: str = TODO


def plan_rows(s: sm.StartState) -> list[Row]:
    p = s.picked
    folder = p.kind == "folder"
    rows: list[Row] = []
    if s.action == sm.ZIP:  # nothing temporary is made, so there's no clean-up row
        out = s.zip_to.name if s.zip_to else "a .zip"
        return [Row(pg.ZIP, f"Zip {p.name} → {out}", "a standard .zip · not encrypted"),
                Row(pg.VERIFY, "Read every file back out of the zip", "the zip is opened again, file by file"),
                Row(pg.COMPARE, "Compare with your folder", "byte for byte")]
    if s.action == sm.ENCRYPT:
        out = p.output.name if p.output else "an .age file"
        rows.append(Row(pg.ENCRYPT, f"Pack and encrypt {p.name} → {out}", "one stream: no unencrypted copy on disk")
                    if folder else Row(pg.ENCRYPT, f"Encrypt → {out}", "with the public half of your key"))
    plain = s.action == sm.RESTORE and p.kind == "plain"  # extracting an unencrypted archive: nothing to decrypt
    key = s.key.name if s.key else "your key"
    names = "unsafe names blocked · names Windows would merge"
    if s.action == sm.VERIFY and s.quick:
        rows.append(Row(pg.QUICK, f"Unlock with {key} and read every file inside", "nothing is unpacked"))
    elif (saved := sm.saved_file(s)) is not None:  # restore without unpacking
        rows.append(Row(pg.DECRYPT, f"Unlock with {key}", "into a private temp folder"))
        rows.append(Row(pg.READ, "Check every name", names))
        rows.append(Row(pg.VERIFY, "Check every file inside", "contents and all - nothing unpacked"))
        rows.append(Row(pg.EXTRACT, f"Save {saved.name} in {s.restore_to.name or s.restore_to}",
                        "read back to make sure it matches · never over another file"))
    else:
        if not plain:
            rows.append(Row(pg.DECRYPT, f"Unlock with {key}", "into a private temp folder"))
        if folder:
            rows.append(Row(pg.READ, "Confirm it's what was encrypted", f"its checksum · {names}"))
        elif p.sidecar == "found":
            rows.append(Row(pg.READ, "Confirm the download", f"against its checksum file · {names}"))
        else:
            rows.append(Row(pg.READ, "Check every name", names))
        where = s.restore_to.name if s.restore_to else ""
        rows.append(Row(pg.EXTRACT, (f"Unzip into {where}" if plain else f"Restore into {where}")
                        if s.action == sm.RESTORE else "Unpack into a private temp folder"))
        rows.append(Row(pg.VERIFY, "Check every file", "each one read back from disk"))
        if plain:
            rows.append(Row(pg.SAFETY, "Safety check", "programs in disguise · hidden data · downloaded mark"))
            if defender_path():
                rows.append(Row(pg.VIRUS, "Windows Defender scan", "on this computer - nothing is uploaded"))
    if s.action == sm.ENCRYPT and folder:
        rows.append(Row(pg.COMPARE, "Compare with your original folder", "byte for byte"))
    rows.append(Row(pg.CLEANUP, "Tidy up temporary files" if plain else "Delete the temporary files",
                    "always runs, even if something fails"))
    return rows


class RunTracker:
    """Follows engine events and works out what the Running screen shows."""

    def __init__(self, rows: list[Row]):
        self.rows = rows
        self.index = -1
        self.work_index = -1   # last step that did real work: clean-up always runs last, even after a failure
        self.within = 0.0      # how far through the current row (0..1)
        self.count_text = ""   # e.g. "1,204 / 3,485 files"

    def _find(self, step: str) -> int:
        for i, r in enumerate(self.rows):
            if r.id == step:
                return i
        return -1

    def step(self, name: str) -> None:
        i = self._find(name)
        if i < 0 or i < self.index:
            return
        for r in self.rows[:i]:
            if r.state in (TODO, NOW):
                r.state = DONE
        self.rows[i].state = NOW
        self.index, self.within, self.count_text = i, 0.0, ""
        if name != pg.CLEANUP:
            self.work_index = i

    def files(self, done: int, total: int | None) -> None:
        if total:
            self.within = min(1.0, done / total)
            self.count_text = f"{done:,} / {total:,} files"
        else:
            self.count_text = f"{done:,} files"
        if 0 <= self.index < len(self.rows):
            self.rows[self.index].detail = f"{done:,} of {total:,}" if total else f"{done:,} so far"

    def data(self, done: int, total: int | None) -> None:
        if total:
            self.within = min(1.0, done / total)
        self.count_text = f"{sm.fmt_bytes(done)} of {sm.fmt_bytes(total)}" if total else sm.fmt_bytes(done)

    @property
    def fraction(self) -> float:
        if not self.rows or self.index < 0:
            return 0.0
        return min(1.0, (self.index + self.within) / len(self.rows))

    def finish(self, res: RunResult) -> None:
        """Mark how each step ended, from the final result."""
        failed = self._failed_row(res)
        warned = self._warned_rows(res)
        for i, r in enumerate(self.rows):
            if r.id == pg.CLEANUP:
                cleanup_bad = bool(res.outcome and res.outcome.cleanup_problem)
                r.state = FAILED if cleanup_bad else DONE if res.outcome or res.stopped else SKIPPED
            elif failed is not None and i == failed:
                r.state = FAILED
            elif failed is not None and i > failed:
                r.state = SKIPPED
            else:
                r.state = WARNED if r.id in warned else DONE
        if res.verdict != FAIL:
            self.index, self.within = len(self.rows), 0.0

    def _failed_row(self, res: RunResult) -> int | None:
        if res.problem:
            return 0
        if res.stopped:
            return max(0, self._find(pg.ENCRYPT))
        o = res.outcome
        if res.verdict == THREAT:
            return self._find(pg.VIRUS) if self._find(pg.VIRUS) >= 0 else None
        if not o or res.verdict != FAIL:
            return None
        if o.fatal:
            return max(0, self.work_index)
        candidates = []
        if o.hash_mismatch or (o.plan and o.plan.blocked):
            candidates += [pg.READ, pg.QUICK]
        if o.extract and o.extract.problems:
            candidates += [pg.EXTRACT, pg.QUICK, pg.VERIFY]
        if o.source_problems:
            candidates.append(pg.COMPARE)
        for c in candidates:
            if (i := self._find(c)) >= 0:
                return i
        return None

    @staticmethod
    def _warned_rows(res: RunResult) -> set[str]:
        o = res.outcome
        if not o or res.verdict != WARN:
            return set()
        out = set()
        no_fp = o.reference_status == "none" and not (o.reference_optional or o.reference_off)
        if no_fp or o.reference_status == "unreadable" or (o.plan and (o.plan.renamed or o.plan.skipped_links
                                                                        or o.plan.legacy_encoding)):
            out |= {pg.READ, pg.QUICK}
        if o.skipped_sources:
            out.add(pg.ENCRYPT)
        if o.safety and o.safety.flags:
            out.add(pg.SAFETY)
        return out


def run_title(s: sm.StartState) -> str:
    if s.action == sm.ZIP:
        return "Zipping and checking…"
    if s.action == sm.RESTORE:
        if not s.unpack:
            return "Restoring your backup…"
        return "Restoring your files…" if s.picked and s.picked.kind == "age" else "Unzipping…"
    if s.action == sm.VERIFY and s.quick:
        return "Quick-checking your backup…"
    if s.action == sm.VERIFY:
        return "Checking your backup…"
    return "Encrypting and checking…"


def run_file(s: sm.StartState) -> str:
    """Which file this run is about, and where it is: "backup.zip.age · Downloads"."""
    p = s.picked
    if not p:
        return ""
    folder = p.path.parent
    return f"{p.name} · {folder.name or folder}"
