#!/bin/bash
# All tests, in three parallel parts. No camera, no network, disposable data.
cd "$(dirname "$0")" || exit 1
run() { .venv/bin/python -m pytest -q -p no:cacheprovider "$@"; }
run tests/test_engine.py tests/test_records.py tests/test_cues.py & a=$!
run tests/test_vision.py & b=$!
run tests/test_ui.py & c=$!
code=0; wait $a || code=1; wait $b || code=1; wait $c || code=1
[ $code = 0 ] && echo "All tests passed." || echo "Some tests FAILED."
exit $code
