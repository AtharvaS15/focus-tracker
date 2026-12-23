"""Calibration, prompts, preferences and diagnostics in the whole app, without a camera."""
import json

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtTest import QTest

from focustracker.behavior import Baseline, FaceReading
from focustracker.cues import Detection
from focustracker.ui import window
from focustracker.ui.demo import FACE, HELD
from tests.synthetic import speech
from tests.test_ui import ScriptedWorker, camera_session, click, ft  # noqa: F401  (ft is a fixture)
import random


def sample(f, down=0.0, side=0.0, phone=False, face=True, **mouth):
    w = ScriptedWorker.made[-1]
    r = FaceReading(8 + down, 1 + side, .1, **{"gap": .01, "ear": .33, "nose": .02, **mouth}) if face else None
    d = Detection([FACE] if face else [], [HELD] if phone else [], [(FACE[0], .8)], r, ms={"face": 6.0})
    w.interpreter.behave(f.clock.now(), d)
    w.observed.emit(f.clock.now(), *w.interpreter.read(d), d)
    f._tick()


def sit(f, seconds, step=1 / 3, **pose):
    for _ in range(round(seconds / step)):
        f.clock.run(step)
        sample(f, **pose)


def talk(f, seconds, side=0.0):
    for m in speech(random.Random(3), seconds, hz=12):
        f.clock.run(1 / 12)
        sample(f, side=side, **m)


def start(f, seconds=4, **pose):
    click(f.start.camera); click(f.start.go); click(f.setup.power)
    sit(f, seconds, **pose)
    click(f.setup.go)


def press_d(f):
    f.timer.activateWindow(); QCoreApplication.processEvents()      # shortcuts need the active window
    QTest.keyClick(f.timer, Qt.Key.Key_D)


def baseline(f): return f.link.interpreter.behavior.baseline


def test_start_learns_the_screen_posture_and_looking_down_interrupts(ft):
    start(ft)
    assert abs(baseline(ft).pitch - 8) < .1 and baseline(ft).ear == .33
    sit(ft, 20); sit(ft, 8, down=30)
    assert "Looking down" in ft.timer.status.text() and ft.live.engine.status == "running"
    sit(ft, 8, down=30)
    iv = ft.live.engine.open
    assert iv.causes == ["down"] and iv.label == "unresolved" and ft.timer.prompt.isVisible()
    words = ft.timer.prompt.findChildren(type(ft.timer.status))
    assert not any("phone" in w.text().lower() for w in words)          # never claims an unseen phone
    click(ft.timer.chips["phone"])                                       # only the user can say so
    assert iv.label == "phone"
    sit(ft, 10)
    assert ft.live.engine.status == "running"


def test_paper_option_permits_looking_down_in_the_same_app(ft):
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    ft.setup.person.click(); sit(ft, 4); click(ft.setup.go)
    sit(ft, 60, down=35)
    assert ft.live.engine.intervals == []
    sit(ft, 12, down=35, phone=True)
    assert ft.live.engine.open.causes == ["phone"]


def test_posture_button_stores_numbers_only_for_this_camera(ft):
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    sit(ft, 1, down=5)
    ft.setup._posture(); sit(ft, 4, down=5)
    saved = json.loads((ft.store.path.parent / "settings.json").read_text())["posture"]
    assert set(saved) == {"camera", "pitch", "yaw", "eyes", "ear", "nose"} and saved["pitch"] == 13
    sit(ft, 4, down=25)                       # later movement does not replace an explicit choice
    click(ft.setup.go)
    assert baseline(ft).pitch == 13


def test_unsteady_start_learns_during_the_first_steady_moment(ft):
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    for i in range(12):
        sit(ft, 1 / 3, side=(-20, 20)[i % 2])
    click(ft.setup.go)
    assert baseline(ft) is None
    sit(ft, 6)
    assert abs(baseline(ft).yaw - 1) < .1


