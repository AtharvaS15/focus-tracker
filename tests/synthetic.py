"""Synthetic face readings. The mouth models are simplifications written for these
tests, from general knowledge of speech and chewing rates, not recordings of people."""
import math
import random

from focustracker.behavior import Baseline, BehaviorAnalyzer, FaceReading, Tuning
from focustracker.model import US

BASE = Baseline(8.0, 0.0, 0.1)


def speech(rng, seconds, hz=12, pauses=True):
    """Syllables of 120 to 300 ms with uneven openings, in phrases with short pauses."""
    out, t, end = [], 0.0, 0.0
    syllables = []
    while end < seconds:
        phrase = end + rng.uniform(1.2, 3.5)
        while end < phrase:
            d = rng.uniform(.12, .30)
            syllables.append((end, d, rng.uniform(.015, .07)))
            end += d
        if pauses:
            end += rng.uniform(.2, .7)
    i = 0
    for n in range(int(seconds * hz)):
        t = n / hz
        while i + 1 < len(syllables) and syllables[i + 1][0] <= t:
            i += 1
        s, d, h = syllables[i]
        x = (t - s) / d
        o = h * math.sin(math.pi * x) if 0 <= x <= 1 else 0
        out.append(dict(gap=.01 + o + rng.gauss(0, .0015), jaw=min(1, o * 4)))
    return out


def chew(rng, seconds, hz=12, open_lips=False):
    f, out = rng.uniform(1.0, 1.7), []
    for n in range(int(seconds * hz)):
        j = .5 - .5 * math.cos(2 * math.pi * f * n / hz)
        out.append(dict(gap=.008 + (.035 if open_lips else .004) * j + rng.gauss(0, .0015), jaw=.25 * j))
    return out


def yawn(rng, seconds, hz=12):
    out = []
    for n in range(int(seconds * hz)):
        x = (n / hz) % 9
        o = math.sin(math.pi * min(1, x / 5)) if x < 5 else 0
        out.append(dict(gap=.01 + .25 * o + rng.gauss(0, .003), jaw=.9 * o))
    return out


def smile(rng, seconds, hz=12):
    return [dict(gap=.01 + (.06 if (n / hz) % 8 > 4 else 0) + rng.gauss(0, .0015), jaw=.02)
            for n in range(int(seconds * hz))]


def drink(rng, seconds, hz=12):
    """Sips with pursed lips and a cup that makes the mouth landmarks jump about."""
    return [dict(gap=.02 + (rng.gauss(0, .012) if (n / hz) % 6 < 3 else rng.gauss(0, .0015)),
                 jaw=.1, pucker=.85 if (n / hz) % 6 < 3 else .1) for n in range(int(seconds * hz))]


def still(rng, seconds, hz=12):
    return [dict(gap=.01 + rng.gauss(0, .0015), jaw=.01) for _ in range(int(seconds * hz))]


class Rig:
    """Feeds an analyser and samples only as often as it asks, like the camera worker."""
    def __init__(self, baseline=BASE, seed=1, **tuning):
        self.a = BehaviorAnalyzer(Tuning(**tuning), baseline)
        self.t, self.rng, self.log, self.samples = 0, random.Random(seed), [], 0
        self._due = 0

    def run(self, mouths, down=0.0, side=0.0, hz=12, adaptive=True, face=True, body=True, source="mesh", **more):
        for m in mouths:
            if not adaptive or self.t >= self._due - US // 50:
                j = lambda: self.rng.gauss(0, .8)
                r = None
                if face and source == "mesh":
                    r = FaceReading(BASE.pitch + down + j(), BASE.yaw + side + j(), **{"eyes": .1, **m, **more})
                elif face:
                    r = FaceReading(ear=.30 - down / 69, nose=side / 48)
                b = self.a.update(self.t, r, body)
                self.log.append((self.t / US, b))
                self.samples += 1
                self._due = self.t + (US // 12 if b.fast else US // 3)
            self.t += US // hz
        return self

    def hold(self, seconds, **pose):
        return self.run(still(self.rng, seconds), **pose)

    def seen(self, cue):
        """Longest time the cue has been on, in seconds."""
        return max([t - b.since[cue] / US for t, b in self.log if cue in b.since], default=0)

    @property
    def last(self):
        return self.log[-1][1]
