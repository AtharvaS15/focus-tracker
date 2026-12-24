"""The stopwatch interface: scores, stable digits, the compact shape, the live view and
the promise that nothing is computed for a view that is closed."""
import csv
import json
import time

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QAbstractButton, QLabel, QScrollBar

from focustracker import explain
from focustracker.accounting import band, summarize, weighted
from focustracker.behavior import Behavior, FaceReading
from focustracker.cues import Detection, Interpreter
from focustracker.engine import Engine
from focustracker.model import US, Interval
from focustracker.settings import Settings
from focustracker.ui import theme
from focustracker.ui.demo import FACE, HELD, RESTING, seed_history
from focustracker.ui.live_view import marks
from focustracker.ui.timer import COMPACT, onto_screen, read_place
from focustracker.ui.widgets import Score, Stopwatch
from focustracker.vision import CameraWorker
from tests.test_ui import ScriptedWorker, camera_session, click, ft, play  # noqa: F401  (ft is a fixture)

M = 60 * US


def settle():
    """Until the windows that are open are really on the screen: macOS says so about 10 ms later."""
    end = time.monotonic() + 2
    while True:
        for _ in range(4):
            QCoreApplication.processEvents()
        waiting = [w for w in QApplication.topLevelWidgets()
                   if w.isVisible() and not w.isMinimized() and w.windowHandle() and not w.windowHandle().isExposed()]
        if not waiting or time.monotonic() > end:
            return


# ---- scores ----

def test_both_scores():
    s = summarize(100 * M, [Interval(10 * M, 30 * M, "break"), Interval(40 * M, 60 * M, "phone")])
    assert s.percent == 60 and s.adjusted == 75 and s.planned == 20 * M
    assert s.score("adjusted") == 75 and s.score("absolute") == s.score("nonsense") == 60


def test_scores_without_a_sensible_denominator():
    assert summarize(0, []).percent is None and summarize(0, []).adjusted is None
    only_break = summarize(10 * M, [Interval(0, 10 * M, "break")])
    assert only_break.percent == 0 and only_break.adjusted is None
    assert band(None, 10 * M) == "neutral"


def test_unresolved_time_is_not_a_break():
    s = summarize(100 * M, [Interval(0, 20 * M)])
    assert s.adjusted == s.percent == 80 and s.provisional


def test_adjusted_scores_are_pooled_not_averaged():
    a, b = summarize(100 * M, [Interval(0, 50 * M, "break")]), summarize(300 * M, [Interval(0, 150 * M, "phone")])
    assert weighted([a, b]).adjusted == pytest.approx(100 * 200 / 350)


@pytest.mark.parametrize("value,name", [(0, "low"), (49.94, "low"), (49.96, "mid"), (50, "mid"), (74.94, "mid"),
                                        (74.96, "high"), (75, "high"), (100, "high")])
def test_bands_agree_with_the_number_on_screen(value, name):
    assert band(value, 10 * M) == name and band(value, 5 * M - 1) == "neutral" and band(value, 5 * M) == name


def test_colours_are_the_ones_asked_for():
    assert [theme.COLORS[k] for k in ("low", "mid", "high", "plane", "ink")] == ["#ff453a", "#ffd60a", "#30d158", "#000000", "#ffffff"]


def test_score_in_the_timer_can_be_switched_and_is_remembered(ft):
    click(ft.start.go); ft.clock.run(600); ft.toggle(); ft.clock.run(600); ft.toggle(); ft.clock.run(1); ft._tick()
    t = ft.timer
    assert t.percent.text() == "50.0%" and "Absolute" in t.score_note.text() and t.percent.band == "mid"
    click(t.percent)
    assert t.percent.text() == "100.0%" and "Adjusted" in t.score_note.text() and t.percent.band == "high"
    assert json.loads(ft.settings_path.read_text())["metric"] == "adjusted"
    ft.finish()
    assert ft.review.hero.text() == "50.0%" and ft.review.adjusted.text() == "100.0%"
    assert ft.review.values["breaks"].text() == "10 min"


