"""Colours and the Qt stylesheet. Tokens match docs/mockups/vinezip-prototype.html (forest night / paper day).
Qt stylesheets have no color-mix(), so blended colours are worked out here with mix()."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication

DISPLAY, BODY, MONO = "Bricolage Grotesque", "Atkinson Hyperlegible", "JetBrains Mono"

DARK = dict(bg="#0c1611", bg2="#11201a", surface="#152820", surface2="#1b3228", line="#264236", line2="#335849",
            ink="#e8f1e4", mute="#8ea99a", faint="#5d7a6b", vine="#a6e45c", vine_deep="#6fae2c", vine_ink="#0d1a0f",
            pass_="#5fd38d", warn="#f2b84b", fail="#ff6f61", seed="#0d1d14")
LIGHT = dict(bg="#f3efe3", bg2="#ebe5d4", surface="#fffdf6", surface2="#f6f1e4", line="#ddd5bf", line2="#c9bfa3",
             ink="#14241a", mute="#5c6f62", faint="#8a9a8e", vine="#3f8f2a", vine_deep="#2f6e1e", vine_ink="#f7fbef",
             pass_="#1f8a4c", warn="#b16d00", fail="#c9372b", seed="#f3efe3")


def mix(a: str, b: str, t: float) -> str:
    """t of colour a over colour b, like CSS color-mix(in srgb, a t, b)."""
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() * t + cb.red() * (1 - t)), round(ca.green() * t + cb.green() * (1 - t)),
                  round(ca.blue() * t + cb.blue() * (1 - t))).name()


@dataclass(frozen=True)
class Theme:
    dark: bool
    c: dict

    def __getattr__(self, name: str) -> str:  # theme.vine, theme.pass_, ...
        try:
            return self.c[name]
        except KeyError:
            raise AttributeError(name) from None

    def q(self, name: str) -> QColor:
        return QColor(self.c[name])


_current = Theme(True, DARK)


def current() -> Theme:
    """The active theme, for widgets that paint themselves (logo, file icon, backdrop)."""
    return _current


def set_current(t: Theme) -> None:
    global _current
    _current = t


def system_is_dark() -> bool:
    app = QGuiApplication.instance()
    return bool(app) and app.styleHints().colorScheme() == Qt.ColorScheme.Dark


def resolve(choice: str) -> Theme:
    dark = system_is_dark() if choice == "system" else choice == "dark"
    return Theme(dark, DARK if dark else LIGHT)


def stylesheet(t: Theme) -> str:
    c = t.c
    tint = lambda col, amt, base="surface": mix(c[col], c[base], amt)  # noqa: E731

    def alpha(col: str, a: float) -> str:  # a theme colour with transparency, for fades
        q = QColor(c[col])
        return f"rgba({q.red()}, {q.green()}, {q.blue()}, {round(a * 255)})"
    return f"""
* {{ font-family: "{BODY}"; font-size: 15px; color: {c['ink']}; }}
QMainWindow, #Root {{ background: {c['bg']}; }}
QToolTip {{ background: {c['ink']}; color: {c['bg']}; border: 0; padding: 6px 8px; }}
QScrollArea, #ScreenHost, #Screen {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['line2']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}

#Wordmark {{ font-family: "{DISPLAY}"; font-weight: 800; font-size: 26px; }}
#Card {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 14px; }}
#H1 {{ font-family: "{DISPLAY}"; font-weight: 800; font-size: 28px; }}
#Lede {{ color: {c['mute']}; }}
#Label {{ color: {c['mute']}; font-size: 11.5px; font-weight: 700; letter-spacing: 1px; }}
#Mute {{ color: {c['mute']}; font-size: 13px; }}
#Faint {{ color: {c['faint']}; font-size: 12px; }}
#Mono {{ font-family: "{MONO}"; font-size: 12.5px; color: {c['mute']}; }}
#Offline {{ color: {c['mute']}; font-size: 13px; }}
#Version {{ color: {c['mute']}; font-size: 12px; background: transparent; }}
#Home {{ background: transparent; border-radius: 10px; }}
#Home:hover {{ background: {tint('vine', 0.10)}; }}
#ResultBar {{ border: 1px solid {mix(c['pass_'], c['surface'], 0.45)}; border-radius: 10px;
              background: {mix(c['pass_'], c['surface'], 0.07)}; }}
