"""Turns the public-domain portrait into controlled test pictures: its own face mesh is
rotated by a known angle, or its jaw lowered, and drawn again. This checks signs, scale
and range of the measurements. It is not a substitute for a real person on a webcam."""
import cv2
import numpy as np

from focustracker import paths


class PoseRenderer:
    W, H = 1280, 720

    def __init__(self, detector):
        photo = cv2.imread(str(paths.ROOT / "tests" / "fixtures" / "face.jpg"))
        face = cv2.resize(photo[0:288, 80:370], None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
        self.src = np.full((self.H, self.W, 3), 90, np.uint8)
        self.src[:720, 280:1005] = face
        image = detector._mp.Image(image_format=detector._mp.ImageFormat.SRGB,
                                   data=cv2.cvtColor(self.src, cv2.COLOR_BGR2RGB))
        detector._stamp += 1000
        points = detector._mesh.detect_for_video(image, detector._stamp).face_landmarks[0]
        self.P = np.array([[p.x * self.W, p.y * self.H, p.z * self.W] for p in points][:468])
        plane, index = cv2.Subdiv2D((0, 0, self.W, self.H)), {}
        for i, (x, y) in enumerate(self.P[:, :2]):
            index[(round(float(x), 2), round(float(y), 2))] = i
            plane.insert((float(x), float(y)))
        found = [[index.get((round(float(t[j]), 2), round(float(t[j + 1]), 2))) for j in (0, 2, 4)]
                 for t in plane.getTriangleList()]
        self.T = [t for t in found if None not in t]
        self.background = cv2.GaussianBlur(self.src, (0, 0), 25)
        self.centre = self.P.mean(0)
        self.centre[2] = self.P[:, 2].max() + 60

    def draw(self, down=0, yaw=0, jaw=0.0):
        P, Q = self.P, self.P.copy()
        if jaw:
            mouth = (P[13, 1] + P[14, 1]) / 2
            size = P[152, 1] - mouth
            Q[:, 1] += (jaw * size * np.clip((P[:, 1] - mouth) / (P[14, 1] - P[13, 1] + 4), 0, 1)
                        * np.exp(-((P[:, 0] - P[13, 0]) / (1.2 * size)) ** 2))
        a, c = np.radians(down), np.radians(yaw)
        # Image axes: x right, y down, z away from the camera.
        tilt = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
        turn = np.array([[np.cos(c), 0, -np.sin(c)], [0, 1, 0], [np.sin(c), 0, np.cos(c)]])
        V, out = (Q - self.centre) @ (turn @ tilt).T + self.centre, self.background.copy()
        for t in sorted(self.T, key=lambda t: -V[t, 2].mean()):
            s, d = P[t, :2].astype(np.float32), V[t, :2].astype(np.float32)
            if _area(d) * _area(s) <= 0:
                continue                      # faces away
            x, y, w, h = cv2.boundingRect(d)
            x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, self.W), min(y + h, self.H)
            if x1 <= x0 or y1 <= y0:
                continue
            warp = cv2.getAffineTransform(s, d - np.float32([x0, y0]))
            mask = np.zeros((y1 - y0, x1 - x0), np.uint8)
            cv2.fillConvexPoly(mask, np.round(d - [x0, y0]).astype(np.int32), 255)
            mask = cv2.dilate(mask, np.ones((3, 3), np.uint8)) > 0
            out[y0:y1, x0:x1][mask] = cv2.warpAffine(self.src, warp, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                                                     borderMode=cv2.BORDER_REFLECT)[mask]
        return out


def _area(p):
    a, b = p[1] - p[0], p[2] - p[0]
    return a[0] * b[1] - a[1] * b[0]
