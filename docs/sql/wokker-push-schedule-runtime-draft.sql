-- Explicit operator adoption only. Requires outbox, deliveries, Android device
-- registry and position matrix. No activation row is inserted here.
BEGIN;
CREATE SCHEMA wokker_push_schedule;
REVOKE ALL ON SCHEMA wokker_push_schedule FROM PUBLIC;
CREATE TABLE wokker_push_schedule.settings (
    singleton boolean PRIMARY KEY CHECK (singleton),
    activated_at timestamptz NOT NULL,
    first_publication_day date NOT NULL CHECK (first_publication_day BETWEEN DATE '2026-01-01' AND DATE '2100-12-31')
);
REVOKE ALL ON TABLE wokker_push_schedule.settings FROM PUBLIC;
GRANT USAGE ON SCHEMA public, wokker_push_policy TO wokker_push_schedule_definer;
GRANT USAGE, CREATE ON SCHEMA wokker_push_schedule TO wokker_push_schedule_definer;
GRANT SELECT (singleton,activated_at,first_publication_day), UPDATE (singleton)
    ON wokker_push_schedule.settings TO wokker_push_schedule_definer;
GRANT SELECT (singleton) ON wokker_push_policy.position_matrix TO wokker_push_schedule_definer;
GRANT SELECT (position_key,kind) ON wokker_push_policy.position_denials TO wokker_push_schedule_definer;
CREATE POLICY schedule_sender_matrix_read ON wokker_push_policy.position_matrix FOR SELECT
    TO wokker_push_schedule_definer USING (singleton);
CREATE POLICY schedule_sender_denials_read ON wokker_push_policy.position_denials FOR SELECT
    TO wokker_push_schedule_definer USING (kind='schedule.published');
GRANT SELECT (id,kind,occurrence,restaurant_key,created_at), UPDATE (created_at)
    ON public.wokker_notification_outbox TO wokker_push_schedule_definer;
GRANT SELECT (key,name,force_status), UPDATE (force_status)
    ON public.restaurants TO wokker_push_schedule_definer;
GRANT SELECT (restaurant_key,work_date), UPDATE (work_date)
    ON public.schedule_days TO wokker_push_schedule_definer;
GRANT SELECT (restaurant_key,work_date,revision,shifts)
    ON public.schedule_day_publications TO wokker_push_schedule_definer;
GRANT SELECT (user_id,login,position,restaurant_key,is_fired,is_super_admin,office_employee), UPDATE (user_id)
    ON public.users TO wokker_push_schedule_definer;
GRANT SELECT (id,name,is_archived), UPDATE (is_archived)
    ON public.positions TO wokker_push_schedule_definer;
GRANT SELECT (user_id) ON public.control_guest_identity_history TO wokker_push_schedule_definer;
GRANT SELECT (token,user_id,last_used_at), UPDATE (last_used_at)
    ON public.web_sessions TO wokker_push_schedule_definer;
GRANT SELECT (session_key,provider_token,work_consent,installed,expires_at,token_digest), UPDATE (expires_at)
    ON public.wokker_native_push_devices TO wokker_push_schedule_definer;
GRANT SELECT (outbox_id,user_id), INSERT (outbox_id,user_id)
    ON public.wokker_notification_recipient_claims TO wokker_push_schedule_definer;
GRANT SELECT (outbox_id,user_id,state,generation,lease_until), UPDATE (state,lease_until),
    INSERT (outbox_id,user_id,state,generation,attempts,eligible_at,expires_at,lease_until)
    ON public.wokker_notification_deliveries TO wokker_push_schedule_definer;

-- Explicit Russian case mapping also works in a C-collation database.
CREATE FUNCTION wokker_push_schedule.normal_title(p text)
RETURNS text LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $fn$
    SELECT pg_catalog.btrim(pg_catalog.regexp_replace(pg_catalog.translate(p,
        'ABCDEFGHIJKLMNOPQRSTUVWXYZАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ',
        'abcdefghijklmnopqrstuvwxyzабвгдеёжзийклмнопрстуфхцчшщъыьэюя'),
        '[[:space:]]+', ' ', 'g'))
$fn$;
CREATE FUNCTION wokker_push_schedule.position_key(p text)
RETURNS text LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $fn$
    SELECT CASE wokker_push_schedule.normal_title(p)
        WHEN 'холодный цех' THEN 'cold_shop'
        WHEN 'повар холодного цеха' THEN 'cold_shop'
        WHEN 'горячий цех' THEN 'hot_shop'
        WHEN 'повар горячего цеха' THEN 'hot_shop'
        WHEN 'управляющий смены' THEN 'shift_manager'
        WHEN 'управляющий сменой' THEN 'shift_manager'
        END
