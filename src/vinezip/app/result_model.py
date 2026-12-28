"""The Result screen as plain data: the verdict and why it passed, the file it made, and the cards to show
(warnings, problems, what to do next). Built only from the engine's RunResult, so the window and the command line always agree.
No Qt here."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from .. import messages as m
from ..api import RunResult
from ..report import FAIL, MAX_LISTED, PASS, THREAT, failures, render, warnings
from ..safety import SafetyReport
from . import fingerprint
from .start_model import fmt_bytes

PASS_KIND, WARN_KIND, FAIL_KIND, CANCEL_KIND = "pass", "warn", "fail", "cancel"
REFUSED_WORD = "NOT EXTRACTED"  # a zip bomb: refused before anything was written, so trying again won't help


@dataclass
class Reason:
    text: str
    tone: str = "pass"  # "pass" / "warn"


@dataclass
class Card:
    title: str
    tone: str | None = None              # "warn" / "problem" / "info" / None
    body: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)   # numbered "what to do"
    items: list[str] = field(default_factory=list)   # monospace list (file names, renames)
    note: str = ""
    threat_actions: bool = False  # Defender found malware: offer to delete the folder + archive


@dataclass
class ResultView:
    kind: str
    word: str
    message: str
    title: str = ""  # names the file under the verdict word: "backup.zip.age restores"
    reasons: list[Reason] = field(default_factory=list)  # why it passed, one line each
    cards: list[Card] = field(default_factory=list)
    restored_to: Path | None = None
    restored_file: Path | None = None  # a restore that saved one file (the archive itself, or a single file)
    restored_note: str = ""          # e.g. "One new folder in Downloads - nothing else there was touched."
    saved: Path | None = None        # the .age this run wrote (encrypt): shown big, with where it is
    upload: list[tuple[Path, str]] = field(default_factory=list)  # (file, why) to upload next
    fix_sidecar: Path | None = None  # no server fingerprint: where the .sha256 should go...
    fix_age: Path | None = None      # ...and the .age to verify once it's there
    safety: SafetyReport | None = None  # unzipping a plain archive: the Safety check card
    zipped: Path | None = None          # zipping a folder: the new .zip ("Saved as")
    full_check: bool = False            # a Quick check passed: offer the full Check, same file and key
    wrong_key: bool = False             # the key couldn't unlock it: offer a different key, or another backup
    report: str = ""


def _sentence(what: str) -> str:
    """Engine messages are written to follow "What happened:"; as a card body they need a capital - except
    when they start with the program name age."""
    what = what.replace("(its own message is shown above)", "(its own message is in the full report)")
    return what if what.startswith("age ") else what[:1].upper() + what[1:]


# The engine's messages are shared with the command line, so some steps say "run the command again" or name a
# flag. In the window those become what you'd do here; None drops a step the result's own buttons already do.
# The CLI's wording, and the full report, stay as they are.
_RUN_AGAIN = "Then try again."
_COPY = "click Copy details and keep the text: it shows what went wrong."
APP_TITLES = {
    "--keep folder isn't empty": "That folder isn't empty",
    "--no-unpack is for encrypted backups": "Saving the archive is for encrypted backups",
}
APP_STEPS: dict[str, str | None] = {
    "Run the same command again.": _RUN_AGAIN,
    "Run the command again.": _RUN_AGAIN,
    "Run vinezip again.": None,
    "Open a new terminal and run the same command again.": "Then open vinezip again.",
    "Close and reopen the terminal so it's found.": "Close vinezip and open it again so it finds age.",
    "Check the file name and folder in your command.": "Check the file is still where you picked it.",
    "Run the command again with the right path.": "Choose the file again.",
    "Make sure you pointed vinezip at the .age file.": "Make sure you picked the .age file.",
    "Encrypt it: vinezip encrypt <file> --key <your key file>": "Encrypt it: pick it in Backups and choose Encrypt.",
    "Run vinezip on the new .age file.": "Then check the new .age file.",
    "Copy your key file there, or give its location with --key.":
        "Choose your key file again - it may have been moved or renamed.",
    "Choose a new folder name for --keep, or empty that folder.": "Choose a new or empty folder.",
    "Make a new backup, then run vinezip again.": "Make a new backup, then check it again.",
    "Run vinezip again in case it was a one-off disk problem.": "Try again in case it was a one-off disk problem.",
    f"If it still fails, keep the full report: {m.KEEP_REPORT}": f"If it still fails, {_COPY}",
    f"If it keeps happening, keep the full report: {m.KEEP_REPORT}": f"If it keeps happening, {_COPY}",
    "Run the same command again with --debug added at the end.": _COPY[:1].upper() + _COPY[1:],
    "If you re-downloaded it after encrypting, encrypt the new one and run vinezip again.":
        "If you re-downloaded it after encrypting, encrypt the new one and check it again.",
    "Check the path in your command (drag the file into the terminal to paste its exact path).":
        "Check the file is still where you picked it.",
    "To check it restores, use:  vinezip verify <file> --key <key.txt>":
        "To check it restores, pick it in Backups and choose Check.",
    "To unpack it, run the same command without --no-unpack.": "To unpack it, choose Restore instead.",
    "If it's the one you want, check it instead:  vinezip verify <that file> --key <key.txt>":
        "If it's the one you want, check it instead: pick it in Backups and choose Check.",
    "Don't use checksum files? Turn this warning off in Settings > Checksum file "
    "(command line: vinezip settings checksum=optional).":
        "Don't use checksum files? Turn this warning off in Settings > Checksum file.",
}


def app_wording(p: m.Problem) -> m.Problem:
    """The same problem, in the window's words (see APP_STEPS)."""
    steps = tuple(s for s in (APP_STEPS.get(step, step) for step in p.steps) if s is not None)
    return replace(p, title=APP_TITLES.get(p.title, p.title), steps=steps)


