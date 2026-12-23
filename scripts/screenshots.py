"""Render every screen with simulated data into a folder: scripts/screenshots.py OUT [dark]
Uses the offscreen platform and the demo source. It cannot open a camera."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["FOCUS_TRACKER_NO_CAMERA"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from PySide6.QtWidgets import QApplication

from conftest import FakeClock
from focustracker import live
from focustracker.cues import Detection
from focustracker.ui import theme, window
from focustracker.ui.demo import FACE, HELD, RESTING, SimulatedWorker, seed_history

out, dark = Path(sys.argv[1]), "dark" in sys.argv[2:]
out.mkdir(parents=True, exist_ok=True)
app = QApplication([])
app.setStyle("Fusion")
theme.apply(app, dark)
clock = FakeClock()
clock.wall_at_zero = window.clock.wall() - clock.t
live.LiveSession.begin.__func__.__defaults__ = (clock,)
folder = tempfile.TemporaryDirectory()
f = window.FocusApp(Path(folder.name), make_worker=SimulatedWorker, seed=seed_history)
f.pulse.stop()


def shot(w, name):
    for _ in range(5):
        app.processEvents()
    w.grab().save(str(out / f"{name}.png"))


def see(seconds, face=True, held=False):
    for _ in range(int(seconds * 3)):
        clock.run(1 / 3)
        d = Detection([FACE] if face else [], [RESTING] + ([HELD] if held else []))
        f.link.observed.emit(clock.now(), *f.link.interpreter.read(d), d)
        f._tick()


f.main.show()
shot(f.main, "1-start")
f.start.goal.setText("Thermodynamics, chapter 4 problems")
f.start.target.setValue(90)
f.start.camera.click()
f.start.go.click()
shot(f.main, "2-setup-off")
f.setup.power.click()
w = f.link.worker
w.timer.stop()
d = Detection([FACE], [RESTING, HELD])
f.link.interpreter.resting = [RESTING[0]]
w.preview.emit(w._picture(True, True))
w.observed.emit(0, *f.link.interpreter.read(d), d)
shot(f.main, "3-setup-on")
f.setup.go.click()
see(1500)
shot(f.timer, "4-timer-running")
see(14, held=True)
shot(f.timer, "5-timer-phone")
see(200)
f.timer.chips["phone"].click()
see(40, face=False)
see(100)
f.live.signal_lost()
f.link._set("lost", "The camera picture is blank. Is the lens covered? Trying again.")
clock.run(30); f._tick()
shot(f.timer, "6-timer-camera-lost")
see(600)
f.toggle(); clock.run(300); f._tick()
shot(f.timer, "7-timer-paused")
f.toggle(); see(900)
f.finish()
f.review.show(); f.main.resize(780, 1180)
shot(f.main, "8-review")
f.main.resize(780, 700)
f.show_history()
shot(f.main, "9-history")
f.stack.setCurrentWidget(f.preferences)
shot(f.main, "10-preferences")
f.shutdown()
