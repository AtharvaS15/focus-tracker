#!/bin/bash
# Repeatable setup. Everything is installed inside this folder: .venv and models.
set -euo pipefail
cd "$(dirname "$0")"
[ "$(uname -s)" = Darwin ] || { echo "This app is for macOS."; exit 1; }

PYTHON=""
for v in 3.12; do
  for p in "python$v" "/opt/homebrew/bin/python$v" "/usr/local/bin/python$v" "/Library/Frameworks/Python.framework/Versions/$v/bin/python$v"; do
    if command -v "$p" >/dev/null 2>&1; then PYTHON=$(command -v "$p"); break 2; fi
  done
done
if [ -x .venv/bin/python ] && .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3,12))'; then
  echo "Using the existing .venv ($(.venv/bin/python -V))"
else
  [ -n "$PYTHON" ] || { echo "Python 3.12 is needed. Get it from python.org."; exit 1; }
  echo "Creating .venv with $PYTHON"
  if [ -e .venv ]; then echo "Existing .venv is incompatible. Move it aside or use a fresh checkout."; exit 1; fi
  "$PYTHON" -m venv .venv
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

echo "Done. Start with: bash run.sh. For a standalone app: bash scripts/build_app.sh"