$fn$;

CREATE FUNCTION wokker_push_schedule.take_schedule()
RETURNS TABLE(outbox_id bigint,user_id bigint,generation bigint,provider_token text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE
    floor_at timestamptz; first_day date; today date; last_day date;
    c record; tick timestamptz; selected text; until_at timestamptz;
    devices int; role_count int; role_id int; locked_title text; matrix_key text;
    restaurant_name text; restaurant_status text; live_revision int; live_shifts jsonb;
BEGIN
    SELECT s.activated_at,s.first_publication_day INTO floor_at,first_day
    FROM wokker_push_schedule.settings s WHERE s.singleton FOR SHARE;
    IF NOT FOUND OR floor_at>clock_timestamp() THEN RETURN; END IF;
    -- Match the admin matrix writer's lock, independently of the news worker.
    IF NOT pg_catalog.pg_try_advisory_xact_lock_shared(681327401,74110392) THEN RETURN; END IF;
    IF NOT pg_catalog.pg_try_advisory_xact_lock(681327401,74110394) THEN RETURN; END IF;
    IF NOT EXISTS (SELECT FROM wokker_push_policy.position_matrix m WHERE m.singleton) THEN RETURN; END IF;
    today := (clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date;
    last_day := today - (extract(isodow FROM today)::integer - 1) + 13;

    UPDATE public.wokker_notification_deliveries d SET state='uncertain',lease_until=NULL
    FROM (
        SELECT z.outbox_id,z.user_id FROM public.wokker_notification_deliveries z
        JOIN public.wokker_notification_outbox o ON o.id=z.outbox_id
        WHERE o.kind='schedule.published' AND z.state='sending' AND z.lease_until<=clock_timestamp()
        ORDER BY z.lease_until LIMIT 20 FOR UPDATE OF z SKIP LOCKED
    ) stale WHERE d.outbox_id=stale.outbox_id AND d.user_id=stale.user_id;

    FOR c IN
        SELECT DISTINCT o.id event_id,u.user_id uid,d.work_date AS shift_day,p.revision,p_role.id source_role,
                        o.restaurant_key point,o.created_at created
        FROM public.wokker_notification_outbox o
        JOIN public.schedule_days d ON d.restaurant_key=o.restaurant_key
          AND d.work_date BETWEEN greatest(first_day,today) AND last_day
        JOIN public.restaurants r ON r.key=d.restaurant_key
        JOIN LATERAL (
            SELECT v.revision,v.shifts FROM public.schedule_day_publications v
            WHERE v.restaurant_key=d.restaurant_key AND v.work_date=d.work_date
            ORDER BY v.revision DESC LIMIT 1
        ) p ON o.occurrence='pub:'||encode(sha256(convert_to(d.restaurant_key,'UTF8')),'hex')
                   ||':'||to_char(d.work_date,'YYYY-MM-DD')||':'||p.revision::text
        CROSS JOIN LATERAL jsonb_array_elements(p.shifts) e(item)
        JOIN public.users u ON e.item->'employee_id'=to_jsonb(u.user_id) AND u.restaurant_key=d.restaurant_key
        JOIN public.positions p_role ON e.item->'role_id'=to_jsonb(p_role.id)
          AND wokker_push_schedule.normal_title(p_role.name)=wokker_push_schedule.normal_title(u.position)
          AND p_role.is_archived=false
        JOIN LATERAL (
            SELECT count(*)=1 AS unique_device FROM (
                SELECT 1 FROM public.web_sessions s
                JOIN public.wokker_native_push_devices w ON w.session_key=s.token
                WHERE s.user_id=u.user_id AND s.last_used_at>clock_timestamp()-interval '30 days'
                  AND w.work_consent AND w.installed>=14 AND w.expires_at>clock_timestamp()
                LIMIT 2
            ) shortlist
        ) ds ON ds.unique_device
        WHERE o.kind='schedule.published'
          AND o.created_at>=greatest(floor_at,clock_timestamp()-interval '2 days'+interval '12 seconds')
          AND o.created_at<=clock_timestamp()
          AND wokker_push_schedule.normal_title(r.key) NOT IN ('','office','офис')
          AND wokker_push_schedule.normal_title(r.name) NOT IN ('','office','офис')
          AND wokker_push_schedule.normal_title(COALESCE(r.force_status,'')) IN ('','open')
          AND NULLIF(btrim(u.login),'') IS NOT NULL AND NOT u.is_fired
          AND NOT u.is_super_admin AND NOT u.office_employee
          AND wokker_push_schedule.position_key(u.position) IS NOT NULL
          AND NOT EXISTS (SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
          AND NOT EXISTS (SELECT FROM public.positions duplicate
              WHERE duplicate.id<>p_role.id AND NOT duplicate.is_archived
              AND wokker_push_schedule.normal_title(duplicate.name)=wokker_push_schedule.normal_title(u.position))
          AND NOT EXISTS (SELECT FROM wokker_push_policy.position_denials veto
              WHERE veto.kind='schedule.published' AND veto.position_key=wokker_push_schedule.position_key(u.position))
          AND NOT EXISTS (SELECT FROM public.wokker_notification_recipient_claims seen
              WHERE seen.outbox_id=o.id AND seen.user_id=u.user_id)
          AND e.item->>'start' ~ '^(0|[1-9][0-9]{0,3})$'
          AND e.item->>'end' ~ '^[1-9][0-9]{0,3}$'
          AND CASE WHEN e.item->>'start' ~ '^(0|[1-9][0-9]{0,3})$'
                     AND e.item->>'end' ~ '^[1-9][0-9]{0,3}$'
                   THEN (e.item->>'start')::integer < (e.item->>'end')::integer
                    AND (e.item->>'end')::integer<=1440
                   ELSE FALSE END
        ORDER BY o.id,u.user_id LIMIT 20
    LOOP
        PERFORM FROM public.wokker_notification_outbox o
        WHERE o.id=c.event_id AND o.kind='schedule.published' AND o.restaurant_key=c.point
          AND o.created_at=c.created AND o.occurrence='pub:'||encode(sha256(convert_to(c.point,'UTF8')),'hex')
                      ||':'||to_char(c.shift_day,'YYYY-MM-DD')||':'||c.revision::text FOR SHARE;
        IF NOT FOUND THEN CONTINUE; END IF;

        SELECT r.name,COALESCE(r.force_status,'') INTO restaurant_name,restaurant_status
        FROM public.restaurants r WHERE r.key=c.point FOR SHARE;
        IF NOT FOUND OR wokker_push_schedule.normal_title(c.point) IN ('','office','офис')
           OR wokker_push_schedule.normal_title(restaurant_name) IN ('','office','офис')
           OR wokker_push_schedule.normal_title(restaurant_status) NOT IN ('','open') THEN CONTINUE; END IF;

        -- The publisher obtains this row lock before appending a revision.
        PERFORM FROM public.schedule_days d WHERE d.restaurant_key=c.point AND d.work_date=c.shift_day FOR SHARE;
        IF NOT FOUND THEN CONTINUE; END IF;
        SELECT p.revision,p.shifts INTO live_revision,live_shifts FROM public.schedule_day_publications p
        WHERE p.restaurant_key=c.point AND p.work_date=c.shift_day ORDER BY p.revision DESC LIMIT 1;
        IF NOT FOUND OR live_revision<>c.revision THEN CONTINUE; END IF;

        -- Registration and role changes serialize against this same user row.
        SELECT u.position INTO locked_title FROM public.users u WHERE u.user_id=c.uid AND u.restaurant_key=c.point
          AND NULLIF(btrim(u.login),'') IS NOT NULL AND NOT u.is_fired AND NOT u.is_super_admin
          AND NOT u.office_employee FOR UPDATE;
        IF NOT FOUND THEN CONTINUE; END IF;
        matrix_key := wokker_push_schedule.position_key(locked_title);
        IF matrix_key IS NULL OR EXISTS (SELECT FROM public.control_guest_identity_history g WHERE g.user_id=c.uid)
           OR EXISTS (SELECT FROM wokker_push_policy.position_denials veto
                 WHERE veto.kind='schedule.published' AND veto.position_key=matrix_key) THEN CONTINUE; END IF;
        SELECT count(*)::int,min(x.id) INTO role_count,role_id FROM (
            SELECT a.id FROM public.positions a WHERE NOT a.is_archived
             AND wokker_push_schedule.normal_title(a.name)=wokker_push_schedule.normal_title(locked_title)
            ORDER BY a.id LIMIT 2 FOR SHARE
        ) x;
        IF role_count<>1 OR role_id<>c.source_role THEN CONTINUE; END IF;
        IF NOT EXISTS (
            SELECT FROM jsonb_array_elements(live_shifts) e(item)
            WHERE e.item->'employee_id'=to_jsonb(c.uid) AND e.item->'role_id'=to_jsonb(role_id)
        ) OR EXISTS (
            SELECT FROM jsonb_array_elements(live_shifts) e(item)
            WHERE e.item->'employee_id'=to_jsonb(c.uid) AND e.item->'role_id'=to_jsonb(role_id)
              AND NOT (CASE WHEN jsonb_typeof(e.item->'start')='number' AND jsonb_typeof(e.item->'end')='number'
                 AND e.item->>'start' ~ '^(0|[1-9][0-9]{0,3})$' AND e.item->>'end' ~ '^[1-9][0-9]{0,3}$'
                THEN (e.item->>'start')::integer < (e.item->>'end')::integer AND (e.item->>'end')::integer<=1440
                ELSE FALSE END)
        ) THEN CONTINUE; END IF;

        SELECT count(*)::int,min(x.token),min(x.expiry) INTO devices,selected,until_at FROM (
            SELECT w.provider_token token,least(w.expires_at,s.last_used_at+interval '30 days') expiry
            FROM public.web_sessions s JOIN public.wokker_native_push_devices w ON w.session_key=s.token
            WHERE s.user_id=c.uid AND s.last_used_at>clock_timestamp()-interval '30 days'
              AND w.work_consent AND w.installed>=14 AND w.expires_at>clock_timestamp()
            ORDER BY w.token_digest LIMIT 2 FOR SHARE OF s,w
        ) x;
        tick := clock_timestamp();
        IF devices<>1 OR selected IS NULL OR until_at<=tick+interval '12 seconds'
           OR length(selected) NOT BETWEEN 20 AND 4096
           OR selected COLLATE "C" !~ '^[A-Za-z0-9_:.-]+$'
           OR c.created+interval '2 days'<=tick+interval '12 seconds'
           OR c.shift_day<(tick AT TIME ZONE 'Europe/Moscow')::date THEN CONTINUE; END IF;

        INSERT INTO public.wokker_notification_recipient_claims(outbox_id,user_id)
            VALUES(c.event_id,c.uid) ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN CONTINUE; END IF;
        INSERT INTO public.wokker_notification_deliveries
            (outbox_id,user_id,state,generation,attempts,eligible_at,expires_at,lease_until)
        VALUES(c.event_id,c.uid,'sending',1,1,tick,c.created+interval '2 days',
            least(tick+interval '30 seconds',c.created+interval '2 days'));
        RETURN QUERY SELECT c.event_id,c.uid,1::bigint,selected;
        RETURN;
    END LOOP;
END
$fn$;

CREATE FUNCTION wokker_push_schedule.finish_schedule(p_event bigint,p_user bigint,p_generation bigint,p_outcome text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE result text;
BEGIN
    IF p_outcome IS NULL OR p_outcome NOT IN ('accepted','rejected','uncertain') THEN RETURN NULL; END IF;
    UPDATE public.wokker_notification_deliveries d
    SET state=CASE WHEN d.lease_until<=clock_timestamp() THEN 'uncertain' ELSE p_outcome END,lease_until=NULL
    FROM public.wokker_notification_outbox o
    WHERE o.id=d.outbox_id AND o.kind='schedule.published'
      AND (d.outbox_id,d.user_id,d.generation)=(p_event,p_user,p_generation) AND d.state='sending'
    RETURNING d.state INTO result;
    RETURN result;
END
$fn$;

ALTER FUNCTION wokker_push_schedule.normal_title(text) OWNER TO wokker_push_schedule_definer;
ALTER FUNCTION wokker_push_schedule.position_key(text) OWNER TO wokker_push_schedule_definer;
ALTER FUNCTION wokker_push_schedule.take_schedule() OWNER TO wokker_push_schedule_definer;
ALTER FUNCTION wokker_push_schedule.finish_schedule(bigint,bigint,bigint,text) OWNER TO wokker_push_schedule_definer;
REVOKE CREATE ON SCHEMA wokker_push_schedule FROM wokker_push_schedule_definer;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA wokker_push_schedule FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_push_schedule TO wokker_push_schedule_sender;
GRANT EXECUTE ON FUNCTION wokker_push_schedule.take_schedule(),
    wokker_push_schedule.finish_schedule(bigint,bigint,bigint,text) TO wokker_push_schedule_sender;
COMMIT;
