# Stage 2: FastAPI read-only backend

This service exposes Stage 1 data through authenticated, organization-scoped JSON endpoints. It uses FastAPI, SQLAlchemy 2, Pydantic, and SQLite. SQLite is included with Python, so there is no separate database server to install or start. Supply-chain records can only be changed through the approval-gated action workflow described in Stage 8.

## Run locally

1. Create a virtual environment and install the Python dependencies:

   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements-dev.txt
   cp .env.example .env
   ```

2. For a **new** database file, create the schema, demo records, roles, and development accounts:

   ```sh
   python -m supplyops_api.seed
   ```

   This creates `supplyops.db` in the project directory. The file is ignored by Git because it contains the local database. `stage1_seed.sql` defines the tables and fabricated demo rows; `supplyops_api.seed` loads it using Python's built-in SQLite driver and creates local demo users with hashed passwords.

   If you already have a Stage 2 `supplyops.db`, run `python -m supplyops_api.migrate` instead. It preserves the existing demo rows, assigns them to the Northstar demo organization, adds roles/users, and adds a separate Bluebird sample inventory record for the isolation example. Migration steps run inside a SQLite transaction.

3. Start the API:

   ```sh
   uvicorn supplyops_api.main:app --reload
   ```

4. Open `http://127.0.0.1:8000/docs` for the interactive OpenAPI page.

The default connection is `sqlite:///./supplyops.db`. If you edit `.env`, keep the database URL pointing to a file-backed SQLite database. The seed command intentionally refuses to load into a database that already has tables, to avoid duplicating or overwriting existing data. To start with a fresh demo database, stop the API, rename or remove `supplyops.db`, then run the seed command.

## Development demo accounts

These accounts are created only by the local seed/migration command. Passwords are hashed with Argon2; the example passwords are for local learning only and must not be reused for real users.

| Organization | Role | Email | Demo password |
| --- | --- | --- | --- |
| Northstar Supply Demo | viewer | `viewer@northstar.example` | `Demo-Viewer-Stage3!` |
| Northstar Supply Demo | operator | `operator@northstar.example` | `Demo-Operator-Stage3!` |
| Northstar Supply Demo | manager | `manager@northstar.example` | `Demo-Manager-Stage3!` |
| Bluebird Supply Demo | manager | `manager@bluebird.example` | `Demo-Other-Stage3!` |

The application generates a random JWT signing key if `SUPPLYOPS_JWT_SECRET_KEY` is not set. That is convenient for local work, but tokens stop working after the process restarts. Set a stable, random secret in `.env` if you want tokens to survive restarts; do not commit it.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Public process health check |
| `POST /auth/token` | Verify email/password and return a signed bearer token |
| `GET /auth/me` | Return the authenticated user's organization and role |
| `GET /inventory` | Authenticated list; optional `product_id`, `warehouse_id`, and `below_reorder_point` filters |
| `GET /inventory/{product_id}` | Authenticated inventory balances in the user's organization; 404 for another organization's product |
| `GET /orders` | Authenticated purchase orders, lines, and shipment ETAs; optional `status` filter |
| `GET /suppliers/{supplier_id}` | Authenticated supplier detail in the user's organization; 404 when absent or owned by another organization |
| `GET /users` | Manager-only list of users in the manager's own organization |
| `POST /copilot/ask` | Authenticated Groq copilot that calls read-only MCP tools and returns its sources |
| `POST /copilot/actions/purchase-order-draft` | Operator or manager submits a purchase-order draft for manager approval |
| `POST /copilot/actions/supplier-follow-up-draft` | Operator or manager submits a supplier follow-up draft for manager approval |
| `GET /copilot/actions` | List action requests for the authenticated user's organization |
| `POST /copilot/actions/{action_id}/approve` | Manager approval; executes the internal draft action |
| `POST /copilot/actions/{action_id}/reject` | Manager rejection with an optional reason |
| `POST /jobs/replenishment-report` | Queue a tenant-scoped replenishment report |
| `GET /jobs` and `GET /jobs/{job_id}` | Read the authenticated organization's background jobs |
| `GET /jobs/{job_id}/events` | Stream progress and completion events using Server-Sent Events |
| `GET /health/live` and `GET /health/ready` | Liveness and database/Redis readiness checks |
| `GET /metrics` | Prometheus request, latency, MCP, and model metrics |

