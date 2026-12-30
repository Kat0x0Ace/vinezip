"""Explorer's right-click menu (Windows only): "Zip with vinezip" on folders, "Unzip with vinezip" on archives.

Security rules:
- Only the current user's registry (HKCU\\Software\\Classes): no admin rights, other accounts untouched.
- Only keys vinezip owns (named vinezip.zip / vinezip.unzip) are ever written or deleted.
- The command opens vinezip with the item picked; nothing runs until the user presses the button.
- Explorer passes the path as "%1" in quotes, and Windows file names can't contain quotes, so a name can't add
  arguments to the command.
The registry is the only record of whether it's on (no copy in settings.json that could disagree with it).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

CLASSES = r"Software\Classes"  # under HKEY_CURRENT_USER; tests point it at a scratch key
FOLDER_KEY = r"Directory\shell\vinezip.zip"
# Explorer matches only the last extension, so .gz / .xz / .bz2 cover .tar.gz / .tar.xz / .tar.bz2 - and also
# show on a lone .gz; vinezip then says it isn't an archive it can unzip.
ARCHIVE_EXTS = (".zip", ".tar", ".tgz", ".txz", ".tbz2", ".tbz", ".gz", ".xz", ".bz2")
ZIP_LABEL = "Zip with vinezip"
UNZIP_LABEL = "Unzip with vinezip"


def supported() -> bool:
    return sys.platform == "win32"


def _archive_key(ext: str) -> str:
    return rf"SystemFileAssociations\{ext}\shell\vinezip.unzip"


def _keys() -> list[tuple[str, str]]:
    return [(FOLDER_KEY, ZIP_LABEL)] + [(_archive_key(e), UNZIP_LABEL) for e in ARCHIVE_EXTS]


def launcher() -> tuple[str, list[str]]:
    """The program that opens the app, and its arguments before the path.
    Packaged app: the exe itself. From source: pythonw.exe (no console window) -P -m vinezip.app. -P stops Python
    from also loading code from the current folder (Explorer may set it to the folder that was right-clicked).
    An entry written by an older version is rewritten by sync() the next time the app opens (see outdated)."""
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return str(exe), []
    windowless = exe.with_name("pythonw.exe")
    return str(windowless if windowless.is_file() else exe), ["-P", "-m", "vinezip.app"]


def command() -> str:
    program, args = launcher()
    return " ".join([f'"{program}"', *args, '"%1"'])


def icon_value(ico: Path | None) -> str | None:
    """The packaged exe shows its own icon; from source, the .ico the app wrote (None = no icon)."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}",0'
    return f'"{ico}"' if ico else None


def _winreg():
    import winreg
    return winreg


def _read(key: str, name: str) -> str | None:
    reg = _winreg()
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, rf"{CLASSES}\{key}") as k:
            value, _ = reg.QueryValueEx(k, name)
            return value if isinstance(value, str) else None
    except OSError:
        return None


def registered_command() -> str | None:
    """The command the folder entry runs, or None when the menu is off."""
    return _read(rf"{FOLDER_KEY}\command", "")


def is_on() -> bool:
    return registered_command() is not None


def points_elsewhere() -> bool:
    """On, but registered by another copy of vinezip (moved, or the packaged app vs source)."""
    current = registered_command()
    return current is not None and current != command()


def outdated(cmd: str) -> bool:
    """A registered command nobody else needs: it starts this same program with older arguments, or a program that
    is gone (vinezip was moved or deleted). Another copy that still exists is not outdated."""
    program = cmd[1:].split('"', 1)[0] if cmd.startswith('"') else cmd.split(" ", 1)[0]
    if os.path.normcase(program) == os.path.normcase(launcher()[0]):
        return cmd != command()
    return not os.path.isfile(program)


def turn_on(ico: Path | None = None) -> None:
    """Add every entry (`ico`: the icon file when running from source). Raises OSError; anything half-written is
    removed again first."""
    reg = _winreg()
    cmd, icon = command(), icon_value(ico)
    try:
        for key, text in _keys():
            with reg.CreateKey(reg.HKEY_CURRENT_USER, rf"{CLASSES}\{key}") as k:
                reg.SetValueEx(k, "", 0, reg.REG_SZ, text)
                if icon:
                    reg.SetValueEx(k, "Icon", 0, reg.REG_SZ, icon)
            with reg.CreateKey(reg.HKEY_CURRENT_USER, rf"{CLASSES}\{key}\command") as k:
                reg.SetValueEx(k, "", 0, reg.REG_SZ, cmd)
    except OSError:
        turn_off()
        raise
    _tell_explorer()


def turn_off() -> None:
    """Remove vinezip's entries only. Raises OSError if one exists but can't be removed."""
    reg = _winreg()
    for key, _ in _keys():
        for sub in (rf"{CLASSES}\{key}\command", rf"{CLASSES}\{key}"):
            try:
                reg.DeleteKey(reg.HKEY_CURRENT_USER, sub)
            except FileNotFoundError:
                pass
    _tell_explorer()


def sync(want_on: bool, ico: Path | None = None, take_over: bool = False) -> None:
    """Make the menu match the setting. At app start, an outdated entry is repaired but one made by another copy
    of vinezip that still exists is left alone - Settings says so. `take_over`: the user pressed the switch in
    Settings, so this copy takes the menu either way. Also re-adds a missing icon. Raises OSError."""
    current = registered_command()
    if current is not None and current != command() and not take_over and not outdated(current):
        return
    if not want_on:
        if current is not None:
            turn_off()
    elif current != command() or _read(FOLDER_KEY, "Icon") != icon_value(ico):
        turn_on(ico)


def _tell_explorer() -> None:
    """Ask Explorer to re-read file associations, so the change shows without signing out."""
    if os.environ.get("VINEZIP_NO_SHELL_NOTIFY"):
        return
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED, SHCNF_IDLIST
    except (AttributeError, OSError):
        pass  # the menu still updates the next time Explorer starts