def _problem_card(p: m.Problem, tone: str) -> Card:
    p = app_wording(p)
    return Card(p.title, tone, [_sentence(p.what)], list(p.steps), note=p.note)


def _failure_card(p: m.Problem, o) -> Card:
    """A FAIL card, with the files it's about listed under it: the message says they're listed with the result."""
    card = _problem_card(p, "problem")
    rows = []
    if o.plan and o.plan.blocked and p.title == m.unsafe_entries(len(o.plan.blocked)).title:
        rows = [f"{a}  ({why})" for a, why in o.plan.blocked]
    elif o.extract and o.extract.problems and p.title == m.extraction_problems(len(o.extract.problems)).title:
        rows = [f"{a}: {why}" for a, why in o.extract.problems]
    elif o.source_problems and p.title in (m.zip_differs(len(o.source_problems)).title,
                                           m.restore_differs_from_original(len(o.source_problems)).title):
        rows = [f"{a}: {why}" for a, why in o.source_problems]
    if rows:
        card.items = _listed(rows)
    return card


def _listed(rows: list[str]) -> list[str]:
    extra = len(rows) - MAX_LISTED
    return rows[:MAX_LISTED] + ([f"… and {extra} more (see the full report)"] if extra > 0 else [])


def build(res: RunResult) -> ResultView:
    o = res.outcome
    restore = res.action in ("restore", "extract")  # files kept in a folder the user chose
    folder = bool(o and o.source_folder)
    quick = bool(o and o.quick)

    if res.cancelled:
        v = ResultView(CANCEL_KIND, "STOPPED", "You cancelled before it finished. Temporary plaintext was deleted.")
        enc_note = ("No .age file was written. Your originals weren't touched." if res.stopped_by_cancel
                    else "Nothing else was changed.")
        if restore:
            enc_note = "The partly extracted folder is kept so you can look at it or delete it."
        if res.action == "zip":
            enc_note = "No zip was kept. Your folder wasn't touched."
        v.cards.append(Card("What to do", None, steps=["Click Run again when you're ready. It starts fresh."],
                            note=enc_note))
        v.report = render(o) if o else m.render(res.stopped) if res.stopped else ""
        return v

    bomb = res.problem or (o.fatal if o else None)
    if bomb and bomb.title == m.zip_bomb("", "").title:  # refused before anything was written
        card = _problem_card(bomb, "problem")
        card.note = ""  # the verdict already says nothing was written
        return ResultView(FAIL_KIND, REFUSED_WORD, "Nothing was written.", cards=[card], report=m.render(bomb))
    if res.problem or res.stopped:
        p = res.problem or res.stopped
        msg = ("Something went wrong during the run." if p.title == m.app_unexpected("").title
               else "vinezip couldn't start. Nothing was changed." if res.problem
               else "Zipping didn't finish." if res.action == "zip" else "Encryption didn't finish.")
        v = ResultView(FAIL_KIND, "FAIL", msg, cards=[_problem_card(p, "problem")], report=m.render(p))
        return v

    verdict = res.verdict
    if verdict == THREAT:  # the files are on disk: say so plainly, and offer to delete everything
        v = ResultView(FAIL_KIND, THREAT, "Don't open anything from this archive.", report=render(o))
        card = _problem_card(failures(o)[0], "problem")
        card.threat_actions = True
        v.cards.append(card)
        v.safety = o.safety
        v.restored_to = Path(o.kept_at) if o.kept_at else None
        return v
    if verdict == FAIL:
        v = ResultView(FAIL_KIND, "FAIL", "The extract didn't complete correctly." if restore
                       else "The zip didn't match your folder, so it was deleted." if res.action == "zip"
                       else "Don't upload this backup yet.")
        v.cards += [_failure_card(p, o) for p in failures(o)]
        v.report = render(o)
        if any(p.title == m.decrypt_failed("", "").title for p in failures(o)):  # the fix is another key
            v.wrong_key = True
            v.message = "This key couldn't unlock it - most likely it's the wrong key. Nothing was changed."
            if res.age_file:
                v.title = f"{res.age_file.name} couldn't be unlocked"
        v.safety = o.safety  # an unzip that failed part-way still shows what the Safety check found in what came out
        return v

    if res.action == "zip":
        message = "Every file comes back out of the zip identical to your folder."
    elif restore and o.saved_file and not o.single:
        message = f"Your {Path(o.saved_file).name} is restored and checked."
    elif o.single:
        message = ("Your file is restored and checked." if restore else
                   f"It comes back identical to {o.plaintext_zip}. Safe to upload." if o.plaintext_zip_status == "matches"
                   else "This backup decrypts in full. Safe to upload.")
    elif restore:
        message = "Every file extracted and checked." if res.action == "extract" else "Every file restored and checked."
    elif verdict == PASS:
        message = ("Every file comes back identical to your folder. Safe to upload." if folder
                   else "Every file checked. Safe to upload." if quick
                   else "This backup restores perfectly. Safe to upload.")
    else:
        message = "Everything in the backup checks out. A few things to know below. Safe to upload."
    v = ResultView(PASS_KIND if verdict == PASS else WARN_KIND, verdict, message, report=render(o))
    v.title = _title(res)
    v.reasons = _reasons(res)
    missing = o.reference_status == "none" and not (o.reference_optional or o.reference_off) and not folder
    if missing and res.age_file:
        v.fix_sidecar, v.fix_age = fingerprint.sidecar_for(res.age_file), res.age_file

    v.safety = o.safety
    safety_title = m.safety_flags(o.safety.headline()).title if o.safety and o.safety.flags else None
    if safety_title:
        v.reasons.append(Reason(f"{o.safety.headline()} - see Safety check", "warn"))
    for p in warnings(o):
        if missing and p.title == m.no_server_hash().title:
            continue  # said in the reasons, with the fix right under it
        if p.title == safety_title:
            continue  # the Safety check card shows each file
        card = _problem_card(p, "warn")
        if o.skipped_sources and p.title == m.files_not_backed_up(len(o.skipped_sources)).title:
            card.items = _listed([f"{a}  ({why})" for a, why in o.skipped_sources])
        v.cards.append(card)
    if o.plan and o.plan.renamed:
        verb = "would be renamed on restore" if quick else "renamed so nothing was overwritten"
        n = len(o.plan.renamed)
        v.cards.append(Card(f"{n} {'entry' if n == 1 else 'entries'} {verb}", "warn",
                            ["Your backup has names that differ only by capital letters (or aren't allowed on "
                             "Windows). vinezip kept every file:"],
                            items=_listed([f"{a}  →  {b}" for a, b, _ in o.plan.renamed]),
                            note="Only restores are renamed. The backup itself is unchanged."))
    if o.plan and o.plan.skipped_links:
        n = len(o.plan.skipped_links)
        v.cards.append(Card(f"{n} {'link' if n == 1 else 'links'} not restored", "warn",
                            ["Links are never created when restoring, for safety (they can point outside the "
                             "restore folder)."], items=_listed([a for a, _ in o.plan.skipped_links])))
    if o.plan and o.plan.legacy_encoding:
        n = len(o.plan.legacy_encoding)
        v.cards.append(Card(f"{n} {'name' if n == 1 else 'names'} in an old encoding", "warn",
                            ["These names weren't marked as UTF-8, so they were decoded the legacy way. Check they "
                             "look right."], items=_listed(o.plan.legacy_encoding)))
    if quick:  # the full Check is one click away, in "What to do now"
        v.reasons.append(Reason("A full Check also proves it unpacks on this computer", "quiet"))
        v.full_check = bool(res.age_file and res.key)
    if res.action == "zip":
        v.zipped = Path(o.kept_at) if o.kept_at else None
    elif restore and o.saved_file:
        v.restored_file = Path(o.saved_file)
    elif restore and o.kept_at:
        v.restored_to = Path(o.kept_at)
        if o.stripped_top:
            parent = v.restored_to.parent
            v.restored_note = f"One new folder in {parent.name or parent} - nothing else there was touched."
    elif res.age_file:
        if res.action == "encrypt":
            v.saved = res.age_file
        v.upload.append((res.age_file, ""))
        if o.reference_status == "found" and o.reference_source:
            sidecar = res.age_file.parent / o.reference_source
            if sidecar.is_file():
                v.upload.append((sidecar, "checksum file, no secrets in it - keep it with the .age so a future "
                                          "restore can prove it's exactly the file that was made"))
    if v.reasons and v.cards:
        v.reasons.append(Reason("A few things to know - see below", "warn"))
    if v.upload:  # a backup that passed: the reasons replace the message, so say it here too
        v.reasons.append(Reason("Safe to upload" if verdict == PASS
                                else "Safe to upload - the notes don't change that"))
    return v


