# Stage 1: Supply-chain data foundation

## Product problem

Supplyops is a read-only operations copilot. It should help an operator spot products that may run out, orders that may arrive late, and demand changes worth investigating. It should explain each finding using the company records behind it and suggest a next step. In this stage, the goal is only to define and model those records; no AI, external integrations, or write actions are included.

## Initial questions the data should answer

- What is on hand for each product at each warehouse, and how does that compare with its reorder point?
- Which open purchase orders cover a low-stock product, from which supplier, and when are they expected?
- How quickly has each product been selling at each warehouse?
- Which supplier is approved to supply a product, and what is its usual lead time?

These records support simple first-pass risk signals. A later stage can define rules such as days of stock remaining and whether a replenishment is likely to arrive before stock runs out.

## Scope and assumptions

- One inventory balance and reorder point per product and warehouse.
- A supplier can offer multiple products, and a product can have multiple suppliers. The supplier-product relationship stores the supplier's usual lead time and catalog cost.
- A purchase order belongs to one supplier and warehouse and has one or more product lines.
- A shipment belongs to a purchase order and has an estimated arrival date (ETA). The sample keeps shipment tracking intentionally simple; split shipments can be modeled by adding shipment lines later.
- Demand history is stored as daily units sold by product and warehouse. The sample has a short, illustrative window, not enough history for production forecasting.
- IDs and all business records in the seed file are fabricated for learning and demo use. They do not represent a real company or market.
- Currency is USD in the sample. A production model should make currency and units explicit and agree on whether inventory means sellable on-hand, available-to-promise, or another measure.

## Data sources: what to use now and later

For this learning prototype, use **synthetic seed data** (the companion `stage1_seed.sql`). It lets us exercise joins and risk explanations without exposing company data or spending time on integrations. Avoid scraping real supplier catalogs or inventing real company data and presenting it as fact.

For a real deployment, the likely sources are:

| Data | Likely system of record | Typical extract |
| --- | --- | --- |
| Products, SKUs, units | ERP, product information system, or inventory platform | API, database view, or CSV export |
| Warehouses and locations | ERP or warehouse management system (WMS) | API, database view, or CSV export |
| Inventory balances and reorder points | ERP/WMS; reorder policies may also live in planning software | Snapshot/API plus policy export |
| Suppliers and product-supplier terms | ERP/procurement system or supplier master | API, database view, or CSV export |
| Purchase orders and order lines | ERP/procurement system | API, database view, or CSV export |
| Shipment status and ETA | Transportation management system (TMS), carrier feed, or logistics API | Event/API feed or periodic export |
| Historical sales / demand | Order management system (OMS), POS, or data warehouse | Line-level transactions or daily aggregates |

Ask the company which system owns each field before extracting anything. Keep a source extract unchanged, then transform it into the model: normalize names and IDs, map source identifiers to stable internal keys, standardize timestamps/time zones and units, deduplicate records, validate foreign keys and quantities, and record when and where each value came from. For changing balances and ETAs, preserve an `as_of`/observed timestamp or history so the copilot can explain what it knew at a given time. Load through a staging area and reconcile row counts/totals before trusting it. Get permission and use least-privilege, read-only credentials for a read-only prototype.

## Is Neon a reasonable choice?

Yes. Neon provides managed PostgreSQL, so it is a reasonable place to host this relational model for a prototype. The SQL seed file can be run against a Neon database after connecting with a PostgreSQL client. Keep credentials in environment variables or a secret manager; never commit a connection string. Start with fabricated data. When real company data is authorized, ingest extracts into staging tables and transform/validate them before loading these application tables. Neon is the database host, not the source of supply-chain truth and not an ETL tool by itself; a small script or scheduled pipeline will do the extraction and transformation.

## Out of scope for Stage 1

Forecasting, alert delivery, authentication/roles, real ERP/TMS connections, automatic purchase-order creation, and user approval workflows. Later, actions such as creating a PO should be explicit proposals with the supporting evidence and require user approval before any write reaches the source system.

## Entity relationship diagram

```mermaid
erDiagram
    PRODUCTS ||--o{ INVENTORY : stocked_as
    WAREHOUSES ||--o{ INVENTORY : holds
    PRODUCTS ||--o{ SUPPLIER_PRODUCTS : offered_by
    SUPPLIERS ||--o{ SUPPLIER_PRODUCTS : offers
    SUPPLIERS ||--o{ PURCHASE_ORDERS : receives
    WAREHOUSES ||--o{ PURCHASE_ORDERS : delivers_to
    PURCHASE_ORDERS ||--|{ PURCHASE_ORDER_LINES : contains
    PRODUCTS ||--o{ PURCHASE_ORDER_LINES : ordered_as
    PURCHASE_ORDERS ||--o{ SHIPMENTS : ships_in
    PRODUCTS ||--o{ DAILY_DEMAND : sold_as
    WAREHOUSES ||--o{ DAILY_DEMAND : sells_from
```

## Suggested learning path

1. Review the entities and discuss whether the relationships match the business.
2. Run `stage1_seed.sql` in a disposable PostgreSQL database (Neon is fine).
3. Query inventory against reorder points, then join open orders and shipment ETAs to explain possible coverage.
4. Replace one synthetic source at a time with an authorized, validated extract.
