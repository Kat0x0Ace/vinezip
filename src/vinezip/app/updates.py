"""Where "Check for updates" points: the project's GitHub Releases page, opened in the browser.

The app itself never goes online (no update check, no token). The repository address isn't written into the
source: release builds stamp it into _build_info.py (not committed), and a development checkout reads it from the
local git remote. Only "owner/repo" is kept from either, so credentials embedded in a remote URL never leak.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .. import procs, tools

OWNER_REPO = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
_REMOTE = re.compile(r"github\.com[:/]+(?:[^/@\s]+@)?([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$")


def owner_repo_from_remote(url: str) -> str | None:
    """'owner/repo' from any GitHub remote form (https, ssh, with or without credentials), else None."""
    url = url.strip()
    if "@" in url.split("github.com")[0] and url.startswith("http"):
        url = "https://" + url.split("@", 1)[1]  # drop user:token@ before parsing
    m = _REMOTE.search(url)
    if not m:
        return None
    candidate = f"{m.group(1)}/{m.group(2)}"
    return candidate if OWNER_REPO.match(candidate) else None


def _from_build() -> str | None:
    try:
        from . import _build_info  # written by the release workflow
    except ImportError:
        return None
    value = getattr(_build_info, "REPOSITORY", "")
    return value if isinstance(value, str) and OWNER_REPO.match(value) else None


def _from_git() -> str | None:
    repo_root = Path(__file__).resolve().parents[3]
    if not (repo_root / ".git").exists():
        return None
    git = tools.on_path("git")  # never a git.exe from the current folder
    if git is None:
        return None
    try:
        out = subprocess.run([git, "-C", str(repo_root), "remote", "get-url", "origin"], capture_output=True,
                             text=True, timeout=5, check=False, **procs.extra())
    except (OSError, subprocess.SubprocessError):
        return None
    return owner_repo_from_remote(out.stdout) if out.returncode == 0 else None


def releases_url() -> str | None:
    repo = _from_build() or _from_git()
    return f"https://github.com/{repo}/releases" if repo else None
