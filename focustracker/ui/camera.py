"""Owns the camera worker on the UI side: consent, permission, start and release."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from .. import mac
from ..cues import Interpreter
from ..settings import Settings


def real_worker(interpreter: Interpreter, settings: Settings):
    from ..vision import CameraWorker, open_webcam
    found = mac.cameras()
    index = found[mac.default_camera(found, settings.camera_uid)].index if found else 0
    return CameraWorker(interpreter, settings.samples_per_s, lambda: open_webcam(index))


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
        self.state = "off"                # off | asking | starting | on | lost | failed
        self.message = ""
        self._leaving: list = []          # workers that did not stop in time
        self._want_preview = False
        self._permission.connect(self._permission_answer)

    # Called only from a button the user pressed.
    def start(self, preview: bool) -> None:
        self.stop()
        self._want_preview = preview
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
        try:
            self.worker = w = self._make_worker(self.interpreter, self.settings)
        except Exception as e:
            return self._fail(f"The camera component could not load: {e}")
        w.want_preview = self._want_preview
        w.observed.connect(self._on_observed)
        w.preview.connect(self._on_preview)
        w.ready.connect(self._on_ready)
        w.lost.connect(self._on_lost)
        w.failed.connect(self._on_failed)
        self._set("starting", "Starting the camera.")
        w.start()

    def stop(self) -> None:
        w, self.worker = self.worker, None
        if w is not None:
            w.stop()
            if w.isRunning():
                self._leaving.append(w)
        self._set("off", "")

    @property
    def releasing(self) -> bool:
        self._leaving = [w for w in self._leaving if w.isRunning()]
        return bool(self._leaving)

    def set_preview(self, on: bool) -> None:
        self._want_preview = on
        if self.worker:
            self.worker.want_preview = on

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
            w, self.worker = self.worker, None
            w.stop()
            self._fail(message)
