"""M1 and M2 of the independent review: sleep must be accounted for before anything
else happens, and time without observations must never confirm anything."""
import pytest

from focustracker.accounting import summarize
from focustracker.engine import Engine
from focustracker.live import LiveSession
from focustracker.model import US
from focustracker.settings import Settings
from tests.test_records import play
from tests.test_reliability import feed, rows


def manual(store, clock):
    live = LiveSession.begin(store, Settings(), "x", 0, "manual", clock)
    for _ in range(80):
        clock.run(.25); live.tick()
    return live


# ---- M1 ----

@pytest.mark.parametrize("first", ["tick", "pause", "label", "finish", "signal_lost"])
def test_m1_sleep_is_unresolved_whatever_happens_first_after_waking(store, clock, first):
    live = manual(store, clock)
    clock.sleep(600)
    if first == "tick":
        live.tick()
    elif first == "pause":
        live.act("pause")
    elif first == "label":
        live.label("nothing", "break")
    elif first == "signal_lost":
        live.signal_lost()
    live.finish()
    m = summarize(live.session.elapsed, live.engine.intervals)
    assert (m.focused, m.unresolved, m.elapsed) == (20 * US, 600 * US, 620 * US)


def test_m1_first_event_is_a_camera_observation(store, clock):
    live = LiveSession.begin(store, Settings(), "x", 0, "camera", clock)
    play(live, clock, 30)
    clock.sleep(600)
    clock.run(.1); live.observe(clock.now(), True, False)
    play(live, clock, 10)
    live.finish()
    iv, = live.engine.intervals
    assert "sleep" in iv.causes and iv.label == "unresolved" and iv.end - iv.start >= 600 * US


def test_m1_sleep_during_a_manual_pause_stays_the_users_pause(store, clock):
    live = manual(store, clock)
    live.act("pause"); clock.sleep(600); live.act("resume"); clock.run(10); live.finish()
    assert [(iv.label, iv.end - iv.start) for iv in live.engine.intervals] == [("break", 600 * US)]


# ---- M2 ----

def test_m2_failure_report_delay_does_not_confirm_a_phone():
    e = Engine(camera=True)
    feed(e, 0, 10, "clear"); feed(e, 10, 18, "phone")
    e.signal_lost(21 * US)
    e.finish(60 * US)
    assert e.intervals[0].causes == ["signal"] and e.intervals[0].start == 17.75 * US


def test_m2_failure_report_delay_does_not_confirm_a_return():
    e = Engine(camera=True)
    feed(e, 0, 10, "clear"); feed(e, 10, 25, "phone"); feed(e, 25, 28, "clear")
    e.signal_lost(31 * US); e.finish(100 * US)
    assert rows(e) == [(10, 100, "unresolved")]


@pytest.mark.parametrize("act", ["pause", "finish", "slept"])
def test_m2_no_other_event_confirms_unobserved_time(act):
    e = Engine(camera=True)
    feed(e, 0, 10, "clear"); feed(e, 10, 18, "phone")         # 8 s seen, then 4.5 s of silence
    e.slept(22 * US, 50 * US) if act == "slept" else getattr(e, act)(22 * US)
    assert all("phone" not in iv.causes for iv in e.intervals)


def test_m2_silence_before_a_contradicting_sample_confirms_nothing():
    e = Engine(camera=True)
    feed(e, 0, 10, "clear"); feed(e, 10, 18, "phone")
    e.observe(22 * US, True, False)
    assert e.intervals == []
    feed(e, 22, 30, "phone"); feed(e, 30, 40, "phone")
    assert e.status == "interrupted" and e.open.start == 22 * US


def test_m2_trailing_dropout_is_not_filled_in_at_a_failure_or_finish(store, clock):
    for end in ("signal_lost", "finish"):
        live = LiveSession.begin(store, Settings(), "x", 0, "camera", clock)
        play(live, clock, 10)
        play(live, clock, 9.6, phone=True); play(live, clock, .9)
        getattr(live, end)()
        assert all("phone" not in iv.causes for iv in live.engine.intervals), end
        live.finish()


def test_m2_healthy_sampling_is_unaffected_at_the_slowest_rate():
    e = Engine(camera=True)
    feed(e, 0, 20, "clear", 1); feed(e, 20, 30, "phone", 1); feed(e, 30, 36, "clear", 1)
    assert rows(e) == [(20, 30, "unresolved")]
