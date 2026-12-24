# Focus Tracker benchmarks

See the [engineering review](REPORT.md) and [saved measurements](results/). Run from the project root with the existing macOS environment, pinned packages, local weights and test fixtures. No installations or downloads are performed.

```bash
.venv/bin/python -B benchmarks/run.py
.venv/bin/python -B benchmarks/run.py --only audit overhead
.venv/bin/python -B benchmarks/run.py --only worker comparison --repeat 3
```

Each case runs in a separate process and writes aggregate JSON under a new `benchmarks/runs/<timestamp>/` directory. The runner stops on an error. Direct scripts write JSON to stdout and progress to stderr. Keep assertions enabled. Use a local macOS session with graphics services available for MediaPipe, including CPU inference. A headless sandbox may block its graphics initialization. No camera permission is needed.

| Case | What it measures |
| --- | --- |
| audit | Five reliability assertions, offscreen UI checks, deterministic microphone-free speech, posture, monitor and phone boundary probes. Inspect `boundaries`, `mouth_sweep` and `phone_phase_sweep` for behavior changes. These observations can expose defects even when the assertions pass. |
| models | Local model hashes, warm latency, individual stages, output variants, pose and framing sensitivity, unpaced resident memory samples |
| worker | Paced synthetic 720p input, real CameraWorker and queued Qt delivery. Includes a no-inference control, preview, weak boxes and moving lips. |
| comparison | Alternative scheduling, stable positive fixture, diagnostic and thread-count contrasts. The BlazeFace-only path is an experiment in the harness. |
| overhead | Feature computation, Qt offscreen refresh, checkpoint and rewrite costs, simulated UI stall |
| session | Accelerated 12-hour live timing, rendered Qt updates and SQLite. Verifies intervals and accounting with deterministic model outputs. |

For custom workloads run individual commands.

```bash
.venv/bin/python -B benchmarks/models.py --n 200 --soak 5000
.venv/bin/python -B benchmarks/worker.py --seconds 60 --warm 5 --fps 30 --scenes quiet mouth mouth_single mouth_off
.venv/bin/python -B benchmarks/overhead.py --seconds 15
.venv/bin/python -B benchmarks/session.py --hours 8 --no-render
```

`common.py` redirects application data and caches to a temporary directory, selects offscreen Qt, disables App Nap overrides and blocks camera construction, enumeration and permission requests. No command opens the normal history database. Test data is discarded on normal exit. Source digests cover application Python files. Timing summaries contain no pictures or personal records.

For comparisons use the same fixtures, power mode and background workload. Repeat at least three times, reverse scene order with `--scenes`, and compare paired medians and ranges. Record the sample rate and the p95 observation gap alongside CPU. Process CPU includes all threads, with 100% equal to one busy core. `serial_per_s` is the reciprocal of mean elapsed time, meaningful for serial operations only. Worker memory includes resident libraries, fixture generation and allocations retained from earlier scenes. For absolute scene comparisons run one scene per process. Use short worker runs because the harness retains per-sample timings for quantiles. Use `models.py --soak` and `session.py` for growth tests. The accelerated clock cannot measure energy or camera reliability.
