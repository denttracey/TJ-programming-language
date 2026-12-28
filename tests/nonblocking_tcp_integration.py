#!/usr/bin/env python3
import socket, subprocess, threading, sys, os
for binary in sys.argv[1:]:
    with socket.socket() as server:
        server.bind(('127.0.0.1',0));server.listen();server.settimeout(5)
        errors=[]
        def echo():
            try:
                with server.accept()[0] as c:
                    c.settimeout(5);data=b''
                    while len(data)<5:
                        chunk=c.recv(5-len(data))
                        if not chunk: raise RuntimeError('early EOF')
                        data+=chunk
                    assert data==bytes.fromhex('00017f80ff');c.sendall(data[:2]);c.sendall(data[2:]);c.shutdown(socket.SHUT_WR)
            except Exception as e: errors.append(e)
        t=threading.Thread(target=echo);t.start()
        result=subprocess.run([binary,'127.0.0.1',str(server.getsockname()[1])],capture_output=True,text=True,timeout=10,env=dict(os.environ,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='1'))
        t.join();assert not errors,errors;assert result.returncode==0,(result.returncode,result.stdout,result.stderr);assert 'PASS' in result.stdout
        print(binary+': '+result.stdout.strip())
