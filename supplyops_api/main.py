import asyncio
import json
from datetime import datetime
import time
from time import monotonic
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from supplyops_api.auth import authenticate_user, create_access_token, get_current_user, require_roles
from supplyops_api.actions import (
    ActionConflictError,
    ActionProposalError,
    decide_action,
    prepare_purchase_order_draft,
    prepare_supplier_follow_up_draft,
)
from supplyops_api.copilot import GroqKeyMissingError, GroqRequestError, answer_question
from supplyops_api.database import get_db
from supplyops_api.database import SessionLocal
from supplyops_api.job_queue import enqueue_replenishment_report
from supplyops_api.observability import (
    CONTENT_TYPE_LATEST,
    HTTP_DURATION,
    HTTP_FAILURES,
    HTTP_REQUESTS,
    check_rate_limit,
    close_rate_limit_client,
    logger,
    metrics_payload,
    request_id_context,
)
from supplyops_api.models import (
    BackgroundJob,
    Inventory,
    CopilotAction,
    Organization,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    Shipment,
    Supplier,
    SupplierProduct,
    User,
    Warehouse,
)
from supplyops_api.schemas import (
    CurrentUserRead,
    CopilotAskRequest,
    CopilotAskResponse,
    CopilotActionRead,
    ActionDecisionRequest,
    BackgroundJobRead,
    HealthRead,
    InventoryRead,
    LoginRequest,
    OrganizationUserRead,
    PurchaseOrderDraftRequest,
    ReplenishmentReportRequest,
    PurchaseOrderLineRead,
    PurchaseOrderRead,
    ShipmentRead,
    SupplierProductRead,
    SupplierRead,
    SupplierFollowUpDraftRequest,
    TokenRead,
    UserRead,
)
from supplyops_api.settings import settings
from redis import Redis


app = FastAPI(
    title="Supplyops API",
    description="Authenticated, organization-scoped supply-chain data for the Supplyops operations copilot.",
    version="0.2.0",
)