#ResultBar[tone="bad"] {{ border-color: {mix(c['fail'], c['surface'], 0.55)};
                          background: {mix(c['fail'], c['surface'], 0.10)}; }}
#ResultBar QLabel {{ background: transparent; }}
#ResultBarMark {{ color: {c['pass_']}; font-weight: 800; }}
#ResultBarMark[tone="bad"] {{ color: {c['fail']}; }}
#ResultBarLeft {{ color: {c['warn']}; font-weight: 600; }}
#Sep {{ background: {c['line']}; max-height: 1px; min-height: 1px; }}

/* tabs */
#Tabs {{ border-bottom: 1px solid {c['line']}; }}
#Tab {{ background: transparent; border: 0; border-bottom: 2px solid transparent; padding: 8px 12px;
        color: {c['mute']}; font-weight: 700;
        border-radius: 0; margin-bottom: 5px; }}  /* square: the button radius curled the underline's ends */
#Tab:checked {{ color: {c['ink']}; border-bottom-color: {c['vine']}; }}
#Tab:hover:!checked {{ color: {c['ink']}; }}
#Tab:disabled {{ color: {c['faint']}; }}

/* buttons */
QPushButton {{ background: {c['surface']}; border: 1px solid {c['line2']}; border-radius: 10px; padding: 8px 16px;
               font-weight: 700; }}
QPushButton:hover {{ border-color: {c['vine']}; }}
QPushButton:focus {{ border: 2px solid {c['vine']}; }}
QPushButton:disabled {{ color: {c['faint']}; border-color: {c['line']}; }}
QPushButton[kind="primary"] {{ background: {c['vine']}; color: {c['vine_ink']}; border-color: {c['vine']};
                               padding: 12px 22px; font-size: 16px; border-radius: 12px; }}
QPushButton[kind="primary"]:hover {{ background: {mix(c['vine'], '#ffffff', 0.88)}; }}
QPushButton[kind="primary"]:focus {{ border: 2px solid {c['ink']}; }}
QPushButton[kind="primary"]:disabled {{ background: {tint('vine', 0.35)}; color: {tint('vine_ink', 0.7)};
                                        border-color: {tint('vine', 0.35)}; }}
QPushButton[kind="quiet"] {{ background: transparent; border-color: transparent; color: {c['mute']}; font-weight: 500; }}
QPushButton[kind="quiet"]:hover {{ color: {c['ink']}; border-color: {c['line']}; }}
QPushButton[kind="small"] {{ padding: 3px 10px; font-size: 12.5px; border-radius: 8px; }}

/* drop zone */
#Drop {{ background: {mix(c['surface2'], c['surface'], 0.6)}; border: 2px dashed {c['line2']}; border-radius: 14px; }}
#Drop[over="true"], #Drop:hover {{ border-color: {c['vine']}; background: {mix(c['vine'], c['surface2'], 0.07)}; }}
#DropBig {{ font-family: "{DISPLAY}"; font-weight: 700; font-size: 19px; }}

/* file card, key row, folder row */
#Row {{ background: {c['surface2']}; border: 1px solid {c['line']}; border-radius: 12px; }}
#Row[state="bad"] {{ background: {mix(c['fail'], c['surface'], 0.10)}; border-color: {mix(c['fail'], c['surface'], 0.55)}; }}
#FileName {{ font-weight: 700; }}
#ProblemTitle {{ color: {c['fail']}; font-weight: 700; }}
#Row[state="good"] {{ background: {mix(c['pass_'], c['surface'], 0.07)}; border-color: {mix(c['pass_'], c['surface'], 0.45)}; }}
#KeyIcon {{ background: {c['surface']}; border: 1px solid {c['line2']}; border-radius: 8px; }}
#KeyIcon[tone="good"] {{ border-color: {mix(c['pass_'], c['surface'], 0.55)}; }}