def _title(res: RunResult) -> str:
    """The verdict's second line: which file, and what's now true of it."""
    o = res.outcome
    if res.action == "zip":
        return f"{Path(o.kept_at).name} is made and checked" if o.kept_at else ""
    name = res.age_file.name if res.age_file else o.backup_name
    if res.action == "extract":
        return f"{name} is unzipped and checked"
    if res.action == "restore":
        return f"{name} is restored"
    if res.action == "encrypt":
        return f"{name} is made and restores"
    if o.quick:
        return f"{name} reads cleanly"
    return f"{name} decrypts in full" if o.single else f"{name} restores"


def _files(n: int) -> str:
    return f"All {n:,} files" if n != 1 else "The 1 file"


def _zip_reasons(o) -> list[Reason]:
    e, name = o.extract, Path(o.kept_at).name if o.kept_at else "The zip"
    if not e:
        return []
    files = (_files(e.files_verified).lower() if e.files_verified == e.files_expected
             else f"{e.files_verified:,} of {e.files_expected:,} files")
    come = "comes" if e.files_verified == 1 else "come"
    out = [Reason(f"{name} was made and {files} ({fmt_bytes(e.bytes_written)}) {come} back out identical to your "
                  "folder")]
    try:
        packed = Path(o.kept_at).stat().st_size
    except (OSError, TypeError):
        return out
    saved = 1 - packed / e.bytes_written if e.bytes_written else 0
    out.append(Reason(f"{fmt_bytes(packed)} - {saved:.0%} smaller" if saved >= 0.05 else
                      f"{fmt_bytes(packed)} - about the same size (photos and videos are already compressed)"))
    return out


