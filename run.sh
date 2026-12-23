#!/bin/bash
# Starts Focus Tracker offline. "bash run.sh --demo" shows simulated data in a throwaway folder.
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || { echo "Run bash setup.sh first."; exit 1; }
exec .venv/bin/python -m focustracker.app "$@"
