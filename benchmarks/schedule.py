"""Inference calls and detection quality over minutes, on a simulated clock.

The production worker loop, interpreter, engine and gap filling run on made-up readings at
30 pictures a second. Counts are exact and repeatable, unlike CPU readings, but they say
nothing about how well the models see. Works on any revision with the same worker."""

import argparse
import random
from unittest.mock import patch
from common import np, report
from focustracker import vision
from focustracker.behavior import Baseline, FaceReading, Tuning
from focustracker.cues import Detection, GapFiller, Interpreter
from focustracker.engine import Engine
from focustracker.model import US
from tests.synthetic import chew, speech, still

FPS = 30
HELD, REST = (0.2, 0.4, 0.1, 0.1), (0.7, 0.8, 0.1, 0.1)


class Clock:
    t = 0

    def now(self):
        return self.t

    def monotonic(self):
        return self.t / US


def mouth(kind, rng, seconds):
    if kind == "talk":
        return speech(rng, seconds, FPS, True)
    if kind == "chew":
        return chew(rng, seconds, FPS, open_lips=True)
    return still(rng, seconds, FPS)


def simulate(plan, seed=1, phone=lambda s, rng: [], resting=(), adaptive=False, scene=None):
    """`plan`: rows of seconds, mouth, yaw. `phone(second, rng)`: boxes seen by the model."""
    rng, clock = random.Random(seed), Clock()
    frames, yaws = [], []
    for seconds, kind, yaw in plan:
        part = mouth(kind, rng, seconds)
        frames += part
        yaws += [yaw] * len(part)
    noise = np.random.default_rng(5).integers(0, 255, (720, 1280, 3), np.uint8)
    i, e, filler = Interpreter(), Engine(camera=True), GapFiller()
    i.resting = list(resting)
    i.behavior.baseline, i.behavior.tuning = Baseline(0, 0), Tuning()
    count, first, extras = dict(face=0, objects=0, observations=0), [], []

    class Feed:
        index, want_confidence = -1, False

        def isOpened(self):
            return True

        def grab(self):
            self.index += 1
            clock.t = round(self.index * US / FPS)
            if self.index >= len(frames) - 1:
                worker.request_stop()
            return True

        def retrieve(self):
            f = noise if scene is None else scene(clock.t / US, noise)
            f[0, 0, :2] = self.index % 256, self.index // 256 % 256
            return True, f

        def release(self):
            pass

        def detect(self, _, objects):
            count["face"] += 1
            count["objects"] += bool(objects)
            return Detection(
                faces=[((0.3, 0.3, 0.3, 0.3), None)],
                reading=FaceReading(0, yaws[self.index], **frames[self.index]),
                phones=phone(clock.t / US, rng) if objects else [],
            )

    source = Feed()
    worker = vision.CameraWorker(i, 3, lambda: source)
    worker.msleep = lambda ms: None
    if adaptive:
        worker.save_power = True

    def observe(t, face, held, d):
        count["observations"] += 1
        extras.append((d.behavior.since, d.behavior.ended))
        for sample in filler.push(t, face, held):
            e.observe(*sample, *extras.pop(0))
        if e.open and not first:
            first.append(t / US)

    worker.observed.connect(observe)
    with patch.object(vision, "clock", clock), patch.object(vision, "time", clock):
        worker._capture(source)
    total = len(frames) / FPS
    e.finish(round(total * US))
    return dict(
        face_per_s=round(count["face"] / total, 3),
        objects_per_s=round(count["objects"] / total, 3),
        observations_per_s=round(count["observations"] / total, 3),
        first_prompt_s=round(first[0], 2) if first else None,
        intervals=[[round(v.start / US, 2), round(v.end / US, 2), v.causes] for v in e.intervals],
    )


def box(score, where=HELD):
    return lambda s, rng: [(where, score)]


def workloads():
    """Five minutes each. How much inference does a situation cost in the long run?"""
    calm = [(300, "still", 0)]
    return dict(
        quiet=simulate(calm),
        weak_box=simulate(calm, phone=box(0.26)),
        weak_near_limit=simulate(calm, phone=box(0.42)),
        resting_phone=simulate(calm, phone=box(0.8, REST), resting=[REST]),
        phone_in_use=simulate(calm, phone=box(0.8)),
        chewing=simulate([(300, "chew", 0)]),
        chewing_turned=simulate([(300, "chew", 16)]),
        conversation=simulate([(300, "talk", 16)]),
        reading_aloud=simulate([(300, "talk", 0)]),
        # Mostly quiet work, with a snack, a chat and a phone.
        mixed=simulate(
            [(120, "still", 0), (60, "chew", 0), (60, "still", 0), (30, "talk", 16), (30, "still", 0)],
            phone=lambda s, rng: [(HELD, 0.8)] if 200 <= s < 220 else [(REST, 0.28)],
        ),
    )


def spread(values):
    found = sorted(v for v in values if v is not None)
    return dict(
        found=len(found),
        trials=len(values),
        median=round(float(np.median(found)), 2) if found else None,
        p95=round(float(np.percentile(found, 95)), 2) if found else None,
    )


def quality(trials):
    """Seconds from the true beginning to the first prompt, over random patterns and phases."""

    def after(begin, results):
        return spread([r["first_prompt_s"] and r["first_prompt_s"] - begin for r in results])

    def flicker(mean, spread_, length):
        # An unsteady phone: its score jumps about from one look to the next.
        return lambda s, rng: [(HELD, rng.gauss(mean, spread_))] if 20 <= s < 20 + length else []

    out = {}
    seeds = range(trials)
    shift = [s / FPS for s in range(trials)]
    out["talk_turned"] = after(10, [simulate([(10, "still", 16), (25, "talk", 16), (12, "still", 0)], s) for s in seeds])
    out["talk_after_chewing"] = after(
        30, [simulate([(5, "still", 0), (25, "chew", 0), (30, "talk", 16), (12, "still", 0)], s) for s in seeds]
    )
    # The chewing length varies, so that speech begins in every phase of a rest from quick sampling.
    late = []
    for s in seeds:
        n = 25 + s / 3
        r = simulate([(5, "still", 16), (n, "chew", 16), (30, "talk", 16), (12, "still", 0)], s)
        late.append(r["first_prompt_s"] and r["first_prompt_s"] - 5 - n)
    out["talk_after_chewing_same_direction"] = spread(late)
    out["short_talk_6s"] = after(5, [simulate([(5, "still", 16), (6, "talk", 16), (15, "still", 16)], s) for s in seeds])
    out["chewing_60s"] = after(0, [simulate([(60, "chew", 16)], s) for s in seeds])
    for length in (9.5, 11, 12, 15):
        out[f"phone_{length:g}s"] = after(
            20,
            [simulate([(45, "still", 0)], phone=lambda s, rng, d=d, n=length: [(HELD, 0.8)] if 20 + d <= s < 20 + d + n else [])
             for d in shift],
        )
    for name, mean, sd in (("steady", 0.5, 0.04), ("unsteady", 0.45, 0.08), ("poor", 0.38, 0.08)):
        out[f"phone_{name}_20s"] = after(20, [simulate([(50, "still", 0)], s, flicker(mean, sd, 20)) for s in seeds])
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trials", type=int, default=20)
    a = p.parse_args()
    report(dict(workloads=workloads(), quality=quality(a.trials)), **vars(a))
