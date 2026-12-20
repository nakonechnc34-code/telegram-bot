-- Draft editor only. Explicit operator adoption, not an automatic migration.
-- Neither this schema nor its records are consumed by the live News worker.
BEGIN;
CREATE SCHEMA wokker_push_policy;
REVOKE ALL ON SCHEMA wokker_push_policy FROM PUBLIC;
CREATE TABLE wokker_push_policy.position_matrix (
    singleton boolean PRIMARY KEY CHECK (singleton),
    revision integer NOT NULL CHECK (revision >= 0)
);
INSERT INTO wokker_push_policy.position_matrix VALUES (true,0);
CREATE TABLE wokker_push_policy.position_denials (
    position_key text NOT NULL,
    kind text NOT NULL,
    PRIMARY KEY (position_key,kind),
    CHECK (
        (kind='news.published' AND position_key IN
            ('employee','cook','cold_shop','hot_shop','shift_manager','territory_manager','hr','project_manager','superadmin'))
        OR (kind='schedule.published' AND position_key IN ('cold_shop','hot_shop','shift_manager'))
        OR (kind='order.submitted' AND position_key='territory_manager')
        OR (kind='medbook.expired' AND position_key='hr')
    )
);
ALTER TABLE wokker_push_policy.position_matrix ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_push_policy.position_denials ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_push_policy FROM PUBLIC;
COMMIT;
