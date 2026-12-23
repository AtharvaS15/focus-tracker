"""Colours and styles. Light and dark are separate validated sets, and every
category colour always appears next to its name."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

LIGHT = dict(plane="#f6f6f7", surface="#ffffff", ink="#191919", dim="#5f5f63", line="#e2e2e5",
             axis="#c2c2c2", accent="#1b64be", accent_ink="#ffffff", soft="#e9f1fb", hover="#f0f0f2",
             warn_bg="#fdf3dc", danger="#b3261e", good="#0a7d1c",
             focus="#257de0", studying="#84b9f3", phone="#f47230", away="#6a4ce2",
             other="#f2a600", unresolved="#8b8b90")
LIGHT["break"], LIGHT["conversation"] = "#00b894", "#ee7fac"
DARK = dict(plane="#121213", surface="#1c1c1e", ink="#efefef", dim="#a6a6ab", line="#343437",
            axis="#474747", accent="#6aabf1", accent_ink="#0b1420", soft="#1d2c3f", hover="#2a2a2d",
            warn_bg="#3a2f16", danger="#ff8a80", good="#53c556",
            focus="#338ced", studying="#1f5c9e", phone="#e76624", away="#9887ef",
            other="#d28e05", unresolved="#8b8b90")
DARK["break"], DARK["conversation"] = "#00a888", "#e24d8b"

ASSETS = (Path(__file__).parent / "assets").as_posix()
_current = LIGHT


def c(name: str) -> QColor:
    return QColor(_current[name])


def apply(app: QApplication, dark: bool | None = None) -> None:
    global _current
    if dark is None:
        dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    _current = t = DARK if dark else LIGHT
    p, R = QPalette(), QPalette.ColorRole
    for role, name in ((R.Window, "plane"), (R.Base, "surface"), (R.AlternateBase, "plane"),
                       (R.Button, "surface"), (R.WindowText, "ink"), (R.Text, "ink"),
                       (R.ButtonText, "ink"), (R.ToolTipBase, "surface"), (R.ToolTipText, "ink"),
                       (R.Highlight, "accent"), (R.HighlightedText, "accent_ink"),
                       (R.PlaceholderText, "dim"), (R.Accent, "accent")):
        p.setColor(role, QColor(t[name]))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(t["axis"]))
    app.setPalette(p)
    app.setStyleSheet("""
* {{ font-size: 13px; }}
QToolTip {{ background: {surface}; color: {ink}; border: 1px solid {line}; padding: 4px; }}
QLabel {{ background: transparent; }}
QLabel[role="title"] {{ font-size: 22px; font-weight: 600; }}
QLabel[role="heading"] {{ font-size: 14px; font-weight: 600; }}
QLabel[role="dim"] {{ color: {dim}; }}
QLabel[role="hero"] {{ font-size: 44px; font-weight: 600; }}
QLabel[role="value"] {{ font-size: 20px; font-weight: 600; }}
QLabel[role="clock"] {{ font-size: 34px; font-weight: 600; }}
QLabel[role="clock2"] {{ font-size: 17px; font-weight: 500; }}
QFrame[role="card"] {{ background: {surface}; border: 1px solid {line}; border-radius: 10px; }}
QFrame[role="notice"] {{ background: {warn_bg}; border: none; border-radius: 10px; }}
QFrame[role="prompt"] {{ background: {soft}; border: none; border-radius: 10px; }}
QPushButton {{ background: {surface}; color: {ink}; border: 1px solid {axis}; border-radius: 7px;
  padding: 6px 13px; min-height: 17px; }}
QPushButton:hover {{ background: {hover}; }}
QPushButton:pressed {{ background: {line}; }}
QPushButton:focus {{ border: 2px solid {accent}; padding: 5px 12px; }}
QPushButton:disabled {{ color: {axis}; border-color: {line}; }}
QPushButton[role="primary"] {{ background: {accent}; color: {accent_ink}; border: 1px solid {accent};
  font-weight: 600; }}
QPushButton[role="primary"]:hover {{ background: {focus}; }}
QPushButton[role="primary"]:focus {{ border: 2px solid {ink}; }}
QPushButton[role="primary"]:disabled {{ background: {line}; color: {dim}; border-color: {line}; }}
QPushButton[role="danger"] {{ color: {danger}; }}
QPushButton[role="link"] {{ background: transparent; border: 1px solid transparent; color: {accent};
  padding: 4px 6px; }}
QPushButton[role="link"]:hover {{ background: {hover}; }}
QPushButton[role="link"]:focus {{ border: 1px solid {accent}; }}
QPushButton[role="chip"] {{ padding: 4px 6px; border-color: {line}; }}
QPushButton[role="chip"]:focus {{ border: 2px solid {accent}; padding: 3px 5px; }}
QPushButton:checked {{ background: {soft}; border: 1px solid {accent}; }}
QPushButton[role="mode"] {{ text-align: left; padding: 12px 14px; border-radius: 10px; }}
QPushButton[role="mode"]:checked {{ background: {soft}; border: 2px solid {accent}; padding: 11px 13px; }}
QPushButton[role="mode"]:focus {{ border: 2px solid {accent}; padding: 11px 13px; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateTimeEdit {{ background: {surface}; color: {ink};
  border: 1px solid {axis}; border-radius: 7px; padding: 5px 8px; min-height: 18px;
  selection-background-color: {accent}; selection-color: {accent_ink}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QDateTimeEdit:focus {{
  border: 2px solid {accent}; padding: 4px 7px; }}
QComboBox QAbstractItemView {{ background: {surface}; color: {ink}; border: 1px solid {line};
  selection-background-color: {accent}; selection-color: {accent_ink}; }}
QComboBox {{ padding-right: 24px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url("{assets}/down.svg"); width: 10px; height: 6px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ border: none; background: transparent; width: 20px; }}
QAbstractSpinBox::up-arrow {{ image: url("{assets}/up.svg"); width: 10px; height: 6px; }}
QAbstractSpinBox::down-arrow {{ image: url("{assets}/down.svg"); width: 10px; height: 6px; }}
QTableWidget {{ background: {surface}; border: none; gridline-color: {line}; outline: none; }}
QTableWidget::item {{ padding: 5px 8px; border-bottom: 1px solid {line}; }}
QTableWidget::item:selected {{ background: {soft}; color: {ink}; }}
QHeaderView::section {{ background: {surface}; color: {dim}; border: none;
  border-bottom: 1px solid {line}; padding: 5px 8px; }}
QProgressBar {{ background: {line}; border: none; border-radius: 2px; max-height: 4px; }}
QProgressBar::chunk {{ background: {focus}; border-radius: 2px; }}
QScrollArea, QScrollArea > QWidget > QWidget[role="page"] {{ background: transparent; border: none; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {dim}; border-radius: 4px; background: {surface}; }}
QCheckBox::indicator:checked {{ background: #2370cd; border-color: #2370cd; image: url("{assets}/check.svg"); }}
QCheckBox::indicator:focus {{ border: 2px solid {accent}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {axis}; border-radius: 3px; min-height: 32px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
""".format(assets=ASSETS, **t))
