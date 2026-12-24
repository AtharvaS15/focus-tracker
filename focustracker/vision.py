"""Local face and phone detection. Frames live in memory for one loop iteration;
nothing here writes to disk or the network."""
from __future__ import annotations

import os
import sys
import threading
import time
import zipfile
from dataclasses import replace
import math
from math import atan2, degrees, hypot
from types import ModuleType

import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from . import clock, paths
from .behavior import FaceReading
from .cues import Detection, Interpreter

FACE_CONFIDENCE = 0.5
OTHERS_FLOOR = 0.4                    # objects that are only shown need to be fairly certain
OBJECT_FLOOR = 0.25                   # Interpreter applies the user's phone threshold
PHONE_LABEL, PERSON_LABEL = "cell phone", "person"


class CameraError(Exception):
    pass


def check_models() -> None:
    """Raise CameraError unless the models are present and know what a phone is."""
    for p in (paths.FACE_MODEL, paths.LANDMARK_MODEL, paths.OBJECT_MODEL):
        if not p.is_file():
            raise CameraError(f"The detection model {p.name} is missing. {paths.REPAIR}")
    try:
        with zipfile.ZipFile(paths.OBJECT_MODEL) as z:
            labels = z.read("labels.txt").decode().split("\n")
    except (OSError, KeyError, zipfile.BadZipFile) as e:
        raise CameraError(f"The object model has no readable label list. {paths.REPAIR}") from e
    if not {PHONE_LABEL, PERSON_LABEL} <= {x.strip() for x in labels}:
        raise CameraError(f"The object model cannot recognise phones. {paths.REPAIR}")


def _without_plotting() -> None:
    """MediaPipe also imports matplotlib, for charts this app never draws. That library is
    slow to load and writes a font cache into the home folder. An empty stand-in is enough
    for the import; anything that did try to draw would fail loudly."""
    if "matplotlib" not in sys.modules:
        whole, part = ModuleType("matplotlib"), ModuleType("matplotlib.pyplot")
        whole.pyplot = part
        sys.modules.update({"matplotlib": whole, "matplotlib.pyplot": part})


class Detector:
    """MediaPipe Tasks on the CPU. Face Landmarker contains the same BlazeFace model
    this app used by itself before, so it replaces it: one pass gives presence, head
    angles and mouth shape. BlazeFace runs separately only where the mesh fails, as
    its keypoints still work on a face that is turned or bowed too far.
    EfficientDet-Lite0 looks for phones and people."""

    def __init__(self):
        check_models()
        self.want_confidence = False      # diagnostics: also run BlazeFace for its score
        self._stamp = 0
        self._others = None
        try:
            # MediaPipe would also load a microphone library for its audio tasks, which
            # this app does not use. None makes that import fail, which MediaPipe allows.
            sys.modules.setdefault("sounddevice", None)
            _without_plotting()
            import mediapipe as mp
            from mediapipe.tasks.python import BaseOptions, vision
            self._mp = mp

            def base(path):
                return BaseOptions(model_asset_buffer=path.read_bytes(),
                                   delegate=BaseOptions.Delegate.CPU)
            self._mesh = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
                base_options=base(paths.LANDMARK_MODEL), running_mode=vision.RunningMode.VIDEO,
                num_faces=1, min_face_detection_confidence=FACE_CONFIDENCE,
                output_face_blendshapes=True, output_facial_transformation_matrixes=True))
            self._face = vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(
                base_options=base(paths.FACE_MODEL), min_detection_confidence=FACE_CONFIDENCE))
            self._objects = vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(
                base_options=base(paths.OBJECT_MODEL), score_threshold=OBJECT_FLOOR, max_results=10,
                category_allowlist=[PHONE_LABEL, PERSON_LABEL]))
        except CameraError:
            raise
        except Exception as e:
            raise CameraError(f"The detectors could not start: {e}") from e

    def detect(self, bgr: np.ndarray, objects: bool = True) -> Detection:
        """Analyse one frame. `objects=False` skips the costly phone and person model."""
        h, w = bgr.shape[:2]
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB,
                               data=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        out = Detection()
        began = time.perf_counter()
        # Tracking mode needs strictly increasing milliseconds.
        self._stamp = max(self._stamp + 1, time.monotonic_ns() // 1_000_000)
        mesh = self._mesh.detect_for_video(image, self._stamp)
        if mesh.face_landmarks:
            box, out.reading = read_mesh(mesh, w / h)
            out.faces = [(box, None)]
        if not out.faces or self.want_confidence:
            found = self._face.detect(image).detections
            if found:
                best = max(found, key=lambda d: d.bounding_box.width * d.bounding_box.height)
                out.face_confidence = best.categories[0].score
                points = read_keypoints(best.keypoints, w / h)
                if out.faces:             # calibration learns both scales side by side
                    out.reading = replace(out.reading, ear=points.ear, nose=points.nose)
                else:
                    out.faces = [_boxed(d, w, h) for d in found]
                    out.reading = points
        out.ms["face"] = (time.perf_counter() - began) * 1000
        if objects:
            began = time.perf_counter()
            for d in self._objects.detect(image).detections:
                (out.phones if d.categories[0].category_name == PHONE_LABEL else out.persons).append(_boxed(d, w, h))
            out.ms["objects"] = (time.perf_counter() - began) * 1000
        return out

    def others(self, bgr: np.ndarray) -> list:
        """Every other kind of object the model knows, as (name, box, score). For display
        only. This has to be a run of its own: overlapping boxes of different kinds
        suppress each other inside MediaPipe, so asking for all kinds at once changes
        which phones and people are found."""
        if self._others is None:
            from mediapipe.tasks.python import BaseOptions, vision
            self._others = vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(
                base_options=BaseOptions(model_asset_buffer=paths.OBJECT_MODEL.read_bytes(),
                                         delegate=BaseOptions.Delegate.CPU),
                score_threshold=OTHERS_FLOOR, max_results=8,
                category_denylist=[PHONE_LABEL, PERSON_LABEL]))
        h, w = bgr.shape[:2]
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB,
                               data=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        return [(d.categories[0].category_name, *_boxed(d, w, h)) for d in self._others.detect(image).detections
                if d.categories[0].category_name.strip("? ")]     # a few of its labels are blank

    def drop_others(self) -> None:
        """Nobody is looking any more; give the memory back."""
        if self._others is not None:
            self._others.close()
            self._others = None

    def close(self) -> None:
        self.drop_others()
        self._mesh.close()
        self._face.close()
        self._objects.close()


