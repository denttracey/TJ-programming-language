#!/bin/sh
# Development qualification, never a release certificate.
set -eu
cd "$(dirname "$0")/../.."
export TJ_BUILD_SCRIPTS_ROOT="$PWD"
root=$PWD
out=${1:-$root/verification/strict-cfg}
mkdir -p "$out"
out=$(cd "$out" && pwd)
# Ordinary Go unit tests deliberately exercise reference and strict modes;
# inherited strict flags must not turn their reference checks into failures.
python3 - "$out/go-test.log" <<'PYTEST'
import os, subprocess, sys
with open(sys.argv[1], 'w') as log:
    subprocess.run(['go', 'test', './...'], env={k:v for k,v in os.environ.items() if not k.startswith('TJ_')}, stdout=log, stderr=subprocess.STDOUT, check=True)
PYTEST
export TJ_PATH=$root
export TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_WORKERS=1 TJ_COMPILER_FINAL_TRACE=1
# Fail closed and keep all generated compilers outside the normal root paths.
python3 scripts/bootstrap/amalgamate-runtime.py --check
cmp runtime/tj_runtime.c internal/tj/tj_runtime.c.txt
sh selfhost/build.sh
go build -o "$out/tjc-stage0" ./cmd/tjc
"$out/tjc-stage0" build selfhost/compiler_driver.tj -O3 -o "$out/tjc-stage1" > "$out/stage1.log" 2>&1
"$out/tjc-stage1" emit-ir selfhost/compiler_driver.tj -O3 -o "$out/stage2.ll" > "$out/stage2-emit.log" 2>&1
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$out/stage2.ll" "$out/tjc-stage2" -O3 > "$out/stage2-link.log" 2>&1
"$out/tjc-stage2" emit-ir selfhost/compiler_driver.tj -O3 -o "$out/rebuilt.ll" > "$out/rebuilt-emit.log" 2>&1
cmp "$out/stage2.ll" "$out/rebuilt.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$out/rebuilt.ll" "$out/tjc-stage2-rebuilt" -O3 > "$out/rebuilt-link.log" 2>&1
sh scripts/bootstrap/compare-binaries.sh "$out/tjc-stage2" "$out/tjc-stage2-rebuilt"
printf '%s\n' 'STRICT SELFHOST: PASS' > "$out/bootstrap-status.txt"
# Both diagnostics are useful, even when either test remains blocked.
coverage=0
focused=0
dispatch=0
selfchecks=0
integrations=0
python3 tests/native_strict_coverage.py "$out/tjc-stage0" "$out/tjc-stage2-rebuilt" --expected-count 267 --jobs "${TJ_STRICT_JOBS:-2}" --report-json "$out/strict-coverage.json" > "$out/strict-coverage.log" 2>&1 || coverage=$?
python3 tests/native_strict_cfg_regression.py "$out/tjc-stage0" "$out/tjc-stage2-rebuilt" --report-json "$out/strict-cfg.json" > "$out/strict-cfg.log" 2>&1 || focused=$?
python3 tests/native_strict_dispatch.py "$out/tjc-stage0" "$out/tjc-stage2-rebuilt" --jobs "${TJ_STRICT_JOBS:-2}" --report-json "$out/strict-dispatch.json" > "$out/strict-dispatch.log" 2>&1 || dispatch=$?
python3 tests/native_strict_selfchecks.py "$out/tjc-stage0" "$out/tjc-stage2-rebuilt" --jobs "${TJ_STRICT_JOBS:-2}" --report-json "$out/strict-selfchecks.json" > "$out/strict-selfchecks.log" 2>&1 || selfchecks=$?
python3 tests/native_strict_integrations.py "$out/tjc-stage0" "$out/tjc-stage2-rebuilt" --report-json "$out/strict-integrations.json" > "$out/strict-integrations.log" 2>&1 || integrations=$?
cat "$out/strict-coverage.log" "$out/strict-cfg.log" "$out/strict-dispatch.log" "$out/strict-selfchecks.log" "$out/strict-integrations.log"
printf 'coverage_exit=%s focused_exit=%s dispatch_exit=%s selfchecks_exit=%s integrations_exit=%s\n' "$coverage" "$focused" "$dispatch" "$selfchecks" "$integrations" > "$out/status.txt"
printf '%s\n' "Reports: $out"
if [ "$coverage" -ne 0 ] || [ "$focused" -ne 0 ] || [ "$dispatch" -ne 0 ] || [ "$selfchecks" -ne 0 ] || [ "$integrations" -ne 0 ]; then
    echo 'STRICT DEVELOPMENT GATE: BLOCKED'
    exit 1
fi
# Focused regressions never substitute for full execution qualification.
echo 'STRICT DEVELOPMENT GATE: emission and selected execution suites PASS; full release execution gate remains separate'
