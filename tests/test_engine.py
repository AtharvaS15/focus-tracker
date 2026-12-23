import json
import random
import subprocess
from pathlib import Path

import pytest

from focustracker.accounting import summarize
from focustracker.engine import Engine, Thresholds
from focustracker.model import US
from focustracker.replay import STATES, replay

ROOT = Path(__file__).resolve().parent.parent


def spans(duration, *events):
    return replay({"duration_s": duration, "events": list(events)})["intervals"]


def eng(**kw):
    e = Engine(Thresholds(**kw), camera=True)
    e.observe(0, True, False)
    return e


def feed(e, a, b, state, step=0.25):
    """Healthy samples in [a, b)."""
    t = a
    while t < b:
        e.observe(int(t * US), *STATES[state])
        t += step


def secs(e):
    return [(iv.start / US, None if iv.end is None else iv.end / US) for iv in e.intervals]


@pytest.mark.parametrize("duration,events,expected", [
    (60, [[0, "clear"], [20, "phone"], [32, "clear"]], [[20, 32]]),
    # thresholds are inclusive
    (60, [[20, "phone"], [30, "clear"]], [[20, 30]]),
    (60, [[20, "phone"], [29.999999, "clear"]], []),
    (60, [[20, "away"], [35, "clear"]], [[20, 35]]),
    (60, [[20, "away"], [34.9, "clear"]], []),
    (60, [[0.1, "phone"], [10.1, "clear"]], [[0.1, 10.1]]),
    (30, [[20, "phone"]], [[20, 30]]),
    (29.9, [[20, "phone"]], []),
    # returning
    (60, [[10, "phone"], [25, "clear"], [30, "phone"], [33, "clear"]], [[10, 25]]),
    (60, [[10, "phone"], [25, "clear"], [29.9, "phone"], [33, "clear"]], [[10, 33]]),
    (60, [[10, "phone"], [55, "clear"]], [[10, 55]]),
    (60, [[10, "phone"], [56, "clear"]], [[10, 60]]),
    # changing and overlapping cues make one interval
    (60, [[10, "phone"], [22, "away"], [40, "clear"]], [[10, 40]]),
    (60, [[10, "away"], [27, "phone"], [30, "clear"]], [[10, 30]]),
    (60, [[10, "away"], [14, "both"], [24, "phone"], [30, "clear"]], [[14, 30]]),
    # phone qualifies first, then the earlier absence qualifies too
    (60, [[10, "away"], [13, "both"], [40, "clear"]], [[10, 40]]),
    # two cues that never qualify on their own do not add up
    (60, [[10, "phone"], [19, "away"], [33, "clear"]], []),
    # a cue is continuous across "both"
    (60, [[10, "away"], [20, "both"], [22, "away"], [25, "clear"]], [[10, 25]]),
    # repeated states change nothing; an interrupted cue starts again
    (60, [[10, "phone"], [15, "phone"], [20, "clear"]], [[10, 20]]),
    (60, [[10, "phone"], [19, "clear"], [20, "phone"], [29, "clear"]], []),
    (0, [], []),
    (60, [], []),
    (60, [[0, "away"]], [[0, 60]]),
    (60, [[70, "phone"]], []),
    (60, [[32, "clear"], [20, "phone"]], [[20, 32]]),
])
def test_rules(duration, events, expected):
    assert spans(duration, *events) == expected


def reference(duration, events, away=15, phone=10, clear=5):
    """Independent second-by-second reading of the rules, on an integer grid."""
    changes, now, state = dict(events), "clear", []
    for s in range(duration):
        now = changes.get(s, now)
        state.append(now)
    runs = lambda f: [(a, b) for a in range(duration) if f(state[a]) and (a == 0 or not f(state[a - 1]))
                      for b in [next((x for x in range(a, duration) if not f(state[x])), duration)]]
    # (decided at, onset) for each qualifying cue
    hits = sorted([(a + away, a) for a, b in runs(lambda s: s in ("away", "both")) if b - a >= away]
                  + [(a + phone, a) for a, b in runs(lambda s: s in ("phone", "both")) if b - a >= phone])
    returns = [a for a, b in runs(lambda s: s == "clear") if b - a >= clear]
    out = []
    for decided, onset in hits:
        if out and decided <= out[-1][1]:
            out[-1][0] = min(out[-1][0], onset)
            continue
        out.append([onset, next((r for r in returns if r >= decided), duration)])
    return out


