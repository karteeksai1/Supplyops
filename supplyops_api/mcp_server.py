"""Read-only MCP tools for the configured local Supplyops organization."""

from datetime import date
from decimal import Decimal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel
from sqlalchemy import select

from supplyops_api.database import SessionLocal
from supplyops_api.models import (
    Inventory,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    Shipment,
    Supplier,
    SupplierProduct,
    Warehouse,
)
from supplyops_api.settings import settings


mcp = MCPServer(
    "Supplyops",
    instructions=(
        "Read-only tools for inventory, open supplier purchase orders, and supplier lead times. "
        "Results are limited to the organization configured for this local server."
    ),
)

OPEN_ORDER_STATUSES = ("submitted", "confirmed", "partially_received")
ORGANIZATION_ID = settings.mcp_organization_id


class InventoryResult(BaseModel):
    product_id: str
    sku: str
    product_name: str
    warehouse_id: str
    warehouse_name: str
    on_hand_quantity: int
    reorder_point: int
    below_reorder_point: bool
    as_of_date: date


class ShipmentResult(BaseModel):
    shipment_id: str
    status: str
    eta_date: date | None


class PurchaseOrderLineResult(BaseModel):
    product_id: str
    sku: str
    product_name: str
    quantity_ordered: int
    unit_cost: Decimal


class OpenPurchaseOrderResult(BaseModel):
    purchase_order_id: str
    supplier_id: str
    supplier_name: str
    warehouse_id: str
    warehouse_name: str
    ordered_date: date
    status: str
    lines: list[PurchaseOrderLineResult]
    shipments: list[ShipmentResult]


class SupplierProductLeadTime(BaseModel):
    product_id: str
    sku: str
    product_name: str
    lead_time_days: int
    unit_cost: Decimal
    currency: str


class SupplierLeadTimeResult(BaseModel):
    supplier_id: str
    supplier_name: str
    country: str
    products: list[SupplierProductLeadTime]


@mcp.tool()
def get_inventory(product_id: str, warehouse_id: str | None = None) -> list[InventoryResult]:
    """Get current inventory for a product, optionally limited to one warehouse.

    Returns on-hand units, the reorder point, and whether stock is below that
    point. An empty list means no matching inventory exists in this organization.
    """
    statement = (
        select(Inventory, Product, Warehouse)
        .join(Product, Product.product_id == Inventory.product_id)
        .join(Warehouse, Warehouse.warehouse_id == Inventory.warehouse_id)
        .where(
            Inventory.organization_id == ORGANIZATION_ID,
            Product.organization_id == ORGANIZATION_ID,
            Warehouse.organization_id == ORGANIZATION_ID,
            Inventory.product_id == product_id,
        )
    )
    if warehouse_id is not None:
        statement = statement.where(Inventory.warehouse_id == warehouse_id)

    with SessionLocal() as session:
        rows = session.execute(statement.order_by(Inventory.warehouse_id)).all()

    return [
        InventoryResult(
            product_id=product.product_id,
            sku=product.sku,
            product_name=product.product_name,
            warehouse_id=warehouse.warehouse_id,
            warehouse_name=warehouse.warehouse_name,
            on_hand_quantity=inventory.on_hand_quantity,
            reorder_point=inventory.reorder_point,
            below_reorder_point=inventory.on_hand_quantity < inventory.reorder_point,
            as_of_date=inventory.as_of_date,
        )
        for inventory, product, warehouse in rows
    ]


