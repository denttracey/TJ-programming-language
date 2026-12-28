#!/usr/bin/env python3
import os, socket, subprocess, sys, threading, time
for binary in sys.argv[1:]:
    with socket.socket() as slow, socket.socket() as fast:
        for s in (slow, fast):
            s.bind(('127.0.0.1',0)); s.listen(); s.settimeout(5)
        errors=[]
        def serve(server, respond):
            try:
                with server.accept()[0] as c:
                    c.settimeout(5); data=b''
                    while len(data)<68:
                        chunk=c.recv(68-len(data))
                        if not chunk: raise RuntimeError('early EOF')
                        data+=chunk
                    if respond:
                        c.sendall(data[:23]); time.sleep(.03); c.sendall(data[23:])
                    else:
                        assert c.recv(1)==b''
            except Exception as e: errors.append(e)
        threads=[threading.Thread(target=serve,args=(slow,False)),threading.Thread(target=serve,args=(fast,True))]
        for t in threads:t.start()
        r=subprocess.run([binary,str(slow.getsockname()[1]),str(fast.getsockname()[1])],capture_output=True,text=True,timeout=8,env=dict(os.environ,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='1'))
        for t in threads:t.join()
        assert not errors,errors
        assert r.returncode==0 and 'PASS' in r.stdout,(r.returncode,r.stdout,r.stderr)
        print(binary+': '+r.stdout.strip())
