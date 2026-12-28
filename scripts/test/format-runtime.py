#!/usr/bin/env python3
"""Check/format ordered C runtime fragments with clang-format (or clangd's engine).
Format the whole translation unit so macro/type context remains available.
"""
import argparse, json, os, pathlib, re, shutil, subprocess, sys
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/bootstrap'))
import importlib
amalgamate=importlib.import_module('amalgamate-runtime')

def clangd_format(path, source):
    proc=subprocess.Popen(['clangd','--background-index=false','--log=error','--enable-config=false'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    def send(m):
        b=json.dumps({'jsonrpc':'2.0',**m}).encode()
        proc.stdin.write(f'Content-Length: {len(b)}\r\n\r\n'.encode()+b);proc.stdin.flush()
    def receive(i):
        while True:
            h={}
            while (line:=proc.stdout.readline()).strip():
                k,v=line.decode().split(':',1);h[k.lower()]=v.strip()
            if 'content-length' not in h:raise RuntimeError('clangd terminated')
            obj=json.loads(proc.stdout.read(int(h['content-length'])))
            if obj.get('id')==i:
                if 'error' in obj:raise RuntimeError(obj['error'])
                return obj['result']
    try:
        send({'id':1,'method':'initialize','params':{'rootUri':ROOT.as_uri(),'capabilities':{'general':{'positionEncodings':['utf-8']}}}})
        caps=receive(1)['capabilities'];enc=caps.get('positionEncoding','utf-16')
        send({'method':'initialized','params':{}})
        send({'method':'textDocument/didOpen','params':{'textDocument':{'uri':path.as_uri(),'languageId':'c','version':1,'text':source}}})
        send({'id':2,'method':'textDocument/formatting','params':{'textDocument':{'uri':path.as_uri()},'options':{'tabSize':4,'insertSpaces':True}}})
        edits=receive(2)
        lines=source.splitlines(keepends=True);offs=[0]
        for line in lines:offs.append(offs[-1]+len(line))
        def offset(pos):
            n,k=pos['line'],pos['character'];line=lines[n] if n<len(lines) else ''
            prefix=line.encode('utf-8')[:k].decode() if enc=='utf-8' else line.encode('utf-16-le')[:2*k].decode('utf-16-le')
            return offs[n]+len(prefix)
        for a,b,t in sorted([(offset(e['range']['start']),offset(e['range']['end']),e['newText']) for e in edits],reverse=True):
            source=source[:a]+t+source[b:]
        return source
    finally:
        proc.kill();proc.wait()

def main():
    p=argparse.ArgumentParser();p.add_argument('--write',action='store_true');a=p.parse_args()
    original=amalgamate.render();path=ROOT/'runtime/tj_runtime.c'
    formatter=os.environ.get('CLANG_FORMAT') or shutil.which('clang-format')
    if formatter:
        print(subprocess.check_output([formatter,'--version'],text=True).strip(),flush=True)
        formatted=subprocess.run([formatter,'--style=file','--assume-filename='+str(path)],input=original,text=True,stdout=subprocess.PIPE,check=True).stdout
    elif shutil.which('clangd'):
        print('Using clangd embedded clang-format engine',flush=True)
        formatted=clangd_format(path,original)
    else:raise SystemExit('clang-format or clangd is required for the formatting gate')
    chunks=re.split(r'^/\* TJ_RUNTIME_PART: ([^\n]+) \*/\n',formatted,flags=re.M)
    if chunks[1::2]!=amalgamate.sources():raise SystemExit('formatter changed runtime part boundaries')
    changes=[]
    for name,content in zip(chunks[1::2],chunks[2::2]):
        part=ROOT/'runtime'/name;new=content.strip('\n')+'\n'
        if new!=part.read_text():
            if name.startswith('generated/'):raise SystemExit('formatter changed generated table')
            changes.append(name)
            if a.write:part.write_text(new)
    if changes and not a.write:raise SystemExit('formatting drift: '+', '.join(changes)+'; rerun with --write')
    if a.write:subprocess.run([sys.executable,str(ROOT/'scripts/bootstrap/amalgamate-runtime.py')],check=True)
    else:subprocess.run([sys.executable,str(ROOT/'scripts/bootstrap/amalgamate-runtime.py'),'--check'],check=True)
    print('Runtime formatting: PASS',flush=True)
if __name__=='__main__':main()
