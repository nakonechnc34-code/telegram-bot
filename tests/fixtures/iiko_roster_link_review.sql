-- Explicit separate migration candidate; DO NOT apply automatically.
BEGIN;
CREATE SCHEMA wokker_review_private;
REVOKE ALL ON SCHEMA wokker_review_private FROM PUBLIC;
CREATE TABLE wokker_review_private.roster_link_review (
    approval_id uuid PRIMARY KEY,
    actor_uid bigint NOT NULL CHECK (actor_uid > 0),
    base_digest text NOT NULL CHECK (base_digest ~ '^[0-9a-f]{64}$'),
    point_key text NOT NULL CHECK (length(point_key) BETWEEN 1 AND 200),
    organization_id uuid NOT NULL,
    staff_id bigint NOT NULL CHECK (staff_id > 0),
    remote_id uuid NOT NULL,
    code_digest text NOT NULL CHECK (code_digest ~ '^[0-9a-f]{64}$'),
    source_checked_at timestamptz NOT NULL,
    approved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    effective_from date NOT NULL,
    expires_on date NOT NULL,
    CHECK(expires_on BETWEEN effective_from AND effective_from + 89),
    CHECK((source_checked_at AT TIME ZONE 'Europe/Moscow')::date=effective_from),
    UNIQUE(base_digest,staff_id),
    UNIQUE(base_digest,remote_id)
);
REVOKE ALL ON wokker_review_private.roster_link_review FROM PUBLIC;
CREATE FUNCTION wokker_review_private.reject_link_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'immutable reconciliation audit';
END;
$$;
CREATE TRIGGER roster_link_immutable BEFORE UPDATE OR DELETE
ON wokker_review_private.roster_link_review FOR EACH ROW EXECUTE FUNCTION wokker_review_private.reject_link_change();
CREATE TRIGGER roster_link_no_truncate BEFORE TRUNCATE
ON wokker_review_private.roster_link_review FOR EACH STATEMENT EXECUTE FUNCTION wokker_review_private.reject_link_change();
-- Not in public schema. No anon, authenticated or service-role GRANTs.
ALTER TABLE wokker_review_private.roster_link_review ENABLE ROW LEVEL SECURITY;
DO $priv$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=r) THEN
      EXECUTE format('REVOKE ALL ON SCHEMA wokker_review_private FROM %I',r);
      EXECUTE format('REVOKE ALL ON TABLE wokker_review_private.roster_link_review FROM %I',r);
    END IF;
  END LOOP;
END $priv$;
COMMIT;
