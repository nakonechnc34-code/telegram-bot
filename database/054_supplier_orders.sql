CREATE TABLE IF NOT EXISTS procurement_suppliers (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE,
    items jsonb NOT NULL,
    CHECK (jsonb_typeof(items) = 'array')
);
CREATE TABLE IF NOT EXISTS procurement_supplier_access (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    supplier_id integer NOT NULL REFERENCES procurement_suppliers(id),
    label text NOT NULL,
    token_hash char(64) NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz,
    UNIQUE (supplier_id, label)
);
CREATE TABLE IF NOT EXISTS procurement_batches (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    territory_id bigint NOT NULL,
    supplier_id integer NOT NULL REFERENCES procurement_suppliers(id),
    delivery_date date NOT NULL,
    catalog jsonb NOT NULL,
    revision integer NOT NULL DEFAULT 0,
    final_snapshot jsonb,
    finalized_at timestamptz,
    shared_at timestamptz,
    UNIQUE (territory_id, supplier_id, delivery_date),
    UNIQUE (id, supplier_id, delivery_date),
    CHECK ((final_snapshot IS NULL) = (finalized_at IS NULL)),
    CHECK (shared_at IS NULL OR finalized_at IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS procurement_orders (
    batch_id bigint NOT NULL,
    supplier_id integer NOT NULL,
    delivery_date date NOT NULL,
    restaurant_key text NOT NULL,
    restaurant_name text NOT NULL,
    submitted_by bigint NOT NULL,
    submitted_at timestamptz NOT NULL DEFAULT now(),
    original jsonb NOT NULL,
    PRIMARY KEY (batch_id, restaurant_key),
    UNIQUE (supplier_id, delivery_date, restaurant_key),
    FOREIGN KEY (batch_id, supplier_id, delivery_date)
        REFERENCES procurement_batches(id, supplier_id, delivery_date)
);
CREATE TABLE IF NOT EXISTS procurement_adjustments (
    batch_id bigint NOT NULL,
    restaurant_key text NOT NULL,
    revision integer NOT NULL,
    quantities jsonb NOT NULL,
    note text NOT NULL,
    actor_id bigint NOT NULL,
    saved_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (batch_id, revision),
    FOREIGN KEY (batch_id, restaurant_key) REFERENCES procurement_orders(batch_id, restaurant_key)
);
CREATE INDEX IF NOT EXISTS procurement_adjustments_latest
    ON procurement_adjustments (batch_id, restaurant_key, revision DESC);
CREATE INDEX IF NOT EXISTS procurement_finalized_supplier
    ON procurement_batches (supplier_id, delivery_date) WHERE shared_at IS NOT NULL;

-- Layout is versioned together with the catalog when a batch opens.
ALTER TABLE procurement_suppliers ADD COLUMN IF NOT EXISTS layout jsonb;
ALTER TABLE procurement_batches ADD COLUMN IF NOT EXISTS layout jsonb;

CREATE TABLE IF NOT EXISTS procurement_templates (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE,
    items jsonb NOT NULL CHECK (jsonb_typeof(items) = 'array'),
    layout jsonb NOT NULL CHECK (jsonb_typeof(layout) = 'object')
);
ALTER TABLE procurement_suppliers ADD COLUMN IF NOT EXISTS template_id integer REFERENCES procurement_templates(id);
CREATE TABLE IF NOT EXISTS procurement_catalog_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    supplier_id integer NOT NULL REFERENCES procurement_suppliers(id),
    sku text NOT NULL,
    actor_id bigint NOT NULL,
    old_card jsonb NOT NULL,
    new_card jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS procurement_receiving (
    restaurant_key text PRIMARY KEY REFERENCES restaurants(key) ON DELETE CASCADE,
    window_text text NOT NULL CHECK (window_text ~ '^([01][0-9]|2[0-3]):[0-5][0-9]–([01][0-9]|2[0-3]):[0-5][0-9]$'),
    updated_at timestamptz NOT NULL DEFAULT now(),
    actor_id bigint NOT NULL
);
