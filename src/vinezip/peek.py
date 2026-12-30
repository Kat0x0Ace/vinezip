"""Look inside an unencrypted .zip / .tar.gz before anything is written: only the archive's listing is read.

Everything here works from names and declared sizes, so it can run before unzipping and nothing touches the disk.
Checks that need the files' contents (what a file really is, antivirus) happen after extracting.
These checks catch known tricks; they can't prove a file is harmless, and the app says so.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .archive import ArchiveError, detect_format, listing_is_cheap, open_archive
from .names import TopLevel, plan_names, top_level

BOMB_RATIO = 100                 # real files shrink 2-10x in a zip; >100x and over BOMB_MIN_BYTES is a zip bomb
BOMB_MIN_BYTES = 1024 ** 3
TREE_LINES = 6

# Files that run code when opened. Judged by the name here; step 2 also checks the first bytes.
PROGRAM = {"exe", "com", "scr", "pif", "msi", "msp", "cpl", "jar", "app", "pkg", "command", "sh", "dmg",
           "msix", "msixbundle", "appx", "appxbundle", "appinstaller", "application", "gadget", "xll", "appimage",
           "deb", "rpm"}
SCRIPT = {"bat", "cmd", "ps1", "psm1", "vbs", "vbe", "js", "jse", "wsf", "wsh", "hta", "reg", "svg", "scpt",
          "py", "pyw", "pyz", "chm", "hlp", "msc", "jnlp", "diagcab"}
SHORTCUT = {"lnk", "url", "webloc", "scf", "library-ms", "search-ms", "searchconnector-ms", "settingcontent-ms"}
MACROS = {"docm", "xlsm", "pptm", "dotm", "xltm", "xlam", "ppam", "xlsb", "ppsm", "potm", "sldm", "xla", "ppa"}
DISK_IMAGE = {"iso", "img", "vhd", "vhdx"}
LIBRARY = {"dll", "ocx", "sys", "drv", "pyd", "so", "dylib", "node"}
# Ordinary in a program or a code project, often by the hundred: several are summed up as one finding.
GROUPS = [(LIBRARY, "program libraries"), ({"py", "pyw"}, "Python scripts")]
# Characters that change the direction text is shown in: "photo<U+202E>gpj.exe" is displayed as "photoexe.jpg".
# (The plain left-to-right / right-to-left marks are normal in Arabic and Hebrew names, so they aren't here.)
REVERSING = re.compile("[\u202a-\u202e\u2066-\u2069]")
# A program named like one of these first ("invoice.pdf.exe") is pretending to be a document or a picture.
LOOKS_HARMLESS = {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "rtf", "csv", "jpg", "jpeg", "png",
                  "gif", "bmp", "webp", "heic", "mp3", "mp4", "mov", "avi", "wav", "zip"}


@dataclass(frozen=True)
class Risky:
    name: str
    why: str  # plain words, shown as is
    count: int = 1     # more than 1: a group of ordinary files (GROUPS), and `name` says how many of what
    runs: bool = True  # it can run code (False: only its name is odd)


@dataclass
class Peek:
    files: int = 0
    folders: int = 0
    unpacked: int = 0               # bytes the files say they unpack to
    packed: int = 0                 # the archive's own size
    escapes: list[str] = field(default_factory=list)  # names that would land outside the folder
    links: list[str] = field(default_factory=list)    # links / devices: never created
    risky: list[Risky] = field(default_factory=list)
    tree: list[str] = field(default_factory=list)     # a short picture of what's at the top
    top: TopLevel | None = None

    @property
    def bomb(self) -> bool:
        return is_bomb(self.packed, self.unpacked)

    @property
    def findings(self) -> int:
        """How many things need a look (each one is a line on screen)."""
        return len(self.escapes) + len(self.links) + len(self.risky) + int(self.bomb)


def is_bomb(packed: int, unpacked: int) -> bool:
    """Sizes come from the archive's own listing. They can't undersell: zip and tar never hand out more bytes
    than an entry declares (vinezip checks every size), so a bomb has to declare its real size to work."""
    return unpacked > BOMB_MIN_BYTES and unpacked > BOMB_RATIO * max(packed, 1)


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def visible(name: str) -> str:
    """The name with its text-reversing characters written out, so a message can't be fooled by them too."""
    return REVERSING.sub(lambda m: f"[U+{ord(m[0]):04X}]", name)


