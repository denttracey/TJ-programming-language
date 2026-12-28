#!/usr/bin/env python3
"""Regression for independent benchmark clocks and suspend/anomaly detection."""
from native_compilation_profile import external_elapsed, timing_check

assert external_elapsed('        4.38 real         3.77 user         0.12 sys\n', True) == 4.38
assert external_elapsed('        1067.31 real        4.0 user  0.1 sys\n', True) == 1067.31
assert external_elapsed('Elapsed (wall clock) time (h:mm:ss or m:ss): 1:02.23\n', False) == 62.23
assert external_elapsed('Elapsed (wall clock) time (h:mm:ss or m:ss): 1:01:02.23\n', False) == 3662.23
assert external_elapsed('not a timing log', False) is None
assert timing_check(4.38, 4.39, 4.38) == []
assert timing_check(0.004, 0.005, 0.0) == []
assert timing_check(8.17, 134.21, 134.21) == ['external_elapsed_mismatch', 'continuous_elapsed_mismatch']
assert timing_check(8.52, 8.52, 867.43) == ['external_elapsed_mismatch']
assert timing_check(4.0, -1, 4.0) == ['continuous_elapsed_mismatch']
assert timing_check(4.0, 4.0, None) == ['external_elapsed_mismatch']
print('R20 independent timing validation: PASS')