Responses include related product, warehouse, supplier, and shipment fields so clients can show useful context without making one request per row. The API derives `below_reorder_point` from current on-hand quantity and the stored reorder point.

## Authentication and tenant isolation examples

Get a token using the email/password for a local demo account:

```sh
curl -X POST http://127.0.0.1:8000/auth/token \
  -H 'Content-Type: application/json' \
  -d '{"email":"viewer@northstar.example","password":"Demo-Viewer-Stage3!"}'
```

Copy `access_token` from the response and send it as `Authorization: Bearer <token>` on protected routes. The organization ID is loaded from the authenticated user record, never accepted from a request parameter. The Northstar viewer can list Northstar inventory, but `GET /inventory/P-OTHER-100` returns 404 even though that sample record exists for Bluebird. The Bluebird manager can read that record with their own token.

All three roles can read supply-chain data in their own organization. Only managers can call `GET /users` or approve/reject actions; viewers cannot prepare actions. Operators and managers can prepare action drafts. The requester cannot approve their own request.

## Learning note

SQLAlchemy models map Python classes to relational tables. Pydantic schemas validate the JSON returned to API clients. Argon2 password hashes are stored instead of plaintext passwords. Short-lived signed bearer tokens identify the user; the API reloads the active user's organization and role on every request. Each data query filters by that organization. SQLite stores the rows in one local database file, separate from the Python API process.

For the first local MCP server and client, see [MCP_README.md](MCP_README.md).

## Stage 6: AI copilot

Add your key as `GROQ_API_KEY=...` in the local `.env` file; do not commit the key. `GROQ_MODEL` is optional and defaults to `openai/gpt-oss-20b`. Start the API and POST an authenticated JSON body to `/copilot/ask`:

```json
{"question":"Will BEAN-1K run out in Newark before its next delivery?"}
```

The endpoint uses the authenticated user's organization when it starts the read-only MCP server, executes only tools advertised by that server, and returns the answer plus tool names, arguments, and data used as sources. Stockout questions retrieve inventory, demand observations, and open purchase orders. The app uses the Stage 4 Python functions for the arithmetic and gives those estimates to the model to explain.

If a product, warehouse, demand history, or shipment ETA is missing, the answer should say that the conclusion is unavailable or inconclusive. The model does not receive direct database access, and the MCP tools remain read-only. The question and selected tool results are sent to Groq to generate the response, so use only data you're permitted to process with that provider.

## Stage 7: Explicit LangGraph workflow

The copilot runs as a compiled LangGraph with five named steps: `understand_question`, `fetch_supply_data`, `calculate_risk`, `check_evidence`, and `return_answer`. The first Groq call classifies the question and extracts identifiers. Missing product or location details for a stockout question route to a clarification response. Otherwise, the graph calls only the relevant tools advertised by the local MCP server, runs the existing Python calculations, checks for matching inventory/demand/ETA evidence, then asks Groq to explain the result.

The graph permits at most four MCP calls per question. Each call has an 8 second timeout and the entire MCP session is capped at 12 seconds. Groq calls have a 25 second timeout and no automatic retry. Tool failures and timeouts are kept as evidence errors; incomplete demand windows, absent demand observations, and missing shipment ETAs are reported as inconclusive. The organization scope still comes from the authenticated user and is passed only to the local MCP process.

To check Groq connectivity, the application sends a small authenticated chat request using `GROQ_API_KEY` and the configured `GROQ_MODEL`. A missing or rejected key appears as a clear copilot request error; never paste the key into source control or chat.

## Stage 8: Approval-gated actions

Action preparation creates a `pending_approval` record; it does not change purchase orders or contact a supplier. For example, an operator can prepare a purchase-order draft:

```sh
curl -X POST http://127.0.0.1:8000/copilot/actions/purchase-order-draft \
  -H 'Authorization: Bearer <operator-token>' \
  -H 'Content-Type: application/json' \
  -d '{"supplier_id":"S-ALPHA","product_id":"P-100","warehouse_id":"W-EAST","quantity":60}'
```

The response includes the action ID, requester, quoted unit cost, and pending status. A different manager reviews it and approves:

