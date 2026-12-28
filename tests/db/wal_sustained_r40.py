#!/usr/bin/env python3
"""Sustained cross-process WAL stress. Uses independent SQLite connections."""
import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time


def worker(args):
    role, path, ident, deadline, exe = args
    ident, deadline = int(ident), float(deadline)
    completed = retries = 0
    conn = None
    if role.startswith("sqlite"):
        conn = sqlite3.connect(path, isolation_level=None, timeout=.1)
        conn.execute("pragma wal_autocheckpoint=0")
    try:
        while time.monotonic() < deadline:
            try:
                if role == "tj":
                    value = f"v{completed + 1:08d}"
                    r = subprocess.run([exe, "update", path, str(ident), value],
                                       capture_output=True, text=True, timeout=30)
                    if r.returncode:
                        if any(x in r.stderr.lower() for x in
                               ("busy", "conflict", "changed", "changing", "checksum", "uninitialized")):
                            retries += 1
                            time.sleep(.002)
                            continue
                        raise RuntimeError(r.stderr)
                    completed += 1
                    time.sleep(.002)
                elif role == "sqlite-write":
                    conn.execute("update players set name=? where id=?",
                                 (f"v{completed + 1:08d}", ident))
                    completed += 1
                    time.sleep(.005)
                elif role == "sqlite-read":
                    conn.execute("begin")
                    a = conn.execute("select id,name from players order by id").fetchall()
                    time.sleep(.002)
                    b = conn.execute("select id,name from players order by id").fetchall()
                    if a != b:
                        raise AssertionError("Read snapshot changed")
                    conn.execute("rollback")
                    completed += 1
                    time.sleep(.005)
                else:
                    r = subprocess.run([exe, "truncate", path], capture_output=True,
                                       text=True, timeout=30)
                    if r.returncode:
                        if any(x in r.stderr.lower() for x in
                               ("busy", "active readers", "changed", "changing", "checksum", "uninitialized")):
                            retries += 1
                        else:
                            raise RuntimeError(r.stderr)
                    else:
                        completed += 1
                    time.sleep(.05)
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                    raise
                if conn and conn.in_transaction:
                    conn.rollback()
                retries += 1
                time.sleep(.002)
    finally:
        if conn:
            conn.close()
    print(json.dumps({"role": role, "id": ident, "completed": completed, "retries": retries}))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker(sys.argv[2:])
        return
    p = argparse.ArgumentParser()
    p.add_argument("executable", help="compiled examples/sqlite_shared_test.tj")
    p.add_argument("--seconds", type=float, default=300)
    p.add_argument("--tj-writers", type=int, default=4)
    p.add_argument("--sqlite-writers", type=int, default=2)
    p.add_argument("--readers", type=int, default=2)
    a = p.parse_args()
    if a.seconds <= 0 or min(a.tj_writers, a.sqlite_writers, a.readers) < 1:
        p.error("duration and worker counts must be positive")
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "stress.db")
        anchor = sqlite3.connect(db, isolation_level=None)
        anchor.execute("pragma journal_mode=wal")
        anchor.execute("pragma wal_autocheckpoint=0")
        anchor.execute("create table players(id integer primary key, name text)")
        n = a.tj_writers + a.sqlite_writers
        anchor.execute("begin")
        anchor.executemany("insert into players values (?,?)",
                           [(i, "v00000000") for i in range(1, n + 1)])
        anchor.execute("commit")
        deadline = time.monotonic() + a.seconds
        specs = [("tj", i + 1) for i in range(a.tj_writers)]
        specs += [("sqlite-write", a.tj_writers + i + 1) for i in range(a.sqlite_writers)]
        specs += [("sqlite-read", i) for i in range(a.readers)]
        specs += [("checkpoint", 0)]
        children = [subprocess.Popen([sys.executable, __file__, "--worker", role, db,
                                      str(i), str(deadline), a.executable],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    for role, i in specs]
        results = []
        try:
            for child in children:
                out, err = child.communicate(timeout=a.seconds + 60)
                if child.returncode:
                    raise RuntimeError(err)
                results.append(json.loads(out))
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        assert anchor.execute("pragma integrity_check").fetchone() == ("ok",)
        for r in results:
            if r["role"] in ("tj", "sqlite-write"):
                actual = anchor.execute("select name from players where id=?", (r["id"],)).fetchone()[0]
                assert actual == f"v{r['completed']:08d}", (r, actual)
        anchor.close()
        print(json.dumps({"seconds": a.seconds, "workers": results, "integrity": "ok"}, indent=2))


if __name__ == "__main__":
    main()
