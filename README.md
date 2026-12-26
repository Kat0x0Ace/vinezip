# vinezip

**A backup you've never restored is a hope, not a backup.** vinezip proves your encrypted backups actually
restore: one click, fully offline, a clear **PASS** or **FAIL**.

<img src="docs/screenshots/demo.gif" alt="vinezip demo: an encrypted backup is checked and passes, then a downloaded zip is unzipped, checked and passes its safety check" width="100%">

## Why I built it
I back up a server every month: zip it, encrypt it with [age](https://github.com/FiloSottile/age), upload it to
cloud storage. What I couldn't answer was: *would it actually restore?*

Checking by hand meant decrypting, extracting with tools that choke on emoji names, long paths and folders that
differ only by capital letters (one extractor reported zero errors while silently losing files), comparing
everything, then remembering to delete the decrypted copy and the key. vinezip runs that whole drill for me.

## What it does
**Backups** (uses your age key)
- **Encrypt + check** a file or folder, then prove the result restores.
- **Check** a backup: decrypt into a private temp folder, extract every file, check every checksum (and the
  backup's `.sha256` checksum file if it's there), then delete everything decrypted.
- **Restore** a backup into a folder, checked file by file.
- **History**: is the file you just downloaded the exact one you checked?

**Zip & Unzip** (everyday files, no key)
- **Unzip** `.zip` / `.tar.gz` / `.tar.xz` / `.tar.bz2` / `.tar`: see what's inside first, check every file, then
  a **safety check** for disguised programs, fake double extensions (`photo.jpg.exe`), data hidden in pictures and
  zip bombs, plus a Windows Defender scan.
- **Zip** a folder, then read it back and compare it byte for byte.

It handles what common extractors get wrong: emoji names, paths over 260 characters, names that differ only by
case (Windows and macOS silently overwrite one with the other), and unsafe `../` paths.

**Private by design:** no network calls, no account. The key is handed to `age` by path; vinezip never reads it.

<p>
  <img src="docs/screenshots/result-pass.png" alt="Backup checked: PASS, all files match byte for byte, checksum file matches" width="49%">
  <img src="docs/screenshots/unzip-pass.png" alt="Unzip: PASS, with the safety check open showing every check passed" width="49%">
</p>

> **Status:** Personal project. Builds aren't code-signed. Before relying on it for your own backups, note it
> doesn't yet help you create or back up your key.

## Install
**Download:** each [release](../../releases) has a zip for Windows (x64) and macOS (Apple Silicon), with Python
and age included. Builds aren't signed, so the first launch asks once: Windows *More info → Run anyway*; macOS
*System Settings → Privacy & Security → Open Anyway*. (Windows Smart App Control blocks unsigned apps outright;
if it's on, run from source.)

**From source** (Python 3.12+ and age):
```powershell
winget install FiloSottile.age        # Mac: brew install age
python -m pip install -e ".[app]"
python -m vinezip.app                 # desktop app
python -m vinezip verify backup.zip.age --key key.txt   # command line
```
Mac (venv) and full setup steps: [docs/USAGE.md](docs/USAGE.md).

## Your key (once)
age encrypts to a *public* key and decrypts with a *private* key file. Make one:
```
age-keygen -o key.txt
```
It prints `Public key: age1...`. That's safe to share; your backups are encrypted to it. **`key.txt` is the
only thing that can decrypt them.** Lose it and every backup is gone for good; anyone who gets it can read them.
So keep a copy somewhere safe and separate from the backups (a password manager, or an offline USB stick), and
never upload it alongside them.

Your key file can have any name: choose it once in vinezip and it remembers where it is (never what's in it).
After a check vinezip lists your key with its own Delete button, but nothing deletes it unless you press that
button - not "Delete" for the rest, not automatic clean-up. If you keep another copy and want it included,
set `vinezip settings delete_key=offer`.

## Command line
| Command | What it does |
|---|---|
| `vinezip encrypt <file or folder> --key key.txt` | Encrypt, then check it restores |
| `vinezip verify <backup.age> --key key.txt` | Prove a backup restores (`--quick` checks without extracting) |
| `vinezip extract <file> --to <folder>` | Restore (or extract) + check |
| `vinezip zip <folder>` | Zip, then read it back and compare |
| `vinezip check <backup.age>` | Is this the exact file you checked? |

Exit codes: `0` pass, `1` fail, `2` setup problem. All flags, settings and details:
[docs/USAGE.md](docs/USAGE.md).

## License
MIT, see [LICENSE](LICENSE). The download also bundles age (BSD 3-Clause), Qt / PySide6 (LGPL v3), Python (PSF)
and fonts (SIL OFL); see [THIRD-PARTY-NOTICES](packaging/THIRD-PARTY-NOTICES.txt).
