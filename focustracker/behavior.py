"""Head posture and speech-like mouth movement, from a few numbers per frame.

Input is a FaceReading: angles and mouth measures, never an image or landmarks. The
analyser keeps at most a few seconds of these numbers in memory and stores nothing.

What it reports is what the camera can support: "looking down", "turned away" and
"possible conversation". It cannot know why, and it never claims an unseen phone.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields
from math import isfinite
from statistics import median, pstdev

from .model import US

# BlazeFace keypoints, used where the face mesh gives up, converted to the mesh's
# degrees. Slopes were fitted on rendered poses (tests/render_poses.py).
EAR_TO_PITCH, NOSE_TO_YAW = 69.0, 48.0
KEYPOINT_PITCH_MAX_YAW = 25.0         # turned further than this, ears say nothing about tilt

SMOOTH = int(1.0 * US)                # median window for angles
ASSERT = int(0.7 * US)                # a shorter glance is not even a cue
RELEASE = int(1.0 * US)               # looking back for less than this does not end a cue
HELD = int(1.5 * US)                  # how fresh a downward pose must be to explain a lost face
STALE = 2 * US                        # a longer silence starts everything afresh

WINDOW = int(2.5 * US)                # mouth movement is judged over this much time
MIN_SPAN = int(1.3 * US)
MIN_RATE = 7.0                        # samples a second needed to tell speech from chewing
SWING = 0.012                         # smallest lip movement that counts, as part of face height
PURSED = 0.6                          # mouthPucker above this looks like a cup or a straw
FAST_FOR = 4 * US                     # keep sampling quickly this long after the mouth moved
PATIENCE, RECHECK = 6 * US, 3 * US    # movement that is not speech gets this long, later this long
MOUTH_REST = 3 * US                   # and is then left alone for this long
TURNED = 12.0                         # degrees off the screen that suggest a listener
HOLD_TURNED, HOLD_FACING = 8 * US, 3 * US     # silence that still belongs to a conversation
TURN_MEMORY = 4 * US                  # over how long "turned while talking" is judged
SPOKEN_SHARE = 0.3                    # part of an episode that must be spoken


@dataclass(frozen=True)
class FaceReading:
    pitch: float | None = None        # degrees, positive when the face points down
    yaw: float | None = None          # degrees, positive towards the right of the picture
    eyes: float = 0.0                 # how far the eyes look down, 0 to 1
    gap: float | None = None          # inner-lip distance / face height
    jaw: float = 0.0                  # jawOpen coefficient
    pucker: float = 0.0               # mouthPucker coefficient
    ear: float | None = None          # keypoints: ears below the eyes, in eye distances
    nose: float | None = None         # keypoints: nose beside the ear centre, in ear distances

    @property
    def source(self) -> str:
        return "mesh" if self.pitch is not None else "keypoints" if self.ear is not None else "none"


@dataclass(frozen=True)
class Baseline:
    """Normal screen-facing posture: five numbers, all that calibration stores."""
    pitch: float
    yaw: float
    eyes: float = 0.0
    ear: float = 0.30
    nose: float = 0.0

    @classmethod
    def learn(cls, readings: list[FaceReading], known: "Baseline | None" = None,
              steady: float = 5.0) -> "Baseline | None":
        """From a few seconds of looking at the screen; None if too few or not still.
        `known` supplies the keypoint numbers when these readings have none."""
        mesh = [r for r in readings if r.pitch is not None]
        if len(mesh) < 6 or len(mesh) < 0.6 * len(readings):
            return None
        pitch, yaw = median(r.pitch for r in mesh), median(r.yaw for r in mesh)
        off = sorted(max(abs(r.pitch - pitch), abs(r.yaw - yaw)) for r in mesh)
        if off[int(0.8 * (len(off) - 1))] > steady:
            return None
        ears = [r.ear for r in mesh if r.ear is not None]
        noses = [r.nose for r in mesh if r.nose is not None]
        return cls(round(pitch, 1), round(yaw, 1), round(median(r.eyes for r in mesh), 2),
                   round(median(ears), 2) if ears else (known or cls).ear,
                   round(median(noses), 2) if noses else (known or cls).nose)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw) -> "Baseline | None":
        try:
            values = {f.name: float(raw[f.name]) for f in fields(cls)}
        except (KeyError, TypeError, ValueError):
            return None
        ok = all(isfinite(v) for v in values.values()) and abs(values["pitch"]) < 60 and abs(values["yaw"]) < 60
        return cls(**values) if ok else None


@dataclass(frozen=True)
class Tuning:
    posture: bool = True
    side: bool = True
    speech: bool = True
    paper: bool = False               # downward reading and writing is allowed
    second_screen: bool = False       # there is another screen to look at
    down_angle: float = 18.0
    side_angle: float = 25.0
    sensitivity: float = 0.5          # 0 to 1; higher reports speech on weaker evidence


@dataclass
class Behavior:
    """The analyser's view of one moment."""
    since: Mapping[str, int] = field(default_factory=dict)   # active cues and their onsets
    # When recent cues really stopped. A cue in both is only held, in case it goes on:
    # what was seen of it ends here, and the holding time is no evidence.
    ended: Mapping[str, int] = field(default_factory=dict)
    present: bool = False             # head bowed out of sight, body still there
    fast: bool = False                # wants more samples a second
    down: float | None = None         # degrees below the baseline
    side: float | None = None
    source: str = "none"
    speech: float | None = None       # 0 to 1; None while it cannot be judged
    speaking: bool = False
    turned: bool = False
    at_second: bool = False           # nearer to the second screen than to the main one
    rate: float = 0.0                 # mouth samples a second
    calibrated: bool = False


