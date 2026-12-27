"""Every user-facing problem, written as: what happened, numbered steps to fix it, and whether
it's safe to upload. Keeping them in one place keeps wording consistent and cli.py readable."""
from __future__ import annotations

import sys
from dataclasses import dataclass

DONT_UPLOAD = "Don't upload this backup until vinezip says PASS."
NOTHING_CHANGED = "Nothing was changed or deleted."
KEEP_REPORT = "Copy details in the app, or add --debug on the command line."


@dataclass(frozen=True)
class Problem:
    title: str
    what: str
    steps: tuple[str, ...]
    note: str = f"{NOTHING_CHANGED} {DONT_UPLOAD}"


def render(p: Problem) -> str:
    lines = [f"  ! {p.title}", f"    What happened: {p.what}", "    What to do:"]
    lines += [f"      {i}. {s}" for i, s in enumerate(p.steps, 1)]
    if p.note:
        lines.append(f"    {p.note}")
    return "\n".join(lines)


def _on_windows() -> bool:
    return sys.platform == "win32"


def _python() -> str:
    return "python" if _on_windows() else "python3"


# ---- setup problems (before anything is decrypted) ----

def python_too_old(version: str) -> Problem:
    install = "winget install Python.Python.3.13" if _on_windows() else "brew install python"
    return Problem("Python is too old", f"vinezip needs Python 3.12 or newer; this is {version}.",
                   (f"Install a newer Python: {install}", "Open a new terminal and run the same command again."),
                   NOTHING_CHANGED)


def age_missing() -> Problem:
    install = "winget install FiloSottile.age" if _on_windows() else "brew install age"
    return Problem("age is not installed", "vinezip uses the `age` program to decrypt, and it isn't on this computer.",
                   (f"Install it: {install}", "Close and reopen the terminal so it's found.", "Run the same command again."),
                   NOTHING_CHANGED)


def backup_not_found(path: str, nearby: list[str]) -> Problem:
    steps = ["Check the file name and folder in your command."]
    if nearby:
        steps.append("Backups found in that folder: " + ", ".join(nearby[:5]))
    else:
        steps.append("If you haven't yet, download and encrypt this month's backup first.")
    steps.append("Run the command again with the right path.")
    return Problem("Backup file not found", f"there is no file at {path}", tuple(steps), NOTHING_CHANGED)


def not_an_age_file(path: str) -> Problem:
    return Problem("This isn't an age-encrypted file",
                   f"{path} doesn't start like an age file, so it's either the wrong file or damaged.",
                   ("Make sure you pointed vinezip at the .age file.",
                    "If it is the .age file, it may be damaged: encrypt the original again.",
                    "Run vinezip again."))


def unencrypted_backup(path: str) -> Problem:
    return Problem("This backup isn't encrypted yet",
                   f"{path} is a plain archive. vinezip checks the encrypted .age copy you'll upload.",
                   ("Encrypt it: vinezip encrypt <file> --key <your key file>",
                    "Run vinezip on the new .age file."),
                   NOTHING_CHANGED)


def key_not_found(path: str) -> Problem:
    return Problem("Key file not found", f"there is no key file at {path}",
                   ("Copy your key file there, or give its location with --key.",
                    "Run the same command again."), NOTHING_CHANGED)


def keep_folder_not_empty(path: str) -> Problem:
    return Problem("--keep folder isn't empty", f"{path} already has files in it, and vinezip never mixes restores.",
                   ("Choose a new folder name for --keep, or empty that folder.", "Run the command again."),
                   NOTHING_CHANGED)


def bad_expected_hash() -> Problem:
    return Problem("--expect-sha256 value isn't a SHA-256 hash", "a SHA-256 hash is exactly 64 characters of 0-9 and a-f.",
                   ("Copy the hash again (only the first word of sha256sum's output).", "Run the command again."),
                   NOTHING_CHANGED)


# ---- drill problems ----

def decrypt_failed(age_file: str, key_file: str) -> Problem:
    return Problem("The key can't unlock this backup",
                   f"age refused to decrypt {age_file} with {key_file} (its own message is shown above).",
                   ("Most likely the wrong key: choose the key file this backup was encrypted for.",
                    "If the key is right, the .age file may be damaged: encrypt the original again.",
                    "Run vinezip again."))


