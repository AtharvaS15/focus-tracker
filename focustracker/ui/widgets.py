"""Shared building blocks and the painted widgets."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QToolTip, QVBoxLayout,
                               QWidget)

from ..accounting import segments
from ..model import LABELS, US, Session, fmt_dur, fmt_pct
from . import theme

NAMES = {"focus": "Focused", **LABELS, "studying": "Restored as studying",
         "unresolved": "Needs review", "break": "Planned break", "phone": "Phone distraction"}


def label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    if role in ("clock", "clock2"):
        font = QFont(w.font())
        font.setFeature(QFont.Tag("tnum"), 1)
        w.setFont(font)
    return w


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


def card(role: str = "card", margin: int = 16) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setProperty("role", role)
    box = QVBoxLayout(f)
    box.setContentsMargins(margin, margin - 2, margin, margin - 2)
    box.setSpacing(8)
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
        p.setPen(QPen(theme.c("surface"), 1.5))
        x = rect.left() - rect.height()
        while x < rect.right():
            p.drawLine(QPointF(x, rect.bottom()), QPointF(x + rect.height(), rect.top()))
            x += 6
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


class Dot(QWidget):
    """Status mark: filled circle, two bars for a pause, ring for off."""
    def __init__(self):
        super().__init__()
        self.kind, self.color = "off", "dim"
        self.setFixedSize(12, 12)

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
            p.drawEllipse(QRectF(1, 1, 10, 10))
        elif self.kind == "pause":
            p.fillRect(QRectF(2, 1, 3, 10), color); p.fillRect(QRectF(7, 1, 3, 10), color)
        else:
            p.setPen(QPen(color, 1.6)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(2, 2, 8, 8))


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
            paint_block(p, QRectF(x0 + gap, 8, max(1.5, x1 - x0 - 2 * gap), 24), name, 4)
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
                path.addRoundedRect(QRectF(x - 11, base - max(h, 2), 22, max(h, 2) + 6), 4, 4)
                p.save(); p.setClipRect(QRectF(0, 0, self.width(), base)); p.fillPath(path, swatch_brush("focus")); p.restore()
                p.setPen(theme.c("ink"))
                hours = s.focused / (3600 * US)
                p.drawText(QRectF(x - 40, base - max(h, 2) - 18, 80, 16), Qt.AlignmentFlag.AlignCenter,
                           f"{hours:.1f} h" if hours >= 1 else f"{round(hours * 60)} min")
            p.setPen(theme.c("dim"))
            p.drawText(QRectF(x - 40, base + 4, 80, 16), Qt.AlignmentFlag.AlignCenter, f"{d:%a}")
        p.setPen(QPen(theme.c("axis"), 1))
        p.drawLine(QPointF(0, base), QPointF(self.width(), base))

    def mouseMoveEvent(self, e):
        if self.days:
            d, s = self.days[min(len(self.days) - 1, max(0, int(e.position().x() * len(self.days) / self.width())))]
            QToolTip.showText(e.globalPosition().toPoint(),
                              f"{d:%A %d %B}\n{fmt_dur(s.focused)} focused of {fmt_dur(s.elapsed)}  ({fmt_pct(s.percent)})", self)


class Preview(QWidget):
    """Mirrored camera picture with detection boxes. Drag to set the working area."""
    area_changed = Signal(object)

    def __init__(self):
        super().__init__()
        self.image: QImage | None = None
        self.boxes = []                   # (box, text, colour name)
        self.area = (0.0, 0.0, 1.0, 1.0)
        self.message = ""
        self._drag = None
        self.setMinimumSize(400, 225)
        self.setAccessibleName("Camera preview")

    def show_image(self, image: QImage | None) -> None:
        self.image = image
        self.update()

    def _frame(self) -> QRectF:
        w, h = self.width(), self.height()
        iw, ih = (self.image.width(), self.image.height()) if self.image else (16, 9)
        k = min(w / iw, h / ih)
        return QRectF((w - iw * k) / 2, (h - ih * k) / 2, iw * k, ih * k)

    def _map(self, box) -> QRectF:
        f = self._frame()
        x, y, w, h = box
        return QRectF(f.x() + (1 - x - w) * f.width(), f.y() + y * f.height(), w * f.width(), h * f.height())

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = self._frame()
        path = QPainterPath(); path.addRoundedRect(f, 8, 8)
        if self.image is None:
            p.fillPath(path, theme.c("line")); p.setPen(theme.c("dim"))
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
        for box, text, color in self.boxes:
            r = self._map(box)
            p.setPen(QPen(theme.c(color), 2)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, 4, 4)
            tag = QRectF(r.left(), max(f.top(), r.top() - 20), p.fontMetrics().horizontalAdvance(text) + 12, 18)
            shade = QColor("#000000"); shade.setAlpha(190)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(shade); p.drawRoundedRect(tag, 4, 4)
            p.setPen(Qt.GlobalColor.white); p.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)

    def _unmap(self, pos) -> tuple[float, float]:
        f = self._frame()
        return (min(1, max(0, 1 - (pos.x() - f.x()) / f.width())),
                min(1, max(0, (pos.y() - f.y()) / f.height())))

    def mousePressEvent(self, e):
        if self.image is not None:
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
