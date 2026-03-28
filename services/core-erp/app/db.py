from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional


SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
  order_id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  sku TEXT NOT NULL,
  quantity INTEGER NOT NULL,
  unit_price REAL NOT NULL,
  run_id TEXT
);

CREATE TABLE IF NOT EXISTS inventory (
  sku TEXT PRIMARY KEY,
  quantity INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS purchase_orders (
  po_id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  sku TEXT NOT NULL,
  quantity INTEGER NOT NULL,
  unit_cost REAL NOT NULL,
  run_id TEXT
);

CREATE TABLE IF NOT EXISTS finance_postings (
  posting_id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  account TEXT NOT NULL,
  amount REAL NOT NULL,
  memo TEXT,
  run_id TEXT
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
    conn.executescript(
        """
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS inventory;
        DROP TABLE IF EXISTS purchase_orders;
        DROP TABLE IF EXISTS finance_postings;
        """
    )
    conn.executescript(SCHEMA)
    conn.commit()


def upsert_inventory(conn: sqlite3.Connection, sku: str, quantity: int) -> None:
    conn.execute(
        """
        INSERT INTO inventory(sku, quantity) VALUES (?, ?)
        ON CONFLICT(sku) DO UPDATE SET quantity=excluded.quantity
        """,
        (sku, quantity),
    )
    conn.commit()


def adjust_inventory(conn: sqlite3.Connection, sku: str, delta: int) -> int:
    row = conn.execute("SELECT quantity FROM inventory WHERE sku = ?", (sku,)).fetchone()
    current = int(row["quantity"]) if row else 0
    new_qty = current + int(delta)
    upsert_inventory(conn, sku, new_qty)
    return new_qty


def inventory_snapshot(conn: sqlite3.Connection) -> Dict[str, int]:
    rows = conn.execute("SELECT sku, quantity FROM inventory").fetchall()
    return {str(r["sku"]): int(r["quantity"]) for r in rows}


def counts(conn: sqlite3.Connection, run_id: Optional[str] = None) -> Dict[str, Any]:
    params: tuple[Any, ...] = ()
    where = ""
    if run_id is not None:
        where = " WHERE run_id = ?"
        params = (run_id,)

    def count(table: str) -> int:
        row = conn.execute(f"SELECT COUNT(*) AS c FROM {table}{where}", params).fetchone()
        return int(row["c"])

    return {
        "orders": count("orders"),
        "purchase_orders": count("purchase_orders"),
        "finance_postings": count("finance_postings"),
    }

