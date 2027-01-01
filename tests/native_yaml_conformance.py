#!/usr/bin/env python3
"""YAML 1.2 JSON-projection audit, not an event/representation-graph conformance certificate.
Optional --suite points at a pinned yaml-test-suite data release.
"""
import argparse, json, subprocess, tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, ROOT

PROBE = '''import "native/filesystem"
import "lib/yaml"
import "lib/json"
fn main():
    var docs:[]json::Document=[]json::Document{}
    try:
        docs=yaml::safe_load_all(readBytes(args()[0]))
    catch err:string:
        println("YAML-REJECT")
        return
    println("YAML-OK")
    println(json::array(docs).source.decode())
    try:
        let round=yaml::safe_load_all(yaml::safe_dump_all(docs))
        println(json::array(round).source.decode())
    catch err:string:
        println("YAML-EMIT-ERROR")
'''

# Independent small regression corpus, intentionally not described as upstream tests.
BUILTIN = [
    ('empty', b'# no documents\n', []),
    ('stream', b'--- 1\n---\n--- [true, null]\n...\n', [1, None, [True, None]]),
    ('suffixes', b'one\n...\n...\n--- two\n', ['one','two']),
    ('directive', b'%YAML 1.2\n---\na: 0o17\n...\n%YAML 1.1\n---\nb: on\n', [{'a':15},{'b':'on'}]),
    ('flow', b'a: [\n  1, # comment\n  {b: 2},\n  3\n]\n', [{'a':[1,{'b':2},3]}]),
    ('block', b'--- |\nfirst\nsecond\n...\n', ['first\nsecond\n']),
    ('tags', b'--- [!!str "a,b", !!int 0xFF, !!float 2, !!bool false, !!null ~]\n', [['a,b',255,2.0,False,None]]),
    ('tag-uri', b'--- !<tag:yaml.org,2002:str> true\n', ['true']),
    ('collection-tags', b'a: !!seq\n  - 1\n  - 2\nb: !!map {x: 3}\n', [{'a':[1,2],'b':{'x':3}}]),
    ('standalone-string-tag', b'a: !!str\n  123\nb: !!str\n  true\n', [{'a':'123','b':'true'}]),
    ('standalone-string-tag-collection', b'a: !!str\n  [1]\n', None),
    ('tag-anchor-order', b'--- !!str\n&a\n123\n--- !!str &b\ntrue\n', ['123','true']),
    ('tagged-block-string', b'a: !!str |\n  x\n', [{'a':'x\n'}]),
    ('core-handle', b'%TAG !core! tag:yaml.org,2002:\n--- !core!str 123\n', ['123']),
    ('handle-isolation', b'%TAG !core! tag:yaml.org,2002:\n--- !core!str 123\n--- !core!str 456\n', None),
    ('redefined-core-handle', b'%TAG !! tag:example.com,2002:\n--- !!int 1\n', None),
    ('aliases', b'--- &a [1, 2]\n--- &a 3\n', [[1,2],3]),
    ('alias-isolation', b'--- &a 1\n--- *a\n', None),
    ('invalid-tag', b'a: !!bool yes\n', None),
    ('invalid-tag-type', b'a: !!seq {}\n', None),
    ('application-tag', b'a: !application [1]\n', None),
    ('duplicate-key', b'a: 1\na: 2\n', None),
    ('invalid-flow', b'a: [\n  1, 2\n---\n', None),
    ('invalid-marker', b'--- 1\n... garbage\n', None),
    ('invalid-utf8', b'a: \xff\n', None),
]


def parse_json_stream(text):
    decoder=json.JSONDecoder()
    docs=[];i=0
    while i<len(text):
        while i<len(text) and text[i].isspace():i+=1
        if i==len(text):break
        value,i=decoder.raw_decode(text,i);docs.append(value)
    return docs


def equivalent(a,b):
    if isinstance(a,bool) or isinstance(b,bool):return type(a) is type(b) and a==b
    if isinstance(a,(float,int)) and isinstance(b,(float,int)):return a==b
    if type(a) is not type(b):return False
    if isinstance(a,list):return len(a)==len(b) and all(equivalent(x,y) for x,y in zip(a,b))
    if isinstance(a,dict):return a.keys()==b.keys() and all(equivalent(a[k],b[k]) for k in a)
    return a==b


