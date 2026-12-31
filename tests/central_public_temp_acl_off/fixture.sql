-- SYNTHETIC ONLY: never run in a restored/production database.
\set ON_ERROR_STOP on
DO $guard$
BEGIN
 IF current_database()<>'auth_public_acl_fixture' OR current_user<>'fixture_admin'
 OR current_setting('server_version_num')::integer<>170012 OR inet_server_addr() IS NOT NULL
 OR current_setting('listen_addresses')<>'' THEN RAISE EXCEPTION 'fixture identity HOLD'; END IF;
END $guard$;
CREATE ROLE fixture_acl_legacy LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE fixture_acl_view_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE fixture_acl_login LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE fixture_acl_session LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
-- Simulate actual candidate default PUBLIC TEMP and a known existing consumer.
DO $$ BEGIN
 IF NOT has_database_privilege('fixture_acl_legacy',current_database(),'TEMP')
 OR NOT has_database_privilege('fixture_acl_login',current_database(),'TEMP')
 THEN RAISE EXCEPTION 'fixture requires inherited PUBLIC TEMP'; END IF;
END $$;
-- Synthetic, explicitly reviewed single-DB delta; no schema/function revoke.
GRANT TEMP ON DATABASE auth_public_acl_fixture TO fixture_acl_legacy;
REVOKE TEMP ON DATABASE auth_public_acl_fixture FROM PUBLIC;
-- Explicit role-scoped connection grant in this fixture database. Actual
-- target CONNECT boundary requires a reviewed local pg_hba rule, not this DDL.
REVOKE CONNECT ON DATABASE auth_public_acl_fixture FROM PUBLIC;
GRANT CONNECT ON DATABASE auth_public_acl_fixture TO fixture_acl_legacy,fixture_acl_login,fixture_acl_session;
GRANT USAGE ON SCHEMA public TO PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE TABLE public.users(user_id bigint PRIMARY KEY,login text,position text,
 is_super_admin boolean,is_admin boolean,is_fired boolean,is_blocked boolean,password_hash text,
 unrelated_private_fixture text);
INSERT INTO public.users VALUES
 (99,'owner99','Owner',true,true,false,false,'synthetic-only','never-expose'),
 (98,'other98','Owner',true,true,false,false,'synthetic-only','never-expose'),
 (97,NULL,'Owner',true,true,false,false,'synthetic-only','never-expose');
CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
INSERT INTO public.web_sessions VALUES ('synthetic-old',99,now());
CREATE TABLE public.control_checks(restaurant_key text,version_id bigint,guest_id bigint,
 completed_at timestamptz,guest_evidence_reviewed_at timestamptz,
 guest_evidence_reviewed_revision bigint,guest_evidence_revision bigint);
CREATE TABLE public.control_email_settings(id int,enabled bool,resubmit bool,rules jsonb);
CREATE TABLE public.restaurants(key text,name text,force_status text,territory_manager_id bigint);
CREATE TABLE public.control_template_versions(id bigint,definition jsonb);
INSERT INTO public.control_email_settings VALUES(1,true,true,'[{"email":"fixture@example.invalid","category":"all","scope":"all"}]');
INSERT INTO public.restaurants VALUES('own','Own','open',99);
INSERT INTO public.control_template_versions VALUES(1,'{"category":"checklist"}');
-- Ordinary PUBLIC invoker routines below are the exact definitions from
-- database/030_control_email.sql, 024_control_guest_report_review.sql,
-- 064_mobile_medbook_grants.sql and 066_mobile_medbook_flagged_specialist.sql.
CREATE OR REPLACE FUNCTION control_email_recipients(c control_checks, again BOOLEAN)
RETURNS TABLE(recipient TEXT) LANGUAGE sql STABLE AS $$
 SELECT DISTINCT rule->>'email'
 FROM control_email_settings s
 JOIN restaurants r ON r.key=($1).restaurant_key
 JOIN control_template_versions v ON v.id=($1).version_id
 CROSS JOIN LATERAL jsonb_array_elements(s.rules) rule
 WHERE s.id=1 AND s.enabled AND (NOT $2 OR s.resubmit)
 AND COALESCE(r.force_status,'open') <> 'closed'
 AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
 AND (rule->>'category'='all' OR rule->>'category'=COALESCE(v.definition->>'category','checklist'))
 AND (rule->>'scope'='all' OR (rule->>'scope'='restaurant' AND rule->>'restaurant_key'=r.key)
      OR (rule->>'scope'='territory' AND rule->>'manager_id'=r.territory_manager_id::text))
 AND rule->>'email' IS NOT NULL
