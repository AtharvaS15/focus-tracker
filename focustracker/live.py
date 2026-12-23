"""A running session: joins the clocks, the engine and the store. No Qt here, so
tests drive it with fake clocks."""
from __future__ import annotations

from . import clock
from .accounting import Summary, summarize
from .cues import GapFiller
from .engine import Engine
from .model import US, Interval, Session
from .settings import Settings
from .store import Store

SAVE_EVERY = 5 * US
SLEEP_MIN = 2 * US


class LiveSession:
    def __init__(self, store: Store, settings: Settings, session: Session,
                 intervals: list[Interval] | None = None, clocks=clock,
                 camera: bool | None = None):
        self.store, self.session, self.clocks = store, session, clocks
        offset = session.elapsed
        self._base = clocks.now() - offset
        self._last_tick = (clocks.now(), clocks.awake())
        self.engine = Engine(settings.thresholds(), camera=session.mode == "camera" if camera is None else camera,
                             start=offset, intervals=intervals)
        self.filler = GapFiller()
        self._saved_revision = -1
        self._saved_at = offset
        session.status = "active"
        self._persist(force=True)

    @classmethod
    def begin(cls, store: Store, settings: Settings, goal: str, target: int, mode: str,
              clocks=clock) -> "LiveSession":
        return cls(store, settings, Session(goal=goal, mode=mode, target=target,
                                            started_at=clocks.wall()), clocks=clocks)

    @classmethod
    def carry_on(cls, store: Store, settings: Settings, session: Session,
                 clocks=clock) -> "LiveSession":
        """Continue an ended or recovered session. The time in between is added as
        one unresolved interval, never as focus. The camera stays off until the user
        turns it on again."""
        intervals = store.events(session.id)
        now = max(session.elapsed, clocks.wall() - session.started_at)
        if now > session.elapsed:
            intervals.append(Interval(session.elapsed, now, causes=["closed"],
                                      detected=[session.elapsed, now]))
        session.elapsed = now
        return cls(store, settings, session, intervals, clocks, camera=False)

    def now(self) -> int:
        return self.clocks.now() - self._base

    # ---- inputs ----
    def observe(self, clock_us: int, face: bool, phone: bool) -> None:
        for sample in self.filler.push(clock_us - self._base, face, phone):
            self.engine.observe(*sample)
        self._persist()

    def tick(self) -> None:
        clock_now, awake = self.clocks.now(), self.clocks.awake()
        before, awake_before = self._last_tick
        self._last_tick = (clock_now, awake)
        asleep = (clock_now - before) - (awake - awake_before)
        if asleep >= SLEEP_MIN:
            self._flush()
            self.engine.slept(before - self._base, clock_now - self._base)
        self.engine.tick(self.now())
        self._persist()

    def signal_lost(self) -> None:
        self._flush()
        self.engine.signal_lost(self.now())
        self._persist()

    def _flush(self) -> None:
        for sample in self.filler.flush():
            self.engine.observe(*sample)

    def act(self, name: str, *args) -> None:
        """pause, resume, still_studying, camera_on or camera_off, at this instant."""
        self._flush()
        getattr(self.engine, name)(self.now(), *args)
        self._persist()

    def label(self, interval_id: str, label: str, note: str | None = None) -> None:
        self.engine.label(interval_id, label, note)
        self._persist()

    def finish(self) -> Session:
        if not self.engine.finished:
            self.tick()                       # notices sleep that ended just now
            self._flush()
            self.engine.finish(self.now())
            self.session.elapsed = self.engine.t
            self.session.status = "done"
            self.store.save(self.session, self.engine.intervals)
        return self.session

    # ---- outputs ----
    def summary(self) -> Summary:
        return summarize(self.now(), self.engine.intervals)

    def to_review(self) -> list[Interval]:
        return [iv for iv in self.engine.intervals if iv.label == "unresolved"]

    def _persist(self, force: bool = False) -> None:
        if self.engine.finished:
            return
        t = self.now()
        changed = self.engine.revision != self._saved_revision
        if force or changed or t - self._saved_at >= SAVE_EVERY:
            self.session.elapsed = max(t, self.session.elapsed)
            self.store.save(self.session, self.engine.intervals if force or changed else None)
            self._saved_revision, self._saved_at = self.engine.revision, t
