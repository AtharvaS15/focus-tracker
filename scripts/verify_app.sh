#!/bin/bash
# Does the app work by itself?   bash scripts/verify_app.sh ["path/to/Focus Tracker.app"]
#
# Runs a copy in a throwaway home folder, forbidden to use the network, the camera, the
# microphone, this project folder or any installed Python. No personal data is involved.
# VERBOSE=1 prints every result; SHOTS=FOLDER keeps pictures of the window.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd -P)
APP=${1:-"$ROOT/build.noindex/Focus Tracker.app"}
[ -d "$APP" ] || { echo "There is no app at $APP"; exit 1; }
TMP=$(cd "$(mktemp -d "${TMPDIR:-/tmp}/focus tracker verify.XXXXXX")" && pwd -P)
trap 'rm -rf "$TMP"' EXIT
mkdir "$TMP/home" "$TMP/pictures" "$TMP/shots"
ditto "$APP" "$TMP/Focus Tracker.app"
cp "$ROOT"/tests/fixtures/*.jpg "$TMP/pictures/"
codesign --verify --deep --strict "$TMP/Focus Tracker.app"
PROFILE="(version 1)(allow default)(deny network*)(deny device-camera)(deny device-microphone)
(deny file-read* file-write* (subpath \"$ROOT\") (subpath \"/opt/homebrew\") (subpath \"/usr/local\")
 (subpath \"/Library/Frameworks/Python.framework\") (subpath \"$HOME/Library/Application Support/Focus Tracker\"))"
cd /
if ! env -i HOME="$TMP/home" TMPDIR="$TMP" PATH=/usr/bin:/bin LANG=en_US.UTF-8 ${QT_QPA_PLATFORM:+QT_QPA_PLATFORM="$QT_QPA_PLATFORM"} \
     sandbox-exec -p "$PROFILE" "$TMP/Focus Tracker.app/Contents/MacOS/Focus Tracker" --self-test "$TMP/pictures" "$TMP/shots" \
     > "$TMP/result.json" 2> "$TMP/errors.txt"; then
  echo "    FAILED:"; grep ': false' "$TMP/result.json" || tail -20 "$TMP/errors.txt"
  sed -n '/"details"/,$p' "$TMP/result.json"
  exit 1
fi
echo "    $(grep -c '^  ".*": true' "$TMP/result.json") checks passed without network, camera, project folder or Python"
[ -z "${SHOTS:-}" ] || cp "$TMP"/shots/*.png "$SHOTS/"
[ -z "${VERBOSE:-}" ] || cat "$TMP/result.json"
