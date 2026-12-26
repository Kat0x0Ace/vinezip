"""Start the desktop app:  python -m vinezip.app   (or the vinezip-app command after pip install -e .[app])."""
from __future__ import annotations

import sys
from pathlib import Path

FONT_DIR = Path(__file__).with_name("fonts")
FONTS = ("BricolageGrotesque.ttf", "AtkinsonHyperlegible-Regular.ttf", "AtkinsonHyperlegible-Bold.ttf",
         "JetBrainsMono.ttf")


def load_fonts() -> list[str]:
    """Bundled fonts (SIL Open Font License), so the app never downloads anything. Returns families loaded."""
    from PySide6.QtGui import QFontDatabase
    families: list[str] = []
    for name in FONTS:
        font_id = QFontDatabase.addApplicationFont(str(FONT_DIR / name))
        if font_id >= 0:
            families += QFontDatabase.applicationFontFamilies(font_id)
    return families  # a missing font falls back to the system font; never a reason not to start


def build_app(argv: list[str] | None = None):
    """Create the QApplication and main window (separate from main() so tests can drive it headless)."""
    from PySide6.QtWidgets import QApplication

    from .. import procs
    from ..settings import load as load_settings
    from . import theme as th
    from .window import MainWindow

    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("vinezip")
    procs.hide_windows = True  # no console window flashing up for each age run (Windows)
    app.setStyle("Fusion")  # consistent across Windows and macOS; the stylesheet does the rest
    load_fonts()
    from . import a11y
    if getattr(app, "_keyboard_focus", None) is None:  # once per app (tests call build_app many times)
        app._keyboard_focus = a11y.install(app)  # kept alive with the app
    settings = load_settings()

    def restyle() -> None:
        th.set_current(th.resolve(settings.theme))
        app.setStyleSheet(th.stylesheet(th.current()))

    restyle()
    window = MainWindow(settings)
    app.styleHints().colorSchemeChanged.connect(window.follow_system_theme)  # only acts on "Match system"
    return app, window


def main() -> int:
    try:
        import PySide6  # noqa: F401
    except ImportError:
        print("The desktop app needs PySide6. Install it with:  python -m pip install -e .[app]", file=sys.stderr)
        return 2
    app, window = build_app()
    from . import right_click
    right_click.apply(window.settings.right_click == "on")  # a problem shows in Settings > Right-click menu
    window.show()
    if path := opened_with(sys.argv):
        window.open_path(path)  # a file is already picked: no first-run screen
    elif window.settings.welcome == "show":
        window.show_welcome()
    return app.exec()


def opened_with(argv: list[str]) -> Path | None:
    """The folder or archive from Explorer's right-click menu (`vinezip <path>`), if there is one that exists."""
    args = [a for a in argv[1:] if not a.startswith("-")]
    if len(args) != 1:
        return None
    path = Path(args[0])
    return path if path.exists() else None


if __name__ == "__main__":
    sys.exit(main())
