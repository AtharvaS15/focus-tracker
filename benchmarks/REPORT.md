# Historical engineering audit · v0.3

Reviewed revision `v0.3-behavioral-detection` against the [documented behavior](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/README.md). The findings below describe that snapshot. See the [regression tests](../tests/test_audit_fixes.py) and [current results](results/v1.0/) for later work. No webcam, microphone, screen capture or personal study history was used. [Reproduction instructions](README.md) and [raw results](results/) accompany this review.

**Recommendation** — Keep the current 3 Hz default and CPU inference. Fix premature conversation prompts and stale monitor state first. Then limit repeated object checks on weak evidence and unnecessary high-rate face work. The data supports small changes to the existing worker and timing engine. A new inference service, parallel model pipeline or database redesign has little justification here.

## Findings by severity

### High · Verified · Short behavior can produce a qualifying interruption

[Behavior analysis](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/behavior.py#L347) holds speech through up to eight seconds of listening while turned. [Engine.observe](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/engine.py#L82) can qualify a pending cue before learning its backdated end. A listening allowance can therefore create a prompt and remove focus even when the eventual interval is shorter than the configured threshold.

| Synthetic input at 3 Hz | First engine interruption | Final interval in seconds |
| --- | ---: | ---: |
| 5 s speech at 16° yaw, then silence at the same yaw | 12.267 | 0–4.767 |
| 11 s looking down, then level | 12.267 | 0–11.567 |
| 20 s speech, facing forward for the first 15 s | 18.933 | 0–19.967 |

The last case applies the shorter turned threshold to earlier facing speech. The [onset calculation](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/behavior.py#L263) only clamps to the turn when facing speech has been excused. Facing speech normally needs 30 s. At 3 Hz, **20/20** six-second turned samples and 20/20 twenty-second samples qualified. No prompt arose from 20/20 rhythmic chewing negatives. These are fixed synthetic patterns, so these fractions do not estimate human accuracy.

**Fix, medium effort.** Pass the last supported timestamp with each behavior cue. Qualify against supported duration, bridge a listening gap when speech resumes, and keep the existing hold for already open pauses. Track turned onset separately from total speech. Preserve the inclusive exact-threshold contract for calibrated phone and absence cues. Add tests for the three rows, interruption overlap, a return during the hold, and finishing during silence. Verify prompt count as well as stored duration. A genuine conversation with a long early pause may prompt later.

### Medium · Verified · Second-screen state can outlive its calibration

Correctly calibrated +35° produced no side cue, while −35° did. Speech at a calibrated +32° used the facing rule, with no prompt at 20 s and one at 30.13 s in a 40 s run. Two transitions broke that behavior.

* The setup UI learned main yaw 0° and secondary offset +35°. Disabling the option, automatically learning main yaw −30° and re-enabling restored the old offset. At the original second direction, the analyzer reported a 30° residual and a side cue. [Explicit calibration](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/ui/pages.py#L276) clears the dependent offset. Other baseline changes need the same invariant.
* After a recognized turn, disabling the option and supplying only a body for 33 s still returned `at_second=True` and `present=True`. [BehaviorAnalyzer.update](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/behavior.py#L241) renews the previous timestamp without checking the option. Missed absence is a risk if someone else remains visible.

**Fix, low to medium effort.** Centralize baseline updates in [CameraLink](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/ui/camera.py#L164). Recalculate or invalidate dependent offsets and clear turn history on mode, device or baseline changes. Require an enabled, calibrated second screen for body-only extension. Use a timestamped three-second calibration window instead of [nine readings](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/ui/pages.py#L138), which span roughly 0.8–8 s at 10–1 Hz. Relearning may require one extra setup action.

### Medium · Verified · Manual Review later retains a confirmed break

Clicking Review later on a manual pause left the engine label `break` in the offscreen UI. This hides uncertainty in the summary. Route [the action](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/ui/timer.py#L282) through the unresolved label operation while retaining manual resume. Test the saved event and provisional score. Low effort.

### Medium · Measured sensitivity · Framing and sampling influence detection

[Real local inference](results/models.json) used 20 seeded shifts of up to nine pixels per scale on the supplied images padded to 720p. Portrait face presence fell from 13/20 at full fit to 0/20 at 90%. Phone boxes above 0.45 in the approximate held-phone region went from 1/20 to 20/20. At 70% scale the phone image returned face presence 8/20 and no held-region phone. The region is a proxy, and the repeated frames share one subject per fixture. These are sensitivity checks, insufficient for precision or recall estimates.

Rendered +30° yaw gave about +21.7° relative to neutral and +30° down gave about +26.9°. Extreme −45° yaw and +60° down used fallback. Lip gap rose from about 0.072 to 0.136 with jaw movement. Use multiple frames for setup quality feedback and validate threshold error near screen edges, with glasses, different lighting and ordinary typing before adjusting global thresholds. A crop retry on intermittent misses merits testing only if it improves sustained recall enough to cover its cost.

[Scheduler sweep](results/audit.json) used ideal detections, zero inference time, a 30 fps clock, the production worker scheduler, interpreter and engine, bypassing live gap filling. Each cell counts qualified episodes out of 60 start phases. This isolates sampling effects from model error. Replay receives exact timestamps and has a different input contract.

| Base rate | 9.8 s phone | 10.0 s | 10.5 s | 12 s |
| --- | ---: | ---: | ---: | ---: |
| 3 Hz | 0 | 18 | 60 | 60 |
| 2 Hz | 18 | 30 | 60 | 60 |
| 1 Hz | 24 | 30 | 45 | 60 |

Lower rates shift both onset and clearance. Track the age of cached object detections and take fresh samples near qualification. Avoid treating a reused box as fresh confirmation. A globally lower rate risks false positives just below threshold and misses just above it.

## Prior high-severity fixes

All five **passed** existing tests and [independent checks](results/audit.json), repeated in [a second process](results/audit-repeat.json). The seven groups in `bash test.sh` passed 203 tests in total, with disposable data, offscreen Qt and hardware capture disabled.

| Prior issue | Evidence in this revision |
| --- | --- |
| H1 · Save failure and shutdown | Forced read-only SQLite while a simulated grab blocked. Finish requested stop, finalized timing, wrote a rescue file and returned in 1.08 ms. Retry saved and removed the rescue file. |
| H2 · Outage inherits prior label | Explicit loss, timeout and sleep each kept 0–12 s as phone and 12–612 s unresolved. |
| H3 · Overlapping continuation | Continuing an earlier session across a later saved hour was refused. |
| H4 · False camera-off state | Closing persisted through the blocked grab. A second start created no worker. After unblocking, release occurred and state became off. |
| H5 · Correction suppresses unrelated cues | Still studying restored 0–13 s of phone. Down and away remained eligible and formed one unresolved 13–30 s interval. |

[Finish](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/ui/window.py#L201) requests stop before saving. [Release confirmation](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/ui/camera.py#L102) can arrive later. The README overstates the ordering. Update it and keep the closing indicator. A genuine native hang and the forced exit path still need hardware verification. No persistent frame, audio, screen, raw landmark or network collection path was found. The database, rescue files, calibration settings and exported notes contain user data by design. No personal copies were inspected. Clear transient readings and the hidden setup preview when leaving setup. The UI test found one 691,200-byte image retained in memory.

## Performance on this Mac

Apple M4, 4 performance and 6 efficiency cores, 16 GiB, macOS 27.2.1 arm64, Python 3.12.13, MediaPipe 0.10.33, OpenCV 5.1.0.95, PySide6 6.12.1. Local model checksums matched the repository manifest. Numbers below are measured unless identified as projections. Process CPU uses 100% for one fully busy core. Neither core percentages nor context switches measure battery drain.

### Inference and duplicate work

[Warm stage timings](results/models.json) use five warm-ups and 100 timed calls per stage, 1,000 for landmark reduction. Throughput is reciprocal mean time for a serial loop. Component and combined paths overlap.

| Stage | Median ms | p95 ms | Calls/s |
| --- | ---: | ---: | ---: |
| Standalone BlazeFace | 1.400 | 1.439 | 711 |
| Tracked Face Landmarker | 6.146 | 7.012 | 160 |
| Landmarker, empty scene | 1.385 | 1.417 | 720 |
| Empty scene including fallback | 3.020 | 3.150 | 329 |
| Reduce landmarks to features | 0.060 | 0.064 | 16,467 |
| EfficientDet-Lite0 | 26.166 | 27.027 | 38 |
| Face path, 720p | 6.653 | 6.878 | 150 |
| Face with diagnostic confidence | 8.209 | 8.506 | 122 |
| Face and objects, 720p | 33.613 | 34.120 | 29.9 |
| Face and objects, 360p | 32.590 | 33.294 | 30.7 |

Copying 720p took 0.066 ms median, RGB conversion plus image creation 0.212 ms and the sampled freeze/blank check 0.069 ms. Object inference dominates combined cost. Halving both dimensions saved about 1 ms while introducing framing risk. Removing blendshapes yielded 6.006 ms and removing the transform too yielded 5.937 ms. Retain both outputs for behavior. Fresh disposable cache initialization took 21.55 s including imports and cache setup. Routine launch time needs a separate warm-cache measurement.

The embedded face detector is byte-identical to standalone BlazeFace. A tracked face already avoids the extra call in normal use. The separate detector recovers some missed poses and supplies confidence. [Quick mouth frames](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/vision.py#L263) inherit the diagnostic flag despite discarding confidence. In moving-mouth diagnostics, all 11.2 frames/s ran standalone detection for only 2.8 observations/s. Suppress extra confidence on quick frames while retaining fallback.

### Paced worker and scheduling

[First run](results/worker.json) used nine seconds per scene. [Comparison](results/comparison.json) used ten seconds, both after 2.5 s warm-up with synthetic 30 fps pacing. The real worker, model inference, copies and queued Qt delivery are included. Camera driver, real display and full application UI costs are excluded. Timing variability is large enough that a single A/B difference should guide trials only.

| Scene | CPU first / comparison, % of one core | Inference frames/s | Object calls/s |
| --- | ---: | ---: | ---: |
| Control, no inference | 0.30 / — | 0 | 0 |
| Quiet | 10.01 / 9.26 | 2.9 | 1.4 |
| Quiet at 2 Hz | 4.77 / 6.33 | 1.9–2.0 | 0.9–1.0 |
| Posture and speech off | 12.06 / 9.92 | 2.9 | 1.4 |
| Experimental BlazeFace only plus objects | — / 7.47 | 2.9 | 1.4 |
| Diagnostics | 11.20 / — | 2.9 | 1.4 |
| Setup preview | 13.60 / — | 2.9 | 1.4 |
| Weak box injected / real composite | 14.48 / 14.47 in first run | 2.9 | 2.9 |
| Positive phone fixture | — / 13.15 | 2.9 | 2.9 |
| Moving mouth | 17.23 / 27.31 | 11.1–11.4 | 1.4 |
| Moving mouth, speech disabled | 9.56 / 8.48 | 2.9 | 1.4 |
| Moving mouth, OpenCV one thread | — / 18.39 | 11.4 | 1.4 |
| Moving mouth with diagnostics | — / 29.38 | 11.2 | 1.4 |
| Empty | 5.80 / — | 2.9 | 1.4 |

Quiet p95 from grab timestamp to delivery was 48–58 ms. The p95 gap between observations was 367 ms at 3 Hz and 533 ms at 2 Hz. A new cue also waits for sampling, and object checks alternate during quiet study. At 30 grabs/s the worker slept 2 ms approximately 27 times/s on skipped frames. The control cost 0.30% of one core. Quiet work generated 294 process context switches/s and mouth motion 920/s in the first run. Loaded worker processes had 44–45 threads. Setting OpenCV to one thread reduced that count to 39, but the default moving-mouth trials bracketed the single-thread result. There is no reliable speedup established. Keep the current threading arrangement pending longer paired tests. Measure actual capture blocking before changing polling or camera frame rate.

[Feature microbenchmarks](results/overhead.json) averaged 0.00646 ms quiet, 0.00675 ms with the second screen, 0.09158 ms during mouth motion and 0.09164 ms with motion plus the second screen. At 12 Hz this projects to about 0.11% of one core. Extra face inference drives the speech cost. Over 36 simulated seconds, rejected chewing still needed 316 detector calls on average versus 335 for speech.

### Long sessions, persistence and UI

* [Accelerated 12 hours](results/session.json) completed in 109.82 wall seconds with 129,601 observations, 172,801 ticks, 2,700 extra mouth updates, 8,653 saves after start and 313 event rewrites. All 144 exact phone intervals and 12 conversation intervals were accounted for with no overlaps. Focus was 40,009 s, or 92.6%. Maximum pending, mouth and angle buffer sizes were 3, 31 and 7. Hourly post-collection RSS was 127.14 MiB initially, 132.69 at hour two and 133.02 at hour twelve. This exercised simulated signals, live session, Qt and SQLite.
* Separately, 1,500 unpaced real inference frames with alternating object calls went from 372.2 MiB at frame ten to 342.0 at the end, after model variants and fixture generation. Peak was 380.3 MiB. Neither test shows sustained unbounded growth. They cannot exclude a slow native leak over a real day. Process memory samples include libraries and fixtures and should not be added together.
* A two-second offscreen UI stall queued 20 images totaling 13.18 MiB and six observations, oldest 1.97 s. This is a demonstrated backlog and a potential prolonged-stall risk. Coalesce preview frames only. Preserve ordered observation timestamps. Preview generation took 0.549 ms median and offscreen preview and diagnostic UI updates took 0.250 and 0.261 ms.
* At 144 events, median refresh, summary and event rewrite were 0.588, 0.191 and 1.545 ms. At 720 events they rose to 1.430, 0.958 and 6.737 ms. A checkpoint took 0.326 ms. Keep durable saves. Manual 4 Hz versus 1 Hz took 0.30% versus 0.15% of one core in six-second windows. The idle window also received 24 pulses. Reducing idle ticks is a minor opportunity.

## Prioritized optimization plan

Benefits below are projections or experimental contrasts. They are workload-dependent and do not add together.

| Priority and change | Expected benefit | Effort and tradeoff |
| --- | --- | --- |
| 1. Fix supported duration, monitor invalidation and manual labeling | Correct provisional time and fewer false interruptions | Low–medium. Test the timing boundaries above before changing cadence. |
| 2. Bound [weak phone alert renewal](https://github.com/AtharvaS15/focus-tracker/blob/v0.3-behavioral-detection/focustracker/vision.py#L285) | Both a persistent 0.26 box and the composite caused full-rate inference with zero active phone observations. Returning to alternate checks could recover roughly 4 core percentage points while weak boxes persist. | Low. Allow an initial burst, then require stronger evidence to renew. Keep immediate escalation for positives. Test small and occluded phones. |
| 3. Limit repeated rejected mouth bursts and skip redundant diagnostic confidence | One avoided tracked call saves about 6 ms in the warm loop. Removing about eight unnecessary standalone confidence calls/s projects to roughly 12 ms/s in diagnostics. | Medium. Back off only after consistently rejected motion, recheck periodically and rearm on changed motion. Preserve active speech and validate quiet speakers and chewing-to-speech transitions. |
| 4. Keep one pending preview and clear it on exit | Bounds queued image memory and shortens preview retention during stalls | Low. Intermediate preview frames may drop. Keep inference independent. |
| 5. Trial 2 Hz after sustained stability, restore 3 Hz on change | Quiet trials differed by 2.9–5.2 core percentage points. | Medium. Slower onset and clearance, plus phone phase errors. Keep 3 Hz as default until validated. |
| 6. Consider BlazeFace-only mode when all landmark consumers are off | Experimental path used 7.47% versus 9.92% with features disabled in the same run. | Medium. Check turned-face recall, calibration, monitor and diagnostics needs. Keep a single worker and avoid loading unused models if adopted. |
| 7. Stop idle pulse and consider 1 Hz manual refresh | Small CPU saving and 75% fewer manual refreshes | Low. Preserve camera watchdog, sleep detection and checkpoint deadlines. |

**Hardware acceleration.** The working CPU path initialized XNNPACK. An isolated explicit GPU Face Landmarker probe aborted on its first image in MediaPipe image conversion (`Image::ConvertToGpu`, exit 134). Graphics context initialization alone does not demonstrate GPU inference. The reusable suite uses CPU. Keep GPU disabled with this installed combination. A native Core ML or Neural Engine experiment would require separate operator, output parity, conversion cost and energy tests. Defer that higher-complexity work unless the measured CPU path misses a sustained battery target.

**Still requiring live hardware.** Compare matched manual, camera-off and camera-on periods with the same coursework, brightness, display configuration and power mode. Record process CPU, memory pressure, wakeups, energy use, battery change, camera service cost, frame age and p95 delivery gaps. Repeat with a second display, then run a full 8–12 hours with sleep, wake, disconnect, stop, finish and exit. Verify the camera indicator goes out and capture can restart. Use a disposable history and time-stamped ground truth for short phone episodes, reading aloud, chewing, paper work and screen transitions. Report missed episodes, false prompts per hour and absolute focus-time error. No battery-hours, thermal, live-camera accuracy or physical shutdown claims can be made from these runs.
