"""What the Start screen shows, as plain data: what was picked, what can be done with it, what's still missing.
No Qt here, so every rule is unit-testable and the screen itself only draws what this module decides."""
from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

from .. import api
from ..archive import DESCRIBED, SUFFIXES, detect_format
from ..single import named_as_archive
from ..decrypt import find_reference_hash, looks_like_age_file
from ..names import TopLevel
from ..peek import Peek, peek
from ..zipper import zip_name_for

ENCRYPT, VERIFY, RESTORE = "encrypt", "verify", "restore"  # shown as Encrypt / Check / Restore
ZIP = "zip"  # Zip & Unzip mode, a folder picked: zip it into a standard .zip (not one of the Backups cards)
ACTIONS = (ENCRYPT, VERIFY, RESTORE)
BACKUPS, FILES = "backups", "files"  # the two modes; FILES is shown as "Zip & Unzip"
ARCHIVE_SUFFIXES = SUFFIXES  # longest first: "backup.tar.xz" -> "backup"
INNER_FORMATS = {".tar.gz": "tar.gz", ".tgz": "tar.gz", ".tar.xz": "tar.xz", ".txz": "tar.xz", ".tar.bz2": "tar.bz2",
                 ".tbz2": "tar.bz2", ".tbz": "tar.bz2", ".tar": "tar", ".zip": "zip"}


@dataclass(frozen=True)
class Picked:
    path: Path
    kind: str                     # "age" / "plain" (unencrypted .zip or tar) / "single" (any other file) /
    #                               "folder" / "unknown" (unreadable, or named like an archive but isn't one)
    fmt: str | None = None        # "zip" / "tar.gz" / "tar.xz" / "tar.bz2" / "tar" (.age: from the name) / None
    size: int | None = None       # bytes; a folder's total arrives later from scan_folder()
    files: int | None = None      # folders only
    sidecar: str = "none"         # server fingerprint: "found" / "unreadable" / "none"
    output: Path | None = None    # where encrypting would write the .age
    output_exists: bool = False
    top: TopLevel | None = None   # unencrypted archives: what's at the top (None = couldn't tell cheaply)
    peek: Peek | None = None      # unencrypted archives: what's inside, from the listing (None = couldn't tell cheaply)

    @property
    def name(self) -> str:
        return self.path.name or str(self.path)

    @property
    def where(self) -> str:
        return self.path.parent.name or str(self.path.parent)


def _age_inner_format(name: str) -> str | None:
    n = name.lower()
    if not n.endswith(".age"):
        return None
    inner = next((s for s in SUFFIXES if n[:-4].endswith(s)), None)
    return INNER_FORMATS.get(inner) if inner else None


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
    if not fmt and (named_as_archive(path.name) or not path.is_file()):
        return Picked(path, "unknown", size=size)
    out = path.with_name(path.name + ".age")
    ref = find_reference_hash(out)  # the sidecar is named after the archive: backup.zip.sha256
    if not fmt:  # one plain file (a database dump, a PDF): Backups encrypts it as it is
        return Picked(path, "single", None, size, sidecar=ref.status, output=out, output_exists=out.exists())
    inside = peek(path)  # one read of the listing gives both what's inside and what's at the top
    return Picked(path, "plain", fmt, size, sidecar=ref.status, output=out, output_exists=out.exists(),
                  top=inside.top if inside else None, peek=inside)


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
    return {"plain": ENCRYPT, "single": ENCRYPT, "folder": ENCRYPT, "age": VERIFY}.get(p.kind)


def allowed(action: str, p: Picked | None) -> tuple[bool, str]:
    """Can this action run on what was picked? If not, a short reason for the greyed-out card."""
    if not p or p.kind == "unknown":
        return False, ""
    if action == ENCRYPT:
        return (True, "") if p.kind in ("plain", "single", "folder") else (False, "Already encrypted")
    if p.kind == "age":
        return True, ""
    if p.kind == "single":
        return False, "Encrypt it first"
    if p.kind == "folder":
        return False, "Folders get encrypted first"
    if action == RESTORE:  # an unencrypted archive: extract it, no key needed
        return True, ""
    return False, "Not needed here - Encrypt + check already checks the file it makes"


