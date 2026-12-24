-- Manual Operator SQL; not a startup migration. Run only on an isolated
-- copy first. Runtime must be the verified least-privilege owner of this
-- private schema (or explicit constrained RLS policies). Never grant BYPASSRLS.
BEGIN;
CREATE SCHEMA IF NOT EXISTS wokker_vendor_reviews;
REVOKE ALL ON SCHEMA wokker_vendor_reviews FROM PUBLIC;
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.binding (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    revision uuid NOT NULL UNIQUE,
    owner_id bigint NOT NULL CHECK (owner_id > 0),
    chat_id bigint NOT NULL CHECK (chat_id < 0),
    topic_id integer NOT NULL CHECK (topic_id > 1),
    topic_link text NOT NULL CHECK (char_length(topic_link) <= 250),
    complaint_enabled boolean NOT NULL DEFAULT true,
    neutral_enabled boolean NOT NULL DEFAULT true,
    praise_enabled boolean NOT NULL DEFAULT true,
    CHECK (complaint_enabled OR neutral_enabled OR praise_enabled),
    interval_minutes integer NOT NULL CHECK (interval_minutes IN (15,30,60)),
    vendor_enabled boolean NOT NULL DEFAULT true,
    maps_enabled boolean NOT NULL DEFAULT false,
    test_state text NOT NULL CHECK (test_state IN ('untested','attempted','sent','unconfirmed')),
    test_receipt bigint CHECK (test_receipt IS NULL OR test_receipt>0),
    tested_at timestamptz,
    CHECK ((test_state='sent')=(test_receipt IS NOT NULL AND tested_at IS NOT NULL)),
    enabled_at timestamptz,
    baseline_at timestamptz,
    last_checked timestamptz,
    last_count integer CHECK (last_count BETWEEN 0 AND 500)
);
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.seen (
    source text NOT NULL CHECK (source IN ('vendor','maps')),
    source_hash text NOT NULL CHECK (source_hash ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (source,source_hash),
    revision uuid NOT NULL,
    source_epoch uuid,
    first_seen timestamptz NOT NULL DEFAULT clock_timestamp(),
    source_date date NOT NULL,
    restaurant_key text NOT NULL CHECK (char_length(restaurant_key) BETWEEN 1 AND 100),
    rating smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    issue text NOT NULL CHECK (issue IN ('details','no_comment','missing_item','missing_salad','wrong_order','quality','cold','late','packaging','other','suggestion','tasty','service','fast','good_order')),
    state text NOT NULL CHECK (state IN ('baseline','not_eligible','pending','attempted','sent','unconfirmed','suppressed')),
    visible_order_number text CHECK (visible_order_number IS NULL OR (state IN ('pending','attempted') AND source='vendor' AND visible_order_number ~ '^[0-9]{6}-[0-9]{7}$')),
    attempted_at timestamptz,
    receipt bigint
);
CREATE INDEX IF NOT EXISTS vendor_review_pending_idx ON wokker_vendor_reviews.seen(source,revision,source_epoch,state,first_seen);
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.source_status(
    source text PRIMARY KEY CHECK (source IN ('vendor','maps')),
    binding_revision uuid NOT NULL, epoch uuid NOT NULL,
    proof_generation uuid,
    enabled_at timestamptz, baseline_at timestamptz, last_checked timestamptz,
    last_count integer CHECK (last_count BETWEEN 0 AND 500)
);
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.source_proof_gate(
 source text PRIMARY KEY CHECK(source IN ('vendor','maps')),
 observed_generation uuid,
 owner_id bigint CHECK(owner_id>0),
 observed_at timestamptz NOT NULL,
 CHECK ((observed_generation IS NULL)=(owner_id IS NULL))
);
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.map_cards(
    restaurant_key text PRIMARY KEY, card_id text NOT NULL UNIQUE CHECK(card_id~'^[1-9][0-9]{0,18}$'),
    card_url text NOT NULL CHECK(char_length(card_url)<=250)
);
ALTER TABLE wokker_vendor_reviews.binding ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.seen ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.source_status ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.map_cards ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.source_proof_gate ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_vendor_reviews FROM PUBLIC;
COMMIT;
