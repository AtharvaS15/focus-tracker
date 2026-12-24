"""Shared building blocks and the painted widgets."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import radians, sin

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QToolTip, QVBoxLayout, QWidget)

from ..accounting import segments
from ..model import LABELS, US, Session, fmt_clock, fmt_dur, fmt_pct
from . import theme

NAMES = {"focus": "Focused", **LABELS, "studying": "Restored as studying",
         "unresolved": "Needs review", "break": "Planned break", "phone": "Phone distraction"}


def label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    if role in ("clock2", "value", "hero"):
        w.setFont(tabular(w.font()))
    return w


def tabular(font: QFont) -> QFont:
    """The same font with digits of equal width."""
    font = QFont(font)
    font.setFeature(QFont.Tag("tnum"), 1)
    return font


def rule() -> QFrame:
    """A hairline between sections."""
    f = QFrame()
    f.setProperty("role", "rule")
    f.setFixedHeight(1)
    return f


def button(text: str, slot=None, role: str = "", hint: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setAutoDefault(False)
    if role:
        b.setProperty("role", role)
    if hint:
        b.setToolTip(hint)
        b.setAccessibleDescription(hint)
    if slot:
        b.clicked.connect(lambda *_: slot())
    return b


def row(*items, spacing: int = 8) -> QHBoxLayout:
    """Lay out widgets in a line; None is a stretch."""
    box = QHBoxLayout()
    box.setSpacing(spacing)
    for w in items:
        if w is None:
            box.addStretch(1)
        elif isinstance(w, QWidget):
            box.addWidget(w)
        else:
            box.addLayout(w)
    return box


def section(title: str = "", spacing: int = 10) -> tuple[QFrame, QVBoxLayout]:
    """A part of a page: a hairline, perhaps a heading, and room to breathe."""
    f = QFrame()
    f.setProperty("role", "plain")
    box = QVBoxLayout(f)
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(spacing)
    box.addWidget(rule())
    box.addSpacing(6)
    if title:
        box.addWidget(label(title, "heading"))
    return f, box


def local(session: Session, us: int) -> datetime:
    return datetime.fromtimestamp((session.started_at + us) / US)


def hhmm(session: Session, us: int, seconds: bool = False) -> str:
    return local(session, us).strftime("%H:%M:%S" if seconds else "%H:%M")


def swatch_brush(name: str) -> QBrush:
    return QBrush(theme.c(name))


def paint_block(p: QPainter, rect: QRectF, name: str, radius: float = 3) -> None:
    path = QPainterPath()
    r = min(radius, rect.width() / 2)
    path.addRoundedRect(rect, r, r)
    p.fillPath(path, swatch_brush(name))
    if name == "unresolved":              # texture as well as grey: this one needs attention
        p.save()
        p.setClipPath(path)
        p.setPen(QPen(theme.c("surface"), 2.5))
        x = rect.left() - rect.height()
        while x < rect.right():
            p.drawLine(QPointF(x, rect.bottom()), QPointF(x + rect.height(), rect.top()))
            x += 5
        p.restore()


class Swatch(QWidget):
    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.setFixedSize(14, 14)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_block(p, QRectF(1, 1, 12, 12), self.name)


ICONS = {                                 # strokes on a 20 by 20 grid; "fill:" shapes are filled
    "down": [[(5, 8), (10, 13), (15, 8)]],
    "up": [[(5, 12), (10, 7), (15, 12)]],
    "compact": [[(16, 4), (11, 9)], [(11, 5), (11, 9), (15, 9)], [(4, 16), (9, 11)], [(5, 11), (9, 11), (9, 15)]],
    "expand": [[(11.5, 8.5), (16, 4)], [(12, 4), (16, 4), (16, 8)], [(8.5, 11.5), (4, 16)], [(4, 12), (4, 16), (8, 16)]],
    "full": [[(4, 8), (4, 4), (8, 4)], [(12, 4), (16, 4), (16, 8)], [(16, 12), (16, 16), (12, 16)], [(8, 16), (4, 16), (4, 12)]],
    "pin": [[(7, 4), (13, 4)], [(8, 4), (8, 9), (5.5, 12), (14.5, 12), (12, 9), (12, 4)], [(10, 12), (10, 17)]],
    "pause": [[(7.5, 5), (7.5, 15)], [(12.5, 5), (12.5, 15)]],
    "play": [[(7, 4.5), (15, 10), (7, 15.5), (7, 4.5)]],
    "stop": [[(5.5, 5.5), (14.5, 5.5), (14.5, 14.5), (5.5, 14.5), (5.5, 5.5)]],
}


def paint_icon(p: QPainter, name: str, rect: QRectF, color: QColor, width: float = 1.6) -> None:
    p.save()
    side = min(rect.width(), rect.height())
    p.translate(rect.center().x() - side / 2, rect.center().y() - side / 2)
    p.scale(side / 20, side / 20)
    p.setPen(QPen(color, width * 20 / side, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(color if name in ("play", "stop") else Qt.BrushStyle.NoBrush)
    for line in ICONS[name]:
        p.drawPolyline([QPointF(*xy) for xy in line]) if name not in ("play", "stop") else p.drawPolygon(
            [QPointF(*xy) for xy in line])
    p.restore()


class KeyFocus:
    """For painted buttons: a focus ring only for those who move with the keyboard."""
    ring = False

    def focusInEvent(self, event) -> None:
        R = Qt.FocusReason
        self.ring = event.reason() in (R.TabFocusReason, R.BacktabFocusReason)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        self.ring = False
        super().focusOutEvent(event)


class IconButton(KeyFocus, QAbstractButton):
    """A quiet icon that turns white under the pointer."""
    def __init__(self, icon: str, name: str, hint: str = "", slot=None, size: int = 28, color: str = "dim"):
        super().__init__()
        self.icon_name, self.color = icon, color
        self.setAccessibleName(name)
        self.setToolTip(hint or name)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        if slot:
            self.clicked.connect(lambda *_: slot())

    def show_icon(self, icon: str, name: str, hint: str) -> None:
        if icon != self.icon_name or name != self.accessibleName():
            self.icon_name = icon
            self.setAccessibleName(name)
            self.setToolTip(hint)
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bright = self.underMouse() or self.isDown() or self.isChecked() or self.ring
        if self.ring:
            p.setPen(QPen(theme.c("faint"), 1)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), 7, 7)
        inset = self.width() * .16
        paint_icon(p, self.icon_name, QRectF(self.rect()).adjusted(inset, inset, -inset, -inset),
                   theme.c("ink" if bright else self.color))


class ControlButton(KeyFocus, QPushButton):
    """Pause and Finish: words in the large timer, round icon buttons in the compact one."""
    def __init__(self, text: str, slot, primary: bool, icons: dict[str, str], hint: str = ""):
        super().__init__(text)
        self.primary, self.icons, self.small = primary, icons, False
        self.setProperty("role", "control")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAutoDefault(False)
        self.setToolTip(hint)
        self.setAccessibleDescription(hint)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.clicked.connect(lambda *_: slot())
        self.set_small(False)

    def set_small(self, on: bool) -> None:
        self.small = on
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(26, 26) if self.small else QSize(132, 40)

    minimumSizeHint = sizeHint

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hot = self.underMouse() and self.isEnabled()
        ink = theme.c("ink" if self.isEnabled() else "axis")
        if self.primary:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#d9d9de") if hot or self.isDown() else ink)
        else:
            p.setPen(QPen(ink if hot or not self.small else theme.c("dim"), 1.2))
            p.setBrush(theme.c("hover") if hot else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        if self.ring and self.isEnabled():
            p.setPen(QPen(theme.c("plane" if self.primary else "ink"), 1.2)); p.setBrush(Qt.BrushStyle.NoBrush)
            q = r.adjusted(2.5, 2.5, -2.5, -2.5)
            p.drawRoundedRect(q, q.height() / 2, q.height() / 2)
        color = theme.c("accent_ink") if self.primary else ink
        if self.small:
            paint_icon(p, self.icons.get(self.text(), "stop"), QRectF(self.rect()).adjusted(6, 6, -6, -6), color, 1.8)
            return
        font = QFont(self.font())
        font.setPixelSize(15)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font); p.setPen(color)
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


class Stopwatch(QWidget):
    """The time in numerals as large as fit. Every digit has a place of its own, and there
    are always two digits for hours, so nothing moves between 0 seconds and 99 hours.
    Only the digits that changed are painted again."""
    laid_out = Signal(float, float)       # width of the numerals, and their size
    TENTH = 0.5                           # size of the tenths against the rest
    GAP = 0.42                            # width of a colon against a digit

    def __init__(self):
        super().__init__()
        self.us, self.shown, self.with_tenths = 0, "00:00:00.0", True
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(120, 26)
        self.setAccessibleName("Focused time")
        font = self._font(1000)
        m = QFontMetricsF(font)
        self._digit = max(m.horizontalAdvance(d) for d in "0123456789") / 1000      # per pixel of size
        self._cap = m.tightBoundingRect("0").height() / 1000
        self._cells: list[QRectF] = []

    def _font(self, size: float) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(1, round(size)))
        font.setWeight(QFont.Weight.Bold)
        font.setFeature(QFont.Tag("tnum"), 1)
        return font

    def text(self) -> str:
        """Hours, minutes and seconds, as elsewhere in the app."""
        return fmt_clock(self.us)

    def set_time(self, us: int) -> None:
        us = max(0, us)
        self.us = us
        h, rest = divmod(us // 100_000, 36_000)
        new = f"{h:02d}:{rest // 600:02d}:{rest // 10 % 60:02d}" + (f".{rest % 10}" if self.with_tenths else "")
        old, self.shown = self.shown, new
        if len(old) != len(new):
            self._lay_out()
            self.update()
        elif old != new:
            for cell, a, b in zip(self._cells, old, new):
                if a != b:
                    self.update(cell.toAlignedRect().adjusted(-1, -1, 1, 1))

    def set_tenths(self, on: bool) -> None:
        if on != self.with_tenths:
            self.with_tenths = on
            self.set_time(self.us)

    def _widths(self) -> list[float]:
        whole, _, tenth = self.shown.partition(".")
        out = [self.GAP if ch == ":" else 1.0 for ch in whole]
        return out + [self.GAP * self.TENTH, self.TENTH] if tenth else out

    def size_for(self, width: float, height: float) -> float:
        return min(width / (sum(self._widths()) * self._digit), height / self._cap)

    def _lay_out(self) -> None:
        self._size = size = self.size_for(self.width(), self.height() - 4)
        widths = [w * self._digit * size for w in self._widths()]
        x, tall = (self.width() - sum(widths)) / 2, self._cap * size
        top = (self.height() - tall) / 2
        self._base = top + tall
        self._big, self._small = self._font(size), self._font(size * self.TENTH)
        self._cells = []
        for w in widths:
            self._cells.append(QRectF(x, top - 2, w, tall + 4))
            x += w
        self.laid_out.emit(sum(widths), size)

    def resizeEvent(self, _):
        self._lay_out()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setPen(theme.c("ink"))
        whole, dirty = len(self.shown.partition(".")[0]), QRectF(event.rect())
        for i, (cell, ch) in enumerate(zip(self._cells, self.shown)):
            if not cell.intersects(dirty):
                continue
            font = self._big if i < whole else self._small
            p.setFont(font)
            w = QFontMetricsF(font).horizontalAdvance(ch)
            lift = 0.09 * self._size if ch == ":" else 0         # a colon belongs in the middle of the digits
            p.drawText(QPointF(cell.center().x() - w / 2, self._base - lift), ch)


class Score(KeyFocus, QAbstractButton):
    """The percentage. Its colour changes gradually, and only when the band changes."""
    COLOR = {"neutral": "ink", "low": "low", "mid": "mid", "high": "high"}

    def __init__(self, size: int = 17, clickable: bool = True):
        super().__init__()
        self.band, self.color, self.pixels = "neutral", theme.c("ink"), size
        self.setText("–")
        self.setEnabled(clickable)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus if clickable else Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fade = QVariantAnimation(self)
        self.fade.setDuration(450)
        self.fade.valueChanged.connect(self._tint)

    def set_pixels(self, size: int) -> None:
        self.pixels = size
        self.updateGeometry()
        self.update()

    def show_score(self, text: str, band: str) -> None:
        if text != self.text():
            wider = len(text) != len(self.text())
            self.setText(text)
            self.setAccessibleName(f"Score {text}")
            if wider:
                self.updateGeometry()
        if band != self.band:
            self.band = band
            goal = theme.c(self.COLOR[band])
            self.fade.stop()
            if self.isVisible():
                self.fade.setStartValue(self.color)
                self.fade.setEndValue(goal)
                self.fade.start()
            else:
                self._tint(goal)

    def _tint(self, color) -> None:
        self.color = QColor(color)
        self.update()

    def _font(self) -> QFont:
        font = tabular(self.font())
        font.setPixelSize(self.pixels)
        font.setWeight(QFont.Weight.Bold if self.pixels > 30 else QFont.Weight.DemiBold)
        return font

    def sizeHint(self) -> QSize:
        m = QFontMetricsF(self._font())
        return QSize(round(m.horizontalAdvance(self.text())) + 4, round(m.height()))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setFont(self._font()); p.setPen(self.color)
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
        if self.ring:
            y = self.height() - 1.0
            p.setPen(QPen(theme.c("dim"), 1)); p.drawLine(QPointF(2, y), QPointF(self.width() - 2, y))


class Dot(QWidget):
    """Status mark: filled circle, two bars for a pause, ring for off."""
    def __init__(self):
        super().__init__()
        self.kind, self.color = "off", "dim"
        self.setFixedSize(10, 10)

    def show_as(self, kind: str, color: str) -> None:
        if (kind, color) != (self.kind, self.color):
            self.kind, self.color = kind, color
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = theme.c(self.color)
        if self.kind == "on":
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(color)
            p.drawEllipse(QRectF(1.5, 1.5, 7, 7))
        elif self.kind == "pause":
            p.fillRect(QRectF(2, 1, 2, 8), color); p.fillRect(QRectF(6, 1, 2, 8), color)
        else:
            p.setPen(QPen(color, 1.3)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(2, 2, 6, 6))


class TimelineBar(QWidget):
    """The session as one bar. Hover for details, click or use arrows to select."""
    selected = Signal(str)

    def __init__(self):
        super().__init__()
        self.session, self.parts, self.current = None, [], None
        self.setFixedHeight(62)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Session timeline")
        self.setAccessibleDescription("Left and right arrows move between interruptions")

    def show_session(self, session: Session, events, current: str | None) -> None:
        self.session, self.current = session, current
        self.parts = segments(session.elapsed, events)
        self.update()

    def _x(self, us: int) -> float:
        return 2 + (self.width() - 4) * us / max(1, self.session.elapsed)

    def _at(self, x: float):
        hits = [(a, b, n, iv) for a, b, n, iv in self.parts if self._x(a) <= x <= self._x(b)]
        near = [(a, b, n, iv) for a, b, n, iv in self.parts
                if iv and self._x(a) - 4 <= x <= self._x(b) + 4]     # thin marks, wide targets
        return (near or hits or [None])[0]

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.session or not self.session.elapsed:
            p.setPen(theme.c("dim"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No time recorded")
            return
        for a, b, name, iv in self.parts:
            x0, x1 = self._x(a), self._x(b)
            gap = 1 if x1 - x0 > 4 else 0
            paint_block(p, QRectF(x0 + gap, 8, max(1.5, x1 - x0 - 2 * gap), 24), name, 2)
            if iv and iv.id == self.current:
                p.setPen(QPen(theme.c("ink"), 2)); p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(x0 - 2, 4, max(5, x1 - x0 + 4), 32), 5, 5)
        if self.hasFocus():
            p.setPen(QPen(theme.c("accent"), 1.5)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -22), 6, 6)
        p.setPen(theme.c("dim"))
        for x, us, align in self._ticks():
            p.drawText(QRectF(x - 40, 42, 80, 18), align, hhmm(self.session, us))

    def _ticks(self):
        A, s = Qt.AlignmentFlag, self.session
        yield 42, 0, A.AlignLeft
        step = next((m for m in (1, 2, 5, 10, 15, 30, 60, 120, 180, 360, 720, 1440)
                     if s.elapsed / (m * 60 * US) <= 8), 2880) * 60 * US
        offset = datetime.fromtimestamp(s.started_at / US).astimezone().utcoffset()
        first = s.started_at + int(offset.total_seconds()) * US
        t = step - first % step
        while t < s.elapsed:
            if 90 < self._x(t) < self.width() - 90:
                yield self._x(t), t, A.AlignHCenter
            t += step
        yield self.width() - 42, s.elapsed, A.AlignRight

    def mouseMoveEvent(self, e):
        hit = self._at(e.position().x()) if self.session else None
        if not hit:
            return QToolTip.hideText()
        a, b, name, iv = hit
        text = f"{NAMES[name]}\n{hhmm(self.session, a, True)} – {hhmm(self.session, b, True)}  ({fmt_dur(b - a)})"
        if iv:
            text += f"\n{iv.describe()}" + (f"\n{iv.note}" if iv.note else "")
        QToolTip.showText(e.globalPosition().toPoint(), text, self)

    def mousePressEvent(self, e):
        hit = self._at(e.position().x()) if self.session else None
        if hit and hit[3]:
            self.selected.emit(hit[3].id)

    def keyPressEvent(self, e):
        ids = [iv.id for *_, iv in self.parts if iv]
        step = {Qt.Key.Key_Right: 1, Qt.Key.Key_Left: -1}.get(e.key())
        if not step or not ids:
            return super().keyPressEvent(e)
        i = ids.index(self.current) + step if self.current in ids else (0 if step > 0 else -1)
        self.selected.emit(ids[i % len(ids)])


class WeekBars(QWidget):
    """Focused hours for each of the last seven days."""
    def __init__(self):
        super().__init__()
        self.days = []                    # (date, Summary)
        self.setFixedHeight(120)
        self.setMouseTracking(True)
        self.setAccessibleName("Focused time per day, last seven days")

    def show_days(self, days) -> None:
        self.days = days
        self.setAccessibleDescription("; ".join(
            f"{d:%A}: {fmt_dur(s.focused)} focused" for d, s in days))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.days:
            return
        slot, base = self.width() / len(self.days), self.height() - 22
        top = max([s.focused for _, s in self.days] + [1])
        for i, (d, s) in enumerate(self.days):
            x = slot * i + slot / 2
            h = (base - 20) * s.focused / top
            if s.focused:
                path = QPainterPath()
                path.addRoundedRect(QRectF(x - 7, base - max(h, 2), 14, max(h, 2) + 6), 3, 3)
                p.save(); p.setClipRect(QRectF(0, 0, self.width(), base)); p.fillPath(path, swatch_brush("focus")); p.restore()
                p.setPen(theme.c("ink"))
                hours = s.focused / (3600 * US)
                p.drawText(QRectF(x - 40, base - max(h, 2) - 18, 80, 16), Qt.AlignmentFlag.AlignCenter,
                           f"{hours:.1f} h" if hours >= 1 else f"{round(hours * 60)} min")
            p.setPen(theme.c("dim"))
            p.drawText(QRectF(x - 40, base + 4, 80, 16), Qt.AlignmentFlag.AlignCenter, f"{d:%a}")
        p.setPen(QPen(theme.c("line"), 1))
        p.drawLine(QPointF(0, base), QPointF(self.width(), base))

    def mouseMoveEvent(self, e):
        if self.days:
            d, s = self.days[min(len(self.days) - 1, max(0, int(e.position().x() * len(self.days) / self.width())))]
            QToolTip.showText(e.globalPosition().toPoint(),
                              f"{d:%A %d %B}\n{fmt_dur(s.focused)} focused of {fmt_dur(s.elapsed)}  ({fmt_pct(s.percent)})", self)


@dataclass
class Mark:
    """Something to outline on the picture. Solid lines are cues for the timer, dashed
    ones are there for information only."""
    box: tuple
    text: str
    color: str = "ink"
    counts: bool = True
    turn: tuple[float, float] | None = None       # which way a face points: yaw, pitch in degrees


class Preview(QWidget):
    """Mirrored camera picture with detection boxes. In the camera setup, drag to set the
    working area."""
    area_changed = Signal(object)

    def __init__(self, selectable: bool = True):
        super().__init__()
        self.selectable = selectable
        self.image: QImage | None = None
        self.boxes: list[Mark] = []
        self.area = (0.0, 0.0, 1.0, 1.0)
        self.message = ""
        self.to_left = False              # or in the middle
        self._drag = None
        self.setMinimumSize(400, 180)
        self.setAccessibleName("Camera preview")

    def show_image(self, image: QImage | None) -> None:
        self.image = image
        self.update()

    def _frame(self) -> QRectF:
        w, h = self.width(), self.height()
        iw, ih = (self.image.width(), self.image.height()) if self.image else (16, 9)
        k = min(w / iw, h / ih)
        return QRectF(0 if self.to_left else (w - iw * k) / 2, (h - ih * k) / 2, iw * k, ih * k)

    def _map(self, box) -> QRectF:
        f = self._frame()
        x, y, w, h = box
        return QRectF(f.x() + (1 - x - w) * f.width(), f.y() + y * f.height(), w * f.width(), h * f.height())

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = self._frame()
        path = QPainterPath(); path.addRoundedRect(f, 6, 6)
        if self.image is None:
            p.setPen(QPen(theme.c("line"), 1)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(f.adjusted(.5, .5, -.5, -.5), 6, 6); p.setPen(theme.c("dim"))
            p.drawText(f.adjusted(24, 0, -24, 0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
            return
        p.save(); p.setClipPath(path)
        p.translate(f.right(), f.top()); p.scale(-1, 1)
        p.drawImage(QRectF(0, 0, f.width(), f.height()), self.image)
        p.restore()
        p.setClipPath(path)
        if self.area != (0.0, 0.0, 1.0, 1.0) or self._drag:
            outside = QPainterPath(); outside.addRect(f)
            inside = QPainterPath(); inside.addRect(self._map(self.area))
            shade = QColor("#000000"); shade.setAlpha(110)
            p.fillPath(outside - inside, shade)
        self._paint_marks(p, f)

    def _paint_marks(self, p: QPainter, f: QRectF) -> None:
        font = QFont(self.font())
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Medium)
        p.setFont(font)
        dark = QColor(0, 0, 0, 150)
        taken: list[QRectF] = []
        for m in self.boxes:              # a dark line under each light one, for any background
            r = self._map(m.box).intersected(f.adjusted(1.5, 1.5, -1.5, -1.5))
            if r.isEmpty():
                continue
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(dark, 3.5 if m.counts else 2.5)); p.drawRoundedRect(r, 3, 3)
            p.setPen(QPen(theme.c(m.color), 1.6 if m.counts else 1,
                          Qt.PenStyle.SolidLine if m.counts else Qt.PenStyle.DashLine))
            p.drawRoundedRect(r, 3, 3)
            if m.turn:                    # towards where the nose points, mirrored like the picture
                reach = r.height() * .55
                a = r.center()
                b = QPointF(a.x() - reach * sin(radians(m.turn[0])), a.y() + reach * sin(radians(m.turn[1])))
                for pen in (QPen(dark, 4), QPen(theme.c(m.color), 1.8)):
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    p.setPen(pen); p.drawLine(a, b)
                p.setPen(Qt.PenStyle.NoPen); p.setBrush(theme.c(m.color)); p.drawEllipse(b, 2.6, 2.6)
        for m in self.boxes:
            r = self._map(m.box).intersected(f)
            text = p.fontMetrics().elidedText(m.text, Qt.TextElideMode.ElideRight, int(max(60, f.width() - 20)))
            w = p.fontMetrics().horizontalAdvance(text) + 10
            inside = [r.bottom() - 19 - 18 * n for n in range(3)]
            spots = [r.top() - 19, r.bottom() + 3, *inside] if m.counts else [*inside, r.bottom() + 3, r.top() - 19]
            if not m.counts and (r.width() < w or r.height() < 40):
                spots = [r.top() - 19, r.bottom() + 3, r.bottom() + 21]
            sides = [min(max(f.left() + 2, x), f.right() - w - 2) for x in (r.left(), r.right() - w)]
            spots = [QRectF(x, y, w, 16) for y in spots for x in sides if f.top() + 1 <= y <= f.bottom() - 17]
            tag = next((s for s in spots if not any(s.intersects(t) for t in taken)), None)
            if tag is None:
                continue                  # no room for one more name; the outline is still there
            taken.append(tag)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(0, 0, 0, 185)); p.drawRoundedRect(tag, 4, 4)
            p.setPen(theme.c("ink" if m.counts else "studying")); p.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)

    def _unmap(self, pos) -> tuple[float, float]:
        f = self._frame()
        return (min(1, max(0, 1 - (pos.x() - f.x()) / f.width())),
                min(1, max(0, (pos.y() - f.y()) / f.height())))

    def mousePressEvent(self, e):
        if self.image is not None and self.selectable:
            self._drag = self._unmap(e.position())

    def mouseMoveEvent(self, e):
        if self._drag:
            (x0, y0), (x1, y1) = self._drag, self._unmap(e.position())
            self.area = (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
            self.update()

    def mouseReleaseEvent(self, _):
        if self._drag:
            self._drag = None
            if self.area[2] < 0.08 or self.area[3] < 0.08:   # a click, not a drag
                self.area = (0.0, 0.0, 1.0, 1.0)
            self.area_changed.emit(self.area)
            self.update()


class Breakdown(QWidget):
    """Names with thin bars, the largest first. One measure per chart."""
    ROW = 34

    def __init__(self):
        super().__init__()
        self.rows: list[tuple[str, float, str, str]] = []     # name, size, value, colour
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(20)

    def show_rows(self, rows) -> None:
        self.rows = rows
        self.setFixedHeight(max(20, self.ROW * len(rows)))
        self.setAccessibleName(self.text())
        self.update()

    def text(self) -> str:
        return "\n".join(f"{name}: {value}" for name, _, value, _ in self.rows) or "None confirmed"

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        A = Qt.AlignmentFlag
        if not self.rows:
            p.setPen(theme.c("dim"))
            p.drawText(self.rect(), A.AlignLeft | A.AlignTop, self.text())
            return
        top = max(size for _, size, *_ in self.rows) or 1
        for i, (name, size, value, color) in enumerate(self.rows):
            y = i * self.ROW
            p.setPen(theme.c("dim"))
            p.drawText(QRectF(0, y, self.width(), 18), A.AlignRight | A.AlignVCenter, value)
            p.setPen(theme.c("ink"))
            room = self.width() - p.fontMetrics().horizontalAdvance(value) - 16
            p.drawText(QRectF(0, y, room, 18), A.AlignLeft | A.AlignVCenter,
                       p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, int(room)))
            paint_block(p, QRectF(0, y + 21, max(4, self.width() * size / top), 4), color, 2)
