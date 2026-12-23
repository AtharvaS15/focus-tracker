"""Head posture and speech cues on synthetic readings, and how they drive the clock."""
import json
from math import nan

import pytest

from focustracker.accounting import summarize
from focustracker.behavior import Baseline, Behavior, BehaviorAnalyzer, FaceReading, Tuning
from focustracker.cues import Detection, Interpreter
from focustracker.engine import Engine
from focustracker.live import LiveSession
from focustracker.model import US
from focustracker.settings import Settings
from tests.synthetic import BASE, Rig, chew, drink, smile, speech, still, yawn


# ---- posture ----

def test_sustained_downward_head_is_a_cue_with_its_true_onset_and_end():
    r = Rig().hold(10).hold(20, down=30)
    assert abs(r.last.since["down"] / US - 10) < .8 and not r.last.since.keys() - {"down"}
    r.hold(4)
    assert r.last.since == {} and abs(r.last.ended["down"] / US - 30) < .8


@pytest.mark.parametrize("pose", [dict(down=35), dict(side=45), dict(side=-45)])
def test_momentary_glances_are_not_cues(pose):
    r = Rig().hold(5)
    for _ in range(10):
        r.hold(.5, **pose).hold(3)
    assert r.seen("down") == r.seen("side") == 0


def test_hysteresis_keeps_one_cue_through_wobble_and_brief_looks_up():
    r = Rig().hold(5).hold(5, down=24)
    for _ in range(8):
        r.hold(1.5, down=15).hold(1.5, down=22).hold(.5, down=0)
    assert len({b.since["down"] for _, b in r.log if "down" in b.since}) == 1
    assert "down" in r.last.since


def test_shallow_tilt_and_looking_up_are_not_down():
    assert Rig().hold(30, down=9).seen("down") == 0
    assert Rig().hold(30, down=-25).seen("down") == 0


def test_lowered_eyes_support_a_bowed_head_but_prove_nothing_alone():
    assert Rig().hold(20, down=13, eyes=.7).seen("down") > 15
    assert Rig().hold(20, down=2, eyes=.9).seen("down") == 0


def test_sideways_is_measured_from_the_personal_baseline_both_ways():
    desk = Baseline(8, 30, .1)            # camera on a second screen: normal is 30 degrees off
    assert Rig(desk).hold(30, side=30).seen("side") == 0
    assert Rig(desk).hold(30, side=0).seen("side") > 25
    for side in (-40, 40):
        assert Rig().hold(30, side=side).seen("side") > 25


def test_paper_allows_looking_down_but_not_turning_away():
    r = Rig(paper=True).hold(40, down=35)
    assert r.seen("down") == 0 and r.last.down > 30       # still measured, for diagnostics
    assert r.hold(10, side=40).seen("side") > 8


def test_head_bowed_out_of_sight_stays_down_while_the_body_is_there():
    r = Rig().hold(5).hold(3, down=35).hold(20, face=False)
    assert r.last.present and r.seen("down") > 20
    r.hold(5, face=False, body=False)                     # and then the person left
    assert not r.last.present and r.last.since == {}


def test_a_face_lost_without_a_bow_is_absence_not_looking_down():
    r = Rig().hold(5).hold(10, face=False)
    assert not r.last.present and r.seen("down") == 0


def test_keypoints_take_over_where_the_mesh_fails():
    r = Rig().hold(5).hold(3, down=30).hold(15, down=50, source="keypoints")
    assert r.last.source == "keypoints" and r.seen("down") > 16
    assert Rig().hold(5).hold(15, side=55, source="keypoints").seen("side") > 13


def test_without_a_baseline_or_when_switched_off_posture_is_not_guessed():
    assert Rig(None).hold(30, down=40).seen("down") == 0
    assert Rig(posture=False).hold(30, down=40, side=0).seen("down") == 0
    assert Rig(side=False).hold(30, side=50).seen("side") == 0


def test_a_silent_stretch_starts_afresh():
    r = Rig().hold(10, down=30)
    r.t += 5 * US
    r.hold(2, down=30)
    assert r.last.since["down"] >= 14.9 * US


# ---- calibration ----

def readings(pitch=8.0, yaw=2.0, n=9, ear=None):
    return [FaceReading(pitch + i % 2, yaw, .1, ear=ear) for i in range(n)]


