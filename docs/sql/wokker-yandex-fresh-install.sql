-- Fresh-only operator installation. All Yandex app and sender switches remain OFF.
-- This transaction creates only three dedicated roles and five private schemas.
-- No usable runtime password, no existing core data writes, no automatic recovery.
-- Exact Supabase operator and PostgreSQL major required; any fault rolls back.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
SET LOCAL createrole_self_grant='';
DO $$
BEGIN
 IF current_database()<>'postgres' OR session_user<>'postgres' OR current_user<>'postgres'
    OR current_setting('server_version_num')::integer NOT BETWEEN 170000 AND 179999
    OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolcreaterole AND rolbypassrls AND NOT rolsuper)
    OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE oid=10 AND rolsuper)
 THEN RAISE EXCEPTION 'Yandex: wrong operator or database'; END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('wokker_yandex_runtime','wokker_yandex_storage','wokker_yandex_verifier'))
    OR EXISTS(SELECT 1 FROM pg_namespace WHERE nspname IN ('wokker_vendor_reviews','wokker_yandex_ratings','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_acl'))
 THEN RAISE EXCEPTION 'Yandex: not a fresh installation'; END IF;
 IF EXISTS(SELECT 1 FROM pg_default_acl d CROSS JOIN LATERAL aclexplode(d.defaclacl) a
    WHERE d.defaclrole=current_user::regrole AND d.defaclnamespace=0
      AND a.grantee<>d.defaclrole)
 THEN RAISE EXCEPTION 'Yandex: operator global default grants require review'; END IF;
 IF to_regclass('public.users') IS NULL OR to_regclass('public.web_sessions') IS NULL
 OR to_regclass('public.restaurants') IS NULL OR to_regclass('public.control_guest_identity_history') IS NULL
 OR to_regclass('public.sales_telegram_schedules') IS NULL OR to_regclass('public.telegram_group_reminders') IS NULL
 THEN RAISE EXCEPTION 'Yandex: required core schema unavailable'; END IF;
END $$;
CREATE ROLE wokker_yandex_runtime LOGIN NOINHERIT PASSWORD NULL;
CREATE ROLE wokker_yandex_storage NOLOGIN NOINHERIT;
CREATE ROLE wokker_yandex_verifier NOLOGIN NOINHERIT;
-- Only NOLOGIN owners temporarily inherit/SET to operator during ownership transfer.
GRANT wokker_yandex_storage,wokker_yandex_verifier TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
GRANT CREATE ON DATABASE postgres TO wokker_yandex_storage,wokker_yandex_verifier;

-- BEGIN COMPONENT wokker-vendor-reviews.sql
-- Manual Operator SQL; not a startup migration. Run only on an isolated
-- copy first. Runtime must be the verified least-privilege owner of this
-- private schema (or explicit constrained RLS policies). Never grant BYPASSRLS.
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
-- END COMPONENT wokker-vendor-reviews.sql

-- BEGIN COMPONENT wokker-review-daily-digest.sql
-- Isolated, private aggregate; apply manually after verified #571 schema.
-- No data from alert seen/dispatch history. No raw review IDs.
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.daily_snapshot(
  report_date date NOT NULL,
  start_date date NOT NULL,
  end_date date NOT NULL,
  observed_at timestamptz NOT NULL,
  PRIMARY KEY(report_date,start_date,end_date),
  CHECK (end_date BETWEEN start_date AND start_date+6 AND end_date<report_date AND start_date>=report_date-31),
  CHECK ((observed_at AT TIME ZONE 'Europe/Moscow')::date=report_date)
);
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.daily_counts(
  report_date date NOT NULL,
  start_date date NOT NULL,
  end_date date NOT NULL,
  restaurant_key text NOT NULL CHECK (char_length(restaurant_key) BETWEEN 1 AND 100),
  source_date date NOT NULL,
  low_count integer NOT NULL CHECK (low_count BETWEEN 0 AND 2000),
  high_count integer NOT NULL CHECK (high_count BETWEEN 0 AND 2000),
  all_count integer NOT NULL CHECK (all_count BETWEEN 0 AND 2000),
  CHECK (source_date BETWEEN start_date AND end_date),
  CHECK (low_count+high_count<=all_count),
  FOREIGN KEY(report_date,start_date,end_date) REFERENCES wokker_vendor_reviews.daily_snapshot(report_date,start_date,end_date) ON DELETE CASCADE,
  PRIMARY KEY(report_date,start_date,end_date,restaurant_key,source_date)
);
ALTER TABLE wokker_vendor_reviews.daily_snapshot ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.daily_counts ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_vendor_reviews.daily_snapshot,wokker_vendor_reviews.daily_counts FROM PUBLIC;
-- END COMPONENT wokker-review-daily-digest.sql

