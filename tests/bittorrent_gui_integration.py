#!/usr/bin/env python3
"""Run the native GUI against the existing local tracker/peer fixture.
Requires a desktop display (Xvfb on headless Linux). No public network used.
"""
import os, pathlib, subprocess, sys, tempfile, threading, time
from bittorrent_cli_integration import PeerServer, Tracker, make_torrent, DATA
import http.server


def run(gui):
    gui = pathlib.Path(gui).resolve()
    if not gui.with_name('tj-torrent').is_file():
        raise AssertionError('build sibling tj-torrent executable first')
    peers = [PeerServer(), PeerServer()]
    Tracker.peer_ports = [p.port for p in peers]
    tracker = http.server.HTTPServer(('127.0.0.1',0), Tracker)
    thread = threading.Thread(target=tracker.serve_forever,daemon=True)
    thread.start()
    env = dict(os.environ, TJ_DISABLE_DHT='1')
    try:
        with tempfile.TemporaryDirectory(prefix='tj-gui-') as d:
            root = pathlib.Path(d)
            torrent = root / 'test [literal]; $.torrent'
            dest = root / 'out [literal]; $.bin'
            torrent.write_bytes(make_torrent(tracker.server_port))
            result = subprocess.run([str(gui),'--test-download',str(torrent),str(dest)],env=env,text=True,capture_output=True,timeout=30)
            if result.returncode or 'TJ GUI RESULT: 0' not in result.stdout or dest.read_bytes()!=DATA:
                raise AssertionError(f'GUI download failed: {result.returncode}\n{result.stdout}\n{result.stderr}')
            print('GUI local tracker download and byte verification: PASS')
            result = subprocess.run([str(gui),'--test-download',str(root/'missing.torrent'),str(dest)],env=env,text=True,capture_output=True,timeout=15)
            assert result.returncode==1 and 'Choose a readable' in result.stderr, (result.returncode,result.stdout,result.stderr)
            print('GUI invalid input handling: PASS')
            # A tracker that deliberately holds its response open tests stopping while busy.
            class SlowTracker(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    time.sleep(8)
                def log_message(self,*args): pass
            slow = http.server.ThreadingHTTPServer(('127.0.0.1',0),SlowTracker)
            threading.Thread(target=slow.serve_forever,daemon=True).start()
            try:
                torrent.write_bytes(make_torrent(slow.server_port))
                result = subprocess.run([str(gui),'--test-cancel',str(torrent),str(root/'cancel.bin')],env=env,text=True,capture_output=True,timeout=15)
                assert result.returncode==2 and 'TJ GUI RESULT: 2' in result.stdout,(result.returncode,result.stdout,result.stderr)
                print('GUI stop while tracker request is pending: PASS')
            finally:
                slow.shutdown(); slow.server_close()
    finally:
        tracker.shutdown(); tracker.server_close()
        for p in peers: p.sock.close()

if __name__=='__main__':
    if len(sys.argv)!=2: raise SystemExit('usage: bittorrent_gui_integration.py /path/to/tj-torrent-native-gui')
    run(sys.argv[1])
