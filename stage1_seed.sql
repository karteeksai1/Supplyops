-- Supplyops Stage 1 demo schema and seed data for SQLite.
-- All records are fabricated. Safe for a disposable learning database only.

BEGIN;

CREATE TABLE organizations (
    organization_id text PRIMARY KEY,
    organization_name text NOT NULL
);

CREATE TABLE roles (
    role_name text PRIMARY KEY,
    description text NOT NULL
);

CREATE TABLE users (
    user_id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES organizations(organization_id),
    email text NOT NULL UNIQUE,
    full_name text NOT NULL,
    password_hash text NOT NULL,
    role_name text NOT NULL REFERENCES roles(role_name),
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamp NOT NULL
);

CREATE TABLE copilot_actions (
    action_id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES organizations(organization_id),
    requested_by_user_id text NOT NULL REFERENCES users(user_id),
    approved_by_user_id text REFERENCES users(user_id),
    action_type text NOT NULL,
    status text NOT NULL,
    request_payload json NOT NULL,
    result_payload json,
    requested_at timestamp NOT NULL,
    decided_at timestamp,
    completed_at timestamp
);

CREATE TABLE background_jobs (
    job_id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES organizations(organization_id),
    requested_by_user_id text NOT NULL REFERENCES users(user_id),
    job_type text NOT NULL,
    status text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0,
    progress_message text NOT NULL,
    request_payload json NOT NULL,
    result_payload json,
    error_message text,
    created_at timestamp NOT NULL,
    updated_at timestamp NOT NULL,
    completed_at timestamp
);

INSERT INTO organizations (organization_id, organization_name) VALUES
    ('ORG-DEMO', 'Northstar Supply Demo'),
    ('ORG-OTHER', 'Bluebird Supply Demo');

INSERT INTO roles (role_name, description) VALUES
    ('viewer', 'Can read organization supply-chain records.'),
    ('operator', 'Can read records and perform operational work when write actions are added.'),
    ('manager', 'Can read records and manage organization access.');

CREATE TABLE products (
    product_id text PRIMARY KEY,
    organization_id text NOT NULL DEFAULT 'ORG-DEMO' REFERENCES organizations(organization_id),
    sku text NOT NULL UNIQUE,
    product_name text NOT NULL,
    unit_of_measure text NOT NULL,
    active boolean NOT NULL DEFAULT true
);

CREATE TABLE warehouses (
    warehouse_id text PRIMARY KEY,
    organization_id text NOT NULL DEFAULT 'ORG-DEMO' REFERENCES organizations(organization_id),
    warehouse_name text NOT NULL,
    city text NOT NULL,
    region text NOT NULL
);

CREATE TABLE suppliers (
    supplier_id text PRIMARY KEY,
    organization_id text NOT NULL DEFAULT 'ORG-DEMO' REFERENCES organizations(organization_id),
    supplier_name text NOT NULL,
    country text NOT NULL
);

CREATE TABLE supplier_products (
    supplier_id text NOT NULL REFERENCES suppliers(supplier_id),
    product_id text NOT NULL REFERENCES products(product_id),
    organization_id text NOT NULL DEFAULT 'ORG-DEMO' REFERENCES organizations(organization_id),
    lead_time_days integer NOT NULL CHECK (lead_time_days >= 0),
    unit_cost numeric(10,2) NOT NULL CHECK (unit_cost >= 0),
    currency char(3) NOT NULL DEFAULT 'USD',
    PRIMARY KEY (supplier_id, product_id)
);

CREATE TABLE inventory (
    product_id text NOT NULL REFERENCES products(product_id),
    warehouse_id text NOT NULL REFERENCES warehouses(warehouse_id),
    organization_id text NOT NULL DEFAULT 'ORG-DEMO' REFERENCES organizations(organization_id),
    on_hand_quantity integer NOT NULL CHECK (on_hand_quantity >= 0),
    reorder_point integer NOT NULL CHECK (reorder_point >= 0),
    as_of_date date NOT NULL,
    PRIMARY KEY (product_id, warehouse_id)
);

CREATE TABLE purchase_orders (
    purchase_order_id text PRIMARY KEY,
    organization_id text NOT NULL DEFAULT 'ORG-DEMO' REFERENCES organizations(organization_id),
    supplier_id text NOT NULL REFERENCES suppliers(supplier_id),
    warehouse_id text NOT NULL REFERENCES warehouses(warehouse_id),
    ordered_date date NOT NULL,
    status text NOT NULL CHECK (status IN ('draft', 'submitted', 'confirmed', 'partially_received', 'received', 'cancelled'))
);

