"""Расчёт себестоимости методом FIFO.

Полный детерминированный пересчёт по всей истории: события сортируются по (дата, приход раньше расхода, id),
поэтому поступление или продажа, добавленные задним числом, корректно меняют все последующие списания.
"""
from collections import defaultdict, deque


class InsufficientStock(ValueError):
    pass


def allocate(receipts, sales):
    """receipts: [(id, date, product_id, qty, unit_cost)], sales: [(id, date, product_id, qty)].
    Возвращает [(sale_id, receipt_id, qty, unit_cost)]. Бросает InsufficientStock, если товара не хватает."""
    events = [(r[1], 0, r[0], r) for r in receipts] + [(s[1], 1, s[0], s) for s in sales]
    events.sort(key=lambda e: e[:3])
    layers = defaultdict(deque)  # product_id -> очередь [receipt_id, остаток, цена]
    out = []
    for _date, kind, _id, ev in events:
        if kind == 0:
            layers[ev[2]].append([ev[0], ev[3], ev[4]])
            continue
        sale_id, date, pid, need = ev
        q = layers[pid]
        while need > 0:
            if not q:
                raise InsufficientStock(f"Недостаточно остатка: товар id={pid}, продажа #{sale_id} от {date}, "
                                        f"не хватает {need} шт.")
            layer = q[0]
            take = min(need, layer[1])
            out.append((sale_id, layer[0], take, layer[2]))
            layer[1] -= take
            need -= take
            if layer[1] == 0:
                q.popleft()
    return out


def rebuild(conn):
    receipts = [tuple(r) for r in conn.execute(
        "SELECT id, receipt_date, product_id, qty, unit_cost FROM receipts")]
    sales = [tuple(r) for r in conn.execute("SELECT id, sale_date, product_id, qty FROM sales")]
    rows = allocate(receipts, sales)
    conn.execute("DELETE FROM fifo_allocations")
    conn.executemany("INSERT INTO fifo_allocations(sale_id,receipt_id,qty,unit_cost) VALUES (?,?,?,?)", rows)
