# Focus Tracker

A macOS study timer that lets you review where your time went. Run a manual stopwatch or enable on-device computer vision to flag possible interruptions. Every automatic pause has a reason, and you can correct it without losing the rest of the session.

<p align="center">
  <img src="docs/images/timer.png" width="27%" alt="Compact timer with a simulated phone visible for seven of the ten seconds required to pause">
  <img src="docs/images/review.png" width="68%" alt="Editable session report showing a timeline, planned break, restored study time and an unresolved camera gap">
</p>

*Simulated session and camera preview.* [View the seven-day history](docs/images/history.png) · [Build a standalone app](BUILD.md) · [Inspect benchmark results](benchmarks/results/v1.0/)

## Try it on a Mac

Use Apple silicon, macOS 26 or later and Python 3.12. The verified configuration is an Apple M4 with macOS 27.2.1 and Python 3.12.13. A local graphical login is recommended for MediaPipe.

```bash
git clone https://github.com/AtharvaS15/focus-tracker.git
cd focus-tracker
bash setup.sh
bash run.sh --demo
```

Setup installs [pinned dependencies](requirements.txt) into `.venv/` and downloads three model files to `models/`. It checks the [SHA-256 digests](scripts/models.tsv) and loads the detectors. The demo runs offline with a simulated camera and temporary history.

Run `bash run.sh` for a normal session. Choose **Manual** to work without camera access. In **Camera** mode, turn on the camera, check the preview and calibrate your screen posture. You can mark a stationary phone on the desk, allow paper work or calibrate a second monitor.

## From a cue to a correction

A phone appears 20 seconds into a one-minute session and disappears at second 32. At second 30 the phone has been visible for the default 10 seconds, so the timer marks an interruption starting at second 20. After five clear seconds, it closes the interval at second 32. The result is **48 seconds of focus**. If you used the phone for coursework, choose **Still studying** to restore all 12 seconds.

Try that case directly with the same timing engine, without loading Qt or the models.

```bash
echo '{"duration_s":60,"events":[[0,"clear"],[20,"phone"],[32,"clear"]]}' | bash replay.sh
# {"focused_s":48,"intervals":[[20,32]]}
```

- **During a session** use the floating timer, pause manually or defer an automatic prompt. A sustained absence triggers a pause after 15 seconds by default. Overlapping cues share one interval.
- **In review** add missed interruptions, edit boundaries and labels, or undo a change. Unresolved time stays outside focus and makes the score provisional. The absolute score divides focused time by elapsed time. The adjusted score removes planned breaks from the denominator.
- **In history** compare daily focused time, reopen sessions and export a CSV. The seven-day score pools session durations so a short session has proportionally less weight.

## Architecture

The timing engine accepts timestamped observations and user actions. Keeping it independent of the camera, clock, UI and database makes threshold behavior reproducible from a short event trace.

| Layer | Responsibility |
| --- | --- |
| [Capture and inference](focustracker/vision.py) | An OpenCV capture loop uses AVFoundation on a Qt worker thread. It samples the latest frame, targets three observations per second by default and sends timestamped results to the UI through Qt signals. |
| [Cue interpretation](focustracker/cues.py) and [behavior](focustracker/behavior.py) | Combine confidence, location, calibrated posture and motion over time. Brief detector gaps and sustained changes are handled separately. |
| [Timing](focustracker/engine.py) and [accounting](focustracker/accounting.py) | Track non-overlapping intervals in integer microseconds. [Timeline edits](focustracker/timeline.py) feed the same scoring rules as live events. |
| [Session lifecycle](focustracker/live.py) and [storage](focustracker/store.py) | Handle sleep, missing observations, SQLite checkpoints and crash recovery. Gaps in camera evidence can be reviewed separately from confirmed breaks. |
| [Desktop UI](focustracker/ui/) | PySide6 renders the setup preview, full and compact timers, diagnostics, editable report and history. |

### Computer vision

MediaPipe Face Landmarker supplies a facial transformation matrix for pitch and yaw. Normalized lip separation and blendshape values feed experimental speech-motion heuristics. BlazeFace supplies coarse keypoints when landmark tracking fails. The worker can sample facial motion more often while the mouth is moving.

EfficientDet-Lite0 looks for people and phones. The worker normally checks objects on alternate observations. A possible phone prompts more frequent checks, with a cooldown for persistent weak detections. The preview distinguishes boxes that affect timing from objects shown for context.

## Performance

The [worker benchmark](benchmarks/worker.py) drives the real CPU inference pipeline with prepared 1280 × 720 frames at a simulated 30 fps. Each scene ran three times on the M4 above with 16 GiB of memory, a 2.5-second warm-up and a 9-second measurement window per run.

| Scene | CPU (% of one core) | Observations/s | p95 gap |
| --- | ---: | ---: | ---: |
| Still face | 10.4% | 2.89 | 339 ms |
| Visible phone fixture | 14.8% | 2.89 | 339 ms |
| Injected weak phone box (0.26 confidence) | 10.9% | 3.00 | 339 ms |
| Rendered mouth movement | 24.8% | 2.89 | 339 ms |

Each cell is the median of three runs. CPU is process CPU time divided by wall time, where 100% equals one busy core. The last column reports the median of the three within-run 95th percentiles for the time between observations. These short tests exclude the camera driver and full desktop UI. They do not measure battery life or detection accuracy.

[Raw measurements](benchmarks/results/v1.0/) · [Reproduction commands and historical comparisons](benchmarks/README.md)

## Testing

```bash
bash test.sh
```

The [tests](tests/) use disposable storage, offscreen Qt, simulated observations and still images. They cover exact timing boundaries, overlap, camera loss, sleep, recovery, timeline edits, model integration and packaging. Build the bundle first to include the installer test. [Build and verification instructions](BUILD.md) cover the standalone app.

On the verified Mac, **350 tests passed** with the bundle present. The packaged app passed **33 additional checks** in a temporary home directory, including a manual session, a simulated camera session using the real detectors, CSV export and backup restoration.

To regenerate the demo screens, run `.venv/bin/python scripts/screenshots.py screenshots`. Only the three selected images in [docs/images](docs/images/) are tracked.

## Privacy and limitations

- The app processes frames in memory. It has no recording, screen capture, microphone input or identity recognition feature. Network access is used for setup and initial build dependencies. The packaged self-test runs with network and camera access denied.
- Goals, notes, interruption history, preferences and calibration can be sensitive. Source runs store them in `data/` and the installed app uses `~/Library/Application Support/Focus Tracker/`. The SQLite database is unencrypted. Keep backups and exports private. CSV export omits goals and notes unless requested.
- Presence, posture and visible objects are imperfect proxies for attention. Another person can count as present. An obscured phone can be missed. Reading aloud or chewing can resemble speech, and looking down to write can trigger a prompt. The behavior thresholds were developed on synthetic and rendered inputs. Live-camera accuracy has not been established.
- The standalone build is intended for local use. It is not notarized, and camera permissions may need to be granted again after a rebuild.

The two still images in [tests/fixtures](tests/fixtures/) are NASA’s portrait of Eileen Collins and the Wikimedia Commons image *Man with smartphone and laptop (Unsplash)*. They exercise model integration independently of the synthetic screenshots.
