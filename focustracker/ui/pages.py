"""Start, camera setup, history and preferences pages."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox,
                               QHeaderView, QLineEdit, QPushButton, QScrollArea, QSpinBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import mac
from ..accounting import band, weighted
from ..behavior import Baseline, FaceReading
from ..cues import find_resting
from ..model import US, fmt_dur, fmt_pct
from ..settings import LIMITS
from . import theme
from .widgets import (Dot, IconButton, Mark, Preview, Score, WeekBars, button, hhmm, label, local, row, rule,
                      section)

MIN = 60 * US


WIDTH = 760                               # lines stay readable in a wide window


class Page(QWidget):
    """One column in the middle of the window."""
    def __init__(self, width: int = WIDTH):
        super().__init__()
        self.setProperty("role", "page")
        self.column = width
        self.box = QVBoxLayout(self)
        self.box.setSpacing(18)
        self._centre()

    def _centre(self) -> None:
        side = max(40, (self.width() - self.column) // 2)
        self.box.setContentsMargins(side, 20, side, 28)

    def resizeEvent(self, event) -> None:
        self._centre()
        super().resizeEvent(event)


class Fold(QWidget):
    """A section that opens when its heading is pressed."""
    def __init__(self, title: str, hint: str = "", open_: bool = False):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(rule())
        self.head = QPushButton(title)
        self.head.setProperty("role", "fold")
        self.head.setAutoDefault(False)
        self.head.setCheckable(True)
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hint = label(hint, "small")
        self.mark = IconButton("down", title, size=22, slot=lambda: self.head.toggle())
        self.mark.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        line = row(self.head, self.hint, self.mark)
        line.setStretch(0, 1)
        line.setContentsMargins(0, 5, 0, 5)
        outer.addLayout(line)
        self.body = QWidget()
        self.box = QVBoxLayout(self.body)
        self.box.setContentsMargins(0, 4, 0, 18)
        self.box.setSpacing(12)
        outer.addWidget(self.body)
        self.head.toggled.connect(self._turn)
        self.body.setVisible(open_)
        self.head.setChecked(open_)

    def _turn(self, on: bool) -> None:
        self.body.setVisible(on)
        self.mark.show_icon("up" if on else "down", self.head.text(), "")


def scrolling(page: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(page)
    return area


class StartPage(Page):
    begin = Signal(str, object, str)          # goal, target microseconds, mode
    history = Signal()
    preferences = Signal()
    review = Signal(str)
    carry_on = Signal(str)

    def __init__(self, settings, save_settings):
        super().__init__(560)
        self.settings, self.save_settings = settings, save_settings
        self.box.setSpacing(0)
        self.box.addLayout(row(None, button("History", self.history.emit, "link"),
                               button("Preferences", self.preferences.emit, "link")))
        self.notice, box = section()
        self.notice_text = label("", wrap=True)
        self._recovered = None
        box.addWidget(self.notice_text)
        box.addLayout(row(button("Review it", lambda: self.review.emit(self._recovered)),
                          button("Continue it", lambda: self.carry_on.emit(self._recovered),
                                 hint="The time since then is added as unresolved, not as focus"),
                          button("Dismiss", self.notice.hide, "link"), None))
        box.addSpacing(6)
        box.addWidget(rule())
        self.notice.hide()
        self.box.addWidget(self.notice)
        self.box.addStretch(2)

        self.goal = QLineEdit()
        self.goal.setProperty("role", "goal")
        self.goal.setPlaceholderText("What are you working on?")
        self.goal.setAccessibleName("Goal")
        self.goal.setMaxLength(200)
        self.goal.returnPressed.connect(self._begin)
        self.box.addWidget(self.goal)
        self.box.addSpacing(26)
        self.modes = QButtonGroup(self)
        self.manual = button("Manual\nYou press pause and resume", role="mode")
        self.camera = button("Camera\nPauses when you leave or use a phone", role="mode")
        for b in (self.manual, self.camera):
            b.setCheckable(True)
            b.setMinimumHeight(34)
            self.modes.addButton(b)
        self.manual.setChecked(True)
        self.modes.buttonClicked.connect(self._mode_changed)
        choice = row(self.manual, self.camera, spacing=12)
        choice.setStretch(0, 1); choice.setStretch(1, 1)
        self.box.addLayout(choice)
        self.box.addSpacing(22)

        self.target = QSpinBox()
        self.target.setRange(0, 960)
        self.target.setSingleStep(15)
        self.target.setSpecialValueText("No target")
        self.target.setSuffix(" min")
        self.target.setFixedWidth(120)
        self.target.setAccessibleName("Focused time target in minutes, optional")
        self.paper = self._option("accept_person", "I work on paper", "Looking down to read or write is not reported")
        self.second = self._option("second_screen", "I use a second screen", "You can show it to the camera in the next step")
        self.compact = self._option("compact", "Start as a compact window", "A small stopwatch that floats beside your work")
        self.box.addLayout(row(label("Focus target"), None, self.target))
        self.box.addSpacing(14)
        for w in (self.compact, self.paper, self.second):
            self.box.addWidget(w)
            self.box.addSpacing(9)
        self.box.addSpacing(18)
        self.go = button("Start session", self._begin, "primary")
        self.go.setMinimumHeight(26)
        self.go.setMinimumWidth(150)
        self.privacy = label("", "dim", wrap=True)
        line = row(self.privacy, self.go, spacing=16)
        line.setStretch(0, 1)
        self.box.addLayout(line)
        self.box.addStretch(3)

        self.week_value, self.week_text = Score(20, False), label("", "dim", wrap=True)
        self.box.addWidget(rule())
        self.box.addSpacing(14)
        line = row(label("Last seven days", "dim"), self.week_value, self.week_text, spacing=14)
        line.setStretch(2, 1)
        self.box.addLayout(line)
        self._mode_changed()

    def _option(self, key: str, text: str, hint: str) -> QCheckBox:
        w = QCheckBox(text)
        w.setToolTip(hint)
        w.setChecked(getattr(self.settings, key))
        w.toggled.connect(lambda on: self._set(key, on))
        return w

    def _set(self, key: str, on: bool) -> None:
        if getattr(self.settings, key) != on:
            setattr(self.settings, key, on)
            self.save_settings()

    def sync(self) -> None:
        """These options can be changed elsewhere too."""
        for w, key in ((self.paper, "accept_person"), (self.second, "second_screen"), (self.compact, "compact")):
            w.setChecked(getattr(self.settings, key))

    def _mode_changed(self, *_):
        camera = self.camera.isChecked()
        for w in (self.paper, self.second):       # hidden, but their places stay
            policy = w.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            w.setSizePolicy(policy)
            w.setVisible(camera)
        self.go.setText("Set up camera" if camera else "Start session")
        self.privacy.setText("The camera stays off until you turn it on in the next step."
                             if camera else "The clock starts right away.")

    def _begin(self):
        self.begin.emit(self.goal.text().strip() or "Study session", self.target.value() * MIN,
                        "camera" if self.camera.isChecked() else "manual")

    def show_week(self, s) -> None:
        self.week_value.show_score(fmt_pct(s.percent), band(s.percent, s.elapsed, self.settings.score_low, self.settings.score_high))
        text = "Finished sessions will add up here."
        if s.elapsed:
            text = f"{fmt_dur(s.focused)} focused of {fmt_dur(s.elapsed)}"
            if s.to_review:
                text += f", {fmt_dur(s.unresolved)} to review"
        self.week_text.setText(text)

    def show_recovered(self, session) -> None:
        self._recovered = session.id
        self.notice_text.setText(
            f"“{session.goal}” ended unexpectedly. It is saved up to {hhmm(session, session.elapsed)} "
            f"({fmt_dur(session.elapsed)}). Nothing after that was counted.")
        self.notice.show()


class SetupPage(Page):
    start = Signal()
    use_manual = Signal()
    back = Signal()
    CALIBRATE_S = 4
    LEARN_FOR, LEARN_LEAST = 3 * US, 6        # a posture takes three seconds and six readings

    def __init__(self, link, settings, save_settings):
        super().__init__()
        self.link, self.settings, self.save_settings = link, settings, save_settings
        self.calibrating = None
        self.readings: deque = deque(maxlen=64)   # the last three seconds, in memory only
        self.stamps: deque = deque(maxlen=64)     # when each was taken
        self.learn_from: int | None = None        # the first reading after the button
        self.learning: str | None = None          # "main" or "second" while a posture is learned
        self.posture_set = False                  # and it worked during this visit
        self.box.setSpacing(12)
        self.box.addLayout(row(label("Set up the camera", "title"), None, button("Back", self.back.emit, "link")))
        self.box.addWidget(label(
            "Pictures are analysed on this Mac, a few each second, and then discarded. Nothing is "
            "recorded or sent. The camera reports what it sees, which can be wrong; you can correct it.",
            "dim", wrap=True))
        self.device = QComboBox()
        self.device.setAccessibleName("Camera")
        self.device.activated.connect(self._device_chosen)
        self.power = button("Turn on camera", self._toggle, "primary")
        self.box.addLayout(row(self.device, None, self.power))
        self.preview = Preview()
        self.preview.area_changed.connect(self._area)
        self.box.addWidget(self.preview, 1)
        checks, box = section(spacing=7)
        self.marks = {}
        for key, extra in (("face", None),
                           ("posture", (button("Set screen posture", self._posture,
                                               hint="Look at the screen as you normally do, then press"),)),
                           ("second", (button("Set second screen", self._second,
                                              hint="Look at the second screen, then press"),)),
                           ("phone", (button("Phone is resting here", self._calibrate,
                                             hint="Leave the phone where it normally lies, then press"),
                                      button("Forget", self._forget, "link", "Forget the resting place"))),
                           ("area", (button("Whole picture", self._reset_area, "link"),))):
            dot, text = Dot(), label("", wrap=True)
            line = row(dot, text, *(extra or ()))
            line.setStretch(1, 1)
            box.addLayout(line)
            self.marks[key] = (dot, text)
            if key == "second":
                self.second_row = [line.itemAt(i).widget() for i in range(line.count()) if line.itemAt(i).widget()]
        self.box.addWidget(checks)
        self.person = QCheckBox("Using paper: I will be looking down to read or write")
        self.person.toggled.connect(self._person)
        self.screens = QCheckBox("I use a second screen, beside or above this one")
        self.screens.toggled.connect(self._screens)
        self.box.addLayout(row(self.person, self.screens, None))
        self.go = button("Start session", self.start.emit, "primary")
        self.box.addLayout(row(button("Use Manual instead", self.use_manual.emit), None, self.go))
        link.changed.connect(self.refresh)
        link.preview.connect(self.preview.show_image)
        link.observed.connect(self._observed)

    def enter(self) -> None:
        self.device.clear()
        self.found = [] if self.link.simulated else mac.cameras()
        for cam in self.found:
            self.device.addItem(cam.name)
        if self.link.simulated:
            self.device.addItem("Simulated camera")
        elif self.found:
            self.device.setCurrentIndex(mac.default_camera(self.found, self.settings.camera_uid))
        else:
            self.device.addItem("No camera found")
        self.person.setChecked(self.settings.accept_person)
        self.person.setToolTip("Looking down is not reported, and your upper body counts when your face is hidden. "
                               "A visible phone is still reported.")
        self.screens.setChecked(self.settings.second_screen)
        self.screens.setToolTip("Looking at the second screen, or turning between the two, is not reported.")
        self._show_second()
        self.posture_set, self.learning = False, None
        self._forget_readings()
        self._forget()
        self._reset_area()
        self.refresh()
        self.power.setFocus()

    def _device_chosen(self, i: int) -> None:
        if i < len(self.found):
            self.settings.camera_uid = self.found[i].uid
            self.save_settings()
            if self.link.state in ("on", "starting", "lost"):
                self.link.start(preview=True)

    def _toggle(self) -> None:
        if self.link.state in ("off", "failed"):
            self.link.start(preview=True)
        else:
            self.link.stop()

    def refresh(self) -> None:
        state = self.link.state
        self.power.setText({"off": "Turn on camera", "failed": "Turn on camera",
                            "closing": "Camera is closing"}.get(state, "Turn off camera"))
        self.power.setEnabled(state != "closing")
        self.go.setEnabled(state == "on")
        if state != "on":
            self.preview.boxes = []
            self.preview.message = self.link.message or "The camera is off."
            self.preview.show_image(None)
            self._mark("face", "off", "dim", "Face: checked once the camera is on")
            self._mark("phone", "off", "dim", "Phone: put it where it normally rests")
            self._mark("posture", "off", "dim", "Posture: sit as usual and look at the screen")
            self._forget_readings()
            self._mark("second", "off", "dim", "Second screen: set it once the camera is on")
            self.learning = None
        self._area_text()

    def _mark(self, key, kind, color, text) -> None:
        dot, words = self.marks[key]
        dot.show_as(kind, color)
        if words.text() != text:
            words.setText(text)

    def _observed(self, stamp, face, phone, d) -> None:
        if not self.isVisible():
            return
        if d.faces:
            (x, y, w, h), _ = max(d.faces, key=lambda f: f[0][2] * f[0][3])
            cx, cy = x + w / 2, y + h / 2
            if w < 0.07:
                self._mark("face", "pause", "warn", "Face found, but small. Move closer or raise the camera.")
            elif not (0.2 < cx < 0.8 and 0.12 < cy < 0.85):
                self._mark("face", "pause", "warn", "Face found near the edge. Centre yourself a little.")
            else:
                self._mark("face", "on", "good", "Face found and well framed")
        elif face:
            self._mark("face", "on", "good", "Upper body found; face hidden")
        else:
            self._mark("face", "off", "danger", "No face found. Check the angle and the light.")
        self._observe_posture(stamp, d)
        i = self.link.interpreter
        if self.calibrating is not None:
            self.calibrating.append(d)
        elif phone:
            self._mark("phone", "pause", "phone", "Phone in view. In a session this would count after "
                       f"{self.settings.phone_s:g} s.")
        elif i.resting:
            self._mark("phone", "on", "good", "Resting phone saved. It is ignored until it moves.")
        else:
            self._mark("phone", "on", "good", "No active phone in view")
        self.preview.boxes = [Mark(b, "Face") for b, _ in d.faces] + [
            Mark(b, f"Phone {s:.0%}" if i.is_active(b) else "Phone, ignored", "phone" if i.is_active(b) else "unresolved", i.is_active(b))
            for b, s in d.phones if s >= i.phone_confidence or not i.is_active(b)]

    def _forget_readings(self) -> None:
        self.readings.clear()
        self.stamps.clear()
        self.learn_from = None

    def leave(self) -> None:
        """The session has begun, or the page was left: keep no picture and no readings."""
        self._forget_readings()
        self.preview.boxes = []
        self.preview.show_image(None)

    def _observe_posture(self, stamp: int, d) -> None:
        self.readings.append(d.reading or FaceReading())      # an empty one means no face
        self.stamps.append(stamp)
        while len(self.stamps) > self.LEARN_LEAST and stamp - self.stamps[0] > self.LEARN_FOR:
            self.stamps.popleft()
            self.readings.popleft()
        if self.learning:
            self.learn_from = self.learn_from or stamp
            if stamp - self.learn_from < self.LEARN_FOR - US // 20 or len(self.readings) < self.LEARN_LEAST:
                return
        if self.learning == "second":
            self.learning = None
            self._second_learned()
        elif self.learning:
            self.learning = None
            found = Baseline.learn(list(self.readings))
            if found:
                self.posture_set = True
                self.link.set_second(None)       # it was measured from the old one
                self.link.set_posture(found)
                self.save_settings()
                self._second_state()
            else:
                return self._mark("posture", "pause", "warn", "Not steady enough. Face the screen, hold still and try again.")
        watching = self.settings.watch_posture
        b = d.behavior
        if not watching:
            self._mark("posture", "off", "dim", "Posture is not watched. You can change this in Preferences.")
        elif self.posture_set and b and "side" in b.since:
            self._mark("posture", "pause", "warn", "Turned away from your screen" + "s" * self.settings.second_screen)
        elif self.posture_set and b and ("down" in b.since or (b.down or 0) >= self.settings.down_angle):
            self._mark("posture", "pause", "warn", "Looking down" + (
                ", allowed while using paper" if self.settings.accept_person else
                f". In a session this would count after {self.settings.down_s:g} s."))
        elif self.posture_set:
            self._mark("posture", "on", "good", "Screen posture saved" + (
                ". You are looking at the second screen." if b and b.at_second else ""))
        elif self._keeps_saved():
            self._mark("posture", "on", "good", "Using your saved posture. Set it again if a screen or the camera moved.")
        elif self._steady():
            self._mark("posture", "on", "good", "Posture is steady. It is saved when you start, or set it now.")
        else:
            self._mark("posture", "off", "dim", "Posture: look at the screen and hold still for a moment")

    def _steady(self):
        return Baseline.learn(list(self.readings))

    def _posture(self) -> None:
        if self.link.state == "on":
            self._forget_readings()
            self.learning = "main"
            self._mark("posture", "pause", "accent", "Learning your posture. Keep looking at the screen for 3 s.")

    def _show_second(self) -> None:
        for w in self.second_row:
            w.setVisible(self.settings.second_screen)
        self._second_state()

    def _second_state(self) -> None:
        if self.link.state != "on":
            return self._mark("second", "off", "dim", "Second screen: set it once the camera is on")
        place = self.link.interpreter.behavior.second
        if place is None:
            return self._mark("second", "off", "dim", "Second screen: look at it, then press the button"
                              if self.posture_set else "Second screen: set your posture for this one first")
        down, side = place
        words = [f"{abs(side):.0f}° to the side"] * (abs(side) >= 5) + [
            f"{abs(down):.0f}° {'lower' if down > 0 else 'higher'}"] * (abs(down) >= 5)
        self._mark("second", "on", "good", "Second screen saved, " + (
            " and ".join(words) if words else "in almost the same direction as this one"))

    def _screens(self, on: bool) -> None:
        self.settings.second_screen = on
        self.link.apply_settings()
        self.save_settings()
        self._show_second()

    def _second(self) -> None:
        if self.link.state != "on":
            return
        if not self.posture_set:          # both are measured in one sitting, so they fit together
            return self._mark("second", "pause", "warn", "First look at the screen with the camera and press Set screen posture.")
        self._forget_readings()
        self.learning = "second"
        self._mark("second", "pause", "accent", "Learning. Keep looking at the second screen for 3 s.")

    def _second_learned(self) -> None:
        readings = list(self.readings)
        place = self.link.interpreter.behavior.locate(readings)
        if place:
            self.link.set_second(place)
            self.save_settings()
            self._second_state()
        elif sum(r.source == "none" for r in readings) > 3:
            self._mark("second", "pause", "warn", "The camera cannot see your face from there. "
                       "Turn the laptop towards you a little and try again.")
        else:
            self._mark("second", "pause", "warn", "Not steady enough. Look at the second screen and try again.")

    def _keeps_saved(self) -> bool:
        """With two screens, nobody knows which one is looked at when Start is pressed."""
        return self.settings.second_screen and self.link.interpreter.behavior.baseline is not None

    def settle_posture(self) -> None:
        """Pressing Start means looking at the screen, so that posture will do."""
        found = None if self.posture_set or self._keeps_saved() else self._steady()
        if found:
            self.link.set_posture(found)
            self.save_settings()
        self._forget_readings()

    def _calibrate(self) -> None:
        if self.link.state != "on" or self.calibrating is not None:
            return
        self.link.interpreter.resting = []
        self.calibrating = []
        self._mark("phone", "pause", "accent", f"Learning the resting place. Leave the phone still for {self.CALIBRATE_S} s.")
        QTimer.singleShot(self.CALIBRATE_S * 1000, self._calibrated)

    def _calibrated(self) -> None:
        samples, self.calibrating = self.calibrating or [], None
        self.link.interpreter.resting = find_resting(samples)
        if not self.link.interpreter.resting:
            self._mark("phone", "off", "dim", "No resting phone was recognised, so there is nothing to ignore.")

    def _forget(self) -> None:
        self.link.interpreter.resting = []

    def _area(self, area) -> None:
        self.link.interpreter.area = area
        self._area_text()

    def _reset_area(self) -> None:
        self.preview.area = (0.0, 0.0, 1.0, 1.0)
        self.preview.update()
        self._area(self.preview.area)

    def _area_text(self) -> None:
        whole = self.link.interpreter.area == (0.0, 0.0, 1.0, 1.0)
        self._mark("area", "on", "accent", "Working area: whole picture. Drag on the preview to narrow it."
                   if whole else "Working area: phones outside your selection are ignored.")

    def _person(self, on: bool) -> None:
        self.settings.accept_person = self.link.interpreter.accept_person = on
        self.link.apply_settings()
        self.save_settings()


class HistoryPage(Page):
    back = Signal()
    opened = Signal(str)
    delete = Signal(str)
    delete_all = Signal()
    export = Signal()

    def __init__(self, settings):
        super().__init__(880)
        self.settings = settings
        self.box.addLayout(row(label("History", "title"), None, button("Back", self.back.emit, "link")))
        self.hero, self.adjusted = Score(52, False), Score(20, False)
        self.hero_text = label("", "dim", wrap=True)
        left = QVBoxLayout()
        left.setSpacing(4)
        left.addWidget(label("Last seven days", "dim"))
        left.addWidget(self.hero)
        left.addLayout(row(self.adjusted, label("adjusted, without planned breaks", "dim"), None))
        left.addWidget(self.hero_text)
        left.addStretch(1)
        self.bars = WeekBars()
        right = QVBoxLayout()
        right.addWidget(label("Focused time per day", "dim"))
        right.addWidget(self.bars)
        line = row(left, right, spacing=40)
        line.setStretch(0, 1); line.setStretch(1, 1)
        self.box.addLayout(line)
        self.table = QTableWidget(0, 7)
        self.table.setAccessibleName("Sessions, newest first")
        self.table.setHorizontalHeaderLabels(["Day", "Start", "Session", "Focused", "Elapsed", "Absolute", "Adjusted"])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setTabKeyNavigation(False)
        self.table.setWordWrap(False)
        head = self.table.horizontalHeader()
        head.setHighlightSections(False)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.cellDoubleClicked.connect(lambda *_: self._with(self.opened))
        self.table.itemSelectionChanged.connect(self._selection)
        QShortcut(QKeySequence(Qt.Key.Key_Return), self.table, lambda: self._with(self.opened),
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.box.addWidget(self.table, 1)
        self.open_button = button("Open", lambda: self._with(self.opened), "primary")
        self.delete_button = button("Delete…", lambda: self._with(self.delete), "danger")
        self.export_button = button("Export CSV…", self.export.emit)
        self.clear_button = button("Delete all…", self.delete_all.emit, "danger")
        self.box.addLayout(row(self.open_button, self.delete_button, None, self.export_button, self.clear_button))

    def _with(self, signal) -> None:
        r = self.table.currentRow()
        if r >= 0 and self.table.selectedItems():
            signal.emit(self.ids[r])

    def _selection(self) -> None:
        chosen = bool(self.table.selectedItems())
        self.open_button.setEnabled(chosen)
        self.delete_button.setEnabled(chosen)

    def _band(self, value, elapsed) -> str:
        return band(value, elapsed, self.settings.score_low, self.settings.score_high)

    def load(self, store) -> None:
        recent = [(s, store.summary(s)) for s in store.recent(7)]
        total = weighted([m for _, m in recent])
        for w, value in ((self.hero, total.percent), (self.adjusted, total.adjusted)):
            w.show_score(fmt_pct(value), self._band(value, total.elapsed))
        text = "No finished sessions yet."
        if total.elapsed:
            text = f"{fmt_dur(total.focused)} focused of {fmt_dur(total.elapsed)}"
            if total.to_review:
                text += f"\nProvisional: {fmt_dur(total.unresolved)} to review"
        self.hero_text.setText(text)
        today = datetime.now().date()
        self.bars.show_days([(d, weighted([m for s, m in recent if local(s, 0).date() == d]))
                             for d in (today - timedelta(days=n) for n in range(6, -1, -1))])
        sessions = store.finished()
        self.ids = [s.id for s in sessions]
        self.table.setRowCount(len(sessions))
        before = None
        for r, s in enumerate(sessions):
            m, began = store.summary(s), local(s, 0)
            day = {0: "Today", 1: "Yesterday"}.get((today - began.date()).days, f"{began:%a %d %b}" + (
                f" {began.year}" if began.year != today.year else ""))
            cells = [day if began.date() != before else "", f"{began:%H:%M}", s.goal, fmt_dur(m.focused), fmt_dur(m.elapsed),
                     fmt_pct(m.percent) + ("  provisional" if m.provisional else ""), fmt_pct(m.adjusted)]
            before = began.date()
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 0:
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{began:%A %d %B, %H:%M}")
                elif col == 2:
                    item.setToolTip(text)
                elif col >= 5:
                    found = self._band(m.percent if col == 5 else m.adjusted, m.elapsed)
                    item.setForeground(theme.c(Score.COLOR[found]))
                elif col in (1, 4):
                    item.setForeground(theme.c("dim"))
                self.table.setItem(r, col, item)
        self.table.clearSelection()
        self._selection()
        self.export_button.setEnabled(bool(sessions))
        self.clear_button.setEnabled(bool(sessions))


class PreferencesPage(QWidget):
    back = Signal()
    diagnostics = Signal(bool)
    ROWS = [("away_s", "Pause after no face for", " s"), ("phone_s", "Pause after a phone is in view for", " s"),
            ("clear_s", "Resume after all clear for", " s"),
            ("samples_per_s", "Pictures analysed per second", ""),
            ("phone_confidence", "Phone detection confidence", "")]
    HEAD = [("down_s", "Pause after looking down for", " s"), ("down_angle", "Looking down means at least", "°"),
            ("side_s", "Pause after turning away for", " s"), ("side_angle", "Turned away means at least", "°")]
    TALK = [("talk_s", "Pause after talking for", " s"), ("speech_sensitivity", "Sensitivity", "")]
    SCORE = [("score_low", "Red below", " %"), ("score_high", "Green from", " %")]

    def __init__(self, settings, save_settings, folder):
        super().__init__()
        self.settings, self.save_settings = settings, save_settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        page = Page(620)
        outer.addWidget(scrolling(page))
        self.box = page.box
        self.box.setSpacing(0)
        self.box.addLayout(row(label("Preferences", "title"), None, button("Back", self.back.emit, "link")))
        self.box.addSpacing(18)
        self.fields, self.switches, self.folds = {}, {}, {}
        self._section("Timer", (), (("compact", "Use the compact timer"), ("always_on_top", "Keep the compact timer above other windows"),
                      ("tenths", "Show tenths of a second")), "The stopwatch can also be switched with M, and "
                      "fills the screen with F.", open_=True)
        self._section("Your workplace", (), (("accept_person", "I work on paper, so looking down is fine"),
                      ("second_screen", "I use a second screen, beside or above this one")),
                      "The screen posture, the second screen and a resting phone are set in the camera setup, which "
                      "opens before each camera session.", open_=True)
        self._section("What pauses the timer", (), (("watch_posture", "Looking down"), ("watch_side", "Turning away"),
                      ("watch_speech", "Speech-like mouth movement (experimental)")),
                      "Leaving the picture and a phone in use always pause a camera session. Speech is judged by "
                      "your lips only; there is no microphone.", open_=True)
        self._section("Score colours", self.SCORE, note="From red up to green the score is yellow. During the first five minutes "
                      "it is white. Adjusted leaves out planned breaks; click the score in the timer to switch.")
        self._section("Presence and phone", self.ROWS, note="A lower confidence catches more phones and makes "
                      "more mistakes. Fewer pictures a second use less energy and notice things a little later. "
                      "Changes apply to the next session.", hint="Limits and sensitivity")
        self._section("Head posture", self.HEAD, note="Angles are measured from your own screen posture. "
                      "Looking down is ignored while you are using paper.", hint="Limits and angles")
        self._section("Conversations", self.TALK, note="While you face the screen it waits "
                      "2.5 times as long, because reading aloud looks the same. High sensitivity can mistake "
                      "chewing for talking.", hint="Limit and sensitivity")
        self._section("Testing", (), (("diagnostics", "Show detection diagnostics"),),
                      "A window with every raw measurement. Press D in the timer to toggle it.")
        self.box.addWidget(rule())
        self.box.addSpacing(18)
        where = label(f"Your history and preferences are stored only in:\n{folder}", "small", wrap=True)
        where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        line = row(where, button("Restore defaults", self._defaults), spacing=20)
        line.setStretch(0, 1)
        self.box.addLayout(line)
        self.box.addStretch(1)

    def _section(self, title, rows=(), switches=(), note="", hint="", open_=False) -> None:
        fold = Fold(title, hint, open_)
        self.folds[title] = fold
        for key, name in switches:
            self._switch(fold.box, key, name)
        for key, name, suffix in rows:
            w = QDoubleSpinBox()
            fine = key in ("phone_confidence", "speech_sensitivity")
            w.setDecimals(2 if fine else 0)
            w.setSingleStep(0.05 if fine else 5 if key.startswith("score") else 1)
            w.setRange(*LIMITS[key])
            w.setSuffix(suffix)
            w.setFixedWidth(110)
            w.setAccessibleName(f"{title}: {name}")
            w.setValue(getattr(self.settings, key))
            w.valueChanged.connect(lambda v, k=key: self._set(k, round(v, 2)))
            fold.box.addLayout(row(label(name), None, w))
            self.fields[key] = w
        if note:
            fold.box.addWidget(label(note, "dim", wrap=True))
        self.box.addWidget(fold)

    def _switch(self, box, key, name) -> None:
        w = QCheckBox(name)
        w.setChecked(getattr(self.settings, key))
        w.toggled.connect(lambda on, k=key: self._set(k, on))
        box.addWidget(w)
        self.switches[key] = w

    def sync(self) -> None:
        """Show what was changed on other pages or in the timer."""
        for key, w in self.switches.items():
            w.setChecked(getattr(self.settings, key))

    def _set(self, key, value) -> None:
        if getattr(self.settings, key) != value:
            setattr(self.settings, key, value)
            if key == "score_low" and value > self.settings.score_high:      # they may meet, not cross
                self.fields["score_high"].setValue(value)
            elif key == "score_high" and value < self.settings.score_low:
                self.fields["score_low"].setValue(value)
            self.save_settings()
            if key == "diagnostics":
                self.diagnostics.emit(value)

    def _defaults(self) -> None:
        fresh = type(self.settings)()
        for key, w in self.fields.items():
            w.setValue(getattr(fresh, key))
        for key, w in self.switches.items():
            w.setChecked(getattr(fresh, key))
