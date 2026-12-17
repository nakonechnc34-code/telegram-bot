-- Draft only; apply only after separate, reviewed database migration.
CREATE TABLE wokker_notification_supervisor (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    generation bigint NOT NULL DEFAULT 0 CHECK (generation>=0),
    lease_until timestamptz NOT NULL DEFAULT '-infinity',
    after_event bigint NOT NULL DEFAULT 0 CHECK (after_event>=0)
);
INSERT INTO wokker_notification_supervisor(singleton) VALUES (true);
CREATE TABLE wokker_notification_supervisor_progress (
    event_id bigint PRIMARY KEY REFERENCES wokker_notification_outbox(id) ON DELETE CASCADE,
    after_account bigint NOT NULL DEFAULT 0 CHECK (after_account>=0)
);
CREATE INDEX wokker_notification_supervisor_event ON wokker_notification_outbox(id,created_at)
    WHERE kind IN ('schedule.published','order.submitted','news.published');
