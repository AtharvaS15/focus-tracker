"""The application object: connects pages, the running session, camera and store."""
from __future__ import annotations

import sqlite3
from math import dist
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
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
from .timer import LARGE, PENDING_SHOWN, TimerWindow, onto_screen, read_place
from .widgets import label

CONTINUE_WITHIN = 12 * 3600 * US
EXIT_WAIT_S = 3.0
IDLE_MS = 60_000                          # without a session there is nothing to update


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

        self.main = QMainWindow(None, Qt.WindowType.Window | Qt.WindowType.ExpandedClientAreaHint
                                | Qt.WindowType.NoTitleBarBackgroundHint)
        self.main.setWindowTitle("Focus Tracker")
        self.main.setMinimumSize(660, 560)
        self.main.resize(LARGE.usual)
        holder, self.stack = QWidget(), QStackedWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        if self.link.simulated:
            banner = label("Simulated data. The camera is not used, and nothing here is saved to your history.", "small")
            banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
            banner.setContentsMargins(0, 8, 0, 0)
            box.addWidget(banner)
        self.camera_banner = QWidget()        # outside a session, where no timer shows it
        inner = QVBoxLayout(self.camera_banner)
        inner.setContentsMargins(40, 12, 40, 0)
        self.camera_banner_text = label("", wrap=True)
        inner.addWidget(self.camera_banner_text)
        self.camera_banner.hide()
        box.addWidget(self.camera_banner)
        box.addWidget(self.stack)
        self.main.setCentralWidget(holder)
        self.start, self.setup = StartPage(self.settings, self.save_settings), SetupPage(self.link, self.settings, self.save_settings)
        self.review, self.history = ReviewPage(self.store, self.settings), HistoryPage(self.settings)
        self.preferences = PreferencesPage(self.settings, self.save_settings, folder)
        for page in (self.start, self.setup, self.review, self.history, self.preferences):
            self.stack.addWidget(page)
        self.timer = TimerWindow(self.link, self.settings)
        self.timer.is_paced = lambda: self.pulse.isActive()
        self.timer.on_stale = self._tick
        self.timer.viewing.connect(self.link.set_view)
        self.timer.changed.connect(self.save_settings)
        self.timer.on_close = self._timer_closed
        self.diagnostics = DiagnosticsWindow(self.settings, self.link)
        self.diagnostics.closed.connect(lambda: self.preferences.switches["diagnostics"].setChecked(False))
        self.preferences.diagnostics.connect(self._diagnostics_changed)

        self.start.begin.connect(self.begin)
        self.start.history.connect(self.show_history)
        self.start.preferences.connect(self.show_preferences)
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
        self.pulse.timeout.connect(self._tick)
        self.pulse.start(IDLE_MS)
        self._shown = None                    # what the timer showed, apart from the time

        QShortcut(QKeySequence(Qt.Key.Key_Escape), self.main, self._back)
        app = QApplication.instance()
        app.installEventFilter(self)
        app.aboutToQuit.connect(self.shutdown)
        self._review_from = "start"
        place = read_place(self.settings.window_place, self.main.minimumSize())
        if place:
            self.main.setGeometry(onto_screen(place, [s.availableGeometry() for s in QGuiApplication.screens()]))
        self.main.installEventFilter(self)
        self.show_start()
        if recovered:
            self.start.show_recovered(recovered[0])

    # ---- navigation ----
    def save_settings(self) -> None:
        self.settings.save(self.settings_path)

    def _back(self) -> None:
        """Escape leaves a page the way its Back button does."""
        page = self.stack.currentWidget()
        if page is self.setup:
            self._leave_setup()
        elif page is self.review:
            self._review_done()
        elif page is not self.start:
            self.show_start()

    def _remember_main(self) -> None:
        """The pages and the large timer share one place, so that they feel like one window."""
        if self.main.isVisible() and not self.main.windowState() & (Qt.WindowState.WindowFullScreen
                                                                    | Qt.WindowState.WindowMaximized):
            g = self.main.geometry()
            self.settings.window_place = dict(x=g.x(), y=g.y(), w=g.width(), h=g.height())
            self.save_settings()

    def show_start(self) -> None:
        self.start.sync()
        self.start.show_week(weighted([self.store.summary(s) for s in self.store.recent(7)]))
        self.stack.setCurrentWidget(self.start)
        self.start.goal.setFocus()

    def show_preferences(self) -> None:
        self.preferences.sync()
        self.stack.setCurrentWidget(self.preferences)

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
        self.setup.leave()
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
        self.setup.leave()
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
        self._remember_main()
        self.timer.open_for(live.session, self.settings.always_on_top)
        self._refresh()
        self._plan_pulse()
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
        self.recent_detections = []
        self.allow_sleep_again()
        self.timer.remember_place()
        self.save_settings()
        large = None if self.timer.compact else read_place(self.settings.window_place, self.main.minimumSize())
        self.timer.hide()
        if self.timer.isFullScreen():
            self.timer.setWindowState(Qt.WindowState.WindowNoState)
        if not self.quitting:
            self.stack.setCurrentWidget(self.start)
            self.open_session(session.id)
            if large:
                self.main.setGeometry(onto_screen(large, [s.availableGeometry() for s in QGuiApplication.screens()]))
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
            self.link.start(preview=self.timer.watching())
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
            self._learn_posture(2)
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

    def _recent_readings(self, seconds: float = 2, least: int = 6) -> list:
        """The readings of the last seconds, but not fewer than `least`."""
        found = self.recent_detections
        early = found[-1].stamp - int(seconds * US) if found else 0
        return [d.reading for i, d in enumerate(found) if (d.stamp > early or i >= len(found) - least) and d.reading]

    def _learn_posture(self, seconds: float) -> None:
        recent = self._recent_readings(seconds)
        posture = Baseline.learn(recent, self.link.interpreter.behavior.baseline) if len(recent) >= 6 else None
        if posture:
            self.link.set_posture(posture)
            self.save_settings()

    def _observed(self, stamp, face, phone, detection) -> None:
        if self.live:
            detection.stamp = stamp
            self.recent_detections.append(detection)
            del self.recent_detections[:-30]
            if self.settings.watch_posture and self.link.interpreter.behavior.baseline is None:
                self._learn_posture(3)        # Start was pressed before a steady look at the screen
            self.live.observe(stamp, face, phone, detection.behavior)
            if self._state() != self._shown:
                self._refresh()
            self.timer.show_sample(detection)
        if self.settings.diagnostics and self.diagnostics.isVisible():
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
        self._plan_pulse()

    def _plan_pulse(self) -> None:
        """The clock shows seconds, so it is updated once a second, just after the second
        changed. Everything else is shown when it happens; see _observed."""
        if self.pulse.isActive():
            self.pulse.setInterval(1060 - self.live.now() // 1000 % 1000 if self.live else IDLE_MS)

    def _state(self):
        """What the timer shows besides times."""
        e = self.live.engine
        cue = e.pending(self.live.now())
        return e.revision, e.status, e.lost, e.clear_since is None, cue and cue[1] >= PENDING_SHOWN and cue[0]

    def _refresh(self) -> None:
        if self.live:
            e = self.live.engine
            self.link.set_idle(e.latched and not e.finished)
            self._shown = self._state()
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
    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.Quit:
            self.quitting = True
        elif obj is self.main:
            if kind == QEvent.Type.Close:
                self._remember_main()
            elif kind == QEvent.Type.Show and QGuiApplication.platformName() == "cocoa":
                mac.black_title_bar(self.main.winId())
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
