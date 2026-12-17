# Задание 1. Архитектура и структура данных

## Схема архитектуры

```mermaid
flowchart LR
  subgraph Sources[Источники]
    OZ[Ozon API] --- WB[Wildberries API] --- ERP[Закупки / ручной ввод]
  end
  subgraph Ingest[Слой интеграции]
    CON[Коннекторы Ozon / WB<br/>pull по расписанию + вебхуки] --> RAW[(raw_events<br/>сырые ответы, hash, версия)]
    RAW --> NORM[Нормализация + идемпотентный upsert]
  end
  subgraph Core[Ядро: единые данные]
    DB[(PostgreSQL<br/>products, receipts, sales,<br/>finance_operations)]
    FIFO[Движок FIFO<br/>пересчёт с даты изменения]
    DB <--> FIFO
    MART[(Витрины / materialized views)]
    DB --> MART
  end
  subgraph Modules[Модули — читают ядро через API/события]
    A[Аналитика / дашборд] --- B[Закупки] --- C[Склад] --- D[ИИ-ассистенты и агенты]
  end
  Sources --> CON
  ERP --> DB
  NORM --> DB
  MART --> A
  DB --> B & C & D
```

Прототип = ядро в миниатюре: SQLite вместо PostgreSQL, Python stdlib HTTP-сервер, имитация данных вместо коннекторов.

## Сущности и связи

```mermaid
erDiagram
  PRODUCTS ||--o{ PRODUCT_LISTINGS : "ID на площадках"
  PRODUCTS ||--o{ RECEIPTS : "партии закупки"
  PRODUCTS ||--o{ SALES : "продажи"
  SALES ||--o{ FIFO_ALLOCATIONS : "чем списано"
  RECEIPTS ||--o{ FIFO_ALLOCATIONS : "из какой партии"
  SALES ||--o{ FINANCE_OPERATIONS : "комиссия, логистика, реклама, возврат"
  PRODUCTS {int id PK; text name; text sku}
  PRODUCT_LISTINGS {int product_id FK; text marketplace; text external_id "UNIQUE(marketplace, external_id)"}
  RECEIPTS {int id PK; date receipt_date; int product_id FK; int qty; int unit_cost}
  SALES {int id PK; text marketplace; text external_order_id; date sale_date; int product_id FK; int qty; int unit_price; text status}
  FIFO_ALLOCATIONS {int sale_id FK; int receipt_id FK; int qty; int unit_cost}
  FINANCE_OPERATIONS {int id PK; int sale_id FK; text type; int amount; date op_date; text external_id}
```

Связка поступлений, товаров, продаж и денег: **закупка (receipts) → партия → `fifo_allocations` → продажа (sales) → `finance_operations`**.
Таблица `fifo_allocations` — единственное место, где определяется себестоимость; прибыль = выручка − Σ(allocations) − Σ(finance_operations).

## SQL-описание

- Прототип: [`sql/schema.sql`](../sql/schema.sql) (реально используется).
- Отчёт: [`sql/report_by_product_marketplace.sql`](../sql/report_by_product_marketplace.sql), остатки: [`sql/stock.sql`](../sql/stock.sql).

В прототипе расходы лежат колонками в `sales` (по условию они привязаны к продажам). В боевой схеме — отдельная
`finance_operations(type: commission|logistics|ads|return|storage|…)`, потому что реальные расходы приходят отдельными
строками, иногда без привязки к конкретной продаже (тогда `sale_id NULL` + распределение по правилу).
Для возвратов: строка `sales` со `status='returned'` либо обратная операция; партия возвращается в слой FIFO
(новый слой с исходной себестоимостью).

## Ключевые решения

| Решение | Почему |
|---|---|
| Деньги — `INTEGER` копейки | нет ошибок округления float |
| `products` + `product_listings` | один внутренний товар, N внешних ID; добавление площадки — строки, не колонки |
| FIFO как **производные** данные (`fifo_allocations`), пересобираемые детерминированно | продажа/поступление «задним числом» просто запускает пересчёт с даты изменения; результат не зависит от порядка прихода данных |
| Сортировка событий (дата, приход раньше расхода, id) | воспроизводимость |
| Транзакция: изменение + пересчёт | продажа сверх остатка откатывается целиком — в учёте нет отрицательных остатков |
| Расчёт в SQL + хранимые аллокации | детализация «из чего сложилась цифра» — обычный JOIN |
| Единая БД как контракт | модули не владеют своими копиями данных |

## Интеграция с Ozon и Wildberries

1. **Коннектор на площадку** с общим интерфейсом `fetch(since, until) -> Iterator[RawEvent]` (Ozon: `/v3/posting/fbo/list`, `/v3/finance/transaction/list`; WB: `/api/v5/supplier/reportDetailByPeriod`, `/api/v3/orders`).
2. **Сырой слой** `raw_events(source, external_id, payload, payload_hash, fetched_at)` — храним ответ как есть: можно перепроцессить без повторного обращения к API и разбирать споры.
3. **Нормализация**: сопоставление `external_id → product_id` через `product_listings`; неизвестные SKU попадают в очередь «несопоставленных», а не теряются.
4. **Идемпотентный upsert** по ключу `(marketplace, external_id)`; если `payload_hash` изменился — обновляем запись и помечаем дату как «грязную» → пересчёт FIFO/витрин с этой даты.
5. Расписание + скользящее окно перезапроса (последние 30–60 дней), ретраи с backoff, учёт rate-limit.

## Подключение новых модулей без переработки основы

- Ядро владеет данными (товары, партии, продажи, финоперации); модули — отдельные таблицы со ссылками на `product_id`/`sale_id` и собственные схемы (`purchasing.*`, `warehouse.*`).
- Модули читают ядро через сервисный слой/view и подписываются на события `receipt.created`, `sale.changed`, `recalc.done` (outbox-таблица → очередь).
- Новая площадка = новый коннектор + значение `marketplace`; новый вид расхода = новое значение `finance_operations.type`.
- ИИ-агенты работают через те же read-API и витрины (read-only роль БД), а любые действия — через команды сервисного слоя с аудитом.
- Миграции схемы — Alembic, обратная совместимость view.