def test_score_colour_moves_gradually_and_stays_white_at_first(ft):
    click(ft.start.go); ft.clock.run(200); ft._tick()
    score = ft.timer.percent
    assert score.color == theme.c("ink")
    ft.clock.run(200); ft._tick()
    assert score.band == "high" and score.fade.state() == score.fade.State.Running
    score.fade.setCurrentTime(score.fade.duration() // 2)
    assert score.color not in (theme.c("ink"), theme.c("high"))
    score.fade.setCurrentTime(score.fade.duration())
    assert score.color == theme.c("high")


def test_thresholds_can_be_set_but_never_cross(ft):
    p = ft.preferences
    p.fields["score_low"].setValue(90)
    assert ft.settings.score_low == ft.settings.score_high == 90
    p.fields["score_high"].setValue(40)
    assert ft.settings.score_low == ft.settings.score_high == 40
    seed_history(ft.store); ft.show_history()
    assert ft.history.hero.band == "high"
    p._defaults()
    assert (ft.settings.score_low, ft.settings.score_high) == (50, 75)


def test_export_has_the_adjusted_score(tmp_path, ft):
    seed_history(ft.store); ft.store.export_csv(tmp_path / "x.csv", False)
    rows = [r for r in csv.DictReader((tmp_path / "x.csv").open(encoding="utf-8-sig")) if r["row"] == "session"]
    assert all(float(r["adjusted_pct"]) >= float(r["focused_pct"]) for r in rows) and len(rows) == 4


# ---- the stopwatch ----

@pytest.mark.parametrize("size", [(200, 40), (320, 60), (900, 200), (2400, 500)])
def test_digits_never_move(ft, size):
    w = Stopwatch(); w.resize(*size); w.set_time(0); w._lay_out()
    first = list(w._cells)
    for us in (59 * US, M, 3599 * US, 3600 * US, 36_000 * US, 99 * 3600 * US + 5):
        w.set_time(us)
        assert w._cells == first
    assert first[0].left() >= 0 and first[-1].right() <= size[0] + .01
    assert w.shown == "99:00:00.0" and w.text() == "99:00:00"
    w.set_time(100 * 3600 * US)                                # one more place, still inside
    assert len(w._cells) == 11 and w._cells[0].left() >= 0 and w._cells[-1].right() <= size[0] + .01


def test_tenths_count_down_to_the_microsecond_and_can_be_hidden(ft):
    w = Stopwatch(); w.resize(600, 120)
    w.set_time(3_661_999_999); assert w.shown == "01:01:01.9"
    w.set_tenths(False); assert w.shown == "01:01:01"


def test_digits_are_white_whatever_the_score(ft):
    click(ft.start.go); ft.clock.run(100); ft.toggle(); ft.clock.run(900); ft._tick()
    assert ft.timer.percent.band == "low"
    image = ft.timer.stopwatch.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)[..., :3]
    assert pixels.max() == 255 and (pixels.max(axis=2) - pixels.min(axis=2)).max() < 3      # no hue at all


def test_the_tenths_run_only_while_time_counts_and_is_seen(ft):
    ft.pulse.start(60_000)
    click(ft.start.go); settle()
    assert ft.timer.beat.isActive()
    ft.clock.run(.5); ft.timer.beat.stop(); ft.timer._beat()
    assert ft.timer.stopwatch.shown.endswith(".5") and ft.timer.beat.isActive()
    ft.toggle(); ft.timer.beat.stop(); ft.timer._beat(); assert not ft.timer.beat.isActive()
    ft.toggle(); assert ft.timer.beat.isActive()
    ft.timer.hide(); assert not ft.timer.beat.isActive()


def test_after_sleep_the_tenths_do_not_invent_focus(ft):
    ft.pulse.start(60_000)
    click(ft.start.go); ft.clock.run(10); ft._tick()
    ft.clock.sleep(3600); ft.timer._beat()
    assert ft.timer.stopwatch.us <= 11 * US


# ---- the compact shape ----

def small(f, w=320, h=176, x=100, y=60):
    f.settings.compact_place = dict(x=x, y=y, w=w, h=h)
    f.timer.set_shape(True); settle()
    return f.timer