/* tags */
#Tag {{ font-size: 11.5px; padding: 2px 8px; border-radius: 10px; border: 1px solid {c['line2']}; color: {c['mute']}; }}
#Tag[tone="good"] {{ color: {c['pass_']}; border-color: {mix(c['pass_'], c['surface'], 0.45)};
                     background: {mix(c['pass_'], c['surface2'], 0.10)}; }}
#Tag[tone="lock"] {{ color: {c['vine']}; border-color: {mix(c['vine'], c['surface'], 0.45)}; }}
#Tag[tone="warn"] {{ color: {c['warn']}; border-color: {mix(c['warn'], c['surface'], 0.45)};
                     background: {mix(c['warn'], c['surface2'], 0.10)}; }}
#Tag[tone="bad"] {{ color: {c['fail']}; border-color: {mix(c['fail'], c['surface'], 0.45)};
                    background: {mix(c['fail'], c['surface2'], 0.10)}; }}
#MatchNote {{ color: {c['ink']}; font-size: 13px; }}

/* action cards */
#Action {{ background: {c['surface']}; border: 2px solid {c['line']}; border-radius: 12px; text-align: left; }}
#Action:hover {{ border-color: {c['line2']}; }}
#Action:focus {{ border-color: {c['vine']}; }}
#Action:checked {{ border-color: {c['vine']}; background: {tint('vine', 0.08)}; }}
#Action:disabled {{ background: {mix(c['surface'], c['bg'], 0.4)}; border-color: {mix(c['line'], c['bg'], 0.5)}; }}
#ActionTitle {{ font-family: "{DISPLAY}"; font-weight: 700; font-size: 16px; background: transparent; }}
#ActionBody {{ color: {c['mute']}; font-size: 13px; background: transparent; }}
#ActionWhy {{ color: {c['faint']}; font-size: 12px; background: transparent; }}
#ActionTitle[dim="true"], #ActionBody[dim="true"] {{ color: {c['faint']}; }}
#Suggested {{ color: {c['vine']}; font-size: 11px; font-weight: 700; letter-spacing: 1px; background: transparent; }}

/* progress pills */
#Pill {{ background: {c['surface2']}; border: 1px solid {c['line']}; border-radius: 16px; }}
#Pill[state="cur"] {{ border-color: {c['vine']}; }}
#Pill[state="ready"] {{ border-color: {c['vine']}; background: {mix(c['vine'], c['surface2'], 0.12)}; }}
#PillText {{ font-size: 13px; font-weight: 700; color: {c['faint']}; background: transparent; }}
#PillText[state="done"] {{ color: {c['mute']}; }}
#PillText[state="cur"], #PillText[state="ready"] {{ color: {c['ink']}; }}
#PillDot {{ border-radius: 11px; font-size: 12px; font-weight: 700; background: {c['surface']};
            border: 1px solid {c['line2']}; color: {c['faint']}; }}
#PillDot[state="done"] {{ background: {c['pass_']}; border-color: {c['pass_']}; color: {c['vine_ink']}; }}
#PillDot[state="cur"], #PillDot[state="ready"] {{ background: {c['vine']}; border-color: {c['vine']}; color: {c['vine_ink']}; }}

/* running */
QProgressBar {{ background: {c['surface2']}; border: 1px solid {c['line']}; border-radius: 6px; }}
QProgressBar::chunk {{ border-radius: 5px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                       stop:0 {c['vine_deep']}, stop:1 {c['vine']}); }}
#Steps {{ border: 1px solid {c['line']}; border-radius: 12px; background: {c['surface']}; }}
#StepRow {{ background: transparent; border-top: 1px solid {c['line']}; }}
#StepRow[first="true"] {{ border-top: 0; }}
#StepRow[state="now"] {{ background: {tint('vine', 0.06)}; }}
#StepRow[state="failed"] {{ background: {mix(c['fail'], c['surface'], 0.10)}; }}
#StepTitle {{ background: transparent; }}
#StepTitle[state="todo"], #StepTitle[state="skipped"] {{ color: {c['faint']}; }}
#StepDetail {{ font-family: "{MONO}"; font-size: 12.5px; color: {c['mute']}; background: transparent; }}

