"""The whole app without a screen or a camera. Observations are injected."""
import time

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from focustracker import live as live_module
from focustracker.accounting import summarize
from focustracker.cues import Detection
from focustracker.model import US
from focustracker.ui import theme, window
from focustracker.ui.demo import FACE, HELD, SimulatedWorker, seed_history
from tests.conftest import FakeClock


class ScriptedWorker(QObject):
    observed = Signal(object, bool, bool, object)
    preview = Signal(object)
    ready = Signal()
    lost = Signal(str)
    failed = Signal(str)
    made = []

    def __init__(self, interpreter, settings):
        super().__init__()
        self.interpreter, self.running, self.want_preview = interpreter, False, False
        self.made.append(self)

    def start(self): self.running = True
    def stop(self): self.running = False
    def isRunning(self): return self.running
    def see(self, clock, face=True, phone=False):
        d = Detection([FACE] if face else [], [HELD] if phone else [])
        self.observed.emit(clock.now(), *self.interpreter.read(d), d)


@pytest.fixture
def ft(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    theme.apply(app, dark=False)
    clock = FakeClock()
    monkeypatch.setattr(live_module.LiveSession.begin.__func__, "__defaults__", (clock,))
    monkeypatch.setattr(live_module.LiveSession.carry_on.__func__, "__defaults__", (clock,))
    monkeypatch.setattr(window.clock, "wall", clock.wall)
    ScriptedWorker.made.clear()
    f = window.FocusApp(tmp_path, make_worker=ScriptedWorker)
    f.pulse.stop()                       # tests drive time
    f.clock = clock
    f.main.show()
    yield f
    f.shutdown()
    app.removeEventFilter(f)
    f.main.close(); f.timer.on_close = None; f.timer.close()


def click(b): QTest.mouseClick(b, Qt.MouseButton.LeftButton)


def play(f, seconds, step=.3, **seen):
    for _ in range(round(seconds / step)):
        f.clock.run(step)
        ScriptedWorker.made[-1].see(f.clock, **seen)
        f._tick()


def camera_session(f):
    click(f.start.camera); click(f.start.go)
    assert f.stack.currentWidget() is f.setup and not ScriptedWorker.made   # still off
    click(f.setup.power)
    ScriptedWorker.made[-1].see(f.clock)
    assert f.link.state == "on" and f.setup.go.isEnabled()
    click(f.setup.go)
    assert f.live and f.timer.isVisible() and not f.main.isVisible()


def test_manual_session_end_to_end(ft):
    ft.start.goal.setText("Chapter 4"); ft.start.target.setValue(60)
    click(ft.start.go)
    ft.clock.run(600); ft._tick()
    assert ft.timer.focused.text() == "0:10:00" and ft.timer.percent.text() == "100.0%"
    assert not ft.timer.camera_row.isVisible() and not ScriptedWorker.made
    QTest.keyClick(ft.timer.main, Qt.Key.Key_Space)
    ft.clock.run(300); ft._tick()
    assert ft.timer.main.text() == "Resume" and ft.timer.focused.text() == "0:10:00"
    click(ft.timer.main)
    ft.clock.run(100); ft._tick(); click(ft.timer.done)
    assert ft.stack.currentWidget() is ft.review and ft.main.isVisible() and not ft.timer.isVisible()
    assert ft.review.hero.text() == "70.0%" and "Planned break" in ft.review.table.item(0, 3).text()


def test_camera_pause_prompt_return_and_labels(ft):
    camera_session(ft)
    play(ft, 30)
    play(ft, 5, phone=True)
    assert "Phone in view" in ft.timer.status.text() and not ft.timer.prompt.isVisible()
    play(ft, 8, phone=True)
    assert ft.live.engine.status == "interrupted" and ft.timer.prompt.isVisible()
    play(ft, 10)                                          # prompt ignored: returns anyway
    assert ft.live.engine.status == "running" and ft.timer.prompt.isVisible()
    click(ft.timer.chips["phone"])
    assert not ft.timer.prompt.isVisible()
    play(ft, 15, phone=True)
    click(ft.timer.chips["studying"])
    assert ft.live.engine.status == "running"
    play(ft, 30, phone=True)
    assert len(ft.live.engine.intervals) == 2 and not ft.timer.prompt.isVisible()
    play(ft, 3); play(ft, 20, face=False)
    click(ft.timer.chips["other"])
    QTest.keyClicks(ft.timer.note, "Door bell"); QTest.keyClick(ft.timer.note, Qt.Key.Key_Return)
    assert ft.live.engine.intervals[-1].note == "Door bell"
    play(ft, 10); click(ft.timer.done)
    labels = [e.label for e in ft.review.events]
    assert labels == ["phone", "studying", "other"]
    assert not ScriptedWorker.made[-1].running            # camera released at the end
    assert "Door bell" in ft.review.by_time.text()


def test_camera_failure_offers_manual_timing(ft):
    camera_session(ft)
    play(ft, 10)
    ScriptedWorker.made[-1].failed.emit("Detection stopped: test")
    ft._tick()
    assert ft.timer.trouble.isVisible() and ft.link.state == "failed"
    ft.clock.run(20); ft._tick(); ft.go_manual()
    assert ft.live.engine.status == "running" and not ft.timer.trouble.isVisible()
    ft.clock.run(100); ft._tick()
    assert "Camera off" in ft.timer.camera_text.text()
    ft.start_camera(); ScriptedWorker.made[-1].see(ft.clock)
    assert ft.link.state == "on"
    play(ft, 5); click(ft.timer.camera_button)
    assert not ScriptedWorker.made[-1].running and ft.live.engine.status == "running"
    ft.finish()
    assert summarize(ft.review.session.elapsed, ft.review.events).to_review == 1


def test_late_signals_from_a_stopped_camera_are_ignored(ft):
    camera_session(ft)
    old = ScriptedWorker.made[-1]
    ft.stop_camera()
    old.see(ft.clock); old.lost.emit("late")
    assert ft.link.state == "off"


def test_resting_phone_from_the_prompt(ft):
    camera_session(ft)
    play(ft, 13, phone=True)
    click(ft.timer.rest)
    assert len(ft.link.interpreter.resting) == 1 and ft.live.engine.status == "running"
    play(ft, 60, phone=True)
    assert len(ft.live.engine.intervals) == 1 and ft.live.engine.intervals[0].label == "studying"


def test_review_edits(ft):
    click(ft.start.go)
    ft.clock.run(3600); ft.toggle(); ft.clock.run(1800); ft.toggle(); ft.clock.run(1800); ft.finish()
    r = ft.review
    assert r.hero.text() == "75.0%"
    r.select(r.events[0].id)
    r.kind.setCurrentIndex(r.kind.findData("studying")); r.kind.activated.emit(0)
    assert r.hero.text() == "100.0%"
    click(r.undo_button); assert r.hero.text() == "75.0%"
    r.select(r.events[0].id)
    r.end.setDateTime(r.end.dateTime().addSecs(-900)); r.end.editingFinished.emit()
    assert r.hero.text() == "87.5%"
    r.end.setDateTime(r.start.dateTime().addSecs(-5)); r.end.editingFinished.emit()
    assert r.error.isVisible() and r.hero.text() == "87.5%"        # refused, nothing changed
    click(r.add_button)
    assert r.save_new.isVisible() and not r.remove_button.isVisible()
    r.start.setDateTime(r.start.dateTime().addSecs(-3600 + 300 + 1200)); click(r.save_new)
    assert len(r.events) >= 1 and sum(e.end - e.start for e in r.events) < r.session.elapsed
    saved = ft.store.events(r.session.id)
    assert [(e.start, e.end, e.label) for e in saved] == [(e.start, e.end, e.label) for e in r.events]
    n = len(r.events); r.select(r.events[-1].id); click(r.remove_button)
    assert len(r.events) == n - 1
    r.select(r.events[0].id); click(r.trim_button)
    assert r.session.elapsed == 3600 * US and r.hero.text() == "100.0%"


def test_continue_marks_the_gap(ft):
    click(ft.start.go); ft.clock.run(600); ft.finish()
    ft.clock.run(300)
    click(ft.review.continue_button)
    ft.clock.run(100); ft.finish()
    m = summarize(ft.review.session.elapsed, ft.review.events)
    assert m.unresolved == 300 * US and m.focused == 700 * US and m.elapsed == 1000 * US


def test_continued_camera_session_starts_with_the_camera_off(ft):
    camera_session(ft); play(ft, 20); ft.finish()
    used = len(ScriptedWorker.made)
    ft.clock.run(60); click(ft.review.continue_button)
    ft.clock.run(30); ft._tick()
    assert len(ScriptedWorker.made) == used and ft.live.engine.status == "running"
    assert ft.timer.camera_button.text() == "Turn camera on"
    click(ft.timer.camera_button); play(ft, 5)
    assert ft.link.state == "on"


def test_history_delete_export_and_warning(ft, tmp_path, monkeypatch):
    seed_history(ft.store)
    ft.show_history()
    assert ft.history.table.rowCount() == 4
    asked = []
    monkeypatch.setattr(ft, "_ask", lambda title, text, *a: asked.append(text) or a[0])
    monkeypatch.setattr(window.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "o.csv"), ""))
    ft.export()
    assert "personal" in asked[0] and "Doorbell" not in (tmp_path / "o.csv").read_text()
    ft.history.table.selectRow(0); click(ft.history.delete_button)
    assert ft.history.table.rowCount() == 3
    ft.delete_all()
    assert ft.history.table.rowCount() == 0 and ft.history.hero.text() == "–"


def test_quit_during_session_saves_and_releases(ft):
    camera_session(ft)
    play(ft, 20)
    ft.timer.close()
    assert ft.live is None and not ScriptedWorker.made[-1].running
    assert ft.store.finished()[0].status == "done"


def test_dark_theme_and_pages_render(ft):
    seed_history(ft.store)
    theme.apply(QApplication.instance(), dark=True)
    ft.show_history(); assert not ft.main.grab().isNull()
    ft.stack.setCurrentWidget(ft.preferences); assert not ft.main.grab().isNull()
    ft.preferences.fields["away_s"].setValue(20)
    assert ft.settings.away_s == 20


def test_prompts_do_not_activate_the_window(ft):
    camera_session(ft)
    other = ft.main; other.show(); other.activateWindow()
    QCoreApplication.processEvents()
    before = QApplication.activeWindow()
    play(ft, 13, phone=True)
    QCoreApplication.processEvents()
    assert ft.timer.prompt.isVisible() and QApplication.activeWindow() is before
