#!/usr/bin/env python3
"""Check every shipped TJ module, example, benchmark and model fixture.
Selfhost components are concatenated by generate.sh; check the generated
entry points instead of treating component fragments as standalone programs.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV = dict(os.environ, TJ_COMPILER_INTERNALS="1", TJ_PATH=".")
subprocess.run(["sh", "selfhost/build.sh"], env=ENV, check=True)
entries = sorted(p for directory in ("examples", "lib", "bench", "tests")
                 for p in Path(directory).rglob("*.tj"))
entries += [Path("selfhost") / name for name in (
    "compiler_driver.tj", "compiler_frontend.tj", "checker_smoke.tj",
    "llvm_smoke.tj", "string_methods_smoke.tj")]
failed = []
for compiler in sys.argv[1:] or ["./tjc", "./tjc-stage2-rebuilt"]:
    passed = 0
    for entry in entries:
        try:
            result = subprocess.run([compiler, "check", str(entry)], env=ENV,
                                    capture_output=True, text=True, timeout=300)
            if result.returncode != 0:
                failed.append((compiler, str(entry)))
                print(f"FAIL {compiler} {entry}: {result.stderr}{result.stdout}", flush=True)
            else:
                passed += 1
        except subprocess.TimeoutExpired:
            failed.append((compiler, str(entry)))
            print(f"TIMEOUT {compiler} {entry}", flush=True)
    print(f"{compiler}: {passed}/{len(entries)} source entry points passed", flush=True)
if failed:
    print(f"Source tree checks: FAIL ({len(failed)} failures)", file=sys.stderr)
    sys.exit(1)
print("Source tree checks: PASS")
