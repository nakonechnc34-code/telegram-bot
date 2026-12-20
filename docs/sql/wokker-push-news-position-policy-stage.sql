-- Staged News position vetoes. Requires the reviewed original runtime and draft editor schema.
-- This does not change take_news(), turn on a feature, or schedule a send.
BEGIN;
CREATE TABLE wokker_push_policy.news_rollout (
    singleton boolean PRIMARY KEY CHECK (singleton),
    activated_at timestamptz NOT NULL
);
CREATE TABLE wokker_push_policy.news_position_resume (
    position_key text PRIMARY KEY CHECK (position_key IN
      ('employee','cook','cold_shop','hot_shop','shift_manager','territory_manager','hr','project_manager','superadmin')),
    allow_after timestamptz NOT NULL
);
ALTER TABLE wokker_push_policy.news_rollout ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_push_policy.news_position_resume ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_push_policy.news_rollout,wokker_push_policy.news_position_resume FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_push_policy TO wokker_push_news_definer;
GRANT SELECT (singleton,activated_at) ON wokker_push_policy.news_rollout TO wokker_push_news_definer;
GRANT SELECT (position_key,allow_after) ON wokker_push_policy.news_position_resume TO wokker_push_news_definer;
GRANT SELECT (position_key,kind) ON wokker_push_policy.position_denials TO wokker_push_news_definer;
CREATE POLICY read_news_veto ON wokker_push_policy.position_denials
    FOR SELECT TO wokker_push_news_definer USING (kind='news.published');
CREATE POLICY read_news_rollout ON wokker_push_policy.news_rollout
    FOR SELECT TO wokker_push_news_definer USING (singleton);
CREATE POLICY read_news_resume ON wokker_push_policy.news_position_resume
    FOR SELECT TO wokker_push_news_definer USING (true);

-- Exact current News positions only; don't turn normalized spellings into new read rights.
CREATE FUNCTION wokker_push_policy.news_position_key(p_position text)
RETURNS text LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER SET search_path=pg_catalog AS $key$
    SELECT CASE p_position COLLATE "C"
        WHEN 'Сотрудник' THEN 'employee'
        WHEN 'Повар' THEN 'cook'
        WHEN 'Холодный цех' THEN 'cold_shop'
        WHEN 'Повар холодного цеха' THEN 'cold_shop'
        WHEN 'Горячий цех' THEN 'hot_shop'
        WHEN 'Повар горячего цеха' THEN 'hot_shop'
        WHEN 'Управляющий смены' THEN 'shift_manager'
        WHEN 'Управляющий сменой' THEN 'shift_manager'
        WHEN 'Территориальный управляющий' THEN 'territory_manager'
        WHEN 'HR' THEN 'hr'
        WHEN 'HR-специалист' THEN 'hr'
        WHEN 'HR специалист' THEN 'hr'
        WHEN 'Руководитель проекта' THEN 'project_manager'
        WHEN 'Суперадмин' THEN 'superadmin'
    END;
$key$;
REVOKE ALL ON FUNCTION wokker_push_policy.news_position_key(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION wokker_push_policy.news_position_key(text) TO wokker_push_news_definer;
CREATE FUNCTION wokker_push_policy.news_position_allowed(p_position text,p_created timestamptz)
RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $allowed$
    SELECT EXISTS (
        SELECT 1 FROM wokker_push_policy.news_rollout r
        CROSS JOIN LATERAL (SELECT wokker_push_policy.news_position_key(p_position) AS key) k
        WHERE r.singleton AND r.activated_at<=statement_timestamp()
          AND k.key IS NOT NULL AND p_created>=r.activated_at
          AND NOT EXISTS (SELECT 1 FROM wokker_push_policy.position_denials d
                          WHERE d.position_key=k.key AND d.kind='news.published')
          AND NOT EXISTS (SELECT 1 FROM wokker_push_policy.news_position_resume a
                          WHERE a.position_key=k.key AND p_created<a.allow_after)
    );
$allowed$;
REVOKE ALL ON FUNCTION wokker_push_policy.news_position_allowed(text,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION wokker_push_policy.news_position_allowed(text,timestamptz) TO wokker_push_news_definer;

CREATE FUNCTION wokker_push_runtime.take_news_with_position_policy()
RETURNS TABLE(outbox_id bigint,user_id bigint,generation bigint,provider_token text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE
    floor_at timestamptz;
    candidate record;
    selected text;
    locked_position text;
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
    -- First lock in this transaction, before recipient/account rows.
    IF NOT pg_catalog.pg_try_advisory_xact_lock_shared(681327401,74110392) THEN RETURN; END IF;
    IF NOT EXISTS (SELECT FROM wokker_push_policy.news_rollout p WHERE p.singleton
                   AND p.activated_at<=clock_timestamp()) THEN RETURN; END IF;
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
          AND wokker_push_policy.news_position_allowed(u.position,o.created_at) IS TRUE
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
        SELECT u.position INTO locked_position FROM public.users u WHERE u.user_id=candidate.uid
          AND NULLIF(btrim(u.login),'') IS NOT NULL AND COALESCE(u.is_fired,false)=false
          AND u.position=ANY(positions) FOR UPDATE;
        IF NOT FOUND OR wokker_push_policy.news_position_allowed(locked_position,candidate.created)
                IS NOT TRUE THEN CONTINUE; END IF;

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

ALTER FUNCTION wokker_push_runtime.take_news_with_position_policy() OWNER TO wokker_push_news_definer;
REVOKE ALL ON FUNCTION wokker_push_runtime.take_news_with_position_policy() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION wokker_push_runtime.take_news_with_position_policy() TO wokker_push_news_sender;
COMMIT;
