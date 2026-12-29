"""The History screen: when you last verified a backup, every check on this computer, and "is this download
exactly the file I verified?" (fingerprinted on a background thread: big backups take a few seconds)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QScrollArea,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import api, history
from .. import messages as m
from ..settings import Settings
from . import history_model as hm
from . import theme as th
from .logo import LogoColors, VineLogo
from .widgets import button, clear_layout, label

MAX_TABLE_ROWS = 12


class _CheckSignals(QObject):
    done = Signal(object, object)  # path, DownloadCheck | Problem


class _Check(QRunnable):
    def __init__(self, path: Path):
        super().__init__()
        self.path, self.signals = path, _CheckSignals()

    def run(self) -> None:
        try:
            result = api.check_download(self.path)
        except Exception as e:  # noqa: BLE001 - shown as a problem, never a crash
            result = m.app_unexpected(f"{type(e).__name__}: {e}")
        self.signals.done.emit(self.path, result)


class HistoryScreen(QWidget):
    open_settings = Signal()
    verify_file = Signal(Path)

    def __init__(self, settings: Settings):
        super().__init__()
        self.setObjectName("Screen")
        self.settings = settings
        self._checks: list[_Check] = []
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
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 12, 8)
        self.body.setSpacing(16)

        sep = QWidget()
        sep.setObjectName("Sep")
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer.addSpacing(10)
        outer.addWidget(sep)
        outer.addSpacing(14)
        foot = QHBoxLayout()
        self.kept = label("", "Offline")
        foot.addWidget(self.kept)
        foot.addStretch(1)
        to_settings = button("Log settings", "quiet")
        to_settings.clicked.connect(self.open_settings)
        foot.addWidget(to_settings)
        outer.addLayout(foot)
        self.check_slot: QVBoxLayout | None = None

    def refresh(self, settings: Settings | None = None) -> None:
        if settings:
            self.settings = settings
        clear_layout(self.body)
        self.body.addWidget(label("History", "H1"))
        self.body.addWidget(label("Every check, restore and encrypt of a backup on this computer - unzipping and "
                                  "zipping aren't logged. Stored only here: file names and fingerprints, never "
                                  "what's inside your backups.", "Lede", wrap=True))
        days = self.settings.log_days
        keep = hm.RETENTION_LABEL[self.settings.log]
        self.kept.setText("The log is off" if days == 0 else
                          f"Kept {'forever' if keep == 'forever' else 'for ' + keep} · stored only on this computer")
        if days == 0:
            self.body.addWidget(self._log_off_card())
            self.body.addStretch(1)
            return
        records = hm.visible(history.read_all(), days)
        self.body.addWidget(self._last_verified(records))
        self.body.addWidget(self._table(records, keep))
        self.body.addWidget(self._check_card())
        self.body.addStretch(1)

    # ----- pieces -----

    def _log_off_card(self) -> QFrame:
        card, v = _card("The backup log is off")
        v.addWidget(label("Settings say \"Don't keep a log\", so nothing is recorded on this computer, and "
                          "\"Check a downloaded backup\" has nothing to match against.", None, wrap=True))
        b = button("Change in Settings", "primary-small")
        b.clicked.connect(self.open_settings)
        v.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        return card

    def _last_verified(self, records: list[dict]) -> QFrame:
        box = QFrame()
        box.setObjectName("LastVerified")
        h = QHBoxLayout(box)
        h.setContentsMargins(18, 16, 18, 16)
        h.setSpacing(18)
        h.addWidget(VineLogo(52, LogoColors.for_theme(th.current()), progress=1.0))
        col = QVBoxLayout()
        col.setSpacing(2)
        good = hm.last_verified(records)
        col.addWidget(label("Last checked backup", "Mute"))
        col.addWidget(label(hm.ago(good), "Big"))
        col.addWidget(label(f"{good.get('backup', '?')} · {good.get('verdict')}" if good else "Nothing checked yet",
                            "Mute", path=bool(good)))
        h.addLayout(col, 1)
        return box

    def _table(self, records: list[dict], keep: str) -> QWidget:
        rows = hm.rows(records)
        if not rows:
            return label("No checks yet." if keep == "forever" else f"No checks in the last {keep}.", "Mute")
        t = QTableWidget(len(rows), 5)
        t.setObjectName("HistoryTable")
        t.setHorizontalHeaderLabels(["WHEN", "ACTION", "VERDICT", "FILES", "BACKUP"])
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setShowGrid(False)
        t.setWordWrap(False)
        t.setAccessibleName("Backup log")
        colors = {"pass": th.current().q("pass_"), "warn": th.current().q("warn"), "fail": th.current().q("fail")}
        mono = {0, 3}
        for i, r in enumerate(rows):
            for j, text in enumerate((r.when, r.action, r.verdict, r.files, r.backup)):
                item = QTableWidgetItem(text)
                if j == 2:
                    item.setForeground(colors[r.tone])
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                if j in mono:
                    f = item.font()
                    f.setFamily(th.MONO)
                    item.setFont(f)
                if j == 3:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if j == 4:
                    item.setToolTip(text)
                t.setItem(i, j, item)
        head = t.horizontalHeader()
        for j in range(4):
            head.setSectionResizeMode(j, QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        t.resizeRowsToContents()
        shown = min(len(rows), MAX_TABLE_ROWS)
        height = head.height() + sum(t.rowHeight(i) for i in range(shown)) + 4
        t.setFixedHeight(height)
        return t

    def _check_card(self) -> QFrame:
        card, v = _card("Check a downloaded backup")
        v.addWidget(label("Got a backup back from cloud storage? vinezip fingerprints it and tells you whether it's "
                          "exactly the file you checked. No key needed.", None, wrap=True))
        b = button("Choose a backup file…")
        b.clicked.connect(self.choose_download)
        v.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        self.check_slot = QVBoxLayout()
        v.addLayout(self.check_slot)
        return card

    # ----- check a download -----

    def choose_download(self) -> None:
        start = Path.home() / "Downloads"
        path, _ = QFileDialog.getOpenFileName(self, "Choose a downloaded backup",
                                              str(start if start.is_dir() else Path.home()),
                                              "Encrypted backups (*.age);;All files (*)")
        if path:
            self.check_path(Path(path))

    def check_path(self, path: Path) -> None:
        if self.check_slot is None:
            return
        clear_layout(self.check_slot)
        self.check_slot.addWidget(label(f"Fingerprinting {path.name}… (sha256)", "Mono", path=True))
        job = _Check(path)
        job.signals.done.connect(self._check_done)
        self._checks.append(job)
        QThreadPool.globalInstance().start(job)

    def _check_done(self, path: Path, result) -> None:
        self._checks = [c for c in self._checks if c.path != path]
        if self.check_slot is None:
            return
        clear_layout(self.check_slot)
        box = QFrame()
        box.setObjectName("Check")
        v = QVBoxLayout(box)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(6)
        if isinstance(result, m.Problem):
            box.setProperty("tone", "bad")
            v.addWidget(_word(result.title, "bad"))
            v.addWidget(label(result.what, None, path=True))
            self.check_slot.addWidget(box)
            return
        days = self.settings.log_days
        matches = hm.visible(result.matches, days)
        last = matches[-1] if matches else None
        good = bool(last) and last.get("verdict") != "FAIL"
        box.setProperty("tone", "ok" if good else "bad")
        if last and good:
            v.addWidget(_word("✓  MATCH", "ok"))
            v.addWidget(label(f"Identical to the backup you checked on {history.local_time(last)} "
                              f"({last.get('action')}: {last.get('verdict')}). Safe to restore from.", None, wrap=True))
        elif last:
            v.addWidget(_word("!  MATCH, BUT THAT CHECK FAILED", "bad"))
            v.addWidget(label(f"This is the file you checked on {history.local_time(last)}, and that check failed. "
                              f"Don't rely on it: use another copy of the backup.", None, wrap=True))
        else:
            v.addWidget(_word("✕  NOT IN YOUR LOG", "bad"))
            v.addWidget(label("This exact file was never checked on this computer. It may have changed in cloud "
                              "storage.", None, wrap=True))
            v.addWidget(label("1. Run a full Check on it before trusting it.\n"
                              "2. If it fails, use another copy of the backup.", None, wrap=True))
            verify = button("Check it now")
            verify.clicked.connect(lambda: self.verify_file.emit(path))
            v.addWidget(verify, 0, Qt.AlignmentFlag.AlignLeft)
        v.addWidget(label(f"sha256 {result.sha256}", "Mono", path=True))
        self.check_slot.addWidget(box)
        QTimer.singleShot(50, self, lambda: self.scroll.ensureWidgetVisible(box, 0, 20))  # the answer is below the fold


def _card(title: str) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("InfoCard")
    v = QVBoxLayout(card)
    v.setContentsMargins(16, 14, 16, 14)
    v.setSpacing(8)
    v.addWidget(label(title, "CardTitle", wrap=True))
    return card, v


def _word(text: str, tone: str):
    w = label(text, "CheckWord")
    w.setProperty("tone", tone)
    return w
