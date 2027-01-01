#!/usr/bin/env python3
"""Cross-compiler strict-index, propagation, NUL text and builtin signature parity."""
import json,os,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT)
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
base['TJ_COMPILER_INTERNALS']='1'
def run(a,env=base,fail=False):
    p=subprocess.run([str(x) for x in a],env=env,capture_output=True,timeout=240)
    assert (p.returncode!=0)==fail,(a,p.returncode,p.stdout,p.stderr)
    return p
TEXT=r'''fn main():
    let s = "a\0猫\0z"
    println(len(s), ord(s[1]), s[2], s.find("\0"), s.count("\0"))
    println(s.encode().hex(), bytes.fromhex("6100e78cab007a").decode().encode().hex())
    println(s != "a", "a\0b" < "a\0c", s.startswith("a\0"), s.endswith("\0z"))
    let m: map[string]int = {"a\0b": 4, "a\0c": 5}
    println(m["a\0b"], m["a\0c"], mapHas(m,"a"))
    println(joinStrings(split(s,"\0"),"\0").encode().hex(), toUpper(s).encode().hex())
    println(f"{s}\0".encode().hex())
    println("\0x".encode().hex(), "\\0".encode().hex(), substr(s,1,2).encode().hex())
    print("N\0Z")
'''
TEXT_OUT=('5 0 猫 1 2\n6100e78cab007a 6100e78cab007a\ntrue true true true\n4 5 false\n6100e78cab007a 4100e78cab005a\n6100e78cab007a00\n0078 5c30 00e78cab\nN\0Z').encode()
ERRORS='''import "native/concurrency"
fn arrayRead(i: int) -> int:
    let a = []int{10, 20}
    let x: int = a[i]
    println("UNREACHABLE array")
    return x
fn mapRead() -> int:
    let m: map[int]int = {1: 10}
    let x: int = m[2]
    println("UNREACHABLE map")
    return x
fn nested(i: int) -> int:
    let x = arrayRead(i)
    println("UNREACHABLE nested")
    return x
fn writeBad():
    let a = []int{1}
    a[2] = 7
    println("UNREACHABLE write")
fn worker(i: int) -> int:
    return nested(i)
fn main():
    try:
        println(nested(-1))
        println("UNREACHABLE caller")
    catch err:
        println(toString(err))
    try:
        println(mapRead())
    catch err:
        println(toString(err))
    try:
        writeBad()
    catch err:
        println(toString(err))
    try:
        try:
            throw "inner"
        catch err:
            throw err
        println("UNREACHABLE handler")
    catch err:
        println(toString(err))
    try:
        let t = spawn(worker, 99)
        println(join(t))
    catch err:
        println(toString(err))
    println("done")
'''
ERROR_OUT=b'array index out of range\nmap key does not exist\narray index out of range\ninner\narray index out of range\ndone\n'
FILE=r'''import "native/filesystem"
import "native/network"
import "native/process"
fn main():
    let path = arg(0)
    let s = "A\0猫\0Z"
    writeFile(path,s)
    println(readFile(path).encode().hex())
    try:
        fileExists(path + "\0ignored")
        println("UNREACHABLE path")
    catch err:
        println(toString(err))
    try:
        getEnv("PATH\0ignored")
        println("UNREACHABLE env")
    catch err:
        println(toString(err))
    try:
        runProcess("echo", ["hello\0world"])
        println("UNREACHABLE process")
    catch err:
        println(toString(err))
    try:
        tcpConnect("localhost\0ignored", 1)
        println("UNREACHABLE socket")
    catch err:
        println(toString(err))
'''
FILE_OUT=b'4100e78cab005a\n'+b'embedded NUL in external text argument\n'*4
samples={'int':'1','float64':'1.5','[]float64':'[]float64{1.5}','string':'"x"','bool':'true','bytes':'bytes.fromhex("00")','bytearray':'bytearray(1)','any':'1','[]int':'[]int{1}','[]string':'[]string{"x"}','map[string]any':'map[string]any{"x": 1}'}
# map type literals are inferred, not a separate syntax; declare it once.
samples['map[string]any']='m'
samples['[]any']='[]any{1}'
samples['Task']='task'
samples['Error']='problem'
for x in ['bytes|bytearray','any|bytes','any|bytearray']:samples[x]=samples[x.split('|')[-1]]
rows=json.loads((ROOT/'runtime/builtins.json').read_text())
fixed=[r for r in rows if not r['polymorphic'] and not r.get('receiver')]
missing_samples=sorted({t for r in fixed for t in r['params']} - samples.keys())
assert not missing_samples, f"Missing fixed builtin argument samples: {', '.join(missing_samples)}"
with tempfile.TemporaryDirectory(prefix='tj-safety-') as td:
    d=Path(td);src=d/'case.tj';exe=d/'case';file=d/'text.bin'
    for c in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        # Run all fixed arity checks in one valid program, then independently reject each bad arity.
        prefix=('import "native/archive"\nimport "native/bittorrent"\nimport "native/gui"\nimport "native/sqlite"\nimport "native/ffi"\nimport "native/concurrency"\nimport "native/compression"\nimport "native/crypto"\nimport "native/filesystem"\nimport "native/math"\nimport "native/network"\nimport "native/process"\nimport "native/tls"\n'
                'fn worker(value: int) -> int:\n    return value\nfn signatures(problem: Error):\n'
                '    let m: map[string]any = {"x": 1, "y": "y"}\n'
                '    let task = spawn(worker, 1)\n')
        pos=prefix+''.join('    '+r['name']+'('+', '.join(samples[t] for t in r['params'])+')\n' for r in fixed)
        src.write_text(pos);run([c,'check',src]);count=0
        for r in fixed:
            args=[samples[t] for t in r['params']]+['1'];src.write_text(prefix+'    '+r['name']+'('+', '.join(args)+')\n');run([c,'check',src],fail=True);count+=1
            if r.get('strict') and r['params'] and 'any' not in r['params'][0].split('|'):
                args=[samples[t] for t in r['params']];args[0]='false' if r['params'][0]!='bool' else '123';src.write_text(prefix+'    '+r['name']+'('+', '.join(args)+')\n');run([c,'check',src],fail=True);count+=1
        for opt in ('-O0','-O3','-Os'):
            for code,want,argv in ((TEXT,TEXT_OUT,[]),(ERRORS,ERROR_OUT,[]),(FILE,FILE_OUT,[file])):
                src.write_text(code);run([c,'build',src,opt,'-o',exe])
                for gc in ('full','generational'):
                    env=dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')
                    got=run([exe,*argv],env).stdout;assert got==want,(c,opt,gc,got,want)
            assert file.read_bytes()==b'A\0\xe7\x8c\xab\0Z'
        if Path(c).name in ('tjc','tjc-safety0'):
            src.write_text(TEXT);assert run([c,'vm-run',src]).stdout==TEXT_OUT
        print(f'{c}: {len(fixed)} valid fixed builtins, {count} negative builtin cases, 18 native GC/profile executions PASS',flush=True)
