"""Step 6: Explorer's right-click menu. On by default (a setting), current user only, only vinezip's own keys."""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import TEST_REGISTRY_ROOT, dispose_window, make_zip
from vinezip import shell_menu

HAVE_QT = importlib.util.find_spec("PySide6") is not None
ON_WINDOWS = sys.platform == "win32"


def delete_tree(path: str) -> None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            subs = []
            while True:
                try:
                    subs.append(winreg.EnumKey(k, len(subs)))
                except OSError:
                    break
    except FileNotFoundError:
        return
    for sub in subs:
        delete_tree(rf"{path}\{sub}")
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)


def read_value(path: str, name: str) -> str | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except FileNotFoundError:
        return None


def read_default(path: str) -> str | None:
    return read_value(path, "")


class Command(unittest.TestCase):
    def test_path_is_quoted_and_opens_the_app(self):
        cmd = shell_menu.command()
        self.assertTrue(cmd.endswith(' "%1"'))
        self.assertTrue(cmd.startswith('"'))
        self.assertIn("-m vinezip.app", cmd)  # from source; the packaged app runs its own exe

    def test_opened_with_takes_one_existing_path(self):
        from vinezip.app.main import opened_with
        here = Path(__file__).resolve()
        self.assertEqual(opened_with(["vinezip", str(here)]), here)
        self.assertIsNone(opened_with(["vinezip"]))
        self.assertIsNone(opened_with(["vinezip", str(here.with_name("not-there.zip"))]))
        self.assertIsNone(opened_with(["vinezip", str(here), str(here)]))


@unittest.skipUnless(ON_WINDOWS, "Explorer's menu is Windows only")
class Registry(unittest.TestCase):
    def setUp(self):
        self.assertEqual(shell_menu.CLASSES, TEST_REGISTRY_ROOT)  # never the real menu
        delete_tree(TEST_REGISTRY_ROOT)

    def tearDown(self):
        delete_tree(TEST_REGISTRY_ROOT.rsplit("\\", 1)[0])

    def test_on_adds_every_entry_and_off_removes_them(self):
        self.assertFalse(shell_menu.is_on())
        shell_menu.turn_on()
        self.assertTrue(shell_menu.is_on())
        self.assertFalse(shell_menu.points_elsewhere())
        root = TEST_REGISTRY_ROOT
        self.assertEqual(read_default(rf"{root}\Directory\shell\vinezip.zip"), "Zip with vinezip")
        for ext in (".zip", ".tar", ".tgz", ".gz", ".xz", ".bz2"):
            key = rf"{root}\SystemFileAssociations\{ext}\shell\vinezip.unzip"
            self.assertEqual(read_default(key), "Unzip with vinezip", ext)
            self.assertEqual(read_default(key + r"\command"), shell_menu.command(), ext)
        shell_menu.turn_off()
        self.assertFalse(shell_menu.is_on())
        self.assertIsNone(read_default(rf"{root}\SystemFileAssociations\.zip\shell\vinezip.unzip"))
        shell_menu.turn_off()  # already off: no error

    def test_off_leaves_other_programs_entries_alone(self):
        import winreg
        other = rf"{TEST_REGISTRY_ROOT}\Directory\shell\another-app\command"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, other) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "another.exe")
        shell_menu.turn_on()
        shell_menu.turn_off()
        self.assertEqual(read_default(other), "another.exe")

    def register(self, cmd: str) -> None:
        """Every entry as another version or copy of vinezip would have written it."""
        with mock.patch.object(shell_menu, "command", return_value=cmd):
            shell_menu.turn_on()
        self.assertEqual(shell_menu.registered_command(), cmd)

    def commands(self) -> set:
        return {read_default(rf"{TEST_REGISTRY_ROOT}\{key}\command") for key, _ in shell_menu._keys()}

    def test_an_entry_from_another_copy_that_exists_is_left_alone_at_start(self):
        other = f'"{Path(__file__).resolve()}" "%1"'  # any program that isn't this one and is still there
        self.register(other)
        self.assertTrue(shell_menu.points_elsewhere())
        shell_menu.sync(False)
        shell_menu.sync(True)
        self.assertEqual(self.commands(), {other})

    def test_the_settings_switch_takes_the_menu_from_another_copy(self):
        self.register(f'"{Path(__file__).resolve()}" "%1"')
        shell_menu.sync(True, take_over=True)
        self.assertEqual(self.commands(), {shell_menu.command()})
        self.register(f'"{Path(__file__).resolve()}" "%1"')
        shell_menu.sync(False, take_over=True)
        self.assertEqual(self.commands(), {None})

    def test_an_entry_to_a_copy_that_was_moved_is_repaired_at_start(self):
        gone = r'"C:\No such place\vinezip.exe" "%1"'
        self.register(gone)
        shell_menu.sync(True)
        self.assertEqual(self.commands(), {shell_menu.command()})
        self.register(gone)
        shell_menu.sync(False)
        self.assertEqual(self.commands(), {None})

    def test_an_older_versions_command_for_this_program_is_updated_at_start(self):
        program, _ = shell_menu.launcher()
        self.register(f'"{program}" -m vinezip.app "%1"')  # before -P was added
        shell_menu.sync(True)
        self.assertEqual(self.commands(), {shell_menu.command()})

    def test_sync_adds_removes_and_fixes_the_icon(self):
        root = TEST_REGISTRY_ROOT
        shell_menu.sync(True)
        self.assertTrue(shell_menu.is_on())
        self.assertIsNone(read_value(rf"{root}\{shell_menu.FOLDER_KEY}", "Icon"))
        ico = Path(r"C:\somewhere\vinezip.ico")
        shell_menu.sync(True, ico)  # an entry made before there was an icon gets one
        self.assertEqual(read_value(rf"{root}\SystemFileAssociations\.tgz\shell\vinezip.unzip", "Icon"), f'"{ico}"')
        shell_menu.sync(False)
        self.assertFalse(shell_menu.is_on())


