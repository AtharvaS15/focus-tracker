"""Regression tests for the five high-severity findings of the independent review.
Synthetic cameras and disposable databases only."""
import os
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication

from focustracker.accounting import summarize, weighted
from focustracker.cues import Detection
from focustracker.engine import Engine
from focustracker.live import LiveSession
from focustracker.model import US, Interval, Session, fmt_pct
from focustracker.paths import ROOT
from focustracker.settings import Settings
from focustracker.store import Store
from focustracker.ui import window
from focustracker.ui.camera import CameraLink
from focustracker.vision import CameraWorker
from tests.test_ui import ScriptedWorker, camera_session, click, ft, play  # noqa: F401 (fixture)

STATES = {"clear": (True, False), "phone": (True, True), "away": (False, False), "both": (False, True)}


def feed(e, a, b, state, step=0.25):
    for i in range(round((b - a) / step)):
        e.observe(int((a + i * step) * US), *STATES[state])


def rows(e):
    return [(iv.start / US, None if iv.end is None else iv.end / US, iv.label) for iv in e.intervals]


def spin(until, timeout=6.0):
    end = time.monotonic() + timeout
    while not until() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(.005)
    return until()


# ---- H1: persistence failure must not keep the camera running or lose the session ----

def break_store(store, monkeypatch):
    def fail(*_a, **_k):
        raise sqlite3.OperationalError("database or disk is full")
    monkeypatch.setattr(store, "save", fail)


def test_h1_finish_releases_camera_and_keeps_the_session(ft, monkeypatch):
    camera_session(ft)
    play(ft, 60)
    with monkeypatch.context() as m:
        break_store(ft.store, m)
        ft.finish()
        assert not ScriptedWorker.made[-1].running          # released although saving failed
        assert ft.live is not None and ft.timer.isVisible()  # still there to be saved
        assert ft.timer.unsaved.isVisible() and "not saved" in ft.timer.unsaved_text.text().lower()
        before = ft.timer.elapsed.text()
        ft.clock.run(500); ft._tick()
        assert ft.timer.elapsed.text() == before             # waiting to save is not session time
        ft.start_camera(); ft.toggle()                       # a finished session cannot restart anything
        assert len(ScriptedWorker.made) == 1 or not ScriptedWorker.made[-1].running
        ft.finish()                                          # a retry that fails again is harmless
        assert ft.live is not None
    ft.finish()
    assert ft.live is None and not ft.timer.isVisible() and ft.stack.currentWidget() is ft.review
    s, = ft.store.finished()
    assert s.status == "done" and 59 * US < s.elapsed < 62 * US


def test_h1_closing_the_timer_keeps_an_unsaved_session_open(ft, monkeypatch):
    camera_session(ft); play(ft, 20)
    with monkeypatch.context() as m:
        break_store(ft.store, m)
        ft.timer.close()
        assert not ScriptedWorker.made[-1].running
        assert ft.live is not None and ft.timer.isVisible()
    ft.timer.close()
    assert ft.live is None and len(ft.store.finished()) == 1


def test_h1_quit_releases_camera_and_the_session_survives(ft, tmp_path, monkeypatch):
    camera_session(ft)
    play(ft, 30); play(ft, 12, phone=True); play(ft, 13)
    with monkeypatch.context() as m:
        break_store(ft.store, m)
        ft.shutdown()
        assert not ScriptedWorker.made[-1].running
    again = Store(tmp_path / "focus.sqlite3")
    again.recover()
    s, = again.finished()
    assert s.status == "done" and 54 * US < s.elapsed < 57 * US and len(again.events(s.id)) == 1
    again.close()
    assert not list(tmp_path.glob("unsaved-*"))              # personal text is not left lying around


def test_h1_save_failure_during_a_session_is_visible_and_heals(ft, monkeypatch):
    camera_session(ft); play(ft, 10)
    with monkeypatch.context() as m:
        break_store(ft.store, m)
        play(ft, 30)
        assert ft.timer.elapsed.text().startswith("0:00:4") or ft.timer.elapsed.text() == "0:00:39"
        assert ft.timer.unsaved.isVisible()
        ft.toggle()
        assert ft.timer.main.text() == "Resume"              # controls still respond
    ft.clock.run(6); ft._tick()
    assert not ft.timer.unsaved.isVisible()
    assert len(ft.store.events(ft.live.session.id)) == 1


