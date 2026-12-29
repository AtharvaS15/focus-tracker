# Focus Tracker benchmarks

## Release measurements

The [v1.0 worker reports](results/v1.0/) measure the same application Python files as the release tag. Each report records the hardware, packages, source digest and scene parameters. Regenerate the README table from those reports with

```bash
.venv/bin/python benchmarks/summary.py benchmarks/results/v1.0/worker-*.json
```

To collect a separate set from the repository root after setup, run

```bash
out=$(mktemp -d)
for i in 1 2 3; do
  .venv/bin/python -B benchmarks/worker.py --scenes quiet positive weak_box mouth > "$out/worker-$i.json" || break
done
.venv/bin/python benchmarks/summary.py "$out"/worker-*.json
```

The worker uses a rendered face for the quiet scene and a still photo for the positive phone case. The weak-box case injects a low-confidence detection after real inference. The final scene varies the rendered jaw opening. These are repeatable workloads for measuring scheduling cost. An observation can include several inference calls when the mouth is moving.

## Earlier experiments

The [engineering review](REPORT.md) and JSON files directly under [results](results/) describe the v0.3 baseline. The [before](results/v0.5/before/) and [after](results/v0.5/after/) reports cover the v0.5 changes. The application digests in the paired worker reports match tags `v0.3-benchmark-baseline` and `v0.5`, respectively. Across three runs per revision, median CPU for the injected weak box fell from 16.8% to 11.6% of one core. For rendered mouth movement it rose from 26.8% to 28.4%. Short runs are sensitive to system load.

## Full suite

Use the local macOS environment and downloaded models. The benchmark scripts use test fixtures and do not install packages.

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