class Held:
    """One cue with hysteresis. It turns on above `enter` and off below `leave`, and
    remembers when the crossing really happened rather than when it was believed."""

    def __init__(self):
        self.since: int | None = None     # onset while the cue is on
        self.rising: int | None = None
        self.falling: int | None = None

    def update(self, t: int, value: float | None, enter: float, leave: float) -> int | None:
        """Returns the end time at the moment the cue turns off."""
        if self.since is None:
            if value is None or value < enter:
                self.rising = None
            else:
                self.rising = t if self.rising is None else self.rising
                if t - self.rising >= ASSERT:
                    self.since, self.rising, self.falling = self.rising, None, None
            return None
        if value is not None and value >= leave:
            self.falling = None
            return None
        self.falling = t if self.falling is None else self.falling
        if t - self.falling >= RELEASE:
            end, self.since, self.falling = self.falling, None, None
            return end
        return None


def swings(samples: list[tuple[int, float]], size: float) -> list[tuple[int, float]]:
    """Turning points (time, value) of a signal, ignoring wiggles smaller than size."""
    if not samples:
        return []
    out, (t_hi, hi), (t_lo, lo), direction = [], samples[0], samples[0], 0
    for t, v in samples[1:]:
        if v > hi:
            t_hi, hi = t, v
        if v < lo:
            t_lo, lo = t, v
        if direction >= 0 and hi - v >= size:
            out.append((t_hi, hi)); direction, t_lo, lo, t_hi, hi = -1, t, v, t, v
        elif direction <= 0 and v - lo >= size:
            out.append((t_lo, lo)); direction, t_hi, hi, t_lo, lo = 1, t, v, t, v
    return out


def speech_score(window: list[tuple[int, FaceReading]]) -> tuple[float | None, list[tuple[int, float]]]:
    """How speech-like the lips moved, 0 to 1, with the turning points found.

    Speech opens and closes the lips several times a second, unevenly. Chewing is
    slower, even and mostly closed-lipped; a yawn is one long opening; a smile is one
    change; a cup or a straw keeps the lips pursed. Reading aloud *is* speech and
    cannot be told apart here, so facing the screen is given a longer limit instead."""
    mouth = [(t, r) for t, r in window if r.gap is not None]
    if len(mouth) < 6:
        return None, []
    span = mouth[-1][0] - mouth[0][0]
    if span < MIN_SPAN or (len(mouth) - 1) * US / span < MIN_RATE:
        return None, []
    lips, held = [], mouth[0][1].gap
    for t, r in mouth:                    # a cup or straw makes pursed lips jump about: not evidence
        held = held if r.pucker >= PURSED else r.gap
        lips.append((t, held))
    points = swings(lips, SWING)
    if len(points) < 3:
        return 0.0, points
    rate = len(points) * US / span
    score = min(1.0, max(0.0, (rate - 2.6) / 2.4))
    heights = [abs(b[1] - a[1]) for a, b in zip(points, points[1:])]
    times = [b[0] - a[0] for a, b in zip(points, points[1:])]
    if len(heights) >= 4:                 # jaws at work are regular, talk is not
        uneven = pstdev(heights) / (sum(heights) / len(heights)) + pstdev(times) / (sum(times) / len(times))
        if uneven < 0.35:
            score *= 0.4
    wide = longest = 0
    for (t0, a), (t1, b) in zip(mouth, mouth[1:]):
        wide = wide + t1 - t0 if a.jaw >= 0.5 and b.jaw >= 0.5 else 0
        longest = max(longest, wide)
    if longest >= 0.9 * US:
        score = 0.0                       # yawn
    return score, points


