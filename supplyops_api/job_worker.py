"""RQ background tasks for organization-scoped replenishment reports."""

from datetime import date, datetime, timedelta

from sqlalchemy import func, select, update

from supplyops_api.calculations import (
    average_daily_demand,
    days_of_inventory_remaining,
    is_below_reorder_point,
    stockout_risk_before_next_shipment,
)
from supplyops_api.database import SessionLocal
from supplyops_api.models import (
    BackgroundJob,
    DailyDemand,
    Inventory,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    Shipment,
    Warehouse,
)


OPEN_ORDER_STATUSES = ("submitted", "confirmed", "partially_received")
TERMINAL_SHIPMENT_STATUSES = ("delivered", "cancelled")


def _now() -> datetime:
    return datetime.utcnow()


def _set_job(job_id: str, organization_id: str, **values: object) -> None:
    values["updated_at"] = _now()
    with SessionLocal() as session:
        session.execute(
            update(BackgroundJob)
            .where(BackgroundJob.job_id == job_id, BackgroundJob.organization_id == organization_id)
            .values(**values)
        )
        session.commit()


def run_replenishment_report(job_id: str, organization_id: str, demand_days: int = 7) -> None:
    """Calculate inventory coverage and inbound shipment risks for every stock row."""
    claimed_at = _now()
    with SessionLocal() as session:
        claimed = session.execute(
            update(BackgroundJob)
            .where(
                BackgroundJob.job_id == job_id,
                BackgroundJob.organization_id == organization_id,
                BackgroundJob.status == "queued",
            )
            .values(
                status="running",
                progress_percent=0,
                progress_message="Loading inventory positions.",
                updated_at=claimed_at,
            )
        )
        session.commit()
        if claimed.rowcount != 1:
            return

    try:
        with SessionLocal() as session:
            rows = session.execute(
                select(Inventory, Product, Warehouse)
                .join(Product, Product.product_id == Inventory.product_id)
                .join(Warehouse, Warehouse.warehouse_id == Inventory.warehouse_id)
                .where(
                    Inventory.organization_id == organization_id,
                    Product.organization_id == organization_id,
                    Product.active.is_(True),
                    Warehouse.organization_id == organization_id,
                )
                .order_by(Product.product_name, Warehouse.warehouse_name)
            ).all()
            inventory_rows = [(inventory, product, warehouse) for inventory, product, warehouse in rows]

        total = len(inventory_rows)
        positions: list[dict] = []
        for index, (inventory, product, warehouse) in enumerate(inventory_rows, start=1):
            as_of = inventory.as_of_date
            window_start = as_of - timedelta(days=demand_days - 1)
            with SessionLocal() as session:
                observations = session.scalars(
                    select(DailyDemand)
                    .where(
                        DailyDemand.organization_id == organization_id,
                        DailyDemand.product_id == inventory.product_id,
                        DailyDemand.warehouse_id == inventory.warehouse_id,
                        DailyDemand.demand_date >= window_start,
                        DailyDemand.demand_date <= as_of,
                    )
                    .order_by(DailyDemand.demand_date)
                ).all()
                shipment_rows = session.execute(
                    select(Shipment, PurchaseOrder)
                    .join(PurchaseOrder, PurchaseOrder.purchase_order_id == Shipment.purchase_order_id)
                    .join(PurchaseOrderLine, PurchaseOrderLine.purchase_order_id == PurchaseOrder.purchase_order_id)
                    .where(
                        Shipment.organization_id == organization_id,
                        PurchaseOrder.organization_id == organization_id,
                        PurchaseOrderLine.organization_id == organization_id,
                        PurchaseOrderLine.product_id == inventory.product_id,
                        PurchaseOrder.warehouse_id == inventory.warehouse_id,
                        PurchaseOrder.status.in_(OPEN_ORDER_STATUSES),
                        Shipment.status.not_in(TERMINAL_SHIPMENT_STATUSES),
                        Shipment.eta_date.is_not(None),
                    )
                    .order_by(Shipment.eta_date)
                ).all()
                inbound_quantity = session.scalar(
                    select(func.coalesce(func.sum(PurchaseOrderLine.quantity_ordered), 0))
                    .join(PurchaseOrder, PurchaseOrder.purchase_order_id == PurchaseOrderLine.purchase_order_id)
                    .where(
                        PurchaseOrderLine.organization_id == organization_id,
                        PurchaseOrderLine.product_id == inventory.product_id,
                        PurchaseOrderLine.purchase_order_id == PurchaseOrder.purchase_order_id,
                        PurchaseOrder.organization_id == organization_id,
                        PurchaseOrder.warehouse_id == inventory.warehouse_id,
                        PurchaseOrder.status.in_(OPEN_ORDER_STATUSES),
                    )
                )

            units = [row.units_sold for row in observations]
            complete_window = len(units) == demand_days
            daily_rate = average_daily_demand(units) if complete_window else None
            eligible_shipments = [
                shipment for shipment, order in shipment_rows
                if shipment.eta_date is not None
            ]
            next_shipment = eligible_shipments[0] if eligible_shipments else None
            eta = next_shipment.eta_date if next_shipment else None
            risk = (
                stockout_risk_before_next_shipment(
                    inventory.on_hand_quantity, daily_rate, eta, as_of
                )
                if complete_window and eta is not None
                else None
            )
            below_reorder = is_below_reorder_point(inventory.on_hand_quantity, inventory.reorder_point)
            suggested_quantity = max(
                inventory.reorder_point - inventory.on_hand_quantity - int(inbound_quantity or 0),
                0,
            )
            if risk is True:
                recommendation = "Review the inbound shipment and consider expediting it."
            elif below_reorder and suggested_quantity > 0:
                recommendation = "Review replenishment; available stock plus inbound units is below the reorder point."
            elif daily_rate is None:
                recommendation = "Review demand history; the requested demand window is incomplete."
            else:
                recommendation = "Monitor inventory and the next inbound shipment."

            positions.append({
                "product_id": product.product_id,
                "sku": product.sku,
                "product_name": product.product_name,
                "warehouse_id": warehouse.warehouse_id,
                "warehouse_name": warehouse.warehouse_name,
                "warehouse_city": warehouse.city,
                "as_of_date": as_of.isoformat(),
                "on_hand_quantity": inventory.on_hand_quantity,
                "reorder_point": inventory.reorder_point,
                "below_reorder_point": below_reorder,
                "demand_window_days": demand_days,
                "demand_observation_days": len(units),
                "demand_window_complete": complete_window,
                "average_daily_demand": daily_rate,
                "days_of_inventory_remaining": days_of_inventory_remaining(
                    inventory.on_hand_quantity, daily_rate
                ),
                "open_inbound_quantity": int(inbound_quantity or 0),
                "quantity_to_reorder_point_after_inbound": suggested_quantity,
                "next_shipment_eta": eta.isoformat() if eta else None,
                "stockout_risk_before_next_shipment": risk,
                "recommendation": recommendation,
            })
            percent = int(index * 100 / total) if total else 100
            _set_job(
                job_id,
                organization_id,
                progress_percent=percent,
                progress_message=f"Checked {index} of {total} inventory positions.",
            )

        result = {
            "demand_window_days": demand_days,
            "inventory_positions_checked": total,
            "below_reorder_point_count": sum(row["below_reorder_point"] for row in positions),
            "stockout_risk_count": sum(row["stockout_risk_before_next_shipment"] is True for row in positions),
            "inconclusive_count": sum(row["stockout_risk_before_next_shipment"] is None for row in positions),
            "positions": positions,
        }
        completed_at = _now()
        _set_job(
            job_id,
            organization_id,
            status="completed",
            progress_percent=100,
            progress_message="Replenishment report is ready.",
            result_payload=result,
            error_message=None,
            completed_at=completed_at,
        )
    except Exception:
        _set_job(
            job_id,
            organization_id,
            status="failed",
            progress_message="The replenishment report could not be completed.",
            error_message="The worker encountered an error. Retry the report or check worker logs.",
            completed_at=_now(),
        )
        raise
