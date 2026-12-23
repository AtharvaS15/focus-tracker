"""The real models and the real worker thread on still pictures. Never a webcam."""
import sys
import time

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QApplication

from focustracker import paths, vision
from focustracker.cues import Detection, Interpreter

FIXTURES = paths.ROOT / "tests" / "fixtures"
pytestmark = pytest.mark.skipif(not paths.OBJECT_MODEL.exists(), reason="run setup.sh first")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def picture(name):
    return cv2.imread(str(FIXTURES / name))


class FakeCapture:
    """Stands in for cv2.VideoCapture. Adds sensor noise so the stream is not frozen."""
    def __init__(self, frame, noise=True, opened=True, die_after=None):
        self.frame, self.noise, self.opened = frame, noise, opened
        self.die_at = time.monotonic() + die_after if die_after else None
        self.released = False
        self.rng = np.random.default_rng(0)

    def isOpened(self): return self.opened
    def grab(self):
        time.sleep(.01)
        return self.die_at is None or time.monotonic() < self.die_at
    def retrieve(self):
        n = self.rng.integers(0, 4, self.frame.shape, np.uint8) if self.noise else 0
        return True, cv2.add(self.frame, n) if self.noise else self.frame.copy()
    def release(self): self.released = True


def spin(until, timeout=8):
    end = time.monotonic() + timeout
    while not until() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(.005)
    return until()


def worker(cap, detector=vision.Detector):
    w = vision.CameraWorker(Interpreter(), 5, lambda: cap, detector)
    log = dict(obs=[], lost=[], failed=[], preview=[])
    q = Qt.ConnectionType.QueuedConnection
    w.observed.connect(lambda *a: log["obs"].append(a), q)
    w.lost.connect(log["lost"].append, q)
    w.failed.connect(log["failed"].append, q)
    w.preview.connect(log["preview"].append, q)
    return w, log


def test_webcam_is_locked_out_of_tests():
    with pytest.raises(vision.CameraError):
        vision.open_webcam(0)


def test_models_find_a_face_and_a_phone():
    vision.check_models()
    d = vision.Detector()
    face, phone = d.detect(picture("face.jpg")), d.detect(picture("phone.jpg"))
    blank = d.detect(np.full((480, 640, 3), 127, np.uint8))
    d.close()
    assert sys.modules.get("sounddevice") is None           # no microphone library is loaded
    assert len(face.faces) == 1 and not face.phones and face.persons
    assert phone.phones and max(c for _, c in phone.phones) > .45
    assert Interpreter().read(phone) == (False, True)       # a phone, seen from behind the person
    assert not blank.faces and not blank.phones


def test_worker_streams_timestamped_observations_and_releases(app):
    cap = FakeCapture(picture("face.jpg"))
    w, log = worker(cap)
    w.want_preview = True
    w.start()
    assert spin(lambda: len(log["obs"]) >= 6 and log["preview"])
    w.stop()
    assert cap.released and not w.isRunning() and not log["failed"]
    stamps = [o[0] for o in log["obs"]]
    assert all(b - a >= 190_000 for a, b in zip(stamps, stamps[1:]))
    assert all(o[1] and not o[2] for o in log["obs"])


class Quick:
    def detect(self, _): return Detection()
    def close(self): pass


@pytest.mark.parametrize("cap,words", [
    (dict(frame=np.zeros((480, 640, 3), np.uint8), noise=False), "blank"),
    (dict(frame="face.jpg", noise=False), "frozen"),
    (dict(frame="face.jpg", die_after=.3), "stopped sending"),
    (dict(frame="face.jpg", opened=False), "could not be opened"),
])
def test_bad_streams_are_lost_signal_not_absence(app, cap, words, monkeypatch):
    monkeypatch.setattr(vision.CameraWorker, "STALL_S", .5)
    if isinstance(cap["frame"], str):
        cap = {**cap, "frame": picture(cap["frame"])}
    cap = FakeCapture(**cap)
    w, log = worker(cap, Quick)
    w.start()
    assert spin(lambda: log["lost"])
    w.stop()
    assert words in log["lost"][0] and cap.released
    assert len(log["obs"]) <= 3


def test_detector_failure_is_reported_never_faked(app, monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "OBJECT_MODEL", tmp_path / "gone.tflite")
    cap = FakeCapture(picture("face.jpg"))
    w, log = worker(cap)
    w.start()
    assert spin(lambda: log["failed"])
    w.stop()
    assert "missing" in log["failed"][0] and not log["obs"]

    class Broken(Quick):
        def detect(self, _): raise RuntimeError("boom")
    w, log = worker(cap, Broken)
    w.start()
    assert spin(lambda: log["failed"])
    w.stop()
    assert "boom" in log["failed"][0] and cap.released


