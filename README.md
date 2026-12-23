# Focus Tracker

A private study timer for macOS. It answers one question, how much of my time went into studying, and lets you correct the answer.

```bash
bash setup.sh        # once; downloads packages and models into this folder
bash run.sh          # start the app; needs no network
bash run.sh --demo   # simulated camera and history in a throwaway folder
bash replay.sh       # timing engine on stdin/stdout
bash test.sh         # all tests; no camera, no network
.venv/bin/python scripts/benchmark.py   # measured cost of detection; no camera
```

After setup you can also double-click `Focus Tracker.app`. It points at this folder, so run `setup.sh` again if you move it. macOS may ask once to let it read the Downloads folder.

## How time is counted

- **Focused = elapsed − everything not labelled “Still studying”.** Elapsed includes breaks. Eight hours in 11 h 30 min is 69.6%.
- An interruption starts when its cue began: no face for 15 s, a phone in the working area for 10 s, or one of the head and mouth cues below. It ends at the first clear moment once 5 s have been clear. A cue lasting exactly the limit counts. Change the limits in Preferences.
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

- Time without observations confirms nothing: neither a cue nor a return, whether the camera failed, the Mac slept or a reading came late.

## Head posture and conversations

| Cue | Default | What it means |
|---|---|---|
| Looking down | 18° below your screen posture for 12 s | Provisional. It never says “phone”, because an unseen phone cannot be known. You choose the label. |
| Turned away | 25° to either side for 20 s | Provisional. For a second screen, see below. |
| Possible conversation | speech-like lips while turned at least 12°, for 12 s | **Experimental.** Provisional. |
| Speech-like movement | the same while facing the screen, for 30 s | **Experimental.** Reading aloud looks identical, so it waits longer. |

- **Your posture is the zero point.** It is learned from the last three seconds before you press Start, or when you press **Set screen posture**. An explicit choice wins. If neither gave a steady reading, the numbers saved for that camera are used; with none saved, the first steady moment of the session is. Look at the screen when you start: if you look down at that moment, that becomes normal.
- If you move the lid or your chair, use “I am facing the screen now. Use this posture” in the prompt.
- **Second screen, beside or above:** tick “I use a second screen” in the camera setup. Press **Set screen posture** while looking at the screen with the camera, then **Set second screen** while looking at the other one. Looking at either, or anywhere between them, then counts as facing the screen. Turning further, turning the other way and looking down still count. Both positions are kept for next time; set them again if a screen moves. If you forget, use “That is my second screen. Remember it” in the prompt. While the option is on but the screen is not set, turning away is not reported.
- **Glances do not count.** Angles are smoothed over a second, a cue needs 0.7 s to exist and its full limit to count, and it ends only after a second clearly back (below two thirds of the angle).
- If your head goes down until the face is hidden and your upper body is still visible, that is still “looking down”, not “away”.
- **Using paper** permits looking down, and counts your upper body when the face is hidden. A visible phone, turning away and conversations are still reported.
- Speech is judged from how fast, how unevenly and how far the lips open. Yawns, smiles, even chewing and pursed lips on a cup are rejected. A conversation lasts through 8 s of listening while turned, 3 s while facing the screen.
- “I am reading aloud” ignores speech facing the screen until the session ends.

**Diagnostics** (Preferences, or press D in the timer; off by default) shows angles, confidence, the speech estimate and how close each cue is to its limit. It shows the latest sample only and records nothing.

## Privacy

- The camera starts only when you press **Turn on camera**. It is released on Stop camera, Finish, closing the timer, and quitting, before anything is saved. macOS capture calls cannot be interrupted, so the app shows “Camera is closing” until the release is confirmed and never opens a second camera meanwhile. If a call hangs, the app tells you; quitting then ends the process, which releases the camera.
- Frames are analysed in memory and dropped. Face landmarks are reduced at once to a few numbers (angles, lip opening), of which at most a few seconds are held in memory. Calibration stores five numbers, two more for a second screen, and which camera they belong to; they describe a posture, not a person. There is no recording, microphone or screen capture, identity recognition or network code.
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
| Face Landmarker, float16 v1 | [source](https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task) | Apache 2.0 |
| EfficientDet-Lite0, float32 v1 | [source](https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float32/1/efficientdet_lite0.tflite) | Apache 2.0 |

Model checksums are in `scripts/models.tsv`. The object model's label list is checked for “cell phone” every time it loads. Test pictures: `face.jpg` is NASA's portrait of Eileen Collins (public domain); `phone.jpg` is “Man with smartphone and laptop (Unsplash)” from Wikimedia Commons (CC0).

## Cost

Measured with `scripts/benchmark.py` on an Apple M4 with 1280×720 pictures at 3 observations a second, as a share of **one** core:

| Situation | Before | Now |
|---|---|---|
| Studying quietly | 14.6% | 10.9% |
| Mouth moving | 14.4% | 28.2% |
| Phone being used in view | 14.6% | 15.6% |
| Peak memory of the benchmark | 315 MB | 361 MB |

Face Landmarker contains the BlazeFace model used before, so it replaces that step. BlazeFace runs separately only when the mesh finds nothing, during camera setup and in diagnostics. The object model runs on every other observation until a phone that is not resting appears. The face is analysed about ten times a second only while the mouth moves. These figures leave out the camera driver and the window. Battery use was not measured.

## Known limits

- **Angles, limits and the speech rules were set on rendered and synthetic data, not on people.** Expect to adjust them; that is what the diagnostics are for.
- The measured angle is smaller than the real one when you turn: a rendered 30° turn read as about 21°.
- Someone facing the screen while talking on a call or to someone behind it is only “speech-like movement”. A quiet listener is not detected. When you turn so far that the lips are hidden, only “Turned away” applies.
- A person sitting behind or right beside your second screen looks like the screen: talking to them is only “speech-like movement”. If the second screen is so far round that the camera loses your face, your visible upper body counts as present until your face returns.
- Uneven chewing, gum, singing or a beard can fool the speech cue, in both directions.
- Looking at a phone with the eyes alone, head up, is not detected. Looking down at the keyboard for 12 s is.

- BlazeFace is made for faces within about 2 m, looking roughly at the camera. With “Using paper”, or while you are bowed out of view, anyone's upper body counts.
- Any face counts as you. The app does not recognise people.
- The phone detector can miss phones that are edge-on, dark or mostly covered, and can mistake similar objects for phones.
- If you put your phone down in a new place, it counts as visible. Use “That is my phone resting on the desk” in the prompt.
- The timer may not float over another app's full-screen Space. Use a normal window for the PDF if so.

## Code

`engine.py` (timing rules), `accounting.py` (totals), `timeline.py` (corrections), `live.py` (clocks, sleep, saving), `cues.py` (detections to cues), `behavior.py` (posture and speech), `vision.py` (camera and models), `store.py` (SQLite, CSV), `ui/`. `replay.py` uses the same engine and accounting as the app.
