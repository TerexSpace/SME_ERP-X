from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional


SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger_entries (
  idx INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,
  event_id TEXT NOT NULL,
  event_type TEXT NOT NULL,
  run_id TEXT,
  prev_hash TEXT NOT NULL,
  hash TEXT NOT NULL,
  event_json TEXT NOT NULL
);
"""


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def reset(conn: sqlite3.Connection) -> None:
    conn.executescript("DROP TABLE IF EXISTS ledger_entries;")
    conn.executescript(SCHEMA)
    conn.commit()


def last_entry(conn: sqlite3.Connection) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM ledger_entries ORDER BY idx DESC LIMIT 1").fetchone()


def insert_entry(conn: sqlite3.Connection, entry: Dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO ledger_entries(idx, ts, event_id, event_type, run_id, prev_hash, hash, event_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(entry["idx"]),
            str(entry["ts"]),
            str(entry["event_id"]),
            str(entry["event_type"]),
            entry.get("run_id"),
            str(entry["prev_hash"]),
            str(entry["hash"]),
            str(entry["event_json"]),
        ),
    )
    conn.commit()


def stats(conn: sqlite3.Connection, run_id: Optional[str] = None) -> Dict[str, Any]:
    where = ""
    params: tuple[Any, ...] = ()
    if run_id is not None:
        where = " WHERE run_id = ?"
        params = (run_id,)
    row = conn.execute(f"SELECT COUNT(*) AS c FROM ledger_entries{where}", params).fetchone()
    count = int(row["c"])
    last = last_entry(conn)
    return {
        "entries": count,
        "last_idx": int(last["idx"]) if last else None,
        "last_hash": str(last["hash"]) if last else None,
    }


def iter_entries(conn: sqlite3.Connection):
    return conn.execute("SELECT * FROM ledger_entries ORDER BY idx ASC")