@unittest.skipUnless(HAVE_QT and ON_WINDOWS, "PySide6 on Windows")
class InTheApp(unittest.TestCase):
    def setUp(self):
        import os
        from unittest import mock
        from vinezip.app.main import build_app
        delete_tree(TEST_REGISTRY_ROOT)
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self._env = mock.patch.dict(os.environ, {"VINEZIP_HOME": str(self.tmp / "vzhome")})
        self._env.start()
        self.app, self.win = build_app(["test"])

    def tearDown(self):
        import shutil
        dispose_window(self.win)
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)
        delete_tree(TEST_REGISTRY_ROOT.rsplit("\\", 1)[0])

    def menu(self):
        from vinezip.app.widgets import Segmented
        return next(s for s in self.win.settings_screen.findChildren(Segmented)
                    if "off" in s.buttons and s.buttons["off"].accessibleName().startswith("Explorer right-click"))

    def test_on_by_default_switch_off_and_reset_turns_it_back_on(self):
        from vinezip import settings
        from vinezip.app import right_click
        self.assertEqual(settings.load().right_click, "on")
        right_click.apply(True)  # what the app does at start
        self.assertTrue(shell_menu.is_on())
        icon = read_value(rf"{TEST_REGISTRY_ROOT}\{shell_menu.FOLDER_KEY}", "Icon")
        self.assertEqual(icon, f'"{self.tmp / "vzhome" / "vinezip.ico"}"')
        self.assertEqual((self.tmp / "vzhome" / "vinezip.ico").read_bytes()[:4], b"\0\0\1\0")  # an .ico
        self.win.show_tab("settings")
        self.assertTrue(self.menu().buttons["on"].isChecked())
        self.menu().buttons["off"].click()
        self.assertFalse(shell_menu.is_on())
        self.assertEqual(settings.load().right_click, "off")
        self.assertTrue(self.menu().buttons["off"].isChecked())
        self.win.settings_screen._reset()
        self.assertTrue(shell_menu.is_on())
        self.assertTrue(self.menu().buttons["on"].isChecked())

    def test_switching_off_and_on_takes_the_menu_back_from_another_copy(self):
        with mock.patch.object(shell_menu, "command", return_value=f'"{Path(__file__).resolve()}" "%1"'):
            shell_menu.turn_on()
        self.win.show_tab("settings")
        self.menu().buttons["off"].click()
        self.assertFalse(shell_menu.is_on())
        self.menu().buttons["on"].click()
        self.assertEqual(shell_menu.registered_command(), shell_menu.command())

    def test_settings_say_when_the_entry_is_missing(self):
        from vinezip.app.settings_screen import MENU_MISSING
        from PySide6.QtWidgets import QLabel
        self.win.show_tab("settings")  # setting on, but nothing registered (app start skipped here)
        self.assertIn(MENU_MISSING, [w.text() for w in self.win.settings_screen.findChildren(QLabel)])

    def test_opening_with_a_folder_or_archive_picks_it_in_zip_and_unzip(self):
        folder = self.tmp / "trip photos"
        folder.mkdir()
        (folder / "notes.txt").write_text("hello")
        self.win.open_path(folder)
        self.assertEqual(self.win.start.state.mode, "files")
        self.assertEqual(self.win.start.state.picked.kind, "folder")
        archive = make_zip(self.tmp / "backup-2026-12-08.zip", [("a/notes.txt", b"hi")])
        self.win.open_path(archive)
        self.assertEqual(self.win.start.state.picked.path, archive)
        self.assertTrue(self.win.start.go.isEnabled())


if __name__ == "__main__":
    unittest.main()
