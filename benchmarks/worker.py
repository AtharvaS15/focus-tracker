"""Paced QThread workload. No camera driver. CPU includes frame copies and Qt delivery."""

import argparse
import sys
import time
from collections import Counter, defaultdict
from common import ROOT, check_hashes, cv2, memory, np, pictures, report, stats
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer, Qt
from focustracker import clock, vision
from focustracker.behavior import Baseline, Tuning
from focustracker.cues import Interpreter, Detection

SCENES = [
    "control",
    "quiet",
    "no_behavior",
    "diagnostics",
    "preview",
    "phone",
    "weak_box",
    "mouth",
    "mouth_off",
    "empty",
    "quiet_2hz",
    "positive",
    "blaze_only",
    "mouth_diag",
    "mouth_single",
]


class Source:
    """Real-time latest-frame clock with dropped stale frames. No image I/O."""

    def __init__(self, frames, fps):
        self.frames, self.fps = frames, fps
        self.idx = 0
        self.released = False
        self.origin = None
        self.recording = False
        self.counts = Counter()
        self.ms = defaultdict(list)

    def isOpened(self):
        self.origin = time.monotonic()
        return True

    def grab(self):
        t = time.monotonic()
        due = self.origin + (self.idx + 1) / self.fps
        if due > t:
            time.sleep(due - t)
        idx = max(self.idx + 1, int((time.monotonic() - self.origin) * self.fps))
        if self.recording:
            self.counts["grab"] += 1
            self.counts["dropped"] += idx - self.idx - 1
        self.idx = idx
        return True

    def retrieve(self):
        t = time.perf_counter()
        f = self.frames[(self.idx // 3) % len(self.frames)].copy()
        f[0, 0, :2] = (self.idx % 256, self.idx // 256 % 256)
        if self.recording:
            self.counts["retrieve"] += 1
            self.ms["copy"].append(1000 * (time.perf_counter() - t))
        return True, f

    def release(self):
        self.released = True


def loop(seconds):
    q = QEventLoop()
    timer = QTimer()
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.setSingleShot(True)
    timer.timeout.connect(q.quit)
    timer.start(round(1000 * seconds))
    q.exec()


def run(name, frames, seconds, fps, warm):
    source = Source(frames, fps)
    counts, ms = source.counts, source.ms
    errors, stamps = [], []

    class TimedDetector:
        want_confidence = False

        def __init__(self):
            self.d = None if name == "control" else vision.Detector()

        def detect(self, frame, objects=True):
            t = time.perf_counter()
            if name == "blaze_only":
                # Benchmark-only alternative when posture, speech and diagnostics are all off.
                d = self.d
                h, width = frame.shape[:2]
                image = d._mp.Image(
                    image_format=d._mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                )
                start = time.perf_counter()
                out = Detection(
                    faces=[vision._boxed(v, width, h) for v in d._face.detect(image).detections]
                )
                out.ms["face"] = 1000 * (time.perf_counter() - start)
                if objects:
                    start = time.perf_counter()
                    for det in d._objects.detect(image).detections:
                        boxes = (
                            out.phones
                            if det.categories[0].category_name == vision.PHONE_LABEL
                            else out.persons
                        )
                        boxes.append(vision._boxed(det, width, h))
                    out.ms["objects"] = 1000 * (time.perf_counter() - start)
            elif self.d:
                self.d.want_confidence = self.want_confidence
                out = self.d.detect(frame, objects)
            else:
                out = Detection()
            if name == "weak_box" and objects:
                out.phones = [((0.1, 0.1, 0.1, 0.1), 0.26)]
            if source.recording:
                counts["inference_frames"] += int(self.d is not None)
                counts["objects"] += int("objects" in out.ms)
                good = bool(out.reading and out.reading.source == "mesh")
                counts["mesh_found"] += int(good)
                counts["standalone_blaze"] += int(
                    self.d is not None and (not good or self.want_confidence)
                )
                for k, v in out.ms.items():
                    ms[k].append(v)
                ms["detect"].append(1000 * (time.perf_counter() - t))
            return out

        def close(self):
            if self.d:
                self.d.close()

    class Worker(vision.CameraWorker):
        def msleep(self, delay):
            if source.recording:
                counts["sleep_" + str(delay) + "ms"] += 1
            super().msleep(delay)

        def _show(self, frame):
            t = time.perf_counter()
            super()._show(frame)
            if source.recording:
                ms["preview_resize_copy_emit"].append(1000 * (time.perf_counter() - t))

    i = Interpreter()
    i.behavior.baseline = Baseline(0, 0)
    off = name in ("no_behavior", "blaze_only")
    i.behavior.tuning = Tuning(posture=not off, speech=not off and name != "mouth_off")
    w = Worker(i, 2 if name == "quiet_2hz" else 3, lambda: source, TimedDetector)
    w.want_diagnostics = name in ("diagnostics", "mouth_diag")
    w.want_preview = name == "preview"

    def seen(stamp, face, phone, result):
        if source.recording:
            stamps.append(stamp)
            ms["delivery"].append((clock.now() - stamp) / 1000)
            counts["observations"] += 1
            counts["active_phone"] += int(phone)
            counts["face_present"] += int(face)
            counts["fast"] += int(result.behavior.fast)
            counts["speaking"] += int(result.behavior.speaking)

    def preview(im):
        if source.recording:
            counts["preview"] += 1

    for signal, fn in [
        (w.observed, seen),
        (w.preview, preview),
        (w.failed, errors.append),
        (w.lost, errors.append),
    ]:
        signal.connect(fn, Qt.ConnectionType.QueuedConnection)
    w.start()
    try:
        loop(warm)
        if source.origin is None or errors:
            raise RuntimeError(errors or "increase --warm")
        before = memory()
        start, cpu = time.monotonic(), time.process_time()
        source.recording = True
        loop(seconds)
        source.recording = False
        elapsed, used = time.monotonic() - start, time.process_time() - cpu
        after = memory()
    finally:
        w.request_stop()
        w.wait()
        QCoreApplication.processEvents()
    if errors or not stamps or not source.released:
        raise RuntimeError(errors or "no delivery or release")
    ms["observation_gap"] = list(np.diff(stamps) / 1000)
    return dict(
        elapsed=round(elapsed, 4),
        cpu_pct_core=round(100 * used / elapsed, 3),
        context_switches_per_s=round((after["switches"] - before["switches"]) / elapsed, 1),
        rates={k: round(v / elapsed, 3) for k, v in counts.items()},
        costs={k: stats(v) for k, v in ms.items()},
        memory=after,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seconds", type=float, default=9)
    p.add_argument("--warm", type=float, default=2.5)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--scenes", nargs="+", choices=SCENES, default=SCENES)
    a = p.parse_args()
    app = QCoreApplication([])
    check_hashes()
    d = vision.Detector()
    drawer, face, phone = pictures(d)
    moving = [drawer.draw(jaw=j) for j in (0, 0.25, 0.05, 0.4, 0.1, 0.3, 0, 0.45)]
    empty = np.random.default_rng(3).integers(40, 100, face.shape, np.uint8)
    d.close()
    positive = np.full(face.shape, 128, np.uint8)
    positive[36:684, 154:1126] = cv2.resize(
        cv2.imread(str(ROOT / "tests/fixtures/phone.jpg")), (972, 648), interpolation=cv2.INTER_AREA
    )
    results = {}
    original_threads = cv2.getNumThreads()
    for name in a.scenes:
        frames = (
            moving
            if name.startswith("mouth")
            else {"phone": [phone], "positive": [positive], "empty": [empty]}.get(name, [face])
        )
        if name == "mouth_single":
            cv2.setNumThreads(1)
        results[name] = run(name, frames, a.seconds, a.fps, a.warm)
        if name == "mouth_single":
            cv2.setNumThreads(original_threads)
        print(
            name, results[name]["cpu_pct_core"], results[name]["rates"], file=sys.stderr, flush=True
        )
    report(results, opencv_threads=original_threads, **vars(a))