def test_h1_store_survives_a_full_disk_and_a_blocked_commit(tmp_path):
    path = tmp_path / "real.sqlite3"
    store = Store(path)
    s = Session(goal="x", started_at=1, elapsed=US, status="done")
    store.save(s, [])
    pages = store.db.execute("PRAGMA page_count").fetchone()[0]
    big = [Interval(i, i + 1, note="n" * 900) for i in range(200)]
    store.db.execute(f"PRAGMA max_page_count={pages}")
    with pytest.raises(sqlite3.OperationalError, match="full"):
        store.save(s, big)
    store.db.execute("PRAGMA max_page_count=100000")
    store.save(s, big)
    reader = sqlite3.connect(path, isolation_level=None)
    reader.execute("BEGIN"); reader.execute("SELECT count(*) FROM sessions").fetchone()
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        store.save(s, [])                                    # fails at COMMIT, not at BEGIN
    reader.execute("COMMIT"); reader.close()
    store.save(s, big[:1])                                   # the failed transaction is gone
    assert len(store.events(s.id)) == 1
    store.close()


# ---- H2: unknown time never inherits a confirmed label ----

def labelled_phone():
    e = Engine(camera=True)
    feed(e, 0, 10, "clear"); feed(e, 10, 22, "phone")
    e.label(e.open.id, "phone")
    return e


@pytest.mark.parametrize("lose", ["signal_lost", "silence", "sleep"])
def test_h2_outage_after_a_label_is_unresolved(lose):
    e = labelled_phone()
    if lose == "signal_lost":
        e.signal_lost(22 * US)
    elif lose == "silence":
        e.tick(30 * US)
    else:
        e.slept(22 * US, 620 * US)
    feed(e, 622, 640, "clear"); e.finish(640 * US)
    (a, b, first), (c, d, second) = rows(e)
    assert (a, first, d, second) == (10, "phone", 622, "unresolved")
    assert b == c and 21.7 <= b <= 22
    m = summarize(640 * US, e.intervals)
    assert m.provisional and m.by_label["phone"] <= 12 * US and m.unresolved >= 600 * US


def test_h2_label_given_during_an_outage_covers_only_the_past(ft):
    camera_session(ft)
    play(ft, 10); play(ft, 12, phone=True)
    ScriptedWorker.made[-1].lost.emit("test outage")
    ft.clock.run(60); ft._tick()
    click(ft.timer.chips["phone"])
    assert not ft.timer.prompt.isVisible()                   # answered: no instant second prompt
    ft.clock.run(600); ft._tick()
    play(ft, 10); ft.finish()
    m = summarize(ft.review.session.elapsed, ft.review.events)
    assert 71 * US < m.by_label["phone"] < 74 * US
    assert 599 * US < m.unresolved < 602 * US and m.provisional


def test_h2_unlabelled_interruption_stays_one_interval_across_an_outage():
    e = Engine(camera=True)
    feed(e, 0, 10, "clear"); feed(e, 10, 22, "phone")
    e.signal_lost(22 * US)
    feed(e, 100, 110, "phone"); feed(e, 110, 120, "clear")
    assert rows(e) == [(10, 110, "unresolved")] and e.intervals[0].causes == ["phone", "signal"]


def test_h2_manual_pause_is_held_by_the_user_not_the_camera():
    e = Engine(camera=True)
    feed(e, 0, 10, "clear"); e.pause(10 * US)
    e.signal_lost(12 * US); e.slept(20 * US, 500 * US); e.resume(600 * US)
    assert rows(e) == [(10, 600, "break")]


