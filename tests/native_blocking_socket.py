#!/usr/bin/env python3
import os,socket,subprocess,sys
for binary in sys.argv[1:]:
    for backend in ('poll','native'):
        for workers in (1,4):
            a,b=socket.socketpair()
            try:
                env=dict(os.environ,TJ_ENABLE_FIBERS='1',TJ_POOL_INITIAL_WORKERS=str(workers),TJ_IO_BACKEND=backend,TJ_GC_STRESS_EVERY='10',TJ_REQUIRE_GC='1')
                fds=(a.fileno(),b.fileno())
                p=subprocess.run([binary,*map(str,fds)],env=env,pass_fds=fds,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=15)
                if p.returncode or 'Parked blocking socket receive and send: PASS' not in p.stdout: raise SystemExit(p.stdout)
                print(f'{binary} {backend} workers={workers}: PASS',flush=True)
            finally:
                a.close();b.close()
print('TJ blocking socket matrix: PASS')
