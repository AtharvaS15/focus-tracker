#!/bin/bash
# Install or update Focus Tracker.app for this user:   bash scripts/install_app.sh [FOLDER]
#
# FOLDER is ~/Applications unless you name another one, such as /Applications. The first
# time, the history in this project's data/ folder is copied to
# ~/Library/Application Support/Focus Tracker. data/ itself is only read. An update replaces
# the app and nothing else.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd -P)
SOURCE="$ROOT/build.noindex/Focus Tracker.app"
TARGET="${1:-$HOME/Applications}"
OLD="${FOCUS_OLD_DATA:-$ROOT/data}"                 # tests use another folder
DATA="$HOME/Library/Application Support/Focus Tracker"
[ -d "$SOURCE" ] || { echo "Build the app first: bash scripts/build_app.sh"; exit 1; }
codesign --verify --deep --strict "$SOURCE"
APP="$TARGET/Focus Tracker.app"
if pgrep -qf "^$APP/Contents/MacOS/"; then echo "Focus Tracker is open. Quit it first."; exit 1; fi

mkdir -p "$TARGET"
NEW="$TARGET/.Focus Tracker.new.app"; PREVIOUS="$TARGET/.Focus Tracker.previous.app"
rm -rf "$NEW" "$PREVIOUS"
ditto "$SOURCE" "$NEW"
codesign --verify --deep --strict "$NEW"
[ ! -d "$APP" ] || mv "$APP" "$PREVIOUS"
mv "$NEW" "$APP" || { [ ! -d "$PREVIOUS" ] || mv "$PREVIOUS" "$APP"; exit 1; }
rm -rf "$PREVIOUS"
echo "Installed $APP"

if [ -f "$OLD/focus.sqlite3" ] && [ ! -f "$DATA/focus.sqlite3" ]; then
  echo "Copying your earlier history and preferences:"
  "$APP/Contents/MacOS/Focus Tracker" --import-data "$OLD" || {
    echo "The app is installed, but the earlier history was not copied. Try again with:"
    echo "  \"$APP/Contents/MacOS/Focus Tracker\" --import-data \"$OLD\""; exit 1; }
else
  echo "Your history in Application Support was left as it is."
fi
if [ -d "$ROOT/Focus Tracker.app" ]; then
  echo "Note: $ROOT/Focus Tracker.app is the old launcher. It still uses the old data folder."
  echo "Move it to the Trash so that Spotlight finds only the new app."
fi
echo "Open it with Spotlight or Finder: Focus Tracker"
