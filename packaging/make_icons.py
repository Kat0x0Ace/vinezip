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

from vinezip.app.icon_file import png_bytes, write_ico  # noqa: E402 - shared with the right-click menu

ICNS_TYPES = ((b"icp4", 16), (b"icp5", 32), (b"icp6", 64), (b"ic07", 128), (b"ic08", 256), (b"ic09", 512),
              (b"ic10", 1024))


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
