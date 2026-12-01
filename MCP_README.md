# Stage 5: First read-only MCP server

The project has one MCP server in `supplyops_api/mcp_server.py` and a small stdio client in `supplyops_api/mcp_client.py`. It uses the official MCP Python SDK v2. The client starts the server as a child process, lists tool metadata and argument schemas, then calls each tool against the local SQLite database.

## Run the client

Activate the project's virtual environment, then run:

```sh
python -m supplyops_api.mcp_client
```

The client uses the existing `SUPPLYOPS_DATABASE_URL` and `SUPPLYOPS_MCP_ORGANIZATION_ID` settings. The default organization is `ORG-DEMO`; change the latter in `.env` if you want the local server scoped to another organization. The server does not accept an organization ID as a tool argument.

## Tools exposed

| Tool | Arguments | Result |
| --- | --- | --- |
| `get_inventory` | Required `product_id`; optional `warehouse_id` | Matching stock, reorder point, below-reorder flag, and snapshot date |
| `get_recent_demand` | Required `product_id` and `warehouse_id`; optional `days` (1–90, default 7) | Recorded daily sales observations and mean across observed days |
| `list_open_purchase_orders` | Required `product_id`; optional `warehouse_id` | Non-draft, non-terminal purchase orders with supplier, destination, matching line, and shipment ETA/status |
| `get_supplier_lead_time` | Required `supplier_id` | Supplier identity and lead-time/cost details for each product it supplies |

Function names, type hints, and docstrings provide the advertised tool names, descriptions, and JSON input schemas. Results use structured output, so clients can consume values as data instead of parsing prose. These tools issue database reads only; they do not create or update records.

## Tenant scope

The standalone MCP client uses `SUPPLYOPS_MCP_ORGANIZATION_ID`. For `/copilot/ask`, the server process is scoped to the organization loaded from the authenticated API user; the model cannot supply or change it. A shared multi-tenant deployment should keep this authenticated identity binding.

## Try with sample data

The included client calls the tools with `P-100`, `W-EAST`, and `S-ALPHA`. From the Stage 1 seed data, inventory returns 42 bags at East Fulfillment Center against a reorder point of 50; the open PO result includes `PO-7001` and its December 4, 2026 shipment ETA; the supplier tool returns Northstar Foods' product-specific lead times. These sample values are fabricated.
