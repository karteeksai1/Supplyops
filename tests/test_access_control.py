from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from supplyops_api.auth import hash_password
from supplyops_api.database import get_db
from supplyops_api.main import app
from supplyops_api.models import (
    Base,
    Inventory,
    Organization,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    Role,
    Supplier,
    SupplierProduct,
    User,
    Warehouse,
)


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionForTest = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)

    with SessionForTest() as db:
        db.add_all(
            [
                Organization(organization_id="ORG-DEMO", organization_name="Northstar Demo"),
                Organization(organization_id="ORG-OTHER", organization_name="Bluebird Demo"),
                Role(role_name="viewer", description="Read-only user"),
                Role(role_name="operator", description="Operations user"),
                Role(role_name="manager", description="Organization manager"),
            ]
        )
        db.flush()
        db.add_all(
            [
                Product(product_id="P-100", organization_id="ORG-DEMO", sku="NORTH-100", product_name="Northstar coffee", unit_of_measure="bag", active=True),
                Product(product_id="P-OTHER-100", organization_id="ORG-OTHER", sku="BLUE-100", product_name="Bluebird coffee", unit_of_measure="bag", active=True),
                Warehouse(warehouse_id="W-EAST", organization_id="ORG-DEMO", warehouse_name="Northstar East", city="Newark", region="US East"),
                Warehouse(warehouse_id="W-OTHER", organization_id="ORG-OTHER", warehouse_name="Bluebird Depot", city="Boise", region="US Mountain"),
                Inventory(product_id="P-100", warehouse_id="W-EAST", organization_id="ORG-DEMO", on_hand_quantity=8, reorder_point=10, as_of_date=date(2026, 11, 30)),
                Inventory(product_id="P-OTHER-100", warehouse_id="W-OTHER", organization_id="ORG-OTHER", on_hand_quantity=12, reorder_point=20, as_of_date=date(2026, 11, 30)),
                Supplier(supplier_id="S-DEMO", organization_id="ORG-DEMO", supplier_name="Northstar Supplier", country="US"),
                Supplier(supplier_id="S-OTHER", organization_id="ORG-OTHER", supplier_name="Bluebird Supplier", country="US"),
                User(user_id="U-VIEW", organization_id="ORG-DEMO", email="viewer@northstar.example", full_name="Northstar Viewer", password_hash=hash_password("test-password"), role_name="viewer", is_active=True, created_at=datetime.now(timezone.utc).replace(tzinfo=None)),
                User(user_id="U-MANAGER", organization_id="ORG-DEMO", email="manager@northstar.example", full_name="Northstar Manager", password_hash=hash_password("test-password"), role_name="manager", is_active=True, created_at=datetime.now(timezone.utc).replace(tzinfo=None)),
                User(user_id="U-OTHER", organization_id="ORG-OTHER", email="manager@bluebird.example", full_name="Bluebird Manager", password_hash=hash_password("test-password"), role_name="manager", is_active=True, created_at=datetime.now(timezone.utc).replace(tzinfo=None)),
            ]
        )
        db.flush()
        db.add_all(
            [
                SupplierProduct(supplier_id="S-DEMO", product_id="P-100", organization_id="ORG-DEMO", lead_time_days=8, unit_cost=Decimal("4.25"), currency="USD"),
                SupplierProduct(supplier_id="S-OTHER", product_id="P-OTHER-100", organization_id="ORG-OTHER", lead_time_days=11, unit_cost=Decimal("5.25"), currency="USD"),
                PurchaseOrder(purchase_order_id="PO-DEMO", organization_id="ORG-DEMO", supplier_id="S-DEMO", warehouse_id="W-EAST", ordered_date=date(2026, 11, 28), status="confirmed"),
                PurchaseOrder(purchase_order_id="PO-OTHER", organization_id="ORG-OTHER", supplier_id="S-OTHER", warehouse_id="W-OTHER", ordered_date=date(2026, 11, 28), status="confirmed"),
            ]
        )
        db.flush()
        db.add_all(
            [
                PurchaseOrderLine(purchase_order_id="PO-DEMO", line_number=1, organization_id="ORG-DEMO", product_id="P-100", quantity_ordered=20, unit_cost=Decimal("4.25")),
                PurchaseOrderLine(purchase_order_id="PO-OTHER", line_number=1, organization_id="ORG-OTHER", product_id="P-OTHER-100", quantity_ordered=15, unit_cost=Decimal("5.25")),
            ]
        )
        db.commit()

    def override_get_db():
        with SessionForTest() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def token_for(client: TestClient, email: str) -> str:
    response = client.post("/auth/token", json={"email": email, "password": "test-password"})
    assert response.status_code == 200
    return response.json()["access_token"]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_supply_chain_endpoints_require_authentication(client: TestClient) -> None:
    assert client.get("/inventory").status_code == 401
    assert client.get("/orders").status_code == 401
    assert client.get("/suppliers/S-DEMO").status_code == 401


def test_inventory_is_limited_to_the_authenticated_organization(client: TestClient) -> None:
    token = token_for(client, "viewer@northstar.example")
    response = client.get("/inventory", headers=auth(token))
    assert response.status_code == 200
    assert {row["product"]["product_id"] for row in response.json()} == {"P-100"}

    other_tenant_record = client.get("/inventory/P-OTHER-100", headers=auth(token))
    assert other_tenant_record.status_code == 404


def test_second_organization_can_read_its_own_inventory(client: TestClient) -> None:
    token = token_for(client, "manager@bluebird.example")
    response = client.get("/inventory", headers=auth(token))
    assert response.status_code == 200
    assert {row["product"]["product_id"] for row in response.json()} == {"P-OTHER-100"}


def test_orders_and_suppliers_are_organization_scoped(client: TestClient) -> None:
    token = token_for(client, "viewer@northstar.example")
    headers = auth(token)
    orders = client.get("/orders", headers=headers)
    assert orders.status_code == 200
    assert {row["purchase_order_id"] for row in orders.json()} == {"PO-DEMO"}
    assert client.get("/suppliers/S-OTHER", headers=headers).status_code == 404


def test_manager_role_is_required_and_user_list_is_tenant_scoped(client: TestClient) -> None:
    viewer_token = token_for(client, "viewer@northstar.example")
    assert client.get("/users", headers=auth(viewer_token)).status_code == 403

    manager_token = token_for(client, "manager@northstar.example")
    response = client.get("/users", headers=auth(manager_token))
    assert response.status_code == 200
    assert {row["email"] for row in response.json()} == {
        "viewer@northstar.example",
        "manager@northstar.example",
    }