def test_opening_and_closing_the_camera_view_keeps_the_timer_in_place(ft):
    camera_session(ft); play(ft, 3)
    t = small(ft)
    before, digits = t.geometry(), t.stopwatch.mapTo(t, QPoint(0, 0))
    click(t.chevron); settle()
    assert t.view_open and t.view.isVisible() and t.height() > before.height() + 200
    assert t.geometry().topLeft() == before.topLeft() and t.width() == before.width()
    assert t.stopwatch.mapTo(t, QPoint(0, 0)) == digits and not t.view.isWindow()
    assert t.view.preview.mapTo(t, QPoint(0, 0)).y() >= t.stopwatch.geometry().bottom()
    click(t.chevron); settle()
    assert t.geometry() == before and not t.view.isVisible()


def test_no_room_below_moves_the_window_up_and_back(ft):
    camera_session(ft)
    room = ft.main.screen().availableGeometry()
    t = small(ft, y=room.bottom() - 160)
    before = t.geometry()
    t.set_view(True); settle()
    assert room.contains(t.geometry())
    t.set_view(False); settle()
    assert t.geometry() == before


CAMERA_STATES = ["asking", "starting", "on", "lost", "failed", "closing", "off"]


def beneath_the_controls(t):
    """The chevron is there, white, inside the window, centred and right below Pause and Finish."""
    c, k = (QRect(w.mapTo(t, QPoint(0, 0)), w.size()) for w in (t.chevron, t.controls))
    assert t.chevron.isVisible() and t.chevron.isEnabled() and t.rect().contains(c)
    assert abs(c.center().x() - k.center().x()) <= 1 and abs(c.center().x() - t.rect().center().x()) <= 1
    assert 0 <= c.top() - k.bottom() <= 16, (c, k)
    picture = t.chevron.grab().toImage()
    assert max(picture.pixelColor(x, y).lightness() for x in range(picture.width()) for y in range(picture.height())) > 230
    assert t.childAt(c.center()) is t.chevron                 # nothing lies over it


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("state", CAMERA_STATES)
def test_chevron_is_beneath_the_controls_whatever_the_camera_does(ft, compact, state):
    camera_session(ft); t = ft.timer
    if compact:
        small(ft)
    else:
        settle()
    before = t.geometry()
    ft.link._set(state, ""); ft._tick(); settle()
    beneath_the_controls(t)
    assert t.chevron.icon_name == "down"
    click(t.chevron); settle()
    assert t.view_open and t.view.isVisible() and t.view.preview.isVisible() and t.height() > before.height()
    beneath_the_controls(t)
    assert t.chevron.icon_name == "up"
    if state != "on":
        assert t.view.preview.message                          # says why there is no picture yet
        assert "Nothing in view" not in t.view.why.text()      # nobody has looked
    click(t.chevron); settle()
    assert not t.view.isVisible() and t.geometry() == before
    beneath_the_controls(t)


@pytest.mark.parametrize("size", [(600, 460), (240, 152)])
def test_chevron_fits_the_smallest_windows(ft, size):
    camera_session(ft); t = ft.timer
    if size[0] < 600:
        small(ft, *size)
    else:
        ft.live.session.target = 60 * M; ft._tick()             # one line more
        t.resize(*size); settle()
    assert t.size() == QSize(*size)
    beneath_the_controls(t); inside(t)


def test_chevron_after_stopping_the_camera_and_in_the_next_session(ft):
    camera_session(ft); settle()
    click(ft.timer.camera_button); ft._tick(); settle()
    assert ft.link.state in ("off", "closing"); beneath_the_controls(ft.timer)
    ft.finish(); ft.show_start(); settle()
    click(ft.start.manual); click(ft.start.go); settle()
    assert not ft.timer.chevron.isVisible() and not ft.timer.view_open      # nothing to show without a camera
    ft.finish(); ft.show_start(); ScriptedWorker.made.clear(); settle()
    camera_session(ft); settle(); beneath_the_controls(ft.timer)


