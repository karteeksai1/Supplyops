# Stage 2: FastAPI read-only backend

This service exposes the Stage 1 data through validated JSON endpoints. It uses FastAPI, SQLAlchemy 2, Pydantic, and SQLite. SQLite is included with Python, so there is no separate database server to install or start. All routes are read-only; there are no create/update/delete endpoints.

## Run locally

1. Create a virtual environment and install the Python dependencies:

   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   ```

2. Create the local database file and load the schema and demo records:

   ```sh
   python -m supplyops_api.seed
   ```

   This creates `supplyops.db` in the project directory. The file is ignored by Git because it contains the local database. `stage1_seed.sql` defines the tables and fabricated demo rows; `supplyops_api.seed` loads it using Python's built-in SQLite driver.

3. Start the API:

   ```sh
   uvicorn supplyops_api.main:app --reload
   ```

4. Open `http://127.0.0.1:8000/docs` for the interactive OpenAPI page.

The default connection is `sqlite:///./supplyops.db`. If you edit `.env`, keep the database URL pointing to a file-backed SQLite database. The seed command intentionally refuses to load into a database that already has tables, to avoid duplicating or overwriting existing data. To start fresh, stop the API, remove `supplyops.db`, then run the seed command again.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Process health check |
| `GET /inventory` | List inventory; optional `product_id`, `warehouse_id`, and `below_reorder_point` filters |
| `GET /inventory/{product_id}` | Inventory balances for that product across warehouses; 404 when no balance exists |
| `GET /orders` | Purchase orders including lines and shipment ETAs; optional `status` filter |
| `GET /suppliers/{supplier_id}` | Supplier details and its catalog items/lead times; 404 when absent |

Responses include related product, warehouse, supplier, and shipment fields so clients can show useful context without making one request per row. The API derives `below_reorder_point` from current on-hand quantity and the stored reorder point.

## Learning note

SQLAlchemy models map Python classes to relational tables. Pydantic schemas validate the JSON returned to API clients. SQLite stores the rows in one local database file; the database file is separate from the Python API process.
