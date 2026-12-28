#!/usr/bin/env python3
"""Exercise verified-piece upload responses over an outbound peer session."""
import hashlib
import http.server
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading

PEER_ID = b"-MOCK00-123456789012"
FIRST = b"abcd"
SECOND = b"efgh"
DATA = FIRST + SECOND
INFO = (b"d6:lengthi8e4:name7:up-test12:piece lengthi4e6:pieces40:"
        + hashlib.sha1(FIRST).digest() + hashlib.sha1(SECOND).digest() + b"e")
INFO_HASH = hashlib.sha1(INFO).digest()


def frame(message_id, payload=b""):
    body = bytes([message_id]) + payload
    return struct.pack(">I", len(body)) + body


def read_exact(conn, size):
    data = b""
    while len(data) < size:
        part = conn.recv(size - len(data))
        if not part:
            raise EOFError("peer disconnected")
        data += part
    return data


def read_frame(conn):
    length = struct.unpack(">I", read_exact(conn, 4))[0]
    if length == 0:
        return -1, b""
    body = read_exact(conn, length)
    return body[0], body[1:]


class Peer:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.error = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            conn, _ = self.sock.accept()
            with conn:
                conn.settimeout(15)
                hs = read_exact(conn, 68)
                if hs[:20] != b"\x13BitTorrent protocol" or hs[28:48] != INFO_HASH:
                    raise AssertionError("bad client handshake")
                conn.sendall(b"\x13BitTorrent protocol" + b"\0" * 8 + INFO_HASH + PEER_ID)
                conn.sendall(frame(5, b"\xc0") + frame(1))
                requests = set()
                while not {0, 1}.issubset(requests):
                    msg, payload = read_frame(conn)
                    if msg == 6:
                        piece, begin, size = struct.unpack(">III", payload)
                        if begin == 0 and size == 4:
                            requests.add(piece)
                    elif msg in (2, 3, 4):
                        pass
                # Complete only piece 0, leaving the client alive to serve it.
                conn.sendall(frame(7, struct.pack(">II", 0, 0) + FIRST))
                conn.sendall(frame(2))  # remote peer becomes interested
                saw_unchoke = False
                saw_have_zero = False
                while not (saw_unchoke and saw_have_zero):
                    msg, payload = read_frame(conn)
                    if msg == 1:
                        saw_unchoke = True
                    elif msg == 4 and struct.unpack(">I", payload)[0] == 0:
                        saw_have_zero = True
                # Ask TJ to upload the piece it has verified.
                conn.sendall(frame(6, struct.pack(">III", 0, 0, 4)))
                uploaded = False
                while not uploaded:
                    msg, payload = read_frame(conn)
                    if msg == 7:
                        piece, begin = struct.unpack(">II", payload[:8])
                        if piece == 0 and begin == 0 and payload[8:] == FIRST:
                            uploaded = True
                # Finish the torrent, then verify the bounded seed window keeps
                # serving verified data after download completion.
                conn.sendall(frame(7, struct.pack(">II", 1, 0) + SECOND))
                conn.sendall(frame(6, struct.pack(">III", 0, 0, 4)))
                seeded = False
                while not seeded:
                    msg, payload = read_frame(conn)
                    if msg == 7:
                        piece, begin = struct.unpack(">II", payload[:8])
                        if piece == 0 and begin == 0 and payload[8:] == FIRST:
                            seeded = True
        except Exception as exc:
            self.error = exc
        finally:
            self.sock.close()


class Tracker(http.server.BaseHTTPRequestHandler):
    peer_port = 0

    def do_GET(self):
        compact = socket.inet_aton("127.0.0.1") + struct.pack(">H", self.peer_port)
        body = b"d8:intervali60e5:peers6:" + compact + b"e"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def run(binary):
    peer = Peer()
    Tracker.peer_port = peer.port
    tracker = http.server.HTTPServer(("127.0.0.1", 0), Tracker)
    thread = threading.Thread(target=tracker.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix="tj-bt-upload-") as tmp:
            torrent_path = os.path.join(tmp, "upload-test.torrent")
            dest = os.path.join(tmp, "download.bin")
            announce = f"http://127.0.0.1:{tracker.server_port}/announce".encode()
            with open(torrent_path, "wb") as f:
                f.write(b"d8:announce" + str(len(announce)).encode() + b":" + announce + b"4:info" + INFO + b"e")
            result = subprocess.run([binary, "download", torrent_path, dest, "5000", "1", "2"],
                                    text=True, capture_output=True, timeout=35)
            if result.returncode != 0:
                raise AssertionError(f"{binary} failed ({result.returncode})\n{result.stdout}\n{result.stderr}")
            if open(dest, "rb").read() != DATA:
                raise AssertionError("final downloaded file did not match test payload")
        peer.thread.join(timeout=3)
        if peer.error:
            raise peer.error
        if peer.thread.is_alive():
            raise AssertionError("peer did not observe a verified upload response")
        print(f"{binary}: verified upload and post-completion seed window: PASS")
    finally:
        tracker.shutdown()
        tracker.server_close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: bittorrent_upload_integration.py TJ_TORRENT_BINARY")
    run(sys.argv[1])
