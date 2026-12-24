"""User preferences in data/settings.json."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .behavior import Tuning
from .engine import Thresholds
from .model import US

LIMITS = {"away_s": (1, 600), "phone_s": (1, 600), "clear_s": (1, 120),
          "samples_per_s": (1, 10), "phone_confidence": (0.2, 0.9),
          "down_s": (3, 600), "side_s": (3, 600), "talk_s": (5, 600),
          "down_angle": (8, 45), "side_angle": (12, 60), "speech_sensitivity": (0.2, 0.8),
          "score_low": (1, 99), "score_high": (1, 100)}
FACING = 2.5                          # speech while facing the screen needs this much longer


@dataclass
class Settings:
    away_s: float = 15
    phone_s: float = 10
    clear_s: float = 5
    samples_per_s: float = 3
    phone_confidence: float = 0.45
    accept_person: bool = False       # "using paper": looking down is fine, a hidden face is present
    second_screen: bool = False       # another screen beside or above the one with the camera
    watch_posture: bool = True
    watch_side: bool = True
    watch_speech: bool = True         # experimental
    down_s: float = 12
    side_s: float = 20
    talk_s: float = 12
    down_angle: float = 18
    side_angle: float = 25
    speech_sensitivity: float = 0.5
    diagnostics: bool = False
    posture: dict = field(default_factory=dict)   # five baseline numbers, the camera's id, and
    # with a second screen its two angles from the baseline
    always_on_top: bool = True
    camera_uid: str = ""
    compact: bool = False             # the timer as a small floating window
    tenths: bool = True               # show tenths of a second
    annotations: bool = True          # draw what was recognised onto the live picture
    metric: str = "absolute"          # or "adjusted": which score the timer shows
    score_low: float = 50             # below this the score is red
    score_high: float = 75            # from here on it is green
    window_place: dict = field(default_factory=dict)      # x, y, w, h
    compact_place: dict = field(default_factory=dict)

    def thresholds(self) -> Thresholds:
        return Thresholds(int(self.away_s * US), int(self.phone_s * US), int(self.clear_s * US),
                          down=int(self.down_s * US), side=int(self.side_s * US),
                          talk=int(self.talk_s * US), speech=int(FACING * self.talk_s * US))

    def tuning(self) -> Tuning:
        return Tuning(self.watch_posture, self.watch_side, self.watch_speech, self.accept_person, self.second_screen,
                      self.down_angle, self.side_angle, self.speech_sensitivity)

    @classmethod
    def load(cls, path: Path) -> "Settings":
        self = cls()
        try:
            raw = json.loads(path.read_text())
        except (OSError, ValueError):
            return self
        for f in fields(cls):
            value = raw.get(f.name) if isinstance(raw, dict) else None
            default = getattr(self, f.name)
            if isinstance(default, (bool, str, dict)):
                if type(value) is type(default):
                    setattr(self, f.name, value)
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                lo, hi = LIMITS[f.name]
                setattr(self, f.name, min(hi, max(lo, value)))
        return self

    def save(self, path: Path) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2))
        os.replace(tmp, path)
