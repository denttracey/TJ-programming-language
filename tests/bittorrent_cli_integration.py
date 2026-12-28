#!/usr/bin/env python3
"""End-to-end CLI test with a local HTTP tracker and two mock BitTorrent peers."""
import hashlib
import http.server
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

PEER_ID = bytes.fromhex("2d544a3030312d31323334353637383930313233")
DATA = b"TJ!\n"
INFO = b"d6:lengthi4e4:name8:cli-test12:piece lengthi4e6:pieces20:" + hashlib.sha1(DATA).digest() + b"e"
INFO_HASH = hashlib.sha1(INFO).digest()

def bstr(value: bytes) -> bytes:
    return str(len(value)).encode() + b":" + value

def frame(message_id: int, payload: bytes = b"") -> bytes:
    body = bytes([message_id]) + payload
    return struct.pack(">I", len(body)) + body

class PeerServer:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.error = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def exact(self, conn, n):
        out = b""
        while len(out) < n:
            part = conn.recv(n - len(out))
            if not part:
                raise EOFError("client disconnected")
            out += part
        return out

    def run(self):
        try:
            conn, _ = self.sock.accept()
            with conn:
                hs = self.exact(conn, 68)
                if hs[:20] != b"\x13BitTorrent protocol" or hs[28:48] != INFO_HASH:
                    raise AssertionError("bad client handshake")
                conn.sendall(b"\x13BitTorrent protocol" + b"\0" * 8 + INFO_HASH + b"-MOCK00-123456789012")
                # Send bitfield (piece zero) and unchoke.
                conn.sendall(frame(5, b"\x80") + frame(1))
                while True:
                    prefix = conn.recv(4)
                    if not prefix:
                        break
                    while len(prefix) < 4:
                        prefix += self.exact(conn, 4 - len(prefix))
                    length = struct.unpack(">I", prefix)[0]
                    body = self.exact(conn, length) if length else b""
                    if body and body[0] == 6:
                        piece, begin, size = struct.unpack(">III", body[1:13])
                        if piece == 0 and begin == 0 and size == len(DATA):
                            conn.sendall(frame(7, struct.pack(">II", 0, 0) + DATA))
                            break
        except Exception as exc:  # surfaced to the test thread
            self.error = exc
        finally:
            self.sock.close()

class Tracker(http.server.BaseHTTPRequestHandler):
    peer_ports = []
    def do_GET(self):
        compact = b"".join(socket.inet_aton("127.0.0.1") + struct.pack(">H", port) for port in self.peer_ports)
        body = b"d8:intervali60e5:peers" + bstr(compact) + b"e"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_):
        pass

def make_torrent(tracker_port):
    announce = f"http://127.0.0.1:{tracker_port}/announce".encode()
    return b"d8:announce" + bstr(announce) + b"4:info" + INFO + b"e"

def run(binary):
    peers = [PeerServer(), PeerServer()]
    Tracker.peer_ports = [peer.port for peer in peers]
    server = http.server.HTTPServer(("127.0.0.1", 0), Tracker)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    with tempfile.TemporaryDirectory(prefix="tj-bt-cli-") as tmp:
        torrent_path = os.path.join(tmp, "test.torrent")
        dest = os.path.join(tmp, "output")
        with open(torrent_path, "wb") as f:
            f.write(make_torrent(server.server_port))
        result = subprocess.run([binary, "download", torrent_path, dest], text=True, capture_output=True, timeout=20)
        expected = dest
        if result.returncode != 0:
            raise AssertionError(f"{binary} failed ({result.returncode})\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}")
        with open(expected, "rb") as f:
            actual = f.read()
        if actual != DATA:
            raise AssertionError(f"download content mismatch: {actual!r}")
    server.shutdown()
    for peer in peers:
        peer.thread.join(timeout=2)
        if peer.error:
            raise peer.error
        if peer.thread.is_alive():
            raise AssertionError("mock peer did not finish; CLI may not have closed all peer sessions")
    if "Peers connected: 2" not in result.stdout:
        raise AssertionError(f"CLI did not establish both peer sessions:\n{result.stdout}")
    print(f"{binary}: tracker -> two peer handshakes -> verified file download: PASS")

if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: bittorrent_cli_integration.py STAGE0_BINARY STAGE2_BINARY")
    run(sys.argv[1])
    run(sys.argv[2])
