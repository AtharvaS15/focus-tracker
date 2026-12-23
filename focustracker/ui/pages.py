"""Start, camera setup, history and preferences pages."""
from __future__ import annotations

from datetime import datetime, timedelta

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox,
                               QFormLayout, QHeaderView, QLineEdit, QSpinBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import mac
from ..accounting import weighted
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
                           ("phone", (button("Phone is resting here", self._calibrate,
                                             hint="Leave the phone where it normally lies, then press"),
                                      button("Forget", self._forget, "link", "Forget the resting place"))),
                           ("area", (button("Whole picture", self._reset_area, "link"),))):
            dot, text = Dot(), label("", wrap=True)
            line = row(dot, text, *(extra or ()))
            line.setStretch(1, 1)
            box.addLayout(line)
            self.marks[key] = (dot, text)
        self.box.addWidget(checks)
        self.person = QCheckBox("I will be looking down at paper (count my upper body when my face is hidden)")
        self.person.toggled.connect(self._person)
        self.box.addWidget(self.person)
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


class PreferencesPage(Page):
    back = Signal()
    ROWS = [("away_s", "Pause after no face for", " s"), ("phone_s", "Pause after a phone is in view for", " s"),
            ("clear_s", "Resume after all clear for", " s"),
            ("samples_per_s", "Pictures analysed per second", ""),
            ("phone_confidence", "Phone detection confidence", "")]

    def __init__(self, settings, save_settings, folder):
        super().__init__()
        self.settings = settings
        self.box.addLayout(row(label("Preferences", "title"), None, button("Back", self.back.emit, "link")))
        frame, box = card(margin=20)
        form = QFormLayout()
        form.setHorizontalSpacing(24); form.setVerticalSpacing(12)
        self.fields = {}
        for key, name, suffix in self.ROWS:
            w = QDoubleSpinBox()
            fine = key == "phone_confidence"
            w.setDecimals(2 if fine else 0)
            w.setSingleStep(0.05 if fine else 1)
            w.setRange(*LIMITS[key])
            w.setSuffix(suffix)
            w.setFixedWidth(120)
            w.setAccessibleName(name)
            w.setValue(getattr(settings, key))
            w.valueChanged.connect(lambda v, k=key: (setattr(settings, k, round(v, 2)), save_settings()))
            form.addRow(label(name), w)
            self.fields[key] = w
        box.addLayout(form)
        box.addWidget(label("A lower confidence catches more phones and makes more mistakes. "
                            "Changes apply to the next session.", "dim", wrap=True))
        box.addLayout(row(button("Restore defaults", self._defaults), None))
        self.box.addWidget(frame)
        where = label(f"Your history and preferences are stored only in:\n{folder}", "dim", wrap=True)
        where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.box.addWidget(where)
        self.box.addStretch(1)

    def _defaults(self) -> None:
        fresh = type(self.settings)()
        for key, w in self.fields.items():
            w.setValue(getattr(fresh, key))
