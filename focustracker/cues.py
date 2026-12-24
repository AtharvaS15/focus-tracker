"""Turns raw per-sample detections into calibrated cues, without Qt or OpenCV."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from statistics import median

from .behavior import Behavior, BehaviorAnalyzer, FaceReading
from .model import US

Box = tuple[float, float, float, float]          # x, y, width, height as fractions of the frame


@dataclass
class Detection:
    """What the models reported for one frame."""
    faces: list[tuple[Box, float | None]] = field(default_factory=list)   # the mesh gives no score
    phones: list[tuple[Box, float]] = field(default_factory=list)
    persons: list[tuple[Box, float]] = field(default_factory=list)
    reading: FaceReading | None = None    # angles and mouth of the largest face
    behavior: Behavior | None = None      # filled in by Interpreter.behave
    face_confidence: float | None = None  # only when BlazeFace ran by itself
    ms: dict[str, float] = field(default_factory=dict)    # measured model time
    stamp: int = 0                        # when the session received it, clock microseconds
    others: list[tuple[str, Box, float]] = field(default_factory=list) # other kinds of object, for display only


def _iou(a: Box, b: Box) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / (a[2] * a[3] + b[2] * b[3] - w * h)


def same_place(a: Box, b: Box) -> bool:
    """True if two boxes are plausibly the same motionless object."""
    if _iou(a, b) >= 0.5:
        return True
    dx = abs(a[0] + a[2] / 2 - b[0] - b[2] / 2)
    dy = abs(a[1] + a[3] / 2 - b[1] - b[3] / 2)
    ratio = (a[2] * a[3]) / max(1e-9, b[2] * b[3])
    return dx < 0.3 * b[2] and dy < 0.3 * b[3] and 0.55 < ratio < 1.8


class Interpreter:
    """Decides whether a face is present and whether a phone is *active*: visible
    inside the working area and not at a calibrated resting place."""

    def __init__(self, phone_confidence: float = 0.45, accept_person: bool = False):
        self.phone_confidence = phone_confidence
        self.accept_person = accept_person
        self.area: Box = (0.0, 0.0, 1.0, 1.0)
        self.resting: list[Box] = []
        self._phone_was_active = False
        self.behavior = BehaviorAnalyzer()

    def behave(self, clock_us: int, d: Detection) -> Behavior:
        """Posture and speech for this frame. Call it before `read`."""
        d.behavior = self.behavior.update(clock_us, d.reading, any(c >= 0.4 for _, c in d.persons))
        return d.behavior

    def read(self, d: Detection) -> tuple[bool, bool]:
        face = (bool(d.faces) or (self.accept_person and any(c >= 0.5 for _, c in d.persons))
                or bool(d.behavior and d.behavior.present))
        # Once a phone is seen, slightly lower scores keep it seen.
        floor = self.phone_confidence - (0.1 if self._phone_was_active else 0)
        phone = any(c >= floor and self.is_active(box) for box, c in d.phones)
        self._phone_was_active = phone
        return face, phone

    def is_active(self, box: Box) -> bool:
        x, y = box[0] + box[2] / 2, box[1] + box[3] / 2
        ax, ay, aw, ah = self.area
        return (ax <= x <= ax + aw and ay <= y <= ay + ah
                and not any(same_place(box, r) for r in self.resting))


def find_resting(samples: list[Detection], share: float = 0.4) -> list[Box]:
    """Phones that stayed in one place through at least `share` of the samples."""
    groups: list[list[Box]] = []
    for d in samples:
        for box, _ in d.phones:
            for g in groups:
                if same_place(box, g[-1]):
                    g.append(box)
                    break
            else:
                groups.append([box])
    return [tuple(median(b[i] for b in g) for i in range(4))
            for g in groups if len(g) >= max(2, share * len(samples))]


class GapFiller:
    """Detectors blink. If a face or phone disappears for no longer than `fill` and
    then comes back, the gap is treated as if it had been seen throughout. Samples
    keep their own timestamps and are released once their status is certain, up to
    `fill` later, so onsets stay exact."""

    def __init__(self, fill: int = int(1.2 * US)):
        self.fill = fill
        self.waiting: deque = deque()
        self.last_on: list[int | None] = [None, None]

    def push(self, t: int, face: bool, phone: bool) -> list[tuple[int, bool, bool]]:
        self.waiting.append((t, face, phone))
        return self._release(None)

    def flush(self, assume_present: bool = True) -> list[tuple[int, bool, bool]]:
        """Release everything now. When the user acts, a trailing dropout is taken as a
        blink; when the camera stops or the session ends, nothing is filled in."""
        return self._release(assume_present)

    def _release(self, undecided: bool | None) -> list[tuple[int, bool, bool]]:
        out = []
        while self.waiting:
            t, *raw = self.waiting[0]
            decided = [self._decide(c, raw[c], undecided) for c in (0, 1)]
            if None in decided:
                break
            self.waiting.popleft()
            for c in (0, 1):
                if raw[c]:
                    self.last_on[c] = t
            out.append((t, *decided))
        return out

    def _decide(self, c: int, on: bool, undecided: bool | None) -> bool | None:
        if on:
            return True
        last = self.last_on[c]
        if last is None:
            return False
        back = next((s[0] for s in self.waiting if s[1 + c]), None)
        if back is not None:
            return back - last <= self.fill
        if self.waiting[-1][0] - last > self.fill:
            return False
        return undecided
