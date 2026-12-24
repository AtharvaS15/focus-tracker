"""Render every screen with simulated data into a folder: scripts/screenshots.py OUT
Uses the offscreen platform and the demo source. It cannot open a camera."""
import json
import math
import os
import sys
import tempfile
from pathlib import Path

os.environ["FOCUS_TRACKER_NO_CAMERA"] = "1"
# The offscreen platform normally has one small screen. Pretend to have a MacBook's.
folder = tempfile.TemporaryDirectory()
screens = Path(folder.name) / "screens.json"
screens.write_text(json.dumps({"synchronousWindowSystemEvents": False, "windowFrameMargins": False, "screens": [dict(name="mac", x=0, y=0, width=1512, height=945, dpr=2,
                                                logicalDpi=72, logicalBaseDpi=72)]}))
os.environ["QT_QPA_PLATFORM"] = f"offscreen:configfile={screens}"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from conftest import FakeClock
from focustracker import live
from focustracker.behavior import FaceReading
from focustracker.cues import Detection
from focustracker.model import US
from focustracker.ui import theme, window
from focustracker.ui.demo import FACE, HELD, RESTING, SimulatedWorker, seed_history

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
app = QApplication([])
app.setStyle("Fusion")
theme.apply(app)
clock = FakeClock()
clock.wall_at_zero = window.clock.wall() - clock.t
live.LiveSession.begin.__func__.__defaults__ = (clock,)
f = window.FocusApp(Path(folder.name), make_worker=SimulatedWorker, seed=seed_history)
f.pulse.stop()
t = f.timer
t.percent.fade.setDuration(1)
OBJECTS = [("laptop", (.30, .62, .34, .30), .81), ("cup", (.80, .60, .09, .16), .64)]


def settle():
    for _ in range(4):
        app.processEvents()
        QThread.msleep(5)


def shot(w, name):
    settle()
    w.grab().save(str(out / f"{name}.png"))


def see(seconds, face=True, held=False, down=0, side=0, talking=False, tick=True):
    hz = 12 if talking else 3
    for n in range(int(seconds * hz)):
        clock.run(1 / hz)
        lips = .01 + .06 * abs(math.sin(n * 1.1) * math.sin(n * .37)) if talking else .01
        r = FaceReading(8 + down, side, .1, lips, lips * 4, ear=.3, nose=0) if face else None
        d = Detection([FACE] if face else [], [RESTING] + ([HELD] if held else []), [((.3, .12, .4, .8), .8)], r,
                      ms={"face": 0, "objects": 0}, others=OBJECTS if t.view_open else [])
        f.link.interpreter.behave(clock.now(), d)
        f.link.observed.emit(clock.now(), *f.link.interpreter.read(d), d)
        f._tick()
    w = f.link.worker
    if w and w.want_preview:
        w.preview.emit(w._picture(face, held, down, side))


def compact(on, w=320, h=176):
    f.settings.compact_place = dict(x=100, y=60, w=w, h=h)
    t.set_shape(on)
    settle()


f.main.show()
shot(f.main, "01-start")
f.start.goal.setText("Thermodynamics, chapter 4 problems")
f.start.target.setValue(90)
f.start.camera.click()
shot(f.main, "02-start-camera")
f.start.go.click()
shot(f.main, "03-setup-camera-off")
f.setup.power.click()
f.link.worker.timer.stop()
f.link.interpreter.resting = [RESTING[0]]
see(4)
f.setup.screens.setChecked(True)
f.setup._posture(); see(4)
f.setup._second(); see(4, side=38, down=-9); see(1)
shot(f.main, "04-setup-camera-on")
f.setup.go.click()
see(120); clock.run(.4); f._tick()
shot(t, "05-session-first-minutes")
see(1500)
t.set_view(True); settle()
see(2)
shot(t, "06-session-camera-view")
see(7.5, held=True)
shot(t, "07-session-phone-building-up")
see(5.5, held=True)
shot(t, "08-session-prompt-and-camera")
t.set_view(False)
shot(t, "09-session-prompt")
see(5)
t.chips["phone"].click()
see(300)
shot(t, "10-session-running")

for shape in (False, True):              # the camera is still starting
    compact(shape)
    name = "compact" if shape else "session"
    f.link._set("starting", ""); f._tick()
    shot(t, f"{'34' if shape else '33'}-{name}-camera-starting-collapsed")
    t.set_view(True); f._tick()
    shot(t, f"{'34' if shape else '33'}-{name}-camera-starting-expanded")
    t.set_view(False); f.link._set("on", ""); f._tick()
compact(False)

compact(True)
shot(t, "11-compact")
compact(False); compact(True, 240, 152)
shot(t, "12-compact-smallest")
compact(False); compact(True, 560, 240)
shot(t, "13-compact-wide")
compact(False); compact(True)
t.set_view(True); settle(); see(2)
shot(t, "14-compact-camera-view")
see(8, held=True)
shot(t, "15-compact-phone-7-of-10")
see(6, held=True)
shot(t, "16-compact-prompt-and-camera")
t.set_view(False)
shot(t, "17-compact-prompt")
see(3); shot(t, "18-compact-returning"); see(4)
t.chips["studying"].click()
t.set_view(True); see(5, down=30); see(4, down=30)
shot(t, "19-compact-looking-down")
f.settings.annotations = True; t.switch_labels(); see(1); shot(t, "20-compact-annotations-off"); t.switch_labels()
see(20)
t.set_view(False)
f.link.interpreter.behavior.second = None
f.settings.second_screen = False; f.link.apply_settings()
see(24, side=40)
shot(t, "21-compact-turned-away")
t.chips["studying"].click(); see(20)
compact(False)
see(20, side=20, talking=True)
shot(t, "22-session-conversation")
t.chips["conversation"].click()
see(60)
f.live.signal_lost()
f.link._set("lost", "The camera picture is blank. Is the lens covered? Trying again.")
clock.run(30); f._tick()
shot(t, "23-session-camera-lost")
f.link._set("on", "")
see(600)
f.toggle(); clock.run(300); f._tick()
shot(t, "24-session-paused")
t.chips["break"].click(); f._tick()
f.toggle(); see(900)
t.percent.click()
f.live._base -= 11 * 3600 * US                       # a very long day
f.live.engine.last_obs = f.live.now(); f.live.engine.t = f.live.now()
clock.run(.7); see(1)
shot(t, "25-session-over-ten-hours-adjusted")
t._windowed = lambda: False                          # as in full screen
t.resize(1512, 945); t.fit(); shot(t, "26-session-full-screen")
t.set_view(True); settle(); see(1); shot(t, "27-session-full-screen-camera-view")
t.set_view(False)
del t._windowed
f.live._base += 11 * 3600 * US
f.live.engine.t = f.live.engine.last_obs = f.live.now()
f.finish()
f.main.resize(860, 1240)
shot(f.main, "28-report")
f.main.resize(860, 640)
shot(f.main, "29-report-small-window")
f.show_history()
shot(f.main, "30-history")
f.show_preferences()
shot(f.main, "31-preferences")
for fold in f.preferences.folds.values():
    fold.head.setChecked(True)
f.main.resize(860, 1330)
shot(f.main, "32-preferences-all-open")
f.shutdown()
