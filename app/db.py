import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT / "sql"

# Тестовые данные из задания (год условный)
SEED_RECEIPTS = [("2026-12-01", "Товар А", 1, 80000), ("2026-12-03", "Товар А", 3, 100000),
                 ("2026-12-04", "Товар Б", 5, 60000)]
SEED_SALES = [  # дата, площадка, товар, кол-во, цена, комиссия, логистика, реклама
    ("2026-12-05", "Ozon", "Товар А", 2, 150000, 30000, 10000, 15000),
    ("2026-12-06", "WB", "Товар А", 1, 150000, 15000, 5000, 10000),
    ("2026-12-07", "Ozon", "Товар Б", 2, 120000, 24000, 12000, 8000)]
SEED_LISTINGS = [("Товар А", "Ozon", "OZ-1001"), ("Товар А", "WB", "WB-555001"),
                 ("Товар Б", "Ozon", "OZ-2002")]


def sql(name):
    return (SQL_DIR / name).read_text(encoding="utf-8")


def connect(path):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(sql("schema.sql"))
    return conn


def product_id(conn, name):
    conn.execute("INSERT OR IGNORE INTO products(name) VALUES (?)", (name.strip(),))
    return conn.execute("SELECT id FROM products WHERE name=?", (name.strip(),)).fetchone()[0]


def seed(conn):
    from .fifo import rebuild
    with conn:
        for t in ("fifo_allocations", "sales", "receipts", "product_listings", "products"):
            conn.execute(f"DELETE FROM {t}")
        for d, n, q, c in SEED_RECEIPTS:
            conn.execute("INSERT INTO receipts(receipt_date,product_id,qty,unit_cost) VALUES (?,?,?,?)",
                         (d, product_id(conn, n), q, c))
        for d, m, n, q, p, com, lg, ad in SEED_SALES:
            conn.execute("INSERT INTO sales(sale_date,marketplace,product_id,qty,unit_price,commission,logistics,ads)"
                         " VALUES (?,?,?,?,?,?,?,?)", (d, m, product_id(conn, n), q, p, com, lg, ad))
        for n, m, e in SEED_LISTINGS:
            conn.execute("INSERT INTO product_listings(product_id,marketplace,external_id) VALUES (?,?,?)",
                         (product_id(conn, n), m, e))
        rebuild(conn)
