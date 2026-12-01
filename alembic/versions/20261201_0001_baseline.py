"""Record the existing Stage 9 schema as the Alembic baseline.

The schema predates Alembic and is created by stage1_seed.sql plus the additive
SQLite migration command. This revision deliberately records that exact schema
without modifying existing business data.
"""

from alembic import context, op
from sqlalchemy import inspect


revision = "20261201_0001"
down_revision = None
branch_labels = None
depends_on = None


REQUIRED_TABLES = {
    "organizations", "roles", "users", "products", "warehouses", "suppliers",
    "supplier_products", "inventory", "purchase_orders", "purchase_order_lines",
    "shipments", "daily_demand", "copilot_actions", "background_jobs",
}


def upgrade() -> None:
    if context.is_offline_mode():
        return
    missing = REQUIRED_TABLES - set(inspect(op.get_bind()).get_table_names())
    if missing:
        raise RuntimeError(
            "The Stage 9 schema is incomplete. Initialize or migrate the database first; "
            f"missing tables: {', '.join(sorted(missing))}"
        )


def downgrade() -> None:
    # This baseline does not own table creation; dropping it must preserve data.
    pass
