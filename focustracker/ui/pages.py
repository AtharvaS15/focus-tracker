"""Start, camera setup, history and preferences pages."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox,
                               QFormLayout, QHeaderView, QLineEdit, QScrollArea, QSpinBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import mac
from ..accounting import weighted
from ..behavior import Baseline, FaceReading
from ..cues import find_resting
from ..model import US, fmt_dur, fmt_pct
from ..settings import LIMITS
from .widgets import Dot, Preview, WeekBars, button, card, hhmm, label, local, row

MIN = 60 * US


class Page(QWidget):
    def __init__(self):
        super().__init__()
        self.setProperty("role", "page")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(28, 22, 28, 22)
        self.box.setSpacing(14)


class StartPage(Page):
    begin = Signal(str, object, str)          # goal, target microseconds, mode
    history = Signal()
    preferences = Signal()
    review = Signal(str)
    carry_on = Signal(str)

    def __init__(self):
        super().__init__()
        self.box.addLayout(row(label("What are you working on?", "title"), None,
                               button("History", self.history.emit, "link"),
                               button("Preferences", self.preferences.emit, "link")))
        self.notice, box = card("notice", 14)
        self.notice_text = label("", wrap=True)
        self._recovered = None
        box.addWidget(self.notice_text)
        box.addLayout(row(button("Review it", lambda: self.review.emit(self._recovered)),
                          button("Continue it", lambda: self.carry_on.emit(self._recovered),
                                 hint="The time since then is added as unresolved, not as focus"),
                          button("Dismiss", self.notice.hide, "link"), None))
        self.notice.hide()
        self.box.addWidget(self.notice)

        main, box = card(margin=20)
        box.setSpacing(12)
        self.goal = QLineEdit()
        self.goal.setPlaceholderText("Goal, for example: Chapter 4 problems")
        self.goal.setAccessibleName("Goal")
        self.goal.setMaxLength(200)
        self.goal.returnPressed.connect(self._begin)
        box.addWidget(self.goal)
        self.target = QSpinBox()
        self.target.setRange(0, 960)
        self.target.setSingleStep(15)
        self.target.setSpecialValueText("No target")
        self.target.setSuffix(" min")
        self.target.setFixedWidth(130)
        self.target.setAccessibleName("Focused time target in minutes, optional")
        box.addLayout(row(label("Focus target"), self.target, label("Optional", "dim"), None))
        self.modes = QButtonGroup(self)
        self.manual = button("Manual\nYou press pause and resume. No camera.", role="mode")
        self.camera = button("Camera\nPauses when you leave or use a phone.", role="mode")
        for b in (self.manual, self.camera):
            b.setCheckable(True)
            b.setMinimumHeight(64)
            self.modes.addButton(b)
        self.manual.setChecked(True)
        self.modes.buttonClicked.connect(self._mode_changed)
        choice = row(self.manual, self.camera, spacing=12)
        choice.setStretch(0, 1); choice.setStretch(1, 1)
        box.addLayout(choice)
        self.go = button("Start session", self._begin, "primary")
        self.go.setMinimumHeight(24)
        self.privacy = label("", "dim", wrap=True)
        box.addLayout(row(self.privacy, self.go, spacing=16))
        box.itemAt(box.count() - 1).layout().setStretch(0, 1)
        self.box.addWidget(main)

        week, box = card()
        self.week_value = label("–", "value")
        self.week_text = label("", "dim", wrap=True)
        line = row(self.week_value, self.week_text, spacing=12)
        line.setStretch(1, 1)
        box.addWidget(label("Last seven days", "heading"))
        box.addLayout(line)
        self.box.addWidget(week)
        self.box.addStretch(1)
        self._mode_changed()

    def _mode_changed(self, *_):
        camera = self.camera.isChecked()
        self.go.setText("Set up camera" if camera else "Start session")
        self.privacy.setText("The camera stays off until you turn it on in the next step."
                             if camera else "The clock starts right away.")

    def _begin(self):
        self.begin.emit(self.goal.text().strip() or "Study session", self.target.value() * MIN,
                        "camera" if self.camera.isChecked() else "manual")

    def show_week(self, s) -> None:
        self.week_value.setText(fmt_pct(s.percent))
        text = "Finished sessions will add up here."
        if s.elapsed:
            text = f"{fmt_dur(s.focused)} focused of {fmt_dur(s.elapsed)}"
            if s.to_review:
                text += f". Provisional: {fmt_dur(s.unresolved)} still to review."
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

    def __init__(self, link, settings, save_settings):
        super().__init__()
        self.link, self.settings, self.save_settings = link, settings, save_settings
        self.calibrating = None
        self.readings: deque = deque(maxlen=9)    # the last three seconds or so, in memory only
        self.learning: str | None = None          # "main" or "second" while a posture is learned
        self.posture_set = False                  # and it worked during this visit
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
        checks, box = card(margin=14)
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
        self.readings.clear()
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
            self.readings.clear()
            self._mark("second", "off", "dim", "Second screen: set it once the camera is on")
            self.learning = None
        self._area_text()

    def _mark(self, key, kind, color, text) -> None:
        dot, words = self.marks[key]
        dot.show_as(kind, color)
        if words.text() != text:
            words.setText(text)

    def _observed(self, _stamp, face, phone, d) -> None:
        if not self.isVisible():
            return
        if d.faces:
            (x, y, w, h), _ = max(d.faces, key=lambda f: f[0][2] * f[0][3])
            cx, cy = x + w / 2, y + h / 2
            if w < 0.07:
                self._mark("face", "pause", "other", "Face found, but small. Move closer or raise the camera.")
            elif not (0.2 < cx < 0.8 and 0.12 < cy < 0.85):
                self._mark("face", "pause", "other", "Face found near the edge. Centre yourself a little.")
            else:
                self._mark("face", "on", "good", "Face found and well framed")
        elif face:
            self._mark("face", "on", "good", "Upper body found; face hidden")
        else:
            self._mark("face", "off", "danger", "No face found. Check the angle and the light.")
        self._observe_posture(d)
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
        self.preview.boxes = [(b, "Face", "good") for b, _ in d.faces] + [
            (b, f"Phone {s:.0%}" if i.is_active(b) else "Phone, ignored", "phone" if i.is_active(b) else "unresolved")
            for b, s in d.phones if s >= i.phone_confidence or not i.is_active(b)]

    def _observe_posture(self, d) -> None:
        self.readings.append(d.reading or FaceReading())      # an empty one means no face
        if self.learning and len(self.readings) < self.readings.maxlen:
            return
        if self.learning == "second":
            self.learning = None
            self._second_learned()
        elif self.learning:
            self.learning = None
            found = Baseline.learn(list(self.readings))
            if found:
                self.posture_set = True
                self.link.interpreter.behavior.second = None     # it was measured from the old one
                self.link.set_posture(found)
                self.save_settings()
                self._second_state()
            else:
                return self._mark("posture", "pause", "other", "Not steady enough. Face the screen, hold still and try again.")
        watching = self.settings.watch_posture
        b = d.behavior
        if not watching:
            self._mark("posture", "off", "dim", "Posture is not watched. You can change this in Preferences.")
        elif self.posture_set and b and "side" in b.since:
            self._mark("posture", "pause", "other", "Turned away from your screen" + "s" * self.settings.second_screen)
        elif self.posture_set and b and ("down" in b.since or (b.down or 0) >= self.settings.down_angle):
            self._mark("posture", "pause", "other", "Looking down" + (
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
            self.readings.clear()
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
            return self._mark("second", "pause", "other", "First look at the screen with the camera and press Set screen posture.")
        self.readings.clear()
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
            self._mark("second", "pause", "other", "The camera cannot see your face from there. "
                       "Turn the laptop towards you a little and try again.")
        else:
            self._mark("second", "pause", "other", "Not steady enough. Look at the second screen and try again.")

    def _keeps_saved(self) -> bool:
        """With two screens, nobody knows which one is looked at when Start is pressed."""
        return self.settings.second_screen and self.link.interpreter.behavior.baseline is not None

    def settle_posture(self) -> None:
        """Pressing Start means looking at the screen, so that posture will do."""
        found = None if self.posture_set or self._keeps_saved() else self._steady()
        if found:
            self.link.set_posture(found)
            self.save_settings()
        self.readings.clear()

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

    def __init__(self):
        super().__init__()
        self.box.addLayout(row(label("History", "title"), None, button("Back", self.back.emit, "link")))
        week, box = card()
        self.hero = label("–", "hero")
        self.hero_text = label("", "dim", wrap=True)
        left = QVBoxLayout()
        left.addWidget(label("Last seven days", "heading"))
        left.addWidget(self.hero)
        left.addWidget(self.hero_text)
        left.addStretch(1)
        self.bars = WeekBars()
        right = QVBoxLayout()
        right.addWidget(label("Focused time per day", "dim"))
        right.addWidget(self.bars)
        line = row(left, right, spacing=24)
        line.setStretch(0, 2); line.setStretch(1, 3)
        box.addLayout(line)
        self.box.addWidget(week)
        frame, box = card(margin=6)
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName("Sessions")
        self.table.setHorizontalHeaderLabels(["Session", "Started", "Focused", "Elapsed", "Score"])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setTabKeyNavigation(False)
        head = self.table.horizontalHeader()
        head.setHighlightSections(False)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.cellDoubleClicked.connect(lambda *_: self._with(self.opened))
        self.table.itemSelectionChanged.connect(self._selection)
        box.addWidget(self.table)
        self.box.addWidget(frame, 1)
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

    def load(self, store) -> None:
        recent = [(s, store.summary(s)) for s in store.recent(7)]
        total = weighted([m for _, m in recent])
        self.hero.setText(fmt_pct(total.percent))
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
        for r, s in enumerate(sessions):
            m = store.summary(s)
            cells = [s.goal, f"{local(s, 0):%a %d %b, %H:%M}", fmt_dur(m.focused), fmt_dur(m.elapsed),
                     fmt_pct(m.percent) + ("  provisional" if m.provisional else "")]
            for col, text in enumerate(cells):
                self.table.setItem(r, col, QTableWidgetItem(text))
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

    def __init__(self, settings, save_settings, folder):
        super().__init__()
        self.settings, self.save_settings = settings, save_settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, page = QScrollArea(), Page()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        outer.addWidget(scroll)
        self.box = page.box
        self.box.addLayout(row(label("Preferences", "title"), None, button("Back", self.back.emit, "link")))
        self.fields, self.switches = {}, {}
        self._section("Presence and phone", self.ROWS, note="A lower confidence catches more phones and makes "
                      "more mistakes. Changes apply to the next session.")
        self._section("Head posture", self.HEAD, (("watch_posture", "Notice when I look down"),
                      ("watch_side", "Notice when I turn away")), "Angles are measured from your own screen posture. "
                      "Looking down is ignored while you are using paper. If you work with a second screen, "
                      "say so in the camera setup.")
        self._section("Conversations (experimental)", self.TALK, (("watch_speech", "Notice speech-like mouth movement"),),
                      "This looks at your lips only and uses no microphone. While you face the screen it waits "
                      "2.5 times as long, because reading aloud looks the same. High sensitivity can mistake "
                      "chewing for talking.")
        frame, box = card(margin=20)
        box.addWidget(label("Testing", "heading"))
        self._switch(box, "diagnostics", "Show detection diagnostics (press D in the timer to toggle)")
        self.box.addWidget(frame)
        self.box.addLayout(row(button("Restore defaults", self._defaults), None))
        where = label(f"Your history and preferences are stored only in:\n{folder}", "dim", wrap=True)
        where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.box.addWidget(where)
        self.box.addStretch(1)

    def _section(self, title, rows, switches=(), note="") -> None:
        frame, box = card(margin=20)
        box.addWidget(label(title, "heading"))
        for key, name in switches:
            self._switch(box, key, name)
        form = QFormLayout()
        form.setHorizontalSpacing(24); form.setVerticalSpacing(10)
        for key, name, suffix in rows:
            w = QDoubleSpinBox()
            fine = key in ("phone_confidence", "speech_sensitivity")
            w.setDecimals(2 if fine else 0)
            w.setSingleStep(0.05 if fine else 1)
            w.setRange(*LIMITS[key])
            w.setSuffix(suffix)
            w.setFixedWidth(120)
            w.setAccessibleName(f"{title}: {name}")
            w.setValue(getattr(self.settings, key))
            w.valueChanged.connect(lambda v, k=key: self._set(k, round(v, 2)))
            form.addRow(label(name), w)
            self.fields[key] = w
        box.addLayout(form)
        box.addWidget(label(note, "dim", wrap=True))
        self.box.addWidget(frame)

    def _switch(self, box, key, name) -> None:
        w = QCheckBox(name)
        w.setChecked(getattr(self.settings, key))
        w.toggled.connect(lambda on, k=key: self._set(k, on))
        box.addWidget(w)
        self.switches[key] = w

    def _set(self, key, value) -> None:
        if getattr(self.settings, key) != value:
            setattr(self.settings, key, value)
            self.save_settings()
            if key == "diagnostics":
                self.diagnostics.emit(value)

    def _defaults(self) -> None:
        fresh = type(self.settings)()
        for key, w in self.fields.items():
            w.setValue(getattr(fresh, key))
        for key, w in self.switches.items():
            w.setChecked(getattr(fresh, key))
