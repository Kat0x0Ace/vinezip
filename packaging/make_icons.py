"""Write the app icon files from the logo code: vinezip.ico (Windows) and vinezip.icns (Mac).

Both formats can hold plain PNG images, so no image library is needed - just Qt, which the app already uses.
Usage:  python packaging/make_icons.py <output folder>
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # drawing only; no window

ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
ICNS_TYPES = ((b"icp4", 16), (b"icp5", 32), (b"icp6", 64), (b"ic07", 128), (b"ic08", 256), (b"ic09", 512),
              (b"ic10", 1024))


def png_bytes(size: int) -> bytes:
    from PySide6.QtCore import QBuffer, QIODevice

    from vinezip.app import logo as lg
    from vinezip.app import theme as th
    pm = lg.icon_pixmap(size, lg.LogoColors.for_theme(th.resolve("dark")), "#13261b")
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not pm.save(buf, "PNG"):
        raise RuntimeError(f"couldn't render the {size}px icon")
    return bytes(buf.data())


def write_ico(path: Path) -> None:
    images = [(s, png_bytes(s)) for s in ICO_SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries, data = b"", b""
    for size, png in images:
        dim = 0 if size >= 256 else size  # 0 means 256 in the ICO format
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    path.write_bytes(header + entries + data)


def write_icns(path: Path) -> None:
    body = b"".join(kind + struct.pack(">I", 8 + len(png)) + png
                    for kind, png in ((k, png_bytes(s)) for k, s in ICNS_TYPES))
    path.write_bytes(b"icns" + struct.pack(">I", 8 + len(body)) + body)


def main() -> int:
    from PySide6.QtWidgets import QApplication
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "build/icons")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])  # noqa: F841 - pixmaps need an application
    write_ico(out / "vinezip.ico")
    write_icns(out / "vinezip.icns")
    print(f"icons written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
