-- DRAFT ONLY. Not an application startup migration and not permission to apply.
-- Rehearse in a disposable schema. An operator must explicitly select an
-- approved schema and review the existing roles/ACL before any future apply.
-- No scope is provisioned here; no existing schedule or budget row is changed.
CREATE TABLE wokker_sales_iiko_read_scope (
    scope uuid PRIMARY KEY,
    observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- Optional, exact versioned and operator-provisioned serial policy. NULL
    -- preserves the existing unwired rehearsal. Runtime must not alter policy.
    pace_policy_sha text CHECK (pace_policy_sha IS NULL OR pace_policy_sha ~ '^[0-9a-f]{64}$'),
    pace_next_start_after timestamptz NOT NULL DEFAULT '-infinity',
    pace_recovery smallint NOT NULL DEFAULT 0 CHECK (pace_recovery BETWEEN 0 AND 2),
    pace_transient smallint NOT NULL DEFAULT 0 CHECK (pace_transient BETWEEN 0 AND 2),
    CHECK (pace_policy_sha IS NOT NULL OR (pace_next_start_after='-infinity' AND pace_recovery=0 AND pace_transient=0))
);

CREATE TABLE wokker_sales_iiko_read_permit (
    scope uuid NOT NULL REFERENCES wokker_sales_iiko_read_scope(scope) ON DELETE RESTRICT,
    permit_id uuid NOT NULL,
    owner_instance uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('background','preview')),
    state text NOT NULL CHECK (state IN ('active','uncertain','terminal')),
    admitted_at timestamptz NOT NULL,
    deadline timestamptz NOT NULL,
    pace_policy_sha text CHECK (pace_policy_sha IS NULL OR pace_policy_sha ~ '^[0-9a-f]{64}$'),
    terminal_at timestamptz,
    terminal_proof text,
    PRIMARY KEY (scope,permit_id),
    CHECK (deadline=admitted_at+interval '58 seconds'),
    CHECK (
        (state IN ('active','uncertain') AND terminal_at IS NULL AND terminal_proof IS NULL)
        OR (state='terminal' AND terminal_at IS NOT NULL AND terminal_at>=admitted_at
            AND terminal_proof IS NOT NULL AND terminal_proof IN ('joined','not_started','owner_retired'))
    )
);
CREATE UNIQUE INDEX wokker_sales_iiko_single_live_preview
    ON wokker_sales_iiko_read_permit(scope)
    WHERE kind='preview' AND state IN ('active','uncertain');
CREATE INDEX wokker_sales_iiko_live_permits
    ON wokker_sales_iiko_read_permit(scope,kind,state)
    WHERE state IN ('active','uncertain');

ALTER TABLE wokker_sales_iiko_read_scope ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_sales_iiko_read_permit ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_sales_iiko_read_scope,wokker_sales_iiko_read_permit FROM PUBLIC;
-- Avoid Supabase default grants to API-facing roles. This draft grants no
-- application role access; future role wiring requires separate review.
DO $$
DECLARE role_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
            EXECUTE format('REVOKE ALL ON TABLE wokker_sales_iiko_read_scope,wokker_sales_iiko_read_permit FROM %I',role_name);
        END IF;
    END LOOP;
END $$;
