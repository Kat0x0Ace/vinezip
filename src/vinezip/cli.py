"""Command line entry point: parse the command and hand off to commands.py."""
from __future__ import annotations

import argparse
import sys
import traceback

from . import __version__
from . import messages as m
from .commands import (EXIT_FAIL, EXIT_SETUP, cmd_check, cmd_encrypt, cmd_history, cmd_restore, cmd_settings,
                       cmd_verify, cmd_zip, load_settings_noisy)

MIN_PYTHON = (3, 12)
COMMANDS = {"encrypt": cmd_encrypt, "verify": cmd_verify, "extract": cmd_restore, "restore": cmd_restore,
            "zip": cmd_zip, "history": cmd_history, "check": cmd_check, "settings": cmd_settings}


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in COMMANDS and argv[0] not in ("-h", "--help", "--version"):
        argv.insert(0, "verify")  # backwards compatible:  vinezip <file.age> --key key.txt

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--debug", action="store_true", help="show full technical detail if something unexpected fails")

    keyed = argparse.ArgumentParser(add_help=False)
    keyed.add_argument("--key", help="your age key file (default: key.txt in your key folder - see 'vinezip settings')")
    keyed.add_argument("--no-log", action="store_true", help="don't record this run in the local backup log")
    cleanup = keyed.add_mutually_exclusive_group()
    cleanup.add_argument("--delete-after", action="store_true",
                         help="after a pass, delete a checked plaintext archive (and the key file, if delete_key=offer) without asking")
    cleanup.add_argument("--no-delete", action="store_true", help="never offer to delete anything")

    expect = argparse.ArgumentParser(add_help=False)
    expect.add_argument("--expect-sha256", metavar="HASH",
                        help="SHA-256 of the unencrypted archive as made on the server (otherwise a .sha256 file "
                             "next to the backup is used)")

    p = argparse.ArgumentParser(prog="vinezip", description="Encrypt backups with age and prove they restore.")
    p.add_argument("--version", action="version", version=f"vinezip {__version__}")
    sub = p.add_subparsers(dest="command", required=True, metavar="COMMAND")

    e = sub.add_parser("encrypt", parents=[common, keyed, expect],
                       help="encrypt a file or folder (a .zip/.tar.gz backup, a database dump, anything), "
                            "then check it restores")
    e.add_argument("source", help="a file (a .zip / .tar.gz backup or any single file), or a folder")
    e.add_argument("--output", metavar="FILE", help="where to write the .age file (default: next to the source)")

    v = sub.add_parser("verify", parents=[common, keyed, expect], help="prove an .age backup restores (default)")
    v.add_argument("backup", help="the .age backup (a .zip.age / .tar.gz.age, or any single file)")
    thorough = v.add_mutually_exclusive_group()
    thorough.add_argument("--quick", action="store_true", help="check every file's contents without extracting them")
    thorough.add_argument("--full", action="store_true", help="full test-restore (overrides a 'quick' or 'ask' setting)")
    v.add_argument("--keep", metavar="FOLDER", help=argparse.SUPPRESS)  # old spelling of: restore --to

    for name, help_text in (("extract", "extract into a folder, then check every file: an .age backup is "
                                        "decrypted first; a .zip / .tar(.gz/.xz/.bz2) is just extracted (no key needed)"),
                            ("restore", "same as extract (older name)")):
        r = sub.add_parser(name, parents=[common, keyed, expect], help=help_text)
        r.add_argument("backup", metavar="FILE", help="an .age backup, or an unencrypted .zip / .tar(.gz/.xz/.bz2)")
        r.add_argument("--to", required=True, metavar="FOLDER",
                       help="a new or empty folder to extract into (with --no-unpack: any folder)")
        r.add_argument("--no-unpack", action="store_true",
                       help=".age backups: check every file inside, then save the archive itself (e.g. backup.zip) "
                            "into --to instead of unpacking it - never over an existing file")

    z = sub.add_parser("zip", parents=[common],
                       help="zip a folder into a standard .zip next to it (not encrypted), then read every file back "
                            "and compare it with the original")
    z.add_argument("folder", help="the folder to zip")
    z.add_argument("--output", metavar="FILE", help="where to write the .zip (default: next to the folder; never "
                                                    "overwrites - adds (2), (3)...)")

    h = sub.add_parser("history", parents=[common], help="show the local backup log")
    h.add_argument("--limit", type=int, default=20, help="how many entries to show (default 20)")

    c = sub.add_parser("check", parents=[common],
                       help="is this .age file exactly one you already checked? (e.g. after downloading it)")
    c.add_argument("backup", help="the .age file to look up")

    st = sub.add_parser("settings", parents=[common], help="show or change settings, e.g.  vinezip settings log=30")
    st.add_argument("changes", nargs="*", metavar="NAME=VALUE", help="settings to change, or 'reset'")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")  # emoji names must never crash the report
    if sys.version_info < MIN_PYTHON:
        print(m.render(m.python_too_old(sys.version.split()[0])), file=sys.stderr)
        return EXIT_SETUP
    args = parse_args(argv)
    try:
        args.settings = load_settings_noisy()
        return COMMANDS[args.command](args)
    except Exception as e:  # last resort: never show a raw crash unless asked to
        if args.debug:
            traceback.print_exc()
        print(m.render(m.unexpected(f"{type(e).__name__}: {e}")), file=sys.stderr)
        return EXIT_FAIL