QUICK = "quick"  # a card id only: Quick check is the Check action with quick=True
AGE_CARDS = (VERIFY, QUICK, RESTORE)  # the choices for an .age; anything else in Backups has one job: Encrypt
CARD_TITLE = {VERIFY: "Check", QUICK: "Quick check", RESTORE: "Restore"}


def card_text(card: str) -> tuple[str, str]:
    """(one-line promise, what it does) for a card shown for an .age file. Short: the sentence beside the big
    button (summary) says the details, so the two never repeat each other."""
    return {VERIFY: ("Proves it restores.", "Checks every file, keeps nothing."),
            QUICK: ("Faster.", "Reads every file without unpacking it."),
            RESTORE: ("Puts your files back", "in a folder you choose."),
            }[card]


def card_chosen(state: StartState) -> str | None:
    """Which .age card is selected: Check and Quick check are the same action, told apart by state.quick."""
    if state.action == VERIFY:
        return QUICK if state.quick else VERIFY
    return state.action


def _where(s: StartState) -> str:
    """The new folder with the one it's in: "Downloads\\trip-photos" (short enough for one line)."""
    to = s.restore_to
    return f"{to.parent.name}{os.sep}{to.name}" if to and to.parent.name else str(to)


def summary(state: StartState) -> str:
    """One sentence beside the big button: what pressing it will do. Empty when there's nothing to run yet."""
    s, p = state, state.picked
    if s.mode == FILES and p and p.kind == "age":
        return "Opens this file in Backups."
    if s.mode == FILES and p and p.kind == "single":
        return "Opens this file in Backups, to lock it with your key."
    if s.mode == FILES and s.action == ZIP:
        return f"Makes {s.zip_to.name}, then checks every file." if s.zip_to else ""
    if s.mode == FILES:
        if s.action != RESTORE or not s.restore_to:
            return ""
        return f"Unzips into {_where(s)}, then checks every file."
    if not p or not s.action:
        return ""
    if s.action == VERIFY:
        return ("Reads every file inside without unpacking it. Nothing is kept." if s.quick
                else "Unlocks into a private temp folder, checks every file, deletes it all.")
    if s.action == RESTORE and (saved := saved_file(s)):
        return f"Checks every file inside, then saves {saved.name} in {s.restore_to.name or s.restore_to}."
    if s.action == RESTORE and s.restore_to:
        return f"Restores into {_where(s)} and checks every file. Nothing is overwritten."
    if s.action == ENCRYPT and p.output:
        return f"Makes {p.output.name}, then checks it restores."
    return ""


def plan(state: StartState) -> list[str]:
    """Encrypt in Backups, or Zip: what pressing the button will do, step by step (the "What will happen" list)."""
    p = state.picked
    if state.mode == FILES and state.action == ZIP and p and state.zip_to:
        what = (f"all {p.files:,} files" if p.files and p.files > 1 else "its one file" if p.files == 1
                else f"everything in {p.name}")
        return [f"Zips {what} into {state.zip_to.name}.",
                "Reads the zip back and checks every file against the original, byte for byte."]
    if state.mode == FILES or state.action != ENCRYPT or not p or not p.output:
        return []
    if p.kind == "folder":
        return [f"Packs {p.name} and encrypts it into {p.output.name} with your key.",
                "Unlocks the new copy in a private temp folder and checks every file comes back identical to "
                "your folder.",
                "Deletes the temp files. Your folder isn't changed."]
    return [f"Encrypts {p.name} into {p.output.name} with your key.",
            f"Unlocks the new copy in a private temp folder and checks it comes back identical to {p.name}."
            if p.kind == "single" else "Unlocks the new copy in a private temp folder and checks every file inside.",
            f"Deletes the temp files. {p.name} isn't changed unless you choose to delete it afterwards."]


def _unused(base: Path, taken) -> Path:
    """base, or "base (2)", "base (3)"... - the first one `taken` says is free."""
    candidate, n = base, 2
    while taken(candidate):
        candidate, n = base.with_name(f"{base.name} ({n})"), n + 1
    return candidate