def test_h2_turning_the_camera_off_ends_what_the_label_covers():
    e = labelled_phone()
    e.camera_off(22 * US); e.resume(300 * US)
    assert rows(e) == [(10, 22, "phone"), (22, 300, "unresolved")]
    e = labelled_phone()                                     # "Continue manually" leaves no crumb
    e.camera_off(22 * US); e.resume(22 * US)
    assert rows(e) == [(10, 22, "phone")]


# ---- H3: time belongs to one session only ----

def run_manual(ft, seconds):
    ft.stack.setCurrentWidget(ft.start)
    click(ft.start.go); ft.clock.run(seconds); ft._tick(); ft.finish()
    return ft.review.session.id


def test_h3_older_session_cannot_swallow_a_later_one(ft):
    a = run_manual(ft, 3600); b = run_manual(ft, 3600)
    ft.open_session(a)
    assert ft.review.continue_button.isHidden()
    told = []
    ft._tell = lambda *x: told.append(x)
    ft.carry_on(a)                                           # e.g. from a stale notice
    if ft.live:
        ft.clock.run(3600); ft.finish()
    total = weighted([ft.store.summary(s) for s in ft.store.finished()])
    assert (total.elapsed, total.focused, total.to_review) == (7200 * US, 7200 * US, 0)
    assert told and ft.live is None
    ft.open_session(b)
    assert not ft.review.continue_button.isHidden()          # the latest one still can
    ft.carry_on(b); ft.clock.run(3600); ft._tick(); ft.finish()
    total = weighted([ft.store.summary(s) for s in ft.store.finished()])
    assert total.elapsed == 10800 * US and fmt_pct(total.percent) == "100.0%"


def test_h3_refused_below_the_ui_and_leaves_history_untouched(store, clock):
    def session(seconds):
        live = LiveSession.begin(store, Settings(), "x", 0, "manual", clock)
        clock.run(seconds)
        return live.finish()
    a, b = session(100), session(100)
    before = [(s.id, s.elapsed, s.status) for s in store.finished()]
    with pytest.raises(ValueError):
        LiveSession.carry_on(store, Settings(), a, clock)
    assert [(s.id, s.elapsed, s.status) for s in store.finished()] == before
    store.delete(b.id)
    clock.run(50)
    LiveSession.carry_on(store, Settings(), a, clock).finish()   # nothing in the way any more
    spans = sorted((s.started_at, s.started_at + s.elapsed) for s in store.finished())
    assert all(x[1] <= y[0] for x, y in zip(spans, spans[1:]))


# ---- H4: a capture that will not return ----

class StuckCapture:
    """grab() works until `block` is set, then hangs until `free` is set."""
    def __init__(self):
        self.block, self.free, self.inside = threading.Event(), threading.Event(), threading.Event()
        self.released = False
        self.rng = np.random.default_rng(0)
    def isOpened(self): return True
    def grab(self):
        time.sleep(.005)
        if self.block.is_set():
            self.inside.set()
            self.free.wait(20)
        return True
    def retrieve(self): return True, self.rng.integers(0, 255, (90, 160, 3), np.uint8)
    def release(self): self.released = True


class Quick:
    def detect(self, _): return Detection()
    def close(self): pass


@pytest.fixture
def stuck(ft):
    captures = []

    def make(interpreter, _settings):
        captures.append(StuckCapture())
        return CameraWorker(interpreter, 10, lambda c=captures[-1]: c, Quick)
    link = CameraLink(Settings(), make)
    link.start(preview=False)
    assert spin(lambda: link.state == "on")
    captures[0].block.set()
    assert captures[0].inside.wait(2)
    yield link, captures
    link.stop()
    for c in captures:
        c.free.set()
    assert spin(lambda: not link.releasing)


def test_h4_stop_is_immediate_and_honest(stuck):
    link, (cap,) = stuck
    began = time.monotonic()
    link.stop()
    assert time.monotonic() - began < .5
    assert link.state == "closing" and link.releasing and not cap.released
    cap.free.set()
    assert spin(lambda: link.state == "off")
    assert cap.released and not link.releasing


