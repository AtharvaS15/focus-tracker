"""Simulated camera and history for `run.sh --demo`. Reached only through that flag,
always labelled on screen, and stored in a temporary folder that is deleted on exit."""
from __future__ import annotations

from datetime import datetime, timedelta

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter

from .. import clock
from ..cues import Detection
from ..model import US, Interval, Session

FACE = ((0.40, 0.16, 0.20, 0.34), 0.93)
RESTING = ((0.08, 0.76, 0.12, 0.14), 0.62)
HELD = ((0.60, 0.50, 0.11, 0.24), 0.71)
SCRIPT = [(12, True, False), (14, True, True), (14, True, False), (18, False, False), (22, True, False)]


class SimulatedWorker(QObject):
    observed = Signal(object, bool, bool, object)
    preview = Signal(QImage)
    ready = Signal()
    lost = Signal(str)
    failed = Signal(str)

    def __init__(self, interpreter, settings):
        super().__init__()
        self.interpreter, self.want_preview = interpreter, False
        self.timer = QTimer(self)
        self.timer.setInterval(int(1000 / settings.samples_per_s))
        self.timer.timeout.connect(self._sample)
        self.began = 0

    def start(self):
        self.began = clock.now()
        self.timer.start()
        self.ready.emit()

    def stop(self):
        self.timer.stop()

    def isRunning(self):
        return self.timer.isActive()

    def _sample(self):
        t = (clock.now() - self.began) / US % sum(s[0] for s in SCRIPT)
        for length, face, held in SCRIPT:
            if t < length:
                break
            t -= length
        d = Detection([FACE] if face else [], [RESTING] + ([HELD] if held else []))
        if self.want_preview:
            self.preview.emit(self._picture(face, held))
        self.observed.emit(clock.now(), *self.interpreter.read(d), d)

    @staticmethod
    def _picture(face, held) -> QImage:
        img = QImage(640, 360, QImage.Format.Format_RGB32)
        img.fill(QColor("#3d4a5c"))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#6b4f3a")); p.drawRect(0, 260, 640, 100)
        if face:
            p.setBrush(QColor("#2c3440")); p.drawRoundedRect(220, 185, 200, 120, 40, 40)
            p.setBrush(QColor("#d9b89c")); p.drawEllipse(262, 62, 116, 124)
        p.setBrush(QColor("#111111"))
        for (x, y, w, h), _ in [RESTING] + ([HELD] if held else []):
            p.drawRoundedRect(int(x * 640), int(y * 360), int(w * 640), int(h * 360), 6, 6)
        p.scale(-1, 1); p.translate(-640, 0)          # the preview is mirrored; keep this legible
        p.setPen(QColor("#ffffff")); p.setFont(QFont("Helvetica", 18))
        p.drawText(16, 32, "SIMULATED PICTURE")
        p.end()
        return img


def seed_history(store) -> None:
    m, today = 60 * US, datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)

    def iv(a, b, label, cause, note=""):
        return Interval(a * m, b * m, label, "manual" if cause == "manual" else "auto", [cause], note,
                        [[a * m, cause]], [a * m, b * m])
    plans = [
        (1, "Linear algebra: problem set 4", 690, [iv(120, 240, "break", "manual"),
         iv(360, 390, "unresolved", "signal"), iv(480, 540, "away", "away")]),
        (2, "Read chapters 5 and 6", 180, [iv(35, 47, "phone", "phone"), iv(80, 95, "break", "manual"),
         iv(120, 126, "phone", "phone"), iv(150, 158, "other", "away", "Doorbell")]),
        (4, "Essay outline", 95, [iv(40, 44, "studying", "away"), iv(60, 70, "break", "manual")]),
        (5, "Revision", 240, [iv(50, 62, "phone", "phone"), iv(100, 130, "break", "manual")]),
    ]
    for days, goal, minutes, events in plans:
        start = today - timedelta(days=days)
        store.save(Session(goal=goal, mode="camera", started_at=int(start.timestamp() * US),
                           elapsed=minutes * m, status="done"), events)
