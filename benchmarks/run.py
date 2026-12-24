"""Execute an isolated sequence and write JSON to a new benchmarks/runs directory."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
CASES = {
    "audit": ["audit.py"],
    "overhead": ["overhead.py"],
    "models": ["models.py"],
    "worker": [
        "worker.py",
        "--scenes",
        "control",
        "quiet",
        "no_behavior",
        "diagnostics",
        "preview",
        "phone",
        "weak_box",
        "mouth",
        "mouth_off",
        "empty",
        "quiet_2hz",
    ],
    "comparison": [
        "worker.py",
        "--seconds",
        "10",
        "--scenes",
        "quiet_2hz",
        "quiet",
        "blaze_only",
        "no_behavior",
        "positive",
        "mouth_single",
        "mouth",
        "mouth_diag",
        "mouth_off",
    ],
    "session": ["session.py"],
}


def run(cases, repeat):
    output = HERE / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    output.mkdir(parents=True)
    print("Saving aggregate reports in", output, flush=True)
    for i in range(repeat):
        for name in cases:
            argv = [sys.executable, "-B", *CASES[name]]
            print(f"Run {i + 1} / {repeat}   {name}", flush=True)
            p = subprocess.run(
                argv,
                cwd=HERE,
                env=dict(
                    os.environ,
                    FOCUS_TRACKER_NO_CAMERA="1",
                    PYTHONDONTWRITEBYTECODE="1",
                    QT_QPA_PLATFORM="offscreen",
                ),
                stdout=subprocess.PIPE,
                text=True,
                check=True,
            )
            payload = json.loads(p.stdout)
            dest = output / f"{name}-{i + 1}.json"
            dest.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n")
            if name in ("worker", "comparison"):
                for scene, r in payload["results"].items():
                    print(
                        f"{scene:18} {r['cpu_pct_core']:5.2f}% core  {r['rates']['observations']:4.2f} Hz"
                        f"  {r['costs']['delivery']['p95_ms']:5.1f} ms p95"
                    )
    return output


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--only", nargs="+", choices=CASES, default=list(CASES))
    p.add_argument("--repeat", type=int, default=1)
    a = p.parse_args()
    if a.repeat < 1:
        p.error("repeat must be positive")
    run(a.only, a.repeat)
