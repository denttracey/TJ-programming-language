#!/usr/bin/env python3
"""End-to-end local SQL and RESP benchmarks. No external Python packages."""
import argparse
import contextlib
import json
from pathlib import Path
import platform
import shutil
import statistics
import socket
import sqlite3
import subprocess
import tempfile
import time


def timed(fn):
    start = time.perf_counter()
    result = fn()
    return {"seconds": round(time.perf_counter() - start, 6), "result": result}


def seed(path, rows, frames):
    c = sqlite3.connect(path, isolation_level=None)
    c.execute("pragma journal_mode=wal")
    c.execute("pragma synchronous=full")
    c.execute("pragma wal_autocheckpoint=0")
    c.execute("create table players(id integer primary key,name text)")
    c.execute("begin")
    c.executemany("insert into players values (?,?)",
                  ((i, "v00000000") for i in range(1, rows + 1)))
    c.execute("commit")
    c.execute("pragma wal_checkpoint(truncate)")
    for n in range(frames):
        c.execute("update players set name=? where id=1", (f"v{n + 1:08d}",))
    return c


def tj_call(exe, mode, db, *args):
    return subprocess.run([exe, mode, str(db), *map(str, args)], check=True,
                          capture_output=True, text=True, timeout=300).stdout.strip()


def sql_bench(root, a, rows):
    db = root / f"sql-{rows}.db"
    c = seed(db, rows, a.wal_frames)
    try:
        def tj_reads(exe):
            for _ in range(a.reads):
                assert tj_call(exe, "read", db) == str(rows)
            return a.reads

        def sqlite_reads():
            for _ in range(a.reads):
                assert c.execute("select count(*) from players").fetchone() == (rows,)
            return a.reads

        result = {"rows": rows, "initial_wal_bytes": Path(str(db) + "-wal").stat().st_size,
                  "tj_snapshot_count": timed(lambda: tj_reads(a.tj)),
                  "sqlite_count": timed(sqlite_reads)}
        if a.baseline:
            result["r39_snapshot_count"] = timed(lambda: tj_reads(a.baseline))

        def tj_writes():
            for n in range(a.writes):
                tj_call(a.tj, "update", db, 2, f"v{n + 1:08d}")
            return a.writes

        result["tj_update"] = timed(tj_writes)
        assert c.execute("pragma integrity_check").fetchone() == ("ok",)
    finally:
        c.close()
    ref = seed(root / f"ref-{rows}.db", rows, a.wal_frames)
    try:
        def sqlite_writes():
            for n in range(a.writes):
                ref.execute("update players set name=? where id=2", (f"v{n + 1:08d}",))
            return a.writes
        result["sqlite_update"] = timed(sqlite_writes)
    finally:
        ref.close()
    return result


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def server(command, port):
    p = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(200):
            if p.poll() is not None:
                raise RuntimeError(f"server exited {p.returncode}")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=.1):
                    break
            except OSError:
                time.sleep(.025)
        else:
            raise RuntimeError("server startup timeout")
        yield
    finally:
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def encode(parts):
    return (b"*" + str(len(parts)).encode() + b"\r\n" +
            b"".join(b"$" + str(len(p)).encode() + b"\r\n" + p + b"\r\n" for p in parts))


def reply(stream):
    line = stream.readline()
    if not line or not line.endswith(b"\r\n"):
        raise RuntimeError("truncated RESP reply")
    if line[:1] == b"$":
        size = int(line[1:-2])
        if size < 0:
            return None
        data = stream.read(size + 2)
        if len(data) != size + 2 or data[-2:] != b"\r\n":
            raise RuntimeError("truncated bulk reply")
        return data[:-2]
    if line[:1] == b"+":
        return line[1:-2]
    if line[:1] == b":":
        return int(line[1:-2])
    raise RuntimeError(f"unexpected RESP reply {line!r}")


def resp_work(port, keys):
    with socket.create_connection(("127.0.0.1", port), timeout=30) as s:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with s.makefile("rb") as stream:
            for op in (b"SET", b"GET"):
                for start in range(0, keys, 100):
                    batch = range(start, min(start + 100, keys))
                    req = []
                    for i in batch:
                        key, value = f"k{i}".encode(), f"value{i}".encode()
                        req.append(encode([op, key, value] if op == b"SET" else [op, key]))
                    s.sendall(b"".join(req))
                    for i in batch:
                        assert reply(stream) == (b"OK" if op == b"SET" else f"value{i}".encode())
    return keys * 2


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tj", required=True, help="compiled sqlite_shared_test executable")
    p.add_argument("--tj-redis", required=True, help="compiled redis_server executable")
    p.add_argument("--baseline", help="optional R39 sqlite_shared_test executable")
    p.add_argument("--redis-server", default=shutil.which("redis-server"))
    p.add_argument("--rows", nargs="+", type=int, default=[1000, 10000])
    p.add_argument("--wal-frames", type=int, default=5000)
    p.add_argument("--reads", type=int, default=5)
    p.add_argument("--writes", type=int, default=10)
    p.add_argument("--redis-keys", type=int, default=1000)
    p.add_argument("--trials", type=int, default=3)
    a = p.parse_args()
    if a.trials < 1 or min(a.rows + [a.reads, a.writes, a.redis_keys]) < 1 or a.wal_frames < 0:
        p.error("invalid benchmark sizes")
    with tempfile.TemporaryDirectory() as tmp:
        trials = []
        for trial in range(a.trials):
            root = Path(tmp) / str(trial)
            root.mkdir()
            result = {"sql": [sql_bench(root, a, rows) for rows in a.rows], "resp": {}}
            port = free_port()
            with server([a.tj_redis, str(port)], port):
                result["resp"]["tj"] = timed(lambda: resp_work(port, a.redis_keys))
            if a.redis_server:
                port = free_port()
                with server([a.redis_server, "--bind", "127.0.0.1", "--port", str(port),
                             "--save", "", "--appendonly", "no", "--dir", str(root)], port):
                    result["resp"]["redis"] = timed(lambda: resp_work(port, a.redis_keys))
            else:
                result["resp"]["redis"] = "unavailable: supply --redis-server"
            trials.append(result)
        medians = []
        for i, rows in enumerate(a.rows):
            item = {"rows": rows}
            for name in ("tj_snapshot_count", "sqlite_count", "r39_snapshot_count",
                         "tj_update", "sqlite_update"):
                if name in trials[0]["sql"][i]:
                    item[name + "_seconds"] = statistics.median(t["sql"][i][name]["seconds"] for t in trials)
            medians.append(item)
        resp = {name + "_seconds": statistics.median(t["resp"][name]["seconds"] for t in trials)
                for name in ("tj", "redis") if isinstance(trials[0]["resp"][name], dict)}
        print(json.dumps({"platform": platform.platform(), "sqlite_version": sqlite3.sqlite_version,
                          "trials": trials, "median_sql": medians, "median_resp": resp,
                          "redis_available": bool(a.redis_server)}, indent=2))


if __name__ == "__main__":
    main()
