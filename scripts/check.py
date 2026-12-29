"""Verify the installation: versions, metrics endpoint marker in MediaPipe, models and labels."""
import sys
from importlib import metadata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import mmap

root = Path(metadata.distribution("mediapipe").locate_file("mediapipe"))
for lib in root.rglob("*.dylib"):
    with open(lib, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        if m.find(b"play.googleapis.com") >= 0:
            sys.exit(f"MediaPipe {metadata.version('mediapipe')} contains a known metrics endpoint. "
                     "Install the pinned version from requirements.txt.")
from focustracker.vision import Detector
Detector().close()
print(f"MediaPipe {metadata.version('mediapipe')}: metrics endpoint marker absent. Vision models loaded.")
