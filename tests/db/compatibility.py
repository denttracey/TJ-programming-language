#!/usr/bin/env python3
"""Test TJ database previews using Python's SQLite and a RESP socket client.
Python and sqlite3 are test-only tools. Neither is used by the TJ engines.
"""
import argparse
import os
from pathlib import Path
import socket
import sqlite3
import struct
import subprocess
import tempfile
import time

p = argparse.ArgumentParser()
p.add_argument("--sqlite-reader", required=True)
p.add_argument("--redis-server", required=True)
p.add_argument("--sqlite-query", required=True)
p.add_argument("--sqlite-snapshot", required=True)
p.add_argument("--redis-aof", required=True)
p.add_argument("--sqlite-session", required=True)
a = p.parse_args()


def expected_row(row):
    rowid, *values = row
    parts = [str(rowid)]
    for value in values:
        if value is None:
            parts.append("null:")
        elif isinstance(value, int):
            parts.append("integer:" + str(value))
        elif isinstance(value, float):
            parts.append("real:" + struct.pack(">d", value).hex())
        elif isinstance(value, str):
            parts.append("text:" + value.encode().hex())
        else:
            parts.append("blob:" + value.hex())
    return "|".join(parts)


with tempfile.TemporaryDirectory() as tmp:
    for page_size in (512, 4096, 65536):
        path = str(Path(tmp) / f"sample-{page_size}.db")
        con = sqlite3.connect(path)
        con.execute(f"PRAGMA page_size={page_size}")
        con.execute("CREATE TABLE sample (a, b, c, d, e)")
        rows = [(None, -9223372036854775808, "héllo\x00world", b"\x00\xff", -1.25),
                (0, 9223372036854775807, "", b"", 0.0)]
        rows += [(i, -i * 100000, "row" + str(i), bytes([i % 256]) * (i % 30), i / 8)
                 for i in range(350)]
        rows.append((1, 2, "overflow", b"x" * 70000, None))
        con.executemany("INSERT INTO sample VALUES (?,?,?,?,?)", rows)
        con.execute("INSERT INTO sample(rowid,a,b,c,d,e) VALUES (?,?,?,?,?,?)",
                    (-5, "negative rowid", None, None, None, None))
        for rowid in (-(2**63), 2**56, 2**63 - 1):
            con.execute("INSERT INTO sample(rowid,a,b,c,d,e) VALUES (?,?,?,?,?,?)",
                        (rowid, "boundary", None, None, None, None))
        con.commit()
        expected = [expected_row(row) for row in con.execute(
            "SELECT rowid,a,b,c,d,e FROM sample ORDER BY rowid")]
        con.close()
        actual = subprocess.check_output([a.sqlite_reader, path, "sample"], text=True).splitlines()
        if actual != expected:
            for i, (x, y) in enumerate(zip(actual, expected)):
                if x != y:
                    raise AssertionError(f"page size {page_size}, row {i}: {x[:100]!r} != {y[:100]!r}")
            raise AssertionError(f"row counts differ {len(actual)} != {len(expected)}")
        print(f"SQLite snapshot page_size={page_size}: {len(expected)} rows PASS")

    query_db = str(Path(tmp) / "query.db")
    with sqlite3.connect(query_db) as con:
        con.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT)")
        con.executemany("INSERT INTO people VALUES (?, ?)", [(1, "Ada"), (2, "Grace"), (3, "Ada")])
    sql = "SELECT id,name FROM people WHERE name = ? LIMIT 1"
    actual = subprocess.check_output([a.sqlite_query, query_db, sql, "Ada"], text=True).strip()
    assert actual == "1|integer:1|text:416461", actual
    snapshot = str(Path(tmp) / "snapshot.db")
    subprocess.run([a.sqlite_snapshot, snapshot], check=True, capture_output=True)
    with sqlite3.connect(snapshot) as con:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert con.execute("SELECT * FROM people").fetchall() == [(1, "Ada"), (2, "Grace")]
        assert con.execute("SELECT rowid,* FROM typed ORDER BY rowid").fetchall() == [
            (-(2**63), None, -(2**63), b"\x00\xff", -1.25),
            (2**63 - 1, "é", 2**63 - 1, b"", None),
        ]
        con.execute("INSERT INTO people VALUES (3, 'Linus')")
        con.commit()
    print("SQLite SELECT and writable exported snapshot: PASS")
    workspace = str(Path(tmp) / "workspace.db")
    subprocess.run([a.sqlite_session, workspace], check=True, capture_output=True)
    with sqlite3.connect(workspace) as con:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert con.execute("SELECT * FROM players").fetchall() == [(1, "Ada"), (2, "Linus")]
    print("SQLite SQL workspace transactions: PASS")
    aof = str(Path(tmp) / "data.aof")
    subprocess.run([a.redis_aof, aof], check=True, capture_output=True)
    assert b"$3\r\nSET\r\n" in Path(aof).read_bytes()
    print("Redis AOF roundtrip: PASS")

    def request(*args):
        args = [v if isinstance(v, bytes) else str(v).encode() for v in args]
        return b"*" + str(len(args)).encode() + b"\r\n" + b"".join(
            b"$" + str(len(v)).encode() + b"\r\n" + v + b"\r\n" for v in args)

    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    server = subprocess.Popen([a.redis_server, str(port)], stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            try:
                sock = socket.create_connection(("127.0.0.1", port), timeout=1)
                break
            except OSError:
                if server.poll() is not None:
                    raise RuntimeError(server.stderr.read().decode())
                time.sleep(0.05)
        else:
            raise RuntimeError("server startup timeout")
        with sock:
            sock.settimeout(5)
            # An idle first client must not block another connection.
            with socket.create_connection(("127.0.0.1", port), timeout=2) as other:
                other.sendall(request("PING"))
                assert other.recv(7) == b"+PONG\r\n"
            stream = sock.makefile("rb")
            def reply():
                line = stream.readline()
                if not line.endswith(b"\r\n"):
                    raise AssertionError(f"invalid reply {line!r}")
                if line.startswith(b"$"):
                    n = int(line[1:-2])
                    return line if n < 0 else line + stream.read(n + 2)
                if line.startswith(b"*"):
                    return line + b"".join(reply() for _ in range(int(line[1:-2])))
                if line.startswith(b"%"):
                    return line + b"".join(reply() for _ in range(2 * int(line[1:-2])))
                if line.startswith(b"~"):
                    return line + b"".join(reply() for _ in range(int(line[1:-2])))
                return line
            cases = [
                (("PING",), b"+PONG\r\n"),
                (("CLIENT", "SETINFO", "LIB-NAME", "test"), b"+OK\r\n"),
                (("SET", b"k\x00", b"\x00\xff"), b"+OK\r\n"),
                (("GET", b"k\x00"), b"$2\r\n\x00\xff\r\n"),
                (("SET", "n", "41"), b"+OK\r\n"),
                (("INCR", "n"), b":42\r\n"),
                (("HSET", "h", "a", "1", "b", "2"), b":2\r\n"),
                (("HGET", "h", "a"), b"$1\r\n1\r\n"),
                (("HDEL", "h", "a"), b":1\r\n"),
                (("LPUSH", "l", "a", "b"), b":2\r\n"),
                (("LRANGE", "l", "0", "-1"), b"*2\r\n$1\r\nb\r\n$1\r\na\r\n"),
                (("RPOP", "l"), b"$1\r\na\r\n"),
                (("SADD", "s", "a", "a", "b"), b":2\r\n"),
                (("SISMEMBER", "s", "a"), b":1\r\n"),
                (("GET", "s"), b"-WRONGTYPE Operation against a key holding the wrong kind of value\r\n"),
                (("PEXPIRE", "n", "0"), b":1\r\n"),
                (("GET", "n"), b"$-1\r\n"),
                (("MULTI",), b"+OK\r\n"),
                (("SET", "tx", "1"), b"+QUEUED\r\n"),
                (("INCR", "tx"), b"+QUEUED\r\n"),
                (("EXEC",), b"*2\r\n+OK\r\n:2\r\n"),
                (("GET", "tx"), b"$1\r\n2\r\n"),
                (("MULTI",), b"+OK\r\n"),
                (("GET",), b"-ERR wrong number of arguments for 'get' command\r\n"),
                (("EXEC",), b"-EXECABORT Transaction discarded because of previous errors.\r\n"),
            ]
            # Pipeline commands and split the first frame across writes.
            data = b"".join(request(*cmd) for cmd, _ in cases)
            sock.sendall(data[:3])
            sock.sendall(data[3:])
            for cmd, expected in cases:
                actual = reply()
                if actual != expected:
                    raise AssertionError(f"{cmd}: {actual!r} != {expected!r}")
            sock.sendall(request("WATCH", "tx"))
            assert reply() == b"+OK\r\n"
            with socket.create_connection(("127.0.0.1", port), timeout=2) as other:
                other.sendall(request("SET", "tx", "changed"))
                assert other.recv(5) == b"+OK\r\n"
            sock.sendall(request("MULTI") + request("GET", "tx") + request("EXEC"))
            assert [reply(), reply(), reply()] == [b"+OK\r\n", b"+QUEUED\r\n", b"*-1\r\n"]
            sock.sendall(request("HELLO", "3"))
            assert reply().startswith(b"%7\r\n")
            sock.sendall(request("GET", "missing") + request("HGETALL", "h") + request("SMEMBERS", "s"))
            assert reply() == b"_\r\n"
            assert reply() == b"%1\r\n$1\r\nb\r\n$1\r\n2\r\n"
            assert reply().startswith(b"~2\r\n")
        print(f"Redis RESP2 socket pipeline: {len(cases)} commands PASS")
    finally:
        server.terminate()
        server.wait(timeout=5)
