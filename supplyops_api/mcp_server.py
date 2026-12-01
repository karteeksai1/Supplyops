"""Read-only MCP tools for the configured local Supplyops organization."""

from datetime import date
from decimal import Decimal
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from supplyops_api.calculations import average_daily_demand
from supplyops_api.database import SessionLocal
from supplyops_api.models import (
    DailyDemand,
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
    warehouse_city: str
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


class DemandObservation(BaseModel):
    demand_date: date
    units_sold: int


class RecentDemandResult(BaseModel):
    product_id: str
    sku: str
    product_name: str
    warehouse_id: str
    warehouse_name: str
    warehouse_city: str
    window_start: date
    window_end: date
    observation_days: int
    total_units_sold: int
    average_daily_demand: float | None
    observations: list[DemandObservation]


@mcp.tool()
def get_inventory(
    product_id: Annotated[str, Field(description="Product ID, SKU, or exact product name.")],
    warehouse_id: Annotated[str | None, Field(description="Warehouse ID, warehouse name, or city.")] = None,
) -> list[InventoryResult]:
    """Get current inventory for a product, optionally limited to one warehouse or city.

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
            or_(Product.product_id == product_id, Product.sku == product_id, Product.product_name == product_id),
        )
    )
    if warehouse_id is not None:
        statement = statement.where(
            or_(
                Warehouse.warehouse_id == warehouse_id,
                func.lower(Warehouse.warehouse_name) == warehouse_id.lower(),
                func.lower(Warehouse.city) == warehouse_id.lower(),
            )
        )

    with SessionLocal() as session:
        rows = session.execute(statement.order_by(Inventory.warehouse_id)).all()

    return [
        InventoryResult(
            product_id=product.product_id,
            sku=product.sku,
            product_name=product.product_name,
            warehouse_id=warehouse.warehouse_id,
            warehouse_name=warehouse.warehouse_name,
            warehouse_city=warehouse.city,
            on_hand_quantity=inventory.on_hand_quantity,
            reorder_point=inventory.reorder_point,
            below_reorder_point=inventory.on_hand_quantity < inventory.reorder_point,
            as_of_date=inventory.as_of_date,
        )
        for inventory, product, warehouse in rows
    ]


@mcp.tool()
def list_open_purchase_orders(
    product_id: Annotated[str, Field(description="Product ID, SKU, or exact product name.")],
    warehouse_id: Annotated[str | None, Field(description="Optional warehouse ID, warehouse name, or city.")] = None,
) -> list[OpenPurchaseOrderResult]:
    """List open supplier purchase orders for a product in this organization.

    Optionally limit results to a warehouse ID, warehouse name, or city. Includes
    supplier, destination, matching product line, and shipment status/ETA. Draft,
    received, and cancelled purchase orders are excluded.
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
            PurchaseOrder.status.in_(OPEN_ORDER_STATUSES),
        )
        .distinct()
        .order_by(PurchaseOrder.ordered_date.desc())
    )

    with SessionLocal() as session:
        matching_product_ids = session.scalars(
            select(Product.product_id).where(
                Product.organization_id == ORGANIZATION_ID,
                or_(
                    Product.product_id == product_id,
                    Product.sku == product_id,
                    Product.product_name == product_id,
                ),
            )
        ).all()
        if not matching_product_ids:
            return []
        statement = statement.where(PurchaseOrderLine.product_id.in_(matching_product_ids))
        if warehouse_id is not None:
            statement = statement.where(
                or_(
                    Warehouse.warehouse_id == warehouse_id,
                    func.lower(Warehouse.warehouse_name) == warehouse_id.lower(),
                    func.lower(Warehouse.city) == warehouse_id.lower(),
                )
            )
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
                PurchaseOrderLine.product_id.in_(matching_product_ids),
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
def get_supplier_lead_time(
    supplier_id: Annotated[str, Field(description="Supplier ID or exact supplier name.")],
) -> SupplierLeadTimeResult:
    """Get a supplier's lead time and catalog terms in this organization.

    Lead time is supplier-product specific, so the result lists each product the
    supplier offers and its usual lead time in days.
    """
    with SessionLocal() as session:
        supplier = session.scalar(
            select(Supplier).where(
                or_(
                    Supplier.supplier_id == supplier_id,
                    func.lower(Supplier.supplier_name) == supplier_id.lower(),
                ),
                Supplier.organization_id == ORGANIZATION_ID,
            )
        )
        if supplier is None:
            raise ToolError("Supplier not found in the configured organization.")

        rows = session.execute(
            select(SupplierProduct, Product)
            .join(Product, Product.product_id == SupplierProduct.product_id)
            .where(
                SupplierProduct.supplier_id == supplier.supplier_id,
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


@mcp.tool()
def get_recent_demand(
    product_id: Annotated[str, Field(description="Product ID, SKU, or exact product name.")],
    warehouse_id: Annotated[str, Field(description="Warehouse ID, warehouse name, or city.")],
    days: Annotated[int, Field(ge=1, le=90)] = 7,
) -> RecentDemandResult:
    """Get daily sales observations and average demand for a product and warehouse.

    Uses the latest inventory snapshot date as the end of the window. The average
    is calculated from recorded observation rows; missing days are not assumed to
    be zero. Returns an empty observation list when no demand history is available.
    """
    with SessionLocal() as session:
        product = session.scalar(
            select(Product).where(
                Product.organization_id == ORGANIZATION_ID,
                or_(Product.product_id == product_id, Product.sku == product_id, Product.product_name == product_id),
            )
        )
        warehouse = session.scalar(
            select(Warehouse).where(
                Warehouse.organization_id == ORGANIZATION_ID,
                or_(
                    Warehouse.warehouse_id == warehouse_id,
                    func.lower(Warehouse.warehouse_name) == warehouse_id.lower(),
                    func.lower(Warehouse.city) == warehouse_id.lower(),
                ),
            )
        )
        if product is None or warehouse is None:
            raise ToolError("Product or warehouse not found in the configured organization.")

        as_of_date = session.scalar(
            select(func.max(Inventory.as_of_date)).where(
                Inventory.organization_id == ORGANIZATION_ID,
                Inventory.product_id == product.product_id,
                Inventory.warehouse_id == warehouse.warehouse_id,
            )
        )
        if as_of_date is None:
            as_of_date = session.scalar(
                select(func.max(DailyDemand.demand_date)).where(
                    DailyDemand.organization_id == ORGANIZATION_ID,
                    DailyDemand.product_id == product.product_id,
                    DailyDemand.warehouse_id == warehouse.warehouse_id,
                )
            )
        if as_of_date is None:
            as_of_date = date.today()
        window_start = date.fromordinal(as_of_date.toordinal() - days + 1)
        observations = session.scalars(
            select(DailyDemand)
            .where(
                DailyDemand.organization_id == ORGANIZATION_ID,
                DailyDemand.product_id == product.product_id,
                DailyDemand.warehouse_id == warehouse.warehouse_id,
                DailyDemand.demand_date >= window_start,
                DailyDemand.demand_date <= as_of_date,
            )
            .order_by(DailyDemand.demand_date)
        ).all()

    units = [row.units_sold for row in observations]
    return RecentDemandResult(
        product_id=product.product_id,
        sku=product.sku,
        product_name=product.product_name,
        warehouse_id=warehouse.warehouse_id,
        warehouse_name=warehouse.warehouse_name,
        warehouse_city=warehouse.city,
        window_start=window_start,
        window_end=as_of_date,
        observation_days=len(observations),
        total_units_sold=sum(units),
        average_daily_demand=average_daily_demand(units),
        observations=[DemandObservation(demand_date=row.demand_date, units_sold=row.units_sold) for row in observations],
    )


if __name__ == "__main__":
    mcp.run()