```sh
curl -X POST http://127.0.0.1:8000/copilot/actions/<action-id>/approve \
  -H 'Authorization: Bearer <manager-token>'
```

Approval creates a purchase-order row with `draft` status and a line item, then records the approver, timestamps, and created purchase-order ID in `copilot_actions`. Supplier terms and organization ownership are checked again at approval; if the quote changed, the action is recorded as failed and no order is created. Rejection records the manager and optional reason. The conditional status transition prevents the same pending request from being approved twice.

Supplier follow-up actions store the reviewed subject and message. Approving one finalizes it as an internal draft and records `delivery_status: not_sent`; this project has no email or supplier messaging integration, so no message is sent. The action table is added to new databases by the seed schema. For an existing local database, run `python -m supplyops_api.migrate` once before starting the API to add the audit table.

## Stage 9: Background reports and progress streaming

Longer replenishment checks run in an RQ worker backed by Redis. Add `SUPPLYOPS_REDIS_URL` to `.env` if Redis is not at `redis://localhost:6379/0`. Install dependencies with `pip install -r requirements-dev.txt`, start Redis in a local/private environment, then start the worker in another terminal:

```sh
python -m supplyops_api.worker
```

Start a report request with an authenticated token:

```sh
curl -X POST http://127.0.0.1:8000/jobs/replenishment-report \
  -H 'Authorization: Bearer <token>' \
  -H 'Content-Type: application/json' \
  -d '{"demand_days":7}'
```

The response returns a job ID and `queued` status. Poll `GET /jobs/{job_id}` for the durable status/result, or stream `GET /jobs/{job_id}/events` for `progress`, `complete`, and `failed` events. The stream requires the same organization-scoped bearer token. Browser clients can use `fetch()` with an `Authorization` header and read the response stream; native `EventSource` cannot set that header. Streams close at completion and can be reconnected; they are capped at ten minutes per connection.

The report checks each active product/warehouse inventory position, calculates reorder-point and stockout indicators from the local records, and includes data completeness and a review suggestion. It does not create or approve purchase orders. Job progress, result, and error status are stored in the local database, while RQ holds the queued task. Start one worker process with `python -m supplyops_api.worker`; if Redis is unavailable the API records a failed job and returns HTTP 503. Keep Redis private to the local machine or a trusted network. The job table is included in the fresh seed schema and added to existing databases by `python -m supplyops_api.migrate`.

## Stage 10: Hardened local deployment

This repository does not use Docker. Configuration comes from environment variables in `.env`; `.env.example` lists the supported local settings, including `SUPPLYOPS_DATABASE_URL`, `SUPPLYOPS_REDIS_URL`, `SUPPLYOPS_JWT_SECRET_KEY`, `SUPPLYOPS_ACCESS_TOKEN_EXPIRE_MINUTES`, and `SUPPLYOPS_RATE_LIMIT_PER_MINUTE`. `GROQ_API_KEY` and `GROQ_MODEL` configure the copilot. Replace the example JWT secret with a long random value and never commit `.env`.

For a fresh local database, run `python -m supplyops_api.seed`. For a database from before the action/job tables, run `python -m supplyops_api.migrate` once. Then run `alembic upgrade head` to register the current schema with Alembic. The initial Alembic revision is a non-destructive baseline; future schema changes should be added as revisions and applied with `alembic upgrade head`.

Start Redis, then the worker, then the API in separate terminals:

```sh
redis-server
python -m supplyops_api.worker
uvicorn supplyops_api.main:app --host 127.0.0.1 --port 8000
```

The API adds a UUID `X-Request-ID` to each response and writes structured JSON request logs with route, status, and latency. It applies a one-minute per-client rate limit; Redis shares counts across API processes, with a local in-memory fallback when Redis is unavailable. `/health/live` checks that the process is serving, while `/health/ready` checks the database and Redis and returns 503 if either is unavailable. Prometheus metrics at `/metrics` track HTTP latency/failures, MCP tool-call counts and latency, and Groq request counts, latency, and reported input/output tokens. Protect the metrics endpoint and use TLS and a trusted reverse proxy if you later expose the service beyond localhost. The rate-limit fallback is per process and is intended for local use; configure Redis and keep it available for shared limits.
