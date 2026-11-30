# Stage 2: FastAPI read-only backend

This service exposes the Stage 1 PostgreSQL data through validated JSON endpoints. It uses FastAPI, SQLAlchemy 2, Pydantic, and psycopg. All routes are read-only; there are no create/update/delete endpoints.

## Run locally

1. Create a PostgreSQL database (local PostgreSQL or Neon) and load the schema and demo rows from `stage1_seed.sql`.
2. Create a virtual environment, install dependencies, and configure the connection:

   ```sh
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   # Edit .env and set SUPPLYOPS_DATABASE_URL. Keep .env out of version control.
   ```

3. Start the API:

   ```sh
   uvicorn supplyops_api.main:app --reload
   ```

4. Open `http://127.0.0.1:8000/docs` for the interactive OpenAPI page.

`SUPPLYOPS_DATABASE_URL` accepts a SQLAlchemy PostgreSQL URL such as `postgresql+psycopg://...`. The service does not create or migrate tables at startup; Stage 1's SQL file is the schema source for this prototype.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Process health check; does not check the database connection |
| `GET /inventory` | List inventory; optional `product_id`, `warehouse_id`, and `below_reorder_point` filters |
| `GET /inventory/{product_id}` | Inventory balances for that product across warehouses; 404 when no balance exists |
| `GET /orders` | Purchase orders including lines and shipment ETAs; optional `status` filter |
| `GET /suppliers/{supplier_id}` | Supplier details and its catalog items/lead times; 404 when absent |

Responses include related product, warehouse, supplier, and shipment fields so clients can show useful context without making one request per row. The API derives `below_reorder_point` from current on-hand quantity and the stored reorder point.
