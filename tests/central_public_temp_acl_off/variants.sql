-- SYNTHETIC ONLY: canonical hashes of two exact source variants.
\set ON_ERROR_STOP on
DO $guard$
BEGIN
 IF current_database()<>'auth_public_acl_fixture' OR current_user<>'fixture_admin'
 OR current_setting('server_version_num')::integer<>170012 OR inet_server_addr() IS NOT NULL
 OR current_setting('listen_addresses')<>'' THEN RAISE EXCEPTION 'fixture identity HOLD'; END IF;
END $guard$;
-- Historical source d729db52a3b5c2379b321011826c5ec494f51b15, database/024_control_guest_report_review.sql.
-- Definition fingerprint only, never invoke this historical SQL variant.
BEGIN;
SET LOCAL check_function_bodies=off;
CREATE OR REPLACE FUNCTION control_guest_evidence_public(c control_checks)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT (c.guest_id IS NULL AND NOT EXISTS (
   SELECT 1 FROM control_template_versions v WHERE v.id=c.version_id
   AND v.definition->>'category'='mystery_guest'
 )) OR (c.completed_at IS NOT NULL AND c.guest_evidence_reviewed_at IS NOT NULL
       AND c.guest_evidence_reviewed_revision IS NOT DISTINCT FROM c.guest_evidence_revision);
$$;
COMMIT;
-- Exact old deployed SHA 65f2deff806eac5ce31913ce66597437baf08af8,
-- database/024_timesheet_tu_approval.sql supersedes 009.
CREATE OR REPLACE FUNCTION guard_timesheet_approval_edit() RETURNS trigger AS $$
DECLARE
    item RECORD;
    effective_key TEXT;
BEGIN
    PERFORM pg_advisory_xact_lock(814726, 2);
    FOR item IN SELECT * FROM jsonb_to_recordset(
        CASE TG_OP WHEN 'INSERT' THEN jsonb_build_array(to_jsonb(NEW))
                   WHEN 'DELETE' THEN jsonb_build_array(to_jsonb(OLD))
                   ELSE jsonb_build_array(to_jsonb(OLD),to_jsonb(NEW)) END
        ) AS x(user_id BIGINT, work_date DATE, restaurant_key TEXT)
    LOOP
        SELECT COALESCE(item.restaurant_key,u.restaurant_key) INTO effective_key
        FROM users u WHERE u.user_id=item.user_id;
        IF EXISTS (
            SELECT 1 FROM timesheet_approvals a
            WHERE a.month_start=date_trunc('month',item.work_date)::date
              AND a.status IN ('tu_approved','pending','approved')
              AND (a.restaurant_key=effective_key OR EXISTS (
                SELECT 1 FROM attendance_import_days d
                WHERE d.user_id=item.user_id AND d.work_date=item.work_date
                  AND d.restaurant_key=a.restaurant_key
              ) OR EXISTS (
                SELECT 1 FROM timesheet_records t JOIN users u ON u.user_id=t.user_id
                WHERE t.user_id=item.user_id AND t.work_date=item.work_date
                  AND COALESCE(t.restaurant_key,u.restaurant_key)=a.restaurant_key
              ))
        ) THEN
            RAISE EXCEPTION 'Timesheet is locked for approval' USING ERRCODE='23514';
        END IF;
    END LOOP;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
SET search_path=pg_catalog;
SELECT 'SOURCE_VARIANT_SHA256|'||p.proname||'|'||
 encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')||'|'||
 encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
 WHERE n.nspname='public' AND p.proname IN ('control_guest_evidence_public','guard_timesheet_approval_edit')
 ORDER BY p.proname COLLATE "C";