def test_the_compact_timer_is_lower_without_a_camera(ft):
    click(ft.start.go); t = small(ft); settle()
    assert t.bar.height() < COMPACT.bar; inside(t)


def test_opening_the_view_shows_what_is_known_and_detection_goes_on(ft):
    camera_session(ft); settle(); t = ft.timer; w = ScriptedWorker.made[-1]
    click(t.chevron); settle(); play(ft, 2, phone=True)
    image = QImage(64, 36, QImage.Format.Format_RGB888); image.fill(0); w.preview.emit(image)
    assert t.view.preview.image is not None and any("counts" in m.text for m in t.view.preview.boxes)
    assert t.view.state.text() == "Timer running" and "Phone in view" in t.view.why.text() and t.view.values["Phone"].text() != "–"
    click(t.chevron); settle(); play(ft, 10, phone=True)
    assert w.running and len(ScriptedWorker.made) == 1 and ft.live.engine.status == "interrupted"


def test_the_regular_timer_stays_in_place_too(ft):
    camera_session(ft); settle(); play(ft, 2); t = ft.timer
    time_of = lambda: QRect(t.stopwatch.mapTo(t, QPoint(0, 0)), t.stopwatch.size())
    before = time_of()
    room = ft.main.screen().availableGeometry().height()
    if room < t.height() + t.view.least_for(t.width() - 80) + 44:
        pytest.skip("this screen is too low for it")
    click(t.chevron); settle()
    assert time_of() == before
    click(t.chevron); settle()
    assert time_of() == before


def test_a_size_chosen_while_open_is_kept(ft):
    camera_session(ft); t = small(ft); t.set_view(True); settle()
    t.resize(400, t.height() + 60); settle()
    t.set_view(False); settle()
    assert t.size() == QSize(400, 176)


def test_view_never_touches_the_camera_or_the_timing(ft):
    camera_session(ft); settle(); play(ft, 5); w = ScriptedWorker.made[-1]
    assert not w.want_preview and not w.want_objects
    for open_ in (True, False, True):
        ft.timer.set_view(open_); settle()
        assert w.want_preview is open_ and w.want_objects is open_
        play(ft, 5)
    ft.timer.set_shape(True); play(ft, 5); ft.timer.set_shape(False); play(ft, 5)
    assert len(ScriptedWorker.made) == 1 and w.running and ft.live.engine.intervals == []
    ft.timer.set_view(False)
    play(ft, 12, phone=True)                                   # still watching while closed
    assert ft.live.engine.status == "interrupted"


def test_a_closed_view_holds_and_draws_nothing(ft):
    camera_session(ft); settle(); t = ft.timer
    t.set_view(True); settle()
    image = QImage(64, 36, QImage.Format.Format_RGB888); image.fill(0)
    ScriptedWorker.made[-1].preview.emit(image); play(ft, 2)
    assert t.view.preview.image is not None and t.view.preview.boxes
    t.set_view(False)
    assert t.view.preview.image is None and not t.view.preview.boxes
    ScriptedWorker.made[-1].preview.emit(image); play(ft, 2)   # one that was still on its way
    assert t.view.preview.image is None and not t.view.preview.boxes


def test_hidden_window_wants_no_pictures(ft):
    camera_session(ft); ft.timer.set_view(True); settle()
    ft.timer.hide(); settle()
    assert not ScriptedWorker.made[-1].want_preview


def test_manual_sessions_offer_no_camera_view(ft):
    click(ft.start.go); ft._tick()
    assert not ft.timer.chevron.isVisible()
    ft.timer.switch_view()
    assert not ft.timer.view_open


def inside(window):
    """Everything visible lies in its parent and in the window, and no words are cut off."""
    whole = window.rect()
    for w in window.findChildren(QLabel) + window.findChildren(QAbstractButton):
        if not w.isVisible():
            continue
        r = QRect(w.mapTo(window, QPoint(0, 0)), w.size())
        assert whole.contains(r), (w.objectName() or getattr(w, "text", lambda: "")(), r, whole)
        assert w.parentWidget().rect().contains(w.geometry()), (w.text(), w.geometry(), w.parentWidget().rect())
        if type(w) is QLabel and w.text():
            need = w.heightForWidth(w.width()) if w.wordWrap() else w.minimumSizeHint().height()
            assert w.height() >= need - 1 and (w.wordWrap() or w.width() >= w.sizeHint().width() - 1), (w.text(), w.size(), w.sizeHint())
    assert not [s for s in window.findChildren(QScrollBar) if s.isVisible()]


