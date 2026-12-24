-- Manual, after the position stage, Android News/Schedule and iOS News scripts.
-- Run as the trusted owner of these tables. No worker gets direct table access.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=pg_catalog;
SELECT pg_advisory_xact_lock(681327401,74110393);

-- Run the exact same file again without recreating identities, windows or grants.
-- Only an exact paused #546 or #558 predecessor is eligible for the explicit upgrade.
DO $install$
DECLARE
    schema_sql constant text := $ddl$
CREATE SCHEMA wokker_work;
REVOKE ALL ON SCHEMA wokker_work FROM PUBLIC;
CREATE TABLE wokker_work.installation (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    fingerprint bytea NOT NULL,
    paused boolean NOT NULL DEFAULT false,
    reserved text[] NOT NULL DEFAULT '{}',
    android_uid bigint CHECK (android_uid > 0),
    android_binding uuid,
    android_identity bytea,
    CHECK (num_nonnulls(android_uid,android_binding,android_identity) IN (0,3))
);

-- A News subscription never implies consent to shift notifications.
CREATE TABLE wokker_work.schedule_subscriptions (
    LIKE wokker_ios_news.subscriptions INCLUDING DEFAULTS INCLUDING CONSTRAINTS INCLUDING INDEXES,
    FOREIGN KEY (session_key) REFERENCES public.web_sessions(token) ON DELETE CASCADE
);
ALTER TABLE wokker_work.schedule_subscriptions ENABLE ROW LEVEL SECURITY;
-- Non-secret consent generations bind an event to the exact original device.
ALTER TABLE wokker_work.schedule_subscriptions ADD COLUMN binding uuid NOT NULL DEFAULT gen_random_uuid();
ALTER TABLE wokker_ios_news.subscriptions ADD COLUMN binding uuid NOT NULL DEFAULT gen_random_uuid();
ALTER TABLE public.wokker_native_push_devices ADD COLUMN binding uuid NOT NULL DEFAULT gen_random_uuid();

CREATE FUNCTION wokker_work.rotate_binding() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF TG_TABLE_SCHEMA='public' THEN
        IF (OLD.work_consent,OLD.provider_token,OLD.session_key) IS DISTINCT FROM
           (NEW.work_consent,NEW.provider_token,NEW.session_key) THEN
            NEW.binding := gen_random_uuid();
        END IF;
    ELSIF (OLD.endpoint,OLD.p256dh,OLD.auth,OLD.session_key) IS DISTINCT FROM
          (NEW.endpoint,NEW.p256dh,NEW.auth,NEW.session_key) THEN
        NEW.binding := gen_random_uuid();
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER work_binding BEFORE UPDATE ON public.wokker_native_push_devices
    FOR EACH ROW EXECUTE FUNCTION wokker_work.rotate_binding();
CREATE TRIGGER work_binding BEFORE UPDATE ON wokker_ios_news.subscriptions
    FOR EACH ROW EXECUTE FUNCTION wokker_work.rotate_binding();
CREATE TRIGGER work_binding BEFORE UPDATE ON wokker_work.schedule_subscriptions
    FOR EACH ROW EXECUTE FUNCTION wokker_work.rotate_binding();

CREATE UNIQUE INDEX work_android_binding ON public.wokker_native_push_devices(binding);
CREATE UNIQUE INDEX work_news_binding ON wokker_ios_news.subscriptions(binding);
CREATE UNIQUE INDEX work_shift_binding ON wokker_work.schedule_subscriptions(binding);

-- Empty on installation. Replacing a window invalidates work from the old generation.
CREATE TABLE wokker_work.rollout (
    channel text NOT NULL CHECK (channel IN ('android','ios')),
    kind text NOT NULL CHECK (kind IN ('news.published','schedule.published')),
    epoch uuid UNIQUE NOT NULL DEFAULT gen_random_uuid(),
    starts_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ends_at timestamptz NOT NULL,
    pilot_login text,
    CHECK (ends_at>starts_at AND ends_at<=starts_at+interval '7 days'),
    CHECK ((channel='android' AND pilot_login IS NULL) OR
           (channel='ios' AND pilot_login IS NOT NULL AND pilot_login COLLATE "C" ~ '^[a-z0-9][a-z0-9._-]{0,63}$')),
    PRIMARY KEY (channel,kind)
);
CREATE TABLE wokker_work.targets (
    event_id bigint REFERENCES public.wokker_notification_outbox(id) ON DELETE CASCADE,
    uid bigint NOT NULL, channel text NOT NULL, kind text NOT NULL,
    epoch uuid NOT NULL, binding uuid NOT NULL, identity_key bytea NOT NULL,
    position_key text NOT NULL, work_date date, revision int, news_id int,
    handle uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN
        ('pending','suppressed','sending','accepted','rejected','uncertain')),
    expires_at timestamptz NOT NULL, lease_until timestamptz,
    PRIMARY KEY(event_id,uid,channel)
);
CREATE INDEX work_pending ON wokker_work.targets(channel,kind,event_id,uid) WHERE state='pending';
CREATE INDEX work_publication ON wokker_work.targets(work_date,revision) WHERE state='pending';
CREATE INDEX work_leases ON wokker_work.targets(lease_until) WHERE state='sending';
ALTER TABLE wokker_work.targets ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_work.rollout ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_work.installation ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_work.installation FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_work.targets FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_work.rollout FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_work.schedule_subscriptions FORCE ROW LEVEL SECURITY;
CREATE POLICY installer ON wokker_work.installation TO CURRENT_USER USING (true) WITH CHECK (true);
CREATE POLICY installer ON wokker_work.targets TO CURRENT_USER USING (true) WITH CHECK (true);
CREATE POLICY installer ON wokker_work.rollout TO CURRENT_USER USING (true) WITH CHECK (true);
CREATE POLICY installer ON wokker_work.schedule_subscriptions TO CURRENT_USER USING (true) WITH CHECK (true);

CREATE FUNCTION wokker_work.identity_key(u public.users) RETURNS bytea
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
    SELECT sha256(convert_to(jsonb_build_array(u.login,u.position,u.restaurant_key,
                u.is_super_admin,u.office_employee)::text,'UTF8'))
$$;

-- Operator-only selection. Both Android topics share the same immutable
-- employee, employment snapshot and consent generation. Never write consent.
CREATE FUNCTION wokker_work.select_android_pilot(employee bigint, expected_login text)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE
    account public.users%ROWTYPE;
    devices uuid[];
