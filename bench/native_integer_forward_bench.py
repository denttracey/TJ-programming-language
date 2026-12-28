#!/usr/bin/env python3
"""Count emitted integer boxes and root stores on real TJ source files.

Counts describe static LLVM call sites, not runtime allocation counts.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("compiler", type=Path)
    p.add_argument("--source-tree", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--sources", nargs="+", default=["selfhost/compiler_driver.tj", "examples/btclient.tj"])
    p.add_argument("--report-json", type=Path, required=True)
    args = p.parse_args()
    root = args.source_tree.resolve()
    compiler = args.compiler.resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith("TJ_")}
    env.update(TJ_PATH=str(root), TJ_COMPILER_INTERNALS="1", TJ_COMPILER_BACKEND="strict",
               TJ_COMPILER_WORKERS="1", TJ_COMPILER_R25_GRAPH="1")
    rows = []
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory) / "output.ll"
        for source in args.sources:
            for mode in ("baseline", "forwarded"):
                settings = dict(env)
                if mode == "forwarded":
                    settings.update(TJ_COMPILER_INT_BOX_FORWARD="1", TJ_COMPILER_ROOT_ALIAS_ELISION="1")
                subprocess.run([compiler, "emit-ir", source, "-O3", "-o", out], cwd=root,
                               env=settings, check=True, capture_output=True, timeout=300)
                ir = out.read_text()
                rows.append(dict(source=source, mode=mode,
                    integer_box_calls=len(re.findall(r"call ptr @tj_int\(", ir)),
                    integer_unbox_calls=len(re.findall(r"call i64 @tj_unbox_int\(", ir)),
                    scalar_bytearray_calls=len(re.findall(r"call ptr @tj_bytearray_i64\(", ir)),
                    root_stores=len(re.findall(r"store ptr [^\n]*, ptr %sir\.root\.", ir)),
                    forwarded_boxes=ir.count("; TJ integer box forwarded"),
                    forwarded_widenings=ir.count("; TJ integer widening forwarded")))
    args.report_json.write_text(json.dumps(rows, indent=2) + "\n")
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
