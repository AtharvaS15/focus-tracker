"""User preferences in data/settings.json."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .engine import Thresholds
from .model import US

LIMITS = {"away_s": (1, 600), "phone_s": (1, 600), "clear_s": (1, 120),
          "samples_per_s": (1, 10), "phone_confidence": (0.2, 0.9)}


@dataclass
class Settings:
    away_s: float = 15
    phone_s: float = 10
    clear_s: float = 5
    samples_per_s: float = 3
    phone_confidence: float = 0.45
    accept_person: bool = False       # count an upper body as present when the face is hidden
    always_on_top: bool = True
    camera_uid: str = ""

    def thresholds(self) -> Thresholds:
        return Thresholds(int(self.away_s * US), int(self.phone_s * US), int(self.clear_s * US))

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
            if isinstance(default, (bool, str)):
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