@pytest.mark.parametrize("size", [(240, 152), (320, 176), (640, 260), None])
def test_nothing_is_clipped_in_any_state(ft, size):
    camera_session(ft); t = ft.timer
    if size:
        small(ft, *size, y=0)
    play(ft, 3); settle(); inside(t)
    play(ft, 17, face=False); settle()
    assert t.prompt.isVisible(); inside(t)
    click(t.chips["other"]); settle()
    assert t.note.isVisible(); inside(t)
    t.set_view(True); play(ft, 1, face=False); settle(); inside(t)
    for state in ("lost", "on"):
        ft.link._set(state, ""); ft._tick(); settle(); inside(t)
    ScriptedWorker.made[-1].failed.emit("Detection stopped: a test with a fairly long explanation"); ft._tick(); settle()
    t.set_view(False); settle(); inside(t)


def test_answering_in_the_compact_shape_gives_the_size_back(ft):
    camera_session(ft); t = small(ft); before = t.geometry()
    play(ft, 5); play(ft, 12, phone=True); settle()
    assert t.prompt.isVisible() and t.height() > before.height() + 60
    click(t.chips["phone"]); play(ft, 8); settle()
    assert t.geometry() == before and ft.live.engine.intervals[0].label == "phone"


def test_places_are_remembered_for_each_shape(ft):
    camera_session(ft); t = small(ft, 360, 170, 40, 50)
    t.setGeometry(70, 80, 380, 180); settle()
    ft.finish()
    saved = json.loads(ft.settings_path.read_text())
    assert saved["compact"] and saved["compact_place"] == dict(x=70, y=80, w=380, h=180)
    ft.show_start(); click(ft.start.manual); click(ft.start.go); settle()
    assert ft.timer.compact and ft.timer.geometry() == QRect(70, 80, 380, 180)


def test_a_window_from_a_disconnected_monitor_comes_back():
    laptop, monitor = QRect(0, 25, 1512, 920), QRect(1512, 0, 2560, 1440)
    there = QRect(3000, 700, 320, 156)
    assert onto_screen(there, [laptop, monitor]) == there
    assert laptop.contains(onto_screen(there, [laptop]))
    assert onto_screen(QRect(1400, 900, 320, 156), [laptop]) == QRect(1192, 789, 320, 156)   # half outside
    assert onto_screen(QRect(0, 0, 4000, 3000), [laptop]) == laptop


@pytest.mark.parametrize("raw", [{}, {"x": 1}, dict(x="a", y=0, w=1, h=1), dict(x=0, y=0, w=-5, h=5),
                                 dict(x=10**9, y=0, w=300, h=200), dict(x=None, y=0, w=1, h=1)])
def test_damaged_places_are_ignored(raw):
    assert read_place(raw, COMPACT.least) is None


def test_settings_of_the_previous_version_still_load(tmp_path):
    old = {"away_s": 20, "always_on_top": False, "posture": {"camera": "x", "pitch": 1}, "accept_person": True}
    (tmp_path / "s.json").write_text(json.dumps(old))
    s = Settings.load(tmp_path / "s.json")
    assert (s.away_s, s.always_on_top, s.posture, s.accept_person) == (20, False, old["posture"], True)
    assert not s.compact and s.metric == "absolute" and s.window_place == {} and s.samples_per_s == 3


def test_keys(ft):
    from PySide6.QtTest import QTest
    camera_session(ft); t = ft.timer
    t.activateWindow(); settle()
    QTest.keyClick(t, Qt.Key.Key_C); assert t.view_open
    QTest.keyClick(t, Qt.Key.Key_A); assert not ft.settings.annotations and not ScriptedWorker.made[-1].want_objects
    QTest.keyClick(t, Qt.Key.Key_M); assert t.compact
    QTest.keyClick(t, Qt.Key.Key_S); assert ft.settings.metric == "adjusted"
    assert {a.text() for a in t.menu().actions()} >= {"Pause", "Finish", "Camera view", "Annotations", "Compact timer", "Full screen"}