/* results */
#Verdict {{ border: 2px solid {c['line2']}; border-radius: 14px; background: {c['surface2']}; }}
#Verdict[kind="pass"] {{ border-color: {mix(c['pass_'], c['surface'], 0.6)}; background: {mix(c['pass_'], c['surface'], 0.10)}; }}
#Verdict[kind="warn"] {{ border-color: {mix(c['warn'], c['surface'], 0.6)}; background: {mix(c['warn'], c['surface'], 0.10)}; }}
#Verdict[kind="fail"] {{ border-color: {mix(c['fail'], c['surface'], 0.6)}; background: {mix(c['fail'], c['surface'], 0.10)}; }}
#Badge {{ border-radius: 16px; font-size: 28px; font-weight: 800; background: {c['line2']}; color: {c['ink']}; }}
#Badge[kind="pass"] {{ background: {c['pass_']}; color: {c['vine_ink']}; }}
#Badge[kind="warn"] {{ background: {c['warn']}; color: #241600; }}
#Badge[kind="fail"] {{ background: {c['fail']}; color: #ffffff; }}
#VerdictWord {{ font-family: "{DISPLAY}"; font-weight: 800; font-size: 30px; background: transparent; }}
#VerdictWord[kind="pass"] {{ color: {c['pass_']}; }}
#VerdictWord[kind="warn"] {{ color: {c['warn']}; }}
#VerdictWord[kind="fail"] {{ color: {c['fail']}; }}
#VerdictFile {{ font-family: "{MONO}"; font-size: 14px; font-weight: 700; color: {c['ink']}; background: transparent; }}
#Fact {{ border: 1px solid {c['line']}; border-radius: 12px; background: {c['surface2']}; }}
#FactValue {{ font-family: "{DISPLAY}"; font-weight: 800; font-size: 22px; background: transparent; }}
#FactValue[tone="pass"] {{ color: {c['pass_']}; }}
#FactValue[tone="warn"] {{ color: {c['warn']}; }}
#InfoCard {{ border: 1px solid {c['line']}; border-radius: 12px; background: {c['surface']}; }}
#InfoCard[tone="warn"] {{ border-color: {mix(c['warn'], c['surface'], 0.5)}; background: {mix(c['warn'], c['surface'], 0.10)}; }}
#InfoCard[tone="problem"] {{ border-color: {mix(c['fail'], c['surface'], 0.5)}; }}
#InfoCard QLabel {{ background: transparent; }}
#CardTitle {{ font-family: "{DISPLAY}"; font-weight: 700; font-size: 17px; }}
#CardTitle[tone="warn"] {{ color: {c['warn']}; }}
#CardTitle[tone="problem"] {{ color: {c['fail']}; }}
#MonoInk {{ font-family: "{MONO}"; font-size: 12.5px; }}
#Strong {{ font-weight: 700; }}
#Kept {{ color: {c['warn']}; }}
#Done {{ color: {c['pass_']}; font-weight: 700; }}
#Reason {{ color: {c['ink']}; background: transparent; }}
#Reason[tone="warn"] {{ color: {c['warn']}; }}
#Reason[tone="quiet"] {{ color: {c['mute']}; }}
#ReasonMark {{ font-weight: 800; color: {c['pass_']}; background: transparent; }}
#ReasonMark[tone="warn"] {{ color: {c['warn']}; }}
#ReasonMark[tone="bad"] {{ color: {c['fail']}; }}
#ReasonMark[tone="quiet"] {{ color: {c['faint']}; }}
#FixBox {{ border: 1px solid {mix(c['warn'], c['line'], 0.4)}; border-radius: 12px; background: {c['bg2']}; }}
#FixBox QLabel {{ background: transparent; }}
#Command {{ font-family: "{MONO}"; font-size: 12.5px; color: {c['ink']}; background: {c['surface2']};
            border: 1px solid {c['line']}; border-radius: 8px; padding: 8px 10px; }}
