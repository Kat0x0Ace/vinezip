"""Release packaging helpers that can be checked without building: the macOS minimum read from Qt's wheels."""
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

_spec = importlib.util.spec_from_file_location(
    "macos_min", Path(__file__).resolve().parents[1] / "packaging" / "macos_min.py")
macos_min = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(macos_min)

QT_MAC = "Wheel-Version: 1.0\nGenerator: bdist_wheel\nRoot-Is-Purelib: false\nTag: cp310-abi3-macosx_14_0_universal2\n"
OLD_MAC = "Wheel-Version: 1.0\nTag: cp310-abi3-macosx_13_0_x86_64\nTag: cp310-abi3-macosx_11_0_arm64\n"
WINDOWS = "Wheel-Version: 1.0\nTag: cp310-abi3-win_amd64\n"


class MacosMinimum(unittest.TestCase):
    def test_reads_the_version_from_a_wheel_tag(self):
        self.assertEqual(macos_min.min_from_wheel_text(QT_MAC), (14, 0))
        self.assertEqual(macos_min.min_from_wheel_text(OLD_MAC), (13, 0))
        self.assertIsNone(macos_min.min_from_wheel_text(WINDOWS))

    def test_the_strictest_qt_package_wins(self):
        texts = {"PySide6-Essentials": QT_MAC, "shiboken6": OLD_MAC}
        with mock.patch.object(macos_min.metadata, "distribution",
                               side_effect=lambda n: mock.Mock(read_text=lambda _f: texts[n])):
            self.assertEqual(macos_min.macos_minimum(), "14.0")

    def test_a_non_mac_wheel_stops_the_build_instead_of_guessing(self):
        with mock.patch.object(macos_min.metadata, "distribution",
                               return_value=mock.Mock(read_text=lambda _f: WINDOWS)):
            with self.assertRaises(RuntimeError):
                macos_min.macos_minimum()


if __name__ == "__main__":
    unittest.main()
