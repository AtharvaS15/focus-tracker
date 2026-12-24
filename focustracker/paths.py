"""Where things are. Run from the project folder, everything lives inside it. In the packaged
app the models are part of the bundle and personal data is in Application Support, so a
new version of the app never touches it. FOCUS_TRACKER_DATA redirects user data (tests and
the demo use disposable folders)."""
import os
import sys
from pathlib import Path

PACKAGED = bool(getattr(sys, "frozen", False))
ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
FACE_MODEL = MODELS / "blaze_face_short_range.tflite"
LANDMARK_MODEL = MODELS / "face_landmarker.task"
OBJECT_MODEL = MODELS / "efficientdet_lite0.tflite"
REPAIR = "Install Focus Tracker again." if PACKAGED else "Run bash setup.sh."


def default_data_dir() -> Path:
    if PACKAGED:
        return Path.home() / "Library" / "Application Support" / "Focus Tracker"
    return ROOT / "data"


def data_dir() -> Path:
    path = Path(os.environ.get("FOCUS_TRACKER_DATA") or default_data_dir())
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path