# ---- head angles, mouth and selective inference ----

@pytest.fixture(scope="module")
def poses():
    from tests.render_poses import PoseRenderer
    d = vision.Detector()
    yield d, PoseRenderer(d)
    d.close()


def look(poses, **pose):
    detector, renderer = poses
    frame = renderer.draw(**pose)
    for _ in range(3):
        found = detector.detect(frame, objects=False)
    return found


def test_real_model_measures_tilt_and_turn_with_the_right_sign(poses):
    zero = look(poses).reading
    for down in (15, 30):
        r = look(poses, down=down).reading
        assert abs(r.pitch - zero.pitch - down) < 9 and abs(r.yaw - zero.yaw) < 8
    assert look(poses, down=-15).reading.pitch < zero.pitch - 6
    assert look(poses, yaw=30).reading.yaw > zero.yaw + 14
    assert look(poses, yaw=-30).reading.yaw < zero.yaw - 14


def test_real_model_sees_the_jaw_open(poses):
    gaps = [look(poses, jaw=j).reading for j in (0, .2, .5)]
    assert gaps[0].gap < gaps[1].gap < gaps[2].gap and gaps[2].jaw > gaps[0].jaw + .1


def test_an_extreme_bow_is_still_a_face_and_still_down(poses):
    from focustracker.behavior import Baseline, BehaviorAnalyzer
    detector, _ = poses
    detector.want_confidence = True
    base = Baseline.learn([look(poses).reading] * 6)
    detector.want_confidence = False
    for down in (40, 60):
        detector.detect(np.full((720, 1280, 3), 127, np.uint8), objects=False)     # lose the track
        found = look(poses, down=down)
        assert found.faces
        a = BehaviorAnalyzer(baseline=base)
        for i in range(6):
            b = a.update(i * 300_000, found.reading)
        assert b.down > 18 and "down" in b.since


class Counting(Quick):
    """Records which frames asked for the object model."""
    phones = []

    def __init__(self):
        self.want_confidence, self.calls = False, []
        Counting.last = self

    def detect(self, _, objects=True):
        from focustracker.behavior import FaceReading
        self.calls.append(objects)
        n = len(self.calls)
        lips = FaceReading(8, 0, gap=.01 + .04 * (n % 2) if self.talking else .01)
        return Detection([((.4, .2, .2, .3), None)], list(self.phones) if objects else [], reading=lips)


@pytest.mark.parametrize("talking,phones,resting", [(False, [], False), (False, [((0, 0, .1, .1), .8)], False),
                                                    (False, [((0, 0, .1, .1), .8)], True), (True, [], False)])
def test_worker_spends_inference_only_where_needed(app, talking, phones, resting):
    kind = type("K", (Counting,), dict(talking=talking, phones=phones))
    w, log = worker(FakeCapture(picture("face.jpg")), kind)
    if resting:
        w.interpreter.resting = [phones[0][0]]
    w.start()
    assert spin(lambda: len(log["obs"]) >= 10)
    w.stop()
    calls, seen = Counting.last.calls, len(log["obs"])
    if talking:
        assert len(calls) > 1.7 * seen                    # extra face samples, no extra object runs
        assert sum(calls) <= seen / 2 + 2
    else:
        assert len(calls) <= seen + 1
        assert sum(calls) >= seen - 1 if phones and not resting else sum(calls) <= seen / 2 + 1
    if phones and not resting:
        assert all(o[2] for o in log["obs"])


@pytest.mark.parametrize("pose", [dict(yaw=35), dict(yaw=-60), dict(down=-20), dict(down=-12, yaw=30)])
def test_real_model_accepts_a_calibrated_second_screen_but_not_the_lap(poses, pose):
    from focustracker.behavior import Baseline, BehaviorAnalyzer, Tuning
    detector, _ = poses
    detector.want_confidence = True                       # as in camera setup
    base = Baseline.learn([look(poses).reading] * 6)
    a = BehaviorAnalyzer(Tuning(second_screen=True), base)
    a.second = a.locate([look(poses, **pose).reading] * 6)
    detector.want_confidence = False
    there, lap = look(poses, **pose), look(poses, down=35)
    assert a.second and there.faces
    for i in range(6):
        b = a.update(i * 300_000, there.reading)
    assert b.since == {} and b.side < 12 and b.at_second
    for i in range(6, 14):
        b = a.update(i * 300_000, lap.reading)
    assert "down" in b.since
