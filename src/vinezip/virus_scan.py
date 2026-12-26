"""Ask Windows Defender to scan a folder, after unzipping someone else's archive (part of the Safety check).

How Defender behaves here (tested with the harmless EICAR test file, Windows 11, Dec 2026): real-time protection
does NOT remove a bad file the moment Python writes it - it lands, re-reads fine, and stays. So vinezip runs an
on-demand scan of the new folder:

    MpCmdRun.exe -Scan -ScanType 3 -File <folder> -DisableRemediation

"Report only": Defender lists what it found (exit code 2) and doesn't act, so vinezip can name each file and offer
to delete it. A normal scan removes the file quietly and returns 0 with no list - vinezip couldn't say what happened.

MpCmdRun prints paths in the Windows "ANSI" code page, with "?" for characters it can't show, so each reported path
is matched back to the real files with "?" standing for any one character. vinezip sends nothing: Defender scans on
this computer. (Defender's own cloud protection, a Windows Security setting, may send it data about suspicious
files - the result text says so rather than promising nothing leaves the PC.) Other systems have no scanner a
program can call; `scan()` says so instead of pretending.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field

from .progress import Progress

CLEAN, FOUND, UNAVAILABLE, UNSUPPORTED = "clean", "found", "unavailable", "unsupported"
EXIT_CLEAN, EXIT_FOUND = 0, 2
MAX_OUTPUT = 4 * 1024 * 1024  # never read more of MpCmdRun's report than this
DASHES = re.compile(r"^-{5,}")
KEY_VALUE = re.compile(r"^(\s*)[^:]+?\s:\s(.+)$")


@dataclass(frozen=True)
class Threat:
    name: str        # Defender's own name for it, e.g. "Virus:DOS/EICAR_Test_File"
    paths: tuple     # files inside the folder, relative, with "/" (empty if vinezip couldn't match the report)


@dataclass
class ScanResult:
    status: str                                   # CLEAN / FOUND / UNAVAILABLE / UNSUPPORTED
    threats: list[Threat] = field(default_factory=list)
    detail: str = ""                              # why it couldn't scan, for the full report


def defender_path() -> str | None:
    """MpCmdRun.exe from its fixed install folder - never looked up on PATH, so a planted copy can't stand in."""
    if sys.platform != "win32":
        return None
    root = os.environ.get("ProgramFiles") or r"C:\Program Files"
    path = os.path.join(root, "Windows Defender", "MpCmdRun.exe")
    return path if os.path.isfile(path) else None


def scan(folder: str, progress: Progress) -> ScanResult:
    """Scan `folder` (just unzipped, holding nothing else). Cancel stops the scan at once."""
    exe = defender_path()
    if exe is None:
        return ScanResult(UNSUPPORTED if sys.platform != "win32" else UNAVAILABLE, detail="MpCmdRun.exe not found")
    folder = os.path.abspath(folder)
    with tempfile.TemporaryFile() as out:
        try:
            proc = subprocess.Popen([exe, "-Scan", "-ScanType", "3", "-File", folder, "-DisableRemediation"],
                                    stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            return ScanResult(UNAVAILABLE, detail=f"couldn't start Defender: {e.strerror or e}")
        with progress.track(proc):
            while True:
                try:
                    code = proc.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    progress.check()
        out.seek(0)
        text = out.read(MAX_OUTPUT).decode("mbcs" if sys.platform == "win32" else "utf-8", "replace")
    if code == EXIT_CLEAN:
        return ScanResult(CLEAN)
    if code == EXIT_FOUND:
        return ScanResult(FOUND, threats=match_files(parse_threats(text, folder), folder))
    return ScanResult(UNAVAILABLE, detail=f"Defender stopped with code {code & 0xFFFFFFFF:#x}")


def parse_threats(text: str, folder: str) -> list[tuple[str, list[str]]]:
    """(threat name, [reported paths]) from MpCmdRun's report. The labels ("Threat", "file") may be translated,
    so it goes by shape: a block starts after a line of dashes; its first unindented "label : value" is the threat
    name; any "label : value" whose value is a path inside `folder` is one of its files."""
    found: list[tuple[str, list[str]]] = []
    inside = os.path.normcase(folder.rstrip("\\/")) + os.sep
    expect_name = False
    for line in text.splitlines():
        if DASHES.match(line.strip()):
            expect_name = bool(line.strip("- ").strip())  # "--- Threat information ---", not a plain rule
            continue
        kv = KEY_VALUE.match(line)
        if not kv:
            continue
        indent, value = kv.group(1), kv.group(2).strip()
        if expect_name and not indent:
            found.append((value, []))
            expect_name = False
        elif found and os.path.normcase(value).startswith(inside):
            found[-1][1].append(value)
    return found


def match_files(reported: list[tuple[str, list[str]]], folder: str) -> list[Threat]:
    """Turn reported paths into real files under `folder`. A "?" in a reported path is a character Defender
    couldn't print; if that matches several files, every one of them is named (better one too many)."""
    real = _files_under(folder)
    out = []
    for name, paths in reported:
        hits: list[str] = []
        for p in paths:
            rel = os.path.relpath(p, folder).replace(os.sep, "/")
            if rel.lower() in real:
                hits.append(real[rel.lower()])
            elif "?" in rel:
                pattern = re.compile("^" + ".".join(re.escape(part) for part in rel.split("?")) + "$", re.IGNORECASE)
                hits += [orig for low, orig in real.items() if pattern.match(orig)]
        out.append(Threat(name, tuple(dict.fromkeys(hits))))
    return out


def _files_under(folder: str) -> dict[str, str]:
    """lower-case relative path -> relative path, for every file under `folder` (Windows names ignore case)."""
    from .extract import os_path
    root = os_path(folder)
    out = {}
    for here, _dirs, files in os.walk(root):
        rel_here = os.path.relpath(here, root)
        for name in files:
            rel = name if rel_here == "." else os.path.join(rel_here, name)
            rel = rel.replace(os.sep, "/")
            out[rel.lower()] = rel
    return out
