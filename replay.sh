#!/bin/bash
# Reads one JSON object from stdin, prints one JSON object. No camera, UI, network or history.
cd "$(dirname "$0")" || exit 1
PY=.venv/bin/python
[ -x "$PY" ] || PY=python3
exec "$PY" -m focustracker.replay
