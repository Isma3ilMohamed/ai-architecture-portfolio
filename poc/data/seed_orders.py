"""Mock Tawreed data: two retailers, their distributors and a few orders.

In the real system these rows live in the Tawreed backend and are read live by the Read-only
lookup. Here they are a SQLite file rebuilt by `python -m assist ingest`.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

RETAILERS = [
    # retailer_id, shop name, distributor (matches the document audience "distributor:<id>")
    ("R-1001", "El-Baraka Market, Tanta", "al-nour", "Al-Nour"),
    ("R-2002", "Salam Grocery, Mansoura", "al-hoda", "Al-Hoda"),
]

ORDERS = [
    # order_id, retailer_id, status, expected_delivery, total_egp
    ("O-5531", "R-1001", "out_for_delivery", "2026-12-17", 2350),
    ("O-5502", "R-1001", "delivered", "2026-12-10", 1800),
    ("O-9001", "R-2002", "confirmed", "2026-12-19", 4100),
]


def seed(path: Path) -> None:
    conn = sqlite3.connect(path)
    with conn:
        conn.executescript("""
            DROP TABLE IF EXISTS retailers;
            DROP TABLE IF EXISTS orders;
            CREATE TABLE retailers (retailer_id TEXT PRIMARY KEY, shop TEXT, distributor_id TEXT,
                                    distributor_name TEXT);
            CREATE TABLE orders (order_id TEXT PRIMARY KEY, retailer_id TEXT NOT NULL, status TEXT NOT NULL,
                                 expected_delivery TEXT, total_egp INTEGER);
        """)
        conn.executemany("INSERT INTO retailers VALUES (?, ?, ?, ?)", RETAILERS)
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?)", ORDERS)
    conn.close()


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / ".data" / "orders.db"
    out.parent.mkdir(exist_ok=True)
    seed(out)
    print(f"seeded {out}")
