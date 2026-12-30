# Using vinezip

The full reference: install, every mode, command, flag and setting. For what vinezip is and why it exists, see the [README](../README.md).

## What it handles that common extractors don't
- Emoji / Unicode names (Windows `tar.exe` rejects them)
- Paths over 260 characters (Explorer can't extract them)
- Names differing only by letter case (`demo-app/` vs `Demo-App/`) — Windows and macOS merge these and files
  silently overwrite each other. vinezip renames the second one and tells you.
- Unsafe entries (`../`, absolute paths) are blocked and fail the check. Links are never created.

## Install the desktop app (download)
Each [release](../../../releases) has a zip for **Windows (x64)** and **macOS (Apple Silicon)**. Unzip it and run
`vinezip.exe` / `vinezip.app` — Python and age are included (age's version and fingerprint are in
`age/VERSION.txt`). Each zip has a `.sha256` file next to it so you can check the download.

The builds aren't code-signed yet, so the first launch asks once:
- **Windows SmartScreen** ("Windows protected your PC"): *More info → Run anyway*.
- **Windows Smart App Control** blocks unsigned apps with no override. If it's on, run vinezip from source
  (Setup below) until signed builds exist.
- **macOS** ("can't be opened" / "Apple could not verify"): *System Settings → Privacy & Security → Open Anyway*,
  or in Terminal: `xattr -dr com.apple.quarantine /path/to/vinezip.app`.

The download contains only the desktop app; for the command line, use Setup below.

## Setup (from source)
Requires Python 3.12+ and `age` (which includes `age-keygen`).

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
On Mac, use `.venv/bin/python -m vinezip` wherever this README says `python -m vinezip`.

## Desktop app
```
python -m pip install -e ".[app]"     # adds PySide6; the command line doesn't need it
python -m vinezip.app
```
The switch at the top picks the mode: **Backups** (encrypted backups, needs your key) or **Zip & Unzip** (everyday
files, no key). Settings → "Open vinezip in" chooses which one it starts in.

**Backups.** Drop or choose an `.age` backup, a file or a folder. The screen then shows it with your key right
below (marked "needs you" if it's missing - the big button picks it too). An `.age` offers **Check** (proves it
restores, keeps nothing), **Quick check** (reads every file without unpacking) or **Restore** (puts the files in a folder you choose - or, with "Save the .zip instead", saves the checked
archive itself as one new file). A zip, a folder or any other file gets **Encrypt + check**, with the plan
spelled out. An `.age` that holds one plain file instead of an archive (a database dump, a PDF) works too: Check
proves it decrypts in full (and that a `.gz` / `.xz` / `.bz2` file's own checksum is right), and Restore puts that
one file in your folder. A file named like an archive (`x.zip.age`) must really be one, or the check fails. The last step is your key; if it's missing, the big button picks it. The run shows each step live with a Cancel button
(closing the window mid-run also cancels and cleans up first). The result screen shows the verdict, what to do
next, and a clean-up offer that follows the `after_pass` setting. **History** shows every check and can tell you
whether a downloaded backup is exactly the file you checked. **Settings** is the same `settings.json` the command
line uses. "Check for updates" opens the project's Releases page in your browser; the app never goes online itself.

**Zip & Unzip.** Drop a file to unzip it, or a folder to zip it - vinezip tells them apart. An `.age` picked here
isn't unzipped: the big button becomes "Switch to Backups" and takes the file there.
- *Unzip* reads `.zip`, `.tar.gz` / `.tgz`, `.tar.xz`, `.tar.bz2` and plain `.tar` (recognised by their contents,
  not their name). "What's inside" lists the files before anything is written (skipped for very large `.tar.xz` /
  `.tar.bz2`, where listing alone takes seconds), and zip bombs are refused. After
  unzipping, every file is checked, then a **Safety check** looks at what came out: programs, scripts, shortcuts,
  disk images and macro documents, fake double extensions (`photo.jpg.exe`), names with a hidden character that
  reverses how they're shown, files that are really programs whatever they're called, and data hidden after the end of
  a picture. An archive inside the archive isn't opened; vinezip tells you it wasn't checked. On Windows, Defender scans the folder (report only - a finding is shown as
  THREAT FOUND). Files keep the "downloaded from the internet" mark, so Windows and macOS still warn before
  opening them. These checks catch known tricks; they can't prove a file is harmless.
- *Zip* makes a standard `.zip` next to the folder (never overwriting - it adds (2), (3)…), then reads every
  file back out of it and compares it with your folder. The zip is **not encrypted**; the "Encrypt it in Backups" link takes the folder there instead.
- Not supported: `.rar`, `.7z`, password-protected zips, and changing an existing archive.

**Right-click menu (Windows).** Right-click a folder → "Zip with vinezip", or a `.zip` / `.tar` file → "Unzip with
vinezip", and vinezip opens with it picked - nothing runs until you press the button. On Windows 11 it's under
"Show more options". It's **on by default**: vinezip adds it when it opens. Switch it off in Settings →
Right-click menu, and it's removed. It only changes your own Windows account's menu (no admin rights) and only
vinezip's own entries. If you delete vinezip, switch it off first, or the entries stay behind.

Keyboard: Tab moves between controls (the arrow keys switch tabs and settings choices), Ctrl+O (Cmd+O on Mac)
chooses a backup, Esc cancels a running check.
Fonts are bundled (Bricolage Grotesque, Atkinson Hyperlegible, JetBrains Mono; SIL Open Font License, see
`src/vinezip/app/fonts/`), so the app never downloads anything.

## Commands

| Command | What it does |
|---|---|
| `python -m vinezip encrypt <backup.zip / backup.tar.gz / any file / folder> --key key.txt` | Encrypt, then check it restores. A single file that isn't an archive (a database dump, a PDF) is encrypted as it is and must come back identical; a file named like an archive that isn't one is refused. Your public key is derived from the key file. A folder is packed and encrypted in one stream (no unencrypted archive on disk) and the restore is compared with your original files, byte for byte. |
| `python -m vinezip verify <backup.age> --key key.txt` | Prove an encrypted backup restores (full test-restore into a private temp folder). `vinezip <backup.age> --key …` does the same. (The app calls this **Check**; `vinezip check` is something else, below.) |
| `python -m vinezip verify <backup.age> --key key.txt --quick` | Check every file's contents without extracting them. tar.gz is fully streamed — nothing unencrypted touches the disk; zip needs the decrypted archive briefly in a private temp folder. |
| `python -m vinezip extract <file> --to <folder>` | Extract + check into a new or empty folder. An `.age` backup is decrypted first (needs `--key`, or your key file from settings); an unencrypted `.zip` / `.tar.gz` / `.tar.xz` / `.tar.bz2` / `.tar` is just extracted, no key needed, and gets the Safety check. Then every file is re-read from disk and checked. Long paths, emoji names and names that differ only by capital letters are handled. `restore` is the older name and does the same. |
| `python -m vinezip zip <folder>` | Zip a folder into a standard `.zip` next to it (not encrypted; `--output` to choose the file), then read every file back and compare it with the original. Never overwrites. |
| `python -m vinezip history` | Show the local backup log. |
| `python -m vinezip check <backup.age>` | Is this exact file one you already checked? Use it after downloading a backup from cloud storage. |
| `python -m vinezip settings` | Show settings; change one with e.g. `python -m vinezip settings log=30`, or `settings reset`. |

Encrypting never overwrites: an existing `.age` is refused, and a failed or cancelled run never leaves a
half-written file behind.

If a checksum file `backup-<date>.zip.sha256` (output of `sha256sum` wherever the backup was made) sits next to
the backup, it is checked automatically; a missing one is fine unless you set `fingerprint=warn`. If the original `backup-<date>.zip` is there too, vinezip confirms it's identical and, after a
pass, offers to delete it. The key file is listed too, but only deleted when you pick it on its own (its own
button, or a typed `y` in the terminal - Enter keeps it), unless you've set `delete_key=offer` (you keep another copy).
An original *folder* is never offered for deletion.

| Flag | Meaning |
|---|---|
| `--expect-sha256 HASH` | compare against this hash instead of a `.sha256` file |
| `--output FILE` | `encrypt`: where to write the `.age` file |
| `--no-unpack` | `extract` an `.age`: check every file inside without unpacking, then save the archive itself (e.g. `backup.zip`, not encrypted) into `--to` - any folder, never over an existing file (`backup (2).zip` instead) |
| `--delete-after` | after a pass, delete the checked plaintext (and the key, if `delete_key=offer`) without asking |
| `--no-delete` | never offer to delete anything |
| `--no-log` | don't record this run in the local backup log |
| `--full` | `verify`: full test-restore, overriding a `quick` / `ask` setting |
| `--debug` | show full technical detail for unexpected errors |

Exit codes: `0` pass, `1` fail, `2` couldn't start (setup problem).

`--key` is optional: without it, vinezip uses the key file you chose (`key_file` setting, any name), or else
`key.txt` in your key folder (Downloads unless changed in settings).

## Settings
`python -m vinezip settings` shows them; `python -m vinezip settings name=value` changes them. Stored as
`settings.json` next to the backup log, on this computer only. Command-line flags always win over settings.

| Setting | Values | Default |
|---|---|---|
| `log` | `forever`, `365`, `90`, `30` (days), `none` (don't keep a log - also deletes the existing one) | `forever` |
| `after_pass` | `ask`, `always` (delete the checked plaintext without asking), `never` | `ask` |
| `check` | `full`, `quick`, `ask` (asks in a terminal; runs full when nobody can answer; the app starts on full, with Quick check one click away) | `full` |
| `key_file` | your age key file, any name - only its location is saved (empty = `key.txt` in `key_dir`) | empty |
| `key_dir` | a folder: where to look for `key.txt` when no `key_file` is set | your Downloads folder |
| `delete_key` | `never` (the key is listed, but only deleted when you pick it on its own), `offer` (you keep another copy: the key goes with the rest, including `always` / `--delete-after`) | `never` |
| `theme` | `system`, `light`, `dark` (desktop app) | `system` |
| `fingerprint` (or `checksum`) | `optional` (a `.sha256` next to the backup is checked when it's there; no warning when it isn't), `warn` (a backup without its `.sha256` gets PASS WITH WARNINGS - for backups that always come with one) | `optional` |
| `start_mode` | `last` (the mode you used last), `backups`, `files` (Zip & Unzip) - the desktop app's mode when it opens | `last` |
| `welcome` | `show` (the first-run "What do you want to do?" screen, once), `done` - the app sets it; `welcome=show` brings the screen back | `show` |
| `right_click` | `on`, `off` - "Zip with vinezip" / "Unzip with vinezip" in Explorer's right-click menu (Windows; applied the next time the desktop app opens) | `on` |

Settings never contain secrets - only the key *folder* is stored. Invalid values are ignored with a warning, and
a damaged settings file never blocks a check: defaults are used and you're told what was ignored.

## The local backup log
Kept on this computer only (`%LOCALAPPDATA%\vinezip` on Windows, `~/Library/Application Support/vinezip` on
Mac, `~/.local/share/vinezip` on Linux). Each run records the time, action, backup **file name**, fingerprints,
verdict and file count. It never records paths, key files, or the names of files inside backups.

## Tests
```
python -m unittest discover -s tests          # Mac: .venv/bin/python -m unittest discover -s tests
```
End-to-end tests use a throwaway age key and synthetic archives. CI runs them on Windows, macOS and Linux.

## Making a release
Set the same version in `pyproject.toml` and `src/vinezip/__init__.py`, write its "What's new" in
`docs/release-notes/vX.Y.Z.md` (a tag without it stops the build), push, then push a matching tag
(`git tag v0.2.0 && git push origin v0.2.0`). The `release` workflow builds both zips with PyInstaller
(`packaging/vinezip.spec`), bundles age at a pinned version whose download fingerprint must match, runs a real
encrypt + check inside each built app (`--self-test`), and publishes the Release. Running the workflow by hand
from the Actions tab does the same without publishing (the zips are kept as workflow artifacts for 7 days).
