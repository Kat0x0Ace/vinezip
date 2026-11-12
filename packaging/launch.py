"""Entry point of the packaged desktop app (PyInstaller starts here).

`vinezip --self-test <report file>` proves a build works before it's released: it uses the bundled age to make a
throwaway key, encrypts a small synthetic zip (with a Unicode name), verifies it restores, opens the main window
offscreen with the bundled fonts, and writes what it found to the report file (a windowed app has no console).
It runs entirely in a temporary folder - it never touches real settings, the backup log, or any real key.
Exit code 0 = everything worked.
"""
import os
import subprocess
import sys
import tempfile
import traceback
import zipfile
from pathlib import Path


def self_test(report: Path) -> int:
    lines, ok = [], True

    def check(name, passed, detail=""):
        nonlocal ok
        ok = ok and bool(passed)
        lines.append(f"{'ok  ' if passed else 'FAIL'} {name}{': ' + str(detail) if detail else ''}")

    try:
        with tempfile.TemporaryDirectory(prefix="vinezip-selftest-") as tmp:
            work = Path(tmp)
            os.environ["VINEZIP_HOME"] = str(work / "home")  # settings + log stay inside the temp folder
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            from vinezip import api, procs, tools
            procs.hide_windows = True
            age, keygen, folder = tools.find("age"), tools.find("age-keygen"), tools.bundled_dir()
            check("bundled age is used", age and folder and Path(age).parent == folder, age)
            check("bundled age-keygen is used", keygen and folder and Path(keygen).parent == folder, keygen)
            version = subprocess.run([age, "--version"], capture_output=True, text=True, timeout=30,
                                     **procs.extra()).stdout.strip()
            check("age runs", version, version)

            key = work / "throwaway-key.txt"
            subprocess.run([keygen, "-o", str(key)], capture_output=True, timeout=30, check=True, **procs.extra())
            source = work / "self-test.zip"
            with zipfile.ZipFile(source, "w") as z:
                z.writestr("notes/ünïcödé ✓.txt", "hello " * 1000)
                z.writestr("data/a.bin", os.urandom(4096))
            enc = api.encrypt(source, key)
            check("encrypt + verify", enc.passed, enc.verdict)
            if enc.age_file:
                again = api.verify(enc.age_file, key)
                check("verify the .age file", again.passed, again.verdict)

            from vinezip.app.main import build_app
            app, window = build_app(["vinezip"])
            from PySide6.QtGui import QFontDatabase
            window.show()
            app.processEvents()
            families = set(QFontDatabase.families())
            check("bundled fonts", {"Bricolage Grotesque", "JetBrains Mono"} <= families)
            check("window opens", window.isVisible() and window.width() > 0, f"{window.width()}x{window.height()}")
            window.close()
    except Exception:  # noqa: BLE001 - the report must say what broke
        check("unexpected error", False, traceback.format_exc())
    lines.append("SELF-TEST " + ("PASSED" if ok else "FAILED"))
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        sys.exit(self_test(Path(sys.argv[2])))
    from vinezip.app.main import main
    sys.exit(main())
