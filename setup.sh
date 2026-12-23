#!/bin/bash
# Repeatable setup. Everything is installed inside this folder: .venv, models, the app launcher.
set -euo pipefail
cd "$(dirname "$0")"
[ "$(uname -s)" = Darwin ] || { echo "This app is for macOS."; exit 1; }

PYTHON=""
for v in 3.11 3.12 3.13; do
  for p in "python$v" "/opt/homebrew/bin/python$v" "/usr/local/bin/python$v" "/Library/Frameworks/Python.framework/Versions/$v/bin/python$v"; do
    if command -v "$p" >/dev/null 2>&1; then PYTHON=$(command -v "$p"); break 2; fi
  done
done
if [ -x .venv/bin/python ] && .venv/bin/python -c 'import sys; sys.exit(not (3,11) <= sys.version_info[:2] <= (3,13))'; then
  echo "Using the existing .venv ($(.venv/bin/python -V))"
else
  [ -n "$PYTHON" ] || { echo "Python 3.11, 3.12 or 3.13 is needed. Get it from python.org."; exit 1; }
  echo "Creating .venv with $PYTHON"
  "$PYTHON" -m venv --clear .venv
fi
echo "Installing pinned packages"
.venv/bin/python -m pip install --quiet --disable-pip-version-check --only-binary=:all: -r requirements.txt

mkdir -p models
while IFS=$'\t' read -r name sum url; do
  if [ -f "models/$name" ] && echo "$sum  models/$name" | shasum -a 256 -c --status; then
    echo "Model ready: $name"
  else
    echo "Downloading $name"
    curl --fail --silent --show-error --location --retry 3 -o "models/$name.part" "$url"
    echo "$sum  models/$name.part" | shasum -a 256 -c --status || { rm -f "models/$name.part"; echo "Checksum mismatch: $name"; exit 1; }
    mv "models/$name.part" "models/$name"
  fi
done < scripts/models.tsv
GLOG_minloglevel=2 .venv/bin/python scripts/check.py 2> >(grep -vE '^(I0|W0|INFO|WARNING)' >&2)

# Optional double-click launcher. It points at this folder, so rerun setup.sh after moving it.
if command -v clang >/dev/null 2>&1 && xcode-select -p >/dev/null 2>&1; then
  APP="Focus Tracker.app/Contents"
  mkdir -p "$APP/MacOS" "$APP/Resources"
  cat > "$APP/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>launcher</string>
<key>CFBundleIdentifier</key><string>local.focustracker.$(printf %s "$PWD" | shasum | cut -c1-8)</string>
<key>CFBundleName</key><string>Focus Tracker</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0.0</string>
<key>CFBundleIconFile</key><string>icon</string>
<key>LSUIElement</key><true/>
<key>NSCameraUsageDescription</key><string>Focus Tracker checks on this Mac whether your face or a phone is visible. Pictures are never stored or sent.</string>
</dict></plist>
P
  clang -O2 -Wall -DPROJECT="\"$PWD\"" -o "$APP/MacOS/launcher" scripts/launcher.c
  QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/make_icon.py "$APP/Resources/icon.icns"
  codesign --force --sign - "Focus Tracker.app" 2>/dev/null
  echo "Built Focus Tracker.app"
else
  echo "No compiler found, so Focus Tracker.app was skipped. Use bash run.sh."
fi
echo "Done. Start with: bash run.sh"
