"""Less inference must not mean less detection: the rules that save work, and their limits."""
import random

from focustracker.behavior import Baseline, BehaviorAnalyzer, FaceReading, Tuning
from focustracker.model import US
from focustracker.vision import PhoneAlert
from tests.synthetic import chew, speech, still


def looks(alert, seconds, active=lambda t: False, weak=lambda t: False, hz=3):
    """Seconds in which the object model would run on every sample."""
    out = []
    for i in range(seconds * hz):
        t = 100 + i / hz
        alert.saw(t, active(i / hz), weak(i / hz))
        if t + 1 / hz < alert.until:
            out.append(i / hz)
    return out


def test_a_weak_box_gets_a_short_look_and_then_a_rest():
    out = looks(PhoneAlert(), 54, weak=lambda t: True)
    assert out[0] == 0 and 5 < len(out) / 3 < 12              # not the whole time, but again and again
    assert max(b - a for a, b in zip(out, out[1:])) <= PhoneAlert.REST_S + 1


def test_a_counted_phone_is_watched_at_the_full_rate_even_during_a_rest():
    out = looks(PhoneAlert(), 30, active=lambda t: 8 <= t < 20, weak=lambda t: True)
    assert all(any(abs(t - x) < .01 for x in out) for t in range(9, 24))


def test_no_box_means_no_alert():
    assert looks(PhoneAlert(), 20) == []


def feed(a, t, samples, yaw=0, hz=12):
    """Returns the share of moments that asked for quick sampling. Only sampled moments count."""
    quick, fast, due = 0, True, 0
    for m in samples:
        if fast or t >= due:                                  # as the worker does: 12 Hz or 3 Hz
            b = a.update(t, FaceReading(0, yaw, **m), True)
            fast, due = b.fast, t + US // 3
        quick += fast
        t += US // hz
    return quick / len(samples), t, b


def analyzer(): return BehaviorAnalyzer(Tuning(), Baseline(0, 0))


def test_chewing_is_not_watched_closely_for_ever():
    rng = random.Random(4)
    share, _, b = feed(analyzer(), 0, chew(rng, 60, 12, open_lips=True))
    assert .3 < share < .7 and not b.since


def test_speech_keeps_quick_sampling():
    rng = random.Random(4)
    share, _, b = feed(analyzer(), 0, speech(rng, 60, 12, True), yaw=16)
    assert share > .95 and "talk" in b.since


def test_turning_while_chewing_ends_the_rest_at_once():
    rng, a = random.Random(4), analyzer()
    t, b, food = 0, None, chew(rng, 30, 12, open_lips=True)
    for i in range(0, len(food), 4):
        _, t, b = feed(a, t, food[i:i + 4])
        if t > 6 * US and not b.fast:
            break
    assert t < 30 * US and not b.fast                         # resting now
    share, _, _ = feed(a, t, speech(rng, 3, 12, True), yaw=20)
    assert share > .5


def test_a_still_mouth_costs_nothing():
    share, _, _ = feed(analyzer(), 0, still(random.Random(2), 30, 12))
    assert share < .05
