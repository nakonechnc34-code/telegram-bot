-- Run only instead of fresh schema on exact already-installed #569, with
-- both source and send flags off and confirmed backup/restore. Manual operator.
BEGIN;
SELECT pg_advisory_xact_lock(572440190);
SELECT pg_advisory_xact_lock(572440191);
LOCK TABLE wokker_vendor_reviews.binding,wokker_vendor_reviews.seen IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
 IF EXISTS(SELECT FROM wokker_vendor_reviews.binding WHERE enabled_at IS NOT NULL)
    OR EXISTS(SELECT FROM wokker_vendor_reviews.seen WHERE state='pending') THEN
    RAISE EXCEPTION 'Disable delivery and drain/suppress pending first';
 END IF;
 IF EXISTS(SELECT FROM information_schema.columns WHERE table_schema='wokker_vendor_reviews'
     AND table_name='seen' AND column_name='source') THEN
    RAISE EXCEPTION 'Source-aware schema already installed; inspect exact version';
 END IF;
END $$;
ALTER TABLE wokker_vendor_reviews.binding ADD COLUMN IF NOT EXISTS test_receipt bigint,
 ADD COLUMN IF NOT EXISTS tested_at timestamptz,
 ADD COLUMN vendor_enabled boolean NOT NULL DEFAULT true,
 ADD COLUMN maps_enabled boolean NOT NULL DEFAULT false;
-- Old successful tests without receipts must be explicitly tested again.
UPDATE wokker_vendor_reviews.binding SET test_state='unconfirmed'
 WHERE test_state='sent' AND (test_receipt IS NULL OR tested_at IS NULL);
ALTER TABLE wokker_vendor_reviews.binding ADD CONSTRAINT binding_source_receipt
 CHECK ((test_state='sent')=(test_receipt IS NOT NULL AND tested_at IS NOT NULL));
ALTER TABLE wokker_vendor_reviews.seen ADD COLUMN source text NOT NULL DEFAULT 'vendor' CHECK(source IN ('vendor','maps')),
 ADD COLUMN source_epoch uuid;
-- Retain all prior seen hashes. No old order identifiers are needed.
UPDATE wokker_vendor_reviews.seen SET visible_order_number=NULL;
ALTER TABLE wokker_vendor_reviews.seen DROP CONSTRAINT seen_pkey,
 ADD PRIMARY KEY(source,source_hash);
-- Retain the old exact #569 YYMMDD-seven constraint (auto-generated name
-- depends on its multiple columns); the new guard additionally forbids Maps.
ALTER TABLE wokker_vendor_reviews.seen ADD CONSTRAINT source_order_number CHECK (visible_order_number IS NULL OR
 (source='vendor' AND state IN ('pending','attempted') AND visible_order_number~'^[0-9]{6}-[0-9]{7}$'));
CREATE TABLE wokker_vendor_reviews.source_status(
 source text PRIMARY KEY CHECK(source IN ('vendor','maps')),
 binding_revision uuid NOT NULL, epoch uuid NOT NULL, enabled_at timestamptz,
 baseline_at timestamptz, last_checked timestamptz, last_count integer CHECK(last_count BETWEEN 0 AND 500)
);
CREATE TABLE wokker_vendor_reviews.map_cards(
 restaurant_key text PRIMARY KEY, card_id text NOT NULL UNIQUE CHECK(card_id~'^[1-9][0-9]{0,18}$'),
 card_url text NOT NULL CHECK(char_length(card_url)<=250)
);
DROP INDEX wokker_vendor_reviews.vendor_review_pending_idx;
CREATE INDEX vendor_review_pending_idx ON wokker_vendor_reviews.seen(source,revision,source_epoch,state,first_seen);
ALTER TABLE wokker_vendor_reviews.source_status ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.map_cards ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_vendor_reviews FROM PUBLIC;
COMMIT;
