-- Read-only legacy Android News drain check for the original take_news.
-- Conservative for the optional position-policy path: it ignores further denials.
-- No recipient identity, token, login or event is returned. Never call take/claim here.
-- Run with an authorized inspecting role that can see complete rows.
-- Missing schema/privilege, RLS filtering or timeout is an error, never a clear result.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='2s';
SET LOCAL row_security=off;
WITH tick AS MATERIALIZED (SELECT statement_timestamp() AS t)
SELECT
 EXISTS(SELECT FROM wokker_push_runtime.news_settings WHERE singleton) AS activation_present,
 EXISTS(SELECT FROM public.wokker_notification_deliveries
     WHERE state IN ('ready','leased','sending')) AS unresolved_legacy,
 EXISTS(
     SELECT 1
     FROM tick
     CROSS JOIN wokker_push_runtime.news_settings f
     JOIN public.wokker_notification_outbox o ON o.kind='news.published'
         AND o.restaurant_key IS NULL
     JOIN public.news n ON o.occurrence='news:'||n.id::text
     CROSS JOIN public.users u
     JOIN LATERAL (
         SELECT count(*)=1 AND bool_and(length(k.token) BETWEEN 20 AND 4096
             AND k.token COLLATE "C" ~ '^[A-Za-z0-9_:.-]+$'
             AND k.expiry>tick.t+interval '12 seconds') AS valid
         FROM (
             SELECT w.provider_token token,least(w.expires_at,s.last_used_at+interval '30 days') expiry
             FROM public.web_sessions s
             JOIN public.wokker_native_push_devices w ON w.session_key=s.token
             WHERE s.user_id=u.user_id AND s.last_used_at>tick.t-interval '30 days'
               AND w.work_consent AND w.installed>=12 AND w.expires_at>tick.t
             LIMIT 2
         ) k
     ) devices ON devices.valid
     WHERE f.singleton AND f.activated_at<=tick.t
       AND o.created_at>=f.activated_at AND o.created_at<=tick.t
       AND o.created_at+interval '2 days'>tick.t+interval '12 seconds'
       AND n.status='published' AND NULLIF(n.restaurant_key,'') IS NULL
       AND NULLIF(btrim(u.login),'') IS NOT NULL AND COALESCE(u.is_fired,false)=false
       AND u.position=ANY(ARRAY[
           'Сотрудник','Повар','Холодный цех','Горячий цех','Управляющий смены',
           'Управляющий сменой','Территориальный управляющий','HR','HR-специалист',
           'Руководитель проекта','Суперадмин','HR специалист',
           'Повар холодного цеха','Повар горячего цеха'])
       AND NOT EXISTS (SELECT FROM public.wokker_notification_recipient_claims c
           WHERE c.outbox_id=o.id AND c.user_id=u.user_id)
     LIMIT 1
 ) AS unclaimed_android_news;
ROLLBACK;
