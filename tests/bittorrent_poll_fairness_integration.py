"""Idle socket must not stall a productive one; drain 130 queued frames."""
import os, socket, subprocess, sys, threading, time
for binary in sys.argv[1:]:
    with socket.socket() as idle, socket.socket() as active:
        for sock in (idle,active):
            sock.bind(('127.0.0.1',0)); sock.listen(); sock.settimeout(5)
        errors=[]
        def serve():
            try:
                with idle.accept()[0] as a, active.accept()[0] as b:
                    time.sleep(.1)
                    b.sendall(b'\0'*4*130)
                    time.sleep(2.5)
            except Exception as exc: errors.append(exc)
        thread=threading.Thread(target=serve,daemon=True); thread.start()
        result=subprocess.run([os.path.abspath(binary),str(idle.getsockname()[1]),str(active.getsockname()[1])],env=dict(os.environ,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='127'),capture_output=True,text=True,timeout=10)
        thread.join(4)
        assert not errors and not thread.is_alive(), errors
        assert result.returncode==0 and 'poll fairness and buffered delivery: PASS' in result.stdout,result
        print(f'{binary}: idle-peer fairness and 130 buffered frames under forced GC: PASS',flush=True)
