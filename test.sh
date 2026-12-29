#!/bin/bash
# All tests, in eleven parallel parts. No camera, no network, disposable data.
cd "$(dirname "$0")" || exit 1
run() { .venv/bin/python -m pytest -q -p no:cacheprovider "$@"; }
run tests/test_engine.py tests/test_records.py tests/test_cues.py tests/test_time_trust.py & a=$!
run tests/test_vision.py & b=$!
run tests/test_ui.py & c=$!
run tests/test_reliability.py -k "not h4" & d=$!
run tests/test_reliability.py -k h4 & e=$!
run tests/test_behavior.py & f=$!
run tests/test_behavior_ui.py & g=$!
run tests/test_audit_fixes.py & h=$!
# Give the timer room to open its preview without moving the window.
TEST_QPA="${TEST_QPA:-offscreen:configfile=$PWD/tests/fixtures/display.json}" \
  run tests/test_optimizations.py tests/test_redesign.py -k "not clipped" & i=$!
run tests/test_redesign.py -k clipped & j=$!
run tests/test_packaging.py & k=$!
code=0; wait $a || code=1; wait $b || code=1; wait $c || code=1; wait $d || code=1; wait $e || code=1; wait $f || code=1; wait $g || code=1; wait $h || code=1; wait $i || code=1; wait $j || code=1; wait $k || code=1
[ $code = 0 ] && echo "All tests passed." || echo "Some tests FAILED."
exit $code
