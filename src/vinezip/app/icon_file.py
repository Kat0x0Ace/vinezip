"""The app icon as a Windows .ico, drawn from the logo code. Used by the release build (packaging/make_icons.py)
and by the right-click menu when vinezip runs from source (the packaged exe carries its own icon).

An .ico can hold plain PNG images, so no image library is needed - just Qt, which the app already uses."""
from __future__ import annotations

import struct
from pathlib import Path

ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def png_bytes(size: int) -> bytes:
    """Needs a running QApplication."""
    from PySide6.QtCore import QBuffer, QIODevice

    from . import logo as lg
    from . import theme as th
    pm = lg.icon_pixmap(size, lg.LogoColors.for_theme(th.resolve("dark")), "#13261b")
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not pm.save(buf, "PNG"):
        raise RuntimeError(f"couldn't render the {size}px icon")
    return bytes(buf.data())


def ico_bytes(sizes: tuple[int, ...] = ICO_SIZES) -> bytes:
    images = [(s, png_bytes(s)) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries, data = b"", b""
    for size, png in images:
        dim = 0 if size >= 256 else size  # 0 means 256 in the ICO format
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return header + entries + data


def write_ico(path: Path) -> None:
    path.write_bytes(ico_bytes())