$$;
CREATE OR REPLACE FUNCTION control_guest_evidence_public(c control_checks)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT (($1).guest_id IS NULL AND NOT EXISTS (
   SELECT 1 FROM control_template_versions v WHERE v.id=($1).version_id
   AND v.definition->>'category'='mystery_guest'
 )) OR (($1).completed_at IS NOT NULL AND ($1).guest_evidence_reviewed_at IS NOT NULL
       AND ($1).guest_evidence_reviewed_revision IS NOT DISTINCT FROM ($1).guest_evidence_revision);
$$;
CREATE OR REPLACE FUNCTION wokker_specialist_position(value TEXT) RETURNS BOOLEAN
LANGUAGE sql IMMUTABLE AS $$
    SELECT lower(btrim(regexp_replace(coalesce(value,''), '\s+', ' ', 'g'))) = 'специалист по стандартам'
$$;
CREATE OR REPLACE FUNCTION wokker_medbook_flagged_policy_v1() RETURNS BOOLEAN
LANGUAGE sql IMMUTABLE AS $$ SELECT true $$;
CREATE OR REPLACE FUNCTION wokker_medbook_grant_position_lock() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(764250964);
    RETURN NULL;
END $$;

-- Remaining trigger-only exact definitions, never invoked in this fixture.
CREATE OR REPLACE FUNCTION control_clear_completed_private_drafts() RETURNS trigger
LANGUAGE plpgsql AS $clear_drafts$
BEGIN
 IF OLD.completed_at IS NULL AND NEW.completed_at IS NOT NULL THEN
  DELETE FROM control_check_drafts WHERE check_id=NEW.id;
 END IF;
 RETURN NEW;
END;
$clear_drafts$;

CREATE OR REPLACE FUNCTION control_enqueue_email_on_completion()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.completed_at IS NULL AND NEW.completed_at IS NOT NULL AND NEW.report_state='active' THEN
  PERFORM id FROM control_email_settings WHERE id=1 FOR SHARE;
  INSERT INTO control_email_outbox(check_id,report_revision,recipient,resubmitted)
  SELECT NEW.id,NEW.report_revision,r.recipient,OLD.report_state='rework'
  FROM control_email_recipients(NEW,OLD.report_state='rework') r
  ON CONFLICT(check_id,report_revision,recipient) DO NOTHING;
 END IF;
 RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION control_guest_evidence_check_revision()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (NEW.answers,NEW.guest_id,NEW.version_id,NEW.completed_at) IS DISTINCT FROM
    (OLD.answers,OLD.guest_id,OLD.version_id,OLD.completed_at) THEN
   NEW.guest_evidence_revision := OLD.guest_evidence_revision+1;
 END IF;
 RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION control_guest_evidence_history_revision()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE check_key BIGINT;
BEGIN
 IF TG_OP='UPDATE' THEN
   IF (NEW.task_id,NEW.details->>'comment') IS NOT DISTINCT FROM
      (OLD.task_id,OLD.details->>'comment') THEN RETURN NEW; END IF;
 ELSE
   IF COALESCE(NEW.details->>'comment','')='' THEN RETURN NEW; END IF;
 END IF;
 SELECT check_id INTO check_key FROM control_tasks WHERE id=NEW.task_id;
 UPDATE control_checks SET guest_evidence_revision=guest_evidence_revision+1 WHERE id=check_key;
 RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION control_guest_evidence_photo_revision()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE check_key BIGINT;
BEGIN
 IF TG_TABLE_NAME='control_check_photos' THEN
   check_key := NEW.check_id;
 ELSE
   SELECT check_id INTO check_key FROM control_tasks WHERE id=NEW.task_id;
 END IF;
 UPDATE control_checks SET guest_evidence_revision=guest_evidence_revision+1 WHERE id=check_key;
 RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION control_remember_guest_identity() RETURNS trigger
LANGUAGE plpgsql AS $guest$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        IF lower(btrim(COALESCE(OLD.position,'')))='тайный гость' THEN
            INSERT INTO control_guest_identity_history VALUES
            (OLD.user_id,COALESCE(OLD.full_name,''),COALESCE(OLD.login,''))
            ON CONFLICT DO NOTHING;
        END IF;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        IF lower(btrim(COALESCE(NEW.position,'')))='тайный гость' THEN
            INSERT INTO control_guest_identity_history VALUES
            (NEW.user_id,COALESCE(NEW.full_name,''),COALESCE(NEW.login,''))
            ON CONFLICT DO NOTHING;
        END IF;
    END IF;
    RETURN NULL;
