#!/usr/bin/env python3
import socket
import subprocess
import sys
import threading

INFO_HASH = bytes.fromhex("0123456789012345678901234567890123456789")
PEER_ID = bytes.fromhex("2d544a303030312d313233343536373839303132")
PROTOCOL = b"BitTorrent protocol"
DATA = {0: b"abcd", 1: b"EFGH"}


def recv_exact(conn, count):
    data = bytearray()
    while len(data) < count:
        part = conn.recv(count - len(data))
        if not part:
            raise RuntimeError("connection closed early")
        data.extend(part)
    return bytes(data)


def run_client(binary):
    listeners = []
    ports = []
    errors = []
    threads = []
    for peer_number in range(2):
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listeners.append(listener)
        ports.append(listener.getsockname()[1])

        def server(sock=listener, expected_piece=peer_number):
            try:
                conn, _ = sock.accept()
                with conn:
                    conn.settimeout(8)
                    handshake = recv_exact(conn, 68)
                    if handshake[:20] != bytes([19]) + PROTOCOL or handshake[28:48] != INFO_HASH:
                        raise RuntimeError("invalid client handshake")
                    conn.sendall(bytes([19]) + PROTOCOL + b"\x00" * 8 + INFO_HASH + PEER_ID)
                    # Unchoke followed by a bitfield advertising both pieces.
                    conn.sendall(bytes.fromhex("0000000101" "0000000205c0"))
                    request = recv_exact(conn, 17)
                    if request[:5] != bytes.fromhex("0000000d06"):
                        raise RuntimeError(f"expected block request, got {request.hex()}")
                    piece = int.from_bytes(request[5:9], "big")
                    begin = int.from_bytes(request[9:13], "big")
                    length = int.from_bytes(request[13:17], "big")
                    if piece != expected_piece or begin != 0 or length != 4:
                        raise RuntimeError(f"peer {expected_piece} got unexpected request {piece}/{begin}/{length}")
                    payload = piece.to_bytes(4, "big") + begin.to_bytes(4, "big") + DATA[piece]
                    conn.sendall((len(payload) + 1).to_bytes(4, "big") + b"\x07" + payload)
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=server, daemon=True)
        thread.start()
        threads.append(thread)

    proc = subprocess.run([binary, str(ports[0]), str(ports[1])], text=True, capture_output=True, timeout=15)
    for thread in threads:
        thread.join(timeout=10)
    for listener in listeners:
        listener.close()
    if errors:
        raise RuntimeError(f"mock peer failed: {errors[0]}\nclient stdout={proc.stdout}\nclient stderr={proc.stderr}")
    if proc.returncode != 0 or "BitTorrent multi-peer block download: PASS" not in proc.stdout:
        raise RuntimeError(f"{binary} failed ({proc.returncode})\nstdout={proc.stdout}\nstderr={proc.stderr}")
    print(f"{binary}: two-peer requests, blocks, SHA-1 and file assembly: PASS")


if __name__ == "__main__":
    for executable in sys.argv[1:]:
        run_client(executable)