def _metric_route(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", "unmatched")


@app.middleware("http")
async def request_observability(request: Request, call_next):
    supplied_id = request.headers.get("x-request-id", "")
    try:
        request_id = str(UUID(supplied_id))
    except (ValueError, TypeError, AttributeError):
        request_id = str(uuid4())
    context_token = request_id_context.set(request_id)
    request.state.request_id = request_id
    started = time.perf_counter()
    rate_limited = request.url.path not in {"/health", "/health/live", "/health/ready", "/metrics"}
    if rate_limited:
        authorization = request.headers.get("authorization", "")
        identity = authorization[7:] if authorization.lower().startswith("bearer ") else (
            request.client.host if request.client else "unknown"
        )
        allowed, remaining, retry_after = await check_rate_limit(identity)
        if not allowed:
            response = JSONResponse(
                {"detail": "Rate limit exceeded. Retry after the current one-minute window."},
                status_code=429,
                headers={
                    "X-Request-ID": request_id,
                    "X-RateLimit-Limit": str(settings.rate_limit_per_minute),
                    "X-RateLimit-Remaining": "0",
                    "Retry-After": str(retry_after),
                },
            )
            route = _metric_route(request)
            HTTP_REQUESTS.labels(request.method, route, "429").inc()
            HTTP_DURATION.labels(request.method, route).observe(time.perf_counter() - started)
            logger.warning("http_request_rate_limited", extra={"event_data": {"method": request.method, "route": route, "status": 429}})
            request_id_context.reset(context_token)
            return response
        request.state.rate_limit_remaining = remaining

    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        if rate_limited:
            response.headers["X-RateLimit-Limit"] = str(settings.rate_limit_per_minute)
            response.headers["X-RateLimit-Remaining"] = str(request.state.rate_limit_remaining)
        return response
    except Exception:
        logger.exception("http_request_unhandled_error", extra={"event_data": {"method": request.method, "route": _metric_route(request)}})
        raise
    finally:
        route = _metric_route(request)
        duration = time.perf_counter() - started
        HTTP_REQUESTS.labels(request.method, route, str(status_code)).inc()
        HTTP_DURATION.labels(request.method, route).observe(duration)
        if status_code >= 500:
            HTTP_FAILURES.inc()
        logger.info(
            "http_request_completed",
            extra={"event_data": {"method": request.method, "route": route, "status": status_code, "latency_ms": round(duration * 1000, 2)}},
        )
        request_id_context.reset(context_token)


@app.on_event("shutdown")
async def close_observability_connections() -> None:
    await close_rate_limit_client()

DbSession = Annotated[Session, Depends(get_db)]
AuthenticatedUser = Annotated[User, Depends(get_current_user)]
ActionRequester = Annotated[User, Depends(require_roles("operator", "manager"))]
ActionApprover = Annotated[User, Depends(require_roles("manager"))]


@app.get("/health", response_model=HealthRead, tags=["meta"])
def health() -> HealthRead:
    return HealthRead(status="ok")


@app.get("/health/live", response_model=HealthRead, tags=["meta"])
def liveness() -> HealthRead:
    return HealthRead(status="ok")


@app.get("/health/ready", tags=["meta"])
def readiness(db: DbSession) -> dict:
    components = {"database": "ok", "redis": "ok"}
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        components["database"] = "unavailable"
    redis_client = None
    try:
        redis_client = Redis.from_url(settings.redis_url, socket_connect_timeout=0.25, socket_timeout=0.25)
        redis_client.ping()
    except Exception:
        components["redis"] = "unavailable"
    finally:
        if redis_client is not None:
            redis_client.close()
    state = "ok" if all(value == "ok" for value in components.values()) else "degraded"
    if state != "ok":
        raise HTTPException(status_code=503, detail={"status": state, "components": components})
    return {"status": state, "components": components}


@app.get("/metrics", include_in_schema=False, tags=["meta"])
def prometheus_metrics() -> Response:
    return Response(content=metrics_payload(), media_type=CONTENT_TYPE_LATEST)


@app.post("/auth/token", response_model=TokenRead, tags=["authentication"])
def login(body: LoginRequest, db: DbSession) -> TokenRead:
    user = authenticate_user(body.email, body.password, db)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return TokenRead(
        access_token=create_access_token(user.user_id),
        expires_in=settings.access_token_expire_minutes * 60,
    )


@app.get("/auth/me", response_model=CurrentUserRead, tags=["authentication"])
def current_user_profile(current_user: AuthenticatedUser, db: DbSession) -> CurrentUserRead:
    organization = db.get(Organization, current_user.organization_id)
    if organization is None:
        raise HTTPException(status_code=401, detail="User organization is unavailable")
    return CurrentUserRead(
        user_id=current_user.user_id,
        email=current_user.email,
        full_name=current_user.full_name,
        role_name=current_user.role_name,
        organization_id=organization.organization_id,
        organization_name=organization.organization_name,
    )


@app.post("/copilot/ask", response_model=CopilotAskResponse, tags=["copilot"])
async def ask_copilot(request: CopilotAskRequest, current_user: AuthenticatedUser) -> CopilotAskResponse:
    try:
        return await answer_question(request.question, current_user.organization_id)
    except GroqKeyMissingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GroqRequestError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="The copilot could not complete this request.") from exc


@app.post("/copilot/actions/purchase-order-draft", response_model=CopilotActionRead, status_code=201, tags=["copilot actions"])
def request_purchase_order_draft(
    request: PurchaseOrderDraftRequest,
    current_user: ActionRequester,
    db: DbSession,
) -> CopilotActionRead:
    try:
        return prepare_purchase_order_draft(
            db, current_user.organization_id, current_user.user_id, request
        )
    except ActionProposalError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/copilot/actions/supplier-follow-up-draft", response_model=CopilotActionRead, status_code=201, tags=["copilot actions"])