def not_an_archive(detail: str) -> Problem:
    return Problem("The decrypted backup isn't a readable archive",
                   f"it decrypted, but the contents failed to read ({detail}).",
                   ("Get the backup again from where it was made - this copy may be damaged.",
                    "Encrypt the new copy and check it again."))


def single_file_damaged(name: str, detail: str) -> Problem:
    """An .age holding one compressed file (not an archive): it decrypted, but the file inside is damaged."""
    return Problem("The file inside the backup is damaged",
                   f"it decrypted, but {name} is damaged ({detail}).",
                   ("Get the file again from where it was made - it was likely damaged before it was encrypted.",
                    "Encrypt the new copy and check it again."))


def single_restore_differs(path: str) -> Problem:
    return Problem("The restored file doesn't match the backup",
                   f"{path} was written, but reading it back gave different contents.",
                   ("Check the drive you restored to (it may be failing or full).",
                    "Delete that file and restore again, ideally to another drive."),
                   "The backup itself wasn't changed.")


def unreadable_archive(name: str, detail: str) -> Problem:
    """A plain .zip / .tar you're unzipping (not a backup): it failed before anything was written."""
    return Problem("This archive can't be read",
                   f"the file {name} is damaged or incomplete ({detail}).",
                   ("If you downloaded it, download it again - this copy may have been cut short.",
                    "If someone sent it to you, ask them for a fresh copy.",
                    "Unzip the new copy."),
                   NOTHING_CHANGED)


def zip_unreadable(name: str, detail: str) -> Problem:
    """Zip + verify: the zip vinezip just wrote failed to read back (the caller deletes it)."""
    return Problem("The new zip couldn't be read back",
                   f"the new zip {name} was written, but reading it back failed ({detail}).",
                   ("Check the drive has free space and isn't reporting errors.",
                    "Zip the folder again."),
                   "Your folder wasn't touched.")


def hash_mismatch(source: str) -> Problem:
    return Problem("Backup doesn't match its checksum file",
                   f"the decrypted backup's SHA-256 differs from {source}, so it changed after the checksum was "
                   "made (most often a broken download or copy).",
                   ("Get the backup again from where it was made, with a fresh .sha256 if that's made separately.",
                    "Encrypt the new copy and check it again."))


def sidecar_unreadable(path: str) -> Problem:
    return Problem("Checksum file couldn't be read",
                   f"{path} exists but doesn't contain a SHA-256 hash, so the download was NOT checked.",
                   ("Replace it with a fresh copy of the .sha256 (it holds a 64-character SHA-256 hash).",
                    "Check the backup again."),
                   "The rest of the check still ran; see the other results.")


def no_server_hash(expected: str | None = None, anchor: str | None = None) -> Problem:
    """`expected`: the sidecar name looked for; `anchor`: the file the user picked (a .zip/.tar.gz or an .age)."""
    sidecar = expected or "a <backup>.sha256 file"
    where = f"next to {anchor}" if anchor else "next to the backup"
    return Problem("No checksum file to compare against",
                   f"no {sidecar} was found {where}, so the download itself wasn't checked.",
                   (f"If your backups come with a .sha256, save it as {sidecar} {where}.",
                    "Don't use checksum files? Turn this warning off in Settings > Checksum file "
                    "(command line: vinezip settings checksum=optional)."),
                   "The backup itself restored fine - this only affects the download check.")


def not_enough_space(needed: int, free: int, where: str) -> Problem:
    return Problem("Not enough disk space",
                   f"this needs about {needed / 1e9:.1f} GB in {where} but only {free / 1e9:.1f} GB is free.",
                   ("Free up space on that drive (empty the Recycle Bin / Trash, delete old downloads).",
                    "Run the same command again."))


def unsafe_entries(count: int) -> Problem:
    return Problem(f"{count} unsafe entries in the backup",
                   "some names try to write outside the restore folder (e.g. ../ or C:\\). They were not extracted. "
                   "Your own backups should never contain these.",
                   ("Look at the blocked names listed with this result.",
                    "On the server, check how those files got into the backup folder.",
                    "Make a new backup, then run vinezip again."))


def extraction_problems(count: int) -> Problem:
    return Problem(f"{count} files didn't restore correctly",
                   "they failed to extract or didn't match their checksum (they're listed with this result).",
                   ("Run vinezip again in case it was a one-off disk problem.",
                    "If the same files fail again, get the backup again and re-encrypt it.",
                    f"If it still fails, keep the full report: {KEEP_REPORT}"))


