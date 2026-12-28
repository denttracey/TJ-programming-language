#!/usr/bin/env python3
import socket, subprocess, sys, threading

INFO_HASH = bytes.fromhex('0123456789012345678901234567890123456789')
PEER_ID = bytes.fromhex('2d544a303030312d313233343536373839303132')
PROTO = b'BitTorrent protocol'

def exact(conn, count):
    data = b''
    while len(data) < count:
        part = conn.recv(count - len(data))
        if not part:
            raise RuntimeError('peer closed before expected data')
        data += part
    return data

def run(binary):
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    errors = []
    def serve():
        try:
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(8)
                hello = exact(conn, 68)
                if hello[:20] != bytes([19]) + PROTO or hello[28:48] != INFO_HASH:
                    raise RuntimeError('invalid handshake')
                conn.sendall(bytes([19]) + PROTO + b'\x00' * 8 + INFO_HASH + PEER_ID)
                interested = exact(conn, 5)
                if interested != bytes.fromhex('0000000102'):
                    raise RuntimeError(f'expected interested, got {interested.hex()}')
                # Bitfield -> unchoke -> choke in one socket write. TJ must
                # schedule on the unchoke before applying the later choke.
                conn.sendall(bytes.fromhex('000000020580' '0000000101' '0000000100'))
                request = exact(conn, 17)
                if request != bytes.fromhex('0000000d06000000000000000000000004'):
                    raise RuntimeError(f'expected block request, got {request.hex()}')
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    proc = subprocess.run([binary, str(port)], text=True, capture_output=True, timeout=12)
    thread.join(timeout=9)
    listener.close()
    if thread.is_alive():
        raise RuntimeError('mock peer did not finish')
    if errors:
        raise RuntimeError(f'{binary}: {errors[0]}\nstdout={proc.stdout}\nstderr={proc.stderr}')
    if proc.returncode or 'ordered unchoke scheduling: PASS' not in proc.stdout:
        raise RuntimeError(f'{binary} failed ({proc.returncode})\nstdout={proc.stdout}\nstderr={proc.stderr}')
    print(f'{binary}: ordered unchoke scheduling: PASS')

if __name__ == '__main__':
    for exe in sys.argv[1:]:
        run(exe)