#StepNum {{ border: 2px solid {c['line2']}; border-radius: 15px; color: {c['mute']};
            font-family: "{DISPLAY}"; font-weight: 800; font-size: 14px; background: transparent; }}
#StepNum[state="now"] {{ border-color: {c['vine']}; color: {c['vine']}; }}
#StepNum[state="done"] {{ border-color: {c['pass_']}; background: {c['pass_']}; color: {c['vine_ink']}; }}
#StepTitle {{ font-family: "{DISPLAY}"; font-weight: 700; font-size: 16px; background: transparent; }}
#SectionTitle {{ font-family: "{DISPLAY}"; font-weight: 700; font-size: 16px; background: transparent; }}
#Needs {{ background: {c['warn']}; color: #241600; border-radius: 5px; padding: 1px 7px; font-size: 11px;
          font-weight: 700; letter-spacing: 1px; }}
#SmallStepNum {{ border-radius: 10px; background: {c['vine']}; color: {c['vine_ink']}; font-weight: 800;
                 font-size: 11.5px; }}
#SmallStepTitle {{ color: {c['mute']}; font-size: 12px; font-weight: 700; letter-spacing: 1.2px;
                   background: transparent; }}
#AgeToggle {{ background: transparent; border: 0; border-radius: 8px; padding: 6px 10px; color: {c['mute']};
              text-align: left; font-weight: 600; }}
#AgeToggle:hover, #AgeToggle:focus {{ color: {c['ink']}; background: {tint('vine', 0.10)}; }}
#Step {{ background: transparent; }}
#Report {{ border: 1px solid {c['line']}; border-radius: 12px; background: {c['surface2']}; }}
#BackLink {{ background: transparent; border: 0; border-radius: 6px; padding: 4px 8px 4px 24px; color: {c['vine']};
             font-weight: 700; text-align: left; }}
#BackLink:hover {{ color: {c['ink']}; }}
#BackLink:focus {{ background: {tint('vine', 0.18)}; }}
#Disclosure {{ background: transparent; border: 0; border-radius: 12px; text-align: left; padding: 12px 16px 12px 40px;
               color: {c['mute']}; font-weight: 600; }}
#Disclosure:hover, #Disclosure:checked {{ color: {c['ink']}; background: {tint('vine', 0.06)}; }}
#MoreBelow {{ border: 0; border-radius: 0; padding: 0 0 12px 0; text-align: center; font-weight: 700;
              color: {c['vine']}; background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
              stop:0 {alpha('surface', 0.0)}, stop:0.55 {alpha('surface', 0.92)}, stop:1 {c['surface']}); }}
#MoreBelow:hover {{ color: {c['ink']}; }}
#ReportText {{ font-family: "{MONO}"; font-size: 12px; color: {c['mute']}; background: transparent; border: 0; }}
QPushButton[kind="primary-small"] {{ background: {c['vine']}; color: {c['vine_ink']}; border-color: {c['vine']}; }}
QPushButton[kind="link"] {{ background: transparent; border: 0; padding: 0; color: {c['vine']};
                            text-decoration: underline; font-weight: 700; }}

/* settings + history */
#Seg {{ border: 1px solid {c['line']}; border-radius: 9px; background: transparent; }}
#SegButton {{ border: 0; border-left: 1px solid {c['line']}; border-radius: 0; background: transparent;
              color: {c['mute']}; padding: 8px 12px; font-size: 13px; font-weight: 500; }}
