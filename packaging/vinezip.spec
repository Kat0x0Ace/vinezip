# PyInstaller recipe for the desktop app. Run from the repo root:
#   VINEZIP_AGE_DIR=<folder with age + age-keygen + LICENSE> VINEZIP_ICONS=<folder from make_icons.py> \
#   pyinstaller --noconfirm --distpath dist --workpath build/pyi packaging/vinezip.spec
# Produces dist/vinezip/ (Windows) or dist/vinezip.app (Mac): a folder, not a single exe - starts faster and
# antivirus tools flag one-file builds far more often.
import os
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
# resolve() now: PyInstaller would read relative paths as relative to this file's folder, not the working directory
AGE_DIR = Path(os.environ["VINEZIP_AGE_DIR"]).resolve()
ICONS = Path(os.environ["VINEZIP_ICONS"]).resolve()
LICENSES = Path(os.environ["VINEZIP_LICENSES"]).resolve()  # LGPL-3.0.txt, GPL-3.0.txt, Python-LICENSE.txt (release.yml)
SUFFIX = ".exe" if sys.platform == "win32" else ""

binaries = [(str(AGE_DIR / f"age{SUFFIX}"), "age"), (str(AGE_DIR / f"age-keygen{SUFFIX}"), "age")]
datas = [(str(ROOT / "src/vinezip/app/fonts"), "vinezip/app/fonts"),
         (str(AGE_DIR / "LICENSE"), "age"),
         (str(AGE_DIR / "VERSION.txt"), "age"),
         *[(str(LICENSES / name), "licenses") for name in ("LGPL-3.0.txt", "GPL-3.0.txt", "Python-LICENSE.txt")],
         (str(ROOT / "packaging/THIRD-PARTY-NOTICES.txt"), "."),
         (str(ROOT / "LICENSE"), ".")]

# Size: vinezip uses only QtCore/QtGui/QtWidgets, draws with the raster engine (no OpenGL), loads only PNG
# (built into QtGui), has no translations and never goes online. Everything dropped here is baggage it never
# touches. The release build's --self-test (a real encrypt + verify inside the packaged app) proves nothing
# needed went missing.
EXCLUDES = ["PySide6.QtNetwork", "ssl", "_ssl", "tkinter", "unittest", "pydoc", "doctest", "xmlrpc"]
DROP_DIRS = ("translations/", "plugins/imageformats/", "plugins/iconengines/", "plugins/tls/", "plugins/generic/",
             "plugins/networkinformation/", "plugins/styles/", "lib/QtSvg.framework/", "lib/QtNetwork.framework/")
DROP_NAMES = ("opengl32sw.dll", "qdirect2d.dll", "Qt6Svg.dll", "Qt6Network.dll")


def keep(entry) -> bool:
    dest = entry[0].replace("\\", "/")
    if not dest.startswith("PySide6/"):
        return True
    inner = dest.removeprefix("PySide6/").removeprefix("Qt/")  # Windows: PySide6/plugins, Mac: PySide6/Qt/plugins
    return not inner.startswith(DROP_DIRS) and Path(dest).name not in DROP_NAMES


a = Analysis([str(ROOT / "packaging/launch.py")], pathex=[str(ROOT / "src")], binaries=binaries, datas=datas,
             excludes=EXCLUDES, noarchive=False)
a.binaries = [e for e in a.binaries if keep(e)]
a.datas = [e for e in a.datas if keep(e)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="vinezip", console=False, upx=False,
          icon=str(ICONS / ("vinezip.ico" if sys.platform == "win32" else "vinezip.icns")))
coll = COLLECT(exe, a.binaries, a.datas, name="vinezip", upx=False)
if sys.platform == "darwin":
    sys.path.insert(0, SPECPATH)
    from macos_min import macos_minimum  # the macOS the bundled Qt needs, read from its wheels

    app = BUNDLE(coll, name="vinezip.app", icon=str(ICONS / "vinezip.icns"), bundle_identifier=None,
                 info_plist={"NSHighResolutionCapable": True, "LSMinimumSystemVersion": macos_minimum()})