def interrupted() -> Problem:
    return Problem("Stopped before finishing", "the drill was interrupted (Ctrl+C or the window closed).",
                   ("Run the same command again.",),
                   "Temporary plaintext was cleaned up. " + DONT_UPLOAD)


def cancelled(encrypting: bool = False) -> Problem:
    what = "you stopped it before it finished."
    if encrypting:
        what += " No .age file was written."
    return Problem("Cancelled", what, ("Start it again whenever you're ready.",),
                   "Temporary plaintext was cleaned up. " + DONT_UPLOAD)


def cleanup_failed(path: str, detail: str) -> Problem:
    return Problem("Couldn't delete the temporary plaintext", f"{path} still exists ({detail}).",
                   (f"Delete this folder by hand: {path}",
                    "If Windows says it's in use, close other programs (or reboot) and delete it."),
                   "It holds an unencrypted copy of your backup - delete it.")


def os_error(detail: str) -> Problem:
    return Problem("A file operation failed", detail,
                   ("Check the drive isn't full or disconnected and that you have permission for the folder.",
                    "Run the same command again.",
                    f"If it keeps happening, keep the full report: {KEEP_REPORT}"))


def app_unexpected(detail: str) -> Problem:
    return Problem("Something unexpected went wrong", f"vinezip hit something it doesn't know how to handle: {detail}",
                   ("Click Copy details and keep the text: it shows what went wrong.",
                    "Try again."),
                   f"Temporary plaintext was cleaned up. {DONT_UPLOAD}")


def unexpected(detail: str) -> Problem:
    return Problem("Unexpected error", f"vinezip hit something it doesn't know how to handle: {detail}",
                   ("Run the same command again with --debug added at the end.",
                    "Keep that output - it shows exactly where it went wrong."),
                   f"Temporary plaintext was cleaned up. {DONT_UPLOAD}")


def plaintext_differs_from_backup(name: str) -> Problem:
    return Problem("Plaintext file doesn't match the backup",
                   f"{name} next to the .age file is NOT the same as what's inside the backup, "
                   "so vinezip won't offer to delete it.",
                   ("If you re-downloaded it after encrypting, encrypt the new one and run vinezip again.",
                    "Otherwise keep both files and investigate before uploading."),
                   "The .age file itself restored fine.")


# ---- encrypting ----

def source_not_found(path: str) -> Problem:
    return Problem("Nothing to encrypt there", f"there is no file or folder at {path}",
                   ("Check the path in your command (drag the file into the terminal to paste its exact path).",
                    "Run the command again."), NOTHING_CHANGED)


def already_encrypted(path: str) -> Problem:
    return Problem("This backup is already encrypted", f"{path} is an .age file.",
                   ("To check it restores, use:  vinezip verify <file> --key <key.txt>",), NOTHING_CHANGED)


def nothing_to_extract(path: str) -> Problem:
    return Problem("Nothing to extract there", f"there is no file at {path}",
                   ("Check the path in your command (drag the file into the terminal to paste its exact path).",
                    "Run the command again."), NOTHING_CHANGED)


def no_unpack_needs_age(path: str) -> Problem:
    return Problem("--no-unpack is for encrypted backups",
                   f"{path} isn't encrypted, so it already is the archive - there's nothing to save.",
                   ("To unpack it, run the same command without --no-unpack.",), NOTHING_CHANGED)


def not_extractable(path: str) -> Problem:
    return Problem("vinezip can't extract this",
                   f"{path} isn't a .zip, .tar (.gz / .xz / .bz2) or .age file.",
                   ("Choose a .zip or .tar archive, or an .age backup.", "Run the command again."), NOTHING_CHANGED)


def zip_bomb(packed: str, unpacked: str) -> Problem:
    return Problem("Not unzipped: this is a zip bomb",
                   f"this {packed} archive says it unpacks to {unpacked}. Normal files shrink 2-10x in a zip; this "
                   "is a \"zip bomb\", built to fill your disk.",
                   ("Delete the archive.", "If someone sent it to you, don't open other files from them."),
                   "Nothing was written.")


def malware_found(files: int) -> Problem:
    which = "a file" if files == 1 else f"{files} files"
    return Problem("Windows Defender found malware in this archive",
                   f"Windows Defender recognised {which} in it as known malware.",
                   ("Don't open anything from this archive - not even the files that weren't flagged.",
                    "Delete the unzipped folder and the archive.",
                    "If someone sent it to you, tell them: their computer may be infected."),
                   "vinezip uploaded nothing. Defender scanned on this computer; if its cloud protection is on (a Windows "
                   "Security setting), Defender itself may send it information about suspicious files.")


