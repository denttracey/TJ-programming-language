#!/usr/bin/env python3
"""Local-only HTTP/UDP protocol fixtures for the TJ BitTorrent examples."""
import socket
import subprocess
import sys
import threading
import time


def free_port(kind):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM if kind == "udp" else socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def run(binary, port):
    result = subprocess.run([binary, str(port)], capture_output=True, text=True, timeout=10)
    if result.returncode:
        raise RuntimeError(f"{binary} failed ({result.returncode}): {result.stdout}{result.stderr}")
    return result.stdout.strip()


def udp_tracker(binary):
    port = free_port("udp")
    peer = bytes.fromhex("c0a801011ae1")

    def serve():
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", port))
        sock.settimeout(8)
        try:
            for _ in range(2):
                data, addr = sock.recvfrom(4096)
                action, tx = int.from_bytes(data[8:12], "big"), data[12:16]
                if action == 0:
                    response = (0).to_bytes(4, "big") + tx + bytes.fromhex("0102030405060708")
                elif action == 1:
                    # BEP 15 announce request is exactly 98 bytes. The three
                    # transfer counters must each occupy eight bytes.
                    if len(data) != 98:
                        raise RuntimeError(f"UDP announce request must be 98 bytes, got {len(data)}")
                    if data[16:36] == bytes(20) or data[36:56] == bytes(20):
                        raise RuntimeError("UDP announce is missing info hash or peer ID")
                    response = ((1).to_bytes(4, "big") + tx + (1800).to_bytes(4, "big")
                                + (2).to_bytes(4, "big") + (3).to_bytes(4, "big") + peer)
                else:
                    raise RuntimeError(f"unexpected UDP tracker action {action}")
                sock.sendto(response, addr)
        finally:
            sock.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    time.sleep(0.03)
    output = run(binary, port)
    thread.join(2)
    return output


def http_tracker(binary):
    port = free_port("tcp")
    peer = bytes.fromhex("c0a801011ae1")
    body = b"d8:completei1e10:incompletei2e8:intervali1800e5:peers6:" + peer + b"e"

    def serve():
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen(1)
        sock.settimeout(8)
        try:
            conn, _ = sock.accept()
            conn.settimeout(3)
            conn.recv(8192)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode()
                         + b"\r\nConnection: close\r\n\r\n" + body)
            conn.close()
        finally:
            sock.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    time.sleep(0.03)
    output = run(binary, port)
    thread.join(2)
    return output


def dht(binary):
    port = free_port("udp")
    node = bytes.fromhex("0001020304050607080900010203040506070809")
    peer = bytes.fromhex("c0a801011ae1")
    ping = b"d1:rd2:id20:" + node + b"e1:t2:TI1:y1:re"
    get_peers = (b"d1:rd2:id20:" + node + b"5:token4:tokn6:valuesl6:" + peer
                 + b"ee1:t2:TJ1:y1:re")
    announce = b"d1:rd2:id20:" + node + b"e1:t2:TK1:y1:re"

    def serve():
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", port))
        sock.settimeout(8)
        try:
            for response in (ping, get_peers, announce):
                _, addr = sock.recvfrom(4096)
                sock.sendto(response, addr)
        finally:
            sock.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    time.sleep(0.03)
    output = run(binary, port)
    thread.join(2)
    return output


def main():
    if len(sys.argv) != 9:
        raise SystemExit("usage: bittorrent_network_integration.py NET0 UDP0 HTTP0 DHT0 NET2 UDP2 HTTP2 DHT2")
    binaries = sys.argv[1:]
    for index in (0, 4):
        print(run(binaries[index], 0).strip())
    for offset, compiler in ((1, "stage0"), (5, "stage2")):
        udp_bin, http_bin, dht_bin = binaries[offset:offset + 3]
        print(f"{compiler}:", udp_tracker(udp_bin), http_tracker(http_bin), dht(dht_bin))


if __name__ == "__main__":
    main()