def test_a_changed_position_can_be_accepted_from_the_prompt(ft):
    start(ft); sit(ft, 10); sit(ft, 25, side=40)
    assert ft.live.engine.open.causes == ["side"]
    assert "facing the screen" in ft.timer.rest.text() and ft.timer.rest.isVisible()
    click(ft.timer.rest)
    assert abs(baseline(ft).yaw - 41) < .1 and baseline(ft).ear == .33
    sit(ft, 60, side=40)
    assert ft.live.engine.status == "running" and [i.label for i in ft.live.engine.intervals] == ["studying"]


def test_conversation_prompt_confirm_and_correct(ft):
    start(ft); sit(ft, 10); talk(ft, 20, side=18)
    iv = ft.live.engine.open
    assert iv.causes == ["talk"] and iv.label == "unresolved"
    assert ft.timer.chips["conversation"].isVisible() and "possible conversation" in iv.describe().lower()
    click(ft.timer.chips["conversation"]); sit(ft, 20)
    assert iv.label == "conversation" and iv.end is not None
    ft.finish()
    assert "Conversation" in ft.review.by_time.text() + ft.review.table.item(0, 3).text()


def test_reading_aloud_can_be_excused_for_the_session(ft):
    start(ft); sit(ft, 10); talk(ft, 40)
    assert ft.live.engine.open.causes == ["speech"] and "reading aloud" in ft.timer.rest.text()
    click(ft.timer.rest); talk(ft, 60)
    assert ft.live.engine.status == "running" and len(ft.live.engine.intervals) == 1
    assert ft.live.engine.intervals[0].label == "studying"


def test_phone_prompt_still_offers_the_resting_phone_and_no_conversation_chip(ft):
    camera_session(ft); sit(ft, 5); sit(ft, 12, phone=True)
    assert "resting" in ft.timer.rest.text() and not ft.timer.chips["conversation"].isVisible()


def test_diagnostics_are_off_until_asked_for_and_explain_the_state(ft):
    start(ft); sit(ft, 3)
    d = ft.diagnostics
    assert not ft.settings.diagnostics and not d.isVisible() and not ScriptedWorker.made[-1].want_diagnostics
    press_d(ft)
    assert d.isVisible() and ScriptedWorker.made[-1].want_diagnostics
    sit(ft, 6, down=30)
    assert "38°" in d.values["pitch"].text() and "30°" in d.values["pitch"].text()
    bar, text = d.cues["down"]
    assert 30 < bar.value() < 70 and "of 12 s" in text.text() and "looking down" in d.verdict.text()
    sit(ft, 10, down=30)
    assert "Interrupted" in d.verdict.text() and "reached" in text.text()
    ft.toggle(); click(ft.timer.main) if ft.live.engine.status == "paused" else None
    talk(ft, 5)
    assert "SPEAKING" in d.values["speech"].text()
    sit(ft, 2, face=False)
    assert "not found" in d.values["face"].text()
    d.close()
    assert not ft.settings.diagnostics and not d.isVisible()
    press_d(ft)
    assert d.isVisible(); ft.finish()
    assert not d.isVisible()


def test_preferences_cover_every_behaviour_setting(ft):
    p = ft.preferences
    for key in ("down_s", "down_angle", "side_s", "side_angle", "talk_s", "speech_sensitivity"):
        assert key in p.fields
    p.fields["down_s"].setValue(25); p.switches["watch_speech"].setChecked(False)
    saved = json.loads((ft.store.path.parent / "settings.json").read_text())
    assert saved["down_s"] == 25 and saved["watch_speech"] is False
    p._defaults()
    assert ft.settings.down_s == 12 and ft.settings.watch_speech and not ft.settings.diagnostics


def test_a_damaged_stored_posture_is_ignored(tmp_path, ft):
    ft.settings.posture = {"camera": "", "pitch": "junk"}
    ft.link.interpreter.behavior.baseline = None
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    assert baseline(ft) is None and Baseline.from_dict(ft.settings.posture) is None