def test_against_independent_reference_and_sampled_feed():
    rng = random.Random(7)
    for _ in range(1500):
        duration = rng.randint(1, 150)
        events, t = [], 0
        while t < duration:
            events.append([t, rng.choice(list(STATES))])
            t += rng.choice([1, 2, 4, 5, 6, 9, 10, 11, 14, 15, 16, 20])
        want = reference(duration, events)
        got = replay({"duration_s": duration, "events": events})
        assert got["intervals"] == want, events
        assert got["focused_s"] == duration - sum(b - a for a, b in want)
        # the live path (discrete samples, gap detection on) gives the same answer
        e = Engine(camera=True)
        for i, (a, s) in enumerate(events):
            feed(e, a, events[i + 1][0] if i + 1 < len(events) else duration, s, step=0.5)
            e.tick(int(a * US))
        e.finish(duration * US)
        assert [[iv.start // US, iv.end // US] for iv in e.intervals] == want, events


def test_manual_pause_needs_manual_resume():
    e = eng()
    feed(e, 0, 10, "clear"); e.pause(10 * US)
    feed(e, 10, 60, "clear")
    assert e.status == "paused"
    feed(e, 60, 90, "phone")
    e.resume(90 * US)
    assert secs(e) == [(10, 90)] and e.intervals[0].label == "break"
    feed(e, 90, 99.9, "phone")             # the phone must qualify afresh
    assert e.status == "running"
    feed(e, 100, 101, "phone")
    assert secs(e) == [(10, 90), (90, None)]


def test_pause_during_interruption_does_not_overlap():
    e = eng()
    feed(e, 0, 20, "clear"); feed(e, 20, 35, "phone")
    e.pause(35 * US); e.resume(50 * US); e.finish(60 * US)
    assert secs(e) == [(20, 35), (35, 50)]


def test_manual_mode_ignores_observations_and_double_actions():
    e = Engine(camera=False)
    feed(e, 0, 60, "away")
    e.tick(100 * US)
    assert e.intervals == []
    e.pause(100 * US); e.pause(110 * US); e.resume(120 * US); e.resume(130 * US)
    e.finish(140 * US); e.finish(200 * US); e.pause(210 * US)
    assert secs(e) == [(100, 120)] and e.t == 140 * US


def test_still_studying_restores_resumes_and_suppresses_same_cue():
    e = eng()
    feed(e, 0, 20, "clear"); feed(e, 20, 33, "phone")
    assert e.status == "interrupted"
    e.still_studying(33 * US)
    assert e.status == "running"
    feed(e, 33, 120, "phone")
    assert len(e.intervals) == 1           # same continuous phone: no new prompt
    feed(e, 120, 122, "both"); feed(e, 122, 140, "away")
    assert e.status == "interrupted"       # a different cue still counts
    feed(e, 140, 150, "clear"); feed(e, 150, 165, "phone")
    assert secs(e) == [(20, 33), (120, 140), (150, None)]   # and so does a new phone cue
    e.finish(165 * US)
    s = summarize(165 * US, e.intervals)
    assert s.focused == (165 - 20 - 15) * US


def test_still_studying_after_automatic_return_only_relabels():
    e = eng()
    feed(e, 0, 20, "clear"); feed(e, 20, 33, "phone"); feed(e, 33, 45, "clear")
    first = e.intervals[0]
    feed(e, 45, 56, "phone")
    e.still_studying(56 * US, first.id)
    assert first.label == "studying" and e.status == "interrupted"


def test_manual_resume_overrides_visible_phone():
    e = eng()
    feed(e, 0, 20, "clear"); feed(e, 20, 33, "phone")
    e.resume(33 * US)
    feed(e, 33, 90, "phone")
    assert secs(e) == [(20, 33)] and e.intervals[0].label == "unresolved"


def test_missing_observations_become_unresolved_not_absence():
    e = eng()
    feed(e, 0, 20.25, "clear")
    e.tick(24 * US); assert e.status == "running"
    e.tick(26 * US)
    assert e.status == "interrupted" and secs(e) == [(20, None)]
    assert e.intervals[0].causes == ["signal"] and e.intervals[0].label == "unresolved"
    feed(e, 40, 50, "clear"); e.finish(50 * US)
    assert secs(e) == [(20, 40)]


def test_cue_does_not_count_across_a_gap():
    e = eng()
    feed(e, 0, 10, "clear"); feed(e, 10, 18, "phone")
    e.observe(30 * US, True, True)         # no tick in between, e.g. a stalled app
    assert secs(e) == [(17.75, None)] and e.intervals[0].causes == ["signal"]
    feed(e, 30.25, 40, "phone"); assert e.intervals[0].causes == ["signal"]
    feed(e, 40, 41, "phone"); assert e.intervals[0].causes == ["signal", "phone"]
    assert len(e.intervals) == 1


def test_manual_timing_after_camera_loss():
    e = eng()
    feed(e, 0, 10, "clear"); e.signal_lost(12 * US)
    assert e.status == "interrupted"
    e.camera_off(30 * US); assert e.status == "paused"
    e.resume(30 * US); e.tick(500 * US); e.finish(500 * US)
    assert secs(e) == [(9.75, 30)]


def test_resume_while_camera_is_still_lost():
    e = eng()
    e.signal_lost(3 * US); e.resume(20 * US); e.tick(100 * US)
    assert secs(e) == [(0, 20)]
    feed(e, 100, 110, "clear"); e.tick(116 * US)     # it came back, then failed again
    assert secs(e) == [(0, 20), (109.75, None)]


def test_no_first_frame():
    e = Engine(camera=True)
    e.tick(6 * US)
    assert secs(e) == [(0, None)]


def test_sleep_in_each_mode():
    m = Engine(camera=False)
    m.slept(100 * US, 400 * US); m.finish(500 * US)
    assert secs(m) == [(100, 400)] and m.intervals[0].causes == ["sleep"]
    p = Engine(camera=False)
    p.pause(50 * US); p.slept(100 * US, 400 * US); p.resume(450 * US)
    assert secs(p) == [(50, 450)]
    c = eng()
    feed(c, 0, 20, "clear"); c.slept(20 * US, 400 * US); c.tick(401 * US)
    feed(c, 402, 410, "clear"); c.finish(410 * US)
    assert secs(c) == [(20, 402)] and c.intervals[0].causes == ["sleep"]


def test_intervals_never_overlap_under_random_use():
    rng = random.Random(3)
    for _ in range(400):
        e, t = Engine(camera=True), 0.0
        for _ in range(120):
            t += rng.choice([0.1, 0.3, 0.3, 1, 3, 7])
            us, r = int(t * US), rng.random()
            if r < .8: e.observe(us, rng.random() < .6, rng.random() < .4)
            else: rng.choice([lambda: e.pause(us), lambda: e.resume(us), lambda: e.still_studying(us),
                              lambda: e.tick(us), lambda: e.signal_lost(us), lambda: e.camera_off(us),
                              lambda: e.camera_on(us), lambda: e.slept(us, us + 2 * US)])()
        end = int(t * US) + 3 * US
        e.finish(end)
        for a, b in zip(e.intervals, e.intervals[1:]):
            assert a.start < a.end <= b.start < b.end
        s = summarize(e.t, e.intervals)
        assert s.focused + sum(v for k, v in s.by_label.items() if k != "studying") == e.t


def test_replay_command():
    def run(text):
        p = subprocess.run(["bash", "replay.sh"], cwd=ROOT, input=text, capture_output=True, text=True)
        return p.returncode, json.loads(p.stdout)
    assert run('{"duration_s":60,"events":[[0,"clear"],[20,"phone"],[32,"clear"]]}') == (
        0, {"focused_s": 48, "intervals": [[20, 32]]})
    assert run('{"duration_s":0,"events":[]}') == (0, {"focused_s": 0, "intervals": []})
    code, out = run('{"duration_s":5,"events":[[1,"asleep"]]}')
    assert code == 2 and "error" in out
    assert run("nonsense")[0] == 2
    assert run('{"duration_s":5,"events":7}')[0] == 2