@mcp.tool()
def list_open_purchase_orders(product_id: str) -> list[OpenPurchaseOrderResult]:
    """List open supplier purchase orders for a product in this organization.

    Includes supplier, destination warehouse, matching product line, and shipment
    status/ETA. Draft, received, and cancelled purchase orders are excluded.
    """
    statement = (
        select(PurchaseOrder, Supplier, Warehouse)
        .join(
            PurchaseOrderLine,
            PurchaseOrderLine.purchase_order_id == PurchaseOrder.purchase_order_id,
        )
        .join(Supplier, Supplier.supplier_id == PurchaseOrder.supplier_id)
        .join(Warehouse, Warehouse.warehouse_id == PurchaseOrder.warehouse_id)
        .where(
            PurchaseOrder.organization_id == ORGANIZATION_ID,
            PurchaseOrderLine.organization_id == ORGANIZATION_ID,
            Supplier.organization_id == ORGANIZATION_ID,
            Warehouse.organization_id == ORGANIZATION_ID,
            PurchaseOrderLine.product_id == product_id,
            PurchaseOrder.status.in_(OPEN_ORDER_STATUSES),
        )
        .distinct()
        .order_by(PurchaseOrder.ordered_date.desc())
    )

    with SessionLocal() as session:
        order_rows = session.execute(statement).all()
        order_ids = [order.purchase_order_id for order, _, _ in order_rows]
        if not order_ids:
            return []

        line_rows = session.execute(
            select(PurchaseOrderLine, Product)
            .join(Product, Product.product_id == PurchaseOrderLine.product_id)
            .where(
                PurchaseOrderLine.organization_id == ORGANIZATION_ID,
                Product.organization_id == ORGANIZATION_ID,
                PurchaseOrderLine.purchase_order_id.in_(order_ids),
                PurchaseOrderLine.product_id == product_id,
            )
            .order_by(PurchaseOrderLine.purchase_order_id, PurchaseOrderLine.line_number)
        ).all()
        shipment_rows = session.scalars(
            select(Shipment)
            .where(
                Shipment.organization_id == ORGANIZATION_ID,
                Shipment.purchase_order_id.in_(order_ids),
            )
            .order_by(Shipment.eta_date)
        ).all()

    lines_by_order: dict[str, list[PurchaseOrderLineResult]] = {}
    for line, product in line_rows:
        lines_by_order.setdefault(line.purchase_order_id, []).append(
            PurchaseOrderLineResult(
                product_id=product.product_id,
                sku=product.sku,
                product_name=product.product_name,
                quantity_ordered=line.quantity_ordered,
                unit_cost=line.unit_cost,
            )
        )
    shipments_by_order: dict[str, list[ShipmentResult]] = {}
    for shipment in shipment_rows:
        shipments_by_order.setdefault(shipment.purchase_order_id, []).append(
            ShipmentResult(
                shipment_id=shipment.shipment_id,
                status=shipment.status,
                eta_date=shipment.eta_date,
            )
        )

    return [
        OpenPurchaseOrderResult(
            purchase_order_id=order.purchase_order_id,
            supplier_id=supplier.supplier_id,
            supplier_name=supplier.supplier_name,
            warehouse_id=warehouse.warehouse_id,
            warehouse_name=warehouse.warehouse_name,
            ordered_date=order.ordered_date,
            status=order.status,
            lines=lines_by_order.get(order.purchase_order_id, []),
            shipments=shipments_by_order.get(order.purchase_order_id, []),
        )
        for order, supplier, warehouse in order_rows
    ]


@mcp.tool()
def get_supplier_lead_time(supplier_id: str) -> SupplierLeadTimeResult:
    """Get a supplier's lead time and catalog terms in this organization.

    Lead time is supplier-product specific, so the result lists each product the
    supplier offers and its usual lead time in days.
    """
    with SessionLocal() as session:
        supplier = session.scalar(
            select(Supplier).where(
                Supplier.supplier_id == supplier_id,
                Supplier.organization_id == ORGANIZATION_ID,
            )
        )
        if supplier is None:
            raise ToolError("Supplier not found in the configured organization.")

        rows = session.execute(
            select(SupplierProduct, Product)
            .join(Product, Product.product_id == SupplierProduct.product_id)
            .where(
                SupplierProduct.supplier_id == supplier_id,
                SupplierProduct.organization_id == ORGANIZATION_ID,
                Product.organization_id == ORGANIZATION_ID,
            )
            .order_by(Product.product_name)
        ).all()

    return SupplierLeadTimeResult(
        supplier_id=supplier.supplier_id,
        supplier_name=supplier.supplier_name,
        country=supplier.country,
        products=[
            SupplierProductLeadTime(
                product_id=product.product_id,
                sku=product.sku,
                product_name=product.product_name,
                lead_time_days=offering.lead_time_days,
                unit_cost=offering.unit_cost,
                currency=offering.currency,
            )
            for offering, product in rows
        ],
    )


if __name__ == "__main__":
    mcp.run()
