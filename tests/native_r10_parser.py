#!/usr/bin/env python3
"""Numeric parser cursor / token handle tests (IR, execution and diagnostics)."""
import argparse, hashlib, json, os, pathlib, re, subprocess, tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('compilers',nargs='+',type=pathlib.Path);p.add_argument('--report-json',type=pathlib.Path)
a=p.parse_args();env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_') or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")}
env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
rows=[]
def run(args,flags=None):
    return subprocess.run([str(x) for x in args],cwd=ROOT,env=dict(env,**(flags or {})),capture_output=True,timeout=240)
def check(r):
    assert r.returncode==0,(r.args,r.returncode,r.stdout[-4000:],r.stderr[-4000:]);return r
with tempfile.TemporaryDirectory(prefix='tj-r10-parser-') as tmp:
    d=pathlib.Path(tmp);ll=d/'program.ll';exe=d/'program';plain=d/'plain.tj';unicode=d/'unicode.tj';large=d/'large.tj';bad=d/'bad.tj';eof=d/'eof.tj'
    plain.write_text('''fn main():
    let a=[]int{2,3,4}
    println((a[0]+a[1])*a[2])
''')
    unicode.write_text('''fn main():
    let a=[]int{2,3,4}
    let v=(a[0]+a[1])*a[2]
    println(f"λ {v}")
''')
    # Cross the dense integer cache boundary (and force lookahead and rewind).
    large.write_text('fn main():\n    var x=0\n'+''.join('    x+=([]int{1,2})[0]\n' for _ in range(650))+'    println(x)\n')
    bad.write_text('fn main():\n    let a=[]int{1,2\n')
    eof.write_text('fn main():\n    let a=(1+\n')
    modes=[('objects',{'TJ_COMPILER_PACKED_LEX':'0','TJ_COMPILER_PACKED_TOKENS':'0'}),('packed-tokens',{'TJ_COMPILER_PACKED_LEX':'0','TJ_COMPILER_PACKED_TOKENS':'1'}),('packed-lexer',{'TJ_COMPILER_PACKED_LEX':'1','TJ_COMPILER_PACKED_TOKENS':'1'})]
    for c in a.compilers:
        c=c.resolve(strict=True)
        for src,expected in [(plain,b'20'),(unicode,'λ 20'.encode()),(large,b'650'),(ROOT/'examples/architecture_v_generics_test.tj',b'42 9 yes ok')]:
            ref=None
            for mode,flags in modes:
                check(run([c,'emit-ir',src,'-O3','-o',ll],flags));h=hashlib.sha256(ll.read_bytes()).hexdigest();assert ref is None or h==ref,(c,src,mode,'IR mismatch');ref=h
                rows.append(dict(compiler=str(c),fixture=src.name,mode=mode,ir_sha256=h))
            # All three modes produce the same IR. Execute the packed-mode binary
            # under both collectors; do not count unexecuted modes as executions.
            check(run([c,'build',src,'-O3','-o',exe],modes[-1][1]))
            for gc in ('full','generational'):
                got=check(run([exe],{'TJ_GC_MODE':gc,'TJ_GC_STRESS_EVERY':'1'})).stdout.strip();assert got==expected,(c,src,gc,got,expected)
                rows.append(dict(compiler=str(c),fixture=src.name,gc=gc,output=got.decode()))
        for src in (bad,eof):
            reference=None
            for mode,flags in modes:
                r=run([c,'check',src],flags);assert r.returncode==1 and r.stderr,(c,src,mode,r.returncode,r.stderr)
                assert reference is None or r.stderr==reference,(c,src,mode,r.stderr,reference);reference=r.stderr
                rows.append(dict(compiler=str(c),fixture=src.name,mode=mode,diagnostic=r.stderr.decode()))
        print(f'{c}: 12 parser IR emissions, 8 GC executions, 6 diagnostic checks PASS',flush=True)
    ir=pathlib.Path(a.compilers[-1]).resolve().parent/'rebuilt.ll'
    if ir.is_file():
        text=ir.read_text()
        for name in ('parserCursor','parserPeekIndex','takeIndex','needIndex','parsePrefix','parseExpression'):
            m=re.search(r'^define i64 @tj_fn_'+name+r'\([^\n]*\n.*?^}',text,re.M|re.S)
            assert m and 'call ptr @tj_int(' not in m[0],name
        assert 'call i64 @tj_compiler_packed_get_raw_i64' in re.search(r'^define i64 @tj_fn_parserCursor\([^\n]*\n.*?^}',text,re.M|re.S)[0]
        assert 'call ptr @tj_compiler_packed_set_raw' in re.search(r'^define [^\n]*@tj_fn_parserAdvance\([^\n]*\n.*?^}',text,re.M|re.S)[0]
        print('R10 parser native cursor and result ABI: PASS',flush=True)
if a.report_json:a.report_json.write_text(json.dumps({'pass':True,'rows':rows},indent=2)+'\n')