END;
$guest$;

CREATE OR REPLACE FUNCTION control_revoke_sessions_on_user_change() RETURNS trigger
LANGUAGE plpgsql AS $control_revoke$
BEGIN
    IF OLD.password_hash IS DISTINCT FROM NEW.password_hash
       OR OLD.login IS DISTINCT FROM NEW.login
       OR OLD.position IS DISTINCT FROM NEW.position
       OR OLD.restaurant_key IS DISTINCT FROM NEW.restaurant_key
       OR OLD.is_admin IS DISTINCT FROM NEW.is_admin
       OR OLD.is_super_admin IS DISTINCT FROM NEW.is_super_admin
       OR OLD.is_fired IS DISTINCT FROM NEW.is_fired
       OR to_jsonb(OLD.permissions) IS DISTINCT FROM to_jsonb(NEW.permissions) THEN
        DELETE FROM control_sessions WHERE user_id=NEW.user_id;
    END IF;
    RETURN NEW;
END;
$control_revoke$;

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
              AND a.status IN ('pending','approved')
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

CREATE OR REPLACE FUNCTION log_timesheet_cell_edit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    actor TEXT := nullif(current_setting('wokker.timesheet_edit_actor', true), '');
    before_edit JSONB;
    after_edit JSONB;
    home TEXT;
BEGIN
    IF actor IS NULL THEN
        RETURN NULL;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        before_edit := jsonb_build_object('hours',OLD.hours,'status',OLD.status,
            'restaurant',OLD.restaurant_key,'start',OLD.start_time,'end',OLD.end_time);
    END IF;
    IF TG_OP <> 'DELETE' THEN
        after_edit := jsonb_build_object('hours',NEW.hours,'status',NEW.status,
            'restaurant',NEW.restaurant_key,'start',NEW.start_time,'end',NEW.end_time);
    END IF;
    IF before_edit IS NOT DISTINCT FROM after_edit THEN
        RETURN NULL;
    END IF;
    SELECT restaurant_key INTO home FROM users WHERE user_id=COALESCE(NEW.user_id,OLD.user_id);
    INSERT INTO timesheet_cell_edits
        (user_id,work_date,old_restaurant,new_restaurant,actor_id,actor_name,reason,before_cell,after_cell)
    SELECT COALESCE(NEW.user_id,OLD.user_id), COALESCE(NEW.work_date,OLD.work_date),
        CASE WHEN before_edit IS NOT NULL THEN COALESCE(OLD.restaurant_key,home) END,
        CASE WHEN after_edit IS NOT NULL THEN COALESCE(NEW.restaurant_key,home) END,
        actor::bigint, COALESCE(u.full_name,actor), nullif(current_setting('wokker.timesheet_edit_reason', true),''),
        before_edit,after_edit
    FROM users u WHERE u.user_id=actor::bigint;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION wokker_medbook_grant_employee_change() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    grant_key CONSTANT TEXT := 'mobile_medbooks_network';
    flagged_key CONSTANT TEXT := 'mobile_medbooks_network_flagged';
    changed BOOLEAN;
    flagged_changed BOOLEAN;
BEGIN
    changed := (OLD.position,OLD.is_admin,OLD.is_super_admin,OLD.is_fired,OLD.login)
        IS DISTINCT FROM (NEW.position,NEW.is_admin,NEW.is_super_admin,NEW.is_fired,NEW.login);
    IF changed AND coalesce(OLD.permissions ? grant_key,FALSE) THEN
        NEW.permissions := coalesce(NEW.permissions,'{}'::jsonb) - grant_key;
        IF OLD.permissions->grant_key = 'true'::jsonb THEN
            INSERT INTO mobile_medbook_grant_audit(target_user_id,action) VALUES (OLD.user_id,'employee_changed');
        END IF;
    END IF;
    flagged_changed := changed OR (coalesce(OLD.permissions->'admin_access' = 'true'::jsonb,false)
        IS DISTINCT FROM coalesce(NEW.permissions->'admin_access' = 'true'::jsonb,false));
    IF flagged_changed AND coalesce(OLD.permissions ? flagged_key,FALSE) THEN
        NEW.permissions := coalesce(NEW.permissions,'{}'::jsonb) - flagged_key;
        IF OLD.permissions->flagged_key = 'true'::jsonb THEN
            INSERT INTO mobile_medbook_grant_audit(target_user_id,action) VALUES (OLD.user_id,'employee_changed');
        END IF;
    END IF;
    NEW.mobile_medbook_grant_revision := OLD.mobile_medbook_grant_revision;
    IF changed OR OLD.permissions->grant_key IS DISTINCT FROM NEW.permissions->grant_key
       OR OLD.permissions->flagged_key IS DISTINCT FROM NEW.permissions->flagged_key THEN
        NEW.mobile_medbook_grant_revision := OLD.mobile_medbook_grant_revision + 1;
    END IF;
    RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION wokker_medbook_grant_position_change() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    relevant BOOLEAN;
