#!/usr/bin/env python3
import socket, subprocess, sys, threading
INFO_HASH=bytes.fromhex('0123456789012345678901234567890123456789')
PEER_ID=bytes.fromhex('2d544a303030312d313233343536373839303132')
PROTO=b'BitTorrent protocol'

def exact(c,n):
    out=b''
    while len(out)<n:
        b=c.recv(n-len(out))
        if not b: raise RuntimeError('early close')
        out+=b
    return out

def run(binary):
    s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen(1); port=s.getsockname()[1]; errors=[]
    def serve():
        try:
            c,_=s.accept()
            with c:
                c.settimeout(8)
                h=exact(c,68)
                if h[:20] != bytes([19])+PROTO or h[28:48] != INFO_HASH: raise RuntimeError('bad handshake')
                c.sendall(bytes([19])+PROTO+b'\0'*8+INFO_HASH+PEER_ID)
                # Two complete frames in one write exercise buffered multi-frame parsing.
                c.sendall(bytes.fromhex('0000000101' '0000000205c0' '0000000d07000000000000000061626364'))
                threading.Event().wait(.2)
        except Exception as e: errors.append(e)
    t=threading.Thread(target=serve,daemon=True); t.start()
    p=subprocess.run([binary,str(port)],capture_output=True,text=True,timeout=12)
    t.join(3); s.close()
    if errors: raise RuntimeError(str(errors[0]))
    if p.returncode or 'asynchronous peer event loop: PASS' not in p.stdout:
        raise RuntimeError(f'{binary}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    print(f'{binary}: asynchronous fragmented-frame poll: PASS')

if __name__=='__main__':
    for exe in sys.argv[1:]: run(exe)
