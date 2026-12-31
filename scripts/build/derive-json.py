#!/usr/bin/env python3
"""Derive ordinary typed TJ serializers from an explicitly selected data schema.
No application-runtime reflection or Python dependency. Strict schema subset:
public struct-only module (optional namespace), primitives, nested structs,
arrays, string-key maps, Option. Reject everything else rather than guess.
"""
import argparse, json, re
from pathlib import Path

IDENT=r'[A-Za-z_][A-Za-z_0-9]*'
ATOM=re.compile(rf'{IDENT}(?:::{IDENT})?')
PRIMITIVES={'int':'fromInt','int64':'fromInt','float':'fromFloat','float64':'fromFloat','string':'fromString','bool':'fromBool'}

def schema(text):
    ns=''; structs={}; current=None
    for line_number,raw in enumerate(text.splitlines(),1):
        line=raw.split('#',1)[0].rstrip()
        if not line.strip():continue
        m=re.fullmatch(rf'namespace ({IDENT})',line)
        if m and not ns and not structs:ns=m[1];continue
        m=re.fullmatch(rf'(?:public )?struct ({IDENT}):',line)
        if m:
            current=m[1]
            if current in structs:raise ValueError(f'duplicate struct {current}')
            structs[current]=[];continue
        m=re.fullmatch(rf'    ({IDENT}):\s*(.+)',line)
        if m and current:
            if m[1] in [f for f,_ in structs[current]]:raise ValueError('duplicate field')
            structs[current].append((m[1],m[2]));continue
        raise ValueError(f'unsupported schema syntax at line {line_number}')
    if not structs or any(not fields for fields in structs.values()):raise ValueError('nonempty public structs required')
    return ns,structs

def parse_type(text,ns,structs):
    text=''.join(text.split())
    def read(i,depth=0):
        if depth>16:raise ValueError('schema type nesting limit')
        for prefix,kind in [('[]','array'),('map[string]','map'),('Option[','option')]:
            if text.startswith(prefix,i):
                inner,end=read(i+len(prefix),depth+1)
                if kind=='option':
                    if text[end:end+1]!=']':raise ValueError('missing Option ]')
                    end+=1
                return (kind,inner),end
        m=ATOM.match(text,i)
        if not m:raise ValueError(f'unsupported field type {text}')
        name=m[0]
        if name in PRIMITIVES:return ('primitive',name),m.end()
        if ns and name.startswith(ns+'::'):name=name[len(ns)+2:]
        if name not in structs:raise ValueError(f'unsupported or nonpublic field type {name}')
        return ('struct',name),m.end()
    node,end=read(0)
    if end!=len(text):raise ValueError(f'unsupported field type {text}')
    return node

def generate(source,module,namespace,selected):
    ns,fields=schema(source)
    if not re.fullmatch(IDENT,namespace) or namespace==ns or namespace=='json':raise ValueError('invalid output namespace')
    parsed={name:[(f,parse_type(t,ns,fields)) for f,t in entries] for name,entries in fields.items()}
    selected=selected or list(fields)
    if len(set(selected))!=len(selected) or any(n not in fields for n in selected):raise ValueError('unknown or duplicate selected type')
    helpers={}; queue=[]
    def typename(t):
        k,x=t
        if k=='primitive':return x
        if k=='struct':return (ns+'::' if ns else '')+x
        inner=typename(x)
        return {'array':'[]'+inner,'map':'map[string]'+inner,'option':'Option['+inner+']'}[k]
    def use(t,value,depth):
        k,x=t
        if k=='primitive':return 'json::'+PRIMITIVES[x]+'('+value+')'
        if t not in helpers:
            helpers[t]='encodeValue'+str(len(helpers));queue.append(t)
        return namespace+'::'+helpers[t]+'('+value+','+depth+')'
    lines=['# Generated typed serializers; regenerate when the schema changes.',f'import {json.dumps(module)}','import "lib/json"',f'namespace {namespace}','']
    for name in selected:
        t=('struct',name)
        lines.extend([f'fn encode{name}(value: {typename(t)}) -> json::Document:',f'    return {use(t,"value","0")}',''])
    pos=0
    while pos<len(queue):
        t=queue[pos];pos+=1;k,x=t
        lines.extend([f'private fn {helpers[t]}(value: {typename(t)}, depth: int) -> json::Document:', '    if depth>=64:', '        throw Error("Failure", "derived JSON depth limit")'])
        if k=='struct':
            lines.append('    let members: []json::Member = []json::Member{}')
            for f,ft in parsed[x]:
                lines.append(f'    push(members,json::Member{{key:{json.dumps(f)},value:{use(ft,"value."+f,"depth+1")}}})')
            lines.append('    return json::object(members)')
        elif k=='array':
            lines.extend(['    if len(value)>4096:', '        throw Error("Failure", "derived JSON array limit")', '    let items: []json::Document = []json::Document{}', '    for item in value:', f'        push(items,{use(x,"item","depth+1")})','    return json::array(items)'])
        elif k=='map':
            lines.extend(['    if len(value)>4096:', '        throw Error("Failure", "derived JSON map limit")', '    let members: []json::Member = []json::Member{}', '    for key in value:', f'        push(members,json::Member{{key:key,value:{use(x,"value[key]","depth+1")}}})','    return json::object(members)'])
        else:
            lines.extend(['    match value:', f'        {typename(t)}.Some(item):', f'            return {use(x,"item","depth+1")}', '        None:', '            return json::nullValue()', '    return json::nullValue()'])
        lines.append('')
    return '\n'.join(lines)+'\n'

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--schema',type=Path,required=True);p.add_argument('--module',required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--namespace',default='jsonderived');p.add_argument('--type',action='append',dest='types');p.add_argument('--check',action='store_true');a=p.parse_args()
    try:out=generate(a.schema.read_text(),a.module,a.namespace,a.types)
    except (ValueError,OSError) as e:raise SystemExit(str(e))
    if a.check:
        if a.output.read_text()!=out:raise SystemExit('stale generated JSON serializer')
    else:a.output.write_text(out)
