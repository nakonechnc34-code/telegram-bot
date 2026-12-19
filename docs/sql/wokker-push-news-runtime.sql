-- Manual SQL; first prove on a restored copy. Requires the reviewed outbox and
-- delivery/supervisor schema and dedicated pre-provisioned roles. The installer
-- must be able to SET ROLE to wokker_push_news_definer. No activation.
BEGIN;
CREATE SCHEMA wokker_push_runtime;
REVOKE ALL ON SCHEMA wokker_push_runtime FROM PUBLIC;
CREATE TABLE wokker_push_runtime.news_settings (
    singleton boolean PRIMARY KEY CHECK (singleton),
    activated_at timestamptz NOT NULL
);
REVOKE ALL ON TABLE wokker_push_runtime.news_settings FROM PUBLIC;

GRANT USAGE ON SCHEMA public, wokker_push_runtime TO wokker_push_news_definer;
GRANT SELECT (singleton,activated_at), UPDATE (singleton)
    ON wokker_push_runtime.news_settings TO wokker_push_news_definer;
GRANT SELECT (id,kind,occurrence,restaurant_key,created_at), UPDATE (created_at)
    ON public.wokker_notification_outbox TO wokker_push_news_definer;
GRANT SELECT (id,status,restaurant_key), UPDATE (status) ON public.news TO wokker_push_news_definer;
GRANT SELECT (user_id,login,is_fired,position), UPDATE (user_id) ON public.users TO wokker_push_news_definer;
GRANT SELECT (token,user_id,last_used_at), UPDATE (last_used_at)
    ON public.web_sessions TO wokker_push_news_definer;
GRANT SELECT (session_key,provider_token,work_consent,installed,expires_at,token_digest),
    UPDATE (expires_at) ON public.wokker_native_push_devices TO wokker_push_news_definer;
GRANT SELECT (outbox_id,user_id), INSERT (outbox_id,user_id)
    ON public.wokker_notification_recipient_claims TO wokker_push_news_definer;
GRANT SELECT (outbox_id,user_id,state,generation,lease_until),
    UPDATE (state,lease_until),
    INSERT (outbox_id,user_id,state,generation,attempts,eligible_at,expires_at,lease_until)
    ON public.wokker_notification_deliveries TO wokker_push_news_definer;

