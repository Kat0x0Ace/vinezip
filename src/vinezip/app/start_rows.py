"""The rows inside the Start screen's steps: the picked file, the folder or zip it goes to, the key, and the notes
around them. Plain builders: each takes the model's state and returns widgets (plus the button to connect).
start_screen decides which ones show and wires their buttons."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .. import virus_scan
from . import fingerprint
from . import start_model as sm
from .hint import FingerprintHint
from .start_parts import SwapLine
from .widgets import FileIcon, FlowRow, GlyphIcon, Row, Tag, button, label

FORMAT_LABELS = {"zip": "ZIP", "tar.gz": "TGZ", "tar.xz": "TXZ", "tar.bz2": "TBZ", "tar": "TAR"}  # the file icon


# ----- the picked file -----

def _ext_label(p: sm.Picked) -> str:
    """The file icon's label for a plain file: its extension (SQL, PDF), or "?" when it has none."""
    ext = p.path.suffix[1:].upper() if p.kind == "single" else ""
    return ext if 0 < len(ext) <= 4 and ext.isalnum() else "?"


def file_row(p: sm.Picked, problem: sm.FileProblem | None, hop: bool, files: bool,
             tags: list[Tag], note: str = "", note_tone: str | None = None) -> tuple[Row, QPushButton]:
    """The picked file or folder: name, where it is, size, tags (or what's wrong with it), and an optional one-line
    note under them (History's "it changed since you checked it"). Returns the row and its Change… / ← Back button
    (Change… opens the picker again; ← Back, for a file vinezip can't use, clears)."""
    ext = {"age": "AGE", "folder": "DIR"}.get(p.kind) or FORMAT_LABELS.get(p.fmt or "") or _ext_label(p)
    row = Row(FileIcon(ext, accent=p.kind == "age"), bad=bool(problem) and not hop)
    # The name gets the whole width (a stretch beside it made long names wrap early, with room to spare).
    row.meta.addWidget(label(("📁 " if p.kind == "folder" else "") + p.name, "FileName", path=True))
    details = [p.where]
    if p.kind == "folder":
        details.append("counting files…" if p.files is None else f"{p.files:,} files")
    if p.size is not None:
        details.append(sm.fmt_bytes(p.size))
    if not problem or hop:  # one line: where · size, then the tags (any of them wraps below when there's no room)
        row.meta.addWidget(FlowRow([label(" · ".join(details), "Mute")] + tags, spacing=8))
        if note:
            said = label(note, "MatchNote", wrap=True)
            if note_tone:
                said.setProperty("tone", note_tone)
            row.meta.addSpacing(4)
            row.meta.addWidget(said)
    else:
        if p.kind == "unknown":
            tags_line = FlowRow([Tag("unknown type")])
            row.meta.addWidget(tags_line)
        row.meta.addWidget(label(" · ".join(details), "Mute", wrap=True))
        row.meta.addSpacing(8)
        row.meta.addWidget(label(problem.title, "ProblemTitle", wrap=True))
        row.meta.addWidget(label(problem.body, None, wrap=True))
    change = files or not problem
    back = button("Change…" if change else "← Back")
    back.setAccessibleName("Choose a different file" if files else
                           "Choose a different backup" if change else "Back to choose another backup")
    row.add_button(back)
    return row, back


def file_tags(p: sm.Picked, files: bool, extracting: bool = False, fingerprint_off: bool = False) -> list[Tag]:
    """The small pills under the file name."""
    if files:
        if p.kind == "age":
            return [Tag(f"encrypted · {p.fmt}" if p.fmt else "encrypted", "lock")]
        if p.kind == "single":
            return [Tag("not a zip")]
        return [Tag("folder" if p.kind == "folder" else p.fmt or "archive")]
    if p.kind == "folder":
        return [Tag(f"folder · becomes {p.output.name if p.output else 'an .age file'}"),
                Tag("checksum taken while encrypting", "good")]
    tags = [Tag(f"encrypted · {p.fmt}" if p.fmt else "encrypted", "lock") if p.kind == "age"
            else Tag(f"not encrypted · {p.fmt or 'file'}")]
    if extracting and p.kind == "plain" and p.sidecar == "none":  # optional here: nothing worth saying
        return tags
    if p.sidecar == "none" and fingerprint_off:  # optional (the default): a missing one isn't worth a tag
        return tags
    tags.append({"found": Tag("checksum file found", "good"),
                 "unreadable": Tag("checksum file unreadable", "warn")}.get(p.sidecar)
                or Tag("no checksum file", "warn"))
    return tags


