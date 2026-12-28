#!/usr/bin/env python3
"""Instrument direct tj_int LLVM call sites in a disposable serial compiler.
Counts misses using the R2/R3 cache rules; excludes indirect runtime boxing.
Never compare instrumented wall time with production compilation timings.
"""
import argparse, collections, hashlib, json, os, pathlib, re, subprocess, tempfile
P=pathlib.Path
ROOT=P(__file__).resolve().parents[1]
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('compiler_ir',type=P);ap.add_argument('--runtime-tree',type=P,default=ROOT)
    ap.add_argument('--source-tree',type=P,required=True);ap.add_argument('--report-json',type=P,required=True)
    a=ap.parse_args();rt=a.runtime_tree.resolve(strict=True);src=a.source_tree.resolve(strict=True);ir=a.compiler_ir.resolve(strict=True);report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True)
    calls=re.compile(r'call ptr @tj_int\(i64 ([^)]*)\)');fn='';sites=[];lines=[]
    for lineno,line in enumerate(ir.read_text().splitlines(True),1):
        if line.startswith('define '):fn=re.search(r'@([^ (]+)',line)[1]
        def instrument(m):
            i=len(sites);sites.append({'function':fn,'llvm_line':lineno,'instruction':line.strip()});return f'call ptr @tj_profile_int(i64 {m[1]}, i64 {i})'
        lines.append(calls.sub(instrument,line))
    if not sites:raise SystemExit('no direct integer calls found')
    n=len(sites)
    c=f'''
/* Temporary diagnostic wrapper; worker admission is forced serial. */
static _Atomic unsigned long long calls[{n}], misses[{n}];
static pthread_once_t profile_once=PTHREAD_ONCE_INIT;
static void report_int_calls(void) {{
    for (unsigned i=0;i<{n};i++) if(calls[i]) fprintf(stderr,"TJ integer site %u calls=%llu misses=%llu\\n",i,(unsigned long long)calls[i],(unsigned long long)misses[i]);
}}
static void profile_init(void) {{ atexit(report_int_calls); }}
V *tj_profile_int(long long x,long long site) {{
    pthread_once(&profile_once,profile_init);
    if(site<0 || site>={n}) abort();
    V *cached=NULL;
    if(tj_compiler_cache_enabled) {{
        if(x>=0 && (uint64_t)x<TJ_COMPILER_DENSE_INT_CACHE) cached=tj_compiler_dense_int_cache[x];
        else {{uint64_t u=(uint64_t)x; cached=tj_compiler_int_cache[(u^(u>>12)^(u>>32))&(TJ_COMPILER_INT_CACHE-1)];}}
    }}
    atomic_fetch_add_explicit(&calls[site],1,memory_order_relaxed);
    if(!cached || cached->x.i!=x) atomic_fetch_add_explicit(&misses[site],1,memory_order_relaxed);
    return tj_int(x);
}}
'''
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')};env.update(TJ_PATH=str(src),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_WORKERS='1',TJ_GC_MODE='full',TJ_ALLOC_SITE_PROFILE='1')
    with tempfile.TemporaryDirectory(prefix='tj-box-profile-') as td:
        d=P(td);instrumented=d/'compiler.ll';runtime=d/'runtime.c';exe=d/'compiler';out=d/'emission.ll'
        instrumented.write_text(''.join(lines)+'\ndeclare ptr @tj_profile_int(i64, i64)\n');runtime.write_text((rt/'runtime/tj_runtime.c').read_text()+c)
        subprocess.run(['sh',str(rt/'dist/scripts/link-native.sh'),str(runtime),str(instrumented),str(exe),'-O3'],cwd=rt,env=env,check=True,timeout=300)
        p=subprocess.run([str(exe),'emit-ir',str(src/'selfhost/compiler_driver.tj'),'-O3','-o',str(out)],cwd=src,env=env,capture_output=True,text=True,timeout=300)
        log=p.stdout+p.stderr;group=collections.defaultdict(lambda:[0,0]);hot=[]
        for i,cc,mm in re.findall(r'TJ integer site (\d+) calls=(\d+) misses=(\d+)',log):
            item=dict(sites[int(i)],calls=int(cc),misses=int(mm));hot.append(item);group[item['function']][0]+=item['calls'];group[item['function']][1]+=item['misses']
        total=re.search(r'TJ alloc site total requests=(\d+) bytes=(\d+)',log)
        result={'compiler_ir_sha256':sha(ir),'source_sha256':sha(src/'selfhost/compiler_driver.tj'),'emission_sha256':sha(out) if out.exists() else None,'exit':p.returncode,'direct_calls':sum(x['calls'] for x in hot),'direct_misses':sum(x['misses'] for x in hot),'allocation_requests':int(total[1]) if total else None,'by_function':sorted([{'function':k,'calls':v[0],'misses':v[1]} for k,v in group.items()],key=lambda x:-x['misses']),'sites':sorted(hot,key=lambda x:-x['misses']),'limitations':'Direct tj_int calls only. No indirect runtime call attribution. Serial compiler only.'}
        report.write_text(json.dumps(result,indent=2)+'\n');report.with_suffix('.log').write_text(log);print(json.dumps({k:v for k,v in result.items() if k not in ('sites','by_function')},indent=2));print(*result['by_function'][:10],sep='\n')
        return 0 if p.returncode==0 and hot and total else 1
if __name__=='__main__':raise SystemExit(main())
