"""Focus Tracker --self-test [PICTURES [SHOTS]]: does this copy of the app work by itself?

Runs the real window, models, camera thread and database on made-up or given pictures
(face.jpg, phone.jpg) and a throwaway folder. It never opens a camera and never touches
personal data. Pictures of its own window go to SHOTS. Prints one JSON object; the exit status is 0 if everything passed."""
from __future__ import annotations

import ctypes
import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

SYSTEM = ("/usr/lib/", "/System/")


def foreign_code(bundle: Path) -> list[str]:
    """Every file loaded into this process that is neither in the bundle nor in macOS.
    (Names without a full path are modules inside the app's own archive.)"""
    libc = ctypes.CDLL(None)
    libc._dyld_get_image_name.restype = ctypes.c_char_p
    files = [libc._dyld_get_image_name(i).decode() for i in range(libc._dyld_image_count())]
    files += [f for m in list(sys.modules.values()) if (f := getattr(m, "__file__", None))]
    files += [p for p in sys.path if p]
    inside = str(bundle.resolve())
    return sorted({f for f in files if os.path.isabs(f) and not os.path.realpath(f).startswith((inside, *SYSTEM)) and not f.startswith(SYSTEM)})


class Pictures:
    """Stands where OpenCV's camera would be."""
    now, count = None, 0

    def isOpened(self): return True
    def grab(self): time.sleep(1 / 30); return True
    def retrieve(self):
        picture = Pictures.now.copy()         # never twice the same: that would be a frozen camera
        Pictures.count += 1
        picture[:8, :8] = Pictures.count % 200
        return True, picture
    def release(self): Pictures.released = True


