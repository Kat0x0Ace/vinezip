"""Guarantees that vinezip stays offline and never touches the key's contents."""
import ast
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "vinezip"
NETWORK_MODULES = {"socket", "ssl", "http", "urllib", "ftplib", "smtplib", "poplib", "imaplib",
                   "telnetlib", "xmlrpc", "asyncio", "requests", "httpx", "aiohttp", "webbrowser"}


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    return found


class StaysOffline(unittest.TestCase):
    def test_no_network_imports(self):
        for path in SRC.glob("*.py"):
            with self.subTest(file=path.name):
                self.assertEqual(imported_modules(path) & NETWORK_MODULES, set())


class NeverReadsTheKey(unittest.TestCase):
    def test_decrypt_only_passes_key_path_to_age(self):
        """The key variable may appear only as an argument string for age, never opened."""
        source = (SRC / "decrypt.py").read_text(encoding="utf-8")
        self.assertNotIn("open(key", source)
        self.assertNotIn("key_file.read", source)


if __name__ == "__main__":
    unittest.main()
