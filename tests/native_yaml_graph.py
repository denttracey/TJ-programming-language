#!/usr/bin/env python3
"""Representation graph audit against pinned YAML test.event data.
Compare upstream parser events reconstructed from the graph, including scalar
styles, collection styles, document markers, tags, anchors and alias edges.
The finite suite does not certify universal YAML conformance.
"""
import argparse,json,re,subprocess,tempfile
from pathlib import Path
from native_strict_cfg_regression import ROOT,STRICT,BASE
PROBE=r'''import "native/filesystem"
import "lib/yaml"
import "lib/json"
fn main():
    try:
        let graphs=yaml::compose_all(readBytes(args()[0]))
        println("OK")
        for g in graphs:
            println("DOC "+intToString(g.root)+" "+toString(g.explicit_start)+" "+toString(g.explicit_end))
            for n in g.nodes:
                println("["+json::quote(n.kind).decode()+","+json::quote(n.tag).decode()+","+json::quote(n.anchor).decode()+","+json::quote(n.value).decode()+","+json::quote(n.style).decode()+","+toString(n.children)+"]")
    catch err:string:
        println("REJECT "+err)
'''
ESC={'n':'\n','r':'\r','t':'\t','0':'\0','b':'\b','a':'\a','v':'\v','f':'\f','e':'\x1b','\\':'\\','N':'\x85','_':'\xa0','L':'\u2028','P':'\u2029'}
def unescape(s):
    return re.sub(r'\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)',lambda m:chr(int(m[1][1:],16)) if m[1][0] in 'xuU' and len(m[1])>1 else ESC.get(m[1],m[0]),s)
def expected(path):
    out=[]
    for line in path.read_text().splitlines():
        cmd,_,tail=line.partition(' ')
        if cmd in ('+STR','-STR'):continue
        if cmd in ('+DOC','-DOC'):out.append((cmd,bool(tail)));continue
        if cmd in ('-MAP','-SEQ'):out.append((cmd,));continue
        if cmd=='=ALI':out.append((cmd,tail));continue
        tag=anchor=''
        style='block'
        while tail:
            if tail.startswith(('{}','[]')):style='flow';tail=tail[2:].lstrip()
            elif tail.startswith('&'):anchor,_,tail=tail.partition(' ');anchor=anchor[1:]
            elif tail.startswith('<'):
                tag,_,tail=tail[1:].partition('>');tail=tail.lstrip()
            else:break
        if cmd=='=VAL':out.append((cmd,tag,anchor,{':':'plain', chr(34):'double', chr(39):'single','|':'literal','>':'folded'}[tail[0]],unescape(tail[1:])))
        else:out.append((cmd,tag,anchor,style))
    return out

def actual(lines):
    docs=[]
    for line in lines:
        if line.startswith('DOC '):
            _,root,start,end=line.split();docs.append((int(root),start=='true',end=='true',[]))
        else:docs[-1][3].append(json.loads(line))
    out=[]
    for root,start,end,nodes in docs:
        seen=set();out.append(('+DOC',start))
        def visit(i):
            kind,tag,anchor,value,style,children=nodes[i]
            if i in seen:
                out.append(('=ALI','*'+anchor));return
            seen.add(i)
            if kind=='scalar':out.append(('=VAL',tag,anchor,style,value));return
            cmd='MAP' if kind=='mapping' else 'SEQ'
            out.append(('+'+cmd,tag,anchor,style))
            for j in children:visit(j)
            out.append(('-'+cmd,))
        visit(root);out.append(('-DOC',end))
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+',type=Path);p.add_argument('--suite',type=Path,required=True);p.add_argument('--report-json',type=Path,required=True);a=p.parse_args()
    files=sorted(a.suite.rglob('in.yaml'))
    if len(files)!=402 or sum((f.parent/'error').exists() for f in files)!=94:
        p.error('expected pinned data-2022-01-17 corpus: 402 cases, including 94 invalid')
    rows=[]
    with tempfile.TemporaryDirectory(prefix='tj-yaml-graph-') as td:
        d=Path(td);src=d/'probe.tj';src.write_text(PROBE);exe=d/'probe'
        for c in a.compilers:
            c=c.resolve(strict=True);subprocess.run([str(c),'build',str(src),'-O3','-o',str(exe)],cwd=ROOT,env=STRICT,check=True)
            for f in files:
                row={'compiler':str(c),'case':str(f.parent.relative_to(a.suite)),'invalid':(f.parent/'error').exists(),'pass':False};rows.append(row)
                try:
                    r=subprocess.run([str(exe),str(f.resolve())],cwd=ROOT,env=dict(BASE,TJ_GC_MODE='generational',TJ_REQUIRE_GC='1'),capture_output=True,timeout=15)
                    lines=r.stdout.decode('utf8').splitlines()
                    if r.returncode:row['error']='exit '+str(r.returncode)+' '+r.stderr.decode(errors='replace')[-500:]
                    elif row['invalid']:row['pass']=bool(lines) and lines[0].startswith('REJECT ')
                    elif not lines or lines[0]!='OK':row['error']=' '.join(lines)[:500]
                    elif (f.parent/'test.event').exists():
                        exp=expected(f.parent/'test.event');got=actual(lines[1:]);row['pass']=exp==got
                        if not row['pass']:
                            index=next((i for i,(x,y) in enumerate(zip(exp,got)) if x!=y),min(len(exp),len(got)))
                            row['expected']=exp[index:index+4];row['actual']=got[index:index+4]
                    else:row['error']='missing upstream events'
                except Exception as e:row['error']=str(e)
            result=[r for r in rows if r['compiler']==str(c)];print(c,sum(r['pass'] for r in result),'/',len(result),flush=True)
            a.report_json.write_text(json.dumps({'results':rows,'pass':len(rows)==402*len(a.compilers) and all(r['pass'] for r in rows)},indent=2)+'\n')
    return 0 if len(rows)==402*len(a.compilers) and all(r['pass'] for r in rows) else 1
if __name__=='__main__':raise SystemExit(main())
