import unittest

from app import db, service
from app.fifo import InsufficientStock, allocate


def fresh():
    conn = db.connect(":memory:")
    db.seed(conn)
    return conn


class FifoTests(unittest.TestCase):
    def test_fifo_allocation_spans_layers(self):
        conn = fresh()
        sales = {s["id"]: s for s in service.sale_rows(conn)}
        s1, s2, s3 = (sales[i] for i in sorted(sales))
        self.assertEqual(s1["cogs"], 80000 + 100000)  # 1 шт. по 800 + 1 шт. по 1000
        self.assertEqual(s2["cogs"], 100000)
        self.assertEqual(s3["cogs"], 2 * 60000)

    def test_totals_stock_and_margin(self):
        conn = fresh()
        s = service.summary(conn, "2026-12-01", "2026-12-31")
        t = s["totals"]
        self.assertEqual(t["revenue"], 690000)
        self.assertEqual(t["cogs"], 400000)
        self.assertEqual(t["expenses"], 55000 + 30000 + 44000)
        self.assertEqual(t["profit"], 161000)
        self.assertEqual(t["margin"], 23.3)
        self.assertEqual(s["stock_value"], 100000 + 3 * 60000)  # А: 1×1000, Б: 3×600

    def test_period_filter(self):
        conn = fresh()
        s = service.summary(conn, "2026-12-06", "2026-12-06")
        self.assertEqual(s["totals"]["revenue"], 150000)
        self.assertEqual(s["totals"]["profit"], 150000 - 100000 - 30000)

    def test_adding_data_recalculates(self):
        conn = fresh()
        # Задним числом дешёвая партия: списание первых продаж меняется
        service.add_receipt(conn, dict(date="2026-11-30", product="Товар А", qty=2, unit_cost=50000))
        sales = service.sale_rows(conn)
        self.assertEqual(sales[0]["cogs"], 2 * 50000)
        self.assertEqual(sales[1]["cogs"], 80000)
        # Новая продажа
        service.add_sale(conn, dict(date="2026-12-10", marketplace="WB", product="Товар Б", qty=3,
                                    unit_price=130000))
        self.assertEqual(service.stock(conn, "2026-12-31")["products"][0]["product"], "Товар А")
        self.assertEqual(sum(p["qty"] for p in service.stock(conn, "2026-12-31")["products"]), 3)

    def test_oversell_rejected_and_rolled_back(self):
        conn = fresh()
        with self.assertRaises(InsufficientStock):
            service.add_sale(conn, dict(date="2026-12-10", marketplace="Ozon", product="Товар Б", qty=4,
                                        unit_price=1))
        self.assertEqual(len(service.sale_rows(conn)), 3)

    def test_pure_allocate_order_same_day(self):
        # приход и продажа в один день: приход обрабатывается первым
        out = allocate([(1, "2026-01-01", 1, 1, 10)], [(1, "2026-01-01", 1, 1)])
        self.assertEqual(out, [(1, 1, 1, 10)])


if __name__ == "__main__":
    unittest.main()
