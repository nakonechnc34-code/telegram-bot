-- Draft only. Do not apply automatically or point tests at a deployed database.
-- Requires the reviewed notification outbox + unique recipient-claim schema.
CREATE TABLE wokker_notification_deliveries (
    outbox_id bigint NOT NULL,
    user_id bigint NOT NULL,
    state text NOT NULL DEFAULT 'ready' CHECK (state IN
      ('ready','leased','sending','accepted','rejected','uncertain','suppressed')),
    generation bigint NOT NULL DEFAULT 0 CHECK (generation >= 0),
    attempts smallint NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    eligible_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    lease_until timestamptz,
    PRIMARY KEY (outbox_id,user_id),
    FOREIGN KEY (outbox_id,user_id) REFERENCES
        wokker_notification_recipient_claims(outbox_id,user_id) ON DELETE CASCADE,
    CHECK (eligible_at < expires_at),
    CHECK ((state IN ('leased','sending')) = (lease_until IS NOT NULL)),
    CHECK (lease_until IS NULL OR (lease_until <= expires_at AND generation > 0)),
    CHECK (STATE <> 'sending' OR attempts > 0)
);

CREATE INDEX wokker_notification_deliveries_ready ON
    wokker_notification_deliveries(eligible_at,outbox_id,user_id) WHERE state='ready';
CREATE INDEX wokker_notification_deliveries_ready_expiry ON
    wokker_notification_deliveries(expires_at,outbox_id,user_id) WHERE state='ready';
CREATE INDEX wokker_notification_deliveries_lease ON
    wokker_notification_deliveries(lease_until,outbox_id,user_id) WHERE state IN ('leased','sending');
