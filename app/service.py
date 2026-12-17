import re
from datetime import date

from . import db
from .fifo import rebuild

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _check_date(v):
    if not isinstance(v, str) or not DATE_RE.match(v):
        raise ValueError("Дата должна быть в формате ГГГГ-ММ-ДД")
    date.fromisoformat(v)
    return v


def _pos_int(v, name, min_=1):
    if isinstance(v, bool) or not isinstance(v, int) or v < min_:
        raise ValueError(f"Поле «{name}» должно быть целым числом ≥ {min_}")
    return v


def add_receipt(conn, d):
    with conn:  # транзакция: при нехватке остатка (задним числом) всё откатывается
        conn.execute("INSERT INTO receipts(receipt_date,product_id,qty,unit_cost) VALUES (?,?,?,?)",
                     (_check_date(d.get("date")), _product(conn, d), _pos_int(d.get("qty"), "Количество"),
                      _pos_int(d.get("unit_cost"), "Цена закупки", 0)))
        rebuild(conn)


def add_sale(conn, d):
    if d.get("marketplace") not in ("Ozon", "WB"):
        raise ValueError("Площадка: Ozon или WB")
    with conn:
        conn.execute("INSERT INTO sales(sale_date,marketplace,product_id,qty,unit_price,commission,logistics,ads)"
                     " VALUES (?,?,?,?,?,?,?,?)",
                     (_check_date(d.get("date")), d["marketplace"], _product(conn, d),
                      _pos_int(d.get("qty"), "Количество"), _pos_int(d.get("unit_price"), "Цена", 0),
                      _pos_int(d.get("commission", 0), "Комиссия", 0), _pos_int(d.get("logistics", 0), "Логистика", 0),
                      _pos_int(d.get("ads", 0), "Реклама", 0)))
        rebuild(conn)


def delete(conn, table, row_id):
    if table not in ("receipts", "sales"):
        raise ValueError("bad table")
    with conn:
        if table == "sales":
            conn.execute("DELETE FROM fifo_allocations WHERE sale_id=?", (row_id,))
        else:
            conn.execute("DELETE FROM fifo_allocations WHERE receipt_id=?", (row_id,))
        conn.execute(f"DELETE FROM {table} WHERE id=?", (row_id,))
        rebuild(conn)  # если удаление приёма ломает последующие продажи — откат


def _product(conn, d):
    name = (d.get("product") or "").strip()
    if not name:
        raise ValueError("Укажите товар")
    return db.product_id(conn, name)


# ---------- отчёты ----------
def _margin(profit, revenue):
    return round(profit / revenue * 100, 1) if revenue else None


def _agg(rows, key):
    res = {}
    for r in rows:
        a = res.setdefault(r[key], dict(name=r[key], qty=0, revenue=0, cogs=0, commission=0, logistics=0, ads=0,
                                        profit=0))
        for f in ("qty", "revenue", "cogs", "commission", "logistics", "ads", "profit"):
            a[f] += r[f]
    out = list(res.values())
    for a in out:
        a["expenses"] = a["commission"] + a["logistics"] + a["ads"]
        a["margin"] = _margin(a["profit"], a["revenue"])
    return sorted(out, key=lambda a: -a["profit"])


def stock(conn, date_to):
    rows = [dict(r) for r in conn.execute(db.sql("stock.sql"), {"date_to": date_to})]
    layers = [dict(r, value=r["remaining"] * r["unit_cost"]) for r in rows if r["remaining"] > 0]
    by = {}
    for l in layers:
        p = by.setdefault(l["product"], dict(product=l["product"], qty=0, value=0))
        p["qty"] += l["remaining"]
        p["value"] += l["value"]
    return dict(layers=layers, products=list(by.values()), total_value=sum(l["value"] for l in layers))


def summary(conn, date_from, date_to):
    rows = [dict(r) for r in conn.execute(db.sql("report_by_product_marketplace.sql"),
                                          {"date_from": date_from, "date_to": date_to})]
    tot = _agg([dict(r, k="all") for r in rows], "k")
    tot = tot[0] if tot else dict(qty=0, revenue=0, cogs=0, commission=0, logistics=0, ads=0, profit=0,
                                  expenses=0, margin=None)
    tot.pop("name", None)
    st = stock(conn, date_to)
    return dict(totals=tot, by_product=_agg(rows, "product"), by_marketplace=_agg(rows, "marketplace"),
                by_product_marketplace=rows, stock_value=st["total_value"], stock_qty=sum(p["qty"] for p in st["products"]))


def sale_rows(conn, date_from="0000-01-01", date_to="9999-12-31", product=None, marketplace=None):
    q = """SELECT s.id, s.sale_date, s.marketplace, p.name AS product, s.qty, s.unit_price, s.commission,
                  s.logistics, s.ads FROM sales s JOIN products p ON p.id=s.product_id
           WHERE s.sale_date BETWEEN ? AND ?"""
    args = [date_from, date_to]
    if product:
        q += " AND p.name=?"; args.append(product)
    if marketplace:
        q += " AND s.marketplace=?"; args.append(marketplace)
    out = []
    for r in conn.execute(q + " ORDER BY s.sale_date, s.id", args):
        r = dict(r)
        allocs = [dict(a) for a in conn.execute(
            """SELECT a.receipt_id, rc.receipt_date, a.qty, a.unit_cost FROM fifo_allocations a
               JOIN receipts rc ON rc.id=a.receipt_id WHERE a.sale_id=? ORDER BY rc.receipt_date, rc.id""", (r["id"],))]
        r["allocations"] = allocs
        r["revenue"] = r["qty"] * r["unit_price"]
        r["cogs"] = sum(a["qty"] * a["unit_cost"] for a in allocs)
        r["profit"] = r["revenue"] - r["cogs"] - r["commission"] - r["logistics"] - r["ads"]
        out.append(r)
    return out


def receipt_rows(conn, date_from="0000-01-01", date_to="9999-12-31"):
    return [dict(r) for r in conn.execute(
        """SELECT r.id, r.receipt_date, p.name AS product, r.qty, r.unit_cost,
                  r.qty - COALESCE((SELECT SUM(qty) FROM fifo_allocations WHERE receipt_id=r.id),0) AS remaining
           FROM receipts r JOIN products p ON p.id=r.product_id
           WHERE r.receipt_date BETWEEN ? AND ? ORDER BY r.receipt_date, r.id""", (date_from, date_to))]


def top_bounds(conn):
    r = conn.execute("""SELECT MIN(d) mn, MAX(d) mx FROM (SELECT receipt_date d FROM receipts
                        UNION ALL SELECT sale_date FROM sales)""").fetchone()
    return dict(min=r["mn"], max=r["mx"])
