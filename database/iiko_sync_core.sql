-- Explicitly provisioned schema for the Sync Core pilot; not an app startup migration.
CREATE SEQUENCE IF NOT EXISTS wokker_sync_ticket AS bigint;
CREATE TABLE IF NOT EXISTS wokker_schedule_snapshot (
    point_key text NOT NULL CHECK (length(point_key) BETWEEN 1 AND 200),
    work_date date NOT NULL,
    scope_rev text NOT NULL CHECK (scope_rev ~ '^[0-9a-f]{64}$'),
    ticket bigint NOT NULL CHECK (ticket > 0),
    observed_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL CHECK (expires_at > observed_at AND expires_at <= observed_at + interval '15 minutes'),
    verified_empty boolean NOT NULL,
    covered_count smallint NOT NULL CHECK (covered_count BETWEEN 1 AND 100),
    PRIMARY KEY (point_key, work_date, scope_rev)
);
CREATE TABLE IF NOT EXISTS wokker_schedule_fact (
    point_key text NOT NULL,
    work_date date NOT NULL,
    scope_rev text NOT NULL,
    user_id bigint NOT NULL CHECK (user_id > 0),
    started_at timestamptz NOT NULL,
    ended_at timestamptz CHECK (ended_at IS NULL OR ended_at >= started_at),
    PRIMARY KEY (point_key, work_date, scope_rev, user_id),
    FOREIGN KEY (point_key, work_date, scope_rev) REFERENCES wokker_schedule_snapshot ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS wokker_schedule_snapshot_expiry ON wokker_schedule_snapshot(expires_at);
REVOKE ALL ON TABLE wokker_schedule_snapshot, wokker_schedule_fact FROM PUBLIC;
REVOKE ALL ON SEQUENCE wokker_sync_ticket FROM PUBLIC;

CREATE TABLE IF NOT EXISTS wokker_iiko_budget (
    scope uuid PRIMARY KEY,
    observed_at timestamptz NOT NULL DEFAULT '-infinity',
    not_before timestamptz NOT NULL DEFAULT '-infinity',
    owner uuid,
    lease_until timestamptz NOT NULL DEFAULT '-infinity'
);
REVOKE ALL ON TABLE wokker_iiko_budget FROM PUBLIC;

CREATE TABLE IF NOT EXISTS wokker_iiko_point_gate (
    budget_scope uuid NOT NULL REFERENCES wokker_iiko_budget(scope),
    point_key text NOT NULL CHECK(length(point_key) BETWEEN 1 AND 200),
    not_before timestamptz NOT NULL DEFAULT '-infinity',
    PRIMARY KEY(budget_scope,point_key)
);
REVOKE ALL ON TABLE wokker_iiko_point_gate FROM PUBLIC;

CREATE TABLE IF NOT EXISTS wokker_iiko_account_hold(scope uuid PRIMARY KEY, not_before timestamptz NOT NULL DEFAULT '-infinity');
REVOKE ALL ON TABLE wokker_iiko_account_hold FROM PUBLIC;

-- Optional warmer: selected foreground takes the next available roster operation.
ALTER TABLE wokker_iiko_budget ADD COLUMN IF NOT EXISTS foreground_until timestamptz NOT NULL DEFAULT '-infinity';

-- Optional; old writers/readers and deployments without this column still work.
-- Contains only generation ticket, validated row count and distinct worker count.
ALTER TABLE wokker_schedule_snapshot ADD COLUMN IF NOT EXISTS source_counts bigint[]
    CHECK (source_counts IS NULL OR (array_ndims(source_counts)=1 AND array_lower(source_counts,1)=1
        AND cardinality(source_counts)=3 AND array_position(source_counts,NULL) IS NULL
        AND source_counts[1]>0 AND source_counts[2] BETWEEN 0 AND 400
        AND source_counts[3] BETWEEN 0 AND LEAST(100,source_counts[2])
        AND (source_counts[2]=0)=(source_counts[3]=0)));
