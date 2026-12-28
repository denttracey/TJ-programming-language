#!/usr/bin/env python3
"""Socketpair correctness + alternating idle-wait CPU benchmark."""
import os, resource, select, socket, statistics, subprocess, sys, time

if len(sys.argv) < 2:
    raise SystemExit('usage: native_reactor_integration.py BINARY [BINARY ...]')
count = int(os.getenv('TJ_REACTOR_TEST_SOCKETS', '32'))
trials = int(os.getenv('TJ_REACTOR_TEST_TRIALS', '3'))
idle = float(os.getenv('TJ_REACTOR_TEST_IDLE', '0.35'))
if not 2 <= count <= 128 or trials < 1 or not 0.05 <= idle <= 2:
    raise SystemExit('invalid reactor benchmark settings')
expected = 'epoll' if sys.platform.startswith('linux') else 'kqueue' if sys.platform == 'darwin' else None
if not expected:
    raise SystemExit('native reactor test requires Linux or macOS')

def cpu():
    r=resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime+r.ru_stime

def trial(binary, backend, workers):
    pairs=[socket.socketpair() for _ in range(count)]
    fds=[b.fileno() for _,b in pairs]
    env={k:v for k,v in os.environ.items() if not k.startswith('TJ_GC_')}
    env.update(TJ_ENABLE_FIBERS='1', TJ_POOL_INITIAL_WORKERS=str(workers), TJ_REQUIRE_GC='1',
               TJ_GC_STRESS_EVERY='100', TJ_IO_BACKEND=backend,TJ_IO_TRACE='1')
    start=time.monotonic();start_cpu=cpu()
    proc=subprocess.Popen([binary,str(count),*map(str,fds)],env=env,pass_fds=tuple(fds),
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        for _,b in pairs:b.close()
        if not select.select([proc.stdout],[],[],15)[0]:
            raise RuntimeError('reactor startup timeout')
        ready=proc.stdout.readline()
        if ready!=b'REACTOR READY\n':
            raise RuntimeError(f'unexpected startup: {ready!r}')
        time.sleep(idle)
        if proc.poll() is not None:
            raise RuntimeError('reactor exited before host sent data')
        wake=time.monotonic()
        # Close one peer (EOF), send in reverse order to the rest.
        pairs[0][0].close()
        for a,_ in reversed(pairs[1:]):a.sendall(b'Z')
        out,err=proc.communicate(timeout=15)
        elapsed=(time.monotonic()-start)*1000
        wake_ms=(time.monotonic()-wake)*1000
        cpu_ms=(cpu()-start_cpu)*1000
        checksum=count*(count-1)//2
        if proc.returncode or f'PASS checksum={checksum}'.encode() not in out:
            raise RuntimeError(f'{backend}/{workers}: {out!r}\n{err.decode(errors="replace")}')
        if backend=='native' and f'TJ native I/O wait: {expected}'.encode() not in err:
            raise RuntimeError(f'{expected} did not actually wait: {err!r}')
        if backend=='poll' and b'TJ native I/O wait:' in err:
            raise RuntimeError('poll baseline used native backend')
        print(f'[PASS] {binary} {backend} workers={workers} sockets={count} elapsed_ms={elapsed:.2f} child_cpu_ms={cpu_ms:.2f} drain_ms={wake_ms:.2f} checksum={checksum}',flush=True)
        return cpu_ms,wake_ms,elapsed
    finally:
        if proc.poll() is None:
            proc.kill();proc.communicate()
        for a,b in pairs:a.close();b.close()

for binary in sys.argv[1:]:
    for workers in (1,4):
        results={'poll':[], 'native':[]}
        for i in range(trials):
            for backend in (('poll','native') if i%2==0 else ('native','poll')):
                results[backend].append(trial(binary,backend,workers))
        for backend,rows in results.items():
            m=[statistics.median(col) for col in zip(*rows)]
            print(f'MEDIAN {binary} {backend} workers={workers} child_cpu_ms={m[0]:.2f} drain_ms={m[1]:.2f} elapsed_ms={m[2]:.2f}',flush=True)
print('TJ native reactor integration and idle benchmark: PASS')