CREATE TABLE purchase_order_lines (
    purchase_order_id text NOT NULL REFERENCES purchase_orders(purchase_order_id),
    line_number integer NOT NULL CHECK (line_number > 0),
    organization_id text NOT NULL DEFAULT 'ORG-DEMO' REFERENCES organizations(organization_id),
    product_id text NOT NULL REFERENCES products(product_id),
    quantity_ordered integer NOT NULL CHECK (quantity_ordered > 0),
    unit_cost numeric(10,2) NOT NULL CHECK (unit_cost >= 0),
    PRIMARY KEY (purchase_order_id, line_number)
);

CREATE TABLE shipments (
    shipment_id text PRIMARY KEY,
    organization_id text NOT NULL DEFAULT 'ORG-DEMO' REFERENCES organizations(organization_id),
    purchase_order_id text NOT NULL REFERENCES purchase_orders(purchase_order_id),
    status text NOT NULL CHECK (status IN ('preparing', 'in_transit', 'delivered', 'delayed', 'cancelled')),
    shipped_date date,
    eta_date date,
    carrier_reference text
);

CREATE TABLE daily_demand (
    product_id text NOT NULL REFERENCES products(product_id),
    warehouse_id text NOT NULL REFERENCES warehouses(warehouse_id),
    organization_id text NOT NULL DEFAULT 'ORG-DEMO' REFERENCES organizations(organization_id),
    demand_date date NOT NULL,
    units_sold integer NOT NULL CHECK (units_sold >= 0),
    PRIMARY KEY (product_id, warehouse_id, demand_date)
);

CREATE INDEX idx_inventory_below_reorder ON inventory (on_hand_quantity, reorder_point);
CREATE INDEX idx_inventory_organization ON inventory (organization_id);
CREATE INDEX idx_orders_organization ON purchase_orders (organization_id);
CREATE INDEX idx_supplier_organization ON suppliers (organization_id);
CREATE INDEX idx_users_organization ON users (organization_id);
CREATE INDEX idx_copilot_actions_org_status ON copilot_actions (organization_id, status, requested_at);
CREATE INDEX idx_background_jobs_org_created ON background_jobs (organization_id, created_at);
CREATE INDEX idx_shipments_eta ON shipments (eta_date) WHERE status IN ('preparing', 'in_transit', 'delayed');
CREATE INDEX idx_daily_demand_date ON daily_demand (demand_date);

INSERT INTO products (product_id, sku, product_name, unit_of_measure) VALUES
    ('P-100', 'BEAN-1K', 'House Blend Coffee Beans 1 kg', 'bag'),
    ('P-200', 'OAT-1L', 'Barista Oat Drink 1 L', 'carton'),
    ('P-300', 'CUP-12OZ', 'Compostable Hot Cup 12 oz', 'case'),
    ('P-400', 'SYR-VAN', 'Vanilla Syrup 750 ml', 'bottle');

INSERT INTO warehouses (warehouse_id, warehouse_name, city, region) VALUES
    ('W-EAST', 'East Fulfillment Center', 'Newark', 'US East'),
    ('W-WEST', 'West Fulfillment Center', 'Reno', 'US West');

INSERT INTO suppliers (supplier_id, supplier_name, country) VALUES
    ('S-ALPHA', 'Northstar Foods (Demo)', 'United States'),
    ('S-BRAVO', 'Pacific Packaging (Demo)', 'United States'),
    ('S-CHARLIE', 'Harvest Beverage Co. (Demo)', 'Canada');

INSERT INTO supplier_products (supplier_id, product_id, lead_time_days, unit_cost, currency) VALUES
    ('S-ALPHA', 'P-100', 12, 18.50, 'USD'),
    ('S-CHARLIE', 'P-100', 18, 17.90, 'USD'),
    ('S-CHARLIE', 'P-200', 9, 2.40, 'USD'),
    ('S-BRAVO', 'P-300', 7, 31.00, 'USD'),
    ('S-ALPHA', 'P-400', 10, 6.75, 'USD');

INSERT INTO inventory (product_id, warehouse_id, on_hand_quantity, reorder_point, as_of_date) VALUES
    ('P-100', 'W-EAST', 42, 50, '2026-11-30'),
    ('P-200', 'W-EAST', 180, 120, '2026-11-30'),
    ('P-300', 'W-EAST', 36, 45, '2026-11-30'),
    ('P-400', 'W-EAST', 70, 30, '2026-11-30'),
    ('P-100', 'W-WEST', 64, 40, '2026-11-30'),
    ('P-200', 'W-WEST', 55, 90, '2026-11-30'),
    ('P-300', 'W-WEST', 82, 60, '2026-11-30'),
    ('P-400', 'W-WEST', 24, 35, '2026-11-30');

INSERT INTO purchase_orders (purchase_order_id, supplier_id, warehouse_id, ordered_date, status) VALUES
    ('PO-7001', 'S-ALPHA', 'W-EAST', '2026-11-20', 'confirmed'),
    ('PO-7002', 'S-CHARLIE', 'W-WEST', '2026-11-22', 'submitted'),
    ('PO-7003', 'S-BRAVO', 'W-EAST', '2026-11-25', 'confirmed');

