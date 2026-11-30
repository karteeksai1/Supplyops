from fastapi import Depends, FastAPI, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from supplyops_api.database import get_db
from supplyops_api.models import Inventory, PurchaseOrder, PurchaseOrderLine, Supplier, SupplierProduct
from supplyops_api.schemas import (
    HealthRead,
    InventoryRead,
    ProductSummary,
    PurchaseOrderLineRead,
    PurchaseOrderRead,
    ShipmentRead,
    SupplierProductRead,
    SupplierRead,
    WarehouseSummary,
)


app = FastAPI(
    title="Supplyops API",
    description="Read-only inventory and purchasing data for the Supplyops operations copilot.",
    version="0.1.0",
)


@app.get("/health", response_model=HealthRead, tags=["meta"])
def health() -> HealthRead:
    return HealthRead(status="ok")


def inventory_read(row: Inventory) -> InventoryRead:
    return InventoryRead(
        product=ProductSummary.model_validate(row.product),
        warehouse=WarehouseSummary.model_validate(row.warehouse),
        on_hand_quantity=row.on_hand_quantity,
        reorder_point=row.reorder_point,
        below_reorder_point=row.on_hand_quantity < row.reorder_point,
        as_of_date=row.as_of_date,
    )


@app.get("/inventory", response_model=list[InventoryRead], tags=["inventory"])
def list_inventory(
    product_id: str | None = Query(default=None),
    warehouse_id: str | None = Query(default=None),
    below_reorder_point: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[InventoryRead]:
    statement = select(Inventory).options(joinedload(Inventory.product), joinedload(Inventory.warehouse))
    if product_id is not None:
        statement = statement.where(Inventory.product_id == product_id)
    if warehouse_id is not None:
        statement = statement.where(Inventory.warehouse_id == warehouse_id)
    rows = db.scalars(statement.order_by(Inventory.product_id, Inventory.warehouse_id)).all()
    result = [inventory_read(row) for row in rows]
    if below_reorder_point is not None:
        result = [item for item in result if item.below_reorder_point is below_reorder_point]
    return result


@app.get("/inventory/{product_id}", response_model=list[InventoryRead], tags=["inventory"])
def inventory_for_product(product_id: str, db: Session = Depends(get_db)) -> list[InventoryRead]:
    statement = (
        select(Inventory)
        .where(Inventory.product_id == product_id)
        .options(joinedload(Inventory.product), joinedload(Inventory.warehouse))
        .order_by(Inventory.warehouse_id)
    )
    rows = db.scalars(statement).all()
    if not rows:
        raise HTTPException(status_code=404, detail=f"No inventory found for product '{product_id}'")
    return [inventory_read(row) for row in rows]


@app.get("/orders", response_model=list[PurchaseOrderRead], tags=["orders"])
def list_orders(
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[PurchaseOrderRead]:
    statement = select(PurchaseOrder).options(
        joinedload(PurchaseOrder.supplier),
        joinedload(PurchaseOrder.warehouse),
        selectinload(PurchaseOrder.lines).joinedload(PurchaseOrderLine.product),
        selectinload(PurchaseOrder.shipments),
    )
    if status is not None:
        statement = statement.where(PurchaseOrder.status == status)
    orders = db.scalars(statement.order_by(PurchaseOrder.ordered_date.desc())).unique().all()
    return [
        PurchaseOrderRead(
            purchase_order_id=order.purchase_order_id,
            supplier_id=order.supplier_id,
            supplier_name=order.supplier.supplier_name,
            warehouse_id=order.warehouse_id,
            warehouse_name=order.warehouse.warehouse_name,
            ordered_date=order.ordered_date,
            status=order.status,
            lines=[PurchaseOrderLineRead.model_validate(line) for line in order.lines],
            shipments=[ShipmentRead.model_validate(shipment) for shipment in order.shipments],
        )
        for order in orders
    ]


@app.get("/suppliers/{supplier_id}", response_model=SupplierRead, tags=["suppliers"])
def supplier_detail(supplier_id: str, db: Session = Depends(get_db)) -> SupplierRead:
    statement = select(Supplier).where(Supplier.supplier_id == supplier_id).options(
        selectinload(Supplier.products).joinedload(SupplierProduct.product)
    )
    supplier = db.scalar(statement)
    if supplier is None:
        raise HTTPException(status_code=404, detail=f"Supplier '{supplier_id}' was not found")
    return SupplierRead(
        supplier_id=supplier.supplier_id,
        supplier_name=supplier.supplier_name,
        country=supplier.country,
        products=[SupplierProductRead.model_validate(item) for item in supplier.products],
    )