def request_supplier_follow_up_draft(
    request: SupplierFollowUpDraftRequest,
    current_user: ActionRequester,
    db: DbSession,
) -> CopilotActionRead:
    try:
        return prepare_supplier_follow_up_draft(
            db, current_user.organization_id, current_user.user_id, request
        )
    except ActionProposalError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/copilot/actions", response_model=list[CopilotActionRead], tags=["copilot actions"])
def list_copilot_actions(current_user: AuthenticatedUser, db: DbSession) -> list[CopilotActionRead]:
    return db.scalars(
        select(CopilotAction)
        .where(CopilotAction.organization_id == current_user.organization_id)
        .order_by(CopilotAction.requested_at.desc())
    ).all()


def _pending_action(action_id: str, current_user: User, db: Session) -> CopilotAction:
    action = db.scalar(select(CopilotAction).where(
        CopilotAction.action_id == action_id,
        CopilotAction.organization_id == current_user.organization_id,
    ))
    if action is None:
        raise HTTPException(status_code=404, detail="Action was not found in your organization")
    return action


@app.post("/copilot/actions/{action_id}/approve", response_model=CopilotActionRead, tags=["copilot actions"])
def approve_copilot_action(
    action_id: str,
    current_user: ActionApprover,
    db: DbSession,
) -> CopilotActionRead:
    action = _pending_action(action_id, current_user, db)
    try:
        return decide_action(
            db,
            action=action,
            organization_id=current_user.organization_id,
            approver_id=current_user.user_id,
            approve=True,
        )
    except ActionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/copilot/actions/{action_id}/reject", response_model=CopilotActionRead, tags=["copilot actions"])
def reject_copilot_action(
    action_id: str,
    request: ActionDecisionRequest,
    current_user: ActionApprover,
    db: DbSession,
) -> CopilotActionRead:
    action = _pending_action(action_id, current_user, db)
    try:
        return decide_action(
            db,
            action=action,
            organization_id=current_user.organization_id,
            approver_id=current_user.user_id,
            approve=False,
            reason=request.reason,
        )
    except ActionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/jobs/replenishment-report", response_model=BackgroundJobRead, status_code=202, tags=["background jobs"])
