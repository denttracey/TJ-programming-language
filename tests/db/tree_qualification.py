#!/usr/bin/env python3
"""Check a TJ-built database with the standard Python SQLite binding."""
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / "tree.db"
    subprocess.run([sys.argv[1], str(path)], check=True, timeout=240)
    assert path.stat().st_size > 2 * 1024 * 1024
    connection = sqlite3.connect(path)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert connection.execute("SELECT count(*) FROM players").fetchone() == (3000,)
        assert connection.execute("SELECT length(data), length(name) FROM players WHERE id=100").fetchone()[0] == (100 % 17) * 70
        assert connection.execute("SELECT length(name) FROM players WHERE id=100").fetchone()[0] >= 6000
        count = connection.execute("SELECT count(*) FROM players INDEXED BY idx_name WHERE name='player-1'").fetchone()[0]
        assert count == sum(i % 127 == 1 for i in range(1, 3001))
        assert connection.execute("SELECT id FROM players INDEXED BY idx_id_name WHERE id=100").fetchone() == (100,)
    finally:
        connection.close()
    print("SQLite multi-page table, index and overflow integrity: PASS")
