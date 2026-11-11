"""Inspect archive entry names and plan a safe, collision-free path on disk for each one.

Why this exists: archives made on Linux can contain names Windows/macOS can't store as-is —
illegal characters, reserved names, and names that differ only by letter case
(`demo-app/` vs `Demo-App/`), which silently overwrite each other on a case-insensitive
filesystem. This module decides, before anything is written, where every entry will go.
"""
from __future__ import annotations

import re
import unicodedata
import zipfile
from dataclasses import dataclass, field

UTF8_FLAG = 0x800
ILLEGAL_CHARS = re.compile(r'[<>:"|?*\\\x00-\x1f]')
RESERVED_NAMES = (
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(10)}
    | {f"LPT{i}" for i in range(10)}
)
DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


@dataclass
class NamePlan:
    """targets[i] is the relative disk path (tuple of parts) for infos[i], or None if blocked."""

    targets: list[tuple[str, ...] | None] = field(default_factory=list)
    blocked: list[tuple[str, str]] = field(default_factory=list)  # (entry name, reason)
    renamed: list[tuple[str, str, str]] = field(default_factory=list)  # (entry name, new path, reasons)
    legacy_encoding: list[str] = field(default_factory=list)


def unsafe_reason(name: str) -> str | None:
    """Return why an entry name could escape the destination folder, or None if it's safe."""
    if name.startswith(("/", "\\")):
        return "absolute path"
    if DRIVE_PREFIX.match(name):
        return "drive-letter path"
    parts = re.split(r"[/\\]", name)
    if any(p == ".." for p in parts):
        return "parent-directory (..) component"
    return None


def sanitize_component(part: str) -> tuple[str, list[str]]:
    """Make one path component storable on Windows/macOS. Returns (new_part, reasons_changed)."""
    reasons = []
    new = part
    if ILLEGAL_CHARS.search(new):
        new = ILLEGAL_CHARS.sub("_", new)
        reasons.append("illegal character")
    if new.endswith((".", " ")):
        new = new.rstrip(". ") + "_"
        reasons.append("trailing dot/space")
    if new.split(".")[0].upper() in RESERVED_NAMES:
        new = "_" + new
        reasons.append("reserved name")
    if new == ".":
        new = "_"
        reasons.append("dot name")
    return new, reasons


def collision_key(part: str) -> str:
    """Two names with the same key land on the same file on a case-insensitive filesystem.

    casefold() is slightly stricter than Windows' own rules, so we may occasionally rename
    something that would have been fine — that's the safe direction to be wrong in.
    NFC normalization covers macOS, which treats composed/decomposed accents as equal.
    """
    return unicodedata.normalize("NFC", part).casefold()


def with_suffix(part: str, label: str, is_file: bool) -> str:
    """'app.py' -> 'app (label).py' for files; 'Demo-App' -> 'Demo-App (label)' for folders."""
    if is_file and "." in part.lstrip("."):
        stem, ext = part.rsplit(".", 1)
        return f"{stem} ({label}).{ext}"
    return f"{part} ({label})"


def plan_names(infos: list[zipfile.ZipInfo]) -> NamePlan:
    plan = NamePlan()
    disk_for_prefix: dict[tuple[str, ...], tuple[str, ...]] = {}  # original prefix -> disk prefix
    owner: dict[tuple[tuple[str, ...], str], tuple[str, ...]] = {}  # (disk parent, key) -> original prefix
    seen_full: dict[tuple[str, ...], int] = {}

    for info in infos:
        name = info.filename
        if not (info.flag_bits & UTF8_FLAG) and not name.isascii():
            plan.legacy_encoding.append(name)

        reason = unsafe_reason(name)
        raw_parts = tuple(p for p in name.split("/") if p)
        if reason is None and not raw_parts:
            reason = "empty name"
        if reason:
            plan.blocked.append((name, reason))
            plan.targets.append(None)
            continue

        is_dir = info.is_dir()
        dup_index = seen_full.get(raw_parts, 0)
        seen_full[raw_parts] = dup_index + 1
        is_dup_file = dup_index > 0 and not is_dir

        reasons: list[str] = []
        disk: tuple[str, ...] = ()
        for i, raw in enumerate(raw_parts):
            raw_prefix = raw_parts[: i + 1]
            is_last = i == len(raw_parts) - 1
            dup_here = is_last and is_dup_file
            if raw_prefix in disk_for_prefix and not dup_here:
                disk = disk_for_prefix[raw_prefix]
                continue

            base, why = sanitize_component(raw)
            reasons += why
            is_file = is_last and not is_dir
            label = "duplicate" if dup_here else "case-collision"
            candidate, n = base, 1
            while True:
                holder = owner.get((disk, collision_key(candidate)))
                if holder is None or (holder == raw_prefix and not dup_here):
                    break
                n += 1
                candidate = with_suffix(base, f"{label} {n}", is_file)
            if candidate != base:
                reasons.append(label)
            owner[(disk, collision_key(candidate))] = raw_prefix + ((f"#dup{dup_index}",) if dup_here else ())
            disk = disk + (candidate,)
            if not dup_here:
                disk_for_prefix[raw_prefix] = disk

        plan.targets.append(disk)
        if disk != raw_parts:
            why_text = ", ".join(dict.fromkeys(reasons)) or "inside a renamed folder"
            plan.renamed.append((name, "/".join(disk), why_text))
    return plan