def start_replenishment_report(
    request: ReplenishmentReportRequest,
    current_user: AuthenticatedUser,
    db: DbSession,
) -> BackgroundJobRead:
    now = datetime.utcnow()
    job = BackgroundJob(
        job_id=f"JOB-{uuid4().hex.upper()}",
        organization_id=current_user.organization_id,
        requested_by_user_id=current_user.user_id,
        job_type="replenishment_report",
        status="queued",
        progress_percent=0,
        progress_message="Waiting for a background worker.",
        request_payload={"demand_days": request.demand_days},
        created_at=now,
        updated_at=now,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    try:
        enqueue_replenishment_report(job.job_id, current_user.organization_id, request.demand_days)
    except Exception as exc:
        job.status = "failed"
        job.progress_message = "The report could not be queued."
        job.error_message = "Redis is unavailable. Start Redis and retry the report."
        job.completed_at = datetime.utcnow()
        job.updated_at = job.completed_at
        db.commit()
        raise HTTPException(
            status_code=503,
            detail={"message": job.error_message, "job_id": job.job_id},
        ) from exc
    return job


@app.get("/jobs", response_model=list[BackgroundJobRead], tags=["background jobs"])
def list_background_jobs(current_user: AuthenticatedUser, db: DbSession) -> list[BackgroundJobRead]:
    return db.scalars(
        select(BackgroundJob)
        .where(BackgroundJob.organization_id == current_user.organization_id)
        .order_by(BackgroundJob.created_at.desc())
        .limit(50)
    ).all()


def _organization_job(job_id: str, organization_id: str, db: Session) -> BackgroundJob:
    job = db.scalar(select(BackgroundJob).where(
        BackgroundJob.job_id == job_id,
        BackgroundJob.organization_id == organization_id,
    ))
    if job is None:
        raise HTTPException(status_code=404, detail="Background job was not found in your organization")
    return job


@app.get("/jobs/{job_id}", response_model=BackgroundJobRead, tags=["background jobs"])
def get_background_job(job_id: str, current_user: AuthenticatedUser, db: DbSession) -> BackgroundJobRead:
    return _organization_job(job_id, current_user.organization_id, db)


@app.get("/jobs/{job_id}/events", tags=["background jobs"])
async def background_job_events(
    job_id: str,
    request: Request,
    current_user: AuthenticatedUser,
    db: DbSession,
) -> StreamingResponse:
    _organization_job(job_id, current_user.organization_id, db)

    async def event_stream():
        started = monotonic()
        last_payload = None
        while monotonic() - started < 600:
            if await request.is_disconnected():
                break
            with SessionLocal() as session:
                job = session.scalar(select(BackgroundJob).where(
                    BackgroundJob.job_id == job_id,
                    BackgroundJob.organization_id == current_user.organization_id,
                ))
                if job is None:
                    yield "event: error\ndata: {\"message\":\"Job not found\"}\n\n"
                    break
                payload = BackgroundJobRead.model_validate(job).model_dump(mode="json")
            serialized = json.dumps(payload, separators=(",", ":"))
            if serialized != last_payload:
                event = "complete" if payload["status"] == "completed" else "failed" if payload["status"] == "failed" else "progress"
                yield f"event: {event}\ndata: {serialized}\n\n"
                last_payload = serialized
            if payload["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(1)
        else:
            yield "event: timeout\ndata: {\"message\":\"Reconnect to continue monitoring this job.\"}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def inventory_read(row: Inventory, product: Product, warehouse: Warehouse) -> InventoryRead:
    return InventoryRead(
        product=product,
        warehouse=warehouse,
        on_hand_quantity=row.on_hand_quantity,
        reorder_point=row.reorder_point,
        below_reorder_point=row.on_hand_quantity < row.reorder_point,
        as_of_date=row.as_of_date,
    )


def inventory_statement(organization_id: str):
    return (
        select(Inventory, Product, Warehouse)
        .join(Product, Product.product_id == Inventory.product_id)
        .join(Warehouse, Warehouse.warehouse_id == Inventory.warehouse_id)
        .where(
            Inventory.organization_id == organization_id,
            Product.organization_id == organization_id,
            Warehouse.organization_id == organization_id,
        )
    )


@app.get("/inventory", response_model=list[InventoryRead], tags=["inventory"])
def list_inventory(
    current_user: AuthenticatedUser,
    db: DbSession,
    product_id: str | None = Query(default=None),
    warehouse_id: str | None = Query(default=None),
    below_reorder_point: bool | None = Query(default=None),
) -> list[InventoryRead]:
    statement = inventory_statement(current_user.organization_id)
    if product_id is not None:
        statement = statement.where(Inventory.product_id == product_id)
    if warehouse_id is not None:
        statement = statement.where(Inventory.warehouse_id == warehouse_id)
    rows = db.execute(statement.order_by(Inventory.product_id, Inventory.warehouse_id)).all()
    result = [inventory_read(row, product, warehouse) for row, product, warehouse in rows]
    if below_reorder_point is not None:
        result = [item for item in result if item.below_reorder_point is below_reorder_point]
    return result


@app.get("/inventory/{product_id}", response_model=list[InventoryRead], tags=["inventory"])
def inventory_for_product(
    product_id: str,
    current_user: AuthenticatedUser,
    db: DbSession,
) -> list[InventoryRead]:
    rows = db.execute(
        inventory_statement(current_user.organization_id)
        .where(Inventory.product_id == product_id)
        .order_by(Inventory.warehouse_id)
    ).all()
    if not rows:
        raise HTTPException(status_code=404, detail=f"No inventory found for product '{product_id}'")
    return [inventory_read(row, product, warehouse) for row, product, warehouse in rows]


@app.get("/orders", response_model=list[PurchaseOrderRead], tags=["orders"])
def list_orders(
    current_user: AuthenticatedUser,
    db: DbSession,
    status_filter: str | None = Query(default=None, alias="status"),
) -> list[PurchaseOrderRead]:
    organization_id = current_user.organization_id
    statement = (
        select(PurchaseOrder, Supplier, Warehouse)
        .join(Supplier, Supplier.supplier_id == PurchaseOrder.supplier_id)
        .join(Warehouse, Warehouse.warehouse_id == PurchaseOrder.warehouse_id)
        .where(
            PurchaseOrder.organization_id == organization_id,
            Supplier.organization_id == organization_id,
            Warehouse.organization_id == organization_id,
        )
    )
    if status_filter is not None:
        statement = statement.where(PurchaseOrder.status == status_filter)
    order_rows = db.execute(statement.order_by(PurchaseOrder.ordered_date.desc())).all()

    purchase_order_ids = [order.purchase_order_id for order, _, _ in order_rows]
    line_rows = []
    shipment_rows = []
    if purchase_order_ids:
        line_rows = db.execute(
            select(PurchaseOrderLine, Product)
            .join(Product, Product.product_id == PurchaseOrderLine.product_id)
            .where(
                PurchaseOrderLine.organization_id == organization_id,
                Product.organization_id == organization_id,
                PurchaseOrderLine.purchase_order_id.in_(purchase_order_ids),
            )
            .order_by(PurchaseOrderLine.purchase_order_id, PurchaseOrderLine.line_number)
        ).all()
        shipment_rows = db.scalars(
            select(Shipment)
            .where(
                Shipment.organization_id == organization_id,
                Shipment.purchase_order_id.in_(purchase_order_ids),
            )
            .order_by(Shipment.eta_date)
        ).all()

    lines_by_order: dict[str, list[PurchaseOrderLineRead]] = {}
    for line, product in line_rows:
        lines_by_order.setdefault(line.purchase_order_id, []).append(
            PurchaseOrderLineRead(
                line_number=line.line_number,
                product=product,
                quantity_ordered=line.quantity_ordered,
                unit_cost=line.unit_cost,
            )
        )
    shipments_by_order: dict[str, list[ShipmentRead]] = {}
    for shipment in shipment_rows:
        shipments_by_order.setdefault(shipment.purchase_order_id, []).append(ShipmentRead.model_validate(shipment))

    return [
        PurchaseOrderRead(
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


@app.get("/suppliers/{supplier_id}", response_model=SupplierRead, tags=["suppliers"])
def supplier_detail(
    supplier_id: str,
    current_user: AuthenticatedUser,
    db: DbSession,
) -> SupplierRead:
    organization_id = current_user.organization_id
    supplier = db.scalar(
        select(Supplier).where(
            Supplier.supplier_id == supplier_id,
            Supplier.organization_id == organization_id,
        )
    )
    if supplier is None:
        raise HTTPException(status_code=404, detail=f"Supplier '{supplier_id}' was not found")
    product_rows = db.execute(
        select(SupplierProduct, Product)
        .join(Product, Product.product_id == SupplierProduct.product_id)
        .where(
            SupplierProduct.supplier_id == supplier_id,
            SupplierProduct.organization_id == organization_id,
            Product.organization_id == organization_id,
        )
        .order_by(Product.product_name)
    ).all()
    return SupplierRead(
        supplier_id=supplier.supplier_id,
        supplier_name=supplier.supplier_name,
        country=supplier.country,
        products=[
            SupplierProductRead(
                product=product,
                lead_time_days=offering.lead_time_days,
                unit_cost=offering.unit_cost,
                currency=offering.currency,
            )
            for offering, product in product_rows
        ],
    )


@app.get("/users", response_model=list[OrganizationUserRead], tags=["organization"])
def list_organization_users(
    current_user: Annotated[User, Depends(require_roles("manager"))],
    db: DbSession,
) -> list[OrganizationUserRead]:
    users = db.scalars(
        select(User)
        .where(User.organization_id == current_user.organization_id)
        .order_by(User.email)
    ).all()
    return [
        OrganizationUserRead(
            user_id=user.user_id,
            email=user.email,
            full_name=user.full_name,
            role_name=user.role_name,
            organization_id=user.organization_id,
        )
        for user in users
    ]
