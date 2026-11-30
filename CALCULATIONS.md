# Stage 4: Supply-chain calculations

The business rules live in `supplyops_api/calculations.py`. It imports only Python's standard library and does not know about FastAPI routes, SQLAlchemy, or an LLM. An API handler or a later copilot layer can call these functions with data it has already loaded.

## Definitions and limits

- **Average daily demand:** mean units sold across the provided observations. Include known zero-sale days; do not turn missing days into zero.
- **Days of inventory remaining:** on-hand quantity divided by average daily demand. Returns `None` when demand history is absent or average demand is zero, because the estimate would be unknown or unbounded.
- **Below reorder point:** on-hand quantity is strictly less than the reorder point. Equality is not below.
- **Stockout risk before next shipment:** compares days of inventory remaining with calendar days until the supplied ETA. Equality is considered at risk. Missing demand or ETA returns `None`. This is a simple estimate, not a forecast; it assumes the supplied average demand continues and does not account for reservations, safety stock, weekends, or demand variability.
- **Orders affected by a delayed shipment:** returns non-terminal purchase orders linked to shipments whose status is `delayed`. In this schema, `/orders` are supplier purchase orders. Customer orders and allocations are not modeled, so this function cannot claim which customer orders are at risk.

## Example

```python
from datetime import date

from supplyops_api.calculations import (
    average_daily_demand,
    days_of_inventory_remaining,
    is_below_reorder_point,
    stockout_risk_before_next_shipment,
)

daily_rate = average_daily_demand([8, 9, 8, 10, 11, 9, 10])
cover_days = days_of_inventory_remaining(42, daily_rate)
below_reorder = is_below_reorder_point(42, 50)
at_risk = stockout_risk_before_next_shipment(
    42, daily_rate, date(2026, 12, 4), date(2026, 11, 30)
)
```

The functions return values only. Callers can pair the result with source records and explain assumptions separately; these calculations do not create or approve purchase orders.