def _boxed(d, w: int, h: int):
    b = d.bounding_box
    return (b.origin_x / w, b.origin_y / h, b.width / w, b.height / h), d.categories[0].score


def read_mesh(result, aspect: float):
    """Box and FaceReading from one Face Landmarker result. The landmarks go no further."""
    points = result.face_landmarks[0]
    xs, ys = [p.x for p in points], [p.y for p in points]
    box = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def apart(a: int, b: int) -> float:
        return hypot((points[a].x - points[b].x) * aspect, points[a].y - points[b].y)
    # The matrix turns the model face, which looks along +z at the camera, with y up.
    x, y, z = result.facial_transformation_matrixes[0][:3, 2]
    shape = {c.category_name: c.score for c in result.face_blendshapes[0]}
    return box, FaceReading(
        pitch=degrees(atan2(-y, hypot(x, z))), yaw=degrees(atan2(x, z)),
        eyes=(shape["eyeLookDownLeft"] + shape["eyeLookDownRight"]) / 2,
        gap=apart(13, 14) / max(1e-6, apart(10, 152)),       # inner lips / forehead to chin
        jaw=shape["jawOpen"], pucker=shape["mouthPucker"])


def read_keypoints(points, aspect: float) -> FaceReading:
    """Coarse tilt and turn from BlazeFace's eyes, nose and ears."""
    right, left, nose, _mouth, right_ear, left_ear = [np.array([p.x * aspect, p.y]) for p in points]
    across = left - right
    eyes = float(np.linalg.norm(across)) or 1e-6
    along = across / eyes
    down = np.array([-along[1], along[0]])
    ears = (right_ear + left_ear) / 2
    width = float(np.linalg.norm(left_ear - right_ear)) or 1e-6
    return FaceReading(ear=float((ears - (right + left) / 2) @ down) / eyes,
                       nose=float((nose - ears) @ along) / width)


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


class PhoneAlert:
    """When to run the object model on every observation instead of every other one.

    A phone that counts keeps the full rate. A box too weak to count is worth a short
    closer look, which may confirm it, but not a permanent one: something that merely
    resembles a phone would otherwise double the cost of the whole session."""
    SURE_S, LOOK_S, REST_S = 5.0, 3.0, 15.0

    def __init__(self):
        self.until = self.next_look = 0.0

    def saw(self, now: float, active: bool, weak: bool) -> None:
        if active:
            self.until, self.next_look = now + self.SURE_S, now
        elif weak and now >= self.next_look:
            self.until = max(self.until, now + self.LOOK_S)
            self.next_look = now + self.LOOK_S + self.REST_S