BEGIN
    IF TG_OP='UPDATE' THEN
        relevant := (OLD.name,OLD.is_archived) IS DISTINCT FROM (NEW.name,NEW.is_archived)
            AND (wokker_specialist_position(OLD.name) OR wokker_specialist_position(NEW.name));
    ELSIF TG_OP='DELETE' THEN
        relevant := wokker_specialist_position(OLD.name);
    ELSE
        relevant := wokker_specialist_position(NEW.name);
    END IF;
    IF relevant THEN
        WITH revoked AS (
            UPDATE users SET permissions=permissions - 'mobile_medbooks_network' - 'mobile_medbooks_network_flagged'
            WHERE wokker_specialist_position(position)
              AND (permissions->'mobile_medbooks_network'='true'::jsonb
                   OR permissions->'mobile_medbooks_network_flagged'='true'::jsonb)
            RETURNING user_id
        )
        INSERT INTO mobile_medbook_grant_audit(target_user_id,action)
        SELECT user_id,'position_changed' FROM revoked;
    END IF;
    RETURN NULL;
END $$;

-- Do not revoke PUBLIC EXECUTE or rewrite source functions. Existing
-- routines remain invoker; auth roles have no underlying app table grants.
GRANT USAGE ON SCHEMA public TO fixture_acl_view_owner;
GRANT SELECT(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,password_hash),
 UPDATE(user_id) ON public.users TO fixture_acl_view_owner;
CREATE SCHEMA central_pilot AUTHORIZATION fixture_acl_view_owner;
SET ROLE fixture_acl_view_owner;
CREATE VIEW central_pilot.auth_owner WITH (security_barrier=true) AS
 SELECT user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,password_hash,false AS lock_sentinel
 FROM public.users WHERE user_id=99 AND login IS NOT NULL AND btrim(login)<>''
 AND lower(login)=lower('owner99') AND is_super_admin IS TRUE AND is_admin IS NOT NULL
 AND is_fired IS FALSE AND is_blocked IS FALSE AND position IS NOT NULL
 AND lower(btrim(position))<>'тайный гость';
CREATE VIEW central_pilot.session_owner WITH (security_barrier=true) AS
 SELECT user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked
 FROM public.users WHERE user_id=99 AND login IS NOT NULL AND btrim(login)<>''
 AND lower(login)=lower('owner99') AND is_super_admin IS TRUE AND is_admin IS NOT NULL
 AND is_fired IS FALSE AND is_blocked IS FALSE AND position IS NOT NULL
 AND lower(btrim(position))<>'тайный гость';
CREATE TABLE central_pilot.web_sessions(token text PRIMARY KEY CHECK(token ~ '^[0-9a-f]{64}$'),
 user_id bigint NOT NULL CHECK(user_id=99),last_used_at timestamptz NOT NULL);
GRANT USAGE ON SCHEMA central_pilot TO fixture_acl_login,fixture_acl_session;
GRANT SELECT ON central_pilot.auth_owner TO fixture_acl_login;
GRANT UPDATE(lock_sentinel) ON central_pilot.auth_owner TO fixture_acl_login;
GRANT SELECT ON central_pilot.session_owner TO fixture_acl_session;
GRANT SELECT(token,user_id,last_used_at),INSERT(token,user_id,last_used_at),DELETE ON central_pilot.web_sessions TO fixture_acl_login;
GRANT SELECT(token,user_id,last_used_at),UPDATE(last_used_at),DELETE ON central_pilot.web_sessions TO fixture_acl_session;
RESET ROLE;
ALTER ROLE fixture_acl_login IN DATABASE auth_public_acl_fixture SET search_path TO pg_catalog,public,pg_temp;
ALTER ROLE fixture_acl_session IN DATABASE auth_public_acl_fixture SET search_path TO pg_catalog,public,pg_temp;
