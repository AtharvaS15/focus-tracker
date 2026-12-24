# Focus Tracker

A private study timer for macOS. It answers one question, how much of my time went into studying, and lets you correct the answer.

```bash
bash setup.sh                  # once: packages and models into this folder
bash scripts/build_app.sh      # builds and checks the standalone app
bash scripts/install_app.sh    # copies it to ~/Applications, with your earlier history
```

Then open **Focus Tracker** with Spotlight, Finder or the Dock. The installed app needs neither this folder nor Python nor a network.

For development: `bash run.sh` runs from source, `bash run.sh --demo` with a simulated camera, `bash test.sh` runs all tests, `bash replay.sh` is the timing engine on stdin/stdout.

## Build, install, update

- **Build:** needs a Mac with Apple silicon and Python 3.12. PyInstaller and the pinned packages go into `build.noindex/venv`, apart from the development `.venv`; only the first build downloads anything. The app is `build.noindex/Focus Tracker.app`, about 270 MB. The build ends by running a copy of the app in a throwaway home folder where the network, the camera, this project and every installed Python are forbidden: models, windows, a manual session, a camera session on test pictures, database, backup and closing. `bash scripts/verify_app.sh` repeats that check.
- **Install:** `scripts/install_app.sh` uses `~/Applications`; name another folder, such as `/Applications`, to use that. Dragging the app there works too, but then import your history yourself (below).
- **Update:** change `__version__` in `focustracker/__init__.py`, build, quit the app, install. Only the app is replaced. Personal data is outside it.
- **Signature:** without a certificate the app is signed locally (“ad hoc”). That is enough on the Mac that built it. macOS recognises such an app by its exact content, so **after an update it asks for the camera again**; if it does not ask and the camera stays blocked, run `tccutil reset Camera local.focustracker`. With a code-signing certificate the permission should last; the build uses one that macOS trusts by itself, or the one you name in `FOCUS_SIGN_IDENTITY`. That was not tried here, as this Mac has none.
- **Remove:** move the app to the Trash. Your data stays until you delete its folder.

## Your data

The installed app keeps everything in `~/Library/Application Support/Focus Tracker`: `focus.sqlite3` (history) and `settings.json` (preferences, calibration, window places). Run from source, the app uses `data/` in this folder instead, so the two do not share sessions.

```bash
APP="$HOME/Applications/Focus Tracker.app/Contents/MacOS/Focus Tracker"
"$APP" --backup ~/Documents                    # a dated folder; works while the app is open
"$APP" --restore ~/Documents/"Focus Tracker Backup 2026-12-23 22.10"
"$APP" --import-data "path/to/previous/data"       # history of an earlier installation
```

- **Import** only reads the earlier folder. It adds sessions that are missing, never changes one that is there, compares every copied record with the original and does all of it or nothing. It can be repeated. Preferences and calibration come along unless the app already has a history.
- **Restore** checks the backup first and sets the present data aside in a folder named “Before restore …” instead of deleting it.
- Both refuse to run while the app is open. You can also quit the app and copy the folder in Finder.
- **Backups keep sessions you delete later.** That is why the app makes none by itself. Delete old backups and “Before restore” folders yourself.

## The stopwatch

The large number is your focused time. Under it are elapsed time and your score. The digits are always white and keep their places, also beyond ten and a hundred hours.

| Key | In the timer |
|---|---|
| Space or P | Pause or resume |
| ⌘↩ | Finish |
| M | Compact timer and back |
| C | Open or close the camera view |
| A | Outlines and names on the picture |
| S | Absolute or adjusted score (or click the score) |
| F, Esc | Full screen, leave it |
| D | Diagnostics |

- **Compact timer:** a small window without a title bar. Drag it anywhere, resize it at the edges, pin it above other windows. Each shape keeps its own size and place; if its monitor is gone, it opens on one that is there.
- **Camera view:** in a camera session, also while the camera is starting or off, the small arrow under Pause and Finish opens the picture beneath it, in the same window, and closes it to exactly the size it had. If there is no room below, the window moves up while the view is open. It shows what the detectors actually returned, how far each cue is (“7 of 10 s”) and why the timer runs or waits. Solid outlines count; dashed ones, such as a cup, a laptop or a phone at rest, are information only and never change your time. Detection is the same whether the view is open or closed. The extra object names are looked up every 2 s, only while the view and its annotations are on.
- **Questions about a pause** open under the time. They never take the keyboard from another app, and you can leave them for the report.

**Two scores.** Absolute is focused ÷ elapsed. Adjusted is focused ÷ (elapsed − planned breaks). Only time labelled “Planned break” is left out; time still to review is not. With nothing left to divide by, the score is “–”. Below 50% is red, from 50% yellow, from 75% green; you can move both limits in Preferences. In the first five minutes the score is white.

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

