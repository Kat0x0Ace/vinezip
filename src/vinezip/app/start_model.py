"""What the Start screen shows, as plain data: what was picked, what can be done with it, what's still missing.
No Qt here, so every rule is unit-testable and the screen itself only draws what this module decides."""
from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

from .. import api
from ..archive import detect_format
from ..decrypt import find_reference_hash, looks_like_age_file

ENCRYPT, VERIFY, RESTORE = "encrypt", "verify", "restore"
ACTIONS = (ENCRYPT, VERIFY, RESTORE)


@dataclass(frozen=True)
class Picked:
    path: Path
    kind: str                     # "age" / "plain" (unencrypted .zip or .tar.gz) / "folder" / "unknown"
    fmt: str | None = None        # "zip" / "tar.gz" (for .age: guessed from the name) / None
    size: int | None = None       # bytes; a folder's total arrives later from scan_folder()
    files: int | None = None      # folders only
    sidecar: str = "none"         # server fingerprint: "found" / "unreadable" / "none"
    output: Path | None = None    # where encrypting would write the .age
    output_exists: bool = False

    @property
    def name(self) -> str:
        return self.path.name or str(self.path)

    @property
    def where(self) -> str:
        return self.path.parent.name or str(self.path.parent)


def _age_inner_format(name: str) -> str | None:
    n = name.lower()
    if n.endswith((".tar.gz.age", ".tgz.age")):
        return "tar.gz"
    if n.endswith(".zip.age"):
        return "zip"
    return None


def inspect(path: Path) -> Picked:
    """Classify a dropped or chosen path by its contents (first bytes), not just its name."""
    if path.is_dir():
        out = path.resolve().parent / api.folder_output_name(path)
        return Picked(path, "folder", "tar.gz", output=out, output_exists=out.exists())
    try:
        size = path.stat().st_size
        if looks_like_age_file(path):
            ref = find_reference_hash(path)
            return Picked(path, "age", _age_inner_format(path.name), size, sidecar=ref.status)
        fmt = detect_format(path)
    except OSError:
        return Picked(path, "unknown")
    if not fmt:
        return Picked(path, "unknown", size=size)
    out = path.with_name(path.name + ".age")
    ref = find_reference_hash(out)  # the sidecar is named after the archive: backup.zip.sha256
    return Picked(path, "plain", fmt, size, sidecar=ref.status, output=out, output_exists=out.exists())


def scan_folder(picked: Picked, limit: int = 1_000_000) -> Picked:
    """Count a folder's files and bytes (slow for huge folders: run it off the window's thread)."""
    files = size = 0
    for root, _, names in os.walk(picked.path, followlinks=False):
        for n in names:
            files += 1
            try:
                size += os.lstat(os.path.join(root, n)).st_size
            except OSError:
                pass
            if files >= limit:
                return replace(picked, files=files, size=size)
    return replace(picked, files=files, size=size)


def suggested(p: Picked | None) -> str | None:
    if not p:
        return None
    return {"plain": ENCRYPT, "folder": ENCRYPT, "age": VERIFY}.get(p.kind)


def allowed(action: str, p: Picked | None) -> tuple[bool, str]:
    """Can this action run on what was picked? If not, a short reason for the greyed-out card."""
    if not p or p.kind == "unknown":
        return False, ""
    if action == ENCRYPT:
        return (True, "") if p.kind in ("plain", "folder") else (False, "Already encrypted")
    if p.kind == "age":
        return True, ""
    return False, "Folders get encrypted first" if p.kind == "folder" else "Needs an .age file"


@dataclass(frozen=True)
class FileProblem:
    title: str
    body: str


def file_problem(p: Picked | None, action: str | None) -> FileProblem | None:
    if not p:
        return None
    if p.kind == "unknown":
        return FileProblem("vinezip can't use this file.",
                           "Choose a .zip / .tar.gz backup, an .age file, or a folder. Nothing was read or changed.")
    if action == ENCRYPT and p.output_exists and p.output:
        return FileProblem("An encrypted copy already exists.",
                           f"{p.output.name} is already there, and vinezip never overwrites files. Delete or rename "
                           f"the old copy, or choose it instead and pick Verify.")
    return None


@dataclass(frozen=True)
class StartState:
    picked: Picked | None = None
    action: str | None = None
    quick: bool | None = None          # verify only; None = "ask each time" and not chosen yet
    restore_to: Path | None = None
    restore_problem: str | None = None  # e.g. the folder isn't empty
    key: Path | None = None
    key_found: bool = False

    @property
    def usable(self) -> bool:
        return bool(self.picked) and self.picked.kind != "unknown"


def pick(state: StartState, p: Picked | None, default_check: str) -> StartState:
    """A new file or folder: nothing is auto-selected (the person chooses; we only mark a suggestion)."""
    quick = None if default_check == "ask" else default_check == "quick"
    return replace(state, picked=p, action=None, quick=quick, restore_to=None, restore_problem=None)


def choose_action(state: StartState, action: str) -> StartState:
    ok, _ = allowed(action, state.picked)
    return replace(state, action=action) if ok else state


def choose_restore_folder(state: StartState, folder: Path | None) -> StartState:
    problem = api.check_empty_folder(str(folder)) if folder else None
    return replace(state, restore_to=None if problem else folder,
                   restore_problem=f"{folder} isn't empty. Choose a new or empty folder." if problem else None)


def with_key(state: StartState, key: Path | None) -> StartState:
    return replace(state, key=key, key_found=bool(key and key.is_file()))


def action_label(state: StartState) -> str:
    if state.action == ENCRYPT:
        return "Encrypt folder + verify" if state.picked and state.picked.kind == "folder" else "Encrypt + verify"
    if state.action == VERIFY:
        return "Quick check" if state.quick else "Verify"
    return "Restore to folder"


def go_button(state: StartState) -> tuple[str, bool]:
    """The big button's label says exactly what's missing, so it's never a mystery why it's greyed out."""
    if not state.usable:
        return "Choose a backup", False
    if not state.action:
        return "Choose what to do", False
    if file_problem(state.picked, state.action):
        return "Already encrypted", False
    if state.action == VERIFY and state.quick is None:
        return "Choose how thorough", False
    if state.action == RESTORE and not state.restore_to:
        return "Choose a folder", False
    if not state.key_found:
        return "Add key.txt to continue", False
    return action_label(state), True


PILLS = ("Backup", "What to do", "Key")


def stepper(state: StartState) -> list[tuple[str, str]]:
    """[(label, "done" / "cur" / "todo")] for the progress pills, ending in Start -> Ready."""
    done = [
        state.usable and not file_problem(state.picked, state.action),
        state.usable and bool(state.action)
        and not (state.action == RESTORE and not state.restore_to)
        and not (state.action == VERIFY and state.quick is None),
        state.usable and state.key_found,
    ]
    cur = done.index(False) if False in done else -1
    pills = [(name, "done" if d else "cur" if i == cur else "todo") for i, (name, d) in enumerate(zip(PILLS, done))]
    pills.append(("Ready", "ready") if cur == -1 else ("Start", "todo"))
    return pills


def fmt_bytes(n: int | None) -> str:
    if n is None:
        return ""
    for unit, size in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= size:
            return f"{n / size:.1f} {unit}" if unit == "GB" else f"{round(n / size)} {unit}"
    return f"{n} bytes"