def main(args: list[str]) -> int:
    results, details = {}, {}

    def check(name: str, ok, detail=None) -> None:
        results[name] = bool(ok)
        if detail is not None:
            details[name] = detail

    with tempfile.TemporaryDirectory(prefix="focus-tracker-check-") as scratch:
        try:
            _run(Path(scratch), Path(args[0]) if args else None, Path(args[1]) if len(args) > 1 else None, check)
        except Exception as e:
            import traceback
            check("finished without an error", False, f"{e!r}\n{traceback.format_exc()}")
    ok = bool(results) and all(results.values())
    print(json.dumps({"ok": ok, "results": results, "details": details}, indent=1, default=str), flush=True)
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def _run(scratch: Path, pictures: Path | None, shots: Path | None, check) -> None:
    began = time.perf_counter()
    import cv2
    import numpy as np
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from . import paths, records
    from .store import Store
    from .ui import theme
    from .ui.window import FocusApp
    from .vision import CameraWorker, Detector
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    theme.apply(app)

    def spin(seconds: float, until=lambda: False) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end and not until():
            loop = QEventLoop(); QTimer.singleShot(20, loop.quit); loop.exec()
        return bool(until())

    bundle = Path(sys.executable).resolve().parents[2] if paths.PACKAGED else paths.ROOT
    check("packaged", paths.PACKAGED, {"program": sys.executable, "python": sys.version.split()[0],
                                       "platform": app.platformName()})
    check("personal data would be in Application Support",
          paths.default_data_dir() == Path.home() / "Library/Application Support/Focus Tracker", paths.default_data_dir())
    check("symbols load", all(not QIcon(f"{theme.ASSETS}/{n}.svg").pixmap(16, 16).toImage().isNull() and
                              QIcon(f"{theme.ASSETS}/{n}.svg").pixmap(16, 16).toImage().pixelColor(8, 8) is not None
                              for n in ("check", "up", "down")) and b"svg" in _formats())

    # What the real camera needs, without opening one or asking for permission.
    import AVFoundation as av

    from . import mac
    status = av.AVCaptureDevice.authorizationStatusForMediaType_(av.AVMediaTypeVideo)
    check("macOS camera permission can be read and asked for", int(status) in (0, 1, 2, 3) and
          mac.camera_permission() in ("ask", "granted", "denied") and
          hasattr(av.AVCaptureDevice, "requestAccessForMediaType_completionHandler_"), mac.camera_permission())
    backends = [cv2.videoio_registry.getBackendName(b) for b in cv2.videoio_registry.getCameraBackends()]
    check("OpenCV can use macOS cameras", "AVFOUNDATION" in backends, backends)
    if paths.PACKAGED:
        from Foundation import NSBundle
        about = NSBundle.mainBundle().infoDictionary()
        check("macOS knows why the camera is used", about.get("NSCameraUsageDescription"), about.get("CFBundleIdentifier"))

    # models
    t = time.perf_counter()
    detector = Detector()
    check("models start", True, f"{time.perf_counter() - t:.2f} s")
    blank = np.full((720, 1280, 3), 90, np.uint8)
    face = phone = blank
    if pictures:
        photo = cv2.imread(str(pictures / "face.jpg"))
        photo = cv2.resize(photo, (round(photo.shape[1] * 720 / photo.shape[0]), 720), interpolation=cv2.INTER_AREA)
        face = blank.copy()
        left = (1280 - photo.shape[1]) // 2
        face[:, left:left + photo.shape[1]] = photo
        phone = blank.copy()
        phone[36:684, 154:1126] = cv2.resize(cv2.imread(str(pictures / "phone.jpg")), (972, 648), interpolation=cv2.INTER_AREA)
        check("a face is found", detector.detect(face).faces)
        found = detector.detect(phone).phones
        check("a phone is found", found and max(s for _, s in found) >= .45, [round(s, 2) for _, s in found])
        check("other objects are named", isinstance(detector.others(phone), list), [o[0] for o in detector.others(phone)])
    else:
        check("an empty picture is empty", not detector.detect(blank).faces)
    times = []
    for i in range(30):
        t = time.perf_counter(); detector.detect(face, objects=bool(i % 2)); times.append(time.perf_counter() - t)
    check("analysis is fast enough", sorted(times)[15] < .1, f"{sorted(times)[15] * 1000:.0f} ms a picture")
    detector.close()

    # a manual session
    data = scratch / "data"; data.mkdir()
    made = []

    def worker(interpreter, settings):
        made.append(CameraWorker(interpreter, settings.samples_per_s, Pictures, Detector))
        return made[-1]

    f = FocusApp(data, make_worker=worker)
    f.main.show()
    check("window opens", spin(5, lambda: f.main.isVisible() and f.main.windowHandle().isExposed()),
          f"{time.perf_counter() - began:.2f} s after the start")
    f.start.goal.setText("Self-test, manual"); f.start.manual.click(); f.start.go.click()
    spin(2.2); f.toggle(); spin(1.2); f.toggle(); spin(.5)
    f.finish()
    manual = f.store.finished()[0]
    m = f.store.summary(manual)
    check("manual session is counted", 2 * 10**6 <= m.focused < manual.elapsed and m.planned >= 10**6 and m.adjusted > m.percent,
          {"elapsed_s": manual.elapsed / 1e6, "focused_s": m.focused / 1e6, "break_s": m.planned / 1e6})

    # a camera session on pictures, with the real thread and models
    f.settings.phone_s, f.settings.clear_s = 2, 1
    f.show_start(); f.start.camera.click(); f.start.go.click()
    Pictures.now, Pictures.released = face, False
    f.setup.power.click()
    check("simulated camera starts", spin(15, lambda: f.link.state == "on"), f.link.message)
    spin(2)
    f.setup.go.click(); f.pulse.start(200)
    t = f.timer
    spin(1)
    where = lambda w: w.mapTo(t, w.rect().center())
    shoot = lambda what: shots and t.grab().save(str(shots / f"packaged-{what}.png"))
    for compact in (False, True):
        t.set_shape(compact); spin(.5)
        name, before = "compact" if compact else "regular", t.geometry()
        check(f"camera arrow is beneath the controls ({name})", t.chevron.isVisible() and
              t.rect().contains(where(t.chevron)) and 0 < where(t.chevron).y() - where(t.controls).y() < 60)
        shoot(f"{name}-collapsed")
        t.chevron.click()
        seen = spin(6, lambda: t.view.isVisible() and t.view.preview.image is not None)
        check(f"camera view opens beneath it ({name})", seen and t.height() > before.height() + 150)
        spin(2.5); shoot(f"{name}-expanded")
        t.chevron.click(); spin(.3)
        check(f"and closes again ({name})", t.geometry() == before and not t.view.isVisible())
    if pictures:
        status = lambda: f.live.engine.status
        check("a face keeps the timer running", status() == "running", status())
        Pictures.now = phone
        check("a phone pauses it", spin(12, lambda: status() == "interrupted"))
        Pictures.now = face
        check("and it resumes by itself", spin(12, lambda: status() == "running"))
        check("the pause asks for a label", f.live.engine.intervals[-1].causes, f.live.engine.intervals[-1].causes)
        f.label_interval(f.live.engine.intervals[-1].id, "phone", None)
    check("one camera thread was used", len(made) == 1)
    f.link.stop()
    check("the camera is released", spin(8, lambda: not f.link.releasing) and Pictures.released and made[-1].isFinished())
    f.finish()
    n = len(f.store.finished())
    check("history opens", n == 2 and (f.show_history() or f.history.table.rowCount() == 2))
    f.store.export_csv(scratch / "export.csv", False)
    check("export works", len((scratch / "export.csv").read_text("utf-8-sig").splitlines()) >= 3)
    f.main.close(); f.shutdown(); f.shutdown()
    check("no leftovers after closing", not f.link.releasing and not list(data.glob("*-journal")) and not f.pulse.isActive())

    # records
    folder, count = records.backup(data, scratch)
    r = records.import_data(folder, scratch / "second")
    again = records.import_data(folder, scratch / "second")
    records.restore(folder, scratch / "second")
    store = Store(scratch / "second" / records.DATABASE)
    same = list(store.db.iterdump()) == list(sqlite3.connect(data / records.DATABASE).iterdump())
    store.close()
    check("backup, import and restore keep every record", count == 2 and r["sessions"] == 2 and again["sessions"] == 0 and same)

    import resource
    check("only its own code and macOS are loaded", not (foreign := foreign_code(bundle)), foreign)
    unwanted = [m for m in ("sounddevice", "requests", "urllib3", "PySide6.QtNetwork", "PIL") if sys.modules.get(m)]
    check("no microphone or network library is loaded", not unwanted, unwanted)
    check("done", True, {"seconds": round(time.perf_counter() - began, 1),
                         "peak_memory_MB": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20)})


def _formats() -> bytes:
    from PySide6.QtGui import QImageReader
    return b" ".join(bytes(x) for x in QImageReader.supportedImageFormats())
