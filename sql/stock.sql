-- Остатки на дату :date_to: оставшаяся часть каждой партии (FIFO-слоя).
SELECT r.id AS receipt_id, r.receipt_date, p.id AS product_id, p.name AS product,
       r.unit_cost,
       r.qty - COALESCE((SELECT SUM(a.qty) FROM fifo_allocations a
                         JOIN sales s ON s.id = a.sale_id
                         WHERE a.receipt_id = r.id AND s.sale_date <= :date_to), 0) AS remaining
FROM receipts r JOIN products p ON p.id = r.product_id
WHERE r.receipt_date <= :date_to
ORDER BY p.name, r.receipt_date, r.id;
