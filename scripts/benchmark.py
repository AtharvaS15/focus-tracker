"""Measure the camera worker on prepared pictures: scripts/benchmark.py [SECONDS]
Never opens a camera. CPU is this process's own time as a share of one core, less the
cost of the same loop with a detector that does nothing."""
import os
import resource
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ["FOCUS_TRACKER_NO_CAMERA"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
# FOCUS_CODE points at another copy of the app, to compare versions on the same pictures.
sys.path[:0] = [os.environ.get("FOCUS_CODE", str(ROOT)), str(ROOT)]
import cv2
import numpy as np
from PySide6.QtCore import QCoreApplication, Qt

from focustracker import vision
from focustracker.cues import Detection, Interpreter

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 8
app = QCoreApplication([])


class Pictures:
    """30 pictures a second; one per call in turn, with noise already added."""
    def __init__(self, frames, hold): self.frames, self.hold, self.n = frames, hold, 0
    def isOpened(self): return True
    def grab(self): time.sleep(1 / 30); self.n += 1; return True
    def retrieve(self): return True, self.frames[self.n // self.hold % len(self.frames)].copy()
    def release(self): pass


class Nothing:
    def detect(self, _): return Detection()
    def close(self): pass


times: dict[str, list[float]] = {}


class Timed(vision.Detector):
    def detect(self, *a, **k):
        t = time.perf_counter(); out = super().detect(*a, **k)
        kind = "objects + face" if k.get("objects", True) else "face only"
        times.setdefault(kind, []).append((time.perf_counter() - t) * 1000)
        return out


def run(frames, hold, detector):
    times.clear()
    w = vision.CameraWorker(Interpreter(), 3, lambda: Pictures(frames, hold), detector)
    seen = []
    w.observed.connect(lambda *a: seen.append(a), Qt.ConnectionType.QueuedConnection)
    w.start()
    warm = time.monotonic() + 2.5
    while time.monotonic() < warm: app.processEvents(); time.sleep(.02)
    times.clear(); seen.clear(); cpu, wall = time.process_time(), time.monotonic()
    while time.monotonic() - wall < SECONDS: app.processEvents(); time.sleep(.02)
    share = 100 * (time.process_time() - cpu) / (time.monotonic() - wall)
    n, copy = len(seen), {k: list(v) for k, v in times.items()}
    w.stop()
    return share, n / SECONDS, copy


def pictures(folder: Path) -> None:
    """A still face, a moving jaw, and a face with a phone, from the test portrait."""
    from tests.render_poses import PoseRenderer
    detector, noise = vision.Detector(), np.random.default_rng(0)
    draw = PoseRenderer(detector).draw
    still, phone = draw(), cv2.imread(str(ROOT / "tests/fixtures/phone.jpg"))
    phone = cv2.resize(phone, (560, 560 * phone.shape[0] // phone.shape[1]))[:720]
    held = still.copy()
    held[720 - len(phone):, :560] = phone
    for name, frames in (("still", [still] * 6), ("phone", [held] * 6),
                         ("talk", [draw(jaw=j) for j in (0, .25, .05, .4, .1, .3, 0, .45)])):
        for i, f in enumerate(frames):
            cv2.imwrite(str(folder / f"{name}-{i}.png"), cv2.add(f, noise.integers(0, 4, f.shape, np.uint8)))
    detector.close()


# BENCH_FRAMES keeps the pictures, so that an older version can be given the same ones.
folder = Path(os.environ.get("BENCH_FRAMES") or tempfile.mkdtemp())
if not list(folder.glob("still-*.png")):
    pictures(folder)
sets = {n: [cv2.imread(str(p)) for p in sorted(folder.glob(f"{n}-*.png"))] for n in ("still", "talk", "phone")}
if "BENCH_FRAMES" not in os.environ:
    shutil.rmtree(folder)
idle = run(sets["still"], 1, Nothing)[0]
print(f"loop without models: {idle:.1f}% of one core")
for name, hold in (("still", 1), ("talk", 3), ("phone", 1)):
    share, rate, spent = run(sets[name], hold, Timed)
    print(f"{name:6s} models {share - idle:5.1f}% of one core, {rate:.1f} observations/s; " + "; ".join(
        f"{k}: {len(v) / SECONDS:.1f}/s, median {np.median(v):.1f} ms, p95 {np.percentile(v, 95):.1f} ms" for k, v in sorted(spent.items())))
print(f"peak memory {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20:.0f} MB")