class CameraWorker(QThread):
    """Reads frames continuously, keeps only the newest and analyses a few a second.
    Every observation carries the time its frame arrived, not a frame number.

    Three rates save work. Observations go out at the configured rate. The face is
    analysed faster only while the mouth moves, since telling speech from chewing needs
    about ten samples a second. The object model, by far the most expensive, runs on
    every other observation until a phone appears, other than one known to be resting
    on the desk; see PhoneAlert."""

    observed = Signal(object, bool, bool, object)   # clock microseconds, face, phone, Detection
    preview = Signal(QImage)
    ready = Signal()
    lost = Signal(str)                # temporary; the worker keeps trying
    failed = Signal(str)              # permanent; the worker stops

    RETRY_S = 3.0
    STALL_S = 3.0
    FAST_HZ = 12
    IDLE_S = 1.0
    OTHERS_S = 2.0                    # how often objects that do not count are looked up

    def __init__(self, interpreter: Interpreter, samples_per_s: float, open_capture,
                 detector_factory=Detector, parent=None):
        super().__init__(parent)
        self.interpreter = interpreter
        self.period = 1 / samples_per_s
        self.want_preview = False
        self.want_diagnostics = False
        self.want_objects = False         # other objects too, while somebody looks at the picture
        self._open_capture = open_capture
        self._detector_factory = detector_factory
        self._stop = False
        self._idle = False
        self._wake = threading.Event()        # ends a nap early
        self._preview_queued = False
        self.preview.connect(self._preview_taken)     # runs in the UI thread, after a picture arrived there

    def request_stop(self) -> None:
        """Ask the thread to release the camera and end. Returns at once: a native
        capture call cannot be interrupted, so `finished` tells when it is done."""
        self._stop = True
        self._wake.set()

    def set_idle(self, idle: bool) -> None:
        """While the user has paused, nothing seen can count. One picture a second then
        shows that the camera still works. Ending the pause takes effect at once."""
        if idle != self._idle:
            self._idle = idle
            self._wake.set()

    def msleep(self, ms: int) -> None:
        """Sleep, but wake up at once to stop or to end a pause."""
        if self._wake.wait(ms / 1000) and not self._stop:
            self._wake.clear()

    def _preview_taken(self, _image) -> None:
        self._preview_queued = False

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
            next_sample = next_preview = next_quick = 0.0
            adaptive = hasattr(detector, "want_confidence")
            others, next_others = [], 0.0
            objects_seen, alert, skipped, fast = None, PhoneAlert(), False, False
            fingerprint = None
            idle = False
            while not self._stop:
                grabbed = cap.grab()
                stamp, now = clock.now(), time.monotonic()
                if not grabbed:
                    if now - last_good > self.STALL_S:
                        return "The camera stopped sending pictures."
                    self.msleep(30)
                    continue
                if idle and not self._idle:
                    next_sample, skipped = now, True  # look at everything again, at once
                idle = self._idle
                sample = now >= next_sample
                show = self.want_preview and now >= next_preview
                quick = fast and not idle and now >= next_quick and not sample
                if not (sample or show or quick):
                    due = min([next_sample] + [next_preview] * self.want_preview + [next_quick] * (fast and not idle))
                    self.msleep(max(1, math.ceil(1000 * (due - now))))     # the newest picture is taken then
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
                if quick:
                    next_quick = now + 1 / self.FAST_HZ
                    detector.want_confidence = False      # nobody reads it on these frames
                    extra = detector.detect(frame, objects=False)
                    extra.persons = objects_seen.persons if objects_seen else []
                    fast = self.interpreter.behave(stamp, extra).fast
                if sample:
                    next_sample = now + (max(self.period, self.IDLE_S) if idle else self.period)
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
                    if adaptive:
                        detector.want_confidence = self.want_diagnostics or self.want_preview
                        look = objects_seen is None or skipped or now < alert.until
                        found = detector.detect(frame, objects=look)
                        skipped = not look
                        if look:
                            objects_seen = found
                        else:
                            found.phones, found.persons = objects_seen.phones, objects_seen.persons
                    else:
                        found = detector.detect(frame)
                    if self.want_objects and hasattr(detector, "others"):
                        # Preferably not together with the other look, to spread the load.
                        if now >= next_others + (1 if adaptive and look else 0):
                            next_others = now + self.OTHERS_S
                            try:
                                others = detector.others(frame)
                            except Exception:     # only for display, so timing must not suffer
                                others, self.want_objects = [], False
                        found.others = others
                    elif next_others:
                        others, next_others = [], 0.0
                        detector.drop_others()
                    fast = self.interpreter.behave(stamp, found).fast and adaptive
                    next_quick = now + 1 / self.FAST_HZ
                    face, phone = self.interpreter.read(found)
                    if objects_seen is found:         # a reused result is no fresh evidence
                        alert.saw(now, phone, any(self.interpreter.is_active(box) for box, _ in found.phones))
                    if not announced:
                        announced = True
                        self.ready.emit()
                    if not self._stop:
                        self.observed.emit(stamp, face, phone, found)
            return "stopped"
        finally:
            cap.release()

    def _show(self, frame: np.ndarray) -> None:
        if self._preview_queued:
            return                            # the window is busy; do not pile up pictures
        self._preview_queued = True
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (640, max(1, round(640 * h / w))), interpolation=cv2.INTER_AREA)
        h, w = small.shape[:2]
        self.preview.emit(QImage(small.data, w, h, 3 * w, QImage.Format.Format_BGR888).copy())
