"""Approval lifecycle and internal execution for copilot action drafts."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from supplyops_api.models import (
    CopilotAction,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
    SupplierProduct,
    Warehouse,
)
from supplyops_api.schemas import PurchaseOrderDraftRequest, SupplierFollowUpDraftRequest


class ActionNotFoundError(Exception):
    pass


class ActionConflictError(Exception):
    pass


class ActionProposalError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _new_action(
    *, organization_id: str, requested_by_user_id: str, action_type: str, payload: dict
) -> CopilotAction:
    return CopilotAction(
        action_id=f"ACT-{uuid4().hex.upper()}",
        organization_id=organization_id,
        requested_by_user_id=requested_by_user_id,
        action_type=action_type,
        status="pending_approval",
        request_payload=payload,
        requested_at=_now(),
    )


def prepare_purchase_order_draft(
    db: Session,
    organization_id: str,
    requester_id: str,
    request: PurchaseOrderDraftRequest,
) -> CopilotAction:
    supplier = db.scalar(select(Supplier).where(
        Supplier.supplier_id == request.supplier_id,
        Supplier.organization_id == organization_id,
    ))
    product = db.scalar(select(Product).where(
        Product.product_id == request.product_id,
        Product.organization_id == organization_id,
        Product.active.is_(True),
    ))
    warehouse = db.scalar(select(Warehouse).where(
        Warehouse.warehouse_id == request.warehouse_id,
        Warehouse.organization_id == organization_id,
    ))
    offering = db.scalar(select(SupplierProduct).where(
        SupplierProduct.supplier_id == request.supplier_id,
        SupplierProduct.product_id == request.product_id,
        SupplierProduct.organization_id == organization_id,
    ))
    if supplier is None or product is None or warehouse is None or offering is None:
        raise ActionProposalError("Supplier, active product, warehouse, and supplier offering must belong to your organization.")

    action = _new_action(
        organization_id=organization_id,
        requested_by_user_id=requester_id,
        action_type="purchase_order_draft",
        payload={
            "supplier_id": supplier.supplier_id,
            "supplier_name": supplier.supplier_name,
            "product_id": product.product_id,
            "product_name": product.product_name,
            "warehouse_id": warehouse.warehouse_id,
            "warehouse_name": warehouse.warehouse_name,
            "quantity": request.quantity,
            "unit_cost": str(offering.unit_cost),
            "currency": offering.currency,
        },
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return action


def prepare_supplier_follow_up_draft(
    db: Session,
    organization_id: str,
    requester_id: str,
    request: SupplierFollowUpDraftRequest,
) -> CopilotAction:
    supplier = db.scalar(select(Supplier).where(
        Supplier.supplier_id == request.supplier_id,
        Supplier.organization_id == organization_id,
    ))
    if supplier is None:
        raise ActionProposalError("Supplier was not found in your organization.")
    action = _new_action(
        organization_id=organization_id,
        requested_by_user_id=requester_id,
        action_type="supplier_follow_up_draft",
        payload={
            "supplier_id": supplier.supplier_id,
            "supplier_name": supplier.supplier_name,
            "subject": request.subject.strip(),
            "message": request.message.strip(),
        },
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return action


def decide_action(
    db: Session,
    *,
    action: CopilotAction,
    organization_id: str,
    approver_id: str,
    approve: bool,
    reason: str | None = None,
) -> CopilotAction:
    if action.status != "pending_approval":
        raise ActionConflictError("Only actions pending approval can be decided.")
    if approve and action.requested_by_user_id == approver_id:
        raise ActionConflictError("A different manager must approve the action request.")

    decided_at = _now()
    if not approve:
        claim = db.execute(
            update(CopilotAction)
            .where(
                CopilotAction.action_id == action.action_id,
                CopilotAction.organization_id == organization_id,
                CopilotAction.status == "pending_approval",
            )
            .values(
                status="rejected",
                approved_by_user_id=approver_id,
                decided_at=decided_at,
                completed_at=decided_at,
                result_payload={"decision": "rejected", "reason": (reason or "").strip() or None},
            )
        )
        if claim.rowcount != 1:
            db.rollback()
            raise ActionConflictError("This action was already decided by another request.")
        db.commit()
        return db.scalar(select(CopilotAction).where(
            CopilotAction.action_id == action.action_id,
            CopilotAction.organization_id == organization_id,
        ))

    # Conditional transition makes a repeated/concurrent approval execute once.
    claim = db.execute(
        update(CopilotAction)
        .where(
            CopilotAction.action_id == action.action_id,
            CopilotAction.organization_id == organization_id,
            CopilotAction.status == "pending_approval",
        )
        .values(status="approved", approved_by_user_id=approver_id, decided_at=decided_at)
    )
    if claim.rowcount != 1:
        db.rollback()
        raise ActionConflictError("This action was already decided by another request.")
    try:
        payload = action.request_payload
        if action.action_type == "purchase_order_draft":
            offering = db.scalar(select(SupplierProduct).where(
                SupplierProduct.supplier_id == payload["supplier_id"],
                SupplierProduct.product_id == payload["product_id"],
                SupplierProduct.organization_id == organization_id,
                SupplierProduct.supplier_id.in_(select(Supplier.supplier_id).where(Supplier.organization_id == organization_id)),
                SupplierProduct.product_id.in_(select(Product.product_id).where(
                    Product.organization_id == organization_id,
                    Product.active.is_(True),
                )),
            ))
            warehouse = db.scalar(select(Warehouse).where(
                Warehouse.warehouse_id == payload["warehouse_id"],
                Warehouse.organization_id == organization_id,
            ))
            if offering is None or warehouse is None or Decimal(str(offering.unit_cost)) != Decimal(payload["unit_cost"]):
                raise ActionProposalError("Supplier terms changed. Prepare a new purchase-order draft for review.")
            po_id = f"PO-COP-{uuid4().hex[:12].upper()}"
            db.add(PurchaseOrder(
                purchase_order_id=po_id,
                organization_id=organization_id,
                supplier_id=payload["supplier_id"],
                warehouse_id=payload["warehouse_id"],
                ordered_date=decided_at.date(),
                status="draft",
            ))
            db.add(PurchaseOrderLine(
                purchase_order_id=po_id,
                line_number=1,
                organization_id=organization_id,
                product_id=payload["product_id"],
                quantity_ordered=payload["quantity"],
                unit_cost=offering.unit_cost,
            ))
            action.result_payload = {
                "purchase_order_id": po_id,
                "status": "draft",
                "quantity": payload["quantity"],
                "unit_cost": str(offering.unit_cost),
                "total_cost": str(Decimal(str(offering.unit_cost)) * payload["quantity"]),
                "currency": offering.currency,
            }
        elif action.action_type == "supplier_follow_up_draft":
            action.result_payload = {
                "draft_saved": True,
                "supplier_id": payload["supplier_id"],
                "delivery_status": "not_sent",
                "note": "Approved and stored as a supplier follow-up draft; no message was sent.",
            }
        else:
            raise ActionProposalError("This action type cannot be executed.")
        action.status = "executed"
        action.approved_by_user_id = approver_id
        action.decided_at = decided_at
        action.completed_at = _now()
        db.commit()
        db.refresh(action)
        return action
    except ActionProposalError as exc:
        db.rollback()
        failed_at = _now()
        db.execute(
            update(CopilotAction)
            .where(CopilotAction.action_id == action.action_id, CopilotAction.status == "pending_approval")
            .values(
                status="failed",
                approved_by_user_id=approver_id,
                decided_at=decided_at,
                completed_at=failed_at,
                result_payload={"error": str(exc)},
            )
        )
        db.commit()
        return db.scalar(select(CopilotAction).where(
            CopilotAction.action_id == action.action_id,
            CopilotAction.organization_id == organization_id,
        ))
    except Exception:
        db.rollback()
        failed_at = _now()
        db.execute(
            update(CopilotAction)
            .where(CopilotAction.action_id == action.action_id, CopilotAction.status == "pending_approval")
            .values(
                status="failed",
                approved_by_user_id=approver_id,
                decided_at=decided_at,
                completed_at=failed_at,
                result_payload={"error": "Action execution failed; no action was committed."},
            )
        )
        db.commit()
        return db.scalar(select(CopilotAction).where(
            CopilotAction.action_id == action.action_id,
            CopilotAction.organization_id == organization_id,
        ))
