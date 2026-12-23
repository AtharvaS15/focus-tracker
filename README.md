# Focus Tracker

A private study timer for macOS. It answers one question, how much of my time went into studying, and lets you correct the answer.

```bash
bash setup.sh        # once; downloads packages and models into this folder
bash run.sh          # start the app; needs no network
bash run.sh --demo   # simulated camera and history in a throwaway folder
bash replay.sh       # timing engine on stdin/stdout
bash test.sh         # all tests; no camera, no network
```

After setup you can also double-click `Focus Tracker.app`. It points at this folder, so run `setup.sh` again if you move it. macOS may ask once to let it read the Downloads folder.

## How time is counted

- **Focused = elapsed − everything not labelled “Still studying”.** Elapsed includes breaks. Eight hours in 11 h 30 min is 69.6%.
- An interruption starts when its cue began: no face for 15 s, or a phone in the working area for 10 s. It ends at the first clear moment once 5 s have been clear. A cue lasting exactly the limit counts. Change the limits in Preferences.
- The focused clock therefore steps back by 10 or 15 seconds when a pause is confirmed.
- Overlapping cues make one interruption. If a second cue also reaches its limit, the interruption starts at the earlier of the two.
- Detectors blink, so in live use a gap of up to 1.2 s in a face or phone is filled in. Replay skips this step because its cues are already calibrated.
- Pressing Pause records a planned break, which you can relabel. Automatic pauses stay unresolved, outside focus, and make the score provisional until you label them.
- No usable picture (camera failure, covered lens, frozen stream, sleep) is recorded as unresolved time, not as absence. A label covers only what was known when you gave it: if the camera fails or the Mac sleeps during a labelled interruption, the labelled part ends there and an unresolved one follows. A pause you started yourself is yours until you resume.
- “Still studying” and Resume silence only the cues that caused that interruption. Another cue that was already building up still counts.
- If the app dies, the session is kept up to the last save, at most about 5 s earlier. If you continue it, the gap is unresolved. A session can be continued only if no other session was recorded after it, so no time belongs to two sessions.
- If history cannot be written, timing goes on and the timer says so. A finished session that cannot be saved stays open with **Save again**; if you quit instead, it is kept in `data/unsaved-….json` and saved at the next start.
- Editing an interruption over another trims the other one, so no time is counted twice. Undo is available until you leave the page.
- Seven-day totals pool focused and elapsed time over sessions that *started* in the last seven calendar days.

## Privacy

- The camera starts only when you press **Turn on camera**. It is released on Stop camera, Finish, closing the timer, and quitting, before anything is saved. macOS capture calls cannot be interrupted, so the app shows “Camera is closing” until the release is confirmed and never opens a second camera meanwhile. If a call hangs, the app tells you; quitting then ends the process, which releases the camera.
- Frames are analysed in memory and dropped. There is no recording, microphone or screen capture, identity recognition or network code.
- **MediaPipe is pinned to 0.10.33 on purpose.** Version 0.10.35 and the later releases checked contain a Google usage-metrics uploader. `setup.sh` fails if the installed library contains it. Do not upgrade without checking.
- MediaPipe declares a microphone library (`sounddevice`) for its audio features. The app blocks it from loading.

| What | Where |
|---|---|
| History | `data/focus.sqlite3` |
| Preferences | `data/settings.json` |
| Models | `models/` |
| Packages | `.venv/` |

Deleting a session overwrites its content in the database file. Backups such as Time Machine are outside the app's control. CSV exports leave out goals and notes unless you choose to include them.

## Components

`requirements.txt` pins every package. Setup prefers Python 3.11, then 3.12, then 3.13. This Mac has no 3.11, so it was built and tested on 3.12.13.

| Component | Version | License |
|---|---|---|
| MediaPipe | 0.10.33 | Apache 2.0 |
| PySide6 Essentials (Qt) | 6.12.1 | LGPL v3 |
| OpenCV contrib | 5.1.0.95 | Apache 2.0 |
| PyObjC | 13.1 | MIT |
| BlazeFace short range, float16 v1 | [source](https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite) | Apache 2.0 |
| EfficientDet-Lite0, float32 v1 | [source](https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float32/1/efficientdet_lite0.tflite) | Apache 2.0 |

Model checksums are in `scripts/models.tsv`. The object model's label list is checked for “cell phone” every time it loads. Test pictures: `face.jpg` is NASA's portrait of Eileen Collins (public domain); `phone.jpg` is “Man with smartphone and laptop (Unsplash)” from Wikimedia Commons (CC0).

## Known limits

- BlazeFace is made for faces within about 2 m, looking roughly at the camera. Looking down can read as absence. The “looking down at paper” option in camera setup counts your upper body instead, but then anyone's upper body counts.
- Any face counts as you. The app does not recognise people.
- The phone detector can miss phones that are edge-on, dark or mostly covered, and can mistake similar objects for phones.
- If you put your phone down in a new place, it counts as visible. Use “That is my phone resting on the desk” in the prompt.
- The timer may not float over another app's full-screen Space. Use a normal window for the PDF if so.

## Code

`engine.py` (timing rules), `accounting.py` (totals), `timeline.py` (corrections), `live.py` (clocks, sleep, saving), `cues.py` (detections to cues), `vision.py` (camera and models), `store.py` (SQLite, CSV), `ui/`. `replay.py` uses the same engine and accounting as the app.
