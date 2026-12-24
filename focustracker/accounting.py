"""Turns a session's elapsed time and its intervals into totals."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .model import (AWAY, BREAK, OTHER, PHONE, STUDYING, TALK, UNRESOLVED, US, Interval,
                    fmt_dur, fmt_pct)


@dataclass
class Summary:
    elapsed: int = 0
    focused: int = 0
    by_label: dict = field(default_factory=dict)   # label -> microseconds
    longest: int = 0
    interruptions: int = 0            # everything except breaks and restored time
    breaks: int = 0                   # number of planned breaks
    to_review: int = 0                # number of unresolved intervals
    distractions: list = field(default_factory=list)  # (name, microseconds, count)

    @property
    def percent(self) -> float | None:
        return 100 * self.focused / self.elapsed if self.elapsed else None

    @property
    def planned(self) -> int:
        """Time spent on planned breaks."""
        return self.by_label.get(BREAK, 0)

    @property
    def adjusted(self) -> float | None:
        """Focused share of the time that was meant for work, so without planned breaks."""
        rest = self.elapsed - self.planned
        return 100 * self.focused / rest if rest > 0 else None

    def score(self, metric: str = "absolute") -> float | None:
        return self.adjusted if metric == "adjusted" else self.percent

    @property
    def unresolved(self) -> int:
        return self.by_label.get(UNRESOLVED, 0)

    @property
    def provisional(self) -> bool:
        return self.to_review > 0

    @property
    def best_case(self) -> float | None:
        """Percentage if every unresolved minute turned out to be studying."""
        return (100 * (self.focused + self.unresolved) / self.elapsed) if self.elapsed else None

    @property
    def by_time(self) -> list:
        return sorted(self.distractions, key=lambda d: (-d[1], d[0]))

    @property
    def by_count(self) -> list:
        return sorted(self.distractions, key=lambda d: (-d[2], -d[1], d[0]))


NEUTRAL = 5 * 60 * US                 # a score means little before this


def band(value: float | None, elapsed: int, low: float = 50, high: float = 75) -> str:
    """How to colour a score, the same everywhere: neutral, low, mid or high. It goes by
    the number as it is shown, so that 75.0% is never coloured as less than 75."""
    if value is None or elapsed < NEUTRAL:
        return "neutral"
    value = round(value, 1)
    return "low" if value < low else "mid" if value < max(low, high) else "high"


def segments(elapsed: int, intervals: list[Interval]) -> list[tuple[int, int, str, Interval | None]]:
    """Partition [0, elapsed) into (start, end, label, interval); interval None is
    plain focused time. Overlaps, should they ever occur, go to the interval that
    starts later, so no instant is ever counted twice."""
    clipped = []
    for iv in intervals:
        a, b = max(0, iv.start), min(elapsed, elapsed if iv.end is None else iv.end)
        if b > a:
            clipped.append((a, b, iv))
    clipped.sort(key=lambda c: (c[0], c[1]))
    if all(clipped[i][1] <= clipped[i + 1][0] for i in range(len(clipped) - 1)):
        out, t = [], 0
        for a, b, iv in clipped:
            if a > t:
                out.append((t, a, "focus", None))
            out.append((a, b, iv.label, iv))
            t = b
        if elapsed > t:
            out.append((t, elapsed, "focus", None))
        return out
    cuts = sorted({0, elapsed, *(x for a, b, _ in clipped for x in (a, b))})
    out = []
    for a, b in zip(cuts, cuts[1:]):
        owner = next((iv for s, e, iv in reversed(clipped) if s <= a and e >= b), None)
        if out and out[-1][3] is owner:
            out[-1] = (out[-1][0], b, out[-1][2], owner)
        else:
            out.append((a, b, owner.label if owner else "focus", owner))
    return out


def summarize(elapsed: int, intervals: list[Interval]) -> Summary:
    s = Summary(elapsed=max(0, elapsed))
    totals: dict = defaultdict(int)
    found: dict = {}
    seen: set = set()
    run = 0
    for a, b, label, iv in segments(s.elapsed, intervals):
        size = b - a
        if label in ("focus", STUDYING):
            run += size
            s.focused += size
            s.longest = max(s.longest, run)
        else:
            run = 0
        if iv is None:
            continue
        totals[label] += size
        first = iv.id not in seen
        seen.add(iv.id)
        s.to_review += first and label == UNRESOLVED
        s.breaks += first and label == BREAK
        s.interruptions += first and label not in (BREAK, STUDYING)
        if label in (PHONE, TALK, OTHER):
            name = {PHONE: "Phone", TALK: "Conversation"}.get(label) or iv.note.strip() or "Other"
            key = name.casefold()
            name, t, n = found.get(key, (name, 0, 0))
            found[key] = (name, t + size, n + first)
    s.by_label = dict(totals)
    s.distractions = list(found.values())
    return s


def weighted(summaries: list[Summary]) -> Summary:
    """Pool several sessions: total focused / total elapsed, never a mean of means."""
    out = Summary()
    for s in summaries:
        out.elapsed += s.elapsed
        out.focused += s.focused
        out.longest = max(out.longest, s.longest)
        out.interruptions += s.interruptions
        out.breaks += s.breaks
        out.to_review += s.to_review
        for k, v in s.by_label.items():
            out.by_label[k] = out.by_label.get(k, 0) + v
    return out


def _times(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


def suggestion(s: Summary) -> str:
    """One sentence that follows from the numbers, or an admission that none does."""
    if s.elapsed < 5 * 60 * US:
        return "Too short to draw a conclusion. Sessions over five minutes get a suggestion."
    if s.unresolved >= 0.05 * s.elapsed:
        n = s.to_review
        return (f"Review the {n} unlabelled {'pause' if n == 1 else 'pauses'} "
                f"({fmt_dur(s.unresolved)}). Your score is {fmt_pct(s.percent)} now and could be "
                f"as high as {fmt_pct(s.best_case)}.")
    if s.distractions:
        name, spent, n = s.by_time[0]
        if spent >= 0.03 * s.elapsed or n >= 3:
            if name == "Phone":
                return (f"Your phone took {fmt_dur(spent)} and came up {_times(n)}. Try leaving it in "
                        f"another room for one {fmt_dur(max(s.longest, 10 * 60 * US))} block.")
            return (f"“{name}” took {fmt_dur(spent)} and came up {_times(n)}, your largest confirmed "
                    "distraction. Is there one thing you could change before next time?")
    away = s.by_label.get(AWAY, 0)
    if away >= 0.10 * s.elapsed:
        return (f"You were away for {fmt_dur(away)} outside planned breaks. If that was rest, label it "
                "as a break so the record matches your plan.")
    if s.longest >= 90 * 60 * US and not s.breaks:
        return (f"You worked {fmt_dur(s.longest)} without a break. Consider planning a short one "
                "next time.")
    if s.interruptions:
        return (f"Your longest unbroken block was {fmt_dur(s.longest)}. Aim for one block of that "
                "length early in your next session.")
    return f"{fmt_pct(s.percent)} focused with no recorded distractions. Keep the same setup next time."
