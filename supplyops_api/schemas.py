from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ProductSummary(BaseModel):
    product_id: str
    sku: str
    product_name: str
    unit_of_measure: str

    model_config = ConfigDict(from_attributes=True)


class WarehouseSummary(BaseModel):
    warehouse_id: str
    warehouse_name: str
    city: str
    region: str

    model_config = ConfigDict(from_attributes=True)


class InventoryRead(BaseModel):
    product: ProductSummary
    warehouse: WarehouseSummary
    on_hand_quantity: int
    reorder_point: int
    below_reorder_point: bool
    as_of_date: date


class ShipmentRead(BaseModel):
    shipment_id: str
    status: str
    shipped_date: date | None
    eta_date: date | None
    carrier_reference: str | None

    model_config = ConfigDict(from_attributes=True)


class PurchaseOrderLineRead(BaseModel):
    line_number: int
    product: ProductSummary
    quantity_ordered: int
    unit_cost: Decimal

    model_config = ConfigDict(from_attributes=True)


class PurchaseOrderRead(BaseModel):
    purchase_order_id: str
    supplier_id: str
    supplier_name: str
    warehouse_id: str
    warehouse_name: str
    ordered_date: date
    status: str
    lines: list[PurchaseOrderLineRead]
    shipments: list[ShipmentRead]

    model_config = ConfigDict(from_attributes=True)


class SupplierProductRead(BaseModel):
    product: ProductSummary
    lead_time_days: int
    unit_cost: Decimal
    currency: str

    model_config = ConfigDict(from_attributes=True)


class SupplierRead(BaseModel):
    supplier_id: str
    supplier_name: str
    country: str
    products: list[SupplierProductRead]

    model_config = ConfigDict(from_attributes=True)


class HealthRead(BaseModel):
    status: str


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=256)


class TokenRead(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class UserRead(BaseModel):
    user_id: str
    email: str
    full_name: str
    role_name: str

    model_config = ConfigDict(from_attributes=True)


class CurrentUserRead(UserRead):
    organization_id: str
    organization_name: str


class OrganizationUserRead(UserRead):
    organization_id: str


class CopilotAskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=4000)


class ToolEvidenceRead(BaseModel):
    tool_name: str
    arguments: dict[str, Any]
    result: Any


class CopilotAskResponse(BaseModel):
    answer: str
    sources: list[ToolEvidenceRead]


class PurchaseOrderDraftRequest(BaseModel):
    supplier_id: str = Field(min_length=1, max_length=100)
    product_id: str = Field(min_length=1, max_length=100)
    warehouse_id: str = Field(min_length=1, max_length=100)
    quantity: int = Field(gt=0, le=1_000_000)


class SupplierFollowUpDraftRequest(BaseModel):
    supplier_id: str = Field(min_length=1, max_length=100)
    subject: str = Field(min_length=3, max_length=200)
    message: str = Field(min_length=3, max_length=4000)


class ActionDecisionRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class CopilotActionRead(BaseModel):
    action_id: str
    organization_id: str
    requested_by_user_id: str
    approved_by_user_id: str | None
    action_type: Literal["purchase_order_draft", "supplier_follow_up_draft"]
    status: Literal["pending_approval", "executed", "rejected", "failed"]
    request_payload: dict[str, Any]
    result_payload: dict[str, Any] | None
    requested_at: datetime
    decided_at: datetime | None
    completed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class ReplenishmentReportRequest(BaseModel):
    demand_days: int = Field(default=7, ge=1, le=90)


class BackgroundJobRead(BaseModel):
    job_id: str
    organization_id: str
    requested_by_user_id: str
    job_type: Literal["replenishment_report"]
    status: Literal["queued", "running", "completed", "failed"]
    progress_percent: int
    progress_message: str
    request_payload: dict[str, Any]
    result_payload: dict[str, Any] | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)
