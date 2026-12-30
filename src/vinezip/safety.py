"""The Safety check after unzipping an unencrypted archive: looks at the files that were written.

- names: programs, scripts, shortcuts, macro documents, fake double extensions (peek.risk_of)
  and names with a hidden character that reverses how they're shown
- contents: every file whose first bytes are a program but whose name doesn't say so (IMG_0412.jpg, data.dat)
- archives inside the archive aren't opened (that would invite zip bombs), so the report says they weren't checked
- pictures: data stuck after a .jpg / .png ends (the picture shows normally; something else could pull it out)
- the "downloaded from the internet" mark is passed on to every file, so Windows / macOS still warn (mark.py)
- Windows Defender scans the folder, report only (virus_scan.py); what it finds is a THREAT, not a warning

Wording rule: say what was checked and what was found. These checks catch known tricks; they can't prove a file
is harmless, and every screen says so. No Qt here: the command line and the app show the same report.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import sys

from . import mark, virus_scan
from .extract import os_path
from .names import NamePlan
from .peek import group_of, name_trick, risk_of, visible
from .progress import VIRUS, Progress

HEAD_BYTES = 4096            # enough to find a Windows program's "PE" signature
MAX_PICTURE = 256 * 1024 ** 2  # pictures bigger than this aren't read to the end (no real photo is)
MIN_EXTRA = 64               # a few bytes of padding after a picture is common and harmless

PICTURE = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "heic", "tif", "tiff"}
DOCUMENT = {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "rtf", "odt", "ods"}
TEXT = {"txt", "csv", "md", "log"}
MEDIA = {"mp3", "mp4", "mov", "avi", "wav", "m4a", "mkv", "webm", "flac", "ogg"}
ARCHIVE = {"zip", "7z", "rar", "tar", "tgz", "txz", "tbz2", "tbz", "gz", "xz", "bz2", "cab"}
CAN_UNZIP = ARCHIVE - {"7z", "rar", "cab"}  # what vinezip itself can open
WORDS = [(PICTURE, "picture", "Pictures"), (DOCUMENT, "document", "Documents"), (TEXT, "text file", "Text files"),
         (MEDIA, "video or sound file", "Videos and sound files"),
         (ARCHIVE, "archive", "Archives")]

PICTURE_TAIL = "of extra data after the picture ends"
OK, WARN, NA = "ok", "warn", "na"
THREAT, BAD, LOOK, NOTICE = "threat", "bad", "look", "notice"
# flag levels: known malware (Defender) / don't open / open only if expected / just so you know
NO_SCAN = {"darwin": "macOS doesn't offer one to other apps. Gatekeeper still checks any program when you open it."}


@dataclass(frozen=True)
class Flag:
    path: str    # inside the unzipped folder, with "/" ("" when it's about several files)
    title: str
    detail: str
    level: str
    count: int = 1  # how many files it's about


@dataclass(frozen=True)
class Line:
    tone: str    # OK / WARN / NA
    text: str
    sub: str = ""


@dataclass
class SafetyReport:
    flags: list[Flag] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    folder: str = ""
    source: str = ""  # the archive that was unzipped (offered for deletion along with the folder on a threat)

    @property
    def threats(self) -> int:
        return sum(1 for f in self.flags if f.level == THREAT)

    @property
    def count(self) -> int:
        """How many files the flags are about."""
        return sum(f.count for f in self.flags)

    @property
    def only_notices(self) -> bool:
        return bool(self.flags) and all(f.level == NOTICE for f in self.flags)

    def headline(self) -> str:
        """One line for the verdict: what needs a look, or "" when nothing does."""
        n = self.count
        if not n:
            return ""
        if self.threats:
            return "Windows Defender found malware in this archive"
        if self.only_notices and not all(f.title.endswith(PICTURE_TAIL) for f in self.flags):
            return f"{n:,} {'file' if n == 1 else 'files'} to know about before you open anything"
        if self.only_notices:
            return f"{n} {'picture has' if n == 1 else 'pictures have'} hidden data attached"
        return f"{n:,} {'file needs' if n == 1 else 'files need'} a look before you open anything"


def human_size(n: int) -> str:
    for unit, size in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= size:
            return f"{n / size:.1f} {unit}"
    return f"{n} byte{'' if n == 1 else 's'}"


def _ext(name: str) -> str:
    name = name.rstrip(" .")
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def program_in(head: bytes) -> str | None:
    """What kind of program these first bytes start, or None. Strict enough that ordinary text can't match."""
    if head[:2] == b"MZ" and len(head) >= 64:
        pe = int.from_bytes(head[0x3C:0x40], "little")
        if head[pe:pe + 4] == b"PE\0\0":
            return "a Windows program"
    if head[:4] == b"\x7fELF":
        return "a Linux program"
    if head[:4] in (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe"):
        return "a Mac program"
    if head[:4] == b"\xca\xfe\xba\xbe" and len(head) >= 8:  # shared by Mac programs and Java's .class files:
        return "a Mac program" if int.from_bytes(head[4:8], "big") < 45 else "a Java program"  # Java starts at 45
    return None


def program_file(path: str) -> str | None:
    """program_in for a file on disk. A Windows program says where its signature is, and that can be anywhere in
    the file (Windows still runs it), so it's looked up there when it isn't in the first bytes."""
    with open(path, "rb") as f:
        head = f.read(HEAD_BYTES)
        if kind := program_in(head):
            return kind
        if head[:2] == b"MZ" and len(head) >= 64:
            f.seek(int.from_bytes(head[0x3C:0x40], "little"))
            if f.read(4) == b"PE\0\0":
                return "a Windows program"
    return None


def _png_end(f, size: int) -> int | None:
    if f.read(8) != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    while pos + 12 <= size:
        f.seek(pos)
        head = f.read(8)
        length, kind = int.from_bytes(head[:4], "big"), head[4:8]
        pos += 12 + length  # length, type, data, CRC
        if kind == b"IEND":
            return pos if pos <= size else None
    return None


def _jpeg_end(data: bytes) -> int | None:
    """Where the picture's end-of-image marker finishes, following the segments (an embedded thumbnail has its
    own end marker inside a segment, so a plain search for FFD9 would stop too early)."""
    n, i = len(data), 2
    if data[:2] != b"\xff\xd8":
        return None
    while i + 1 < n:
        if data[i] != 0xFF:
            return None
        while i + 1 < n and data[i + 1] == 0xFF:  # fill bytes
            i += 1
        marker = data[i + 1]
        i += 2
        if marker == 0xD9:
            return i
        if 0xD0 <= marker <= 0xD7 or marker in (0x01, 0xD8):
            continue
        if i + 2 > n:
            return None
        i += int.from_bytes(data[i:i + 2], "big")
        if marker == 0xDA:  # image data follows: it ends at the first marker that isn't stuffing or a restart
            j = i
            while True:
                j = data.find(b"\xff", j)
                if j < 0 or j + 1 >= n:
                    return None
                nxt = data[j + 1]
                if nxt == 0 or 0xD0 <= nxt <= 0xD7 or nxt == 0xFF:
                    j += 1
                    continue
                i = j
                break
    return None


def extra_after_picture(path: str, ext: str, size: int) -> int:
    """Bytes after a .png / .jpg ends that aren't a known harmless trailer. 0 when there are none, or when the
    file isn't really that kind of picture (then no claim is made about it)."""
    if size > MAX_PICTURE:
        return 0
    with open(path, "rb") as f:
        if ext == "png":
            end = _png_end(f, size)
            f.seek(end or 0)
            tail = f.read() if end else b""
        else:
            data = f.read()
            end = _jpeg_end(data)
            tail = data[end:] if end else b""
    if not end or len(tail) < MIN_EXTRA or not tail.strip(b"\0"):
        return 0
    if tail[4:8] == b"ftyp" or tail.rstrip(b"\0").endswith(b"SEFT"):
        return 0  # a phone's "motion photo" video or Samsung's photo info: normal, not hidden
    return len(tail)


def _kind_words(ext: str) -> tuple[str, str]:
    for exts, one, many in WORDS:
        if ext in exts:
            return one, many
    return "file", "Files"


def _n(count: int, one: str, many: str) -> str:
    return f"{count:,} {one if count == 1 else many}"


def _some(flags: list[Flag]) -> str:
    """"a.dll, b.dll and 40 more"."""
    names = [visible(f.path.rsplit("/", 1)[-1]) for f in flags]
    return ", ".join(names[:3]) + (f" and {len(names) - 3:,} more" if len(names) > 3 else "")


def check(dest: str, source: Path, plan: NamePlan | None, unpacked: int, progress: Progress,
          unmarked: int = 0) -> SafetyReport:
    """Look at every file now in `dest` (a new folder holding only this unzip). Reading stops at Cancel.
    The "downloaded" mark is already on the files (mark.mark_tree, run even when the unzip failed); `unmarked` is
    how many couldn't get it. A file that can't be read is skipped, so one locked file never stops the check."""
    rep = SafetyReport(folder=dest, source=str(source))
    root = os_path(dest)
    the_mark = mark.read_mark(str(source)) if mark.supported() else None
    named = disguised = pictures = 0
    groups: dict[str, list[Flag]] = {}
    archives: list[str] = []
    unread: list[str] = []
    paths = []
    for here, dirs, files in os.walk(root):
        rel_here = os.path.relpath(here, root)
        rel_here = "" if rel_here == "." else rel_here.replace(os.sep, "/") + "/"
        for d in list(dirs):
            if _ext(d) == "app":  # a Mac program is a folder named X.app: one flag, its insides aren't listed
                rep.flags.append(Flag(rel_here + d, f"{visible(d)} is a Mac program", "It runs when opened. Only open it if "
                                      "you expected a program in this zip.", LOOK))
                named += 1
        paths += [(rel_here + name, os.path.join(here, name)) for name in files]
    total = len(paths)
    for done, (rel, full) in enumerate(paths, 1):
        progress.files(done, total)
        name = rel.rsplit("/", 1)[-1]
        leaf = visible(name)  # what messages show
        ext = _ext(name)
        trick = name_trick(name)
        if why := risk_of(name):
            named += 1
            if " with a fake ." in why:
                inner = why.rsplit(".", 1)[-1].split(" ")[0]
                detail = (f"Windows hides the last \".{ext}\" in some views, so it looks like a .{inner}. "
                          "Only open it if you were expecting a program.")
            else:
                detail = "Only open it if you expected one in this zip and trust who sent it."
            if trick:
                detail = "Its name has a hidden character that changes how it's shown, a common disguise. " + detail
            flag = Flag(rel, f"{leaf} is {why}", detail, LOOK)
            if (group := group_of(name)) and " with a fake ." not in why and not trick:
                groups.setdefault(group, []).append(flag)
            else:
                rep.flags.append(flag)
        else:
            try:
                kind = program_file(full)
            except OSError:  # locked or vanished: say so (Defender below still scans the folder)
                unread.append(leaf)
                continue
            known = ext in PICTURE | DOCUMENT | TEXT | MEDIA | ARCHIVE
            if kind and not known:
                if ext == "class" or any(_ext(part) == "app" for part in rel.split("/")[:-1]):
                    continue  # ordinary Java code, or the insides of a Mac program that's already listed
                named += 1
                rep.flags.append(Flag(rel, f"{leaf} is {kind}, though its name doesn't say so",
                                      "Only open it if you expected a program in this zip and trust who sent it.",
                                      LOOK))
            elif kind:
                disguised += 1
                one, many = _kind_words(ext)
                rep.flags.append(Flag(rel, f"{leaf} is not {'an' if one[0] in 'aeiou' else 'a'} {one} - it's {kind}",
                                      f"Its name says .{ext}, but its contents start like a program. {many} don't "
                                      "do that. Don't open it - delete it.", BAD))
            elif trick:
                rep.flags.append(Flag(rel, f"{leaf} is {trick}", "It isn't what it looks like in a folder window. "
                                      "Don't open it unless you know why it's named that way.", LOOK))
            elif ext in ARCHIVE:
                archives.append(leaf)
            elif ext in ("png", "jpg", "jpeg"):
                try:
                    extra = extra_after_picture(full, ext, os.path.getsize(full))
                except OSError:
                    extra = 0
                if extra:
                    pictures += 1
                    rep.flags.append(Flag(rel, f"{leaf} has {human_size(extra)} {PICTURE_TAIL}",
                                          "Opening it in a photo viewer still shows just the picture. The extra data "
                                          "only matters if another program pulls it out. If you didn't expect it, "
                                          "delete it.", NOTICE))

    for many, flags in groups.items():
        rep.flags += flags if len(flags) == 1 else [
            Flag("", f"{len(flags):,} {many}", f"{_some(flags)}. Normal in a program or a code project. If you didn't "
                 "expect one, don't run anything from this zip.", LOOK, len(flags))]
    if archives:
        one = len(archives) == 1
        advice = (f"Unzip {'it' if one else 'them'} with vinezip to check what's inside."
                  if all(_ext(a) in CAN_UNZIP for a in archives) else "Take care with what's inside.")
        rep.flags.append(Flag("", f"{archives[0]} is another archive - its contents weren't checked" if one
                              else f"{len(archives):,} archives inside this one - their contents weren't checked",
                              advice, NOTICE, len(archives)))
    if unread:
        rep.flags.append(Flag("", f"{unread[0]} couldn't be read, so it wasn't checked" if len(unread) == 1
                              else f"{len(unread):,} files couldn't be read, so they weren't checked",
                              "Another program may be using it, or your antivirus blocked it.", NOTICE, len(unread)))

    blocked = len(plan.blocked) if plan else 0
    links = len(plan.skipped_links) if plan else 0
    packed = source.stat().st_size
    rep.lines = [
        Line(OK, "Nothing tried to write outside the folder") if not blocked
        else Line(WARN, f"{_n(blocked, 'name', 'names')} tried to write outside the folder - not unzipped"),
        Line(OK, "No links or device files") if not links
        else Line(WARN, f"{_n(links, 'link', 'links')} or device files weren't created"),
        Line(OK, "Size is normal", f"{human_size(packed)} packed → {human_size(unpacked)} unpacked"),
        Line(OK, "No programs, scripts or shortcuts") if not named
        else Line(WARN, f"{_n(named, 'program, script or shortcut', 'programs, scripts or shortcuts')} found"),
        Line(OK, "No program is disguised as a picture or document",
             "checked the first bytes of each file, not just its name") if not disguised
        else Line(WARN, "1 file isn't what its name says" if disguised == 1
                  else f"{disguised:,} files aren't what their names say"),
        Line(OK, "No pictures with data hidden after their end", "checked .jpg and .png files") if not pictures
        else Line(WARN, "1 picture has data after its end" if pictures == 1
                  else f"{pictures:,} pictures have data after their end"),
    ]
    if mark.supported():
        who = "Windows and Office still warn before opening them" if os.name == "nt" else "Gatekeeper still checks them"
        if the_mark is None:
            rep.lines.append(Line(NA, "The zip had no \"downloaded from the internet\" mark to pass on",
                                  "files you made or copied yourself don't have one"))
        elif unmarked:
            rep.lines.append(Line(WARN, f"{_n(unmarked, 'file', 'files')} couldn't get the \"downloaded\" mark",
                                  f"open {'it' if unmarked == 1 else 'them'} with extra care"))
        else:
            rep.lines.append(Line(OK, "Files keep the \"downloaded from the internet\" mark", f"so {who}"))
    rep.lines.append(_scan_line(rep, virus_scan.scan(dest, _scan_step(progress))))
    order = {THREAT: 0, BAD: 1, LOOK: 2, NOTICE: 3}
    rep.flags.sort(key=lambda f: order[f.level])
    return rep


def _scan_step(progress: Progress) -> Progress:
    if virus_scan.defender_path():
        progress.step(VIRUS, "Windows Defender is scanning the files")
    return progress


def _scan_line(rep: SafetyReport, result: virus_scan.ScanResult) -> Line:
    """Add a THREAT flag per file Defender named (replacing any other flag on it) and say what the scan did."""
    if result.status == virus_scan.FOUND:
        named = set()
        for t in result.threats:
            for path in t.paths:
                named.add(path)
                rep.flags.append(Flag(path, f"{visible(path.rsplit('/', 1)[-1])}: Windows Defender found {t.name}",
                                      "This is known malware. Don't open anything from this archive.", THREAT))
            if not t.paths:
                rep.flags.append(Flag("", f"Windows Defender found {t.name}", "vinezip couldn't tell which file "
                                      "it's in. Don't open anything from this archive.", THREAT))
        rep.flags = [f for f in rep.flags if f.level == THREAT or f.path not in named]
        n = len(result.threats)
        return Line(BAD, f"Windows Defender: {n} {'threat' if n == 1 else 'threats'}",
                    ", ".join(dict.fromkeys(t.name for t in result.threats)))
    if result.status == virus_scan.CLEAN:
        return Line(OK, "Windows Defender scanned the files: no known threats",
                    "new malware may not be known yet - the flags above still stand" if rep.flags else "")
    if result.status == virus_scan.UNAVAILABLE:
        return Line(NA, "Windows Defender didn't scan the files", "it may be turned off, or replaced by another "
                    "antivirus")
    return Line(NA, "No virus scan", NO_SCAN.get(sys.platform, "this system has no virus scanner vinezip can use"))


def deletable(rep: SafetyReport) -> list[Flag]:
    """Flags worth offering to delete in one go: programs and disguised files (not notices, or groups of files that
    are normal in a program or a code project).
    None when Defender found malware: then the whole folder should go, not single files."""
    if rep.threats:
        return []
    return [f for f in rep.flags if f.level in (BAD, LOOK) and f.path]


def delete_flagged(rep: SafetyReport, flags: list[Flag]) -> list[tuple[Flag, str | None]]:
    """Delete these flagged files (a Mac .app is a folder). Only ever inside the unzipped folder: a path that
    resolves anywhere else is refused, never deleted. Returns (flag, why it failed or None)."""
    import shutil
    root = Path(os_path(rep.folder)).resolve()
    out: list[tuple[Flag, str | None]] = []
    for f in flags:
        target = Path(os_path(os.path.join(rep.folder, *f.path.split("/"))))
        try:
            real = target.resolve()
            if real == root or root not in real.parents:
                out.append((f, "it isn't inside the unzipped folder"))
                continue
            if real.is_dir() and not real.is_symlink():
                shutil.rmtree(real)
            else:
                real.unlink()
            out.append((f, None))
        except FileNotFoundError:
            out.append((f, None))  # already gone
        except OSError as e:
            out.append((f, e.strerror or str(e)))
    return out


def delete_folder_and_archive(rep: SafetyReport) -> list[tuple[str, str | None]]:
    """After Defender found malware: delete the whole unzipped folder and the archive it came from.
    The folder was new or empty before this unzip (api.extract insists), so nothing else is in it. Refuses a
    drive root, the home folder or anything above it, in case `folder` is ever wrong. Returns (path, error)."""
    import shutil
    out: list[tuple[str, str | None]] = []
    folder = Path(os.path.abspath(rep.folder))
    home = Path.home().resolve()
    try:
        real = folder.resolve()
        if folder.is_symlink() or real == Path(real.anchor) or real == home or real in home.parents:
            out.append((str(folder), "vinezip won't delete this folder - delete it by hand"))
        else:
            shutil.rmtree(os_path(str(real)))
            out.append((str(folder), None))
    except FileNotFoundError:
        out.append((str(folder), None))
    except OSError as e:
        out.append((str(folder), e.strerror or str(e)))
    if rep.source:
        try:
            Path(rep.source).unlink(missing_ok=True)
            out.append((rep.source, None))
        except OSError as e:
            out.append((rep.source, e.strerror or str(e)))
    return out
