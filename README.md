# vinezip

A restore drill for [age](https://github.com/FiloSottile/age)-encrypted zip backups. One command proves a
backup can actually be restored: it decrypts, test-extracts every file, verifies each checksum, compares
against a server-made SHA-256, cleans up all plaintext, and prints **PASS**, **PASS WITH WARNINGS** or **FAIL**
with clear next steps.

Fully offline. The key is only ever handed to `age` by path — vinezip never reads it.

## What it handles that common extractors don't
- Emoji / Unicode names (Windows `tar.exe` rejects them)
- Paths over 260 characters (Explorer can't extract them)
- Names differing only by letter case (`demo-app/` vs `Demo-App/`) — Windows and macOS merge these and files
  silently overwrite each other. vinezip renames the second one and tells you.
- Unsafe entries (`../`, absolute paths) are blocked and fail the drill.

## Setup
Requires Python 3.12+ and `age`.

**Windows (PowerShell)**
```powershell
winget install FiloSottile.age
cd <this repo>
python -m pip install -e .
```

**Mac (Terminal)**
```bash
brew install age python
cd <this repo>
python3 -m venv .venv
.venv/bin/pip install -e .
```

## Usage
**Windows**
```powershell
python -m vinezip "$HOME\Downloads\backup-<date>.zip.age" --key "$HOME\Downloads\key.txt"
```
**Mac**
```bash
.venv/bin/python -m vinezip ~/Downloads/backup-<date>.zip.age --key ~/Downloads/key.txt
```

If `backup-<date>.zip.sha256` (output of `sha256sum` on the server) sits next to the `.age`, it is checked
automatically. If the original `backup-<date>.zip` is there too, vinezip confirms it's identical and, after a
pass, offers to delete it together with the key file.

| Flag | Meaning |
|---|---|
| `--expect-sha256 HASH` | compare against this hash instead of a `.sha256` file |
| `--keep FOLDER` | restore into a new/empty folder and keep the files |
| `--delete-after` | after a pass, delete key + verified plaintext zip without asking |
| `--no-delete` | never offer to delete anything |
| `--debug` | show full technical detail for unexpected errors |

Exit codes: `0` pass, `1` fail, `2` couldn't start (setup problem).

## Tests
```
python -m unittest discover -s tests          # Mac: .venv/bin/python -m unittest discover -s tests
```
End-to-end tests use a throwaway age key and synthetic archives. CI runs them on Windows, macOS and Linux.
