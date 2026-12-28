#!/usr/bin/env python3
import socket, struct, threading, subprocess, sys
v4 = socket.inet_aton('192.168.1.1') + struct.pack('>H',6881)
v6 = socket.inet_pton(socket.AF_INET6,'2001:db8::1234') + struct.pack('>H',6881)
for binary in sys.argv[1:]:
    dht = socket.socket(socket.AF_INET,socket.SOCK_DGRAM); dht.bind(('127.0.0.1',0)); dht.settimeout(5)
    def dht_server():
        with dht:
            for tx in (b'XX',b'DS'):
                _,addr=dht.recvfrom(4096)
                dht.sendto(b'd1:rd2:id20:'+b'x'*20+b'6:valuesl6:'+v4+b'18:'+v6+b'ee1:t2:'+tx+b'1:y1:re',addr)
    args=[binary,str(dht.getsockname()[1])]; threading.Thread(target=dht_server,daemon=True).start()
    try:
        udp=socket.socket(socket.AF_INET6,socket.SOCK_DGRAM);udp.bind(('::1',0));udp.settimeout(5)
    except OSError:
        print('IPv6 loopback unavailable: skipping UDP IPv6 case');udp=None
    if udp:
        args.append(str(udp.getsockname()[1]))
        def udp_server():
            with udp:
                req,addr=udp.recvfrom(4096);udp.sendto(struct.pack('>I',0)+req[12:16]+b'12345678',addr)
                req,addr=udp.recvfrom(4096);assert len(req)==98;udp.sendto(struct.pack('>I',1)+req[12:16]+struct.pack('>III',60,1,1)+v6,addr)
        threading.Thread(target=udp_server,daemon=True).start()
    r=subprocess.run(args,text=True,capture_output=True,timeout=12); assert r.returncode==0,(r.stdout,r.stderr,r.returncode)
    print(binary,r.stdout.strip(),'; IPv6 UDP tracker:', 'PASS' if udp else 'SKIPPED')
