"""Independent regressions and behavioral boundary probes. No native models required."""

import random
import threading
import time
from unittest.mock import patch
from common import TMP, np, report
from PySide6.QtWidgets import QApplication
from focustracker import vision
from focustracker.behavior import Baseline, BehaviorAnalyzer, FaceReading, Tuning
from focustracker.cues import Interpreter, Detection
from focustracker.engine import Engine
from focustracker.live import LiveSession, CannotContinue
from focustracker.model import US
from focustracker.settings import Settings
from focustracker.store import Store
from focustracker.ui.window import FocusApp
from tests.synthetic import speech, still, chew


def rows(e):
    return [[v.start / US, v.end / US, v.label, v.causes] for v in e.intervals]


class Blocked:
    def __init__(self):
        self.blocked, self.release_now = threading.Event(), threading.Event()
        self.closed = False

    def grab(self):
        self.blocked.set()
        self.release_now.wait(8)
        return False

    def release(self):
        self.closed = True

    def isOpened(self):
        return True


class NoInference:
    def close(self):
        pass


def regressions(app):
    cap = Blocked()
    made = []

    def factory(i, settings):
        w = vision.CameraWorker(i, 3, lambda: cap, NoInference)
        made.append(w)
        return w

    f = FocusApp(TMP, make_worker=factory)
    f.pulse.stop()
    out = {}
    try:
        f.link.start(False)
        assert cap.blocked.wait(3)
        f._start_session("camera")
        f.store.db.execute("PRAGMA query_only=ON")
        t = time.perf_counter()
        ok = f.finish()
        dt = time.perf_counter() - t
        rescued = bool(list(TMP.glob("unsaved-*.json")))
        assert not ok and rescued and f.live.engine.finished and made[0]._stop
        assert f.link.state == "closing" and f.link.releasing and dt < 1
        f.link.start(False)
        assert len(made) == 1
        f.link.stop()
        cap.release_now.set()
        assert f.link.wait_released(3)
        app.processEvents()
        assert f.link.state == "off" and cap.closed
        f.store.db.execute("PRAGMA query_only=OFF")
        assert f.finish() and not list(TMP.glob("unsaved-*.json"))
        out.update(
            H1="retry and rescue passed",
            H4=dict(
                finish_return_ms=dt * 1000, release_after_unblock=cap.closed, workers=len(made)
            ),
        )
        f.begin("manual", 0, "manual")
        f.toggle()
        f.timer.chips["later"].click()
        out["manual_review_later_label"] = f.live.engine.open.label
        f.finish()
        # Learn the two directions, disable the second screen and auto-learn
        # a new main baseline. Re-enable the original second screen.
        from focustracker.ui.demo import SimulatedWorker

        f.link._make_worker = SimulatedWorker
        f.begin("calibration", 0, "camera")
        f.setup.power.click()
        f.link.worker.timer.stop()
        f.link.set_posture(Baseline(0, 0))
        f.link.set_second((0, 35))
        f.setup.screens.setChecked(True)
        f.setup.screens.setChecked(False)
        f.setup.readings.extend([FaceReading(0, -30)] * 9)
        f.setup.settle_posture()
        f.setup.screens.setChecked(True)
        a = f.link.interpreter.behavior
        for k in range(100):
            b = a.update(k * US // 3, FaceReading(0, 35), True)
        out["monitor_after_recalibration"] = dict(
            main=a.baseline.yaw,
            stored_offset=a.second,
            original_secondary_yaw=35,
            relative_error=b.side,
            cues=list(b.since),
        )
    finally:
        cap.release_now.set()
        f.shutdown()
    for mode in ("loss", "timeout", "sleep"):
        e = Engine(camera=True)
        for k in range(49):
            e.observe(k * US // 4, True, True)
        e.label(e.open.id, "phone")
        if mode == "loss":
            e.signal_lost(14 * US)
        if mode == "timeout":
            e.tick(19 * US)
        if mode == "sleep":
            e.slept(12 * US, 612 * US)
        for t in range(612, 620):
            e.observe(t * US, True, False)
        e.finish(620 * US)
        assert [(v.start, v.end, v.label) for v in e.intervals] == [
            (0, 12 * US, "phone"),
            (12 * US, 612 * US, "unresolved"),
        ]
        out["H2_" + mode] = rows(e)
    store = Store(TMP / "overlap.sqlite3")
    c = Clock()
    for name in ("A", "B"):
        session = LiveSession.begin(store, Settings(), name, 0, "manual", c)
        c.t += 3600 * US
        session.finish()
        if name == "A":
            first = session.session
    try:
        LiveSession.carry_on(store, Settings(), first, c)
    except CannotContinue:
        out["H3"] = "refused"
    else:
        raise AssertionError("overlapping continuation allowed")
    store.close()
    e = Engine(camera=True)
    for k in range(120):
        t = k * US // 4
        e.observe(t, k < 44, k < 52, {"down": 11 * US} if k >= 44 else {})
        if k == 52:
            e.still_studying(t)
    e.finish(30 * US)
    assert e.intervals[0].label == "studying" and set(e.intervals[1].causes) == {"down", "away"}
    out["H5"] = rows(e)
    return out


class Clock:
    t = 0

    def now(self):
        return self.t

    awake = now

    def wall(self):
        return 1800000000 * US + self.t

    def monotonic(self):
        return self.t / US


def scenario(
    kind,
    duration,
    fps=30,
    rate=3,
    seed=1992,
    yaw=16,
    turn_at=0,
    screen=None,
    phone_start=None,
    phone_length=10,
):
    """Run the actual scheduler under a deterministic frame clock, without inference cost."""
    end = duration + 16
    rng = random.Random(seed)
    gen = dict(talk=speech, chew=chew).get(kind, still)
    extra = {"pauses": False} if kind == "talk" else {"open_lips": True} if kind == "chew" else {}
    mouths = gen(rng, duration, fps, **extra) + still(rng, 17, fps)
    frame = np.random.default_rng(5).integers(0, 255, (96, 160, 3), np.uint8)
    c = Clock()
    i = Interpreter()
    i.behavior.baseline = Baseline(0, 0)
    i.behavior.second = screen
    i.behavior.tuning = Tuning(second_screen=screen is not None)
    e = Engine(camera=True)

    class Feed:
        index = -1
        calls = 0

        def isOpened(self):
            return True

        def grab(self):
            self.index += 1
            c.t = round(self.index * US / fps)
            if self.index >= end * fps:
                w.request_stop()
            return True

        def retrieve(self):
            frame[0, 0, :2] = self.index % 256, self.index // 256
            return True, frame

        def release(self):
            pass

        want_confidence = False

        def detect(self, frame, objects):
            self.calls += 1
            r = FaceReading(
                25 if kind == "down" and c.t < duration * US else 0,
                yaw if c.t >= turn_at * US else 0,
                **mouths[self.index],
            )
            active = (
                objects
                and phone_start is not None
                and phone_start <= c.t / US < phone_start + phone_length
            )
            return Detection(
                faces=[((0.3, 0.3, 0.3, 0.3), None)],
                reading=r,
                phones=[((0.2, 0.4, 0.1, 0.1), 0.8)] if active else [],
            )

    source = Feed()
    w = vision.CameraWorker(i, rate, lambda: source)
    w.msleep = lambda delay: None
    first, spoken, fast = [], [], []

    def observe(t, face, phone, d):
        b = d.behavior
        e.observe(t, face, phone, b.since, b.ended)
        if e.open and not first:
            first.append(t / US)
        if b.speaking:
            spoken.append(t / US)
        if b.fast:
            fast.append(t / US)

    w.observed.connect(observe)
    with patch.object(vision, "clock", c), patch.object(vision, "time", c):
        w._capture(source)
    e.finish(end * US)
    return dict(
        kind=kind,
        duration=duration,
        fps=fps,
        rate=rate,
        turn_at=turn_at,
        yaw=yaw,
        screen=screen,
        first_prompt_s=first or None,
        speaking_samples=len(spoken),
        fast_samples=len(fast),
        calls=source.calls,
        intervals=rows(e),
    )


def probes():
    cases = [scenario("talk", s) for s in (4, 5, 6, 8, 11, 12, 20)]
    cases += [scenario("down", s, yaw=0) for s in (10, 11, 12, 13)]
    cases += [
        scenario("talk", 20, turn_at=15),
        scenario("talk", 20, yaw=32, screen=(0, 32)),
        scenario("talk", 40, yaw=32, screen=(0, 32)),
        scenario("chew", 40),
        scenario("still", 30, yaw=-35, screen=(0, 35)),
        scenario("still", 30, yaw=35, screen=(0, 35)),
    ]
    for fps in (10, 15, 24, 30, 60):
        cases.append(scenario("talk", 25, fps=fps))
    for rate in (1, 2, 5, 10):
        cases.append(scenario("talk", 25, rate=rate))
    a = BehaviorAnalyzer(Tuning(second_screen=True), Baseline(0, 0))
    a.second = (0, 35)
    a.update(0, FaceReading(0, 35), True)
    a.tuning = Tuning(second_screen=False)
    for k in range(1, 100):
        b = a.update(k * US // 3, None, True)
    stale = dict(present=b.present, at_second=b.at_second)
    sweep = []
    for rate in (1, 2, 3):
        for length in (9.8, 10, 10.5, 12):
            trials = [
                scenario("still", 4, rate=rate, yaw=0, phone_start=1 + j / 30, phone_length=length)
                for j in range(60)
            ]
            sweep.append(
                dict(
                    rate=rate,
                    visible_s=length,
                    qualified=sum(bool(q["intervals"]) for q in trials),
                    trials=len(trials),
                )
            )
    mouths = []
    for rate in (2, 3):
        for name, n in (("talk", 6), ("talk", 20), ("chew", 20)):
            trials = [scenario(name, n, rate=rate, seed=seed) for seed in range(20)]
            mouths.append(
                dict(
                    rate=rate,
                    kind=name,
                    duration=n,
                    trials=len(trials),
                    qualified=sum(bool(q["intervals"]) for q in trials),
                    mean_inference_calls=float(np.mean([q["calls"] for q in trials])),
                )
            )
    return dict(
        boundaries=cases,
        screen_disabled_after_turn=stale,
        phone_phase_sweep=sweep,
        mouth_sweep=mouths,
    )


if __name__ == "__main__":
    app = QApplication([])
    report(dict(previous=regressions(app), **probes()))
