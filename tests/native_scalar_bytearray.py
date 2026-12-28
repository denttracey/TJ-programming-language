#!/usr/bin/env python3
"""Compare checked bytearray size lowering with integer forwarding on and off."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("compilers", nargs="+", type=Path)
a = p.parse_args()
root = Path(__file__).resolve().parents[1]
base = {k: v for k, v in os.environ.items() if not k.startswith("TJ_")}
base.update(TJ_PATH=str(root), TJ_COMPILER_INTERNALS="1", TJ_COMPILER_BACKEND="strict")
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    src, ir, exe = tmp / "buffer.tj", tmp / "buffer.ll", tmp / "buffer"
    for compiler in a.compilers:
        compiler = compiler.resolve()
        for size in (0, 17, -1, 67108865):
            src.write_text(f"fn size(n:int)->int:\n    let b=bytearray(n)\n    return len(b)\n\nfn main():\n    println(size({size}))\n")
            results = []
            for forward in (False, True):
                env = dict(base)
                if forward:
                    env["TJ_COMPILER_INT_BOX_FORWARD"] = "1"
                subprocess.run([compiler, "emit-ir", src, "-O3", "-o", ir], env=env, check=True, capture_output=True)
                text = ir.read_text()
                if forward and "call ptr @tj_bytearray_i64(i64 " not in text:
                    raise SystemExit(f"{compiler}: scalar bytearray call missing")
                if not forward and "call ptr @tj_bytearray_i64(i64 " in text:
                    raise SystemExit(f"{compiler}: unexpected scalar bytearray call")
                subprocess.run([compiler, "build", src, "-O3", "-o", exe], env=env, check=True, capture_output=True)
                r = subprocess.run([exe], capture_output=True)
                results.append((r.returncode, r.stdout, r.stderr))
            if results[0] != results[1]:
                raise SystemExit(f"{compiler}: mismatch for size {size}: {results!r}")
            if size >= 0 and size <= 67108864:
                if results[0][0] != 0 or results[0][1].strip() != str(size).encode():
                    raise SystemExit(f"{compiler}: invalid result for size {size}: {results[0]!r}")
            elif results[0][0] == 0:
                raise SystemExit(f"{compiler}: invalid size {size} unexpectedly succeeded")
        print(f"{compiler}: scalar bytearray 4/4 PASS")
