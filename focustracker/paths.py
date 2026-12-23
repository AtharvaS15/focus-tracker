"""Every path lives inside this project folder. FOCUS_TRACKER_DATA redirects user
data (tests and the demo use disposable folders)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
FACE_MODEL = MODELS / "blaze_face_short_range.tflite"
LANDMARK_MODEL = MODELS / "face_landmarker.task"
OBJECT_MODEL = MODELS / "efficientdet_lite0.tflite"


def data_dir() -> Path:
    path = Path(os.environ.get("FOCUS_TRACKER_DATA") or ROOT / "data")
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path
