"""The "add the server's fingerprint" hint: which .sha256 file vinezip looks for, and a command that makes it.
No Qt here.

The command is only shown and copied - vinezip never runs it, and never stores the server address
(`you@your-server` and `<backup folder>` stay placeholders the user fills in). Names are put in the command only
when they hold nothing a shell could act on, so pasting it can never run anything hidden in a file name."""
from __future__ import annotations

import re
from pathlib import Path

SAFE_NAME = re.compile(r"[A-Za-z0-9._+-]+")          # zip names: no spaces, quotes, $, `, ; ...
SAFE_PATH = re.compile(r"[A-Za-z0-9._+\-\\/: ()]+")  # local paths may hold spaces and brackets, never quotes/$


def sidecar_for(path: Path) -> Path:
    """Where vinezip looks for the fingerprint: backup.zip -> backup.zip.sha256, backup.zip.age -> backup.zip.sha256."""
    return path.with_suffix(".sha256") if path.suffix.lower() == ".age" else path.with_name(path.name + ".sha256")


def command(sidecar: Path) -> str:
    """One line for PowerShell / Terminal. Single quotes everywhere: neither shell expands anything inside them."""
    zip_name = sidecar.name[: -len(".sha256")]
    name = zip_name if SAFE_NAME.fullmatch(zip_name) else "<zip name>"
    out = str(sidecar) if SAFE_PATH.fullmatch(str(sidecar)) else sidecar.name
    if not SAFE_NAME.fullmatch(sidecar.name) and out == sidecar.name:
        out = "<zip name>.sha256"
    return f"ssh you@your-server 'cd <backup folder> && sha256sum {name}' > '{out}'"