def into_folder(p: Picked, parent: Path) -> Path | None:
    """An archive with everything inside one folder can go straight into `parent` (like Downloads): returns the
    one new folder that creates - named after the archive's folder, or "name (2)" if that's taken. None when the
    archive has loose items at the top (they'd scatter across `parent`) or its contents aren't known."""
    if not (p.top and p.top.folder):
        return None
    return _unused(parent / p.top.folder, lambda c: c.exists())


def suggested_folder(p: Picked) -> tuple[Path, bool]:
    """(folder, into_top). An archive with one top folder goes next to the file the way Explorer would put it;
    anything else gets a new folder named after the file without its extensions (backup.tar.gz.age -> backup).
    Never one that already has something in it."""
    if into := into_folder(p, p.path.parent):
        return into, True
    name = p.path.name
    if name.lower().endswith(".age"):
        name = name[:-4]
    for suffix in ARCHIVE_SUFFIXES:
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
            break
    return _unused(p.path.parent / (name or "extracted"), lambda c: api.check_empty_folder(str(c))), False


@dataclass(frozen=True)
class FileProblem:
    title: str
    body: str


def file_problem(p: Picked | None, action: str | None, mode: str = BACKUPS) -> FileProblem | None:
    if not p:
        return None
    if mode == FILES:
        if p.kind == "age":
            return FileProblem("This is an encrypted backup - it belongs in Backups.",
                               "It's locked with age, so opening it needs your key file. In Backups you can Check "
                               "it (prove it restores) or Restore it (put your files back). Your file comes with you.")
        if p.kind == "single":
            return FileProblem("This isn't a zip, so there's nothing to unzip.",
                               f"vinezip unzips {DESCRIBED} files. To lock this one with your key, encrypt it in "
                               "Backups - your file comes with you. Nothing was changed.")
        if p.kind == "unknown":
            return FileProblem("vinezip can't unzip this file.",
                               f"Choose a {DESCRIBED} to unzip, or a folder to zip. Nothing was read or changed.")
        return None
    if p.kind == "unknown":
        return FileProblem("vinezip can't use this file.",
                           "It can't be read, or it's named like an archive but isn't one (it may be damaged). "
                           "Nothing was changed.")
    if action == ENCRYPT and p.output_exists and p.output:
        return FileProblem("An encrypted copy already exists.",
                           f"{p.output.name} is already there, and vinezip never overwrites files. Delete or rename "
                           f"the old copy, or choose it instead and pick Check.")
    return None


@dataclass(frozen=True)
class StartState:
    picked: Picked | None = None
    action: str | None = None
    quick: bool = False                # Check only: read every file in place instead of a full test-restore
    restore_to: Path | None = None
    restore_problem: str | None = None  # e.g. the folder isn't empty
    into_top: bool = False             # restore_to is a new folder for the archive's one top folder (see api)
    zip_to: Path | None = None         # ZIP: the new .zip (next to the folder unless the person chose elsewhere)
    zip_problem: str | None = None     # e.g. that name is already taken
    key: Path | None = None
    key_found: bool = False
    mode: str = BACKUPS
    unpack: bool = True                # Restore of an .age: False = save the checked archive itself in restore_to

    @property
    def usable(self) -> bool:
        return bool(self.picked) and self.picked.kind != "unknown"


def pick(state: StartState, p: Picked | None, default_check: str) -> StartState:
    """A new file or folder, with its most likely job already chosen: Check for an .age (keeps nothing), Encrypt
    for a zip or folder in Backups (its only job there). The Check setting "ask" means a full check here, with
    the Quick check card one click away."""
    state = replace(state, picked=p, action=None, quick=default_check == "quick", restore_to=None,
                    restore_problem=None, into_top=False, zip_to=None, zip_problem=None, unpack=True)
    if state.mode == BACKUPS and p and p.kind == "age":
        state = replace(state, action=VERIFY)
    elif state.mode == BACKUPS and p and p.kind in ("plain", "single", "folder"):
        state = replace(state, action=ENCRYPT)
    elif state.mode == FILES and p and p.kind == "plain":  # one job in this mode for an archive: unzipping it
        state = choose_action(state, RESTORE)
    elif state.mode == FILES and p and p.kind == "folder":  # ...and for a folder: zipping it
        state = replace(state, action=ZIP, zip_to=zip_name_for(p.path))
    return state