def _single_reasons(o, restored: bool) -> list[Reason]:
    """An .age holding one plain file: say what was proven, and what can't be."""
    one = o.single
    out = [Reason(f"{one.name} ({fmt_bytes(one.size)}) decrypted in full and was written to your folder, then read "
                  "back to make sure it matches" if restored else
                  f"It decrypts in full ({fmt_bytes(one.size)}) - age refuses a backup that was cut short or changed")]
    if one.compression:
        out.append(Reason(f"The file inside is {one.compression}-compressed, and its own checksum checks out too"))
    if o.plaintext_zip_status == "matches":  # the original is right there: compared byte for byte
        out.append(Reason(f"It comes back identical to {o.plaintext_zip}, byte for byte"))
    else:
        out.append(Reason("It's one file, not an archive, so there's no list of files to check - open it once to be "
                          "sure it's the file you expect", "quiet"))
    return out


def _reasons(res: RunResult) -> list[Reason]:
    """Why it passed, in plain words - what the number tiles used to say, as sentences."""
    o, e = res.outcome, res.outcome.extract
    plain, folder = res.action == "extract", bool(o.source_folder)
    out = []
    if res.action == "zip":
        return _zip_reasons(o)
    if e:
        files = (_files(e.files_verified) if e.files_verified == e.files_expected
                 else f"{e.files_verified:,} of {e.files_expected:,} files")
        size = f" ({fmt_bytes(e.bytes_written)})" if e.bytes_written and not e.in_place else ""
        were = "was" if e.files_verified == 1 else "were"
        if e.in_place and o.saved_file:
            text = f"{files} {were} checked inside the archive, contents and all - nothing was unpacked"
        elif e.in_place:
            text = f"{files} {were} checked inside the backup, contents and all - nothing was extracted"
        elif res.action in ("restore", "extract"):
            text = f"{files}{size} {were} {'extracted' if plain else 'restored'} and checked against the {'archive' if plain else 'backup'}"
        elif folder:
            text = f"{files}{size} came back from the encrypted backup identical to your folder"
        else:
            text = f"{files}{size} {were} restored from the encrypted backup and match, byte for byte"
        out.append(Reason(text))
    if o.single:
        out += _single_reasons(o, res.action in ("restore", "extract"))
    elif o.saved_file:
        out.append(Reason(f"Saved as {Path(o.saved_file).name} and read back to make sure it matches the backup"))
    if not folder:
        if o.reference_status in ("found", "flag"):
            out.append(Reason("It matches its checksum file (.sha256) - exactly the file that was made"
                              if not plain else "It matches its .sha256 checksum file"))
        elif o.reference_status == "unreadable":
            out.append(Reason("The checksum file couldn't be read, so the download wasn't checked", "warn"))
        elif o.reference_optional or o.reference_off:
            pass  # Settings say it's optional: a clean pass doesn't list it (the full report still does)
        else:
            out.append(Reason("No checksum file (.sha256) found, so the download itself wasn't checked. "
                              "The backup is fine.", "warn"))
    if plain and o.archive_format == "tar" and o.reference_status not in ("found", "flag"):
        out.append(Reason("A plain .tar has no checksum of its own: every file was unpacked exactly as stored, but "
                          "damage from before it reached you can't be spotted (a .sha256 file next to it would)",
                          "quiet"))
    if e and not e.in_place and e.long_paths:
        out.append(Reason(f"{e.long_paths:,} {'path' if e.long_paths == 1 else 'paths'} too long for Explorer "
                          f"{'was' if e.long_paths == 1 else 'were'} handled"))
    return out