class BehaviorAnalyzer:
    def __init__(self, tuning: Tuning = Tuning(), baseline: Baseline | None = None):
        # The UI thread may replace the tuning and the screens at any time. The analysing
        # thread takes both screens in one step and then forgets where the head pointed.
        self._tuning = tuning
        self._screens: tuple[Baseline | None, tuple[float, float] | None] = (baseline, None)
        self._moved = self._restart = False
        self.ignore_facing_speech = False     # "I am reading aloud", for this session
        self.reset()

    @property
    def tuning(self) -> Tuning:
        return self._tuning

    @tuning.setter
    def tuning(self, new: Tuning) -> None:
        old, self._tuning = self._tuning, new
        if new.second_screen != old.second_screen:
            self._moved = True

    @property
    def baseline(self) -> Baseline | None:
        return self._screens[0]

    @baseline.setter
    def baseline(self, new: Baseline | None) -> None:
        self.set_screens(new, self._screens[1])

    @property
    def second(self) -> tuple[float, float] | None:
        """The second screen: degrees (down, side) from the baseline."""
        return self._screens[1]

    @second.setter
    def second(self, new: tuple[float, float] | None) -> None:
        self.set_screens(self._screens[0], new)

    def set_screens(self, baseline: Baseline | None, second: tuple[float, float] | None) -> None:
        if (baseline, second) != self._screens:
            self._screens = (baseline, second)
            self._moved = True

    def restart(self) -> None:
        """Another capture begins: the next reading starts from nothing."""
        self._restart = True

    def _forget_direction(self) -> None:
        self._angles.clear()
        self._down, self._side = Held(), Held()
        self._down_seen = self._second_seen = None
        self._turning, self._turned_at, self._turn_from = 0.0, None, None

    def reset(self) -> None:
        self._last: int | None = None
        self._angles: deque = deque()
        self._down, self._side = Held(), Held()
        self._down_seen: int | None = None    # last time the face was seen pointing down
        self._second_seen: int | None = None  # and pointing at the second screen
        self._ended: dict[str, int] = {}
        self._reset_speech()

    def _reset_speech(self) -> None:
        self._mouth: deque = deque()
        self._gap: float | None = None
        self._stirs: deque = deque(maxlen=2)
        self._fast_until = 0
        self._dull_from: int | None = None    # since when quick sampling has found no speech
        self._mouth_rest = 0                  # no quick sampling before this
        self._rejected = False                # this movement was already looked at in vain
        self._rejected_turned = False
        self._speaking = False
        self._episode: int | None = None
        self._spoke_at = 0                    # the latest lip movement that was speech
        self._supported = 0                   # the same, while enough of the episode was spoken
        self._spoken = self._length = 0
        self._turning = 0.0                   # recent share of time turned away, 0 to 1
        self._turn_from: int | None = None    # when the present turn may have begun
        self._turned_at: int | None = None    # since when the episode counts as turned
        self._reported: str | None = None

    def update(self, t: int, reading: FaceReading | None, body: bool = False) -> Behavior:
        """One frame. `body`: an upper body is visible, with or without a face."""
        if self._restart or self._last is not None and (t <= self._last or t - self._last > STALE):
            self._restart = False
            self.reset()
        if self._moved:                   # cleared before the screens are read, so no change is missed
            self._moved = False
            self._forget_direction()
        screens = self._screens
        dt = 0 if self._last is None else t - self._last
        self._last = t
        tune, out = self._tuning, Behavior(calibrated=screens[0] is not None)
        out.source = reading.source if reading else "none"
        out.down, out.side = self._relative(t, reading, tune, screens)
        unknown = tune.second_screen and screens[1] is None
        self._posture(t, tune, out, body, screens[0], unknown)
        if self._second_seen is not None and out.side is None and body and t - self._second_seen <= HELD:
            self._second_seen, out.present = t, True    # turned too far to be found, body still there
        # A second screen that was never shown to the app could be in any direction.
        out.turned = out.side is not None and out.side >= TURNED and not unknown
        self._speech(t, dt, tune, reading, out)
        since, held = {}, {}
        for cue, state in (("down", self._down), ("side", self._side)):
            if state.since is not None:
                since[cue] = state.since
                if state.falling is not None:
                    held[cue] = state.falling
        if self._reported:
            # Speech at the screen before the turn has its own, longer limit.
            since[self._reported] = self._turned_at if self._reported == "talk" else self._episode
            held[self._reported] = self._supported
        out.since = since
        out.at_second = self._second_seen is not None
        self._ended = {c: e for c, e in self._ended.items() if t - e < 20 * US and c not in since}
        out.ended = {**self._ended, **held}
        return out

    # ---- posture ----
    def _relative(self, t: int, r: FaceReading | None, tune: Tuning, screens) -> tuple[float | None, float | None]:
        base = screens[0]
        if base is None or r is None or r.source == "none":
            self._angles.clear()
            return None, None
        down, side, near = self._from_screens(*self._place(r, base), screens[1] if tune.second_screen else None)
        if r.pitch is not None and down >= 8:     # a bowed head with lowered eyes; eyes alone prove nothing
            down += min(8.0, 16 * max(0.0, r.eyes - base.eyes))
        self._angles.append((t, down, side, near))
        while t - self._angles[0][0] > SMOOTH or len(self._angles) > 3 and self._angles[1][0] <= t - SMOOTH // 2:
            self._angles.popleft()
        down, side, near = (median(a[i] for a in self._angles) for i in (1, 2, 3))
        self._second_seen = t if near >= 0.6 and side < TURNED else None
        return down, side

    @staticmethod
    def _place(r: FaceReading, base: Baseline) -> tuple[float | None, float]:
        """Degrees below and beside the main screen; below is None if it cannot be told."""
        if r.pitch is not None:
            return r.pitch - base.pitch, r.yaw - base.yaw
        side = NOSE_TO_YAW * (r.nose - base.nose)
        return EAR_TO_PITCH * (base.ear - r.ear) if abs(side) < KEYPOINT_PITCH_MAX_YAW else None, side

    @staticmethod
    def _from_screens(down: float | None, side: float, second) -> tuple[float, float, float]:
        """Degrees below and beside the nearest point on the line between both screens,
        and where on it that point is: 0 is the main screen, 1 the second."""
        d2, s2 = second or (0.0, 0.0)
        if down is None:                  # turned too far to judge the tilt: assume none
            near = min(1.0, max(0.0, side / s2)) if abs(s2) > 5 else 0.0
            return 0.0, abs(side - near * s2), near
        length = d2 * d2 + s2 * s2
        near = min(1.0, max(0.0, (down * d2 + side * s2) / length)) if length > 1 else 0.0
        return down - near * d2, abs(side - near * s2), near

    def locate(self, readings: list[FaceReading], steady: float = 6.0) -> tuple[float, float] | None:
        """Where a few seconds of looking at another screen point, or None if the face
        was mostly not found or not still. Works on turned faces the mesh cannot follow."""
        base = self.baseline
        if base is None:
            return None
        found = [self._place(r, base) for r in readings if r.source != "none"]
        if len(found) < 6 or len(found) < 0.6 * len(readings):
            return None
        tilts = [d for d, _ in found if d is not None] or [0.0]
        down, side = median(tilts), median(s for _, s in found)
        off = sorted(max(abs((down if d is None else d) - down), abs(s - side)) for d, s in found)
        return None if off[int(0.8 * (len(off) - 1))] > steady else (round(down, 1), round(side, 1))

    def _posture(self, t: int, tune: Tuning, out: Behavior, body: bool, base, unknown: bool) -> None:
        down, side = out.down, out.side
        if not tune.posture or tune.paper or base is None:
            self._down, self._down_seen = Held(), None
        else:
            leave = 0.67 * tune.down_angle
            if down is not None:
                self._down_seen = t if down >= leave else None
            elif self._down_seen is not None and body and (
                    self._down.since is not None or t - self._down_seen <= HELD):
                # The head went down and out of the detector's reach, but the body stayed.
                down, out.present = tune.down_angle, True
            self._step(self._down, "down", t, down, tune.down_angle, leave)
        if not (tune.posture and tune.side) or base is None or unknown:      # unknown: the second screen
            self._side = Held()
        else:
            self._step(self._side, "side", t, side, tune.side_angle, 0.72 * tune.side_angle)

    def _step(self, held: Held, name: str, t: int, value, enter: float, leave: float) -> None:
        end = held.update(t, value, enter, leave)
        if end is not None:
            self._ended[name] = end

    # ---- speech ----
    def _wants_quick(self, t: int, mouth: bool, turned: bool) -> bool:
        """Quick sampling is expensive. Speech keeps it. Other movement, such as chewing,
        gets a fair look and is then only checked now and then, unless the head turns
        away or back, since that is when a conversation is likely to start."""
        if not mouth or self._speaking or self._episode is not None or t >= self._fast_until:
            self._dull_from, self._mouth_rest, self._rejected = None, 0, False
            return mouth and (self._speaking or self._episode is not None)
        if t < self._mouth_rest:
            if turned == self._rejected_turned:
                return False
            self._mouth_rest, self._rejected = 0, False
        if self._dull_from is None:
            self._dull_from = t
        elif t - self._dull_from >= (RECHECK if self._rejected else PATIENCE):
            self._dull_from, self._mouth_rest = None, t + MOUTH_REST
            self._rejected, self._rejected_turned = True, turned
            return False
        return True

    def _speech(self, t: int, dt: int, tune: Tuning, r: FaceReading | None, out: Behavior) -> None:
        if not tune.speech:
            if self._episode is not None or self._mouth:
                self._reset_speech()
            return
        gap = r.gap if r else None
        if gap is not None:
            if self._gap is not None and abs(gap - self._gap) >= SWING:
                self._stirs.append(t)
            self._gap = gap
            self._mouth.append((t, r))
        while self._mouth and t - self._mouth[0][0] > WINDOW:
            self._mouth.popleft()
        # At the slow rate two lip movements close together are reason to look closer.
        if len(self._stirs) == 2 and t - self._stirs[0] <= 2 * US:
            self._fast_until = t + FAST_FOR
        # Judge only the recent, densely sampled part.
        dense = []
        for item in reversed(self._mouth):
            if dense and dense[-1][0] - item[0] > US // 4:
                break
            dense.append(item)
        dense.reverse()
        score, points = speech_score(dense)
        out.speech = score
        if dense and len(dense) > 1:
            out.rate = (len(dense) - 1) * US / (dense[-1][0] - dense[0][0])
        enter = 1 - tune.sensitivity
        was = self._speaking
        self._speaking = score is not None and score >= (0.6 * enter if was else enter)
        out.speaking = self._speaking
        out.fast = self._wants_quick(t, gap is not None, out.turned)
        if self._speaking:
            self._spoke_at = max(self._spoke_at, points[-1][0])
            if self._episode is None:
                self._episode = self._mouth[0][0] if t - self._mouth[0][0] < WINDOW else points[0][0]
                self._episode = min(self._episode, points[0][0])
                self._spoken = t - self._episode
                self._length = self._spoken
                self._supported = self._episode
                self._turning, self._turned_at = float(out.turned), self._episode if out.turned else None
                self._turn_from = self._turned_at
        if self._episode is None:
            return
        if was or not self._speaking:
            self._length += dt
            self._spoken += dt if self._speaking else 0
            self._turning += (out.turned - self._turning) * min(1.0, dt / TURN_MEMORY)
        if out.turned and self._turn_from is None:
            self._turn_from = t
        elif not out.turned and self._turning < 0.3:
            self._turn_from = None
        if self._turned_at is None and self._turning >= 0.6 and self._turn_from is not None:
            self._turned_at = max(self._episode, self._turn_from, t - TURN_MEMORY)
        elif self._turned_at is not None and self._turning < 0.3:
            self._turned_at = None
        turned = self._turned_at is not None
        if t - self._spoke_at > (HOLD_TURNED if turned else HOLD_FACING):
            if self._reported:
                self._ended[self._reported] = self._spoke_at
            self._episode = self._reported = None
            return
        enough = self._spoken >= SPOKEN_SHARE * self._length
        if enough:
            self._supported = self._spoke_at
        if self._reported or enough:
            self._reported = None if (not turned and self.ignore_facing_speech) else "talk" if turned else "speech"


def second_from(raw) -> tuple[float, float] | None:
    """A stored second-screen position, or None if it is missing or damaged."""
    try:
        down, side = (float(v) for v in raw)
    except (TypeError, ValueError):
        return None
    return (down, side) if isfinite(down) and isfinite(side) and max(abs(down), abs(side)) < 100 else None