def choose_zip_target(state: StartState, path: Path | None) -> StartState:
    """"Save somewhere else…": any name ending in .zip that isn't taken (vinezip never overwrites)."""
    if path is None:
        return state
    if path.suffix.lower() != ".zip":
        path = path.with_name(path.name + ".zip")
    taken = path.exists()
    return replace(state, zip_to=None if taken else path,
                   zip_problem=f"{path.name} already exists, and vinezip never overwrites files. Choose another "
                               "name." if taken else None)


def set_mode(state: StartState, mode: str, default_check: str) -> StartState:
    """Switch Backups <-> Zip & Unzip. The picked file stays, its choices start over."""
    if mode == state.mode:
        return state
    return pick(replace(state, mode=mode), state.picked, default_check)


def choose_action(state: StartState, action: str) -> StartState:
    ok, _ = allowed(action, state.picked)
    if not ok:
        return state
    if action == RESTORE and not state.restore_to:  # suggest a new folder next to the file; Change… to pick another
        folder, into = suggested_folder(state.picked)
        return replace(state, action=action, restore_to=folder, into_top=into, restore_problem=None)
    return replace(state, action=action)


def needs_key(state: StartState) -> bool:
    """Extracting an unencrypted archive is the one job that doesn't use the key."""
    if state.mode == FILES:
        return False
    return not (state.action == RESTORE and state.picked is not None and state.picked.kind == "plain")


def can_keep_archive(state: StartState) -> bool:
    """Restore of an .age in Backups: it can save the checked archive itself instead of unpacking it."""
    return state.mode == BACKUPS and state.action == RESTORE and bool(state.picked) and state.picked.kind == "age"


def set_unpack(state: StartState, unpack: bool) -> StartState:
    """Unpack the files (a new folder next to the backup) <-> save the archive itself (next to the backup)."""
    if not can_keep_archive(state) or unpack == state.unpack:
        return state
    if unpack:
        return choose_action(replace(state, unpack=True, restore_to=None, restore_problem=None), RESTORE)
    return replace(state, unpack=False, restore_to=state.picked.path.parent, into_top=False, restore_problem=None)


def saved_file(state: StartState) -> Path | None:
    """Where a restore without unpacking will save the archive (never a name that's taken)."""
    if state.unpack or not state.restore_to or not state.picked:
        return None
    return api.saved_name(state.picked.path, state.restore_to)


def archive_word(p: Picked | None) -> str:
    """".zip" / ".tar.gz" when the .age's name says what's inside, else "file" - for "Save the .zip instead"."""
    return f".{p.fmt}" if p and p.fmt else "file"


def choose_restore_folder(state: StartState, folder: Path | None) -> StartState:
    """A new or empty folder is used as it is. A folder with things in it (like Downloads) works only for an
    archive with one top folder: that adds one new folder there and touches nothing else."""
    if not state.unpack and folder:  # saving one new file: any folder, nothing in it is touched
        return replace(state, restore_to=folder, into_top=False, restore_problem=None)
    problem = api.check_empty_folder(str(folder)) if folder else None
    if problem and state.picked and (into := into_folder(state.picked, folder)):
        return replace(state, restore_to=into, into_top=True, restore_problem=None)
    return replace(state, restore_to=None if problem else folder, into_top=False,
                   restore_problem=f"{folder} isn't empty. Choose a new or empty folder." if problem else None)


def with_key(state: StartState, key: Path | None) -> StartState:
    return replace(state, key=key, key_found=bool(key and key.is_file()))


def action_label(state: StartState) -> str:
    if state.mode == FILES:
        return "Zip + check" if state.action == ZIP else "Unzip + check"
    if state.action == ENCRYPT:
        return "Encrypt folder + check" if state.picked and state.picked.kind == "folder" else "Encrypt + check"
    if state.action == VERIFY:
        return "Quick check" if state.quick else "Check backup"
    return "Restore backup" if state.picked and state.picked.kind == "age" else "Unzip + check"