def test_baseline_needs_a_steady_visible_face():
    b = Baseline.learn(readings())
    assert (b.pitch, b.yaw) == (8, 2) and b.ear == Baseline.ear
    assert Baseline.learn(readings(n=4)) is None
    assert Baseline.learn([FaceReading(i * 6.0, 0) for i in range(9)]) is None
    assert Baseline.learn(readings(n=6) + [FaceReading()] * 6) is None
    assert Baseline.learn(readings(ear=.42)).ear == .42
    assert Baseline.learn(readings(), b.learn(readings(ear=.42))).ear == .42     # kept when unknown


def test_baseline_is_five_plain_numbers_and_rejects_damage():
    b = Baseline.learn(readings())
    raw = json.loads(json.dumps(b.to_dict()))
    assert Baseline.from_dict(raw) == b and len(raw) == 5
    for bad in ({}, None, {**raw, "pitch": "x"}, {**raw, "yaw": nan}, {**raw, "pitch": 500}):
        assert Baseline.from_dict(bad) is None


# ---- speech ----

LIMIT = {0: 30, 30: 12}


def longest(kind, side, **tuning):
    out = []
    for seed in range(12):
        r = Rig(seed=seed, **tuning).hold(4, side=side)
        r.run(kind(r.rng, 45), side=side)
        out.append(max(r.seen("talk"), r.seen("speech")))
    return out


@pytest.mark.parametrize("side", [0, 30])
def test_synthetic_speech_is_found_and_the_look_alikes_are_not(side):
    assert min(longest(speech, side)) >= LIMIT[side]
    for other in (chew, yawn, smile, drink, still, lambda r, s: chew(r, s, open_lips=True)):
        assert max(longest(other, side)) < LIMIT[side]


def test_turned_speech_is_a_conversation_and_facing_speech_is_weaker():
    r = Rig().hold(3); r.run(speech(r.rng, 20))
    assert r.seen("speech") > 12 and r.seen("talk") == 0
    r = Rig().hold(3, side=18); r.run(speech(r.rng, 20), side=18)
    assert r.seen("talk") > 12


def test_listening_pauses_belong_to_a_conversation():
    r = Rig().hold(3, side=20)
    for _ in range(5):
        r.run(speech(r.rng, 5), side=20).hold(5, side=20)
    assert r.seen("talk") > 35
    end = r.t / US - 5
    r.hold(12)
    assert r.last.since == {} and abs(r.last.ended["talk"] / US - end) < 1.5


def test_looking_back_at_the_screen_for_a_moment_does_not_end_a_conversation():
    r = Rig().hold(3, side=20)
    for _ in range(6):
        r.run(speech(r.rng, 5), side=20).run(speech(r.rng, 1.5), side=0)
    assert r.seen("talk") > 35


def test_one_remark_does_not_reach_the_limit():
    r = Rig().hold(5, side=20); r.run(speech(r.rng, 2.5), side=20).hold(20, side=20)
    assert r.seen("talk") < 12


def test_reading_aloud_looks_like_speech_and_can_be_silenced_for_the_session():
    r = Rig(); r.a.ignore_facing_speech = True
    r.run(speech(r.rng, 40))
    assert r.seen("speech") == 0
    r.run(speech(r.rng, 25), side=25)                     # turning to someone still counts,
    assert 18 < r.seen("talk") < 26                       # but not from before the turn


def test_too_few_samples_give_no_estimate_instead_of_a_guess():
    r = Rig(); r.run(speech(r.rng, 30, hz=4), hz=4, adaptive=False)
    assert all(b.speech is None and not b.speaking for _, b in r.log)


def test_sampling_is_fast_only_while_the_mouth_moves():
    r = Rig().hold(60)
    assert r.samples / 60 < 3.5
    n = r.samples; r.run(speech(r.rng, 30))
    assert (r.samples - n) / 30 > 9
    r.hold(15); n = r.samples; r.hold(30)
    assert (r.samples - n) / 30 < 3.5


def test_speech_can_be_switched_off():
    r = Rig(speech=False); r.run(speech(r.rng, 30), side=20)
    assert r.seen("talk") == 0 and r.samples / 30 < 3.5


def test_memory_holds_seconds_not_history():
    r = Rig().hold(5); r.run(speech(r.rng, 300))
    assert len(r.a._mouth) <= 40 and len(r.a._angles) <= 20


# ---- the engine ----

def drive(e, a, b, cues=None, face=True, phone=False, hz=4):
    """Samples in [a, b). `cues` maps a name to its onset in seconds."""
    for i in range(int(a * hz), int(b * hz)):
        e.observe(int(i * US / hz), face, phone, {c: int(s * US) for c, s in (cues or {}).items()})


def rows(e): return [(iv.start / US, iv.end and iv.end / US, iv.causes, iv.label) for iv in e.intervals]


