"""One look: a stopwatch on pure black. White is for what matters, greys for the rest.
Colour is kept for the score and for the kinds of interruption, always beside their name."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

COLORS = dict(plane="#000000", surface="#000000", raised="#1c1c1e", ink="#ffffff", dim="#98989d",
              faint="#6c6c70", line="#2c2c2e", axis="#48484a", accent="#ffffff", accent_ink="#000000",
              hover="#1c1c1e", danger="#ff6961",
              # the score
              low="#ff453a", mid="#ffd60a", high="#30d158",
              # state of a check or a camera
              good="#30d158", warn="#ffd60a",
              # time, by kind
              focus="#e5e5ea", studying="#aeaeb2", unresolved="#8e8e93", phone="#e76624",
              away="#4c8dff", conversation="#b06be0", other="#c79200")
COLORS["break"] = "#48484a"

ASSETS = (Path(__file__).parent / "assets").as_posix()


def c(name: str) -> QColor:
    return QColor(COLORS[name])


def apply(app: QApplication, dark: bool | None = None) -> None:
    """The look is the same whatever the system appearance, so `dark` changes nothing."""
    t = COLORS
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)       # title bars and system dialogs
    p, R = QPalette(), QPalette.ColorRole
    for role, name in ((R.Window, "plane"), (R.Base, "surface"), (R.AlternateBase, "plane"),
                       (R.Button, "surface"), (R.WindowText, "ink"), (R.Text, "ink"),
                       (R.ButtonText, "ink"), (R.ToolTipBase, "raised"), (R.ToolTipText, "ink"),
                       (R.Highlight, "axis"), (R.HighlightedText, "ink"),
                       (R.PlaceholderText, "faint"), (R.Accent, "accent")):
        p.setColor(role, QColor(t[name]))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(t["axis"]))
    app.setPalette(p)
    style = """
* {{ font-size: 13px; }}
QMainWindow, QDialog, QMessageBox {{ background: {plane}; }}
QToolTip {{ background: {raised}; color: {ink}; border: 1px solid {axis}; padding: 4px 6px; }}
QLabel {{ background: transparent; }}
QLabel[role="title"] {{ font-size: 26px; font-weight: 700; }}
QLabel[role="heading"] {{ font-size: 13px; font-weight: 600; }}
QLabel[role="dim"] {{ color: {dim}; }}
QLabel[role="small"] {{ color: {dim}; font-size: 11px; }}
QLabel[role="hero"] {{ font-size: 60px; font-weight: 700; }}
QLabel[role="value"] {{ font-size: 20px; font-weight: 600; }}
QLabel[role="clock2"] {{ font-size: 17px; font-weight: 500; }}
QFrame[role="rule"] {{ background: {line}; border: none; }}
QFrame[role="plain"] {{ background: transparent; border: none; }}
QPushButton {{ background: transparent; color: {ink}; border: 1px solid {faint}; border-radius: 15px;
  padding: 6px 16px; min-height: 16px; }}
QPushButton:hover {{ background: {hover}; border-color: {ink}; }}
QPushButton:pressed {{ background: {line}; }}
QPushButton:focus {{ border: 2px solid {ink}; padding: 5px 15px; }}
QPushButton:disabled {{ color: {axis}; border-color: {line}; }}
QPushButton[role="primary"] {{ background: {ink}; color: {accent_ink}; border: 1px solid {ink};
  font-weight: 600; }}
