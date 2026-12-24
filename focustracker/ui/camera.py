"""Owns the camera worker on the UI side: consent, permission, start and release."""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from .. import mac
from ..behavior import Baseline, second_from
from ..cues import Interpreter
from ..settings import Settings


def real_worker(interpreter: Interpreter, settings: Settings):
    from ..vision import CameraWorker, open_webcam
    found = mac.cameras()
    index = found[mac.default_camera(found, settings.camera_uid)].index if found else 0
    return CameraWorker(interpreter, settings.samples_per_s, lambda: open_webcam(index))


SAME_PLACE = 5.0                          # degrees; a larger change of posture means things moved
STUCK_S = 3.0                             # closing normally takes well under a second


class CameraLink(QObject):
    observed = Signal(object, bool, bool, object)
    preview = Signal(QImage)
    changed = Signal()                    # state or message changed
    trouble = Signal(str)                 # the signal is gone, for now or for good
    _permission = Signal(bool)

    def __init__(self, settings: Settings, make_worker=None):
        super().__init__()
        self.settings = settings
        self.simulated = make_worker is not None
        self._make_worker = make_worker or real_worker
        self.interpreter = Interpreter()
        self.worker = None
        self.state = "off"                # off | asking | starting | on | lost | closing | failed
        self.message = ""
        self.camera_id = ""               # which camera the posture baseline belongs to
        self._leaving: list = []          # stopped workers that still hold the camera
        self._closing_since = 0.0
        self._start_when_released = False
        self._want_preview = self._want_objects = False
        self._permission.connect(self._permission_answer)

    # Called only from a button the user pressed.
    def start(self, preview: bool) -> None:
        self.stop()
        self._want_preview = preview
        if self.releasing:                # never two workers on one camera
            self._start_when_released = True
            return self._set("closing", "Waiting for the camera to close before it starts again.")
        permission = "granted" if self.simulated else mac.camera_permission()
        if permission == "denied":
            return self._fail("macOS is blocking the camera for this app. Allow it in System Settings > "
                              "Privacy & Security > Camera, then reopen Focus Tracker.")
        if permission == "ask":
            self._set("asking", "Waiting for your answer to the macOS camera question.")
            try:
                mac.request_camera(self._permission.emit)
            except Exception as e:
                self._fail(f"macOS could not ask for camera permission: {e}")
            return
        self._launch()

    def _permission_answer(self, granted: bool) -> None:
        if self.state != "asking":
            return                        # the user moved on; do not start the camera late
        if granted:
            self._launch()
        else:
            self._fail("You declined camera access. Manual timing works without it.")

    def _launch(self) -> None:
        self.interpreter.phone_confidence = self.settings.phone_confidence
        self.interpreter.accept_person = self.settings.accept_person
        self.apply_settings()
        found = [] if self.simulated else mac.cameras()
        camera = found[mac.default_camera(found, self.settings.camera_uid)].uid if found else ""
        if camera != self.camera_id or self.interpreter.behavior.baseline is None:
            self.camera_id = camera
            saved = self.settings.posture
            known = Baseline.from_dict(saved) if saved.get("camera") == camera else None
            self.interpreter.behavior.set_screens(known, second_from(saved.get("second")) if known else None)
        self.interpreter.behavior.restart()
        try:
            self.worker = w = self._make_worker(self.interpreter, self.settings)
        except Exception as e:
            return self._fail(f"The camera component could not load: {e}")
        w.want_preview = self._want_preview
        w.want_diagnostics = self.settings.diagnostics
        w.want_objects = self._want_objects
        w.observed.connect(self._on_observed)
        w.preview.connect(self._on_preview)
        w.ready.connect(self._on_ready)
        w.lost.connect(self._on_lost)
        w.failed.connect(self._on_failed)
        self._set("starting", "Starting the camera.")
        w.start()

    def stop(self) -> None:
        """Returns at once. The state is "closing" until the camera is released."""
        self._start_when_released = False
        self._retire()
        if self.releasing:
            self._set("closing", self._closing_message())
        else:
            self._set("off", "")

    def _retire(self) -> None:
        w, self.worker = self.worker, None
        if w is None:
            return
        if not hasattr(w, "request_stop"):
            return w.stop()               # a simulated camera has nothing to wait for
        if not self.releasing:
            self._closing_since = time.monotonic()
        self._leaving.append(w)
        w.finished.connect(self._released)    # before asking, so the signal cannot be missed
        w.request_stop()
        QTimer.singleShot(int(STUCK_S * 1000) + 50, self, self._still_closing)

    @property
    def releasing(self) -> bool:
        self._leaving = [w for w in self._leaving if w.isRunning()]
        return bool(self._leaving)

    @property
    def stuck(self) -> bool:
        return self.releasing and time.monotonic() - self._closing_since >= STUCK_S

    def _closing_message(self) -> str:
        return ("The camera is not closing. If its light stays on, quit Focus Tracker to release it."
                if self.stuck else "The camera is closing.")

    def _released(self) -> None:
        if self.releasing:
            return
        if self._start_when_released:
            self._start_when_released = False
            self._set("off", "")
            self.start(self._want_preview)
        elif self.state == "closing":
            self._set("off", "")
        else:
            self.changed.emit()           # "failed" stays; the indicator still needs an update

    def _still_closing(self) -> None:
        if self.stuck:
            if self.state == "closing":
                self._set("closing", self._closing_message())
            else:
                self.changed.emit()

    def wait_released(self, seconds: float) -> bool:
        """For exit only: give stopped workers a bounded time to release the camera."""
        until = time.monotonic() + seconds
        for w in list(self._leaving):
            w.wait(max(0, int(1000 * (until - time.monotonic()))))
        return not self.releasing

    def apply_settings(self) -> None:
        self.interpreter.behavior.tuning = self.settings.tuning()
        if self.worker:
            self.worker.want_diagnostics = self.settings.diagnostics

    def set_posture(self, baseline: Baseline) -> None:
        """Remember a new screen-facing posture. Only these numbers are kept.

        The second screen is stored relative to it. After a small correction that is
        worked out again, as the screen itself did not move. After a larger one nobody
        knows what moved, so its position is dropped and turning is not reported until
        the user shows it again."""
        b = self.interpreter.behavior
        old, second = b.baseline, b.second
        if second:
            down, side = old.pitch - baseline.pitch, old.yaw - baseline.yaw
            second = ((round(second[0] + down, 1), round(second[1] + side, 1))
                      if max(abs(down), abs(side)) <= SAME_PLACE else None)
        b.set_screens(baseline, second)
        self._keep_posture()

    def set_second(self, place: tuple[float, float] | None) -> None:
        """Remember where the second screen is, as two angles from the main posture."""
        self.interpreter.behavior.second = place
        self._keep_posture()

    def _keep_posture(self) -> None:
        b = self.interpreter.behavior
        if b.baseline:
            self.settings.posture = {"camera": self.camera_id, **b.baseline.to_dict(),
                                     **({"second": list(b.second)} if b.second else {})}

    def set_idle(self, on: bool) -> None:
        """The user paused the session, or went on."""
        if self.worker and hasattr(self.worker, "set_idle"):
            self.worker.set_idle(on and not self.settings.diagnostics and not self._want_preview)

    def set_preview(self, on: bool) -> None:
        self._want_preview = on
        if self.worker:
            self.worker.want_preview = on

    def set_view(self, on: bool) -> None:
        """Somebody looks at the live view, or no longer does. Detection goes on either way."""
        self._want_objects = on and self.settings.annotations
        if self.worker:
            self.worker.want_objects = self._want_objects
        self.set_preview(on)

    def _set(self, state: str, message: str) -> None:
        if (state, message) != (self.state, self.message):
            self.state, self.message = state, message
            self.changed.emit()

    def _fail(self, message: str) -> None:
        self._set("failed", message)
        self.trouble.emit(message)

    # Queued signals from a worker that has been replaced are ignored.
    def _current(self) -> bool:
        return self.worker is not None and self.sender() is self.worker

    def _on_observed(self, stamp, face, phone, detection) -> None:
        if self._current():
            self._set("on", "")
            self.observed.emit(stamp, face, phone, detection)

    def _on_preview(self, image) -> None:
        if self._current() and self._want_preview:
            self.preview.emit(image)

    def _on_ready(self) -> None:
        if self._current():
            self._set("on", "")

    def _on_lost(self, message: str) -> None:
        if self._current():
            self._set("lost", message + " Trying again.")
            self.trouble.emit(message)

    def _on_failed(self, message: str) -> None:
        if self._current():
            self._retire()
            self._fail(message)
