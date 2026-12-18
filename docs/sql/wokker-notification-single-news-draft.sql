-- Manual draft only. Do not apply with the deployment migrations.
-- Executor privileges are intentionally not granted by this script.
BEGIN;
CREATE SCHEMA wokker_push_private;
REVOKE ALL ON SCHEMA wokker_push_private FROM PUBLIC;
CREATE TABLE wokker_push_private.single_news_permit (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    outbox_id bigint NOT NULL CHECK (outbox_id > 0),
    user_id bigint NOT NULL CHECK (user_id > 0),
    token_digest char(64) NOT NULL CHECK (token_digest ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz NOT NULL,
    taken_generation bigint CHECK (taken_generation > 0)
);
REVOKE ALL ON TABLE wokker_push_private.single_news_permit FROM PUBLIC;

CREATE FUNCTION wokker_push_private.admit_single_news(p_event bigint, p_user bigint)
RETURNS TABLE (generation bigint, provider_token text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $fn$
DECLARE
    permit wokker_push_private.single_news_permit%ROWTYPE;
    delivery public.wokker_notification_deliveries%ROWTYPE;
    source_ref text;
    news_key bigint;
    selected text;
    auth_valid_until timestamptz;
    device_count integer;
    tick timestamptz;
    new_generation bigint;
BEGIN
    SELECT p.* INTO permit FROM wokker_push_private.single_news_permit AS p
    WHERE p.singleton AND p.outbox_id=p_event AND p.user_id=p_user
      AND p.taken_generation IS NULL FOR UPDATE;
    IF NOT FOUND OR permit.expires_at <= clock_timestamp()
       OR permit.expires_at > clock_timestamp()+interval '15 minutes' THEN RETURN; END IF;

    SELECT q.* INTO delivery FROM public.wokker_notification_deliveries AS q
    WHERE q.outbox_id=p_event AND q.user_id=p_user AND q.state='ready' AND q.attempts=0
    FOR UPDATE;
    IF NOT FOUND THEN RETURN; END IF;

    SELECT e.occurrence INTO source_ref FROM public.wokker_notification_outbox AS e
    WHERE e.id=p_event AND e.kind='news.published' AND e.restaurant_key IS NULL
      AND e.created_at BETWEEN clock_timestamp()-interval '2 days' AND clock_timestamp()
    FOR SHARE;
    IF NOT FOUND OR source_ref IS NULL OR source_ref COLLATE "C" !~ '^news:[1-9][0-9]{0,18}$'
       THEN RETURN; END IF;
    IF substring(source_ref FROM 6)::numeric>9223372036854775807 THEN RETURN; END IF;
    news_key := substring(source_ref FROM 6)::bigint;
    PERFORM 1 FROM public.news AS n WHERE n.id=news_key AND n.status='published'
        AND NULLIF(n.restaurant_key,'') IS NULL FOR SHARE;
    IF NOT FOUND THEN RETURN; END IF;

    -- The app takes the user lock before registering a second device.
    -- Narrow exact staff positions; never infer permission from unknown names.
    PERFORM 1 FROM public.users AS u WHERE u.user_id=p_user
      AND btrim(u.login)<>'' AND COALESCE(u.is_fired,false)=false
      AND u.position IN ('Сотрудник','Территориальный управляющий')
    FOR UPDATE;
    IF NOT FOUND THEN RETURN; END IF;

    -- No token is exposed for any other registration. A second device fails closed.
    SELECT count(*)::integer,
           min(CASE WHEN d.digest=permit.token_digest THEN d.token END),
           min(CASE WHEN d.digest=permit.token_digest THEN d.valid_until END)
    INTO device_count,selected,auth_valid_until
    FROM (
        SELECT w.token_digest AS digest,w.provider_token AS token,
               least(w.expires_at,s.last_used_at+interval '1 day') AS valid_until
        FROM public.web_sessions AS s JOIN public.wokker_native_push_devices AS w ON w.session_key=s.token
        WHERE s.user_id=p_user AND w.work_consent AND w.installed>=12
          AND s.last_used_at>clock_timestamp()-interval '1 day' AND w.expires_at>clock_timestamp()
        ORDER BY w.token_digest LIMIT 2 FOR SHARE OF s,w
    ) AS d;
    tick := clock_timestamp();
    IF device_count<>1 OR selected IS NULL OR auth_valid_until<=tick+interval '10 seconds'
       OR length(selected) NOT BETWEEN 20 AND 4096
       OR selected COLLATE "C" !~ '^[A-Za-z0-9_:.-]+$'
       OR permit.expires_at<=tick+interval '10 seconds'
       OR delivery.expires_at<=tick+interval '10 seconds'
       OR delivery.eligible_at>tick OR delivery.generation>=9223372036854775807
    THEN RETURN; END IF;

    new_generation := delivery.generation+1;
    UPDATE public.wokker_notification_deliveries AS q SET state='sending',attempts=1,
        generation=new_generation,lease_until=least(delivery.expires_at,permit.expires_at,tick+interval '30 seconds')
    WHERE q.outbox_id=p_event AND q.user_id=p_user;
    UPDATE wokker_push_private.single_news_permit AS p SET taken_generation=new_generation
        WHERE p.singleton;
    RETURN QUERY SELECT new_generation,selected;
END
$fn$;
REVOKE ALL ON FUNCTION wokker_push_private.admit_single_news(bigint,bigint) FROM PUBLIC;

CREATE FUNCTION wokker_push_private.finish_single_news(
    p_event bigint, p_user bigint, p_generation bigint, p_outcome text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $fn$
DECLARE recorded text;
BEGIN
    IF p_outcome IS NULL OR p_outcome NOT IN ('accepted','rejected','uncertain') THEN RETURN NULL; END IF;
    PERFORM 1 FROM wokker_push_private.single_news_permit AS p WHERE p.singleton
      AND p.outbox_id=p_event AND p.user_id=p_user AND p.taken_generation=p_generation FOR SHARE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    UPDATE public.wokker_notification_deliveries AS q SET
      state=CASE WHEN q.lease_until<=clock_timestamp() THEN 'uncertain' ELSE p_outcome END,
      lease_until=NULL
    WHERE q.outbox_id=p_event AND q.user_id=p_user AND q.generation=p_generation AND q.state='sending' RETURNING q.state INTO recorded;
    RETURN recorded;
END
$fn$;
REVOKE ALL ON FUNCTION wokker_push_private.finish_single_news(bigint,bigint,bigint,text) FROM PUBLIC;
COMMIT;
