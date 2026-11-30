"""Pure supply-chain calculations.

This module intentionally has no FastAPI, database, or LLM dependencies. Callers
provide the values needed for each calculation and decide how to present results.
"""

from collections.abc import Iterable
from datetime import date
from math import isfinite
from typing import Protocol, TypeVar


class PurchaseOrderLike(Protocol):
    purchase_order_id: str
    status: str


class ShipmentLike(Protocol):
    purchase_order_id: str
    status: str


OrderT = TypeVar("OrderT", bound=PurchaseOrderLike)


def average_daily_demand(units_sold_by_day: Iterable[int]) -> float | None:
    """Return the arithmetic mean of supplied daily sales, or None with no observations.

    Include zero-sale days in the input. Missing dates should not be fabricated as
    zero; callers should pass only dates known to have complete sales data.
    """
    observations = list(units_sold_by_day)
    if any(units < 0 for units in observations):
        raise ValueError("Daily units sold cannot be negative")
    if not observations:
        return None
    return sum(observations) / len(observations)


def days_of_inventory_remaining(
    on_hand_quantity: int,
    average_daily_demand_value: float | None,
) -> float | None:
    """Estimate coverage days from stock and average daily demand.

    Returns None when demand is missing or zero because a finite cover estimate
    cannot be calculated. The returned value is not rounded.
    """
    if on_hand_quantity < 0:
        raise ValueError("On-hand quantity cannot be negative")
    if average_daily_demand_value is None:
        return None
    if not isfinite(average_daily_demand_value) or average_daily_demand_value < 0:
        raise ValueError("Average daily demand must be a finite, non-negative number")
    if average_daily_demand_value == 0:
        return None
    return on_hand_quantity / average_daily_demand_value


def is_below_reorder_point(on_hand_quantity: int, reorder_point: int) -> bool:
    """Return whether on-hand stock is strictly less than the reorder point."""
    if on_hand_quantity < 0 or reorder_point < 0:
        raise ValueError("Inventory quantity and reorder point cannot be negative")
    return on_hand_quantity < reorder_point


def stockout_risk_before_next_shipment(
    on_hand_quantity: int,
    average_daily_demand_value: float | None,
    shipment_eta_date: date | None,
    as_of_date: date,
) -> bool | None:
    """Estimate whether stock may run out by the next shipment's ETA.

    Returns None if demand or ETA is unavailable. A stock cover period equal to
    the days until ETA is considered at risk (a conservative boundary). An ETA in
    the past is treated as arriving today; shipment delay itself is tracked by its
    status, not inferred from this stock calculation.
    """
    days_remaining = days_of_inventory_remaining(on_hand_quantity, average_daily_demand_value)
    if shipment_eta_date is None or days_remaining is None:
        return None
    days_until_eta = max((shipment_eta_date - as_of_date).days, 0)
    return days_remaining <= days_until_eta


def orders_affected_by_delayed_shipment(
    purchase_orders: Iterable[OrderT],
    shipments: Iterable[ShipmentLike],
) -> list[OrderT]:
    """Return open purchase orders linked to one or more delayed shipments.

    The current dataset's orders are inbound supplier purchase orders. A delayed
    shipment directly affects its linked purchase order. Determining downstream
    customer-order impact needs customer order lines, quantities, and promise dates,
    which are not part of the current data model.
    """
    delayed_order_ids = {
        shipment.purchase_order_id
        for shipment in shipments
        if shipment.status.strip().lower() == "delayed"
    }
    terminal_statuses = {"received", "cancelled"}
    return [
        order
        for order in purchase_orders
        if order.purchase_order_id in delayed_order_ids
        and order.status.strip().lower() not in terminal_statuses
    ]