def test_h4_no_second_camera_until_the_first_is_released(stuck):
    link, captures = stuck
    link.start(preview=False)
    spin(lambda: False, .3)
    assert len(captures) == 1 and link.state == "closing"
    captures[0].free.set()
    assert spin(lambda: link.state == "on")
    assert len(captures) == 2 and captures[0].released


def test_h4_stop_cancels_a_waiting_restart(stuck):
    link, captures = stuck
    link.start(preview=False); link.stop()
    captures[0].free.set()
    assert spin(lambda: link.state == "off")
    spin(lambda: False, .2)
    assert len(captures) == 1 and link.state == "off"


def test_h4_exit_with_a_stuck_capture_saves_and_ends_the_process(tmp_path):
    code = """
    import os, sys, time
    from PySide6.QtCore import QTimer
    from focustracker import app, mac
    from focustracker.ui import camera, window
    from focustracker.vision import CameraWorker
    from tests.test_reliability import Quick, StuckCapture
    os.environ["FOCUS_TRACKER_DATA"] = sys.argv[1]           # conftest pointed it elsewhere
    cap = StuckCapture(); cap.free.wait = lambda _t: time.sleep(600)
    camera.real_worker = lambda i, s: CameraWorker(i, 10, lambda: cap, Quick)
    mac.camera_permission = lambda: "granted"
    mac.cameras = lambda: []
    made = []
    original = window.FocusApp.__init__
    def init(self, *a, **k):
        original(self, *a, **k); made.append(self)
        QTimer.singleShot(0, begin)
    window.FocusApp.__init__ = init
    def begin():
        f = made[0]
        f.begin("stuck", 0, "camera"); f.setup.power.click()
        QTimer.singleShot(700, lambda: (f._start_session("camera"), cap.block.set()))
        QTimer.singleShot(1500, lambda: (print("quit", cap.inside.is_set(), flush=True), app_quit()))
    def app_quit():
        from PySide6.QtWidgets import QApplication
        QApplication.quit()
    sys.exit(app.main())
    """
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    began = time.monotonic()
    p = subprocess.run([sys.executable, "-c", textwrap.dedent(code), str(tmp_path)], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=30)
    assert "quit True" in p.stdout, p.stderr
    assert p.returncode == 0, p.stderr[-800:]
    assert time.monotonic() - began < 9
    store = Store(tmp_path / "focus.sqlite3")
    assert [s.status for s in store.finished()] == ["done"]
    store.close()


# ---- H5: only the corrected cue is silenced ----

@pytest.mark.parametrize("action", ["still_studying", "resume"])
def test_h5_a_different_cue_already_building_still_counts(action):
    e = Engine(camera=True)
    feed(e, 0, 10, "clear"); feed(e, 10, 21, "phone"); feed(e, 21, 23, "both")
    assert e.open.causes == ["phone"]
    getattr(e, action)(23 * US)
    feed(e, 23, 35, "both")
    assert e.status == "running"                             # neither re-prompted nor paused early
    feed(e, 35, 123, "away")
    assert e.status == "interrupted"
    e.finish(123 * US)
    assert [(a, b) for a, b, _ in rows(e)] == [(10, 23), (23, 123)]
    assert e.intervals[1].causes == ["away"]


def test_h5_the_corrected_cues_stay_silent_while_continuous():
    e = Engine(camera=True)
    feed(e, 0, 40, "both")
    assert set(e.open.causes) == {"phone", "away"}
    e.still_studying(40 * US)
    feed(e, 40, 200, "both"); feed(e, 200, 300, "phone")
    assert len(e.intervals) == 1 and e.status == "running"   # both were in the prompt
    feed(e, 300, 320, "both")
    assert e.status == "interrupted" and e.open.start == 300 * US   # a new absence


def test_h5_in_the_app(ft):
    camera_session(ft)
    play(ft, 10); play(ft, 11.4, phone=True); play(ft, 2.1, phone=True, face=False)
    assert "Phone in view" in ft.timer.prompt_text.text()
    click(ft.timer.chips["studying"])
    play(ft, 100, face=False)
    assert "No face in view" in ft.timer.prompt_text.text() or ft.live.engine.status == "interrupted"
    assert ft.live.summary().percent < 30


