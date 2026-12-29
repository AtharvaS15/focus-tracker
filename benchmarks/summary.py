"""Summarize three Focus Tracker worker reports into a Markdown table."""
import json
import sys
from pathlib import Path
from statistics import median

SCENES = {
    "quiet": "Still face",
    "positive": "Visible phone fixture",
    "weak_box": "Injected weak phone box (0.26 confidence)",
    "mouth": "Rendered mouth movement",
}


def summarize(paths):
    reports = [json.loads(Path(path).read_text()) for path in paths]
    if len(reports) != 3:
        raise ValueError("Supply three worker JSON files")
    for key in ("params", "hardware", "macOS", "python", "packages", "source_sha256"):
        if any(r[key] != reports[0][key] for r in reports[1:]):
            raise ValueError(f"Inconsistent {key} across reports")

    print("| Scene | CPU (% of one core) | Observations/s | p95 gap |")
    print("| --- | ---: | ---: | ---: |")
    for key, label in SCENES.items():
        runs = [r["results"][key] for r in reports]
        cpu = median(r["cpu_pct_core"] for r in runs)
        rate = median(r["rates"]["observations"] for r in runs)
        gap = median(r["costs"]["observation_gap"]["p95_ms"] for r in runs)
        print(f"| {label} | {cpu:.1f}% | {rate:.2f} | {gap:.0f} ms |")


if __name__ == "__main__":
    summarize(sys.argv[1:])
