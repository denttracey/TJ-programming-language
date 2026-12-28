#!/usr/bin/env python3
"""BEP19 multi-file web seed: file boundaries, escaping, corruption, resume."""
import hashlib, http.server, os, pathlib, subprocess, sys, tempfile, threading

def bencode(x):
    if isinstance(x,int): return b'i'+str(x).encode()+b'e'
    if isinstance(x,bytes): return str(len(x)).encode()+b':'+x
    if isinstance(x,list): return b'l'+b''.join(map(bencode,x))+b'e'
    if isinstance(x,dict): return b'd'+b''.join(bencode(k)+bencode(x[k]) for k in sorted(x))+b'e'
    raise TypeError(x)
PIECE=16384
FILES=[([b'one.bin'],bytes(range(256))*39),([b'empty'],b''),([b'sub dir',b'two#.bin'],bytes(range(255,-1,-1))*90),([b'last.bin'],b'last\x00\xff'*700)]
DATA=b''.join(d for _,d in FILES)
URLS=dict(zip(['/seed/root%20dir/one.bin','/seed/root%20dir/empty','/seed/root%20dir/sub%20dir/two%23.bin','/seed/root%20dir/last.bin'],[d for _,d in FILES]))
class Seed(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith('/announce'):
            body=bencode({b'failure reason':b'fixture unavailable'}); self.send_response(200)
        elif self.path in URLS:
            source=URLS[self.path]; start,end=map(int,self.headers['Range'].removeprefix('bytes=').split('-'))
            assert 0<=start<=end<len(source),(self.path,start,end)
            self.server.ranges.append((self.path,start,end)); body=source[start:end+1]
            if self.server.corrupt and 'two%23' in self.path and start>0: body=bytes([body[0]^1])+body[1:]
            self.send_response(206);self.send_header('Content-Range',f'bytes {start}-{end}/{len(source)}')
        else:
            self.send_error(404);return
        self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def log_message(self,*_): pass
for binary in sys.argv[1:]:
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Seed);server.corrupt=True;server.ranges=[]
    threading.Thread(target=server.serve_forever,daemon=True).start()
    base=f'http://127.0.0.1:{server.server_port}'.encode()
    info={b'name':b'root dir',b'files':[{b'length':len(d),b'path':p} for p,d in FILES],b'piece length':PIECE,b'pieces':b''.join(hashlib.sha1(DATA[i:i+PIECE]).digest() for i in range(0,len(DATA),PIECE)),b'private':1}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            t=pathlib.Path(tmp)/'test.torrent';t.write_bytes(bencode({b'info':info,b'announce':base+b'/announce',b'url-list':[base+b'/seed/']}));dest=pathlib.Path(tmp)/'out'
            cmd=[os.path.abspath(binary),'download',str(t),str(dest),'500','2','0']
            bad=subprocess.run(cmd,capture_output=True,text=True,timeout=30);assert bad.returncode!=0,bad.stdout+bad.stderr
            root=dest/'root dir';assert (root/'one.bin').read_bytes()==FILES[0][1]
            server.corrupt=False;server.ranges.clear()
            good=subprocess.run(cmd,capture_output=True,text=True,timeout=30);assert good.returncode==0,good.stdout+good.stderr
            for p,d in FILES: assert root.joinpath(*(x.decode() for x in p)).read_bytes()==d
            assert all(path!='/seed/root%20dir/one.bin' for path,_,_ in server.ranges),server.ranges
            server.ranges.clear();repeat=subprocess.run(cmd,capture_output=True,text=True,timeout=30);assert repeat.returncode==0 and not server.ranges,repeat.stdout+repeat.stderr
            print(f'{binary}: multi-file web seed, cross-file hashes, URL escaping, empty files, corruption rejection and resume: PASS')
    finally: server.shutdown();server.server_close()