QPushButton[role="primary"]:hover {{ background: #d9d9de; border-color: #d9d9de; }}
QPushButton[role="primary"]:focus {{ border: 2px solid {dim}; }}
QPushButton[role="primary"]:disabled {{ background: {line}; color: {faint}; border-color: {line}; }}
QPushButton[role="control"] {{ border: none; padding: 0; min-height: 0; min-width: 0; }}
QPushButton[role="danger"] {{ color: {danger}; border-color: transparent; padding: 6px 8px; }}
QPushButton[role="danger"]:focus {{ border: 1px solid {danger}; padding: 6px 8px; }}
QPushButton[role="danger"]:disabled {{ color: {axis}; }}
QPushButton[role="link"] {{ border: 1px solid transparent; color: {dim}; padding: 4px 8px; border-radius: 12px; }}
QPushButton[role="tiny"] {{ border: none; color: {dim}; padding: 4px 2px; font-size: 11px; }}
QPushButton[role="tiny"]:hover, QPushButton[role="tiny"]:focus {{ border: none; padding: 4px 2px; color: {ink}; background: transparent; text-decoration: underline; }}
QPushButton[role="link"]:hover {{ color: {ink}; background: transparent; }}
QPushButton[role="link"]:focus {{ border: 1px solid {faint}; color: {ink}; }}
QPushButton[role="chip"] {{ padding: 4px 6px; border-color: {axis}; border-radius: 13px; font-size: 12px; }}
QPushButton[role="chip"]:hover {{ border-color: {ink}; }}
QPushButton[role="chip"]:focus {{ border: 1px solid {ink}; }}
QPushButton:checked {{ background: {line}; border: 1px solid {ink}; }}
QPushButton[role="mode"] {{ text-align: left; padding: 12px 16px; border-radius: 10px; border-color: {line}; color: {dim}; }}
QPushButton[role="mode"]:hover {{ border-color: {faint}; background: transparent; }}
QPushButton[role="mode"]:checked {{ background: transparent; border: 1px solid {ink}; color: {ink}; }}
QPushButton[role="mode"]:focus {{ border: 2px solid {ink}; padding: 11px 15px; }}
QPushButton[role="fold"] {{ text-align: left; border: none; border-radius: 4px; padding: 8px 0; font-size: 14px; font-weight: 600; }}
QPushButton[role="fold"]:hover, QPushButton[role="fold"]:checked {{ background: transparent; border: none; }}
QPushButton[role="fold"]:focus {{ border: none; padding: 8px 0; text-decoration: underline; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateTimeEdit {{ background: {surface}; color: {ink};
  border: 1px solid {axis}; border-radius: 7px; padding: 5px 8px; min-height: 18px;
  selection-background-color: {axis}; selection-color: {ink}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QDateTimeEdit:focus {{ border: 1px solid {ink}; }}
QLineEdit[role="goal"] {{ border: none; border-bottom: 1px solid {axis}; border-radius: 0; font-size: 24px;
  font-weight: 600; padding: 8px 0; min-height: 32px; }}
QLineEdit[role="goal"]:focus {{ border: none; border-bottom: 1px solid {ink}; }}
QComboBox QAbstractItemView {{ background: {raised}; color: {ink}; border: 1px solid {axis};
  selection-background-color: {axis}; selection-color: {ink}; }}
QComboBox {{ padding-right: 24px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url("{assets}/down.svg"); width: 10px; height: 6px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ border: none; background: transparent; width: 20px; }}
QAbstractSpinBox::up-arrow {{ image: url("{assets}/up.svg"); width: 10px; height: 6px; }}
QAbstractSpinBox::down-arrow {{ image: url("{assets}/down.svg"); width: 10px; height: 6px; }}
QTableWidget {{ background: {surface}; border: none; outline: none; }}
QTableWidget::item {{ padding: 7px 10px 7px 0; border-bottom: 1px solid {line}; }}
QTableWidget::item:selected {{ background: {raised}; color: {ink}; }}
QHeaderView {{ background: {surface}; }}
QHeaderView::section {{ background: {surface}; color: {dim}; border: none; font-size: 11px;
  border-bottom: 1px solid {axis}; padding: 5px 10px 5px 3px; }}
QProgressBar {{ background: {line}; border: none; border-radius: 1px; max-height: 4px; }}
QProgressBar::chunk {{ background: {ink}; border-radius: 1px; }}
QScrollArea, QScrollArea > QWidget > QWidget[role="page"] {{ background: transparent; border: none; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {faint}; border-radius: 4px; background: {surface}; }}
QCheckBox::indicator:hover {{ border-color: {ink}; }}
QCheckBox::indicator:checked {{ background: {ink}; border-color: {ink}; image: url("{assets}/check.svg"); }}
QCheckBox::indicator:focus {{ border: 2px solid {dim}; }}
QMenu {{ background: {raised}; border: 1px solid {axis}; padding: 4px; }}
QMenu::item {{ padding: 5px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: {axis}; }}
QMenu::separator {{ height: 1px; background: {axis}; margin: 4px 8px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {axis}; border-radius: 3px; min-height: 32px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
""".format(assets=ASSETS, **t)
    if app.styleSheet() != style:                               # setting it styles every widget again
        app.setStyleSheet(style)
