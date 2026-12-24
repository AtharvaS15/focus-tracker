"""Accelerate application time, keeping real Qt painting and SQLite operations."""

import argparse
import gc
import random
import sys
import time
from common import TMP, memory, report
from PySide6.QtWidgets import QApplication
from focustracker.behavior import Baseline, FaceReading
from focustracker.cues import Detection
from focustracker.live import LiveSession
from focustracker.model import US
from focustracker.settings import Settings
from focustracker.ui import theme
from focustracker.ui.demo import SimulatedWorker
from focustracker.ui.window import FocusApp
from tests.synthetic import speech


class SyntheticTime:
    t = 0

    def now(self):
        return self.t

    awake = now

    def wall(self):
        return 1800000000 * US + self.t


def simulate(hours, render):
    app = QApplication([])
    app.setStyle("Fusion")
    theme.apply(app, False)
    f = FocusApp(TMP, make_worker=SimulatedWorker)
    f.pulse.stop()
    f.link.start(False)
    worker = f.link.worker
    worker.timer.stop()
    c = SyntheticTime()
    settings = Settings(second_screen=True)
    i = f.link.interpreter
    i.behavior.baseline = Baseline(0, 0)
    i.behavior.second = (0, 35)
    i.behavior.tuning = settings.tuning()
    f._run(lambda: LiveSession.begin(f.store, settings, "Synthetic coursework", 0, "camera", c))
    app.processEvents()
    saves = rewrites = 0
    save = f.store.save

    def counted(s, events=None):
        nonlocal saves, rewrites
        save(s, events)
        saves += 1
        rewrites += int(events is not None)

    f.store.save = counted
    samples = speech(random.Random(17), 25, 12, False)
    face = [((0.35, 0.25, 0.3, 0.4), None)]
    phone = [((0.4, 0.3, 0.1, 0.2), 0.8)]
    snapshots = []
    maxwait = maxmouth = maxangles = fast = observations = 0
    start = time.monotonic()
    cpu = time.process_time()
    # 12 Hz grid. A 20 s phone per 5 min, a 25 s talk per hour and regular second screen visits.
    for j in range(hours * 43200 + 1):
        c.t = j * US // 12
        sec = j // 12
        m = j % 43200 - 120 * 12
        talking = 0 <= m < len(samples)
        if j % 4 == 0 or talking:
            yaw = -16 if talking else 35 if 180 <= sec % 300 < 225 else 0
            r = FaceReading(0, yaw, **(samples[m] if talking else {"gap": 0.01}))
            d = Detection(face, phone if 60 <= sec % 300 < 80 else [], reading=r)
            i.behave(c.t, d)
            maxmouth = max(maxmouth, len(i.behavior._mouth))
            maxangles = max(maxangles, len(i.behavior._angles))
            if j % 4 == 0:
                worker.observed.emit(c.t, *i.read(d), d)
                observations += 1
                maxwait = max(maxwait, len(f.live._extras))
            else:
                fast += 1
        if j % 3 == 0:
            if render:
                f._tick()
                app.processEvents()
            else:
                f.live.tick()
        if j % 43200 == 0:
            gc.collect()
            s = f.live.summary()
            snapshots.append(
                dict(
                    hour=j // 43200,
                    events=s.interruptions,
                    focused_s=s.focused / US,
                    cpu_s=round(time.process_time() - cpu, 3),
                    **memory(),
                )
            )
            print(snapshots[-1], file=sys.stderr, flush=True)
    elapsed, used = time.monotonic() - start, time.process_time() - cpu
    assert f.finish()
    events = f.store.events(f.review.session.id)
    phones = [(e.start / US, e.end / US) for e in events if "phone" in e.causes]
    assert phones == [(300 * k + 60, 300 * k + 80) for k in range(12 * hours)]
    assert all(a.end <= b.start for a, b in zip(events, events[1:]))
    assert all(set(e.causes) <= {"phone", "talk"} for e in events)
    assert len(events) == 13 * hours
    assert sum(e.end - e.start for e in events) + s.focused == s.elapsed
    result = dict(
        wall_s=elapsed,
        cpu_s=used,
        observations=observations,
        timer_ticks=hours * 14400 + 1,
        extra_mouth_frames=fast,
        snapshots=snapshots,
        saves_after_begin=saves,
        event_rewrites=rewrites,
        max_waiting=maxwait,
        max_mouth=maxmouth,
        max_angles=maxangles,
        history_count=len(events),
        review_score=f.review.hero.text(),
    )
    f.shutdown()
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--hours", type=int, default=12)
    p.add_argument("--no-render", action="store_true")
    a = p.parse_args()
    report(simulate(a.hours, not a.no_render), **vars(a))
