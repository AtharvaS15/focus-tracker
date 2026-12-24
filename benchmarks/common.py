"""Shared benchmark environment. Import before Qt, OpenCV or the app."""

import ctypes as ct
import hashlib
import importlib.metadata as meta
import json
import os
from pathlib import Path
import platform
import resource
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
scratch = tempfile.TemporaryDirectory(prefix="focus-bench-")
TMP = Path(scratch.name)
os.environ.update(
    FOCUS_TRACKER_NO_CAMERA="1",
    FOCUS_TRACKER_DATA=str(TMP),
    QT_QPA_PLATFORM="offscreen",
    TEST_QPA="offscreen",
    GLOG_minloglevel="2",
    MPLCONFIGDIR=str(TMP),
    XDG_CACHE_HOME=str(TMP),
    TF_CPP_MIN_LOG_LEVEL="2",
)
# Redirect data and select offscreen Qt before importing native modules.
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from focustracker import mac  # noqa: E402


def forbidden(*args, **kw):
    raise AssertionError("Hardware capture disabled in benchmarks")


cv2.VideoCapture = forbidden
mac.cameras = mac.camera_permission = mac.request_camera = forbidden
mac.prevent_app_nap = lambda: lambda: None


def hardware():
    try:
        return subprocess.check_output(
            [
                "sysctl",
                "machdep.cpu.brand_string",
                "hw.memsize",
                "hw.ncpu",
                "hw.perflevel0.physicalcpu",
                "hw.perflevel1.physicalcpu",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
        ).splitlines()
    except (OSError, subprocess.CalledProcessError):
        return ["sysctl unavailable"]


def report(results, **params):
    src = sorted((ROOT / "focustracker").rglob("*.py"))
    digest = hashlib.sha256()
    for p in src:
        digest.update(p.relative_to(ROOT).as_posix().encode())
        digest.update(p.read_bytes())
    print(
        json.dumps(
            dict(
                params=params,
                macOS=platform.mac_ver()[0],
                machine=platform.machine(),
                hardware=hardware(),
                python=platform.python_version(),
                source_sha256=digest.hexdigest(),
                packages={
                    k: meta.version(k)
                    for k in ("numpy", "mediapipe", "opencv-contrib-python", "PySide6_Essentials")
                },
                results=results,
            ),
            indent=2,
            allow_nan=False,
        )
    )


def memory():
    # macOS PROC_PIDTASKINFO. Six uint64 fields, followed by twelve int32 fields.
    class Task(ct.Structure):
        _fields_ = [("size", ct.c_uint64 * 6), ("counters", ct.c_int32 * 12)]

    t = Task()
    r = {"peak_MiB": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20, 3)}
    if sys.platform == "darwin":
        read = ct.CDLL("/usr/lib/libproc.dylib").proc_pidinfo
        if read(os.getpid(), 4, 0, ct.byref(t), ct.sizeof(t)) == ct.sizeof(t):
            r.update(
                rss_MiB=round(t.size[1] / 2**20, 3), threads=t.counters[9], switches=t.counters[8]
            )
    return r


def stats(ms):
    if not ms:
        return {"n": 0}
    mean = float(np.mean(ms))
    return dict(
        n=len(ms),
        mean_ms=round(mean, 5),
        median_ms=round(float(np.median(ms)), 5),
        p95_ms=round(float(np.percentile(ms, 95)), 5),
        max_ms=round(max(ms), 5),
        serial_per_s=round(1000 / mean, 2) if mean else None,
    )


def bench(fn, n, warm=5):
    for i in range(warm):
        fn(i)
    wall, cpu = time.perf_counter(), time.process_time()
    ms = []
    for i in range(n):
        t = time.perf_counter()
        fn(i)
        ms.append((time.perf_counter() - t) * 1000)
    seconds, used = time.perf_counter() - wall, time.process_time() - cpu
    return dict(
        **stats(ms),
        cpu_ms_each=round(used * 1000 / n, 5),
        cpu_pct_core=round(100 * used / seconds, 3),
    )


def pictures(d):
    from tests.render_poses import PoseRenderer

    p = PoseRenderer(d)
    face = p.draw()
    phone = face.copy()
    phone[-373:, :560] = cv2.resize(cv2.imread(str(ROOT / "tests/fixtures/phone.jpg")), (560, 373))
    return p, face, phone


def check_hashes():
    import zipfile
    from focustracker import paths

    hashes = {}
    for line in (ROOT / "scripts/models.tsv").read_text().splitlines():
        name, expected, _ = line.split("\t")
        sums = hashlib.sha256((ROOT / "models" / name).read_bytes()).hexdigest()
        if sums != expected:
            raise RuntimeError("Unrecognized model " + name)
        hashes[name] = sums
    with zipfile.ZipFile(paths.LANDMARK_MODEL) as z:
        hashes["same_blazeface"] = z.read("face_detector.tflite") == paths.FACE_MODEL.read_bytes()
    return hashes
