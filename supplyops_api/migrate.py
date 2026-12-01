"""Add organizations and tenant ownership to an existing Stage 2 SQLite database."""

import sqlite3
from pathlib import Path

from sqlalchemy.engine import make_url

from supplyops_api.database import SessionLocal
from supplyops_api.demo_users import ensure_demo_users
from supplyops_api.settings import settings


BUSINESS_TABLES = (
    "products",
    "warehouses",
    "suppliers",
    "supplier_products",
    "inventory",
    "purchase_orders",
    "purchase_order_lines",
    "shipments",
    "daily_demand",
)


def main() -> None:
    url = make_url(settings.database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise SystemExit("Migration expects a file-backed SQLite database URL.")

    database_path = Path(url.database)
    if not database_path.is_absolute():
        database_path = Path.cwd() / database_path
    if not database_path.exists():
        raise SystemExit(f"Database file not found: {database_path}. Run the seed command for a new database.")

    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        missing_tables = set(BUSINESS_TABLES) - tables
        if missing_tables:
            raise SystemExit(f"Database is missing Stage 2 tables: {', '.join(sorted(missing_tables))}")

        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS organizations ("
            "organization_id TEXT PRIMARY KEY, organization_name TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS roles (role_name TEXT PRIMARY KEY, description TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "user_id TEXT PRIMARY KEY, "
            "organization_id TEXT NOT NULL REFERENCES organizations(organization_id), "
            "email TEXT NOT NULL UNIQUE, full_name TEXT NOT NULL, password_hash TEXT NOT NULL, "
            "role_name TEXT NOT NULL REFERENCES roles(role_name), "
            "is_active BOOLEAN NOT NULL DEFAULT 1, created_at TIMESTAMP NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS copilot_actions ("
            "action_id TEXT PRIMARY KEY, "
            "organization_id TEXT NOT NULL REFERENCES organizations(organization_id), "
            "requested_by_user_id TEXT NOT NULL REFERENCES users(user_id), "
            "approved_by_user_id TEXT REFERENCES users(user_id), "
            "action_type TEXT NOT NULL, status TEXT NOT NULL, "
            "request_payload JSON NOT NULL, result_payload JSON, "
            "requested_at TIMESTAMP NOT NULL, decided_at TIMESTAMP, completed_at TIMESTAMP)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS background_jobs ("
            "job_id TEXT PRIMARY KEY, "
            "organization_id TEXT NOT NULL REFERENCES organizations(organization_id), "
            "requested_by_user_id TEXT NOT NULL REFERENCES users(user_id), "
            "job_type TEXT NOT NULL, status TEXT NOT NULL, "
            "progress_percent INTEGER NOT NULL DEFAULT 0, progress_message TEXT NOT NULL, "
            "request_payload JSON NOT NULL, result_payload JSON, error_message TEXT, "
            "created_at TIMESTAMP NOT NULL, updated_at TIMESTAMP NOT NULL, completed_at TIMESTAMP)"
        )
        connection.executemany(
            "INSERT OR IGNORE INTO organizations (organization_id, organization_name) VALUES (?, ?)",
            (("ORG-DEMO", "Northstar Supply Demo"), ("ORG-OTHER", "Bluebird Supply Demo")),
        )
        connection.executemany(
            "INSERT OR IGNORE INTO roles (role_name, description) VALUES (?, ?)",
            (
                ("viewer", "Can read organization supply-chain records."),
                ("operator", "Can read records and perform operational work when write actions are added."),
                ("manager", "Can read records and manage organization access."),
            ),
        )

        for table_name in BUSINESS_TABLES:
            columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table_name})")}
            if "organization_id" not in columns:
                connection.execute(
                    f"ALTER TABLE {table_name} ADD COLUMN organization_id TEXT "
                    "REFERENCES organizations(organization_id)"
                )
            connection.execute(
                f"UPDATE {table_name} SET organization_id = 'ORG-DEMO' WHERE organization_id IS NULL"
            )

        connection.execute("CREATE INDEX IF NOT EXISTS idx_inventory_organization ON inventory (organization_id)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_orders_organization ON purchase_orders (organization_id)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_supplier_organization ON suppliers (organization_id)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_users_organization ON users (organization_id)")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_copilot_actions_org_status "
            "ON copilot_actions (organization_id, status, requested_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_background_jobs_org_created "
            "ON background_jobs (organization_id, created_at)"
        )

        # A second tenant's private product and stock make the isolation example concrete.
        connection.execute(
            "INSERT OR IGNORE INTO products "
            "(product_id, organization_id, sku, product_name, unit_of_measure, active) "
            "VALUES ('P-OTHER-100', 'ORG-OTHER', 'BLUE-COFFEE-1K', "
            "'Bluebird Demo Coffee Beans 1 kg', 'bag', 1)"
        )
        connection.execute(
            "INSERT OR IGNORE INTO warehouses "
            "(warehouse_id, organization_id, warehouse_name, city, region) "
            "VALUES ('W-OTHER', 'ORG-OTHER', 'Bluebird Demo Warehouse', 'Boise', 'US Mountain')"
        )
        connection.execute(
            "INSERT OR IGNORE INTO inventory "
            "(product_id, warehouse_id, organization_id, on_hand_quantity, reorder_point, as_of_date) "
            "VALUES ('P-OTHER-100', 'W-OTHER', 'ORG-OTHER', 12, 20, '2026-11-30')"
        )

    with SessionLocal() as session:
        ensure_demo_users(session)

    print(f"Added organizations, roles, demo users, and tenant ownership to {database_path}")


if __name__ == "__main__":
    main()
