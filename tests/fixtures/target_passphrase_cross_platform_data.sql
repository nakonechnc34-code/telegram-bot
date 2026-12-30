-- SYNTHETIC fixture aggregate data only. No real records.
WITH manifest(item) AS (
 SELECT jsonb_build_array('orders',count(*),md5(string_agg(id::text||':'||label||':'||restaurant_id::text,',' ORDER BY id)))::text FROM public.fixture_orders
 UNION ALL SELECT jsonb_build_array('orders_icu_order',count(*),md5(string_agg(label,',' ORDER BY label)))::text FROM public.fixture_orders
 UNION ALL SELECT jsonb_build_array('accounts',count(*),md5(string_agg(id::text||':'||visible::text||':'||private_note,',' ORDER BY id)))::text FROM public.fixture_accounts
 UNION ALL SELECT jsonb_build_array('policy',count(*),md5(string_agg(id::text,',' ORDER BY id)))::text FROM wokker_push_policy.fixture_policy
 UNION ALL SELECT jsonb_build_array('news',count(*),md5(string_agg(id::text||':'||state,',' ORDER BY id)))::text FROM wokker_push_runtime.fixture_news_claim
 UNION ALL SELECT jsonb_build_array('plan',count(*),md5(string_agg(id::text||':'||owner_user_id::text||':'||revision::text||':'||plan::text,',' ORDER BY id)))::text FROM wokker_stoplists_plan.plan_drafts
 UNION ALL SELECT jsonb_build_array('review',count(*),md5(string_agg(id::text||':'||label||':'||state,',' ORDER BY id)))::text FROM wokker_vendor_reviews.fixture_review
 UNION ALL SELECT jsonb_build_array('cursor',count(*),md5(string_agg(id::text||':'||source_revision::text,',' ORDER BY id)))::text FROM wokker_yandex_collector.fixture_cursor
 UNION ALL SELECT jsonb_build_array('health',count(*),md5(string_agg(id::text||':'||ok::text,',' ORDER BY id)))::text FROM wokker_yandex_health.fixture_health
 UNION ALL SELECT jsonb_build_array('rating',count(*),md5(string_agg(id::text||':'||score::text,',' ORDER BY id)))::text FROM wokker_yandex_ratings.fixture_rating
 UNION ALL SELECT jsonb_build_array('orders_sequence',last_value,is_called)::text FROM public.fixture_orders_id_seq
 UNION ALL SELECT jsonb_build_array('cursor_sequence',last_value,is_called)::text FROM wokker_yandex_collector.fixture_cursor_id_seq
)
SELECT item FROM manifest ORDER BY item;