def test_nothing_about_the_face_is_written_to_disk(ft):
    start(ft); sit(ft, 10); talk(ft, 20, side=18); sit(ft, 20, down=30); sit(ft, 10); ft.finish()
    folder = ft.store.path.parent
    names = {p.name for p in folder.iterdir()}
    assert all(n.startswith(("focus", "settings", "t.")) for n in names), names
    history = b"".join(p.read_bytes() for p in folder.iterdir() if "settings" not in p.name)
    for word in (b"pitch", b"yaw", b"landmark", b"jaw", b"gap\""):
        assert word not in history


def setup_two(f, **pose):
    click(f.start.camera); click(f.start.go); click(f.setup.power)
    f.setup.screens.click(); sit(f, 1)
    f.setup._posture(); sit(f, 4)
    f.setup._second(); sit(f, 4, **pose)


def second(f): return f.link.interpreter.behavior.second


def test_second_screen_is_set_in_setup_and_respected(ft):
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power); sit(ft, 1)
    button = ft.setup.second_row[-1]
    assert not button.isVisible() and not ft.settings.second_screen          # off by default
    ft.setup.screens.click()
    assert button.isVisible()
    click(button)
    assert "First" in ft.setup.marks["second"][1].text()
    ft.setup._posture(); sit(ft, 4)
    click(button); sit(ft, 4, side=40, down=-10)
    assert second(ft) == (-10, 40) and "40° to the side and 10° higher" in ft.setup.marks["second"][1].text()
    click(ft.setup.go)                                   # pressed while looking at the second screen
    assert baseline(ft).yaw == 1
    sit(ft, 60, side=40, down=-10); sit(ft, 60)
    assert ft.live.engine.intervals == []
    sit(ft, 25, side=-40)
    assert ft.live.engine.open.causes == ["side"] and not ft.timer.screen.isVisible()


def test_both_screens_are_kept_for_the_next_visit(ft):
    setup_two(ft, side=40); click(ft.setup.go); sit(ft, 5); ft.finish()
    saved = json.loads((ft.store.path.parent / "settings.json").read_text())
    assert saved["second_screen"] and saved["posture"]["second"] == [0, 40]
    ft.link.interpreter.behavior.baseline = ft.link.interpreter.behavior.second = None      # a new launch
    ft.show_start() if hasattr(ft, "show_start") else ft.stack.setCurrentWidget(ft.start)
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    sit(ft, 4, side=40)
    assert "saved posture" in ft.setup.marks["posture"][1].text()
    click(ft.setup.go)
    assert baseline(ft).yaw == 1 and second(ft) == (0, 40)


def test_second_screen_out_of_sight_or_unsteady_is_explained(ft):
    setup_two(ft, face=False)
    assert second(ft) is None and "cannot see your face" in ft.setup.marks["second"][1].text()


def test_learning_the_main_posture_without_a_face_ends_with_advice(ft):
    click(ft.start.camera); click(ft.start.go); click(ft.setup.power)
    ft.setup._posture(); sit(ft, 4, face=False)
    assert ft.setup.learning is None and baseline(ft) is None


def test_second_screen_can_be_added_from_the_prompt(ft):
    start(ft); sit(ft, 10); sit(ft, 25, side=40)
    assert ft.timer.screen.isVisible() and ft.timer.rest.isVisible()
    click(ft.timer.screen)
    assert ft.settings.second_screen and second(ft) == (0, 40) and baseline(ft).yaw == 1
    sit(ft, 60, side=40); sit(ft, 60)
    assert ft.live.engine.status == "running" and [i.label for i in ft.live.engine.intervals] == ["studying"]


def test_a_moved_second_screen_is_corrected_without_touching_the_main_one(ft):
    setup_two(ft, side=30); click(ft.setup.go)
    sit(ft, 10); sit(ft, 25, side=62)
    click(ft.timer.rest)
    assert baseline(ft).yaw == 1 and second(ft) == (0, 62)