@pytest.mark.parametrize("cue,limit", [("down", 12), ("side", 20), ("talk", 12), ("speech", 30)])
def test_each_cue_interrupts_at_its_limit_provisionally(cue, limit):
    e = Engine(camera=True)
    drive(e, 0, 10); drive(e, 10, 9.75 + limit, {cue: 10})
    assert e.status == "running" and e.pending(int((9.5 + limit) * US))[0] == cue
    drive(e, 9.75 + limit, 11 + limit, {cue: 10})
    assert rows(e) == [(10, None, [cue], "unresolved")]
    drive(e, 11 + limit, 20 + limit)
    assert rows(e) == [(10, 11 + limit, [cue], "unresolved")] and e.status == "running"


def test_looking_down_never_becomes_phone_use_by_itself():
    e = Engine(camera=True)
    drive(e, 0, 5); drive(e, 5, 60, {"down": 5}); e.finish(60 * US)
    iv, = e.intervals
    assert iv.label == "unresolved" and "phone" not in iv.causes and "phone" not in iv.describe().lower()
    m = summarize(60 * US, e.intervals)
    assert m.unresolved == 55 * US


def test_overlapping_cues_make_one_interruption_from_the_earliest():
    e = Engine(camera=True)
    drive(e, 0, 10); drive(e, 10, 15, {"side": 10}); drive(e, 15, 32, {"side": 10, "talk": 15})
    drive(e, 32, 45, {"down": 32}, phone=True); drive(e, 45, 60)
    assert rows(e) == [(10, 45, ["talk", "side", "phone", "down"], "unresolved")]


def test_still_studying_silences_only_the_cue_that_caused_it():
    e = Engine(camera=True)
    drive(e, 0, 10); drive(e, 10, 25, {"down": 10})
    e.still_studying(25 * US)
    drive(e, 25, 60, {"down": 10})
    assert e.status == "running"
    drive(e, 60, 71, {"down": 10}, phone=True)
    assert e.status == "interrupted" and e.open.causes == ["phone"] and e.open.start == 60 * US
    drive(e, 71, 80); drive(e, 80, 95, {"down": 80})      # a new bow counts again
    assert e.open.causes == ["down"]


