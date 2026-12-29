#!/bin/bash
# Build the standalone Focus Tracker.app:   bash scripts/build_app.sh
#
# The result is build.noindex/Focus Tracker.app (Spotlight skips folders named .noindex, so
# only the installed copy shows up there). Needs the network only the first time, to fetch
# pinned packages into build.noindex/venv. Never touches data/ or an installed app.
# To sign with a certificate of your own: FOCUS_SIGN_IDENTITY="its name" bash scripts/build_app.sh
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(uname -sm)" = "Darwin arm64" ] || { echo "This builds on a Mac with Apple silicon."; exit 1; }
OUT=build.noindex; VENV=$OUT/venv; PY=$VENV/bin/python; APP="$OUT/Focus Tracker.app"
export PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
mkdir -p "$OUT"

echo "1/6 Build environment"
if ! [ -x "$PY" ]; then
  PYTHON=""
  for p in /opt/homebrew/bin/python3.12 python3.12; do command -v "$p" >/dev/null && { PYTHON=$(command -v "$p"); break; }; done
  [ -n "$PYTHON" ] || { echo "Python 3.12 is needed to build (not to run the app)."; exit 1; }
  "$PYTHON" -m venv "$VENV"
fi
want=$(cat requirements.txt packaging/requirements-build.txt | shasum | cut -c1-40)
if [ "$(cat "$VENV/installed" 2>/dev/null)" != "$want" ]; then
  "$PY" -m pip install --quiet --only-binary=:all: -r requirements.txt -r packaging/requirements-build.txt
  echo "$want" > "$VENV/installed"
fi

echo "2/6 Models and library checks"
while IFS=$'\t' read -r name sum _; do
  echo "$sum  models/$name" | shasum -a 256 -c --status || { echo "models/$name is missing or changed. Run bash setup.sh."; exit 1; }
done < scripts/models.tsv
"$PY" scripts/check.py 2>/dev/null

echo "3/6 Icon and licenses"
QT_QPA_PLATFORM=offscreen "$PY" scripts/make_icon.py "$OUT/icon.icns" 2>/dev/null
"$PY" - > "$OUT/LICENSES.txt" <<'P'
from importlib import metadata
used = ["mediapipe", "opencv-contrib-python", "numpy", "PySide6_Essentials", "shiboken6", "absl-py", "flatbuffers",
        "pyobjc-core", "pyobjc-framework-Cocoa", "pyobjc-framework-AVFoundation", "pyobjc-framework-CoreMedia",
        "pyobjc-framework-Quartz", "pyinstaller"]
print("Focus Tracker contains these components. Qt (PySide6) is used under the LGPL v3; its libraries are\n"
      "separate files in Contents/Frameworks and can be replaced. The models are Apache 2.0, by Google.\n")
for name in used:
    d = metadata.distribution(name)
    print("=" * 90, f"\n{d.metadata['Name']} {d.version}: {d.metadata.get('License-Expression') or (d.metadata.get('License') or 'see below').splitlines()[0]}\n")
    for f in d.files or []:
        if ".dist-info" in str(f) and any(w in f.name.upper() for w in ("LICENSE", "COPYING", "NOTICE")):
            print(f.locate().read_text(errors="replace").strip(), "\n")
P

echo "4/6 Bundle"
"$PY" -m PyInstaller --noconfirm --clean --log-level ERROR --workpath "$OUT/work" --distpath "$OUT" packaging/FocusTracker.spec
rm -rf "$OUT/Focus Tracker"                     # the same files outside a bundle

echo "5/6 Signature"
SIGN="${FOCUS_SIGN_IDENTITY:-}"
[ -n "$SIGN" ] || SIGN=$(security find-identity -v -p codesigning | sed -n 's/^ *1) [0-9A-F]* "\(.*\)"$/\1/p')
[ -n "$SIGN" ] || SIGN=-
opts=(--force --options runtime --timestamp=none --sign "$SIGN")
# From the inside out: single libraries, then frameworks, then the app with its entitlements.
find "$APP/Contents" -type f \( -name '*.so' -o -name '*.dylib' \) -print0 | xargs -0 codesign "${opts[@]}" 2>/dev/null
find "$APP/Contents/Frameworks" -type d -name '*.framework' -prune -print0 | xargs -0 -n1 codesign "${opts[@]}" 2>/dev/null
codesign "${opts[@]}" --entitlements packaging/entitlements.plist "$APP" 2>/dev/null
codesign --verify --deep --strict "$APP"
[ "$SIGN" = - ] && echo "    signed locally, without a certificate" || echo "    signed as $SIGN"

echo "6/6 Checking the finished app away from this folder"
bash scripts/verify_app.sh "$APP"
echo "Done: $PWD/$APP ($(du -sh "$APP" | cut -f1 | tr -d ' '))"
echo "Install it with: bash scripts/install_app.sh"