def safety_flags(headline: str) -> Problem:
    return Problem(headline[:1].upper() + headline[1:],
                   "the Safety check found files that aren't what they seem or can run code.",
                   ("Read each one in the Safety check before opening anything from this archive.",
                    "If you didn't expect them, delete them."),
                   "These checks catch known tricks. They can't prove a file is harmless.")


def not_a_backup_source(path: str) -> Problem:
    return Problem("vinezip can't encrypt this file",
                   f"{path} is named like an archive, but it isn't one - it may be damaged or incomplete.",
                   ("Download or make the archive again, then encrypt the new copy.",
                    "If it really isn't an archive, rename it so its name doesn't end in .zip or .tar."),
                   NOTHING_CHANGED)


def empty_folder(path: str, verb: str = "back up") -> Problem:
    return Problem("That folder is empty", f"{path} has no files to {verb}.",
                   ("Check you picked the right folder.",), NOTHING_CHANGED)


def target_exists(path: str) -> Problem:
    return Problem("An encrypted copy already exists", f"{path} is already there, and vinezip never overwrites files.",
                   ("If it's an old copy you don't need, delete or rename it.",
                    "If it's the one you want, check it instead:  vinezip verify <that file> --key <key.txt>"),
                   NOTHING_CHANGED)


def key_unreadable(path: str) -> Problem:
    return Problem("Couldn't get your public key from the key file",
                   f"{path} doesn't look like an age key file vinezip can use.",
                   ("Make sure it's your age key file (the line with the key starts with AGE-SECRET-KEY-).",
                    "Passphrase-protected key files aren't supported for encrypting yet - use the plain key file.",
                    "Run the command again."), NOTHING_CHANGED)


def encrypt_failed(detail: str) -> Problem:
    return Problem("Encryption didn't finish", f"{detail}. No .age file was created.",
                   ("Check the drive has free space and isn't disconnected.",
                    "Run the same command again."),
                   "Your original files weren't touched.")


def zip_exists(path: str) -> Problem:
    return Problem("That zip already exists", f"{path} is already there, and vinezip never overwrites files.",
                   ("Choose another name, or delete or rename the old zip.",), NOTHING_CHANGED)


def zip_failed(detail: str) -> Problem:
    return Problem("Zipping didn't finish", f"{detail}. No zip was made.",
                   ("Check the drive has free space and isn't disconnected.", "Try again."),
                   "Your folder wasn't touched.")


def zip_cancelled() -> Problem:
    return Problem("Cancelled", "you stopped it before it finished. No zip was made.",
                   ("Start it again whenever you're ready.",), "Your folder wasn't touched.")


def files_not_in_zip(count: int) -> Problem:
    return Problem(f"{count} {'item is' if count == 1 else 'items are'} NOT in this zip",
                   "they're links, special files, or files vinezip wasn't allowed to read (they're listed with this result).",
                   ("If any of them matter, close programs that might be using them and zip again.",
                    "Links are never followed on purpose - they can point outside the folder."),
                   "Everything else was zipped and checked.")


def zip_differs(count: int) -> Problem:
    return Problem(f"{count} {'file' if count == 1 else 'files'} in the zip don't match your folder",
                   "the zip was made, but what comes back out of it isn't identical to your files (they're "
                   "listed with this result).",
                   ("Close programs that might be editing those files.", "Zip the folder again."),
                   "The zip that didn't match was deleted.")


def files_not_backed_up(count: int) -> Problem:
    return Problem(f"{count} items are NOT in this backup",
                   "they're links, special files, or files vinezip wasn't allowed to read (they're listed with this result).",
                   ("If any of them matter, close programs that might be using them and encrypt again.",
                    "Links are never followed on purpose - they can point outside the folder."),
                   "Everything else was backed up and checked.")


def restore_differs_from_original(count: int) -> Problem:
    return Problem(f"{count} restored files don't match the originals",
                   "the backup decrypted, but what came out isn't identical to the files in your folder (they're listed with this result).",
                   ("Close programs that might be editing those files.",
                    "Delete the new .age file and encrypt the folder again."),
                   DONT_UPLOAD)
