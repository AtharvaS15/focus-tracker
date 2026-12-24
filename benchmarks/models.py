"""Time synchronous model calls, feature extraction and controlled pose inputs."""

import argparse
import time
from common import ROOT, bench, check_hashes, cv2, memory, np, pictures, report
from focustracker import paths, vision
from focustracker.cues import Interpreter


def main(n, soak):
    out = dict(models=check_hashes(), before=memory())
    start = time.perf_counter()
    d = vision.Detector()
    out["init_s_fresh_cache"] = round(time.perf_counter() - start, 3)
    from mediapipe.tasks.python import BaseOptions, vision as mv

    renderer, face, phone = pictures(d)
    empty = np.random.default_rng(25).integers(50, 150, face.shape, np.uint8)

    def convert(frame):
        return d._mp.Image(
            image_format=d._mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        )

    def mesh(m, image):
        d._stamp += 100
        return m.detect_for_video(image, d._stamp)

    image, none, held = map(convert, (face, empty, phone))
    out["loaded"] = memory()
    timings = out["timings"] = {}
    timings["copy_bgr"] = bench(lambda _: face.copy(), n)
    timings["rgb_image"] = bench(lambda _: convert(face), n)
    timings["freeze_blank"] = bench(lambda _: fingerprint(face), n)
    timings["blazeface"] = bench(lambda _: d._face.detect(image), n)
    timings["mesh_empty"] = bench(lambda _: mesh(d._mesh, none), n)
    timings["mesh_tracked"] = bench(lambda _: mesh(d._mesh, image), n)
    found = mesh(d._mesh, image)
    timings["read_mesh"] = bench(lambda _: vision.read_mesh(found, 16 / 9), n * 10)
    timings["objects"] = bench(lambda _: d._objects.detect(held), n)
    for name, f, obj, diag in [
        ("face_only", face, False, False),
        ("empty_fallback", empty, False, False),
        ("diagnostics_face", face, False, True),
        ("both", face, True, False),
        ("both_360p", cv2.resize(face, (640, 360)), True, False),
    ]:
        d.want_confidence = diag
        timings[name] = bench(lambda _: d.detect(f, objects=obj), n)
    out["variants"] = {}
    for name in ("mesh_no_blend", "mesh_minimal"):
        model = mv.FaceLandmarker.create_from_options(
            mv.FaceLandmarkerOptions(
                base_options=BaseOptions(
                    model_asset_buffer=paths.LANDMARK_MODEL.read_bytes(),
                    delegate=BaseOptions.Delegate.CPU,
                ),
                running_mode=mv.RunningMode.VIDEO,
                num_faces=1,
                output_face_blendshapes=False,
                output_facial_transformation_matrixes=name != "mesh_minimal",
            )
        )
        try:
            assert mesh(model, image).face_landmarks
            out["variants"][name] = bench(lambda _: mesh(model, image), n)
        finally:
            model.close()
    d.want_confidence = True
    poses = out["poses"] = []
    for axis in ("yaw", "down", "jaw"):
        for value in (
            [-45, -30, 0, 15, 30, 45, 60]
            if axis == "yaw"
            else [-20, 0, 15, 30, 45, 60]
            if axis == "down"
            else [0, 0.2, 0.4]
        ):
            frame = renderer.draw(**{axis: value})
            for _ in range(5):
                r = d.detect(frame, False).reading
            poses.append(
                dict(
                    axis=axis,
                    input=value,
                    source=r.source if r else "missing",
                    pitch=r.pitch if r else None,
                    yaw=r.yaw if r else None,
                    gap=r.gap if r else None,
                )
            )
    d.want_confidence = False
    out["framing"] = framing(d)
    out["soak"] = []
    for i in range(soak):
        d.detect(face, objects=i % 2 == 0)
        if i + 1 in (10, 100, soak) or (i + 1) % 250 == 0:
            out["soak"].append(dict(frame=i + 1, **memory()))
    d.close()
    out["closed"] = memory()
    report(out, n=n, soak=soak)


def fingerprint(frame):
    tiny = frame[::16, ::16].copy()
    return np.array_equal(tiny, frame[::16, ::16]), tiny.std()


def framing(d):
    rows = []
    rng = np.random.default_rng(101)
    for kind in ("face", "phone"):
        src = cv2.imread(str(ROOT / "tests" / "fixtures" / (kind + ".jpg")))
        for scale in (1, 0.9, 0.8, 0.7, 0.6):
            h, w = src.shape[:2]
            k = scale * min(1280 / w, 720 / h)
            w, h = round(w * k), round(h * k)
            im = np.full((720, 1280, 3), 128, np.uint8)
            x, y = (1280 - w) // 2, (720 - h) // 2
            im[y : y + h, x : x + w] = cv2.resize(src, (w, h), interpolation=cv2.INTER_AREA)
            for _ in range(3):
                d.detect(np.zeros_like(im), False)
            row = dict(kind=kind, scale=scale, n=20, face=0, mesh=0, phone=0, held_box=0)
            for _ in range(20):
                dx, dy = rng.integers(-9, 10, 2)
                f = cv2.warpAffine(
                    im,
                    np.float32([[1, 0, dx], [0, 1, dy]]),
                    (1280, 720),
                    borderMode=cv2.BORDER_REPLICATE,
                )
                result = d.detect(f)
                face, phone = Interpreter().read(result)
                row["face"] += int(face)
                row["phone"] += int(phone)
                row["mesh"] += int(bool(result.reading and result.reading.source == "mesh"))
                row["held_box"] += int(
                    any(
                        0.30 < box[0] + box[2] / 2 < 0.52 and score >= 0.45
                        for box, score in result.phones
                    )
                )
            rows.append(row)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, default=100)
    parser.add_argument("--soak", type=int, default=1500)
    args = parser.parse_args()
    main(**vars(args))