def belongs_card(problem: sm.FileProblem) -> QFrame:
    """An .age picked in Zip & Unzip: a calm explanation, not an error (the big button says "Switch to Backups")."""
    card = QFrame()
    card.setObjectName("InfoCard")
    v = QVBoxLayout(card)
    v.setContentsMargins(16, 12, 16, 14)
    v.setSpacing(4)
    v.addWidget(label(problem.title, "Strong", wrap=True))
    v.addWidget(label(problem.body, None, wrap=True))
    return card


def checksum_hint(p: sm.Picked) -> FingerprintHint:
    """No .sha256 next to the file, and Settings say to warn: how to add one (noticed as soon as it's saved)."""
    sidecar = fingerprint.sidecar_for(p.path)
    what = "zip" if p.fmt == "zip" and p.kind == "plain" else "backup"
    return FingerprintHint(
        f"No checksum file (.sha256) next to this {what}.",
        f"Without it, vinezip proves the {what} restores, but can't prove it's exactly the file that was made. "
        f"If yours came with a .sha256, save it next to this file as {sidecar.name}.",
        "vinezip notices it right away and checks it in this run.",
        dismiss_text="Continue without it")


# ----- where it goes -----

def restore_row(s: sm.StartState) -> tuple[Row, QPushButton]:
    """The folder a restore / unzip goes into, what happens there, and Choose folder…."""
    if saved := sm.saved_file(s):
        return saved_file_row(s, saved)
    row = Row(GlyphIcon("folder"), bad=bool(s.restore_problem))
    shown, note, tree = folder_text(s)
    row.meta.addWidget(label(shown, "FileName", path=True))
    row.meta.addWidget(label(note, "ProblemTitle" if s.restore_problem else "Mute", wrap=True,
                             path=bool(s.restore_problem)))
    if tree:
        row.meta.addWidget(label(tree, "Mono", wrap=True))
    b = button("Choose folder…")
    row.add_button(b)
    return row, b


def saved_file_row(s: sm.StartState, saved) -> tuple[Row, QPushButton]:
    """Restore without unpacking: the one file it will save, and where."""
    ext = FORMAT_LABELS.get(s.picked.fmt or "", "FILE") if s.picked else "FILE"
    row = Row(FileIcon(ext))
    row.meta.addWidget(label(saved.name, "FileName", path=True))
    folder = s.restore_to.name or str(s.restore_to)
    row.meta.addWidget(label(f"Saved in {folder} after every file inside is checked. One new file - nothing else "
                             f"there is touched. It won't be encrypted.", "Mute", wrap=True))
    b = button("Choose folder…")
    row.add_button(b)
    return row, b


def folder_text(s: sm.StartState) -> tuple[str, str, str]:
    """(folder shown, what will happen there, a small picture of the new folder or "")."""
    if s.restore_problem or not s.restore_to:
        return (str(s.restore_to) if s.restore_to else "No folder chosen",
                s.restore_problem or "A new or empty folder: vinezip never extracts on top of other files.", "")
    to, top = s.restore_to, s.picked.top if s.picked else None
    parent = to.parent.name or str(to.parent)
    if s.into_top and top and to.name == top.folder:
        return (str(to.parent), f"Creates one new folder here: {to.name}. Nothing else in {parent} is touched.",
                f"{parent}{os.sep}\n  └ {to.name}{os.sep}   ← new")
    if s.into_top and top:
        return (str(to), f'"{top.folder}" already exists in {parent}, so vinezip uses a new folder instead - '
                         "it never extracts on top of other files.", "")
    if top and top.items > 1:
        what = s.picked.fmt or "archive"
        return (str(to), f"This {what} has {top.items} loose items at the top, so they go into their own new "
                         f"folder instead of scattering across {parent}.", "")
    return str(to), "A new or empty folder: vinezip never extracts on top of other files.", ""