# These valid upstream documents require application tags or optional types
# outside the JSON safe constructor. The representation graph audit must
# independently accept them; this policy audit requires explicit rejection.
OUTSIDE_CORE = frozenset("2XXW 565N J7PZ 5TYM 6CK3 6WLZ 9WXW 7FWL C4HZ CC74 Z9M4 CUP7 M5C3 Z67P P76L UGM3".split())

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compilers', nargs='+', type=Path)
    p.add_argument('--suite', type=Path)
    p.add_argument('--graph-projection', action='store_true', help='explicit lossy JSON projection of valid upstream representation graphs')
    p.add_argument('--core-constructor', action='store_true', help='audit the explicitly restricted safe JSON constructor, not full YAML projection')
    p.add_argument('--report-json', required=True, type=Path)
    a=p.parse_args()
    if a.graph_projection and (a.core_constructor or not a.suite):p.error('graph projection requires upstream data and is distinct from the safe constructor')
    cases=[] if a.graph_projection else list(BUILTIN)
    skipped=[]
    if a.suite:
        files=sorted(a.suite.rglob('in.yaml'))
        if not files:p.error('no in.yaml files in suite directory')
        if (a.graph_projection or a.core_constructor) and (len(files)!=402 or sum((f.parent/'error').exists() for f in files)!=94):p.error('expected pinned 402-case corpus')
        for f in files:
            label=str(f.parent.relative_to(a.suite)); expected=f.parent/'in.json'
            if (f.parent/'error').exists():cases.append((label,f.read_bytes(),None))
            elif expected.exists():
                try:cases.append((label,f.read_bytes(),parse_json_stream(expected.read_text())))
                except (ValueError,UnicodeError) as e:skipped.append({'case':label,'reason':str(e)})
            else:skipped.append({'case':label,'reason':'no JSON projection; event/graph test not covered'})
    report={'graph_projection':a.graph_projection,'core_constructor_policy':a.core_constructor,'outside_core':sorted(OUTSIDE_CORE) if a.core_constructor else [],'suite':str(a.suite) if a.suite else 'built-in subset','skipped':skipped,'results':[],'pass':False}
    def save():a.report_json.write_text(json.dumps(report,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-yaml-projection-') as td:
        d=Path(td);src=d/'probe.tj';exe=d/'probe';source=d/'input.yaml';src.write_text(PROBE.replace('yaml::safe_load_all(readBytes', 'yaml::project_json_all(readBytes') if a.graph_projection else PROBE)
        for c in a.compilers:
            c=c.resolve(strict=True)
            build=subprocess.run([str(c),'build',str(src),'-O3','-o',str(exe)],env=STRICT,cwd=ROOT,capture_output=True,timeout=300)
            if build.returncode:raise RuntimeError(build.stderr.decode(errors='replace'))
            for label,data,expected in cases:
                source.write_bytes(data)
                policy_rejection=a.core_constructor and label in OUTSIDE_CORE and expected is not None
                row={'compiler':str(c),'case':label,'expected_rejection':expected is None or policy_rejection,'policy_rejection':policy_rejection,'pass':False};report['results'].append(row)
                try:
                    result=subprocess.run([str(exe),str(source)],env=dict(BASE,TJ_GC_MODE='generational',TJ_REQUIRE_GC='1'),capture_output=True,timeout=15)
                    lines=result.stdout.decode('utf-8',errors='replace').splitlines()
                    if result.returncode:row['error']=f'process exit {result.returncode}: '+result.stderr.decode(errors='replace')[-500:]
                    elif expected is None or policy_rejection:row['pass']=lines==['YAML-REJECT']
                    elif len(lines)==3 and lines[0]=='YAML-OK':row['pass']=equivalent(json.loads(lines[1]),expected) and equivalent(json.loads(lines[2]),expected)
                    if not row['pass']:row['diagnostic']=lines[:3]
                except (ValueError,subprocess.TimeoutExpired) as e:row['error']=str(e)
            save()
            rows=[r for r in report['results'] if r['compiler']==str(c)]
            print(c, sum(r['pass'] for r in rows),'/',len(rows),'JSON projection/rejection cases',flush=True)
    expected_rows=(373 if a.graph_projection else 398) if a.suite and (a.graph_projection or a.core_constructor) else len(cases)
    report['pass']=len(report['results'])==expected_rows*len(a.compilers) and all(r['pass'] for r in report['results']) and (a.core_constructor or a.graph_projection or not skipped)
    save();return 0 if report['pass'] else 1

if __name__=='__main__':raise SystemExit(main())
