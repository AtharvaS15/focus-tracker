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
