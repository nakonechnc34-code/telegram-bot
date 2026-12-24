-- MANUAL OPERATOR ONLY, fresh #577 schemas after backup/restore and role verification.
-- No data writes, no role creation/passwords, no startup migration or production execution.
-- Pre-provision three dedicated roles via approved operator. Never reuse main DATABASE_URL.
BEGIN;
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
COMMIT;
