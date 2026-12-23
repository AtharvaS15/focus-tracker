"""Local face and phone detection. Frames live in memory for one loop iteration;
nothing here writes to disk or the network."""
from __future__ import annotations

import os
import sys
import time
import zipfile

import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from . import clock, paths
from .cues import Detection, Interpreter

FACE_CONFIDENCE = 0.5
OBJECT_FLOOR = 0.25                   # Interpreter applies the user's phone threshold
PHONE_LABEL, PERSON_LABEL = "cell phone", "person"


class CameraError(Exception):
    pass


def check_models() -> None:
    """Raise CameraError unless both models are present and know what a phone is."""
    for p in (paths.FACE_MODEL, paths.OBJECT_MODEL):
        if not p.is_file():
            raise CameraError(f"The detection model {p.name} is missing. Run bash setup.sh.")
    try:
        with zipfile.ZipFile(paths.OBJECT_MODEL) as z:
            labels = z.read("labels.txt").decode().split("\n")
    except (OSError, KeyError, zipfile.BadZipFile) as e:
        raise CameraError("The object model has no readable label list. Run bash setup.sh.") from e
    if not {PHONE_LABEL, PERSON_LABEL} <= {x.strip() for x in labels}:
        raise CameraError("The object model cannot recognise phones. Run bash setup.sh.")


class Detector:
    """MediaPipe Tasks: BlazeFace (short range) and EfficientDet-Lite0, on the CPU."""

    def __init__(self):
        check_models()
        try:
            # MediaPipe would also load a microphone library for its audio tasks, which
            # this app does not use. None makes that import fail, which MediaPipe allows.
            sys.modules.setdefault("sounddevice", None)
            import mediapipe as mp
            from mediapipe.tasks.python import BaseOptions, vision
            self._mp = mp

            def base(path):
                return BaseOptions(model_asset_buffer=path.read_bytes(),
                                   delegate=BaseOptions.Delegate.CPU)
            self._face = vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(
                base_options=base(paths.FACE_MODEL), min_detection_confidence=FACE_CONFIDENCE))
            self._objects = vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(
                base_options=base(paths.OBJECT_MODEL), score_threshold=OBJECT_FLOOR, max_results=10,
                category_allowlist=[PHONE_LABEL, PERSON_LABEL]))
        except CameraError:
            raise
        except Exception as e:
            raise CameraError(f"The detectors could not start: {e}") from e

    def detect(self, bgr: np.ndarray) -> Detection:
        h, w = bgr.shape[:2]
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB,
                               data=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))

        def item(d):
            b = d.bounding_box
            return ((b.origin_x / w, b.origin_y / h, b.width / w, b.height / h),
                    d.categories[0].score)
        out = Detection(faces=[item(d) for d in self._face.detect(image).detections])
        for d in self._objects.detect(image).detections:
            (out.phones if d.categories[0].category_name == PHONE_LABEL else out.persons).append(item(d))
        return out

    def close(self) -> None:
        self._face.close()
        self._objects.close()


def open_webcam(index: int):
    """The only place in the project that opens a camera."""
    if os.environ.get("FOCUS_TRACKER_NO_CAMERA"):
        raise CameraError("Camera access is disabled in this environment.")
    os.environ["OPENCV_AVFOUNDATION_SKIP_AUTH"] = "1"   # permission was requested on the UI thread
    cap = cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)
    if cap.isOpened():
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    return cap


class CameraWorker(QThread):
    """Reads frames continuously, keeps only the newest and analyses a few a second.
    Every observation carries the time its frame arrived, not a frame number."""

    observed = Signal(object, bool, bool, object)   # clock microseconds, face, phone, Detection
    preview = Signal(QImage)
    ready = Signal()
    lost = Signal(str)                # temporary; the worker keeps trying
    failed = Signal(str)              # permanent; the worker stops

    RETRY_S = 3.0
    STALL_S = 3.0

    def __init__(self, interpreter: Interpreter, samples_per_s: float, open_capture,
                 detector_factory=Detector, parent=None):
        super().__init__(parent)
        self.interpreter = interpreter
        self.period = 1 / samples_per_s
        self.want_preview = False
        self._open_capture = open_capture
        self._detector_factory = detector_factory
        self._stop = False

    def request_stop(self) -> None:
        """Ask the thread to release the camera and end. Returns at once: a native
        capture call cannot be interrupted, so `finished` tells when it is done."""
        self._stop = True

    def stop(self) -> None:
        """As request_stop, but wait. Not for the UI thread."""
        self.request_stop()
        self.wait(8000)

    def run(self) -> None:
        detector = None
        try:
            detector = self._detector_factory()
            while not self._stop:
                try:
                    reason = self._capture(detector)
                except CameraError as e:
                    self.failed.emit(str(e))
                    return
                if self._stop:
                    return
                self.lost.emit(reason)
                until = time.monotonic() + self.RETRY_S
                while time.monotonic() < until and not self._stop:
                    self.msleep(50)
        except Exception as e:            # never let a detector bug look like a healthy camera
            self.failed.emit(f"Detection stopped: {e}")
        finally:
            if detector is not None:
                detector.close()

    def _capture(self, detector) -> str:
        """Run until stopped or until the camera stops delivering; return why."""
        cap = self._open_capture()
        try:
            if not cap.isOpened():
                return "The camera could not be opened."
            announced = False
            last_good = time.monotonic()
            next_sample = next_preview = 0.0
            fingerprint = None
            while not self._stop:
                grabbed = cap.grab()
                stamp, now = clock.now(), time.monotonic()
                if not grabbed:
                    if now - last_good > self.STALL_S:
                        return "The camera stopped sending pictures."
                    self.msleep(30)
                    continue
                sample = now >= next_sample
                show = self.want_preview and now >= next_preview
                if not (sample or show):
                    self.msleep(2)
                    continue
                ok, frame = cap.retrieve()
                if not ok or frame is None or not frame.size:
                    if now - last_good > self.STALL_S:
                        return "The camera stopped sending pictures."
                    self.msleep(30)
                    continue
                if show:
                    next_preview = now + 0.08
                    self._show(frame)
                if sample:
                    next_sample = now + self.period
                    tiny = frame[::16, ::16].copy()
                    frozen = fingerprint is not None and np.array_equal(tiny, fingerprint)
                    fingerprint = tiny
                    blank = tiny.std() < 3            # closed shutter or covered lens
                    if frozen or blank:
                        if now - last_good > self.STALL_S:
                            return ("The camera picture is blank. Is the lens covered?" if blank else
                                    "The camera picture is frozen.")
                        continue
                    last_good = now
                    found = detector.detect(frame)
                    face, phone = self.interpreter.read(found)
                    if not announced:
                        announced = True
                        self.ready.emit()
                    if not self._stop:
                        self.observed.emit(stamp, face, phone, found)
            return "stopped"
        finally:
            cap.release()

    def _show(self, frame: np.ndarray) -> None:
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (640, max(1, round(640 * h / w))), interpolation=cv2.INTER_AREA)
        h, w = small.shape[:2]
        self.preview.emit(QImage(small.data, w, h, 3 * w, QImage.Format.Format_BGR888).copy())
