#!/usr/bin/env python3
import socket
import subprocess
import sys
import threading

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
                conn.settimeout(8)
                request = recv_exact(conn, 68)
                if request[:20] != bytes([19]) + PROTOCOL or request[28:48] != INFO_HASH:
                    raise RuntimeError("invalid client handshake")
                conn.sendall(bytes([19]) + PROTOCOL + b"\x00" * 8 + INFO_HASH + PEER_ID)
                interested = recv_exact(conn, 5)
                if interested != bytes.fromhex("0000000102"):
                    raise RuntimeError(f"expected interested, got {interested.hex()}")
                # Choke state, bitfield, and remote-interest state arrive together.
                conn.sendall(bytes.fromhex("0000000101" "0000000205c0" "0000000102"))
                keepalive = recv_exact(conn, 4)
                if keepalive != bytes.fromhex("00000000"):
                    raise RuntimeError(f"expected keepalive, got {keepalive.hex()}")
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=server, daemon=True)
    thread.start()
    proc = subprocess.run([binary, str(port)], text=True, capture_output=True, timeout=12)
    thread.join(timeout=9)
    listener.close()
    if thread.is_alive():
        raise RuntimeError("mock peer did not finish")
    if errors:
        raise RuntimeError(f"mock peer failed: {errors[0]}\nstdout={proc.stdout}\nstderr={proc.stderr}")
    if proc.returncode != 0 or "BitTorrent persistent peer sessions: PASS" not in proc.stdout:
        raise RuntimeError(f"{binary} failed ({proc.returncode})\nstdout={proc.stdout}\nstderr={proc.stderr}")
    print(f"{binary}: peer state persistence, rehydration, and keepalive: PASS")


if __name__ == "__main__":
    for executable in sys.argv[1:]:
        run_client(executable)
