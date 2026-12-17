-- Основной отчёт: выручка, себестоимость (FIFO), расходы и прибыль в разрезе товар × площадка.
-- Параметры: :date_from, :date_to (ISO-даты, включительно).
WITH cogs AS (
    SELECT sale_id, SUM(qty * unit_cost) AS cogs
    FROM fifo_allocations
    GROUP BY sale_id
)
SELECT p.id                                   AS product_id,
       p.name                                 AS product,
       s.marketplace                          AS marketplace,
       SUM(s.qty)                             AS qty,
       SUM(s.qty * s.unit_price)              AS revenue,
       SUM(COALESCE(c.cogs, 0))               AS cogs,
       SUM(s.commission)                      AS commission,
       SUM(s.logistics)                       AS logistics,
       SUM(s.ads)                             AS ads,
       SUM(s.qty * s.unit_price - COALESCE(c.cogs, 0)
           - s.commission - s.logistics - s.ads) AS profit
FROM sales s
JOIN products p ON p.id = s.product_id
LEFT JOIN cogs c ON c.sale_id = s.id
WHERE s.sale_date BETWEEN :date_from AND :date_to
GROUP BY p.id, s.marketplace
ORDER BY profit DESC;
