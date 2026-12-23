"""The application object: connects pages, the running session, camera and store."""
from __future__ import annotations

import sqlite3
from math import dist
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QStandardPaths, QTimer
from PySide6.QtWidgets import (QApplication, QFileDialog, QMainWindow, QMessageBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import clock, mac
from ..accounting import weighted
from ..behavior import Baseline
from ..cues import find_resting
from ..live import CannotContinue, LiveSession, can_continue
from ..model import STUDYING, US
from ..settings import Settings
from ..store import Store
from .camera import CameraLink
from .diagnostics import DiagnosticsWindow
from .pages import HistoryPage, PreferencesPage, SetupPage, StartPage
from .review import ReviewPage
from .timer import TimerWindow
from .widgets import card, label

CONTINUE_WITHIN = 12 * 3600 * US
EXIT_WAIT_S = 3.0


class FocusApp(QObject):
    def __init__(self, folder: Path, make_worker=None, seed=None):
        super().__init__()
        self.settings_path = folder / "settings.json"
        self.settings = Settings.load(self.settings_path)
        self.store = Store(folder / "focus.sqlite3")
        recovered = self.store.recover()
        if seed:
            seed(self.store)
        self.link = CameraLink(self.settings, make_worker)
        self.live: LiveSession | None = None
        self.quitting = False
        self.plan = ("", 0)
        self.recent_detections: list = []
        self.allow_sleep_again = lambda: None

        self.main = QMainWindow()
        self.main.setWindowTitle("Focus Tracker")
        self.main.resize(780, 700)
        self.main.setMinimumSize(660, 560)
        holder, self.stack = QWidget(), QStackedWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        if self.link.simulated:
            banner, inner = card("notice", 10)
            inner.addWidget(label("Simulated data. The camera is not used, and nothing here is saved to your history."))
            box.addWidget(banner)
        self.camera_banner, inner = card("notice", 10)      # outside a session, where no timer shows it
        self.camera_banner_text = label("", wrap=True)
        inner.addWidget(self.camera_banner_text)
        self.camera_banner.hide()
        box.addWidget(self.camera_banner)
        box.addWidget(self.stack)
        self.main.setCentralWidget(holder)
        self.start, self.setup = StartPage(), SetupPage(self.link, self.settings, self.save_settings)
        self.review, self.history = ReviewPage(self.store), HistoryPage()
        self.preferences = PreferencesPage(self.settings, self.save_settings, folder)
        for page in (self.start, self.setup, self.review, self.history, self.preferences):
            self.stack.addWidget(page)
        self.timer = TimerWindow(self.link.simulated)
        self.timer.on_close = self._timer_closed
        self.diagnostics = DiagnosticsWindow(self.settings, self.link)
        self.diagnostics.closed.connect(lambda: self.preferences.switches["diagnostics"].setChecked(False))
        self.preferences.diagnostics.connect(self._diagnostics_changed)

        self.start.begin.connect(self.begin)
        self.start.history.connect(self.show_history)
        self.start.preferences.connect(lambda: self.stack.setCurrentWidget(self.preferences))
        self.start.review.connect(self.open_session)
        self.start.carry_on.connect(self.carry_on)
        self.setup.back.connect(self._leave_setup)
        self.setup.use_manual.connect(lambda: self._start_session("manual"))
        self.setup.start.connect(lambda: self._start_session("camera"))
        self.preferences.back.connect(self.show_start)
        self.history.back.connect(self.show_start)
        self.history.opened.connect(self.open_session)
        self.history.delete.connect(self.delete_session)
        self.history.delete_all.connect(self.delete_all)
        self.history.export.connect(self.export)
        self.review.done.connect(self._review_done)
        self.review.delete.connect(self.delete_session)
        self.review.keep_going.connect(self.carry_on)
        t = self.timer
        t.toggle.connect(self.toggle)
        t.finish.connect(self.finish)
        t.stop_camera.connect(self.stop_camera)
        t.start_camera.connect(self.start_camera)
        t.go_manual.connect(self.go_manual)
        t.labelled.connect(self.label_interval)
        t.resting.connect(self.phone_is_resting)
        t.aloud.connect(self.reading_aloud)
        t.facing.connect(self.facing_screen)
        t.second.connect(self.second_screen)
        t.offer_second = lambda: self.link.interpreter.behavior.second is None
        t.diagnose.connect(lambda: self.preferences.switches["diagnostics"].toggle())
        t.pinned.connect(self._pinned)
        self.link.observed.connect(self._observed)
        self.link.trouble.connect(self._trouble)
        self.link.changed.connect(self._refresh)
        self.link.changed.connect(self._camera_stuck)
        self.link.changed.connect(self._diagnostics_changed)
        self.pulse = QTimer(self)
        self.pulse.setInterval(250)
        self.pulse.timeout.connect(self._tick)
        self.pulse.start()

        app = QApplication.instance()
        app.installEventFilter(self)
        app.aboutToQuit.connect(self.shutdown)
        self._review_from = "start"
        self.show_start()
        if recovered:
            self.start.show_recovered(recovered[0])

    # ---- navigation ----
    def save_settings(self) -> None:
        self.settings.save(self.settings_path)

    def show_start(self) -> None:
        self.start.show_week(weighted([self.store.summary(s) for s in self.store.recent(7)]))
        self.stack.setCurrentWidget(self.start)
        self.start.goal.setFocus()

    def show_history(self) -> None:
        self.history.load(self.store)
        self.stack.setCurrentWidget(self.history)
        self.history.table.setFocus()

    def open_session(self, session_id: str) -> None:
        found = self.store.sessions("WHERE id=?", (session_id,))
        if not found:
            return
        self._review_from = "history" if self.stack.currentWidget() is self.history else "start"
        s = found[0]
        now = clock.wall()
        self.review.load(s, now - (s.started_at + s.elapsed) < CONTINUE_WITHIN
                         and can_continue(self.store, s, now))
        self.start.notice.hide()
        self.stack.setCurrentWidget(self.review)

    def _review_done(self) -> None:
        self.show_history() if self._review_from == "history" else self.show_start()

    def _leave_setup(self) -> None:
        self.link.stop()
        self.show_start()

    # ---- session ----
    def begin(self, goal: str, target: int, mode: str) -> None:
        self.plan = (goal, target)
        if mode == "camera":
            self.stack.setCurrentWidget(self.setup)
            self.setup.enter()
        else:
            self._start_session("manual")

    def _start_session(self, mode: str) -> None:
        if self.live:
            return
        if mode == "manual":
            self.link.stop()
        else:
            self.setup.settle_posture()
        self.link.interpreter.behavior.ignore_facing_speech = False
        self.link.set_preview(False)
        self._run(lambda: LiveSession.begin(self.store, self.settings, *self.plan, mode))

    def carry_on(self, session_id: str) -> None:
        found = self.store.sessions("WHERE id=?", (session_id,))
        if found and not self.live:
            self.start.notice.hide()
            self._run(lambda: LiveSession.carry_on(self.store, self.settings, found[0]))

    def _run(self, make) -> None:
        try:
            live = make()
        except CannotContinue as e:
            return self._tell("This session cannot be continued", f"{e} Start a new session instead, so that "
                              "no time is counted twice.")
        except sqlite3.Error as e:
            self.link.stop()
            return self._tell("The session could not start", f"Your history file cannot be written: {e}")
        self.live = live
        self.recent_detections = []
        self.allow_sleep_again = mac.prevent_app_nap()
        self.timer.open_for(live.session, self.settings.always_on_top)
        self._refresh()
        self.main.hide()

    def finish(self) -> bool:
        """End and save the session. The camera is released first, whatever happens
        next. Returns False if the session is still here because it was not saved."""
        self.link.stop()
        if not self.live:
            return True
        try:
            session = self.live.finish()
        except sqlite3.Error:
            self._refresh()                   # shows the problem and a way to retry
            return False
        self.live = None
        self.allow_sleep_again()
        self.timer.hide()
        if not self.quitting:
            self.stack.setCurrentWidget(self.start)
            self.open_session(session.id)
            self.main.show()
            self.main.raise_()
        return True

    def _timer_closed(self) -> bool:
        return self.finish() or self.quitting

    def _camera_stuck(self) -> None:
        self.camera_banner.setVisible(self.link.stuck)
        if self.link.stuck:
            self.camera_banner_text.setText(self.link.message or "The camera is not closing.")

    def toggle(self) -> None:
        if self.live:
            self.live.act("resume" if self.live.engine.open else "pause")
            self._refresh()

    def stop_camera(self) -> None:
        self.link.stop()
        if self.live:
            self.live.act("camera_off")
            self._refresh()

    def start_camera(self) -> None:
        if self.live and not self.live.engine.finished:
            if not self.live.engine.camera:
                self.live.act("camera_on")
            self.link.start(preview=False)
            self._refresh()

    def go_manual(self) -> None:
        self.stop_camera()
        if self.live:
            self.live.act("resume")
            self._refresh()

    def label_interval(self, interval_id: str, kind: str, note) -> None:
        if self.live:
            if kind == STUDYING:
                self.live.act("still_studying", interval_id)
            else:
                self.live.label(interval_id, kind, note)
                rest = self.live.engine.open
                if rest and rest.id != interval_id and rest.start == self.live.engine.t:
                    self.timer.dismissed.add(rest.id)   # the user just answered; ask about the rest later
            self._refresh()

    def phone_is_resting(self, interval_id: str) -> None:
        self.link.interpreter.resting += find_resting(self.recent_detections[-12:])
        self.timer.dismissed.add(interval_id)
        self.label_interval(interval_id, STUDYING, None)

    def reading_aloud(self, interval_id: str) -> None:
        self.link.interpreter.behavior.ignore_facing_speech = True
        self.timer.dismissed.add(interval_id)
        self.label_interval(interval_id, STUDYING, None)

    def facing_screen(self, interval_id: str) -> None:
        behavior = self.link.interpreter.behavior
        place = behavior.locate(self._recent_readings())
        if place and self.settings.second_screen and behavior.second and dist(place, behavior.second) < dist(place, (0, 0)):
            self.link.set_second(place)       # it was the second screen that moved
            self.save_settings()
        else:
            self._learn_posture(6)
        self.timer.dismissed.add(interval_id)
        self.label_interval(interval_id, STUDYING, None)

    def second_screen(self, interval_id: str) -> None:
        """Without a clear view of the face the direction stays unknown, and then turning
        away is not reported at all rather than reported wrongly."""
        self.settings.second_screen = True
        self.link.apply_settings()
        place = self.link.interpreter.behavior.locate(self._recent_readings())
        if place:
            self.link.set_second(place)
        self.save_settings()
        self.timer.dismissed.add(interval_id)
        self.label_interval(interval_id, STUDYING, None)

    def _recent_readings(self, samples: int = 6) -> list:
        return [d.reading for d in self.recent_detections[-samples:] if d.reading]

    def _learn_posture(self, samples: int) -> None:
        recent = self._recent_readings(samples)
        posture = Baseline.learn(recent, self.link.interpreter.behavior.baseline) if len(recent) >= 6 else None
        if posture:
            self.link.set_posture(posture)
            self.save_settings()

    def _observed(self, stamp, face, phone, detection) -> None:
        if self.live:
            self.recent_detections = self.recent_detections[-29:] + [detection]
            if self.settings.watch_posture and self.link.interpreter.behavior.baseline is None:
                self._learn_posture(9)        # Start was pressed before a steady look at the screen
            self.live.observe(stamp, face, phone, detection.behavior)
        if self.settings.diagnostics:
            self.diagnostics.show_sample(stamp, face, phone, detection, self.live)

    def _diagnostics_changed(self, *_) -> None:
        self.link.apply_settings()
        self.diagnostics.setVisible(self.settings.diagnostics and self.link.state in ("starting", "on", "lost"))

    def _trouble(self, _message: str) -> None:
        if self.live and self.live.engine.camera:
            self.live.signal_lost()

    def _tick(self) -> None:
        if self.live:
            self.live.tick()
            self._refresh()

    def _refresh(self) -> None:
        if self.live:
            self.timer.refresh(self.live, self.link)

    def _pinned(self, on: bool) -> None:
        if on != self.settings.always_on_top:
            self.settings.always_on_top = on
            self.save_settings()

    # ---- history ----
    def _ask(self, title: str, text: str, confirm: str, others=()) -> str | None:
        """A question that follows a button press. Returns the pressed button's text."""
        box = QMessageBox(self.main)
        box.setText(title)
        box.setInformativeText(text)
        choices = {box.addButton(t, QMessageBox.ButtonRole.AcceptRole): t for t in (confirm, *others)}
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return choices.get(box.clickedButton())

    def _tell(self, title: str, text: str) -> None:
        """An explanation that follows a button press."""
        box = QMessageBox(self.main)
        box.setText(title)
        box.setInformativeText(text)
        box.exec()

    def delete_session(self, session_id: str) -> None:
        if self._ask("Delete this session?", "Its timeline and notes are removed permanently.", "Delete"):
            self.store.delete(session_id)
            self.show_history() if self.history is self.stack.currentWidget() else self._review_done()

    def delete_all(self) -> None:
        if self._ask("Delete all history?", "Every session, timeline and note is removed permanently.",
                     "Delete everything"):
            self.store.delete_all()
            self.show_history()

    def export(self) -> None:
        choice = self._ask("Export history as CSV",
                           "Goals and notes are personal, and anyone who opens the file can read them.",
                           "Leave out goals and notes", ("Include goals and notes",))
        if not choice:
            return
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        path, _ = QFileDialog.getSaveFileName(self.main, "Export CSV", f"{folder}/focus-history.csv", "CSV (*.csv)")
        if path:
            try:
                self.store.export_csv(path, include_text=choice.startswith("Include"))
            except OSError as e:
                QMessageBox.warning(self.main, "Export failed", str(e))

    # ---- leaving ----
    def eventFilter(self, _obj, event) -> bool:
        if event.type() == QEvent.Type.Quit:
            self.quitting = True
        return False

    def shutdown(self) -> None:
        self.quitting = True
        try:
            self.finish()                     # stops the camera before it saves
        finally:
            self.link.stop()
            self.diagnostics.hide()
            self.pulse.stop()
            self.store.close()
            self.link.wait_released(EXIT_WAIT_S)