def test_late_smoothing_does_not_lengthen_an_interruption():
    e = Engine(camera=True)
    drive(e, 0, 10); drive(e, 10, 31, {"down": 10})
    for i in range(31 * 4, 40 * 4):
        e.observe(i * US // 4, True, False, {}, {"down": 30 * US})
    assert rows(e)[0][:2] == (10, 30)


def test_cues_never_reach_back_before_start_outage_sleep_or_resume():
    e = Engine(start=20 * US, camera=True)
    drive(e, 20, 33, {"down": 3})
    assert e.open.start == 20 * US
    e = Engine(camera=True)
    drive(e, 0, 5); drive(e, 5, 13, {"talk": 5}); e.signal_lost(14 * US); drive(e, 30, 34, {"talk": 5})
    assert [iv.causes for iv in e.intervals] == [["signal"]]      # not joined across the outage
    e = Engine(camera=True)
    drive(e, 0, 5); drive(e, 5, 10, {"down": 5}); e.slept(10 * US, 100 * US); drive(e, 100, 105, {"down": 5})
    assert e.intervals[0].causes == ["sleep"]
    e = Engine(camera=True)
    drive(e, 0, 5); e.pause(5 * US); drive(e, 5, 50, {"down": 6}); e.resume(50 * US)
    drive(e, 50, 61, {"down": 6})
    assert e.status == "running"
    drive(e, 61, 63, {"down": 6})
    assert e.open.start == 50 * US


def test_unknown_cue_names_are_ignored():
    e = Engine(camera=True)
    drive(e, 0, 60, {"mood": 0, "away": 0})
    assert e.intervals == []


# ---- the whole chain below the interface ----

def chain(store, clock, plan, **settings):
    s = Settings(**settings)
    i = Interpreter(accept_person=s.accept_person)
    i.behavior = BehaviorAnalyzer(s.tuning(), BASE)
    live = LiveSession.begin(store, s, "x", 0, "camera", clock)
    for seconds, seen in plan:
        for _ in range(int(seconds * 3)):
            clock.run(1 / 3)
            reading = None if seen.get("hidden") else FaceReading(8 + seen.get("down", 0), seen.get("side", 0), .1, .01)
            box = (.4, .2, .2, .3)
            d = Detection([] if seen.get("hidden") else [(box, None)],
                          [((.6, .6, .1, .1), .8)] if seen.get("phone") else [], [(box, .8)], reading)
            i.behave(clock.now(), d)
            live.observe(clock.now(), *i.read(d), d.behavior)
            live.tick()
    live.finish()
    return live.engine.intervals


def test_the_reported_failure_looking_down_at_an_unseen_phone(store, clock):
    plan = [(20, {}), (30, dict(down=32)), (20, {})]
    iv, = chain(store, clock, plan)
    assert iv.causes == ["down"] and iv.label == "unresolved" and abs((iv.end - iv.start) / US - 30) < 1.5


def test_paper_mode_allows_reading_and_still_sees_a_phone(store, clock):
    plan = [(20, {}), (60, dict(down=32)), (20, dict(hidden=True)), (20, dict(down=32, phone=True)), (20, dict(down=32))]
    iv, = chain(store, clock, plan, accept_person=True)
    assert iv.causes == ["phone"] and abs((iv.end - iv.start) / US - 20) < 1.5


def test_bowing_out_of_sight_is_not_called_absence(store, clock):
    iv, = chain(store, clock, [(20, {}), (3, dict(down=35)), (30, dict(hidden=True)), (20, {})])
    assert iv.causes == ["down"]


def test_settings_reach_the_detectors():
    s = Settings(down_s=30, talk_s=10, accept_person=True, down_angle=25)
    t = s.thresholds()
    assert (t.down, t.talk, t.speech) == (30 * US, 10 * US, 25 * US)
    assert s.tuning().paper and s.tuning().down_angle == 25 and not Settings().diagnostics


# ---- a second screen ----

def two(second, **tuning):
    r = Rig(second_screen=True, **tuning)
    r.a.second = second
    return r


@pytest.mark.parametrize("down,side", [(0, 40), (0, -40), (-22, 0), (-15, 35), (12, -35)])
def test_looking_at_either_screen_or_between_is_facing(down, side):
    r = two((down, side))
    for part in (0, 1, .5, 1, 0):
        r.hold(30, down=part * down, side=part * side)
    assert r.seen("side") == r.seen("down") == 0 and not any(b.turned for _, b in r.log)


def test_other_directions_still_count_with_a_second_screen():
    assert two((0, 40)).hold(30, side=-40).seen("side") > 25       # the other way
    assert two((0, 40)).hold(30, side=75).seen("side") > 25        # beyond the screen
    assert two((-22, 0)).hold(30, side=35).seen("side") > 25
    for second, side in (((-22, 0), 0), ((0, 40), 0), ((0, 40), 40), ((-15, 35), 0)):
        assert two(second).hold(30, down=30, side=side).seen("down") > 25


def test_talking_is_judged_from_the_nearest_screen():
    r = two((0, 40)); r.run(speech(r.rng, 20), side=40)
    assert r.seen("speech") > 12 and r.seen("talk") == 0
    r = two((0, 40)); r.run(speech(r.rng, 20), side=-20)
    assert r.seen("talk") > 12


def test_a_second_screen_without_a_position_silences_turning_only():
    r = two(None).hold(30, side=40)
    assert r.seen("side") == 0 and not r.last.turned
    assert two(None).hold(30, down=30).seen("down") > 25


def test_position_is_ignored_when_the_option_is_off():
    r = Rig(); r.a.second = (0, 40)
    assert r.hold(30, side=40).seen("side") > 25


def test_face_lost_at_the_second_screen_is_presence_only_with_a_body():
    r = two((0, 55)).hold(3).hold(3, side=55).hold(30, face=False)
    assert r.last.present and r.last.since == {}
    r.hold(4, face=False, body=False)
    assert not r.last.present
    assert not two((0, 55)).hold(5).hold(5, face=False).last.present     # was facing the main one


def test_locating_a_screen_with_mesh_or_keypoints_only():
    a = Rig().a
    assert a.locate([FaceReading(BASE.pitch - 12, 33)] * 9) == (-12, 33)
    assert a.locate([FaceReading(ear=.1, nose=1.0)] * 9) == (0, 48)
    assert a.locate([FaceReading()] * 5 + [FaceReading(8, 40)] * 4) is None
    assert a.locate([FaceReading(8, i * 9.0) for i in range(9)]) is None
    assert Rig(None).a.locate([FaceReading(8, 40)] * 9) is None


def test_stored_second_screen_rejects_damage():
    from focustracker.behavior import second_from
    assert second_from([-10, 35.5]) == (-10, 35.5)
    for bad in (None, [], [1], [1, 2, 3], ["x", 1], [nan, 1], [0, 500]):
        assert second_from(bad) is None
