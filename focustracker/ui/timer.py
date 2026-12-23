"""The compact timer that sits beside your work. It never takes keyboard focus by
itself: prompts appear inside this window and can be ignored."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QGridLayout, QLineEdit, QProgressBar, QVBoxLayout,
                               QWidget)

from .. import mac
from ..model import (AWAY, BREAK, OTHER, PHONE, STUDYING, TALK, US, fmt_clock, fmt_dur, fmt_pct)
from .widgets import Dot, button, card, hhmm, label, row

PENDING_SHOWN = 3 * US
PENDING = {"phone": "Phone in view", "away": "No face in view", "down": "Looking down",
           "side": "Turned away", "talk": "Possible conversation", "speech": "Speech-like movement"}
# One extra way out of a false alarm, depending on what caused it.
FIXES = (({"phone"}, "resting", "That is my phone resting on the desk",
          "Restores the time and ignores the phone in this place"),
         ({"talk", "speech"}, "aloud", "I am reading aloud. Ignore it this session",
          "Restores the time and ignores speech while you face the screen, until the session ends"),
         ({"down", "side"}, "facing", "I am facing the screen now. Use this posture",
          "Restores the time and takes your posture right now as the normal one"))


class TimerWindow(QWidget):
    toggle = Signal()
    finish = Signal()
    stop_camera = Signal()
    start_camera = Signal()
    go_manual = Signal()
    labelled = Signal(str, str, object)       # interval id, label, note or None
    resting = Signal(str)
    aloud = Signal(str)
    facing = Signal(str)
    second = Signal(str)
    diagnose = Signal()
    pinned = Signal(bool)

    def __init__(self, simulated: bool = False):
        super().__init__(None, Qt.WindowType.Window)
        self.setWindowTitle("Focus Tracker")
        self.subject = None                   # interval the prompt is about
        self.dismissed: set[str] = set()
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 14)
        box.setSpacing(8)
        box.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        strut = QWidget()                     # keeps the width constant while the height adapts
        strut.setFixedSize(316, 0)
        box.addWidget(strut)
        if simulated:
            box.addWidget(label("SIMULATED DATA. Not your history.", "dim"))
        self.dot, self.status = Dot(), label("", wrap=True)
        self.status.setAccessibleName("Status")
        self.pin = QCheckBox("On top")
        self.pin.setToolTip("Keep this window above other windows")
        self.pin.toggled.connect(self._pin)
        line = row(self.dot, self.status, self.pin)
        line.setStretch(1, 1)
        box.addLayout(line)
        self.goal = label("", "dim")
        box.addWidget(self.goal)

        self.focused, self.elapsed = label("0:00:00", "clock"), label("0:00:00", "clock2")
        self.percent, self.score_note = label("–", "clock2"), label("", "dim")
        self.focused_name = label("Focused", "dim")
        left, right = QVBoxLayout(), QGridLayout()
        left.setSpacing(0)
        left.addWidget(self.focused); left.addWidget(self.focused_name)
        right.setVerticalSpacing(1); right.setHorizontalSpacing(8)
        A = Qt.AlignmentFlag
        right.addWidget(label("Elapsed", "dim"), 0, 0, A.AlignRight); right.addWidget(self.elapsed, 0, 1, A.AlignRight)
        right.addWidget(label("Score", "dim"), 1, 0, A.AlignRight); right.addWidget(self.percent, 1, 1, A.AlignRight)
        right.addWidget(self.score_note, 2, 0, 1, 2, A.AlignRight)
        box.addLayout(row(left, None, right))
        self.target_bar = QProgressBar()
        self.target_bar.setTextVisible(False)
        self.target_bar.setFixedHeight(4)
        self.target_text = label("", "dim")
        box.addWidget(self.target_bar)
        box.addWidget(self.target_text)

        self.main = button("Pause", self.toggle.emit, "primary", "Press P in this window")
        self.done = button("Finish", self.finish.emit, hint="End the session and open the summary")
        self.camera_dot, self.camera_text = Dot(), label("", "dim")
        self.camera_button = button("Stop camera", self._camera_pressed, "link")
        controls = row(self.main, self.done)
        controls.setStretch(0, 1); controls.setStretch(1, 1)
        box.addLayout(controls)
        self.camera_row = QWidget()
        line = row(self.camera_dot, self.camera_text, None, self.camera_button)
        line.setContentsMargins(0, 0, 0, 0)
        self.camera_row.setLayout(line)
        box.addWidget(self.camera_row)

        self.trouble, inner = card("notice", 12)
        self.trouble_text = label("", wrap=True)
        inner.addWidget(self.trouble_text)
        inner.addLayout(row(button("Continue manually", self.go_manual.emit),
                            button("Try again", self.start_camera.emit), None))
        box.addWidget(self.trouble)

        self.unsaved, inner = card("notice", 12)
        self.unsaved_text = label("", wrap=True)
        self.unsaved_text.setMaximumWidth(292)
        inner.addWidget(self.unsaved_text)
        self.unsaved.hide()
        box.addWidget(self.unsaved)

        self.prompt, inner = card("prompt", 12)
        self.prompt_text = label("", wrap=True)
        inner.addWidget(self.prompt_text)
        grid = QGridLayout()
        grid.setSpacing(6)
        self.chips = {}
        for i, (key, text) in enumerate(((STUDYING, "Still studying"), (PHONE, "Phone"), (BREAK, "Break"),
                                         (AWAY, "Away"), (OTHER, "Other…"), ("later", "Review later"),
                                         (TALK, "Conversation"))):
            b = button(text, lambda k=key: self._chip(k), "chip")
            self.chips[key] = b
            grid.addWidget(b, i // 3, i % 3)
        inner.addLayout(grid)
        self.note = QLineEdit()
        self.note.setPlaceholderText("What was it? Press Return to save")
        self.note.setAccessibleName("Note for other interruption")
        self.note.returnPressed.connect(self._note_done)
        inner.addWidget(self.note)
        self.rest = button("", self._rest, "link")
        self.fix = "resting"
        inner.addWidget(self.rest, 0, A.AlignLeft)
        self.offer_second = lambda: False     # the app knows whether a second screen is set
        self.screen = button("That is my second screen. Remember it", lambda: self.second.emit(self.subject), "link",
                             "Restores the time and stops reporting that direction")
        inner.addWidget(self.screen, 0, A.AlignLeft)
        self.more = label("", "dim")
        inner.addWidget(self.more)
        box.addWidget(self.prompt)

        self.status.setMaximumWidth(216)
        self.trouble_text.setMaximumWidth(292)
        self.prompt_text.setMaximumWidth(292)
        QShortcut(QKeySequence(Qt.Key.Key_P), self, self.toggle.emit)
        QShortcut(QKeySequence(Qt.Key.Key_D), self, self.diagnose.emit)
        self.on_close = None

    # ---- display ----
    def open_for(self, session, on_top: bool) -> None:
        self.dismissed.clear()
        self.subject = None
        self.goal.setText(self.goal.fontMetrics().elidedText(session.goal, Qt.TextElideMode.ElideRight, 312))
        self.pin.setChecked(on_top)
        self.show()
        self._pin(on_top)
        self.main.setFocus()

    def refresh(self, live, link) -> None:
        engine, session, now = live.engine, live.session, live.now()
        s = live.summary()
        self.focused.setText(fmt_clock(s.focused))
        self.elapsed.setText(fmt_clock(s.elapsed))
        self.percent.setText(fmt_pct(s.percent))
        self.score_note.setText("provisional" if s.provisional else "")
        self.focused_name.setText("Focused, estimated" if session.mode == "camera" else "Focused")
        for w in (self.target_bar, self.target_text):
            self._show(w, session.target > 0)
        if session.target:
            self.target_bar.setValue(min(100, int(100 * s.focused / session.target)))
            left = session.target - s.focused
            self.target_text.setText(f"{fmt_dur(-(-left // (60 * US)) * 60 * US)} to your target" if left > 0 else "Target reached")
        self._status(live, link, now)
        self._camera(session, engine, link)
        self._prompt(live)
        self._saving(live)

    def _saving(self, live) -> None:
        over = live.engine.finished
        self.main.setEnabled(not over)
        self.done.setText("Save again" if over else "Finish")
        self._show(self.unsaved, bool(live.save_error))
        if live.save_error:
            self.unsaved_text.setText(
                f"This session is finished but not saved ({live.save_error}). It is kept here. "
                "Free some disk space or close other programs using the file, then press Save again."
                if over else
                f"Recent changes are not saved ({live.save_error}). Timing continues and saving is retried.")

    def _status(self, live, link, now) -> None:
        e, open_ = live.engine, live.engine.open
        since = f"since {hhmm(live.session, open_.start)}" if open_ else ""
        if e.status == "finished":
            text, look = "Finished, not saved yet", ("pause", "phone")
        elif e.status == "paused":
            text = (f"Paused by you {since}" if open_.source == "manual" else f"Paused {since}. Press Resume")
            look = ("pause", "dim")
        elif e.status == "interrupted":
            back = e.clear_since is not None
            text = "Welcome back. Resuming shortly" if back else f"Paused: {open_.describe()} {since}"
            look = ("pause", "good" if back else "phone")
        else:
            text, look = "Focusing", ("on", "good")
            building = e.pending(now)
            if building and building[1] >= PENDING_SHOWN:
                text = f"Focusing. {PENDING[building[0]]} for {building[1] // US} s"
        self.dot.show_as(*look)
        if self.status.text() != text:
            self.status.setText(text)
        self.main.setText("Resume" if open_ else "Pause")

    def _camera(self, session, engine, link) -> None:
        self._show(self.camera_row, session.mode == "camera" and (not engine.finished or link.releasing))
        on = link.state not in ("off", "failed")
        text = {"off": "Camera off", "asking": "Camera: waiting for permission", "starting": "Camera starting",
                "on": "Camera on", "lost": "Camera on, no picture", "closing": "Camera is closing",
                "failed": "Camera off after a problem"}[link.state]
        if link.releasing:
            text = "Camera not closing. Quit to release it" if link.stuck else "Camera is closing"
        self._show(self.camera_button, not link.releasing)
        self.camera_text.setText(text)
        self.camera_dot.show_as("on" if on else "off", {"on": "good", "lost": "phone", "closing": "phone"}.get(link.state, "dim"))
        self.camera_button.setText("Stop camera" if on else "Turn camera on")
        self._camera_is_on = on
        missing = engine.camera and engine.lost and engine.status == "interrupted"
        self._show(self.trouble, missing)
        if missing:
            self.trouble_text.setText((link.message or "No usable picture is arriving.")
                                      + " The time since then is marked for review.")

    def _prompt(self, live) -> None:
        e = live.engine
        waiting = [iv for iv in live.to_review() if iv.id not in self.dismissed]
        held = e.open if e.open and e.open.source == "manual" and e.open.id not in self.dismissed else None
        subject = held or (waiting[-1] if waiting else None)
        changed = (subject.id if subject else None) != self.subject
        self.subject = subject.id if subject else None
        self._show(self.prompt, subject is not None)
        if subject is None:
            return
        if changed:
            self.note.hide()
            self.note.clear()
        start, end = subject.start, subject.end
        length = fmt_dur((live.now() if end is None else end) - start)
        when = hhmm(live.session, start, True)
        what = subject.describe()
        self.prompt_text.setText(
            f"This pause ({length}) counts as a planned break. Change it if it was something else."
            if held and held.label == BREAK else
            f"{what[0].upper()}{what[1:]}, from {when} ({length}). What was it?")
        for key, chip in self.chips.items():
            chip.setCheckable(key == subject.label)
            chip.setChecked(key == subject.label)
        self._show(self.chips[TALK], bool({"talk", "speech"} & set(subject.causes)))
        fix = next((f for f in FIXES if f[0] & set(subject.causes)), None)
        self._show(self.rest, fix is not None and subject.end is None)
        if fix:
            _, self.fix, text, hint = fix
            self.rest.setText(text)
            self.rest.setToolTip(hint)
            self.rest.setAccessibleDescription(hint)
        self._show(self.screen, "side" in subject.causes and subject.end is None and self.offer_second())
        others = len(live.to_review()) - (subject.label == "unresolved")
        self._show(self.more, others > 0)
        self.more.setText(f"{others} more to review at the end")

    @staticmethod
    def _show(w, on: bool) -> None:
        if w.isVisibleTo(w.parentWidget()) != on:
            w.setVisible(on)

    # ---- actions ----
    def _camera_pressed(self) -> None:
        (self.stop_camera if self._camera_is_on else self.start_camera).emit()

    def _chip(self, key: str) -> None:
        if not self.subject:
            return
        if key == OTHER:
            self.note.show()
            self.note.setFocus()
            return
        subject = self.subject
        self.dismissed.add(subject)
        if key != "later":
            self.labelled.emit(subject, key, None)

    def _note_done(self) -> None:
        if self.subject:
            self.dismissed.add(self.subject)
            self.labelled.emit(self.subject, OTHER, self.note.text().strip())
            self.main.setFocus()

    def _rest(self) -> None:
        if self.subject:
            getattr(self, self.fix).emit(self.subject)

    def _pin(self, on: bool) -> None:
        if self.windowHandle():
            self.windowHandle().setFlag(Qt.WindowType.WindowStaysOnTopHint, on)
            if QGuiApplication.platformName() == "cocoa":
                mac.float_over_full_screen(self.winId(), on)
        self.pinned.emit(on)

    def closeEvent(self, event) -> None:
        if self.on_close and not self.on_close():
            event.ignore()                    # the session could not be saved; keep it in sight
        else:
            event.accept()
