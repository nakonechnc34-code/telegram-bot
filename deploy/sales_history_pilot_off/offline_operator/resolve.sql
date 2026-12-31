BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL ROLE sales_history_extract;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
WITH candidates AS (
 SELECT key,name,force_status FROM public.restaurants
 WHERE lower(btrim(name))=lower(:'approved_name')
)
SELECT key FROM candidates
 WHERE (SELECT count(*) FROM candidates)=1 AND btrim(name)=:'approved_name'
 AND lower(btrim(key))<>'office' AND lower(btrim(name))<>'офис'
 AND lower(btrim(coalesce(force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed');
ROLLBACK;