-- BEGIN COMPONENT wokker-yandex-ratings.sql
-- Fresh isolated manual operator schema for multi-schedule ratings.
-- Do not apply over the superseded singleton prototype; no automatic migration.
CREATE SCHEMA IF NOT EXISTS wokker_yandex_ratings;
REVOKE ALL ON SCHEMA wokker_yandex_ratings FROM PUBLIC;
DO $wokker_guard$ BEGIN
    IF to_regclass('wokker_yandex_ratings.binding') IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM information_schema.columns WHERE table_schema='wokker_yandex_ratings' AND table_name='binding' AND column_name='schedule_id'
    ) THEN RAISE EXCEPTION 'Superseded singleton schema detected; operator migration required'; END IF;
END $wokker_guard$;
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    owner_id bigint NOT NULL CHECK (owner_id > 0),
    revision uuid NOT NULL UNIQUE,
    mapping jsonb NOT NULL CHECK (jsonb_typeof(mapping)='object')
);
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.binding (
    schedule_id uuid PRIMARY KEY,
    revision uuid NOT NULL UNIQUE,
    owner_id bigint NOT NULL CHECK (owner_id > 0),
    territory_id bigint CHECK (territory_id > 0),
    chat_id bigint NOT NULL CHECK (chat_id < 0),
    topic_id integer NOT NULL CHECK (topic_id > 1),
    topic_link text NOT NULL CHECK (char_length(topic_link)<=250),
    daily_time text NOT NULL CHECK (daily_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
    weekdays integer[] NOT NULL CHECK (cardinality(weekdays) BETWEEN 1 AND 7 AND weekdays <@ ARRAY[0,1,2,3,4,5,6] AND array_position(weekdays,NULL) IS NULL),
    overview_periods jsonb NOT NULL CHECK (jsonb_typeof(overview_periods)='object'),
    include_overview boolean NOT NULL DEFAULT false,
    test_state text NOT NULL CHECK (test_state IN ('untested','attempted','sent','unconfirmed')),
    enabled_at timestamptz,
    UNIQUE (chat_id,topic_id,daily_time)
);
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.snapshot (
    source text NOT NULL CHECK (source IN ('vendor','maps')),
    report_date date NOT NULL,
    revision uuid NOT NULL,
    observed_at timestamptz NOT NULL,
    ratings jsonb NOT NULL CHECK (jsonb_typeof(ratings)='object'),
    PRIMARY KEY (source,report_date),
    CHECK (report_date=(observed_at AT TIME ZONE 'Europe/Moscow')::date)
);
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.dispatch (
    schedule_id uuid NOT NULL REFERENCES wokker_yandex_ratings.binding(schedule_id) ON DELETE RESTRICT,
    report_date date NOT NULL,
    revision uuid NOT NULL,
    scheduled_at timestamptz NOT NULL,
    chat_id bigint NOT NULL CHECK (chat_id<0),
    topic_id integer NOT NULL CHECK(topic_id>1),
    kind text NOT NULL CHECK(kind IN ('ratings','overview')),
    period_from date,
    period_through date,
    CHECK ((kind='ratings' AND period_from IS NULL AND period_through IS NULL) OR
        (kind='overview' AND period_from IS NOT NULL AND period_through IS NOT NULL AND period_from<=period_through AND
        period_from>=report_date-7 AND period_through<report_date)),
    state text NOT NULL CHECK (state IN ('attempted','sent','unconfirmed','skipped')),
    receipt bigint CHECK (receipt>0),
    CHECK ((state='sent')=(receipt IS NOT NULL)),
    CHECK (report_date=(scheduled_at AT TIME ZONE 'Europe/Moscow')::date),
    PRIMARY KEY(schedule_id,report_date,scheduled_at,kind),
    UNIQUE(chat_id,topic_id,scheduled_at,kind)
);
ALTER TABLE wokker_yandex_ratings.settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.binding ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.snapshot ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.dispatch ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_yandex_ratings FROM PUBLIC;
-- END COMPONENT wokker-yandex-ratings.sql

-- BEGIN COMPONENT wokker-yandex-collector.sql
-- Manual operator migration; OFF. Isolated copy first, verified runtime
-- least privilege, no startup migration or production grants.
CREATE SCHEMA IF NOT EXISTS wokker_yandex_collector;
REVOKE ALL ON SCHEMA wokker_yandex_collector FROM PUBLIC;
CREATE TABLE IF NOT EXISTS wokker_yandex_collector.credential(
 credential_id uuid PRIMARY KEY,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 scope text NOT NULL CHECK(scope IN ('vendor_reviews','maps_reviews','vendor_digest','vendor_ratings','maps_ratings')),
 token_digest text NOT NULL CHECK(token_digest ~ '^[0-9a-f]{64}$'),
 coverage jsonb NOT NULL CHECK(jsonb_typeof(coverage)='array' AND jsonb_array_length(coverage) BETWEEN 1 AND 200),
 mapping_revision uuid NOT NULL,
 binding_revision uuid,
 source_proof_generation uuid,
 issued_at timestamptz NOT NULL,
 expires_at timestamptz NOT NULL CHECK(expires_at>issued_at AND expires_at<=issued_at+INTERVAL '30 days'),
 revoked_at timestamptz,
 last_attempted_at timestamptz,
 last_accepted_at timestamptz,
 last_request_digest text CHECK(last_request_digest ~ '^[0-9a-f]{64}$'),
 last_count integer CHECK(last_count BETWEEN 0 AND 2000),
 CHECK ((scope IN ('vendor_reviews','maps_reviews'))=(binding_revision IS NOT NULL)),
 CHECK ((scope IN ('vendor_reviews','maps_reviews'))=(source_proof_generation IS NOT NULL)),
 CHECK ((last_request_digest IS NULL)=(last_count IS NULL)),
 CHECK ((last_request_digest IS NULL)=(last_accepted_at IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS yandex_collector_current_scope
 ON wokker_yandex_collector.credential(owner_id,scope) WHERE revoked_at IS NULL;
CREATE TABLE IF NOT EXISTS wokker_yandex_collector.audit(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 credential_id uuid NOT NULL REFERENCES wokker_yandex_collector.credential(credential_id),
 scope text NOT NULL CHECK(scope IN ('vendor_reviews','maps_reviews','vendor_digest','vendor_ratings','maps_ratings')),
 event text NOT NULL CHECK(event IN ('minted','rotated','revoked','accepted','rejected')),
 row_count integer CHECK(row_count BETWEEN 0 AND 2000),
 observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK ((event='accepted')=(row_count IS NOT NULL))
);
ALTER TABLE wokker_yandex_collector.credential ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_collector.audit ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_yandex_collector FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA wokker_yandex_collector FROM PUBLIC;
-- END COMPONENT wokker-yandex-collector.sql

-- BEGIN COMPONENT wokker-yandex-alert-worker.sql
-- Dependent on #576 collector and #575 reviews schemas. Manual isolated only.
CREATE TABLE IF NOT EXISTS wokker_yandex_collector.alert_proof(
 source text PRIMARY KEY CHECK(source IN ('vendor','maps')),
 credential_id uuid NOT NULL REFERENCES wokker_yandex_collector.credential(credential_id),
 binding_revision uuid NOT NULL,
 source_epoch uuid NOT NULL,
 observed_at timestamptz NOT NULL
);
ALTER TABLE wokker_yandex_collector.alert_proof ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_yandex_collector.alert_proof FROM PUBLIC;
-- END COMPONENT wokker-yandex-alert-worker.sql

-- BEGIN COMPONENT wokker-yandex-source-health.sql
-- Isolated candidate only. No startup DDL or grants; dedicated allowlist
-- must be explicitly updated before applying anywhere other than fixture DB.
CREATE SCHEMA IF NOT EXISTS wokker_yandex_health;
REVOKE ALL ON SCHEMA wokker_yandex_health FROM PUBLIC;
CREATE TABLE IF NOT EXISTS wokker_yandex_health.settings(
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 revision uuid NOT NULL,
 epoch uuid NOT NULL,
 enabled boolean NOT NULL DEFAULT false
);
CREATE TABLE IF NOT EXISTS wokker_yandex_health.status(
 source text PRIMARY KEY CHECK(source IN ('vendor','maps')),
 state text NOT NULL CHECK(state IN ('stopped','source_unverified','source_activity_blocked','source_timeout','incomplete','re_auth_required','baseline_required','ready')),
 owner_id bigint NOT NULL CHECK(owner_id>0),
 revision uuid NOT NULL,
 generation uuid NOT NULL,
 changed_at timestamptz NOT NULL,
 last_attempted_at timestamptz
);
CREATE TABLE IF NOT EXISTS wokker_yandex_health.attempt(
 attempt_id uuid PRIMARY KEY,
 source text NOT NULL CHECK(source IN ('vendor','maps')),
 state text NOT NULL CHECK(state IN ('source_unverified','source_activity_blocked','source_timeout','incomplete','re_auth_required')),
 owner_id bigint NOT NULL CHECK(owner_id>0),
 revision uuid NOT NULL,
 generation uuid NOT NULL,
 credential_id uuid NOT NULL,
 health_epoch uuid NOT NULL,
 outcome text NOT NULL CHECK(outcome IN ('attempted','sending','sent','unconfirmed','suppressed')),
 attempted_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE wokker_yandex_health.settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_health.status ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_health.attempt ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_yandex_health FROM PUBLIC;
-- END COMPONENT wokker-yandex-source-health.sql

-- BEGIN COMPONENT wokker-vendor-all-service-digest.sql
-- Isolated, private Vendor union V2 aggregate; no reinterpretation of V1 rows.
-- No data from alert seen/dispatch history. No raw review IDs.
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.daily_snapshot_all(
  report_date date NOT NULL,
  start_date date NOT NULL,
  end_date date NOT NULL,
  observed_at timestamptz NOT NULL,
  PRIMARY KEY(report_date,start_date,end_date),
  CHECK (end_date BETWEEN start_date AND start_date+6 AND end_date<report_date AND start_date>=report_date-31),
  CHECK ((observed_at AT TIME ZONE 'Europe/Moscow')::date=report_date)
);
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.daily_counts_all(
  report_date date NOT NULL,
  start_date date NOT NULL,
  end_date date NOT NULL,
  restaurant_key text NOT NULL CHECK (char_length(restaurant_key) BETWEEN 1 AND 100),
  source_date date NOT NULL,
  low_count integer NOT NULL CHECK (low_count BETWEEN 0 AND 2000),
  high_count integer NOT NULL CHECK (high_count BETWEEN 0 AND 2000),
  all_count integer NOT NULL CHECK (all_count BETWEEN 0 AND 2000),
  CHECK (source_date BETWEEN start_date AND end_date),
  CHECK (low_count+high_count<=all_count),
  FOREIGN KEY(report_date,start_date,end_date) REFERENCES wokker_vendor_reviews.daily_snapshot_all(report_date,start_date,end_date) ON DELETE CASCADE,
  PRIMARY KEY(report_date,start_date,end_date,restaurant_key,source_date)
);
ALTER TABLE wokker_vendor_reviews.daily_snapshot_all ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.daily_counts_all ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_vendor_reviews.daily_snapshot_all,wokker_vendor_reviews.daily_counts_all FROM PUBLIC;
-- END COMPONENT wokker-vendor-all-service-digest.sql

-- BEGIN COMPONENT wokker-yandex-dedicated.sql
-- MANUAL OPERATOR ONLY, fresh #577 schemas after backup/restore and role verification.
-- No data writes, no role creation/passwords, no startup migration or production execution.
-- Pre-provision three dedicated roles via approved operator. Never reuse main DATABASE_URL.
DO $$
DECLARE n text; r pg_roles%ROWTYPE;
BEGIN
  FOREACH n IN ARRAY ARRAY['wokker_yandex_runtime','wokker_yandex_storage','wokker_yandex_verifier'] LOOP
    SELECT * INTO r FROM pg_roles WHERE rolname=n;
    IF NOT FOUND OR r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication
       OR r.rolcanlogin<>(n='wokker_yandex_runtime')
       OR EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR (n='wokker_yandex_runtime' AND m.roleid=r.oid AND NOT (m.roleid=r.oid AND m.grantor=10 AND m.admin_option AND NOT m.set_option AND NOT m.inherit_option
      AND EXISTS(SELECT 1 FROM pg_roles creator WHERE creator.oid=m.member AND creator.rolname='postgres'
          AND creator.rolcreaterole AND creator.rolbypassrls AND NOT creator.rolsuper)
      AND EXISTS(SELECT 1 FROM pg_roles bootstrap WHERE bootstrap.oid=m.grantor AND bootstrap.rolsuper))))
    THEN RAISE EXCEPTION 'Yandex dedicated role not verified'; END IF;
  END LOOP;
  IF to_regnamespace('wokker_yandex_acl') IS NOT NULL THEN
    RAISE EXCEPTION 'Yandex ACL already exists: operator review required'; END IF;
END $$;
CREATE SCHEMA wokker_yandex_acl AUTHORIZATION wokker_yandex_verifier;
REVOKE ALL ON SCHEMA wokker_yandex_acl FROM PUBLIC;
-- Only NOLOGIN verifier, never runtime. UPDATE on one technical column permits
-- FOR SHARE; neither function writes nor returns session token/user credentials.
GRANT USAGE ON SCHEMA public TO wokker_yandex_verifier;
GRANT SELECT(user_id,is_super_admin,is_fired,position,full_name), UPDATE(user_id)
  ON public.users TO wokker_yandex_verifier;
GRANT SELECT(user_id,token,last_used_at), UPDATE(user_id)
  ON public.web_sessions TO wokker_yandex_verifier;
GRANT SELECT(user_id) ON public.control_guest_identity_history TO wokker_yandex_verifier;
GRANT SELECT(key,name,force_status,territory_manager_id), UPDATE(key)
  ON public.restaurants TO wokker_yandex_verifier;
GRANT SELECT(chat_id,topic_id) ON public.sales_telegram_schedules,public.telegram_group_reminders TO wokker_yandex_verifier;
-- BEGIN GUARDS: disposable PostgreSQL tests execute these definitions only.
CREATE FUNCTION wokker_yandex_acl.owner_active(expected bigint) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT 1 FROM public.users u WHERE u.user_id=expected
   AND u.is_super_admin IS TRUE AND u.is_fired IS FALSE
   AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'
   AND NOT EXISTS(SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
   FOR SHARE OF u)
$$;
CREATE FUNCTION wokker_yandex_acl.owner_session(expected bigint, session_key text) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT 1 FROM public.users u JOIN public.web_sessions s ON s.user_id=u.user_id
   WHERE u.user_id=expected AND s.token=session_key AND u.is_super_admin IS TRUE AND u.is_fired IS FALSE
   AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'
   AND s.last_used_at>NOW()-interval '30 days'
   AND NOT EXISTS(SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
   FOR SHARE OF u,s)
$$;
CREATE FUNCTION wokker_yandex_acl.active_points(keys text[], territory bigint)
RETURNS TABLE(key text,name text,territory_manager_id bigint)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT r.key::text,r.name::text,r.territory_manager_id::bigint FROM public.restaurants r
 WHERE lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
   AND lower(btrim(r.key)) NOT IN ('','office','офис')
   AND lower(btrim(r.name)) NOT IN ('','office','офис')
   AND (keys IS NULL OR r.key=ANY(keys))
   AND (territory IS NULL OR r.territory_manager_id=territory)
 ORDER BY r.name,r.key LIMIT 201 FOR SHARE OF r
$$;
CREATE FUNCTION wokker_yandex_acl.territories() RETURNS TABLE(user_id bigint,full_name text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT u.user_id::bigint,u.full_name::text FROM public.users u WHERE NOT COALESCE(u.is_fired,FALSE)
 AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'
 AND NOT EXISTS(SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
 AND EXISTS(SELECT FROM public.restaurants r
    WHERE r.territory_manager_id=u.user_id
    AND lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
    AND lower(btrim(r.key)) NOT IN ('','office','офис')
    AND lower(btrim(r.name)) NOT IN ('','office','офис'))
 ORDER BY u.full_name,u.user_id LIMIT 201
$$;
CREATE FUNCTION wokker_yandex_acl.topic_conflict(chat bigint,topic integer) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT 1 FROM public.sales_telegram_schedules WHERE chat_id=chat AND topic_id=topic)
     OR EXISTS(SELECT 1 FROM public.telegram_group_reminders WHERE chat_id=chat AND topic_id=topic)
$$;
-- END GUARDS

ALTER FUNCTION wokker_yandex_acl.owner_active(bigint) OWNER TO wokker_yandex_verifier;
ALTER FUNCTION wokker_yandex_acl.owner_session(bigint,text) OWNER TO wokker_yandex_verifier;
ALTER FUNCTION wokker_yandex_acl.active_points(text[],bigint) OWNER TO wokker_yandex_verifier;
ALTER FUNCTION wokker_yandex_acl.territories() OWNER TO wokker_yandex_verifier;
ALTER FUNCTION wokker_yandex_acl.topic_conflict(bigint,integer) OWNER TO wokker_yandex_verifier;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA wokker_yandex_acl FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_yandex_acl TO wokker_yandex_runtime;
GRANT EXECUTE ON FUNCTION wokker_yandex_acl.owner_active(bigint), wokker_yandex_acl.owner_session(bigint,text), wokker_yandex_acl.active_points(text[],bigint), wokker_yandex_acl.territories(), wokker_yandex_acl.topic_conflict(bigint,integer) TO wokker_yandex_runtime;
ALTER SCHEMA wokker_vendor_reviews OWNER TO wokker_yandex_storage;
REVOKE ALL ON SCHEMA wokker_vendor_reviews FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_vendor_reviews TO wokker_yandex_runtime;
ALTER SCHEMA wokker_yandex_ratings OWNER TO wokker_yandex_storage;
REVOKE ALL ON SCHEMA wokker_yandex_ratings FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_yandex_ratings TO wokker_yandex_runtime;
ALTER SCHEMA wokker_yandex_collector OWNER TO wokker_yandex_storage;
REVOKE ALL ON SCHEMA wokker_yandex_collector FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_yandex_collector TO wokker_yandex_runtime;
ALTER TABLE wokker_vendor_reviews.binding OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_vendor_reviews.binding ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.binding FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.binding FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.binding TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_vendor_reviews.binding TO wokker_yandex_runtime;
ALTER TABLE wokker_vendor_reviews.seen OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_vendor_reviews.seen ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.seen FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.seen FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.seen TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_vendor_reviews.seen TO wokker_yandex_runtime;
ALTER TABLE wokker_vendor_reviews.source_status OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_vendor_reviews.source_status ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.source_status FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.source_status FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.source_status TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE wokker_vendor_reviews.source_status TO wokker_yandex_runtime;
ALTER TABLE wokker_vendor_reviews.source_proof_gate OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_vendor_reviews.source_proof_gate ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.source_proof_gate FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.source_proof_gate FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.source_proof_gate TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_vendor_reviews.source_proof_gate TO wokker_yandex_runtime;
ALTER TABLE wokker_vendor_reviews.map_cards OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_vendor_reviews.map_cards ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.map_cards FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.map_cards FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.map_cards TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, DELETE ON TABLE wokker_vendor_reviews.map_cards TO wokker_yandex_runtime;
ALTER TABLE wokker_vendor_reviews.daily_snapshot OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_vendor_reviews.daily_snapshot ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.daily_snapshot FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.daily_snapshot FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.daily_snapshot TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE wokker_vendor_reviews.daily_snapshot TO wokker_yandex_runtime;
ALTER TABLE wokker_vendor_reviews.daily_counts OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_vendor_reviews.daily_counts ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.daily_counts FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.daily_counts FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.daily_counts TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, DELETE ON TABLE wokker_vendor_reviews.daily_counts TO wokker_yandex_runtime;
ALTER TABLE wokker_yandex_ratings.settings OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_ratings.settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.settings FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_ratings.settings FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_ratings.settings TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_yandex_ratings.settings TO wokker_yandex_runtime;
ALTER TABLE wokker_yandex_ratings.binding OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_ratings.binding ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.binding FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_ratings.binding FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_ratings.binding TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_yandex_ratings.binding TO wokker_yandex_runtime;
ALTER TABLE wokker_yandex_ratings.snapshot OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_ratings.snapshot ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.snapshot FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_ratings.snapshot FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_ratings.snapshot TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_yandex_ratings.snapshot TO wokker_yandex_runtime;
ALTER TABLE wokker_yandex_ratings.dispatch OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_ratings.dispatch ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.dispatch FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_ratings.dispatch FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_ratings.dispatch TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_yandex_ratings.dispatch TO wokker_yandex_runtime;
ALTER TABLE wokker_yandex_collector.credential OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_collector.credential ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_collector.credential FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_collector.credential FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_collector.credential TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_yandex_collector.credential TO wokker_yandex_runtime;
ALTER TABLE wokker_yandex_collector.audit OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_collector.audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_collector.audit FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_collector.audit FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_collector.audit TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT INSERT ON TABLE wokker_yandex_collector.audit TO wokker_yandex_runtime;
ALTER TABLE wokker_yandex_collector.alert_proof OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_collector.alert_proof ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_collector.alert_proof FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_collector.alert_proof FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_collector.alert_proof TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_yandex_collector.alert_proof TO wokker_yandex_runtime;
REVOKE ALL ON SEQUENCE wokker_yandex_collector.audit_id_seq FROM PUBLIC;
GRANT USAGE ON SEQUENCE wokker_yandex_collector.audit_id_seq TO wokker_yandex_runtime;
ALTER SCHEMA wokker_yandex_health OWNER TO wokker_yandex_storage;
REVOKE ALL ON SCHEMA wokker_yandex_health FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_yandex_health TO wokker_yandex_runtime;
ALTER TABLE wokker_vendor_reviews.daily_snapshot_all OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_vendor_reviews.daily_snapshot_all ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.daily_snapshot_all FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.daily_snapshot_all FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.daily_snapshot_all TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE wokker_vendor_reviews.daily_snapshot_all TO wokker_yandex_runtime;
ALTER TABLE wokker_vendor_reviews.daily_counts_all OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_vendor_reviews.daily_counts_all ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.daily_counts_all FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.daily_counts_all FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.daily_counts_all TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, DELETE ON TABLE wokker_vendor_reviews.daily_counts_all TO wokker_yandex_runtime;
ALTER TABLE wokker_yandex_health.settings OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_health.settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_health.settings FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_health.settings FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_health.settings TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_yandex_health.settings TO wokker_yandex_runtime;
ALTER TABLE wokker_yandex_health.status OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_health.status ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_health.status FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_health.status FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_health.status TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_yandex_health.status TO wokker_yandex_runtime;
ALTER TABLE wokker_yandex_health.attempt OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_health.attempt ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_health.attempt FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_health.attempt FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_health.attempt TO wokker_yandex_runtime USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON TABLE wokker_yandex_health.attempt TO wokker_yandex_runtime;
-- END COMPONENT wokker-yandex-dedicated.sql

-- Remove all temporary ownership transfer privileges before COMMIT.
REVOKE CREATE ON DATABASE postgres FROM wokker_yandex_storage,wokker_yandex_verifier;
REVOKE wokker_yandex_storage,wokker_yandex_verifier FROM postgres GRANTED BY postgres;
DO $$
DECLARE verified boolean;
BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles r WHERE r.rolname IN ('wokker_yandex_runtime','wokker_yandex_storage','wokker_yandex_verifier')
     AND (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication
       OR r.rolcanlogin<>(r.rolname='wokker_yandex_runtime')
       OR has_database_privilege(r.oid,(SELECT oid FROM pg_database WHERE datname=current_database()),'CREATE')
       OR EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR (m.roleid=r.oid AND NOT (m.roleid=r.oid AND m.grantor=10 AND m.admin_option AND NOT m.set_option AND NOT m.inherit_option
      AND EXISTS(SELECT 1 FROM pg_roles creator WHERE creator.oid=m.member AND creator.rolname='postgres'
          AND creator.rolcreaterole AND creator.rolbypassrls AND NOT creator.rolsuper)
      AND EXISTS(SELECT 1 FROM pg_roles bootstrap WHERE bootstrap.oid=m.grantor AND bootstrap.rolsuper))))))
 THEN RAISE EXCEPTION 'Yandex: role drift after ownership transfer'; END IF;
 -- Exact catalog attestation from runtime factory, using explicit role OID;
 -- row_security_active/current_user checks apply on real runtime login separately.
 SELECT q.safe INTO verified FROM (
WITH runtime AS (
 SELECT r.*,d.datdba,d.oid AS database_oid FROM pg_roles r
 JOIN pg_database d ON d.datname=current_database() WHERE r.rolname='wokker_yandex_runtime'
), expected(schema_name,table_name,can_read,can_insert,can_update,can_delete) AS (VALUES
 ('wokker_vendor_reviews','binding',true,true,true,false),
 ('wokker_vendor_reviews','seen',true,true,true,false),
 ('wokker_vendor_reviews','source_status',true,true,true,true),
 ('wokker_vendor_reviews','source_proof_gate',true,true,true,false),
 ('wokker_vendor_reviews','map_cards',true,true,false,true),
 ('wokker_vendor_reviews','daily_snapshot',true,true,true,true),
 ('wokker_vendor_reviews','daily_counts',true,true,false,true),
 ('wokker_yandex_ratings','settings',true,true,true,false),
 ('wokker_yandex_ratings','binding',true,true,true,false),
 ('wokker_yandex_ratings','snapshot',true,true,true,false),
 ('wokker_yandex_ratings','dispatch',true,true,true,false),
 ('wokker_yandex_collector','credential',true,true,true,false),
 ('wokker_yandex_collector','audit',false,true,false,false),
 ('wokker_yandex_collector','alert_proof',true,true,true,false),
 ('wokker_vendor_reviews','daily_snapshot_all',true,true,true,true),
 ('wokker_vendor_reviews','daily_counts_all',true,true,false,true),
 ('wokker_yandex_health','settings',true,true,true,false),
 ('wokker_yandex_health','status',true,true,true,false),
 ('wokker_yandex_health','attempt',true,true,true,false)
), allowed_functions AS (
 SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
 WHERE n.nspname='wokker_yandex_acl' AND p.proname||'('||replace(oidvectortypes(p.proargtypes),' ','')||')' = ANY(ARRAY['owner_active(bigint)','owner_session(bigint,text)','active_points(text[],bigint)','territories()','topic_conflict(bigint,integer)']::text[])
), wanted_schemas(name,owner_name) AS (VALUES
 ('wokker_vendor_reviews','wokker_yandex_storage'),('wokker_yandex_ratings','wokker_yandex_storage'),
 ('wokker_yandex_collector','wokker_yandex_storage'),('wokker_yandex_health','wokker_yandex_storage'),('wokker_yandex_acl','wokker_yandex_verifier')
)
SELECT r.rolname AS role,current_database() AS database,
 (r.rolcanlogin AND NOT r.rolsuper AND NOT r.rolbypassrls
 AND NOT r.rolcreaterole AND NOT r.rolcreatedb AND NOT r.rolreplication
 AND r.datdba<>r.oid AND NOT has_database_privilege(r.oid,r.database_oid,'CREATE')
 AND NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR (m.roleid=r.oid AND NOT (m.roleid=r.oid AND m.grantor=10 AND m.admin_option AND NOT m.set_option AND NOT m.inherit_option
      AND EXISTS(SELECT 1 FROM pg_roles creator WHERE creator.oid=m.member AND creator.rolname='postgres'
          AND creator.rolcreaterole AND creator.rolbypassrls AND NOT creator.rolsuper)
      AND EXISTS(SELECT 1 FROM pg_roles bootstrap WHERE bootstrap.oid=m.grantor AND bootstrap.rolsuper))))
 AND NOT EXISTS(SELECT 1 FROM pg_namespace n WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
   AND (n.nspowner=r.oid OR has_schema_privilege(r.oid,n.oid,'CREATE,USAGE WITH GRANT OPTION')))
 AND NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f','S')
   AND (c.relowner=r.oid OR (
    NOT EXISTS(SELECT 1 FROM expected e WHERE e.schema_name=n.nspname AND e.table_name=c.relname)
    AND NOT (n.nspname='wokker_yandex_collector' AND c.relname='audit_id_seq' AND c.relkind='S')
    -- The managed Supabase pg_stat_statements extension grants PUBLIC SELECT
    -- on exactly these views in an inaccessible schema. No effective access:
    -- require actual extension membership, prohibit schema USAGE/CREATE and
    -- every non-SELECT or grant-option privilege. Never exempt arbitrary ACLs.
    AND NOT (n.nspname='extensions' AND c.relkind='v'
      AND c.relname IN ('pg_stat_statements','pg_stat_statements_info')
      AND EXISTS(SELECT 1 FROM pg_depend dep JOIN pg_extension ext ON ext.oid=dep.refobjid
       WHERE dep.classid='pg_class'::regclass AND dep.objid=c.oid AND dep.objsubid=0
       AND dep.refclassid='pg_extension'::regclass AND dep.refobjsubid=0 AND dep.deptype='e'
       AND ext.extname='pg_stat_statements' AND ext.extnamespace=n.oid)
      AND NOT has_schema_privilege(r.oid,n.oid,'USAGE,CREATE,USAGE WITH GRANT OPTION,CREATE WITH GRANT OPTION')
      AND has_table_privilege(r.oid,c.oid,'SELECT')
      AND NOT has_table_privilege(r.oid,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,SELECT WITH GRANT OPTION')
      AND NOT has_any_column_privilege(r.oid,c.oid,'INSERT,UPDATE,REFERENCES,SELECT WITH GRANT OPTION'))
    AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(r.oid,c.oid,'SELECT,USAGE,UPDATE')
      ELSE (has_table_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
        OR has_any_column_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')) END)))
 AND NOT EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
   WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
   AND (p.proowner=r.oid OR (p.prosecdef AND p.oid NOT IN(SELECT oid FROM allowed_functions WHERE oid IS NOT NULL)
   AND has_schema_privilege(r.oid,n.oid,'USAGE') AND has_function_privilege(r.oid,p.oid,'EXECUTE'))))
 AND (SELECT count(*) FROM wanted_schemas s JOIN pg_namespace n ON n.nspname=s.name
   JOIN pg_roles o ON o.oid=n.nspowner WHERE o.rolname=s.owner_name AND NOT o.rolcanlogin
   AND NOT o.rolsuper AND NOT o.rolbypassrls AND NOT o.rolcreaterole AND NOT o.rolcreatedb AND NOT o.rolreplication
   AND NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=o.oid OR (m.roleid=o.oid AND NOT (m.roleid=o.oid AND m.grantor=10 AND m.admin_option AND NOT m.set_option AND NOT m.inherit_option
      AND EXISTS(SELECT 1 FROM pg_roles creator WHERE creator.oid=m.member AND creator.rolname='postgres'
          AND creator.rolcreaterole AND creator.rolbypassrls AND NOT creator.rolsuper)
      AND EXISTS(SELECT 1 FROM pg_roles bootstrap WHERE bootstrap.oid=m.grantor AND bootstrap.rolsuper))))
   AND has_schema_privilege(r.oid,n.oid,'USAGE')
   AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) x WHERE x.grantee=0)
   AND NOT EXISTS(SELECT 1 FROM pg_roles api WHERE api.rolname IN('anon','authenticated','service_role','authenticator')
          AND has_schema_privilege(api.oid,n.oid,'USAGE')))=5
 AND (SELECT count(*) FROM expected e JOIN pg_namespace n ON n.nspname=e.schema_name
   JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=e.table_name
   WHERE c.relkind IN ('r','p') AND c.relowner=n.nspowner
   AND c.relrowsecurity AND c.relforcerowsecurity
   AND has_table_privilege(r.oid,c.oid,'SELECT')=e.can_read
   AND has_table_privilege(r.oid,c.oid,'INSERT')=e.can_insert
   AND has_table_privilege(r.oid,c.oid,'UPDATE')=e.can_update
   AND has_table_privilege(r.oid,c.oid,'DELETE')=e.can_delete
   AND NOT has_table_privilege(r.oid,c.oid,'TRUNCATE,REFERENCES,TRIGGER,SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION,UPDATE WITH GRANT OPTION,DELETE WITH GRANT OPTION')
   AND NOT has_any_column_privilege(r.oid,c.oid,'REFERENCES,SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION,UPDATE WITH GRANT OPTION')
   AND (e.can_read OR NOT has_any_column_privilege(r.oid,c.oid,'SELECT'))
   AND (e.can_insert OR NOT has_any_column_privilege(r.oid,c.oid,'INSERT'))
   AND (e.can_update OR NOT has_any_column_privilege(r.oid,c.oid,'UPDATE'))
   AND (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid)=1
   AND EXISTS(SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid AND p.polname='scoped_runtime'
     AND p.polcmd='*' AND p.polpermissive AND p.polroles=ARRAY[r.oid]
     AND pg_get_expr(p.polqual,p.polrelid)='true' AND pg_get_expr(p.polwithcheck,p.polrelid)='true')
   AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) x WHERE x.grantee=0)
   AND NOT EXISTS(SELECT 1 FROM pg_attribute a,LATERAL aclexplode(a.attacl) x WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped AND x.grantee=0)
   AND NOT EXISTS(SELECT 1 FROM pg_roles api WHERE api.rolname IN('anon','authenticated','service_role','authenticator')
     AND (has_table_privilege(api.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR
          has_any_column_privilege(api.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))))=19
 AND EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='wokker_yandex_collector' AND c.relname='audit_id_seq' AND c.relkind='S'
   AND c.relowner=n.nspowner AND has_sequence_privilege(r.oid,c.oid,'USAGE')
   AND NOT has_sequence_privilege(r.oid,c.oid,'SELECT,UPDATE,USAGE WITH GRANT OPTION')
   AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('s',c.relowner))) x WHERE x.grantee=0))
 AND (SELECT count(*) FROM allowed_functions a JOIN pg_proc p ON p.oid=a.oid
   JOIN pg_namespace n ON n.oid=p.pronamespace
   WHERE p.prosecdef AND p.proowner=n.nspowner AND p.proconfig=ARRAY['search_path=pg_catalog']
   AND has_function_privilege(r.oid,p.oid,'EXECUTE') AND NOT has_function_privilege(r.oid,p.oid,'EXECUTE WITH GRANT OPTION')
   AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) x WHERE x.grantee=0)
   AND NOT EXISTS(SELECT 1 FROM pg_roles api WHERE api.rolname IN('anon','authenticated','service_role','authenticator')
     AND has_function_privilege(api.oid,p.oid,'EXECUTE')))=5
 AND (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
   WHERE n.nspname='wokker_yandex_acl')=5
 ) AS safe
FROM runtime r
 ) q;
 IF verified IS DISTINCT FROM TRUE THEN RAISE EXCEPTION 'Yandex: dedicated privileges not verified'; END IF;
END $$;
COMMIT;
