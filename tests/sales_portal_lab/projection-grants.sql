RESET ROLE;
-- Every additional mutable renderer input invalidates the fixture output.
DO $$ DECLARE rel text; BEGIN
 FOREACH rel IN ARRAY ARRAY['restaurants','users','sales_imports','sales_daily_summary','control_guest_identity_history','fixture_pin'] LOOP
   EXECUTE format('CREATE TRIGGER projection_epoch AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON public.%I FOR EACH STATEMENT EXECUTE FUNCTION sales_history_lab.bump_epoch()',rel);
 END LOOP;
END $$;
CREATE TABLE fixture_initial_days AS TABLE sales_history_lab.day_revision;
CREATE TABLE fixture_initial_epoch AS TABLE sales_history_lab.epoch;
GRANT SELECT ON fixture_initial_days,fixture_initial_epoch TO wokker_iiko_kernel_sales;
CREATE ROLE fixture_projection_writer LOGIN PASSWORD 'local_projection_only' NOINHERIT;
CREATE TABLE fixture_mobile_projection (
 keys text[] NOT NULL CHECK(cardinality(keys) BETWEEN 1 AND 18), day date NOT NULL,
 hour smallint NOT NULL CHECK(hour BETWEEN 0 AND 23), view text NOT NULL CHECK(view IN ('week','month','quarter','mobile')),
 epoch uuid NOT NULL, pins uuid[] NOT NULL CHECK(cardinality(pins)=(CASE WHEN view='quarter' THEN 181 ELSE 63 END)*cardinality(keys)),
 payload bytea NOT NULL CHECK(octet_length(payload) BETWEEN 1 AND 520192),PRIMARY KEY(keys,view));
GRANT USAGE ON SCHEMA sales_history_lab TO wokker_iiko_kernel_sales,fixture_projection_writer;
GRANT SELECT ON sales_history_lab.epoch,sales_history_lab.day_revision,fixture_mobile_projection
 TO wokker_iiko_kernel_sales,fixture_projection_writer;
GRANT INSERT,UPDATE ON fixture_mobile_projection TO fixture_projection_writer;
GRANT SELECT ON sales_records,sales_imports,sales_daily_summary,restaurants,
   sales_order_type_settings,sales_iiko_snapshots,fixture_pin TO fixture_projection_writer;
GRANT SELECT(user_id,full_name,position) ON users TO fixture_projection_writer;
GRANT USAGE ON SCHEMA wokker_iiko_kernel_lab TO fixture_projection_writer;
GRANT SELECT ON wokker_iiko_kernel_lab.sales_current TO fixture_projection_writer;