def go_button(state: StartState) -> tuple[str, bool]:
    """The big button's label says exactly what's missing, so it's never a mystery why it's greyed out."""
    if state.mode == FILES:
        if not state.picked:
            return "Choose a file or folder", False
        if state.picked.kind == "age":
            return "Switch to Backups", True  # the button takes the file there (see go_switches_mode)
        if state.picked.kind == "single":
            return "Encrypt it in Backups", True  # not a zip: encrypting is what vinezip can do with it
        if file_problem(state.picked, state.action, FILES):
            return "Choose a zip or a folder", False
        if state.action == ZIP:
            return ("Zip + check", True) if state.zip_to else ("Choose where to save", False)
        if not state.restore_to:
            return "Choose a folder", False
        return action_label(state), True
    if not state.usable:
        return "Choose a backup", False
    if not state.action:
        return "Choose what to do", False
    if file_problem(state.picked, state.action):
        return "Already encrypted", False
    if state.action == RESTORE and not state.restore_to:
        return "Choose a folder", False
    if needs_key(state) and not state.key_found:
        return "Choose key file…", True  # the button does the missing step (see go_adds_key)
    return action_label(state), True


def go_switches_mode(state: StartState) -> bool:
    """Zip & Unzip with an .age (or a plain file that isn't a zip) picked: the big button opens it in Backups,
    where it can be checked (or encrypted). The file comes along."""
    return state.mode == FILES and bool(state.picked) and state.picked.kind in ("age", "single")


def go_adds_key(state: StartState) -> bool:
    """The big button opens the key picker instead of running: everything else is ready, only the key is missing."""
    return (state.mode == BACKUPS and state.usable and bool(state.action) and needs_key(state)
            and not state.key_found and not file_problem(state.picked, state.action)
            and not (state.action == RESTORE and not state.restore_to))


def missing(state: StartState) -> str | None:
    """The one thing still needed before the big button can run - the same thing the button names (go_button):
    "file", "action", "where" or "key". None when it's ready, or nothing is picked yet."""
    s, p = state, state.picked
    if not p:
        return None
    if s.mode == FILES:
        if p.kind in ("age", "single"):
            return None  # not missing anything: the button takes it to Backups
        if not s.usable or file_problem(p, s.action, FILES):
            return "file"
        if s.action == ZIP:
            return None if s.zip_to else "where"
        return None if s.restore_to else "where"
    if not s.usable or file_problem(p, s.action):
        return "file"
    if not s.action:
        return "action"
    if s.action == RESTORE and not s.restore_to:
        return "where"
    if needs_key(s) and not s.key_found:
        return "key"
    return None


def sections(state: StartState) -> list[tuple[str, str, bool]]:
    """The titled parts of the Start screen once something is picked, in screen order: [(part, title, needs you)].
    Backups: the file, then the key (every Backups job needs it), then what to do and where it goes.
    No numbers - a part you never touched isn't "done" - just the one thing still missing, marked."""
    s, p = state, state.picked
    if not p:
        return []
    if s.mode == FILES:
        out = ([("file", "What you picked")] if p.kind in ("age", "single") else
               [("file", "What to zip"), ("where", "Save the zip as")] if s.action == ZIP else
               [("file", "What to unzip"), ("where", "Where to")])
    elif not s.usable or file_problem(p, s.action):
        out = [("file", "Your backup" if p.kind in ("age", "unknown") else "What to encrypt")]
    elif p.kind == "age" or s.action == RESTORE:  # an .age, or a plain archive restored (no key needed)
        out = [("file", "Your backup")] + ([("key", "Your key")] if needs_key(s) else [])
        if p.kind == "age":
            out.append(("action", "What to do"))
        if s.action == RESTORE:
            out.append(("where", "Restore into" if s.unpack else "Save into"))
    else:
        out = [("file", "What to encrypt"), ("key", "Your key"), ("plan", "What happens")]
    need = missing(s)
    return [(part, title, part == need) for part, title in out]


def fmt_bytes(n: int | None) -> str:
    if n is None:
        return ""
    for unit, size in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= size:
            return f"{n / size:.1f} {unit}" if unit == "GB" else f"{round(n / size)} {unit}"
    return f"{n} bytes"
