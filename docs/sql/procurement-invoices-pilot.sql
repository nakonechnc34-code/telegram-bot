-- REHEARSAL ONLY: run manually in an isolated procurement_invoice_test_* schema.
-- Never add this to automatic startup migrations. No public grants / no photo bytes.
CREATE TABLE IF NOT EXISTS procurement_invoice_policy (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    enabled boolean NOT NULL DEFAULT false,
    retention_approved_at timestamptz,
    media_ttl_seconds integer NOT NULL DEFAULT 600 CHECK (media_ttl_seconds BETWEEN 300 AND 86400),
    job_ttl_seconds integer NOT NULL DEFAULT 300 CHECK (job_ttl_seconds BETWEEN 120 AND 3600),
    lease_seconds integer NOT NULL DEFAULT 120 CHECK (lease_seconds BETWEEN 30 AND 120),
    receipt_days integer NOT NULL DEFAULT 7 CHECK (receipt_days BETWEEN 1 AND 90),
    CHECK (job_ttl_seconds <= media_ttl_seconds AND lease_seconds <= job_ttl_seconds),
    CHECK (NOT enabled OR retention_approved_at IS NOT NULL)
);
INSERT INTO procurement_invoice_policy(singleton) VALUES (true) ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS procurement_invoice_grants (
    user_id bigint NOT NULL REFERENCES users(user_id),
    restaurant_key text NOT NULL REFERENCES restaurants(key),
    enabled boolean NOT NULL DEFAULT false,
    PRIMARY KEY (user_id,restaurant_key)
);

