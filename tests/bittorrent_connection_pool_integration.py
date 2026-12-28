#!/usr/bin/env python3
"""A healthy peer behind four stalled handshakes must not wait for deadlines."""
import os, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path
from bittorrent_cli_integration import PeerServer, Tracker, DATA, make_torrent
from http.server import HTTPServer

class Stall:
    def __init__(self):
        self.sock=socket.socket()
        self.sock.bind(('127.0.0.1',0));self.sock.listen(1);self.sock.settimeout(12)
        self.port=self.sock.getsockname()[1]
        self.accepted=threading.Event(); self.closed=threading.Event();self.error=None
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def run(self):
        try:
            with self.sock.accept()[0] as conn:
                conn.settimeout(12);self.accepted.set()
                while conn.recv(4096): pass
                self.closed.set()
        except Exception as e:self.error=e
        finally:self.sock.close()

def run(binary):
    stalled=[Stall() for _ in range(4)]
    healthy=PeerServer()
    Tracker.peer_ports=[p.port for p in stalled]+[healthy.port]
    server=HTTPServer(('127.0.0.1',0),Tracker)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix='tj-peer-pool-') as d:
            p=Path(d)/'fixture.torrent';out=Path(d)/'output';p.write_bytes(make_torrent(server.server_port))
            env=dict(os.environ,TJ_DISABLE_DHT='1',TJ_DHT_CACHE=str(Path(d)/'dht'))
            start=time.monotonic()
            result=subprocess.run([binary,'download',str(p),str(out),'6000','8','0'],env=env,capture_output=True,text=True,timeout=15)
            elapsed=time.monotonic()-start
            assert result.returncode==0 and out.read_bytes()==DATA,(result.returncode,result.stdout,result.stderr)
            assert elapsed<5.5,(elapsed,result.stdout)
            assert all(p.accepted.wait(1) and p.closed.wait(1) for p in stalled),'outstanding handshakes not started/closed'
            assert all(p.error is None for p in stalled),[p.error for p in stalled]
            healthy.thread.join(2);assert healthy.error is None and not healthy.thread.is_alive(),healthy.error
            print(f'{binary}: 4 stalled handshakes + healthy peer, verified download and cancellation in {elapsed:.3f}s: PASS')
    finally:
        server.shutdown();server.server_close()
        for p in stalled:p.sock.close()

for binary in sys.argv[1:]:run(binary)
