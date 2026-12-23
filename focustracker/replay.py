"""stdin: one JSON object with calibrated cue changes. stdout: focused seconds and
interruption intervals, from the same engine and accounting code as the app."""
from __future__ import annotations

import json
import sys
from decimal import Decimal

from .accounting import summarize
from .engine import Engine, Thresholds
from .model import US

STATES = {"clear": (True, False), "phone": (True, True),
          "away": (False, False), "both": (False, True)}


def _us(value) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError(f"not a number of seconds: {value!r}")
    value = Decimal(str(value))
    if not value.is_finite():
        raise ValueError("times must be finite")
    return int((value * US).to_integral_value())


def _seconds(us: int):
    return us // US if us % US == 0 else us / US


def replay(data: dict) -> dict:
    if not isinstance(data, dict) or "duration_s" not in data:
        raise ValueError("expected an object with duration_s and events")
    duration = _us(data["duration_s"])
    if duration < 0:
        raise ValueError("duration_s must not be negative")
    changes = []
    for event in data.get("events") or []:
        if not isinstance(event, (list, tuple)) or len(event) != 2 or event[1] not in STATES:
            raise ValueError(f"expected [second, state] with a state in {list(STATES)}: {event!r}")
        changes.append((_us(event[0]), event[1]))
    changes.sort(key=lambda c: c[0])          # stable: the last of equal times wins
    initial = [s for t, s in changes if t <= 0]
    engine = Engine(Thresholds(max_gap=None), camera=True)
    engine.observe(0, *STATES[initial[-1] if initial else "clear"])
    pending = {t: s for t, s in changes if 0 < t < duration}
    for t, state in pending.items():
        engine.observe(t, *STATES[state])
    engine.finish(duration)
    return {"focused_s": _seconds(summarize(duration, engine.intervals).focused),
            "intervals": [[_seconds(iv.start), _seconds(iv.end)] for iv in engine.intervals]}


def main() -> int:
    try:
        result = replay(json.loads(sys.stdin.read(), parse_float=Decimal))
    except (ValueError, TypeError, ArithmeticError) as error:
        print(json.dumps({"error": str(error)}))
        return 2
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