INSERT INTO purchase_order_lines (purchase_order_id, line_number, product_id, quantity_ordered, unit_cost) VALUES
    ('PO-7001', 1, 'P-100', 60, 18.50),
    ('PO-7002', 1, 'P-200', 120, 2.40),
    ('PO-7003', 1, 'P-300', 80, 31.00);

INSERT INTO shipments (shipment_id, purchase_order_id, status, shipped_date, eta_date, carrier_reference) VALUES
    ('SH-9001', 'PO-7001', 'in_transit', '2026-11-24', '2026-12-04', 'DEMO-TRACK-1001'),
    ('SH-9002', 'PO-7002', 'preparing', NULL, '2026-12-05', 'DEMO-TRACK-1002'),
    ('SH-9003', 'PO-7003', 'delayed', '2026-11-27', '2026-12-08', 'DEMO-TRACK-1003');

-- Illustrative 7-day demand window: 2026-11-24 through 2026-11-30.
INSERT INTO daily_demand (product_id, warehouse_id, demand_date, units_sold) VALUES
    ('P-100', 'W-EAST', '2026-11-24', 8), ('P-100', 'W-EAST', '2026-11-25', 9),
    ('P-100', 'W-EAST', '2026-11-26', 8), ('P-100', 'W-EAST', '2026-11-27', 10),
    ('P-100', 'W-EAST', '2026-11-28', 11), ('P-100', 'W-EAST', '2026-11-29', 9),
    ('P-100', 'W-EAST', '2026-11-30', 10),
    ('P-200', 'W-EAST', '2026-11-24', 16), ('P-200', 'W-EAST', '2026-11-25', 18),
    ('P-200', 'W-EAST', '2026-11-26', 17), ('P-200', 'W-EAST', '2026-11-27', 19),
    ('P-200', 'W-EAST', '2026-11-28', 18), ('P-200', 'W-EAST', '2026-11-29', 20),
    ('P-200', 'W-EAST', '2026-11-30', 19),
    ('P-300', 'W-EAST', '2026-11-24', 6), ('P-300', 'W-EAST', '2026-11-25', 6),
    ('P-300', 'W-EAST', '2026-11-26', 7), ('P-300', 'W-EAST', '2026-11-27', 7),
    ('P-300', 'W-EAST', '2026-11-28', 8), ('P-300', 'W-EAST', '2026-11-29', 7),
    ('P-300', 'W-EAST', '2026-11-30', 8),
    ('P-100', 'W-WEST', '2026-11-24', 5), ('P-100', 'W-WEST', '2026-11-25', 6),
    ('P-100', 'W-WEST', '2026-11-26', 6), ('P-100', 'W-WEST', '2026-11-27', 5),
    ('P-100', 'W-WEST', '2026-11-28', 7), ('P-100', 'W-WEST', '2026-11-29', 6),
    ('P-100', 'W-WEST', '2026-11-30', 6),
    ('P-200', 'W-WEST', '2026-11-24', 12), ('P-200', 'W-WEST', '2026-11-25', 13),
    ('P-200', 'W-WEST', '2026-11-26', 14), ('P-200', 'W-WEST', '2026-11-27', 15),
    ('P-200', 'W-WEST', '2026-11-28', 14), ('P-200', 'W-WEST', '2026-11-29', 16),
    ('P-200', 'W-WEST', '2026-11-30', 15),
    ('P-400', 'W-WEST', '2026-11-24', 4), ('P-400', 'W-WEST', '2026-11-25', 5),
    ('P-400', 'W-WEST', '2026-11-26', 4), ('P-400', 'W-WEST', '2026-11-27', 5),
    ('P-400', 'W-WEST', '2026-11-28', 4), ('P-400', 'W-WEST', '2026-11-29', 5),
    ('P-400', 'W-WEST', '2026-11-30', 6);

-- A second tenant has its own SKU and stock for tenant-isolation demonstrations.
INSERT INTO products (product_id, organization_id, sku, product_name, unit_of_measure) VALUES
    ('P-OTHER-100', 'ORG-OTHER', 'BLUE-COFFEE-1K', 'Bluebird Demo Coffee Beans 1 kg', 'bag');
INSERT INTO warehouses (warehouse_id, organization_id, warehouse_name, city, region) VALUES
    ('W-OTHER', 'ORG-OTHER', 'Bluebird Demo Warehouse', 'Boise', 'US Mountain');
INSERT INTO inventory (product_id, warehouse_id, organization_id, on_hand_quantity, reorder_point, as_of_date) VALUES
    ('P-OTHER-100', 'W-OTHER', 'ORG-OTHER', 12, 20, '2026-11-30');

COMMIT;