CREATE TABLE IF NOT EXISTS procurement_invoice_order_snapshots (
    id uuid PRIMARY KEY,
    batch_id bigint NOT NULL,
    restaurant_key text NOT NULL,
    supplier_id integer NOT NULL REFERENCES procurement_suppliers(id),
    revision integer NOT NULL CHECK (revision >= 0),
    witness_sha char(64) NOT NULL CHECK (witness_sha ~ '^[0-9a-f]{64}$'),
    item_witness jsonb NOT NULL CHECK (jsonb_typeof(item_witness)='object'),
    created_at timestamptz NOT NULL,
    FOREIGN KEY (batch_id,restaurant_key) REFERENCES procurement_orders(batch_id,restaurant_key),
    UNIQUE (batch_id,restaurant_key,revision,witness_sha),
    UNIQUE (id,batch_id,restaurant_key,supplier_id,revision)
);
CREATE TABLE IF NOT EXISTS procurement_invoice_deliveries (
    id uuid PRIMARY KEY,
    batch_id bigint NOT NULL,
    restaurant_key text NOT NULL,
    supplier_id integer NOT NULL REFERENCES procurement_suppliers(id),
    declared_partial boolean NOT NULL,
    created_at timestamptz NOT NULL,
    FOREIGN KEY (batch_id,restaurant_key) REFERENCES procurement_orders(batch_id,restaurant_key),
    UNIQUE (id,batch_id,restaurant_key,supplier_id)
);
CREATE TABLE IF NOT EXISTS procurement_invoice_documents (
    id uuid PRIMARY KEY,
    restaurant_key text NOT NULL REFERENCES restaurants(key),
    supplier_id integer NOT NULL REFERENCES procurement_suppliers(id),
    actor_id bigint NOT NULL REFERENCES users(user_id),
    batch_id bigint,
    order_revision integer CHECK (order_revision >= 0),
    snapshot_id uuid,
    delivery_id uuid,
    correction_of uuid,
    request_id uuid NOT NULL,
    request_receipt char(64) NOT NULL CHECK (request_receipt ~ '^[0-9a-f]{64}$'),
    photo_receipt char(64) NOT NULL CHECK (photo_receipt ~ '^[0-9a-f]{64}
    created_at timestamptz NOT NULL,
    receipt_until timestamptz NOT NULL CHECK (receipt_until > created_at),
    CHECK ((batch_id IS NULL AND order_revision IS NULL AND snapshot_id IS NULL AND delivery_id IS NULL AND correction_of IS NULL)
        OR (batch_id IS NOT NULL AND order_revision IS NOT NULL AND snapshot_id IS NOT NULL AND delivery_id IS NOT NULL)),
    FOREIGN KEY (batch_id,restaurant_key) REFERENCES procurement_orders(batch_id,restaurant_key),
    FOREIGN KEY (snapshot_id,batch_id,restaurant_key,supplier_id,order_revision)
        REFERENCES procurement_invoice_order_snapshots(id,batch_id,restaurant_key,supplier_id,revision),
    FOREIGN KEY (delivery_id,batch_id,restaurant_key,supplier_id)
        REFERENCES procurement_invoice_deliveries(id,batch_id,restaurant_key,supplier_id),
    UNIQUE (id,restaurant_key,batch_id,delivery_id),
    UNIQUE (id,restaurant_key),
    FOREIGN KEY (correction_of,restaurant_key,batch_id,delivery_id)
        REFERENCES procurement_invoice_documents(id,restaurant_key,batch_id,delivery_id),
    UNIQUE (restaurant_key,request_id),
    UNIQUE (restaurant_key,photo_receipt),
    UNIQUE (correction_of)
);
CREATE INDEX IF NOT EXISTS procurement_invoice_documents_scope ON procurement_invoice_documents(restaurant_key,created_at DESC,id DESC);

CREATE TABLE IF NOT EXISTS procurement_invoice_requests (
    restaurant_key text NOT NULL,
    request_id uuid NOT NULL,
    document_id uuid NOT NULL,
    request_receipt char(64) NOT NULL CHECK (request_receipt ~ '^[0-9a-f]{64} Only opaque object reference
-- and checksum metadata in the rehearsal; raw photo bytes never enter PostgreSQL.
CREATE TABLE IF NOT EXISTS procurement_invoice_media (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    object_ref uuid UNIQUE,
    photo_sha char(64) CHECK (photo_sha ~ '^[0-9a-f]{64}$'),
    mime text CHECK (mime IN ('image/png','image/jpeg')),
    byte_count integer CHECK (byte_count BETWEEN 1 AND 8388608),
    expires_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'staged' CHECK (state IN ('staged','processing','held_for_review','delete_due','deleted')),
    deleted_at timestamptz,
    deletion_receipt char(64) CHECK (deletion_receipt ~ '^[0-9a-f]{64} ((state='deleted' AND deleted_at IS NOT NULL AND deletion_receipt IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND deletion_receipt IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_requests','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_requests, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    CHECK ((state='deleted' AND deleted_at IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    photo_binding_receipt char(64) NOT NULL CHECK (photo_binding_receipt ~ '^[0-9a-f]{64}
    created_at timestamptz NOT NULL,
    receipt_until timestamptz NOT NULL CHECK (receipt_until > created_at),
    CHECK ((batch_id IS NULL AND order_revision IS NULL AND snapshot_id IS NULL AND delivery_id IS NULL AND correction_of IS NULL)
        OR (batch_id IS NOT NULL AND order_revision IS NOT NULL AND snapshot_id IS NOT NULL AND delivery_id IS NOT NULL)),
    FOREIGN KEY (batch_id,restaurant_key) REFERENCES procurement_orders(batch_id,restaurant_key),
    FOREIGN KEY (snapshot_id,batch_id,restaurant_key,supplier_id,order_revision)
        REFERENCES procurement_invoice_order_snapshots(id,batch_id,restaurant_key,supplier_id,revision),
    FOREIGN KEY (delivery_id,batch_id,restaurant_key,supplier_id)
        REFERENCES procurement_invoice_deliveries(id,batch_id,restaurant_key,supplier_id),
    UNIQUE (id,restaurant_key,batch_id,delivery_id),
    FOREIGN KEY (correction_of,restaurant_key,batch_id,delivery_id)
        REFERENCES procurement_invoice_documents(id,restaurant_key,batch_id,delivery_id),
    UNIQUE (restaurant_key,request_id),
    UNIQUE (restaurant_key,photo_receipt),
    UNIQUE (correction_of)
);
CREATE INDEX IF NOT EXISTS procurement_invoice_documents_scope ON procurement_invoice_documents(restaurant_key,created_at DESC,id DESC);

-- The encrypted object provider is NOT implemented. Only opaque object reference
-- and checksum metadata in the rehearsal; raw photo bytes never enter PostgreSQL.
CREATE TABLE IF NOT EXISTS procurement_invoice_media (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    object_ref uuid UNIQUE,
    photo_sha char(64) CHECK (photo_sha ~ '^[0-9a-f]{64}$'),
    mime text CHECK (mime IN ('image/png','image/jpeg')),
    byte_count integer CHECK (byte_count BETWEEN 1 AND 8388608),
    expires_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'staged' CHECK (state IN ('staged','processing','delete_due','deleted')),
    deleted_at timestamptz,
    deletion_receipt char(64) CHECK (deletion_receipt ~ '^[0-9a-f]{64} ((state='deleted' AND deleted_at IS NOT NULL AND deletion_receipt IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND deletion_receipt IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    CHECK ((state='deleted' AND deleted_at IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    created_at timestamptz NOT NULL,
    receipt_until timestamptz NOT NULL CHECK (receipt_until > created_at),
    CHECK ((batch_id IS NULL AND order_revision IS NULL AND snapshot_id IS NULL AND delivery_id IS NULL AND correction_of IS NULL)
        OR (batch_id IS NOT NULL AND order_revision IS NOT NULL AND snapshot_id IS NOT NULL AND delivery_id IS NOT NULL)),
    FOREIGN KEY (batch_id,restaurant_key) REFERENCES procurement_orders(batch_id,restaurant_key),
    FOREIGN KEY (snapshot_id,batch_id,restaurant_key,supplier_id,order_revision)
        REFERENCES procurement_invoice_order_snapshots(id,batch_id,restaurant_key,supplier_id,revision),
    FOREIGN KEY (delivery_id,batch_id,restaurant_key,supplier_id)
        REFERENCES procurement_invoice_deliveries(id,batch_id,restaurant_key,supplier_id),
    UNIQUE (id,restaurant_key,batch_id,delivery_id),
    FOREIGN KEY (correction_of,restaurant_key,batch_id,delivery_id)
        REFERENCES procurement_invoice_documents(id,restaurant_key,batch_id,delivery_id),
    UNIQUE (restaurant_key,request_id),
    UNIQUE (restaurant_key,photo_receipt),
    UNIQUE (correction_of)
);
CREATE INDEX IF NOT EXISTS procurement_invoice_documents_scope ON procurement_invoice_documents(restaurant_key,created_at DESC,id DESC);

-- The encrypted object provider is NOT implemented. Only opaque object reference
-- and checksum metadata in the rehearsal; raw photo bytes never enter PostgreSQL.
CREATE TABLE IF NOT EXISTS procurement_invoice_media (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    object_ref uuid UNIQUE,
    photo_sha char(64) CHECK (photo_sha ~ '^[0-9a-f]{64}$'),
    mime text CHECK (mime IN ('image/png','image/jpeg')),
    byte_count integer CHECK (byte_count BETWEEN 1 AND 8388608),
    expires_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'staged' CHECK (state IN ('staged','processing','delete_due','deleted')),
    deleted_at timestamptz,
    deletion_receipt char(64) CHECK (deletion_receipt ~ '^[0-9a-f]{64} ((state='deleted' AND deleted_at IS NOT NULL AND deletion_receipt IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND deletion_receipt IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    CHECK ((state='deleted' AND deleted_at IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    receipt_until timestamptz NOT NULL,
    PRIMARY KEY (restaurant_key,request_id),
    FOREIGN KEY (document_id,restaurant_key) REFERENCES procurement_invoice_documents(id,restaurant_key)
);

-- The encrypted object provider is NOT implemented. Only opaque object reference
-- and checksum metadata in the rehearsal; raw photo bytes never enter PostgreSQL.
CREATE TABLE IF NOT EXISTS procurement_invoice_media (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    object_ref uuid UNIQUE,
    photo_sha char(64) CHECK (photo_sha ~ '^[0-9a-f]{64}$'),
    mime text CHECK (mime IN ('image/png','image/jpeg')),
    byte_count integer CHECK (byte_count BETWEEN 1 AND 8388608),
    expires_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'staged' CHECK (state IN ('staged','processing','delete_due','deleted')),
    deleted_at timestamptz,
    deletion_receipt char(64) CHECK (deletion_receipt ~ '^[0-9a-f]{64} ((state='deleted' AND deleted_at IS NOT NULL AND deletion_receipt IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND deletion_receipt IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    CHECK ((state='deleted' AND deleted_at IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    photo_binding_receipt char(64) NOT NULL CHECK (photo_binding_receipt ~ '^[0-9a-f]{64}
    created_at timestamptz NOT NULL,
    receipt_until timestamptz NOT NULL CHECK (receipt_until > created_at),
    CHECK ((batch_id IS NULL AND order_revision IS NULL AND snapshot_id IS NULL AND delivery_id IS NULL AND correction_of IS NULL)
        OR (batch_id IS NOT NULL AND order_revision IS NOT NULL AND snapshot_id IS NOT NULL AND delivery_id IS NOT NULL)),
    FOREIGN KEY (batch_id,restaurant_key) REFERENCES procurement_orders(batch_id,restaurant_key),
    FOREIGN KEY (snapshot_id,batch_id,restaurant_key,supplier_id,order_revision)
        REFERENCES procurement_invoice_order_snapshots(id,batch_id,restaurant_key,supplier_id,revision),
    FOREIGN KEY (delivery_id,batch_id,restaurant_key,supplier_id)
        REFERENCES procurement_invoice_deliveries(id,batch_id,restaurant_key,supplier_id),
    UNIQUE (id,restaurant_key,batch_id,delivery_id),
    FOREIGN KEY (correction_of,restaurant_key,batch_id,delivery_id)
        REFERENCES procurement_invoice_documents(id,restaurant_key,batch_id,delivery_id),
    UNIQUE (restaurant_key,request_id),
    UNIQUE (restaurant_key,photo_receipt),
    UNIQUE (correction_of)
);
CREATE INDEX IF NOT EXISTS procurement_invoice_documents_scope ON procurement_invoice_documents(restaurant_key,created_at DESC,id DESC);

-- The encrypted object provider is NOT implemented. Only opaque object reference
-- and checksum metadata in the rehearsal; raw photo bytes never enter PostgreSQL.
CREATE TABLE IF NOT EXISTS procurement_invoice_media (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    object_ref uuid UNIQUE,
    photo_sha char(64) CHECK (photo_sha ~ '^[0-9a-f]{64}$'),
    mime text CHECK (mime IN ('image/png','image/jpeg')),
    byte_count integer CHECK (byte_count BETWEEN 1 AND 8388608),
    expires_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'staged' CHECK (state IN ('staged','processing','delete_due','deleted')),
    deleted_at timestamptz,
    deletion_receipt char(64) CHECK (deletion_receipt ~ '^[0-9a-f]{64} ((state='deleted' AND deleted_at IS NOT NULL AND deletion_receipt IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND deletion_receipt IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    CHECK ((state='deleted' AND deleted_at IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    created_at timestamptz NOT NULL,
    receipt_until timestamptz NOT NULL CHECK (receipt_until > created_at),
    CHECK ((batch_id IS NULL AND order_revision IS NULL AND snapshot_id IS NULL AND delivery_id IS NULL AND correction_of IS NULL)
        OR (batch_id IS NOT NULL AND order_revision IS NOT NULL AND snapshot_id IS NOT NULL AND delivery_id IS NOT NULL)),
    FOREIGN KEY (batch_id,restaurant_key) REFERENCES procurement_orders(batch_id,restaurant_key),
    FOREIGN KEY (snapshot_id,batch_id,restaurant_key,supplier_id,order_revision)
        REFERENCES procurement_invoice_order_snapshots(id,batch_id,restaurant_key,supplier_id,revision),
    FOREIGN KEY (delivery_id,batch_id,restaurant_key,supplier_id)
        REFERENCES procurement_invoice_deliveries(id,batch_id,restaurant_key,supplier_id),
    UNIQUE (id,restaurant_key,batch_id,delivery_id),
    FOREIGN KEY (correction_of,restaurant_key,batch_id,delivery_id)
        REFERENCES procurement_invoice_documents(id,restaurant_key,batch_id,delivery_id),
    UNIQUE (restaurant_key,request_id),
    UNIQUE (restaurant_key,photo_receipt),
    UNIQUE (correction_of)
);
CREATE INDEX IF NOT EXISTS procurement_invoice_documents_scope ON procurement_invoice_documents(restaurant_key,created_at DESC,id DESC);

-- The encrypted object provider is NOT implemented. Only opaque object reference
-- and checksum metadata in the rehearsal; raw photo bytes never enter PostgreSQL.
CREATE TABLE IF NOT EXISTS procurement_invoice_media (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    object_ref uuid UNIQUE,
    photo_sha char(64) CHECK (photo_sha ~ '^[0-9a-f]{64}$'),
    mime text CHECK (mime IN ('image/png','image/jpeg')),
    byte_count integer CHECK (byte_count BETWEEN 1 AND 8388608),
    expires_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'staged' CHECK (state IN ('staged','processing','delete_due','deleted')),
    deleted_at timestamptz,
    deletion_receipt char(64) CHECK (deletion_receipt ~ '^[0-9a-f]{64} ((state='deleted' AND deleted_at IS NOT NULL AND deletion_receipt IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND deletion_receipt IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
),
    CHECK ((state='deleted' AND deleted_at IS NOT NULL AND object_ref IS NULL
            AND photo_sha IS NULL AND mime IS NULL AND byte_count IS NULL)
       OR (state<>'deleted' AND deleted_at IS NULL AND object_ref IS NOT NULL
            AND photo_sha IS NOT NULL AND mime IS NOT NULL AND byte_count IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS procurement_invoice_jobs (
    document_id uuid PRIMARY KEY REFERENCES procurement_invoice_documents(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','leased','read_for_review','manual_review','failed','expired','scope_changed','order_changed')),
    lease uuid,
    lease_until timestamptz,
    deadline timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 2),
    ack_lease uuid,
    ack_receipt char(64) CHECK (ack_receipt ~ '^[0-9a-f]{64}$'),
    CHECK ((state='leased' AND lease IS NOT NULL AND lease_until IS NOT NULL AND lease_until<=deadline)
        OR (state<>'leased' AND lease IS NULL AND lease_until IS NULL)),
    CHECK ((ack_receipt IS NULL)=(ack_lease IS NULL))
);
-- Worker is single-lease, even if a future second process races.
CREATE UNIQUE INDEX IF NOT EXISTS procurement_invoice_single_lease ON procurement_invoice_jobs ((true)) WHERE state='leased';

CREATE TABLE IF NOT EXISTS procurement_invoice_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES procurement_invoice_documents(id),
    code text NOT NULL CHECK (code IN ('received','leased','rescan','read_for_review','manual_review','failed','expired','scope_changed','order_changed','delete_due','deleted')),
    at timestamptz NOT NULL
);
-- No mutable payload, actor, supplier, document number, OCR or photo in event rows.
CREATE OR REPLACE FUNCTION procurement_invoice_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'immutable invoice witness/event';
END; $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['procurement_invoice_order_snapshots','procurement_invoice_deliveries','procurement_invoice_documents','procurement_invoice_events']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS immutable_invoice_row ON %I',t);
    EXECUTE format('CREATE TRIGGER immutable_invoice_row BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION procurement_invoice_reject_mutation()',t);
  END LOOP;
END $$;

-- Deliberately fail-closed to nonowners. No RLS policy, no live service grants.
-- Any production grants, definer entrypoints and retention purge design require
-- separate approval, audit and role tests. Rehearsal schema owner alone operates.
ALTER TABLE procurement_invoice_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_order_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_media ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_invoice_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON procurement_invoice_policy, procurement_invoice_grants, procurement_invoice_order_snapshots,
  procurement_invoice_deliveries, procurement_invoice_documents, procurement_invoice_media,
  procurement_invoice_jobs, procurement_invoice_events FROM PUBLIC;
REVOKE ALL ON FUNCTION procurement_invoice_reject_mutation() FROM PUBLIC;
