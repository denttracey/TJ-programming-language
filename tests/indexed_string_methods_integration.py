"""Regression for inferred split results and chained indexed string methods."""
import os, pathlib, subprocess, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = '''fn main():
    let parts = split("123 abc", " ")
    println(parts[0].isdigit(), parts[1].isalpha())
    println(split(" AbC,123", ",")[0].strip().lower(), parts[0].startswith("12"))
    println(parts[1].isdigit(), parts[1].find("b"))
'''
for compiler in sys.argv[1:]:
    compiler = str(pathlib.Path(compiler).resolve())
    with tempfile.TemporaryDirectory() as tmp:
        source = pathlib.Path(tmp)/'test.tj'
        target = pathlib.Path(tmp)/'test'
        source.write_text(SOURCE)
        env = dict(os.environ,TJ_PATH=str(ROOT),TJ_RUNTIME=str(ROOT/'runtime/tj_runtime.c'))
        subprocess.run([compiler,'build',str(source),'-o',str(target)],cwd=ROOT,env=env,check=True,timeout=180)
        result=subprocess.run([str(target)],env=dict(env,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='1'),capture_output=True,text=True,check=True,timeout=30)
        assert result.stdout.strip() == 'true true\nabc true\nfalse 1',result
        print(compiler+': indexed and chained string methods: PASS',flush=True)
