-- Все денежные суммы хранятся в копейках (INTEGER) — без ошибок округления float.
CREATE TABLE IF NOT EXISTS products (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
-- Один товар — разные идентификаторы на разных площадках
CREATE TABLE IF NOT EXISTS product_listings (
    id          INTEGER PRIMARY KEY,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    marketplace TEXT NOT NULL CHECK (marketplace IN ('Ozon','WB')),
    external_id TEXT NOT NULL,
    UNIQUE (marketplace, external_id)
);
-- Партии (FIFO-слои): каждая закупка — отдельная строка со своей ценой
CREATE TABLE IF NOT EXISTS receipts (
    id           INTEGER PRIMARY KEY,
    receipt_date TEXT    NOT NULL,           -- ISO YYYY-MM-DD
    product_id   INTEGER NOT NULL REFERENCES products(id),
    qty          INTEGER NOT NULL CHECK (qty > 0),
    unit_cost    INTEGER NOT NULL CHECK (unit_cost >= 0)
);
CREATE TABLE IF NOT EXISTS sales (
    id          INTEGER PRIMARY KEY,
    sale_date   TEXT    NOT NULL,
    marketplace TEXT    NOT NULL CHECK (marketplace IN ('Ozon','WB')),
    product_id  INTEGER NOT NULL REFERENCES products(id),
    qty         INTEGER NOT NULL CHECK (qty > 0),
    unit_price  INTEGER NOT NULL CHECK (unit_price >= 0),
    commission  INTEGER NOT NULL DEFAULT 0,  -- расходы, привязанные к продаже
    logistics   INTEGER NOT NULL DEFAULT 0,
    ads         INTEGER NOT NULL DEFAULT 0
);
-- Производная таблица: какие партии списаны под какую продажу.
-- Полностью пересобирается при любом изменении данных (идемпотентно, учитывает "задним числом").
CREATE TABLE IF NOT EXISTS fifo_allocations (
    sale_id    INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    receipt_id INTEGER NOT NULL REFERENCES receipts(id),
    qty        INTEGER NOT NULL,
    unit_cost  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sales_date ON sales(sale_date);
CREATE INDEX IF NOT EXISTS ix_alloc_sale ON fifo_allocations(sale_id);
CREATE INDEX IF NOT EXISTS ix_alloc_receipt ON fifo_allocations(receipt_id);
