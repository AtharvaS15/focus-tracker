"""Correctness defects of the independent performance audit: short behaviour confirmed by
its own holding time, second-screen state that outlived its calibration, and a manual
pause that kept its label after "Review later"."""
import random

import pytest

from focustracker.accounting import summarize
from focustracker.behavior import Baseline, BehaviorAnalyzer, FaceReading, Tuning
from focustracker.cues import Detection
from focustracker.engine import Engine
from focustracker.live import LiveSession
from focustracker.model import US
from focustracker.settings import Settings
from tests.synthetic import speech, still
from tests.test_behavior_ui import baseline, second, setup_two, sit, start, talk
from tests.test_ui import ScriptedWorker, click, ft  # noqa: F401  (ft is a fixture)

HZ = 12


def run(plan, seed=3, second_screen=None, phone=lambda s: False, finish=None, **tuning):
    """Analyser and engine on 12 readings a second. `plan` rows are seconds, talking,
    side, down. Returns the engine, every moment it was interrupted, and all pending cues."""
    rng = random.Random(seed)
    a = BehaviorAnalyzer(Tuning(second_screen=second_screen is not None, **tuning), Baseline(0, 0))
    a.second = second_screen
    e, t, prompts, pending = Engine(camera=True), 0, [], []
    for seconds, talking, side, down in plan:
        for m in (speech(rng, seconds, HZ, pauses=False) if talking else still(rng, seconds, HZ)):
            b = a.update(t, FaceReading(down, side, **m), True)
            if (t * HZ // US) % 4 == 0:                    # observations go out three times a second
                e.observe(t, True, phone(t / US), b.since, b.ended)
                if e.open:
                    prompts.append(t / US)
                if e.pending(t):
                    pending.append(e.pending(t))
            t += US // HZ
    e.finish(t if finish is None else int(finish * US))
    return e, prompts, pending


def spans(e): return [(round(iv.start / US, 1), round(iv.end / US, 1), iv.causes) for iv in e.intervals]


# ---- a cue counts for as long as there was evidence, not for as long as it is held ----

@pytest.mark.parametrize("seconds", [4, 5, 6, 8, 11])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_short_speech_never_prompts_however_long_the_listening_lasts(seconds, seed):
    e, prompts, _ = run([(seconds, True, 16, 0), (20, False, 16, 0)], seed)
    assert prompts == [] and e.intervals == []


@pytest.mark.parametrize("pose", [dict(down=30), dict(side=40)])
def test_short_posture_is_not_confirmed_by_its_release_time(pose):
    limit = 12 if "down" in pose else 20
    side, down = pose.get("side", 0), pose.get("down", 0)
    assert run([(5, False, 0, 0), (limit - 1, False, side, down), (10, False, 0, 0)])[1] == []
    e, prompts, _ = run([(5, False, 0, 0), (limit + 1, False, side, down), (10, False, 0, 0)])
    assert prompts and abs(prompts[0] - 5 - limit) < 1 and len(e.intervals) == 1


def test_speech_at_the_screen_does_not_count_towards_the_turned_limit():
    e, prompts, _ = run([(15, True, 0, 0), (5, True, 16, 0), (15, False, 0, 0)])
    assert prompts == [] and e.intervals == []             # 20 s in all, 5 s of it turned
    e, prompts, _ = run([(10, True, 0, 0), (16, True, 16, 0), (15, False, 0, 0)])
    (begin, _, causes), = spans(e)
    assert causes == ["talk"] and abs(begin - 10) < 1 and 21.5 < prompts[0] < 25
    e, prompts, _ = run([(40, True, 0, 0), (10, False, 0, 0)])
    assert spans(e)[0][2] == ["speech"] and 30 <= prompts[0] < 32


def test_listening_is_bridged_once_the_conversation_goes_on():
    e, prompts, _ = run([(6, True, 16, 0), (5, False, 16, 0), (6, True, 16, 0), (12, False, 16, 0)])
    (begin, end, causes), = spans(e)
    assert causes == ["talk"] and begin < 1 and abs(end - 17) < 1
    assert 12 <= prompts[0] < 14                           # confirmed by speech, not in the silence


def test_an_open_conversation_keeps_its_hold_and_its_true_end():
    e, prompts, _ = run([(16, True, 16, 0), (6, False, 16, 0), (8, True, 16, 0), (20, False, 0, 0)])
    (begin, end, _), = spans(e)
    assert begin < 1 and abs(end - 30) < 1


def test_finishing_while_silent_confirms_nothing():
    e, prompts, _ = run([(7, True, 16, 0), (7, False, 16, 0)], finish=14.2)
    assert e.intervals == []


def test_a_fading_cue_does_not_join_a_phone_interruption():
    # Five seconds of talk, then a phone while the listening hold is still running.
    e, _, _ = run([(5, True, 16, 0), (45, False, 16, 0)], phone=lambda s: 6 <= s < 18)
    (begin, end, causes), = spans(e)
    assert causes == ["phone"] and abs(begin - 6) < .4 and abs(end - 18) < .4


def test_the_shown_waiting_time_stops_with_the_evidence():
    _, _, pending = run([(5, True, 16, 0), (6, False, 16, 0)])
    assert max(held for _, held in pending) < 6 * US


def test_exact_limits_stay_inclusive():
    for face, phone, limit in ((True, True, 10), (False, False, 15)):
        e = Engine(camera=True)
        for i in range(limit * 4 + 1):
            e.observe(i * US // 4, face, phone)
        assert e.status == "interrupted"
    e = Engine(camera=True)
    e.observe(0, True, False, {"down": 0})
    for i in range(1, 49):
        e.observe(i * US // 4, True, False, {"down": 0}, {"down": 12 * US} if i == 48 else {})
    assert e.status == "interrupted"                       # twelve supported seconds are enough
    e = Engine(camera=True)
    for i in range(80):
        e.observe(i * US // 4, True, False, {"down": 0}, {"down": 47 * US // 4} if i >= 47 else {})
    e.finish(20 * US)
    assert e.intervals == []


def test_a_new_episode_between_two_observations_starts_its_own_count():
    e = Engine(camera=True)
    for i in range(0, 40):
        e.observe(i * US // 4, True, False, {"talk": 0}, {"talk": i * US // 4})
    for i in range(40, 80):                                # the same cue, but a later beginning
        e.observe(i * US // 4, True, False, {"talk": 10 * US}, {"talk": i * US // 4})
    assert e.intervals == []


def test_the_whole_session_agrees(store, clock):
    live = LiveSession.begin(store, Settings(), "x", 0, "camera", clock)
    a, rng = BehaviorAnalyzer(baseline=Baseline(0, 0)), random.Random(5)
    for m in speech(rng, 5, HZ, pauses=False) + still(rng, 25, HZ):
        clock.run(1 / HZ)
        b = a.update(clock.now(), FaceReading(0, 16, **m), True)
        live.observe(clock.now(), True, False, b)
        live.tick()
    live.finish()
    assert live.engine.intervals == [] and store.events(live.session.id) == []


# ---- second screen ----

def feed(a, seconds, reading, t=0):
    for _ in range(int(seconds * 3)):
        t += US // 3
        b = a.update(t, reading, True)
    return t, b


@pytest.mark.parametrize("change", [
    lambda a: setattr(a, "tuning", Tuning(second_screen=False)),
    lambda a: setattr(a, "second", None),
    lambda a: setattr(a, "baseline", Baseline(0, -30)),
])
def test_a_body_alone_is_not_presence_after_the_second_screen_changed(change):
    a = BehaviorAnalyzer(Tuning(second_screen=True), Baseline(0, 0))
    a.second = (0, 35)
    t, b = feed(a, 3, FaceReading(0, 35))
    assert b.at_second
    t, b = feed(a, 1, None, t)
    assert b.present                                       # still valid: the option is on
    change(a)
    t, b = feed(a, 1, None, t)
    assert not b.present and not b.at_second


def test_turn_history_ends_with_the_calibration_it_was_measured_from():
    a = BehaviorAnalyzer(Tuning(), Baseline(0, 0))
    t, b = feed(a, 5, FaceReading(0, 40))
    assert "side" in b.since
    a.baseline = Baseline(0, 40)
    b = a.update(t + US // 3, FaceReading(0, 40), True)
    assert b.since == {} and b.side == 0


def test_the_same_settings_again_do_not_disturb_a_running_cue():
    a = BehaviorAnalyzer(Tuning(second_screen=True), Baseline(0, 0))
    a.second = (0, 35)
    t, b = feed(a, 5, FaceReading(30, 0))
    began = b.since["down"]
    a.tuning = Tuning(second_screen=True)
    assert a.update(t + US // 3, FaceReading(30, 0), True).since["down"] == began


def test_a_new_main_posture_does_not_keep_the_old_second_offset(ft):
    setup_two(ft, side=35)
    assert second(ft) == (0, 35)
    ft.setup.screens.click(); ft._leave_setup()            # next time without the second screen
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    sit(ft, 4, side=-30); click(ft.setup.go)               # and sitting differently
    assert baseline(ft).yaw == -29 and second(ft) is None and "second" not in ft.settings.posture
    sit(ft, 5); ft.finish()
    ft.settings.second_screen = True; ft.link.apply_settings()
    b = [ft.link.interpreter.behavior.update(10**12 + k * US // 3, FaceReading(8, 36), True) for k in range(80)][-1]
    assert "side" not in b.since                           # unknown is not reported, rather than wrongly


def test_a_slightly_different_posture_keeps_the_second_screen_where_it_is(ft):
    setup_two(ft, side=35)
    ft.link.set_posture(Baseline(9, 4))
    assert second(ft) == (-1, 32)                          # the screen has not moved
    ft.link.set_posture(Baseline(9, 4)); ft.link.set_posture(Baseline(9, -20))
    assert second(ft) is None


def test_another_camera_starts_without_turn_history(ft):
    setup_two(ft, side=35)
    a = ft.link.interpreter.behavior
    ft.link.camera_id = "elsewhere"
    ft.link.start(preview=True)
    assert baseline(ft) is not None or a.baseline is None
    b = a.update(ft.clock.now() + US // 3, None, True)
    assert not b.present and not b.at_second


# ---- calibration lasts three seconds at every rate ----

@pytest.mark.parametrize("hz", [2, 3, 10])
def test_calibration_takes_three_seconds_whatever_the_rate(ft, hz):
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    sit(ft, 1, step=1 / hz)
    ft.setup._posture()
    sit(ft, 2.5, step=1 / hz)
    assert ft.setup.learning == "main"
    sit(ft, 1.5, step=1 / hz)
    assert ft.setup.learning is None and ft.setup.posture_set


def test_calibration_works_at_one_picture_a_second(ft):
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    sit(ft, 1, step=1); ft.setup._posture(); sit(ft, 7, step=1)
    assert ft.setup.posture_set


def test_start_uses_the_last_three_seconds_not_the_last_moment(ft):
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    sit(ft, 3, step=.1); sit(ft, .5, step=.1, down=25)     # a look at the keyboard before pressing
    click(ft.setup.go)
    assert baseline(ft).pitch == 8


# ---- manual pause, review later ----

def test_review_later_leaves_a_manual_pause_unresolved_and_still_yours(ft):
    click(ft.start.go); ft.clock.run(600); ft._tick(); ft.toggle()
    iv = ft.live.engine.open
    assert iv.label == "break"
    click(ft.timer.chips["later"])
    assert iv.label == "unresolved" and not ft.timer.prompt.isVisible()
    ft.clock.run(300); ft._tick()
    assert ft.live.engine.status == "paused"               # only the user ends it
    ft.toggle(); ft.clock.run(100); ft._tick()
    assert "provisional" in ft.timer.score_note.text()
    ft.finish()
    saved, = ft.store.events(ft.review.session.id)
    assert (saved.label, saved.source, saved.end - saved.start) == ("unresolved", "manual", 300 * US)
    m = summarize(ft.review.session.elapsed, [saved])
    assert m.provisional and m.unresolved == 300 * US


def test_review_later_on_an_automatic_pause_changes_nothing(ft):
    start(ft); sit(ft, 5); sit(ft, 15, phone=True)
    revision = ft.live.engine.revision
    click(ft.timer.chips["later"])
    assert ft.live.engine.revision == revision and ft.live.engine.open.label == "unresolved"


# ---- nothing is kept longer than needed ----

def test_readings_and_preview_are_dropped_when_setup_and_session_end(ft):
    from PySide6.QtGui import QImage
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power); sit(ft, 4)
    ScriptedWorker.made[-1].preview.emit(QImage(64, 36, QImage.Format.Format_RGB32))
    assert ft.setup.preview.image is not None
    click(ft.setup.go)
    assert ft.setup.preview.image is None and not ft.setup.readings and not ft.setup.preview.boxes
    sit(ft, 5)
    assert ft.recent_detections
    ft.finish()
    assert not ft.recent_detections


def test_short_talk_in_the_app_shows_no_prompt(ft):
    start(ft); sit(ft, 10); talk(ft, 5, side=18); sit(ft, 25, side=18)
    assert ft.live.engine.intervals == [] and not ft.timer.prompt.isVisible()
    talk(ft, 20, side=18)
    assert ft.live.engine.open.causes == ["talk"] and ft.timer.prompt.isVisible()


def test_detection_still_defaults_to_three_pictures_a_second():
    assert Settings().samples_per_s == 3 and isinstance(Detection().ms, dict)
