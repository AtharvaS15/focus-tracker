"""What the camera sees and what the app makes of it, underneath the stopwatch. It shows
the newest sample of the running pipeline, keeps nothing, and does no work while closed."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QBoxLayout, QGridLayout, QSizePolicy, QVBoxLayout, QWidget

from ..explain import facing, meters, readouts, reason
from . import theme
from .widgets import Mark, Preview, label


class Meters(QWidget):
    """Up to `ROWS` thin bars: how long a cue has been seen, of how long it takes."""
    ROWS, ROW = 2, 24

    def __init__(self):
        super().__init__()
        self.items = []
        self.setFixedHeight(self.ROWS * self.ROW)

    def show_items(self, items) -> None:
        seen = [(m.name, m.text, round(m.seconds / m.limit, 2), m.kind) for m in items[:self.ROWS]]
        if seen != self.items:
            self.items = seen
            self.setAccessibleName("; ".join(f"{n}: {t}" for n, t, *_ in seen) or "No active cue")
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = self.font()
        font.setPixelSize(12)
        p.setFont(font)
        A = Qt.AlignmentFlag
        for i, (name, text, share, kind) in enumerate(self.items):
            y = i * self.ROW
            quiet = kind == "silenced"
            p.setPen(theme.c("dim" if quiet else "ink"))
            p.drawText(QRectF(0, y, self.width(), 16), A.AlignLeft | A.AlignVCenter, name)
            p.setPen(theme.c("dim"))
            p.drawText(QRectF(0, y, self.width(), 16), A.AlignRight | A.AlignVCenter, text)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.c("line")); p.drawRoundedRect(QRectF(0, y + 18, self.width(), 2), 1, 1)
            if not quiet:
                p.setBrush(theme.c("high" if kind == "return" else "ink"))
                p.drawRoundedRect(QRectF(0, y + 18, self.width() * min(1, share), 2), 1, 1)


class LiveView(QWidget):
    """Below each other in a narrow window, side by side in a wide one."""
    WIDE = 620
    TEXT_HEIGHT = 184

    def __init__(self, link, settings):
        super().__init__()
        self.link, self.settings = link, settings
        self.wide = False
        self.preview = Preview(selectable=False)
        self.preview.setMinimumSize(120, 68)
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.state, self.why = label("", "heading"), label("", "dim", wrap=True)
        self.why.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.why.setMinimumHeight(34)
        self.meters = Meters()
        self.values = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(12); grid.setVerticalSpacing(2)
        grid.setColumnStretch(1, 1)
        for i, name in enumerate(("Head", "Facing", "Speech", "Phone")):
            self.values[name] = label("–", "small")
            self.values[name].setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            grid.addWidget(label(name, "small"), i, 0)
            grid.addWidget(self.values[name], i, 1)
        self.words = QWidget()
        box = QVBoxLayout(self.words)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        box.addWidget(self.state)
        box.addWidget(self.why)
        box.addLayout(grid)
        box.addSpacing(8)
        box.addWidget(self.meters)
        box.addStretch(1)
        self.words.setFixedHeight(self.TEXT_HEIGHT)
        self.box = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(10)
        self.box.addWidget(self.preview, 1)
        self.box.addWidget(self.words)
        link.preview.connect(self._picture)

    # ---- size ----
    def height_for(self, width: int) -> int:
        """The height at which a 16:9 picture fills the width given to it."""
        if width >= self.WIDE:
            return max(self.TEXT_HEIGHT, round((width - 28) * .6 * 9 / 16))
        return round(width * 9 / 16) + 10 + self._text_height(width)

    def least_for(self, width: int) -> int:
        """Where the screen is too low, the picture shrinks this far before the time does."""
        return self.TEXT_HEIGHT if width >= self.WIDE else self._text_height(width) + 100

    def _text_height(self, width: int) -> int:
        return self.TEXT_HEIGHT + (44 if width < 270 else 0)      # the words need more lines there

    def arrange(self, width: int) -> None:
        wide = width >= self.WIDE
        self.words.setFixedHeight(self._text_height(width))
        if wide != self.wide:
            self.wide = self.preview.to_left = wide
            D = QBoxLayout.Direction
            self.box.setDirection(D.LeftToRight if wide else D.TopToBottom)
            self.box.setSpacing(28 if wide else 10)
            self.box.setStretch(0, 3 if wide else 1)
            self.box.setStretch(1, 2 if wide else 0)
            self.box.setAlignment(self.words, Qt.AlignmentFlag.AlignTop if wide else Qt.AlignmentFlag(0))

    # ---- content ----
    def _picture(self, image) -> None:
        if self.isVisible():
            self.preview.show_image(image)

    def clear(self) -> None:
        """Keep no picture and no measurement while nobody is looking."""
        self.preview.boxes = []
        self.preview.show_image(None)
        for w in self.values.values():
            w.setText("–")

    def show_sample(self, d) -> None:
        for name, text in readouts(d, self.link.interpreter, self.settings):
            self.values[name].setText(text)
            self.values[name].setToolTip(text)
        self.preview.boxes = marks(d, self.link.interpreter, self.settings) if self.settings.annotations else []
        self.preview.update()

    def refresh(self, live) -> None:
        """State, reason and limits. Called whenever the timer is refreshed."""
        now = live.now()
        state, why = reason(live.engine, now)
        waiting = len(live.to_review())
        if state == "Running" and waiting:
            why += f" {waiting} earlier {'pause waits' if waiting == 1 else 'pauses wait'} for your answer."
        if state == "Running" and self.link.state != "on":
            why = "Nothing is judged until the camera shows a picture."
        self.state.setText({"Running": "Timer running", "Paused": "Timer paused", "Returning": "Timer resuming",
                            "Finished": "Session finished"}[state])
        self.why.setText(why)
        self.meters.show_items(meters(live.engine, now))
        if self.link.state != "on":
            self.preview.boxes = []
            self.preview.message = {"off": "The camera is off.", "starting": "Starting the camera."}.get(
                self.link.state, self.link.message or "No picture.")
            if self.preview.image is not None or not self.preview.isVisible():
                self.preview.show_image(None)
            else:
                self.preview.update()


def marks(d, interpreter, settings) -> list[Mark]:
    """What to outline. Only the face and a phone in use can influence the timer."""
    out = []
    for i, (box, score) in enumerate(d.faces):
        score = d.face_confidence if score is None and i == 0 else score
        r = d.reading if i == 0 else None
        turn = (r.yaw, r.pitch) if r and r.pitch is not None else None
        name = "Face" + (f" {score:.0%}" if score is not None else "")
        if i == 0 and d.behavior and d.behavior.calibrated:
            name += f" · {facing(d, settings)}"
        out.append(Mark(box, name, "ink", True, turn))
    for box, score in d.phones:
        if not interpreter.is_active(box):
            out.append(Mark(box, f"Phone {score:.0%} · ignored", "unresolved", False))
        elif score >= interpreter.phone_confidence:
            out.insert(0, Mark(box, f"Phone {score:.0%} · counts", "phone", True))
        else:
            out.append(Mark(box, f"Phone? {score:.0%} · too uncertain", "unresolved", False))
    if settings.accept_person or not d.faces:     # then the body stands in for the face
        out += [Mark(box, f"Person {score:.0%}" + (" · counts as present" if settings.accept_person and score >= .5 else ""),
                     "studying", settings.accept_person and score >= .5) for box, score in d.persons]
    else:
        out += [Mark(box, f"Person {score:.0%} · info", "unresolved", False) for box, score in d.persons]
    out += [Mark(box, f"{name.capitalize()} {score:.0%} · info", "unresolved", False) for name, box, score in d.others]
    return out
