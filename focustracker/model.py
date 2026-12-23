"""Plain data shared by the engine, the store and the UI. Times are integer
microseconds from the start of the session, so thresholds compare exactly."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

US = 1_000_000

UNRESOLVED, STUDYING, PHONE, TALK, BREAK, AWAY, OTHER = (
    "unresolved", "studying", "phone", "conversation", "break", "away", "other")

LABELS = {
    STUDYING: "Still studying",
    PHONE: "Phone distraction",
    TALK: "Conversation",
    BREAK: "Planned break",
    AWAY: "Away",
    OTHER: "Other",
    UNRESOLVED: "Review later",
}

CAUSES = {
    "phone": "phone in view",
    "away": "no face in view",
    "down": "looking down",
    "side": "turned away from the screen",
    "talk": "possible conversation",
    "speech": "speech-like mouth movement",
    "signal": "camera gave no usable picture",
    "off": "camera was turned off",
    "sleep": "Mac was asleep",
    "closed": "app was not running",
    "manual": "paused by you",
    "added": "added by you",
}


def new_id() -> str:
    return uuid.uuid4().hex


@dataclass
class Interval:
    start: int
    end: int | None = None            # exclusive; None while still open
    label: str = UNRESOLVED
    source: str = "auto"              # auto | manual | user
    causes: list[str] = field(default_factory=list)
    note: str = ""
    evidence: list = field(default_factory=list)   # [[t_us, "phone"], ...] cue changes
    detected: list | None = None      # original [start, end] before corrections
    id: str = field(default_factory=new_id)

    def describe(self) -> str:
        return ", ".join(CAUSES.get(c, c) for c in self.causes) or "interruption"


@dataclass
class Session:
    goal: str = ""
    mode: str = "manual"              # manual | camera
    target: int = 0                   # focused-time target, 0 = none
    started_at: int = 0               # unix time in microseconds
    elapsed: int = 0
    status: str = "active"            # active | done | recovered
    id: str = field(default_factory=new_id)


def fmt_clock(us: int) -> str:
    s = max(0, us) // US
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


def fmt_dur(us: int) -> str:
    s = round(max(0, us) / US)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min" + (f" {s % 60} s" if s < 600 and s % 60 else "")
    m = round(s / 60)
    return f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "")


def fmt_pct(value: float | None) -> str:
    return "–" if value is None else f"{value:.1f}%"