def after_unzip_note() -> QLabel:
    """What happens after unzipping, so the checks aren't a surprise. Defender only when it's there to run."""
    defender = ", and Windows Defender scans the files" if virus_scan.defender_path() else ""
    note = label(f"<b>After unzipping:</b> every file is re-read and compared with the archive, then the Safety "
                 f"check looks for known tricks - disguised programs, fake double extensions, data hidden in "
                 f"pictures{defender}.", "Mute", wrap=True)
    note.setTextFormat(Qt.TextFormat.RichText)  # fixed text only, never file names
    return note


def zip_target_row(s: sm.StartState) -> tuple[Row, QPushButton]:
    """The new .zip's name and place, and Save somewhere else…."""
    row = Row(FileIcon("ZIP"), bad=bool(s.zip_problem))
    row.meta.addWidget(label(str(s.zip_to) if s.zip_to else "No name chosen", "FileName", path=True))
    note = s.zip_problem or ("A new file next to the folder. " if s.picked and s.zip_to and
                             s.zip_to.parent == s.picked.path.resolve().parent else "A new file. ")
    if not s.zip_problem:
        note += "A standard .zip - opens on any computer, no vinezip needed."
    row.meta.addWidget(label(note, "ProblemTitle" if s.zip_problem else "Mute", wrap=True))
    b = button("Save somewhere else…")
    row.add_button(b)
    return row, b


def not_encrypted_box() -> tuple[QFrame, SwapLine]:
    """Zipping: the zip isn't encrypted, with the link that takes the folder to Backups instead."""
    box = QFrame()
    box.setObjectName("FixBox")
    v = QVBoxLayout(box)
    v.setContentsMargins(14, 10, 14, 10)
    v.setSpacing(4)
    text = label("<b>Not encrypted.</b> Anyone who gets this zip can open it.", None, wrap=True)
    text.setTextFormat(Qt.TextFormat.RichText)  # fixed text only, never file names
    v.addWidget(text)
    link = SwapLine("To lock it with your key instead:", "Encrypt it in Backups →")
    v.addWidget(link)
    return box, link


# ----- the key -----

def key_row(s: sm.StartState, key_shown, chosen_by_you: bool) -> tuple[Row, QPushButton]:
    """Found: green, with where it is and what it's used for. Missing: a step still to do (not an error) that
    says what the key file is. Only the path is shown - vinezip never opens the key."""
    if s.key_found and s.key:
        use = ("your public key is worked out from it, then it unlocks the test" if s.action == sm.ENCRYPT
               else "only handed to age, never read by vinezip")
        how = "chosen by you" if chosen_by_you else "found automatically"
        row = Row(GlyphIcon("key", tone="good"), good=True)
        name = QHBoxLayout()
        name.setSpacing(8)
        name.addWidget(label(s.key.name, "FileName"))
        ready = Tag("✓ ready", "good")
        ready.setAccessibleName("Key ready")
        name.addWidget(ready)
        name.addStretch(1)
        row.meta.addLayout(name)
        row.meta.addWidget(label(f"{s.key.parent.name or s.key.parent} · {how} · {use}", "Mute", wrap=True))
        b = button("Change…")
        b.setAccessibleName("Choose a different key file")
    else:
        row = Row(GlyphIcon("key"), dashed=True)
        row.meta.addWidget(label("Choose your key file", "Strong"))
        row.meta.addWidget(label("The age key file you made when you set up encryption. It contains a line "
                                 "starting AGE-SECRET-KEY-1… Any file name works.", None, wrap=True))
        row.meta.addWidget(label(f"Not found where vinezip looked: {key_shown.parent.name or key_shown.parent}"
                                 f"{os.sep}{key_shown.name}. Put it there and it's picked up automatically.",
                                 "Mute", wrap=True, path=True))
        b = button("Choose key file…")
    row.add_button(b)
    return row, b