#SegButton[first="true"] {{ border-left: 0; border-top-left-radius: 8px; border-bottom-left-radius: 8px; }}
#SegButton[last="true"] {{ border-top-right-radius: 8px; border-bottom-right-radius: 8px; }}
#SegButton:hover {{ color: {c['ink']}; }}
#SegButton:checked {{ background: {c['vine']}; color: {c['vine_ink']}; font-weight: 700; }}
#SegButton:focus {{ border: 2px solid {c['ink']}; }}
#Seg[attention="true"] {{ border: 2px solid {c['vine']}; }}
#SegTitle {{ font-size: 13px; font-weight: 700; color: {c['ink']}; background: transparent; }}
#SegSub {{ font-size: 11.5px; color: {c['mute']}; background: transparent; }}
#SegTitle[on="true"], #SegSub[on="true"] {{ color: {c['vine_ink']}; }}
#Callout {{ background: {tint('vine', 0.08)}; border: 1px solid {mix(c['vine'], c['surface'], 0.45)}; border-radius: 14px;
            padding: 5px 12px; font-size: 13px; }}
#JobGroup {{ background: {c['bg2']}; border: 1px solid {c['line']}; border-radius: 14px; }}
#JobGroup QLabel {{ background: transparent; }}
#JobGroupTitle {{ font-family: "{DISPLAY}"; font-weight: 700; font-size: 15px; }}
#Job {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 12px; text-align: left; }}
#Job:hover {{ border-color: {c['vine']}; }}
#Job:focus {{ border: 2px solid {c['vine']}; }}
#JobTitle {{ font-family: "{DISPLAY}"; font-weight: 700; font-size: 16px; background: transparent; }}
#JobBody {{ color: {c['mute']}; font-size: 13px; background: transparent; }}
#JobGo {{ color: {c['vine']}; font-weight: 800; font-size: 20px; background: transparent; }}
#Help {{ color: {c['mute']}; font-size: 13px; background: transparent; }}
#Help[tone="warn"] {{ color: {c['warn']}; }}
#LastVerified {{ border: 1px solid {c['line']}; border-radius: 14px; background: {c['surface2']}; }}
#LastVerified QLabel {{ background: transparent; }}
#Big {{ font-family: "{DISPLAY}"; font-weight: 800; font-size: 30px; }}
QTableWidget {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 12px;
                gridline-color: transparent; font-size: 13.5px; }}
QTableWidget::item {{ padding: 8px 10px; border-bottom: 1px solid {c['line']}; }}
QTableWidget::item:selected {{ background: {tint('vine', 0.12)}; color: {c['ink']}; }}
QHeaderView::section {{ background: {c['surface2']}; color: {c['mute']}; border: 0; border-bottom: 1px solid {c['line']};
                        padding: 8px 10px; font-size: 11px; font-weight: 700; }}
#Check {{ border: 2px solid {c['line2']}; border-radius: 12px; background: transparent; }}
#Check[tone="ok"] {{ border-color: {mix(c['pass_'], c['surface'], 0.6)}; background: {mix(c['pass_'], c['surface'], 0.10)}; }}
#Check[tone="bad"] {{ border-color: {mix(c['fail'], c['surface'], 0.6)}; background: {mix(c['fail'], c['surface'], 0.10)}; }}
#Check QLabel {{ background: transparent; }}
#CheckWord {{ font-family: "{DISPLAY}"; font-weight: 800; font-size: 18px; }}
#CheckWord[tone="ok"] {{ color: {c['pass_']}; }}
#CheckWord[tone="bad"] {{ color: {c['fail']}; }}
QPushButton[kind="danger"] {{ background: {c['fail']}; border-color: {c['fail']}; color: #ffffff; }}

#Placeholder {{ color: {c['mute']}; }}

/* keyboard focus - last so it wins; buttons only take focus from Tab (a11y.py), so this is never a mouse leftover */
#Tab:focus {{ color: {c['ink']}; background: {tint('vine', 0.14)}; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QPushButton[kind="quiet"]:focus {{ color: {c['ink']}; border: 2px solid {c['vine']}; }}
QPushButton[kind="link"]:focus {{ background: {tint('vine', 0.18)}; }}
QPushButton[kind="primary-small"]:focus, QPushButton[kind="danger"]:focus {{ border: 2px solid {c['ink']}; }}
#Action:focus, #Action:checked:focus {{ border-color: {c['ink']}; }}
"""
