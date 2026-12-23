"""Developer view: what the camera pipeline believes right now, and why the app does
or does not react. Off by default. It shows the latest sample only and keeps nothing."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QProgressBar, QVBoxLayout, QWidget

from ..model import US
from .widgets import label

NAMES = {"away": "No face", "phone": "Phone", "down": "Looking down", "side": "Turned away",
         "talk": "Conversation", "speech": "Speech, facing"}


def _n(value, unit="", digits=0) -> str:
    return "–" if value is None else f"{value:.{digits}f}{unit}"


class DiagnosticsWindow(QWidget):
    closed = Signal()

    def __init__(self, settings, link):
        super().__init__(None, Qt.WindowType.Window)
        self.settings, self.link = settings, link
        self.setWindowTitle("Detection diagnostics")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(500)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 14)
        box.setSpacing(8)
        self.verdict = label("Waiting for the first picture", "heading", wrap=True)
        box.addWidget(self.verdict)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12); grid.setVerticalSpacing(4)
        self.values = {}
        for i, (key, name) in enumerate((("pitch", "Head tilt, down +"), ("yaw", "Head turn"), ("eyes", "Eyes down"),
                                         ("face", "Face"), ("speech", "Speech estimate"), ("mouth", "Mouth"),
                                         ("phone", "Phone"), ("body", "Upper body"), ("cost", "Model time"))):
            self.values[key] = label("–")
            grid.addWidget(label(name, "dim"), i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(self.values[key], i, 1)
        grid.setColumnStretch(1, 1)
        box.addLayout(grid)
        cues = QGridLayout()
        cues.setHorizontalSpacing(12); cues.setVerticalSpacing(4)
        self.cues = {}
        for i, (key, name) in enumerate(NAMES.items()):
            bar, text = QProgressBar(), label("", "dim")
            bar.setTextVisible(False)
            bar.setFixedWidth(110)
            self.cues[key] = (bar, text)
            cues.addWidget(label(name), i, 0); cues.addWidget(bar, i, 1); cues.addWidget(text, i, 2)
        cues.setColumnStretch(2, 1)
        box.addLayout(cues)
        box.addStretch(1)

    def closeEvent(self, event) -> None:
        self.closed.emit()
        event.accept()

    def show_sample(self, stamp, face, phone, d, live) -> None:
        b, r, set_ = d.behavior, d.reading, self.values
        i, s = self.link.interpreter, self.settings
        base = i.behavior.baseline
        if b is None:
            return
        baseline = "no posture set" if base is None else None
        set_["pitch"].setText(f"{_n(r and r.pitch, '°')}   from your posture: {baseline or _n(b.down, '°')}"
                              f"   limit {s.down_angle:g}°")
        set_["yaw"].setText(f"{_n(r and r.yaw, '°')}   from your posture: {baseline or _n(b.side, '°')}"
                            f"   limit {s.side_angle:g}°" + ("   at second screen" if b.at_second else ""))
        set_["eyes"].setText(_n(r.eyes, digits=2) if r and r.pitch is not None else "–")
        how = {"mesh": "found, full mesh", "keypoints": "found, keypoints only",
               "none": "not found"}[b.source if d.faces else "none"]
        set_["face"].setText(how + (f", confidence {d.face_confidence:.2f}" if d.face_confidence is not None else "")
                             + (", turned or bowed out of view" if b.present else ""))
        need = 1 - s.speech_sensitivity
        set_["speech"].setText(("–, needs about 10 samples/s" if b.speech is None else
                                f"{b.speech:.2f}, starts at {need:.2f}") + ("   SPEAKING" if b.speaking else ""))
        set_["mouth"].setText(f"lip gap {_n(r and r.gap, digits=3)}   jaw {_n(r.jaw if r else None, digits=2)}"
                              f"   pursed {_n(r.pucker if r else None, digits=2)}   {b.rate:.0f}/s")
        best = max(d.phones, key=lambda p: p[1], default=None)
        set_["phone"].setText("none seen" if best is None else f"{best[1]:.2f}, counts from {i.phone_confidence:.2f}"
                              + ("" if i.is_active(best[0]) else ", ignored: resting or outside area"))
        set_["body"].setText(_n(max((c for _, c in d.persons), default=None), digits=2))
        set_["cost"].setText(f"face {_n(d.ms.get('face'), ' ms', 1)}   objects "
                             + (_n(d.ms["objects"], " ms", 1) if "objects" in d.ms else "skipped, last result reused"))
        self._cues(stamp, face, phone, b, live)
        self.verdict.setText(self._why(face, phone, b, live))

    def _cues(self, stamp, face, phone, b, live) -> None:
        limits = self.settings.thresholds()
        if live:
            active = {c: (held, limit, silent) for c, held, limit, silent in live.engine.progress(live.now())}
        else:
            active = {c: (stamp - t, getattr(limits, c), False) for c, t in b.since.items()}
            active |= {c: (0, getattr(limits, c), False) for c, on in (("away", not face), ("phone", phone)) if on}
        for cue, (bar, text) in self.cues.items():
            limit = getattr(limits, cue)
            held, limit, silent = active.get(cue, (0, limit, False))
            bar.setValue(min(100, int(100 * held / limit)))
            note = f"{held / US:.0f} of {limit / US:.0f} s" if cue in active else f"off, limit {limit / US:.0f} s"
            text.setText(note + (", silenced" if silent else ", reached" if held >= limit else ""))

    def _why(self, face, phone, b, live) -> str:
        s, e = self.settings, live.engine if live else None
        i = self.link.interpreter.behavior
        if e and e.status == "paused":
            return "Paused by you. Cues wait until you resume."
        if e and e.status == "interrupted":
            if e.clear_since is not None:
                return f"All clear. Resumes after {s.clear_s:g} s."
            return f"Interrupted: {e.open.describe()}."
        if e and not e.camera:
            return "Timing manually. The camera is not used."
        building = [NAMES[c].lower() for c in (("away",) if not face else ()) + (("phone",) if phone else ())
                    + tuple(b.since)]
        if building:
            return "Building up: " + ", ".join(building) + "."
        if s.watch_posture and not b.calibrated:
            return "Nothing active. Posture is not watched yet: no screen posture is set."
        if s.second_screen and i.second is None:
            return "Nothing active. Turning away is not watched: the second screen is not set."
        if s.accept_person and (b.down or 0) >= s.down_angle:
            return "Looking down, allowed because you are using paper."
        if (b.down or 0) >= 0.5 * s.down_angle:
            return "Nothing active. Your head is lowered, but less than the limit."
        return "Nothing active."
