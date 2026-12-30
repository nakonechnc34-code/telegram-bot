-- Только лаборатория: нет миграции приложения, штатная установка запрещена.
BEGIN;
DO $gate$
BEGIN
 IF current_database() <> 'wokker_sales_fence_lab' OR current_user <> 'sales_fence_lab_owner'
    OR current_setting('server_version_num')::integer / 10000 <> 17 THEN
   RAISE EXCEPTION 'HOLD: нужен одноразовый стенд PG17';
 END IF;
END $gate$;
LOCK TABLE public.sales_records, public.sales_iiko_snapshots, public.sales_order_type_settings
    IN SHARE ROW EXCLUSIVE MODE;
CREATE SCHEMA sales_history_lab;
REVOKE ALL ON SCHEMA sales_history_lab FROM PUBLIC;
CREATE TABLE sales_history_lab.epoch (
    singleton boolean PRIMARY KEY CHECK (singleton),
    token uuid NOT NULL DEFAULT pg_catalog.gen_random_uuid()
);
INSERT INTO sales_history_lab.epoch(singleton) VALUES(true);
CREATE TABLE sales_history_lab.day_revision (
    restaurant_key text NOT NULL,
    sale_date date NOT NULL,
    token uuid NOT NULL DEFAULT pg_catalog.gen_random_uuid(),
    PRIMARY KEY (restaurant_key, sale_date)
);
-- Наличие исходных записей не доказывает полноту выгрузки.
INSERT INTO sales_history_lab.day_revision(restaurant_key, sale_date)
    SELECT restaurant_key, sale_date FROM public.sales_records
    UNION SELECT restaurant_key, sale_date FROM public.sales_iiko_snapshots;

CREATE FUNCTION sales_history_lab.bump_days() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $f$
BEGIN
    IF TG_TABLE_SCHEMA <> 'public' OR TG_TABLE_NAME NOT IN ('sales_records','sales_iiko_snapshots') THEN
        RAISE EXCEPTION 'HOLD: источник вне контракта';
    END IF;
    IF TG_OP='UPDATE' THEN
        INSERT INTO sales_history_lab.day_revision(restaurant_key,sale_date)
        SELECT restaurant_key,sale_date FROM (
            SELECT restaurant_key,sale_date FROM old_rows
            UNION SELECT restaurant_key,sale_date FROM new_rows
        ) AS touched ORDER BY restaurant_key,sale_date
        ON CONFLICT (restaurant_key,sale_date) DO UPDATE SET token=EXCLUDED.token;
    ELSIF TG_OP='INSERT' THEN
        INSERT INTO sales_history_lab.day_revision(restaurant_key,sale_date)
        SELECT DISTINCT restaurant_key,sale_date FROM new_rows ORDER BY restaurant_key,sale_date
        ON CONFLICT (restaurant_key,sale_date) DO UPDATE SET token=EXCLUDED.token;
    ELSIF TG_OP='DELETE' THEN
        INSERT INTO sales_history_lab.day_revision(restaurant_key,sale_date)
        SELECT DISTINCT restaurant_key,sale_date FROM old_rows ORDER BY restaurant_key,sale_date
        ON CONFLICT (restaurant_key,sale_date) DO UPDATE SET token=EXCLUDED.token;
    ELSE
        RAISE EXCEPTION 'HOLD: операция вне контракта';
    END IF;
    RETURN NULL;
END $f$;

CREATE FUNCTION sales_history_lab.bump_epoch() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $f$
BEGIN
    UPDATE sales_history_lab.epoch SET token=pg_catalog.gen_random_uuid() WHERE singleton;
    IF NOT FOUND THEN RAISE EXCEPTION 'HOLD: не задана эпоха'; END IF;
    RETURN NULL;
END $f$;
REVOKE ALL ON FUNCTION sales_history_lab.bump_days(), sales_history_lab.bump_epoch() FROM PUBLIC;

DO $setup$
DECLARE rel text; tr text;
BEGIN
    FOREACH rel IN ARRAY ARRAY['sales_records','sales_iiko_snapshots'] LOOP
        EXECUTE format('CREATE TRIGGER history_i AFTER INSERT ON public.%I REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION sales_history_lab.bump_days()',rel);
        EXECUTE format('CREATE TRIGGER history_u AFTER UPDATE ON public.%I REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION sales_history_lab.bump_days()',rel);
        EXECUTE format('CREATE TRIGGER history_d AFTER DELETE ON public.%I REFERENCING OLD TABLE AS old_rows FOR EACH STATEMENT EXECUTE FUNCTION sales_history_lab.bump_days()',rel);
        EXECUTE format('CREATE TRIGGER history_truncate AFTER TRUNCATE ON public.%I FOR EACH STATEMENT EXECUTE FUNCTION sales_history_lab.bump_epoch()',rel);
        FOREACH tr IN ARRAY ARRAY['history_i','history_u','history_d','history_truncate'] LOOP
            EXECUTE format('ALTER TABLE public.%I ENABLE ALWAYS TRIGGER %I',rel,tr);
        END LOOP;
    END LOOP;
END $setup$;
CREATE TRIGGER history_mapping AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
ON public.sales_order_type_settings FOR EACH STATEMENT EXECUTE FUNCTION sales_history_lab.bump_epoch();
ALTER TABLE public.sales_order_type_settings ENABLE ALWAYS TRIGGER history_mapping;
COMMIT;
