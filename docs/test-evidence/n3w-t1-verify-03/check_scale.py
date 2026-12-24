"""[GPT] Seed with B, migrate with C, reopen with B. Only synthetic temp paths."""
import sqlite3
import sys
from pathlib import Path
from check_edges import canonical, post, rows, m

db = Path(sys.argv[1])
mode = sys.argv[2]
wal = Path(str(db) + "-wal")
if mode == "seed":
    assert not db.exists()
    with sqlite3.connect(db) as con:
        print(con.execute("pragma journal_mode=wal").fetchone())
else:
    assert db.exists()
with m.ReplayRegistry(db) as replay:
    c = canonical(replay)
    print(mode, "on open", len(rows(db)), replay._connection.execute("pragma journal_mode").fetchone())
    if mode == "migrate":
        assert rows(db) == list(range(1936, 2000))
    peak = [0, 0]
    start, stop = {"seed": (0, 2000), "migrate": (2000, 22000), "rollback": (22000, 22001)}[mode]
    if start:
        assert post(c, 0) == "rejected" and post(c, start - 1) == "duplicate"
    for seq in range(start, stop):
        assert post(c, seq) == "accepted"
        for i, path in enumerate((db, wal)):
            peak[i] = max(peak[i], path.stat().st_size if path.exists() else 0)
    assert post(c, stop - 2) in ("duplicate", "rejected")
    assert post(c, stop - 1) == "duplicate"
    print(mode, "end", len(rows(db)), "sampled peaks", peak)
    assert len(rows(db)) == {"seed": 2000, "migrate": 64, "rollback": 65}[mode]