BEGIN
    PERFORM FROM wokker_work.installation WHERE singleton AND android_uid IS NULL FOR UPDATE;
    IF NOT FOUND OR employee IS NULL OR employee<=0 OR expected_login IS NULL
       OR btrim(expected_login)='' OR btrim(expected_login)<>expected_login
       OR EXISTS (SELECT FROM wokker_work.rollout WHERE channel='android')
       OR EXISTS (SELECT FROM public.wokker_notification_deliveries d
                  JOIN public.wokker_notification_outbox o ON d.outbox_id=o.id
                  WHERE o.kind IN ('schedule.published','news.published') AND d.state IN ('ready','leased','sending'))
    THEN RAISE EXCEPTION 'Android selection unavailable'; END IF;

    SELECT * INTO account FROM public.users u
    WHERE u.user_id=employee AND u.login COLLATE "C"=expected_login AND NOT u.is_fired
      AND (wokker_push_policy.news_position_key(u.position) IS NOT NULL
           OR wokker_push_schedule.position_key(u.position) IS NOT NULL)
      AND NOT EXISTS (SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
    FOR SHARE;
    IF NOT FOUND OR (SELECT count(*) FROM public.users WHERE lower(login)=lower(expected_login))<>1
    THEN RAISE EXCEPTION 'Android selection unavailable'; END IF;

    SELECT array_agg(binding) INTO devices FROM (
        SELECT w.binding FROM public.web_sessions s
        JOIN public.wokker_native_push_devices w ON w.session_key=s.token
        WHERE s.user_id=employee AND w.work_consent AND w.installed>=12
          AND s.last_used_at>clock_timestamp()-interval '30 days' AND w.expires_at>clock_timestamp()
        ORDER BY s.token LIMIT 2 FOR SHARE OF s,w
    ) active;
    IF cardinality(devices) IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'Android selection unavailable';
    END IF;
    -- Reserve both feeds even if only one window is requested. Stopping a
    -- pilot or expiring a window must never restore legacy mass delivery.
    UPDATE wokker_work.installation SET android_uid=employee, android_binding=devices[1],
        android_identity=wokker_work.identity_key(account),
        reserved=ARRAY(SELECT DISTINCT x FROM unnest(reserved ||
            ARRAY['android/news.published','android/schedule.published']) x ORDER BY x)
    WHERE singleton;
END $$;

CREATE FUNCTION wokker_work.clear_android_pilot(employee bigint)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    PERFORM FROM wokker_work.installation WHERE singleton AND android_uid=employee FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Android selection mismatch'; END IF;
    -- Let the existing result trigger close expired attempts. Do not lose
    -- their unique claims or switch recipients during a live provider call.
    UPDATE public.wokker_notification_deliveries d SET state='uncertain',lease_until=NULL
      FROM wokker_work.targets t WHERE t.channel='android' AND t.state='sending'
      AND (d.outbox_id,d.user_id)=(t.event_id,t.uid)
      AND d.state='sending' AND d.lease_until<=clock_timestamp();
    IF EXISTS (SELECT FROM wokker_work.targets WHERE channel='android' AND state='sending')
    THEN RAISE EXCEPTION 'Drain active Android attempts before changing the pilot'; END IF;
    DELETE FROM wokker_work.rollout WHERE channel='android';
    UPDATE wokker_work.targets SET state='suppressed' WHERE channel='android' AND state='pending';
    UPDATE wokker_work.installation SET android_uid=NULL,android_binding=NULL,android_identity=NULL
    WHERE singleton;
END $$;

-- Compare the employee's published work only. Draft revisions, row order and
-- other employees' edits must not generate another notification.
CREATE FUNCTION wokker_work.shifts(items jsonb, uid bigint) RETURNS jsonb
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
    SELECT coalesce(jsonb_agg(s ORDER BY s),'[]'::jsonb) FROM (
        SELECT jsonb_build_array(x->'role_id',x->'start',x->'end',x->'assignment_home',
                                 coalesce(x->'breaks','[]'::jsonb)) s
        FROM jsonb_array_elements(items) x WHERE x->'employee_id'=to_jsonb(uid)
    ) q
$$;

$ddl$;
    cancellation_sql constant text := $ddl$
-- Off for all existing and new windows unless the operator chooses a cutoff.
ALTER TABLE wokker_work.rollout ADD COLUMN cancellations_from timestamptz
    CHECK (cancellations_from IS NULL OR (kind='schedule.published'
        AND cancellations_from>=starts_at AND cancellations_from<ends_at));
-- The event ID points to the first empty publication. Only its immediate
-- predecessor can establish ownership. No historical shift data is copied.
ALTER TABLE wokker_work.targets ADD COLUMN cancelled_from integer
    CHECK (cancelled_from IS NULL OR (kind='schedule.published' AND revision IS NOT NULL
           AND cancelled_from<revision));
$ddl$;
    release_sql constant text := $ddl$
-- Point-capable bindings are deliberately disabled until operator activation.
ALTER TABLE wokker_work.installation ADD COLUMN v7_points boolean NOT NULL DEFAULT false,
    ADD COLUMN v7_android_version integer CHECK (v7_android_version>18 AND v7_android_version<=2100000000),
    ADD CHECK (NOT v7_points OR v7_android_version IS NOT NULL);
ALTER TABLE public.wokker_native_push_devices ADD COLUMN point_v7 boolean NOT NULL DEFAULT false;
ALTER TABLE wokker_work.schedule_subscriptions ADD COLUMN point_v7 boolean NOT NULL DEFAULT false;
ALTER TABLE wokker_work.targets ADD COLUMN point_v7 boolean NOT NULL DEFAULT false;
CREATE OR REPLACE FUNCTION wokker_work.rotate_binding() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF TG_TABLE_SCHEMA='public' THEN
        IF (OLD.work_consent,OLD.provider_token,OLD.session_key,OLD.point_v7) IS DISTINCT FROM
           (NEW.work_consent,NEW.provider_token,NEW.session_key,NEW.point_v7)
           OR ((OLD.point_v7 OR NEW.point_v7) AND OLD.installed<>NEW.installed) THEN
            NEW.binding := gen_random_uuid();
        END IF;
    ELSIF (OLD.endpoint,OLD.p256dh,OLD.auth,OLD.session_key) IS DISTINCT FROM
          (NEW.endpoint,NEW.p256dh,NEW.auth,NEW.session_key)
          OR (to_jsonb(OLD)->'point_v7') IS DISTINCT FROM (to_jsonb(NEW)->'point_v7') THEN
        NEW.binding := gen_random_uuid();
    END IF;
    RETURN NEW;
END $$;
CREATE FUNCTION wokker_work.v7_allowed(ch text, installed integer, point_cap boolean)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
    SELECT coalesce(point_cap IS TRUE AND current_setting('wokker_work.v7_points',true)='on'
      AND EXISTS (SELECT FROM wokker_work.installation i WHERE i.singleton AND i.v7_points
          AND current_setting('wokker_work.v7_version',true)=i.v7_android_version::text
          AND (ch='ios' OR (ch='android' AND installed=i.v7_android_version))),false)
$$;
CREATE FUNCTION wokker_work.v7_assignments(items jsonb, u public.users, point text)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
    SELECT NOT u.is_fired AND NOT u.is_super_admin AND NOT u.office_employee
      AND EXISTS (SELECT FROM public.restaurants r WHERE r.key=u.restaurant_key
          AND wokker_push_schedule.normal_title(r.key) NOT IN ('','office','офис')
          AND wokker_push_schedule.normal_title(r.name) NOT IN ('','office','офис')
          AND wokker_push_schedule.normal_title(coalesce(r.force_status,'')) IN ('','open'))
      AND EXISTS (SELECT FROM public.restaurants r WHERE r.key=point
          AND wokker_push_schedule.normal_title(r.key) NOT IN ('','office','офис')
          AND wokker_push_schedule.normal_title(r.name) NOT IN ('','office','офис')
          AND wokker_push_schedule.normal_title(coalesce(r.force_status,'')) IN ('','open'))
      AND (SELECT count(*) FROM public.positions p WHERE NOT p.is_archived
              AND wokker_push_schedule.normal_title(p.name)=wokker_push_schedule.normal_title(u.position))=1
      AND (SELECT count(*) FROM jsonb_array_elements(items) x WHERE x->'employee_id'=to_jsonb(u.user_id)) BETWEEN 1 AND 16
      AND NOT EXISTS (
          SELECT FROM jsonb_array_elements(items) x
          WHERE x->'employee_id'=to_jsonb(u.user_id) AND NOT EXISTS (
              SELECT FROM public.positions p WHERE NOT p.is_archived
                AND x->'role_id'=to_jsonb(p.id)
                AND wokker_push_schedule.normal_title(p.name) NOT IN ('','тайный гость','специалист по стандартам')
                AND ((x?'assignment_home' AND x->>'assignment_home'=u.restaurant_key)
                     OR (NOT x?'assignment_home' AND point=u.restaurant_key
                         AND wokker_push_schedule.normal_title(p.name)=wokker_push_schedule.normal_title(u.position)))
                AND CASE WHEN jsonb_typeof(x->'start')='number' AND jsonb_typeof(x->'end')='number'
                    AND x->>'start' ~ '^(0|[1-9][0-9]{0,3})$' AND x->>'end' ~ '^[1-9][0-9]{0,3}$'
                    THEN (x->>'start')::int<(x->>'end')::int AND (x->>'end')::int<=1440 ELSE false END))
$$;

REVOKE ALL ON FUNCTION wokker_work.v7_allowed(text,integer,boolean),wokker_work.v7_assignments(jsonb,public.users,text) FROM PUBLIC;
-- A staff window can only be opened explicitly. A missing pilot selector
-- never promotes an existing installation. Both the writer and worker opt in.
ALTER TABLE wokker_work.rollout
    ADD COLUMN staff boolean NOT NULL DEFAULT false,
    DROP CONSTRAINT rollout_check, DROP CONSTRAINT rollout_check1,
    ADD CONSTRAINT work_window CHECK (ends_at>starts_at AND
        (staff OR ends_at<=starts_at+interval '7 days')),
    ADD CONSTRAINT work_login CHECK (
        ((channel='android' OR staff) AND pilot_login IS NULL) OR
        (channel='ios' AND NOT staff AND pilot_login IS NOT NULL AND
          pilot_login COLLATE "C" ~ '^[a-z0-9][a-z0-9._-]{0,63}$'));
ALTER TABLE wokker_work.targets ADD COLUMN staff boolean NOT NULL DEFAULT false;
-- A deleted/expired window must never return that feed to a previous binary.
-- Record the cutover atomically with the first explicitly authorized window.
CREATE OR REPLACE FUNCTION wokker_work.reserve() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE feed text := NEW.channel||'/'||NEW.kind;
BEGIN
    PERFORM FROM wokker_work.installation WHERE singleton FOR UPDATE;
    IF NOT FOUND OR EXISTS (SELECT FROM wokker_work.rollout WHERE staff<>NEW.staff) THEN
        RAISE EXCEPTION 'Cannot mix staff and pilot windows';
    END IF;
    IF NEW.staff THEN
        IF TG_OP<>'INSERT' OR NEW.starts_at<=transaction_timestamp()
           OR EXISTS (SELECT FROM wokker_work.installation WHERE android_uid IS NOT NULL)
           OR EXISTS (SELECT FROM wokker_work.targets WHERE state IN ('pending','sending'))
           OR EXISTS (SELECT FROM public.wokker_notification_deliveries d
              JOIN public.wokker_notification_outbox o ON o.id=d.outbox_id
              WHERE o.kind IN ('news.published','schedule.published') AND d.state IN ('ready','leased','sending'))
        THEN RAISE EXCEPTION 'Staff activation requires a fresh cutoff and drained workers'; END IF;
    ELSIF TG_OP='UPDATE' AND OLD.staff THEN
        RAISE EXCEPTION 'Close staff windows before switching modes';
    ELSIF NEW.channel='android' THEN
        PERFORM FROM wokker_work.installation WHERE singleton AND android_uid IS NOT NULL FOR SHARE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Select one Android pilot before opening a window'; END IF;
    END IF;
    UPDATE wokker_work.installation SET reserved=array_append(reserved,feed)
    WHERE singleton AND NOT feed=ANY(reserved);
    IF NOT EXISTS (SELECT FROM wokker_work.installation WHERE singleton AND feed=ANY(reserved))
    THEN RAISE EXCEPTION 'Missing installation'; END IF;
    RETURN NULL;
END $$;
CREATE OR REPLACE TRIGGER work_reserve AFTER INSERT OR UPDATE OF channel,kind,staff,epoch,starts_at,ends_at,pilot_login,cancellations_from ON wokker_work.rollout
    FOR EACH ROW EXECUTE FUNCTION wokker_work.reserve();


CREATE OR REPLACE FUNCTION wokker_work.capture() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
    day date; rev int; prior int; article int; current_rows jsonb; previous_rows jsonb;
BEGIN
    IF TG_RELID<>'public.wokker_notification_outbox'::regclass
       OR NEW.kind NOT IN ('news.published','schedule.published')
       OR NOT EXISTS (SELECT FROM wokker_work.rollout a WHERE a.kind=NEW.kind
             AND a.staff=(current_setting('wokker_work.staff',true) IS NOT DISTINCT FROM 'on')
             AND NEW.created_at>=a.starts_at AND clock_timestamp()<a.ends_at) THEN RETURN NULL; END IF;
    PERFORM FROM wokker_work.installation WHERE singleton AND NOT paused FOR SHARE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    IF NEW.kind='schedule.published' THEN
        SELECT p.work_date,p.revision,p.shifts INTO day,rev,current_rows
        FROM public.schedule_day_publications p
        WHERE p.restaurant_key=NEW.restaurant_key
          AND p.work_date BETWEEN (now() AT TIME ZONE 'Europe/Moscow')::date
              AND date_trunc('week',now() AT TIME ZONE 'Europe/Moscow')::date+13
          AND NEW.occurrence='pub:'||encode(sha256(convert_to(p.restaurant_key,'UTF8')),'hex')
                   ||':'||to_char(p.work_date,'YYYY-MM-DD')||':'||p.revision::text;
        IF NOT FOUND THEN RETURN NULL; END IF;
        SELECT p.shifts,p.revision INTO previous_rows,prior FROM public.schedule_day_publications p
        WHERE p.restaurant_key=NEW.restaurant_key AND p.work_date=day AND p.revision<rev
        ORDER BY p.revision DESC LIMIT 1;
        -- Keep a still-pending personal notice across an unrelated edit. Preserve
        -- its original consent, expiry and handle. Never revive a sent or removed row.
        UPDATE wokker_work.targets t SET event_id=NEW.id,revision=rev
        FROM public.wokker_notification_outbox o
        WHERE t.event_id=o.id AND t.state='pending' AND t.kind=NEW.kind
          AND EXISTS (SELECT FROM wokker_work.rollout a WHERE a.epoch=t.epoch
              AND a.staff=(current_setting('wokker_work.staff',true) IS NOT DISTINCT FROM 'on'))
          AND t.work_date=day AND t.revision=prior AND t.cancelled_from IS NULL AND o.restaurant_key=NEW.restaurant_key
          AND wokker_work.shifts(current_rows,t.uid)=wokker_work.shifts(previous_rows,t.uid);
    ELSE
        SELECT n.id INTO article FROM public.news n WHERE NEW.occurrence='news:'||n.id::text
            AND n.status='published' AND NULLIF(n.restaurant_key,'') IS NULL AND NEW.restaurant_key IS NULL;
        IF NOT FOUND THEN RETURN NULL; END IF;
    END IF;
    -- One grouped login check per publication, not one full users scan per device.
    WITH unique_logins AS (
        SELECT lower(login) AS name FROM public.users
        WHERE login IS NOT NULL GROUP BY lower(login) HAVING count(*)=1
    )
    INSERT INTO wokker_work.targets(event_id,uid,channel,kind,epoch,binding,identity_key,
                                    position_key,work_date,revision,news_id,staff,cancelled_from,expires_at,point_v7)
    SELECT DISTINCT ON (u.user_id,a.channel) NEW.id,u.user_id,a.channel,NEW.kind,a.epoch,d.binding,wokker_work.identity_key(u),
           k.position_key,day,rev,article,a.staff,CASE WHEN change.removed THEN prior END,least(a.ends_at,NEW.created_at+
               CASE WHEN a.channel='ios' THEN interval '15 minutes' ELSE interval '2 days' END),
           coalesce(v7.allowed,false)
    FROM wokker_work.rollout a JOIN (
        SELECT 'android' AS channel,session_key,binding,installed,point_v7 FROM public.wokker_native_push_devices
        WHERE work_consent AND expires_at>clock_timestamp() AND installed>=CASE WHEN day IS NULL THEN 12 ELSE 14 END
        UNION ALL
        SELECT 'ios',session_key,binding,NULL,false FROM wokker_ios_news.subscriptions WHERE day IS NULL
        UNION ALL
        SELECT 'ios',session_key,binding,NULL,point_v7 FROM wokker_work.schedule_subscriptions WHERE day IS NOT NULL
    ) d USING(channel)
    JOIN public.web_sessions s ON s.token=d.session_key
    JOIN public.users u ON u.user_id=s.user_id
    JOIN unique_logins l ON l.name=lower(u.login)
    CROSS JOIN LATERAL (SELECT CASE WHEN day IS NULL THEN wokker_push_policy.news_position_key(u.position)
                         ELSE wokker_push_schedule.position_key(u.position) END AS position_key) k
    CROSS JOIN LATERAL (SELECT day IS NOT NULL AND prior IS NOT NULL
          AND wokker_work.shifts(current_rows,u.user_id)='[]'::jsonb AS removed) change
    CROSS JOIN LATERAL (SELECT day IS NOT NULL AND a.staff AND wokker_work.v7_allowed(a.channel,d.installed,d.point_v7) AS allowed) v7
    WHERE a.kind=NEW.kind AND NEW.created_at>=a.starts_at AND clock_timestamp()<a.ends_at
      AND a.staff=(current_setting('wokker_work.staff',true) IS NOT DISTINCT FROM 'on')
      AND s.last_used_at>clock_timestamp()-interval '30 days'
      AND NOT u.is_fired AND nullif(btrim(u.login),'') IS NOT NULL AND k.position_key IS NOT NULL
      AND (a.staff
           OR (NOT a.staff AND a.channel='android' AND EXISTS (
              SELECT FROM wokker_work.installation i WHERE i.singleton AND i.android_uid=u.user_id
               AND i.android_binding=d.binding AND i.android_identity=wokker_work.identity_key(u)))
           OR (NOT a.staff AND a.channel='ios' AND lower(u.login)=a.pilot_login))
      AND NOT EXISTS (SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
      AND NOT EXISTS (SELECT FROM wokker_push_policy.position_denials v
                      WHERE v.kind=a.kind AND v.position_key=k.position_key)
      AND (day IS NULL OR (NOT u.is_super_admin AND NOT u.office_employee
          AND (NOT change.removed OR (
               current_setting('wokker_work.capture_cancellation',true)='on'
               AND NEW.created_at>=a.cancellations_from
               AND (a.channel='ios' OR d.installed IN (16,18) OR v7.allowed)))
          AND ((v7.allowed AND wokker_work.v7_assignments(
                  CASE WHEN change.removed THEN previous_rows ELSE current_rows END,u,NEW.restaurant_key))
                OR (NOT coalesce(v7.allowed,false) AND u.restaurant_key=NEW.restaurant_key
                  AND EXISTS (SELECT FROM jsonb_array_elements(
              CASE WHEN change.removed THEN previous_rows ELSE current_rows END) x JOIN public.positions r
                ON x->'role_id'=to_jsonb(r.id) AND NOT r.is_archived
                WHERE x->'employee_id'=to_jsonb(u.user_id)
                  AND (NOT x?'assignment_home' OR x->>'assignment_home'=u.restaurant_key)
                  AND wokker_push_schedule.normal_title(r.name)=wokker_push_schedule.normal_title(u.position))))
          AND wokker_work.shifts(current_rows,u.user_id)<>wokker_work.shifts(previous_rows,u.user_id)))
    -- One recipient per channel even with several consenting Android devices.
    -- Pin the most recently used eligible session, never reroute after revocation.
    ORDER BY u.user_id,a.channel,s.last_used_at DESC,d.binding
    ON CONFLICT DO NOTHING;
    RETURN NULL;
END $$;

-- No catch-up after a restriction is lifted. The editor takes the exclusive
-- policy lock before changing the set of vetoes.
CREATE OR REPLACE FUNCTION wokker_work.veto() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog AS $$
BEGIN
    UPDATE wokker_work.targets SET state='suppressed'
    WHERE state='pending' AND kind=NEW.kind AND position_key=NEW.position_key;
    RETURN NULL;
END $$;

-- A single, locked admission check for both channels, also used on tap.
-- No tokens, subscription data or message contents in the durable queue.
CREATE OR REPLACE FUNCTION wokker_work.live(t wokker_work.targets, required_session text, pilot text)
RETURNS boolean LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE
    u public.users%ROWTYPE; o public.wokker_notification_outbox%ROWTYPE;
    r wokker_work.rollout%ROWTYPE; today date; shifts jsonb; rev int; role_id int;
    count_roles int; selected text; valid_until timestamptz;
BEGIN
    PERFORM FROM wokker_work.installation WHERE singleton AND NOT paused
      AND t.staff=(current_setting('wokker_work.staff',true) IS NOT DISTINCT FROM 'on')
      AND ((t.staff AND android_uid IS NULL) OR (NOT t.staff AND
           (t.channel='ios' OR (t.channel='android' AND android_uid=t.uid
           AND android_binding=t.binding AND android_identity=t.identity_key)))) FOR SHARE;
    IF NOT FOUND THEN RETURN false; END IF;
    SELECT * INTO r FROM wokker_work.rollout WHERE epoch=t.epoch AND kind=t.kind AND channel=t.channel FOR SHARE;
    IF NOT FOUND OR t.expires_at<=clock_timestamp() OR clock_timestamp() NOT BETWEEN r.starts_at AND r.ends_at
       OR r.staff<>t.staff OR (t.channel='ios' AND pilot IS DISTINCT FROM r.pilot_login) THEN RETURN false; END IF;
    SELECT * INTO o FROM public.wokker_notification_outbox WHERE id=t.event_id AND kind=t.kind FOR SHARE;
    IF NOT FOUND OR o.created_at<r.starts_at OR o.created_at>clock_timestamp() THEN RETURN false; END IF;
    IF NOT EXISTS (SELECT FROM wokker_push_policy.position_matrix WHERE singleton)
        OR EXISTS (SELECT FROM wokker_push_policy.position_denials d
                   WHERE d.position_key=t.position_key AND d.kind=t.kind) THEN RETURN false; END IF;

    IF t.kind='schedule.published' THEN
        today := (clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date;
        IF t.work_date IS NULL OR t.work_date<today OR t.work_date>today-extract(isodow FROM today)::int+14
           OR o.occurrence<>'pub:'||encode(sha256(convert_to(o.restaurant_key,'UTF8')),'hex')
                       ||':'||to_char(t.work_date,'YYYY-MM-DD')||':'||t.revision::text THEN RETURN false; END IF;
        PERFORM FROM wokker_push_schedule.settings WHERE singleton AND activated_at<=o.created_at
            AND first_publication_day<=t.work_date FOR SHARE;
        IF NOT FOUND THEN RETURN false; END IF;
        PERFORM FROM public.restaurants WHERE key=o.restaurant_key
          AND wokker_push_schedule.normal_title(key) NOT IN ('','office','офис')
          AND wokker_push_schedule.normal_title(name) NOT IN ('','office','офис')
          AND wokker_push_schedule.normal_title(coalesce(force_status,'')) IN ('','open') FOR SHARE;
        IF NOT FOUND THEN RETURN false; END IF;
        PERFORM FROM public.schedule_days WHERE restaurant_key=o.restaurant_key AND work_date=t.work_date FOR SHARE NOWAIT;
        IF NOT FOUND THEN RETURN false; END IF;
        SELECT p.shifts,p.revision INTO shifts,rev FROM public.schedule_day_publications p
         WHERE restaurant_key=o.restaurant_key AND work_date=t.work_date ORDER BY revision DESC LIMIT 1 FOR SHARE;
        IF NOT FOUND THEN RETURN false; END IF;
        IF t.cancelled_from IS NULL THEN
            IF rev<>t.revision THEN RETURN false; END IF;
        ELSE
            -- Do not move an empty-day event across revisions. An unrelated
            -- edit is harmless, any restoration permanently invalidates it.
            IF current_setting('wokker_work.allow_cancellation',true) IS DISTINCT FROM 'on'
               OR r.cancellations_from IS NULL OR o.created_at<r.cancellations_from
               OR NOT EXISTS (SELECT FROM public.schedule_day_publications p
                   WHERE p.restaurant_key=o.restaurant_key AND p.work_date=t.work_date AND p.revision=t.revision)
               OR EXISTS (SELECT FROM public.schedule_day_publications p
                   WHERE p.restaurant_key=o.restaurant_key AND p.work_date=t.work_date
                     AND p.revision>=t.revision AND wokker_work.shifts(p.shifts,t.uid)<>'[]'::jsonb)
            THEN RETURN false; END IF;
            SELECT p.shifts,p.revision INTO shifts,rev FROM public.schedule_day_publications p
              WHERE p.restaurant_key=o.restaurant_key AND p.work_date=t.work_date AND p.revision<t.revision
              ORDER BY p.revision DESC LIMIT 1 FOR SHARE;
            IF NOT FOUND OR rev<>t.cancelled_from THEN RETURN false; END IF;
        END IF;
    ELSIF t.kind='news.published' AND o.restaurant_key IS NULL THEN
        PERFORM FROM public.news n WHERE n.id=t.news_id AND o.occurrence='news:'||n.id::text
            AND n.status='published' AND nullif(n.restaurant_key,'') IS NULL FOR SHARE;
        IF NOT FOUND THEN RETURN false; END IF;
        IF t.channel='android' THEN
            PERFORM FROM wokker_push_runtime.news_settings WHERE singleton AND activated_at<=o.created_at FOR SHARE;
            IF NOT FOUND THEN RETURN false; END IF;
        ELSIF NOT EXISTS (SELECT FROM wokker_ios_news_queue.current_publications WHERE news_id=t.news_id)
            THEN RETURN false; END IF;
    ELSE RETURN false;
    END IF;

    SELECT * INTO u FROM public.users WHERE user_id=t.uid AND NOT is_fired FOR SHARE;
    IF NOT FOUND OR wokker_work.identity_key(u)<>t.identity_key
       OR EXISTS (SELECT FROM public.control_guest_identity_history g WHERE g.user_id=t.uid)
       OR (SELECT count(*) FROM public.users WHERE lower(login)=lower(u.login))<>1
       OR (NOT t.staff AND t.channel='ios' AND lower(u.login) IS DISTINCT FROM pilot) THEN RETURN false; END IF;
    IF t.kind='news.published' THEN
        IF wokker_push_policy.news_position_allowed(u.position,o.created_at) IS NOT TRUE THEN RETURN false; END IF;
    ELSE
        IF (NOT t.point_v7 AND u.restaurant_key IS DISTINCT FROM o.restaurant_key) OR u.office_employee IS NOT FALSE
           OR u.is_super_admin IS NOT FALSE OR wokker_push_schedule.position_key(u.position) IS DISTINCT FROM t.position_key
           THEN RETURN false; END IF;
        IF t.point_v7 THEN
            IF NOT t.staff THEN RETURN false; END IF;
            PERFORM FROM public.restaurants WHERE key IN (u.restaurant_key,o.restaurant_key) ORDER BY key FOR SHARE;
            PERFORM FROM public.positions WHERE NOT is_archived ORDER BY id FOR SHARE;
            IF wokker_work.v7_assignments(shifts,u,o.restaurant_key) IS NOT TRUE THEN RETURN false; END IF;
        ELSE
        SELECT count(*),min(p.id) INTO count_roles,role_id FROM (
            SELECT id FROM public.positions WHERE NOT is_archived
              AND wokker_push_schedule.normal_title(name)=wokker_push_schedule.normal_title(u.position)
            ORDER BY id LIMIT 2 FOR SHARE
        ) p;
        IF count_roles<>1 OR NOT EXISTS (
            SELECT FROM jsonb_array_elements(shifts) x WHERE x->'employee_id'=to_jsonb(t.uid)
              AND x->'role_id'=to_jsonb(role_id)
        ) OR EXISTS (
            SELECT FROM jsonb_array_elements(shifts) x WHERE x->'employee_id'=to_jsonb(t.uid)
             AND (x->'role_id' IS DISTINCT FROM to_jsonb(role_id)
               OR (x?'assignment_home' AND x->>'assignment_home' IS DISTINCT FROM u.restaurant_key)
               OR NOT CASE WHEN jsonb_typeof(x->'start')='number' AND jsonb_typeof(x->'end')='number'
                    AND x->>'start' ~ '^(0|[1-9][0-9]{0,3})$' AND x->>'end' ~ '^[1-9][0-9]{0,3}$'
                    THEN (x->>'start')::int<(x->>'end')::int AND (x->>'end')::int<=1440 ELSE false END)
        ) THEN RETURN false; END IF;
        END IF;
    END IF;
    IF t.channel='android' THEN
        SELECT min(d.token),min(d.expiry) INTO selected,valid_until FROM (
            SELECT s.token,w.binding,least(w.expires_at,s.last_used_at+interval '30 days') expiry
            FROM public.web_sessions s JOIN public.wokker_native_push_devices w ON w.session_key=s.token
            WHERE s.user_id=t.uid AND (NOT t.staff OR w.binding=t.binding) AND w.work_consent AND w.installed>=CASE WHEN t.work_date IS NULL THEN 12 ELSE 14 END
              AND (t.cancelled_from IS NULL OR w.installed IN (16,18) OR t.point_v7)
              AND (NOT t.point_v7 OR wokker_work.v7_allowed('android',w.installed,w.point_v7))
              AND s.last_used_at>clock_timestamp()-interval '30 days' AND w.expires_at>clock_timestamp()
            ORDER BY s.token LIMIT 2 FOR SHARE OF s,w
        ) d HAVING count(*)=1 AND bool_and(d.binding=t.binding);
    ELSIF t.kind='schedule.published' THEN
        SELECT s.token,s.last_used_at+interval '30 days' INTO selected,valid_until
        FROM public.web_sessions s JOIN wokker_work.schedule_subscriptions w ON w.session_key=s.token
        WHERE s.user_id=t.uid AND w.binding=t.binding
            AND (NOT t.point_v7 OR wokker_work.v7_allowed('ios',NULL,w.point_v7)) FOR SHARE OF s,w;
    ELSE
        SELECT s.token,s.last_used_at+interval '30 days' INTO selected,valid_until
        FROM public.web_sessions s JOIN wokker_ios_news.subscriptions w ON w.session_key=s.token
        WHERE s.user_id=t.uid AND w.binding=t.binding FOR SHARE OF s,w;
    END IF;
    RETURN selected IS NOT NULL AND (required_session IS NULL OR selected=required_session)
       AND least(valid_until,t.expires_at,r.ends_at)>clock_timestamp()+interval '12 seconds';
END $$;

-- Existing FCM sender roles only receive their own tokens. Keep the existing
-- Android claims and receipt tables for the native read/tap API.
CREATE OR REPLACE FUNCTION wokker_work.take(kind_filter text, ch text, pilot text, first_day date)
RETURNS TABLE(event_id bigint,uid bigint,handle uuid,destination text,p256dh text,auth text)
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE t wokker_work.targets%ROWTYPE; tick timestamptz;
    staff_mode boolean := current_setting('wokker_work.staff',true) IS NOT DISTINCT FROM 'on';
BEGIN
    PERFORM FROM wokker_work.installation WHERE singleton AND NOT paused
      AND ((staff_mode AND pilot IS NULL AND android_uid IS NULL) OR
           (NOT staff_mode AND pilot IS NOT NULL AND
             (ch='ios' OR (ch='android' AND android_uid::text=pilot)))) FOR SHARE;
    IF NOT FOUND THEN RETURN; END IF;
    IF kind_filter='schedule.published' AND NOT EXISTS (
        SELECT FROM wokker_push_schedule.settings WHERE singleton AND first_publication_day=first_day FOR SHARE
    ) THEN RETURN; END IF;
    IF NOT EXISTS (SELECT FROM wokker_work.rollout a
          WHERE a.channel=ch AND a.kind=kind_filter AND a.staff=staff_mode
            AND (ch='android' OR a.pilot_login IS NOT DISTINCT FROM pilot)) THEN RETURN; END IF;
    IF NOT pg_try_advisory_xact_lock_shared(681327401,74110392) THEN RETURN; END IF;
    UPDATE wokker_work.targets z SET state='uncertain',lease_until=NULL
    FROM (SELECT x.handle FROM wokker_work.targets x WHERE x.state='sending'
          AND x.lease_until<=clock_timestamp() AND x.channel=ch AND x.kind=kind_filter
          ORDER BY x.lease_until LIMIT 32 FOR UPDATE SKIP LOCKED) stale
    WHERE z.handle=stale.handle;
    IF ch='android' THEN
        UPDATE public.wokker_notification_deliveries d SET state='uncertain',lease_until=NULL
        FROM wokker_work.targets x WHERE x.channel=ch AND x.kind=kind_filter AND x.state='uncertain'
         AND (d.outbox_id,d.user_id)=(x.event_id,x.uid) AND d.state='sending' AND d.lease_until<=clock_timestamp();
    END IF;
    FOR t IN SELECT * FROM wokker_work.targets q WHERE q.channel=ch AND q.kind=kind_filter AND q.staff=staff_mode AND q.state='pending'
             ORDER BY q.event_id,q.uid LIMIT 32 FOR UPDATE SKIP LOCKED LOOP
        -- A denial is terminal. Rollback before COMMIT leaves this candidate pending.
        UPDATE wokker_work.targets q SET state='suppressed' WHERE q.handle=t.handle;
        IF wokker_work.live(t,NULL,pilot) IS NOT TRUE THEN CONTINUE; END IF;
        tick:=clock_timestamp();
        UPDATE wokker_work.targets q SET state='sending',lease_until=least(t.expires_at,tick+interval '30 seconds')
        WHERE q.handle=t.handle;
        IF ch='android' THEN
            SELECT d.provider_token INTO destination FROM public.wokker_native_push_devices d
             WHERE d.binding=t.binding AND length(d.provider_token) BETWEEN 20 AND 4096
               AND d.provider_token COLLATE "C" ~ '^[A-Za-z0-9_:.-]+$';
            IF NOT FOUND THEN
                UPDATE wokker_work.targets q SET state='suppressed',lease_until=NULL WHERE q.handle=t.handle;
                CONTINUE;
            END IF;
            INSERT INTO public.wokker_notification_recipient_claims(outbox_id,user_id)
                VALUES(t.event_id,t.uid) ON CONFLICT DO NOTHING;
            IF NOT FOUND THEN
                UPDATE wokker_work.targets q SET state='suppressed',lease_until=NULL WHERE q.handle=t.handle;
                CONTINUE;
            END IF;
            INSERT INTO public.wokker_notification_deliveries
                (outbox_id,user_id,state,generation,attempts,eligible_at,expires_at,lease_until)
            VALUES(t.event_id,t.uid,'sending',1,1,tick,t.expires_at,least(t.expires_at,tick+interval '30 seconds'));
        ELSIF t.kind='news.published' THEN
            SELECT d.endpoint,d.p256dh,d.auth INTO destination,p256dh,auth
            FROM wokker_ios_news_queue.claim_news(t.news_id,t.uid) d
            JOIN wokker_ios_news.subscriptions w ON w.binding=t.binding AND w.endpoint=d.endpoint;
        ELSE
            SELECT d.endpoint,d.p256dh,d.auth INTO destination,p256dh,auth
            FROM wokker_work.schedule_subscriptions d WHERE d.binding=t.binding;
        END IF;
        IF destination IS NULL THEN
            UPDATE wokker_work.targets q SET state='suppressed',lease_until=NULL WHERE q.handle=t.handle;
            CONTINUE;
        END IF;
        event_id:=t.event_id; uid:=t.uid; handle:=t.handle;
        RETURN NEXT;
        RETURN;
    END LOOP;
END $$;

CREATE OR REPLACE FUNCTION wokker_work.ios_open(ref uuid, session_key text, pilot text)
RETURNS TABLE(kind text,work_date date,revision int,uid bigint)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT t.kind,t.work_date,t.revision,t.uid FROM wokker_work.targets t
    WHERE session_key IS NOT NULL AND (pilot IS NOT NULL OR t.staff) AND t.channel='ios' AND t.handle=ref
      AND (t.state='accepted' OR (t.state='sending' AND t.lease_until>clock_timestamp()))
      AND NOT t.point_v7 AND wokker_work.live(t,session_key,pilot)
$$;
$ddl$;
    grants_sql constant text := $ddl$
CREATE TRIGGER work_capture AFTER INSERT ON public.wokker_notification_outbox
    FOR EACH ROW EXECUTE FUNCTION wokker_work.capture();
CREATE TRIGGER work_veto AFTER INSERT ON wokker_push_policy.position_denials
    FOR EACH ROW EXECUTE FUNCTION wokker_work.veto();

-- A legacy Android task must not bypass the matrix or take the same event
-- while a channel is reserved for unified dispatch (including a paused window).
CREATE FUNCTION wokker_work.guard_claim() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    IF EXISTS (SELECT FROM public.wokker_notification_outbox o CROSS JOIN wokker_work.installation i
               WHERE o.id=NEW.outbox_id AND ('android/'||o.kind)=ANY(i.reserved))
       AND NOT EXISTS (SELECT FROM wokker_work.targets t WHERE t.event_id=NEW.outbox_id
                      AND t.uid=NEW.user_id AND t.channel='android' AND t.state='sending')
    THEN RETURN NULL; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER work_guard BEFORE INSERT ON public.wokker_notification_recipient_claims
    FOR EACH ROW EXECUTE FUNCTION wokker_work.guard_claim();

-- The previous iPhone worker uses this same unique attempt, including if its
-- response was lost. A legacy call cannot win a reserved publication.
CREATE FUNCTION wokker_work.guard_ios_claim() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    IF EXISTS (SELECT FROM wokker_work.installation WHERE 'ios/news.published'=ANY(reserved))
       AND NOT EXISTS (SELECT FROM wokker_work.targets WHERE channel='ios' AND news_id=NEW.news_id
                       AND uid=NEW.user_id AND state='sending')
    THEN RETURN NULL; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER work_guard_ios BEFORE INSERT ON wokker_ios_news_queue.attempts
    FOR EACH ROW EXECUTE FUNCTION wokker_work.guard_ios_claim();
CREATE INDEX work_apple_article ON wokker_work.targets(news_id,uid)
    WHERE channel='ios' AND news_id IS NOT NULL;

CREATE FUNCTION wokker_work.android_news(employee bigint) RETURNS TABLE(outbox_id bigint,user_id bigint,generation bigint,provider_token text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT event_id,uid,1::bigint,destination FROM wokker_work.take('news.published','android',employee::text,NULL)
$$;
CREATE FUNCTION wokker_work.android_schedule(first_day date,employee bigint) RETURNS TABLE(outbox_id bigint,user_id bigint,generation bigint,provider_token text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT event_id,uid,1::bigint,destination FROM wokker_work.take('schedule.published','android',employee::text,first_day)
$$;
CREATE FUNCTION wokker_work.android_result() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    UPDATE wokker_work.targets SET state=NEW.state,lease_until=NULL
    WHERE event_id=NEW.outbox_id AND uid=NEW.user_id AND channel='android' AND state='sending';
    RETURN NULL;
END $$;
CREATE TRIGGER work_result AFTER UPDATE OF state ON public.wokker_notification_deliveries
    FOR EACH ROW WHEN (NEW.state IN ('accepted','rejected','uncertain'))
    EXECUTE FUNCTION wokker_work.android_result();

CREATE FUNCTION wokker_work.ios_take(kind text,pilot text,first_day date)
RETURNS TABLE(handle uuid,endpoint text,p256dh text,auth text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT t.handle,t.destination,t.p256dh,t.auth FROM wokker_work.take(kind,'ios',pilot,first_day) t
$$;
CREATE FUNCTION wokker_work.ios_finish(id uuid,outcome text) RETURNS text
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    UPDATE wokker_work.targets SET state=CASE WHEN lease_until<=clock_timestamp() THEN 'uncertain' ELSE outcome END,
          lease_until=NULL WHERE handle=id AND channel='ios' AND state='sending'
          AND outcome IN ('accepted','rejected','uncertain') RETURNING state
$$;
-- Server-side reads never grant SELECT on targets or access to the dispatcher.
CREATE FUNCTION wokker_work.android_open(event bigint, employee bigint, session_key text)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT session_key IS NOT NULL AND EXISTS (
        SELECT FROM wokker_work.targets t WHERE t.event_id=event AND t.uid=employee
          AND t.channel='android' AND (t.state='accepted' OR (t.state='sending' AND t.lease_until>clock_timestamp()))
          AND wokker_work.live(t,session_key,NULL))
$$;
CREATE FUNCTION wokker_work.windows() RETURNS TABLE(kind text,channel text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT a.kind,a.channel FROM wokker_work.rollout a
    WHERE EXISTS (SELECT FROM wokker_work.installation WHERE singleton AND NOT paused)
      AND a.starts_at<=clock_timestamp() AND a.ends_at>clock_timestamp()
$$;

REVOKE ALL ON ALL TABLES IN SCHEMA wokker_work FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA wokker_work FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_work TO wokker_push_news_sender,wokker_push_schedule_sender,wokker_push_ios_sender;
GRANT EXECUTE ON FUNCTION wokker_work.android_news(bigint) TO wokker_push_news_sender;
GRANT EXECUTE ON FUNCTION wokker_work.android_schedule(date,bigint) TO wokker_push_schedule_sender;
GRANT EXECUTE ON FUNCTION wokker_work.ios_take(text,text,date),wokker_work.ios_finish(uuid,text) TO wokker_push_ios_sender;
$ddl$;
    point_open_sql constant text := $ddl$
CREATE OR REPLACE FUNCTION wokker_work.android_open(event bigint, employee bigint, session_key text)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT session_key IS NOT NULL AND EXISTS (
        SELECT FROM wokker_work.targets t WHERE t.event_id=event AND t.uid=employee
          AND t.channel='android' AND (t.state='accepted' OR (t.state='sending' AND t.lease_until>clock_timestamp()))
          AND NOT t.point_v7 AND wokker_work.live(t,session_key,NULL))
$$;
CREATE FUNCTION wokker_work.v7_android_open(event bigint, employee bigint, session_key text)
RETURNS TABLE(restaurant_key text,work_date date,revision int,cancelled_from int)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT o.restaurant_key,t.work_date,t.revision,t.cancelled_from
    FROM wokker_work.targets t JOIN public.wokker_notification_outbox o ON t.event_id=o.id
    WHERE session_key IS NOT NULL AND t.event_id=event AND t.uid=employee
      AND t.channel='android' AND t.kind='schedule.published' AND t.point_v7
      AND (t.state='accepted' OR (t.state='sending' AND t.lease_until>clock_timestamp()))
      AND wokker_work.live(t,session_key,NULL)
$$;
CREATE FUNCTION wokker_work.v7_ios_open(ref uuid, session_key text)
RETURNS TABLE(restaurant_key text,work_date date,revision int,cancelled_from int,uid bigint)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT o.restaurant_key,t.work_date,t.revision,t.cancelled_from,t.uid
    FROM wokker_work.targets t JOIN public.wokker_notification_outbox o ON t.event_id=o.id
    WHERE session_key IS NOT NULL AND t.handle=ref
      AND t.channel='ios' AND t.kind='schedule.published' AND t.point_v7
      AND (t.state='accepted' OR (t.state='sending' AND t.lease_until>clock_timestamp()))
      AND wokker_work.live(t,session_key,NULL)
$$;

REVOKE ALL ON FUNCTION wokker_work.v7_android_open(bigint,bigint,text), wokker_work.v7_ios_open(uuid,text) FROM PUBLIC;
$ddl$;
    ddl constant text := schema_sql || cancellation_sql || release_sql || grants_sql || point_open_sql;
    -- SHA-256 of the exact installer bodies in #558 and #546.
    with_cancellations constant bytea := decode('773f0418b6b5d5205a2e8164bdacab0d20d23c37c900bbc2aab0931898d23e12','hex');
    previous constant bytea := decode('a53bc296018d772894183d9e88bc55e07d414ae7ad38042c2c4845b7c0da4ba9','hex');
BEGIN
    IF to_regnamespace('wokker_work') IS NULL THEN
        EXECUTE ddl;
        INSERT INTO wokker_work.installation(fingerprint) VALUES (sha256(convert_to(ddl,'UTF8')));
    ELSIF NOT EXISTS (SELECT FROM pg_namespace WHERE nspname='wokker_work' AND nspowner=current_user::regrole)
       OR to_regclass('wokker_work.installation') IS NULL THEN
        RAISE EXCEPTION 'Unknown notification installation or owner';
    END IF;
    IF EXISTS (SELECT FROM wokker_work.installation WHERE singleton AND fingerprint IN (previous,with_cancellations) FOR UPDATE) THEN
        IF NOT EXISTS (SELECT FROM wokker_work.installation WHERE singleton AND paused)
           OR EXISTS (SELECT FROM wokker_work.rollout)
           OR EXISTS (SELECT FROM wokker_work.targets WHERE state IN ('pending','sending'))
           OR EXISTS (SELECT FROM public.wokker_notification_deliveries WHERE state IN ('ready','leased','sending'))
        THEN RAISE EXCEPTION 'Pause and drain notification workers before upgrade'; END IF;
        IF EXISTS (SELECT FROM wokker_work.installation WHERE singleton AND fingerprint=previous) THEN
            EXECUTE cancellation_sql;
        END IF;
        EXECUTE release_sql;
        EXECUTE point_open_sql;
        UPDATE wokker_work.installation SET fingerprint=sha256(convert_to(ddl,'UTF8')) WHERE singleton;
    END IF;
    IF NOT EXISTS (SELECT FROM wokker_work.installation WHERE singleton
                   AND fingerprint=sha256(convert_to(ddl,'UTF8')))
       OR (SELECT count(*) FROM pg_class WHERE relnamespace='wokker_work'::regnamespace
           AND relname IN ('targets','rollout','schedule_subscriptions','installation')
           AND relrowsecurity AND relforcerowsecurity AND relowner=current_user::regrole)<>4
       OR (SELECT count(*) FROM pg_trigger tr JOIN pg_proc p ON tr.tgfoid=p.oid
           WHERE p.pronamespace='wokker_work'::regnamespace AND tr.tgenabled='O')<>9
       OR NOT has_function_privilege('wokker_push_ios_sender','wokker_work.ios_take(text,text,date)','EXECUTE')
       OR NOT has_function_privilege('wokker_push_news_sender','wokker_work.android_news(bigint)','EXECUTE')
       OR NOT has_function_privilege('wokker_push_schedule_sender','wokker_work.android_schedule(date,bigint)','EXECUTE')
    THEN RAISE EXCEPTION 'Notification installation mismatch'; END IF;
END
$install$;
COMMIT;