- A cue is confirmed only by pictures that show it. Time without observations confirms nothing: neither a cue nor a return, whether the camera failed, the Mac slept or a reading came late.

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

- The camera starts only when you press **Turn on camera**. Its release is ordered first on Stop camera, Finish, closing the timer and quitting; a finished session is saved while the release is being confirmed. macOS capture calls cannot be interrupted, so the app shows “Camera is closing” until the release is confirmed and never opens a second camera meanwhile. If a call hangs, the app tells you; quitting then ends the process, which releases the camera.
- Frames are analysed in memory and dropped. Face landmarks are reduced at once to a few numbers (angles, lip opening), of which at most a few seconds are held in memory. Calibration stores five numbers, two more for a second screen, and which camera they belong to; they describe a posture, not a person. There is no recording, microphone or screen capture, identity recognition or network code.
- **MediaPipe is pinned to 0.10.33 on purpose.** Version 0.10.35 and the later releases checked contain a Google usage-metrics uploader. `setup.sh` fails if the installed library contains it. Do not upgrade without checking.
- MediaPipe declares a microphone library (`sounddevice`) for its audio features. The app blocks it from loading, and the packaged app does not contain it. Nor does it contain Qt's network library. Python's own socket module is part of the language and is there, unused.
- The packaged app uses the hardened runtime: other programs cannot inject code into it to reach the camera. Library validation is off, because without a paid certificate the libraries have no common team; their signatures are still checked.

| What | Where |
|---|---|
| History and preferences | `~/Library/Application Support/Focus Tracker` (from source: `data/`) |
| Models and libraries | inside the app (from source: `models/`, `.venv/`) |

Deleting a session overwrites its content in the database file. Backups such as Time Machine are outside the app's control. CSV exports have a last column, `adjusted_pct`. They leave out goals and notes unless you choose to include them.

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

Share of **one** core on an Apple M4 on battery with Low Power Mode, 1280×720 pictures, 3 observations a second. Median of three runs of `benchmarks/run.py`, tag v0.3-benchmark-baseline against this version. Differences under about 15% are within the variation between runs.

| Situation | Before | Now |
|---|---|---|
| Studying quietly | 11.7% | 11.1% |
| Clearly visible phone | 15.1% | 15.5% |
| Something the detector only half takes for a phone | 16.8% | 11.6% |
| Mouth moving | 26.8% | 28.4% |

The face mesh runs on every observation, the object model on every other one until a possible phone appears. Moving lips are looked at about ten times a second; if six seconds of that do not look like speech, it rests between short checks. Over ten minutes of chewing this is 7 instead of 11 looks a second. The price: a conversation that begins right after chewing is noticed after about 15 s instead of 11 s.

The window by itself costs about 1.5 to 2.5% while the tenths run (0.7% before, without tenths), about 1% or less without them, 4% with the camera view open and 0.3% when hidden. Turn off “Show tenths of a second” in Preferences to save the difference. The packaged app analyses a picture as fast as the source version (36 and 35 ms) and uses the same memory, 180 MB when idle. These figures leave out the camera driver. Battery use was not measured. Results are in `benchmarks/results/v0.5/`.

## Known limits

- The app is for Apple silicon and macOS 26 or later, and was tested only on the Mac that built it. Another Mac would block it, as it is not notarised.
- The first launch after an installation takes a few seconds while macOS checks the app; later ones about one.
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

## Architecture

```
camera thread (vision.py) ─ frames ─> MediaPipe models ─> Detection
        │ Qt signal, a few times a second
cues.py, behavior.py ─ face, phone, posture, speech ─> engine.py ─ intervals ─> accounting.py ─ scores
        │                                                   │
ui/ (window, timer, live view, review, pages)          live.py ─ checkpoints ─> store.py (SQLite)
```

One process, two threads: the interface with timing and storage, and the camera with the models. Pictures never leave the camera thread, except as a preview while the camera view is open.

| File | Task |
|---|---|
| `engine.py`, `accounting.py`, `timeline.py` | timing rules, totals and scores, corrections; no interface, no clock |
| `live.py`, `clock.py` | a running session: clocks, sleep, saving |
| `vision.py`, `cues.py`, `behavior.py` | camera and models, detections to cues, posture and speech |
| `explain.py` | why the timer runs or waits |
| `store.py`, `records.py`, `paths.py` | database and CSV; import, backup, restore; where things are |
| `ui/` | windows and pages |
| `selfcheck.py` | `--self-test`, used by the build |
| `packaging/`, `scripts/` | bundle recipe, permissions, build, verification, installation |

`replay.py` uses the same engine and accounting as the app. `scripts/screenshots.py FOLDER` draws every screen with simulated data; the current ones are in `screenshots/`, those starting with `packaged` were taken by the packaged app.
