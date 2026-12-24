"""Cost outside inference. Offscreen painting, real timers, database and behavioral logic."""

import argparse
import random
import time
from common import TMP, bench, memory, np, report
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from focustracker.behavior import Baseline, BehaviorAnalyzer, FaceReading, Tuning
from focustracker.cues import Detection, Interpreter
from focustracker.model import US, Interval, Session
from focustracker.ui import theme
from focustracker.ui.window import FocusApp
from focustracker.ui.demo import SimulatedWorker, FACE
from focustracker import clock, vision
from tests.synthetic import speech
from worker import loop, Source


def behavior():
    out = {}
    for name in ("off", "posture", "quiet", "second", "moving", "moving_second"):
        a = BehaviorAnalyzer(
            Tuning(
                posture=name != "off",
                speech=name not in ("off", "posture"),
                second_screen="second" in name,
            ),
            Baseline(0, 0),
        )
        a.second = (0, 35)
        data = [FaceReading(0, 16, **m) for m in speech(random.Random(56), 30, 12, False)]
        if "moving" not in name:
            data = [FaceReading(0, 35, gap=0.01)]
        hz = 12 if "moving" in name else 3
        out[name] = bench(lambda j: a.update(j * US // hz, data[j % len(data)]), 5000)
    return out


def pace(seconds, f):
    pulses = []

    def record():
        pulses.append(time.monotonic())

    f.pulse.timeout.connect(record)
    start = time.monotonic()
    cpu = time.process_time()
    loop(seconds)
    used = time.process_time() - cpu
    wall = time.monotonic() - start
    f.pulse.timeout.disconnect(record)
    return dict(
        cpu_pct_core=100 * used / wall,
        wall_s=wall,
        pulses=len(pulses),
        mean_timer_ms=float(np.mean(np.diff(pulses))) * 1000 if len(pulses) > 1 else None,
    )


def backlog(app):
    frame = np.random.default_rng(7).integers(0, 255, (720, 1280, 3), np.uint8)
    src = Source([frame], 30)

    class Stub:
        def detect(self, _):
            return Detection()

        def close(self):
            pass

    w = vision.CameraWorker(Interpreter(), 3, lambda: src, Stub)
    w.want_preview = True
    sizes, lags = [], []
    w.preview.connect(lambda im: sizes.append(im.sizeInBytes()), Qt.ConnectionType.QueuedConnection)
    w.observed.connect(
        lambda t, *args: lags.append((clock.now() - t) / US), Qt.ConnectionType.QueuedConnection
    )
    w.start()
    time.sleep(2)
    w.request_stop()
    w.wait()
    app.processEvents()
    return dict(
        queued=len(sizes),
        payload_MiB=sum(sizes) / 2**20,
        oldest_s=max(lags),
        observations=len(lags),
    )


def main(seconds):
    app = QApplication([])
    app.setStyle("Fusion")
    theme.apply(app, False)
    f = FocusApp(TMP, make_worker=SimulatedWorker)
    f.main.show()
    app.processEvents()
    out = dict(behavior=behavior(), timers={}, costs={})
    timers, costs = out["timers"], out["costs"]
    timers["idle"] = pace(seconds, f)
    f.begin("study", 0, "manual")
    app.processEvents()
    timers["manual"] = pace(seconds, f)
    f.pulse.setInterval(1000)
    timers["manual_1hz"] = pace(seconds, f)
    f.pulse.stop()
    f.finish()
    f.show_start()
    f.begin("camera", 0, "camera")
    f.setup.power.click()
    f.link.worker.timer.stop()
    app.processEvents()
    image = QImage(640, 360, QImage.Format.Format_BGR888)
    image.fill(Qt.GlobalColor.darkGray)

    def preview(j):
        f.setup.preview.show_image(image)
        app.processEvents()

    costs["preview_ui"] = bench(preview, 200)
    f.setup.go.click()
    app.processEvents()
    out["hidden_preview_bytes"] = (
        f.setup.preview.image.sizeInBytes() if f.setup.preview.image else 0
    )
    d = Detection([FACE], reading=FaceReading(0, 0, gap=0.01), ms={"face": 6, "objects": 27})
    i = f.link.interpreter
    i.behavior.baseline = Baseline(0, 0)
    i.behave(clock.now(), d)
    f.diagnostics.show()
    app.processEvents()

    def diag(j):
        d.reading = FaceReading(j % 20, j % 10, gap=0.01)
        f.diagnostics.show_sample(clock.now(), True, False, d, f.live)
        app.processEvents()

    costs["diagnostics_ui"] = bench(diag, 200)
    f.diagnostics.hide()
    f.live._base -= 43200 * US
    for count in (0, 144, 720):
        ivs = [
            Interval(
                j * 30 * US,
                (j * 30 + 12) * US,
                causes=["phone"],
                evidence=[[j * 30 * US, "phone"], [(j * 30 + 12) * US, "clear"]],
            )
            for j in range(count)
        ]
        f.live.engine.intervals = ivs
        costs["summary_" + str(count)] = bench(lambda _: f.live.summary(), 250)

        def refresh(j):
            f.live._base -= 250000
            f._refresh()
            app.processEvents()

        costs["render_" + str(count)] = bench(refresh, 300)
        sample = Session(goal="test", elapsed=43200 * US)
        costs["rewrite_" + str(count)] = bench(lambda _: f.store.save(sample, ivs), 30)

    def checkpoint(j):
        sample.elapsed += US
        f.store.save(sample)

    costs["checkpoint"] = bench(checkpoint, 100)
    f.shutdown()
    out["backlog"] = backlog(app)
    out["memory"] = memory()
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seconds", type=float, default=6)
    args = p.parse_args()
    report(main(args.seconds), **vars(args))
