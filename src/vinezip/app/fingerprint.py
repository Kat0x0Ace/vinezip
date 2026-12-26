"""Which checksum file (.sha256) vinezip looks for next to a backup. No Qt here."""
from __future__ import annotations

from pathlib import Path


def sidecar_for(path: Path) -> Path:
    """Where vinezip looks for the checksum: backup.zip -> backup.zip.sha256, backup.zip.age -> backup.zip.sha256."""
    return path.with_suffix(".sha256") if path.suffix.lower() == ".age" else path.with_name(path.name + ".sha256")
