import os
import sys
from pathlib import Path

# Tests can never open a webcam or touch real history.
os.environ["FOCUS_TRACKER_NO_CAMERA"] = "1"
os.environ["QT_QPA_PLATFORM"] = os.environ.get("TEST_QPA", "offscreen")
os.environ["FOCUS_TRACKER_DATA"] = "/nonexistent-use-tmp_path"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from focustracker.model import US
from focustracker.store import Store


class FakeClock:
    """Seconds in, microseconds out. `sleep` advances time with the Mac asleep."""
    def __init__(self):
        self.t = 1_000 * US
        self.up = 500 * US
        self.wall_at_zero = 1_800_000_000 * US - self.t

    def now(self): return self.t
    def awake(self): return self.up
    def wall(self): return self.wall_at_zero + self.t
    def run(self, s): self.t += int(s * US); self.up += int(s * US)
    def sleep(self, s): self.t += int(s * US)


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.sqlite3")
    yield s
    s.close()
