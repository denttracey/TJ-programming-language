#!/usr/bin/env python3
"""Graph emitter audit using independent PyYAML parser events (not its 1.1 constructors).
PyYAML is an optional TEST dependency, never a TJ runtime dependency.
Compare core-schema meaning, raw scalar content, explicit tags, and alias identity.
"""
import argparse,json,re,subprocess,tempfile
from pathlib import Path
from native_strict_cfg_regression import ROOT,STRICT,BASE
from native_yaml_graph import expected
PROBE=r'''import "native/filesystem"
import "lib/yaml"
fn main():
    let graphs=yaml::compose_all(readBytes(args()[0]))
    for g in graphs:
        print(yaml::dump_graph(g).decode())
'''
PREFIX='tag:yaml.org,2002:'
def tag(kind,tag,style='',v=''):
    if tag and tag!='!':return tag
    if kind!='=VAL':return PREFIX+('seq' if kind=='+SEQ' else 'map')
    if tag=='!' or style!='plain':return PREFIX+'str'
    if v in ('','~','null','Null','NULL'):return PREFIX+'null'
    if v in ('true','True','TRUE','false','False','FALSE'):return PREFIX+'bool'
    if re.fullmatch(r'[+-]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+',v):return PREFIX+'int'
    if re.fullmatch(r'[+-]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][+-]?[0-9]+)?',v) or v in ('.nan','.NaN','.NAN') or re.fullmatch(r'[+-]?(?:\.inf|\.Inf|\.INF)',v):return PREFIX+'float'
    return PREFIX+'str'
def normalized(events):
    out=[];anchors={};nextid=0
    for event in events:
        k=event[0]
        if k=='+DOC':anchors={};nextid=0;out.append((k,))
        elif k in ('-DOC','-MAP','-SEQ'):out.append((k,))
        elif k=='=ALI':out.append((k,anchors[event[1][1:]]))
        else:
            _,t,a,style,*rest=event
            if a:anchors[a]=nextid
            nextid+=1
            out.append((k,tag(k,t,style,*rest),*rest))
    return out
def independent(data):
    import yaml
    from yaml import events as e
    out=[]
    for ev in yaml.parse(data,Loader=yaml.BaseLoader):
        if isinstance(ev,e.DocumentStartEvent):out.append(('+DOC',ev.explicit))
        elif isinstance(ev,e.DocumentEndEvent):out.append(('-DOC',ev.explicit))
        elif isinstance(ev,e.SequenceStartEvent):out.append(('+SEQ',ev.tag or '',ev.anchor or '','flow' if ev.flow_style else 'block'))
        elif isinstance(ev,e.MappingStartEvent):out.append(('+MAP',ev.tag or '',ev.anchor or '','flow' if ev.flow_style else 'block'))
        elif isinstance(ev,e.SequenceEndEvent):out.append(('-SEQ',))
        elif isinstance(ev,e.MappingEndEvent):out.append(('-MAP',))
        elif isinstance(ev,e.AliasEvent):out.append(('=ALI','*'+ev.anchor))
        elif isinstance(ev,e.ScalarEvent):out.append(('=VAL',ev.tag or '',ev.anchor or '','plain' if not ev.style else 'nonplain',ev.value))
    return normalized(out)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+',type=Path);p.add_argument('--suite',type=Path,required=True);p.add_argument('--report-json',type=Path,required=True);a=p.parse_args()
    import yaml
    files=sorted(a.suite.rglob('in.yaml'))
    if len(files)!=402 or sum((f.parent/'error').exists() for f in files)!=94:
        p.error('expected pinned data-2022-01-17 corpus: 402 cases, including 94 invalid')
    rows=[]
    with tempfile.TemporaryDirectory(prefix='tj-yaml-graph-emit-') as td:
        d=Path(td);src=d/'probe.tj';src.write_text(PROBE);exe=d/'probe'
        for c in a.compilers:
            c=c.resolve(strict=True);subprocess.run([str(c),'build',str(src),'-O3','-o',str(exe)],cwd=ROOT,env=STRICT,check=True)
            for f in files:
                if (f.parent/'error').exists():continue
                row={'compiler':str(c),'case':str(f.parent.relative_to(a.suite)),'pass':False};rows.append(row)
                try:
                    r=subprocess.run([str(exe),str(f.resolve())],cwd=ROOT,env=dict(BASE,TJ_GC_MODE='generational',TJ_REQUIRE_GC='1'),capture_output=True,timeout=15)
                    if r.returncode:raise RuntimeError(r.stderr.decode(errors='replace')[-500:])
                    exp=normalized(expected(f.parent/'test.event'));got=independent(r.stdout);row['pass']=exp==got
                    if not row['pass']:
                        index=next((i for i,(x,y) in enumerate(zip(exp,got)) if x!=y),min(len(exp),len(got)))
                        row['expected']=exp[index:index+4];row['actual']=got[index:index+4]
                        row['output']=r.stdout.decode(errors='replace')[:2000]
                except Exception as e:
                    row['error']=str(e)
                    if 'r' in locals():row['output']=r.stdout.decode(errors='replace')[:2000]
            result=[r for r in rows if r['compiler']==str(c)];print(c,sum(r['pass'] for r in result),'/',len(result),flush=True)
            a.report_json.write_text(json.dumps({'independent_parser':'PyYAML '+yaml.__version__,'results':rows,'pass':len(rows)==308*len(a.compilers) and all(r['pass'] for r in rows)},indent=2)+'\n')
    return 0 if len(rows)==308*len(a.compilers) and all(r['pass'] for r in rows) else 1
if __name__=='__main__':raise SystemExit(main())
