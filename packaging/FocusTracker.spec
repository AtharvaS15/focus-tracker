# PyInstaller recipe. Use scripts/build_app.sh, which prepares and checks everything.
import re
from pathlib import Path

root = Path(SPECPATH).parent
version = re.search(r'__version__ = "(.+)"', (root / "focustracker/__init__.py").read_text())[1]
mediapipe = Path(__import__("importlib.util").util.find_spec("mediapipe").origin).parent

a = Analysis(
    [str(root / "packaging/launcher.py")],
    pathex=[str(root)],
    # MediaPipe finds its library through the package mediapipe.tasks.c at run time.
    binaries=[(str(mediapipe / "tasks/c/libmediapipe.dylib"), "mediapipe/tasks/c")],
    datas=[(str(root / "models" / name), "models") for name in
           ("blaze_face_short_range.tflite", "face_landmarker.task", "efficientdet_lite0.tflite")]
          + [(str(root / "focustracker/ui/assets"), "focustracker/ui/assets"),
             (str(root / "build.noindex/LICENSES.txt"), ".")],
    hiddenimports=["mediapipe.tasks.c", "PySide6.QtSvg", "AVFoundation", "CoreAudio", "CoreMedia", "Quartz", "AppKit", "Foundation", "objc"],
    # matplotlib and the microphone library: see focustracker/vision.py. (CoreAudio above only has
    # the type definitions that the AVFoundation bridge cannot load without.)
    excludes=["matplotlib", "sounddevice", "_sounddevice_data", "PIL", "fontTools", "kiwisolver", "contourpy",
              "tkinter", "pytest", "_pytest", "pygments", "setuptools", "pip", "IPython",
              "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL", "PySide6.QtPdf"],
    noarchive=False,
)
# A touchscreen plugin nobody needs would bring Qt's network library with it.
unwanted = ("QtNetwork", "libqtuiotouch")
a.binaries = [x for x in a.binaries if not any(name in x[0] for name in unwanted)]
a.datas = [x for x in a.datas if not any(name in x[0] for name in unwanted)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="Focus Tracker", console=False, target_arch="arm64",
          upx=False, strip=False)
coll = COLLECT(exe, a.binaries, a.datas, name="Focus Tracker", upx=False, strip=False)
app = BUNDLE(
    coll,
    name="Focus Tracker.app",
    icon=str(root / "build.noindex/icon.icns"),
    bundle_identifier="local.focustracker",
    version=version,
    info_plist={
        "CFBundleName": "Focus Tracker",
        "CFBundleDisplayName": "Focus Tracker",
        "CFBundleVersion": version,
        "LSMinimumSystemVersion": "26.0",                 # what the bundled Python was built for
        "LSApplicationCategoryType": "public.app-category.productivity",
        "LSArchitecturePriority": ["arm64"],
        "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False,
        "NSSupportsAutomaticTermination": False,          # never end a session behind the user's back
        "NSSupportsSuddenTermination": False,
        "NSCameraUsageDescription": "Focus Tracker checks on this Mac whether you are at your desk or using a phone. "
                                    "Pictures are analysed in memory and never stored or sent.",
        "NSHumanReadableCopyright": "For personal use. Contains open-source components; see LICENSES.txt.",
    },
)
