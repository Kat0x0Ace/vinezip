"""The Result screen: the verdict with why it passed (and, after encrypting, the new .age and where it is), then
what to know, what to do now, and one closing button."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget

from .. import api
from ..settings import Settings
from . import result_model as rv
from .cleanup_offer import CleanupOffer
from .hint import FingerprintHint
from .safety_card import SafetyCard, ThreatActions
from .widgets import Disclosure, FileIcon, MoreBelow, PillDot, button, clear_layout, label, set_prop

BADGES = {rv.PASS_KIND: "✓", rv.WARN_KIND: "!", rv.FAIL_KIND: "✕", rv.CANCEL_KIND: "■"}


ANOTHER = {"extract": "Unzip another", "zip": "Zip another"}  # after a run, the footer's "do it again" button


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
    open_history = Signal()
    open_settings = Signal()  # "Turn off in Settings" on the missing-checksum box
    verify_file = Signal(object)  # Path of an .age to open on the Start screen, ready to verify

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
        if v.restored_file:
            card, cv = _card("Restored to")
            cv.addWidget(label(str(v.restored_file), "MonoInk", path=True))
            cv.addWidget(label("Not encrypted - anyone who gets this file can open it. Keep it somewhere private, "
                               "or delete it when you're done.", "Mute", wrap=True))
            b = button("Show in folder")
            b.clicked.connect(lambda: show_in_folder(v.restored_file))
            cv.addLayout(self._row([b]))
            self.body.addWidget(card)
        if v.restored_to:
            card, cv = _card("Extracted to" if self._action == "extract" else "Restored to")
            cv.addWidget(label(str(v.restored_to), "MonoInk", path=True))
            if v.restored_note:
                cv.addWidget(label(v.restored_note, "Mute", wrap=True))
            b = button("Open folder")
            b.clicked.connect(lambda: open_folder(v.restored_to))
            cv.addLayout(self._row([b]))
            self.body.addWidget(card)
        if v.zipped and v.kind in (rv.PASS_KIND, rv.WARN_KIND):
            card, cv = _card("Saved as")
            cv.addWidget(label(str(v.zipped), "MonoInk", path=True))
            cv.addWidget(label("Not encrypted - anyone who gets this zip can open it.", "Mute", wrap=True))
            b = button("Show in folder")
            b.clicked.connect(lambda: show_in_folder(v.zipped))
            cv.addLayout(self._row([b]))
            self.body.addWidget(card)
        if v.saved and v.kind in (rv.PASS_KIND, rv.WARN_KIND):
            self.body.addWidget(self._todo_card(res, settings, v))
        elif v.kind != rv.CANCEL_KIND:  # clean-up first: deleting the key matters more than where the file goes
            if cleanup := self._cleanup_card(res, settings):
                self.body.addWidget(cleanup)
        if v.upload and not v.saved and v.kind in (rv.PASS_KIND, rv.WARN_KIND):  # after encrypting it's a step
            card, cv = _card("Upload")
            cv.addWidget(label("Not in your cloud storage yet? Upload this:" if len(v.upload) == 1
                               else "Not in your cloud storage yet? Upload these:", None, wrap=True))
            for path, why in v.upload:
                line = QHBoxLayout()
                line.setSpacing(10)
                line.addWidget(_name_label(path.name))
                line.addWidget(label(f"({why})" if why else "", "Mute", wrap=True), 1)
                cv.addLayout(line)
            b = button("Show in folder")
            b.clicked.connect(lambda: show_in_folder(v.upload[0][0]))
            cv.addLayout(self._row([b]))
            self.body.addWidget(card)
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
        if v.fix_sidecar and v.fix_age:
            col.addSpacing(8)
            col.addWidget(self._fix_box(v))
        top.addLayout(col, 1)
        outer.addLayout(top)
        if v.saved and v.kind in (rv.PASS_KIND, rv.WARN_KIND):
            outer.addWidget(self._saved_part(v.saved))
        said = "; ".join(r.text for r in v.reasons) if v.reasons else v.message
        box.setAccessibleName(f"{v.word}. {said}" + (f". Saved as {v.saved}" if v.saved else ""))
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

    def _saved_part(self, age: Path) -> QFrame:
        part = QFrame()
        part.setObjectName("SavedFile")
        h = QHBoxLayout(part)
        h.setContentsMargins(20, 18, 20, 20)
        h.setSpacing(20)
        h.addWidget(FileIcon("AGE", accent=True, scale=1.6), 0, Qt.AlignmentFlag.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(label("YOUR ENCRYPTED BACKUP", "Kicker"))
        col.addWidget(label(age.name, "SavedName", path=True))
        folder = age.parent
        where = QHBoxLayout()
        where.setSpacing(10)
        where.addWidget(label(f"Saved in {folder.name or folder}", "Strong"))
        where.addWidget(label(str(folder), "Mute", path=True), 1)
        col.addLayout(where)
        show = button("Show in folder", "primary-small")
        show.clicked.connect(lambda: show_in_folder(age))
        copy = button("Copy path")

        def do_copy() -> None:
            QGuiApplication.clipboard().setText(str(age))
            copy.setText("Copied ✓")

        copy.clicked.connect(do_copy)
        col.addSpacing(6)
        col.addLayout(self._row([show, copy]))
        h.addLayout(col, 1)
        return part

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

    # ----- what to do now (after encrypting) -----

    def _todo_card(self, res: api.RunResult, settings: Settings, v: rv.ResultView) -> QFrame:
        """Clean-up, upload and done as one numbered list; a step's number becomes a tick once it's done."""
        card, cv = _card("What to do now")
        cv.setSpacing(0)
        self.steps: list[PillDot] = []
        items = api.cleanup_items(res, settings.offer_key_deletion)
        if items and settings.after_pass != "never":
            num, body = self._step(cv, ONLY_IF_COPY if _only_opt_in(items) else f"Delete {_what(items, res.key)}")
            first = num  # bound now: `num` is reused for the later steps
            if self._cleanup_body(body, res, settings, items, on_done=lambda: self._tick(first)):
                self._tick(first)
        elif items:  # settings say never delete: still worth saying, as a step
            num, body = self._step(cv, f"Delete {_what(items, res.key)} when you're done")
            names = " and ".join(i.path.name for i in items)
            body.addWidget(label(f"Kept {names}. Settings say never delete.", "Kept", wrap=True))
        sidecar = len(v.upload) > 1
        num, body = self._step(cv, "Upload the .age and its checksum file to your cloud storage" if sidecar
                               else "Upload the .age to your cloud storage")
        for path, why in v.upload:
            line = QHBoxLayout()
            line.setSpacing(10)
            line.addWidget(_name_label(path.name), 0, Qt.AlignmentFlag.AlignTop)
            line.addWidget(label(why, "Mute", wrap=True), 1)
            body.addLayout(line)
        if not sidecar and not settings.fingerprint_off:
            body.addWidget(label("If you add the checksum file, upload the .sha256 with it.", "Mute", wrap=True))
        num, body = self._step(cv, "Then you're done", last=True)
        body.addWidget(label("After uploading, the local copies are optional - keep the .age and .sha256 together "
                             "either way." if sidecar else "After uploading, the local copy is optional.",
                             "Mute", wrap=True))
        self._mark_current()
        return card

    def _step(self, cv: QVBoxLayout, title: str, last: bool = False) -> tuple[PillDot, QVBoxLayout]:
        row = QFrame()
        row.setObjectName("Step")
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 12 if self.steps else 4, 0, 4 if last else 12)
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
                      on_done=None) -> bool:
        """The clean-up offer, laid out in `v`. Returns True when it's already done (settings: always delete);
        `on_done` runs once every file is deleted or kept."""
        names = " and ".join(i.path.name for i in items)
        passed = res.passed
        if settings.after_pass == "never":
            v.addWidget(label(f"Kept {names}. Settings say never delete; delete "
                              f"{'them' if len(items) > 1 else 'it'} when you're done.", "Kept", wrap=True))
            return False
        usual = [i for i in items if not i.opt_in]
        if settings.after_pass == "always" and passed and usual:  # never an opt_in key: nobody chose it
            self._list_items(v, usual, gone=True)
            v.addWidget(self._deleted_line(api.delete_items(usual), automatic=True))
            items = [i for i in items if i.opt_in]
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
        offer = CleanupOffer(items, res.key, primary=passed)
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
            again = button("Try again" if v.kind == rv.FAIL_KIND else "Run again", "primary")
            again.clicked.connect(self.run_again)
            self.foot.addWidget(back)
            self.foot.addWidget(again)
        else:
            # A plain archive unzipped with no key isn't a backup run.
            another = button(ANOTHER.get(self._action, "Start another backup"), "primary")
            another.clicked.connect(self.start_another)
            self.foot.addWidget(another)

    def _remember_safety(self, opened: bool) -> None:
        if self.safety_card and not self.safety_card.rep.flags:  # a clean result opens the way it was left
            self._safety_open = opened

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.report_text)
        sender = self.sender()
        if sender:
            sender.setText("Copied ✓")