# ---- why does it run, or not? ----

def engine(seconds, face=True, phone=False, after=0):
    e = Engine(camera=True)
    for i in range(0, (seconds + after) * 3 + 1):
        on = i <= seconds * 3
        e.observe(i * US // 3, face or not on, phone and on)
    return e, (seconds + after) * US


def test_seven_of_ten_seconds():
    e, now = engine(7, phone=True)
    (m,) = explain.meters(e, now)
    assert (m.name, m.text, m.kind) == ("Phone in view", "7 of 10 s", "cue")
    assert explain.reason(e, now) == ("Running", "Phone in view for 7 of the 10 s that pause the timer.")


def test_paused_returning_and_ignored():
    e, now = engine(12, phone=True)
    assert explain.reason(e, now) == ("Paused", "Phone in view. The timer resumes 5 s after the phone is out of view.")
    e, now = engine(12, phone=True, after=3)
    state, why = explain.reason(e, now)
    assert state == "Returning" and explain.meters(e, now)[0].kind == "return" and "All clear" in why
    e, now = engine(12, phone=True)
    e.still_studying(now, e.open.id)
    assert explain.reason(e, now)[0] == "Running" and explain.meters(e, now)[0].text == "ignored until it ends"
    e.pause(now); assert "You paused" in explain.reason(e, now)[1]
    e.finish(now); assert explain.reason(e, now)[0] == "Finished" and explain.meters(e, now) == []
    assert "by hand" in explain.reason(Engine(), 0)[1]


def test_lost_camera_is_named():
    e, now = engine(5); e.signal_lost(now)
    assert "No usable camera picture" in explain.reason(e, now)[1]


def test_what_is_unknown_is_called_unknown():
    s, i = Settings(), Interpreter()
    d = Detection(); d.behavior = Behavior()
    said = dict(explain.readouts(d, i, s))
    assert said["Head"] == "face not found" and said["Phone"] == "none in view" and said["Facing"] == "nobody in view"
    d = Detection([FACE], reading=FaceReading(3, 4)); d.behavior = Behavior()
    said = dict(explain.readouts(d, i, s))
    assert "no screen posture" in said["Head"] and "unknown" in said["Facing"]
    d.behavior = Behavior(calibrated=True, down=12.3, side=4, at_second=True)
    said = dict(explain.readouts(d, i, s))
    assert said["Head"] == "12° down, 4° to the side" and said["Facing"] == "second screen"


def test_outlines_tell_cues_from_information():
    s, i = Settings(), Interpreter()
    i.resting = [RESTING[0]]
    d = Detection([(FACE[0], None)], [HELD, RESTING, ((.5, .1, .05, .1), .3)], [((0, 0, 1, 1), .9)], FaceReading(5, 6),
                  others=[("cup", (.1, .1, .1, .1), .66)])
    d.behavior = Behavior(calibrated=True, down=0, side=0)
    found = {m.text: m.counts for m in marks(d, i, s)}
    assert found == {"Phone 71% · counts": True, "Face · screen": True, "Phone 62% · ignored": False,
                     "Phone? 30% · too uncertain": False, "Person 90% · info": False, "Cup 66% · info": False}
    assert marks(Detection(), i, s) == []                      # and nothing is made up
    s.accept_person = True
    assert any(m.counts for m in marks(d, i, s) if m.text.startswith("Person"))


# ---- objects that do not count ----

class Frames:
    def __init__(self): self.rng = np.random.default_rng(0)
    def isOpened(self): return True
    def grab(self): return True
    def retrieve(self): return True, self.rng.integers(0, 255, (90, 160, 3), np.uint8)
    def release(self): pass


class Model:
    fail = False

    def __init__(self): self.want_confidence, self.looks, self.dropped, self.calls = False, 0, 0, []; Model.last = self
    def detect(self, _, objects=True): self.calls.append(objects); return Detection([FACE], [HELD] if objects else [])
    def others(self, _):
        self.looks += 1
        if self.fail:
            raise RuntimeError("no")
        return [("cup", (.1, .1, .1, .1), .6)]
    def drop_others(self): self.dropped += 1
    def close(self): pass


def run(worker, until, seconds=6):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        QCoreApplication.processEvents(); time.sleep(.005)
    return until()


@pytest.mark.parametrize("fails", [False, True])
def test_other_objects_are_looked_up_rarely_only_on_request_and_never_disturb(ft, fails):
    kind = type("Kind", (Model,), dict(fail=fails))
    w, seen = CameraWorker(Interpreter(), 10, Frames, kind), []
    problems = []
    w.observed.connect(lambda *a: seen.append(a)); w.failed.connect(problems.append)
    w.start()
    try:
        assert run(w, lambda: len(seen) >= 5)
        assert Model.last.looks == 0 and not any(d.others for *_, d in seen)
        w.want_objects = True; n = len(seen)
        assert run(w, lambda: len(seen) >= n + 12)
        assert Model.last.looks == 1                           # not once per sample
        assert bool(seen[-1][3].others) is not fails and seen[-1][2]          # the phone still counts
        w.want_objects = False; n = len(seen)
        assert run(w, lambda: len(seen) >= n + 3) and not seen[-1][3].others
        assert (Model.last.dropped >= 1) and not problems
    finally:
        w.request_stop(); w.wait()


def test_real_model_lists_other_objects_without_changing_the_phone():
    import cv2

    from focustracker import paths
    from focustracker.vision import Detector
    if not paths.OBJECT_MODEL.exists():
        pytest.skip("run setup.sh first")
    photo = cv2.imread(str(paths.ROOT / "tests/fixtures/phone.jpg")) if hasattr(paths, "ROOT") else cv2.imread("tests/fixtures/phone.jpg")
    d = Detector()
    try:
        before = d.detect(photo).phones
        others = d.others(photo)
        assert d.detect(photo).phones == before and before
        assert all(name not in ("cell phone", "person") and name.strip("? ") and .4 <= score <= 1 for name, _, score in others)
        d.drop_others(); assert d._others is None
    finally:
        d.close()


# ---- pages ----

def test_common_options_are_on_the_start_page_and_everything_is_in_preferences(ft):
    click(ft.start.camera)
    ft.start.paper.click(); ft.start.second.click(); ft.start.compact.click()
    assert ft.settings.accept_person and ft.settings.second_screen and ft.settings.compact
    ft.show_preferences()
    p = ft.preferences
    assert all(p.switches[k].isChecked() for k in ("accept_person", "second_screen", "compact"))
    p.switches["accept_person"].setChecked(False)
    ft.show_start()
    assert not ft.start.paper.isChecked()
    internal = {"posture", "camera_uid", "window_place", "compact_place", "metric", "annotations"}    # set by using them
    assert set(p.fields) | set(p.switches) == set(Settings.__dataclass_fields__) - internal


def test_advanced_sections_start_closed(ft):
    ft.show_preferences(); settle()
    p = ft.preferences
    assert p.switches["compact"].isVisible() and not p.fields["away_s"].isVisible()
    click(p.folds["Presence and phone"].head)
    assert p.fields["away_s"].isVisible()


def test_escape_leaves_a_page(ft):
    for show in (ft.show_history, ft.show_preferences):
        show(); ft._back()
        assert ft.stack.currentWidget() is ft.start


def test_history_is_grouped_by_day_and_shows_both_scores(ft):
    seed_history(ft.store); ft.show_history()
    t = ft.history.table
    assert [t.horizontalHeaderItem(c).text() for c in range(7)][-2:] == ["Absolute", "Adjusted"]
    assert t.item(0, 0).text() == "Yesterday" and all(t.item(r, 6).text().endswith("%") for r in range(4))
    assert float(ft.history.adjusted.text()[:-1]) > float(ft.history.hero.text()[:-1])
    assert isinstance(ft.history.hero, Score)