CREATE FUNCTION wokker_push_runtime.take_news()
RETURNS TABLE(outbox_id bigint,user_id bigint,generation bigint,provider_token text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE
    floor_at timestamptz;
    candidate record;
    selected text;
    count_devices int;
    until_at timestamptz;
    tick timestamptz;
    positions constant text[] := ARRAY[
        'Сотрудник','Повар','Холодный цех','Горячий цех','Управляющий смены',
        'Управляющий сменой','Территориальный управляющий','HR','HR-специалист',
        'Руководитель проекта','Суперадмин','HR специалист',
        'Повар холодного цеха','Повар горячего цеха'
    ];
BEGIN
    SELECT c.activated_at INTO floor_at FROM wokker_push_runtime.news_settings c
        WHERE c.singleton FOR SHARE;
    IF NOT FOUND OR floor_at>clock_timestamp() THEN RETURN; END IF;
    IF NOT pg_catalog.pg_try_advisory_xact_lock(681327401,74110391) THEN RETURN; END IF;

    UPDATE public.wokker_notification_deliveries d SET state='uncertain',lease_until=NULL
    FROM (
        SELECT z.outbox_id,z.user_id FROM public.wokker_notification_deliveries z
        JOIN public.wokker_notification_outbox o ON o.id=z.outbox_id
        WHERE o.kind='news.published' AND o.restaurant_key IS NULL
          AND z.state='sending' AND z.lease_until<=clock_timestamp()
        ORDER BY z.lease_until LIMIT 20 FOR UPDATE OF z SKIP LOCKED
    ) x WHERE d.outbox_id=x.outbox_id AND d.user_id=x.user_id;

    FOR candidate IN
        SELECT o.id AS event_id,u.user_id AS uid,n.id AS news_id,o.created_at AS created
        FROM public.wokker_notification_outbox o
        JOIN public.news n ON o.occurrence='news:'||n.id::text
        CROSS JOIN public.users u
        JOIN LATERAL (
            SELECT count(*)=1 AND bool_and(length(k.token) BETWEEN 20 AND 4096
                      AND k.token COLLATE "C" ~ '^[A-Za-z0-9_:.-]+$') AS valid
            FROM (
                SELECT w.provider_token token FROM public.web_sessions s
                JOIN public.wokker_native_push_devices w ON w.session_key=s.token
                WHERE s.user_id=u.user_id AND s.last_used_at>clock_timestamp()-interval '30 days'
                  AND w.work_consent AND w.installed>=12 AND w.expires_at>clock_timestamp()
                LIMIT 2
            ) k
        ) devices ON devices.valid
        WHERE o.kind='news.published' AND o.restaurant_key IS NULL
          AND o.created_at>=greatest(floor_at,clock_timestamp()-interval '2 days'+interval '12 seconds')
          AND o.created_at<=clock_timestamp() AND n.status='published'
          AND NULLIF(n.restaurant_key,'') IS NULL
          AND NULLIF(btrim(u.login),'') IS NOT NULL AND COALESCE(u.is_fired,false)=false
          AND u.position=ANY(positions)
          AND NOT EXISTS(SELECT 1 FROM public.wokker_notification_recipient_claims c
                         WHERE c.outbox_id=o.id AND c.user_id=u.user_id)
        ORDER BY o.id,u.user_id LIMIT 20
    LOOP
        PERFORM 1 FROM public.wokker_notification_outbox o
        JOIN public.news n ON n.id=candidate.news_id AND o.occurrence='news:'||n.id::text
        WHERE o.id=candidate.event_id AND o.kind='news.published' AND o.restaurant_key IS NULL
          AND o.created_at=candidate.created AND n.status='published'
          AND NULLIF(n.restaurant_key,'') IS NULL FOR SHARE OF o,n;
        IF NOT FOUND THEN CONTINUE; END IF;

        -- The registration path locks the account before allowing a second device.
        PERFORM 1 FROM public.users u WHERE u.user_id=candidate.uid
          AND NULLIF(btrim(u.login),'') IS NOT NULL AND COALESCE(u.is_fired,false)=false
          AND u.position=ANY(positions) FOR UPDATE;
        IF NOT FOUND THEN CONTINUE; END IF;

        SELECT count(*)::int,min(x.token),min(x.expiry) INTO count_devices,selected,until_at
        FROM (
            SELECT w.provider_token token,least(w.expires_at,s.last_used_at+interval '30 days') expiry
            FROM public.web_sessions s JOIN public.wokker_native_push_devices w ON w.session_key=s.token
            WHERE s.user_id=candidate.uid AND s.last_used_at>clock_timestamp()-interval '30 days'
              AND w.work_consent AND w.installed>=12 AND w.expires_at>clock_timestamp()
            ORDER BY w.token_digest LIMIT 2 FOR SHARE OF s,w
        ) x;
        tick:=clock_timestamp();
        IF count_devices<>1 OR selected IS NULL OR until_at<=tick+interval '12 seconds'
           OR length(selected) NOT BETWEEN 20 AND 4096
           OR selected COLLATE "C" !~ '^[A-Za-z0-9_:.-]+$'
           OR candidate.created+interval '2 days'<=tick+interval '12 seconds' THEN CONTINUE; END IF;

        INSERT INTO public.wokker_notification_recipient_claims(outbox_id,user_id)
            VALUES(candidate.event_id,candidate.uid) ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN CONTINUE; END IF;
        INSERT INTO public.wokker_notification_deliveries
            (outbox_id,user_id,state,generation,attempts,eligible_at,expires_at,lease_until)
        VALUES(candidate.event_id,candidate.uid,'sending',1,1,tick,candidate.created+interval '2 days',
            least(tick+interval '30 seconds',candidate.created+interval '2 days'));
        RETURN QUERY SELECT candidate.event_id,candidate.uid,1::bigint,selected;
        RETURN;
    END LOOP;
END
$fn$;

CREATE FUNCTION wokker_push_runtime.finish_news(p_event bigint,p_user bigint,p_generation bigint,p_outcome text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE result text;
BEGIN
    IF p_outcome IS NULL OR p_outcome NOT IN ('accepted','rejected','uncertain') THEN RETURN NULL; END IF;
    UPDATE public.wokker_notification_deliveries d
    SET state=CASE WHEN d.lease_until<=clock_timestamp() THEN 'uncertain' ELSE p_outcome END,lease_until=NULL
    FROM public.wokker_notification_outbox o
    WHERE o.id=d.outbox_id AND o.kind='news.published' AND o.restaurant_key IS NULL
      AND (d.outbox_id,d.user_id,d.generation)=(p_event,p_user,p_generation) AND d.state='sending'
    RETURNING d.state INTO result;
    RETURN result;
END
$fn$;

-- PostgreSQL requires CREATE on the schema for the new owner. Allow it only
-- inside this transaction; it is not a runtime privilege.
GRANT CREATE ON SCHEMA wokker_push_runtime TO wokker_push_news_definer;
ALTER FUNCTION wokker_push_runtime.take_news() OWNER TO wokker_push_news_definer;
ALTER FUNCTION wokker_push_runtime.finish_news(bigint,bigint,bigint,text) OWNER TO wokker_push_news_definer;
REVOKE CREATE ON SCHEMA wokker_push_runtime FROM wokker_push_news_definer;
REVOKE ALL ON FUNCTION wokker_push_runtime.take_news(),wokker_push_runtime.finish_news(bigint,bigint,bigint,text) FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_push_runtime TO wokker_push_news_sender;
GRANT EXECUTE ON FUNCTION wokker_push_runtime.take_news(),wokker_push_runtime.finish_news(bigint,bigint,bigint,text)
    TO wokker_push_news_sender;
COMMIT;
