"""Write the app icon as .icns using only Qt and Apple's iconutil."""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

from focustracker.app import icon

app = QGuiApplication([])
with tempfile.TemporaryDirectory(suffix=".iconset") as folder:
    for size in (16, 32, 128, 256, 512):
        picture = icon().pixmap(512, 512).toImage()
        for scale, tail in ((1, ""), (2, "@2x")):
            n = min(1024, size * scale)
            picture.scaled(n, n, mode=Qt.TransformationMode.SmoothTransformation).save(
                f"{folder}/icon_{size}x{size}{tail}.png")
    subprocess.run(["iconutil", "-c", "icns", folder, "-o", sys.argv[1]], check=True)