# ---- wider checks of the same guarantees ----

def test_h1_real_lock_held_by_another_program(ft, tmp_path):
    camera_session(ft); play(ft, 20)
    other = sqlite3.connect(tmp_path / "focus.sqlite3", isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    ft.finish()
    assert not ScriptedWorker.made[-1].running and ft.live is not None
    assert "locked" in ft.timer.unsaved_text.text()
    other.execute("ROLLBACK"); other.close()
    click(ft.timer.done)
    assert ft.live is None and len(ft.store.finished()) == 1 and not list(tmp_path.glob("unsaved-*"))


def test_h1_session_that_cannot_be_saved_does_not_start(ft, monkeypatch):
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    ScriptedWorker.made[-1].see(ft.clock)
    told = []
    monkeypatch.setattr(ft, "_tell", lambda *a: told.append(a))
    break_store(ft.store, monkeypatch)
    click(ft.setup.go)
    assert told and ft.live is None and not ScriptedWorker.made[-1].running


def test_h1_delete_all_removes_rescued_text(tmp_path):
    store = Store(tmp_path / "x.sqlite3")
    assert store.rescue(Session(goal="SECRET", status="done"), [])
    path, = tmp_path.glob("unsaved-*")
    assert path.stat().st_mode & 0o777 == 0o600
    store.delete_all()
    assert not list(tmp_path.glob("unsaved-*"))
    store.close()


def test_h2_no_label_ever_covers_later_unobserved_time():
    import random
    rng = random.Random(11)
    checked = 0
    for _ in range(600):
        e, t, seen, labelled = Engine(camera=True), 0.0, [0], {}
        state = "clear"
        for _ in range(150):
            r = rng.random()
            t += rng.choice([20, 60]) if r > .97 else .5
            us = int(t * US)
            if rng.random() < .06:
                state = rng.choice(list(STATES))
            if r < .86:
                e.observe(us, *STATES[state]); seen.append(us)
            elif r < .92 and e.open:
                e.label(e.open.id, rng.choice(["phone", "away", "break"]), None, us)
                for iv in e.intervals:
                    if iv.label != "unresolved":
                        labelled.setdefault(iv.id, us)
                        if iv is e.open or iv.end == us:
                            labelled[iv.id] = us
            elif r < .93:
                e.signal_lost(us)
            elif r < .94:
                e.still_studying(us); seen.append(us)        # the user is there: a known instant
            elif r < .95:
                e.resume(us); seen.append(us)
            else:
                e.tick(us)
        end = int(t * US) + 30 * US
        e.finish(end)
        for a, b in zip(e.intervals, e.intervals[1:]):
            assert a.start < a.end <= b.start < b.end
        for a, b in zip(seen, seen[1:] + [end]):
            if b - a <= 5 * US:
                continue
            for iv in e.intervals:
                if iv.label in ("phone", "away", "break"):
                    checked += 1
                    assert min(iv.end, b) <= max(iv.start, a, labelled[iv.id])
    assert checked > 200


def test_h4_a_camera_that_will_not_close_is_reported(ft, monkeypatch):
    from focustracker.ui import camera
    monkeypatch.setattr(camera, "STUCK_S", .2)
    cap = StuckCapture()
    ft.link._make_worker = lambda i, s: CameraWorker(i, 10, lambda: cap, Quick)
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    assert spin(lambda: ft.link.state == "on")
    click(ft.setup.go)
    cap.block.set(); assert cap.inside.wait(2)
    began = time.monotonic(); click(ft.timer.camera_button)
    assert time.monotonic() - began < .5 and "closing" in ft.timer.camera_text.text()
    assert not ft.timer.camera_button.isVisible()
    assert spin(lambda: "Quit to release" in ft.timer.camera_text.text())
    ft.finish()
    assert ft.camera_banner.isVisible() and "quit Focus Tracker" in ft.camera_banner_text.text()
    cap.free.set()
    assert spin(lambda: cap.released and not ft.camera_banner.isVisible())
