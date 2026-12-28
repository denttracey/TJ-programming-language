#!/usr/bin/env python3
import socket
import subprocess
import sys
import threading
import time

INFO_HASH = bytes.fromhex("0123456789012345678901234567890123456789")
PEER_ID = bytes.fromhex("2d544a303030312d313233343536373839303132")
PROTOCOL = b"BitTorrent protocol"


def recv_exact(conn, count):
    data = bytearray()
    while len(data) < count:
        part = conn.recv(count - len(data))
        if not part:
            raise RuntimeError("connection closed early")
        data.extend(part)
    return bytes(data)


def run_client(binary):
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    errors = []

    def server():
        try:
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(5)
                request = recv_exact(conn, 68)
                if request[:20] != bytes([19]) + PROTOCOL or request[28:48] != INFO_HASH:
                    raise RuntimeError("invalid client handshake")
                response = bytes([19]) + PROTOCOL + b"\x00" * 8 + INFO_HASH + PEER_ID
                # Deliberately fragment handshake and peer-wire frame over TCP.
                for chunk in (response[:7], response[7:29], response[29:53], response[53:]):
                    conn.sendall(chunk)
                    time.sleep(0.01)
                interested = recv_exact(conn, 5)
                if interested != bytes.fromhex("0000000102"):
                    raise RuntimeError("client did not send interested")
                for chunk in (bytes.fromhex("0000"), bytes.fromhex("00"), bytes.fromhex("0101")):
                    conn.sendall(chunk)
                    time.sleep(0.01)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=server, daemon=True)
    thread.start()
    proc = subprocess.run([binary, "127.0.0.1", str(port)], text=True, capture_output=True, timeout=10)
    thread.join(timeout=6)
    listener.close()
    if errors:
        raise errors[0]
    if proc.returncode != 0 or "BitTorrent TCP peer manager: PASS" not in proc.stdout:
        raise RuntimeError(f"{binary} failed ({proc.returncode})\nstdout={proc.stdout}\nstderr={proc.stderr}")
    print(f"{binary}: fragmented TCP handshake and peer state: PASS")


if __name__ == "__main__":
    for executable in sys.argv[1:]:
        run_client(executable)
