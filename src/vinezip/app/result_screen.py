"""The Result screen: the verdict naming the file, why it passed, and its main button (open the restored folder,
show the zip); then what to know, a numbered "What to do now" (upload first, tidying up last), and a quiet
closing button."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from dataclasses import replace

from PySide6.QtCore import QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget

from .. import api
from ..settings import Settings
from . import result_model as rv
from .cleanup_offer import CleanupOffer
from .hint import FingerprintHint
from .safety_card import SafetyCard, ThreatActions
from .start_model import fmt_bytes
from .widgets import Disclosure, MoreBelow, PillDot, button, clear_layout, label, set_prop

BADGES = {rv.PASS_KIND: "✓", rv.WARN_KIND: "!", rv.FAIL_KIND: "✕", rv.CANCEL_KIND: "■"}


ANOTHER = {"verify": "Check another backup", "restore": "Restore another backup", "encrypt": "Encrypt another",
           "extract": "Unzip another", "zip": "Zip another"}  # after a pass, the footer's quiet "do it again" button
ORIGINAL_WHY = "not encrypted - the checked .age holds an identical copy"  # the app's words; the CLI keeps its own


def _what(items: list[api.CleanupItem], key: Path | None) -> str:
    """What the clean-up offer is about, in words. An opt_in key (Settings don't say you keep another copy) is
    left out while there's anything else: it's shown, but only deleted with its own button."""
    shown = [i for i in items if not i.opt_in] or items
    has_key = any(i.path == key for i in shown)
    has_zip = any(i.path != key for i in shown)
    return ("the key and the unencrypted backup" if has_key and has_zip else "the key" if has_key
            else "the unencrypted backup")


def _only_opt_in(items: list[api.CleanupItem]) -> bool:
    return bool(items) and all(i.opt_in for i in items)


ONLY_IF_COPY = "Delete the key only if you keep another copy"


def show_in_folder(path: Path) -> None:
    """Open the file manager with the file selected (falls back to opening its folder)."""
    try:
        if sys.platform == "win32":
            # explorer's own syntax; Windows file names can't contain quotes, so the path can't escape them
            explorer = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "explorer.exe")  # full path:
            subprocess.Popen(f'"{explorer}" /select,"{path}"')  # never an explorer.exe from the current folder
            return
        if sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/open", "-R", str(path)])
            return
    except OSError:
        pass
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


def open_folder(path: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def _name_label(name: str) -> QWidget:
    """A file name that stays on one line when it fits (and still wraps when it's very long)."""
    lb = label(name, "MonoInk", path=True)
    lb.ensurePolished()  # measure with the stylesheet font, not the default one
    lb.setMinimumWidth(min(lb.fontMetrics().horizontalAdvance(name) + 8, 380))
    return lb


def _card(title: str, tone: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("InfoCard")
    if tone:
        card.setProperty("tone", tone)
    v = QVBoxLayout(card)
    v.setContentsMargins(16, 14, 16, 14)
    v.setSpacing(6)
    head = label(title, "CardTitle", wrap=True)
    if tone:
        head.setProperty("tone", tone)
    v.addWidget(head)
    return card, v


class ResultScreen(QWidget):
    back_to_start = Signal()
    run_again = Signal()
    start_another = Signal()
    done = Signal()  # "Done" after a pass: home (the Start screen), nothing picked
    open_history = Signal()
    open_settings = Signal()  # "Turn off in Settings" on the missing-checksum box
    verify_file = Signal(object)  # Path of an .age to open on the Start screen, ready to verify
    full_check = Signal()  # after a Quick check: run the full Check, same file and key
    choose_key = Signal()  # the key couldn't unlock it: pick another key, then run again
    change_backup = Signal()  # ...or pick another backup

    def __init__(self):
        super().__init__()
        self.setObjectName("Screen")
        self._safety_open = False  # a clean Safety check starts collapsed until the user opens one
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        body.setObjectName("Screen")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(body)
        self.scroll = scroll
        outer.addWidget(scroll, 1)
        self.more_below = MoreBelow(scroll)
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 12, 8)
        self.body.setSpacing(14)

        sep = QWidget()
        sep.setObjectName("Sep")
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer.addSpacing(10)
        outer.addWidget(sep)
        outer.addSpacing(18)
        self.foot = QHBoxLayout()
        self.foot.setSpacing(16)
        outer.addLayout(self.foot)
        self.view: rv.ResultView | None = None
        self.report_text = ""

    # ----- building -----

    def show_result(self, res: api.RunResult, settings: Settings, logged: bool, age_messages: str = "") -> None:
        self.view = v = rv.build(res)
        self._action = res.action  # "extract" / "zip": Zip & Unzip runs (the footer button says which)
        self.report_text = v.report + (f"\n\nMessages from age:\n{age_messages}" if age_messages else "")
        clear_layout(self.body)
        clear_layout(self.foot)
        self.fix_box: FingerprintHint | None = None  # set by _verdict when a fingerprint is missing
        self.cleanup_offer: CleanupOffer | None = None
        self.verdict = self._verdict(v)
        self.body.addWidget(self.verdict)
        threat = v.word == rv.THREAT
        if threat:  # what to do (delete everything) comes before the details
            for c in v.cards:
                self.body.addWidget(self._info_card(c))
        self.safety_card: SafetyCard | None = None
        if v.safety:  # unzipped a plain archive: what the Safety check found, right under the verdict
            self.safety_card = SafetyCard(v.safety, self._safety_open)
            self.safety_card.toggled.connect(self._remember_safety)
            self.body.addWidget(self.safety_card)
        for c in ([] if threat else v.cards):
            self.body.addWidget(self._info_card(c))
        passed = v.kind in (rv.PASS_KIND, rv.WARN_KIND)
        if v.restored_to and not passed:  # after a pass the folder is the verdict's own button
            card, cv = _card("Extracted to" if self._action == "extract" else "Restored to")
            cv.addWidget(label(str(v.restored_to), "MonoInk", path=True))
            if v.restored_note:
                cv.addWidget(label(v.restored_note, "Mute", wrap=True))
            b = button("Open folder")
            b.clicked.connect(lambda: open_folder(v.restored_to))
            cv.addLayout(self._row([b]))
            self.body.addWidget(card)
        self.steps: list[PillDot] = []
        self.offers: dict[str, CleanupOffer] = {}  # "original" / "key": each its own step
        self._offer_titles: dict[str, str] = {}
        self.full_button = None
        if passed:
            if todo := self._todo_card(res, settings, v):
                self.body.addWidget(todo)
        elif v.kind != rv.CANCEL_KIND:
            if cleanup := self._cleanup_card(res, settings):
                self.body.addWidget(cleanup)
        self.body.addWidget(self._report())
        self.body.addStretch(1)
        self._footer(v, logged, settings)
        self.scroll.verticalScrollBar().setValue(0)

    def _verdict(self, v: rv.ResultView) -> QFrame:
        """One card: the verdict and why, then (after encrypting) the .age it made and where it is."""
        box = QFrame()
        box.setObjectName("Verdict")
        box.setProperty("kind", v.kind)
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(20, 20, 20, 20)
        top.setSpacing(18)
        badge = label(BADGES[v.kind], "Badge")
        badge.setProperty("kind", v.kind)
        badge.setFixedSize(58, 58)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        word = label(v.word, "VerdictWord")
        word.setProperty("kind", v.kind)
        col.addWidget(word)
        if v.title:
            title = label(v.title, "VerdictFile", wrap=True)
            title.setProperty("kind", v.kind)
            col.addWidget(title)
        if v.reasons:
            col.addSpacing(2)
            for r in v.reasons:
                line = QHBoxLayout()
                line.setSpacing(8)
                mark = PillDot({"pass": "check", "quiet": "–"}.get(r.tone, "!"))  # a drawn tick: no font can miss it
                mark.setObjectName("ReasonMark")
                mark.setProperty("tone", r.tone)
                mark.setFixedSize(16, 20)
                mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
                line.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
                text = label(r.text, "Reason", wrap=True)
                text.setProperty("tone", r.tone)
                line.addWidget(text, 1)
                col.addLayout(line)
        else:
            col.addWidget(label(v.message, "Lede", wrap=True))
        self.main_button = None
        if v.kind in (rv.PASS_KIND, rv.WARN_KIND) and (main := self._main_action(v)):
            col.addSpacing(10)
            col.addLayout(main)
        elif v.wrong_key:  # the fix is a button, not "try again" with the same key
            key = button("Choose a different key…", "primary-small")
            key.clicked.connect(self.choose_key.emit)
            other = button("Change backup", "small")
            other.clicked.connect(self.change_backup.emit)
            self.main_button = key
            col.addSpacing(10)
            col.addLayout(self._row([key, other]))
        if v.fix_sidecar and v.fix_age:
            col.addSpacing(8)
            col.addWidget(self._fix_box(v))
        top.addLayout(col, 1)
        outer.addLayout(top)
        said = "; ".join(r.text for r in v.reasons) if v.reasons else v.message
        box.setAccessibleName(f"{v.word}. " + (f"{v.title}. " if v.title else "") + said
                              + (f". Saved as {v.saved}" if v.saved else ""))
        box.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # focus lands here when the result appears, so it's read out
        return box

    def _fix_box(self, v: rv.ResultView) -> FingerprintHint:
        encrypted_now = v.saved is not None
        verify = button("Check the .age")
        verify.clicked.connect(lambda: self.verify_file.emit(v.fix_age))
        box = FingerprintHint(
            "Check this download now - no need to encrypt again:" if encrypted_now else "Add it and check again:",
            f"1. Save the backup's checksum file next to the .age, as {v.fix_sidecar.name}.",
            "2. Check the .age - vinezip finds the checksum file and compares it. It needs your key, so do this "
            "before deleting your key file.", extra=[verify])
        box.open_settings.connect(self.open_settings.emit)
        self.fix_box = box
        return box

    def _main_action(self, v: rv.ResultView) -> QVBoxLayout | None:
        """What you came for, as the verdict's own button: the restored folder, or the file that was made."""
        if v.restored_to:
            text, path, go = ("Open the folder" if self._action == "extract" else "Open the restored folder",
                              v.restored_to, lambda: open_folder(v.restored_to))
            note = v.restored_note
        elif v.restored_file:
            text, path, go = "Show in folder", v.restored_file, lambda: show_in_folder(v.restored_file)
            note = ("Not encrypted - anyone who gets this file can open it. Keep it somewhere private, or delete "
                    "it when you're done.")
        elif v.zipped:
            text, path, go = "Show in folder", v.zipped, lambda: show_in_folder(v.zipped)
            note = "Not encrypted - anyone who gets this zip can open it."
        else:
            return None
        col = QVBoxLayout()
        col.setSpacing(6)
        b = button(text, "primary-small")
        b.clicked.connect(go)
        self.main_button = b
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(b)
        row.addWidget(label(str(path), "Mono", path=True), 1)
        col.addLayout(row)
        if note:
            col.addWidget(label(note, "Mute", wrap=True))
        return col

    @staticmethod
    def _row(widgets: list[QWidget]) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        for w in widgets:
            row.addWidget(w)
        row.addStretch(1)
        return row

    def _info_card(self, c: rv.Card) -> QFrame:
        prefix = {"warn": "!  ", "problem": "✕  "}.get(c.tone or "", "")
        card, v = _card(prefix + c.title, c.tone)
        for para in c.body:
            v.addWidget(label(para, None, wrap=True, selectable=True))
        if c.items:
            items = label("\n".join(c.items), "MonoInk", path=True)
            v.addWidget(items)
        if c.steps:
            v.addSpacing(4)
            if c.title != "What to do":
                v.addWidget(label("What to do:", "Strong"))
            v.addWidget(label("\n".join(f"{i}. {s}" for i, s in enumerate(c.steps, 1)), None, wrap=True,
                              selectable=True))
        if c.note:
            v.addSpacing(4)
            v.addWidget(label(c.note, "Mute", wrap=True))
        if c.threat_actions and self.view and self.view.safety:
            v.addSpacing(6)
            self.threat_actions = ThreatActions(self.view.safety)
            v.addWidget(self.threat_actions)
        return card

    def _report(self) -> QWidget:
        box = QFrame()
        box.setObjectName("Report")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        toggle = Disclosure("Show full report", "Hide full report")
        self.report_toggle = toggle
        text = QPlainTextEdit(self.report_text)
        text.setObjectName("ReportText")
        text.setReadOnly(True)
        text.setMinimumHeight(260)
        holder = QWidget()  # indents the report under the header text
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(34, 0, 16, 14)
        hv.addWidget(text)
        holder.setVisible(False)
        toggle.toggled.connect(holder.setVisible)
        toggle.toggled.connect(lambda on: on and QTimer.singleShot(0, self, lambda: self._reveal(box)))
        v.addWidget(toggle)
        v.addWidget(holder)
        self.report_text_box = holder
        return box

    def _reveal(self, w: QWidget) -> None:
        """Scroll so `w` (the just-opened report) starts near the top of the view, as far as the content allows."""
        self.scroll.widget().layout().activate()  # the new height must be known before scrolling
        bar = self.scroll.verticalScrollBar()
        top = w.mapTo(self.scroll.widget(), QPoint(0, 0)).y()
        bar.setValue(min(max(0, top - 8), bar.maximum()))

    # ----- what to do now -----

    def _todo_card(self, res: api.RunResult, settings: Settings, v: rv.ResultView) -> QFrame | None:
        """One numbered list for every pass: a full Check (after a Quick check), upload, the unencrypted
        original, then the key - tidying up comes last. A step's number becomes a tick once it's settled."""
        items = api.cleanup_items(res, settings.offer_key_deletion)
        keys = [i for i in items if i.path == res.key]
        originals = [replace(i, why=ORIGINAL_WHY) for i in items if i.path != res.key]
        if not (v.full_check or v.upload or items):
            return None
        card, cv = _card("What to do now")
        cv.setSpacing(0)
        self._rows: list[QFrame] = []
        if v.full_check:
            self._full_check_step(cv)
        if v.upload:
            self._upload_step(cv, res, settings, v)
        if originals:
            zips = all(i.path.suffix.lower() == ".zip" for i in originals)
            self._cleanup_step(cv, "original", "Delete the unencrypted zip?" if zips
                               else "Delete the unencrypted original?", res, settings, originals)
        if keys:
            self._cleanup_step(cv, "key", "Tidy up the key", res, settings, keys)
        last = self._rows[-1].layout().contentsMargins()
        self._rows[-1].layout().setContentsMargins(last.left(), last.top(), last.right(), 4)
        self._mark_current()
        return card

    def _full_check_step(self, cv: QVBoxLayout) -> None:
        _, body = self._step(cv, "Want full proof? Run a full check")
        body.addWidget(label("Same backup, same key. It unpacks into a private temp folder, checks every file, "
                             "then deletes it all.", "Mute", wrap=True))
        b = button("Run a full check", "primary-small")
        b.clicked.connect(self.full_check.emit)
        self.full_button = b
        body.addLayout(self._row([b]))

    def _upload_step(self, cv: QVBoxLayout, res: api.RunResult, settings: Settings, v: rv.ResultView) -> None:
        first = not self.steps
        sidecar = len(v.upload) > 1
        if sidecar:
            title = "Upload the .age and its checksum file"
        elif v.saved:
            title = "Upload the .age"
        else:
            title = "Upload it" if res.outcome.quick else "Upload it - it's proven"
        _, body = self._step(cv, title)
        if not v.saved:  # a checked download may already be in your cloud storage
            body.addWidget(label("Not in your cloud storage yet? The .age is the copy to keep - nothing in it was "
                                 "changed.", "Mute", wrap=True))
        for n, (path, why) in enumerate(v.upload):
            line = QHBoxLayout()
            line.setSpacing(10)
            line.addWidget(_name_label(path.name), 0, Qt.AlignmentFlag.AlignTop)
            if n == 0:
                try:
                    size = f" · {fmt_bytes(path.stat().st_size)}"
                except OSError:
                    size = ""
                why = f"in {path.parent.name or path.parent}{size}"
            line.addWidget(label(why, "Mute", wrap=True), 1)
            body.addLayout(line)
        if not sidecar and not settings.fingerprint_off:
            body.addWidget(label("If you add the checksum file, upload the .sha256 with it.", "Mute", wrap=True))
        age = v.upload[0][0]
        show = button("Show in folder", "primary-small" if first else "small")
        show.clicked.connect(lambda: show_in_folder(age))
        buttons = [show]
        if v.saved:
            copy = button("Copy path", "small")

            def do_copy() -> None:
                QGuiApplication.clipboard().setText(str(age))
                copy.setText("Copied ✓")

            copy.clicked.connect(do_copy)
            buttons.append(copy)
        body.addLayout(self._row(buttons))

    def _cleanup_step(self, cv: QVBoxLayout, which: str, title: str, res: api.RunResult, settings: Settings,
                      items: list[api.CleanupItem]) -> None:
        first = not self.steps
        num, body = self._step(cv, title)
        self.cleanup_offer = None
        if self._cleanup_body(body, res, settings, items, on_done=lambda: self._tick(num), primary=first):
            self._tick(num)
        if self.cleanup_offer:
            self.offers[which] = self.cleanup_offer
            self._offer_titles[which] = title
        if which == "key" and self.full_button and which in self.offers:  # no key, no full check
            self.offers[which].settled.connect(lambda: self.full_button.setEnabled(res.key.exists()))

    def open_steps(self) -> list[str]:
        """Steps still waiting for a decision (delete or keep): what the Start screen's bar reminds you of.
        A key that Settings say is never deleted unless you pick it isn't one: left alone, it's simply kept."""
        return [self._offer_titles[which] for which, offer in self.offers.items()
                if offer.ask_keep and not _only_opt_in(offer.items) and not offer.is_settled()]

    def _step(self, cv: QVBoxLayout, title: str) -> tuple[PillDot, QVBoxLayout]:
        row = QFrame()
        row.setObjectName("Step")
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 12 if self.steps else 4, 0, 12)
        h.setSpacing(14)
        num = PillDot(str(len(self.steps) + 1))
        num.setObjectName("StepNum")
        num.setFixedSize(30, 30)
        num.setAlignment(Qt.AlignmentFlag.AlignCenter)
        num.setProperty("state", "todo")
        h.addWidget(num, 0, Qt.AlignmentFlag.AlignTop)
        body = QVBoxLayout()
        body.setSpacing(6)
        body.addWidget(label(title, "StepTitle", wrap=True))
        h.addLayout(body, 1)
        cv.addWidget(row)
        self.steps.append(num)
        self._rows.append(row)
        return num, body

    def _tick(self, num: PillDot) -> None:
        num.mark = "check"
        num.setText("")
        set_prop(num, "state", "done")
        self._mark_current()

    def _mark_current(self) -> None:
        """The first step that isn't done gets the highlight."""
        current = next((n for n in self.steps if n.property("state") != "done"), None)
        for n in self.steps:
            if n.property("state") != "done":
                set_prop(n, "state", "now" if n is current else "todo")

    # ----- clean-up -----

    def _cleanup_card(self, res: api.RunResult, settings: Settings) -> QFrame | None:
        items = api.cleanup_items(res, settings.offer_key_deletion)
        if not items:
            return None
        card, v = _card("Clean up")
        self._cleanup_body(v, res, settings, items)
        return card

    def _cleanup_body(self, v: QVBoxLayout, res: api.RunResult, settings: Settings, items: list[api.CleanupItem],
                      on_done=None, primary: bool = True) -> bool:
        """The clean-up offer, laid out in `v`. Returns True when it's already done (settings: always delete);
        `on_done` runs once every file is deleted or kept."""
        names = " and ".join(i.path.name for i in items)
        passed = res.passed
        if settings.after_pass == "never":
            v.addWidget(label(f"Kept {names}. Settings say never delete; delete "
                              f"{'them' if len(items) > 1 else 'it'} when you're done.", "Kept", wrap=True))
            return False
        usual = [i for i in items if not i.opt_in]
        if settings.after_pass == "always" and passed:  # never an opt_in key: nobody chose it
            if usual:
                self._list_items(v, usual, gone=True)
                v.addWidget(self._deleted_line(api.delete_items(usual), automatic=True))
            items = [i for i in items if i.opt_in]  # nothing to decide: left alone, it's kept
            if not items:
                return True
            self.cleanup_offer = CleanupOffer(items, res.key, primary=False, ask_keep=False)
            v.addWidget(self.cleanup_offer)
            return True
        if not on_done:  # as a step in "What to do now", its title already asks and each file says why
            if _only_opt_in(items):
                ask = ONLY_IF_COPY + "." + ("" if passed else " Anything else is kept: you need it to retry.")
            elif passed:
                ask = "Delete these now?" if len(usual) > 1 else f"Delete {_what(items, res.key)} now?"
            else:
                ask = "Delete the key? Anything else is kept: you need it to retry."
            v.addWidget(label(ask, None, wrap=True))
        offer = CleanupOffer(items, res.key, primary=passed and primary)
        self.cleanup_offer = offer
        v.addWidget(offer)
        if res.outcome and res.outcome.source_folder:
            v.addWidget(label("Your original folder is never offered for deletion.", "Mute", wrap=True))
        if on_done:
            offer.settled.connect(on_done)
        return False

    @staticmethod
    def _list_items(v: QVBoxLayout, items: list[api.CleanupItem], gone: bool = False) -> None:
        for item in items:
            line = QHBoxLayout()
            line.setSpacing(10)
            name = _name_label(item.path.name)
            name.setToolTip(str(item.path))
            if gone:
                f = name.font()
                f.setStrikeOut(True)
                name.setFont(f)
            line.addWidget(name)
            where = item.path.parent.name or str(item.path.parent)
            line.addWidget(label(f"in {where}" + ("" if gone else f" · {item.why}"), "Mute", wrap=True), 1)
            v.addLayout(line)

    @staticmethod
    def _deleted_line(results, automatic: bool = False) -> QWidget:
        failed = [(i, err) for i, err in results if err]
        if failed:
            return label("Couldn't delete: " + "; ".join(f"{i.path} ({err}). Delete it by hand."
                                                          for i, err in failed), "ProblemTitle", wrap=True)
        n = len(results)
        text = f"✓ Deleted {n} file{'s' if n > 1 else ''}."
        if automatic:
            text = "✓ Deleted automatically. Settings say always delete after a pass."
        return label(text, "Done", wrap=True)

    # ----- footer -----

    def _footer(self, v: rv.ResultView, logged: bool, settings: Settings) -> None:
        bad = v.kind in (rv.FAIL_KIND, rv.CANCEL_KIND)
        if bad:
            copy = button("Copy details")
            copy.setToolTip("Copies the report text to the clipboard. It stays on this computer.")
            copy.clicked.connect(self._copy)
            self.foot.addWidget(copy)
        if logged:
            hist = button("Saved to History", "link")
            hist.clicked.connect(self.open_history)
            self.foot.addWidget(hist)
        elif settings.log_days == 0 and v.kind != rv.CANCEL_KIND:
            self.foot.addWidget(label("Not logged: the log is off in Settings", "Offline"))
        self.foot.addStretch(1)
        if v.word in (rv.REFUSED_WORD, rv.THREAT):  # trying again won't help
            other = button("Choose another file", "primary")
            other.clicked.connect(self.back_to_start)
            self.foot.addWidget(other)
        elif bad:
            back = button("Back to start", "quiet")
            back.clicked.connect(self.back_to_start)
            self.foot.addWidget(back)
            if not v.wrong_key:  # the same key again won't help; anything else (a full disk...) may
                again = button("Try again" if v.kind == rv.FAIL_KIND else "Run again", "primary")
                again.clicked.connect(self.run_again)
                self.foot.addWidget(again)
        else:  # after a pass: the same job again, or Done (home) - a result is never a dead end
            another = button(ANOTHER.get(self._action, "Check another backup"))
            another.clicked.connect(self.start_another)
            self.foot.addWidget(another)
            self.done_button = button("Done", "primary")
            self.done_button.clicked.connect(self.done)
            self.foot.addWidget(self.done_button)

    def _remember_safety(self, opened: bool) -> None:
        if self.safety_card and not self.safety_card.rep.flags:  # a clean result opens the way it was left
            self._safety_open = opened

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.report_text)
        sender = self.sender()
        if sender:
            sender.setText("Copied ✓")

