"""Says in plain words what the camera reports and why the timer runs, waits or stands
still. It only reads the engine and the latest sample. No Qt, no judgement of its own."""
from __future__ import annotations

from dataclasses import dataclass

from .model import US

CUE = {"phone": "Phone in view", "away": "No face in view", "down": "Looking down",
       "side": "Turned away", "talk": "Possible conversation", "speech": "Speech-like movement"}
UNTIL = {"phone": "the phone is out of view", "away": "you are back in view", "down": "you look up",
         "side": "you face the screen", "talk": "the conversation ends", "speech": "the speech ends"}


@dataclass(frozen=True)
class Meter:
    """Progress towards a limit: seconds so far, of how many."""
    name: str
    seconds: float
    limit: float
    kind: str = "cue"                 # cue | return | silenced

    @property
    def text(self) -> str:
        if self.kind == "silenced":
            return "ignored until it ends"
        if self.seconds >= self.limit:
            return f"{int(self.seconds)} s, limit {self.limit:g} s"
        return f"{int(self.seconds)} of {self.limit:g} s"


def meters(engine, now: int) -> list[Meter]:
    """What is building up, the closest to its limit first, or the way back."""
    if engine.finished or not engine.camera:
        return []
    cfg = engine.cfg
    if engine.open and not engine.latched and engine.clear_since is not None:
        return [Meter("All clear", max(0, now - engine.clear_since) / US, cfg.clear / US, "return")]
    found = [Meter(CUE[cue], held / US, limit / US, "silenced" if silent else "cue")
             for cue, held, limit, silent in engine.progress(now)]
    return sorted(found, key=lambda m: (m.kind == "silenced", -m.seconds / m.limit))


def reason(engine, now: int) -> tuple[str, str]:
    """(state, why) for the timer right now."""
    e = engine
    clear = f"{e.cfg.clear / US:g} s"
    if e.status == "finished":
        return "Finished", "The session has ended."
    if e.status == "paused":
        if e.open.source == "manual":
            return "Paused", "You paused the timer. It waits for Resume."
        return "Paused", "The camera is off, so the timer waits for Resume."
    if e.status == "interrupted":
        if e.lost:
            return "Paused", "No usable camera picture. Timing goes on once there is one."
        if e.clear_since is not None:
            left = max(0, e.cfg.clear - (now - e.clear_since)) / US
            return "Returning", f"All clear. The timer resumes in {left:.0f} s."
        active = [c for c, *_, silent in e.progress(now) if not silent]
        cause = next((c for c in e.open.causes if c in active), active[0] if active else None)
        if cause:
            return "Paused", f"{CUE[cause]}. The timer resumes {clear} after {UNTIL[cause]}."
        return "Paused", f"{e.open.describe().capitalize()}. The timer resumes after {clear} without a cue."
    if not e.camera:
        return "Running", "Timing by hand. The camera is not used."
    waiting = [m for m in meters(e, now) if m.kind == "cue"]
    if waiting:
        m = waiting[0]
        return "Running", f"{m.name} for {int(m.seconds)} of the {m.limit:g} s that pause the timer."
    if any(m.kind == "silenced" for m in meters(e, now)):
        return "Running", "You said that you are still studying, so this cue is ignored until it ends."
    return "Running", "Nothing in view that would pause it."


def readouts(d, interpreter, settings) -> list[tuple[str, str]]:
    """The newest measurements as (name, value). What cannot be told is said so."""
    b, out = d.behavior, []
    if not d.faces:
        head = "face not found"
    elif b is None or b.down is None and b.side is None:
        head = "not measured, no screen posture is set" if b is None or not b.calibrated else "not measured"
    else:
        parts = [] if b.down is None else [f"{abs(b.down):.0f}° {'down' if b.down >= 0 else 'up'}"]
        parts += [] if b.side is None else [f"{abs(b.side):.0f}° to the side"]
        head = ", ".join(parts)
    out.append(("Head", head))
    out.append(("Facing", facing(d, settings)))
    if not settings.watch_speech:
        talk = "not watched"
    elif b is None or b.speech is None:
        talk = "no lip movement to judge" if d.faces else "face not found"
    elif b.speaking or {"talk", "speech"} & set(b.since):
        talk = f"possible conversation, {b.speech:.0%}" if b.turned else f"speech-like, {b.speech:.0%}"
    else:
        talk = f"none, {b.speech:.0%}"
    out.append(("Speech", talk))
    best = max(d.phones, key=lambda p: p[1], default=None)
    if best is None:
        phone = "none in view"
    else:
        box, score = best
        phone = f"{score:.0%}, " + ("ignored: resting or outside the area" if not interpreter.is_active(box) else
                                    "counts" if score >= interpreter.phone_confidence else
                                    f"too uncertain, counts from {interpreter.phone_confidence:.0%}")
    out.append(("Phone", phone))
    return out


def facing(d, settings) -> str:
    b = d.behavior
    if b is None or not d.faces:
        return "body in view, face hidden" if b and b.present else "nobody in view" if not d.persons else "a person, no face"
    if not b.calibrated:
        return "unknown, no screen posture is set"
    if "side" in b.since:
        return "turned away"
    if b.at_second:
        return "second screen"
    if (b.down or 0) >= settings.down_angle:
        return "down, allowed while using paper" if settings.accept_person else "down"
    if (b.side or 0) >= settings.side_angle:
        return "to the side" if not settings.second_screen else "between or beside the screens"
    return "screen"
