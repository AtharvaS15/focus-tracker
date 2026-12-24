"""The timing engine. It knows nothing about pixels, Qt, clocks or storage.

It receives timestamped observations ("face present?", "active phone?", and named
behavioural cues such as "down") and user actions, and maintains non-overlapping interruption intervals.

An observation holds until the next one (sample-and-hold), as long as the two are
no further apart than ``max_gap``. Decisions are therefore made at exact instants
(cue onset + threshold) whatever the sampling rate. ``max_gap=None`` asserts
continuous healthy sampling, which is what replay uses. A cue or a clear spell is
trusted only up to ``trust`` after the last observation: silence confirms nothing.

Rules
* A cue that lasts its threshold (inclusive) opens an interruption at its onset.
* If a second cue also qualifies while an interruption is open, the interruption
  is kept as one interval and starts at the earlier of the two onsets.
* An interruption closes at the first clear instant once every cue has been clear
  for ``return`` (inclusive). A shorter clear spell does not split it.
* A manual pause closes only through a manual resume.
* A behavioural cue may be held for a while after it stops, in case it goes on. The
  holding time never counts towards its limit.
* Missing observations open an unresolved interruption from the last good one.
* A label covers only time that was known when it was given. If the camera stops
  reporting during a labelled interruption, the labelled part ends there and an
  unresolved one follows. A manual pause is held by the user, so it is not split.
* "Still studying" and a manual resume silence only the cues that caused the
  interruption. Any other cue keeps its own onset and can still qualify.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass

from .model import BREAK, STUDYING, UNRESOLVED, US, Interval

EVIDENCE_LIMIT = 200
BEHAVIOURS = {"down": "looking down", "side": "turned away", "talk": "possible conversation",
              "speech": "speech-like movement"}
CUES = ("away", "phone", *BEHAVIOURS)


@dataclass(frozen=True)
class Thresholds:
    away: int = 15 * US
    phone: int = 10 * US
    clear: int = 5 * US
    max_gap: int | None = 5 * US
    trust: int = 3 * US // 2          # longer than the slowest sampling period, one second
    down: int = 12 * US
    side: int = 20 * US
    talk: int = 12 * US               # speech-like activity while turned away from the screen
    speech: int = 30 * US             # the same while facing the screen, which is weaker evidence


class Engine:
    def __init__(self, thresholds: Thresholds = Thresholds(), camera: bool = False,
                 start: int = 0, intervals: list[Interval] | None = None):
        self.cfg = thresholds
        self.camera = camera
        self.intervals: list[Interval] = list(intervals or [])
        self.open: Interval | None = None
        self.latched = False          # the open interruption waits for a manual resume
        self.t = start                # latest instant processed
        self.floor = start            # no new interruption may start before this
        self.last_obs = start
        self.lost = False
        self.earliest = start         # no cue may count from before this
        self.quiet = start            # when the most recent cue ended
        self.onset: dict[str, int | None] = dict.fromkeys(CUES)
        self.support: dict[str, int] = {}     # held cues: the last instant they were seen
        self.suppressed: set[str] = set()
        self.clear_since: int | None = None
        self.revision = 0             # bumped whenever intervals change
        self.finished = False
        self._changes: deque = deque(maxlen=EVIDENCE_LIMIT)
        self._state: str | None = None

    # ---- observations -------------------------------------------------------
    def observe(self, t: int, face: bool, phone: bool, since: Mapping[str, int] = {},
                ended: Mapping[str, int] = {}) -> None:
        """`since` holds the behavioural cues active now and when each began; `ended`
        tells when recent ones really stopped, as smoothing reports both late. A cue in
        both is held in case it goes on: it still prevents a return, but only the time
        up to `ended` counts towards its limit."""
        if not self.camera or self.finished or t < self.t:
            return
        self._advance(t)
        if self.lost or self.last_obs < self.earliest:
            self.quiet = self.earliest = t    # nothing carries over an outage
        self.t = self.last_obs = t
        self.lost = False
        self.suppressed.discard("signal")
        now = {c: s for c, s in since.items() if c in BEHAVIOURS}
        if not face:
            now["away"] = t
        if phone:
            now["phone"] = t
        self.support = {c: ended[c] for c in now if c in BEHAVIOURS and c in ended}
        for cue, began in self.onset.items():
            if cue in now:
                start = min(t, max(now[cue], self.earliest))
                if began is None:
                    self.onset[cue] = start
                elif cue in BEHAVIOURS and start > began:   # it ended and began again unobserved
                    self.onset[cue] = start
                    self.suppressed.discard(cue)
            elif began is not None:
                self.onset[cue] = None
                self.suppressed.discard(cue)
                self.quiet = max(self.quiet, min(t, max(began, ended.get(cue, t))))
        self._note(t, " + ".join([c for c in ("away", "phone") if c in now]
                                 + [BEHAVIOURS[c] for c in BEHAVIOURS if c in now]) or "clear")
        self._recompute_clear(t)
        self._evaluate(t)

    def tick(self, t: int) -> None:
        """Called regularly by the app so that silence is noticed. It never
        confirms a cue: only observations can do that."""
        if (self.camera and not self.finished and not self.lost
                and self.cfg.max_gap is not None and t - self.last_obs > self.cfg.max_gap):
            self._lose(max(self.last_obs, self.floor), "signal")

    def signal_lost(self, t: int) -> None:
        """The camera reported a failure at t. What was seen ends at the last
        observation; the delay before the report confirms nothing."""
        if self.camera and not self.finished and not self.lost:
            self._lose(max(self.last_obs, self.floor), "signal")

    def slept(self, t0: int, t1: int) -> None:
        """The Mac was asleep between t0 and t1."""
        if self.finished or t1 <= t0:
            return
        t0 = max(t0, self.t)
        if self.camera and "signal" not in self.suppressed:
            if self.lost:
                if self.open:
                    self._unknown(t0, "sleep")
            else:
                self._advance(t0)
                self._lose(t0, "sleep")
        elif self.open:
            self._unknown(t0, "sleep")
        else:
            self._open(t0, "sleep")
            self._close(t1)
        self.t = max(self.t, t1)
        self.last_obs = max(self.last_obs, t1)

    # ---- user actions -------------------------------------------------------
    def pause(self, t: int) -> None:
        """Manual pause. During an automatic interruption the automatic part ends
        here and a separate, manually held pause begins."""
        t = self._act(t)
        if self.finished or (self.open and self.latched):
            return
        if self.open:
            self._close(t)
        self.open = Interval(t, label=BREAK, source="manual", causes=["manual"])
        self.intervals.append(self.open)
        self.latched = True
        self.revision += 1

    def resume(self, t: int) -> None:
        """Manual resume. It overrides whatever the camera currently sees."""
        t = self._act(t)
        if not self.open or self.finished:
            return
        causes = self.open.causes
        if self.latched:
            self._close(t)
            self.earliest = t
            for cue, since in self.onset.items():   # a cue must qualify afresh
                if since is not None:
                    self.onset[cue] = max(since, t)
        else:
            self._close(self.clear_since if self.clear_since is not None else t)
            self._suppress(causes)
        if self.lost:
            self.suppressed.add("signal")
        self._recompute_clear(t)

    def still_studying(self, t: int, interval_id: str | None = None) -> None:
        """Give the time back. If the interruption is still open, resume at once
        and ignore the cues that caused it until they clear."""
        t = self._act(t)
        if self.open and interval_id in (None, self.open.id):
            causes = self.open.causes
            self.open.label = STUDYING
            self._close(t)
            self._suppress(causes)
            if self.lost:
                self.suppressed.add("signal")
            self._recompute_clear(t)
        else:
            self.label(interval_id, STUDYING)

    def label(self, interval_id: str | None, label: str, note: str | None = None,
              t: int | None = None) -> None:
        """Label an interval. With `t`, a label given while the camera is not
        reporting covers the interruption up to t; what follows stays unresolved."""
        for iv in self.intervals:
            if iv.id == interval_id:
                iv.label = label
                if note is not None:
                    iv.note = note
                self.revision += 1
                if iv is self.open and self.lost and t is not None and not self.finished:
                    self.t = max(self.t, t)
                    self._unknown(self.t, "signal")
                break

    def camera_on(self, t: int) -> None:
        t = self._act(t)
        self.camera = True
        self.lost = False
        self.last_obs = self.earliest = self.quiet = t
        self._reset_cues()

    def camera_off(self, t: int) -> None:
        """Continue on manual timing. An open automatic interruption can no longer
        end by itself, so it waits for a manual resume."""
        t = self._act(t)
        self.camera = False
        self.lost = False
        self._reset_cues()
        if self.open:
            if self.open.label != UNRESOLVED:
                self._unknown(t, "off")
            self.latched = True

    def finish(self, t: int) -> None:
        if self.finished:
            return
        t = self._act(t)
        if self.open:
            self._close(t)
        self.finished = True

    # ---- reading ------------------------------------------------------------
    @property
    def status(self) -> str:
        if self.finished:
            return "finished"
        if not self.open:
            return "running"
        return "paused" if self.latched else "interrupted"

    def pending(self, t: int) -> tuple[str, int] | None:
        """A cue that is building up but has not qualified: (cue, how long)."""
        if self.open or not self.camera or self.lost:
            return None
        found = [(self._seen_for(c, t), c) for c, s in self.onset.items()
                 if s is not None and c not in self.suppressed]
        return (max(found)[1], max(found)[0]) if found else None

    def progress(self, t: int) -> list[tuple[str, int, int, bool]]:
        """Every active cue: (name, how long, limit, silenced by the user)."""
        return [(c, self._seen_for(c, t), getattr(self.cfg, c), c in self.suppressed)
                for c, s in self.onset.items() if s is not None]

    # ---- internals ----------------------------------------------------------
    def _seen_for(self, cue: str, t: int) -> int:
        """How much of an active cue there is evidence for."""
        return max(0, min(t, self.support.get(cue, t)) - self.onset[cue])

    def _act(self, t: int) -> int:
        t = max(t, self.t)
        if not self.finished:
            self._advance(t)
            self.t = t
        return t

    def _advance(self, t: int) -> None:
        if not self.camera or self.lost:
            return
        if self.cfg.max_gap is not None and t - self.last_obs > self.cfg.max_gap:
            self._lose(max(self.last_obs, self.floor), "signal")
        else:
            self._evaluate(t if self.cfg.max_gap is None else min(t, self.last_obs + self.cfg.trust))

    def _evaluate(self, t: int) -> None:
        if self.latched:
            return
        for cue, since in self.onset.items():
            if since is None or cue in self.suppressed:
                continue
            if self._seen_for(cue, t) >= getattr(self.cfg, cue):
                start = max(since, self.floor)
                if self.open is None:
                    self._open(start, cue)
                else:
                    if start < self.open.start:
                        self.open.start = start
                        self.revision += 1
                    if cue not in self.open.causes:
                        self.open.causes.append(cue)
                        self.revision += 1
        if (self.open and self.clear_since is not None
                and t - self.clear_since >= self.cfg.clear):
            self._close(self.clear_since)

    def _lose(self, t: int, cause: str) -> None:
        self.lost = True
        self._reset_cues(keep_signal=True)
        if "signal" not in self.suppressed:
            self._unknown(t, cause)
        self._note(t, "no signal" if cause == "signal" else "asleep")

    def _unknown(self, t: int, cause: str) -> None:
        """Nothing is known from t on. An unresolved interruption simply goes on; a
        labelled one ends at t, because its label says nothing about later time."""
        if self.open is None:
            self._open(t, cause)
        elif self.open.source == "manual":
            return
        elif self.open.label != UNRESOLVED:
            latched = self.latched
            self._close(max(t, self.open.start))
            self._open(max(t, self.floor), cause)
            self.latched = latched
        elif cause not in self.open.causes:
            self.open.causes.append(cause)
            self.revision += 1

    def _reset_cues(self, keep_signal: bool = False) -> None:
        self.onset = dict.fromkeys(CUES)
        self.support = {}
        self.suppressed &= {"signal"} if keep_signal else set()
        self.clear_since = None
        self._state = None

    def _suppress(self, causes: list[str]) -> None:
        self.suppressed |= {c for c, s in self.onset.items() if s is not None and c in causes}

    def _recompute_clear(self, t: int) -> None:
        busy = any(s is not None and c not in self.suppressed for c, s in self.onset.items())
        if busy or self.lost or not self.camera:
            self.clear_since = None
        elif self.clear_since is None:
            self.clear_since = max(self.floor, min(t, self.quiet))

    def _open(self, start: int, cause: str) -> None:
        self.open = Interval(start, causes=[cause],
                             evidence=[list(c) for c in self._changes if c[0] >= start])
        self.latched = False
        self.intervals.append(self.open)
        self.revision += 1

    def _close(self, end: int) -> None:
        iv, self.open, self.latched = self.open, None, False
        iv.end = end
        iv.detected = [iv.start, end]
        self.floor = max(self.floor, end)
        if end <= iv.start:
            self.intervals.remove(iv)
        self.revision += 1

    def _note(self, t: int, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        self._changes.append((t, state))
        if self.open and len(self.open.evidence) < EVIDENCE_LIMIT:
            self.open.evidence.append([t, state])