def name_trick(leaf: str) -> str | None:
    """Why the name itself is odd, whatever the file is, or None."""
    return "using a hidden character that changes how its name is shown" if REVERSING.search(leaf) else None


def group_of(leaf: str) -> str | None:
    """The plural name of the group (GROUPS) this file belongs to, or None. libz.so.1 counts as .so."""
    ext = _ext(re.sub(r"(\.so)(\.\d+)+$", r"\1", leaf.rstrip(" .").lower()))
    return next((many for exts, many in GROUPS if ext in exts), None)


def risk_of(leaf: str) -> str | None:
    """Why a file name needs a look, or None. Only the name is used."""
    ext = _ext(leaf.rstrip(" ."))
    kind = ("program" if ext in PROGRAM else "script" if ext in SCRIPT else "shortcut" if ext in SHORTCUT
            else "disk image" if ext in DISK_IMAGE else None)
    if kind:
        inner = _ext(leaf.rstrip(" .")[: -(len(ext) + 1)].rstrip(" "))
        if inner in LOOKS_HARMLESS:
            return f"a {kind} with a fake .{inner} in its name"
        return {"program": "a program - it runs when opened",
                "script": "a script - it runs code when opened",
                "shortcut": "a shortcut - it can open anything, including a program",
                "disk image": "a disk image - it opens like a drive, and files on it may open without a warning"}[kind]
    if group_of(leaf) == "program libraries":
        return "a program library - programs load code from it"
    if ext in MACROS:
        return "an Office file with macros - they can run code"
    return None


def _tree(names: list[tuple[str, ...]], top: TopLevel | None) -> list[str]:
    """Top-level items with file counts, or the inside of the one top folder."""
    base: tuple[str, ...] = (top.folder,) if top and top.folder else ()
    counts: dict[str, int] = {}
    is_dir: dict[str, bool] = {}
    for parts in names:
        rest = parts[len(base):]
        if not rest:
            continue
        counts[rest[0]] = counts.get(rest[0], 0) + 1
        is_dir[rest[0]] = is_dir.get(rest[0], False) or len(rest) > 1
    items = sorted(counts, key=lambda n: (not is_dir[n], n.lower()))
    lines = [f"{n}/  ({counts[n]} file{'s' if counts[n] != 1 else ''})" if is_dir[n] else n
             for n in items[:TREE_LINES]]
    if len(items) > TREE_LINES:
        lines.append(f"…and {len(items) - TREE_LINES} more")
    if base:
        return [f"{base[0]}/"] + ["  " + line for line in lines]
    return lines


def peek(path: Path) -> Peek | None:
    """None when it can't be done cheaply (a large compressed tar) or the file isn't a readable archive."""
    try:
        fmt = detect_format(path)
        packed = path.stat().st_size
        if not listing_is_cheap(fmt, packed):
            return None
        archive = open_archive(path)
    except (OSError, ArchiveError):
        return None
    try:
        entries = archive.entries
        plan = plan_names(entries)
    finally:
        archive.close()
    out = Peek(packed=packed, top=top_level(entries, plan))
    out.escapes = [name for name, _reason in plan.blocked]
    out.links = [name for name, _kind in plan.skipped_links]
    file_parts: list[tuple[str, ...]] = []
    bundles: set[str] = set()
    groups: dict[str, list[Risky]] = {}
    for entry, target in zip(entries, plan.targets):
        if target is None:
            continue
        if entry.is_dir:
            out.folders += 1
            continue
        out.files += 1
        out.unpacked += entry.size
        file_parts.append(target)
        bundle = next((p for p in target[:-1] if _ext(p) == "app"), None)  # a Mac app is a folder named X.app
        if bundle:
            if bundle not in bundles:
                bundles.add(bundle)
                out.risky.append(Risky(bundle, "a Mac program - it runs when opened"))
        elif why := risk_of(target[-1]):
            risky = Risky("/".join(target), why)
            if (group := group_of(target[-1])) and " with a fake ." not in why and not name_trick(target[-1]):
                groups.setdefault(group, []).append(risky)
            else:
                out.risky.append(risky)
        elif why := name_trick(target[-1]):
            out.risky.append(Risky("/".join(target), why, runs=False))
    for many, items in groups.items():
        out.risky += items if len(items) == 1 else [Risky(f"{len(items):,} {many}", "code that can run", len(items))]
    out.tree = _tree(file_parts, out.top)
    return out
